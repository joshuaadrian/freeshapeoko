"""Synthetic Carbide Create projects for tests (same structure as real V6 files, invented geometry)."""
import json
import sqlite3
import zlib

K = 0.5522847498


def _curve(cid, pts, ctrl=None, layer="DEFAULT"):
    """pts: list of (x, y); ctrl: {i: (c1, c2)} for Bezier segments ending at point i. Adds the trailing
    type-4 marker point like Carbide Create does."""
    n = len(pts)
    c1, c2, types = [], [], []
    for i, p in enumerate(pts):
        types.append(0 if i == 0 else 3)
        if ctrl and i in ctrl:
            c1.append(list(ctrl[i][0]))
            c2.append(list(ctrl[i][1]))
        else:
            c1.append(list(p))
            c2.append(list(p))
    last = [pts[0][0], pts[0][1] - 100.0]               # marker point, not geometry
    pts = [list(p) for p in pts] + [last]
    c1.append(last)
    c2.append(last)
    types.append(4)
    return {"behavior": 0, "cp1": c1, "cp2": c2, "geometryType": "path", "group_id": [], "id": cid,
            "layer": {"name": layer, "visible": True, "locked": False}, "point_type": types, "points": pts,
            "position": [0, 0], "smooth": [1] * len(pts)}


def circle(cid, cx, cy, r):
    k = K * r
    pts = [(cx + r, cy), (cx, cy - r), (cx - r, cy), (cx, cy + r), (cx + r, cy), (cx + r, cy)]
    ctrl = {1: ((cx + r, cy - k), (cx + k, cy - r)), 2: ((cx - k, cy - r), (cx - r, cy - k)),
            3: ((cx - r, cy + k), (cx - k, cy + r)), 4: ((cx + k, cy + r), (cx + r, cy + k))}
    return _curve(cid, pts, ctrl)


def rect(cid, x0, y0, x1, y1):
    return _curve(cid, [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])


def open_line(cid, x0, y0, x1, y1):
    return _curve(cid, [(x0, y0), (x1, y1)])


def toolpath(name, ids, kind="contour", depth=3.0, tool=201, offset=0, **extra):
    tp = {"automatic_parameters": True, "elements": [{"tab_index": [], "tab_u": [], "uuid": i} for i in ids],
          "enabled": True, "end_depth": depth, "name": name, "speeds": {"feedrate": 1800, "plungerate": 300,
                                                                       "rpm": 18000},
          "start_depth": 0, "stepdown": 1.5, "stepover": 3, "tolerance": 0.01,
          "tool": {"angle": 0, "diameter": 6.35, "model": str(tool), "name": "", "number": tool, "type": 0},
          "uuid": "{tp-" + name + "}"}
    if kind == "contour":
        tp.update({"ofset_dir": offset, "tab_height": 3, "tab_width": 12})
    else:
        tp["type"] = kind + "_toolpath"
    tp.update(extra)
    return tp


def project(curves=None, toolpaths=None, width=200.0, height=150.0, thickness=12.7):
    curves = curves if curves is not None else [
        rect("{r1}", 20, 20, 120, 100), circle("{c1}", 60, 60, 10), circle("{c2}", 150, 75, 15)]
    tps = toolpaths if toolpaths is not None else [
        toolpath("Hole", ["{c1}"], offset=-1, depth=12.7), toolpath("Outside", ["{r1}"], offset=1, depth=12.7),
        toolpath("Pocket C2", ["{c2}"], kind="pocket", depth=4.0, tool=102)]
    return {"CURVE_OBJECTS": curves, "TEXT_OBJECTS": [],
            "DOCUMENT_VALUES": {"WIDTH": width, "HEIGHT": height, "THICKNESS": thickness,
                                "MACHINE": "Shapeoko 4", "MATERIAL": "Softwood caf\u00e9", "RETRACT": 6.35,
                                "DISPLAYMM": True, "ZERO_X": 0, "ZERO_Y": 0, "ZERO_Z": -thickness,
                                "build_num": 623, "version": 1},
            "REQUIRES_PRO": False, "TOOLPATH_GROUP_OBJECTS": [{"name": "Group 1", "enabled": True,
                                                               "TOOLPATH_OBJECTS": tps}],
            "active_layer": "", "layers": [{"name": "DEFAULT"}]}


def write_json(path, data):
    """V6 layout: JSON, then a binary preview blob (which breaks a plain json.load)."""
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    with open(path, "wb") as f:
        f.write(body + b"\r\n\r\n\r\n\r\nMODELV1\r\n\r\n\r\n\r\nx\x01E\x87\xa1\x11\x00 \x0c\xc4\x9e\x83Y\xf0L\xc0\x1a")


def write_sqlite(path, data):
    """V7-style: SQLite with zlib-compressed JSON rows (sqlar convention; layout is a best guess)."""
    con = sqlite3.connect(path)
    con.execute("create table items(id integer primary key, type text, data blob, sz int)")
    con.execute("create table sqlar(name text primary key, mode int, mtime int, sz int, data blob)")
    raw = json.dumps({"document": data["DOCUMENT_VALUES"]}).encode()
    con.execute("insert into items(type, data, sz) values (?,?,?)", ("document", zlib.compress(raw), len(raw)))
    for i, c in enumerate(data["CURVE_OBJECTS"]):
        raw = json.dumps(c).encode()
        con.execute("insert into items(type, data, sz) values (?,?,?)", ("curve", zlib.compress(raw), len(raw)))
    for tg in data["TOOLPATH_GROUP_OBJECTS"]:
        for tp in tg["TOOLPATH_OBJECTS"]:
            raw = json.dumps(tp).encode()
            con.execute("insert into sqlar values (?,?,?,?,?)", ("toolpath/" + tp["name"], 33188, 0, len(raw),
                                                                 zlib.compress(raw)))
    con.execute("insert into items(type, data, sz) values ('model', ?, 4)", (b"\x00\x01\x02\x03",))
    con.commit()
    con.close()
