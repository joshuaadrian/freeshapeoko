"""3D Relief wizard: closed shapes -> flat / dome / taper / ramp height-field solid in the Job's
stock, ready for the 3D Rough and 3D Finish wizards (or toolpaths right away).

The geometry lives in relief.py (headless, tested); this dialog only collects options, shows a
height-map preview, and optionally runs 3D Rough + 3D Finish with defaults.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import relief
from commands.advanced_wizards import WizardDialog, _Base, _done, _error

PROFILES = [
    ("Dome - by height", "dome_h"),
    ("Dome - by edge angle", "dome_a"),
    ("Taper / chamfer to a ridge - by angle", "taper"),
    ("Flat (extrude)", "flat"),
    ("Ramp (slope across the shape)", "ramp"),
    ("Revolve (turned around the centre, like a lathe)", "revolve"),
]
REVOLVE = [("Round (bowl / button)", "round"), ("Cone (point)", "cone"), ("Cove (concave)", "cove"),
           ("Ogee (S-curve)", "ogee")]
QUALITY = [("Draft (fast)", 2.0), ("Normal", 1.0), ("Fine (slow)", 0.6)]


class ReliefDialog(WizardDialog):
    def add_num(self, key, label, value, lo, hi, suffix="", decimals=1, tip=""):
        s = QtGui.QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(decimals)
        s.setSuffix(suffix)
        s.setValue(value)
        s.setToolTip(tip)
        self.form.addRow(label, s)
        self.fields[key] = ("num", s)
        return s

    def v(self, key):
        kind, w = self.fields[key]
        if kind == "num":
            return w.value()
        return super().v(key)


class ReliefCommand(_Base):
    menu = "3D Relief Wizard..."
    tip = "Turn closed shapes into a 3D relief (dome, taper, flat, ramp, revolve) for 3D Rough / Finish"
    icon = "Relief.svg"

    def run(self, job, sel):
        objs = [o for o in sel if cam_ops.faces_from_objects([o])]
        paths = [o for o in sel if o not in objs and getattr(o, "Shape", None) is not None and o.Shape.Edges]
        drawn = None
        if paths:
            try:
                drawn = relief.profile_from_path(paths[0].Shape)
            except ValueError:
                drawn = None
        if not objs:
            QtGui.QMessageBox.information(None, self.menu, "Select one or more closed shapes (sketch, SVG "
                                          "import, face or text) first.")
            return
        existing = relief.find_relief(job)
        intro = ("Builds a 3D model from the selected closed shapes inside the stock: dome, taper to a "
                 "ridge, flat, ramp or revolve. Each run adds a component you can change later in 3D "
                 "Components. Islands and holes are handled. The result becomes the Job's 3D "
                 "model for the 3D Rough and 3D Finish wizards.")
        d = ReliefDialog(self.menu, intro, job)
        prof = d.add_combo("profile", "Profile:", PROFILES,
                           "Dome: rounded, vertical at the edge by height or meeting the edge at an angle. "
                           "Taper: straight slope from the edge up to a ridge. Ramp: slopes across the shape. "
                           "Revolve: a profile turned around the shape's centre.")
        rev_items = list(REVOLVE)
        if drawn is not None:
            rev_items.insert(0, ("Drawn profile: %s" % paths[0].Label, "drawn"))
        d.add_combo("revolve", "Revolve profile:", rev_items,
                    "Shape of the side of a revolved component, from its rim (left) to its centre (right). Select "
                    "an open path drawn left to right together with the shape to use it as the profile.")
        d.add_len("height", "Height:", 5.0, "Dome / flat / ramp height above the base. For Taper: optional "
                  "cap (0 = rise all the way to the ridge)", minimum=0.0)
        d.add_num("angle", "Angle:", 45.0, 1.0, 90.0, " \u00b0", 1,
                  "Dome by angle: slope at the edge (90 = hemisphere). Taper: slope of the sides.")
        d.add_num("ramp_dir", "Ramp direction:", 0.0, -180.0, 180.0, " \u00b0", 0,
                  "Direction the ramp rises toward, degrees from +X")
        d.add_len("base", "Base height:", 0.0, "Straight wall under the profile (a pedestal)", minimum=0.0)
        top = d.add_check("top_at_stock", "Top of the relief at the stock top (sets the start height)", True)
        d.add_len("start", "Start height:", 0.0, "Level the relief stands on, relative to the stock top "
                  "(negative = below). Surroundings are cut down to this level.")
        d.add_combo("combine", "Combine:", [("Add", "add"), ("Subtract", "subtract"), ("Merge (highest)", "merge")],
                    "With an existing relief: Add stacks heights, Subtract carves them out, Merge keeps the "
                    "higher surface. Without one, Subtract carves into the stock top.")
        inside = d.add_check("inside_only", "Carve only inside the shapes (leave the rest of the stock as it is)",
                             True)
        inside.setToolTip("On: the stock top stays untouched around the shapes, so a dome on a circle is cut "
                          "inside that circle only. Off: the surroundings are cut down to the start level, "
                          "leaving the relief standing like a model carved out of a block. Applies to the "
                          "first relief of a job; later ones combine with the existing surface.")
        d.add_check("limit", "Limit to stock top", True)
        d.add_combo("quality", "Resolution:", QUALITY, "Grid detail of the 3D model (finer = smoother, slower)")
        if existing is not None:
            note = QtGui.QLabel("This job already has a relief (%s); the options above combine with it." %
                                existing.Label)
            note.setWordWrap(True)
            d.form.addRow(note)
        d.add_check("toolpaths", "Create toolpaths now (3D Rough + 3D Finish with defaults)", True)
        d.add_tool("rough", "Roughing bit:", ("EndMill",), "201", primary=True)
        d.add_tool("ball", "Finishing ball-nose bit:", ("BallEnd",), "101")
        d.add_feeds()

        preview = QtGui.QLabel("")
        preview.setMinimumSize(220, 220)
        preview.setAlignment(QtCore.Qt.AlignCenter)
        stats = QtGui.QLabel("Press Preview to see the height map.")
        stats.setWordWrap(True)
        btn = QtGui.QPushButton("Preview")
        d.layout_.addWidget(btn)
        d.layout_.addWidget(preview)
        d.layout_.addWidget(stats)

        def values(cell_scale=None):
            rp = d.v("revolve")
            return relief.wizard_kwargs(d.v("profile"), d.v("height"), d.v("angle"), d.v("base"),
                                        d.v("top_at_stock"), d.v("start"), d.v("combine"), d.v("limit"),
                                        d.v("ramp_dir"), cell_scale or d.v("quality"),
                                        revolve_profile=drawn if rp == "drawn" else rp,
                                        inside_only=d.v("inside_only"))

        def do_preview():
            try:
                faces = cam_ops.faces_from_objects(objs)
                xs, ys, Z, info = relief.compute_relief(job, faces, **dict(values(), cell_scale=2.5 * d.v("quality")))
                img = relief.preview_image(xs, ys, Z, 220)
                qimg = QtGui.QImage(img.data, 220, 220, 220, QtGui.QImage.Format_Grayscale8).copy()
                preview.setPixmap(QtGui.QPixmap.fromImage(qimg))
                msg = "Relief %.2f mm above its base, top at Z %.2f, bottom of the part at Z %.2f." % (
                    info["peak_height"], info["top_z"], info["stock_bottom"])
                if info["clipped"]:
                    msg += " Clipped to the stock top."
                stats.setText(msg)
            except Exception as e:
                stats.setText("Preview failed: %s" % e)

        btn.clicked.connect(do_preview)

        def sync(*_a):
            key = d.v("profile")
            d._set_form_row_visible(d.fields["height"][1], True)
            d._set_form_row_visible(d.fields["angle"][1], key in ("dome_a", "taper"))
            d._set_form_row_visible(d.fields["ramp_dir"][1], key == "ramp")
            d._set_form_row_visible(d.fields["revolve"][1], key == "revolve")
            d.fields["start"][1].setEnabled(not d.v("top_at_stock"))

        prof.currentIndexChanged.connect(sync)
        top.toggled.connect(sync)
        d.finish()
        sync()
        if not d.exec_():
            return
        try:
            obj, info = relief.create_relief(job, objs, **values())
            ops = []
            if d.v("toolpaths"):
                feed, plunge = d.feeds()
                QtGui.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
                try:
                    App.Console.PrintMessage("FreeShapeoko: making the 3D Rough and 3D Finish toolpaths "
                                             "(this takes a little while)...\n")
                    rough, _ = cam_ops.create_3d_rough(job, d.tool("rough"), feed=feed, plunge=plunge)
                    finish, _ = cam_ops.create_3d_finish(job, d.tool("ball"), feed=feed, plunge=plunge,
                                                         quality="normal")
                finally:
                    QtGui.QApplication.restoreOverrideCursor()
                ops = [rough, finish]
            else:
                App.Console.PrintMessage("FreeShapeoko: the relief has no toolpaths yet, so the Simulator has "
                                         "nothing to cut. Run 3D Rough and 3D Finish on it next.\n")
            App.Console.PrintMessage("FreeShapeoko: relief '%s' peak %.2f mm, top Z %.2f%s\n" % (
                obj.Label, info["peak_height"], info["top_z"], " (clipped)" if info["clipped"] else ""))
            if info["clipped"]:
                QtGui.QMessageBox.information(None, self.menu, "The relief was taller than the stock and "
                                              "was clipped at the stock top.")
            _done(ops)
        except Exception as e:
            _error("3D Relief", e)


Gui.addCommand("FreeShapeoko_Relief", ReliefCommand())
