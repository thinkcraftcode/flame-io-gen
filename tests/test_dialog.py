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

FAILS = []
def check(label, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{'  ' + detail if detail else ''}")
    if not cond:
        FAILS.append(label)

print("\nconstruct")
d = dialog.OptionsDialog(_Clip(), PROVIDERS, config.load())
check("dialog builds", d is not None)
check("limits panel rendered rich text", "<table>" in d.limits.text())
check("defaults to google", d.service.currentData() == "google")

print("\nevery service x model combination")
for i in range(d.service.count()):
    d.service.setCurrentIndex(i)
    svc = d.service.currentData()
    fmts = getattr(PROVIDERS[svc], "FORMATS", {})
    check(f"{svc}: format row matches provider",
          d.fmt.count() == len(fmts), f"{d.fmt.count()} vs {len(fmts)}")
    for j in range(d.model.count()):
        d.model.setCurrentIndex(j)
        d._refresh()
        mid = d.model.currentData()
        check(f"{svc}/{mid} refreshes", bool(d.limits.text()))
        want = not PROVIDERS[svc].list_models("")[mid].get("no_prompt", False)
        check(f"{svc}/{mid} prompt enabled={want}", d.prompt.isEnabled() == want)

print("\nlimits highlight what changes")
d.service.setCurrentIndex(d.service.findData("google"))
d.model.setCurrentIndex(0)
d.res.setCurrentIndex(d.res.findText("1080p"))
d._refresh()
check("amber used for a 4K->1080p downscale", "#e8a33d" in d.limits.text())

print("\nsettings dialog")
sd = dialog.SettingsDialog({"google_api_key": "abc", "runway_api_key": "",
                            "export_preset": ""})
check("settings builds", sd is not None)
check("google key prefilled", sd.google.text() == "abc")
check("keys masked by default", sd.google.echoMode() == dialog._PASSWORD)
sd._toggle_echo(True)
check("show keys unmasks", sd.google.echoMode() != dialog._PASSWORD)
sd.google.setText(" newkey "); sd.preset.setText("/tmp/p.xml"); sd._save()
check("save trims the key", sd.cfg["google_api_key"] == "newkey",
      repr(sd.cfg["google_api_key"]))
check("save keeps the preset", sd.cfg["export_preset"] == "/tmp/p.xml")

names = [b.text() for b in d.findChildren(QtWidgets.QPushButton)]
check("Settings button on the main window", "Settings..." in names, str(names))

print("\nself-test report window")
rep = dialog.build_report("hello")      # built, not exec'd — exec would block
check("report window builds", rep is not None)
check("show_report still exists", callable(getattr(dialog, "show_report", None)))

print()
if FAILS:
    print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
    sys.exit(1)
print("all passed")
