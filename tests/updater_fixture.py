"""Temporary git remote + clones for the updater tests (shared by test_updater.py and the GUI check)."""
import os
import shutil
import subprocess
import tempfile

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@example.com", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")


def git(cwd, *args):
    p = subprocess.run(["git"] + list(args), cwd=cwd, env=ENV, capture_output=True, text=True)
    assert p.returncode == 0, "git %s failed: %s" % (" ".join(args), p.stderr)
    return p.stdout.strip()


PACKAGE_XML = "<package><name>FreeShapeoko</name><version>%s</version></package>\n"


class Repos:
    """root/remote.git (bare), root/dev (pusher), root/install (the 'add-on checkout' being updated)."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="fs_upd_")
        self.remote = os.path.join(self.root, "remote.git")
        self.dev = os.path.join(self.root, "dev")
        self.install = os.path.join(self.root, "install")
        git(self.root, "init", "--bare", "-b", "main", self.remote)
        git(self.root, "clone", self.remote, self.dev)
        git(self.dev, "checkout", "-b", "main")
        self.write(self.dev, "Init.py", "# init\n")
        self.write(self.dev, "package.xml", PACKAGE_XML % "0.1.0")
        self.write(self.dev, "a.py", "A = 1\n")
        self.commit("initial import")
        git(self.dev, "push", "-u", "origin", "main")
        git(self.root, "clone", self.remote, self.install)

    @staticmethod
    def write(base, name, text):
        os.makedirs(os.path.dirname(os.path.join(base, name)) or base, exist_ok=True)
        with open(os.path.join(base, name), "w") as f:
            f.write(text)

    def commit(self, subject, cwd=None):
        cwd = cwd or self.dev
        git(cwd, "add", "-A")
        git(cwd, "commit", "-m", subject)
        return git(cwd, "rev-parse", "--short", "HEAD")

    def push_new(self, n=2, prefix="remote change"):
        for i in range(n):
            self.write(self.dev, "a.py", "A = %d\n" % (i + 10 + len(prefix)))
            self.commit("%s %d" % (prefix, i + 1))
        git(self.dev, "push", "origin", "main")
        return git(self.dev, "rev-parse", "--short", "HEAD")

    def zip_of_remote(self, branch="main"):
        out = os.path.join(self.root, "src.zip")
        git(self.dev, "archive", "--format=zip", "--prefix=freeshapeoko-%s/" % branch, "-o", out, "HEAD")
        return out

    def cleanup(self):
        shutil.rmtree(self.root, ignore_errors=True)
