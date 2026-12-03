"""Sharing bundles: machine profiles, custom tools and post settings (needs FreeCAD for the profiles)."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sharing  # noqa: E402

TOOL = {"part_number": "X1", "name": "My 3 mm compression", "type": "EndMill",
        "geometry": {"diameter": 3.0, "flutes": 2, "cutting_edge_height": 12.0, "shank_diameter": 3.175}}


class FakeManager:
    def __init__(self, profiles):
        self.profiles = dict(profiles)
        self.saved = 0

    def save(self):
        self.saved += 1


class TestSharing(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_tools_merge_and_validation(self):
        merged, a, u, s = sharing.merge_tools([TOOL], [dict(TOOL, name="other"), {"part_number": "", "type": "x"},
                                                       dict(TOOL, part_number="X2")])
        self.assertEqual((a, u, s), (1, 0, 2))
        self.assertEqual(sorted(t["part_number"] for t in merged), ["X1", "X2"])
        merged, a, u, s = sharing.merge_tools([TOOL], [dict(TOOL, name="other")], overwrite=True)
        self.assertEqual((a, u, s, merged[0]["name"]), (0, 1, 0, "other"))
        self.assertFalse(sharing.valid_tool({"part_number": "1", "type": "EndMill", "geometry": {"diameter": 0}}))
        p = os.path.join(self.dir, "t.json")
        sharing.save_user_tools([TOOL], p)
        self.assertEqual(sharing.load_user_tools(p), [TOOL])
        self.assertEqual(sharing.load_user_tools(os.path.join(self.dir, "missing.json")), [])

    def test_bundle_roundtrip(self):
        from machine_profiles import MachineProfile
        import post_settings

        def mp(name):
            return MachineProfile(name, 838.0, 838.0, 101.0)
        a = MachineProfile.from_dict(mp("Shop S5").to_dict())
        mine = FakeManager({"Shop S5": a})
        post = post_settings.normalized({"sender": "gsender", "corner_feed": {"enabled": True, "min_pct": 40}})
        out = sharing.export_bundle(os.path.join(self.dir, "shop"), manager=mine, tools=[TOOL], post=post,
                                    note="garage")
        self.assertTrue(out["path"].endswith(".fsbundle"))
        self.assertEqual((out["profiles"], out["tools"], out["post"]), (1, 1, True))
        data = sharing.read_bundle(out["path"])
        self.assertIn("Shop S5", sharing.summary(data))
        # another computer: has its own "Shop S5" and nothing else
        theirs = FakeManager({"Shop S5": mp("Shop S5"), "Home": mp("Home")})
        data["profiles"]["Second"] = data["profiles"]["Shop S5"]
        with open(out["path"], "w", encoding="utf-8") as f:
            json.dump(data, f)
        saved = []
        tp = os.path.join(self.dir, "user_tools.json")
        rep = sharing.import_bundle(out["path"], manager=theirs, tools_path=tp, save_post=saved.append)
        self.assertEqual((rep["profiles_added"], rep["profiles_skipped"]), (["Second"], ["Shop S5"]))
        self.assertEqual(rep["tools_added"], 1)
        self.assertEqual(saved[0]["sender"], "gsender")
        self.assertEqual(saved[0]["corner_feed"]["min_pct"], 40.0)
        self.assertEqual(sorted(theirs.profiles), ["Home", "Second", "Shop S5"])
        self.assertIn("Added profiles: Second", sharing.describe_report(rep))
        rep2 = sharing.import_bundle(out["path"], manager=theirs, tools_path=tp, overwrite=True,
                                     include_post=False, save_post=saved.append)
        self.assertEqual(sorted(rep2["profiles_replaced"]), ["Second", "Shop S5"])
        self.assertEqual(len(saved), 1)
        self.assertEqual(rep2["tools_skipped"], 1)                    # same tool again: nothing to update

    def test_custom_tools_join_the_library(self):
        import cam_ops
        p = os.path.join(self.dir, "user_tools.json")
        sharing.save_user_tools([TOOL, dict(TOOL, part_number="201", name="My own 201")], p)
        old = sharing.user_tools_path
        sharing.user_tools_path = lambda: p
        try:
            tools = cam_ops.load_tools()
            self.assertEqual(cam_ops.find_tool("X1", tools)["name"], "My 3 mm compression")
            self.assertEqual(cam_ops.find_tool("201", tools)["name"], "My own 201")      # yours wins
            self.assertEqual(len([t for t in tools if t["part_number"] == "201"]), 1)
            self.assertIsNotNone(cam_ops.find_tool("102", tools))                         # built-ins stay
        finally:
            sharing.user_tools_path = old

    def test_rejects_other_files(self):
        p = os.path.join(self.dir, "x.json")
        with open(p, "w") as f:
            json.dump({"hello": 1}, f)
        with self.assertRaises(ValueError):
            sharing.read_bundle(p)
        with open(p, "w") as f:
            json.dump({"format": sharing.FORMAT, "version": 99}, f)
        with self.assertRaises(ValueError):
            sharing.read_bundle(p)


if __name__ == "__main__":
    unittest.main()
