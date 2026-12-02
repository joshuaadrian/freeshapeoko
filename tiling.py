"""Tiled machining: split posted G-code into tiles for parts bigger than the bed.

Tiles are bands along Y (long parts), bands along X (wide parts), or a grid of both. Each tile
keeps only the cutting that falls inside its rectangle (with optional overlap), shifted so the
tile starts at X0 / Y0. Between tiles you slide the board by the pitch and re-zero the tiled
axis (or axes) on the same edge, then run the next file. Pure Python, no FreeCAD needed.

Supports absolute (G90) XY-plane G-code from the FreeShapeoko GRBL post: G0/G1/G2/G3 with I/J
centre offsets. Arcs are cut into short lines so they can be clipped at band edges. Moves that
leave the band are dropped; re-entry retracts to the file's clearance height, rapids over and
plunges at the plunge feed.
"""

import math
import re

WORD = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
ARC_SEG_MM = 0.5


def plan_tiles(length_y, tile_len, overlap=0.0):
    """[(y0, y1)] bands covering 0..length_y. Pitch = tile_len - overlap."""
    if tile_len <= 0:
        raise ValueError("Tile length must be positive")
    if overlap < 0 or overlap >= tile_len:
        raise ValueError("Overlap must be at least 0 and smaller than the tile length")
    if length_y <= tile_len + 1e-9:
        return [(0.0, float(tile_len))]
    pitch = tile_len - overlap
    n = int(math.ceil((length_y - tile_len) / pitch - 1e-9)) + 1
    return [(i * pitch, i * pitch + tile_len) for i in range(n)]


def plan_grid(length_x, length_y, tile_x=None, tile_y=None, overlap=0.0, axis="Y"):
    """Tiles as [((x0, x1) or None, (y0, y1) or None)]; None = that axis is not split.
    axis: 'Y' (bands along Y), 'X' (bands along X) or 'XY' (grid, row by row from the front-left)."""
    axis = (axis or "Y").upper()
    if axis not in ("X", "Y", "XY"):
        raise ValueError("Tile axis must be X, Y or XY")
    xs = plan_tiles(length_x, tile_x, overlap) if "X" in axis else [None]
    ys = plan_tiles(length_y, tile_y, overlap) if "Y" in axis else [None]
    return [(xb, yb) for yb in ys for xb in xs]


def _split_comment(line):
    code, comment = line, ""
    i = line.find(";")
    if i >= 0:
        code, comment = line[:i], line[i:]
    code = re.sub(r"\([^)]*\)", "", code)
    return code.strip(), comment


def _words(code):
    return [(k.upper(), float(v)) for k, v in WORD.findall(code)]


def _decimals(text):
    found = [len(m) for m in re.findall(r"[XYZ]-?\d+\.(\d+)", text)]
    return max(found) if found else 4


def _arc_points(p, q, i, j, cw, seg):
    cx, cy = p[0] + i, p[1] + j
    r = math.hypot(p[0] - cx, p[1] - cy)
    a0 = math.atan2(p[1] - cy, p[0] - cx)
    a1 = math.atan2(q[1] - cy, q[0] - cx)
    if cw:
        while a1 >= a0 - 1e-12:
            a1 -= 2 * math.pi
    else:
        while a1 <= a0 + 1e-12:
            a1 += 2 * math.pi
    sweep = a1 - a0
    n = max(2, int(math.ceil(abs(sweep) * r / seg)))
    pts = []
    for k in range(1, n + 1):
        t = k / n
        a = a0 + sweep * t
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a), p[2] + (q[2] - p[2]) * t))
    pts[-1] = q
    return pts


def _clip(p, q, y0, y1, eps=1e-9, x0=None, x1=None):
    """Part of segment p->q inside y0 <= y <= y1 (and x0 <= x <= x1 when given), as (a, b) or None."""
    t0, t1 = 0.0, 1.0
    for k, lo, hi in ((1, y0, y1), (0, x0, x1)):
        if lo is None:
            continue
        d = q[k] - p[k]
        if abs(d) < eps:
            if p[k] < lo - eps or p[k] > hi + eps:
                return None
            continue
        ta, tb = (lo - p[k]) / d, (hi - p[k]) / d
        t0, t1 = max(t0, min(ta, tb)), min(t1, max(ta, tb))
        if t0 > t1 + eps:
            return None
    lerp = lambda t: tuple(p[k] + (q[k] - p[k]) * t for k in range(3))
    return lerp(t0), lerp(t1)


def split_gcode(gcode, bands, y_origin=0.0, overlap_note="", seg_mm=ARC_SEG_MM):
    """Return one G-code string per Y band. Band and y_origin values are in the file's units
    (G20 inch / G21 mm); y_origin is the Y of the band origin (usually the stock's front edge)."""
    return split_gcode_tiles(gcode, [(None, b) for b in bands], (0.0, y_origin), overlap_note, seg_mm)


def split_gcode_tiles(gcode, tiles, origin=(0.0, 0.0), overlap_note="", seg_mm=ARC_SEG_MM):
    """One G-code string per tile ((x0, x1) or None, (y0, y1) or None) from plan_grid().
    origin: (x, y) of the part's front-left corner in the file's units."""
    lines = gcode.splitlines()
    inch = any(re.match(r"^\s*(N\d+\s+)?G20\b", l) for l in lines)
    seg = seg_mm / 25.4 if inch else seg_mm
    dec = _decimals(gcode)
    numbered = sum(1 for l in lines if re.match(r"^N\d+\s", l)) > len(lines) / 2
    zs = [v for l in lines for k, v in _words(_split_comment(l)[0]) if k == "Z"]
    clear = max(zs) if zs else (0.5 if inch else 10.0)
    approach = 0.04 if inch else 1.0      # rapid down to this far above the stock top (Z0)
    fmt = lambda v: ("%." + str(dec) + "f") % (0.0 if abs(v) < 0.5 * 10 ** -dec else v)
    outs = []
    big = 1e12
    xs_all = sorted({t[0] for t in tiles if t[0] is not None})
    ys_all = sorted({t[1] for t in tiles if t[1] is not None})
    for n, (xb, yb) in enumerate(tiles):
        y0, y1 = (yb[0] + origin[1], yb[1] + origin[1]) if yb is not None else (-big, big)
        cx0, cx1 = (xb[0] + origin[0], xb[1] + origin[0]) if xb is not None else (None, None)
        sx = cx0 if xb is not None else 0.0     # shift so the tile starts at X0 / Y0
        sy = y0 if yb is not None else 0.0
        out = []
        pos = [None, None, None]      # logical (original) position
        emitted = None                # position the machine is really at (original coords)
        mode, feed, plunge_feed = 0, None, None
        emitted_feed = None

        def emit_move(g, pt, f=None):
            nonlocal emitted, emitted_feed
            words = [g]
            if emitted is None or abs(pt[0] - emitted[0]) > 1e-9:
                words.append("X" + fmt(pt[0] - sx))
            if emitted is None or abs(pt[1] - emitted[1]) > 1e-9:
                words.append("Y" + fmt(pt[1] - sy))
            if emitted is None or abs(pt[2] - emitted[2]) > 1e-9:
                words.append("Z" + fmt(pt[2]))
            if g == "G1" and f is not None and f != emitted_feed:
                words.append("F" + ("%.1f" % f if not inch else "%.2f" % f))
                emitted_feed = f
            if len(words) > 1:
                out.append(" ".join(words))
            emitted = tuple(pt)

        def retract():
            if emitted is not None and emitted[2] < clear - 1e-9:
                emit_move("G0", (emitted[0], emitted[1], clear))

        def cut_to(a, b, f):
            """Feed move a->b (both inside the band); reposition first if needed."""
            if emitted is None or max(abs(a[k] - emitted[k]) for k in range(3)) > 1e-6:
                if emitted is not None:
                    retract()
                    emit_move("G0", (a[0], a[1], clear))
                else:
                    out.append("G0 Z" + fmt(clear))
                    emit_move("G0", (a[0], a[1], clear))
                if a[2] > 0:
                    emit_move("G0", a)
                else:
                    emit_move("G0", (a[0], a[1], min(clear, max(a[2], 0.0) + approach)))
                    emit_move("G1", a, plunge_feed or (feed / 2 if feed else None))
            emit_move("G1", b, f)

        unit = "in" if inch else "mm"
        where, steps = [], []
        if xb is not None:
            where.append("X %s to %s" % (fmt(xb[0]), fmt(xb[1])))
            pitch = xs_all[1][0] - xs_all[0][0] if len(xs_all) > 1 else 0.0
            steps.append("set X zero on the part's X %s line (slide the board %s %s left, -X, per "
                         "column)" % (fmt(xb[0]), fmt(pitch), unit))
        if yb is not None:
            where.append("Y %s to %s" % (fmt(yb[0]), fmt(yb[1])))
            pitch = ys_all[1][0] - ys_all[0][0] if len(ys_all) > 1 else 0.0
            steps.append("set Y zero on the part's Y %s line (slide the board %s %s toward the "
                         "front, -Y, per row)" % (fmt(yb[0]), fmt(pitch), unit))
        out.append("; Tile %d of %d: %s of the part%s" % (n + 1, len(tiles), ", ".join(where), overlap_note))
        out.append("; Before this tile: " + "; ".join(steps) + "; keep Z zero" +
                   ("" if xb is not None else " and X zero") + ("" if yb is not None else " and Y zero"))
        for raw in lines:
            line = re.sub(r"^N\d+\s*", "", raw.strip())
            code, comment = _split_comment(line)
            words = _words(code)
            gs = [int(v) for k, v in words if k == "G"]
            if 91 in gs:
                raise ValueError("Tiling needs absolute coordinates (G90); found G91")
            ms = [int(v) for k, v in words if k == "M"]
            has_xyz = any(k in "XYZ" for k, _ in words)
            for g in gs:
                if g in (0, 1, 2, 3):
                    mode = g
            fwords = [v for k, v in words if k == "F"]
            if not has_xyz:
                if fwords:
                    feed = fwords[-1]
                if ms and any(m in (0, 1, 2, 5, 6, 30) for m in ms):
                    retract()
                if not words and not comment:
                    continue
                if any(g in (0, 1, 2, 3) for g in gs) and not ms and not comment and len(words) == len(gs):
                    continue
                out.append(line)
                if ms and 6 in ms:
                    emitted_feed = None
                continue
            if any(k == "R" for k, _ in words):
                raise ValueError("Tiling does not support R-format arcs")
            new = list(pos)
            ij = {"I": 0.0, "J": 0.0}
            for k, v in words:
                if k in "XYZ":
                    new["XYZ".index(k)] = v
                elif k in "IJ":
                    ij[k] = v
            if fwords:
                feed = fwords[-1]
            if None in pos or None in new:
                pos = new
                continue
            p, q = tuple(pos), tuple(new)
            pos = new
            if mode == 0:
                same_xy = abs(p[0] - q[0]) < 1e-9 and abs(p[1] - q[1]) < 1e-9
                if same_xy and emitted is not None and q[2] > emitted[2] and \
                        abs(emitted[0] - q[0]) < 1e-9 and abs(emitted[1] - q[1]) < 1e-9:
                    emit_move("G0", q)                      # raising in place is always safe
                elif emitted is not None and max(abs(p[k] - emitted[k]) for k in range(3)) < 1e-6 \
                        and y0 - 1e-9 <= q[1] <= y1 + 1e-9 and y0 - 1e-9 <= p[1] <= y1 + 1e-9 \
                        and (cx0 is None or (cx0 - 1e-9 <= min(p[0], q[0]) and max(p[0], q[0]) <= cx1 + 1e-9)):
                    emit_move("G0", q)
                continue
            if abs(p[0] - q[0]) < 1e-12 and abs(p[1] - q[1]) < 1e-12 and q[2] != p[2]:
                if fwords:
                    plunge_feed = fwords[-1] if q[2] < p[2] else plunge_feed
            pts = _arc_points(p, q, ij["I"], ij["J"], mode == 2, seg) if mode in (2, 3) else [q]
            a = p
            for b in pts:
                c = _clip(a, b, y0, y1, x0=cx0, x1=cx1)
                if c is not None:
                    cut_to(c[0], c[1], feed)
                a = b
        if numbered:
            k = 0
            for i, l in enumerate(out):
                k += 10
                out[i] = "N%d %s" % (k, l)
        outs.append("\n".join(out) + "\n")
    return outs


def tile_file_names(base_path, count):
    import os
    root, ext = os.path.splitext(base_path)
    return ["%s_tile%dof%d%s" % (root, i + 1, count, ext or ".nc") for i in range(count)]


# --- FreeCAD side (lazy imports) ---

def posted_gcode(job, settings=None):
    """Post `job` with the saved Post Settings and return the G-code text."""
    from Path.Post.Processor import PostProcessorFactory
    import post_settings
    if not getattr(job, "PostProcessor", ""):
        job.PostProcessor = "freeshapeoko_grbl"
    post_settings.apply_to_job(job, settings or post_settings.load())
    data = PostProcessorFactory.get_post_processor(job, job.PostProcessor).export()
    return "".join(g for _sp, g in data)


def tile_job(job, tile_len_mm, overlap_mm, base_path, settings=None, axis="Y", tile_x_mm=None):
    """Post `job`, split into tiles (axis 'Y', 'X' or 'XY') and write one file per tile.
    tile_len_mm is the Y tile length (or the X one for axis 'X'); tile_x_mm the X tile length
    for a grid. Returns the written paths."""
    import post_settings
    settings = settings or post_settings.load()
    gcode = posted_gcode(job, settings)
    imperial = post_settings.job_is_imperial(job)
    k = 1 / 25.4 if imperial else 1.0
    bb = job.Stock.Shape.BoundBox
    axis = (axis or "Y").upper()
    tx = (tile_x_mm if axis == "XY" else tile_len_mm) if "X" in axis else None
    ty = tile_len_mm if "Y" in axis else None
    tiles = plan_grid(bb.XLength * k, bb.YLength * k, tx * k if tx else None, ty * k if ty else None,
                      overlap_mm * k, axis)
    note = (", overlap %.3g %s" % (overlap_mm * k, "in" if imperial else "mm")) if overlap_mm > 0 else ""
    parts = split_gcode_tiles(gcode, tiles, (bb.XMin * k, bb.YMin * k), overlap_note=note)
    paths = tile_file_names(base_path, len(parts))
    for path, text in zip(paths, parts):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return paths
