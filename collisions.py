"""Collision and gouge checks for toolpaths (Simulate panel, Post, Send to Machine).

Runs the cutting simulation in order and looks at every move against the stock as it is at that moment:

* **rapid through stock** (error): a G0 whose bit would be inside uncut material,
* **rapid below safe height** (warning): a G0 that travels sideways closer than *clearance* mm to the top of
  the uncut stock (rapids inside an already cleared pocket are not flagged),
* **cut deeper than the flute** (warning): the tip is deeper below the surrounding stock than the bit's
  cutting-edge height,
* **shank hits stock** (error): material above the flutes inside the shank radius (holder / collet nut
  are not modelled - only the shank cylinder, when the tool library gives its diameter),
* **cuts below the stock bottom** (error): the tip goes more than *bottom_tol* mm under the stock (into the
  spoilboard); small allowances for cutting all the way through are tolerated.

Needs numpy only. G-code text can be checked too (``check_gcode``), so Send to Machine can warn about
files made elsewhere.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import math

import numpy as np

import simulation as sim

RAPID_STOCK = "rapid-stock"
RAPID_LOW = "rapid-low"
FLUTE = "flute"
SHANK = "shank"
BOTTOM = "bottom"
ERROR, WARNING = "error", "warning"
SEVERITY = {RAPID_STOCK: ERROR, RAPID_LOW: WARNING, FLUTE: WARNING, SHANK: ERROR, BOTTOM: ERROR}
TITLES = {
    RAPID_STOCK: "Rapid move through stock",
    RAPID_LOW: "Rapid move below safe height",
    FLUTE: "Cut deeper than the flute length",
    SHANK: "Shank hits the stock",
    BOTTOM: "Cut below the stock bottom",
}


class Settings:
    def __init__(self, clearance=1.0, bottom_tol=0.5, flute_tol=0.1, enabled=True):
        self.clearance = float(clearance)       # rapids must clear stock top by this much when moving sideways
        self.bottom_tol = float(bottom_tol)     # allowed overcut into the spoilboard
        self.flute_tol = float(flute_tol)
        self.enabled = enabled


PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/FreeShapeoko/Collisions"


def load_settings():
    try:
        import FreeCAD as App
        g = App.ParamGet(PARAM_PATH)
        return Settings(g.GetFloat("Clearance", 1.0), g.GetFloat("BottomTol", 0.5), 0.1, g.GetBool("Enabled", True))
    except Exception:
        return Settings()


def save_settings(st):
    try:
        import FreeCAD as App
        g = App.ParamGet(PARAM_PATH)
        g.SetFloat("Clearance", st.clearance)
        g.SetFloat("BottomTol", st.bottom_tol)
        g.SetBool("Enabled", bool(st.enabled))
    except Exception:
        pass


class Issue:
    """All the moves of one kind in one toolpath, folded together."""

    def __init__(self, kind, label, step, pos, measure, line=None):
        self.kind, self.label, self.step, self.pos = kind, label, step, pos
        self.count = 1
        self.worst = measure
        self.line = line
        self.positions = [pos]

    @property
    def severity(self):
        return SEVERITY[self.kind]

    def add(self, pos, measure):
        self.count += 1
        self.worst = max(self.worst, measure)
        if len(self.positions) < 60:
            self.positions.append(pos)

    def message(self):
        where = "%s: " % self.label if self.label else ""
        n = "" if self.count == 1 else " (%d places)" % self.count
        at = " at X%.1f Y%.1f Z%.1f" % tuple(self.pos)
        if self.line:
            at += ", line %d" % self.line
        w = self.worst
        if self.kind == RAPID_STOCK:
            body = "rapid goes up to %.1f mm into uncut stock" % w
        elif self.kind == RAPID_LOW:
            body = "rapid travels sideways over the stock %.1f mm below the safe height (stock top + clearance)" % w
        elif self.kind == FLUTE:
            body = "cuts %.1f mm into the stock, deeper than the flute" % w
        elif self.kind == SHANK:
            body = "shank is %.1f mm inside material above the flutes" % w
        else:
            body = "cuts %.1f mm below the stock bottom" % w
        return "%s%s - %s%s%s" % (where, TITLES[self.kind], body, at, n)


def _record(issues, kind, label, step, pos, measure, line=None):
    key = (label, kind)
    if key in issues:
        issues[key].add(pos, measure)
    else:
        issues[key] = Issue(kind, label, step, pos, measure, line)


def _eff(h, r):
    """Radius used for "is the bit inside material" tests: 10% under the real one, minus 3/4 of a grid cell
    (the stamped cut is snapped to the grid), so a bit standing in its own hole does not hit the hole's wall."""
    return max(r * 0.9 - 0.75 * h.cell, 0.0)


_TAPERED = ("VBit", "Chamfer", "BallEnd", "RoundOver")


def _inside_tapered(h, bit, xs, ys, zs):
    """Which sample points have a V-bit / chamfer / ball-nose bit (tip at xs, ys, zs) inside uncut material.

    A flat "cylinder as wide as the bit" is wrong for these: the bit is narrow near its tip, so backing out of
    the groove it just cut (or running along it) is fine even though the groove's walls are higher than the tip.
    The bit is inside material only where the stock surface at distance d from the axis is higher than the
    bit's own surface there (tip height + profile height at d). The profile is looked up a little further out
    (one grid cell) because the stamped groove is snapped to the grid."""
    reff = _eff(h, bit.radius)
    offs = [(0.0, 0.0, 0.0)]
    for f in (0.5, 1.0):
        d = reff * f
        if d > h.cell * 0.5:
            offs += [(d, 0.0, d), (-d, 0.0, d), (0.0, d, d), (0.0, -d, d)]
            if f == 1.0:
                e = d * math.sqrt(0.5)
                offs += [(e, e, d), (-e, e, d), (e, -e, d), (-e, -e, d)]
    inside = np.zeros(len(xs), dtype=bool)
    for dx, dy, d in offs:
        i = np.rint((xs + dx - h.x0) / h.cell).astype(int)
        j = np.rint((ys + dy - h.y0) / h.cell).astype(int)
        ok = (i >= 0) & (i < h.nx) & (j >= 0) & (j < h.ny)
        vals = np.where(ok, h.z[np.clip(j, 0, h.ny - 1), np.clip(i, 0, h.nx - 1)], -np.inf)
        inside |= zs + float(bit.height(d + h.cell)) < vals - 0.02
    return inside


def _check_toolpath(h, tp, step0, st, issues):
    """Walk *tp* on height-map *h* (cutting as it goes); record issues."""
    bit = tp.bit
    r = bit.radius
    top = h.top
    flute = bit.flute_length
    shank_r = (bit.shank_diameter or 0) / 2.0
    for n, m in enumerate(tp.moves, 1):
        step = step0 + n
        (x0, y0, z0), (x1, y1, z1) = m.p0, m.p1
        if m.rapid:
            length = m.length()
            if length > 0:
                k = int(min(max(math.ceil(length / h.cell), 1), 400))
                t = np.linspace(0.0, 1.0, k + 1)
                xs, ys, zs = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, z0 + (z1 - z0) * t
                surf = h.surface_samples(xs, ys, _eff(h, r))
                if bit.kind in _TAPERED:
                    inside = _inside_tapered(h, bit, xs, ys, zs)
                else:
                    inside = zs < surf - 0.02
                # below the bottom is the 'bottom' check's business
                inside &= zs >= h.bottom - 1e-6
                if inside.any():
                    i = int(np.argmax(inside))
                    _record(issues, RAPID_STOCK, tp.label, step, (xs[i], ys[i], zs[i]),
                            float((surf - zs)[inside].max()), m.line)
                elif math.hypot(x1 - x0, y1 - y0) > 0.01:
                    low = (zs < top + st.clearance - 1e-6) & (surf > top - 0.05)       # skimming uncut stock
                    if low.any():
                        i = int(np.argmax(low))
                        _record(issues, RAPID_LOW, tp.label, step, (xs[i], ys[i], zs[i]),
                                float(top + st.clearance - zs[low].min()), m.line)
            continue
        # cutting move: judge the tip at its end against the stock before this move cuts it
        if z1 < h.bottom - st.bottom_tol - 1e-6:
            _record(issues, BOTTOM, tp.label, step, (x1, y1, z1), h.bottom - z1, m.line)
        if flute:
            engaged = h.surface_max(x1, y1, r * 1.5) - z1        # below the stock around the bit's own hole
            if engaged > flute + st.flute_tol:
                _record(issues, FLUTE, tp.label, step, (x1, y1, z1), engaged, m.line)
            if shank_r > 0:
                above = h.surface_max(x1, y1, _eff(h, shank_r)) - (z1 + flute)
                if above > st.flute_tol:
                    _record(issues, SHANK, tp.label, step, (x1, y1, z1), above, m.line)
        h.cut(bit, m)


def check_simulation(simulation, settings=None):
    """Issues for the enabled toolpaths of a Simulation, in run order."""
    st = settings or Settings()
    if not st.enabled:
        return []
    h = simulation.base.copy()
    issues = {}
    step = 0
    for tp in simulation.active():
        _check_toolpath(h, tp, step, st, issues)
        step += len(tp.moves)
    order = {RAPID_STOCK: 0, SHANK: 1, BOTTOM: 2, FLUTE: 3, RAPID_LOW: 4}
    return sorted(issues.values(), key=lambda i: (i.step, order[i.kind]))


def messages(issues):
    return [i.message() for i in issues]


# --------------------------------------------------------------------------------------
# G-code input
# --------------------------------------------------------------------------------------

class _Cmd:
    def __init__(self, name, line, **params):
        self.Name, self.Parameters, self.line = name, params, line


def gcode_toolpaths(lines, tools=None, default_bit=None):
    """Toolpaths (one per tool) from G-code lines (mm or inch, absolute or incremental, G0-G3, G4, G81-G83).
    *tools*: {tool number: Bit}."""
    from machine.stream import split_comment, words
    tools = tools or {}
    default_bit = default_bit or sim.Bit("EndMill", 0.1)
    scale, absolute, motion, feed = 1.0, True, None, None
    pos = [0.0, 0.0, 10.0]
    groups = []          # [tool number, [cmds]]
    cur = [None, []]
    groups.append(cur)
    pending_tool = None
    for ln, raw in enumerate(lines, 1):
        code, _c = split_comment(raw.rstrip("\r\n"))
        code = "".join(code.split()).upper()
        if not code or code == "%":
            continue
        ws = words(code)
        g = [v for l, v in ws if l == "G"]
        m = [v for l, v in ws if l == "M"]
        for l, v in ws:
            if l == "T":
                pending_tool = int(v)
        if 6 in m and pending_tool is not None:
            cur = [pending_tool, []]
            groups.append(cur)
        axes = {l: v for l, v in ws if l in "XYZ"}
        arc = {l: v for l, v in ws if l in "IJKR"}
        if 53 in g or any(v in g for v in (10, 28, 30, 38.2, 38.3, 92)):
            continue
        for v in g:
            if v == 20:
                scale = 25.4
            elif v == 21:
                scale = 1.0
            elif v == 90:
                absolute = True
            elif v == 91:
                absolute = False
            elif v in (0, 1, 2, 3, 81, 82, 83):
                motion = int(v)
            elif v in (98, 99):
                cur[1].append(_Cmd("G%d" % v, ln))
        for l, v in ws:
            if l == "F":
                feed = v * scale
        if 4 in g:
            p = dict(ws).get("P", 0.0)
            cur[1].append(_Cmd("G4", ln, P=p))
        if axes and motion is not None:
            tgt = list(pos)
            for i, ax in enumerate("XYZ"):
                if ax in axes:
                    tgt[i] = axes[ax] * scale if absolute else pos[i] + axes[ax] * scale
            params = {"X": tgt[0], "Y": tgt[1], "Z": tgt[2]}
            if feed:
                params["F"] = feed
            if motion in (2, 3):
                params["I"] = arc.get("I", 0.0) * scale
                params["J"] = arc.get("J", 0.0) * scale
            if motion in (81, 82, 83):
                params["R"] = arc.get("R", pos[2] / scale) * scale
                if "P" in dict(ws):
                    params["P"] = dict(ws)["P"]
            cur[1].append(_Cmd("G%d" % motion, ln, **params))
            pos = tgt
    out = []
    p = (0.0, 0.0, 10.0)
    for num, cmds in groups:
        if not cmds:
            continue
        moves, p = sim.moves_from_commands(cmds, p, default_feed=feed or 1000.0)
        moves = sim.split_moves(moves, 4.0)
        bit = tools.get(num, default_bit)
        label = "T%d" % num if num is not None else "G-code"
        out.append(sim.Toolpath(label, bit, moves, "", num or 0))
    return out


def stock_for_gcode(toolpaths, job=None, pad=2.0):
    """(xmin, ymin, xmax, ymax, top, bottom or None): the job's stock when the cuts fit inside it, otherwise a
    block under the cuts' own XY extents with its top at Z0 and no known bottom."""
    xs, ys = [], []
    for tp in toolpaths:
        for m in tp.moves:
            if not m.rapid:
                xs += [m.p0[0], m.p1[0]]
                ys += [m.p0[1], m.p1[1]]
    if not xs:
        return None
    if job is not None:
        try:
            bb = job.Stock.Shape.BoundBox
            slack = pad + max((tp.bit.radius for tp in toolpaths), default=0)
            if (min(xs) >= bb.XMin - slack and max(xs) <= bb.XMax + slack and
                    min(ys) >= bb.YMin - slack and max(ys) <= bb.YMax + slack):
                return (bb.XMin, bb.YMin, bb.XMax, bb.YMax, bb.ZMax, bb.ZMin)
        except Exception:
            pass
    return (min(xs), min(ys), max(xs), max(ys), 0.0, None)


def is_rotary_gcode(lines):
    """True for a wrapped (rotary) program: the post's "; Rotary:" header or an A-axis word. Its Y / A values
    are degrees, so the flat stock checks do not apply."""
    import re
    for ln in lines or []:
        t = ln.strip()
        if t.startswith(";") and t[1:].strip().lower().startswith("rotary:"):
            return True
        code = t.split(";")[0].split("(")[0]
        if re.match(r"(?i)^N?\d*\s*G0?[0-3]\b", code) and re.search(r"(?i)\bA-?\.?\d", code):
            return True
    return False


def check_gcode(lines, job=None, settings=None, cell=1.0):
    """Issues for a G-code program. With a job, tools are looked up by tool number in its tool controllers
    and the stock comes from it when the cuts fit inside; otherwise every bit is a point and the stock
    is a block of Z0 under the cuts' extents."""
    st = settings or load_settings()
    if not st.enabled or is_rotary_gcode(lines):
        return []
    tools = {}
    if job is not None:
        try:
            for tc in job.Tools.Group:
                tools[int(tc.ToolNumber)] = sim._bit_from_tc(tc)
        except Exception:
            tools = {}
    tps = gcode_toolpaths(lines, tools)
    box = stock_for_gcode(tps, job)
    if box is None:
        return []
    bottom = box[5] if box[5] is not None else box[4] - 10000.0
    s = sim.Simulation(tps, box[:4], top=box[4], bottom=bottom, cell=cell, max_cells=160_000)
    return check_simulation(s, st)


def job_issues(job, settings=None, cell=1.0):
    """Issues for a CAM job (all usable operations)."""
    return check_simulation(sim.from_job(job, cell=cell), settings or load_settings())
