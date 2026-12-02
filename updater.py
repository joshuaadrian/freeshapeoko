"""FreeShapeoko self-update logic (no GUI imports, so it is testable headless).

- ``install_dir()`` resolves symlinks from this file to the real add-on directory.
- Git checkouts: ``check()`` runs ``git fetch`` and reports branch, commit, commits behind and the incoming
  commit subjects; ``update()`` stashes (if asked) and fast-forwards (``merge --ff-only``) and reports the result.
- Other installs (zip / Addon Manager copy without .git): ``download_zip_update()`` downloads the GitHub zip of
  a branch, backs the current files up outside the Mod folder and copies the new files over.
- ``state`` is what the toolbar badge shows: number of new commits found by the last (background) check.
All git / network calls have timeouts and raise ``UpdateError`` with a human readable message.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

GITHUB_REPO = "joshuaadrian/freeshapeoko"
DEFAULT_BRANCH = "main"
GIT_FALLBACKS = ("/usr/bin/git", "/opt/homebrew/bin/git", "/usr/local/bin/git")
FETCH_TIMEOUT = 45
QUICK_TIMEOUT = 15


class UpdateError(Exception):
    """A failure with a message that is fine to show the user."""


# --- locating things ---------------------------------------------------------------------------------

def install_dir():
    """Real directory of the add-on (symlinks resolved)."""
    return os.path.dirname(os.path.realpath(__file__))


def find_git():
    """Path of a git executable, or None. The GUI app has a minimal PATH, so look in common places too."""
    extra = os.pathsep.join(["/usr/bin", "/opt/homebrew/bin", "/usr/local/bin"])
    found = shutil.which("git", path=os.environ.get("PATH", "") + os.pathsep + extra)
    if found:
        return found
    for c in GIT_FALLBACKS:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def is_git_checkout(path=None):
    return os.path.exists(os.path.join(path or install_dir(), ".git"))


def _env():
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"          # never wait for a password on a hidden terminal
    env["LC_ALL"] = "C"
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o ConnectTimeout=15")
    return env


def _classify(err):
    low = (err or "").lower()
    if any(s in low for s in ("could not resolve host", "unable to access", "network is unreachable",
                              "operation timed out", "connection timed out", "no route to host",
                              "connection refused", "temporary failure in name resolution",
                              "could not read from remote repository.\n\nplease make sure")):
        if "permission denied" not in low and "authentication" not in low:
            return "Could not reach GitHub - check your internet connection. (%s)" % _first_line(err)
    if any(s in low for s in ("permission denied", "authentication failed", "could not read username",
                              "terminal prompts disabled", "repository not found", "publickey")):
        return ("GitHub refused the connection (authentication). Make sure this computer can run "
                "'git fetch' in %s from a terminal. (%s)" % (install_dir(), _first_line(err)))
    return None


def _first_line(text):
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def run_git(args, cwd=None, timeout=QUICK_TIMEOUT, git=None):
    """Run git; returns (returncode, stdout, stderr). Raises UpdateError when git is missing or times out."""
    git = git or find_git()
    if not git:
        raise UpdateError("git was not found on this computer (looked on PATH, /usr/bin, /opt/homebrew/bin).")
    try:
        p = subprocess.run([git] + list(args), cwd=cwd or install_dir(), capture_output=True, text=True,
                           timeout=timeout, env=_env(), encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        raise UpdateError("git %s timed out after %d s - are you offline?" % (args[0], timeout))
    except OSError as e:
        raise UpdateError("Could not run git: %s" % e)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def _git_ok(args, cwd, timeout=QUICK_TIMEOUT, what=None):
    rc, out, err = run_git(args, cwd=cwd, timeout=timeout)
    if rc != 0:
        raise UpdateError(_classify(err) or "%s failed: %s" % (what or "git " + args[0], err or out))
    return out


# --- version ---------------------------------------------------------------------------------------

def package_version(path=None):
    try:
        with open(os.path.join(path or install_dir(), "package.xml"), encoding="utf-8") as f:
            m = re.search(r"<version>\s*([^<\s]+)\s*</version>", f.read())
        return m.group(1) if m else "?"
    except OSError:
        return "?"


def installed_commit(path=None):
    """Short commit of the installed files: from git, or from .installed_commit (zip installs)."""
    path = path or install_dir()
    if is_git_checkout(path) and find_git():
        try:
            rc, out, _ = run_git(["rev-parse", "--short", "HEAD"], cwd=path)
            if rc == 0 and out:
                return out
        except UpdateError:
            pass
    try:
        with open(os.path.join(path, ".installed_commit"), encoding="utf-8") as f:
            return f.read().strip()[:7] or None
    except OSError:
        return None


def current_branch(path=None):
    path = path or install_dir()
    if is_git_checkout(path) and find_git():
        try:
            rc, out, _ = run_git(["symbolic-ref", "--short", "-q", "HEAD"], cwd=path)
            if rc == 0 and out:
                return out
        except UpdateError:
            pass
    return None


def version_string(path=None):
    """'0.1.0 (cursor/some-branch @ abc1234)' - for the dialog and the About text."""
    path = path or install_dir()
    v = package_version(path)
    commit = installed_commit(path)
    branch = current_branch(path)
    extra = ""
    if branch and commit:
        extra = " (%s @ %s)" % (branch, commit)
    elif commit:
        extra = " (%s)" % commit
    return "%s%s" % (v, extra)


def about_text(path=None):
    return ("FreeShapeoko %s\nShapeoko CNC workflow for FreeCAD\nhttps://github.com/%s"
            % (version_string(path), GITHUB_REPO))


# --- git status / check ---------------------------------------------------------------------------

def _remote_of(upstream):
    if upstream and "/" in upstream:
        return upstream.split("/", 1)[0]
    return "origin"


def _resolve_target(cwd, branch, choice):
    """(target_ref, remote, upstream_name) - remote-tracking ref the update moves to."""
    if choice:
        return "origin/%s" % choice, "origin"
    if branch:
        rc, up, _ = run_git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "%s@{u}" % branch], cwd=cwd)
        if rc == 0 and up:
            return up, _remote_of(up)
        rc, _, _ = run_git(["rev-parse", "--verify", "-q", "origin/%s" % branch], cwd=cwd)
        if rc == 0:
            return "origin/%s" % branch, "origin"
    return "origin/%s" % DEFAULT_BRANCH, "origin"


def dirty_files(path=None):
    """Tracked files with local changes (untracked files do not block a fast-forward)."""
    path = path or install_dir()
    rc, out, err = run_git(["status", "--porcelain", "--untracked-files=no"], cwd=path)
    if rc != 0:
        raise UpdateError("git status failed: %s" % err)
    # "M name" (run_git strips the first line's leading blank, so normalise every line the same way)
    return [re.sub(r"^\s*(\S+)\s+", r"\1 ", line) for line in out.splitlines() if line.strip()]


def check(path=None, choice=None, fetch=True):
    """Fetch and compare. Returns a dict:

    is_git, git, branch, commit, subject, target, switch (update would change branch), behind, ahead,
    incoming [(short, subject)], dirty [lines], branches (choices), version, requirements_changed (bool).
    Raises UpdateError when git is missing or fetch fails (offline / authentication).
    """
    path = path or install_dir()
    info = {"is_git": is_git_checkout(path), "path": path, "version": version_string(path)}
    if not info["is_git"]:
        info["git"] = find_git()
        return info
    git = find_git()
    info["git"] = git
    if not git:
        raise UpdateError("git was not found on this computer (looked on PATH, /usr/bin, /opt/homebrew/bin).")
    branch = current_branch(path)
    info["branch"] = branch
    target, remote = _resolve_target(path, branch, choice)
    if fetch:
        _git_ok(["fetch", "--prune", remote], path, timeout=FETCH_TIMEOUT, what="git fetch")
    rc, _, _ = run_git(["rev-parse", "--verify", "-q", target], cwd=path)
    if rc != 0:
        raise UpdateError("The remote branch %s does not exist on GitHub." % target)
    info["target"] = target
    info["target_branch"] = target.split("/", 1)[1] if "/" in target else target
    info["switch"] = bool(branch) is False or info["target_branch"] != branch
    info["commit"] = _git_ok(["rev-parse", "--short", "HEAD"], path)
    info["subject"] = _git_ok(["log", "-1", "--format=%s", "HEAD"], path)
    info["target_commit"] = _git_ok(["rev-parse", "--short", target], path)
    info["behind"] = int(_git_ok(["rev-list", "--count", "HEAD..%s" % target], path))
    info["ahead"] = int(_git_ok(["rev-list", "--count", "%s..HEAD" % target], path))
    log = _git_ok(["log", "--format=%h\t%s", "-n", "40", "HEAD..%s" % target], path) if info["behind"] else ""
    info["incoming"] = [tuple(l.split("\t", 1)) if "\t" in l else (l, "") for l in log.splitlines() if l]
    info["dirty"] = dirty_files(path)
    rc, out, _ = run_git(["branch", "-r", "--format=%(refname:short)"], cwd=path)
    remote_branches = [b.split("/", 1)[1] for b in out.splitlines() if b.startswith("origin/") and "HEAD" not in b]
    choices = []
    for b in [info["target_branch"], branch, DEFAULT_BRANCH] + sorted(remote_branches)[:12]:
        if b and b in remote_branches and b not in choices:
            choices.append(b)
    info["branches"] = choices
    info["requirements_changed"] = _requirements_changed(path, "HEAD", target) if info["behind"] else False
    return info


def _requirements_changed(path, old, new):
    rc, out, _ = run_git(["diff", "--name-only", "%s..%s" % (old, new), "--", "requirements.txt",
                          "requirements-*.txt"], cwd=path)
    return rc == 0 and bool(out.strip())


# --- background state / badge ---------------------------------------------------------------------

state = {"behind": 0, "incoming": [], "checked_at": None, "error": None, "target": None}


def set_state(behind=0, incoming=(), error=None, target=None):
    state.update(behind=int(behind), incoming=list(incoming), checked_at=time.time(), error=error, target=target)


def quiet_check(path=None):
    """Background check used for the toolbar badge: never raises. Updates ``state`` and returns it."""
    path = path or install_dir()
    if not is_git_checkout(path):
        set_state(0)
        return state
    try:
        info = check(path)
        set_state(info["behind"], info["incoming"], target=info.get("target"))
    except UpdateError as e:
        # keep an existing badge on a transient failure; just remember the error
        state["error"] = str(e)
        state["checked_at"] = time.time()
    except Exception as e:          # pragma: no cover - the background check must never be noisy
        state["error"] = str(e)
    return state


def badge_texts(behind):
    """(menu/text, tooltip) for the toolbar button."""
    if behind > 0:
        return ("Update available (%d new)" % behind,
                "Update available (%d new commit%s) - click to review and update FreeShapeoko"
                % (behind, "" if behind == 1 else "s"))
    return ("Check for Updates\u2026", "Check GitHub for a newer FreeShapeoko and update from here")


# --- updating ---------------------------------------------------------------------------------------

def stash_changes(path=None):
    path = path or install_dir()
    msg = "FreeShapeoko update %s" % time.strftime("%Y-%m-%d %H:%M:%S")
    _git_ok(["stash", "push", "-m", msg], path, what="git stash")
    return msg


def update(path=None, choice=None, stash=False):
    """Fast-forward to the checked target. Returns a dict with ok, old, new, log, stashed, switched,
    requirements (None / 'installed' / message)."""
    path = path or install_dir()
    info = check(path, choice=choice, fetch=True)
    if not info["is_git"]:
        raise UpdateError("This copy of FreeShapeoko is not a git checkout.")
    res = {"ok": False, "old": info["commit"], "branch": info["branch"], "stashed": None, "switched": False,
           "requirements": None, "incoming": info["incoming"]}
    if info["behind"] == 0 and not info["switch"]:
        res.update(ok=True, new=info["commit"], up_to_date=True)
        return res
    if info["dirty"]:
        if not stash:
            raise UpdateError("You have local changes in:\n%s\n\nStash them (or commit them) first."
                              % "\n".join(info["dirty"][:10]))
        res["stashed"] = stash_changes(path)
    target = info["target"]
    old_head = _git_ok(["rev-parse", "HEAD"], path)
    if info["switch"]:
        tb = info["target_branch"]
        rc, _, _ = run_git(["rev-parse", "--verify", "-q", "refs/heads/%s" % tb], cwd=path)
        if rc == 0:
            _git_ok(["checkout", tb], path, what="git checkout")
        else:
            _git_ok(["checkout", "-b", tb, "--track", target], path, what="git checkout")
        res["switched"] = True
        res["branch"] = tb
    rc, out, err = run_git(["merge", "--ff-only", target], cwd=path, timeout=FETCH_TIMEOUT)
    if rc != 0:
        raise UpdateError("The update could not be applied as a fast-forward (your copy has commits that "
                          "are not on GitHub, or the history changed):\n%s\n\nNothing was changed except %s."
                          % (err or out, "the branch switch" if res["switched"] else "nothing"))
    res["new"] = _git_ok(["rev-parse", "--short", "HEAD"], path)
    res["ok"] = True
    if _requirements_changed(path, old_head, "HEAD"):
        res["requirements"] = install_requirements(path)
    return res


def _pythons():
    out = []
    for d in (os.path.join(sys.prefix, "bin"), os.path.dirname(sys.executable or "")):
        for n in ("python3", "python"):
            p = os.path.join(d, n)
            if os.path.isfile(p) and os.access(p, os.X_OK) and p not in out:
                out.append(p)
    return out


def install_requirements(path=None, runner=None):
    """`pip install --user -r requirements.txt` (only called when that file changed in an update)."""
    path = path or install_dir()
    req = os.path.join(path, "requirements.txt")
    if not os.path.isfile(req):
        return None
    pys = _pythons()
    if not pys:
        return "requirements.txt changed - run: pip install --user -r %s" % req
    cmd = [pys[0], "-m", "pip", "install", "--user", "-r", req]
    try:
        p = (runner or subprocess.run)(cmd, capture_output=True, text=True, timeout=300)
    except Exception as e:
        return "requirements.txt changed but pip failed to start (%s). Run: pip install --user -r %s" % (e, req)
    if p.returncode != 0:
        return "pip could not install the new requirements: %s" % _first_line(p.stderr or p.stdout)
    return "installed new requirements"


# --- non-git installs (zip) ------------------------------------------------------------------------

def zip_url(branch):
    return "https://github.com/%s/archive/refs/heads/%s.zip" % (GITHUB_REPO, branch)


def backup_root():
    try:
        import FreeCAD as App
        base = App.getUserAppDataDir()
    except Exception:
        base = os.path.expanduser("~")
    return os.path.join(base, "FreeShapeoko-backups")      # outside Mod/, FreeCAD must not load backups


def download_zip_update(branch=DEFAULT_BRANCH, path=None, url=None, backup_dir=None, timeout=60):
    """Download the GitHub zip of `branch`, back up the current files, copy the new files over.
    Returns {ok, backup, files}. On a failure while copying, the backup is restored."""
    import urllib.error
    import urllib.request
    import zipfile
    path = path or install_dir()
    url = url or zip_url(branch)
    req = urllib.request.Request(url, headers={"User-Agent": "FreeShapeoko-updater"})
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", "token " + token)
    tmp = tempfile.mkdtemp(prefix="fs_update_")
    try:
        zpath = os.path.join(tmp, "update.zip")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r, open(zpath, "wb") as f:
                shutil.copyfileobj(r, f)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                raise UpdateError("GitHub would not give the download (HTTP %d). If the repository is private, "
                                  "use the Addon Manager or a git checkout instead." % e.code)
            raise UpdateError("Download failed (HTTP %d)." % e.code)
        except (urllib.error.URLError, OSError) as e:
            raise UpdateError("Could not download the update - check your internet connection. (%s)" % e)
        try:
            with zipfile.ZipFile(zpath) as z:
                bad = z.testzip()
                if bad:
                    raise UpdateError("The downloaded zip is damaged (%s)." % bad)
                z.extractall(os.path.join(tmp, "x"))
                zip_commit = (z.comment or b"").decode("ascii", "ignore").strip()
        except zipfile.BadZipFile:
            raise UpdateError("The downloaded file is not a valid zip.")
        roots = [d for d in os.listdir(os.path.join(tmp, "x")) if os.path.isdir(os.path.join(tmp, "x", d))]
        if len(roots) != 1:
            raise UpdateError("Unexpected zip layout.")
        src = os.path.join(tmp, "x", roots[0])
        if not (os.path.isfile(os.path.join(src, "Init.py")) and os.path.isfile(os.path.join(src, "package.xml"))):
            raise UpdateError("The download does not look like FreeShapeoko (no Init.py / package.xml).")
        backup = backup_dir or os.path.join(backup_root(), "FreeShapeoko-%s" % time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(os.path.dirname(backup), exist_ok=True)
        shutil.copytree(path, backup, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
        copied = []
        try:
            for root, dirs, files in os.walk(src):
                dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
                rel = os.path.relpath(root, src)
                dest_dir = path if rel == "." else os.path.join(path, rel)
                os.makedirs(dest_dir, exist_ok=True)
                for fn in files:
                    shutil.copy2(os.path.join(root, fn), os.path.join(dest_dir, fn))
                    copied.append(os.path.join(rel, fn) if rel != "." else fn)
        except Exception as e:
            for root, dirs, files in os.walk(backup):          # put the old files back
                rel = os.path.relpath(root, backup)
                dest_dir = path if rel == "." else os.path.join(path, rel)
                os.makedirs(dest_dir, exist_ok=True)
                for fn in files:
                    shutil.copy2(os.path.join(root, fn), os.path.join(dest_dir, fn))
            raise UpdateError("Could not replace the files (%s). The previous version was restored." % e)
        if re.fullmatch(r"[0-9a-f]{40}", zip_commit or ""):        # GitHub puts the commit id in the zip comment
            with open(os.path.join(path, ".installed_commit"), "w", encoding="utf-8") as f:
                f.write(zip_commit + "\n")
        return {"ok": True, "backup": backup, "files": len(copied), "branch": branch}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def requirements_hint(path=None):
    path = path or install_dir()
    return os.path.join(path, "requirements.txt") if os.path.isfile(os.path.join(path, "requirements.txt")) else None
