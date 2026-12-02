"""Adaptive corner feed: slow the feed into and out of sharp corners and around small arcs.

Like Carbide Create Pro's corner slow-down: where a cut changes direction by at least *angle* degrees, the
last *distance* mm before the corner and the first *distance* mm after it run at *min_pct* % of the
programmed feed; arcs tighter than *radius* mm run at that feed all the way. Straight lines are split at
the slow-down points (Z is interpolated, so ramps stay ramps); long arcs are left as they are. Works on
Path commands (anything with ``Name`` and ``Parameters``, absolute XY-plane mm) and returns new ones,
so the post processor, Simulate's run-time estimate and the feeds check all see the same feeds.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math

DEFAULTS = {"enabled": False, "min_pct": 50.0, "angle": 60.0, "distance": 2.0, "radius": 2.0}


class Cmd:
    """A minimal Path command (Name, Parameters)."""

    def __init__(self, name, params):
        self.Name = name
        self.Parameters = dict(params)

    def __repr__(self):
        return "Cmd(%s, %r)" % (self.Name, self.Parameters)


def normalized(s):
    out = dict(DEFAULTS)
    out.update({k: v for k, v in (s or {}).items() if k in DEFAULTS})
    out["enabled"] = bool(out["enabled"])
    out["min_pct"] = max(10.0, min(100.0, float(out["min_pct"])))
    out["angle"] = max(10.0, min(170.0, float(out["angle"])))
    out["distance"] = max(0.1, min(50.0, float(out["distance"])))
    out["radius"] = max(0.0, min(100.0, float(out["radius"])))
    return out


def _unit(dx, dy):
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 1e-9 else None


def _arc(p0, p1, params, cw):
    cx, cy = p0[0] + float(params.get("I", 0.0)), p0[1] + float(params.get("J", 0.0))
    r = math.hypot(p0[0] - cx, p0[1] - cy)
    a0 = math.atan2(p0[1] - cy, p0[0] - cx)
    a1 = math.atan2(p1[1] - cy, p1[0] - cx)
    sweep = (a0 - a1) if cw else (a1 - a0)
    sweep %= 2 * math.pi
    if sweep < 1e-9:
        sweep = 2 * math.pi            # same start and end: a full circle

    def tangent(p):
        rx, ry = p[0] - cx, p[1] - cy
        return _unit(ry, -rx) if cw else _unit(-ry, rx)
    return r, r * sweep, tangent(p0), tangent(p1)


def _items(commands, start, default_feed):
    pos = tuple(float(v) for v in start)
    feed = float(default_feed or 0.0)
    items = []
    for c in commands:
        name = c.Name.upper()
        p = dict(c.Parameters)
        it = {"cmd": c, "name": c.Name, "params": p, "kind": "other"}
        if name in ("G0", "G00", "G1", "G01", "G2", "G02", "G3", "G03"):
            nxt = (float(p.get("X", pos[0])), float(p.get("Y", pos[1])), float(p.get("Z", pos[2])))
            if name in ("G0", "G00"):
                it["kind"] = "rapid"
            else:
                if "F" in p:
                    feed = float(p["F"]) or feed
                it.update(p0=pos, p1=nxt, feed=feed)
                if name in ("G1", "G01"):
                    d = _unit(nxt[0] - pos[0], nxt[1] - pos[1])
                    if d is not None:
                        it.update(kind="line", tin=d, tout=d, length=math.hypot(nxt[0] - pos[0], nxt[1] - pos[1]))
                    else:
                        it["kind"] = "zonly"
                else:
                    r, length, t0, t1 = _arc(pos, nxt, p, name in ("G2", "G02"))
                    if t0 is not None and t1 is not None:
                        it.update(kind="arc", tin=t0, tout=t1, length=length, radius=r)
            pos = nxt
        elif name in ("G81", "G82", "G83"):
            pos = (float(p.get("X", pos[0])), float(p.get("Y", pos[1])), float(p.get("R", pos[2])))
            it["kind"] = "rapid"           # a drill cycle ends the chain
        items.append(it)
    return items


def deviation(a, b):
    """Direction change in degrees between unit vectors *a* and *b* (0 = straight on, 180 = reversal)."""
    dot = max(-1.0, min(1.0, a[0] * b[0] + a[1] * b[1]))
    return math.degrees(math.acos(dot))


def apply(commands, start=(0.0, 0.0, 10.0), settings=None, default_feed=0.0):
    """New command list with the corner slow-downs. *settings* as DEFAULTS (``enabled`` is ignored here: the
    caller decides). Returns (commands, stats) with stats = {"corners": n, "arcs": n, "pieces": n}."""
    s = normalized(settings)
    items = _items(commands, start, default_feed)
    stats = {"corners": 0, "arcs": 0, "pieces": 0}
    cutting = ("line", "arc")
    for i, it in enumerate(items):
        it.setdefault("slow_start", False)
        it.setdefault("slow_end", False)
        it.setdefault("whole", False)
        if it["kind"] == "arc" and s["radius"] > 0 and it["radius"] < s["radius"]:
            it["whole"] = True
            stats["arcs"] += 1
        if it["kind"] not in cutting or i + 1 >= len(items):
            continue
        nx = items[i + 1]
        if nx["kind"] in cutting and deviation(it["tout"], nx["tin"]) >= s["angle"]:
            it["slow_end"] = True
            nx["slow_start"] = True
            stats["corners"] += 1
    frac = s["min_pct"] / 100.0
    d = s["distance"]
    out = []
    restore = False
    for it in items:
        if it["kind"] in ("rapid", "other"):
            out.append(Cmd(it["name"], it["params"]))
            continue
        feed = it["feed"]
        slow = feed * frac
        modified = it["whole"] or it["slow_start"] or it["slow_end"]
        if not modified or feed <= 0 or frac >= 1.0:
            p = dict(it["params"])
            if restore and "F" not in p and feed > 0:
                p["F"] = feed
            restore = False
            out.append(Cmd(it["name"], p))
            continue
        need = d * (int(it["slow_start"]) + int(it["slow_end"]))
        if it["kind"] == "arc" or it["whole"] or need >= it["length"] - 1e-6:
            if it["kind"] == "arc" and not it["whole"] and it["length"] > 2 * d:
                p = dict(it["params"])          # a long arc into a corner: left at full feed
                if restore and "F" not in p:
                    p["F"] = feed
                restore = False
                out.append(Cmd(it["name"], p))
                continue
            p = dict(it["params"])
            p["F"] = slow
            out.append(Cmd(it["name"], p))
            stats["pieces"] += 1
            restore = True
            continue
        p0, p1, n = it["p0"], it["p1"], it["length"]
        cuts = [0.0]
        if it["slow_start"]:
            cuts.append(d / n)
        if it["slow_end"]:
            cuts.append(1.0 - d / n)
        cuts.append(1.0)
        for a, b in zip(cuts, cuts[1:]):
            if b - a < 1e-9:
                continue
            q = tuple(p0[k] + (p1[k] - p0[k]) * b for k in range(3))
            is_slow = (it["slow_start"] and a == 0.0) or (it["slow_end"] and b == 1.0)
            out.append(Cmd("G1", {"X": q[0], "Y": q[1], "Z": q[2], "F": slow if is_slow else feed}))
            stats["pieces"] += 1
        restore = it["slow_end"]
    return out, stats


def min_feed_fraction(settings):
    """Lowest fraction of the programmed feed the slow-down uses (1.0 when off)."""
    s = normalized(settings)
    return s["min_pct"] / 100.0 if s["enabled"] else 1.0
