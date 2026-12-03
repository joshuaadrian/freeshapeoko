"""GRBL 1.1 driver for Shapeoko controllers.

* Parsing of status reports, PRB / GC / MSG / settings / alarm / error lines.
* Command formatting: jog ($J=), zeroing (G10 L20), real-time bytes and overrides.
* Transports: pyserial (real port) or any object with open/close/write/read (tests/fake_grbl.py).
* GrblController: background reader + status poller threads, the character-counting streaming
  protocol (never more than RX_LIMIT bytes in GRBL's 128-byte serial buffer), job streaming with
  tool-change interception, and a macro runner for multi-step sequences (probing, BitSetter,
  safe stop) that waits on ok / PRB / motion-complete.

The Qt panel never touches the port directly: it calls controller methods and polls
controller.status / controller.events from a QTimer, so no Qt objects cross threads.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import collections
import glob
import queue
import re
import threading
import time

from machine.grbl_codes import alarm_text, error_text

BAUD = 115200
RX_BUFFER_SIZE = 128
RX_LIMIT = RX_BUFFER_SIZE - 1      # bytes in flight never exceed 127
MAX_LINE = 80                      # GRBL LINE_BUFFER_SIZE (error:11 above this)
POLL_INTERVAL = 0.2                # 5 Hz '?' status polling

# Real-time commands (single bytes, never counted in the RX buffer)
RT_STATUS = b"?"
RT_HOLD = b"!"
RT_RESUME = b"~"
RT_RESET = b"\x18"
RT_JOG_CANCEL = b"\x85"
RT_SAFETY_DOOR = b"\x84"
OV_FEED_100 = b"\x90"
OV_FEED_PLUS_10 = b"\x91"
OV_FEED_MINUS_10 = b"\x92"
OV_FEED_PLUS_1 = b"\x93"
OV_FEED_MINUS_1 = b"\x94"
OV_RAPID_100 = b"\x95"
OV_RAPID_50 = b"\x96"
OV_RAPID_25 = b"\x97"
OV_SPINDLE_100 = b"\x99"
OV_SPINDLE_PLUS_10 = b"\x9A"
OV_SPINDLE_MINUS_10 = b"\x9B"
OV_SPINDLE_STOP = b"\x9E"

AXES = "XYZ"
_BANNER = re.compile(r"^grbl(hal)?\s+(\S+)", re.IGNORECASE)


# --------------------------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------------------------
class Status:
    """One parsed '<...>' status report. Positions are tuples (x, y, z) in GRBL report units
    (mm unless $13=1) or None when the field was absent."""

    __slots__ = ("state", "substate", "mpos", "wpos", "wco", "feed", "spindle", "ov", "pins",
                 "buffer", "line", "accessories", "time", "raw")

    def __init__(self):
        self.state = "Unknown"
        self.substate = None
        self.mpos = self.wpos = self.wco = None
        self.feed = 0.0
        self.spindle = 0.0
        self.ov = None
        self.pins = ""
        self.buffer = None
        self.line = None
        self.accessories = ""
        self.time = time.time()
        self.raw = ""

    def __repr__(self):
        return "Status({} m={} w={})".format(self.state, self.mpos, self.wpos)

    @property
    def spindle_on(self):
        """GRBL's spindle output (A:S clockwise / A:C counter-clockwise) - with a BitRunner this is
        the router; with a manual router it is only what the G-code asked for."""
        return "S" in (self.accessories or "") or "C" in (self.accessories or "")


def _floats(s):
    return tuple(float(v) for v in s.split(","))


def parse_status(line):
    """Parse '<Idle|MPos:...|FS:...|WCO:...>' into a Status, or None if not a status report."""
    line = line.strip()
    if not (line.startswith("<") and line.endswith(">")):
        return None
    st = Status()
    st.raw = line
    fields = line[1:-1].split("|")
    state = fields[0]
    if ":" in state:
        state, sub = state.split(":", 1)
        try:
            st.substate = int(sub)
        except ValueError:
            st.substate = sub
    st.state = state
    for f in fields[1:]:
        if ":" not in f:
            continue
        key, val = f.split(":", 1)
        try:
            if key == "MPos":
                st.mpos = _floats(val)[:3]
            elif key == "WPos":
                st.wpos = _floats(val)[:3]
            elif key == "WCO":
                st.wco = _floats(val)[:3]
            elif key == "FS":
                v = _floats(val)
                st.feed, st.spindle = v[0], (v[1] if len(v) > 1 else 0.0)
            elif key == "F":
                st.feed = float(val)
            elif key == "Ov":
                st.ov = tuple(int(float(v)) for v in val.split(","))
            elif key == "Pn":
                st.pins = val
            elif key == "Bf":
                st.buffer = tuple(int(v) for v in val.split(","))
            elif key == "Ln":
                st.line = int(val)
            elif key == "A":
                st.accessories = val
        except ValueError:
            pass
    return st


def parse_line(line):
    """Classify one line from GRBL. Returns (kind, data):
    ('status', Status) ('ok', None) ('error', code) ('alarm', code) ('banner', version)
    ('prb', (x, y, z, ok)) ('gc', modal string) ('msg', text) ('setting', (num, value))
    ('offset', (name, values)) ('feedback', text) ('other', line)"""
    line = line.strip()
    if not line:
        return ("empty", None)
    if line.startswith("<"):
        st = parse_status(line)
        return ("status", st) if st else ("other", line)
    if line == "ok":
        return ("ok", None)
    low = line.lower()
    if low.startswith("error:"):
        try:
            return ("error", int(line.split(":", 1)[1]))
        except ValueError:
            return ("error", line.split(":", 1)[1])
    if line.upper().startswith("ALARM:"):
        try:
            return ("alarm", int(line.split(":", 1)[1]))
        except ValueError:
            return ("alarm", line.split(":", 1)[1])
    m = _BANNER.match(line)
    if m:
        return ("banner", m.group(2))
    if line.startswith("$") and "=" in line:
        k, v = line[1:].split("=", 1)
        try:
            return ("setting", (int(k), float(v)))
        except ValueError:
            return ("other", line)
    if line.startswith("[") and line.endswith("]"):
        body = line[1:-1]
        if body.startswith("PRB:"):
            parts = body[4:].split(":")
            try:
                xyz = _floats(parts[0])[:3]
                ok = len(parts) < 2 or parts[1].strip() == "1"
                return ("prb", (xyz[0], xyz[1], xyz[2], ok))
            except ValueError:
                return ("other", line)
        if body.startswith("GC:"):
            return ("gc", body[3:])
        if body.startswith("MSG:"):
            return ("msg", body[4:])
        m = re.match(r"^(G5[4-9]|G28|G30|G92|TLO):(.*)$", body)
        if m:
            try:
                return ("offset", (m.group(1), _floats(m.group(2))))
            except ValueError:
                return ("other", line)
        return ("feedback", body)
    return ("other", line)


# --------------------------------------------------------------------------------------------
# Command formatting
# --------------------------------------------------------------------------------------------
def fmt(v, places=3):
    s = "{:.{p}f}".format(float(v), p=places)
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def jog_command(dx=0.0, dy=0.0, dz=0.0, feed=1000.0, inches=False):
    """Incremental jog: '$J=G91 G21 X1 F1000'. Distances in mm (or inches with inches=True)."""
    words = []
    for ax, d in zip(AXES, (dx, dy, dz)):
        if d:
            words.append(ax + fmt(d, 4))
    if not words:
        raise ValueError("jog needs at least one axis")
    if feed <= 0:
        raise ValueError("jog feed must be positive")
    return "$J=G91 {} {} F{}".format("G20" if inches else "G21", " ".join(words), fmt(feed, 1))


def jog_to_command(x=None, y=None, z=None, feed=1000.0, machine=False):
    """Absolute jog (mm): '$J=G90 G21 X0 Y0 F2000', G53 for machine coordinates."""
    words = [ax + fmt(v, 4) for ax, v in zip(AXES, (x, y, z)) if v is not None]
    if not words:
        raise ValueError("jog needs at least one axis")
    return "$J={}G90 G21 {} F{}".format("G53 " if machine else "", " ".join(words), fmt(feed, 1))


def zero_command(axes="XYZ", values=None, wcs=0):
    """'G10 L20 P0 X0 Y0 Z0': make the current position the given work coordinates
    (P0 = active coordinate system)."""
    values = values or {}
    words = []
    for ax in axes.upper():
        if ax not in AXES:
            raise ValueError("bad axis " + ax)
        words.append(ax + fmt(values.get(ax, 0.0), 4))
    if not words:
        raise ValueError("no axes")
    return "G10 L20 P{} {}".format(int(wcs), " ".join(words))


def continuous_jog_distance(direction, axis_index, mpos, travel, margin=0.5, homed=True,
                            positive_space=False):
    """Distance (mm, signed) to jog until margin short of the soft-limit envelope, or None when
    the envelope is not known (not homed / no $13x). GRBL's homed envelope is [-travel, 0]
    (or [0, travel] when the machine reports positive space)."""
    if not homed or travel is None or mpos is None or travel <= 0:
        return None
    lo, hi = (0.0, travel) if positive_space else (-travel, 0.0)
    p = mpos[axis_index]
    d = (hi - margin - p) if direction > 0 else (lo + margin - p)
    if direction > 0 and d <= 0 or direction < 0 and d >= 0:
        return 0.0
    return d


# --------------------------------------------------------------------------------------------
# Transports
# --------------------------------------------------------------------------------------------
def list_ports(all_ports=False):
    """Candidate Shapeoko ports (macOS /dev/cu.usbmodem*, /dev/cu.usbserial*; Linux ttyACM/USB),
    usbmodem first. pyserial's list_ports is used when available for descriptions."""
    pats = ["/dev/cu.usbmodem*", "/dev/cu.usbserial*", "/dev/ttyACM*", "/dev/ttyUSB*"]
    found = []
    for p in pats:
        found.extend(sorted(glob.glob(p)))
    if all_ports:
        for p in sorted(glob.glob("/dev/cu.*")):
            if p not in found:
                found.append(p)
    desc = {}
    try:
        from serial.tools import list_ports as lp
        for info in lp.comports():
            desc[info.device] = info.description or ""
    except Exception:
        pass
    return [(p, desc.get(p, "")) for p in found]


class SerialTransport:
    def __init__(self, port, baud=BAUD):
        self.port = port
        self.baud = baud
        self._s = None

    def open(self):
        try:
            import serial
        except ImportError:
            raise RuntimeError("pyserial is not installed in FreeCAD's Python. Run: "
                               "/Applications/FreeCAD.app/Contents/Resources/bin/python -m pip "
                               "install --user pyserial")
        self._s = serial.Serial(self.port, self.baud, timeout=0.05, write_timeout=2)

    @property
    def is_open(self):
        return bool(self._s and self._s.is_open)

    def write(self, data):
        self._s.write(data)

    def read(self):
        n = self._s.in_waiting
        return self._s.read(n or 1)

    def close(self):
        if self._s:
            try:
                self._s.close()
            finally:
                self._s = None


# --------------------------------------------------------------------------------------------
# Controller
# --------------------------------------------------------------------------------------------
class MacroError(Exception):
    pass


class Cmd:
    """Macro step: send a line and wait for ok (error aborts the macro)."""

    def __init__(self, line, timeout=30.0):
        self.line, self.timeout = line, timeout


class Probe(Cmd):
    """Macro step: send a G38.x line, wait for ok; result is the PRB (x, y, z) machine position."""

    def __init__(self, line, timeout=120.0):
        super().__init__(line, timeout)


class Sync:
    """Macro step: wait until all motion is finished (G4 P0.01), result is a fresh Status."""

    def __init__(self, timeout=300.0):
        self.timeout = timeout


class Wait:
    """Macro step: sleep (e.g. let a feed hold decelerate)."""

    def __init__(self, seconds):
        self.seconds = seconds


class Realtime:
    """Macro step: write a real-time byte."""

    def __init__(self, data):
        self.data = data


class _Pending:
    __slots__ = ("nbytes", "line", "source", "index", "event", "result", "prb")

    def __init__(self, nbytes, line, source, index=None, event=None):
        self.nbytes, self.line, self.source, self.index = nbytes, line, source, index
        self.event = event
        self.result = None
        self.prb = None


class GrblController:
    """Thread-safe GRBL connection. Events are put on self.events as (kind, data):
    connected, disconnected, rx, tx, alarm, error, msg, settings, job_started, job_progress,
    job_done, job_error, pause_request, macro_done, macro_failed, health."""

    def __init__(self, transport_factory=None, poll_interval=POLL_INTERVAL):
        self._factory = transport_factory or (lambda port: SerialTransport(port))
        self.poll_interval = poll_interval
        self.events = queue.Queue()
        self.transport = None
        self.port = None
        self._lock = threading.RLock()
        self._wlock = threading.Lock()
        self._stop = threading.Event()
        self._threads = []
        self._banner = threading.Event()
        self._rxbuf = b""
        self._inflight = collections.deque()
        self._used = 0
        self.max_used = 0
        self._commands = collections.deque()
        self.stream = None
        self.status = Status()
        self.wco = (0.0, 0.0, 0.0)
        self.settings = {}
        self.offsets = {}
        self.modal = ""
        self.version = None
        self.last_prb = None
        self.last_alarm = None
        self.homed = False
        self.connected = False
        self._status_event = threading.Condition(self._lock)
        self._status_seq = 0
        self._last_rx = 0.0
        self._macro = None
        self._macro_abort = threading.Event()
        self.log_job_lines = False

    # ---- connection -------------------------------------------------------------------
    def connect(self, port, banner_timeout=3.0):
        """Open the port and wait for the GRBL banner (wake with CRLF, then soft reset).
        Blocking: call from a worker thread in the GUI."""
        if self.connected:
            raise RuntimeError("already connected")
        self.port = port
        self.transport = self._factory(port)
        self.transport.open()
        self._stop.clear()
        self._banner.clear()
        self._clear_buffers()
        self._last_rx = time.time()
        self._start_thread(self._reader_loop, "grbl-reader")
        if not self._banner.wait(banner_timeout):
            self._raw_write(b"\r\n\r\n")
            if not self._banner.wait(1.0):
                self._raw_write(RT_RESET)
                if not self._banner.wait(banner_timeout):
                    self._shutdown()
                    raise RuntimeError("No GRBL banner on {} (is it the Shapeoko and is "
                                       "Carbide Motion closed?)".format(port))
        self.connected = True
        self._start_thread(self._poll_loop, "grbl-poll")
        self.send("$$")
        self.send("$G")
        self.send("$#")
        # wait for the first status so we know the state (Alarm after power-up when homing is on)
        self.wait_status(2.0)
        if self.settings.get(22, 0) == 1 and self.status.state not in ("Alarm", "Unknown"):
            self.homed = True     # GRBL refuses to leave Alarm without $H when homing is enabled
        self._event("connected", {"port": port, "version": self.version})
        return True

    def disconnect(self):
        was = self.connected
        self._shutdown()
        if was:
            self._event("disconnected", None)

    def _shutdown(self):
        self._stop.set()
        self._fail_waiters("disconnected")
        if self.transport:
            try:
                self.transport.close()
            except Exception:
                pass
        for t in self._threads:
            if t is not threading.current_thread():
                t.join(1.0)
        self._threads = []
        self.transport = None
        self.connected = False
        self.homed = False
        with self._lock:
            if self.stream and not self.stream.finished:
                self.stream.cancel()
                self._event("job_error", "Connection lost while running a job")

    def _start_thread(self, fn, name):
        t = threading.Thread(target=fn, name=name, daemon=True)
        self._threads.append(t)
        t.start()

    def _event(self, kind, data):
        self.events.put((kind, data))

    # ---- low level I/O ------------------------------------------------------------------
    def _raw_write(self, data):
        with self._wlock:
            if self.transport is None:
                raise RuntimeError("not connected")
            self.transport.write(data)

    def realtime(self, data):
        """Send a real-time byte (?, !, ~, 0x18, 0x85, overrides)."""
        if isinstance(data, str):
            data = data.encode("latin-1")
        self._raw_write(data)

    def _reader_loop(self):
        while not self._stop.is_set():
            try:
                chunk = self.transport.read()
            except Exception as e:
                if not self._stop.is_set():
                    self._event("health", "Serial read failed: {}".format(e))
                    threading.Thread(target=self.disconnect, daemon=True).start()
                return
            if not chunk:
                continue
            self._rxbuf += chunk
            while b"\n" in self._rxbuf:
                raw, self._rxbuf = self._rxbuf.split(b"\n", 1)
                line = raw.decode("latin-1", "replace").strip()
                if line:
                    self._last_rx = time.time()
                    try:
                        self._handle_line(line)
                    except Exception as e:  # never kill the reader
                        self._event("rx", "internal error handling {!r}: {}".format(line, e))

    def _poll_loop(self):
        while not self._stop.wait(self.poll_interval):
            try:
                self._raw_write(RT_STATUS)
            except Exception:
                return
            age = time.time() - self._last_rx
            if age > 3.0:
                self._event("health", "No response from GRBL for {:.0f} s".format(age))

    # ---- incoming -----------------------------------------------------------------------
    def _handle_line(self, line):
        kind, data = parse_line(line)
        if kind == "status":
            self._on_status(data)
            return
        if kind == "ok":
            self._on_ack(None)
            return
        if kind == "error":
            self._on_ack(data)
            return
        if kind == "banner":
            self.version = data
            with self._lock:
                # a (soft) reset empties GRBL's serial buffer: nothing in flight survives
                lost = self._inflight
                self._clear_buffers()
                for p in lost:
                    if p.event:
                        p.result = "reset"
                        p.event.set()
                if self.stream and not self.stream.finished:
                    self.stream.cancel()
                    self._event("job_error", "GRBL was reset; job stopped")
            self._banner.set()
            self._event("rx", line)
            return
        if kind == "alarm":
            self.last_alarm = data
            self.homed = self.homed and data not in (1, 3, 6, 7, 8, 9, 10)
            self._event("alarm", alarm_text(data))
            self._macro_abort.set()
            self._wake_macro_waiters()
            with self._lock:
                if self.stream and not self.stream.finished:
                    self.stream.cancel()
                    self._event("job_error", alarm_text(data))
            self._event("rx", line)
            return
        if kind == "prb":
            self.last_prb = data
            with self._lock:
                for p in self._inflight:
                    if p.line.upper().replace(" ", "").find("G38") >= 0 and p.prb is None:
                        p.prb = data
                        break
        elif kind == "setting":
            self.settings[data[0]] = data[1]
            self._event("settings", dict(self.settings))
        elif kind == "gc":
            self.modal = data
        elif kind == "offset":
            self.offsets[data[0]] = data[1]
        elif kind == "msg":
            self._event("msg", data)
        self._event("rx", line)

    def _on_status(self, st):
        if st.wco is not None:
            self.wco = st.wco
        wco = self.wco
        if st.mpos is not None and st.wpos is None:
            st.wpos = tuple(m - o for m, o in zip(st.mpos, wco))
        elif st.wpos is not None and st.mpos is None:
            st.mpos = tuple(w + o for w, o in zip(st.wpos, wco))
        st.wco = wco
        with self._lock:
            self.status = st
            self._status_seq += 1
            self._status_event.notify_all()

    def _on_ack(self, err):
        with self._lock:
            if not self._inflight:
                self._event("rx", "ok (unexpected)" if err is None else error_text(err))
                return
            p = self._inflight.popleft()
            self._used -= p.nbytes
            if err is not None:
                self._event("error", "{}  <- {}".format(error_text(err), p.line))
            elif p.source == "cmd":
                self._event("rx", "ok")
            if p.line.strip().upper() == "$H" and err is None:
                self.homed = True
            if p.event:
                p.result = "ok" if err is None else err
                p.event.set()
            if p.source == "pausesync" and self.stream and not self.stream.finished:
                self.stream.pause_reached()
                self._event("pause_request", self.stream.pause_info())
            if p.source == "job" and self.stream:
                self.stream.acked(p.index, err)
                if err is not None and not self.stream.finished:
                    # stop feeding and hold motion: the user decides (resume skips the line)
                    self.stream.error_hold(p.index, err)
                    try:
                        self._raw_write(RT_HOLD)
                    except Exception:
                        pass
                    self._event("job_error", "Line {}: {} ({})".format(
                        p.index + 1, error_text(err), p.line))
                self._event("job_progress", self.stream.progress())
                if self.stream.done():
                    self.stream.finished = True
                    self._event("job_done", self.stream.summary())
            self._pump()

    def _clear_buffers(self):
        self._inflight = collections.deque()
        self._used = 0
        self._commands = collections.deque()

    def _fail_waiters(self, why):
        with self._lock:
            for p in list(self._inflight) + list(self._commands):
                if p.event:
                    p.result = why
                    p.event.set()
            self._clear_buffers()
        self._macro_abort.set()

    # ---- outgoing (character counting) ----------------------------------------------------
    def _room(self, n):
        return self._used + n <= RX_LIMIT

    def _write_line(self, p):
        self._inflight.append(p)
        self._used += p.nbytes
        self.max_used = max(self.max_used, self._used)
        self._raw_write((p.line + "\n").encode("latin-1"))

    def _pump(self):
        """Send queued commands first, then job lines, while they fit in the RX buffer."""
        with self._lock:
            while self._commands:
                p = self._commands[0]
                if not self._room(p.nbytes):
                    return
                self._commands.popleft()
                self._write_line(p)
                if p.source == "cmd":
                    self._event("tx", p.line)
            s = self.stream
            if s is None or s.finished:
                return
            while True:
                item = s.peek()
                if item is None:
                    break
                if item[0] == "pause":
                    # drain the job lines, then a G4 dwell: its ok means motion has finished
                    if not s.pause_pending and not any(q.source == "job" for q in self._inflight):
                        n = len("G4P0.01") + 1
                        if not self._room(n):
                            break
                        s.pause_pending = True
                        self._write_line(_Pending(n, "G4P0.01", "pausesync"))
                    break
                idx, line = item[1], item[2]
                n = len(line) + 1
                if not self._room(n):
                    break
                s.take()
                self._write_line(_Pending(n, line, "job", idx))
                if self.log_job_lines:
                    self._event("tx", line)

    def _queue(self, p, front=False):
        if front:
            self._commands.appendleft(p)
        else:
            self._commands.append(p)

    def send(self, line, wait=False, timeout=30.0, source="cmd"):
        """Queue a line (comments stripped) for GRBL. wait=True blocks until ok/error and returns
        'ok' or the error code. Never call with wait=True from the reader thread."""
        from machine.stream import clean_line
        line = clean_line(line) if not line.startswith("$") else line.strip()
        if not line:
            return "ok"
        if len(line) + 1 > RX_LIMIT or len(line) > MAX_LINE:
            raise ValueError("line too long for GRBL ({} chars): {}".format(len(line), line))
        if not self.connected and not self._banner.is_set():
            raise RuntimeError("not connected")
        ev = threading.Event() if wait else None
        p = _Pending(len(line) + 1, line, source, event=ev)
        with self._lock:
            self._queue(p)
            self._pump()
        if not wait:
            return None
        if not ev.wait(timeout):
            raise MacroError("timeout waiting for ok: " + line)
        return p.result if p.prb is None else (p.result, p.prb)

    def wait_status(self, timeout=1.0, newer_than=None):
        """Block until a status report newer than the current one arrives; returns it."""
        with self._lock:
            seq = self._status_seq if newer_than is None else newer_than
            end = time.time() + timeout
            while self._status_seq <= seq:
                rem = end - time.time()
                if rem <= 0:
                    return None
                self._status_event.wait(rem)
            return self.status

    # ---- state helpers ------------------------------------------------------------------
    @property
    def state(self):
        return self.status.state

    @property
    def busy(self):
        return self.job_active or self.macro_running

    @property
    def job_active(self):
        s = self.stream
        return s is not None and not s.finished

    @property
    def macro_running(self):
        m = self._macro
        return m is not None and m.is_alive()

    def travel(self):
        t = [self.settings.get(130), self.settings.get(131), self.settings.get(132)]
        return t if all(v for v in t) else None

    def can_jog(self):
        s = self.stream
        waiting = s is not None and not s.finished and s.waiting_for_user
        return (self.connected and self.state in ("Idle", "Jog")
                and (not self.job_active or waiting) and not self.macro_running)

    # ---- simple commands ----------------------------------------------------------------
    def jog(self, dx=0.0, dy=0.0, dz=0.0, feed=1000.0):
        if not self.can_jog():
            raise RuntimeError("jogging is disabled while {}".format(
                "a job is running" if self.job_active else "the machine is " + self.state))
        d = [dx, dy, dz]
        travel = self.travel()
        if self.homed and travel and self.status.mpos and not self.settings.get(20):
            # soft limits off in GRBL ($20=0, the Shapeoko default): clamp the jog ourselves
            for i in range(3):
                if d[i]:
                    room = continuous_jog_distance(1 if d[i] > 0 else -1, i, self.status.mpos,
                                                   travel[i])
                    if room is not None and abs(d[i]) > abs(room):
                        d[i] = room
            if not any(abs(v) > 1e-6 for v in d):
                raise RuntimeError("jog stopped at the travel limit")
        return self.send(jog_command(d[0], d[1], d[2], feed))

    def jog_cancel(self):
        self.realtime(RT_JOG_CANCEL)

    def home(self):
        if self.busy:
            raise RuntimeError("busy")
        self.send("$H")

    def unlock(self):
        self.send("$X")

    def zero(self, axes="XYZ"):
        if self.job_active and not self.stream.waiting_for_user:
            raise RuntimeError("cannot zero while a job runs")
        self.send(zero_command(axes))
        self.refresh_modal()

    # ---- modal state / work coordinate systems ---------------------------------------
    def refresh_modal(self):
        """Ask for the parser state ($G) and the stored offsets ($#); the answers update
        self.modal and self.offsets from the reader thread."""
        if not self.connected or self.job_active:
            return
        self.send("$G")
        self.send("$#")

    def active_wcs(self):
        for w in (self.modal or "").split():
            if w in ("G54", "G55", "G56", "G57", "G58", "G59"):
                return w
        return "G54"

    def current_offset(self, wcs=None):
        """Machine-coordinate offset (x, y, z) of a work coordinate system (default: active)."""
        wcs = wcs or self.active_wcs()
        off = self.offsets.get(wcs)
        if off and len(off) >= 3:
            return tuple(off[:3])
        return tuple(self.wco)

    def set_wcs(self, wcs):
        if self.job_active:
            raise RuntimeError("cannot change the work coordinate system while a job runs")
        wcs = wcs.upper()
        if wcs not in ("G54", "G55", "G56", "G57", "G58", "G59"):
            raise ValueError("bad work coordinate system " + wcs)
        self.send(wcs)
        self.refresh_modal()

    def restore_zero(self, entry, axes="XYZ", wcs=None):
        """Write a saved work zero back (G10 L2). Needs a homed machine: saved zeros are
        machine coordinates, which only repeat after homing."""
        from machine.workzero import restore_command
        if self.job_active:
            raise RuntimeError("cannot restore a zero while a job runs")
        if not self.homed:
            raise RuntimeError("Home the machine first: saved zeros are machine coordinates")
        line = restore_command(entry, wcs=wcs, axes=axes)
        self.send(line)
        self.refresh_modal()
        return line

    def spindle_off(self):
        """M5 now when possible; during a feed hold use the spindle-stop override instead."""
        if self.state == "Hold":
            if self.status.spindle_on:
                self.realtime(OV_SPINDLE_STOP)
            return
        if self.job_active and not self.stream.waiting_for_user:
            raise RuntimeError("pause or stop the job first")
        self.send("M5")

    def feed_hold(self):
        self.realtime(RT_HOLD)

    def cycle_start(self):
        self.realtime(RT_RESUME)

    def soft_reset(self):
        self.realtime(RT_RESET)

    # ---- job streaming --------------------------------------------------------------------
    def start_job(self, stream, check=False):
        """Start streaming a machine.stream.JobStream. Refuses in Alarm or while busy.
        check=True streams in GRBL check mode ($C already sent: state Check)."""
        if not self.connected:
            raise RuntimeError("not connected")
        if self.state == "Alarm":
            raise RuntimeError("machine is in ALARM - home or unlock first")
        if self.state not in (("Check",) if check else ("Idle",)):
            raise RuntimeError("machine must be Idle to start (state is {})".format(self.state))
        if self.busy:
            raise RuntimeError("busy")
        with self._lock:
            self.stream = stream
            stream.start()
            self._event("job_started", stream.summary())
            self._pump()

    def resume_job(self):
        """Resume after feed hold, an error hold, or a tool-change / M0 pause."""
        s = self.stream
        if s is None or s.finished:
            return
        with self._lock:
            if s.waiting_for_user:
                s.release_pause()
                self._pump()
                return
            if s.error_index is not None:
                s.clear_error()
        self.realtime(RT_RESUME)
        with self._lock:
            self._pump()

    def stop_job(self, raise_z=True):
        """Safe stop: stop feeding, feed hold, wait for deceleration, soft reset (position is kept
        when GRBL was in Hold), then spindle off and raise Z. Runs as a macro."""
        with self._lock:
            if self.stream and not self.stream.finished:
                self.stream.cancel()
        self._macro_abort.set()
        self._wake_macro_waiters()
        return self.run_macro(self._stop_sequence(raise_z), name="Stop", force=True)

    def _wake_macro_waiters(self):
        """Release a macro blocked on an ok (its bytes stay accounted until GRBL answers)."""
        with self._lock:
            for p in list(self._inflight) + list(self._commands):
                if p.source == "macro" and p.event and not p.event.is_set():
                    p.result = "aborted"
                    p.event.set()

    def abort_macro(self):
        self._macro_abort.set()
        self._wake_macro_waiters()

    def _stop_sequence(self, raise_z):
        from machine import probing
        moving = self.state in ("Run", "Jog", "Home")
        yield Realtime(RT_HOLD)
        if moving:
            end = time.time() + 3.0
            while time.time() < end:
                yield Wait(0.1)
                if self.state == "Hold" and self.status.substate == 0:
                    break
        yield Realtime(RT_RESET)
        yield Wait(1.0)
        if self.state == "Alarm":
            return "GRBL is in ALARM after the reset (it was still moving). Home again before continuing."
        mz = self.status.mpos[2] if self.status.mpos else None
        for step in probing.safe_stop_lines(self.homed, raise_z, mz):
            yield Cmd(step)
        return "Stopped: spindle off (M5){}".format(", Z raised" if raise_z else "")

    # ---- macros ------------------------------------------------------------------------------
    def run_macro(self, gen, name="macro", force=False):
        """Run a generator of macro steps in a worker thread. Each yielded step is executed and
        its result sent back into the generator; its return value is reported in macro_done."""
        if self.macro_running:
            if not force:
                raise RuntimeError("another sequence is running")
            self._macro_abort.set()
            self._macro.join(2.0)
        if self.job_active and not self.stream.waiting_for_user and not force:
            raise RuntimeError("a job is running")
        self._macro_abort.clear()
        t = threading.Thread(target=self._macro_thread, args=(gen, name), daemon=True,
                             name="grbl-macro")
        self._macro = t
        t.start()
        return t

    def _macro_thread(self, gen, name):
        try:
            result = self.execute_steps(gen)
            self._event("macro_done", (name, result))
        except Exception as e:
            self._event("macro_failed", (name, str(e)))

    def execute_steps(self, gen):
        """Drive a step generator synchronously (also used by tests)."""
        send_val = None
        while True:
            try:
                step = gen.send(send_val)
            except StopIteration as stop:
                return stop.value
            send_val = None
            if isinstance(step, Realtime):
                self.realtime(step.data)
                if step.data == RT_RESET:
                    self._macro_abort.clear()
                continue
            if isinstance(step, Wait):
                time.sleep(step.seconds)
                continue
            if self._macro_abort.is_set():
                gen.close()
                raise MacroError("aborted ({})".format(
                    alarm_text(self.last_alarm) if self.last_alarm else "stopped"))
            if isinstance(step, Sync):
                r = self.send("G4P0.01", wait=True, timeout=step.timeout, source="macro")
                if r != "ok":
                    raise MacroError("motion did not complete ({})".format(r))
                st = self.wait_status(2.0)
                if st is None:
                    raise MacroError("no status report from GRBL")
                send_val = st
            elif isinstance(step, Cmd):
                r = self.send(step.line, wait=True, timeout=step.timeout, source="macro")
                if isinstance(r, tuple):
                    r, prb = r
                else:
                    prb = None
                if self._macro_abort.is_set():
                    raise MacroError("aborted ({})".format(
                        alarm_text(self.last_alarm) if self.last_alarm else "stopped"))
                if r != "ok":
                    raise MacroError("{} failed: {}".format(
                        step.line, error_text(r) if isinstance(r, int) else r))
                if isinstance(step, Probe):
                    if prb is None or not prb[3]:
                        raise MacroError("probe did not trigger: " + step.line)
                    send_val = prb
            else:
                raise MacroError("unknown step {!r}".format(step))
