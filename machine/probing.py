"""Probing, zeroing, BitSetter and safe-motion sequences as step generators for
GrblController.run_macro / execute_steps (machine/grbl.py: Cmd, Probe, Sync, Wait).

BitZero V2 facts used for the defaults (all values are editable in the panel):
* Carbide 3D "BitZero V2 for Shapeoko" guide
  (https://guides.carbide3d.com/files/pdf/BitZero_V2_Shapeoko.pdf): a circular bore at the
  corner is used for X/Y, so the tool diameter does not matter; for a corner probe the
  locating edges hang over the lower-left corner of the stock with the pin tip inside the bore;
  for Z only, the probe sits flat on the stock.
* Thickness: the corner probe uses the inset (body) thickness, ~13 mm; Z-only on a flat surface
  uses the full thickness with the lip, ~15.5 mm. Measured values reported on the Carbide 3D
  forum ("Configuration for the BitProbe V2 thickness",
  https://community.carbide3d.com/t/configuration-for-the-bitprobe-v2-thickness/45548):
  13.0-13.1 mm body, 15.5-15.6 mm overall. The bore centre is the stock corner, so no X/Y
  offset is applied (forum: "the circle recess is centered on the corner").

BitSetter: Carbide Motion probes the BitSetter button with G38.2 (fast, short retract, slow) and
translates Z on the host (forum capture: "How does the BitSetter really work?",
https://community.carbide3d.com/t/how-does-the-bitsetter-really-work/62736 shows a fast
G38.2 at F800 and a slow G38.2 at F50). Carbide's "Unexpected Z-Axis Plunges" article
(https://carbide3d.com/blog/unexpected-z-axis-plunges) explains it measures at every tool change
and on Load Tool / Initialize, and that changing a bit any other way breaks Z. Here the reference
trigger height is stored per session and every tool change applies the difference with
G10 L20 (the gSender/CNCjs approach), so work Z follows the new bit.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
from machine.grbl import Cmd, Probe, Sync, fmt

BITZERO_V2 = {
    "corner_thickness": 13.0,     # mm, Z reference for corner (XYZ) probing
    "z_only_thickness": 15.5,     # mm, probe sitting flat on the stock
    "bore_travel": 15.0,          # mm, max X/Y travel inside the bore per probe move
    "xy_retract": 1.0,            # mm, back off between opposite bore walls
    "over_plate": 15.0,           # mm, diagonal move from bore to over the plate for Z
    "z_travel": 20.0,             # mm, max Z travel for the Z probe
    "fast_feed": 100.0,           # mm/min
    "slow_feed": 25.0,            # mm/min, second (accurate) touch
    "travel_feed": 600.0,         # mm/min between touches
    "retract": 10.0,              # mm lift when done
}

BITSETTER_LOCATION_NOTES = """\
Carbide does not publish fixed BitSetter coordinates: the BitSetter is bolted at the front-right of
the bed and its X/Y is saved after jogging over the button (Carbide Motion setup wizard: "Move to
Default Position", jog to the centre, "Save BitSetter Configuration" -
https://guides.carbide3d.com/start-here/setup-machine/ ; Shapeoko 4 XXL assembly guide 10.7:
rapid to the front-right (SE) corner, then jog over the trigger -
https://guides.carbide3d.com/files/pdf/shapeoko4_xxl_assembly_guide_v1-1.pdf). Values users
report: X -2.5 Y -850 (forum capture of Carbide Motion's BitSetter moves) and X 0 Y -1216
(Shapeoko 5 Pro, https://community.carbide3d.com/t/setting-bitsetter-location-via-json/74349).
FreeShapeoko only pre-positions near the front-right corner (default_bitsetter_xy) and never
probes until the location has been confirmed with "Use current position"."""

BITSETTER = {
    "x": None,                    # machine coordinates of the BitSetter button (set in panel)
    "y": None,
    "safe_z": -5.0,               # G53 Z for travel (Shapeoko homes Z at the top = 0)
    "travel": 100.0,              # max Z search distance from safe Z
    "fast_feed": 800.0,
    "slow_feed": 50.0,
    "backoff": 3.0,
}


def _p(defaults, params):
    d = dict(defaults)
    d.update({k: v for k, v in (params or {}).items() if v is not None})
    return d


def _probe_touch(axis, distance, fast, slow, backoff):
    """Fast touch, back off, slow touch along one axis (relative, G91 active).
    Returns the slow PRB tuple."""
    sign = 1 if distance > 0 else -1
    yield Probe("G38.2{}{} F{}".format(axis, fmt(distance, 3), fmt(fast, 1)))
    yield Cmd("G0{}{}".format(axis, fmt(-sign * backoff, 3)))
    prb = yield Probe("G38.2{}{} F{}".format(axis, fmt(sign * (backoff + 2.0), 3), fmt(slow, 1)))
    return prb


def check_probe_clear(status):
    if status is not None and "P" in (status.pins or ""):
        raise RuntimeError("The probe input is already triggered. Check the BitZero (light on?), "
                           "the magnet clip and that the bit is not touching it.")


def probe_z(params=None, status=None):
    """Z-only touch plate: set work Z = plate thickness at the touch point, then retract."""
    p = _p(BITZERO_V2, params)
    thickness = p.get("thickness", p["z_only_thickness"])
    check_probe_clear(status)
    yield Cmd("G21G91")
    prb = yield from _probe_touch("Z", -p["z_travel"], p["fast_feed"], p["slow_feed"], 2.0)
    st = yield Sync()
    # GRBL stops slightly past the trigger point: correct with the PRB position
    over = st.mpos[2] - prb[2]
    yield Cmd("G10L20P0Z{}".format(fmt(thickness + over, 4)))
    yield Cmd("G0Z{}".format(fmt(p["retract"], 3)))
    yield Cmd("G90")
    return "Z zero set ({} mm plate)".format(fmt(thickness, 3))


def probe_bore_center(params=None, status=None, set_axes="XY"):
    """Centre of a bore (BitZero V2 corner bore, or any hole) by touching opposite walls in X
    then Y. The pin tip must be inside the bore, below its top edge. Sets X0/Y0 at the centre
    (set_axes "X", "Y" or "XY") and leaves the pin at the centre."""
    p = _p(BITZERO_V2, params)
    check_probe_clear(status)
    t, back, ff = p["bore_travel"], p["xy_retract"], p["fast_feed"]
    yield Cmd("G21G91")
    centre = {}
    for i, ax in ((0, "X"), (1, "Y")):
        a = yield Probe("G38.2{}{} F{}".format(ax, fmt(-t, 3), fmt(ff, 1)))
        yield Cmd("G0{}{}".format(ax, fmt(back, 3)))
        b = yield Probe("G38.2{}{} F{}".format(ax, fmt(t, 3), fmt(ff, 1)))
        c = (a[i] + b[i]) / 2.0
        centre[ax] = c
        yield Cmd("G90")
        yield Cmd("G53G1{}{} F{}".format(ax, fmt(c, 4), fmt(p["travel_feed"], 1)))
        yield Cmd("G91")
    yield Sync()
    zero = "".join("{}0".format(ax) for ax in set_axes.upper() if ax in "XY")
    if zero:
        yield Cmd("G10L20P0" + zero)
    yield Cmd("G90")
    return centre


def probe_corner_xyz(params=None, status=None):
    """BitZero V2 lower-left corner: X/Y from the bore centre, then Z on the plate top."""
    p = _p(BITZERO_V2, params)
    thickness = p.get("thickness", p["corner_thickness"])
    centre = yield from probe_bore_center(p, status, "XY")
    yield Cmd("G91")
    yield Cmd("G0Z{}".format(fmt(thickness, 3)))
    yield Cmd("G1X{}Y{} F{}".format(fmt(p["over_plate"], 3), fmt(p["over_plate"], 3),
                                    fmt(p["travel_feed"], 1)))
    prb = yield from _probe_touch("Z", -(thickness + 2.0), p["fast_feed"], p["slow_feed"], 2.0)
    st = yield Sync()
    over = st.mpos[2] - prb[2]
    yield Cmd("G10L20P0Z{}".format(fmt(thickness + over, 4)))
    yield Cmd("G0Z{}".format(fmt(p["retract"], 3)))
    yield Cmd("G90")
    return "X/Y zero at the bore centre {}, Z zero {} mm below the plate top".format(
        tuple(round(v, 3) for v in centre.values()), fmt(thickness, 3))


def bitsetter_measure(params=None, status=None, homed=True):
    """Probe the BitSetter in machine coordinates; returns the slow-touch PRB machine Z."""
    p = _p(BITSETTER, params)
    if not homed:
        raise RuntimeError("Home the machine first: the BitSetter is found in machine coordinates.")
    if p["x"] is None or p["y"] is None:
        raise RuntimeError("Set the BitSetter location first (jog over the button, then "
                           "'Use current position').")
    check_probe_clear(status)
    yield Cmd("M5")
    yield Cmd("G21G90")
    yield Cmd("G53G0Z{}".format(fmt(p["safe_z"], 3)))
    yield Cmd("G53G0X{}Y{}".format(fmt(p["x"], 3), fmt(p["y"], 3)))
    yield Cmd("G91")
    prb = yield from _probe_touch("Z", -p["travel"], p["fast_feed"], p["slow_feed"], p["backoff"])
    yield Cmd("G90")
    yield Cmd("G53G0Z{}".format(fmt(p["safe_z"], 3)))
    yield Sync()
    return prb[2]


def default_bitsetter_xy(travel_x, travel_y):
    """Pre-position near the front-right corner (machine coords, Shapeoko homes back-right = 0,0),
    10 mm in from X0 and 15 mm in from the front. Only a starting point for jogging."""
    return (-10.0, -float(travel_y) + 15.0)


def front_center_xy(travel_x, travel_y):
    """Front-centre tool change position (machine coords), 15 mm in from the front."""
    return (-float(travel_x) / 2.0, -float(travel_y) + 15.0)


def tool_change_xy(mode, bitsetter_xy=None, travel=None):
    """Where the router parks for a bit swap: 'bitsetter' (front-right, next to the BitSetter, as
    Carbide Motion does), 'front' (front centre) or 'stay' (just raise Z). None = stay."""
    if mode == "bitsetter" and bitsetter_xy and bitsetter_xy[0] is not None:
        return tuple(bitsetter_xy)
    if mode == "front" and travel and travel[0] and travel[1]:
        return front_center_xy(travel[0], travel[1])
    return None


def tool_change_go(params=None, homed=True, change_xy=None):
    """Retract (G53 safe Z when homed, else +5 mm relative), spindle off, optional move to the
    tool-change position (machine X/Y). Returns the work X/Y to come back to."""
    p = _p(BITSETTER, params)
    st = yield Sync()
    back = (st.wpos[0], st.wpos[1])
    yield Cmd("M5")
    for line in raise_z_lines(homed, p["safe_z"], st.mpos[2]):
        yield Cmd(line)
    if homed and change_xy and change_xy[0] is not None:
        yield Cmd("G53G0X{}Y{}".format(fmt(change_xy[0], 3), fmt(change_xy[1], 3)))
    yield Sync()
    return back


def tool_change_finish(params=None, status=None, homed=True, reference=None, back_xy=None,
                       restore="G90G21", use_bitsetter=True):
    """After the user swapped the bit: measure on the BitSetter (if enabled and a reference
    exists), shift work Z by the length difference, return to the saved X/Y at safe height and
    restore the job's modal state. Returns the new reference trigger height (or None)."""
    p = _p(BITSETTER, params)
    new_ref = reference
    if use_bitsetter and reference is not None:
        z = yield from bitsetter_measure(p, status, homed)
        st = yield Sync()
        delta = z - reference          # longer bit -> triggers higher -> positive delta
        yield Cmd("G10L20P0Z{}".format(fmt(st.wpos[2] - delta, 4)))
        new_ref = z
    if back_xy is not None:
        yield Cmd("G90G21")
        yield Cmd("G0X{}Y{}".format(fmt(back_xy[0], 4), fmt(back_xy[1], 4)))
    yield Cmd(restore or "G90G21")
    yield Sync()
    return new_ref


def raise_z_lines(homed, safe_z=-5.0, mpos_z=None):
    """Lines that only ever move Z up: to G53 safe_z when homed (skipped if already above it),
    else 5 mm up relative."""
    if homed:
        if mpos_z is not None and mpos_z >= safe_z - 1e-6:
            return []
        return ["G21G90", "G53G0Z{}".format(fmt(safe_z, 3))]
    return ["G21G91", "G0Z5", "G90"]


def safe_stop_lines(homed, raise_z=True, mpos_z=None):
    lines = ["M5"]
    if raise_z:
        lines += raise_z_lines(homed, mpos_z=mpos_z)
    return lines


def go_to_zero(status, homed, safe_z=-5.0, clearance=5.0):
    """Raise Z first (top of travel when homed, else to work Z >= clearance), then X0 Y0.
    Z is left up; lower it yourself."""
    if homed:
        yield Cmd("G21G90")
        if status is None or status.mpos is None or status.mpos[2] < safe_z:
            yield Cmd("G53G0Z{}".format(fmt(safe_z, 3)))
    else:
        wz = status.wpos[2] if status is not None and status.wpos else 0.0
        yield Cmd("G21G90")
        yield Cmd("G0Z{}".format(fmt(max(wz, clearance), 3)))
    yield Cmd("G0X0Y0")
    yield Sync()
    return "At X0 Y0 (Z left raised)"
