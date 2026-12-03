"""Custom materials (user_materials.json) and per-tool feeds in feeds_speeds. Pure Python."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import feeds_speeds as fs  # noqa: E402

BIT = {"rpm": 16000, "feed_mm_min": 900.0, "plunge_mm_min": 250.0, "depth_per_pass_mm": 0.8, "stepover_pct": 35}


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fs_mat_")
        self.path = os.path.join(self.tmp, "user_materials.json")
        self._old = fs.USER_MATERIALS_PATH
        fs.USER_MATERIALS_PATH = self.path
        fs.reload()

    def tearDown(self):
        fs.USER_MATERIALS_PATH = self._old
        fs.reload()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestUserMaterials(_Base):
    def test_no_file_is_builtin_only(self):
        self.assertEqual(fs.load_user_materials(), {})
        self.assertEqual([m for m, _ in fs.list_materials()], list(fs.builtin_materials()))

    def test_custom_material_based_on_builtin_with_scale_and_own_bit(self):
        fs.save_user_materials({"walnut": {"name": "Walnut", "based_on": "hardwood", "feed_scale": 0.5,
                                           "bits": {"102": BIT}}})
        self.assertIn(("walnut", "Walnut"), fs.list_materials())
        hw = fs.recommend("hardwood", "carbide_compact_router", {"part_number": "201"})
        wn = fs.recommend("walnut", "carbide_compact_router", {"part_number": "201"})
        self.assertAlmostEqual(wn["feed_mm_min"], hw["feed_mm_min"] * 0.5, 1)    # base x scale
        self.assertIn("feed_scale", wn["derived_fields"])
        own = fs.recommend("walnut", "vfd_65mm", {"part_number": "102"})
        self.assertEqual(own["source"], fs.USER_SOURCE)
        self.assertEqual(own["depth_per_pass_mm"], 0.8)
        self.assertEqual(fs.get_material("walnut")["color"], fs.builtin_materials()["hardwood"]["color"])
        # unknown bit: chipload fallback from the (scaled) reference bits still works
        rec = fs.recommend("walnut", "carbide_compact_router", {"part_number": "X", "geometry": {"diameter": 4}})
        self.assertGreater(rec["feed_mm_min"], 0)

    def test_override_builtin_and_restore(self):
        base = fs.recommend("mdf", "carbide_compact_router", {"part_number": "201"})["feed_mm_min"]
        fs.save_user_materials({"mdf": {"name": "MDF (mine)", "bits": {"201": dict(BIT, rpm=18000)}}})
        self.assertEqual(dict(fs.list_materials())["mdf"], "MDF (mine)")
        self.assertEqual(len(fs.list_materials()), len(fs.builtin_materials()))
        self.assertEqual(fs.recommend("mdf", "carbide_compact_router", {"part_number": "201"})["feed_mm_min"],
                         900.0)
        fs.save_user_materials({})
        self.assertEqual(fs.recommend("mdf", "carbide_compact_router", {"part_number": "201"})["feed_mm_min"], base)

    def test_invalid_entries(self):
        with self.assertRaises(ValueError):
            fs.save_user_materials({"x": {"name": ""}})
        with self.assertRaises(ValueError):
            fs.save_user_materials({"x": {"name": "X", "bits": {"201": dict(BIT, feed_mm_min=0)}}})
        with open(self.path, "w") as f:
            f.write("not json")
        fs.reload()
        self.assertEqual(fs.load_user_materials(), {})
        with open(self.path, "w") as f:
            json.dump({"materials": {"ok": {"name": "OK"}, "bad": {"bits": {}}}}, f)
        self.assertEqual(list(fs.load_user_materials()), ["ok"])

    def test_material_id_for(self):
        self.assertEqual(fs.material_id_for("Black Walnut!"), "black_walnut")
        self.assertEqual(fs.material_id_for("MDF", {"mdf"}), "mdf_2")
        self.assertEqual(fs.material_id_for("???"), "material")


class TestToolFeeds(_Base):
    def test_tool_feeds_take_priority(self):
        tool = {"part_number": "MY-3", "type": "EndMill", "geometry": {"diameter": 3.0, "flutes": 2},
                "feeds": {"softwood": BIT, "*": dict(BIT, feed_mm_min=500.0)}}
        rec = fs.recommend("softwood", "vfd_65mm", tool)
        self.assertEqual(rec["feed_mm_min"], 900.0)
        self.assertEqual(rec["source"], fs.USER_SOURCE)
        self.assertFalse(rec["derived"])
        self.assertEqual(fs.recommend("acrylic", "vfd_65mm", tool)["feed_mm_min"], 500.0)
        del tool["feeds"]["*"]
        self.assertNotEqual(fs.recommend("acrylic", "vfd_65mm", tool)["source"], fs.USER_SOURCE)
        self.assertIsNone(fs.tool_feeds(tool, "acrylic"))
        self.assertIsNone(fs.tool_feeds("201", "softwood"))
        self.assertIsNone(fs.tool_feeds({"feeds": {"softwood": {"rpm": 1}}}, "softwood"))


if __name__ == "__main__":
    unittest.main()
