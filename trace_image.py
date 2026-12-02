"""Bitmap image trace (Carbide Create Pro's Trace Image): a PNG / JPG / BMP turned into closed outline
shapes. Dark pixels (below the threshold) are the shape; outlines are traced along pixel edges, simplified
(Douglas-Peucker) and scaled to a width in mm; outlines inside outlines become holes and islands.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

import numpy as np

MAX_PIXELS = 1200


def load_gray(path, max_pixels=MAX_PIXELS):
    """Grey levels 0 (black) .. 1 (white), transparent = white, scaled down so the long side is at most
    *max_pixels*. Uses Qt's image reader (PNG, JPG, BMP, GIF, ...)."""
    from PySide import QtCore, QtGui
    img = QtGui.QImage(path)
    if img.isNull():
        raise RuntimeError("Could not read the image {}".format(path))
    if max(img.width(), img.height()) > max_pixels:
        img = img.scaled(max_pixels, max_pixels, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                         QtCore.Qt.TransformationMode.SmoothTransformation)
    img = img.convertToFormat(QtGui.QImage.Format.Format_RGBA8888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    raw = img.constBits()
    try:
        buf = bytes(raw)
    except TypeError:
        buf = raw.tobytes()
    a = np.frombuffer(buf, dtype=np.uint8)[:h * bpl].reshape(h, bpl)[:, :w * 4].reshape(h, w, 4)
    rgb = a[:, :, :3].astype(np.float32) / 255.0
    alpha = a[:, :, 3].astype(np.float32) / 255.0
    gray = rgb[:, :, 0] * 0.299 + rgb[:, :, 1] * 0.587 + rgb[:, :, 2] * 0.114
    return gray * alpha + (1.0 - alpha)


def mask_from_gray(gray, threshold=0.5, invert=False):
    m = np.asarray(gray) < float(threshold)
    return ~m if invert else m


def boundary_loops(mask):
    """Closed loops of pixel-corner points (col, row) around the True regions; the region is on the left
    when walking a loop in image coordinates with y pointing up (row flipped) - so outer loops come out
    counter-clockwise and holes clockwise once rows are flipped."""
    m = np.pad(np.asarray(mask, dtype=bool), 1)
    nxt = {}
    # directed edges with the filled pixel on the right in (col, row) coords (row down) == left with y up
    up = m[1:-1, 1:-1] & ~m[:-2, 1:-1]       # top side empty
    down = m[1:-1, 1:-1] & ~m[2:, 1:-1]
    left = m[1:-1, 1:-1] & ~m[1:-1, :-2]
    right = m[1:-1, 1:-1] & ~m[1:-1, 2:]
    for r, c in zip(*np.nonzero(up)):
        nxt.setdefault((c + 1, r), []).append((c, r))            # top edge, right -> left
    for r, c in zip(*np.nonzero(down)):
        nxt.setdefault((c, r + 1), []).append((c + 1, r + 1))    # bottom edge, left -> right
    for r, c in zip(*np.nonzero(left)):
        nxt.setdefault((c, r), []).append((c, r + 1))            # left edge, top -> bottom
    for r, c in zip(*np.nonzero(right)):
        nxt.setdefault((c + 1, r + 1), []).append((c + 1, r))    # right edge, bottom -> top
    loops = []
    while nxt:
        start = next(iter(nxt))
        loop = [start]
        cur = start
        prev_dir = None
        while True:
            outs = nxt.get(cur)
            if not outs:
                break
            if len(outs) > 1 and prev_dir is not None:
                # pinch point (diagonal pixels): keep regions apart by turning the same way every time
                def turn(p):
                    d = (p[0] - cur[0], p[1] - cur[1])
                    return prev_dir[0] * d[1] - prev_dir[1] * d[0]
                outs.sort(key=turn)
            p = outs.pop(0)
            if not outs:
                del nxt[cur]
            prev_dir = (p[0] - cur[0], p[1] - cur[1])
            cur = p
            if cur == start:
                break
            loop.append(cur)
        if len(loop) >= 4:
            loops.append(loop)
    return loops


def _dp(points, tol):
    if len(points) < 3:
        return list(points)
    pts = np.asarray(points, dtype=float)
    keep = np.zeros(len(pts), dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        a, b = pts[i], pts[j]
        d = b - a
        n = math.hypot(d[0], d[1])
        seg = pts[i + 1:j]
        if n < 1e-12:
            dist = np.hypot(seg[:, 0] - a[0], seg[:, 1] - a[1])
        else:
            dist = np.abs(d[0] * (seg[:, 1] - a[1]) - d[1] * (seg[:, 0] - a[0])) / n
        k = int(np.argmax(dist))
        if dist[k] > tol:
            keep[i + 1 + k] = True
            stack.append((i, i + 1 + k))
            stack.append((i + 1 + k, j))
    return [tuple(p) for p in pts[keep]]


def simplify_loop(loop, tol=0.8):
    """Douglas-Peucker on a closed loop (split at the point farthest from the start)."""
    if len(loop) < 5 or tol <= 0:
        return list(loop)
    p0 = np.asarray(loop[0], dtype=float)
    far = int(np.argmax([math.dist(p0, q) for q in loop]))
    a = _dp(loop[:far + 1], tol)
    b = _dp(loop[far:] + [loop[0]], tol)
    out = a[:-1] + b[:-1]
    # the split points themselves may sit in the middle of a straight side
    k = 0
    while len(out) > 3 and k < len(out):
        p, q, r = out[k - 1], out[k], out[(k + 1) % len(out)]
        cross = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        if abs(cross) / max(math.dist(p, r), 1e-12) <= tol:
            del out[k]
        else:
            k += 1
    return out if len(out) >= 3 else list(loop)


def signed_area(pts):
    return 0.5 * sum(pts[k][0] * pts[(k + 1) % len(pts)][1] - pts[(k + 1) % len(pts)][0] * pts[k][1]
                     for k in range(len(pts)))


def trace(mask, width_mm=100.0, despeckle_px=4.0, tolerance_px=0.8, origin=(0.0, 0.0)):
    """Loops in mm (x right, y up; lower-left of the image at *origin*), outer loops CCW, holes CW.
    Loops enclosing less than *despeckle_px* pixels are dropped. Returns (loops, mm_per_pixel)."""
    mask = np.asarray(mask, dtype=bool)
    h, w = mask.shape
    scale = float(width_mm) / max(w, 1)
    out = []
    for loop in boundary_loops(mask):
        pts = [(c, h - r) for c, r in loop]               # rows flipped: y up
        if abs(signed_area(pts)) < despeckle_px:
            continue
        pts = simplify_loop(pts, tolerance_px)
        if len(pts) < 3 or abs(signed_area(pts)) < 1e-9:
            continue
        out.append([(origin[0] + x * scale, origin[1] + y * scale) for x, y in pts])
    return out, scale


def make_faces(loops):
    """Part faces (holes and islands nested) from traced loops. Needs FreeCAD."""
    import FreeCAD as App
    import Part
    wires = []
    for pts in loops:
        vs = [App.Vector(x, y, 0) for x, y in pts]
        try:
            wires.append(Part.makePolygon(vs + [vs[0]]))
        except Exception:
            continue
    if not wires:
        return None
    f = Part.makeFace(wires, "Part::FaceMakerBullseye")
    return f


def make_trace_feature(doc, path, width_mm=100.0, threshold=0.5, invert=False, despeckle_px=4.0,
                       tolerance_px=0.8, origin=(0.0, 0.0)):
    """Trace an image file into a Part::Feature of faces at Z 0. Returns (feature, loop count)."""
    import os
    gray = load_gray(path)
    loops, _scale = trace(mask_from_gray(gray, threshold, invert), width_mm, despeckle_px, tolerance_px, origin)
    if not loops:
        raise RuntimeError("Nothing to trace: no dark areas at this threshold (try Invert or another "
                           "threshold)")
    shape = make_faces(loops)
    if shape is None or not shape.Faces:
        raise RuntimeError("The traced outlines did not make closed shapes")
    feat = doc.addObject("Part::Feature", "Trace")
    feat.Label = "Trace: " + os.path.basename(path)
    feat.Shape = shape
    doc.recompute()
    return feat, len(loops)
