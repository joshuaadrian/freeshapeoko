"""Carbide Create-style workflow guide: where the user is in Job setup -> Design -> Toolpaths -> Simulate
-> Post -> Send to machine, read from the document, with plain-language help for each step.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import os
import time

PROP_POSTED = "FreeShapeokoLastPost"     # "path|unix time" written by Post G-code

STEPS = [
    ("job", "Job setup", "Set the stock size, thickness, material and machine.",
     "Start with New Project: stock width, height and thickness in your units, the material (it drives "
     "feeds, speeds and the stock colour) and your router. Z zero is the top of the stock and X/Y zero "
     "the front-left corner, like Carbide Create. For round stock use Rotary Setup.",
     ["FreeShapeoko_NewProject", "FreeShapeoko_RotarySetup"]),
    ("design", "Design", "Draw or import the shapes to cut.",
     "Use the Draw toolbar (rectangle, circle, polygon, text...), Import Carbide Create or Import "
     "SVG/DXF. Closed shapes can be cut out, pocketed or V-carved; open lines can be cut on the line. "
     "Move, align, offset and combine shapes with the Edit toolbar.",
     ["FreeShapeoko_DrawRect", "FreeShapeoko_AddText", "FreeShapeoko_ImportArtwork", "FreeShapeoko_ImportC2D"]),
    ("toolpaths", "Toolpaths", "Pick shapes and add contour, pocket, V-carve or drill toolpaths.",
     "Select one or more shapes, then choose a toolpath. Each wizard suggests the bit, depth per pass and "
     "feeds from the material; cutouts can get tabs. Toolpaths run in the order shown in the job.",
     ["FreeShapeoko_Contour", "FreeShapeoko_Pocket", "FreeShapeoko_VCarveWizard", "FreeShapeoko_Drilling"]),
    ("simulate", "Simulate", "Preview the cut and check for problems.",
     "Simulate shows the stock being cut, the run time and any collisions (rapids through material, cuts "
     "deeper than the flutes or below the stock) and feeds that look off. Fix those before posting.",
     ["FreeShapeoko_Simulate"]),
    ("post", "Save G-code", "Write the G-code file for your sender.",
     "Post G-code writes one file for the whole job. Post Settings picks the sender (Carbide Motion, "
     "gSender, UGS...), tool-change handling, corner feed and custom start / end blocks.",
     ["FreeShapeoko_PostGcode", "FreeShapeoko_PostSettings"]),
    ("machine", "Run on the machine", "Load the file, zero the bit and run.",
     "Open Shapeoko Control (or your sender), home the machine, zero X/Y on the front-left corner and Z on "
     "the stock top (or let the BitSetter do it), load the file and start. Keep a hand near the stop.",
     ["FreeShapeoko_MachineControl"]),
]


def _job(doc):
    if doc is None:
        return None
    for o in doc.Objects:
        if hasattr(o, "Operations") and hasattr(o, "Stock") and hasattr(o, "Proxy"):
            return o
    return None


def _shapes(doc, job):
    """Design objects: sketches and shapes that are not part of the CAM job's internals."""
    skip = set()
    if job is not None:
        for o in [job] + list(job.OutListRecursive):
            skip.add(o.Name)
    out = []
    import stock_grid
    for o in doc.Objects:
        if (o.Name in skip or stock_grid.is_helper(o)
                or o.Name.startswith(("Job", "Stock", "Model", "SetupSheet", "Fixture"))):
            continue
        tid = o.TypeId
        if tid.startswith("Sketcher::") or tid in ("Part::Feature", "Part::Part2DObjectPython") or \
                (tid.startswith("Part::") and "Placeholder" not in o.Label and getattr(o, "Shape", None) is not None
                 and o.Shape.Wires and not o.Shape.Solids):
            if not getattr(o, "InList", None) or all(not hasattr(p, "Operations") for p in o.InList):
                out.append(o)
    return out


def posted_file(job):
    """(path, unix time) of the last G-code written for *job*, or (None, None)."""
    try:
        if job is not None and PROP_POSTED in job.PropertiesList:
            path, _sep, t = job.getPropertyByName(PROP_POSTED).rpartition("|")
            if path and os.path.exists(path):
                return path, float(t)
    except Exception:
        pass
    return None, None


def mark_posted(job, path):
    if PROP_POSTED not in job.PropertiesList:
        job.addProperty("App::PropertyString", PROP_POSTED, "FreeShapeoko", "Last G-code file written for this job")
    setattr(job, PROP_POSTED, "{}|{}".format(path, time.time()))


_SIMULATED = set()


def mark_simulated(doc):
    if doc is not None:
        _SIMULATED.add(doc.Name)


def status(doc, simulated=None):
    """List of steps: {"id", "title", "summary", "help", "commands", "done", "detail", "current"}."""
    import cam_ops
    if simulated is None:
        simulated = doc is not None and doc.Name in _SIMULATED
    job = _job(doc)
    ops = [o for o in job.Operations.Group if cam_ops.operation_is_usable(o)] if job is not None else []
    shapes = _shapes(doc, job) if doc is not None else []
    path, when = posted_file(job)
    det = {}
    done = {}
    if job is not None:
        bb = job.Stock.Shape.BoundBox
        det["job"] = "{} - stock {:.1f} x {:.1f} x {:.1f} mm".format(job.Label, bb.XLength, bb.YLength, bb.ZLength)
    else:
        det["job"] = "No job yet"
    done["job"] = job is not None
    done["design"] = bool(shapes) or bool(ops)
    det["design"] = "{} shape(s)".format(len(shapes)) if shapes else "No shapes yet"
    done["toolpaths"] = bool(ops)
    det["toolpaths"] = (", ".join(o.Label for o in ops[:6]) + (" ..." if len(ops) > 6 else "")
                        if ops else "No toolpaths yet")
    done["simulate"] = bool(ops) and (simulated or path is not None)
    det["simulate"] = "Previewed" if simulated else ("Not previewed this session" if ops else "Nothing to simulate")
    done["post"] = path is not None
    det["post"] = "Saved {}".format(os.path.basename(path)) if path else "No G-code saved yet"
    done["machine"] = False
    det["machine"] = "Load {}".format(os.path.basename(path)) if path else "Save G-code first"
    out = []
    current = None
    for sid, title, summary, help_text, cmds in STEPS:
        d = done[sid]
        if not d and current is None:
            current = sid
        out.append({"id": sid, "title": title, "summary": summary, "help": help_text, "commands": list(cmds),
                    "done": d, "detail": det[sid], "current": False})
    for s in out:
        s["current"] = s["id"] == (current or "machine")
    return out


def progress(steps):
    """(done, total) counting the steps before running on the machine."""
    first = [s for s in steps if s["id"] != "machine"]
    return sum(1 for s in first if s["done"]), len(first)
