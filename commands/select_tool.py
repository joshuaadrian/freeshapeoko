"""Select tool (first button of the Draw toolbar): click a shape to select it, drag it to move it.

Works like Carbide Create's pointer: with the tool on, in the Top view, a click picks the drawn shape under
the cursor (sketches, text, Text on Path, traces, imported vectors; never the stock or toolpaths),
Shift / Cmd-click adds or removes shapes, a click on empty space clears the selection, and press-drag moves
the selected shapes with a live outline. A drag that starts on empty space draws a selection box: left to
right picks the shapes fully inside it (window), right to left the shapes it touches (crossing). While
dragging, shapes snap to other shapes' endpoints, midpoints and centres and to the stock, and to the grid
when grid snap is on (the Snap buttons next to Select). The release is one undoable "Move" and the
toolpaths that use the shapes recompute once. Arrow keys nudge the selection (Shift = 10x). Esc, or choosing
another tool, turns it off. The logic lives in select_move.py (headless, tested); this file is the Coin / Qt hook-up.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import sys

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

import cam_ops
import select_move
import snapping
from commands.advanced_wizards import _icon
from commands.draw_tools import ViewPreview, screen_to_plane
from units_manager import get_units_manager

CMD = "FreeShapeoko_Select"
PICK_PX = 6
_active = None            # the running SelectTool


def active_tool():
    return _active


def stop_active():
    """Turn the tool off if it is on (used by the other draw tools when they start)."""
    if _active is not None:
        _active.stop()


def nudge_step_mm():
    um = get_units_manager()
    try:
        return um.display_to_mm(1.0 / 16.0) if um.get_units() == um.IMPERIAL else 1.0
    except Exception:
        return 1.0


def _fmt(mm):
    um = get_units_manager()
    try:
        return "%.*f %s" % (um.get_decimal_places(), um.mm_to_display(mm), um.get_unit_label())
    except Exception:
        return "%.2f mm" % mm


def _set_action_checked(on):
    """Tick / untick the toolbar button and menu item without re-running the command."""
    try:
        mw = Gui.getMainWindow()
        for a in mw.findChildren(QtGui.QAction):
            if a.objectName() == CMD and a.isCheckable() and a.isChecked() != on:
                blocked = a.blockSignals(True)
                a.setChecked(on)
                a.blockSignals(blocked)
    except Exception:
        pass


class DesignGate:
    """While the Select tool is on, FreeCAD's own click-select may not pick the stock, the job or a toolpath."""

    def __init__(self, doc):
        self.doc = doc

    def allow(self, doc, obj, sub, context=None):
        try:
            return select_move.is_design_object(obj, cam_ops.find_job(self.doc))
        except Exception:
            return False


class SelectHook:
    """Mouse / key events of the 3D view -> SelectController.

    Every press / release is marked handled so FreeCAD's own click-select does not run after us
    and replace the picked shape with the Job (the stock's top face sits under the click).
    The wanted selection is also re-applied after the event, and once more on a 0 ms timer,
    in case a later callback still changes it.
    """

    def __init__(self, view, tool):
        from pivy import coin
        self.coin = coin
        self.view = view
        self.tool = tool
        self.cbs = []
        self._alive = False

    def start(self):
        c = self.coin
        self._alive = True
        for cls, fn in ((c.SoMouseButtonEvent, self._button), (c.SoLocation2Event, self._motion),
                        (c.SoKeyboardEvent, self._key)):
            t = cls.getClassTypeId()
            # removeEventCallbackPivy needs the handle addEventCallbackPivy returns, not the function;
            # passing the function leaves the hook on the view (see draw_tools.ViewHook)
            handle = self.view.addEventCallbackPivy(t, fn)
            self.cbs.append((t, handle))

    def stop(self):
        self._alive = False
        cbs, self.cbs = self.cbs, []
        for t, handle in cbs:
            try:
                self.view.removeEventCallbackPivy(t, handle)
            except Exception:
                pass

    def _point(self, ev):
        xy = ev.getPosition().getValue()
        try:
            pt = screen_to_plane(self.view, xy)
        except Exception:
            pt = None
        return pt, (xy[0], xy[1])

    def _button(self, cb):
        if not self._alive:
            return
        c = self.coin
        ev = cb.getEvent()
        if ev.getButton() != c.SoMouseButtonEvent.BUTTON1 or ev.wasAltDown():
            return
        pt, xy = self._point(ev)
        if pt is None:
            return
        cb.setHandled()
        if ev.getState() == c.SoButtonEvent.DOWN:
            self.tool.press(pt, xy, bool(ev.wasShiftDown() or ev.wasCtrlDown()))
        elif ev.getState() == c.SoButtonEvent.UP:
            self.tool.release(pt, xy)
        self.tool.apply_wanted()
        self.tool.schedule_apply_wanted()

    def _motion(self, cb):
        if not self._alive or not self.tool.ctl.armed:
            return
        pt, xy = self._point(cb.getEvent())
        if pt is not None:
            cb.setHandled()
            self.tool.move(pt, xy)

    def _key(self, cb):
        if not self._alive:
            return
        c = self.coin
        ev = cb.getEvent()
        if ev.getState() != c.SoButtonEvent.DOWN:
            return
        K = c.SoKeyboardEvent
        key = ev.getKey()
        arrows = {K.LEFT_ARROW: (-1, 0), K.RIGHT_ARROW: (1, 0), K.UP_ARROW: (0, 1), K.DOWN_ARROW: (0, -1)}
        if key == K.ESCAPE:
            cb.setHandled()
            self.tool.escape()
        elif key in arrows:
            cb.setHandled()
            self.tool.nudge(*arrows[key], big=bool(ev.wasShiftDown()))


class _SelObserver:
    """Puts the picked shapes back if FreeCAD's own click-select overwrites them (typically with the Job)."""

    def __init__(self, tool):
        self.tool = tool

    def addSelection(self, *a):
        self.tool.on_foreign_selection()

    def setSelection(self, *a):
        self.tool.on_foreign_selection()

    def clearSelection(self, *a):
        self.tool.on_foreign_selection()


class SelectTool:
    def __init__(self, view, doc):
        self.view = view
        self.doc = doc
        self.preview = None
        self.hook = None
        self._wanted = []
        self._applying = False
        self._observer = None
        self._gate = None
        self._apply_timer = None
        self.ctl = select_move.SelectController(
            doc, self._objects, self._selection, self._set_selection, tol=self._tol,
            on_preview=self._on_preview, on_status=self._status, on_moved=self._moved, fmt=_fmt,
            snapper=self._make_snapper)

    # -- controller callbacks ----------------------------------------------------------------
    def _make_snapper(self, moving, others):
        import guides
        cfg = snapping.settings()
        lines = guides.guides(self.doc)
        if not cfg["grid"] and not cfg["objects"] and not lines:
            return None
        return snapping.Snapper(moving, others, cam_ops.find_job(self.doc), grid=cfg["grid"],
                                grid_mm=cfg["grid_mm"], objects=cfg["objects"], guides=lines)

    def _objects(self):
        return select_move.design_objects(self.doc, cam_ops.find_job(self.doc))

    def _selection(self):
        return list(Gui.Selection.getSelection(self.doc.Name))

    def _set_selection(self, objs):
        self._wanted = list(objs)
        self.apply_wanted()

    def apply_wanted(self):
        """Force the 3D selection to the shapes the tool last picked (drops a late Job pick)."""
        if self._applying:
            return
        self._applying = True
        try:
            Gui.Selection.clearSelection()
            for o in self._wanted:
                try:
                    if o is not None:
                        Gui.Selection.addSelection(o)
                except Exception:
                    pass
        finally:
            self._applying = False

    def schedule_apply_wanted(self):
        """Re-apply after FreeCAD finishes its own click-select (it may run after our Coin callback)."""
        try:
            if self._apply_timer is None:
                self._apply_timer = QtCore.QTimer()
                self._apply_timer.setSingleShot(True)
                self._apply_timer.timeout.connect(self.apply_wanted)
            self._apply_timer.start(0)
        except Exception:
            pass

    def on_foreign_selection(self):
        if self._applying:
            return
        job = cam_ops.find_job(self.doc)
        current = list(Gui.Selection.getSelection(self.doc.Name))
        extras = [o for o in current if not select_move.is_design_object(o, job)]
        # During a click, or when the Job / stock sneaks in, put our pick back. An empty
        # clear that FreeCAD does just before selecting the Job is ignored here; the 0 ms
        # timer restores it. A non-empty design selection from the tree is followed.
        if extras or (self.ctl.armed and [o.Name for o in current] != [o.Name for o in self._wanted]):
            self.apply_wanted()
            return
        if current and not self.ctl.armed:
            self._wanted = list(current)

    # -- preview / status --------------------------------------------------------------------
    def _tol(self, xy):
        try:
            a = screen_to_plane(self.view, xy)
            b = screen_to_plane(self.view, (xy[0] + 1, xy[1]))
            per_px = (a - b).Length
        except Exception:
            per_px = 0.2
        return max(per_px * PICK_PX, 0.05)

    def _on_preview(self, lines, dx, dy):
        if self.preview is None:
            return
        if lines is None:
            self.preview.clear()
        else:
            self.preview.set(lines)
        try:
            self.view.redraw()
        except Exception:
            pass

    def _status(self, text):
        try:
            Gui.getMainWindow().statusBar().showMessage(text, 0 if text else 1)
        except Exception:
            pass

    def _moved(self, objs, dx, dy):
        try:
            self.view.redraw()
        except Exception:
            pass

    # -- events (also called directly by tests) ----------------------------------------------
    def press(self, pt, xy, additive=False):
        return self.ctl.press(pt, xy, additive)

    def move(self, pt, xy):
        self.ctl.move(pt, xy)

    def release(self, pt, xy):
        return self.ctl.release(pt, xy)

    def nudge(self, sx, sy, big=False):
        step = nudge_step_mm() * (10.0 if big else 1.0)
        return self.ctl.nudge(sx * step, sy * step)

    def escape(self):
        if not self.ctl.cancel():
            self.stop()

    # -- life cycle -------------------------------------------------------------------------
    def start(self):
        try:
            self.view.viewTop()
        except Exception:
            pass
        try:
            self.preview = ViewPreview(self.view)
            self.hook = SelectHook(self.view, self)
            self.hook.start()
        except Exception as e:
            App.Console.PrintWarning("FreeShapeoko: Select tool unavailable (%s)\n" % e)
            self.stop()
            return False
        self._gate = DesignGate(self.doc)
        try:
            Gui.Selection.addSelectionGate(self._gate)
        except Exception:
            self._gate = None
        self._observer = _SelObserver(self)
        try:
            Gui.Selection.addObserver(self._observer)
        except Exception:
            self._observer = None
        self._wanted = [o for o in self._selection()
                        if select_move.is_design_object(o, cam_ops.find_job(self.doc))]
        self._status("Select: click a shape, drag to move it, drag on empty space to box-select. "
                     "Shift-click adds, arrow keys nudge, Esc exits.")
        return True

    def stop(self):
        global _active
        if self._apply_timer is not None:
            try:
                self._apply_timer.stop()
            except Exception:
                pass
            self._apply_timer = None
        if self._observer is not None:
            try:
                Gui.Selection.removeObserver(self._observer)
            except Exception:
                pass
            self._observer = None
        if self._gate is not None:
            try:
                Gui.Selection.removeSelectionGate()
            except Exception:
                pass
            self._gate = None
        if self.hook is not None:
            self.hook.stop()
            self.hook = None
        if self.preview is not None:
            self.preview.remove()
            self.preview = None
            try:
                self.view.redraw()
            except Exception:
                pass
        self.ctl.cancel()
        self._status("")
        if _active is self:
            _active = None
        _set_action_checked(False)


def start_select(doc=None, view=None):
    """Turn the Select tool on (replacing a running one). Returns the tool or None."""
    global _active
    doc = doc or App.ActiveDocument
    if doc is None:
        return None
    if view is None:
        try:
            view = Gui.activeView()
            if view is not None and not hasattr(view, "viewTop"):
                view = None
        except Exception:
            view = None
    if view is None:
        return None
    stop_active()
    try:
        # a draw panel closed from here does not run its own teardown: drop its view hook first,
        # or every later mouse move calls into the deleted panel (bare <class 'RuntimeError'> lines)
        from commands import draw_tools
        draw_tools._stop_active_hook()
    except Exception:
        pass
    if Gui.Control.activeDialog():
        Gui.Control.closeDialog()
    tool = SelectTool(view, doc)
    if not tool.start():
        return None
    _active = tool
    _set_action_checked(True)
    return tool


class SelectCommand:
    menu = "Select"
    tip = ("Select and move shapes: click a shape to select it, drag it to a new position, drag on empty "
           "space to box-select (left to right: inside, right to left: touching). Shift-click adds, "
           "arrow keys nudge, Esc turns the tool off")

    def GetResources(self):
        return {"Pixmap": _icon("Select.svg"), "MenuText": self.menu, "ToolTip": self.tip,
                "Checkable": True}

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self, checked=None):
        on = (active_tool() is None) if checked is None else bool(checked)
        try:
            if on:
                if start_select() is None:
                    _set_action_checked(False)
                    QtGui.QMessageBox.information(None, self.menu, "Open a 3D view of your project first.")
            else:
                stop_active()
        except Exception as e:
            import traceback
            App.Console.PrintError("Select: %s\n%s" % (e, traceback.format_exc()))
            _set_action_checked(False)


Gui.addCommand(CMD, SelectCommand())
