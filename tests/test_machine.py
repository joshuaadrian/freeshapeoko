"""Headless tests for machine control (GRBL driver, streaming, probing, checks) against
tests/fake_grbl.py. No FreeCAD, no serial port, no real machine.

Run: python tests/test_machine.py   (or FreeCAD's python / freecadcmd)
"""
import os
import queue
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from machine import grbl, probing, gcode_check  # noqa: E402
from machine.stream import JobStream, clean_line, split_comment  # noqa: E402
from machine.grbl_codes import alarm_text, error_text  # noqa: E402
from tests.fake_grbl import FakeGrbl, FakeTransport  # noqa: E402


def make(homing=True, **kw):
    fake = FakeGrbl(homing=homing, **kw)
    c = grbl.GrblController(transport_factory=lambda port: FakeTransport(fake), poll_interval=0.02)
    c.connect("fake")
    return fake, c


def drain(c, kinds=None, timeout=5.0, until=None):
    """Collect events; stop when an event of kind `until` arrives."""
    got = []
    end = time.time() + timeout
    while time.time() < end:
        try:
            k, d = c.events.get(timeout=0.05)
        except queue.Empty:
            continue
        if kinds is None or k in kinds:
            got.append((k, d))
        if until and k == until:
            return got
    return got


def wait_for(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


class TestParsing(unittest.TestCase):
    def test_status_mpos_wco(self):
        st = grbl.parse_status("<Idle|MPos:-10.000,-20.500,-3.000|FS:0,0|WCO:-5.000,-6.000,-7.000>")
        self.assertEqual(st.state, "Idle")
        self.assertEqual(st.mpos, (-10.0, -20.5, -3.0))
        self.assertEqual(st.wco, (-5.0, -6.0, -7.0))
        self.assertIsNone(st.wpos)

    def test_status_fields(self):
        st = grbl.parse_status("<Hold:0|WPos:1.000,2.000,3.000|Bf:15,128|Ln:99|F:500|Ov:110,100,90|Pn:XPZ|A:SF>")
        self.assertEqual(st.state, "Hold")
        self.assertEqual(st.substate, 0)
        self.assertEqual(st.wpos, (1.0, 2.0, 3.0))
        self.assertEqual(st.buffer, (15, 128))
        self.assertEqual(st.line, 99)
        self.assertEqual(st.feed, 500.0)
        self.assertEqual(st.ov, (110, 100, 90))
        self.assertIn("P", st.pins)
        self.assertEqual(st.accessories, "SF")
        st = grbl.parse_status("<Run|MPos:0,0,0|FS:1200,18000>")
        self.assertEqual((st.feed, st.spindle), (1200.0, 18000.0))
        self.assertIsNone(grbl.parse_status("ok"))

    def test_line_kinds(self):
        P = grbl.parse_line
        self.assertEqual(P("ok"), ("ok", None))
        self.assertEqual(P("error:20"), ("error", 20))
        self.assertEqual(P("ALARM:5"), ("alarm", 5))
        self.assertEqual(P("Grbl 1.1f ['$' for help]"), ("banner", "1.1f"))
        self.assertEqual(P("GrblHAL 1.1f ['$' or '$HELP' for help]")[0], "banner")
        self.assertEqual(P("$130=838.000"), ("setting", (130, 838.0)))
        self.assertEqual(P("[PRB:1.000,2.000,-3.500:1]"), ("prb", (1.0, 2.0, -3.5, True)))
        self.assertEqual(P("[PRB:0.000,0.000,0.000:0]")[1][3], False)
        self.assertEqual(P("[GC:G0 G54 G17 G21 G90 G94 M5 M9 T0 F0 S0]")[0], "gc")
        self.assertEqual(P("[MSG:'$H'|'$X' to unlock]"), ("msg", "'$H'|'$X' to unlock"))
        self.assertEqual(P("[G54:-10.000,-20.000,-30.000]"), ("offset", ("G54", (-10.0, -20.0, -30.0))))

    def test_code_text(self):
        self.assertIn("Unsupported", error_text(20))
        self.assertIn("Hard limit", alarm_text(1))
        self.assertIn("did not contact", alarm_text(5))
        self.assertIn("Unknown", error_text(999))


class TestFormatting(unittest.TestCase):
    def test_jog(self):
        self.assertEqual(grbl.jog_command(10, 0, 0, 2000), "$J=G91 G21 X10 F2000")
        self.assertEqual(grbl.jog_command(0, -0.1, 0, 500), "$J=G91 G21 Y-0.1 F500")
        self.assertEqual(grbl.jog_command(0, 0, 0.001, 30, inches=True), "$J=G91 G20 Z0.001 F30")
        self.assertEqual(grbl.jog_command(1, 2, 0, 1000), "$J=G91 G21 X1 Y2 F1000")
        with self.assertRaises(ValueError):
            grbl.jog_command(0, 0, 0, 100)
        with self.assertRaises(ValueError):
            grbl.jog_command(1, 0, 0, 0)
        self.assertEqual(grbl.jog_to_command(x=0, y=0, feed=3000), "$J=G90 G21 X0 Y0 F3000")

    def test_zero(self):
        self.assertEqual(grbl.zero_command("XYZ"), "G10 L20 P0 X0 Y0 Z0")
        self.assertEqual(grbl.zero_command("z", {"Z": 15.5}), "G10 L20 P0 Z15.5")
        with self.assertRaises(ValueError):
            grbl.zero_command("A")

    def test_continuous_jog_distance(self):
        d = grbl.continuous_jog_distance(+1, 0, (-100, 0, 0), 838)
        self.assertAlmostEqual(d, 99.5)
        d = grbl.continuous_jog_distance(-1, 0, (-100, 0, 0), 838)
        self.assertAlmostEqual(d, -737.5)
        self.assertEqual(grbl.continuous_jog_distance(+1, 2, (0, 0, -0.2), 100), 0.0)
        self.assertIsNone(grbl.continuous_jog_distance(+1, 0, (0, 0, 0), 838, homed=False))
        self.assertIsNone(grbl.continuous_jog_distance(+1, 0, (0, 0, 0), None))


class TestJobStream(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(clean_line("g0 x1.0 (move) y2 ; done"), "G0X1.0Y2")
        self.assertEqual(clean_line("(only comment)"), "")
        self.assertEqual(clean_line("%"), "")
        self.assertEqual(clean_line("$J=G91 X1 F100"), "$J=G91 X1 F100")
        self.assertEqual(split_comment("M0 ; Change to tool T2, then resume"),
                         ("M0 ", "Change to tool T2, then resume"))

    def test_tool_change_items(self):
        lines = ["G90 G21", "M3 S10000", "G1 X1 F500", "M5 ; stop", "G0 Z10",
                 "M6 T2", "M0 ; Pause for BitSetter tool length measurement", "M3 S12000",
                 "G1 X2", "M0 ; Change to tool T3, then resume", "G1 X3", "M0 (check clamps)",
                 "M30"]
        s = JobStream(lines)
        pauses = [p for k, _, p in s.items if k == "pause"]
        self.assertEqual([p["kind"] for p in pauses], ["tool_change", "tool_change", "m0"])
        self.assertEqual([p["tool"] for p in pauses], [2, 3, None])
        sent = [p for k, _, p in s.items if k == "line"]
        self.assertFalse(any("M6" in l or l.startswith("M0") for l in sent), sent)
        self.assertEqual(s.total, len(sent))

    def test_modal_restore(self):
        s = JobStream(["G20", "G90", "G1 X1 F40", "M6 T2", "G1 X2"])
        s.start()
        while s.peek() and s.peek()[0] == "line":
            s.take()
        self.assertEqual(s.peek()[0], "pause")
        self.assertEqual(s.modal_restore(), "G54G90G20F40")


class TestGcodeCheck(unittest.TestCase):
    PROG = ["G21 G90", "G0 Z5", "G0 X0 Y0", "G1 Z-3 F300", "G1 X100 F1000", "G1 Y50",
            "G3 X100 Y150 I0 J50", "G0 Z5", "M6 T2", "G0 X0 Y0"]

    def test_analyze(self):
        info = gcode_check.analyze(self.PROG)
        self.assertAlmostEqual(info.min[2], -3.0)
        self.assertAlmostEqual(info.max[0], 150.0, delta=0.5)   # arc bulges to X150
        self.assertAlmostEqual(info.max[1], 150.0)
        self.assertEqual(info.tool_changes, 1)
        self.assertEqual(info.tools, [2])
        self.assertGreater(info.est_seconds, 0)
        self.assertEqual(len(info.line_times), len(self.PROG))

    def test_inch(self):
        info = gcode_check.analyze(["G20 G90", "G0 X1 Y2 Z0.5", "G1 Z-0.1 F20"])
        self.assertAlmostEqual(info.max[0], 25.4)
        self.assertAlmostEqual(info.min[2], -2.54)

    def test_bounds(self):
        info = gcode_check.analyze(self.PROG)
        self.assertEqual(gcode_check.check_bounds(info, (838, 838, 101)), [])
        w = gcode_check.check_bounds(info, (100, 100, 101))
        self.assertTrue(any("X travel" in x for x in w) and any("Y travel" in x for x in w))
        # zero 50 mm from the right limit: X reaches +100 past it
        w = gcode_check.check_bounds(info, (838, 838, 101), wco=(-50, -400, -60),
                                     travel=(838, 838, 101), homed=True)
        self.assertTrue(any("X" in x and "high" in x for x in w), w)
        # Z zero 2 mm below the top switch: Z5 clearance hits the top
        w = gcode_check.check_bounds(info, None, wco=(-400, -400, -2), travel=(838, 838, 101), homed=True)
        self.assertTrue(any("top switch" in x for x in w), w)
        w = gcode_check.check_bounds(info, None, wco=(-400, -400, -50), travel=(838, 838, 101), homed=True)
        self.assertEqual(w, [])
        w = gcode_check.check_bounds(info, None, wco=(0, 0, 0), travel=(838, 838, 101), homed=False)
        self.assertTrue(any("not homed" in x for x in w))


class TestController(unittest.TestCase):
    def tearDown(self):
        c = getattr(self, "c", None)
        if c:
            c.disconnect()
        f = getattr(self, "fake", None)
        if f:
            f.stop()

    def test_connect_alarm_and_home(self):
        self.fake, self.c = make(homing=True)
        c = self.c
        self.assertEqual(c.version, "1.1f")
        self.assertTrue(wait_for(lambda: c.state == "Alarm"))
        self.assertFalse(c.homed)
        self.assertEqual(c.settings.get(130), 838)
        with self.assertRaises(RuntimeError):
            c.start_job(JobStream(["G0 X1"]))
        self.assertFalse(c.can_jog())
        self.assertEqual(c.send("$H", wait=True), "ok")
        self.assertTrue(c.homed)
        self.assertTrue(wait_for(lambda: c.state == "Idle"))
        self.assertTrue(c.can_jog())

    def test_jog_and_zero(self):
        self.fake, self.c = make(homing=False)
        c = self.c
        wait_for(lambda: c.state == "Idle")
        c.jog(10, 0, 0, 1000)
        self.assertTrue(wait_for(lambda: abs(self.fake.mpos[0] - (-390.0)) < 1e-6))
        c.zero("XY")
        self.assertTrue(wait_for(lambda: self.fake.wco[0] == -390.0))
        self.assertIn("$J=G91 G21 X10 F1000", self.fake.lines_received)
        self.assertIn("G10L20P0X0Y0", self.fake.lines_received)
        self.assertTrue(wait_for(lambda: c.status.wpos and abs(c.status.wpos[0]) < 1e-6))

    def test_jog_clamped_without_soft_limits(self):
        self.fake, self.c = make(homing=True, settings={20: 0})
        c = self.c
        self.assertEqual(c.send("$H", wait=True), "ok")      # fake homes to (-1, -1, -1)
        wait_for(lambda: c.state == "Idle" and c.status.mpos == (-1.0, -1.0, -1.0))
        c.jog(10, 0, 0, 1000)                                  # only 0.5 mm of room left
        self.assertTrue(wait_for(lambda: abs(self.fake.mpos[0] - (-0.5)) < 1e-6))
        self.assertIn("$J=G91 G21 X0.5 F1000", self.fake.lines_received)
        wait_for(lambda: c.status.mpos and abs(c.status.mpos[0] + 0.5) < 1e-6)
        with self.assertRaises(RuntimeError):
            c.jog(1, 0, 0, 1000)

    def _stream(self, lines, **kw):
        self.fake, self.c = make(homing=False, **kw)
        c = self.c
        wait_for(lambda: c.state == "Idle")
        while not c.events.empty():
            c.events.get()
        job = JobStream(lines)
        c.start_job(job)
        return job

    def test_streaming_never_overflows(self):
        lines = ["G21 G90", "G1 F1000"]
        for i in range(1500):
            lines.append("G1 X%.4f Y%.4f Z%.4f ; filler comment %d" % (i * 0.1, (i % 37) * 0.7, -(i % 5) * 0.1, i))
            if i % 7 == 0:
                lines.append("(comment only line)")
        job = self._stream(lines)
        ev = drain(self.c, until="job_done", timeout=30)
        self.assertEqual(ev[-1][0], "job_done", ev[-5:])
        self.assertFalse(self.fake.overflow)
        self.assertLessEqual(self.fake.max_rx_used, 127)
        self.assertLessEqual(self.c.max_used, 127)
        self.assertGreater(self.c.max_used, 90)      # actually used the buffer
        sent = [l for l in self.fake.lines_received if not l.startswith("$")]
        expected = [clean_line(l) for l in lines if clean_line(l)]
        self.assertEqual(sent[-len(expected):], expected)
        self.assertEqual(job.acked_n, job.total)

    def test_tool_change_pause(self):
        lines = ["G21 G90", "G1 X1 F500", "M5", "G0 Z10", "M6 T2",
                 "M0 ; Pause for BitSetter tool length measurement", "M3 S12000", "G1 X2", "M30"]
        job = self._stream(lines)
        ev = drain(self.c, until="pause_request", timeout=5)
        self.assertEqual(ev[-1][0], "pause_request")
        info = ev[-1][1]
        self.assertEqual(info["kind"], "tool_change")
        self.assertEqual(info["tool"], 2)
        self.assertTrue(job.waiting_for_user)
        self.assertTrue(self.c.can_jog())                 # user may jog/re-zero during the pause
        self.assertNotIn("M3S12000", self.fake.lines_received)
        self.assertFalse(any("M6" in l for l in self.fake.lines_received))
        self.assertFalse(any(l.startswith("M0") for l in self.fake.lines_received))
        self.c.resume_job()
        ev = drain(self.c, until="job_done", timeout=5)
        self.assertEqual(ev[-1][0], "job_done")
        self.assertIn("M3S12000", self.fake.lines_received)
        self.assertEqual(job.acked_n, job.total)

    def test_jog_disabled_while_running(self):
        self._stream(["G1 F100"] + ["G1 X%d" % i for i in range(200)], motion_time=0.002)
        self.assertFalse(self.c.can_jog())
        with self.assertRaises(RuntimeError):
            self.c.jog(1, 0, 0, 100)
        drain(self.c, until="job_done", timeout=10)

    def test_error_holds_job(self):
        job = self._stream(["G21", "G1 X5", "G1 X6 F100", "G1 X7"])  # G1 without F -> error:22
        ev = drain(self.c, until="job_error", timeout=5)
        self.assertEqual(ev[-1][0], "job_error")
        self.assertIn("error:22", ev[-1][1])
        self.assertEqual(job.error_index, 1)

    def test_alarm_stops_job(self):
        lines = ["G1 F100"] + ["G1 X%d" % i for i in range(100)]
        self.fake, self.c = make(homing=False)
        wait_for(lambda: self.c.state == "Idle")
        self.fake.alarm_on_line = "G1X50"
        job = JobStream(lines)
        self.c.start_job(job)
        ev = drain(self.c, until="job_error", timeout=5)
        self.assertEqual(ev[-1][0], "job_error")
        self.assertIn("Hard limit", ev[-1][1])
        self.assertTrue(job.finished)

    def test_safe_stop(self):
        self._stream(["G1 F100"] + ["G1 X%d" % i for i in range(300)], motion_time=0.01)
        time.sleep(0.2)
        self.assertTrue(wait_for(lambda: self.c.state == "Run", 2))
        self.c.stop_job()
        ev = drain(self.c, kinds=("macro_done", "macro_failed"), until="macro_done", timeout=8)
        self.assertEqual(ev[-1][0], "macro_done", ev)
        self.assertIn("Stopped", ev[-1][1][1])
        self.assertNotEqual(self.fake.state, "Alarm")     # held first, so the reset kept position
        self.assertFalse(self.fake.spindle_on)
        self.assertIn("M5", self.fake.lines_received)
        self.assertFalse(self.c.job_active)

    def test_overrides_and_realtime(self):
        self.fake, self.c = make(homing=False)
        self.c.realtime(grbl.OV_FEED_PLUS_10)
        self.c.realtime(grbl.OV_SPINDLE_MINUS_10)
        self.assertTrue(wait_for(lambda: self.fake.ov == [110, 100, 90]))
        self.c.realtime(grbl.OV_FEED_100)
        self.assertTrue(wait_for(lambda: self.fake.ov[0] == 100))
        self.assertTrue(wait_for(lambda: self.c.status.ov is not None, 3))


class TestProbing(unittest.TestCase):
    def setUp(self):
        self.fake, self.c = make(homing=True)
        self.assertEqual(self.c.send("$H", wait=True), "ok")
        wait_for(lambda: self.c.state == "Idle")

    def tearDown(self):
        self.c.disconnect()
        self.fake.stop()

    def run_steps(self, gen):
        return self.c.execute_steps(gen)

    def test_probe_z_sequence(self):
        self.fake.mpos = [-300.0, -300.0, -50.0]
        self.fake.probe_z = -60.0
        msg = self.run_steps(probing.probe_z({"thickness": 15.5}, self.c.status))
        self.assertIn("Z zero", msg)
        # work Z at the plate top must equal the thickness -> wco = -60 - 15.5
        self.assertAlmostEqual(self.fake.wco[2], -75.5, places=3)
        g38 = [l for l in self.fake.lines_received if l.startswith("G38.2")]
        self.assertEqual(len(g38), 2)
        self.assertIn("F100", g38[0])
        self.assertIn("F25", g38[1])
        self.assertEqual(self.fake.distance, 90)              # modal restored

    def test_probe_z_misses(self):
        self.fake.mpos = [-300.0, -300.0, -10.0]
        self.fake.probe_z = -60.0       # 20 mm search from -10 never reaches it
        with self.assertRaises(grbl.MacroError):
            self.run_steps(probing.probe_z(None, self.c.status))
        self.assertEqual(self.fake.state, "Alarm")

    def test_probe_refuses_when_pin_triggered(self):
        self.fake.probe_pin = True
        st = self.c.wait_status(2)
        self.assertIn("P", st.pins)
        with self.assertRaises(RuntimeError):
            self.run_steps(probing.probe_z(None, st))
        self.assertFalse(any(l.startswith("G38") for l in self.fake.lines_received))

    def test_bitzero_corner(self):
        self.fake.mpos = [-204.0, -207.0, -62.0]   # pin inside the bore, below the plate top
        self.fake.probe_z = -60.0 + 0.0             # plate top above the bore floor
        # make Z contact happen on the plate: after XY, Z rises 13 then probes down
        msg = self.run_steps(probing.probe_corner_xyz({"thickness": 13.0}, self.c.status))
        self.assertAlmostEqual(self.fake.wco[0], -205.0, places=3)
        self.assertAlmostEqual(self.fake.wco[1], -205.0, places=3)
        self.assertAlmostEqual(self.fake.wco[2], -73.0, places=3)
        self.assertIn("X/Y zero", msg)

    def test_bitsetter_tool_change(self):
        params = {"x": -5.0, "y": -800.0}
        self.fake.mpos = [-400.0, -400.0, -20.0]
        self.fake.set_wco([-400.0, -400.0, -80.0])    # work Z0 set with tool 1
        self.fake.probe_z = -90.0                      # tool 1 triggers here
        ref = self.run_steps(probing.bitsetter_measure(params, self.c.status, True))
        self.assertAlmostEqual(ref, -90.0, places=3)
        self.assertIn("G53G0X-5Y-800", self.fake.lines_received)
        self.fake.mpos = [-400.0, -400.0, -20.0]       # cutting again, then the next M6
        # tool change: user fits a bit 2 mm longer -> triggers 2 mm higher
        back = self.run_steps(probing.tool_change_go(params, True))
        self.fake.probe_z = -88.0
        wco_before = self.fake.wco[2]
        new_ref = self.run_steps(probing.tool_change_finish(
            params, self.c.status, True, ref, back, "G54G90G21F500"))
        self.assertAlmostEqual(new_ref, -88.0, places=3)
        # longer bit: work zero must move up by 2 mm so the tip still meets the stock at Z0
        self.assertAlmostEqual(self.fake.wco[2], wco_before + 2.0, places=3)
        self.assertEqual(self.fake.feed, 500)
        self.assertAlmostEqual(self.fake.mpos[0], -400.0, places=3)

    def test_bitsetter_requires_location_and_homing(self):
        with self.assertRaises(RuntimeError):
            self.run_steps(probing.bitsetter_measure({}, self.c.status, True))
        with self.assertRaises(RuntimeError):
            self.run_steps(probing.bitsetter_measure({"x": 0, "y": 0}, self.c.status, False))

    def test_go_to_zero_raises_first(self):
        self.fake.set_wco([-300.0, -300.0, -60.0])
        self.fake.mpos = [-250.0, -250.0, -55.0]
        start = len(self.fake.lines_received)
        self.run_steps(probing.go_to_zero(self.c.wait_status(2), True))
        sent = self.fake.lines_received[start:]
        self.assertEqual(sent[1], "G53G0Z-5")
        self.assertEqual(sent[2], "G0X0Y0")
        self.assertEqual(self.fake.mpos, [-300.0, -300.0, -5.0])

    def test_raise_only_moves_up(self):
        self.assertEqual(probing.raise_z_lines(True, -5.0, -2.0), [])
        self.assertEqual(probing.raise_z_lines(True, -5.0, -40.0), ["G21G90", "G53G0Z-5"])
        self.assertEqual(probing.raise_z_lines(False), ["G21G91", "G0Z5", "G90"])

    def test_macro_thread_events(self):
        self.fake.mpos = [-300.0, -300.0, -50.0]
        self.c.run_macro(probing.probe_z({"thickness": 10}, self.c.status), name="Probe Z")
        ev = drain(self.c, kinds=("macro_done", "macro_failed"), until="macro_done", timeout=5)
        self.assertEqual(ev[-1][0], "macro_done")
        self.assertEqual(ev[-1][1][0], "Probe Z")


class TestSerialPty(unittest.TestCase):
    """The real pyserial transport against the fake controller on a pseudo-terminal."""

    def test_serial_transport(self):
        try:
            import serial  # noqa: F401
            import pty  # noqa: F401
        except ImportError:
            self.skipTest("pyserial / pty not available")
        from tests.fake_grbl import start_pty
        fake, path = start_pty(homing=False, motion_time=0.0)
        c = grbl.GrblController(poll_interval=0.05)
        try:
            c.connect(path)
            self.assertEqual(c.version, "1.1f")
            self.assertTrue(wait_for(lambda: c.state == "Idle"))
            job = JobStream(["G21 G90", "G1 F500"] + ["G1 X%d Y%d" % (i, i % 9) for i in range(300)])
            c.start_job(job)
            ev = drain(c, until="job_done", timeout=20)
            self.assertEqual(ev[-1][0], "job_done")
            self.assertLessEqual(fake.max_rx_used, 127)
            self.assertFalse(fake.overflow)
        finally:
            c.disconnect()
            fake.stop()


class TestAccessoriesControl(unittest.TestCase):
    """BitSetter workflow end to end and BitRunner (spindle output) handling, fake GRBL only."""

    def setUp(self):
        self.fake, self.c = make(homing=True)
        self.assertEqual(self.c.send("$H", wait=True), "ok")
        wait_for(lambda: self.c.state == "Idle")

    def tearDown(self):
        self.c.disconnect()
        self.fake.stop()

    def test_positions(self):
        self.assertEqual(probing.default_bitsetter_xy(838, 838), (-10.0, -823.0))
        self.assertEqual(probing.front_center_xy(838, 432), (-419.0, -417.0))
        self.assertEqual(probing.tool_change_xy("bitsetter", (-3, -820), (838, 838)), (-3, -820))
        self.assertIsNone(probing.tool_change_xy("bitsetter", (None, None), (838, 838)))
        self.assertEqual(probing.tool_change_xy("front", None, (838, 838)), (-419.0, -823.0))
        self.assertIsNone(probing.tool_change_xy("stay", (-3, -820), (838, 838)))
        self.assertIsNone(probing.tool_change_xy("front", None, None))

    def test_spindle_state_and_off(self):
        c = self.c
        c.send("M3S18000", wait=True)
        self.assertTrue(wait_for(lambda: c.status.spindle_on))
        c.spindle_off()
        self.assertTrue(wait_for(lambda: not c.status.spindle_on))
        self.assertEqual(self.fake.lines_received[-1], "M5")
        # during a feed hold the spindle-stop override (0x9E) is used, not a G-code line
        c.send("M3S18000", wait=True)
        self.fake.motion_time = 0.5
        c.send("G0X-300")
        self.assertTrue(wait_for(lambda: c.state == "Run", 2))
        c.feed_hold()
        self.assertTrue(wait_for(lambda: c.state == "Hold", 2))
        n = len(self.fake.lines_received)
        c.spindle_off()
        self.assertTrue(wait_for(lambda: not self.fake.spindle_on))
        self.assertEqual(len(self.fake.lines_received), n)

    def test_full_bitsetter_job(self):
        """Measure the first bit, run a job with M6 T2: park at the BitSetter, prompt, measure
        the new (2 mm longer) bit, shift work Z, return, restore modal state, finish."""
        c, fake = self.c, self.fake
        params = {"x": -3.0, "y": -820.0, "fast_feed": 600.0, "slow_feed": 40.0}
        fake.mpos = [-400.0, -400.0, -30.0]
        fake.set_wco([-400.0, -400.0, -80.0])
        fake.probe_z = -90.0
        ref = c.execute_steps(probing.bitsetter_measure(params, c.status, c.homed))
        self.assertAlmostEqual(ref, -90.0, places=3)
        self.assertTrue(any(l.startswith("G38.2") and l.endswith("F600") for l in fake.lines_received))
        self.assertTrue(any(l.startswith("G38.2") and l.endswith("F40") for l in fake.lines_received))
        c.send("G53G0X-400Y-400", wait=True)
        lines = ["G90 G21", "M3 S18000", "G4 P3", "G1 Z-1 F300", "G1 X10 F1200", "M5",
                 "G0 Z10", "M6 T2", "M3 S16000", "G4 P3", "G1 Z-1 F300", "G1 X0", "M5", "M2"]
        while not c.events.empty():
            c.events.get()
        job = JobStream(lines)
        c.start_job(job)
        ev = drain(c, until="pause_request", timeout=5)
        self.assertEqual(ev[-1][1]["tool"], 2)
        self.assertFalse(fake.spindle_on)                       # M5 ran before the M6
        back = c.execute_steps(probing.tool_change_go(
            params, c.homed, probing.tool_change_xy("bitsetter", (params["x"], params["y"]))))
        self.assertEqual(fake.mpos[:2], [-3.0, -820.0])        # parked at the BitSetter
        fake.probe_z = -88.0                                     # new bit is 2 mm longer
        wco_before = fake.wco[2]
        new_ref = c.execute_steps(probing.tool_change_finish(
            params, c.status, c.homed, ref, back, ev[-1][1]["restore"], True))
        self.assertAlmostEqual(new_ref, -88.0, places=3)
        self.assertAlmostEqual(fake.wco[2], wco_before + 2.0, places=3)
        self.assertAlmostEqual(fake.mpos[0], -390.0, places=3)  # back over the work (X10)
        c.resume_job()
        ev = drain(c, until="job_done", timeout=5)
        self.assertEqual(ev[-1][0], "job_done")
        self.assertIn("M3S16000", fake.lines_received)
        self.assertEqual(fake.lines_received[-1], "M2")
        self.assertFalse(any("M6" in l for l in fake.lines_received))


class TestWorkZero(unittest.TestCase):
    """$G modal display, G54-G59 switching, saved zeros (save / restore XY or XYZ via G10 L2)."""

    def setUp(self):
        self.fake = self.c = None

    def tearDown(self):
        if self.c:
            self.c.disconnect()
        if self.fake:
            self.fake.stop()

    def test_modal_words(self):
        from machine import workzero
        gc = "G0 G55 G17 G21 G90 G94 M5 M9 T2 F1200 S18000"
        m = workzero.parse_modal(gc)
        self.assertEqual((m["wcs"], m["units"], m["distance"], m["spindle"], m["tool"]),
                         ("G55", "G21", "G90", "M5", 2.0))
        text = workzero.describe_modal(gc)
        self.assertTrue(text.startswith("G55 | mm (G21) | absolute (G90) | rapid (G0)"), text)
        self.assertIn("T2 F1200 S18000", text)
        self.assertEqual(workzero.modal_warnings(gc), [])
        self.assertEqual(len(workzero.modal_warnings("G1 G54 G20 G91 G93")), 3)
        self.assertEqual(workzero.describe_modal(""), "")

    def test_restore_command_and_store(self):
        from machine import workzero
        e = workzero.zero_entry((-200.5, -300.25, -50.0), "g56")
        self.assertEqual(workzero.restore_command(e), "G10 L2 P3 X-200.5 Y-300.25 Z-50")
        self.assertEqual(workzero.restore_command(e, wcs="G54", axes="XY"), "G10 L2 P1 X-200.5 Y-300.25")
        cfg = {}
        workzero.save_zero(cfg, " Jig A ", e)
        self.assertIn("Jig A", cfg["saved_zeros"])
        with self.assertRaises(ValueError):
            workzero.save_zero(cfg, "  ", e)
        workzero.delete_zero(cfg, "Jig A")
        self.assertEqual(cfg["saved_zeros"], {})
        self.assertIn("saved_zeros", __import__("machine.settings", fromlist=["x"]).DEFAULTS)

    def test_wcs_switch_save_and_restore(self):
        from machine import workzero
        self.fake, self.c = make(homing=True)
        c, fake = self.c, self.fake
        self.assertTrue(wait_for(lambda: c.modal.startswith("G0 G54")))
        with self.assertRaises(RuntimeError):            # not homed: machine coords are meaningless
            c.restore_zero(workzero.zero_entry((0, 0, 0)))
        self.assertEqual(c.send("$H", wait=True), "ok")
        self.assertTrue(wait_for(lambda: c.state == "Idle"))
        c.set_wcs("G55")
        self.assertTrue(wait_for(lambda: c.active_wcs() == "G55"))
        c.jog(-100, -50, -20, 2000)
        self.assertTrue(wait_for(lambda: abs(fake.mpos[2] - (-21.0)) < 1e-6))
        c.zero("XYZ")
        self.assertTrue(wait_for(lambda: c.offsets.get("G55") == (-101.0, -51.0, -21.0)), c.offsets)
        self.assertEqual(fake.coords[54], [0.0, 0.0, 0.0])           # G54 untouched
        entry = workzero.zero_entry(c.current_offset(), c.active_wcs())
        self.assertEqual((entry["wcs"], entry["x"], entry["z"]), ("G55", -101.0, -21.0))
        # move on and zero somewhere else, then bring the saved XY back (Z stays)
        c.jog(-30, -30, -5, 2000)
        self.assertTrue(wait_for(lambda: abs(fake.mpos[2] - (-26.0)) < 1e-6))
        c.zero("XYZ")
        self.assertTrue(wait_for(lambda: fake.coords[55][0] == -131.0))
        line = c.restore_zero(entry, "XY")
        self.assertEqual(line, "G10 L2 P2 X-101 Y-51")
        self.assertTrue(wait_for(lambda: fake.coords[55] == [-101.0, -51.0, -26.0]), fake.coords[55])
        c.restore_zero(entry, "XYZ")
        self.assertTrue(wait_for(lambda: fake.coords[55] == [-101.0, -51.0, -21.0]))
        self.assertTrue(wait_for(lambda: c.offsets.get("G55") == (-101.0, -51.0, -21.0)))
        c.set_wcs("G54")
        self.assertTrue(wait_for(lambda: c.active_wcs() == "G54"))
        self.assertTrue(wait_for(lambda: tuple(c.wco) == (0.0, 0.0, 0.0)))
        with self.assertRaises(ValueError):
            c.set_wcs("G60")


class TestView3D(unittest.TestCase):
    def test_envelope_job_boxes(self):
        from machine import view3d
        env = view3d.envelope_work_box((838, 838, 100), (-500.0, -400.0, -60.0))
        self.assertEqual(env, ((-338.0, -438.0, -40.0), (500.0, 400.0, 60.0)))
        self.assertIsNone(view3d.envelope_work_box(None, (0, 0, 0)))
        self.assertEqual(view3d.envelope_work_box((10, 10, 10), (0, 0, 0), positive_space=True),
                         ((0.0, 0.0, 0.0), (10.0, 10.0, 10.0)))
        info = gcode_check.analyze(["G0 Z5", "G0 X0 Y0", "G1 Z-3 F300", "G1 X100 Y50 F1000", "G0 Z5"])
        job = view3d.job_box(info)
        self.assertEqual(job, ((0.0, 0.0, -3.0), (100.0, 50.0, 5.0)))
        self.assertTrue(view3d.box_fits(job, env))
        self.assertFalse(view3d.box_fits(job, view3d.envelope_work_box((838, 838, 100), (-50.0, -400.0, -60.0))))
        self.assertTrue(view3d.box_fits(None, env))
        edges = view3d.box_edges(job)
        self.assertEqual(len(edges), 12)
        self.assertTrue(all(sum(a != b for a, b in zip(p, q)) == 1 for p, q in edges))


def run_tests():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    r = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if r.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run_tests())
