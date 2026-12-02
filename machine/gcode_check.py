"""Pre-run analysis of a G-code file: extents (work coordinates, mm), tools, tool changes,
per-line time estimate, and checks against the machine (profile bed size, GRBL soft-limit
envelope from $130-$132 + the current work offset).

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import math

from machine.stream import split_comment, words

DEFAULT_RAPID = 5000.0   # mm/min when $110-$112 are unknown


class GcodeInfo:
    def __init__(self):
        self.lines = 0
        self.motion_lines = 0
        self.min = [None, None, None]
        self.max = [None, None, None]
        self.tools = []
        self.tool_changes = 0
        self.pauses = 0
        self.units = None
        self.line_times = []
        self.est_seconds = 0.0
        self.long_lines = []
        self.uses_g53 = False
        self.spindle_max = 0.0
        self.max_feed = 0.0

    @property
    def has_motion(self):
        return self.min[0] is not None

    def size(self):
        if not self.has_motion:
            return (0.0, 0.0, 0.0)
        return tuple(self.max[i] - self.min[i] for i in range(3))

    def extend(self, p):
        for i in range(3):
            v = p[i]
            if self.min[i] is None or v < self.min[i]:
                self.min[i] = v
            if self.max[i] is None or v > self.max[i]:
                self.max[i] = v


def _arc_points(start, end, center, cw, n=24):
    sx, sy = start[0] - center[0], start[1] - center[1]
    ex, ey = end[0] - center[0], end[1] - center[1]
    r = math.hypot(sx, sy)
    a0 = math.atan2(sy, sx)
    a1 = math.atan2(ey, ex)
    if cw:
        if a1 >= a0 - 1e-9:
            a1 -= 2 * math.pi
    else:
        if a1 <= a0 + 1e-9:
            a1 += 2 * math.pi
    pts = []
    for k in range(1, n + 1):
        t = k / float(n)
        a = a0 + (a1 - a0) * t
        z = start[2] + (end[2] - start[2]) * t
        pts.append((center[0] + r * math.cos(a), center[1] + r * math.sin(a), z))
    return pts, abs(a1 - a0) * r


def analyze(lines, rapid_rates=None):
    """Walk the program in work coordinates (mm). rapid_rates: (x, y, z) mm/min from $110-$112."""
    info = GcodeInfo()
    rapid = min(rapid_rates) if rapid_rates else DEFAULT_RAPID
    scale = 1.0
    absolute = True
    motion = 0
    feed = None
    pos = [0.0, 0.0, 0.0]
    started = False
    for raw in lines:
        info.lines += 1
        code, comment = split_comment(raw.rstrip("\r\n"))
        code = "".join(code.split()).upper()
        t_line = 0.0
        if not code or code == "%":
            info.line_times.append(0.0)
            continue
        if len(code) > 80:
            info.long_lines.append(info.lines)
        ws = words(code)
        g = [v for l, v in ws if l == "G"]
        m = [v for l, v in ws if l == "M"]
        axes = {l: v for l, v in ws if l in "XYZ"}
        arc = {l: v for l, v in ws if l in "IJKR"}
        machine_coords = 53 in g
        if machine_coords:
            info.uses_g53 = True
        for v in g:
            if v == 20:
                scale = 25.4
                info.units = info.units or "inch"
            elif v == 21:
                scale = 1.0
                info.units = info.units or "mm"
            elif v == 90:
                absolute = True
            elif v == 91:
                absolute = False
            elif v in (0, 1, 2, 3):
                motion = int(v)
        for l, v in ws:
            if l == "F":
                feed = v * scale
                info.max_feed = max(info.max_feed, feed)
            elif l == "S":
                info.spindle_max = max(info.spindle_max, v)
            elif l == "T":
                if int(v) not in info.tools:
                    info.tools.append(int(v))
        if 6 in m:
            info.tool_changes += 1
        if 0 in m or 1 in m:
            info.pauses += 1
        if axes and not machine_coords and not (38.2 in g or 38.3 in g or 10 in g or 92 in g or 28 in g or 30 in g):
            target = list(pos)
            for i, ax in enumerate("XYZ"):
                if ax in axes:
                    target[i] = axes[ax] * scale if absolute else pos[i] + axes[ax] * scale
            first = not started
            started = True
            if motion in (2, 3) and ("I" in arc or "J" in arc):
                center = (pos[0] + arc.get("I", 0.0) * scale, pos[1] + arc.get("J", 0.0) * scale)
                pts, length = _arc_points(pos, target, center, motion == 2)
                for p in pts:
                    info.extend(p)
                dist = math.hypot(length, target[2] - pos[2])
            else:
                if not first:
                    info.extend(pos)
                info.extend(target)
                dist = math.dist(pos, target)
            rate = rapid if motion == 0 else (feed or 1000.0)
            t_line = dist / rate * 60.0 if rate > 0 else 0.0
            info.motion_lines += 1
            pos = target
        for l, v in ws:
            if l == "G" and v == 4:
                p = dict(ws).get("P", 0.0)
                t_line += p
        info.line_times.append(t_line)
        info.est_seconds += t_line
    return info


def check_bounds(info, work_area=None, wco=None, travel=None, homed=False, positive_space=False):
    """Warnings for a program. work_area: (x, y, z) mm of the machine profile (job size check).
    wco + travel + homed: check every extent against the GRBL machine envelope
    [-travel, 0] (or [0, travel]) at the current work zero."""
    warn = []
    if not info.has_motion:
        warn.append("The file has no moves.")
        return warn
    size = info.size()
    if work_area:
        for i, ax in enumerate("XYZ"):
            if work_area[i] and size[i] > work_area[i] + 1e-6:
                warn.append("{} travel of the job ({:.1f} mm) is larger than the machine's {} work "
                            "area ({:.1f} mm).".format(ax, size[i], ax, work_area[i]))
    if wco is not None and travel and homed:
        for i, ax in enumerate("XYZ"):
            if not travel[i]:
                continue
            lo, hi = (0.0, travel[i]) if positive_space else (-travel[i], 0.0)
            mn = info.min[i] + wco[i]
            mx = info.max[i] + wco[i]
            if mn < lo - 1e-3:
                warn.append("At the current zero the job reaches {} {:.1f} mm past the machine's "
                            "{} limit.".format(ax, lo - mn, "low" if not positive_space else "start"))
            if mx > hi + 1e-3:
                warn.append("At the current zero the job reaches {} {:.1f} mm past the machine's "
                            "{} limit{}.".format(ax, mx - hi, "top" if ax == "Z" else "high",
                                                 " (Z would hit the top switch - lower the "
                                                 "clearance height or re-zero)" if ax == "Z" else ""))
    elif wco is not None and not homed:
        warn.append("The machine is not homed, so the job can't be checked against the travel "
                    "limits.")
    if info.min[2] is not None and info.min[2] < -60:
        warn.append("The job cuts {:.1f} mm below Z zero - check the zero and the depths."
                    .format(-info.min[2]))
    if info.long_lines:
        warn.append("{} line(s) are longer than GRBL's 80-character limit (first: line {})."
                    .format(len(info.long_lines), info.long_lines[0]))
    if info.uses_g53:
        warn.append("The file uses G53 machine-coordinate moves; check them before running.")
    return warn


def format_duration(seconds):
    if seconds is None:
        return "--"
    seconds = int(round(seconds))
    h, r = divmod(seconds, 3600)
    m, s = divmod(r, 60)
    return "{}:{:02d}:{:02d}".format(h, m, s) if h else "{}:{:02d}".format(m, s)
