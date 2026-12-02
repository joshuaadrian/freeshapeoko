"""BitSetter / BitRunner: posted G-code for every combination (FreeCAD needed, run under
freecadcmd), the Post Settings flags, the profile round-trip, and how Shapeoko Control's
streamer reads the result (pauses it will raise).
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import test_integration_freecad as _ti  # noqa: E402

FREECAD_AVAILABLE = _ti.FREECAD_AVAILABLE

COMBOS = [(bs, br) for bs in (False, True) for br in (False, True)]


class TestAccessoryFlags(unittest.TestCase):
    def test_post_flags(self):
        import accessories
        import post_settings as ps
        self.assertEqual(accessories.post_flags({"bitsetter": False, "bitrunner": False}),
                         ["--manual-router"])
        self.assertEqual(accessories.post_flags({"bitsetter": True, "bitrunner": True}, 2.5),
                         ["--bitrunner", "--spindle-wait=2.5", "--bitsetter-installed"])
        args = ps.build_args(ps.DEFAULTS, accessories={"bitsetter": True, "bitrunner": False})
        self.assertIn("--manual-router", args)
        self.assertIn("--bitsetter-installed", args)
        self.assertNotIn("--bitrunner", ps.build_args(ps.DEFAULTS))     # legacy when not given
        self.assertIn("--spindle-wait=3.0", ps.build_args(ps.DEFAULTS, accessories={"bitrunner": True}))
        self.assertTrue(ps.bitsetter_warning(ps.preset("ugs"), {"bitsetter": True}))
        self.assertEqual(ps.bitsetter_warning(ps.preset("carbide_motion"), {"bitsetter": True}), "")
        self.assertEqual(ps.bitsetter_warning(ps.preset("ugs"), {"bitsetter": False}), "")

    def test_profile_roundtrip(self):
        from machine_profiles import MachineProfile
        p = MachineProfile("M", 800, 800, 100, bitsetter=True, bitrunner=True)
        q = MachineProfile.from_dict(p.to_dict())
        self.assertTrue(q.bitsetter and q.bitrunner)
        old = p.to_dict()
        del old["bitsetter"], old["bitrunner"]
        r = MachineProfile.from_dict(old)                 # profiles saved before this change
        self.assertFalse(r.bitsetter or r.bitrunner)


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestAccessoryPost(unittest.TestCase):
    setUp = _ti.TestAdvancedOps.setUp
    tearDown = _ti.TestAdvancedOps.tearDown
    _square_sketch = _ti.TestAdvancedOps._square_sketch

    def _two_tool_job(self):
        cam = self.cam
        area = cam.face_feature(self.doc, cam.faces_from_objects([self._square_sketch()]))
        cam.create_vcarve(self.job, area, cam.find_tool("301"), 2.0, name="V90")
        cam.create_vcarve(self.job, area, cam.find_tool("302"), 2.0, name="V60")

    def _post(self, settings, acc):
        import post_settings
        from Path.Post.Processor import PostProcessorFactory
        self.job.PostProcessor = "freeshapeoko_grbl"
        self.job.PostProcessorOutputFile = os.path.join(self.test_dir, "out.nc")
        post_settings.apply_to_job(self.job, settings, acc)
        data = PostProcessorFactory.get_post_processor(self.job, self.job.PostProcessor).export()
        return "".join(g for _sp, g in data)

    @staticmethod
    def _code(line):
        return line.split(";", 1)[0].split("(", 1)[0].strip()

    def test_every_combination(self):
        import post_settings as ps
        from machine.stream import JobStream
        self._two_tool_job()
        for sender in ("carbide_motion", "ugs"):
            for bs, br in COMBOS:
                with self.subTest(sender=sender, bitsetter=bs, bitrunner=br):
                    g = self._post(dict(ps.preset(sender), spindle_dwell_s=3.0),
                                   {"bitsetter": bs, "bitrunner": br})
                    lines = g.splitlines()
                    codes = [self._code(l) for l in lines]
                    m6 = [i for i, c in enumerate(codes) if c.startswith("M6 T")]
                    tc_pauses = [i for i, l in enumerate(lines)
                                 if l.startswith("M0") and "hange to tool T" in l]
                    changes = m6 if sender == "carbide_motion" else tc_pauses
                    self.assertEqual(len(changes), 2, lines)          # first tool + one change
                    if sender == "carbide_motion":
                        self.assertFalse(tc_pauses)
                    else:
                        self.assertFalse(m6)
                    # M5 before every tool change, M3 S after it, M5 at the end
                    for i in changes:
                        before = [c for c in codes[max(0, i - 6):i] if c]
                        self.assertIn("M5", before)
                        after = [c for c in codes[i + 1:i + 6] if c]
                        self.assertTrue(any(c.startswith("M3 S") for c in after), after)
                    end = [c for c in codes if c]
                    self.assertIn("M5", end[-6:])
                    self.assertEqual(end[-1], "M2")
                    self.assertIn("; Accessories:", g)
                    dwell = [l for l in lines if l.startswith("G4 P3.0")]
                    on_prompts = [l for l in lines if l.startswith("M0 ; Turn the router ON")]
                    off_prompts = [l for l in lines if l.startswith("M0") and "router OFF" in l]
                    if br:
                        self.assertEqual(len(dwell), 2)                 # spin-up after each M3
                        self.assertFalse(on_prompts)
                        self.assertFalse(off_prompts)
                        self.assertIn("BitRunner", g)
                    else:
                        self.assertFalse(dwell)
                        self.assertEqual(len(on_prompts), 2)            # after each tool change
                        self.assertEqual(len(off_prompts), 2)           # before T2 + at the end
                        self.assertIn("Job done - turn the router OFF", g)
                        self.assertIn("manual router", g)
                    if bs:
                        self.assertIn("BitSetter", g.split("; Accessories:", 1)[1].splitlines()[0])
                        note = ("the sender measures this bit at M6" if sender == "carbide_motion"
                                else "measure the new bit and re-zero Z")
                        self.assertEqual(g.count(note), 2)
                    else:
                        self.assertNotIn("BitSetter:", g)
                    # what Shapeoko Control will do with this file
                    js = JobStream(lines)
                    kinds = [p["kind"] for k, _, p in js.items if k == "pause"]
                    self.assertEqual(kinds.count("tool_change"), 2, kinds)
                    # manual: router ON x2 + job done, plus the separate router-OFF M0 before an M6
                    self.assertEqual(kinds.count("m0"),
                                     0 if br else (4 if sender == "carbide_motion" else 3), kinds)
                    sent = [p for k, _, p in js.items if k == "line"]
                    self.assertFalse(any(x.startswith(("M6", "M0")) for x in sent))

    def test_bitsetter_confirm_mode_still_merges(self):
        import post_settings as ps
        from machine.stream import JobStream
        self._two_tool_job()
        g = self._post(dict(ps.preset("carbide_motion"), tool_change="m6_bitsetter"),
                       {"bitsetter": True, "bitrunner": True})
        self.assertEqual(g.count("M0 ; Pause for BitSetter"), 2)
        kinds = [p["kind"] for k, _, p in JobStream(g.splitlines()).items if k == "pause"]
        self.assertEqual(kinds, ["tool_change", "tool_change"])


def run_tests():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    r = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if r.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run_tests())
