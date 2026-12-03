"""
V-Carve Wizard (Carbide Create Pro style).

One dialog for every V-carve: closed shapes (sketches, text, imported SVG, faces, with holes and
islands) are V-carved, open lines are engraved along the line. Start depth, an optional max depth
with flat-area clearing by an end mill (this replaces the separate Flat-bottom V-Carve dialog,
whose command now opens this wizard preset for it), depth per pass, quality, finishing pass,
feeds from the job's material + router, a live depth estimate with warnings, and remembered
settings. Select an operation made by this wizard and run it again to edit and rebuild it.

The CAM work is in vcarve.py (GUI-free, tested headless).

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import feeds_speeds
import vcarve
from commands.advanced_wizards import WizardDialog, _icon, _error, _done


class VCarveDialog(WizardDialog):
    """V-carve settings; values in mm via settings()."""

    def __init__(self, job, sources, settings, editing=None):
        title = "Edit V-Carve" if editing is not None else "V-Carve Wizard"
        super(VCarveDialog, self).__init__(
            title, "Closed shapes are carved with the V-bit to their natural depth (narrow parts shallow, wide "
            "parts deep, like Carbide Create). Open lines are engraved along the line.", job)
        self.sources = sources
        self.editing = editing
        s = vcarve.merged(settings)
        self.faces, self.open_wires, skipped = vcarve.split_sources(sources)
        self.radii = [vcarve.inscribed_radius(f) for f in self.faces]
        self.sel_label = QtGui.QLabel(self._selection_text(skipped))
        self.sel_label.setWordWrap(True)
        self.form.addRow(self.sel_label)

        self.add_tool("vbit", "V-bit:", ("VBit",), s["vbit"], primary=True)
        self.add_len("start_depth", "Start depth:", s["start_depth"],
                     "Depth below the stock top where the carve starts (0 = stock top; use the floor depth "
                     "to carve inside a pocket)", minimum=0.0)
        self.add_check("use_max_depth", "Limit max depth (flat bottom)", s["use_max_depth"])
        self.add_len("max_depth", "Max depth:", s["max_depth"],
                     "Deepest the V-bit goes; wider areas get a flat floor at this depth", minimum=0.0)
        self.add_check("clear_flats", "Clear flat areas with an end mill", s["clear_flats"])
        self.add_tool("flat", "Flat area bit:", ("EndMill",), s["flat_tool"])
        self.add_len("flat_stepdown", "Flat area stepdown:", s["flat_stepdown"] or 1.0,
                     "Depth per pass for the end mill", minimum=0.0)
        self.add_len("wall_stepdown", "Wall pass stepdown:", s["wall_stepdown"],
                     "Depth between the V-bit contour passes along the flat-bottom walls (never more than the cone "
                     "height when the walls are stepped)", minimum=0.0)
        self.add_check("stepped_walls", "Stepped V walls (go deeper than the cone)", s["stepped_walls"]).setToolTip(
            "When the max depth is deeper than the V-bit's cone, cut the wall in stepped passes: the end mill "
            "clears the inside in terraces, the V-bit follows at the bit's angle down to the max depth")
        self.add_len("pass_depth", "V-carve depth per pass:", s["stepdown"],
                     "0 = carve in one pass. Use e.g. 1.5 mm in hard material or with deep carves", minimum=0.0)
        self.add_len("line_depth", "Open-line engrave depth:", s["line_depth"],
                     "Depth for open lines (the cut is 2 x depth x tan(angle/2) wide)", minimum=0.0)
        self.add_combo("quality", "Accuracy:", [(v[0], k) for k, v in vcarve.QUALITY.items()],
                       "How closely curves are followed (FreeCAD Discretize / Colinear). Finer = smoother "
                       "curves, more G-code and slower to compute")
        q = self.fields["quality"][1]
        q.setCurrentIndex(list(vcarve.QUALITY).index(s["quality"]))
        self.add_check("finishing_pass", "Add a finishing pass", s["finishing_pass"])
        self.add_len("finishing_offset", "Finishing pass extra depth:", s["finishing_offset"] or 0.1,
                     "The finishing pass re-traces the carve this much deeper to clean up fuzz", minimum=0.0)
        self.add_feeds()
        self.info = QtGui.QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.form.addRow(self.info)
        self.add_check("remember", "Remember these settings for next time", True)
        self.finish()
        if s.get("feed") and s.get("plunge") and editing is not None:
            self.feed.setValue(feeds_speeds.feed_to_display(self.um, s["feed"]))
            self.plunge.setValue(feeds_speeds.feed_to_display(self.um, s["plunge"]))
        for key in ("use_max_depth", "clear_flats", "finishing_pass", "stepped_walls"):
            self.fields[key][1].toggled.connect(lambda _c: self.refresh())
        for key in ("start_depth", "max_depth", "line_depth"):
            self.fields[key][1].valueChanged.connect(lambda _v: self.refresh())
        for key in ("vbit", "flat"):
            self.tool_boxes[key][0].currentIndexChanged.connect(lambda _i: self.refresh())
        self.resize(560, 720)
        self.refresh()

    def _selection_text(self, skipped):
        parts = []
        if self.faces:
            parts.append("{} closed shape(s)".format(len(self.faces)))
        if self.open_wires:
            parts.append("{} open line(s)".format(len(self.open_wires)))
        names = ", ".join(getattr(o, "Label", "?") for o in self.sources[:4])
        if len(self.sources) > 4:
            names += ", ..."
        text = "<i>{} from {}</i>".format(" + ".join(parts) or "nothing to carve", names)
        if skipped:
            text += "<br><i>Ignored: {}</i>".format(", ".join(skipped))
        return text

    def _fmt(self, mm):
        return "{:.{}f}{}".format(self.um.mm_to_display(mm), self.um.get_decimal_places() + 1,
                                  self.um.get_unit_label())

    def _tool_changed(self, key):
        super(VCarveDialog, self)._tool_changed(key)
        combo, info = self.tool_boxes[key]
        tool = combo.currentData()
        if key == "vbit" and tool:
            g = tool.get("geometry", {})
            _t, _r, reach = vcarve.bit_geometry(tool)
            info.setText("{}\u00b0 included angle | tip {} | V reaches {} deep\n{}".format(
                g.get("angle", 90), self._fmt(float(g.get("tip_diameter", 0.1))), self._fmt(reach), info.text()))
        if key == "flat" and tool and "flat_stepdown" in self.fields and self.editing is None:
            rec = feeds_speeds.recommend_for_job(self.job, tool)
            self.fields["flat_stepdown"][1].setValue(self.um.mm_to_display(rec["depth_per_pass_mm"]))

    def settings(self):
        feed, plunge = self.feeds()
        return vcarve.merged({
            "vbit": self.tool("vbit").get("part_number"),
            "flat_tool": self.tool("flat").get("part_number"),
            "start_depth": self.v("start_depth"),
            "use_max_depth": self.v("use_max_depth"),
            "max_depth": self.v("max_depth"),
            "clear_flats": self.v("clear_flats"),
            "flat_stepdown": self.v("flat_stepdown"),
            "wall_stepdown": self.v("wall_stepdown"),
            "stepped_walls": self.v("stepped_walls"),
            "stepdown": self.v("pass_depth"),
            "quality": self.v("quality"),
            "finishing_pass": self.v("finishing_pass"),
            "finishing_offset": self.v("finishing_offset"),
            "line_depth": self.v("line_depth"),
            "feed": feed,
            "plunge": plunge,
        })

    def analysis(self):
        return vcarve.analyze(self.faces, self.tool("vbit"), self.settings(), self.job,
                              radii=self.radii, open_wires=self.open_wires, fmt=self._fmt)

    def refresh(self):
        capped = self.v("use_max_depth")
        self.set_row_visible("max_depth", capped)
        self.set_row_visible("clear_flats", capped)
        flats = capped and self.v("clear_flats")
        for key in ("flat", "flat_stepdown", "wall_stepdown"):
            self.set_row_visible(key, flats)
        _t, _r, reach = vcarve.bit_geometry(self.tool("vbit"))
        self.set_row_visible("stepped_walls", flats and self.v("max_depth") > reach + 1e-6)
        self.set_row_visible("line_depth", bool(self.open_wires))
        self.set_row_visible("finishing_offset", self.v("finishing_pass"))
        a = self.analysis()
        lines = []
        if self.faces:
            lines.append("Widest feature {} \u2192 a full V would be {} deep; this bit reaches {}.".format(
                self._fmt(a["widest_mm"]), self._fmt(a["full_depth_mm"]), self._fmt(a["reach_mm"])))
        cut = "Cuts {} deep".format(self._fmt(a["planned_depth_mm"]))
        if self.v("start_depth") > 0:
            cut += " from the start depth ({} below the stock top)".format(self._fmt(a["total_depth_mm"]))
        if a["stepped_walls"]:
            cut += "; the V-bit steps down the walls in {} passes with {} end mill terraces".format(
                a["wall_passes"], a["terraces"])
        if a["uses_flat_clearing"]:
            cut += "; areas wider than {} get a flat floor cleared with the end mill".format(
                self._fmt(a["flat_width_mm"]))
        lines.append(cut + ".")
        for w in a["warnings"]:
            lines.append("<span style='color:#b00020'>\u26a0 {}</span>".format(w))
        self.info.setText("<br>".join(lines))
        return a


def run_wizard(job, sel, preset=None):
    """Open the wizard for *sel*; edit + rebuild when an op made by the wizard is selected."""
    editing = vcarve.tagged_op(sel)
    if editing is not None:
        tag = vcarve.read_tag(editing)
        settings = tag.get("settings", {})
        sources = vcarve.sources_of(editing)
        if not sources:
            QtGui.QMessageBox.warning(None, "Edit V-Carve",
                                      "The shapes this V-carve was made from no longer exist.")
            return []
    else:
        sources = [o for o in sel if vcarve._is_geometry(o)]
        if not sources:
            QtGui.QMessageBox.information(None, "V-Carve", "Select closed shapes (sketch, text, SVG, faces) "
                                          "or open lines to V-carve first.")
            return []
        settings = vcarve.load_last()
        settings.update(preset or {})
    d = VCarveDialog(job, sources, settings, editing)
    if not d.exec_():
        return []
    s = d.settings()
    try:
        if d.v("remember"):
            vcarve.save_last(s)
        if editing is not None:
            ops, info = vcarve.rebuild(job, editing, s, sources)
        else:
            ops, info = vcarve.build(job, sources, s)
        try:
            from commands.op_view import repair_document
            repair_document(job.Document)
        except Exception as e:
            App.Console.PrintLog("view provider repair failed: {}\n".format(e))
        for w in info["warnings"]:
            App.Console.PrintWarning("FreeShapeoko V-carve: {}\n".format(w))
        _done(ops)
        return ops
    except Exception as e:
        _error("V-Carve", e)
        return []


class VCarveWizardCommand:
    def GetResources(self):
        return {
            "Pixmap": _icon("VCarve.svg"),
            "MenuText": "V-Carve...",
            "ToolTip": "V-carve closed shapes and text with a V-bit (optional start depth, max depth with flat "
                       "area clearing), engrave open lines. Select a V-carve op made by this wizard to edit it.",
        }

    def IsActive(self):
        return cam_ops.find_job() is not None

    def Activated(self):
        job = cam_ops.find_job()
        if job is None:
            QtGui.QMessageBox.warning(None, "No Job", "Create a job first (New Shapeoko Project).")
            return
        run_wizard(job, Gui.Selection.getSelection())


Gui.addCommand("FreeShapeoko_VCarveWizard", VCarveWizardCommand())
