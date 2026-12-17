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
_ACTIONROLE = _enum(QtWidgets.QDialogButtonBox, "ButtonRole", "ActionRole")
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

        # Venice takes the plate inline as base64, so a long or large range
        # can exceed the service's limit. Raw sends it regardless.
        self.raw = QtWidgets.QCheckBox("Raw — send uncapped")
        self.raw.setToolTip(
            "Skip the encoded-size cap and send the clip as-is. The service "
            "may still refuse it.")
        self.raw_label = QtWidgets.QLabel("")
        L.addRow(self.raw_label, self.raw)

        self.fmt = QtWidgets.QComboBox(); self.fmt_label = QtWidgets.QLabel("Format")
        L.addRow(self.fmt_label, self.fmt)
        self.inf = QtWidgets.QSpinBox(); self.outf = QtWidgets.QSpinBox()
        for s in (self.inf, self.outf): s.setRange(1, self.n)
        self.outf.setValue(self.n); L.addRow("In", self.inf); L.addRow("Out", self.outf)
        self.limits = QtWidgets.QLabel(); self.limits.setTextFormat(_RICHTEXT); L.addRow("Limits", self.limits)
        self.save_to = QtWidgets.QLineEdit(cfg.get("work_dir", ""))
        self.save_to.setToolTip("Each job gets its own dated folder in here. "
                                "Remembered for next time.")
        browse = QtWidgets.QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        row = QtWidgets.QHBoxLayout(); row.addWidget(self.save_to); row.addWidget(browse)
        L.addRow("Save to", row)
        bb = QtWidgets.QDialogButtonBox(_OK | _CANCEL)
        bb.button(_OK).setText("Send")
        gear = bb.addButton("Settings...", _ACTIONROLE)
        gear.clicked.connect(self._settings)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); L.addRow(bb)
        self.service.currentIndexChanged.connect(self._service_changed)
        self.model.currentIndexChanged.connect(self._model_changed)
        self.raw.toggled.connect(self._refresh)
        for w in (self.res, self.inf, self.outf):
            getattr(w, "currentIndexChanged", getattr(w, "valueChanged", None)).connect(self._refresh)
        self._service_changed()

    def _service_changed(self):
        key = self.service.currentData()
        p = self.providers[key]

        fm = getattr(p, "FORMATS", {})
        self.fmt.clear()
        for label, val in fm.items():
            self.fmt.addItem(label, val)
        self.fmt.setVisible(bool(fm))
        self.fmt_label.setVisible(bool(fm))

        # Raw only matters where the plate travels inline.
        inline = key == "venice"
        self.raw.setVisible(inline)
        self.raw_label.setVisible(inline)

        self.m = p.list_models(self.cfg.get(p.key_name, ""))
        self._fill_models()
        self._model_changed()

    def _fill_models(self):
        """Flat list, vendor first in each label.

        Disabled header rows closed the popup the instant it opened inside
        Flame, so the hierarchy is carried in the text instead: every row is
        selectable and the list still reads Vendor > Model.
        """
        self.model.blockSignals(True)
        self.model.clear()

        if not self.m:
            self.model.addItem("— no models (check the API key) —", None)
            self.model.blockSignals(False)
            return

        rows = []
        for mid, spec in self.m.items():
            vendor = spec.get("vendor", "")
            mode = spec.get("mode")
            label = f"{vendor} — {spec['label']}" if vendor else spec["label"]
            if mode:
                label += f"  ({mode})"
            rows.append((vendor.lower(), spec["label"].lower(), label, mid))

        for _, _, label, mid in sorted(rows):
            self.model.addItem(label, mid)

        # Long lists need to scroll rather than run off the screen.
        self.model.setMaxVisibleItems(20)

        remembered = self.model.findData(self.cfg.get("default_model") or "")
        self.model.setCurrentIndex(remembered if remembered >= 0 else 0)
        self.model.blockSignals(False)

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
        frames = self.outf.value() - self.inf.value() + 1
        rows = M.preflight(self.w, self.h, self.fps, frames, spec, res)

        # Venice sends the plate inline as base64, so the encoded size is a
        # real limit and belongs in the panel beside the others.
        if self.service.currentData() == "venice":
            est = M.encoded_estimate_mb(self.w, self.h, frames / max(self.fps, 1))
            cap = float(self.cfg.get("venice_max_mb", 25))
            over = est > cap and not self.raw.isChecked()
            rows.append(("Upload size", f"~{est:.0f} MB",
                         "over cap — tick Raw" if over
                         else ("uncapped" if self.raw.isChecked()
                               else f"under {cap:.0f} MB"),
                         over))

        html = "<table><tr><th></th><th>Sent</th><th>Returned</th></tr>"
        for f, a, b, ch in rows:
            c = "#e8a33d" if ch else "#9a9a9a"
            html += f"<tr><td>{f}</td><td>{a}</td><td style='color:{c}'><b>{b}</b></td></tr>"
        self.limits.setText(html + "</table>")

    def _settings(self):
        """API keys, without leaving the window."""
        try:
            from . import config
        except ImportError:
            import config
        if SettingsDialog(self.cfg).exec() != _ACCEPTED:
            return
        config.save(self.cfg)
        self._service_changed()        # a new key may reveal more models

    def _browse(self):
        picked = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Save results to", self.save_to.text())
        if picked:
            self.save_to.setText(picked)

    def run(self):
        if self.exec() != _ACCEPTED: return None
        nop = self.m[self.model.currentData()].get("no_prompt", False)
        if not nop and not self.prompt.toPlainText().strip(): return None
        frames = self.outf.value() - self.inf.value() + 1
        return {"prompt": self.prompt.toPlainText().strip(),
                "model": self.model.currentData(),
                "service": self.service.currentData(), "w": self.w, "h": self.h,
                "raw": self.raw.isChecked(),
                "work_dir": self.save_to.text().strip(),
                "seconds": frames / max(self.fps, 1),
                "out_format": self.fmt.currentData() if self.fmt.isVisible() else None,
                "resolution": self.res.currentText(), "in": self.inf.value(), "out": self.outf.value()}


def build_report(text):
    """The report window, not yet shown. Split out from show_report so tests
    can build it without blocking on a modal exec()."""
    d = QtWidgets.QDialog()
    try:   # let Qt free it rather than leaving it for interpreter shutdown
        d.setAttribute(_enum(QtCore.Qt, "WidgetAttribute",
                             "WA_DeleteOnClose"), True)
    except Exception:
        pass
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


class SettingsDialog(QtWidgets.QDialog):
    """API keys and the export preset override, written to
    ~/.config/flame-io-gen/config.json (mode 600)."""

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.setWindowTitle("flame-io-gen settings")
        self.resize(560, 220)
        L = QtWidgets.QFormLayout(self)

        self.venice = QtWidgets.QLineEdit(cfg.get("venice_api_key", ""))
        self.google = QtWidgets.QLineEdit(cfg.get("google_api_key", ""))
        self.runway = QtWidgets.QLineEdit(cfg.get("runway_api_key", ""))
        for box, where in ((self.venice, "venice.ai/settings/api"),
                           (self.google, "aistudio.google.com"),
                           (self.runway, "dev.runwayml.com")):
            box.setEchoMode(_PASSWORD)
            box.setPlaceholderText(f"paste your key from {where}")

        L.addRow("Venice key", self.venice)
        L.addRow("Google key", self.google)
        L.addRow("Runway key", self.runway)

        self.work = QtWidgets.QLineEdit(cfg.get("work_dir", ""))
        self.work.setPlaceholderText("where exports and results are written")
        L.addRow("Output folder", self.work)

        self.ca = QtWidgets.QLineEdit(cfg.get("ca_bundle", ""))
        self.ca.setPlaceholderText(
            "optional — CA bundle .pem, if TLS fails behind a corporate VPN")
        L.addRow("CA bundle", self.ca)

        self.preset = QtWidgets.QLineEdit(cfg.get("export_preset", ""))
        self.preset.setPlaceholderText(
            "optional — absolute path to a Flame export preset .xml")
        L.addRow("Export preset", self.preset)

        show = QtWidgets.QCheckBox("Show keys")
        show.toggled.connect(self._toggle_echo)
        L.addRow("", show)

        note = QtWidgets.QLabel(
            "Keys are stored in ~/.config/flame-io-gen/config.json, readable "
            "only by you. A facility-wide key set in FLAME_IOGEN_GOOGLE_KEY "
            "or FLAME_IOGEN_RUNWAY_KEY overrides this.")
        note.setWordWrap(True)
        L.addRow("", note)

        bb = QtWidgets.QDialogButtonBox(_OK | _CANCEL)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        L.addRow(bb)

    def _toggle_echo(self, on):
        mode = _enum(QtWidgets.QLineEdit, "EchoMode", "Normal") if on else _PASSWORD
        for box in (self.venice, self.google, self.runway):
            box.setEchoMode(mode)

    def _save(self):
        self.cfg["venice_api_key"] = self.venice.text().strip()
        self.cfg["google_api_key"] = self.google.text().strip()
        self.cfg["runway_api_key"] = self.runway.text().strip()
        self.cfg["export_preset"] = self.preset.text().strip()
        self.cfg["ca_bundle"] = self.ca.text().strip()
        work = self.work.text().strip()
        if work and work != self.cfg.get("work_dir"):
            self.cfg["work_dir"] = work
            self.cfg["export_combo"] = ""   # re-probe in the new location
        try:                       # a new bundle must take effect at once
            from . import net
        except ImportError:
            import net
        net.reset()
        self.accept()
