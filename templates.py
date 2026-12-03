"""Toolpath templates (like Carbide Create Pro's): save the toolpaths of a job (bits, depths, feeds and every
operation setting) as a template, and apply it to another design by mapping each group of shapes the template
used to shapes you select.

How an operation is captured:
- operations made by cam_ops carry a *recipe* (the create_* call that made them, without the geometry, see
  cam_ops.RECIPE_PROP); applying calls it again on the new shapes;
- any other operation (the Pocket, Contour and Drilling wizards make FreeCAD CAM ops directly) is captured by
  its type, its settings (properties and expressions) and its tool controller, and is made again the same way.
Dressups and operations whose type can't be recreated are listed as skipped.

Templates are JSON files in <FreeCAD user config>/FreeShapeoko/templates/.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import datetime
import importlib
import json
import os
import re

import FreeCAD as App

import cam_ops

SCHEMA = 1
TEMPLATES_DIR = None            # tests point this at a temporary folder
SKIP_PROPS = {"Base", "Path", "Placement", "Label", "Label2", "ToolController", "ExpressionEngine", "Proxy",
              "Visibility", "CycleTime", "Locations", "Disabled", "OpStockZMax", "OpStockZMin", "OpFinalDepth",
              "OpStartDepth", "OpToolDiameter", "Shape", "Model", "Stock", cam_ops.RECIPE_PROP}


# -- storage ----------------------------------------------------------------------------------
def templates_dir():
    d = TEMPLATES_DIR or os.path.join(App.getUserConfigDir(), "FreeShapeoko", "templates")
    os.makedirs(d, exist_ok=True)
    return d


def _file_name(name):
    return (re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "template") + ".json"


def template_path(name):
    return os.path.join(templates_dir(), _file_name(name))


def list_templates():
    """[(name, path)] sorted by name."""
    out = []
    for fn in sorted(os.listdir(templates_dir())):
        if fn.endswith(".json"):
            p = os.path.join(templates_dir(), fn)
            try:
                out.append((load(p)["name"], p))
            except (OSError, ValueError, KeyError):
                continue
    return sorted(out, key=lambda t: t[0].lower())


def save(template, path=None):
    path = path or template_path(template["name"])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(template, f, indent=2)
    return path


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        t = json.load(f)
    if not isinstance(t, dict) or t.get("schema") != SCHEMA or "ops" not in t:
        raise ValueError("%s is not a FreeShapeoko toolpath template" % os.path.basename(path))
    return t


def delete(path):
    os.remove(path)


# -- capture ----------------------------------------------------------------------------------
def _jsonable(v):
    if hasattr(v, "Value") and hasattr(v, "Unit"):          # Quantity
        return float(v.Value)
    if isinstance(v, (bool, int, float, str)) or v is None:
        return v
    if isinstance(v, (list, tuple)) and all(isinstance(x, (bool, int, float, str)) for x in v):
        return list(v)
    raise TypeError


def _base_objects(op):
    out = []
    for item in getattr(op, "Base", None) or []:
        if isinstance(item, (list, tuple)) and item and hasattr(item[0], "Name"):
            out.append((item[0], tuple(item[1]) if len(item) > 1 else ()))
    return out


def _tc_record(tc):
    if tc is None:
        return None
    name = tc.Label[4:] if tc.Label.startswith("TC: ") else tc.Label
    tool = None
    for t in cam_ops.load_tools():
        if t.get("name") == name:
            tool = t
            break
    return {"name": name, "tool": tool, "horiz_feed": float(getattr(tc.HorizFeed, "Value", tc.HorizFeed)),
            "vert_feed": float(getattr(tc.VertFeed, "Value", tc.VertFeed)),
            "rpm": float(getattr(tc, "SpindleSpeed", 0) or 0)}


def _is_dressup(op):
    return "Dressup" in type(getattr(op, "Proxy", None)).__module__ or "Dressup" in op.Name


def capture(job, name, note=""):
    """Template dict for the job's operations (in job order)."""
    slots, slot_of, ops, skipped, seen = [], {}, [], [], set()

    def slot_for(objs):
        names = sorted(o.Name for o in objs)
        if not names:
            return None
        key = tuple(names)
        if key not in slot_of:
            slot_of[key] = len(slots)
            slots.append({"names": names, "label": ", ".join(o.Label for o in objs)})
        return slot_of[key]

    for op in job.Operations.Group:
        rid = None
        recipe = getattr(op, cam_ops.RECIPE_PROP, "") if cam_ops.RECIPE_PROP in op.PropertiesList else ""
        if recipe:
            r = json.loads(recipe)
            rid = r.get("id")
            if rid in seen:
                continue                    # one call made several ops (flat-bottom V-carve, text)
            seen.add(rid)
            doc = job.Document
            geo = [doc.getObject(n) for n in r.get("geometry", [])]
            if any(g is None for g in geo):
                skipped.append((op.Label, "its shapes were deleted"))
                continue
            ops.append({"label": op.Label, "kind": "recipe", "fn": r["fn"], "geom": r["geom"],
                        "args": r["args"], "kwargs": r["kwargs"], "slot": slot_for(geo)})
            continue
        if _is_dressup(op):
            skipped.append((op.Label, "dressups are not saved; add them again after applying"))
            continue
        mod = type(getattr(op, "Proxy", None)).__module__
        if not mod.startswith("Path.Op."):
            skipped.append((op.Label, "this kind of operation can't be saved in a template"))
            continue
        props = {}
        for p in op.PropertiesList:
            if p in SKIP_PROPS:
                continue
            try:
                props[p] = _jsonable(getattr(op, p))
            except (TypeError, AttributeError):
                continue
        base = _base_objects(op)
        subs = sorted({re.sub(r"\d+$", "", s) for _o, ss in base for s in ss})
        ops.append({"label": op.Label, "kind": "generic", "module": mod, "props": props,
                    "expressions": [[p, e] for p, e in getattr(op, "ExpressionEngine", [])],
                    "subs": subs, "tc": _tc_record(getattr(op, "ToolController", None)),
                    "slot": slot_for([o for o, _s in base])})
    try:
        import units_manager
        units = "imperial" if units_manager.get_units_manager().get_unit_label().strip() == "in" else "metric"
    except Exception:
        units = "metric"
    return {"schema": SCHEMA, "name": name, "note": note, "units": units,
            "created": datetime.date.today().isoformat(), "slots": slots, "ops": ops, "skipped": skipped}


def save_job(job, name, note="", path=None):
    t = capture(job, name, note)
    if not t["ops"]:
        raise ValueError("This job has no toolpaths a template can hold.")
    return save(t, path), t


def describe(template):
    """One line per operation: its label, its tool and the shapes slot it uses."""
    out = []
    for op in template["ops"]:
        tool = ""
        if op["kind"] == "recipe":
            for a in op["args"] + list(op["kwargs"].values()):
                if isinstance(a, dict) and a.get("name"):
                    tool = a["name"]
                    break
        elif op.get("tc"):
            tool = op["tc"]["name"]
        slot = op.get("slot")
        out.append("%s%s%s" % (op["label"], " - " + tool if tool else "",
                               "" if slot is None else "  [shapes %d]" % (slot + 1)))
    return out


# -- apply ------------------------------------------------------------------------------------
def _geometry(doc, geom, objs):
    if geom == "objs":
        return list(objs)
    if geom == "obj":
        return objs[0]
    if geom == "area":
        feat = cam_ops.face_feature(doc, cam_ops.faces_from_objects(objs))
        if feat is None:
            raise ValueError("no closed shapes to clear")
        return feat
    raise ValueError("unknown geometry kind %r" % geom)


def _subs_for(obj, kinds):
    shape = obj.Shape
    out = []
    if "Face" in kinds:
        out += ["Face%d" % (i + 1) for i in range(len(shape.Faces))]
    if "Edge" in kinds:
        out += ["Edge%d" % (i + 1) for i in range(len(shape.Edges))]
    return tuple(out)


def _tc_for(job, rec):
    if rec is None:
        return None
    for tc in job.Tools.Group:
        if feeds_match(tc, rec["name"]):
            break
    else:
        if not rec.get("tool"):
            raise ValueError("bit %s is not in the tool library" % rec["name"])
        tc = cam_ops.get_or_create_tc(job, rec["tool"], cam_ops.rec_for(job, rec["tool"]))
    tc.HorizFeed = rec["horiz_feed"]
    tc.VertFeed = rec["vert_feed"]
    if rec.get("rpm"):
        tc.SpindleSpeed = rec["rpm"]
    return tc


def feeds_match(tc, name):
    return getattr(tc, "Label", None) == "TC: %s" % name


def _apply_generic(job, op, objs):
    mod = importlib.import_module(op["module"])
    tc = _tc_for(job, op.get("tc"))
    new = cam_ops.new_op(mod.Create, re.sub(r"\d+$", "", op["label"]) or "Op", job, tc) if tc else \
        mod.Create(op["label"], obj=None, parentJob=job)
    for p, v in op["props"].items():
        if p not in new.PropertiesList:
            continue
        try:
            # FreeCAD 1.1 Profile.Side is only Inside/Outside; 'On' is UseComp=False
            if p == "Side" and isinstance(v, str) and v.strip().lower() in ("on", "on line"):
                cam_ops.apply_profile_side(new, "On")
                continue
            setattr(new, p, v)
        except Exception:
            pass
    exprs = dict(op.get("expressions", []))
    for p in new.PropertiesList:
        if p in op["props"] and p not in exprs and new.ExpressionEngine and \
                p in dict(new.ExpressionEngine):
            new.setExpression(p, None)       # the template had a plain value here
    for p, e in exprs.items():
        try:
            new.setExpression(p, e)
        except Exception:
            pass
    if objs is not None and "Base" in new.PropertiesList:
        kinds = op.get("subs") or []
        base = []
        for o in objs:
            if "Face" in kinds and not (getattr(o, "Shape", None) and o.Shape.Faces):
                o = cam_ops.face_feature(job.Document, cam_ops.faces_from_objects([o]),
                                         name=o.Name + "_face")    # a sketch: pocket its faces (like the wizard)
                if o is None:
                    continue
            base.append((o, _subs_for(o, kinds)))
        new.Base = base
    new.Label = op["label"]
    return [cam_ops.finalize(job, new)]


def apply(job, template, mapping):
    """Make the template's operations in *job*. mapping: {slot index: [objects]}; a slot that is missing or
    empty skips the operations that use it. Returns (new ops, [(label, reason)])."""
    doc = job.Document
    made, skipped = [], []
    for op in template["ops"]:
        slot = op.get("slot")
        objs = None
        if slot is not None:
            objs = [o for o in (mapping.get(slot) or []) if o is not None]
            if not objs:
                skipped.append((op["label"], "no shapes chosen for it"))
                continue
        try:
            if op["kind"] == "recipe":
                fn = getattr(cam_ops, op["fn"])
                args = list(op["args"])
                if op["geom"]:
                    args.insert(0, _geometry(doc, op["geom"], objs))
                made += cam_ops.recipe_ops(op["fn"], fn(job, *args, **op["kwargs"]))
            else:
                made += _apply_generic(job, op, objs)
        except Exception as e:
            skipped.append((op["label"], str(e)))
    doc.recompute()
    return made, skipped
