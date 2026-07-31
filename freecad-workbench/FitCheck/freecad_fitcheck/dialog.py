"""Qt dialog for the Fit Check workbench."""

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtWidgets

from . import fitcheck

_PARAMS = App.ParamGet("User parameter:BaseApp/Preferences/Mod/FitCheck")

#: loop A is the hole, loop B is the part - decides which loop a face
#: with holes, or a tapered wall, resolves to.
_ROLES = ("outer", "inner")

_COLORS = {
    "green": ("#21ba45", "FITS"),
    "blue": ("#2185d0", "TOO TIGHT"),
    "yellow": ("#fbbd08", "TOO LOOSE"),
    "red": ("#db2828", "DOES NOT FIT"),
    None: ("#9e9e9e", "no result yet"),
}

_PROFILE_COLORS = {
    "green": (0.13, 0.73, 0.27),
    "blue": (0.13, 0.52, 0.82),
    "yellow": (0.98, 0.74, 0.03),
    "red": (0.86, 0.16, 0.16),
}

# Recommended clearance band (min, loose-above) per fabrication
# process, in mm.  These are "parts will mate snugly without
# post-processing" values for a well-tuned machine, not the machine's
# positional resolution.
_TOL_PRESETS = (
    ("Custom", None, None),
    ("Bambu Lab P1S / X1C / A1 (FDM 0.4 mm)", 0.15, 0.40),
    ("Prusa MK3S / MK4 (FDM 0.4 mm)", 0.20, 0.45),
    ("Ender 3 class / budget FDM", 0.30, 0.60),
    ("FDM large nozzle (0.6-0.8 mm)", 0.35, 0.70),
    ("Resin MSLA (Elegoo / Anycubic / Form)", 0.05, 0.20),
    ("SLS nylon PA12", 0.30, 0.60),
    ("CNC machined", 0.05, 0.15),
    ("Laser-cut acrylic", 0.10, 0.30),
)


class FitCheckDialog(QtWidgets.QDialog):

    _instance = None

    @classmethod
    def open(cls):
        if cls._instance is None:
            cls._instance = cls(Gui.getMainWindow())
        dlg = cls._instance
        dlg._prefill_from_selection()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Fit Check")
        self.setMinimumWidth(460)
        self._specs = [None, None]  # loop A (outer), loop B (inner)
        self._last_result = None

        grid = QtWidgets.QGridLayout(self)
        grid.setColumnStretch(1, 1)

        self._loop_labels = []
        for i, text in enumerate(("Outer loop A (hole/pocket):",
                                  "Inner loop B (part):")):
            grid.addWidget(QtWidgets.QLabel(text), i, 0)
            lab = QtWidgets.QLabel("<i>nothing selected</i>")
            self._loop_labels.append(lab)
            grid.addWidget(lab, i, 1)
            btn = QtWidgets.QPushButton("Use selection")
            btn.clicked.connect(lambda _=False, idx=i: self._grab(idx))
            grid.addWidget(btn, i, 2)

        grid.addWidget(QtWidgets.QLabel("Quick tolerance:"), 2, 0)
        self.preset = QtWidgets.QComboBox()
        for name, lo, hi in _TOL_PRESETS:
            self.preset.addItem(
                name if lo is None
                else "%s  -  %.2f / %.2f mm" % (name, lo, hi))
        grid.addWidget(self.preset, 2, 1, 1, 2)

        def _spin(value):
            s = QtWidgets.QDoubleSpinBox()
            s.setRange(0.0, 100.0)
            s.setDecimals(3)
            s.setSingleStep(0.05)
            s.setSuffix(" mm")
            s.setValue(value)
            return s

        grid.addWidget(QtWidgets.QLabel("Min clearance (tight below):"),
                       3, 0)
        self.tolerance = _spin(_PARAMS.GetFloat("Tolerance", 0.1))
        grid.addWidget(self.tolerance, 3, 1)

        grid.addWidget(QtWidgets.QLabel("Max gap (loose above):"), 4, 0)
        self.max_gap = _spin(_PARAMS.GetFloat("MaxGap", 0.4))
        self.max_gap.setSpecialValueText("off")
        self.max_gap.setToolTip(
            "Widest allowed gap anywhere around the boundary; set to 0 "
            "to disable the loose check")
        grid.addWidget(self.max_gap, 4, 1)

        self.preset.currentIndexChanged.connect(self._preset_changed)
        self.tolerance.valueChanged.connect(self._manual_edited)
        self.max_gap.valueChanged.connect(self._manual_edited)
        saved = _PARAMS.GetString("TolPreset", "")
        for i, (name, _lo, _hi) in enumerate(_TOL_PRESETS):
            if name == saved and i > 0:
                self.preset.setCurrentIndex(i)
                break

        check_btn = QtWidgets.QPushButton("Check fit")
        check_btn.setDefault(True)
        check_btn.clicked.connect(self._check)
        grid.addWidget(check_btn, 5, 0, 1, 3)

        self._light = QtWidgets.QLabel()
        self._light.setFixedSize(28, 28)
        self._verdict = QtWidgets.QLabel()
        font = self._verdict.font()
        font.setBold(True)
        font.setPointSize(font.pointSize() + 2)
        self._verdict.setFont(font)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self._light)
        row.addWidget(self._verdict, 1)
        grid.addLayout(row, 6, 0, 1, 3)

        self._details = QtWidgets.QLabel()
        self._details.setWordWrap(True)
        grid.addWidget(self._details, 7, 0, 1, 3)

        self.preview_btn = QtWidgets.QPushButton("Show insertion preview")
        self.preview_btn.setCheckable(True)
        self.preview_btn.setEnabled(False)
        self.preview_btn.setToolTip(
            "Toggle a ghost copy of body B in the hole: loop planes made "
            "coincident, centroids matched, best-fit rotation applied")
        self.preview_btn.toggled.connect(self._preview_toggled)
        self.flip_preview = QtWidgets.QCheckBox("Flip direction")
        self.flip_preview.setToolTip(
            "Turn the previewed body 180 deg if it lands on the wrong "
            "side of the hole")
        self.flip_preview.toggled.connect(self._flip_toggled)
        prow = QtWidgets.QHBoxLayout()
        prow.addWidget(self.preview_btn, 1)
        prow.addWidget(self.flip_preview)
        grid.addLayout(prow, 8, 0, 1, 3)

        self._set_verdict(None, "Pick a loop on each body, then Check fit. "
                                "A loop is a circular edge, a face (its outer "
                                "boundary), or two edges of the same loop.")

    # ----- tolerance presets --------------------------------------------

    def _preset_changed(self, index):
        name, lo, hi = _TOL_PRESETS[index]
        _PARAMS.SetString("TolPreset", name if index else "")
        if lo is None:
            return
        for spin, val, key in ((self.tolerance, lo, "Tolerance"),
                               (self.max_gap, hi, "MaxGap")):
            spin.blockSignals(True)
            spin.setValue(val)
            spin.blockSignals(False)
            _PARAMS.SetFloat(key, val)

    def _manual_edited(self, _value):
        idx = self.preset.currentIndex()
        if idx > 0 and (
                abs(_TOL_PRESETS[idx][1] - self.tolerance.value()) > 1e-9
                or abs(_TOL_PRESETS[idx][2] - self.max_gap.value()) > 1e-9):
            self.preset.blockSignals(True)
            self.preset.setCurrentIndex(0)
            self.preset.blockSignals(False)
            _PARAMS.SetString("TolPreset", "")

    # ----- selection handling -------------------------------------------

    def _selection_groups(self):
        """Selected sub-elements grouped per object, in selection order."""
        groups = []
        for sel in Gui.Selection.getSelectionEx():
            names = [n for n in sel.SubElementNames if n]
            if not names:
                continue
            groups.append({
                "doc": sel.DocumentName,
                "obj": sel.ObjectName,
                "subs": list(names),
            })
        return groups

    def _grab(self, idx):
        groups = self._selection_groups()
        if not groups:
            QtWidgets.QMessageBox.information(
                self, "Fit Check",
                "Select a closed edge loop first: a circular edge, a face, "
                "or the edges of one loop.")
            return
        if self._use(idx, groups[0]):
            self._invalidate_result()

    def _use(self, idx, spec, quiet=False):
        """Resolve the selection to a loop and show what was found."""
        role = _ROLES[idx]
        try:
            shape, subs = self._resolve(spec)
            spec["desc"] = fitcheck.loop_from_selection(shape, subs,
                                                        role).desc
        except fitcheck.FitCheckError as ex:
            if not quiet:
                QtWidgets.QMessageBox.information(
                    self, "Fit Check", "That selection cannot be used as "
                    "the %s loop:\n\n%s" % (role, ex))
            return False
        except Exception as ex:
            if not quiet:
                QtWidgets.QMessageBox.critical(
                    self, "Fit Check", "Could not read the selection:\n%s"
                    % ex)
            return False
        self._set_spec(idx, spec)
        return True

    def _set_spec(self, idx, spec):
        self._specs[idx] = spec
        text = "%s: %s" % (spec["obj"], ", ".join(spec["subs"]))
        if spec.get("desc"):
            text += "<br/><i>%s</i>" % spec["desc"]
        self._loop_labels[idx].setText(text)

    def _prefill_from_selection(self):
        groups = self._selection_groups()
        if len(groups) >= 2:
            ok = self._use(0, groups[0], quiet=True)
            ok = self._use(1, groups[1], quiet=True) or ok
            if ok:
                self._invalidate_result()
        elif len(groups) == 1 and self._specs[0] is None:
            self._use(0, groups[0], quiet=True)

    def _resolve(self, spec):
        doc = App.getDocument(spec["doc"])
        obj = doc.getObject(spec["obj"]) if doc else None
        if obj is None:
            raise fitcheck.FitCheckError(
                "object %s no longer exists - reselect the loop"
                % spec["obj"])
        shape = Part.getShape(obj)
        subs = []
        for name in spec["subs"]:
            try:
                if "." in name:
                    sub = obj.getSubObject(name)
                else:
                    sub = shape.getElement(name)
            except Exception:
                sub = None
            if sub is None:
                raise fitcheck.FitCheckError(
                    "%s.%s no longer resolves - reselect the loop"
                    % (spec["obj"], name))
            subs.append(sub)
        return shape, subs

    # ----- checking -----------------------------------------------------

    def _set_verdict(self, key, details):
        color, text = _COLORS[key]
        self._light.setStyleSheet(
            "background-color:%s; border:2px solid #444; "
            "border-radius:14px;" % color)
        self._verdict.setText(text)
        self._verdict.setStyleSheet("color:%s;" % color if key else "")
        self._details.setText(details)

    def _invalidate_result(self):
        self._last_result = None
        self._set_preview_checked(False)
        self.preview_btn.setEnabled(False)
        self._clear_preview()

    def _check(self):
        for idx, role in ((0, "outer"), (1, "inner")):
            if self._specs[idx] is None:
                self._set_verdict(None, "Pick the %s loop first." % role)
                return
        tol = self.tolerance.value()
        loose = self.max_gap.value()
        _PARAMS.SetFloat("Tolerance", tol)
        _PARAMS.SetFloat("MaxGap", loose)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            shape_a, subs_a = self._resolve(self._specs[0])
            shape_b, subs_b = self._resolve(self._specs[1])
            result = fitcheck.check(shape_a, subs_a, shape_b, subs_b,
                                    tol, loose)
        except fitcheck.FitCheckError as ex:
            self._invalidate_result()
            self._set_verdict(None, "Cannot check: %s" % ex)
            return
        except Exception as ex:
            self._invalidate_result()
            self._set_verdict(None, "Check failed: %s" % ex)
            return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        c = result["clearance"]
        if result["verdict"] == "red":
            msg = "Interference %.3f mm at the worst point." % -c
        else:
            msg = "Gap %.3f to %.3f mm." % (c, result["gap_max"])
            if result["verdict"] == "blue":
                msg += (" Too tight: the minimum gap is below the "
                        "%.3f mm clearance." % tol)
            elif result["verdict"] == "yellow":
                msg += (" Too loose: the widest gap exceeds "
                        "%.3f mm." % loose)
            else:
                msg += " Good fit."
        dx, dy = result["offset"]
        shift = (dx * dx + dy * dy) ** 0.5
        msg += " Best placement: rotate %.1f deg" % result["angle"]
        msg += (", offset %.3f mm." % shift) if shift > 5e-4 else "."
        msg += (" Outer area %.1f mm^2, inner area %.1f mm^2."
                % (result["area_outer"], result["area_inner"]))
        self._set_verdict(result["verdict"], msg)
        App.Console.PrintMessage(
            "FitCheck: %s - %s\n" % (result["verdict"], msg))

        self._last_result = result
        self.preview_btn.setEnabled(True)
        for name in ("FitCheck_Outer", "FitCheck_Inner"):
            self._remove_object(name)
        if self.preview_btn.isChecked():
            self._preview()   # refresh the ghost for the new result
        else:
            self._clear_preview()

    # ----- insertion preview --------------------------------------------

    def _set_preview_checked(self, checked):
        self.preview_btn.blockSignals(True)
        self.preview_btn.setChecked(checked)
        self.preview_btn.blockSignals(False)

    def _preview_toggled(self, checked):
        if checked:
            self._preview()
        else:
            self._clear_preview()

    def _clear_preview(self):
        """Remove the ghost from every open document (it may not live in
        the currently active one)."""
        for doc in App.listDocuments().values():
            if doc.getObject("FitCheck_Preview") is not None:
                doc.removeObject("FitCheck_Preview")

    def _preview(self):
        if self._last_result is None:
            self._set_preview_checked(False)
            return
        doc = App.ActiveDocument
        if doc is None:
            self._set_preview_checked(False)
            return
        try:
            shape_b, _subs = self._resolve(self._specs[1])
        except fitcheck.FitCheckError as ex:
            self._set_preview_checked(False)
            self._details.setText("Cannot preview: %s" % ex)
            return
        plc = fitcheck.insertion_placement(
            self._last_result, self.flip_preview.isChecked())
        ghost = shape_b.copy()
        ghost.transformShape(plc.toMatrix())
        obj = doc.getObject("FitCheck_Preview")
        if obj is None:
            obj = doc.addObject("Part::Feature", "FitCheck_Preview")
        obj.Shape = ghost
        try:
            obj.ViewObject.ShapeColor = \
                _PROFILE_COLORS[self._last_result["verdict"]]
            obj.ViewObject.Transparency = 55
        except Exception:
            pass
        doc.recompute()

    def _flip_toggled(self, _checked):
        if self.preview_btn.isChecked() and self._last_result is not None:
            self._preview()

    # ----- dialog lifecycle: never leave a ghost behind -----------------

    def _hide_preview_and_reset(self):
        self._set_preview_checked(False)
        self._clear_preview()

    def closeEvent(self, event):
        self._hide_preview_and_reset()
        super().closeEvent(event)

    def reject(self):
        # Esc key hides the dialog without a closeEvent
        self._hide_preview_and_reset()
        super().reject()

    # ----- document housekeeping ----------------------------------------

    def _remove_object(self, name):
        doc = App.ActiveDocument
        if doc is not None and doc.getObject(name) is not None:
            doc.removeObject(name)


def show_dialog():
    return FitCheckDialog.open()
