"""Load-based adaptive feed: speed up where the bit is lightly engaged and slow down where it is buried.

The job is replayed on Simulate's height map. Before each short piece of a cut (*step* mm), the leading half
of the bit's rim is sampled: the fraction of samples that still has material above the bit's cutting
edge is the radial engagement (1 = full slot, about 0.5 = a 50 % stepover side cut, 0 = cutting air). The
feed for that piece is the programmed feed times ``sqrt(nominal / engagement)`` (chip thinning: the same
chip load at a lighter engagement needs a faster feed), clamped to *min_pct* .. *max_pct* % and rounded to
5 % steps so neighbouring pieces merge. Pure plunges, rapids and drilling cycles keep their feed; arcs get
one feed (from their most engaged point). Earlier operations' cuts are remembered, so a finishing pass
after a roughing pass sees the material that is really left.

Works on Path commands (``Name``, ``Parameters``; absolute XY-plane mm, F in mm/min) and returns new ones
with an explicit F on every feed move, so the post, Simulate's time estimate and the feeds check agree.
Limitation: engagement is radial only (depth of cut is not part of the load) and the height map
resolution (about 1 mm) limits accuracy for small bits.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

import numpy as np

import corner_feed
import simulation as sim

DEFAULTS = {"enabled": False, "min_pct": 60.0, "max_pct": 150.0, "nominal": 50.0, "step": 2.0}
QUANTUM = 0.05


def normalized(s):
    out = dict(DEFAULTS)
    out.update({k: v for k, v in (s or {}).items() if k in DEFAULTS})
    out["enabled"] = bool(out["enabled"])
    out["min_pct"] = max(20.0, min(100.0, float(out["min_pct"])))
    out["max_pct"] = max(100.0, min(300.0, float(out["max_pct"])))
    out["nominal"] = max(5.0, min(100.0, float(out["nominal"])))
    out["step"] = max(0.5, min(20.0, float(out["step"])))
    return out


def factor_for(engagement, settings):
    """Feed multiplier for a radial engagement 0..1."""
    lo, hi = settings["min_pct"] / 100.0, settings["max_pct"] / 100.0
    e = float(engagement)
    f = hi if e < 0.02 else math.sqrt(settings["nominal"] / 100.0 / e)
    f = min(max(f, lo), hi)
    return round(round(f / QUANTUM) * QUANTUM, 2)


# sample pattern: the leading half of the bit's rim (unit radius, angle 0 = direction of travel); the
# fraction of the rim in material is the radial engagement (arc of contact / 180 degrees)
_ANG = np.radians(np.linspace(-90.0, 90.0, 19))
_SAMPLES = np.array([(0.98 * math.cos(a), 0.98 * math.sin(a)) for a in _ANG])


class LoadFeed:
    def __init__(self, settings, box, top, bottom=None, cell=1.0, max_cells=250_000):
        self.settings = normalized(settings)
        xmin, ymin, xmax, ymax = box
        self.hm = sim.HeightMap(xmin, ymin, xmax, ymax, top=top, bottom=bottom, cell=cell, max_cells=max_cells)
        self.stats = {"pieces": 0, "min": None, "max": None}

    # -- engagement --------------------------------------------------------------------------------------
    def engagement(self, bit, p, direction):
        """Fraction of the leading half of the bit (tip at *p*, moving along unit *direction*) in material."""
        dx, dy = direction
        r = max(bit.radius, self.hm.cell * 0.5)
        sx = _SAMPLES[:, 0] * dx - _SAMPLES[:, 1] * dy
        sy = _SAMPLES[:, 0] * dy + _SAMPLES[:, 1] * dx
        xs, ys = p[0] + sx * r, p[1] + sy * r
        h = self.hm
        i = np.rint((xs - h.x0) / h.cell).astype(int)
        j = np.rint((ys - h.y0) / h.cell).astype(int)
        ok = (i >= 0) & (i < h.nx) & (j >= 0) & (j < h.ny)
        surf = np.where(ok, h.z[np.clip(j, 0, h.ny - 1), np.clip(i, 0, h.nx - 1)], -np.inf)
        edge = p[2] + bit.height(np.hypot(sx, sy) * r)
        return float(np.mean(surf > edge + 0.05))

    def _note(self, f):
        s = self.stats
        s["pieces"] += 1
        s["min"] = f if s["min"] is None else min(s["min"], f)
        s["max"] = f if s["max"] is None else max(s["max"], f)

    def _cut(self, bit, p0, p1, feed):
        self.hm.cut(bit, sim.Move(p0, p1, False, feed))

    # -- commands ----------------------------------------------------------------------------------------
    def apply(self, commands, start, bit, default_feed):
        """New commands for one operation (and the height map advanced past it)."""
        pos = tuple(float(v) for v in start)
        feed = float(default_feed or 0.0) or 1000.0
        out = []
        step = self.settings["step"]
        for c in commands:
            name = c.Name.upper()
            p = dict(c.Parameters)
            if name in ("G1", "G01"):
                if "F" in p:
                    feed = float(p["F"]) or feed
                nxt = (float(p.get("X", pos[0])), float(p.get("Y", pos[1])), float(p.get("Z", pos[2])))
                dxy = math.hypot(nxt[0] - pos[0], nxt[1] - pos[1])
                if dxy < 1e-6:                                   # plunge / retract: programmed feed
                    p["F"] = feed
                    out.append(corner_feed.Cmd(c.Name, p))
                    self._cut(bit, pos, nxt, feed)
                    pos = nxt
                    continue
                u = ((nxt[0] - pos[0]) / dxy, (nxt[1] - pos[1]) / dxy)
                n = max(1, int(math.ceil(dxy / step)))
                pieces = []
                prev = pos
                for k in range(1, n + 1):
                    t = k / n
                    q = tuple(pos[i] + (nxt[i] - pos[i]) * t for i in range(3))
                    f = factor_for(self.engagement(bit, q, u), self.settings)
                    self._note(f)
                    self._cut(bit, prev, q, feed)
                    if pieces and abs(pieces[-1][1] - f) < 1e-9:
                        pieces[-1][0] = q
                    else:
                        pieces.append([q, f])
                    prev = q
                for q, f in pieces:
                    params = {k: v for k, v in p.items() if k not in ("X", "Y", "Z", "F")}
                    params.update(X=q[0], Y=q[1], Z=q[2], F=round(feed * f, 1))
                    out.append(corner_feed.Cmd(c.Name, params))
                pos = nxt
            elif name in ("G2", "G02", "G3", "G03"):
                if "F" in p:
                    feed = float(p["F"]) or feed
                nxt = (float(p.get("X", pos[0])), float(p.get("Y", pos[1])), float(p.get("Z", pos[2])))
                pts = sim._arc_points(pos, nxt, float(p.get("I", 0.0)), float(p.get("J", 0.0)),
                                      name in ("G2", "G02"))
                worst = 0.0
                prev = pos
                for q in pts:
                    d = math.hypot(q[0] - prev[0], q[1] - prev[1])
                    if d > 1e-9:
                        worst = max(worst, self.engagement(bit, q, ((q[0] - prev[0]) / d, (q[1] - prev[1]) / d)))
                    prev = q
                f = factor_for(worst, self.settings)
                self._note(f)
                prev = pos
                for q in pts:
                    self._cut(bit, prev, q, feed)
                    prev = q
                p["F"] = round(feed * f, 1)
                out.append(corner_feed.Cmd(c.Name, p))
                pos = nxt
            else:
                if name in ("G81", "G82", "G83", "G0", "G00", "G4", "G04", "G98", "G99"):
                    moves, newpos = sim.moves_from_commands([c], pos, feed)
                    for m in moves:
                        if not m.rapid:
                            self._cut(bit, m.p0, m.p1, feed)
                    if name in ("G81", "G82", "G83") and "F" in p:
                        feed = float(p["F"]) or feed
                    pos = newpos
                out.append(c)
        return out, dict(self.stats)


def for_job(job, settings, cell=1.0):
    """A LoadFeed on the job's stock (None when off or the job has no stock)."""
    s = normalized(settings)
    if not s["enabled"]:
        return None
    try:
        bb = job.Stock.Shape.BoundBox
    except Exception:
        return None
    return LoadFeed(s, (bb.XMin, bb.YMin, bb.XMax, bb.YMax), bb.ZMax, bb.ZMin, cell=cell)


def job_settings():
    try:
        import post_settings
        lf = post_settings.load()["load_feed"]
        return lf if lf.get("enabled") else None
    except Exception:
        return None
