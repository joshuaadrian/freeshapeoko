"""
Material + router aware feeds and speeds for FreeShapeoko.

Data lives in data/materials.json and data/routers.json (sources and derivation rules:
data/feeds_speeds_sources.md). Internal units: mm, mm/min, RPM.

This module is importable without FreeCAD (pure data helpers); FreeCAD/Qt are only
touched inside the job/view/TC helpers, lazily.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import os
import re

PROP_MATERIAL = "FreeShapeokoMaterial"
PROP_ROUTER = "FreeShapeokoRouter"
PROP_GROUP = "FreeShapeoko"

# Stock is drawn this transparent (0-100) in the normal 3D view so sketches and toolpaths
# stay visible through the colored stock.
STOCK_VIEW_TRANSPARENCY = 70

_cache = {}


def _data_dir():
    here = None
    try:
        here = os.path.dirname(os.path.abspath(__file__))
    except NameError:
        pass
    if here and os.path.isdir(os.path.join(here, "data")):
        return os.path.join(here, "data")
    import freeshapeoko_path
    return os.path.join(freeshapeoko_path.get_mod_path(), "data")


def _load(name):
    if name not in _cache:
        with open(os.path.join(_data_dir(), name), "r", encoding="utf-8") as f:
            _cache[name] = json.load(f)
    return _cache[name]


# Custom materials live in <FreeCAD user config>/FreeShapeoko/user_materials.json:
#   {"materials": {"walnut": {"name": "Walnut", "color": [92, 64, 51], "notes": "...", "based_on": "hardwood",
#                             "feed_scale": 0.9, "bits": {"201": {"rpm": ..., "feed_mm_min": ..., ...}}}}}
# A custom material starts from the bits of the built-in it is based on (feeds and plunges times feed_scale) and
# its own "bits" entries replace those per part number. A custom material with a built-in's id overrides it.
USER_MATERIALS_PATH = None          # tests point this at a temporary file
BIT_FIELDS = ("rpm", "feed_mm_min", "plunge_mm_min", "depth_per_pass_mm", "stepover_pct")
USER_SOURCE = "Your settings"


def user_materials_path():
    if USER_MATERIALS_PATH:
        return USER_MATERIALS_PATH
    import FreeCAD as App
    d = os.path.join(App.getUserConfigDir(), "FreeShapeoko")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "user_materials.json")


def load_user_materials(path=None):
    """{id: material} from the user file ({} when there is none or it can't be read)."""
    try:
        with open(path or user_materials_path(), "r", encoding="utf-8") as f:
            mats = json.load(f).get("materials", {})
        return {str(k): v for k, v in mats.items() if valid_material(v)}
    except (OSError, ValueError, AttributeError, ImportError):
        return {}


def save_user_materials(materials, path=None):
    bad = [k for k, v in materials.items() if not valid_material(v)]
    if bad:
        raise ValueError("Material(s) need a name: %s" % ", ".join(bad))
    with open(path or user_materials_path(), "w", encoding="utf-8") as f:
        json.dump({"materials": materials}, f, indent=2)
    reload()


def valid_bit(e):
    try:
        return all(float(e[k]) > 0 for k in BIT_FIELDS)
    except (KeyError, TypeError, ValueError):
        return False


def valid_material(m):
    return isinstance(m, dict) and str(m.get("name", "")).strip() != "" and \
        all(valid_bit(e) for e in (m.get("bits") or {}).values())


def material_id_for(name, taken=()):
    """A file-safe id from a display name, unique among *taken*."""
    base = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_") or "material"
    mid, n = base, 2
    while mid in taken:
        mid, n = "%s_%d" % (base, n), n + 1
    return mid


def _resolve_user(mid, m, builtin):
    base_id = m.get("based_on") if m.get("based_on") in builtin else None
    if base_id is None and mid in builtin:
        base_id = mid
    base = builtin.get(base_id) or builtin[_load("materials.json").get("default_material", "softwood")]
    scale = float(m.get("feed_scale", 1.0) or 1.0)
    bits = {}
    for part, e in base["bits"].items():
        e = dict(e)
        e["feed_mm_min"] = e["feed_mm_min"] * scale
        e["plunge_mm_min"] = e["plunge_mm_min"] * scale
        if scale != 1.0:
            e["derived"] = list(e.get("derived", [])) + ["feed_scale"]
        bits[part] = e
    for part, e in (m.get("bits") or {}).items():
        e = dict(e)
        e.setdefault("source", "user")
        e.setdefault("derived", [])
        bits[str(part)] = e
    out = {"name": m["name"], "color": m.get("color", base.get("color", [200, 200, 200])),
           "notes": m.get("notes", ""), "bits": bits, "custom": True, "based_on": base_id}
    return out


def materials_data():
    """The built-in materials (data/materials.json) with the user's custom materials merged in."""
    if "_merged" not in _cache:
        data = dict(_load("materials.json"))
        builtin = data["materials"]
        mats = dict(builtin)
        for mid, m in load_user_materials().items():
            mats[mid] = _resolve_user(mid, m, builtin)
        data["materials"] = mats
        data["sources"] = dict(data.get("sources", {}), user=USER_SOURCE)
        _cache["_merged"] = data
    return _cache["_merged"]


def builtin_materials():
    return _load("materials.json")["materials"]


def reload():
    """Forget the merged material list (after the user file changes)."""
    _cache.pop("_merged", None)


def routers_data():
    return _load("routers.json")


def list_materials():
    """[(id, display name)] in file order."""
    return [(k, v["name"]) for k, v in materials_data()["materials"].items()]


def list_routers():
    return [(r["id"], r["name"]) for r in routers_data()["routers"]]


def default_material():
    return materials_data().get("default_material", "softwood")


def default_router():
    return routers_data().get("default_router", "carbide_compact_router")


def get_material(material_id):
    mats = materials_data()["materials"]
    return mats.get(material_id) or mats[default_material()]


def get_router(router_id):
    for r in routers_data()["routers"]:
        if r["id"] == router_id:
            return r
    return get_router(default_router()) if router_id != default_router() else routers_data()["routers"][0]


def material_color(material_id):
    """(r, g, b) floats 0-1 for a material's stock color."""
    c = get_material(material_id).get("color", [200, 200, 200])
    return tuple(v / 255.0 for v in c)


# ----------------------------------------------------------------------------------------
# Recommendation
# ----------------------------------------------------------------------------------------

def _tool_info(tool):
    """Normalise a tool-library dict (or part-number string) to (part, diameter, flutes, type)."""
    if tool is None:
        return "", 6.35, 2, "EndMill"
    if isinstance(tool, str):
        return tool, 6.35, 2, "EndMill"
    geom = tool.get("geometry", {})
    part = str(tool.get("part_number") or "")
    if not part:
        m = re.search(r"#(\d+[A-Za-z]?)", str(tool.get("name", "")))
        part = m.group(1) if m else ""
    dia = tool.get("diameter") or geom.get("diameter") or 6.35
    flutes = tool.get("flutes") or geom.get("flutes") or 2
    return part, float(dia), int(flutes), tool.get("type", "EndMill")


def tool_feeds(tool, material_id):
    """A tool's own feeds and speeds for a material (custom tools can carry them under "feeds", keyed by
    material id, with "*" for any material), or None."""
    if not isinstance(tool, dict):
        return None
    feeds = tool.get("feeds") or {}
    for key in (material_id, "*"):
        e = feeds.get(key)
        if valid_bit(e):
            return {k: float(e[k]) for k in BIT_FIELDS}
    return None


def _base_part(part):
    return re.sub(r"[A-Za-z]+$", "", part or "")


def router_rpm(router, target_rpm):
    """Return (rpm, dial) the router will actually run for a target RPM.

    Dial routers: nearest dial (documented rule, see sources). G-code-controlled spindles:
    the target clamped to the spindle's range, dial None.
    """
    dials = router.get("dials")
    if dials:
        best = min(dials.items(), key=lambda kv: abs(kv[1] - target_rpm))
        return best[1], best[0]
    return max(router["rpm_min"], min(router["rpm_max"], target_rpm)), None


def recommend(material_id, router_id, tool=None):
    """Recommended settings for a material + router + tool.

    Returns dict: rpm, target_rpm, dial, feed_mm_min, plunge_mm_min, depth_per_pass_mm,
    stepover_pct, source, derived (bool), derived_fields, material, router, note.
    """
    data = materials_data()
    mat = get_material(material_id)
    router = get_router(router_id)
    part, dia, flutes, ttype = _tool_info(tool)
    base = _base_part(part)
    bits = mat["bits"]

    derived_fields = []
    own = tool_feeds(tool, material_id)
    if own is not None:
        e = own
        feed, plunge = e["feed_mm_min"], e["plunge_mm_min"]
        doc, step, rpm0 = e["depth_per_pass_mm"], e["stepover_pct"], e["rpm"]
        source = "user"
    elif base in bits:
        e = bits[base]
        feed, plunge = e["feed_mm_min"], e["plunge_mm_min"]
        doc, step, rpm0 = e["depth_per_pass_mm"], e["stepover_pct"], e["rpm"]
        source, derived_fields = e["source"], list(e.get("derived", []))
    else:
        fb = data["fallback"]
        ref_key = fb["reference_small"] if dia <= fb["small_bit_max_diameter_mm"] else fb["reference_large"]
        e = bits[ref_key]
        rb = data["reference_bits"][ref_key]
        rpm0 = e["rpm"]
        chip_ref = e["feed_mm_min"] / (rpm0 * rb["flutes"])
        chip = chip_ref * dia / rb["diameter_mm"]
        feed = chip * rpm0 * flutes
        plunge = feed * (e["plunge_mm_min"] / e["feed_mm_min"])
        doc = min(e["depth_per_pass_mm"] * dia / rb["diameter_mm"], fb["max_depth_fraction_of_diameter"] * dia)
        step = e["stepover_pct"]
        source = e["source"]
        derived_fields = ["feed", "plunge", "depth_per_pass", "rpm_from_reference_#" + ref_key]

    rpm, dial = router_rpm(router, rpm0)
    # keep chipload when the router can't hit the recommended RPM (more than tolerance off)
    tol = routers_data().get("dial_match_tolerance", 0.05)
    ratio = rpm / float(rpm0)
    if abs(ratio - 1.0) > tol:
        feed *= ratio
        plunge *= ratio
        derived_fields.append("scaled_for_router_rpm")

    return {
        "rpm": int(round(rpm)),
        "target_rpm": rpm0,
        "dial": dial,
        "feed_mm_min": round(feed, 2),
        "plunge_mm_min": round(plunge, 2),
        "depth_per_pass_mm": round(doc, 4),
        "stepover_pct": step,
        "source": data["sources"].get(source, source),
        "derived": bool(derived_fields),
        "derived_fields": derived_fields,
        "material": mat["name"],
        "router": router["name"],
        "gcode_speed_control": bool(router.get("gcode_speed_control")),
        "note": mat.get("notes", ""),
    }


def dial_comment(router_id, rpm):
    """Text for the G-code comment, or None for G-code-controlled spindles."""
    router = get_router(router_id)
    dials = router.get("dials")
    if not dials:
        return None
    dial, drpm = min(((k, v) for k, v in dials.items()), key=lambda kv: abs(kv[1] - rpm))
    return "Set router dial to {} ~ {} RPM".format(dial, int(drpm))


def describe(rec):
    """Short human text for wizards: material, router and dial hint."""
    if rec is None:
        return ""
    if rec["gcode_speed_control"]:
        speed = "spindle speed is set by G-code: {:,} RPM".format(rec["rpm"])
    elif rec["dial"] is not None:
        speed = "Set router dial to {} (~{:,} RPM)".format(rec["dial"], rec["rpm"])
    else:
        speed = "{:,} RPM".format(rec["rpm"])
    tag = " (derived value)" if rec["derived"] else ""
    return "{} on {}{}\n{}".format(rec["material"], rec["router"], tag, speed)


# ----------------------------------------------------------------------------------------
# Units (wizard feed fields are shown in in/min for imperial projects; values stay mm/min)
# ----------------------------------------------------------------------------------------

def feed_to_display(units_manager, mm_per_min):
    return units_manager.mm_to_display(mm_per_min)


def feed_from_display(units_manager, value):
    return units_manager.display_to_mm(value)


def configure_feed_spins(units_manager, *spins):
    """Give feed/plunge spin boxes the right suffix/decimals/range for the unit system,
    converting whatever mm/min value they currently hold."""
    imperial = units_manager.get_units() == "imperial"
    for s in spins:
        old_mm = s.value()
        s.setDecimals(1 if imperial else 0)
        s.setRange(0.1 if imperial else 1.0, 400.0 if imperial else 10000.0)
        s.setSuffix(" in/min" if imperial else " mm/min")
        s.setValue(feed_to_display(units_manager, old_mm))


# ----------------------------------------------------------------------------------------
# Job choice (material + router stored on the Job)
# ----------------------------------------------------------------------------------------

def set_job_choice(job, material_id, router_id):
    for name, val, tip in (
        (PROP_MATERIAL, material_id, "Stock material id (drives default feeds and speeds)"),
        (PROP_ROUTER, router_id, "Router / spindle id (drives RPM and dial hints)"),
    ):
        if name not in job.PropertiesList:
            job.addProperty("App::PropertyString", name, PROP_GROUP, tip)
        setattr(job, name, val)


def get_job_choice(job):
    """(material_id, router_id) for a job; falls back to last used / defaults."""
    mat = rtr = None
    if job is not None:
        mat = getattr(job, PROP_MATERIAL, None) or None
        rtr = getattr(job, PROP_ROUTER, None) or None
    if not mat or not rtr:
        lm, lr = get_last_choice()
        mat, rtr = mat or lm, rtr or lr
    return mat, rtr


def get_last_choice():
    try:
        from preferences_manager import get_preferences_manager
        pm = get_preferences_manager()
        return pm.get_last_material(), pm.get_last_router()
    except Exception:
        return default_material(), default_router()


def save_last_choice(material_id, router_id):
    try:
        from preferences_manager import get_preferences_manager
        pm = get_preferences_manager()
        pm.set_last_material(material_id)
        pm.set_last_router(router_id)
    except Exception:
        pass


def recommend_for_job(job, tool):
    mat, rtr = get_job_choice(job)
    return recommend(mat, rtr, tool)


# ----------------------------------------------------------------------------------------
# Stock color
# ----------------------------------------------------------------------------------------

def apply_stock_color(job, material_id=None, transparency=STOCK_VIEW_TRANSPARENCY):
    """Color the job's Stock in the 3D view from its material. Returns True if applied.
    Headless: ViewObject is None, so this is a no-op."""
    try:
        stock = getattr(job, "Stock", None)
        vo = getattr(stock, "ViewObject", None) if stock is not None else None
        if vo is None:
            return False
        if material_id is None:
            material_id = get_job_choice(job)[0]
        vo.ShapeColor = material_color(material_id)
        vo.Transparency = int(transparency)
        return True
    except Exception:
        return False


# ----------------------------------------------------------------------------------------
# Tool controllers
# ----------------------------------------------------------------------------------------

def tc_matches(tc, tool_name):
    return getattr(tc, "Label", None) == "TC: {}".format(tool_name)


def next_tool_number(job):
    nums = [tc.ToolNumber for tc in job.Tools.Group if hasattr(tc, "ToolNumber")]
    return (max(nums) + 1) if nums else 1


def apply_tc_settings(tc, tool_data):
    """Set spindle speed and feeds on a (new or reused) tool controller."""
    if tool_data.get("speed_rpm"):
        tc.SpindleSpeed = tool_data["speed_rpm"]
    if tool_data.get("feed_rate_mm_min"):
        tc.HorizFeed = tool_data["feed_rate_mm_min"]
    if tool_data.get("plunge_rate_mm_min"):
        tc.VertFeed = tool_data["plunge_rate_mm_min"]
