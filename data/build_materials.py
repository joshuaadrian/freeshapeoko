"""Regenerates data/materials.json from the sourced numbers (see feeds_speeds_sources.md).

Run:  python data/build_materials.py
"""
import json
import os

IN = 25.4
CAP_FRACTION = 0.25
SRC = {
    "cc_201_softwood": "https://community.carbide3d.com/t/1-4-upcut-feeds-speeds/80157",
    "cc_201_hardwood": "https://community.carbide3d.com/t/feeds-speeds-carbide-create-vs-materialmondays-vs-wiki/30858",
    "cc_102_softwood": "https://community.carbide3d.com/t/speeds-feeds-plunge-rates/32060",
    "cc_mdf_is_softwood": "https://community.carbide3d.com/t/question-about-3-4-mdf-speeds-and-feeds-for-thru-cut/48321",
    "s3_chart": "https://docs.google.com/spreadsheets/d/1W9qJwvAab4wG3X_33UDxojnT4U-X_ajUnJlPFmh2LtM/export?format=csv",
}


def r(v):
    return round(v, 4)


def entry(rpm, feed, plunge, doc, step, source, derived=None, **extra):
    d = {
        "rpm": rpm,
        "feed_mm_min": r(feed),
        "plunge_mm_min": r(plunge),
        "depth_per_pass_mm": r(doc),
        "stepover_pct": step,
        "source": source,
        "derived": derived or [],
    }
    d.update(extra)
    return d


def small_from(e201, step):
    """#102 derived from a material's #201 entry (rule 5)."""
    return entry(
        e201["rpm"], e201["feed_mm_min"] * 0.8, e201["plunge_mm_min"] * 0.8,
        min(0.02 * IN, e201["depth_per_pass_mm"]), step, e201["source"],
        ["feed", "plunge", "depth_per_pass"],
    )


materials = {}

# softwood: #201 CC default (plunge derived 0.2 x feed), #102 CC default
sw201 = entry(18000, 75 * IN, 0.2 * 75 * IN, 0.06 * IN, 40, "cc_201_softwood", ["plunge"])
sw102 = entry(18000, 60 * IN, 18 * IN, 0.02 * IN, 40, "cc_102_softwood")
materials["softwood"] = {
    "name": "Softwood (pine, poplar)", "color": [222, 184, 135],
    "bits": {"201": sw201, "102": sw102},
    "notes": "Carbide Create softwood presets for #201 and #102.",
}
materials["mdf"] = {
    "name": "MDF", "color": [176, 140, 100],
    "bits": {"201": dict(sw201, source="cc_mdf_is_softwood", derived=["mapped_from_softwood", "plunge"]),
             "102": dict(sw102, source="cc_mdf_is_softwood", derived=["mapped_from_softwood"])},
    "notes": "Carbide staff: the softwood setting works well for MDF. Wear a dust mask; MDF dust is hazardous.",
}
materials["plywood"] = {
    "name": "Plywood", "color": [205, 170, 125],
    "bits": {"201": dict(sw201, derived=["mapped_from_softwood", "plunge"]),
             "102": dict(sw102, derived=["mapped_from_softwood"])},
    "notes": "Mapped to the softwood presets (conservative). The S3 chart lists 100 IPM for plywood, not used.",
}
hw201 = entry(18000, 60 * IN, 12 * IN, 0.04 * IN, 40, "cc_201_hardwood")
materials["hardwood"] = {
    "name": "Hardwood (oak, maple, walnut)", "color": [139, 90, 43],
    "bits": {"201": hw201,
             "102": entry(18000, 60 * IN * 0.8, 18 * IN * 0.8, 0.02 * IN, 40, "cc_201_hardwood",
                          ["feed", "plunge", "depth_per_pass"])},
    "notes": "Carbide Create hardwood #201 preset; #102 scaled by 0.8 from softwood #102.",
}

# S3 chart materials: (id, name, color, doc_in, rpm, feed_ipm, plunge_ipm, stepover, notes)
chart = [
    ("acrylic", "Acrylic (cast)", [173, 216, 230], 0.06, 18900, 65, 25, 40, "Use an O-flute/single-flute bit for best finish."),
    ("hdpe", "HDPE", [240, 240, 235], 0.125, 21600, 80, 40, 40, ""),
    ("aluminum_6061", "Aluminum 6061", [192, 192, 198], 0.03, 17400, 30, 10, 25, "Use lubricant/air blast; small cuts only."),
    ("brass", "Brass (360)", [200, 170, 60], 0.02, 18000, 25, 11, 25, "Small cuts only."),
    ("renshape", "Renshape / tooling board", [180, 150, 110], 0.18, 18900, 75, 35, 40, "Dust is hazardous."),
    ("foamcore", "Foamcore", [240, 235, 215], 0.10, 16500, 65, 35, 40, ""),
]
for mid, name, color, doc_in, rpm, feed, plunge, step, notes in chart:
    raw = doc_in * IN
    capped = min(raw, CAP_FRACTION * 6.35)
    e201 = entry(rpm, feed * IN, plunge * IN, capped, step, "s3_chart",
                 ["depth_per_pass"] if capped < raw else [], chart_depth_mm=r(raw))
    materials[mid] = {"name": name, "color": color,
                      "bits": {"201": e201, "102": small_from(e201, step)}, "notes": notes}

out = {
    "schema": 1,
    "default_material": "softwood",
    "units": "mm, mm/min, RPM (imperial chart values converted exactly x25.4)",
    "sources": SRC,
    "reference_bits": {"201": {"diameter_mm": 6.35, "flutes": 3}, "102": {"diameter_mm": 3.175, "flutes": 2}},
    "fallback": {
        "small_bit_max_diameter_mm": 3.5,
        "reference_small": "102", "reference_large": "201",
        "max_depth_fraction_of_diameter": CAP_FRACTION,
        "rule": "chipload scales linearly with diameter; see data/feeds_speeds_sources.md section 3 rule 6",
    },
    "materials": materials,
}
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "materials.json"), "w") as f:
    json.dump(out, f, indent=2)
    f.write("\n")
print("wrote", len(materials), "materials")
