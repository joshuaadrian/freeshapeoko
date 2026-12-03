"""Draw / Edit toolbars (Carbide Create 'Design' tab style).

Draw: Rectangle (corner type + size), Circle, Ellipse, Polygon, Star, Polyline (Curve), Arc, plus Sketch (new
XY sketch in Sketcher edit mode) and Edit shape. Each draw tool opens a side panel (task panel) with exact,
unit-aware values and a live preview in the 3D view; you can also click-drag (or click, click) on the stock
in Top view to place it. The shape is a constrained Sketcher sketch at Z = 0 (stock top) and ends up
selected, ready for the toolpath wizards.

Edit: Move, Rotate, Mirror, Align, Offset, Array, Join, Boolean (union / subtract / intersect), Weld,
Round / Chamfer Corners, Edit Nodes.

The geometry lives in drawing.py (headless, tested); the view hook-up is pivy (Coin) and falls back to the
panel alone if it is not available.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import math
import sys
import time

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import draw_input  # noqa: F401
import drawing
from draw_input import Gesture, params_from_gesture, ray_plane, _snap
from commands.advanced_wizards import WizardDialog, _icon
from units_manager import get_units_manager

PREVIEW_Z = 0.05          # a hair above the stock top so the preview never z-fights with it


# ---------------------------------------------------------------------------------------------
# Screen -> stock-top plane
# ---------------------------------------------------------------------------------------------

GUIDE_PX = 8          # clicks within this many pixels of a guide line snap onto it


def screen_to_plane(view, xy, z=0.0):
    """(x, y) pixel position in `view` -> point on the plane Z = z (works for ortho and perspective)."""
    p = view.getPoint(int(xy[0]), int(xy[1]))
    cam = view.getCameraNode()
    try:
        from pivy import coin
        ortho = cam.isOfType(coin.SoOrthographicCamera.getClassTypeId())
    except Exception:
        ortho = True
    if ortho:
        d = view.getViewDirection()
        return ray_plane(App.Vector(p), App.Vector(d), z)
    pos = cam.position.getValue().getValue()
    o = App.Vector(pos[0], pos[1], pos[2])
    return ray_plane(o, App.Vector(p) - o, z)


# ---------------------------------------------------------------------------------------------
# View hook-up (pivy)
# ---------------------------------------------------------------------------------------------

class ViewPreview:
    """Live outline in the 3D view (a Coin line set, unpickable)."""

    def __init__(self, view):
        from pivy import coin
        self.coin = coin
        self.view = view
        self.sg = view.getSceneGraph()
        self.sep = coin.SoSeparator()
        pick = coin.SoPickStyle()
        pick.style = coin.SoPickStyle.UNPICKABLE
        color = coin.SoBaseColor()
        color.rgb = (0.1, 0.55, 1.0)
        style = coin.SoDrawStyle()
        style.lineWidth = 2.0
        self.coords = coin.SoCoordinate3()
        self.lines = coin.SoLineSet()
        for n in (pick, color, style, self.coords, self.lines):
            self.sep.addChild(n)
        self.sg.addChild(self.sep)

    def set(self, polylines):
        pts, counts = [], []
        for pl in polylines:
            if len(pl) < 2:
                continue
            counts.append(len(pl))
            pts.extend((q[0], q[1], PREVIEW_Z) for q in pl)
        self.coords.point.setValues(0, len(pts), pts)
        self.lines.numVertices.setValues(0, len(counts), counts)

    def clear(self):
        self.coords.point.setNum(0)
        self.lines.numVertices.setNum(0)

    def remove(self):
        try:
            self.sg.removeChild(self.sep)
        except Exception:
            pass


# The handle returned by addEventCallbackPivy — not the Python function — must be passed
# back to removeEventCallbackPivy (same pattern as Draft and CAM). Passing the function
# fails silently, the hook stays on the view, and after the panel is closed every mouse
# move calls into deleted Qt widgets, which Coin then prints as a bare <class 'RuntimeError'>.
_active_hook = None


def _stop_active_hook():
    """Remove any draw-tool view hook still attached to the 3D view."""
    global _active_hook
    hook = _active_hook
    _active_hook = None
    if hook is not None:
        hook.stop()


class ViewHook:
    """Routes mouse / key events of the 3D view to a Gesture while a draw panel is open."""

    def __init__(self, view, gesture, on_key):
        from pivy import coin
        self.coin = coin
        self.view = view
        self.gesture = gesture
        self.on_key = on_key
        self.cbs = []
        self._alive = False
        self._last_click = (0.0, None)

    def start(self):
        _stop_active_hook()
        self._alive = True
        c = self.coin
        for cls, fn in ((c.SoMouseButtonEvent, self._button), (c.SoLocation2Event, self._motion),
                        (c.SoKeyboardEvent, self._key)):
            t = cls.getClassTypeId()
            # Keep the handle addEventCallbackPivy returns; removeEventCallbackPivy needs it.
            handle = self.view.addEventCallbackPivy(t, fn)
            self.cbs.append((t, handle))
        global _active_hook
        _active_hook = self

    def stop(self):
        global _active_hook
        self._alive = False
        if _active_hook is self:
            _active_hook = None
        view, cbs = self.view, self.cbs
        self.cbs = []
        if view is None:
            return
        for t, handle in cbs:
            try:
                view.removeEventCallbackPivy(t, handle)
            except Exception:
                pass

    def _guard(self, fn, cb):
        if not self._alive:
            return
        try:
            fn(cb)
        except Exception as e:
            import traceback
            App.Console.PrintError("FreeShapeoko: draw view hook: %s\n%s\n" % (e, traceback.format_exc()))

    def _point(self, ev):
        xy = ev.getPosition().getValue()
        try:
            pt = screen_to_plane(self.view, xy)
        except Exception:
            pt = None
        if pt is not None:
            try:                                   # clicks near a guide line land on it
                import guides
                b = screen_to_plane(self.view, (xy[0] + 1, xy[1]))
                tol = max((pt - b).Length * GUIDE_PX, 0.05)
                x, y, hit = guides.snap_point(App.ActiveDocument, pt.x, pt.y, tol)
                if hit:
                    pt = App.Vector(x, y, pt.z)
            except Exception:
                pass
        return pt, (xy[0], xy[1])

    def _button(self, cb):
        self._guard(self._button_inner, cb)

    def _button_inner(self, cb):
        c = self.coin
        ev = cb.getEvent()
        if ev.getButton() != c.SoMouseButtonEvent.BUTTON1 or ev.wasCtrlDown() or ev.wasAltDown():
            return
        pt, xy = self._point(ev)
        if pt is None:
            return
        cb.setHandled()
        if ev.getState() == c.SoButtonEvent.DOWN:
            now = time.time()
            last_t, last_xy = self._last_click
            self._last_click = (now, xy)
            if (self.gesture.mode == "multi" and last_xy is not None and now - last_t < 0.35 and
                    math.hypot(xy[0] - last_xy[0], xy[1] - last_xy[1]) < 5):
                self.gesture.undo_point()        # the first click of the double-click already added it
                self.gesture.finish(False)
                return
            self.gesture.press(pt, xy)
        elif ev.getState() == c.SoButtonEvent.UP:
            self.gesture.release(pt, xy)

    def _motion(self, cb):
        self._guard(self._motion_inner, cb)

    def _motion_inner(self, cb):
        pt, xy = self._point(cb.getEvent())
        if pt is not None:
            self.gesture.move(pt, xy)

    def _key(self, cb):
        self._guard(self._key_inner, cb)

    def _key_inner(self, cb):
        c = self.coin
        ev = cb.getEvent()
        if ev.getState() != c.SoButtonEvent.DOWN:
            return
        key = ev.getKey()
        names = {c.SoKeyboardEvent.ESCAPE: "escape", c.SoKeyboardEvent.RETURN: "enter",
                 c.SoKeyboardEvent.PAD_ENTER: "enter", c.SoKeyboardEvent.BACKSPACE: "backspace"}
        if key in names:
            cb.setHandled()
            self.on_key(names[key])


# ---------------------------------------------------------------------------------------------
# Side panel
# ---------------------------------------------------------------------------------------------

FIELDS = {
    "rect": [("anchor", "combo", "Position:", drawing.ANCHORS), ("x", "len", "X:"), ("y", "len", "Y:"),
             ("w", "len", "Width:"), ("h", "len", "Height:"),
             ("corner", "combo", "Corners:", drawing.CORNERS), ("radius", "len", "Corner size:")],
    "circle": [("cx", "len", "Center X:"), ("cy", "len", "Center Y:"), ("r", "len", "Radius:"),
               ("d", "len", "Diameter:")],
    "ellipse": [("cx", "len", "Center X:"), ("cy", "len", "Center Y:"), ("rx", "len", "Radius X:"),
                ("ry", "len", "Radius Y:")],
    "polygon": [("cx", "len", "Center X:"), ("cy", "len", "Center Y:"), ("r", "len", "Radius (to corners):"),
                ("sides", "int", "Sides:"), ("rotation", "angle", "Rotation:")],
    "star": [("cx", "len", "Center X:"), ("cy", "len", "Center Y:"), ("r", "len", "Outer radius:"),
             ("ratio", "pct", "Inner radius:"), ("points", "int", "Points:"), ("rotation", "angle", "Rotation:")],
    "arc": [("cx", "len", "Center X:"), ("cy", "len", "Center Y:"), ("r", "len", "Radius:"),
            ("a0", "angle", "Start angle:"), ("a1", "angle", "End angle:")],
    "polyline": [],
}
HINTS = {
    "rect": "Click and drag on the stock, or click twice, to place it. Type exact values and press Create.",
    "circle": "Click the centre, drag out the radius. Type exact values and press Create.",
    "ellipse": "Click the centre, drag to a corner of its bounding box.",
    "polygon": "Click the centre, drag to a corner (sets size and rotation).",
    "star": "Click the centre, drag to an outer point (sets size and rotation).",
    "polyline": "Click each point; double-click, Enter or the Create button finishes. Click the first point to close "
                "it. Backspace removes the last point. Esc cancels.",
    "arc": "Click the start, the end, then a point on the arc. Or type centre, radius and angles (counter-clockwise).",
}
DRAG_KINDS = ("rect", "circle", "ellipse", "polygon", "star")


class DrawPanel:
    """Task panel: exact values + live preview + click-drag placement for one shape kind."""

    def __init__(self, kind, job=None, doc=None, view=None, hook=True):
        self.kind = kind
        self.job = job
        self.doc = doc or App.ActiveDocument
        self.um = get_units_manager()
        self.params = drawing.default_params(kind, job)
        self.controls = {}
        self.created = []
        self.view = view
        self.preview = None
        self.hook = None
        self._redraw_pending = False
        self._anchor_prev = self.params.get("anchor")
        self._block = False
        self.form = QtGui.QWidget()
        self.form.setWindowTitle("Draw " + drawing.LABELS[kind])
        self._build()
        mode = "drag2" if kind in DRAG_KINDS else ("arc3" if kind == "arc" else "multi")
        stock = drawing.stock_box(job)[2:] if job is not None else (100.0, 100.0)
        self.gesture = Gesture(mode, self._gesture_update, self._gesture_finish,
                               close_tol=max(min(stock) * 0.01, 0.5))
        self._refresh()
        if self.view is not None and hook:
            self._attach_view()

    # -- UI -------------------------------------------------------------------------------
    def _spin(self, typ, key):
        um = self.um
        if typ == "len":
            s = QtGui.QDoubleSpinBox()
            s.setDecimals(um.get_decimal_places())
            s.setSuffix(um.get_unit_label())
            s.setRange(um.mm_to_display(-100000.0), um.mm_to_display(100000.0))
        elif typ == "angle":
            s = QtGui.QDoubleSpinBox()
            s.setDecimals(1)
            s.setSuffix(" \u00b0")
            s.setRange(-360.0, 720.0)
        elif typ == "pct":
            s = QtGui.QDoubleSpinBox()
            s.setDecimals(0)
            s.setSuffix(" % of outer")
            s.setRange(2.0, 99.0)
        else:
            s = QtGui.QSpinBox()
            s.setRange(3, 200) if key in ("sides", "points") else s.setRange(1, 1000)
        s.setKeyboardTracking(False)
        s.setMinimumWidth(110)
        return s

    def _build(self):
        lay = QtGui.QVBoxLayout(self.form)
        hint = QtGui.QLabel(HINTS[self.kind])
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.formlay = QtGui.QFormLayout()
        lay.addLayout(self.formlay)
        for spec in FIELDS[self.kind]:
            key, typ, label = spec[0], spec[1], spec[2]
            if typ == "combo":
                w = QtGui.QComboBox()
                for text, val in spec[3]:
                    w.addItem(text, val)
                w.currentIndexChanged.connect(lambda _i, k=key: self._edited(k))
            else:
                w = self._spin(typ, key)
                w.valueChanged.connect(lambda _v, k=key: self._edited(k))
            self.formlay.addRow(label, w)
            self.controls[key] = (typ, w)
        if self.kind == "polyline":
            self._build_polyline()
        self.live = QtGui.QCheckBox("Create the shape when I release the mouse")
        self.live.setChecked(True)
        self.live.setToolTip("Off: dragging only fills the values; press Create to add it.")
        if self.kind in DRAG_KINDS:
            lay.addWidget(self.live)
        self.create_btn = QtGui.QPushButton("Create")
        self.create_btn.setToolTip("Add the shape shown in the preview (Enter in the 3D view does the same)")
        self.create_btn.clicked.connect(self.create_now)
        lay.addWidget(self.create_btn)
        self.cursor_label = QtGui.QLabel("")
        self.cursor_label.setStyleSheet("QLabel { color: #666; }")
        self.status = QtGui.QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.cursor_label)
        lay.addWidget(self.status)
        lay.addStretch(1)
        self._write(self.params)
        self._sync_rows()

    def _build_polyline(self):
        self.points_list = QtGui.QListWidget()
        self.points_list.setMaximumHeight(110)
        self.formlay.addRow("Points:", self.points_list)
        self.closed_box = QtGui.QCheckBox("Closed shape")
        self.closed_box.toggled.connect(lambda _c: self._edited("closed"))
        self.formlay.addRow(self.closed_box)
        self.px = self._spin("len", "px")
        self.py = self._spin("len", "py")
        self.formlay.addRow("Next point X:", self.px)
        self.formlay.addRow("Next point Y:", self.py)
        row = QtGui.QWidget()
        h = QtGui.QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        add = QtGui.QPushButton("Add point")
        add.clicked.connect(self._add_typed_point)
        rem = QtGui.QPushButton("Remove last")
        rem.clicked.connect(lambda: self.key_pressed("backspace"))
        h.addWidget(add)
        h.addWidget(rem)
        self.formlay.addRow(row)
        self.params["points"] = []

    def _sync_rows(self):
        if "radius" in self.controls:
            show = self._get("corner") != "square"
            for w in (self.controls["radius"][1],):
                lab = self.formlay.labelForField(w)
                w.setVisible(show)
                if lab is not None:
                    lab.setVisible(show)

    # -- values ---------------------------------------------------------------------------
    def _get(self, key):
        typ, w = self.controls[key]
        if typ == "combo":
            return w.currentData()
        v = w.value()
        if typ == "len":
            return self.um.display_to_mm(v)
        if typ == "pct":
            return v / 100.0
        return v

    def _set(self, key, value):
        typ, w = self.controls[key]
        if typ == "combo":
            for i in range(w.count()):
                if w.itemData(i) == value:
                    w.setCurrentIndex(i)
            return
        if typ == "len":
            value = self.um.mm_to_display(value)
        elif typ == "pct":
            value = value * 100.0
        w.setValue(value)

    def _write(self, params):
        self._block = True
        try:
            for key in self.controls:
                src = "r" if key == "d" else key
                if src in params:
                    val = params[src] * 2.0 if key == "d" else params[src]
                    self._set(key, val)
            if self.kind == "polyline":
                if "closed" in params:
                    self.closed_box.setChecked(bool(params["closed"]))
                if "points" in params:
                    self.points_list.clear()
                    for x, y in params["points"]:
                        self.points_list.addItem("%s, %s" % (self._fmt(x), self._fmt(y)))
        finally:
            self._block = False
        self.params = dict(self.params, **params)

    def _read(self):
        p = dict(self.params)
        for key in self.controls:
            if key == "d":
                continue
            p[key] = self._get(key)
        if self.kind == "polyline":
            p["closed"] = self.closed_box.isChecked()
        return p

    def _edited(self, key):
        if self._block:
            return
        self._block = True
        try:
            if key == "anchor" and self.kind == "rect":
                # keep the rectangle where it is: recompute X / Y for the new anchor point
                old = dict(self.params, anchor=self._anchor_prev)
                cx0, cy0 = drawing.rect_corner(old)
                nx, ny = drawing.anchor_point_of_box(self._get("anchor"), cx0, cy0, self._get("w"), self._get("h"))
                self._set("x", nx)
                self._set("y", ny)
                self._anchor_prev = self._get("anchor")
            if self.kind == "circle":
                if key == "d":
                    self._set("r", self._get("d") / 2.0)
                elif key == "r":
                    self._set("d", self._get("r") * 2.0)
        finally:
            self._block = False
        self.params = self._read()
        self._sync_rows()
        self._refresh()

    def _sync_points(self):
        """The gesture's points are the single source of truth for a polyline in progress."""
        pts = [(_snap(q.x), _snap(q.y)) for q in self.gesture.points]
        self.params["points"] = pts
        self._write({"points": pts})

    def _add_typed_point(self):
        self.gesture.points.append(App.Vector(self.um.display_to_mm(self.px.value()),
                                              self.um.display_to_mm(self.py.value()), 0))
        self._sync_points()
        self._refresh()

    # -- preview --------------------------------------------------------------------------
    def current_polylines(self, cursor=None):
        p = self.params
        if self.kind == "polyline":
            pts = list(p.get("points", []))
            if cursor is not None:
                pts = pts + [(cursor.x, cursor.y)]
            if len(pts) < 2:
                return []
            closed = bool(p.get("closed")) and len(pts) >= 3
            q = [pts[i:i + 2] for i in range(len(pts) - 1)]
            if closed:
                q.append([pts[-1], pts[0]])
            return q
        return drawing.preview_polylines(self.kind, p)

    def _refresh(self, cursor=None):
        try:
            lines = self.current_polylines(cursor)
            self.status.setText("")
            self.status.setStyleSheet("")
        except Exception as e:
            lines = []
            self.status.setText(str(e))
            self.status.setStyleSheet("QLabel { color: #b00020; }")
        self.last_preview = lines
        if self.preview is not None:
            self.preview.set(lines)
            # Do not call view.redraw() from inside a Coin event callback (it re-enters the
            # scene graph). Queue a single redraw for the next Qt turn instead.
            self._schedule_redraw()

    def _schedule_redraw(self):
        if self._redraw_pending or self.view is None:
            return
        self._redraw_pending = True

        def _do():
            self._redraw_pending = False
            if self.preview is None or self.view is None:
                return
            try:
                self.view.redraw()
            except Exception:
                pass

        QtCore.QTimer.singleShot(0, _do)

    # -- gestures -------------------------------------------------------------------------
    def _gesture_update(self, pts, cursor, final):
        self.cursor_label.setText("X %s  Y %s" % (self._fmt(cursor.x), self._fmt(cursor.y)))
        base = self._read() if self.kind != "polyline" else dict(self.params)
        if self.kind == "polyline":
            self._sync_points()
            self._refresh(cursor)
            return
        if self.kind == "arc" and len(pts) == 1:       # rubber band to the arc's end point
            self.last_preview = [[(pts[0].x, pts[0].y), (cursor.x, cursor.y)]]
            if self.preview is not None:
                self.preview.set(self.last_preview)
            return
        try:
            p = params_from_gesture(self.kind, base, pts, cursor)
        except ValueError:
            return
        self._write(p)
        self._anchor_prev = self.params.get("anchor")
        self._refresh()

    def _fmt(self, mm):
        return "%.*f%s" % (self.um.get_decimal_places(), self.um.mm_to_display(mm), self.um.get_unit_label())

    def _gesture_finish(self, pts, closed):
        if self.kind == "polyline":
            self.params["points"] = [(_snap(q.x), _snap(q.y)) for q in pts]
            self.params["closed"] = closed
            self._write({"points": self.params["points"], "closed": closed})
            self.create_now()
            self._sync_points()
            self._refresh()
            return
        base = self._read()
        try:
            p = params_from_gesture(self.kind, base, pts)
        except ValueError as e:
            self.status.setText(str(e))
            return
        self._write(p)
        self._anchor_prev = self.params.get("anchor")
        self._refresh()
        if self.kind == "arc" or self.live.isChecked():
            self.create_now()

    def key_pressed(self, name):
        if name == "escape":
            if self.gesture.cancel():
                if self.kind == "polyline":
                    self._sync_points()
                self._refresh()
            else:
                Gui.Control.closeDialog()
        elif name == "enter":
            if self.kind == "polyline" and len(self.gesture.points) >= 2:
                self.gesture.finish(self.closed_box.isChecked())
            else:
                self.create_now()
        elif name == "backspace" and self.kind == "polyline":
            if self.gesture.points:
                self.gesture.points.pop()
                self._sync_points()
                self._refresh()

    # -- create ---------------------------------------------------------------------------
    def create_now(self):
        """Create the shape from the current values. Returns it (or None after showing the error)."""
        if self.kind != "polyline":
            self.params = self._read()
        elif self.gesture.points:
            self.params["points"] = [(_snap(q.x), _snap(q.y)) for q in self.gesture.points]
        doc = self.doc
        try:
            doc.openTransaction("Draw " + drawing.LABELS[self.kind])
            sk = drawing.create(doc, self.kind, self.params)
            doc.commitTransaction()
        except Exception as e:
            try:
                doc.abortTransaction()
            except Exception:
                pass
            self.status.setText(str(e))
            self.status.setStyleSheet("QLabel { color: #b00020; }")
            return None
        self.created.append(sk)
        try:
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(sk)
        except Exception:
            pass
        self.status.setStyleSheet("")
        self.status.setText("Created %s - it is selected, so run a toolpath wizard next." % sk.Label)
        App.Console.PrintMessage("FreeShapeoko: drew %s\n" % sk.Label)
        self.gesture.reset()
        if self.kind == "polyline":
            self.params["points"] = []
        return sk

    # -- view -----------------------------------------------------------------------------
    def _attach_view(self):
        try:
            self.view.viewTop()
        except Exception:
            pass
        try:
            self.preview = ViewPreview(self.view)
            self.hook = ViewHook(self.view, self.gesture, self.key_pressed)
            self.hook.start()
            self._refresh()
        except Exception as e:
            App.Console.PrintWarning("FreeShapeoko: click placement unavailable (%s); use the panel values\n" % e)
            if self.hook is not None:
                self.hook.stop()
                self.hook = None
            if self.preview is not None:
                self.preview.remove()
                self.preview = None

    def _teardown(self):
        if self.hook is not None:
            self.hook.stop()
            self.hook = None
        else:
            _stop_active_hook()
        if self.preview is not None:
            self.preview.remove()
            self.preview = None
            try:
                self.view.redraw()
            except Exception:
                pass

    # -- TaskDialog API -------------------------------------------------------------------
    def getStandardButtons(self):
        try:
            return QtGui.QDialogButtonBox.StandardButton.Close.value
        except Exception:
            return int(QtGui.QDialogButtonBox.Close)

    def isAllowedAlterDocument(self):
        return True

    def isAllowedAlterView(self):
        return True

    def isAllowedAlterSelection(self):
        return True

    def accept(self):
        self._teardown()
        Gui.Control.closeDialog()
        return True

    def reject(self):
        self._teardown()
        Gui.Control.closeDialog()
        return True


def start_draw(kind, job=None, doc=None):
    """Open the side panel for `kind`. Returns the panel."""
    doc = doc or App.ActiveDocument
    if doc is None:
        QtGui.QMessageBox.information(None, "Draw", "Open or create a project first.")
        return None
    _stop_select_tool()
    if job is None:
        job = cam_ops.find_job(doc)
    if Gui.Control.activeDialog():
        Gui.Control.closeDialog()
    # closeDialog should tear the hook down; if a previous hook leaked, drop it now.
    _stop_active_hook()
    view = None
    try:
        view = Gui.activeView()
        if view is not None and not hasattr(view, "viewTop"):
            view = None
    except Exception:
        view = None
    panel = DrawPanel(kind, job, doc, view)
    Gui.Control.showDialog(panel)
    return panel


# ---------------------------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------------------------

def _active_doc():
    return App.ActiveDocument


def _stop_select_tool():
    """Choosing another tool turns the Select tool off."""
    try:
        import commands.select_tool as st
        st.stop_active()
    except Exception:
        pass


class _Cmd:
    menu = ""
    tip = ""
    icon = "FreeShapeoko.svg"

    def GetResources(self):
        return {"Pixmap": _icon(self.icon), "MenuText": self.menu, "ToolTip": self.tip}

    def IsActive(self):
        return _active_doc() is not None

    def Activated(self):
        _stop_select_tool()
        try:
            self.run()
        except Exception as e:
            import traceback
            App.Console.PrintError("%s: %s\n%s" % (self.menu, e, traceback.format_exc()))
            QtGui.QMessageBox.critical(None, self.menu, str(e))


class DrawShapeCommand(_Cmd):
    def __init__(self, kind, menu, tip, icon):
        self.kind, self.menu, self.tip, self.icon = kind, menu, tip, icon

    def run(self):
        start_draw(self.kind)


class SketchCommand(_Cmd):
    menu = "Sketch"
    tip = "New sketch on the stock top (XY plane) and open it in Sketcher to draw freely with constraints"
    icon = "DrawSketch.svg"

    def run(self):
        doc = _active_doc()
        doc.openTransaction("New sketch")
        sk = drawing.new_sketch(doc)
        doc.commitTransaction()
        try:
            Gui.activeView().viewTop()
        except Exception:
            pass
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(sk)
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        Gui.ActiveDocument.setEdit(sk.Name)


class EditShapeCommand(_Cmd):
    menu = "Edit Shape"
    tip = "Edit the selected shape: sketches open in Sketcher, offsets and arrays open their properties"
    icon = "EditShape.svg"

    def run(self):
        sel = Gui.Selection.getSelection()
        if not sel:
            QtGui.QMessageBox.information(None, self.menu, "Select a shape to edit first.")
            return
        o = sel[0]
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        if o.TypeId == "Sketcher::SketchObject":
            Gui.ActiveDocument.setEdit(o.Name)
        elif o.TypeId in ("Part::Offset2D", "Part::Mirroring") or hasattr(o, "ArrayType"):
            Gui.ActiveDocument.setEdit(o.Name)
        else:
            QtGui.QMessageBox.information(
                None, self.menu, "%s has no editable parameters. Use Move, Rotate, Offset or Boolean, or "
                "redraw it." % o.Label)


class EditDialog(WizardDialog):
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


class _EditCmd(_Cmd):
    min_sel = 1
    needs = "Select a shape (or several) first."

    def selection(self):
        objs = drawing.shape_objects(Gui.Selection.getSelection())
        if len(objs) < self.min_sel:
            QtGui.QMessageBox.information(None, self.menu, self.needs)
            return None
        return objs

    def dialog(self, intro):
        d = EditDialog(self.menu, intro, cam_ops.find_job())
        return d

    def run(self):
        objs = self.selection()
        if objs is None:
            return
        doc = objs[0].Document
        d = self.dialog_for(objs)
        if d is None:
            return
        d.finish()
        d.resize(380, 120)
        if not d.exec_():
            return
        doc.openTransaction(self.menu)
        try:
            res = self.apply(doc, objs, d)
            doc.commitTransaction()
        except Exception:
            doc.abortTransaction()
            raise
        sel_objs = res if res else objs
        Gui.Selection.clearSelection()
        for o in sel_objs:
            Gui.Selection.addSelection(o)


class MoveCommand(_EditCmd):
    menu = "Move..."
    tip = "Move the selected shapes by an exact distance"
    icon = "Move.svg"

    def dialog_for(self, objs):
        d = self.dialog("Moves the selected shapes by the distances below (positive X right, positive Y up).")
        d.add_len("dx", "Move X:", 0.0, "Distance to the right")
        d.add_len("dy", "Move Y:", 0.0, "Distance up")
        return d

    def apply(self, doc, objs, d):
        drawing.move(objs, d.v("dx"), d.v("dy"))
        return None


class RotateCommand(_EditCmd):
    menu = "Rotate..."
    tip = "Rotate the selected shapes around their centre (or a point you type)"
    icon = "Rotate.svg"

    def dialog_for(self, objs):
        bb = drawing.selection_box(objs)
        d = self.dialog("Rotates counter-clockwise (negative = clockwise) about the point below.")
        d.add_num("angle", "Angle:", 90.0, -360.0, 360.0, " \u00b0", 1)
        d.add_check("own", "Rotate about the centre of the selection", True)
        d.add_len("cx", "Centre X:", bb.Center.x)
        d.add_len("cy", "Centre Y:", bb.Center.y)
        return d

    def apply(self, doc, objs, d):
        c = None if d.v("own") else (d.v("cx"), d.v("cy"))
        import select_move
        select_move.rotate_objects(objs, d.v("angle"), c)       # toolpaths made from the shapes turn too
        return None


class MirrorCommand(_EditCmd):
    menu = "Mirror..."
    tip = "Add a mirrored copy of the selected shapes across a vertical or horizontal line"
    icon = "Mirror.svg"

    def dialog_for(self, objs):
        bb = drawing.selection_box(objs)
        d = self.dialog("Adds mirrored copies; the originals stay where they are.")
        d.add_combo("axis", "Mirror across:", [("Vertical line (flip left-right)", "vertical"),
                                               ("Horizontal line (flip top-bottom)", "horizontal")])
        d.add_len("pos", "Line position:", bb.XMax, "X of the vertical line / Y of the horizontal one")
        self._bb = bb

        def axis_changed(*_a):
            d.fields["pos"][1].setValue(d.um.mm_to_display(self._bb.XMax if d.v("axis") == "vertical"
                                                           else self._bb.YMax))

        d.fields["axis"][1].currentIndexChanged.connect(axis_changed)
        return d

    def apply(self, doc, objs, d):
        return drawing.mirror(doc, objs, d.v("axis"), d.v("pos"))


class AlignCommand(_EditCmd):
    menu = "Align..."
    tip = "Align the selected shapes to each other or to the stock"
    icon = "Align.svg"

    def dialog_for(self, objs):
        d = self.dialog("Aligns the edges or centres of the selected shapes.")
        d.add_combo("mode", "Align:", [("Left edges", "left"), ("Right edges", "right"), ("Top edges", "top"),
                                       ("Bottom edges", "bottom"), ("Centres horizontally", "hcenter"),
                                       ("Centres vertically", "vcenter")])
        d.add_combo("ref", "To:", [("First selected shape", "first"), ("The stock", "stock")])
        return d

    def apply(self, doc, objs, d):
        ref = None
        if d.v("ref") == "stock":
            job = cam_ops.find_job()
            if job is None:
                raise RuntimeError("There is no job (stock) to align to")
            ref = job.Stock.Shape.BoundBox
        drawing.align(objs, d.v("mode"), ref)
        return None


class OffsetCommand(_EditCmd):
    menu = "Offset..."
    tip = "Offset a shape inward or outward (parametric 2D offset)"
    icon = "Offset.svg"

    def dialog_for(self, objs):
        d = self.dialog("Creates an offset outline of the first selected shape. Open paths get an outline "
                        "around them.")
        d.add_len("dist", "Distance:", 2.0, "Offset distance", minimum=0.0)
        d.add_combo("dir", "Direction:", [("Outside", "out"), ("Inside", "in")])
        d.add_combo("corner", "Corners:", [("Round", "round"), ("Sharp", "sharp")])
        return d

    def apply(self, doc, objs, d):
        return [drawing.offset(doc, objs[0], d.v("dist"), d.v("dir") == "in", d.v("corner") == "sharp")]


class ArrayCommand(_EditCmd):
    menu = "Array..."
    tip = "Repeat the selected shape in a grid"
    icon = "Array.svg"

    def dialog_for(self, objs):
        bb = drawing.selection_box(objs)
        d = self.dialog("Repeats the first selected shape in a grid (columns along X, rows along Y).")
        d.add_num("nx", "Columns:", 3, 1, 500, "", 0)
        d.add_num("ny", "Rows:", 1, 1, 500, "", 0)
        d.add_len("dx", "Column spacing:", bb.XLength * 1.25, "Distance between copies along X (origin to origin)")
        d.add_len("dy", "Row spacing:", bb.YLength * 1.25, "Distance between rows along Y")
        return d

    def apply(self, doc, objs, d):
        return [drawing.array(doc, objs[0], int(d.v("nx")), int(d.v("ny")), d.v("dx"), d.v("dy"))]


class JoinCommand(_EditCmd):
    menu = "Join"
    tip = "Join selected lines, arcs and curves into continuous paths"
    icon = "Join.svg"

    def dialog_for(self, objs):
        d = self.dialog("Joins the selected paths end to end. Gaps up to the tolerance are closed with a line.")
        d.add_len("tol", "Gap tolerance:", 0.1, "Largest gap to close", minimum=0.0)
        return d

    def apply(self, doc, objs, d):
        return [drawing.join(doc, objs, d.v("tol"))]


class BooleanCommand(_EditCmd):
    menu = "Boolean..."
    tip = "Union, subtract or intersect closed shapes"
    icon = "Boolean.svg"
    min_sel = 2
    needs = "Select two or more closed shapes first."

    def dialog_for(self, objs):
        d = self.dialog("Combines the selected closed shapes into one. Subtract removes the others from the "
                        "first one you selected.")
        d.add_combo("op", "Operation:", [("Union (merge)", "union"), ("Subtract (first minus the rest)", "subtract"),
                                         ("Intersect (overlap only)", "intersect")])
        return d

    def apply(self, doc, objs, d):
        return [drawing.boolean(doc, objs, d.v("op"))]


class CornersCommand(_EditCmd):
    menu = "Round / Chamfer Corners..."
    tip = "Fillet (round) or chamfer the corners of the selected shapes (Carbide Create's Fillet tool)"
    icon = "FilletCorners.svg"

    def dialog_for(self, objs):
        d = self.dialog("Rounds or chamfers every corner where two straight lines meet. The result is an editable "
                        "sketch; the original shape is hidden.")
        d.add_combo("style", "Corner:", [("Round (fillet)", "round"), ("Chamfer (straight cut)", "chamfer")])
        d.add_len("size", "Radius / size:", 3.0, "Fillet radius, or how far the chamfer cuts back each side",
                  minimum=0.01)
        d.add_combo("which", "Corners:", [("All corners", "all"), ("Outside (convex) corners", "convex"),
                                          ("Inside (concave) corners", "concave")])
        return d

    def apply(self, doc, objs, d):
        import vector_edit
        out, done, skipped = vector_edit.round_corners(doc, objs, d.v("size"), d.v("style"), d.v("which"))
        msg = "FreeShapeoko: %d corner(s) changed" % done
        if skipped:
            msg += ", %d skipped (the size did not fit the side next to it)" % skipped
        App.Console.PrintMessage(msg + "\n")
        return out


class WeldCommand(_EditCmd):
    menu = "Weld"
    tip = "Merge overlapping closed shapes into one outline (Carbide Create's Weld)"
    icon = "Weld.svg"
    min_sel = 2
    needs = "Select two or more closed shapes to weld."

    def run(self):
        import vector_edit
        objs = self.selection()
        if objs is None:
            return
        doc = objs[0].Document
        doc.openTransaction(self.menu)
        try:
            feat = vector_edit.weld_objects(doc, objs)
            doc.commitTransaction()
        except Exception as e:
            doc.abortTransaction()
            QtGui.QMessageBox.information(None, self.menu, str(e))
            return
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(feat)
        return feat


class EditNodesCommand(_EditCmd):
    menu = "Edit Nodes"
    tip = "Drag the points of any shape: sketches open in Sketcher, other shapes (welds, booleans, imports) are " \
          "turned into an editable sketch first"
    icon = "EditNodes.svg"

    def run(self):
        import vector_edit
        objs = self.selection()
        if objs is None:
            return
        o = objs[0]
        doc = o.Document
        doc.openTransaction(self.menu)
        try:
            sk = vector_edit.edit_nodes(doc, o)
            doc.commitTransaction()
        except Exception as e:
            doc.abortTransaction()
            QtGui.QMessageBox.information(None, self.menu, str(e))
            return
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(sk)
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        Gui.ActiveDocument.setEdit(sk.Name)
        return sk


DRAW_COMMANDS = [
    ("FreeShapeoko_DrawRect", DrawShapeCommand("rect", "Rectangle...", "Draw a rectangle (square, rounded, chamfered "
                                               "or cove corners) with exact values or click-drag", "DrawRect.svg")),
    ("FreeShapeoko_DrawCircle", DrawShapeCommand("circle", "Circle...", "Draw a circle by centre and radius",
                                                 "DrawCircle.svg")),
    ("FreeShapeoko_DrawEllipse", DrawShapeCommand("ellipse", "Ellipse...", "Draw an ellipse", "DrawEllipse.svg")),
    ("FreeShapeoko_DrawPolygon", DrawShapeCommand("polygon", "Polygon...", "Draw a regular polygon (3 or more sides)",
                                                  "DrawPolygon.svg")),
    ("FreeShapeoko_DrawStar", DrawShapeCommand("star", "Star...", "Draw a star", "DrawStar.svg")),
    ("FreeShapeoko_DrawPolyline", DrawShapeCommand("polyline", "Polyline...", "Draw an open or closed path point by "
                                                   "point", "DrawPolyline.svg")),
    ("FreeShapeoko_DrawArc", DrawShapeCommand("arc", "Arc...", "Draw an arc by three points or centre, radius and "
                                              "angles", "DrawArc.svg")),
    ("FreeShapeoko_DrawSketch", SketchCommand()),
    ("FreeShapeoko_EditShape", EditShapeCommand()),
]
EDIT_COMMANDS = [
    ("FreeShapeoko_Move", MoveCommand()), ("FreeShapeoko_Rotate", RotateCommand()),
    ("FreeShapeoko_Mirror", MirrorCommand()), ("FreeShapeoko_Align", AlignCommand()),
    ("FreeShapeoko_Offset", OffsetCommand()), ("FreeShapeoko_Array", ArrayCommand()),
    ("FreeShapeoko_Join", JoinCommand()), ("FreeShapeoko_Boolean", BooleanCommand()),
    ("FreeShapeoko_Weld", WeldCommand()), ("FreeShapeoko_RoundCorners", CornersCommand()),
    ("FreeShapeoko_EditNodes", EditNodesCommand()),
]

for _name, _cmd in DRAW_COMMANDS + EDIT_COMMANDS:
    try:
        Gui.addCommand(_name, _cmd)
    except Exception as e:
        import traceback
        App.Console.PrintError(
            "FreeShapeoko: failed to register command %s: %s\n%s"
            % (_name, e, traceback.format_exc())
        )
