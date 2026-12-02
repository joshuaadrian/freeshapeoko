"""Printable setup sheet for a job: stock, work zero, material, and per toolpath the bit, feeds, depths and
estimated time, plus the bit change order - one self-contained HTML page (print it or save as PDF from the
browser; the command can also write a PDF directly with Qt).

collect(job) needs FreeCAD; render_html(info) is plain python.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import datetime
import html
import os

MM_PER_IN = 25.4


def _mm(q, default=0.0):
    try:
        return float(q.getValueAs("mm"))
    except Exception:
        try:
            return float(q)
        except Exception:
            return default


def _speed(q):
    """Feed rate quantity -> mm/min."""
    try:
        return float(q.getValueAs("mm/min"))
    except Exception:
        try:
            return float(q.Value) * 60.0 if hasattr(q, "Value") else float(q)
        except Exception:
            return 0.0


def zero_description(box, tol=0.01):
    """Where X0 Y0 Z0 is on the stock, in words."""
    def where(v, lo, hi, names):
        if abs(v - lo) < tol:
            return names[0]
        if abs(v - hi) < tol:
            return names[2]
        if abs(v - (lo + hi) / 2) < tol:
            return names[1]
        return None
    x = where(0.0, box.XMin, box.XMax, ("left", "centre", "right"))
    y = where(0.0, box.YMin, box.YMax, ("front", "centre", "back"))
    z = where(0.0, box.ZMin, box.ZMax, ("bottom (spoilboard)", "middle", "top of the stock"))
    if x and y:
        xy = "centre of the stock" if (x, y) == ("centre", "centre") else "{}-{} corner".format(y, x)
    else:
        xy = "X {:.2f}, Y {:.2f} from the stock's front-left corner".format(-box.XMin, -box.YMin)
    return "{}; Z0 at the {}".format(xy, z or "Z {:.2f} above the stock bottom".format(-box.ZMin))


def _op_kind(op):
    mod = (getattr(getattr(op, "Proxy", None), "__module__", "") or "").split(".")[-1]
    if hasattr(op, "BoneBlacklist"):
        return "Dogbones"
    if hasattr(op, "Positions") and hasattr(op, "Width"):
        return "Tabs"
    return mod or op.TypeId.split("::")[-1]


def collect(job, rapid_mm_min=None, tool_change_s=None, spinup_s=None):
    """Everything the sheet shows, as plain data (mm, mm/min, seconds)."""
    import cam_ops
    import simulation
    rapid0, change0, spin0 = simulation.load_settings()
    rapid = rapid_mm_min or rapid0
    change = change0 if tool_change_s is None else tool_change_s
    spin = spin0 if spinup_s is None else spinup_s
    box = job.Stock.Shape.BoundBox
    group = [o for o in job.Operations.Group if cam_ops.operation_is_usable(o)]
    shadowed = cam_ops.shadowed_ops(group)
    ops, changes, pos, last_tool = [], [], (0.0, 0.0, box.ZMax + 10.0), None
    for op in group:
        if op.Name in shadowed or not getattr(op, "Active", True) or not op.Path.Commands:
            continue
        tc = cam_ops.tool_controller_of(op)
        tool = getattr(tc, "Tool", None)
        feed = _speed(getattr(tc, "HorizFeed", 0))
        moves, pos = simulation.moves_from_commands(op.Path.Commands, pos, default_feed=feed or 1000.0)
        cut_z = [z for m in moves if not m.rapid for z in (m.p0[2], m.p1[2])]
        num = int(getattr(tc, "ToolNumber", 0) or 0)
        name = str(getattr(tool, "Label", "") or getattr(tc, "Label", ""))
        rec = {
            "label": op.Label, "kind": _op_kind(op), "tool_number": num, "tool": name,
            "diameter": _mm(getattr(tool, "Diameter", 0.0)), "rpm": float(getattr(tc, "SpindleSpeed", 0) or 0),
            "feed": feed, "plunge": _speed(getattr(tc, "VertFeed", 0)),
            "top": max(cut_z) if cut_z else 0.0, "bottom": min(cut_z) if cut_z else 0.0,
            "seconds": simulation.estimate_seconds(moves, rapid),
            "side": int(getattr(op, "FreeShapeokoSide", 0) or 0), "comment": str(getattr(op, "Comment", "") or ""),
        }
        key = (num, name)
        if key != last_tool:
            changes.append({"step": len(changes) + 1, "tool_number": num, "tool": name,
                            "diameter": rec["diameter"], "first_op": op.Label, "ops": []})
            last_tool = key
        changes[-1]["ops"].append(op.Label)
        ops.append(rec)
    cutting = sum(o["seconds"] for o in ops)
    overhead = len(changes) * spin + max(0, len(changes) - 1) * change
    try:
        import feeds_speeds
        material = str(getattr(job, feeds_speeds.PROP_MATERIAL, "") or "")
    except Exception:
        material = ""
    doc = job.Document
    return {
        "job": job.Label, "document": doc.Label, "file": getattr(doc, "FileName", "") or "",
        "date": datetime.date.today().isoformat(), "material": material,
        "stock": {"x": box.XLength, "y": box.YLength, "z": box.ZLength},
        "stock_box": (box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax),
        "zero": zero_description(box), "ops": ops, "changes": changes,
        "cutting_s": cutting, "overhead_s": overhead, "total_s": cutting + overhead,
        "rapid": rapid, "tool_change_s": change, "spinup_s": spin,
        "deepest": min([o["bottom"] for o in ops] or [0.0]),
    }


def _fmt_len(mm, units):
    return "{:.3f} in".format(mm / MM_PER_IN) if units == "in" else "{:.2f} mm".format(mm)


def _fmt_feed(mm_min, units):
    return "{:.1f} in/min".format(mm_min / MM_PER_IN) if units == "in" else "{:.0f} mm/min".format(mm_min)


def render_html(info, units="mm"):
    """The sheet as one HTML page (inline CSS, no external files)."""
    import simulation
    e = html.escape
    L = lambda v: _fmt_len(v, units)  # noqa: E731
    F = lambda v: _fmt_feed(v, units)  # noqa: E731
    st = info["stock"]
    rows = []
    for i, o in enumerate(info["ops"], 1):
        rows.append("<tr><td>{}</td><td>{}{}</td><td>{}</td><td>T{} {} ({})</td><td>{}</td><td>{} / {}</td>"
                    "<td>{} to {}</td><td>{}</td></tr>".format(
                        i, e(o["label"]), " <span class='side'>side {}</span>".format(o["side"]) if o["side"] else "",
                        e(o["kind"]), o["tool_number"], e(o["tool"]), L(o["diameter"]),
                        "{:.0f}".format(o["rpm"]) if o["rpm"] else "-", F(o["feed"]), F(o["plunge"]),
                        L(o["top"]), L(o["bottom"]), simulation.format_duration(o["seconds"])))
    changes = []
    for c in info["changes"]:
        changes.append("<li><b>T{} {}</b> ({}) - {}</li>".format(c["tool_number"], e(c["tool"]), L(c["diameter"]),
                                                                  e(", ".join(c["ops"]))))
    check = ["Stock {} x {} x {} clamped, nothing in the toolpaths' way".format(L(st["x"]), L(st["y"]), L(st["z"])),
             "Zero set: " + info["zero"],
             "First bit: " + (("T{} {}".format(info["changes"][0]["tool_number"], info["changes"][0]["tool"]))
                              if info["changes"] else "-"),
             "Deepest cut {} - spoilboard OK".format(L(info["deepest"])),
             "Dust collection on, eye and ear protection"]
    css = ("body{font-family:sans-serif;margin:16px;color:#222}h1{margin:0 0 4px}table{border-collapse:collapse;"
           "width:100%;margin:8px 0}td,th{border:1px solid #999;padding:4px 6px;text-align:left;font-size:90%}"
           "th{background:#eee}.meta td{border:none;padding:2px 8px 2px 0}.side{background:#dde2f8;padding:0 4px;"
           "border-radius:3px;font-size:85%}ul.check li{list-style:'\\2610  '}@media print{body{margin:0}"
           "a{color:inherit}}")
    return """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Setup sheet - {job}</title><style>{css}</style></head>
<body>
<h1>Setup sheet: {job}</h1>
<table class="meta">
<tr><td><b>Document</b></td><td>{doc}</td><td><b>Date</b></td><td>{date}</td></tr>
<tr><td><b>Stock</b></td><td>{sx} x {sy} x {sz}</td><td><b>Material</b></td><td>{mat}</td></tr>
<tr><td><b>Work zero</b></td><td colspan="3">{zero}</td></tr>
<tr><td><b>Estimated time</b></td><td colspan="3">{total} ({cut} cutting + {over} bit changes / spin-up;
rapids at {rapid})</td></tr>
</table>
<h2>Toolpaths (in run order)</h2>
<table><tr><th>#</th><th>Toolpath</th><th>Type</th><th>Bit</th><th>RPM</th><th>Feed / plunge</th><th>Depth</th>
<th>Time</th></tr>
{rows}
</table>
<h2>Bit changes ({n})</h2>
<ol>{changes}</ol>
<h2>Before you start</h2>
<ul class="check">{check}</ul>
<p style="font-size:80%;color:#666">FreeShapeoko setup sheet. Times are estimates from feeds and rapids
(acceleration not counted).</p>
</body></html>
""".format(job=e(info["job"]), css=css, doc=e(info["document"]), date=e(info["date"]), sx=L(st["x"]),
           sy=L(st["y"]), sz=L(st["z"]), mat=e(info["material"] or "-"), zero=e(info["zero"]),
           total=simulation.format_duration(info["total_s"]), cut=simulation.format_duration(info["cutting_s"]),
           over=simulation.format_duration(info["overhead_s"]), rapid=F(info["rapid"]), rows="\n".join(rows),
           n=len(info["changes"]), changes="".join(changes), check="".join("<li>{}</li>".format(e(c)) for c in check))


def default_path(job):
    f = getattr(job.Document, "FileName", "") or ""
    folder = os.path.dirname(f) if f else os.path.expanduser("~")
    base = os.path.splitext(os.path.basename(f))[0] if f else job.Document.Label
    return os.path.join(folder, "{}_{}_setup.html".format(base, job.Label).replace(" ", "_"))


def write(job, path=None, units="mm", **kw):
    """Write the HTML sheet; returns (path, info)."""
    info = collect(job, **kw)
    path = path or default_path(job)
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_html(info, units))
    return path, info


def write_pdf(html_text, path):
    """PDF via Qt (QTextDocument + QPdfWriter); needs a QApplication (GUI or offscreen)."""
    from PySide import QtGui
    try:
        from PySide6.QtGui import QPdfWriter, QPageSize
    except Exception:
        from PySide2.QtGui import QPdfWriter, QPageSize
    w = QPdfWriter(path)
    w.setPageSize(QPageSize(QPageSize.PageSizeId.Letter))
    w.setResolution(96)
    d = QtGui.QTextDocument()
    d.setHtml(html_text)
    d.setPageSize(w.pageLayout().paintRectPixels(96).size().toSizeF())
    d.print_(w)
    return path


