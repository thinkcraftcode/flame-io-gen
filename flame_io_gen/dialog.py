"""Options window. Flame ships PySide6 (2025+); falls back to PySide2."""
try:
    from PySide6 import QtWidgets, QtCore
except ImportError:
    from PySide2 import QtWidgets, QtCore

# PySide6 enums are strict: passing a bare int where Qt wants an enum raises
# TypeError, and inside Flame that surfaces as the menu item doing nothing at
# all. Resolve each one by name, with the PySide2 spelling as a fallback.
def _enum(root, *path):
    obj = root
    for name in path:
        nxt = getattr(obj, name, None)
        if nxt is None:                  # PySide2 flattens these onto the class
            return getattr(root, path[-1])
        obj = nxt
    return obj

_RICHTEXT = _enum(QtCore.Qt, "TextFormat", "RichText")
_PASSWORD = _enum(QtWidgets.QLineEdit, "EchoMode", "Password")
_OK       = _enum(QtWidgets.QDialogButtonBox, "StandardButton", "Ok")
_CANCEL   = _enum(QtWidgets.QDialogButtonBox, "StandardButton", "Cancel")
_CLOSE    = _enum(QtWidgets.QDialogButtonBox, "StandardButton", "Close")
_ACCEPTED = _enum(QtWidgets.QDialog, "DialogCode", "Accepted")
try:
    from . import models as M
    from . import compat
except ImportError:            # Flame imported this file as a loose module
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import models as M
    import compat

def ask_key(label="Gemini"):
    k, ok = QtWidgets.QInputDialog.getText(None, f"{label} API key", f"Paste your {label} API key:",
                                           _PASSWORD)
    return k.strip() if ok else ""

class OptionsDialog(QtWidgets.QDialog):
    def __init__(self, clip, providers, cfg):
        super().__init__(); self.setWindowTitle("Edit with AI"); self.resize(520, 460)
        self.providers, self.cfg, self.m = providers, cfg, {}
        info = compat.clip_info(clip)                 # version-tolerant probing
        self.w, self.h = info["width"], info["height"]
        self.fps = info["fps"]
        self.n = max(1, info["frames"])
        L = QtWidgets.QFormLayout(self)
        self.prompt = QtWidgets.QPlainTextEdit(); L.addRow("Prompt", self.prompt)
        self.service = QtWidgets.QComboBox()
        for k, p in providers.items(): self.service.addItem(p.label, k)
        self.service.setCurrentIndex(max(self.service.findData(cfg.get("default_service", "google")), 0))
        L.addRow("Service", self.service)
        self.model = QtWidgets.QComboBox(); L.addRow("Model", self.model)
        self.res = QtWidgets.QComboBox(); L.addRow("Output", self.res)
        self.fmt = QtWidgets.QComboBox(); self.fmt_label = QtWidgets.QLabel("Format")
        L.addRow(self.fmt_label, self.fmt)
        self.inf = QtWidgets.QSpinBox(); self.outf = QtWidgets.QSpinBox()
        for s in (self.inf, self.outf): s.setRange(1, self.n)
        self.outf.setValue(self.n); L.addRow("In", self.inf); L.addRow("Out", self.outf)
        self.limits = QtWidgets.QLabel(); self.limits.setTextFormat(_RICHTEXT); L.addRow("Limits", self.limits)
        bb = QtWidgets.QDialogButtonBox(_OK | _CANCEL)
        bb.button(_OK).setText("Send")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); L.addRow(bb)
        self.service.currentIndexChanged.connect(self._service_changed)
        self.model.currentIndexChanged.connect(self._model_changed)
        for w in (self.res, self.inf, self.outf):
            getattr(w, "currentIndexChanged", getattr(w, "valueChanged", None)).connect(self._refresh)
        self._service_changed()

    def _service_changed(self):
        p = self.providers[self.service.currentData()]
        fm = getattr(p, "FORMATS", {})
        self.fmt.clear()
        for label, val in fm.items(): self.fmt.addItem(label, val)
        self.fmt.setVisible(bool(fm)); self.fmt_label.setVisible(bool(fm))
        self.m = p.list_models(self.cfg.get(p.key_name, ""))
        self.model.blockSignals(True); self.model.clear()
        for k, v in self.m.items(): self.model.addItem(v["label"], k)
        if self.service.currentData() == "google":
            self.model.setCurrentIndex(max(self.model.findData(self.cfg.get("default_model")), 0))
        self.model.blockSignals(False); self._model_changed()

    def _model_changed(self):
        if self.model.currentData() is None: return
        nop = self.m[self.model.currentData()].get("no_prompt", False)
        self.prompt.setEnabled(not nop)
        self.prompt.setPlaceholderText("No prompt needed for this model" if nop else "Describe the edit")
        spec = self.m[self.model.currentData()]
        self.res.blockSignals(True); self.res.clear(); self.res.addItems(spec["resolutions"])
        self.res.setCurrentIndex(self.res.count() - 1); self.res.blockSignals(False); self._refresh()

    def _refresh(self):
        if self.model.currentData() is None: return
        spec = dict(self.m[self.model.currentData()])
        if spec.get("fps") is None:  # Runway keeps source fps, capped
            spec["fps"] = min(self.fps, spec.get("max_fps", self.fps))
        res = self.res.currentText()
        if res == "source": res = {2160: "4k", 1080: "1080p", 720: "720p"}.get(self.h, "1080p")
        rows = M.preflight(self.w, self.h, self.fps, self.outf.value() - self.inf.value() + 1, spec, res)
        html = "<table><tr><th></th><th>Sent</th><th>Returned</th></tr>"
        for f, a, b, ch in rows:
            c = "#e8a33d" if ch else "#9a9a9a"
            html += f"<tr><td>{f}</td><td>{a}</td><td style='color:{c}'><b>{b}</b></td></tr>"
        self.limits.setText(html + "</table>")

    def run(self):
        if self.exec() != _ACCEPTED: return None
        nop = self.m[self.model.currentData()].get("no_prompt", False)
        if not nop and not self.prompt.toPlainText().strip(): return None
        return {"prompt": self.prompt.toPlainText().strip(), "model": self.model.currentData(),
                "service": self.service.currentData(), "w": self.w, "h": self.h,
                "out_format": self.fmt.currentData() if self.fmt.isVisible() else None,
                "resolution": self.res.currentText(), "in": self.inf.value(), "out": self.outf.value()}


def build_report(text):
    """The report window, not yet shown. Split out from show_report so tests
    can build it without blocking on a modal exec()."""
    d = QtWidgets.QDialog()
    d.setWindowTitle("flame-io-gen self test")
    d.resize(640, 480)
    lay = QtWidgets.QVBoxLayout(d)
    box = QtWidgets.QPlainTextEdit(text)
    box.setReadOnly(True)
    box.setStyleSheet("font-family: monospace;")
    lay.addWidget(box)
    bb = QtWidgets.QDialogButtonBox(_CLOSE)
    bb.rejected.connect(d.reject)
    bb.accepted.connect(d.accept)
    lay.addWidget(bb)
    return d


def show_report(text):
    """Scrollable, copyable self-test output."""
    build_report(text).exec()
