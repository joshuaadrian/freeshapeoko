"""FreeShapeoko self-update logic (no GUI imports, so it is testable headless).

- ``install_dir()`` resolves symlinks from this file to the real add-on directory.
- Git checkouts: updates come only from ``origin/main``. ``check()`` fetches main and reports branch, commit,
  commits on main not in HEAD, and the incoming subjects. On main, ``update()`` stashes (if asked) and
  fast-forwards. On another branch whose commits are already in main, it offers to switch to main and pull.
  If the branch has commits that are not on main yet, nothing is applied (no downgrade).
- Other installs (zip / Addon Manager copy without .git): ``download_zip_update()`` downloads the GitHub zip of
  main, backs the current files up outside the Mod folder and copies the new files over.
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
MAIN_REF = "origin/main"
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


def code_version():
    """The version constant compiled into this copy (freeshapeoko_version.py); package.xml must match it."""
    try:
        from freeshapeoko_version import __version__
        return __version__
    except Exception:
        return "?"


def parse_version(text):
    """'0.5.0' / 'v0.5.0' -> (0, 5, 0); None when it is not x.y.z."""
    m = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(int(g) for g in m.groups()) if m else None


def is_newer_version(remote, local):
    """True when version ``remote`` is higher than ``local`` (both x.y.z). False if either is unreadable."""
    r, l_ = parse_version(remote), parse_version(local)
    return bool(r and l_ and r > l_)


def remote_version(path=None, ref=None):
    """The <version> in package.xml on ``ref`` (default origin/main), read from git. None if unavailable."""
    path = path or install_dir()
    rc, out, _ = run_git(["show", "%s:package.xml" % (ref or MAIN_REF)], cwd=path)
    if rc != 0:
        return None
    m = re.search(r"<version>\s*([^<\s]+)\s*</version>", out)
    return m.group(1) if m else None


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

def dirty_files(path=None):
    """Tracked files with local changes (untracked files do not block a fast-forward)."""
    path = path or install_dir()
    rc, out, err = run_git(["status", "--porcelain", "--untracked-files=no"], cwd=path)
    if rc != 0:
        raise UpdateError("git status failed: %s" % err)
    # "M name" (run_git strips the first line's leading blank, so normalise every line the same way)
    return [re.sub(r"^\s*(\S+)\s+", r"\1 ", line) for line in out.splitlines() if line.strip()]


def check(path=None, fetch=True):
    """Fetch origin/main and compare. Returns a dict:

    is_git, git, branch, commit, subject, target (always origin/main), switch (not on main), behind, ahead,
    incoming [(short, subject)], dirty [lines], on_dev_branch (unique commits not on main),
    can_update (safe to move to main: main already contains HEAD), version, remote_version (the version in
    package.xml on origin/main), version_newer (main's version is higher than this copy's), requirements_changed.
    Updates are still decided by commits (a new commit on main is offered even when the version is unchanged);
    the version is shown so you can see what you are getting.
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
    if fetch:
        _git_ok(["fetch", "--prune", "origin", "refs/heads/%s:%s" % (DEFAULT_BRANCH, MAIN_REF)],
                path, timeout=FETCH_TIMEOUT, what="git fetch")
    rc, _, _ = run_git(["rev-parse", "--verify", "-q", MAIN_REF], cwd=path)
    if rc != 0:
        raise UpdateError("The remote branch origin/main does not exist on GitHub.")
    info["target"] = MAIN_REF
    info["target_branch"] = DEFAULT_BRANCH
    info["switch"] = branch != DEFAULT_BRANCH
    info["commit"] = _git_ok(["rev-parse", "--short", "HEAD"], path)
    info["subject"] = _git_ok(["log", "-1", "--format=%s", "HEAD"], path)
    info["target_commit"] = _git_ok(["rev-parse", "--short", MAIN_REF], path)
    info["behind"] = int(_git_ok(["rev-list", "--count", "HEAD..%s" % MAIN_REF], path))
    info["ahead"] = int(_git_ok(["rev-list", "--count", "%s..HEAD" % MAIN_REF], path))
    log = _git_ok(["log", "--format=%h\t%s", "-n", "40", "HEAD..%s" % MAIN_REF], path) if info["behind"] else ""
    info["incoming"] = [tuple(l.split("\t", 1)) if "\t" in l else (l, "") for l in log.splitlines() if l]
    info["dirty"] = dirty_files(path)
    info["remote_version"] = remote_version(path)
    info["version_newer"] = is_newer_version(info["remote_version"], package_version(path))
    info["on_dev_branch"] = info["ahead"] > 0 and info["switch"]
    info["can_update"] = info["ahead"] == 0 and (info["behind"] > 0 or info["switch"])
    info["branches"] = [DEFAULT_BRANCH]
    info["requirements_changed"] = (_requirements_changed(path, "HEAD", MAIN_REF)
                                    if info["can_update"] and info["behind"] else False)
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
        n = badge_count(info)
        set_state(n, info["incoming"] if n else [], target=info.get("target"))
    except UpdateError as e:
        # keep an existing badge on a transient failure; just remember the error
        state["error"] = str(e)
        state["checked_at"] = time.time()
    except Exception as e:          # pragma: no cover - the background check must never be noisy
        state["error"] = str(e)
    return state


def badge_count(info):
    """How many new main commits to show on the toolbar badge. 0 if updating would leave unique commits behind."""
    if not info or not info.get("is_git") or info.get("ahead", 0) > 0:
        return 0
    return int(info.get("behind") or 0)


def badge_texts(behind):
    """(menu/text, tooltip) for the toolbar button."""
    if behind > 0:
        return ("Update available (%d new)" % behind,
                "Update available (%d new commit%s on main) - click to review and update FreeShapeoko"
                % (behind, "" if behind == 1 else "s"))
    return ("Check for Updates\u2026", "Check GitHub for a newer FreeShapeoko on main and update from here")


# --- updating ---------------------------------------------------------------------------------------

def stash_changes(path=None):
    path = path or install_dir()
    msg = "FreeShapeoko update %s" % time.strftime("%Y-%m-%d %H:%M:%S")
    _git_ok(["stash", "push", "-m", msg], path, what="git stash")
    return msg


def update(path=None, stash=False):
    """Move this checkout to origin/main (fast-forward only). Never leaves unique commits behind.

    Returns a dict with ok, old, new, stashed, switched, requirements (None / 'installed' / message)."""
    path = path or install_dir()
    info = check(path, fetch=True)
    if not info["is_git"]:
        raise UpdateError("This copy of FreeShapeoko is not a git checkout.")
    res = {"ok": False, "old": info["commit"], "branch": info["branch"], "stashed": None, "switched": False,
           "requirements": None, "incoming": info["incoming"]}
    if info["on_dev_branch"]:
        raise UpdateError(
            "This copy is on the development branch '%s', which has commits that are not on main yet. "
            "Updates come only from main, and will be offered again once this work is merged into main."
            % (info["branch"] or "HEAD"))
    if not info["can_update"]:
        if info["ahead"] and info["behind"]:
            raise UpdateError("This copy of main has %d commit%s that are not on GitHub, so it can't be "
                              "fast-forwarded. Merge or rebase it by hand."
                              % (info["ahead"], "" if info["ahead"] == 1 else "s"))
        res.update(ok=True, new=info["commit"], up_to_date=True)
        return res
    if info["dirty"]:
        if not stash:
            raise UpdateError("You have local changes in:\n%s\n\nStash them (or commit them) first."
                              % "\n".join(info["dirty"][:10]))
        res["stashed"] = stash_changes(path)
    target = MAIN_REF
    old_head = _git_ok(["rev-parse", "HEAD"], path)
    if info["switch"]:
        rc, _, _ = run_git(["rev-parse", "--verify", "-q", "refs/heads/%s" % DEFAULT_BRANCH], cwd=path)
        if rc == 0:
            _git_ok(["checkout", DEFAULT_BRANCH], path, what="git checkout")
        else:
            _git_ok(["checkout", "-b", DEFAULT_BRANCH, "--track", target], path, what="git checkout")
        res["switched"] = True
        res["branch"] = DEFAULT_BRANCH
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


def download_zip_update(branch=None, path=None, url=None, backup_dir=None, timeout=60):
    """Download the GitHub zip of main (the branch argument is ignored), back up the current files,
    copy the new files over. Returns {ok, backup, files}. On a failure while copying, the backup is restored."""
    branch = DEFAULT_BRANCH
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
