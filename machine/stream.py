"""G-code job streaming state for the GRBL character-counting protocol.

JobStream turns a G-code file into sendable lines (comments/blank lines removed, upper-cased,
spaces dropped to save RX-buffer bytes) and pause points:

* M6 (tool change) is never sent to GRBL (stock GRBL 1.1 answers error:20); the stream stops,
  the controller waits for motion to finish and asks the user to change the bit
  ('tool_change' pause).
* M0 / M1 program pauses become 'm0' pauses handled by the sender (so the machine is not left in
  a GRBL Hold); an M0 whose comment names a tool ("Change to tool T2") is a tool change, and the
  "M0 ; Pause for BitSetter" right after an M6 (BitSetter post mode) is merged into it.

The controller (machine/grbl.py) owns the buffer accounting; this class only hands out lines,
records acks and keeps modal state so a tool-change sequence can restore G90/G91, G20/G21, the
work coordinate system and the feed rate before the job continues.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import re
import time

_WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
_TOOL_IN_COMMENT = re.compile(r"\bT\s*(\d+)", re.IGNORECASE)


def split_comment(line):
    """Return (code, comment) for one G-code line: '(..)' and ';..' comments removed."""
    comments = []
    out = []
    depth = 0
    buf = ""
    i = 0
    while i < len(line):
        c = line[i]
        if depth == 0 and c == ";":
            comments.append(line[i + 1:].strip())
            break
        if c == "(":
            depth += 1
            buf = ""
        elif c == ")" and depth:
            depth -= 1
            comments.append(buf.strip())
        elif depth:
            buf += c
        else:
            out.append(c)
        i += 1
    return "".join(out), " ".join(x for x in comments if x)


def clean_line(line):
    """GRBL-ready text: no comments, no whitespace, upper case ('' for nothing to send).
    '$' system commands keep their case/spacing (e.g. '$J=G91 X1 F100')."""
    s = line.strip()
    if s.startswith("$"):
        return s
    code, _ = split_comment(s)
    code = "".join(code.split()).upper()
    if code in ("%",):
        return ""
    return code


def words(code):
    return [(l, float(v)) for l, v in _WORD.findall(code.upper())]


def _m_codes(ws):
    return [int(v) for l, v in ws if l == "M" and float(v).is_integer()]


class JobStream:
    def __init__(self, lines, name="job", path=None, line_times=None):
        self.name = name
        self.path = path
        self.items = []          # (kind, source_line_index, payload)
        last_was_tc = False
        tool = None
        for idx, raw in enumerate(lines):
            code, comment = split_comment(raw.rstrip("\r\n"))
            code = "".join(code.split()).upper()
            if not code or code == "%":
                continue
            ws = words(code)
            ms = _m_codes(ws)
            t = [int(v) for l, v in ws if l == "T"]
            if t:
                tool = t[-1]
            if 6 in ms:
                rest = re.sub(r"M0*6(?![0-9])", "", code)
                rest = re.sub(r"T\d+", "", rest)
                self.items.append(("pause", idx, {"kind": "tool_change", "tool": tool,
                                                  "comment": comment, "line": idx + 1}))
                if rest.strip():
                    self.items.append(("line", idx, rest))
                last_was_tc = True
                continue
            if 0 in ms or 1 in ms:
                if last_was_tc:
                    last_was_tc = False            # BitSetter confirm M0 right after M6
                    continue
                m = _TOOL_IN_COMMENT.search(comment or "")
                kind = "tool_change" if (m and "tool" in comment.lower()) else "m0"
                if m:
                    tool = int(m.group(1))
                rest = re.sub(r"M0*[01](?![0-9])", "", code)
                self.items.append(("pause", idx, {"kind": kind,
                                                  "tool": tool if kind == "tool_change" else None,
                                                  "comment": comment, "line": idx + 1}))
                if rest.strip():
                    self.items.append(("line", idx, rest))
                continue
            last_was_tc = False
            self.items.append(("line", idx, code))
        self.total = sum(1 for k, _, _ in self.items if k == "line")
        self.source_lines = len(lines)
        self.line_times = line_times
        self.est_total = sum(line_times) if line_times else None
        self.reset_state()

    def reset_state(self):
        self.pos = 0
        self.sent = 0
        self.acked_n = 0
        self.errors = []
        self.finished = False
        self.cancelled = False
        self.pause_pending = False
        self.waiting_for_user = False
        self.current_pause = None
        self.error_index = None
        self.started = None
        self.ended = None
        self.est_done = 0.0
        self.modal = {"units": "G21", "distance": "G90", "wcs": "G54", "feed": None}
        self.tool = None

    # ---- controller API -------------------------------------------------------------
    def start(self):
        self.reset_state()
        self.started = time.time()

    def peek(self):
        if self.finished or self.waiting_for_user or self.error_index is not None:
            return None
        if self.pos >= len(self.items):
            return None
        kind, idx, payload = self.items[self.pos]
        if kind == "pause":
            return ("pause", idx, payload)
        return ("line", idx, payload)

    def take(self):
        kind, idx, code = self.items[self.pos]
        assert kind == "line"
        self.pos += 1
        self.sent += 1
        self._track_modal(code)
        return code

    def _track_modal(self, code):
        for l, v in words(code):
            if l == "G":
                if v in (20, 21):
                    self.modal["units"] = "G%d" % v
                elif v in (90, 91):
                    self.modal["distance"] = "G%d" % v
                elif v in (54, 55, 56, 57, 58, 59):
                    self.modal["wcs"] = "G%d" % v
            elif l == "F":
                self.modal["feed"] = v

    def acked(self, idx, err):
        self.acked_n += 1
        if self.line_times and idx is not None and idx < len(self.line_times):
            self.est_done += self.line_times[idx]
        if err is not None:
            self.errors.append((idx, err))

    def error_hold(self, idx, err):
        self.error_index = idx

    def clear_error(self):
        self.error_index = None

    def pause_reached(self):
        self.pause_pending = False
        self.waiting_for_user = True
        self.current_pause = self.items[self.pos][2]
        if self.current_pause.get("kind") == "tool_change":
            self.tool = self.current_pause.get("tool")

    def pause_info(self):
        info = dict(self.current_pause or {})
        info["restore"] = self.modal_restore()
        return info

    def release_pause(self):
        if self.waiting_for_user:
            self.waiting_for_user = False
            self.current_pause = None
            self.pos += 1

    def modal_restore(self):
        parts = [self.modal["wcs"], self.modal["distance"], self.modal["units"]]
        if self.modal["feed"]:
            f = ("%.4f" % self.modal["feed"]).rstrip("0").rstrip(".")
            parts.append("F" + f)
        return "".join(parts)

    def done(self):
        return self.pos >= len(self.items) and self.acked_n >= self.sent and not self.waiting_for_user

    def cancel(self):
        self.cancelled = True
        self.finished = True
        self.ended = time.time()

    def progress(self):
        el = time.time() - (self.started or time.time())
        frac = self.acked_n / float(self.total) if self.total else 1.0
        eta = None
        if self.est_total:
            remaining = max(0.0, self.est_total - self.est_done)
            scale = el / self.est_done if self.est_done > 30.0 else 1.0
            eta = remaining * max(0.25, min(4.0, scale))
        elif frac > 0.02:
            eta = el / frac * (1.0 - frac)
        return {"acked": self.acked_n, "sent": self.sent, "total": self.total,
                "fraction": frac, "elapsed": el, "eta": eta,
                "waiting": self.waiting_for_user, "errors": len(self.errors)}

    def summary(self):
        d = self.progress()
        d.update({"name": self.name, "path": self.path, "cancelled": self.cancelled,
                  "pauses": sum(1 for k, _, _ in self.items if k == "pause")})
        if self.finished and self.ended is None:
            self.ended = time.time()
        return d
