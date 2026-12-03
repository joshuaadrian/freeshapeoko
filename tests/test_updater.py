"""Updater logic against a temporary bare git remote (no network, never touches the real checkout).

  /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd tests/test_updater.py   (or any python3)
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.update({k: v for k, v in __import__("updater_fixture").ENV.items() if k.startswith("GIT_")})

import updater                       # noqa: E402
import updater_fixture as fx         # noqa: E402


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        self.r = fx.Repos()
        self.addCleanup(self.r.cleanup)
        updater.set_state(0)
        self._ir = updater.install_requirements
        self.addCleanup(setattr, updater, "install_requirements", self._ir)

    def read(self, rel):
        with open(os.path.join(self.r.install, rel)) as f:
            return f.read()

    # -- up to date / behind ----------------------------------------------------------------------------
    def test_up_to_date(self):
        info = updater.check(self.r.install)
        self.assertTrue(info["is_git"])
        self.assertEqual((info["branch"], info["behind"], info["ahead"], info["incoming"], info["dirty"]),
                         ("main", 0, 0, [], []))
        self.assertFalse(info["switch"])
        res = updater.quiet_check(self.r.install)
        self.assertEqual(res["behind"], 0)
        self.assertEqual(updater.badge_texts(0)[0], "Check for Updates\u2026")

    def test_behind_lists_incoming_commits(self):
        new = self.r.push_new(3)
        info = updater.check(self.r.install)
        self.assertEqual(info["behind"], 3)
        self.assertEqual([s for _h, s in info["incoming"]], ["remote change 3", "remote change 2", "remote change 1"])
        self.assertEqual(info["target_commit"], new)
        # background check feeds the badge state
        updater.quiet_check(self.r.install)
        self.assertEqual(updater.state["behind"], 3)
        self.assertEqual(updater.badge_texts(3)[0], "Update available (3 new)")
        self.assertIn("3 new commits on main", updater.badge_texts(3)[1])
        self.assertIn("1 new commit on main", updater.badge_texts(1)[1])

    def test_update_fast_forwards_and_clears_state(self):
        new = self.r.push_new(2)
        updater.quiet_check(self.r.install)
        res = updater.update(self.r.install)
        self.assertTrue(res["ok"])
        self.assertEqual(res["new"], new)
        self.assertEqual(fx.git(self.r.install, "rev-parse", "--short", "HEAD"), new)
        self.assertEqual(updater.check(self.r.install)["behind"], 0)
        again = updater.update(self.r.install)
        self.assertTrue(again.get("up_to_date"))

    def test_update_does_nothing_but_report_when_current(self):
        res = updater.update(self.r.install)
        self.assertTrue(res["ok"] and res["up_to_date"])

    # -- local changes -------------------------------------------------------------------------------------
    def test_dirty_tree_blocks_unless_stashed(self):
        new = self.r.push_new(1)
        self.r.write(self.r.install, "Init.py", "# local edit\n")
        info = updater.check(self.r.install)
        self.assertEqual(len(info["dirty"]), 1)
        self.assertEqual(info["dirty"], ["M Init.py"])
        with self.assertRaises(updater.UpdateError) as cm:
            updater.update(self.r.install)
        self.assertIn("Init.py", str(cm.exception))
        self.assertEqual(self.read("Init.py"), "# local edit\n")          # untouched
        self.assertEqual(updater.check(self.r.install)["behind"], 1)      # nothing pulled
        res = updater.update(self.r.install, stash=True)
        self.assertTrue(res["ok"] and res["stashed"])
        self.assertEqual(res["new"], new)
        self.assertEqual(updater.dirty_files(self.r.install), [])
        self.assertIn("FreeShapeoko update", fx.git(self.r.install, "stash", "list"))
        fx.git(self.r.install, "stash", "pop")
        self.assertEqual(self.read("Init.py"), "# local edit\n")

    def test_untracked_files_do_not_count_as_dirty(self):
        self.r.write(self.r.install, "notes.txt", "x")
        self.assertEqual(updater.check(self.r.install)["dirty"], [])

    def test_diverged_copy_is_not_fast_forwarded(self):
        self.r.push_new(1)
        self.r.write(self.r.install, "local.py", "L = 1\n")
        self.r.commit("local only", cwd=self.r.install)
        info = updater.check(self.r.install)
        self.assertEqual((info["behind"], info["ahead"]), (1, 1))
        before = fx.git(self.r.install, "rev-parse", "HEAD")
        with self.assertRaises(updater.UpdateError) as cm:
            updater.update(self.r.install)
        self.assertIn("fast-forward", str(cm.exception))
        self.assertEqual(fx.git(self.r.install, "rev-parse", "HEAD"), before)

    # -- only origin/main ------------------------------------------------------------------------------------
    def test_always_targets_origin_main(self):
        fx.git(self.r.dev, "checkout", "-b", "feature")
        self.r.write(self.r.dev, "feature.py", "F = 1\n")
        self.r.commit("feature work")
        fx.git(self.r.dev, "push", "-u", "origin", "feature")
        fx.git(self.r.dev, "checkout", "main")
        info = updater.check(self.r.install)
        self.assertEqual((info["target"], info["target_branch"], info["behind"], info["switch"]),
                         ("origin/main", "main", 0, False))
        self.assertEqual(info["branches"], ["main"])

    def test_feature_branch_is_not_downgraded_or_badged(self):
        """Unmerged development branch: even if main has moved, do not badge or update."""
        fx.git(self.r.install, "checkout", "-b", "cursor/phase2-roadmap-items-f21a")
        self.r.write(self.r.install, "feat.py", "F = 1\n")
        feat = self.r.commit("feature work", cwd=self.r.install)
        later = self.r.push_new(2, prefix="later main")
        info = updater.check(self.r.install)
        self.assertEqual(info["target"], "origin/main")
        self.assertTrue(info["on_dev_branch"] and info["switch"])
        self.assertGreater(info["behind"], 0)
        self.assertGreater(info["ahead"], 0)
        self.assertFalse(info["can_update"])
        updater.quiet_check(self.r.install)
        self.assertEqual(updater.state["behind"], 0)
        self.assertEqual(updater.badge_count(info), 0)
        before = fx.git(self.r.install, "rev-parse", "HEAD")
        with self.assertRaises(updater.UpdateError) as cm:
            updater.update(self.r.install)
        self.assertIn("development branch", str(cm.exception))
        self.assertIn("cursor/phase2-roadmap-items-f21a", str(cm.exception))
        self.assertEqual(fx.git(self.r.install, "rev-parse", "HEAD"), before)
        self.assertEqual(fx.git(self.r.install, "rev-parse", "--short", "HEAD"), feat)
        self.assertNotEqual(feat, later)

    def test_merged_branch_can_switch_to_main_and_pull(self):
        """A branch whose commits are already on main can switch to main and fast-forward."""
        fx.git(self.r.install, "checkout", "-b", "already-merged")
        new = self.r.push_new(2)
        info = updater.check(self.r.install)
        self.assertTrue(info["switch"] and not info["on_dev_branch"] and info["can_update"])
        self.assertEqual(info["behind"], 2)
        updater.quiet_check(self.r.install)
        self.assertEqual(updater.state["behind"], 2)
        res = updater.update(self.r.install)
        self.assertTrue(res["ok"] and res["switched"])
        self.assertEqual(updater.current_branch(self.r.install), "main")
        self.assertEqual(fx.git(self.r.install, "rev-parse", "--short", "HEAD"), new)
        self.assertEqual(updater.check(self.r.install)["behind"], 0)

    def test_branch_matching_main_can_switch_without_pull(self):
        fx.git(self.r.install, "checkout", "-b", "mine")
        info = updater.check(self.r.install)
        self.assertEqual(info["target"], "origin/main")
        self.assertTrue(info["switch"] and info["can_update"] and not info["on_dev_branch"])
        self.assertEqual((info["behind"], info["ahead"]), (0, 0))
        updater.quiet_check(self.r.install)
        self.assertEqual(updater.state["behind"], 0)          # nothing new, so no badge
        res = updater.update(self.r.install)
        self.assertTrue(res["ok"] and res["switched"])
        self.assertEqual(updater.current_branch(self.r.install), "main")

    # -- requirements ---------------------------------------------------------------------------------------
    def test_requirements_installed_only_when_the_file_changed(self):
        calls = []
        updater.install_requirements = lambda path=None, runner=None: calls.append(path) or "installed new requirements"
        self.r.push_new(1)
        self.assertFalse(updater.check(self.r.install)["requirements_changed"])
        res = updater.update(self.r.install)
        self.assertEqual(calls, [])
        self.assertIsNone(res["requirements"])
        self.r.write(self.r.dev, "requirements.txt", "pyserial>=3.5\n")
        self.r.commit("add requirements")
        fx.git(self.r.dev, "push", "origin", "main")
        self.assertTrue(updater.check(self.r.install)["requirements_changed"])
        res = updater.update(self.r.install)
        self.assertEqual(len(calls), 1)
        self.assertEqual(res["requirements"], "installed new requirements")

    def test_install_requirements_runs_pip_user(self):
        self.r.write(self.r.install, "requirements.txt", "pyserial\n")
        seen = []

        class P:
            returncode, stdout, stderr = 0, "", ""
        out = self._ir(self.r.install, runner=lambda cmd, **k: seen.append(cmd) or P())
        self.assertEqual(out, "installed new requirements")
        self.assertEqual(seen[0][1:], ["-m", "pip", "install", "--user", "-r",
                                       os.path.join(self.r.install, "requirements.txt")])
        self.assertIsNone(self._ir(self.r.root))              # no requirements file: nothing to do

    # -- failures ---------------------------------------------------------------------------------------------
    def test_offline_gives_a_clear_error(self):
        fx.git(self.r.install, "remote", "set-url", "origin", "http://127.0.0.1:9/nope.git")
        with self.assertRaises(updater.UpdateError) as cm:
            updater.check(self.r.install)
        self.assertIn("internet", str(cm.exception))
        updater.set_state(2, [("abc", "x")])
        updater.quiet_check(self.r.install)                    # transient failure keeps the badge, never raises
        self.assertEqual(updater.state["behind"], 2)
        self.assertTrue(updater.state["error"])

    def test_missing_remote_branch_and_missing_git(self):
        real = updater.find_git
        updater.find_git = lambda: None
        self.addCleanup(setattr, updater, "find_git", real)
        with self.assertRaises(updater.UpdateError) as cm:
            updater.check(self.r.install)
        self.assertIn("git was not found", str(cm.exception))

    def test_git_found_with_minimal_path(self):
        old = os.environ.get("PATH")
        os.environ["PATH"] = "/nonexistent"
        try:
            g = updater.find_git()
        finally:
            os.environ["PATH"] = old
        self.assertTrue(g and os.path.isfile(g), g)

    def test_hung_git_times_out(self):
        script = os.path.join(self.r.root, "slowgit")
        with open(script, "w") as f:
            f.write("#!/bin/sh\nsleep 5\n")
        os.chmod(script, 0o755)
        with self.assertRaises(updater.UpdateError) as cm:
            updater.run_git(["fetch"], cwd=self.r.install, timeout=1, git=script)
        self.assertIn("timed out", str(cm.exception))

    # -- not a git checkout ----------------------------------------------------------------------------------
    def make_plain_copy(self):
        plain = os.path.join(self.r.root, "plain")
        os.makedirs(plain)
        for n in ("Init.py", "package.xml", "a.py"):
            with open(os.path.join(plain, n), "w") as f:
                f.write(self.read(n))
        with open(os.path.join(plain, "a.py"), "w") as f:
            f.write("A = 'old'\n")
        with open(os.path.join(plain, "mine.txt"), "w") as f:
            f.write("keep me\n")
        return plain

    def test_no_git_checkout(self):
        plain = self.make_plain_copy()
        info = updater.check(plain)
        self.assertFalse(info["is_git"])
        updater.set_state(5)
        self.assertEqual(updater.quiet_check(plain)["behind"], 0)       # background check stays silent
        self.assertIn("0.1.0", updater.version_string(plain))

    def test_zip_update_backs_up_and_replaces(self):
        plain = self.make_plain_copy()
        self.r.push_new(1)
        url = "file://" + self.r.zip_of_remote()
        backup = os.path.join(self.r.root, "bk", "FreeShapeoko-test")
        res = updater.download_zip_update("main", plain, url=url, backup_dir=backup)
        self.assertTrue(res["ok"])
        with open(os.path.join(plain, "a.py")) as f:
            self.assertNotIn("old", f.read())
        with open(os.path.join(backup, "a.py")) as f:
            self.assertEqual(f.read(), "A = 'old'\n")
        self.assertTrue(os.path.isfile(os.path.join(plain, "mine.txt")))     # unrelated files kept
        self.assertFalse(os.path.abspath(backup).startswith(os.path.abspath(plain)))
        self.assertEqual(updater.installed_commit(plain), fx.git(self.r.dev, "rev-parse", "--short", "HEAD"))

    def test_bad_zip_changes_nothing(self):
        plain = self.make_plain_copy()
        bad = os.path.join(self.r.root, "bad.zip")
        with open(bad, "w") as f:
            f.write("not a zip")
        with self.assertRaises(updater.UpdateError):
            updater.download_zip_update("main", plain, url="file://" + bad, backup_dir=os.path.join(self.r.root, "bk2"))
        with open(os.path.join(plain, "a.py")) as f:
            self.assertEqual(f.read(), "A = 'old'\n")
        with self.assertRaises(updater.UpdateError):                 # other add-on / wrong layout
            import zipfile
            other = os.path.join(self.r.root, "other.zip")
            with zipfile.ZipFile(other, "w") as z:
                z.writestr("x/readme.txt", "hi")
            updater.download_zip_update("main", plain, url="file://" + other, backup_dir=os.path.join(self.r.root, "bk3"))

    def test_download_error_messages(self):
        plain = self.make_plain_copy()
        with self.assertRaises(updater.UpdateError) as cm:
            updater.download_zip_update("main", plain, url="http://127.0.0.1:9/x.zip", backup_dir=os.path.join(self.r.root, "bk4"), timeout=3)
        self.assertIn("internet", str(cm.exception))

    def test_version_compare_and_remote_version(self):
        self.assertEqual(updater.parse_version("v0.5.0"), (0, 5, 0))
        self.assertIsNone(updater.parse_version("abc"))
        self.assertTrue(updater.is_newer_version("0.10.0", "0.9.5"))      # numeric, not string, order
        self.assertFalse(updater.is_newer_version("0.5.0", "0.5.0"))
        self.assertFalse(updater.is_newer_version("0.4.9", "0.5.0"))
        self.assertFalse(updater.is_newer_version(None, "0.5.0"))
        info = updater.check(self.r.install)
        self.assertEqual(info["remote_version"], "0.1.0")
        self.assertFalse(info["version_newer"])
        fx.Repos.write(self.r.dev, "package.xml", fx.PACKAGE_XML % "0.2.0")
        self.r.commit("bump version")
        fx.git(self.r.dev, "push", "origin", "main")
        info = updater.check(self.r.install)
        self.assertEqual(info["remote_version"], "0.2.0")
        self.assertTrue(info["version_newer"])
        self.assertEqual(info["behind"], 1)      # the update itself is still decided by commits

    # -- version ---------------------------------------------------------------------------------------------
    def test_version_string_and_install_dir(self):
        v = updater.version_string(self.r.install)
        self.assertIn("0.1.0", v)
        self.assertIn("main @ " + fx.git(self.r.install, "rev-parse", "--short", "HEAD"), v)
        self.assertIn("FreeShapeoko " + v, updater.about_text(self.r.install))
        d = updater.install_dir()
        self.assertEqual(d, os.path.dirname(os.path.realpath(updater.__file__)))
        self.assertTrue(os.path.isfile(os.path.join(d, "Init.py")))

    def test_install_dir_resolves_symlink(self):
        link = os.path.join(self.r.root, "linked")
        os.symlink(ROOT, link)
        self.assertEqual(os.path.dirname(os.path.realpath(os.path.join(link, "updater.py"))), os.path.realpath(ROOT))


if __name__ == "__main__":
    unittest.main(verbosity=2)
