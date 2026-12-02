"""Fake GRBL 1.1 controller for tests and for trying the Shapeoko Control panel with no machine.

* FakeGrbl: emulates the serial protocol - banner, ok / error:N, ALARM:N, '<...>' status
  reports (MPos + WCO every 10th report, FS, Ov, Pn), $$ / $G / $# / $H / $X / $J= / $C,
  real-time ? ! ~ 0x18 0x85 and overrides, G10 L20 / L2 zeroing, G53, G20/G21, G90/G91,
  G38.2 probing against configurable contact surfaces, M6 -> error:20 (stock GRBL), and the
  128-byte serial RX buffer: max_rx_used records the worst fill, overflow is set if a sender
  ever puts more than 128 bytes in it.
* FakeTransport: in-process transport for GrblController(transport_factory=...).
* run_pty(): serve a FakeGrbl on a pseudo-terminal so the real pyserial path can be used:
      /Applications/FreeCAD.app/Contents/Resources/bin/python tests/fake_grbl.py
  prints e.g. /dev/ttys012 - type that into the panel's port box and Connect.

NEVER used against a real machine.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import os
import queue
import re
import sys
import threading
import time

_WORD = re.compile(r"([A-Z])([-+]?(?:\d+\.?\d*|\.\d+))")

DEFAULT_SETTINGS = {
    0: 10, 1: 255, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0, 10: 1, 11: 0.01, 12: 0.002, 13: 0,
    20: 1, 21: 0, 22: 1, 23: 0, 24: 100, 25: 1000, 26: 250, 27: 1, 30: 10000, 31: 0, 32: 0,
    100: 40, 101: 40, 102: 40, 110: 5000, 111: 5000, 112: 1000, 120: 400, 121: 400,
    122: 400, 130: 838, 131: 838, 132: 101,
}


class FakeGrbl:
    RX_SIZE = 128

    def __init__(self, homing=True, line_delay=0.0005, settings=None, version="1.1f",
                 motion_time=0.0):
        self.settings = dict(DEFAULT_SETTINGS)
        self.settings.update(settings or {})
        self.settings[22] = 1 if homing else 0
        self.version = version
        self.line_delay = line_delay
        self.out = queue.Queue()
        self._rx = bytearray()
        self.rx_used = 0
        self.max_rx_used = 0
        self.overflow = False
        self.lines_received = []
        self.mpos = [-400.0, -400.0, -10.0]
        self.coords = {n: [0.0, 0.0, 0.0] for n in range(54, 60)}   # G54..G59 offsets (machine)
        self.active_wcs = 54
        self.wco = self.coords[54]        # the active system's list (same object)
        self.units = 21
        self.distance = 90
        self.motion = 0
        self.feed = 0.0
        self.spindle = 0.0
        self.spindle_on = False
        self.ov = [100, 100, 100]
        self.state = "Alarm" if homing else "Idle"
        self.substate = None
        self.check_mode = False
        self.probe_pin = False
        self.homed = False
        # contact surfaces in machine coordinates (None = no contact on that axis)
        self.probe_z = -60.0              # plate top / BitSetter trigger height
        self.probe_x = (-210.0, -200.0)   # bore walls (low, high)
        self.probe_y = (-210.0, -200.0)
        self.probe_overshoot = 0.01
        self.motion_time = motion_time    # seconds a G0/G1 keeps the machine in Run
        self.reports = 0
        self.wco_dirty = True             # GRBL reports WCO right after it changes
        self.alarm_on_line = None         # line text that triggers ALARM:1 (hard limit test)
        self.lock = threading.RLock()
        self._busy_until = 0.0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()
        self.boot()

    # ---- output -------------------------------------------------------------------------
    def emit(self, line):
        self.out.put((line + "\r\n").encode())

    def boot(self):
        self.emit("")
        self.emit("Grbl {} ['$' for help]".format(self.version))
        if self.state == "Alarm":
            self.emit("[MSG:'$H'|'$X' to unlock]")

    # ---- input --------------------------------------------------------------------------
    def receive(self, data):
        for b in data:
            c = bytes([b])
            if c == b"?":
                self._status()
            elif c == b"!":
                with self.lock:
                    if self.state in ("Run", "Jog"):
                        self.state, self.substate = "Hold", 0
            elif c == b"~":
                with self.lock:
                    if self.state == "Hold":
                        self.state, self.substate = "Idle", None
            elif c == b"\x18":
                self._reset()
            elif c == b"\x9e":
                with self.lock:
                    if self.state == "Hold":
                        self.spindle_on = False
            elif c == b"\x85":
                with self.lock:
                    if self.state == "Jog":
                        self.state = "Idle"
            elif 0x90 <= b <= 0x9F:
                self._override(b)
            elif b >= 0x80:
                pass
            else:
                with self.lock:
                    self._rx.append(b)
                    if b == 0x0A:
                        pass
                    self.rx_used = len(self._rx)
                    self.max_rx_used = max(self.max_rx_used, self.rx_used)
                    if self.rx_used > self.RX_SIZE:
                        self.overflow = True

    def _override(self, b):
        o = self.ov
        if b == 0x90: o[0] = 100
        elif b == 0x91: o[0] = min(200, o[0] + 10)
        elif b == 0x92: o[0] = max(10, o[0] - 10)
        elif b == 0x93: o[0] = min(200, o[0] + 1)
        elif b == 0x94: o[0] = max(10, o[0] - 1)
        elif b == 0x95: o[1] = 100
        elif b == 0x96: o[1] = 50
        elif b == 0x97: o[1] = 25
        elif b == 0x99: o[2] = 100
        elif b == 0x9A: o[2] = min(200, o[2] + 10)
        elif b == 0x9B: o[2] = max(10, o[2] - 10)

    def _reset(self):
        with self.lock:
            moving = self.state in ("Run", "Jog", "Home") or (
                self.state != "Hold" and time.time() < self._busy_until)
            self._rx = bytearray()
            self.rx_used = 0
            self.spindle_on = False
            self.check_mode = False
            if moving:
                self.state = "Alarm"
                self.homed = False
                self.emit("ALARM:3")
            elif self.state != "Alarm":
                self.state, self.substate = "Idle", None
            self._busy_until = 0.0
        self.boot()

    def _status(self):
        with self.lock:
            if self.state in ("Run",) and time.time() >= self._busy_until:
                self.state = "Idle"
            st = self.state if self.substate is None else "{}:{}".format(self.state, self.substate)
            parts = [st, "MPos:" + ",".join("%.3f" % v for v in self.mpos),
                     "FS:%d,%d" % (self.feed if self.state == "Run" else 0,
                                   self.spindle if self.spindle_on else 0)]
            if self.reports % 10 == 0 or self.wco_dirty:
                self.wco_dirty = False
                parts.append("WCO:" + ",".join("%.3f" % v for v in self.wco))
            elif self.reports % 10 == 1:
                parts.append("Ov:%d,%d,%d" % tuple(self.ov))
            if self.probe_pin:
                parts.append("Pn:P")
            if self.spindle_on:
                parts.append("A:S")
            self.reports += 1
        self.emit("<" + "|".join(parts) + ">")

    # ---- line processing -------------------------------------------------------------
    def _loop(self):
        while not self._stop.is_set():
            line = None
            with self.lock:
                if self.state != "Hold" and b"\n" in self._rx:
                    i = self._rx.index(b"\n")
                    line = self._rx[:i].decode("latin-1").strip()
                    del self._rx[:i + 1]
                    self.rx_used = len(self._rx)
            if line is None:
                time.sleep(0.0005)
                continue
            if self.line_delay:
                time.sleep(self.line_delay)
            self.lines_received.append(line)
            try:
                self._execute(line)
            except Exception as e:  # pragma: no cover
                self.emit("error:1")
                print("fake grbl internal error", e, file=sys.stderr)

    def stop(self):
        self._stop.set()

    def ok(self):
        self.emit("ok")

    def err(self, code):
        self.emit("error:%d" % code)

    def _execute(self, line):
        if not line:
            self.ok()
            return
        if len(line) > 80:
            return self.err(11)
        if self.alarm_on_line and line == self.alarm_on_line:
            with self.lock:
                self.state = "Alarm"
                self._rx = bytearray()
            self.emit("ALARM:1")
            self.emit("[MSG:Reset to continue]")
            return
        if line.startswith("$"):
            return self._system(line)
        if self.state == "Alarm":
            return self.err(9)
        self._gcode(line.upper().replace(" ", ""))

    def _system(self, line):
        if line == "$$":
            for k in sorted(self.settings):
                self.emit("$%d=%s" % (k, ("%.3f" % self.settings[k]) if isinstance(self.settings[k], float) else self.settings[k]))
            return self.ok()
        if line == "$G":
            self.emit("[GC:G%d G%d G17 G%d G%d G94 M%d M9 T0 F%d S%d]" % (
                self.motion, self.active_wcs, self.units, self.distance, 3 if self.spindle_on else 5,
                self.feed, self.spindle))
            return self.ok()
        if line == "$#":
            for n in range(54, 60):
                self.emit("[G%d:%s]" % (n, ",".join("%.3f" % v for v in self.coords[n])))
            self.emit("[G28:0.000,0.000,0.000]")
            self.emit("[G30:0.000,0.000,0.000]")
            self.emit("[G92:0.000,0.000,0.000]")
            self.emit("[TLO:0.000]")
            self.emit("[PRB:0.000,0.000,0.000:0]")
            return self.ok()
        if line == "$H":
            if not self.settings.get(22):
                return self.err(5)
            with self.lock:
                self.state = "Home"
            time.sleep(0.01)
            with self.lock:
                self.mpos = [-1.0, -1.0, -1.0]
                self.state = "Idle"
                self.homed = True
            return self.ok()
        if line == "$X":
            with self.lock:
                if self.state == "Alarm":
                    self.state = "Idle"
                    self.emit("[MSG:Caution: Unlocked]")
            return self.ok()
        if line == "$C":
            with self.lock:
                self.check_mode = not self.check_mode
                self.state = "Check" if self.check_mode else "Idle"
            self.emit("[MSG:Enabled]" if self.check_mode else "[MSG:Disabled]")
            if not self.check_mode:
                self._reset()
                return
            return self.ok()
        if line.startswith("$J="):
            if self.state not in ("Idle", "Jog"):
                return self.err(8 if self.state != "Alarm" else 9)
            return self._jog(line[3:].upper().replace(" ", ""))
        m = re.match(r"^\$(\d+)=(.*)$", line)
        if m:
            self.settings[int(m.group(1))] = float(m.group(2))
            return self.ok()
        return self.err(3)

    def _words(self, code):
        return [(l, float(v)) for l, v in _WORD.findall(code)]

    def _target(self, ws, distance, units, machine=False):
        scale = 25.4 if units == 20 else 1.0
        t = list(self.mpos)
        for i, ax in enumerate("XYZ"):
            for l, v in ws:
                if l == ax:
                    if distance == 91:
                        t[i] = self.mpos[i] + v * scale
                    elif machine:
                        t[i] = v * scale
                    else:
                        t[i] = v * scale + self.wco[i]
        return t

    def _in_limits(self, t):
        if not (self.settings.get(20) and self.homed):
            return True
        for i in range(3):
            if t[i] > 0 + 1e-6 or t[i] < -self.settings[130 + i] - 1e-6:
                return False
        return True

    def _jog(self, code):
        ws = self._words(code)
        gs = [v for l, v in ws if l == "G"]
        if not any(l == "F" for l, _ in ws):
            return self.err(22)
        distance = 91 if 91 in gs else (90 if 90 in gs else self.distance)
        units = 20 if 20 in gs else (21 if 21 in gs else self.units)
        t = self._target(ws, distance, units, machine=53 in gs)
        if not self._in_limits(t):
            return self.err(15)
        with self.lock:
            self.mpos = t
            self.state = "Jog" if self.motion_time else "Idle"
            self._busy_until = time.time() + self.motion_time
        self.ok()
        if self.motion_time:
            time.sleep(self.motion_time)
            with self.lock:
                if self.state == "Jog":
                    self.state = "Idle"

    def _gcode(self, code):
        ws = self._words(code)
        gs = [v for l, v in ws if l == "G"]
        ms = [v for l, v in ws if l == "M"]
        if 6 in ms:
            return self.err(20)
        if any(v in (0, 1) for v in ms):
            if not self.check_mode:
                with self.lock:
                    self.state, self.substate = "Hold", 0
            return self.ok()
        for v in gs:
            if v in (20, 21):
                self.units = int(v)
            elif v in (90, 91):
                self.distance = int(v)
        for l, v in ws:
            if l == "F":
                self.feed = v
            elif l == "S":
                self.spindle = v
        if 3 in ms or 4 in ms:
            self.spindle_on = True
        if 5 in ms:
            self.spindle_on = False
        if self.check_mode:
            return self.ok()
        for v in gs:
            if v in (54, 55, 56, 57, 58, 59):
                with self.lock:
                    self.active_wcs = int(v)
                    self.wco = self.coords[int(v)]
                    self.wco_dirty = True
        if 10 in gs:
            L = dict(ws).get("L")
            P = int(dict(ws).get("P", 0) or 0)
            if P > 6:
                return self.err(29)
            target = self.coords[53 + P] if P else self.wco
            scale = 25.4 if self.units == 20 else 1.0
            for i, ax in enumerate("XYZ"):
                for l, v in ws:
                    if l == ax:
                        if L == 20:
                            target[i] = self.mpos[i] - v * scale
                        elif L == 2:
                            target[i] = v * scale
            self.wco_dirty = True
            return self.ok()
        if 4 in gs:
            wait = self._busy_until - time.time()
            if wait > 0:
                time.sleep(wait)
            with self.lock:
                if self.state == "Run":
                    self.state = "Idle"
            return self.ok()
        if 38.2 in gs:
            return self._probe(ws)
        has_axes = any(l in "XYZ" for l, _ in ws)
        for v in gs:
            if v in (0, 1, 2, 3):
                self.motion = int(v)
        if has_axes:
            if 53 in gs and self.motion not in (0, 1):
                return self.err(30)
            if self.motion == 1 and not self.feed:
                return self.err(22)
            t = self._target(ws, self.distance, self.units, machine=53 in gs)
            if not self._in_limits(t):
                with self.lock:
                    self.state = "Alarm"
                self.emit("ALARM:2")
                return self.ok()
            with self.lock:
                self.mpos = t
                if self.motion_time:
                    self.state = "Run"
                    self._busy_until = max(self._busy_until, time.time()) + self.motion_time
        self.ok()

    def _probe(self, ws):
        if self.probe_pin:
            with self.lock:
                self.state = "Alarm"
            self.emit("ALARM:4")
            return self.ok()
        t = self._target(ws, self.distance, self.units)
        start = list(self.mpos)
        contact = None
        for i, ax in enumerate("XYZ"):
            if abs(t[i] - start[i]) < 1e-9:
                continue
            d = t[i] - start[i]
            if ax == "Z" and self.probe_z is not None and d < 0 and t[i] <= self.probe_z < start[i]:
                contact = list(start)
                contact[2] = self.probe_z
            elif ax in "XY":
                walls = self.probe_x if ax == "X" else self.probe_y
                if walls:
                    wall = walls[0] if d < 0 else walls[1]
                    if (d < 0 and t[i] <= wall < start[i]) or (d > 0 and start[i] < wall <= t[i]):
                        contact = list(start)
                        contact[i] = wall
        if contact is None:
            with self.lock:
                self.mpos = t
                self.state = "Alarm"
            self.emit("ALARM:5")
            self.emit("[PRB:%s:0]" % ",".join("%.3f" % v for v in t))
            return self.ok()
        stop = list(contact)
        for i in range(3):
            d = t[i] - start[i]
            if d:
                stop[i] = contact[i] + (self.probe_overshoot if d > 0 else -self.probe_overshoot)
        with self.lock:
            self.mpos = stop
        self.emit("[PRB:%s:1]" % ",".join("%.3f" % v for v in contact))
        self.ok()


    def set_wco(self, wco):
        with self.lock:
            self.wco[:] = list(wco)
            self.wco_dirty = True


class FakeTransport:
    """In-process transport: GrblController(transport_factory=lambda port: FakeTransport(fake))."""

    def __init__(self, fake):
        self.fake = fake
        self.is_open = False
        self.written = []

    def open(self):
        self.is_open = True

    def close(self):
        self.is_open = False

    def write(self, data):
        if not self.is_open:
            raise IOError("closed")
        self.written.append(bytes(data))
        self.fake.receive(bytes(data))

    def read(self):
        if not self.is_open:
            raise IOError("closed")
        try:
            data = self.fake.out.get(timeout=0.05)
        except queue.Empty:
            return b""
        chunks = [data]
        while True:
            try:
                chunks.append(self.fake.out.get_nowait())
            except queue.Empty:
                break
        return b"".join(chunks)


def start_pty(**kw):
    """Serve a FakeGrbl on a pseudo-terminal in background threads. Returns (fake, path)."""
    import pty
    import tty
    master, slave = pty.openpty()
    tty.setraw(slave)
    name = os.ttyname(slave)
    kw.setdefault("motion_time", 0.02)
    fake = FakeGrbl(**kw)
    fake.pty_fds = (master, slave)

    def pump_out():
        while not fake._stop.is_set():
            try:
                data = fake.out.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                os.write(master, data)
            except OSError:
                return

    def pump_in():
        while not fake._stop.is_set():
            try:
                data = os.read(master, 1024)
            except OSError:
                return
            if data:
                fake.receive(data)

    threading.Thread(target=pump_out, daemon=True).start()
    threading.Thread(target=pump_in, daemon=True).start()
    return fake, name


def run_pty(**kw):  # pragma: no cover - manual tool
    fake, name = start_pty(**kw)
    print("Fake GRBL on", name, "- type this path into the Shapeoko Control port box "
          "(Ctrl+C to stop)", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        fake.stop()


if __name__ == "__main__":  # pragma: no cover
    run_pty()
