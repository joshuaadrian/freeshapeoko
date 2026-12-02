"""Simulate panel (Carbide Create Pro's Simulate view): a dockable panel that cuts a wood-like stock
in FreeCAD's 3D view as the toolpaths play, with

* a toolpath list - tick to show / hide each toolpath (the picture and the time follow), click to jump to
  where it starts; the toolpath being cut is highlighted,
* play / pause, step back / forward, previous / next toolpath, a scrub bar and a speed selector,
* an estimated run time per toolpath and in total (feed, rapid, dwell, tool-change allowances),
* collision / gouge checks (rapids through stock or low, cuts deeper than the flute, shank in stock, cuts below
  the stock bottom) listed with red markers in the 3D view; click one to jump to it,
* the bit, the move being cut and every toolpath's lines drawn in the 3D view.

The cutting model lives in simulation.py (numpy height-map, no FreeCAD needed); this file is only
the Qt + Coin side. "FreeCAD simulator..." still opens FreeCAD's own CAM simulator for an exact,
G-code-accurate preview.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import sys
import time

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import collisions
import simulation as simmod

DOCK_NAME = "FreeShapeokoSimulate"
PALETTE = [(0.15, 0.45, 0.95), (0.10, 0.65, 0.35), (0.85, 0.35, 0.15), (0.60, 0.25, 0.80),
           (0.05, 0.60, 0.65), (0.80, 0.55, 0.05), (0.80, 0.20, 0.45), (0.35, 0.35, 0.85)]
HIGHLIGHT = (1.0, 0.95, 0.1)
CURRENT_MOVE = (1.0, 0.1, 0.1)
RESOLUTIONS = [("Fast (2 mm)", 2.0), ("Normal (1 mm)", 1.0), ("Fine (0.5 mm)", 0.5), ("Finest (0.25 mm)", 0.25)]
_panel = None


# --------------------------------------------------------------------------------------------------
# 3D view
# --------------------------------------------------------------------------------------------------

class SimOverlay:
    """Coin nodes in the active 3D view: the cut stock mesh, the toolpath lines, the current move and the bit."""

    def __init__(self):
        self.view = None
        self.root = None
        self._stock_shape = None
        self.line_nodes = []         # [(toolpath, SoMaterial, SoDrawStyle, colour)]
        self.stats = {}
        self.wrap = None             # simulation.Wrap: draw a rotary job on its cylinder

    def _w(self, pts):
        """Points as drawn: wrapped onto the cylinder for a rotary job."""
        if self.wrap is None:
            return pts
        return [tuple(float(v) for v in p) for p in self.wrap.points(pts)]

    def _coin(self):
        from pivy import coin
        return coin

    def attach(self):
        if self.root is not None:
            return True
        doc = Gui.ActiveDocument
        view = doc.ActiveView if doc else None
        if view is None or not hasattr(view, "getSceneGraph"):
            return False
        coin = self._coin()
        self.view = view
        self.root = coin.SoSeparator()
        self.root.setName("FreeShapeokoSimulation")
        # stock
        stock = coin.SoSeparator()
        hints = coin.SoShapeHints()
        hints.vertexOrdering = coin.SoShapeHints.UNKNOWN_ORDERING      # two-sided lighting, skirt winding irrelevant
        hints.creaseAngle.setValue(0.6)
        self.stock_mat = coin.SoMaterial()
        self.stock_mat.specularColor.setValue(0.1, 0.1, 0.1)
        self.stock_mat.shininess.setValue(0.1)
        binding = coin.SoMaterialBinding()
        binding.value = coin.SoMaterialBinding.PER_VERTEX_INDEXED
        self.stock_coords = coin.SoCoordinate3()
        self.stock_faces = coin.SoIndexedFaceSet()
        for n in (hints, self.stock_mat, binding, self.stock_coords, self.stock_faces):
            stock.addChild(n)
        self.stock_sep = stock
        self.root.addChild(stock)
        # toolpath lines (in a switch so they can be hidden without being rebuilt)
        self.lines_switch = coin.SoSwitch()
        self.lines_switch.whichChild = coin.SO_SWITCH_ALL
        self.lines_sep = coin.SoSeparator()
        self.lines_switch.addChild(self.lines_sep)
        self.root.addChild(self.lines_switch)
        # collision markers
        self.mark_switch = coin.SoSwitch()
        self.mark_switch.whichChild = coin.SO_SWITCH_ALL
        mk = coin.SoSeparator()
        mm = coin.SoMaterial()
        mm.diffuseColor.setValue(1.0, 0.0, 0.0)
        mm.emissiveColor.setValue(1.0, 0.0, 0.0)
        ms = coin.SoDrawStyle()
        ms.pointSize.setValue(9)
        self.mark_coords = coin.SoCoordinate3()
        self.mark_points = coin.SoPointSet()
        self.mark_points.numPoints.setValue(0)
        for n in (mm, ms, self.mark_coords, self.mark_points):
            mk.addChild(n)
        self.mark_switch.addChild(mk)
        self.root.addChild(self.mark_switch)
        # current move
        mv = coin.SoSeparator()
        mat = coin.SoMaterial()
        mat.diffuseColor.setValue(*CURRENT_MOVE)
        mat.emissiveColor.setValue(*CURRENT_MOVE)
        style = coin.SoDrawStyle()
        style.lineWidth.setValue(5)
        self.move_coords = coin.SoCoordinate3()
        self.move_line = coin.SoLineSet()
        self.move_line.numVertices.setValue(0)
        for n in (mat, style, self.move_coords, self.move_line):
            mv.addChild(n)
        self.root.addChild(mv)
        # bit
        bit = coin.SoSeparator()
        self.bit_xf = coin.SoTranslation()
        bit.addChild(self.bit_xf)
        self.bit_wrap = coin.SoRotation()          # points the bit at the rotation axis (rotary view)
        bit.addChild(self.bit_wrap)
        bmat = coin.SoMaterial()
        bmat.diffuseColor.setValue(0.9, 0.1, 0.6)
        bmat.transparency.setValue(0.2)
        bit.addChild(bmat)
        rot = coin.SoTransform()
        rot.rotation.setValue(coin.SbVec3f(1, 0, 0), 3.14159265 / 2)
        self.bit_rot = rot
        bit.addChild(rot)
        self.bit_cone = coin.SoCone()
        self.bit_cone.bottomRadius.setValue(3.175)
        self.bit_cone.height.setValue(12.0)
        bit.addChild(self.bit_cone)
        self.bit_sep = bit
        self.bit_switch = coin.SoSwitch()
        self.bit_switch.whichChild = coin.SO_SWITCH_NONE
        self.bit_switch.addChild(bit)
        self.root.addChild(self.bit_switch)
        view.getSceneGraph().addChild(self.root)
        return True

    # -- stock ----------------------------------------------------------------------------
    def set_stock(self, verts, tris, colors):
        """Whole mesh (first time, or when the grid changed)."""
        import numpy as np
        shape = (len(verts), len(tris))
        self.stock_coords.point.setValues(0, len(verts), verts.tolist())
        if shape != self._stock_shape:
            idx = np.concatenate([tris, -np.ones((len(tris), 1), dtype=np.int32)], axis=1).ravel()
            self.stock_faces.coordIndex.setValues(0, len(idx), idx.tolist())
            self._stock_shape = shape
        self.stock_mat.diffuseColor.setValues(0, len(colors), colors.tolist())
        self.stats = {"vertices": len(verts), "triangles": len(tris)}

    def update_stock(self, verts, colors):
        """Same grid, new heights / colours (playback)."""
        self.stock_coords.point.setValues(0, len(verts), verts.tolist())
        self.stock_mat.diffuseColor.setValues(0, len(colors), colors.tolist())

    # -- toolpath lines ---------------------------------------------------------------------
    def set_toolpaths(self, toolpaths, show_rapids=False):
        coin = self._coin()
        self.lines_sep.removeAllChildren()
        self.line_nodes = []
        for k, tp in enumerate(toolpaths):
            polys = _polylines(tp.moves, rapid=False)
            if not polys:
                continue
            sep = coin.SoSeparator()
            mat = coin.SoMaterial()
            col = PALETTE[k % len(PALETTE)]
            mat.diffuseColor.setValue(*col)
            mat.emissiveColor.setValue(*col)
            style = coin.SoDrawStyle()
            style.lineWidth.setValue(1)
            pts = self._w([p for poly in polys for p in poly])
            coords = coin.SoCoordinate3()
            coords.point.setValues(0, len(pts), pts)
            ls = coin.SoLineSet()
            ls.numVertices.setValues(0, len(polys), [len(poly) for poly in polys])
            for n in (mat, style, coords, ls):
                sep.addChild(n)
            self.lines_sep.addChild(sep)
            self.line_nodes.append((tp, mat, style, col))
        if show_rapids:
            sep = coin.SoSeparator()
            mat = coin.SoMaterial()
            mat.diffuseColor.setValue(0.6, 0.6, 0.6)
            mat.emissiveColor.setValue(0.6, 0.6, 0.6)
            style = coin.SoDrawStyle()
            style.lineWidth.setValue(1)
            style.linePattern.setValue(0xF0F0)
            polys = [p for tp in toolpaths for p in _polylines(tp.moves, rapid=True)]
            if polys:
                pts = self._w([p for poly in polys for p in poly])
                coords = coin.SoCoordinate3()
                coords.point.setValues(0, len(pts), pts)
                ls = coin.SoLineSet()
                ls.numVertices.setValues(0, len(polys), [len(poly) for poly in polys])
                for n in (mat, style, coords, ls):
                    sep.addChild(n)
                self.lines_sep.addChild(sep)

    def highlight(self, toolpath):
        for tp, mat, style, col in self.line_nodes:
            on = tp is toolpath
            c = HIGHLIGHT if on else col
            mat.diffuseColor.setValue(*c)
            mat.emissiveColor.setValue(*c)
            style.lineWidth.setValue(3 if on else 1)

    def set_lines_visible(self, on):
        coin = self._coin()
        self.lines_switch.whichChild = coin.SO_SWITCH_ALL if on else coin.SO_SWITCH_NONE

    def set_markers(self, points):
        if points:
            self.mark_coords.point.setValues(0, len(points), self._w([tuple(float(v) for v in p) for p in points]))
        self.mark_points.numPoints.setValue(len(points))

    # -- move + bit ----------------------------------------------------------------------------
    def set_move(self, move):
        if move is None:
            self.move_line.numVertices.setValue(0)
            return
        self.move_coords.point.setValues(0, 2, self._w([move.p0, move.p1]))
        self.move_line.numVertices.setValue(2)

    def set_bit(self, pos, bit):
        coin = self._coin()
        if pos is None:
            self.bit_switch.whichChild = coin.SO_SWITCH_NONE      # hidden, and out of the scene's bounding box
            return
        r = max(bit.radius, 0.5)
        h = max(r * 3, 8.0)
        self.bit_cone.bottomRadius.setValue(r)
        self.bit_cone.height.setValue(h)
        if self.wrap is not None:
            c = self.wrap.point((pos[0], pos[1], pos[2] + h / 2))
            axis, ang = self.wrap.bit_rotation(pos)
            self.bit_xf.translation.setValue(*c)
            self.bit_wrap.rotation.setValue(coin.SbVec3f(*axis), ang)
        else:
            self.bit_xf.translation.setValue(pos[0], pos[1], pos[2] + h / 2)
            self.bit_wrap.rotation.setValue(coin.SbVec3f(0, 0, 1), 0.0)
        self.bit_switch.whichChild = coin.SO_SWITCH_ALL

    def detach(self):
        if self.root is not None and self.view is not None:
            try:
                self.view.getSceneGraph().removeChild(self.root)
            except Exception:
                pass
        self.__init__()


def _polylines(moves, rapid):
    """Continuous runs of cutting (or rapid) moves as point lists."""
    out, cur = [], None
    for m in moves:
        if m.rapid != rapid or m.length() == 0:
            cur = None
            continue
        if cur is not None and cur[-1] == m.p0:
            cur.append(m.p1)
        else:
            cur = [m.p0, m.p1]
            out.append(cur)
    return out


# --------------------------------------------------------------------------------------------------
# Panel
# --------------------------------------------------------------------------------------------------

def _find_job(doc):
    for o in doc.Objects:
        if o.Name.startswith("Job") and hasattr(o, "Operations"):
            return o
    return None


def _move_text(mv):
    if mv is None:
        return ""
    kind = "Rapid" if mv.rapid else "Cut"
    t = "%s to X%.2f Y%.2f Z%.2f" % (kind, mv.p1[0], mv.p1[1], mv.p1[2])
    if not mv.rapid and mv.feed:
        t += "  F%d" % round(mv.feed)
    return t


class SimulatePanel(QtGui.QWidget):
    def __init__(self):
        super().__init__()
        self.job = None
        self.ctrl = None
        self.overlay = SimOverlay()
        self.stock_was_visible = None
        self._updating = False
        self._last_tick = None
        self.shading = ((0.8, 0.62, 0.4), 1.0)
        self._build_ui()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)

    # -- ui -----------------------------------------------------------------------------------
    def _build_ui(self):
        lay = QtGui.QVBoxLayout(self)
        self.header = QtGui.QLabel("")
        self.header.setWordWrap(True)
        lay.addWidget(self.header)

        self.tree = QtGui.QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Toolpath", "Tool", "Time"])
        self.tree.setRootIsDecorated(False)
        self.tree.setMinimumHeight(130)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QtGui.QHeaderView.Stretch)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemClicked.connect(self._on_item_clicked)
        lay.addWidget(self.tree)
        row = QtGui.QHBoxLayout()
        for text, fn in (("Show all", lambda: self._set_all(True)), ("Hide all", lambda: self._set_all(False))):
            b = QtGui.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        self.total_label = QtGui.QLabel("")
        f = self.total_label.font()
        f.setBold(True)
        self.total_label.setFont(f)
        lay.addWidget(self.total_label)

        # collision / gouge checks
        self.check_box = QtGui.QGroupBox("Collision and gouge checks")
        cl = QtGui.QVBoxLayout(self.check_box)
        self.check_summary = QtGui.QLabel("")
        self.check_summary.setWordWrap(True)
        cl.addWidget(self.check_summary)
        self.issue_list = QtGui.QListWidget()
        self.issue_list.setMinimumHeight(70)
        self.issue_list.setWordWrap(True)
        self.issue_list.setToolTip("Click a problem to jump to it; red dots in the 3D view mark every place")
        self.issue_list.itemClicked.connect(self._on_issue_clicked)
        cl.addWidget(self.issue_list)
        self.issues = []
        lay.addWidget(self.check_box)

        # transport
        tr = QtGui.QHBoxLayout()
        st = self.style()
        def mk(icon, tip, fn):
            b = QtGui.QToolButton()
            b.setIcon(st.standardIcon(icon))
            b.setToolTip(tip)
            b.clicked.connect(fn)
            tr.addWidget(b)
            return b
        self.b_start = mk(QtGui.QStyle.SP_MediaSkipBackward, "Back to the start", self._to_start)
        self.b_prevtp = mk(QtGui.QStyle.SP_MediaSeekBackward, "Previous toolpath", self._prev_toolpath)
        self.b_back = mk(QtGui.QStyle.SP_ArrowLeft, "Step back (one move)", lambda: self._step(-1))
        self.b_play = mk(QtGui.QStyle.SP_MediaPlay, "Play / pause (Space)", self._toggle_play)
        self.b_fwd = mk(QtGui.QStyle.SP_ArrowRight, "Step forward (one move)", lambda: self._step(1))
        self.b_nexttp = mk(QtGui.QStyle.SP_MediaSeekForward, "Next toolpath", self._next_toolpath)
        self.b_end = mk(QtGui.QStyle.SP_MediaSkipForward, "Jump to the end", self._to_end)
        tr.addStretch(1)
        self.speed = QtGui.QComboBox()
        for v in simmod.SimController.SPEEDS:
            self.speed.addItem("%dx" % v, v)
        self.speed.setCurrentIndex(simmod.SimController.SPEEDS.index(50))
        self.speed.currentIndexChanged.connect(self._on_speed)
        tr.addWidget(QtGui.QLabel("Speed"))
        tr.addWidget(self.speed)
        lay.addLayout(tr)

        self.slider = QtGui.QSlider(QtCore.Qt.Horizontal)
        self.slider.setMinimum(0)
        self.slider.valueChanged.connect(self._on_slider)
        lay.addWidget(self.slider)
        self.time_label = QtGui.QLabel("0:00 / 0:00")
        self.step_label = QtGui.QLabel("")
        self.step_label.setWordWrap(True)
        lay.addWidget(self.time_label)
        lay.addWidget(self.step_label)

        # options
        box = QtGui.QGroupBox("Display and estimate")
        form = QtGui.QFormLayout(box)
        self.show_lines = QtGui.QCheckBox("Toolpath lines")
        self.show_lines.setChecked(True)
        self.show_lines.toggled.connect(lambda on: self.overlay.set_lines_visible(on) if self.overlay.root else None)
        self.show_rapids = QtGui.QCheckBox("Rapid moves (dashed)")
        self.show_rapids.toggled.connect(self._rebuild_lines)
        self.show_bit = QtGui.QCheckBox("Bit")
        self.show_bit.setChecked(True)
        self.show_bit.toggled.connect(self._refresh_view)
        self.wrap_view = QtGui.QCheckBox("Wrapped (rotary cylinder)")
        self.wrap_view.setChecked(True)
        self.wrap_view.setToolTip("Rotary job: show the stock and toolpaths wrapped round the cylinder; "
                                  "off shows the flat (unrolled) layout the toolpaths are made on")
        self.wrap_view.setVisible(False)
        self.wrap_view.toggled.connect(self._on_wrap_view)
        form.addRow(self.show_lines)
        form.addRow(self.show_rapids)
        form.addRow(self.show_bit)
        form.addRow(self.wrap_view)
        self.resolution = QtGui.QComboBox()
        for name, cell in RESOLUTIONS:
            self.resolution.addItem(name, cell)
        self.resolution.setCurrentIndex(1)
        self.resolution.setToolTip("Size of one height-map cell. Finer shows narrow V-carve detail; large stock is "
                                   "automatically coarsened to stay fast.")
        self.resolution.currentIndexChanged.connect(lambda _i: self.rebuild())
        form.addRow("Resolution", self.resolution)
        cs = collisions.load_settings()
        self.chk_enable = QtGui.QCheckBox("Check for collisions and gouges")
        self.chk_enable.setChecked(cs.enabled)
        self.chk_enable.setToolTip("Rapids through stock or too low, cuts deeper than the flutes, the shank in "
                                   "stock, cuts below the stock bottom. Also run when posting and in Send to Machine.")
        self.chk_enable.toggled.connect(self._on_check_settings)
        form.addRow(self.chk_enable)
        self.chk_clear = QtGui.QDoubleSpinBox()
        self.chk_clear.setRange(0, 50)
        self.chk_clear.setSuffix(" mm")
        self.chk_clear.setValue(cs.clearance)
        self.chk_clear.setToolTip("Sideways rapids closer than this to the stock top are flagged")
        self.chk_clear.editingFinished.connect(self._on_check_settings)
        self.chk_bottom = QtGui.QDoubleSpinBox()
        self.chk_bottom.setRange(0, 20)
        self.chk_bottom.setSuffix(" mm")
        self.chk_bottom.setValue(cs.bottom_tol)
        self.chk_bottom.setToolTip("Overcut into the spoilboard allowed before it is flagged")
        self.chk_bottom.editingFinished.connect(self._on_check_settings)
        form.addRow("Safe clearance", self.chk_clear)
        form.addRow("Bottom tolerance", self.chk_bottom)
        rapid, change, spin = simmod.load_settings()
        self.rapid = QtGui.QDoubleSpinBox()
        self.rapid.setRange(500, 20000)
        self.rapid.setSuffix(" mm/min")
        self.rapid.setValue(rapid)
        self.rapid.setToolTip("Rapid (G0) speed used for the estimate")
        self.change = QtGui.QDoubleSpinBox()
        self.change.setRange(0, 600)
        self.change.setSuffix(" s")
        self.change.setValue(change)
        self.change.setToolTip("Allowance for a manual bit change + re-zero (added whenever the tool changes)")
        self.spin = QtGui.QDoubleSpinBox()
        self.spin.setRange(0, 60)
        self.spin.setSuffix(" s")
        self.spin.setValue(spin)
        self.spin.setToolTip("Spindle spin-up wait at the start of each tool")
        for w in (self.rapid, self.change, self.spin):
            w.editingFinished.connect(self._on_estimate_settings)
        form.addRow("Rapid speed", self.rapid)
        form.addRow("Tool change", self.change)
        form.addRow("Spin-up", self.spin)
        lay.addWidget(box)

        row = QtGui.QHBoxLayout()
        self.b_rebuild = QtGui.QPushButton("Rebuild")
        self.b_rebuild.setToolTip("Re-read the job's toolpaths (after changing operations)")
        self.b_rebuild.clicked.connect(self.rebuild)
        self.b_fc = QtGui.QPushButton("FreeCAD simulator...")
        self.b_fc.setToolTip("Open FreeCAD's own CAM simulator (G-code-exact, slower)")
        self.b_fc.clicked.connect(self._open_freecad_sim)
        row.addWidget(self.b_rebuild)
        row.addWidget(self.b_fc)
        lay.addLayout(row)
        lay.addStretch(1)
        self.disclaimer = QtGui.QLabel(
            "Estimate: moves at their feed rates, rapids at the speed above; machine acceleration is not modelled, so "
            "real runs take somewhat longer. The preview is a height-map (no undercuts).")
        self.disclaimer.setWordWrap(True)
        self.disclaimer.setStyleSheet("color: gray;")
        lay.addWidget(self.disclaimer)

    # -- building --------------------------------------------------------------------------------
    def rebuild(self, *_a):
        """(Re)read the active document's job and show it from the start."""
        doc = App.ActiveDocument
        job = _find_job(doc) if doc else None
        self.timer.stop()
        self.job = job
        if job is None:
            self.ctrl = None
            self.header.setText("No CAM job in the active document.")
            self.tree.clear()
            return False
        try:
            import cam_ops
            cam_ops.prune_invalid_operations(job)
        except Exception as e:
            App.Console.PrintLog("FreeShapeoko: could not prune operations: %s\n" % e)
        if doc.mustExecute():
            doc.recompute()
        keep = None
        if self.ctrl is not None:
            keep = {t.label: t.enabled for t in self.ctrl.sim.toolpaths}
        self._save_settings()
        sim = simmod.from_job(job, cell=self.resolution.currentData())
        sim.rapid, sim.tool_change_s, sim.spinup_s = self.rapid.value(), self.change.value(), self.spin.value()
        if keep:
            for t in sim.toolpaths:
                t.enabled = keep.get(t.label, True)
        self.ctrl = simmod.SimController(sim, speed=self.speed.currentData() or 50)
        try:
            import workflow
            workflow.mark_simulated(doc)
        except Exception:
            pass
        try:
            import feeds_speeds
            mat = feeds_speeds.get_job_choice(job)[0]
            self.shading = (feeds_speeds.material_color(mat), simmod.grain_for_material(mat))
            mat_name = feeds_speeds.get_material(mat).get("name", mat)
        except Exception:
            mat_name = "unknown"
        bb = job.Stock.Shape.BoundBox
        self.header.setText("<b>%s</b><br>Stock %.1f x %.1f x %.1f mm - %s - grid %.2g mm" % (
            job.Label, bb.XLength, bb.YLength, bb.ZLength, mat_name, sim.base.cell))
        self._fill_tree()
        if not self.overlay.attach():
            self.header.setText(self.header.text() + "<br><i>No 3D view to draw in.</i>")
        self._hide_job_stock(True)
        self.wrap_view.setVisible(sim.wrap is not None)
        self.overlay.wrap = sim.wrap if self.wrap_view.isChecked() else None
        self._rebuild_lines()
        self._run_checks()
        self._sync_all(full=True)
        return True

    def _on_wrap_view(self, on):
        if self.ctrl is None:
            return
        self.overlay.wrap = self.ctrl.sim.wrap if on else None
        self._rebuild_lines()
        self._run_checks()
        self._sync_all(full=True)

    def _fill_tree(self):
        self._updating = True
        self.tree.clear()
        times = {id(t): s for t, s in self.ctrl.sim.times()}
        for tp in self.ctrl.sim.toolpaths:
            it = QtGui.QTreeWidgetItem([tp.label, tp.tool_name.replace("TC: ", ""), ""])
            it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable)
            it.setCheckState(0, QtCore.Qt.Checked if tp.enabled else QtCore.Qt.Unchecked)
            it.setData(0, QtCore.Qt.UserRole, tp.label)
            it.setTextAlignment(2, QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            self.tree.addTopLevelItem(it)
        self._updating = False
        self._refresh_times()

    def _refresh_times(self):
        times = {id(t): s for t, s in self.ctrl.sim.times()}
        self._updating = True
        for i, tp in enumerate(self.ctrl.sim.toolpaths):
            it = self.tree.topLevelItem(i)
            it.setText(2, simmod.format_duration(times[id(tp)]) if id(tp) in times else "-")
            it.setForeground(0, QtGui.QBrush(QtGui.QColor(*[int(c * 255) for c in PALETTE[i % len(PALETTE)]])))
        self._updating = False
        sim = self.ctrl.sim
        n_tc = sum(1 for k, (t, _s) in enumerate(sim.times()) if k > 0 and
                   (t.tool_number, t.tool_name) != (sim.active()[k - 1].tool_number, sim.active()[k - 1].tool_name))
        self.total_label.setText("Estimated run time: %s  (%d toolpath%s, %d tool change%s)" % (
            simmod.format_duration(sim.total_seconds()), len(sim.active()), "" if len(sim.active()) == 1 else "s",
            n_tc, "" if n_tc == 1 else "s"))

    def check_settings(self):
        return collisions.Settings(self.chk_clear.value(), self.chk_bottom.value(), 0.1, self.chk_enable.isChecked())

    def _run_checks(self):
        st = self.check_settings()
        self.issues = collisions.check_simulation(self.ctrl.sim, st) if self.ctrl is not None else []
        self.issue_list.clear()
        errors = sum(1 for i in self.issues if i.severity == collisions.ERROR)
        warns = len(self.issues) - errors
        if not st.enabled:
            self.check_summary.setText("Checks are off.")
        elif not self.issues:
            self.check_summary.setText("<span style='color:#2e7d32'>&#10004; No collisions or gouges found.</span>")
        else:
            self.check_summary.setText("<span style='color:#c62828'><b>%d problem%s</b></span>: %d error%s, %d warning%s" % (
                len(self.issues), "" if len(self.issues) == 1 else "s", errors, "" if errors == 1 else "s",
                warns, "" if warns == 1 else "s"))
        for i in self.issues:
            it = QtGui.QListWidgetItem(("\u26d4 " if i.severity == collisions.ERROR else "\u26a0 ") + i.message())
            it.setForeground(QtGui.QBrush(QtGui.QColor(198, 40, 40) if i.severity == collisions.ERROR
                                          else QtGui.QColor(180, 110, 0)))
            self.issue_list.addItem(it)
        if st.enabled and self.job is not None:           # feeds-and-speeds advice (not clickable, no position)
            try:
                import feed_check
                for w in feed_check.job_feed_warnings(self.job):
                    it = QtGui.QListWidgetItem("\u2699 " + w)
                    it.setForeground(QtGui.QBrush(QtGui.QColor(90, 90, 90)))
                    self.issue_list.addItem(it)
            except Exception:
                pass
        if self.overlay.root is not None:
            self.overlay.set_markers([p for i in self.issues for p in i.positions])

    def _on_check_settings(self, *_a):
        if self.ctrl is None:
            return
        collisions.save_settings(self.check_settings())
        self._run_checks()

    def _on_issue_clicked(self, item):
        row = self.issue_list.row(item)
        if 0 <= row < len(self.issues) and self.ctrl is not None:
            self._pause()
            self._seek(self.issues[row].step)

    def _rebuild_lines(self, *_a):
        if self.ctrl is None or self.overlay.root is None:
            return
        self.overlay.set_toolpaths(self.ctrl.sim.active(), self.show_rapids.isChecked())
        self.overlay.set_lines_visible(self.show_lines.isChecked())

    def _hide_job_stock(self, hide):
        try:
            vo = self.job.Stock.ViewObject
        except Exception:
            return
        if hide:
            if self.stock_was_visible is None:
                self.stock_was_visible = bool(vo.Visibility)
            vo.Visibility = False
        elif self.stock_was_visible is not None:
            vo.Visibility = self.stock_was_visible
            self.stock_was_visible = None

    # -- syncing the view ---------------------------------------------------------------------------
    def _sync_all(self, full=False):
        c = self.ctrl
        if c is None:
            return
        self._updating = True
        self.slider.setMaximum(max(c.total_steps, 0))
        self.slider.setValue(c.step)
        self._updating = False
        self._refresh_view(full=full)

    def _refresh_view(self, *_a, full=False):
        c = self.ctrl
        if c is None:
            return
        self._updating = True
        self.slider.setValue(c.step)
        self._updating = False
        self.time_label.setText("%s / %s" % (simmod.format_duration(c.elapsed()),
                                             simmod.format_duration(c.total_seconds())))
        cur = c.current()
        if cur is None:
            self.step_label.setText("Step 0 / %d" % c.total_steps)
            tp = None
            mv = None
        else:
            _idx, within, tp, mv = cur
            self.step_label.setText("Step %d / %d - %s (%d / %d)\n%s" % (
                c.step, c.total_steps, tp.label, within + 1, len(tp.moves), _move_text(mv)))
        self._select_row(tp)
        self.b_play.setIcon(self.style().standardIcon(
            QtGui.QStyle.SP_MediaPause if c.playing else QtGui.QStyle.SP_MediaPlay))
        ov = self.overlay
        if ov.root is None:
            return
        colors = simmod.shade(c.live, self.shading[0], grain_strength=self.shading[1])
        verts, tris, cols = simmod.mesh(c.live, colors)
        if ov.wrap is not None:
            verts = ov.wrap.points(verts).astype("float32")
        if full or ov._stock_shape != (len(verts), len(tris)):
            ov.set_stock(verts, tris, cols)
        else:
            ov.update_stock(verts, cols)
        ov.highlight(tp)
        ov.set_move(mv)
        if self.show_bit.isChecked() and mv is not None:
            ov.set_bit(mv.p1, tp.bit)
        else:
            ov.set_bit(None, None)

    def _select_row(self, tp):
        self._updating = True
        for i, t in enumerate(self.ctrl.sim.toolpaths):
            it = self.tree.topLevelItem(i)
            f = it.font(0)
            f.setBold(t is tp)
            it.setFont(0, f)
            it.setBackground(0, QtGui.QBrush(QtGui.QColor(255, 244, 150, 120) if t is tp else QtGui.QColor(0, 0, 0, 0)))
        self._updating = False

    # -- handlers ----------------------------------------------------------------------------------
    def _on_item_changed(self, item, _col):
        if self._updating or self.ctrl is None:
            return
        self._apply_enabled()

    def _apply_enabled(self):
        labels = set()
        for i, t in enumerate(self.ctrl.sim.toolpaths):
            if self.tree.topLevelItem(i).checkState(0) == QtCore.Qt.Checked:
                labels.add(t.label)
        self.ctrl.playing = False
        self.timer.stop()
        self.ctrl.set_enabled(labels)
        self._refresh_times()
        self._rebuild_lines()
        self._run_checks()
        self._sync_all(full=True)

    def _set_all(self, on):
        if self.ctrl is None:
            return
        self._updating = True
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setCheckState(0, QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)
        self._updating = False
        self._apply_enabled()

    def _on_item_clicked(self, item, _col):
        """Jump to the start of the clicked toolpath."""
        if self.ctrl is None or item.checkState(0) != QtCore.Qt.Checked:
            return
        label = item.data(0, QtCore.Qt.UserRole)
        for tp, start in zip(self.ctrl.sim.active(), self.ctrl.sim.starts()):
            if tp.label == label:
                self._seek(start)
                return

    def _seek(self, step):
        if self.ctrl is None:
            return
        self.ctrl.seek(step)
        self._refresh_view()

    def _step(self, d):
        if self.ctrl is None:
            return
        self._pause()
        self._seek(self.ctrl.step + d)

    def _to_start(self):
        if self.ctrl is None:
            return
        self._pause()
        self.ctrl.restart()
        self._refresh_view(full=True)

    def _to_end(self):
        if self.ctrl is not None:
            self._pause()
            self._seek(self.ctrl.total_steps)

    def _prev_toolpath(self):
        if self.ctrl is None:
            return
        self._pause()
        starts = self.ctrl.sim.starts()
        before = [s for s in starts if s < self.ctrl.step]
        self._seek(before[-1] if before else 0)

    def _next_toolpath(self):
        if self.ctrl is None:
            return
        self._pause()
        after = [s for s in self.ctrl.sim.starts() if s > self.ctrl.step]
        self._seek(after[0] if after else self.ctrl.total_steps)

    def _on_slider(self, v):
        if self._updating or self.ctrl is None:
            return
        self._pause()
        self._seek(v)

    def _on_speed(self, _i):
        if self.ctrl is not None:
            self.ctrl.speed = self.speed.currentData()

    def _toggle_play(self):
        c = self.ctrl
        if c is None or c.total_steps == 0:
            return
        if c.playing:
            self._pause()
            return
        if c.step >= c.total_steps:
            c.restart()
            self._refresh_view(full=True)
        c.playing = True
        self._last_tick = time.monotonic()
        self.timer.start()
        self._refresh_view()

    def _pause(self):
        if self.ctrl is not None:
            self.ctrl.playing = False
        self.timer.stop()

    def _tick(self):
        c = self.ctrl
        now = time.monotonic()
        dt = min(now - (self._last_tick or now), 0.25)
        self._last_tick = now
        if c is None:
            self.timer.stop()
            return
        if c.advance_time(dt):
            self._refresh_view()
        if not c.playing:
            self.timer.stop()
            self._refresh_view()

    def _save_settings(self):
        simmod.save_settings(self.rapid.value(), self.change.value(), self.spin.value())

    def _on_estimate_settings(self):
        if self.ctrl is None:
            return
        self._save_settings()
        sim = self.ctrl.sim
        sim.rapid, sim.tool_change_s, sim.spinup_s = self.rapid.value(), self.change.value(), self.spin.value()
        self.ctrl._refresh()
        self._refresh_times()
        self._refresh_view()

    def _open_freecad_sim(self):
        import commands.simulate as cs
        self.shutdown()
        cs.launch_freecad_simulator(self.job)

    # -- lifetime ------------------------------------------------------------------------------------
    def shutdown(self):
        self.timer.stop()
        if self.ctrl is not None:
            self.ctrl.playing = False
        self.overlay.detach()
        self._hide_job_stock(False)


class SimDock(QtGui.QDockWidget):
    def __init__(self, parent):
        super().__init__("Simulate", parent)
        self.setObjectName(DOCK_NAME)
        scroll = QtGui.QScrollArea()
        scroll.setWidgetResizable(True)
        self.panel = SimulatePanel()
        scroll.setWidget(self.panel)
        self.setWidget(scroll)

    def closeEvent(self, ev):
        self.panel.shutdown()
        super().closeEvent(ev)

    def hideEvent(self, ev):
        self.panel.shutdown()
        super().hideEvent(ev)


def get_dock(create=True):
    global _panel
    mw = Gui.getMainWindow()
    dock = mw.findChild(QtGui.QDockWidget, DOCK_NAME)
    if dock is None and create:
        dock = SimDock(mw)
        _panel = dock.panel
        mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, dock)
    return dock


def open_panel():
    dock = get_dock(True)
    dock.show()
    dock.raise_()
    dock.panel.rebuild()
    return dock.panel
