"""Custom G-code blocks in Post Settings: normalising, placeholders, warnings, the --blocks argument."""
import base64
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import post_settings as ps


class TestPostBlocks(unittest.TestCase):
    def test_defaults_have_no_blocks(self):
        s = ps.normalized(None)
        self.assertEqual((s["startup"], s["footer"], s["tool_blocks"]), ("", "", []))
        self.assertNotIn("--blocks", ps.build_args(ps.DEFAULTS))

    def test_normalized_cleans_blocks(self):
        s = ps.normalized({"startup": "  G54 \n\n G40|G49  ", "footer": "M9",
                           "tool_blocks": [{"match": " 1, 2 ", "before": "G4 P1", "after": ""},
                                           {"match": "", "before": "", "after": ""},
                                           "junk", {"match": "", "after": "M8"}]})
        self.assertEqual(s["startup"], "G54\nG40\nG49")
        self.assertEqual(s["tool_blocks"], [{"match": "1, 2", "before": "G4 P1", "after": ""},
                                            {"match": "*", "before": "", "after": "M8"}])

    def test_blocks_argument_round_trips_through_shlex(self):
        import shlex
        s = dict(ps.DEFAULTS, startup="G54\nM8 ; vac | on", footer="M9",
                 tool_blocks=[{"match": "*", "before": "G4 P{tool}", "after": "(rpm {rpm})"}])
        args = ps.build_args(s)
        tokens = shlex.split(args)
        blk = [t for t in tokens if t.startswith("--blocks=")]
        self.assertEqual(len(blk), 1)
        data = json.loads(base64.urlsafe_b64decode(blk[0].split("=", 1)[1]).decode())
        self.assertEqual(data["startup"], "G54\nM8 ; vac\non")        # '|' is a line break
        self.assertEqual(data["footer"], "M9")
        self.assertEqual(data["tool_blocks"][0]["before"], "G4 P{tool}")

    def test_tool_rule_matches(self):
        m = ps.tool_rule_matches
        self.assertTrue(m("*", 5, "anything"))
        self.assertTrue(m("1,3", 3, "x") and not m("1,3", 2, "x"))
        self.assertTrue(m("v-bit", 9, "60 deg V-Bit") and not m("ball", 9, "60 deg V-Bit"))
        self.assertTrue(m("02", 2, ""))

    def test_expand_keeps_unknown_placeholders(self):
        self.assertEqual(ps.expand("(job {job}) {nope} {", {"job": "Sign"}), "(job Sign) {nope} {")
        self.assertEqual(ps.expand("G4 P{tool}\nM3 S{rpm}", {"tool": 2, "rpm": 18000}), "G4 P2\nM3 S18000")

    def test_warnings(self):
        self.assertEqual(ps.block_warnings(ps.DEFAULTS), [])
        w = ps.block_warnings(dict(ps.DEFAULTS, startup="G91\nG20\nM30 ; end {tool}",
                                   footer="M9 {bogus}",
                                   tool_blocks=[{"match": "1", "before": "M5", "after": "G10 L2 P1 X0"}]))
        text = "\n".join(w)
        for needle in ("G91", "units", "M2/M30", "{tool} only works", "unknown placeholder {bogus}",
                       "spindle commands", "work offsets"):
            self.assertIn(needle, text)
        # comments are not code
        self.assertEqual(ps.block_warnings(dict(ps.DEFAULTS, startup="G54 ; G91 M30 (G20)")), [])


if __name__ == "__main__":
    unittest.main()
