"""Export to Carbide Motion: one .nc file with every toolpath of the job in run order, the way Carbide
Create writes it - a header with the job, stock (stockMin / stockMax / STOCK/BLOCK) and work zero, a
(Toolpath: ...) and bit comment for each toolpath, and M6 T# tool changes with a (TOOL/MILL,...) line
so Carbide Motion prompts for each bit (and runs the BitSetter if fitted). All comments are in
parentheses.

The file goes wherever the user saves it (Dropbox, a USB stick ...); the last folder is remembered.
Opening it in Carbide Motion afterwards (macOS: open -a "Carbide Motion" file.nc) is optional and skipped
when the app isn't there. The opener and the app check are injectable, so tests never start anything.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import datetime
import os
import re
import subprocess
import sys

APP_NAME = "Carbide Motion"
PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/FreeShapeoko/CarbideMotion"
APP_PATHS = ("/Applications/Carbide Motion.app", "~/Applications/Carbide Motion.app")


# -- folder memory ----------------------------------------------------------------------------------

def _params():
    import FreeCAD as App
    return App.ParamGet(PARAM_PATH)


def last_folder():
    try:
        f = _params().GetString("LastFolder", "")
    except Exception:
        f = ""
    return f if f and os.path.isdir(f) else ""


def remember_folder(folder):
    try:
        _params().SetString("LastFolder", os.path.abspath(folder))
    except Exception:
        pass


def default_folder():
    """The last folder exported to, else ~/Documents (or ~)."""
    f = last_folder()
    if f:
        return f
    docs = os.path.expanduser("~/Documents")
    return docs if os.path.isdir(docs) else os.path.expanduser("~")


def file_name(job, ext=".nc"):
    doc = job.Document
    base = os.path.splitext(os.path.basename(getattr(doc, "FileName", "") or ""))[0] or doc.Label
    name = base if job.Label in base else "{}_{}".format(base, job.Label)
    name = re.sub(r"[^\w.-]+", "_", name).strip("_") or "job"
    return name + (ext if ext.startswith(".") else "." + ext)


def default_path(job, ext=".nc"):
    return os.path.join(default_folder(), file_name(job, ext))


# -- the G-code ---------------------------------------------------------------------------------------

def _paren(text):
    """A comment Carbide Motion / GRBL accept: parentheses, no nested brackets, no ';'."""
    return "(" + text.replace("(", "[").replace(")", "]").replace(";", ",").strip() + ")"


def comments_to_parens(line):
    """'G90 ; Absolute' -> 'G90 (Absolute)', '; note' -> '(note)'. Lines without ';' are unchanged."""
    i = line.find(";")
    if i == -1:
        return line
    code, text = line[:i].rstrip(), line[i + 1:].strip()
    if not text:
        return code
    return (code + " " if code else "") + _paren(text)


def header_lines(info, job_label, doc_label):
    """Carbide-Create-style header from setup_sheet.collect() data."""
    import simulation
    x0, y0, z0, x1, y1, z1 = info["stock_box"]
    st = info["stock"]
    lines = [
        _paren("FreeShapeoko export for Carbide Motion"),
        _paren("Job: {}".format(job_label)),
        _paren("Design file: {}".format(doc_label)),
        _paren("Exported: {}".format(datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))),
        "(stockMin:{:.2f}mm, {:.2f}mm, {:.2f}mm)".format(x0, y0, z0),
        "(stockMax:{:.2f}mm, {:.2f}mm, {:.2f}mm)".format(x1, y1, z1),
        "(STOCK/BLOCK,{:.2f}, {:.2f}, {:.2f},{:.2f}, {:.2f}, {:.2f})".format(
            st["x"], st["y"], st["z"], 0.0 - x0 + 0.0, 0.0 - y0 + 0.0, 0.0 - z0 + 0.0).replace("-0.00,", "0.00,"),
        _paren("Stock: {:.2f} x {:.2f} x {:.2f} mm".format(st["x"], st["y"], st["z"])),
        _paren("Zero: {}".format(info["zero"])),
    ]
    if info.get("material"):
        lines.append(_paren("Material: {}".format(info["material"])))
    lines.append(_paren("Toolpaths: {}, bit changes: {}, estimated time {}".format(
        len(info["ops"]), len(info["changes"]), simulation.format_duration(info["total_s"]))))
    for i, o in enumerate(info["ops"], 1):
        lines.append(_paren("  {}. {} - T{} {}".format(i, o["label"], o["tool_number"], o["tool"])))
    return lines


_OP = re.compile(r"^\s*;\s*Operation:\s*(.+?)\s*$")
_M6 = re.compile(r"^\s*M0?6\s*T(\d+)", re.I)


def decorate(text, info, job_label, doc_label):
    """Carbide Motion form of the posted G-code: header, (Toolpath:) and bit comments, (TOOL/MILL) before
    each M6 T#, every comment in parentheses."""
    ops = {o["label"]: o for o in info["ops"]}
    tools = {}
    for o in info["ops"]:
        tools.setdefault(o["tool_number"], o)
    out = header_lines(info, job_label, doc_label) + [""]
    for line in text.splitlines():
        m = _OP.match(line)
        if m:
            label = m.group(1)
            o = ops.get(label)
            if o is None:
                continue                                   # fixture / tool controller entries: not toolpaths
            out.append(_paren("Toolpath: {}".format(label)))
            out.append(_paren("Bit: T{} {} ({:.3f} mm)".format(o["tool_number"], o["tool"], o["diameter"])))
            continue
        m = _M6.match(line)
        if m:
            t = int(m.group(1))
            o = tools.get(t)
            dia = o["diameter"] if o else 0.0
            out.append("(TOOL/MILL,{:.2f}, 0.00, 0.00, 0.00)".format(dia))
            if o:
                out.append(_paren("Change to T{} {}".format(t, o["tool"])))
            out.append("M6 T{}".format(t))
            continue
        out.append(comments_to_parens(line))
    return "\n".join(out).rstrip("\n") + "\n"


def post_text(job):
    """Post the whole job with the Carbide Motion sender settings (M6 tool changes, comments on), keeping
    the user's other Post Settings; the job's own post arguments are put back afterwards."""
    import post_settings
    from Path.Post.Processor import PostProcessorFactory
    old_args = getattr(job, "PostProcessorArgs", "")
    try:
        s = post_settings.preset("carbide_motion", post_settings.load())
        post_settings.apply_to_job(job, s)
        if not getattr(job, "PostProcessor", ""):
            job.PostProcessor = "freeshapeoko_grbl"
        pp = PostProcessorFactory.get_post_processor(job, job.PostProcessor)
        if not pp:
            raise RuntimeError("could not load the FreeShapeoko post processor")
        return "".join(g for _sub, g in pp.export())
    finally:
        job.PostProcessorArgs = old_args


def export(job, path, post=post_text):
    """Write the Carbide Motion file to *path* and remember its folder. Returns (path, info)."""
    import setup_sheet
    info = setup_sheet.collect(job)
    if not info["ops"]:
        raise ValueError("the job has no toolpaths to export")
    text = decorate(post(job), info, job.Label, job.Document.Label)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    remember_folder(folder)
    return path, info


# -- Carbide Motion app (optional) -----------------------------------------------------------------

def app_installed(platform=None, exists=os.path.exists):
    platform = platform or sys.platform
    if platform != "darwin":
        return False
    return any(exists(os.path.expanduser(p)) for p in APP_PATHS)


def open_in_app(path, platform=None, runner=subprocess.run, exists=os.path.exists):
    """Open *path* in Carbide Motion. Returns (opened, message); never raises."""
    platform = platform or sys.platform
    if not app_installed(platform, exists):
        return False, "Carbide Motion isn't on this computer; the file is saved at {}".format(path)
    try:
        r = runner(["open", "-a", APP_NAME, path], capture_output=True, text=True, timeout=30)
    except Exception as e:
        return False, "Could not start Carbide Motion ({}); the file is saved at {}".format(e, path)
    if getattr(r, "returncode", 1) != 0:
        err = (getattr(r, "stderr", "") or "").strip()
        return False, "Carbide Motion did not open the file ({}); it is saved at {}".format(err or "error", path)
    return True, "Opened {} in Carbide Motion".format(os.path.basename(path))
