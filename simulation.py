"""Material-removal simulation and run-time estimates for FreeShapeoko toolpaths.

A height-map of the stock (top surface, Z up, millimetres) is cut by stamping the bit's profile
along every feed move, in the order the machine would run them. Flat end mills, ball end mills and V-bits
(and anything else, as a flat bit) are modelled; the machine is not (no acceleration, no deflection).
Rapids are free-air moves and do not cut, so a plunge through the stock on a G0 would not show.

* ``moves_from_commands``: Path commands -> straight segments (arcs and drill cycles expanded)
* ``estimate_seconds``: per-toolpath run time from feed / rapid speeds, dwells and tool changes
* ``HeightMap``: the cut stock; ``Simulation``: ordered toolpaths with checkpoints for scrubbing
* ``shade`` / ``mesh``: wood-like colours (grain + fresh-cut tint) and a triangle mesh for the 3D view

Pure Python + numpy except ``from_job`` (needs FreeCAD objects).

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

import numpy as np

DEFAULT_RAPID_MM_MIN = 5000.0       # Shapeoko GRBL rapid, conservative
DEFAULT_TOOL_CHANGE_S = 30.0        # manual bit change + re-zero by the sender
DEFAULT_SPINUP_S = 3.0              # router spin-up dwell after each tool change


# --------------------------------------------------------------------------------------
# Path commands -> segments
# --------------------------------------------------------------------------------------

class Move:
    """One straight piece of tool motion. Points are (x, y, z) in mm."""
    __slots__ = ("p0", "p1", "rapid", "feed", "dwell", "line")

    def __init__(self, p0, p1, rapid, feed, dwell=0.0, line=None):
        self.p0, self.p1, self.rapid, self.feed, self.dwell, self.line = p0, p1, rapid, feed, dwell, line

    def length(self):
        return math.dist(self.p0, self.p1)


def _arc_points(p0, p1, i, j, cw, deflection=0.05):
    cx, cy = p0[0] + i, p0[1] + j
    r = math.hypot(p0[0] - cx, p0[1] - cy)
    a0 = math.atan2(p0[1] - cy, p0[0] - cx)
    a1 = math.atan2(p1[1] - cy, p1[0] - cx)
    if cw:
        while a1 >= a0 - 1e-12:
            a1 -= 2 * math.pi
    else:
        while a1 <= a0 + 1e-12:
            a1 += 2 * math.pi
    if r < 1e-9:
        return [p1]
    step = 2 * math.acos(max(0.0, 1 - deflection / r)) if r > deflection else math.pi / 4
    n = max(2, int(abs(a1 - a0) / max(step, 1e-3)) + 1)
    return [(cx + r * math.cos(a0 + (a1 - a0) * k / n), cy + r * math.sin(a0 + (a1 - a0) * k / n),
             p0[2] + (p1[2] - p0[2]) * k / n) for k in range(1, n + 1)]


def moves_from_commands(commands, start=(0.0, 0.0, 10.0), default_feed=1000.0):
    """Expand Path commands (name + parameters, absolute coordinates, mm, F in mm/min) into Moves.
    Returns (moves, last_point). Handles G0/G1/G2/G3 (XY plane), G4 dwell and the drilling cycles
    G81/G82/G83 (as plunge + retract); other commands are ignored."""
    pos = tuple(float(v) for v in start)
    feed = float(default_feed)
    out = []
    retract = "G98"
    first_new = 0
    for c in commands:
        first_new = len(out)
        name = c.Name.upper()
        p = c.Parameters
        if name in ("G0", "G00", "G1", "G01"):
            if "F" in p and name in ("G1", "G01"):
                feed = float(p["F"]) or feed
            nxt = (float(p.get("X", pos[0])), float(p.get("Y", pos[1])), float(p.get("Z", pos[2])))
            if nxt != pos:
                out.append(Move(pos, nxt, name in ("G0", "G00"), feed))
            pos = nxt
        elif name in ("G2", "G02", "G3", "G03"):
            if "F" in p:
                feed = float(p["F"]) or feed
            nxt = (float(p.get("X", pos[0])), float(p.get("Y", pos[1])), float(p.get("Z", pos[2])))
            pts = _arc_points(pos, nxt, float(p.get("I", 0.0)), float(p.get("J", 0.0)), name in ("G2", "G02"))
            prev = pos
            for q in pts:
                out.append(Move(prev, q, False, feed))
                prev = q
            pos = nxt
        elif name in ("G4", "G04"):
            out.append(Move(pos, pos, True, feed, dwell=float(p.get("P", 0.0))))
        elif name in ("G98", "G99"):
            retract = name
        elif name in ("G81", "G82", "G83"):
            x, y = float(p.get("X", pos[0])), float(p.get("Y", pos[1]))
            z = float(p.get("Z", pos[2]))
            r = float(p.get("R", pos[2]))
            if "F" in p:
                feed = float(p["F"]) or feed
            top = (x, y, max(r, pos[2]) if retract == "G99" else r)
            if (x, y) != pos[:2]:
                out.append(Move(pos, (x, y, pos[2]), True, feed))
            out.append(Move((x, y, pos[2]), top, True, feed))
            out.append(Move(top, (x, y, z), False, feed))
            if name == "G82" and p.get("P"):
                out.append(Move((x, y, z), (x, y, z), True, feed, dwell=float(p["P"])))
            out.append(Move((x, y, z), top, True, feed))
            pos = top
        ln = getattr(c, "line", None)
        if ln is not None:
            for m in out[first_new:]:
                m.line = ln
    return out, pos


def estimate_seconds(moves, rapid_mm_min=DEFAULT_RAPID_MM_MIN):
    """Seconds to run *moves*: length / feed (rapids at *rapid_mm_min*) plus dwells."""
    t = 0.0
    for m in moves:
        t += m.dwell
        n = m.length()
        if n > 0:
            speed = rapid_mm_min if m.rapid else (m.feed or DEFAULT_RAPID_MM_MIN)
            t += n / speed * 60.0
    return t


def split_moves(moves, max_len=4.0):
    """Cut feed moves longer than *max_len* mm into equal pieces, so playback steps are smooth.
    Rapids and dwells are kept whole."""
    out = []
    for m in moves:
        n = m.length()
        if m.rapid or n <= max_len:
            out.append(m)
            continue
        k = int(math.ceil(n / max_len))
        prev = m.p0
        for i in range(1, k + 1):
            q = tuple(a + (b - a) * i / k for a, b in zip(m.p0, m.p1))
            out.append(Move(prev, q, False, m.feed, line=m.line))
            prev = q
    return out


def format_duration(seconds):
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h:
        return "%d:%02d:%02d" % (h, m, sec)
    return "%d:%02d" % (m, sec)


# --------------------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------------------

class Bit:
    """Cutting profile: height of the bit's surface above its tip at radius r."""

    def __init__(self, kind="EndMill", diameter=6.35, angle=90.0, tip_diameter=0.0,
                 flute_length=None, shank_diameter=None, name="", corner_radius=0.0):
        self.kind = kind
        self.name = name
        self.flute_length = float(flute_length) if flute_length else None     # cutting edge height, mm
        self.shank_diameter = float(shank_diameter) if shank_diameter else None
        self.radius = max(float(diameter) / 2.0, 0.05)
        self.angle = float(angle or 90.0)
        self.tip_radius = max(float(tip_diameter or 0.0) / 2.0, 0.0)
        # round-over bit: concave quarter circle of this radius from the tip edge out (and up)
        self.corner_radius = max(float(corner_radius or 0.0), 0.0)

    def height(self, r):
        r = np.asarray(r, dtype=float)
        if self.kind == "BallEnd":
            rr = self.radius
            return rr - np.sqrt(np.maximum(rr * rr - np.minimum(r, rr) ** 2, 0.0))
        if self.kind in ("VBit", "Chamfer"):
            t = math.tan(math.radians(self.angle) / 2.0)
            return np.maximum(r - self.tip_radius, 0.0) / max(t, 1e-3)
        if self.kind == "RoundOver" and self.corner_radius > 0:
            rr = self.corner_radius
            u = np.clip(self.tip_radius + rr - r, 0.0, rr)          # distance in from the flank arc's centre
            return np.where(r <= self.tip_radius, 0.0, np.sqrt(np.maximum(rr * rr - u * u, 0.0)))
        return np.zeros_like(r)

    @classmethod
    def from_tool(cls, tool):
        """From a tool-library dict (geometry: diameter, angle, tip_diameter) or a CAM tool controller."""
        if isinstance(tool, dict):
            g = tool.get("geometry", {})
            return cls(tool.get("type", "EndMill"), g.get("diameter", 6.35), g.get("angle", 90),
                       g.get("tip_diameter", 0.0), g.get("cutting_edge_height"), g.get("shank_diameter"),
                       tool.get("name", ""), g.get("radius", 0.0) if tool.get("type") == "RoundOver" else 0.0)
        return cls()


# --------------------------------------------------------------------------------------
# Height map
# --------------------------------------------------------------------------------------

class HeightMap:
    def __init__(self, xmin, ymin, xmax, ymax, top=0.0, bottom=None, cell=1.0, max_cells=600_000):
        cell = float(cell)
        while ((xmax - xmin) / cell + 1) * ((ymax - ymin) / cell + 1) > max_cells:
            cell *= 1.25
        self.cell = cell
        self.x0, self.y0 = float(xmin), float(ymin)
        self.nx = int(math.ceil((xmax - xmin) / cell)) + 1
        self.ny = int(math.ceil((ymax - ymin) / cell)) + 1
        self.top = float(top)
        self.bottom = float(bottom) if bottom is not None else self.top - 10.0
        self.z = np.full((self.ny, self.nx), self.top, dtype=np.float32)
        self._prof_cache = {}

    def copy(self):
        h = HeightMap.__new__(HeightMap)
        h.__dict__.update(self.__dict__)
        h.z = self.z.copy()
        h._prof_cache = self._prof_cache
        return h

    def xs(self):
        return self.x0 + np.arange(self.nx) * self.cell

    def ys(self):
        return self.y0 + np.arange(self.ny) * self.cell

    def z_at(self, x, y):
        i = int(round((x - self.x0) / self.cell))
        j = int(round((y - self.y0) / self.cell))
        return float(self.z[min(max(j, 0), self.ny - 1), min(max(i, 0), self.nx - 1)])

    def surface_max(self, x, y, r):
        """Highest stock surface within radius *r* of (x, y); -inf where there is no stock."""
        cs = self.cell
        ci = int(round((x - self.x0) / cs))
        cj = int(round((y - self.y0) / cs))
        k = int(math.floor(r / cs))
        i0, i1 = max(ci - k, 0), min(ci + k + 1, self.nx)
        j0, j1 = max(cj - k, 0), min(cj + k + 1, self.ny)
        if i0 >= i1 or j0 >= j1:
            return -math.inf
        win = self.z[j0:j1, i0:i1]
        if k == 0:
            return float(win.max())
        gx = (np.arange(i0, i1) - (x - self.x0) / cs)[None, :]
        gy = (np.arange(j0, j1) - (y - self.y0) / cs)[:, None]
        mask = gx * gx + gy * gy <= (r / cs) ** 2 + 1e-9
        if not mask.any():
            return float(win[min(max(cj - j0, 0), j1 - j0 - 1), min(max(ci - i0, 0), i1 - i0 - 1)])
        return float(win[mask].max())

    def surface_samples(self, xs, ys, r):
        """Vectorised highest surface among the centre and four points at radius *r* for each sample
        (-inf where outside the stock)."""
        out = np.full(len(xs), -np.inf)
        offs = [(0.0, 0.0)] + ([(r, 0.0), (-r, 0.0), (0.0, r), (0.0, -r)] if r > self.cell * 0.5 else [])
        for dx, dy in offs:
            i = np.rint((xs + dx - self.x0) / self.cell).astype(int)
            j = np.rint((ys + dy - self.y0) / self.cell).astype(int)
            ok = (i >= 0) & (i < self.nx) & (j >= 0) & (j < self.ny)
            vals = np.where(ok, self.z[np.clip(j, 0, self.ny - 1), np.clip(i, 0, self.nx - 1)], -np.inf)
            out = np.maximum(out, vals)
        return out

    def volume_removed(self):
        return float((self.top - self.z).clip(min=0).sum()) * self.cell * self.cell

    def _profile(self, bit):
        key = (bit.kind, bit.radius, bit.angle, bit.tip_radius, self.cell)
        p = self._prof_cache.get(key)
        if p is None:
            k = int(math.ceil(bit.radius / self.cell))
            off = np.arange(-k, k + 1) * self.cell
            gx, gy = np.meshgrid(off, off)
            r = np.hypot(gx, gy)
            prof = np.where(r <= bit.radius + 1e-9, bit.height(r), np.inf).astype(np.float32)
            p = (k, prof)
            self._prof_cache[key] = p
        return p

    def stamp(self, bit, x, y, z):
        """Lower the stock under a bit whose tip is at (x, y, z)."""
        k, prof = self._profile(bit)
        ci = int(round((x - self.x0) / self.cell))
        cj = int(round((y - self.y0) / self.cell))
        i0, i1 = max(ci - k, 0), min(ci + k + 1, self.nx)
        j0, j1 = max(cj - k, 0), min(cj + k + 1, self.ny)
        if i0 >= i1 or j0 >= j1:
            return
        sub = prof[j0 - (cj - k):j1 - (cj - k), i0 - (ci - k):i1 - (ci - k)]
        win = self.z[j0:j1, i0:i1]
        np.minimum(win, np.maximum(sub + np.float32(z), np.float32(self.bottom)), out=win)

    def cut(self, bit, move, upto=1.0):
        """Cut along a feed move (fraction *upto* of it, 0-1). Rapids do not cut."""
        if move.rapid:
            return
        (x0, y0, z0), (x1, y1, z1) = move.p0, move.p1
        n = max(1, int(math.ceil(move.length() * upto / (self.cell * 0.5))))
        for k in range(n + 1):
            t = upto * k / n
            self.stamp(bit, x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, z0 + (z1 - z0) * t)


# --------------------------------------------------------------------------------------
# Ordered simulation with checkpoints
# --------------------------------------------------------------------------------------

class Toolpath:
    def __init__(self, label, bit, moves, tool_name="", tool_number=0, source=None):
        self.label, self.bit, self.moves = label, bit, moves
        self.tool_name, self.tool_number, self.source = tool_name, tool_number, source
        self.enabled = True
        self.cut_moves = sum(1 for m in moves if not m.rapid)

    def seconds(self, rapid=DEFAULT_RAPID_MM_MIN):
        return estimate_seconds(self.moves, rapid)


class Simulation:
    """Toolpaths run in order on a stock. Steps count moves across the enabled toolpaths."""

    def __init__(self, toolpaths, bounds, top=0.0, bottom=None, cell=1.0,
                 rapid_mm_min=DEFAULT_RAPID_MM_MIN, tool_change_s=DEFAULT_TOOL_CHANGE_S,
                 spinup_s=DEFAULT_SPINUP_S, max_cells=600_000):
        self.toolpaths = list(toolpaths)
        self.rapid = rapid_mm_min
        self.tool_change_s = tool_change_s
        self.spinup_s = spinup_s
        self.base = HeightMap(bounds[0], bounds[1], bounds[2], bounds[3], top, bottom, cell, max_cells)
        self.wrap = None        # Wrap for a rotary job's cylinder view
        self._checkpoints = {}

    # -- selection ------------------------------------------------------------------
    def active(self):
        return [t for t in self.toolpaths if t.enabled]

    def set_enabled(self, labels):
        for t in self.toolpaths:
            t.enabled = t.label in labels
        self._checkpoints = {}

    def total_steps(self):
        return sum(len(t.moves) for t in self.active())

    # -- time -----------------------------------------------------------------------
    def times(self):
        """[(toolpath, seconds)] for the enabled toolpaths; each includes its tool change (when the bit
        differs from the previous toolpath's) and spin-up."""
        out, prev = [], None
        for t in self.active():
            sec = t.seconds(self.rapid)
            key = (t.tool_number, t.tool_name)
            if prev is None or key != prev:
                sec += self.tool_change_s * (0 if prev is None else 1) + self.spinup_s
            prev = key
            out.append((t, sec))
        return out

    def total_seconds(self):
        return sum(s for _t, s in self.times())

    # -- state at a step --------------------------------------------------------------
    def locate(self, step):
        """(toolpath index among active, move index within it) for global *step* (moves done)."""
        step = max(0, min(step, self.total_steps()))
        for idx, t in enumerate(self.active()):
            if step <= len(t.moves):
                return idx, step
            step -= len(t.moves)
        return max(len(self.active()) - 1, 0), 0

    def state(self, step):
        """HeightMap after *step* moves. Checkpoints at each toolpath boundary make scrubbing cheap."""
        act = self.active()
        idx, within = self.locate(step)
        if not act:
            return self.base.copy()
        if idx not in self._checkpoints:
            h = self.base.copy()
            for k in range(idx):
                key = k + 1
                if key in self._checkpoints:
                    h = self._checkpoints[key].copy()
                    continue
                for m in act[k].moves:
                    h.cut(act[k].bit, m)
                self._checkpoints[key] = h.copy()
            self._checkpoints[idx] = h
        h = self._checkpoints[idx].copy()
        for m in act[idx].moves[:within]:
            h.cut(act[idx].bit, m)
        return h

    def advance(self, h, a, b):
        """Cut moves *a* .. *b* (global steps, a < b) into HeightMap *h* in place."""
        act = self.active()
        base = 0
        for t in act:
            n = len(t.moves)
            lo, hi = max(a - base, 0), min(b - base, n)
            for m in t.moves[lo:hi] if lo < hi else ():
                h.cut(t.bit, m)
            base += n
            if base >= b:
                break
        return h

    def cumulative(self):
        """Elapsed seconds after each step (index = steps done), tool-change / spin-up time included
        at the first move of each toolpath that needs it."""
        out = [0.0]
        t = 0.0
        prev = None
        for tp in self.active():
            key = (tp.tool_number, tp.tool_name)
            extra = 0.0
            if prev is None or key != prev:
                extra = self.tool_change_s * (0 if prev is None else 1) + self.spinup_s
            prev = key
            for i, m in enumerate(tp.moves):
                t += estimate_seconds([m], self.rapid) + (extra if i == 0 else 0.0)
                out.append(t)
            if not tp.moves:
                t += extra
        return out

    def starts(self):
        """Global step at which each enabled toolpath begins."""
        out, n = [], 0
        for t in self.active():
            out.append(n)
            n += len(t.moves)
        return out

    def current_move(self, step):
        idx, within = self.locate(step)
        act = self.active()
        if not act or within <= 0:
            return None, None
        return act[idx], act[idx].moves[min(within, len(act[idx].moves)) - 1]


class SimController:
    """Playback state for the Simulate panel (no Qt): a live height-map advanced incrementally while
    playing and rebuilt from checkpoints when scrubbing backwards or toggling toolpaths."""

    SPEEDS = (1, 2, 5, 10, 25, 50, 100, 250, 1000)

    def __init__(self, simulation, speed=50):
        self.sim = simulation
        self.speed = speed
        self.playing = False
        self.step = 0
        self.live = simulation.base.copy()
        self._refresh()

    def _refresh(self):
        self.cum = self.sim.cumulative()
        self.total_steps = self.sim.total_steps()
        self.step = min(self.step, self.total_steps)

    # -- position ----------------------------------------------------------------------
    def seek(self, step):
        step = max(0, min(int(step), self.total_steps))
        if step >= self.step:
            self.sim.advance(self.live, self.step, step)
        else:
            self.live = self.sim.state(step)
        self.step = step
        return self.live

    def seek_time(self, seconds):
        import bisect
        return self.seek(max(0, bisect.bisect_right(self.cum, seconds) - 1))

    def elapsed(self):
        return self.cum[self.step] if self.cum else 0.0

    def total_seconds(self):
        return self.cum[-1] if self.cum else 0.0

    def advance_time(self, real_dt):
        """Play for *real_dt* wall-clock seconds at the current speed; True when the picture changed."""
        if not self.playing:
            return False
        if self.step >= self.total_steps:
            self.playing = False
            return False
        before = self.step
        self.seek_time(self.elapsed() + real_dt * self.speed)
        if self.step == before:                 # a single move longer than this tick: take it
            self.seek(self.step + 1)
        if self.step >= self.total_steps:
            self.playing = False
        return self.step != before

    def restart(self):
        self.playing = False
        self.live = self.sim.base.copy()
        self.step = 0
        return self.live

    def set_enabled(self, labels):
        self.sim.set_enabled(set(labels))
        self._refresh()
        self.live = self.sim.state(self.step)

    # -- what to show ------------------------------------------------------------------------
    def position(self):
        """Tool tip (x, y, z) or None before the first move."""
        tp, mv = self.sim.current_move(self.step)
        return mv.p1 if mv is not None else None

    def current(self):
        """(active toolpath index, move index within it, toolpath, move) or None at the very start."""
        act = self.sim.active()
        if not act:
            return None
        idx, within = self.sim.locate(self.step)
        if within <= 0 and idx == 0:
            return None
        within = max(within, 1)
        return idx, within - 1, act[idx], act[idx].moves[within - 1]


# --------------------------------------------------------------------------------------
# Wood-like shading and mesh
# --------------------------------------------------------------------------------------

def shade(heightmap, base_rgb=(0.80, 0.62, 0.40), seed=7, grain_strength=1.0):
    """(ny, nx, 3) float colours: wood grain along X (rings + fine fibre noise) on the untouched top, a
    lighter, smoother tone where the bit has cut, darker toward deep cuts."""
    xs, ys = heightmap.xs(), heightmap.ys()
    gx, gy = np.meshgrid(xs, ys)
    rng = np.random.RandomState(seed)
    phase = rng.uniform(0, 2 * math.pi, 3)
    warp = 6.0 * np.sin(gx / 97.0 + phase[0]) + 3.0 * np.sin(gx / 31.0 + phase[1])
    rings = np.sin((gy + warp) * 2 * math.pi / 14.0 + phase[2])
    fibre = rng.uniform(-1, 1, size=(1, heightmap.nx)) * 0.5 + np.sin(gy * 7.3) * 0.5
    grain = 1.0 + grain_strength * (0.10 * rings + 0.04 * fibre)
    base = np.array(base_rgb, dtype=float)
    top_col = np.clip(base[None, None, :] * grain[:, :, None], 0, 1)
    depth = np.clip(heightmap.top - heightmap.z, 0, None)
    cut = depth > 0.01
    fresh = np.clip(base * 1.12 + 0.05, 0, 1)
    dark = np.clip(1.0 - 0.07 * np.minimum(depth, 8.0), 0.45, 1.0)
    cut_col = fresh[None, None, :] * (0.97 + 0.03 * rings)[:, :, None] * dark[:, :, None]
    return np.where(cut[:, :, None], np.clip(cut_col, 0, 1), top_col).astype(np.float32)


def mesh(heightmap, colors, skirt=True):
    """(vertices (n,3) float32, triangles (m,3) int32, vertex colours (n,3)) for the top surface, plus a
    skirt down to the stock bottom on all four sides so the stock looks solid."""
    ny, nx = heightmap.z.shape
    xs, ys = heightmap.xs(), heightmap.ys()
    gx, gy = np.meshgrid(xs, ys)
    verts = np.stack([gx, gy, heightmap.z], axis=-1).reshape(-1, 3)
    cols = colors.reshape(-1, 3)
    idx = np.arange(ny * nx).reshape(ny, nx)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel()
    tris = np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)]).astype(np.int32)
    if skirt:
        edges = [idx[0, :], idx[-1, :][::-1], idx[:, -1], idx[:, 0][::-1]]
        extra_v, extra_c, extra_t = [], [], []
        base = len(verts)
        for e in edges:
            top_i = e
            bot = verts[e].copy()
            bot[:, 2] = heightmap.bottom
            off = base + sum(len(x) for x in extra_v)
            extra_v.append(bot)
            extra_c.append(cols[e] * 0.8)
            m = len(e)
            for k in range(m - 1):
                extra_t.append([top_i[k], top_i[k + 1], off + k + 1])
                extra_t.append([top_i[k], off + k + 1, off + k])
        verts = np.concatenate([verts] + extra_v)
        cols = np.concatenate([cols] + extra_c)
        tris = np.concatenate([tris, np.array(extra_t, dtype=np.int32)])
    return verts.astype(np.float32), tris, cols.astype(np.float32)


WOODY = ("wood", "pine", "poplar", "oak", "maple", "walnut", "cherry", "plywood", "ply", "birch", "mdf",
         "bamboo", "cedar", "ash")


def grain_for_material(material_id):
    """Wood grain strength for a material id: full for woods and sheet goods, faint for the rest."""
    mid = str(material_id or "").lower()
    if "mdf" in mid:
        return 0.35
    return 1.0 if any(w in mid for w in WOODY) else 0.15


# --------------------------------------------------------------------------------------
# From a FreeCAD job
# --------------------------------------------------------------------------------------

class Wrap:
    """Maps the flat (unrolled) stock of a rotary job onto its cylinder for display: the wrapped coordinate
    becomes the angle round the rotation axis and the depth below the stock top the radius. The cylinder
    sits over the flat stock (same length, centred on it, top at Z0)."""

    def __init__(self, settings, bounds):
        import rotary
        s = rotary.normalized(settings)
        self.settings = s
        self.axis = s["axis"]
        self.R = s["diameter"] / 2.0
        self.C = math.pi * s["diameter"]
        xmin, ymin, xmax, ymax = bounds
        self.start = ymin if self.axis == "X" else xmin
        self.centre = self.start + self.C / 2.0
        self.zc = -self.R

    def angle(self, p):
        v = p[1] if self.axis == "X" else p[0]
        return (v - self.start) / self.C * 2.0 * math.pi

    def points(self, pts):
        a = np.asarray(pts, dtype=float).reshape(-1, 3)
        w = a[:, 1] if self.axis == "X" else a[:, 0]
        th = (w - self.start) / self.C * 2.0 * np.pi
        r = np.maximum(self.R + a[:, 2], 0.0)
        out = a.copy()
        side = self.centre + r * np.sin(th)
        if self.axis == "X":
            out[:, 1] = side
        else:
            out[:, 0] = side
        out[:, 2] = self.zc + r * np.cos(th)
        return out

    def point(self, p):
        return tuple(float(v) for v in self.points([p])[0])

    def bit_rotation(self, p):
        """(axis, angle) turning +Z into the outward radial direction at *p*."""
        th = self.angle(p)
        return ((1.0, 0.0, 0.0), -th) if self.axis == "X" else ((0.0, 1.0, 0.0), th)


def wrap_for_job(job, bounds):
    """Wrap for a rotary job (None for a flat one)."""
    try:
        import rotary
        rs = rotary.get_job(job)
        return Wrap(rs, bounds) if rs["enabled"] else None
    except Exception:
        return None


def corner_settings():
    """Adaptive corner feed settings from Post Settings (None when off or unavailable)."""
    try:
        import post_settings
        cf = post_settings.load()["corner_feed"]
        return cf if cf.get("enabled") else None
    except Exception:
        return None


def from_job(job, cell=1.0, rapid_mm_min=None, max_cells=160_000, corner="settings", load="settings"):
    """Simulation of the job's usable operations in run order. Needs FreeCAD. *corner*: adaptive corner feed
    settings applied before simulating (as the post does), None for off, "settings" for Post Settings'."""
    import cam_ops
    if corner == "settings":
        corner = corner_settings()
    if load == "settings":
        import load_feed
        load = load_feed.job_settings()
    lf = None
    if load:
        import load_feed
        try:
            from rotary import get_job as _rot
            if not _rot(job).get("enabled"):
                lf = load_feed.for_job(job, load)
        except Exception:
            lf = load_feed.for_job(job, load)
    import FreeCAD as App  # noqa: F401
    bb = job.Stock.Shape.BoundBox
    safe = 10.0
    toolpaths = []
    pos = (0.0, 0.0, safe)
    group = list(job.Operations.Group)
    shadowed = cam_ops.shadowed_ops([o for o in group if cam_ops.operation_is_usable(o)])
    for op in group:
        if not cam_ops.operation_is_usable(op) or len(op.Path.Commands) == 0 or op.Name in shadowed:
            continue
        tc = cam_ops.tool_controller_of(op)
        bit = _bit_from_tc(tc)
        cmds = op.Path.Commands
        if corner:
            import corner_feed
            cmds, _st = corner_feed.apply(cmds, pos, corner, _feed_of(tc))
        if lf is not None:
            cmds, _st = lf.apply(cmds, pos, bit, _feed_of(tc))
        moves, pos = moves_from_commands(cmds, pos, default_feed=_feed_of(tc))
        moves = split_moves(moves, 4.0)
        toolpaths.append(Toolpath(op.Label, bit, moves, getattr(tc, "Label", ""),
                                  int(getattr(tc, "ToolNumber", 0) or 0), source=op))
    rapid, change, spin = load_settings()
    out = Simulation(toolpaths, (bb.XMin, bb.YMin, bb.XMax, bb.YMax), top=bb.ZMax, bottom=bb.ZMin,
                     cell=cell, rapid_mm_min=rapid_mm_min or rapid, tool_change_s=change, spinup_s=spin,
                     max_cells=max_cells)
    out.wrap = wrap_for_job(job, (bb.XMin, bb.YMin, bb.XMax, bb.YMax))
    return out


def _feed_of(tc):
    """Horizontal feed (mm/min) of a tool controller; FreeShapeoko stores mm/min numbers in HorizFeed."""
    try:
        v = float(tc.HorizFeed.Value)
        return v if v > 0 else 1000.0
    except Exception:
        return 1000.0


def _library_tool(tc):
    """The Carbide 3D library entry a tool controller was made from (matched by name), or None."""
    try:
        import cam_ops
        label = str(getattr(tc, "Label", "") or "")
        name = label[4:] if label.startswith("TC: ") else label
        tool_name = str(getattr(getattr(tc, "Tool", None), "Label", "") or "")
        for t in cam_ops.load_tools():
            if t.get("name") in (name, tool_name):
                return t
    except Exception:
        pass
    return None


def _bit_from_tc(tc):
    lib = _library_tool(tc)
    if lib is not None:
        return Bit.from_tool(lib)
    tool = getattr(tc, "Tool", None)
    if tool is None:
        return Bit()
    try:
        dia = float(tool.Diameter.Value)
    except Exception:
        dia = 6.35
    shape = str(getattr(tool, "ShapeType", "") or getattr(tool, "Shape", "") or "").lower()
    kind = "VBit" if ("v-bit" in shape or "vbit" in shape) else ("BallEnd" if "ball" in shape else "EndMill")
    angle, tip = 90.0, 0.0
    try:
        if kind == "VBit":
            angle = float(tool.CuttingEdgeAngle.Value if hasattr(tool.CuttingEdgeAngle, "Value")
                          else tool.CuttingEdgeAngle)
            tip = float(tool.TipDiameter.Value if hasattr(tool.TipDiameter, "Value") else tool.TipDiameter)
    except Exception:
        pass
    return Bit(kind, dia, angle, tip)


PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/FreeShapeoko/Simulation"


def load_settings():
    """(rapid mm/min, tool-change seconds, spin-up seconds) saved by the Simulate panel."""
    try:
        import FreeCAD as App
        g = App.ParamGet(PARAM_PATH)
        return (g.GetFloat("RapidMmMin", DEFAULT_RAPID_MM_MIN), g.GetFloat("ToolChangeS", DEFAULT_TOOL_CHANGE_S),
                g.GetFloat("SpinupS", DEFAULT_SPINUP_S))
    except Exception:
        return DEFAULT_RAPID_MM_MIN, DEFAULT_TOOL_CHANGE_S, DEFAULT_SPINUP_S


def save_settings(rapid, tool_change, spinup):
    try:
        import FreeCAD as App
        g = App.ParamGet(PARAM_PATH)
        g.SetFloat("RapidMmMin", float(rapid))
        g.SetFloat("ToolChangeS", float(tool_change))
        g.SetFloat("SpinupS", float(spinup))
    except Exception:
        pass


def rapid_for_job():
    return load_settings()[0]
