"""Materials & Feeds: the material library editor. Built-in materials (data/materials.json) are shown read-only;
add your own materials (based on a built-in, with a feed scale and per-bit feeds and speeds), or override a
built-in's numbers. Custom materials are saved in the user config (feeds_speeds.user_materials_path()) and are
offered in New Project and used by every wizard. Also the per-tool feeds editor used by Tools & Sharing.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import copy
import sys

import FreeCAD as App  # noqa: F401
import FreeCADGui as Gui
from PySide import QtGui, QtCore

import freeshapeoko_path
if freeshapeoko_path.mod_path() not in sys.path:
    sys.path.insert(0, freeshapeoko_path.mod_path())

import feeds_speeds
from units_manager import get_units_manager

ANY = "*"


class FeedsTable(QtGui.QTableWidget):
    """Rows of (key, rpm, feed, plunge, depth per pass, stepover %) in the display units. Values shown but not
    changed come back exactly as they went in (no rounding through inches)."""

    def __init__(self, key_label, keys=None, parent=None):
        self.um = get_units_manager()
        u = self.um.get_unit_label().strip()
        cols = [key_label, "RPM", "Feed (%s/min)" % u, "Plunge (%s/min)" % u, "Depth / pass (%s)" % u, "Stepover %"]
        super().__init__(0, len(cols), parent)
        self.setHorizontalHeaderLabels(cols)
        self.horizontalHeader().setStretchLastSection(True)
        self.keys = keys            # [(label, key)] -> key column is a combo, else free text
        self._orig = []

    def _fmt(self, field, mm):
        if field in ("rpm", "stepover_pct"):
            return "%g" % round(float(mm), 2)
        return "%g" % round(self.um.mm_to_display(float(mm)), self.um.get_decimal_places() + 1)

    def add(self, key="", entry=None):
        entry = entry or {"rpm": 18000, "feed_mm_min": 1000.0, "plunge_mm_min": 300.0, "depth_per_pass_mm": 1.0,
                          "stepover_pct": 40}
        r = self.rowCount()
        self.insertRow(r)
        if self.keys:
            c = QtGui.QComboBox()
            for label, k in self.keys:
                c.addItem(label, k)
            c.setCurrentIndex(max(0, c.findData(key)))
            self.setCellWidget(r, 0, c)
        else:
            self.setItem(r, 0, QtGui.QTableWidgetItem(str(key)))
        for i, f in enumerate(feeds_speeds.BIT_FIELDS):
            self.setItem(r, i + 1, QtGui.QTableWidgetItem(self._fmt(f, entry[f])))
        self._orig.append(dict(entry))
        return r

    def remove_current(self):
        r = self.currentRow()
        if r >= 0:
            self.removeRow(r)
            del self._orig[r]

    def set_entries(self, entries):
        self.setRowCount(0)
        self._orig = []
        for k, e in entries.items():
            self.add(k, e)

    def set_read_only(self, ro):
        self.setEditTriggers(QtGui.QAbstractItemView.EditTrigger.NoEditTriggers if ro else
                             QtGui.QAbstractItemView.EditTrigger.AllEditTriggers)

    def key(self, r):
        w = self.cellWidget(r, 0)
        if w is not None:
            return w.currentData()
        it = self.item(r, 0)
        return it.text().strip() if it else ""

    def entries(self):
        """({key: entry in mm}, [bad row numbers])"""
        out, bad = {}, []
        for r in range(self.rowCount()):
            k = self.key(r)
            e = {}
            try:
                for i, f in enumerate(feeds_speeds.BIT_FIELDS):
                    text = self.item(r, i + 1).text().strip()
                    old = self._orig[r].get(f)
                    if old is not None and text == self._fmt(f, old):
                        e[f] = old
                    elif f in ("rpm", "stepover_pct"):
                        e[f] = float(text)
                    else:
                        e[f] = self.um.display_to_mm(float(text))
            except (ValueError, AttributeError):
                bad.append(r + 1)
                continue
            if not k or not feeds_speeds.valid_bit(e):
                bad.append(r + 1)
                continue
            for f in ("rpm", "stepover_pct"):
                if float(e[f]).is_integer():
                    e[f] = int(e[f])
            out[k] = e
        return out, bad


class MaterialsDialog(QtGui.QDialog):
    def __init__(self, parent=None, path=None):
        super().__init__(parent)
        self.setWindowTitle("Materials & Feeds")
        self.path = path
        self.user = copy.deepcopy(feeds_speeds.load_user_materials(path))
        self.builtin = feeds_speeds.builtin_materials()
        self.current = None
        lay = QtGui.QHBoxLayout(self)
        left = QtGui.QVBoxLayout()
        self.list = QtGui.QListWidget()
        self.list.currentRowChanged.connect(self._picked)
        left.addWidget(self.list)
        for text, fn in (("New material", self.new), ("Duplicate", self.duplicate), ("Delete", self.delete)):
            b = QtGui.QPushButton(text)
            b.clicked.connect(fn)
            left.addWidget(b)
            setattr(self, "btn_" + text.split()[0].lower(), b)
        lay.addLayout(left, 1)
        right = QtGui.QVBoxLayout()
        form = QtGui.QFormLayout()
        self.name = QtGui.QLineEdit()
        self.base = QtGui.QComboBox()
        for mid, m in self.builtin.items():
            self.base.addItem(m["name"], mid)
        self.scale = QtGui.QDoubleSpinBox()
        self.scale.setRange(10.0, 300.0)
        self.scale.setSuffix(" %")
        self.scale.setValue(100.0)
        self.notes = QtGui.QLineEdit()
        form.addRow("Name:", self.name)
        form.addRow("Based on:", self.base)
        form.addRow("Feed scale:", self.scale)
        form.addRow("Notes:", self.notes)
        right.addLayout(form)
        self.hint = QtGui.QLabel("")
        self.hint.setWordWrap(True)
        right.addWidget(self.hint)
        right.addWidget(QtGui.QLabel("Feeds and speeds per bit (part number). Bits not listed use the base "
                                     "material's numbers times the feed scale; other bits are worked out from "
                                     "#102 / #201 by chipload."))
        self.bits = FeedsTable("Part #")
        right.addWidget(self.bits)
        row = QtGui.QHBoxLayout()
        self.btn_addbit = QtGui.QPushButton("Add bit")
        self.btn_addbit.clicked.connect(lambda: self.bits.add())
        self.btn_rembit = QtGui.QPushButton("Remove bit")
        self.btn_rembit.clicked.connect(self.bits.remove_current)
        row.addWidget(self.btn_addbit)
        row.addWidget(self.btn_rembit)
        row.addStretch(1)
        right.addLayout(row)
        self.result = QtGui.QLabel("")
        self.result.setWordWrap(True)
        right.addWidget(self.result)
        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.StandardButton.Save |
                                    QtGui.QDialogButtonBox.StandardButton.Close)
        bb.button(QtGui.QDialogButtonBox.StandardButton.Save).clicked.connect(self.save)
        bb.rejected.connect(self.reject)
        right.addWidget(bb)
        lay.addLayout(right, 3)
        self.fill()
        self.resize(900, 520)

    # -- list -------------------------------------------------------------------------------
    def ids(self):
        return [self.list.item(i).data(QtCore.Qt.UserRole) for i in range(self.list.count())]

    def fill(self, select=None):
        self.list.blockSignals(True)
        self.list.clear()
        for mid, m in self.builtin.items():
            tag = " (your numbers)" if mid in self.user else " (built-in)"
            it = QtGui.QListWidgetItem(m["name"] + tag)
            it.setData(QtCore.Qt.UserRole, mid)
            self.list.addItem(it)
        for mid, m in self.user.items():
            if mid not in self.builtin:
                it = QtGui.QListWidgetItem(m["name"])
                it.setData(QtCore.Qt.UserRole, mid)
                self.list.addItem(it)
        self.list.blockSignals(False)
        ids = self.ids()
        self.current = None
        self.list.setCurrentRow(ids.index(select) if select in ids else 0)

    def _store(self):
        """Form -> self.user for the current custom material. Returns the bad bit rows."""
        mid = self.current
        if mid is None or mid not in self.user:
            return []
        bits, bad = self.bits.entries()
        m = self.user[mid]
        m["name"] = self.name.text().strip() or m.get("name") or mid
        m["based_on"] = self.base.currentData() if mid not in self.builtin else mid
        m["feed_scale"] = round(self.scale.value() / 100.0, 4)
        m["notes"] = self.notes.text()
        m["bits"] = bits
        return bad

    def _picked(self, row):
        if self.current is not None:
            self._store()
        ids = self.ids()
        if not 0 <= row < len(ids):
            return
        mid = ids[row]
        self.current = mid
        custom = mid in self.user
        m = self.user[mid] if custom else self.builtin[mid]
        self.name.setText(m.get("name", mid))
        self.base.setCurrentIndex(max(0, self.base.findData(m.get("based_on", mid))))
        self.scale.setValue(100.0 * float(m.get("feed_scale", 1.0)))
        self.notes.setText(m.get("notes", ""))
        self.bits.set_entries(m.get("bits", {}))
        for w in (self.name, self.notes):
            w.setReadOnly(not custom)
        for w in (self.scale, self.btn_addbit, self.btn_rembit):
            w.setEnabled(custom)
        self.base.setEnabled(custom and mid not in self.builtin)
        self.bits.set_read_only(not custom)
        self.btn_delete.setEnabled(custom)
        self.btn_delete.setText("Restore built-in" if custom and mid in self.builtin else "Delete")
        self.btn_duplicate.setText("Customise" if not custom else "Duplicate")
        self.hint.setText("Built-in: press Customise to change its numbers, or Duplicate a material to start a "
                          "new one." if not custom else
                          ("Your numbers replace the built-in ones for this material." if mid in self.builtin else
                           "Your material."))

    # -- actions ----------------------------------------------------------------------------
    def new(self, name="New material", based_on=None):
        self._store()
        mid = feeds_speeds.material_id_for(name, set(self.builtin) | set(self.user))
        self.user[mid] = {"name": name, "based_on": based_on or feeds_speeds.default_material(),
                          "feed_scale": 1.0, "notes": "", "bits": {}}
        self.fill(mid)
        return mid

    def duplicate(self):
        """A built-in: customise it (same id, its numbers become yours). A custom one: a copy."""
        mid = self.current
        if mid is None:
            return None
        if mid not in self.user:
            src = self.builtin[mid]
            self.user[mid] = {"name": src["name"], "based_on": mid, "feed_scale": 1.0,
                              "notes": src.get("notes", ""), "bits": copy.deepcopy(src["bits"])}
            self.fill(mid)
            return mid
        self._store()
        src = copy.deepcopy(self.user[mid])
        src["name"] = src["name"] + " copy"
        new = feeds_speeds.material_id_for(src["name"], set(self.builtin) | set(self.user))
        if mid in self.builtin:
            src["based_on"] = mid
        self.user[new] = src
        self.fill(new)
        return new

    def delete(self):
        mid = self.current
        if mid in self.user:
            del self.user[mid]
            self.current = None
            self.fill(mid if mid in self.builtin else None)

    def save(self):
        bad = self._store()
        try:
            feeds_speeds.save_user_materials(self.user, self.path)
        except (OSError, ValueError) as e:
            self.result.setText("Not saved: %s" % e)
            return False
        msg = "Saved %d custom material(s)." % len(self.user)
        if bad:
            msg += " Bit rows %s need a part number and numbers above zero, not saved." % ", ".join(map(str, bad))
        self.result.setText(msg)
        return True


class ToolFeedsDialog(QtGui.QDialog):
    """One custom tool's own feeds and speeds, per material (or for any material)."""

    def __init__(self, tool_name, feeds, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Feeds for %s" % tool_name)
        lay = QtGui.QVBoxLayout(self)
        lab = QtGui.QLabel("The wizards use these numbers for this bit instead of the material library. "
                           "\u201cAny material\u201d applies when the job's material has no row.")
        lab.setWordWrap(True)
        lay.addWidget(lab)
        keys = [("Any material", ANY)] + [(name, mid) for mid, name in feeds_speeds.list_materials()]
        self.table = FeedsTable("Material", keys=keys)
        self.table.set_entries(feeds or {})
        lay.addWidget(self.table)
        row = QtGui.QHBoxLayout()
        a = QtGui.QPushButton("Add row")
        a.clicked.connect(lambda: self.table.add(ANY))
        r = QtGui.QPushButton("Remove row")
        r.clicked.connect(self.table.remove_current)
        row.addWidget(a)
        row.addWidget(r)
        row.addStretch(1)
        lay.addLayout(row)
        bb = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.StandardButton.Ok |
                                    QtGui.QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(720, 300)

    def feeds(self):
        return self.table.entries()[0]


class MaterialsCommand:
    def GetResources(self):
        return {"Pixmap": freeshapeoko_path.resource_path("Resources", "icons", "Materials.svg"),
                "MenuText": "Materials && Feeds...",
                "ToolTip": "Your own materials and their feeds and speeds per bit, used by New Project and every "
                           "wizard; change the numbers of a built-in material"}

    def IsActive(self):
        return True

    def Activated(self):
        MaterialsDialog(Gui.getMainWindow()).exec_()


Gui.addCommand("FreeShapeoko_Materials", MaterialsCommand())
