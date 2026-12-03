"""Feeds-and-speeds sanity check for a job's tool controllers (chipload against the built-in table).

Each tool controller's chipload (feed / (spindle speed x flutes)) is compared with the chipload the
feeds-and-speeds table recommends for the job's material and router with the same bit. Far too low rubs
(heat, dull bit, burning); far too high loads the bit (deflection, breakage). Plunge rate is checked the
same way. This is advice from published starting points, not a limit.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import cam_ops
import feeds_speeds

LOW = 0.5      # chipload below this fraction of the recommendation: rubbing
HIGH = 1.6     # above this multiple: overloading the bit
PLUNGE_HIGH = 1.6


def _tool_dict(tc):
    tool = getattr(tc, "Tool", None)
    if tool is None:
        return None
    try:
        dia = float(tool.Diameter.Value)
    except Exception:
        return None
    flutes = int(getattr(tool, "Flutes", 0) or 0) or 2
    return {"name": getattr(tool, "Label", "") or "", "diameter": dia, "flutes": flutes,
            "type": "EndMill" if "ball" not in str(getattr(tool, "Label", "")).lower() else "BallEnd"}


def judge(feed, rpm, flutes, rec):
    """(ratio, text) for the chipload of *feed* mm/min at *rpm* against recommendation *rec*; text '' when fine."""
    if feed <= 0 or rpm <= 0 or not rec.get("rpm") or not rec.get("feed_mm_min"):
        return None, ""
    chip = feed / (rpm * flutes)
    ref = rec["feed_mm_min"] / (rec["rpm"] * flutes)
    ratio = chip / ref
    if ratio < LOW:
        return ratio, ("chipload %.3f mm/tooth is %.0f%% of the recommended %.3f "
                       "(rubbing: heat, burning, a dull bit)") % (
            chip, ratio * 100, ref)
    if ratio > HIGH:
        return ratio, ("chipload %.3f mm/tooth is %.0f%% of the recommended %.3f "
                       "(heavy load: bit deflection or breakage)") % (
            chip, ratio * 100, ref)
    return ratio, ""


def _corner_fraction(corner):
    if corner == "settings":
        try:
            import post_settings
            corner = post_settings.load()["corner_feed"]
        except Exception:
            corner = None
    import corner_feed
    return corner_feed.min_feed_fraction(corner) if corner else 1.0


def job_feed_warnings(job, corner="settings"):
    """List of warning strings, one per tool controller whose feed or plunge looks off (empty when all is in range
    or the job has no material/router choice). With adaptive corner feed on (*corner*: settings dict, None,
    or "settings" for Post Settings'), the slowed corner feed is checked for rubbing too."""
    out = []
    frac = _corner_fraction(corner)
    try:
        mat, rtr = feeds_speeds.get_job_choice(job)
    except Exception:
        return out
    ops = [o for o in job.Operations.Group if cam_ops.operation_is_usable(o)]
    by_tc = {}
    for op in ops:
        tc = cam_ops.tool_controller_of(op)
        if tc is not None:
            by_tc.setdefault(tc.Name, (tc, []))[1].append(op.Label)
    for tc, labels in by_tc.values():
        td = _tool_dict(tc)
        if td is None:
            continue
        try:
            rec = feeds_speeds.recommend(mat, rtr, td)
        except Exception:
            continue
        rpm = float(tc.SpindleSpeed or 0)
        feed = float(tc.HorizFeed.Value)
        _, text = judge(feed, rpm, td["flutes"], rec)
        if text:
            out.append("{} ({}): {}".format(tc.Label, ", ".join(labels), text))
        elif frac < 1.0:
            ratio, _t = judge(feed * frac, rpm, td["flutes"], rec)
            if ratio is not None and ratio < LOW:
                out.append("{} ({}): in corners (adaptive corner feed {:.0f}%) the chipload drops to {:.0f}% of the "
                           "recommendation - rubbing; raise the corner minimum or the feed".format(
                               tc.Label, ", ".join(labels), frac * 100, ratio * 100))
        plunge = float(tc.VertFeed.Value)
        if plunge > rec["plunge_mm_min"] * PLUNGE_HIGH > 0:
            out.append("{} ({}): plunge rate {:.0f} mm/min is above the recommended {:.0f}".format(
                tc.Label, ", ".join(labels), plunge, rec["plunge_mm_min"]))
    return out
