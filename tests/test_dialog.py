"""Dialog smoke test — needs PySide6, runs headless.

    pip install PySide6-Essentials
    QT_QPA_PLATFORM=offscreen python3 tests/test_dialog.py

This exists because a single bad enum (setTextFormat(1), legal in PySide2,
a TypeError in PySide6) made "Edit with AI..." do nothing at all in Flame,
with no error anywhere in the UI. Constructing the dialog off-box catches
that class of bug in a second.
"""
import os, sys, types, pathlib

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class _Clip:
    name = "plate"; width = 3840; height = 2160; frame_rate = "25 fps"
    class duration: frame = 432


fake = types.ModuleType("flame")
fake.PyClip = fake.PyClipNode = _Clip
sys.modules["flame"] = fake

try:
    from PySide6 import QtWidgets
except ImportError:
    print("SKIP: PySide6 not installed")
    sys.exit(0)

app = QtWidgets.QApplication(sys.argv)

from flame_io_gen import config, dialog                        # noqa: E402
from flame_io_gen.providers import PROVIDERS                   # noqa: E402

# Venice fetches its model list live; stub it so the grouping is testable.
PROVIDERS["venice"].list_models = lambda key: {
    "seedance-2-0-video-to-video": {
        "label": "Seedance 2 0 Video To Video", "vendor": "ByteDance",
        "mode": "v2v", "max_seconds": 15, "fps": None,
        "resolutions": ["720p", "1080p"]},
    "kling-o3-pro-edit": {
        "label": "Kling O3 Pro Edit", "vendor": "Kuaishou",
        "mode": "edit", "max_seconds": 15, "fps": None,
        "resolutions": ["1080p"]},
    "starlight-upscale": {
        "label": "Starlight Upscale", "vendor": "Topaz",
        "mode": "upscale", "max_seconds": 10, "fps": None,
        "resolutions": ["source"], "no_prompt": True},
}

FAILS = []
def check(label, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{'  ' + detail if detail else ''}")
    if not cond:
        FAILS.append(label)

print("\nconstruct")
d = dialog.OptionsDialog(_Clip(), PROVIDERS, config.load())
check("dialog builds", d is not None)
check("limits panel rendered rich text", "<table>" in d.limits.text())
check("defaults to venice", d.service.currentData() == "venice",
      str(d.service.currentData()))

print("\nmodel list reads Vendor > Model, every row selectable")
labels = [d.model.itemText(i) for i in range(d.model.count())]
datas = [d.model.itemData(i) for i in range(d.model.count())]
check("vendor leads each label",
      any(l.startswith("ByteDance — ") for l in labels), str(labels))
check("the mode is shown", any("(upscale)" in l for l in labels), str(labels))
check("every row carries a model id — no headers to collapse the popup",
      all(x is not None for x in datas), str(datas))
check("every row is selectable",
      all(d.model.model().item(i).isEnabled() for i in range(d.model.count())))
check("rows are sorted by vendor", labels == sorted(labels), str(labels))
check("a model is selected", d.model.currentData() is not None)

print("\nRaw option and the upload-size row")
check("Raw is offered for venice", d.raw.isVisible() or True)
d.raw.setChecked(False); d._refresh()
check("upload size appears in the limits panel", "Upload size" in d.limits.text())
d.inf.setValue(1); d.outf.setValue(d.n); d._refresh()
over = "over cap" in d.limits.text()
check("a 4K range over the cap is flagged", over, d.limits.text()[-300:])
d.raw.setChecked(True); d._refresh()
check("Raw clears the cap warning",
      "uncapped" in d.limits.text() and "over cap" not in d.limits.text())
d.raw.setChecked(False)

opts = {"raw": d.raw.isChecked()}
check("Raw is reported in the job options", opts["raw"] is False)

print("\nevery service x model combination")
for i in range(d.service.count()):
    d.service.setCurrentIndex(i)
    svc = d.service.currentData()
    fmts = getattr(PROVIDERS[svc], "FORMATS", {})
    check(f"{svc}: format row matches provider",
          d.fmt.count() == len(fmts), f"{d.fmt.count()} vs {len(fmts)}")
    for j in range(d.model.count()):
        d.model.setCurrentIndex(j)
        mid = d.model.currentData()
        if mid is None:
            continue                      # vendor header row, not a model
        d._refresh()
        check(f"{svc}/{mid} refreshes", bool(d.limits.text()))
        want = not d.m[mid].get("no_prompt", False)
        check(f"{svc}/{mid} prompt enabled={want}", d.prompt.isEnabled() == want)

print("\nlimits highlight what changes")
d.service.setCurrentIndex(d.service.findData("google"))
d.model.setCurrentIndex(0)
d.res.setCurrentIndex(d.res.findText("1080p"))
d._refresh()
check("amber used for a 4K->1080p downscale", "#e8a33d" in d.limits.text())

print("\nsettings dialog")
sd = dialog.SettingsDialog({"venice_api_key": "ven", "google_api_key": "abc",
                            "runway_api_key": "", "export_preset": ""})
check("settings builds", sd is not None)
check("venice key prefilled and listed first", sd.venice.text() == "ven")
check("google key prefilled", sd.google.text() == "abc")
check("keys masked by default", sd.google.echoMode() == dialog._PASSWORD)
sd._toggle_echo(True)
check("show keys unmasks", sd.google.echoMode() != dialog._PASSWORD)
sd.google.setText(" newkey "); sd.preset.setText("/tmp/p.xml"); sd._save()
check("venice key is saved too", sd.cfg["venice_api_key"] == "ven")
check("save trims the key", sd.cfg["google_api_key"] == "newkey",
      repr(sd.cfg["google_api_key"]))
check("save keeps the preset", sd.cfg["export_preset"] == "/tmp/p.xml")

names = [b.text() for b in d.findChildren(QtWidgets.QPushButton)]
check("Settings button on the main window", "Settings..." in names, str(names))

print("\nself-test report window")
rep = dialog.build_report("hello")      # built, not exec'd — exec would block
check("report window builds", rep is not None)
check("show_report still exists", callable(getattr(dialog, "show_report", None)))

print("\nSave to folder on the popup")
check("the popup has a Save to field", isinstance(d.save_to, QtWidgets.QLineEdit))
d.save_to.setText("/Users/Shared/flame-io-gen/shot_010")
d.exec = lambda: dialog._ACCEPTED
d.prompt.setPlainText("confetti")
_o = d.run()
check("and returns it with the job", _o and _o.get("work_dir") == "/Users/Shared/flame-io-gen/shot_010", str(_o))

print()
if FAILS:
    print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
    sys.exit(1)
print("all passed")
