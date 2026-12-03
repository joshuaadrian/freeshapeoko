"""Reader for Carbide Create project files (.c2d). Pure Python, no FreeCAD needed.

Two on-disk formats exist (the format is not documented by Carbide 3D; this is reverse engineered):

* Carbide Create up to V6 - a JSON document followed by a binary 3D preview blob ("MODELV1 ...").
  Verified against real files: ``CURVE_OBJECTS`` (vectors), ``TOOLPATH_GROUP_OBJECTS`` (toolpaths),
  ``DOCUMENT_VALUES`` (stock size, machine, material), ``TEXT_OBJECTS``.
* Carbide Create V7+ - a SQLite database whose rows hold zlib-compressed JSON (the "sqlar" convention).
  Read on a best-effort basis (the JSON is searched for the same vector / toolpath / document
  structures); NOT verified against a real V7 file.

Vectors: ``points[i]`` with Bezier handles ``cp1[i]`` and ``cp2[i]`` and ``point_type[i]``:
0 = start of a sub-path, 3 = cubic Bezier from the previous point to this one (controls cp1[i], cp2[i];
equal to the end points = a straight line), 4 = trailing marker point that is not part of the shape.
A sub-path is closed when it ends where it began. Units are millimetres, origin lower-left of the stock.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import math
import os
import sqlite3
import zlib

EPS = 1e-6


class C2DError(Exception):
    pass


# --------------------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------------------

def _json_prefix(raw):
    """Parse the JSON at the start of *raw* (bytes), ignoring the binary blob that follows."""
    text = raw.decode("latin-1") if isinstance(raw, bytes) else raw
    text = text.lstrip("\ufeff \t\r\n")
    try:
        obj, _end = json.JSONDecoder().raw_decode(text)
    except ValueError as e:
        raise C2DError("not a Carbide Create file (JSON could not be read: {})".format(e))
    return obj


def _fix_mojibake(s):
    """Names were decoded as latin-1 above; the file is UTF-8."""
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeError, AttributeError):
        return s


def _fix_strings(o):
    if isinstance(o, dict):
        return {k: _fix_strings(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_fix_strings(v) for v in o]
    if isinstance(o, str):
        return _fix_mojibake(o)
    return o


def _sqlar_value(data, sz):
    if data is None:
        return None
    if isinstance(data, str):
        data = data.encode("latin-1")
    if sz is None or sz == len(data):
        return bytes(data)
    try:
        return zlib.decompress(data)
    except zlib.error:
        return None


def _walk(o):
    yield o
    if isinstance(o, dict):
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _load_sqlite(path):
    con = sqlite3.connect("file:{}?mode=ro".format(path), uri=True)
    try:
        docs = []
        tables = [r[0] for r in con.execute("select name from sqlite_master where type='table'")]
        for t in tables:
            cols = [r[1] for r in con.execute('pragma table_info("{}")'.format(t))]
            if "data" not in cols:
                continue
            pick = [c for c in ("name", "type") if c in cols]
            q = "select {} data{} from \"{}\"".format("".join(c + ", " for c in pick),
                                                      ", sz" if "sz" in cols else "", t)
            for row in con.execute(q):
                label = row[0] if pick else t
                data = row[len(pick)]
                sz = row[len(pick) + 1] if "sz" in cols else None
                blob = _sqlar_value(data, sz)
                if not blob or blob[:1] not in (b"{", b"["):
                    continue
                try:
                    docs.append((str(label), json.loads(blob.decode("utf-8", "replace"))))
                except ValueError:
                    continue
    finally:
        con.close()
    if not docs:
        raise C2DError("no readable project data in this SQLite file (Carbide Create V7 layout not recognised)")
    out = {"CURVE_OBJECTS": [], "TEXT_OBJECTS": [], "TOOLPATH_GROUP_OBJECTS": [], "DOCUMENT_VALUES": {}}
    toolpaths = []
    for _label, doc in docs:
        for node in _walk(doc):
            if not isinstance(node, dict):
                continue
            if "points" in node and "point_type" in node:
                out["CURVE_OBJECTS"].append(node)
            elif "start_depth" in node and "end_depth" in node and "tool" in node:
                toolpaths.append(node)
            elif ("WIDTH" in node or "THICKNESS" in node) and not out["DOCUMENT_VALUES"]:
                out["DOCUMENT_VALUES"] = node
    seen, uniq = set(), []
    for c in out["CURVE_OBJECTS"]:
        key = c.get("id") or id(c)
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    out["CURVE_OBJECTS"] = uniq
    seen, tps = set(), []
    for t in toolpaths:
        key = t.get("uuid") or id(t)
        if key not in seen:
            seen.add(key)
            tps.append(t)
    out["TOOLPATH_GROUP_OBJECTS"] = [{"name": "Toolpaths", "TOOLPATH_OBJECTS": tps}] if tps else []
    return out


def load(path):
    """Read a .c2d file. Returns the project dict (keys as in the file) with a ``format`` entry
    ("json" or "sqlite")."""
    with open(path, "rb") as f:
        head = f.read(16)
        f.seek(0)
        raw = f.read()
    if head.startswith(b"SQLite format 3"):
        data = _load_sqlite(path)
        data["format"] = "sqlite"
    else:
        data = _fix_strings(_json_prefix(raw))
        if not isinstance(data, dict) or "CURVE_OBJECTS" not in data and "DOCUMENT_VALUES" not in data:
            raise C2DError("not a Carbide Create project (no vectors or document values)")
        data["format"] = "json"
    data.setdefault("CURVE_OBJECTS", [])
    data.setdefault("TEXT_OBJECTS", [])
    data.setdefault("TOOLPATH_GROUP_OBJECTS", [])
    data.setdefault("DOCUMENT_VALUES", {})
    return data


# --------------------------------------------------------------------------------------
# Document
# --------------------------------------------------------------------------------------

def document_info(data):
    """Stock and setup values in millimetres."""
    v = data.get("DOCUMENT_VALUES") or {}
    return {
        "width": float(v.get("WIDTH", 0) or 0),
        "height": float(v.get("HEIGHT", 0) or 0),
        "thickness": float(v.get("THICKNESS", 0) or 0),
        "machine": str(v.get("MACHINE", "") or ""),
        "material": str(v.get("MATERIAL", "") or ""),
        "retract": float(v.get("RETRACT", 0) or 0),
        "imperial": not bool(v.get("DISPLAYMM", False)),
        "zero_x": float(v.get("ZERO_X", 0) or 0),
        "zero_y": float(v.get("ZERO_Y", 0) or 0),
        "zero_z": float(v.get("ZERO_Z", 0) or 0),
        "build": v.get("build_num"),
    }


# --------------------------------------------------------------------------------------
# Vectors
# --------------------------------------------------------------------------------------

def _pt(v):
    return (float(v[0]), float(v[1]))


def _same(a, b, eps=1e-5):
    return abs(a[0] - b[0]) < eps and abs(a[1] - b[1]) < eps


def curve_subpaths(curve):
    """Sub-paths of one vector object: [{"start": (x, y), "segments": [("L", p) | ("C", c1, c2, p)],
    "closed": bool}]. The vector's own ``position`` offset is applied."""
    pts = curve.get("points") or []
    c1s = curve.get("cp1") or pts
    c2s = curve.get("cp2") or pts
    types = curve.get("point_type") or [0] + [3] * (len(pts) - 1)
    ox, oy = _pt(curve.get("position") or (0, 0))

    def off(p):
        return (p[0] + ox, p[1] + oy)

    out, cur = [], None
    for i, raw in enumerate(pts):
        t = types[i] if i < len(types) else 3
        p = off(_pt(raw))
        if t == 4:
            break
        if t == 0 or cur is None:
            if cur is not None and cur["segments"]:
                out.append(cur)
            cur = {"start": p, "segments": [], "closed": False}
            continue
        prev = cur["segments"][-1][-1] if cur["segments"] else cur["start"]
        if _same(prev, p):
            continue                                   # zero-length segment
        a, b = off(_pt(c1s[i])), off(_pt(c2s[i]))
        # handles sitting on the end points (either one) make a straight line, as in real files
        if t == 3 and not ((_same(a, prev) or _same(a, p)) and (_same(b, prev) or _same(b, p))):
            cur["segments"].append(("C", a, b, p))
        else:
            cur["segments"].append(("L", p))
    if cur is not None and cur["segments"]:
        out.append(cur)
    for sp in out:
        end = sp["segments"][-1][-1]
        sp["closed"] = len(sp["segments"]) >= 2 and _same(end, sp["start"])
    return out


def bezier_point(p0, c1, c2, p3, t):
    u = 1.0 - t
    return (u ** 3 * p0[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * p3[0],
            u ** 3 * p0[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * p3[1])


def subpath_polyline(sp, steps=16):
    """Sampled points of a sub-path (for bounds, area, tests)."""
    pts = [sp["start"]]
    for seg in sp["segments"]:
        prev = pts[-1]
        if seg[0] == "L":
            pts.append(seg[1])
        else:
            _k, a, b, p = seg
            pts.extend(bezier_point(prev, a, b, p, k / steps) for k in range(1, steps + 1))
    return pts


def point_at_fraction(pts, f):
    """Point a fraction *f* (0-1) of the way along the polyline *pts* by length, wrapping around for f outside 0-1."""
    f = f % 1.0 if (f < 0 or f > 1) else f
    seg = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
    total = sum(seg)
    if total <= 0:
        return pts[0]
    t = f * total
    for a, b, n in zip(pts, pts[1:], seg):
        if t <= n:
            k = 0.0 if n <= 0 else t / n
            return (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)
        t -= n
    return pts[-1]


def tab_points(vec, element, steps=24):
    """XY of each tab Carbide Create put on one shape of a contour toolpath: ``tab_u`` is the fraction of the
    sub-path's length from its start point (``tab_index`` picks the sub-path). Checked on a real file, where the
    tabs of 21 copies of an outline land at the same relative spots (bottom and top centre). [(x, y), ...]"""
    out = []
    us = element.get("tab_u") or []
    idx = element.get("tab_index") or []
    subs = vec["subpaths"]
    seen = set()
    for k, u in enumerate(us):
        i = int(idx[k]) if k < len(idx) else 0
        if not 0 <= i < len(subs) or (i, round(float(u), 6)) in seen:    # a repeated entry is one tab
            continue
        seen.add((i, round(float(u), 6)))
        out.append(point_at_fraction(subpath_polyline(subs[i], steps), float(u)))
    return out


def polygon_area(pts):
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                     for i in range(len(pts)))


def vectors(data):
    """[{"id", "layer", "subpaths", "closed", "bounds"}] for every vector in the project."""
    out = []
    for c in data.get("CURVE_OBJECTS", []):
        sps = curve_subpaths(c)
        if not sps:
            continue
        xs, ys = [], []
        for sp in sps:
            for x, y in subpath_polyline(sp, 8):
                xs.append(x)
                ys.append(y)
        out.append({"id": c.get("id", ""), "layer": (c.get("layer") or {}).get("name", ""),
                    "subpaths": sps, "closed": all(sp["closed"] for sp in sps),
                    "bounds": (min(xs), min(ys), max(xs), max(ys))})
    return out


# --------------------------------------------------------------------------------------
# Toolpaths
# --------------------------------------------------------------------------------------

def toolpaths(data):
    """Flat list of toolpath dicts, each with its group name added as ``group``."""
    out = []
    for g in data.get("TOOLPATH_GROUP_OBJECTS", []):
        for tp in g.get("TOOLPATH_OBJECTS", []):
            tp = dict(tp)
            tp["group"] = g.get("name", "")
            out.append(tp)
    return out


def toolpath_kind(tp):
    """'contour' | 'pocket' | 'drill' | 'vcarve' | 'engrave' | 'unknown'. Contours carry no ``type`` key
    in files seen so far; they are recognised by their offset direction / tab settings."""
    t = str(tp.get("type", "")).lower()
    for key, kind in (("pocket", "pocket"), ("drill", "drill"), ("vcarve", "vcarve"), ("v_carve", "vcarve"),
                      ("engrave", "engrave"), ("contour", "contour"), ("profile", "contour")):
        if key in t:
            return kind
    if t:
        return "unknown"
    if "ofset_dir" in tp or "offset_dir" in tp or "tab_height" in tp:
        return "contour"
    return "unknown"


def contour_side(tp):
    """'Inside', 'Outside' or 'On' from the offset direction (-1 inside, 1 outside, 0 on the line)."""
    d = tp.get("ofset_dir", tp.get("offset_dir", 0))
    try:
        d = int(d)
    except (TypeError, ValueError):
        d = 0
    return "Inside" if d < 0 else ("Outside" if d > 0 else "On")


def toolpath_info(tp):
    sp = tp.get("speeds") or {}
    tool = tp.get("tool") or {}
    return {
        "name": tp.get("name", ""),
        "kind": toolpath_kind(tp),
        "side": contour_side(tp) if toolpath_kind(tp) == "contour" else "",
        "enabled": bool(tp.get("enabled", True)),
        "start_depth": float(tp.get("start_depth", 0) or 0),
        "end_depth": abs(float(tp.get("end_depth", 0) or 0)),
        "stepdown": float(tp.get("stepdown", 0) or 0),
        "stepover": float(tp.get("stepover", 0) or 0),
        "tool_number": int(tool.get("number", 0) or 0),
        "tool_model": str(tool.get("model", "") or ""),
        "tool_diameter": float(tool.get("diameter", 0) or 0),
        "tool_angle": float(tool.get("angle", 0) or 0),
        "tool_type": tool.get("type"),
        "feed": float(sp.get("feedrate", 0) or 0),
        "plunge": float(sp.get("plungerate", 0) or 0),
        "rpm": float(sp.get("rpm", 0) or 0),
        "tabs": any(e.get("tab_u") for e in tp.get("elements", [])),
        "tab_width": float(tp.get("tab_width", 0) or 0),
        "tab_height": float(tp.get("tab_height", 0) or 0),
        "elements": {e.get("uuid"): e for e in tp.get("elements", []) if e.get("uuid")},
        "element_ids": [e.get("uuid") for e in tp.get("elements", []) if e.get("uuid")],
    }


def summary(data):
    """Short plain-text description of what the file contains."""
    d = document_info(data)
    vs = vectors(data)
    tps = [toolpath_info(t) for t in toolpaths(data)]
    lines = ["Stock %.1f x %.1f x %.1f mm, %s, %s" % (d["width"], d["height"], d["thickness"],
                                                      d["machine"] or "unknown machine",
                                                      d["material"] or "no material"),
             "%d vector(s) (%d closed), %d text object(s), %d toolpath(s)" % (
                 len(vs), sum(1 for v in vs if v["closed"]), len(data.get("TEXT_OBJECTS", [])), len(tps))]
    for t in tps:
        lines.append("  %s: %s%s, T%s, depth %.2f mm, %d shape(s)%s" % (
            t["name"] or "(unnamed)", t["kind"], " " + t["side"].lower() if t["side"] else "", t["tool_number"],
            t["end_depth"], len(t["element_ids"]), ", tabs" if t["tabs"] else ""))
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        print(os.path.basename(p))
        print(summary(load(p)))
