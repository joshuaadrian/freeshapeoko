"""3D Relief: turn closed 2D shapes into a height-field solid inside the Job's stock
(Carbide Create-style 3D components: flat, dome, taper, ramp).

Method (robust for islands, holes, text and any outline): rasterise each face on a rectilinear
grid (fine over the shape's bounding box, coarse out to the stock edges), compute the signed
distance `s` from every grid vertex to the face boundary (even-odd inside test, distance to
polyline segments), map `s` through the profile, and mesh the height field into a closed solid
(top surface, vertical walls to the stock bottom, flat bottom). Grid lines are also placed through
each shape's deepest point so dome peaks and taper ridges are exact.

Profiles (d = inset distance from the outline, D = largest inset of that shape):
  flat   z = height
  dome   by height: z = h*sqrt(1-(1-d/D)^2)             (elliptical, vertical at the rim)
         by angle : circular arc meeting the rim at `angle` above horizontal (90 = hemisphere)
  taper  z = d*tan(angle), optionally capped at `height` (V / chamfer to a ridge)
  ramp   z rises linearly from 0 to `height` along a direction (degrees from +X)
  revolve  a profile turned around the shape's centre (like a lathe): u = 1 - r/R from the rim (u = 0,
         R = furthest outline point) to the centre (u = 1), z = height * f(u) with f a built-in profile
         (round, cone, cove, ogee) or a drawn open path (its left end is the rim, its right end the centre)
The shape sits on `base_height` of straight wall; the surface outside every shape is the start
level (stock top + start height) for a new relief, or the existing relief for Add/Subtract/Merge.
Needs numpy (ships with FreeCAD).
"""

import base64
import io
import math
import zlib

import numpy as np

import FreeCAD as App

PROFILES = ("flat", "dome", "taper", "ramp", "revolve")
REVOLVE_PROFILES = ("round", "cone", "cove", "ogee")
COMPONENTS_PROP = "ReliefComponents"
COMBINE = ("add", "subtract", "merge")
GRID_PROP = "ReliefGrid"
DISPLAY_PROP = "ReliefDisplay"
DISPLAY_PREFIX = "ReliefView"
MIN_THICKNESS = 0.1
RELIEF_COLOR = (0.82, 0.66, 0.44)
SEW_TOL = 1e-4


# ---------------------------------------------------------------------------------------
# distance field
# ---------------------------------------------------------------------------------------

def face_polylines(face, deflection):
    """Closed polylines (N,2) for every wire of a face."""
    out = []
    for w in face.Wires:
        pts = w.discretize(Deflection=max(deflection, 1e-4))
        if len(pts) < 3:
            continue
        a = np.array([(p.x, p.y) for p in pts], dtype=float)
        if np.hypot(*(a[0] - a[-1])) > 1e-9:
            a = np.vstack([a, a[0]])
        out.append(a)
    return out


def signed_distance(points, polys, chunk=1500):
    """(inside bool (M,), dist (M,)) of points (M,2) against closed polylines (even-odd inside)."""
    A = np.vstack([p[:-1] for p in polys])
    B = np.vstack([p[1:] for p in polys])
    AB = B - A
    L2 = np.maximum((AB ** 2).sum(1), 1e-18)
    M = len(points)
    inside = np.zeros(M, dtype=bool)
    dist = np.zeros(M)
    for k in range(0, M, chunk):
        P = points[k:k + chunk]
        px, py = P[:, 0:1], P[:, 1:2]
        t = np.clip(((px - A[:, 0]) * AB[:, 0] + (py - A[:, 1]) * AB[:, 1]) / L2, 0.0, 1.0)
        dx = A[:, 0] + t * AB[:, 0] - px
        dy = A[:, 1] + t * AB[:, 1] - py
        dist[k:k + chunk] = np.sqrt((dx * dx + dy * dy).min(1))
        cond = (A[:, 1] > py) != (B[:, 1] > py)
        with np.errstate(divide="ignore", invalid="ignore"):
            xint = A[:, 0] + (py - A[:, 1]) * AB[:, 0] / np.where(AB[:, 1] == 0, 1, AB[:, 1])
        inside[k:k + chunk] = ((cond & (px < xint)).sum(1) % 2) == 1
    return inside, dist


def deepest_point(polys, bbox, cell):
    """(x, y, D): where the inset distance is largest, refined past the grid resolution."""
    x0, y0, x1, y1 = bbox
    n = 41
    gx, gy = np.meshgrid(np.linspace(x0, x1, n), np.linspace(y0, y1, n), indexing="ij")
    P = np.column_stack([gx.ravel(), gy.ravel()])
    ins, d = signed_distance(P, polys)
    s = np.where(ins, d, -d)
    i = int(np.argmax(s))
    best = (P[i, 0], P[i, 1], s[i])
    step = max(x1 - x0, y1 - y0) / (n - 1)
    for _ in range(7):
        gx, gy = np.meshgrid(np.linspace(best[0] - step, best[0] + step, 7),
                             np.linspace(best[1] - step, best[1] + step, 7), indexing="ij")
        P = np.column_stack([gx.ravel(), gy.ravel()])
        ins, d = signed_distance(P, polys)
        s = np.where(ins, d, -d)
        i = int(np.argmax(s))
        if s[i] >= best[2]:
            best = (P[i, 0], P[i, 1], s[i])
        step /= 3.0
    return best


def profile_height(kind, s, D, height=5.0, angle=45.0, dome_by="height", taper_cap=0.0):
    """Relief height for inset distance s (array, >0 inside) with deepest inset D."""
    s = np.clip(s, 0.0, None)
    if kind == "flat":
        return np.full_like(s, float(height))
    if kind == "taper":
        z = s * math.tan(math.radians(min(max(angle, 0.1), 89.9)))
        return np.minimum(z, taper_cap) if taper_cap and taper_cap > 0 else z
    if kind == "dome":
        D = max(D, 1e-9)
        if dome_by == "angle":
            th = math.radians(min(max(angle, 1.0), 90.0))
            R = D / math.sin(th)
            u = np.minimum(s, D)
            return np.sqrt(np.maximum(R * R - (D - u) ** 2, 0.0)) - R * math.cos(th)
        u = np.minimum(s / D, 1.0)
        return float(height) * np.sqrt(np.maximum(1.0 - (1.0 - u) ** 2, 0.0))
    raise ValueError("Unknown profile: %s" % kind)


def revolve_curve(u, profile="round"):
    """Revolve profile f(u) in 0..1 for u in 0..1 (0 = rim, 1 = centre). profile: a REVOLVE_PROFILES name
    or a list of (u, f) points (from profile_from_path)."""
    u = np.clip(np.asarray(u, dtype=float), 0.0, 1.0)
    if isinstance(profile, (list, tuple)):
        pts = sorted((float(a), float(b)) for a, b in profile)
        _need_profile(len(pts) >= 2, "A revolve profile needs at least two points")
        return np.clip(np.interp(u, [a for a, _ in pts], [b for _, b in pts]), 0.0, 1.0)
    if profile == "round":
        return np.sqrt(np.maximum(1.0 - (1.0 - u) ** 2, 0.0))
    if profile == "cone":
        return u
    if profile == "cove":
        return 1.0 - np.sqrt(np.maximum(1.0 - u * u, 0.0))
    if profile == "ogee":
        return u * u * (3.0 - 2.0 * u)
    raise ValueError("Unknown revolve profile: %s" % (profile,))


def _need_profile(cond, msg):
    if not cond:
        raise ValueError(msg)


def profile_from_path(shape, samples=64):
    """[(u, f)] from a drawn open path: x from its left end (the rim, u = 0) to its right end (the centre,
    u = 1); heights scaled so the lowest point is 0 and the highest 1."""
    edges = list(shape.Edges)
    _need_profile(edges, "The revolve profile must be a drawn line or curve")
    pts = []
    for e in edges:
        pts.extend((p.x, p.y) for p in e.discretize(Number=max(8, samples // max(1, len(edges)))))
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    _need_profile(x1 - x0 > 1e-6, "The revolve profile must run left to right (rim to centre)")
    span = max(y1 - y0, 1e-9)
    out = {}
    for x, y in pts:
        out[round((x - x0) / (x1 - x0), 6)] = (y - y0) / span
    return sorted(out.items())


def dome_height_by_angle(D, angle):
    th = math.radians(min(max(angle, 1.0), 90.0))
    R = D / math.sin(th)
    return R * (1.0 - math.cos(th))


# ---------------------------------------------------------------------------------------
# height field on a rectilinear grid
# ---------------------------------------------------------------------------------------

def _merge_lines(lines, tol):
    """Sorted unique grid lines; lines closer than tol to the previous one are dropped, but the
    first and last (stock edges) always survive."""
    a = np.unique(np.round(np.asarray(lines, dtype=float), 9))
    out = [a[0]]
    for v in a[1:-1]:
        if v - out[-1] > tol and a[-1] - v > tol:
            out.append(v)
    if len(a) > 1:
        out.append(a[-1])
    return np.array(out)


def auto_cell(faces, stock_bb):
    span = 1.0
    for f in faces:
        bb = f.BoundBox
        span = max(span, bb.XLength, bb.YLength)
    span = min(span, max(stock_bb.XLength, stock_bb.YLength))
    return float(min(max(span / 140.0, 0.2), 1.0))


def relief_field(faces, stock_bb, kind="dome", height=5.0, angle=45.0, base_height=0.0,
                 dome_by="height", taper_cap=0.0, ramp_angle=0.0, cell=None, extra_x=(), extra_y=(),
                 revolve_profile="round"):
    """Height of the relief above its base plane on a grid. Returns (xs, ys, F, mask, info):
    F[i, j] >= 0 is the height of the relief at (xs[i], ys[j]); mask marks vertices inside a shape."""
    if kind not in PROFILES:
        raise ValueError("Unknown profile: %s" % kind)
    cell = float(cell or auto_cell(faces, stock_bb))
    sx0, sx1, sy0, sy1 = stock_bb.XMin, stock_bb.XMax, stock_bb.YMin, stock_bb.YMax
    infos = []
    for f in faces:
        bb = f.BoundBox
        polys = face_polylines(f, min(cell / 6.0, 0.02))
        if not polys:
            continue
        box = (max(bb.XMin, sx0), max(bb.YMin, sy0), min(bb.XMax, sx1), min(bb.YMax, sy1))
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        info = {"face": f, "polys": polys, "box": box, "peak": None, "D": 0.0}
        if kind in ("dome", "taper"):
            px, py, D = deepest_point(polys, (bb.XMin, bb.YMin, bb.XMax, bb.YMax), cell)
            info["peak"], info["D"] = (px, py), max(D, 1e-6)
        elif kind == "revolve":
            c = f.CenterOfMass
            allp = np.vstack(polys)
            info["peak"] = (c.x, c.y)
            info["D"] = info["R"] = max(float(np.max(np.hypot(allp[:, 0] - c.x, allp[:, 1] - c.y))), 1e-6)
        infos.append(info)
    if not infos:
        raise ValueError("None of the selected shapes lies inside the stock")
    xl, yl = [sx0, sx1], [sy0, sy1]
    for i in infos:
        x0, y0, x1, y1 = i["box"]
        fx0, fx1 = max(sx0, x0 - 2 * cell), min(sx1, x1 + 2 * cell)
        fy0, fy1 = max(sy0, y0 - 2 * cell), min(sy1, y1 + 2 * cell)
        xl += list(np.linspace(fx0, fx1, max(2, int(math.ceil((fx1 - fx0) / cell)) + 1)))
        yl += list(np.linspace(fy0, fy1, max(2, int(math.ceil((fy1 - fy0) / cell)) + 1)))
        if i["peak"] is not None:
            for v, lst, lo, hi in ((i["peak"][0], xl, sx0, sx1), (i["peak"][1], yl, sy0, sy1)):
                if lo < v < hi:
                    lst.append(v)
    xl += [v for v in extra_x if sx0 <= v <= sx1]
    yl += [v for v in extra_y if sy0 <= v <= sy1]
    xs, ys = _merge_lines(xl, cell * 0.02), _merge_lines(yl, cell * 0.02)
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    F = np.zeros(X.shape)
    mask = np.zeros(X.shape, dtype=bool)
    for i in infos:
        x0, y0, x1, y1 = i["box"]
        ix = np.where((xs >= x0 - 1e-9) & (xs <= x1 + 1e-9))[0]
        iy = np.where((ys >= y0 - 1e-9) & (ys <= y1 + 1e-9))[0]
        if len(ix) == 0 or len(iy) == 0:
            continue
        sl = np.ix_(ix, iy)
        P = np.column_stack([X[sl].ravel(), Y[sl].ravel()])
        ins, d = signed_distance(P, i["polys"])
        s = np.where(ins, d, 0.0)
        if kind == "ramp":
            th = math.radians(ramp_angle)
            ux, uy = math.cos(th), math.sin(th)
            allp = np.vstack(i["polys"])
            proj = allp[:, 0] * ux + allp[:, 1] * uy
            t = np.clip((P[:, 0] * ux + P[:, 1] * uy - proj.min()) / max(proj.max() - proj.min(), 1e-9), 0, 1)
            prof = float(height) * t
        elif kind == "revolve":
            cx, cy = i["peak"]
            u = 1.0 - np.hypot(P[:, 0] - cx, P[:, 1] - cy) / i["R"]
            prof = float(height) * revolve_curve(u, revolve_profile)
        else:
            prof = profile_height(kind, s, i["D"], height, angle, dome_by, taper_cap)
        h = np.where(ins, base_height + prof, 0.0).reshape(len(ix), len(iy))
        F[sl] = np.maximum(F[sl], h)
        mask[sl] |= ins.reshape(len(ix), len(iy))
    return xs, ys, F, mask, {"cell": cell, "shapes": len(infos),
                             "D": max(i["D"] for i in infos)}


def resample(xs_old, ys_old, Z_old, xs, ys):
    """Bilinear resample of a grid onto new grid lines."""
    tmp = np.empty((len(xs_old), len(ys)))
    for i in range(len(xs_old)):
        tmp[i] = np.interp(ys, ys_old, Z_old[i])
    out = np.empty((len(xs), len(ys)))
    for j in range(len(ys)):
        out[:, j] = np.interp(xs, xs_old, tmp[:, j])
    return out


def combine_fields(E, F, mask, mode, bg):
    """Absolute heights from an existing surface E (None = flat at bg), relief height F (>= 0) and
    the base level bg the new shape stands on. Add: E + F. Subtract: E - F. Merge: max(E, bg + F)."""
    if E is None:
        E = np.full(F.shape, float(bg))
    if mode == "subtract":
        return np.where(mask, E - F, E)
    if mode == "merge":
        return np.where(mask, np.maximum(E, bg + F), E)
    return np.where(mask, E + F, E)


# ---------------------------------------------------------------------------------------
# grid -> solid
# ---------------------------------------------------------------------------------------

def _strip(top, bot, flip):
    """Triangles between a fine top chain (n, 3) and a coarse bottom chain (m, 3) over the same
    x or y range (both ordered along the wall, bottom below top). `flip` reverses the winding."""
    out = []
    i = j = 0
    ax = 0 if abs(top[-1, 0] - top[0, 0]) > 1e-12 else 1
    while i < len(top) - 1 or j < len(bot) - 1:
        nt = top[i + 1, ax] if i < len(top) - 1 else np.inf
        nb = bot[j + 1, ax] if j < len(bot) - 1 else np.inf
        if nt <= nb + 1e-12 and i < len(top) - 1:
            out.append((top[i], top[i + 1], bot[j]))
            i += 1
        else:
            out.append((top[i], bot[j + 1], bot[j]))
            j += 1
    t = np.array(out)
    return t[:, ::-1] if flip else t


def grid_to_solid(xs, ys, Z, zbottom):
    """Closed Part solid from a height grid: fine top triangles, wall strips down to the four
    bottom corners and a two-triangle bottom, as one watertight mesh sewn by FreeCAD.
    Triangles are emitted cell by cell because OCC sewing is ~30x slower when neighbours are far
    apart. (Tried and rejected: one B-spline top face -- cubic interpolation explodes on the
    non-uniform grid, degree 1 makes Path's silhouette projection take 10+ minutes.)
    The face count is large, so Surface/Waterline ops on a relief must use BoundBox "Stock"
    (cam_ops.heavy_model does this), which skips Path's per-face envelope step."""
    import Mesh
    import Part
    nx, ny = len(xs) - 1, len(ys) - 1
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    V = np.stack([X, Y, Z], axis=-1)                     # (nx+1, ny+1, 3)
    ii, jj = np.meshgrid(np.arange(nx), np.arange(ny), indexing="ij")
    flip = ((ii + jj) % 2 == 0)[..., None, None]         # alternate the diagonal
    a, b, c, d = V[:-1, :-1], V[1:, :-1], V[1:, 1:], V[:-1, 1:]
    t1 = np.where(flip, np.stack([a, b, c], axis=2), np.stack([a, b, d], axis=2))
    t2 = np.where(flip, np.stack([a, c, d], axis=2), np.stack([b, c, d], axis=2))
    top = np.stack([t1.reshape(-1, 3, 3), t2.reshape(-1, 3, 3)], axis=1).reshape(-1, 3, 3)
    x0, x1, y0, y1 = xs[0], xs[-1], ys[0], ys[-1]
    zb = float(zbottom)
    c00, c10 = np.array([x0, y0, zb]), np.array([x1, y0, zb])
    c11, c01 = np.array([x1, y1, zb]), np.array([x0, y1, zb])
    tris = [top,
            _strip(V[:, 0], np.array([c00, c10]), False),          # y = min, normal -Y
            _strip(V[:, -1], np.array([c01, c11]), True),          # y = max, normal +Y
            _strip(V[0, :], np.array([c00, c01]), True),           # x = min, normal -X
            _strip(V[-1, :], np.array([c10, c11]), False),         # x = max, normal +X
            np.array([(c00, c01, c11), (c00, c11, c10)])]          # bottom, normal -Z
    T = np.concatenate(tris, axis=0)
    mesh = Mesh.Mesh([App.Vector(float(p[0]), float(p[1]), float(p[2])) for t in T for p in t])
    shape = Part.Shape()
    shape.makeShapeFromMesh(mesh.Topology, SEW_TOL)
    shell = shape.Shells[0] if shape.Shells else Part.Shell(shape.Faces)
    solid = Part.Solid(shell)
    if solid.Volume < 0:
        solid.reverse()
    return solid


def carved_display_triangles(xs, ys, Z, z_top, tol=1e-6):
    """(N, 3, 3) top-surface triangles of grid cells that dip below the stock top.

    Cells that stay at the stock top (the uncarved surroundings of an inside-only relief) are
    left out, so the stock grid is not covered and those huge coarse faces are not hovered.
    """
    nx, ny = len(xs) - 1, len(ys) - 1
    if nx < 1 or ny < 1:
        return np.zeros((0, 3, 3))
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    V = np.stack([X, Y, Z], axis=-1)
    carved = Z < float(z_top) - tol
    cell = carved[:-1, :-1] | carved[1:, :-1] | carved[1:, 1:] | carved[:-1, 1:]
    if not cell.any():
        return np.zeros((0, 3, 3))
    ii, jj = np.meshgrid(np.arange(nx), np.arange(ny), indexing="ij")
    flip = ((ii + jj) % 2 == 0)
    a, b, c, d = V[:-1, :-1], V[1:, :-1], V[1:, 1:], V[:-1, 1:]
    t1 = np.where(flip[..., None, None], np.stack([a, b, c], axis=2), np.stack([a, b, d], axis=2))
    t2 = np.where(flip[..., None, None], np.stack([a, c, d], axis=2), np.stack([b, c, d], axis=2))
    return np.concatenate([t1[cell], t2[cell]], axis=0)


def _relief_shown_objects(obj):
    """The relief and Path job-model clones of it (the clone is what the 3D view often shows)."""
    out = [obj]
    try:
        import job_setup
        for job in job_setup.iter_jobs(obj.Document):
            for clone in list(getattr(getattr(job, "Model", None), "Group", [])):
                try:
                    base = job.Proxy.baseObject(job, clone)
                except Exception:
                    continue
                if base is obj and clone is not obj:
                    out.append(clone)
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------------------
# document level
# ---------------------------------------------------------------------------------------

def encode_grid(xs, ys, Z):
    buf = io.BytesIO()
    np.savez(buf, xs=xs, ys=ys, Z=Z)
    return base64.b64encode(zlib.compress(buf.getvalue(), 6)).decode("ascii")


def decode_grid(text):
    d = np.load(io.BytesIO(zlib.decompress(base64.b64decode(text.encode("ascii")))))
    return d["xs"], d["ys"], d["Z"]


def find_relief(job):
    """The Part object of the job's relief model (carries ReliefGrid), or None."""
    import cam_ops
    for m in cam_ops.model_objects(job):
        if GRID_PROP in getattr(m, "PropertiesList", []) and getattr(m, GRID_PROP):
            return m
    return None


def stock_box(job):
    return job.Stock.Shape.BoundBox


def is_inside_only(obj):
    """True when the first component was made with 'Carve only inside the shapes'."""
    comps = components(obj)
    if not comps:
        return False
    return bool(comps[0].get("kw", {}).get("inside_only"))


def surface_zmin(job):
    """Lowest Z of the relief's machined surface (the height grid), or None if the job has no relief.

    The relief solid always runs down to the stock bottom, so model_zmin() is the table, not the
    deepest cut. 3D Rough / Finish should stop at this surface (plus a little).
    """
    obj = find_relief(job)
    if obj is None:
        return None
    try:
        _xs, _ys, Z = decode_grid(getattr(obj, GRID_PROP))
        return float(Z.min())
    except Exception:
        return None


def _offset_faces(faces, extra):
    """One XY face covering the union of *faces*, grown by *extra* mm. None if that fails."""
    import Part
    occ = []
    for f in faces:
        try:
            occ.extend(list(f.Faces) if hasattr(f, "Faces") and f.Faces else [f])
        except Exception:
            continue
    if not occ:
        return None
    try:
        u = occ[0] if len(occ) == 1 else occ[0].fuse(occ[1:]).removeSplitter()
        face = u if u.Faces and len(u.Faces) == 1 and abs(u.Faces[0].Surface.Axis.z) > 0.9 else None
        if face is None:
            # a compound of several faces: fuse their wires into one face when possible
            wires = [f.OuterWire for f in (u.Faces or occ) if getattr(f, "OuterWire", None)]
            if not wires:
                return None
            face = Part.makeCompound(wires) if len(wires) > 1 else wires[0]
        if extra and extra > 1e-6:
            try:
                face = face.makeOffset2D(float(extra))
            except Exception:
                return None
        if face.ShapeType != "Face":
            if face.Wires:
                face = Part.Face(face.Wires[0] if face.ShapeType != "Compound" else face.Wires[0])
            elif face.Faces:
                face = face.Faces[0]
        # Keep the face at Z 0 (sketches live on the stock top).
        if abs(face.BoundBox.ZMin) > 1e-6 or abs(face.BoundBox.ZMax) > 1e-6:
            face = face.translate(App.Vector(0, 0, -face.BoundBox.ZMin))
        return face
    except Exception:
        return None


def carved_region_solid(job, extra=0.0):
    """A solid the height of the stock covering the carved region, grown by *extra* mm, or None.

    Used as a temporary Stock for 3D Surface / Waterline so the raster stays over the shapes
    instead of the whole sheet. Tries an offset of the component outlines, then the bounding box
    of the lowered cells in the height grid.
    """
    import Part
    obj = find_relief(job)
    if obj is None or not is_inside_only(obj):
        return None
    bb = stock_box(job)
    extra = float(extra or 0.0)
    face = None
    doc = job.Document
    faces = []
    for comp in components(obj):
        objs = [doc.getObject(n) for n in comp.get("objects", [])]
        objs = [o for o in objs if o is not None]
        if not objs:
            continue
        import cam_ops
        faces.extend(cam_ops.faces_from_objects(objs))
    if faces:
        face = _offset_faces(faces, extra)
    if face is None:
        try:
            xs, ys, Z = decode_grid(getattr(obj, GRID_PROP))
        except Exception:
            return None
        carved = Z < float(bb.ZMax) - 1e-6
        if not carved.any():
            return None
        import numpy as np
        X, Y = np.meshgrid(xs, ys, indexing="ij")
        x0, x1 = float(X[carved].min()) - extra, float(X[carved].max()) + extra
        y0, y1 = float(Y[carved].min()) - extra, float(Y[carved].max()) + extra
    else:
        b = face.BoundBox
        x0, x1, y0, y1 = b.XMin, b.XMax, b.YMin, b.YMax
    x0, x1 = max(x0, bb.XMin), min(x1, bb.XMax)
    y0, y1 = max(y0, bb.YMin), min(y1, bb.YMax)
    if x1 - x0 < 1e-3 or y1 - y0 < 1e-3:
        return None
    height = float(bb.ZMax - bb.ZMin)
    if face is not None:
        try:
            solid = face.extrude(App.Vector(0, 0, -height if height > 0 else -1.0))
            # face is at Z 0 (stock top); extrude downward to the stock bottom
            if solid.BoundBox.ZMin > bb.ZMin + 1e-3:
                solid = solid.translate(App.Vector(0, 0, bb.ZMin - solid.BoundBox.ZMin))
            if solid.Volume > 0:
                return solid
        except Exception:
            pass
    return Part.makeBox(x1 - x0, y1 - y0, height, App.Vector(x0, y0, bb.ZMin))


def compute_relief(job, faces, kind="dome", height=5.0, angle=45.0, base_height=0.0, start=0.0,
                   top_at_stock=True, combine="merge", limit_to_stock=True, dome_by="height",
                   taper_cap=0.0, ramp_angle=0.0, cell=None, use_existing=True, cell_scale=1.0,
                   revolve_profile="round", inside_only=False):
    """Everything except touching the document. Returns (xs, ys, Z, info).

    inside_only: the first relief of a job leaves the stock top untouched outside the shapes (the surface
    there is the stock top), so only the shapes are carved. Without it the surroundings are cut down to
    the start level (peak below the stock top), the way a 3D model is carved out of a block."""
    bb = stock_box(job)
    T, B = bb.ZMax, bb.ZMin
    if combine not in COMBINE:
        raise ValueError("Unknown combine mode: %s" % combine)
    existing = find_relief(job) if use_existing else None
    ex = decode_grid(getattr(existing, GRID_PROP)) if existing is not None else None
    if cell is None:
        cell = auto_cell(faces, bb) * float(cell_scale)
    xs, ys, F, mask, finfo = relief_field(
        faces, bb, kind, height, angle, base_height, dome_by, taper_cap, ramp_angle, cell,
        extra_x=ex[0] if ex else (), extra_y=ex[1] if ex else (), revolve_profile=revolve_profile)
    E = resample(ex[0], ex[1], ex[2], xs, ys) if ex else None
    peak = float(F.max()) if F.size else 0.0
    if combine == "subtract":
        start = 0.0
    elif top_at_stock:
        start = -peak
    bg = T + start
    Z = combine_fields(E, F, mask, combine, bg)
    if inside_only and E is None:
        Z = np.where(mask, Z, T)
    raw_top = float(Z.max())
    clipped = False
    if limit_to_stock and raw_top > T + 1e-9:
        Z = np.minimum(Z, T)
        clipped = True
    Z = np.maximum(Z, B + MIN_THICKNESS)
    info = dict(finfo, peak_height=peak, start=start, background_z=bg, top_z=float(Z.max()),
                raw_top_z=raw_top, clipped=clipped, stock_top=T, stock_bottom=B, existing=existing,
                combine=combine, kind=kind, nx=len(xs), ny=len(ys), inside_only=bool(inside_only))
    return xs, ys, Z, info


def create_relief(job, objs, name="Relief", record=True, target=None, **kw):
    """Build the relief solid for `objs` (closed sketches / wires / faces / text) in `job` and make
    it the job's 3D model. Replaces the previous relief object when combining. Each call is recorded
    as a component (shapes + settings) on the relief so the 3D Components editor can change, reorder
    or delete it later. Returns (obj, info)."""
    import cam_ops
    faces = cam_ops.faces_from_objects(objs)
    if not faces:
        raise ValueError("Select one or more closed shapes (sketch, wire, face or text)")
    xs, ys, Z, info = compute_relief(job, faces, **kw)
    bb = stock_box(job)
    solid = grid_to_solid(xs, ys, Z, bb.ZMin)
    doc = job.Document
    obj = info["existing"] or target
    if obj is None:
        obj = doc.addObject("Part::Feature", name)
        obj.Label = name
    if GRID_PROP not in obj.PropertiesList:
        obj.addProperty("App::PropertyString", GRID_PROP, "Relief", "Height grid (internal)")
        obj.setEditorMode(GRID_PROP, 2)
    if COMPONENTS_PROP not in obj.PropertiesList:
        obj.addProperty("App::PropertyString", COMPONENTS_PROP, "Relief", "3D components (internal)")
        obj.setEditorMode(COMPONENTS_PROP, 2)
    obj.Shape = solid
    setattr(obj, GRID_PROP, encode_grid(xs, ys, Z))
    if record:
        comps = components(obj) if info["existing"] is not None else []
        comps.append({"objects": [o.Name for o in objs], "kw": _jsonable(kw)})
        set_components(obj, comps)
    doc.recompute()
    cam_ops.prepare_3d_model(job, obj)
    # The first component's inside_only flag owns the surroundings, even if a later
    # combine is added without the flag (it only applies when there is no existing relief).
    hide = is_inside_only(obj)
    style_view(obj, hide_solid=hide)
    update_display(obj, xs, ys, Z, dict(info, inside_only=hide))
    info["object"] = obj
    return obj, info


def style_view(obj, hide_solid=False):
    """Show the relief as a smooth shaded surface. The default "Flat Lines" mode draws every edge of
    the tens of thousands of triangles, which looks like a dense dark mesh smeared over the stock.

    The CAM solid (and its job-model clone) is never selectable in the 3D view: hovering the
    uncarved stock would otherwise highlight huge coarse faces (e.g. Face75). When hide_solid
    is True (an inside-only relief), they are hidden too, and update_display() shows only the
    carved patch so the stock grid and rulers stay visible. Pick the relief in the tree.
    """
    if not getattr(App, "GuiUp", False):
        return
    for o in _relief_shown_objects(obj):
        try:
            vo = o.ViewObject
            if vo is None:
                continue
            vo.DisplayMode = "Shaded"
            vo.ShapeColor = RELIEF_COLOR
            vo.Transparency = 0
            vo.LineWidth = 1.0
            vo.Selectable = False
            if hide_solid:
                vo.Visibility = False
        except Exception as e:  # view provider missing or a property renamed: cosmetic only
            App.Console.PrintLog("FreeShapeoko: could not style the relief view: %s\n" % e)


def update_display(obj, xs, ys, Z, info):
    """Create or refresh the visible carved-region mesh; hide or drop it when the relief covers
    the whole stock (Carve only inside the shapes is off)."""
    doc = obj.Document
    name = getattr(obj, DISPLAY_PROP, "") if DISPLAY_PROP in getattr(obj, "PropertiesList", []) else ""
    disp = doc.getObject(name) if name else None
    if not info.get("inside_only"):
        if disp is not None:
            try:
                if getattr(App, "GuiUp", False) and disp.ViewObject:
                    disp.ViewObject.Visibility = False
            except Exception:
                pass
        return None
    tris = carved_display_triangles(xs, ys, Z, info.get("stock_top", 0.0))
    if len(tris) == 0:
        return None
    import Mesh
    mesh = Mesh.Mesh([App.Vector(float(p[0]), float(p[1]), float(p[2])) for t in tris for p in t])
    if disp is None:
        disp = doc.addObject("Mesh::Feature", DISPLAY_PREFIX)
        disp.Label = (obj.Label or "Relief") + " (view)"
        if DISPLAY_PROP not in obj.PropertiesList:
            obj.addProperty("App::PropertyString", DISPLAY_PROP, "Relief",
                            "Visible carved-region mesh (internal)")
            obj.setEditorMode(DISPLAY_PROP, 2)
        setattr(obj, DISPLAY_PROP, disp.Name)
    disp.Mesh = mesh
    if getattr(App, "GuiUp", False) and disp.ViewObject:
        try:
            vo = disp.ViewObject
            vo.DisplayMode = "Shaded"
            vo.ShapeColor = RELIEF_COLOR
            vo.Visibility = True
            vo.Selectable = True
            if hasattr(vo, "Transparency"):
                vo.Transparency = 0
        except Exception as e:
            App.Console.PrintLog("FreeShapeoko: could not style the relief display mesh: %s\n" % e)
    return disp


def is_display(obj):
    """True if *obj* is the visible carved-region mesh of a relief (not a job model)."""
    if obj is None:
        return False
    if (getattr(obj, "Name", "") or "").startswith(DISPLAY_PREFIX):
        return True
    typ = getattr(obj, "TypeId", "") or ""
    return typ.startswith("Mesh::") and " (view)" in (getattr(obj, "Label", "") or "")


def _jsonable(kw):
    out = {}
    for k, v in kw.items():
        if isinstance(v, (list, tuple)):
            v = [list(x) if isinstance(x, (list, tuple)) else x for x in v]
        elif isinstance(v, (np.floating, np.integer)):
            v = v.item()
        out[k] = v
    return out


def components(obj):
    """The recorded components of a relief object: [{"objects": [names], "kw": {...}}, ...]."""
    import json
    try:
        return list(json.loads(getattr(obj, COMPONENTS_PROP, "") or "[]"))
    except ValueError:
        return []


def set_components(obj, comps):
    import json
    setattr(obj, COMPONENTS_PROP, json.dumps(comps))


def describe_component(doc, comp):
    """One line for the component list: profile, height, combine and the shapes it uses."""
    kw = comp.get("kw", {})
    kind = kw.get("kind", "dome")
    if kind == "revolve":
        rp = kw.get("revolve_profile", "round")
        kind = "revolve (%s)" % (rp if isinstance(rp, str) else "drawn profile")
    elif kind == "dome" and kw.get("dome_by") == "angle":
        kind = "dome by angle"
    labels = []
    for n in comp.get("objects", []):
        o = doc.getObject(n)
        labels.append(o.Label if o is not None else "%s (deleted)" % n)
    return "%s %.2f mm, %s - %s" % (kind.capitalize(), float(kw.get("height", 0.0)), kw.get("combine", "merge"),
                                    ", ".join(labels))


def rebuild_relief(job, obj, comps):
    """Rebuild a relief from scratch by replaying *comps* in order (after editing, reordering or deleting
    components in the 3D Components editor). Components whose shapes were deleted are skipped.
    Returns (obj, skipped_count)."""
    doc = job.Document
    _need_profile(comps, "There must be at least one component (delete the relief object instead)")
    setattr(obj, GRID_PROP, "")
    kept, skipped = [], 0
    for comp in comps:
        objs = [doc.getObject(n) for n in comp.get("objects", [])]
        objs = [o for o in objs if o is not None]
        if not objs:
            skipped += 1
            continue
        create_relief(job, objs, record=False, target=obj, **comp.get("kw", {}))
        kept.append(comp)
    _need_profile(kept, "None of the components' shapes exist any more")
    set_components(obj, kept)
    return obj, skipped


def wizard_kwargs(profile, height, angle, base_height, top_at_stock, start, combine, limit, ramp_dir,
                  cell_scale=1.0, revolve_profile="round", inside_only=False):
    """3D Relief wizard values -> compute_relief / create_relief keyword arguments."""
    kind = {"dome_h": "dome", "dome_a": "dome"}.get(profile, profile)
    kw = dict(kind=kind, dome_by="angle" if profile == "dome_a" else "height", height=height,
              angle=angle, base_height=base_height, top_at_stock=top_at_stock, start=start,
              combine=combine, limit_to_stock=limit, taper_cap=height if kind == "taper" else 0.0,
              ramp_angle=ramp_dir, cell_scale=cell_scale)
    if kind == "revolve":
        kw["revolve_profile"] = revolve_profile
    if inside_only:
        kw["inside_only"] = True
    return kw


def preview_image(xs, ys, Z, size=220):
    """uint8 (size, size) greyscale height map for the dialog preview (row 0 = max Y)."""
    gx = np.linspace(xs[0], xs[-1], size)
    gy = np.linspace(ys[0], ys[-1], size)
    R = resample(xs, ys, Z, gx, gy)                      # (x, y)
    lo, hi = float(Z.min()), float(Z.max())
    scale = 255.0 / (hi - lo) if hi - lo > 1e-9 else 0.0
    return np.ascontiguousarray(((R.T[::-1] - lo) * scale).clip(0, 255).astype(np.uint8))
