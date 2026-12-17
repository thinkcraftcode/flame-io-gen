"""Offline checks — run without Flame, without network, without API keys.

    python3 tests/test_offline.py

Catches the dumb breakages (import errors, bad fallbacks, limits arithmetic)
before the package ever reaches a Flame box.
"""
import os, sys, types, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# --- stub the flame module so the package imports off-box -------------------
class _FakeClip:
    name = "A001_C003_plate"
    width, height = 3840, 2160
    frame_rate = "25 fps"
    class duration:            # Flame wraps frame counts
        frame = 432

fake = types.ModuleType("flame")
fake.PyClip = _FakeClip
fake.PyClipNode = _FakeClip
sys.modules["flame"] = fake

from flame_io_gen import compat, models                      # noqa: E402

FAILS = []
def check(label, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{'  ' + detail if detail else ''}")
    if not cond:
        FAILS.append(label)

print("\ncompat degrades cleanly with a stub flame module")
check("version() returns a triple", compat.version() == (0, 0, 0))
check("at_least() is False when unknown", compat.at_least(2027, 2) is False)
check("notify() does not raise", compat.notify("test") is None)
check("find_movie_preset() returns None", compat.find_movie_preset() is None)

print("\nclip_info parses Flame's wrapped types")
info = compat.clip_info(_FakeClip())
check("width", info["width"] == 3840, str(info["width"]))
check("height", info["height"] == 2160, str(info["height"]))
check("fps from '25 fps' string", info["fps"] == 25.0, str(info["fps"]))
check("frames from duration.frame", info["frames"] == 432, str(info["frames"]))

print("\nclip_info survives a clip with nothing on it")
bare = compat.clip_info(types.SimpleNamespace())
check("falls back to 1920x1080", (bare["width"], bare["height"]) == (1920, 1080))
check("falls back to 24 fps", bare["fps"] == 24.0)

print("\npre-flight limits")
omni = models.KNOWN["gemini-omni-1.2-flash"]
rows = models.preflight(3840, 2160, 25.0, 432, omni, "1080p")
flags = {r[0]: r[3] for r in rows}
check("downscale flagged", flags["Resolution"] is True)
check("25 -> 24 fps flagged", flags["Frame rate"] is True)
check("17.3s -> 15s flagged", flags["Duration"] is True)

same = models.preflight(1920, 1080, 24.0, 240, omni, "1080p")
check("nothing flagged when it all fits",
      not any(r[3] for r in same), str([r[3] for r in same]))

print("\nproviders")
from flame_io_gen.providers import PROVIDERS, DEFAULT       # noqa: E402
check("venice is the default", DEFAULT == "venice", DEFAULT)
check("google and runway are still available",
      {"google", "runway"} <= set(PROVIDERS), str(sorted(PROVIDERS)))
for name, prov in PROVIDERS.items():
    for m in ("list_models", "run", "download"):
        check(f"{name}.{m}", callable(getattr(prov, m, None)))
    check(f"{name}.key_name", isinstance(getattr(prov, "key_name", None), str))

rw = PROVIDERS["runway"]
check("ruby appears in runway models", "ruby" in rw.list_models(""))
check("ruby needs no prompt", rw.list_models("")["ruby"].get("no_prompt") is True)
check("16:9 picks 1280:720", rw._ratio(1920, 1080) == "1280:720",
      rw._ratio(1920, 1080))
check("9:16 picks 720:1280", rw._ratio(1080, 1920) == "720:1280",
      rw._ratio(1080, 1920))

print("\nvenice — video-input models only, grouped by vendor")
V = PROVIDERS["venice"]
check("no key returns no models, without a network call", V.list_models("") == {})

for mid, vendor in (("seedance-2-0-video-to-video", "ByteDance"),
                    ("kling-o3-pro-reference-to-video", "Kuaishou"),
                    ("ltx-video-2-3-fast", "Lightricks"),
                    ("totally-new-family-v2v", "Totally")):
    check(f"vendor of {mid}", V._vendor_for(mid) == vendor, V._vendor_for(mid))

modes = {
    "seedance-2-0-video-to-video": "v2v",
    "happywan-edit": "edit",
    "starlight-upscale": "upscale",
    "seedance-2-0-text-to-video-basic": None,
    "kling-o3-pro-image-to-video": None,
    "kling-o3-pro-reference-to-video": None,
}
for mid, want in modes.items():
    got = V._mode_for(mid, {})
    check(f"mode of {mid} is {want}", got == want, str(got))
check("text/image/reference-only models are excluded",
      all(V._mode_for(m, {}) is None for m in
          ("x-text-to-video", "x-image-to-video", "x-reference-to-video")))
check("capability data can promote a model the id does not describe",
      V._mode_for("mystery-model", {"modes": ["Video to Video"]}) == "v2v")

print("\nupload-size estimate drives the cap")
est_720 = models.encoded_estimate_mb(1280, 720, 2)
est_4k = models.encoded_estimate_mb(4608, 3164, 10)
check("720p/2s is small", est_720 < 5, f"{est_720:.1f} MB")
check("4K/10s is over the 25 MB default cap", est_4k > 25, f"{est_4k:.1f} MB")
check("base64 overhead is included", est_720 > 8 * 2 / 8, f"{est_720:.1f}")

print("\nconfig")
os.environ["FLAME_IOGEN_GOOGLE_KEY"] = "env-override"
from flame_io_gen import config                              # noqa: E402
check("env var overrides the file", config.load()["google_api_key"] == "env-override")
del os.environ["FLAME_IOGEN_GOOGLE_KEY"]

print("\nself-test probe")
report = compat.probe(_FakeClip())
check("probe mentions the preset", "H.264 preset" in report)
check("probe reports the clip", "selected clip type" in report)

print("\npresets from the running version win; any other folder loses")
import unittest.mock as _mock
PRESET = ("/opt/Autodesk/presets/{v}/export/presets/flame/movie_file/"
          "QuickTime/QuickTime (H.264 720p 8Mbits).xml")
with _mock.patch.object(compat, "version", lambda: (2027, 2, 0)):
    cur   = compat._score_preset(PRESET.format(v="2027.2"))
    other = compat._score_preset(PRESET.format(v="2030.1"))
check("running version's preset wins", cur > other, f"{cur} vs {other}")
check("the mismatch penalty is decisive", cur - other >= 1000, str(cur - other))

print("\nexport source unwrapping")
class _Node:                      # what a Batch selection looks like
    def __init__(self):
        self.name = "node"
        self.clip = types.SimpleNamespace(name="inner")   # the PyClip inside
cands = compat.exportable_sources(_Node())
check("node itself is tried first",
      cands[0][0] == "self" and isinstance(cands[0][1], _Node))
check("its .clip is tried too",
      any(label == "clip" and getattr(obj, "name", "") == "inner"
          for label, obj in cands), str(cands))
check("every candidate is labelled for the cache",
      all(isinstance(l, str) and l for l, _ in cands))
check("plain clip yields just itself",
      len(compat.exportable_sources(types.SimpleNamespace(name="c"))) == 1)

print("\npreset pattern flattening — the source of Flame's modal")
import tempfile as _tf2, os as _os2
_x = """<?xml version='1.0'?><preset><name>QuickTime (H.264)</name>
<namePattern>&lt;name&gt;/&lt;version&gt;/&lt;name&gt;</namePattern>
<pathPattern>&lt;project&gt;/&lt;shot&gt;</pathPattern>
<codec>H.264</codec></preset>"""
_d = _tf2.mkdtemp(); _p = _os2.path.join(_d, "p.xml"); open(_p, "w").write(_x)
pats = dict(compat.preset_patterns(_p))
check("name pattern is found", "namePattern" in pats, str(sorted(pats)))
check("path pattern is found", "pathPattern" in pats)
out, note = compat.sanitised_preset(_p)
check("a flattened copy is written", out != _p)
body = open(out).read()
check("no directory components remain in the name pattern",
      "<name>/<version>" not in body)
check("the path pattern is emptied, not just shortened",
      "<shot>" not in body and "<project>" not in body, body)
check("the original preset on disk is never modified",
      dict(compat.preset_patterns(_p))["namePattern"] == "<name>/<version>/<name>")
_clean = _os2.path.join(_d, "clean.xml")
open(_clean, "w").write("<?xml version='1.0'?><preset>"
                        "<namePattern>&lt;name&gt;</namePattern></preset>")
check("a preset with no directory components is used as-is",
      compat.sanitised_preset(_clean)[0] == _clean)
check("an unreadable preset falls back to itself",
      compat.sanitised_preset(_os2.path.join(_d, "missing.xml"))[0]
      .endswith("missing.xml"))

print("\na stub file is not a successful export")
import tempfile as _tfe, os as _ose
_ed = _tfe.mkdtemp()
_empty = _ose.path.join(_ed, "empty.mov"); open(_empty, "wb").close()
_stub = _ose.path.join(_ed, "stub.mov"); open(_stub, "wb").write(b"x" * 100)
_junk = _ose.path.join(_ed, "junk.mov"); open(_junk, "wb").write(b"y" * 9000)
_real = _ose.path.join(_ed, "real.mov")
open(_real, "wb").write(b"\x00\x00\x00\x20ftypqt  " + b"z" * 9000)

check("a zero-byte file is rejected", compat.playable(_empty)[0] is False)
check("a tiny file is rejected", compat.playable(_stub)[0] is False)
check("a large file with no movie header is rejected",
      compat.playable(_junk)[0] is False, compat.playable(_junk)[1])
check("a real movie passes", compat.playable(_real)[0] is True,
      compat.playable(_real)[1])
check("the reason is reported", "bytes" in compat.playable(_stub)[1])

print("\nlimits panel tolerates any resolution label")
spec = {"max_seconds": 10, "fps": None, "resolutions": ["480p"]}
for label in ("480p", "540p", "2160p", "4k", "source", "weird-label", ""):
    try:
        rows = models.preflight(1920, 1080, 24.0, 48, spec, label)
        ok = len(rows) == 3
    except Exception as exc:
        ok = False
        rows = exc
    check(f"resolution {label!r} does not raise", ok, str(rows))
check("a model with no fps cap does not flag the frame rate",
      models.preflight(1920, 1080, 23.976, 48, spec, "1080p")[1][3] is False)

print("\nexport output folder")
import tempfile as _tf
with _tf.TemporaryDirectory() as _td:
    j = config.job_dir({"work_dir": _td}, "job1")
    check("job folder is created", j.is_dir())
    check("writability is proven before Flame sees it", not (j / ".writable").exists())
check("default output lives under Documents",
      "Documents" in config.DEFAULTS["work_dir"], config.DEFAULTS["work_dir"])
check("the old home-directory path is migrated",
      config.load()["work_dir"] not in config._OLD_WORK_DIRS)

print("\npreset ranking — interlaced and AVCHD must never win")
import tempfile as _tfp, os as _osp
_pd = _tfp.mkdtemp()

def _mkpreset(name, body):
    path = _osp.path.join(_pd, name)
    open(path, "w").write(body)
    return path

_PLAIN = "<preset><codec>H.264</codec><profile>High</profile></preset>"
_AVCHD = "<preset><codec>H.264</codec><profile>H264_AVCHD_20</profile></preset>"

sc = compat._score_preset
cases = [
    ("QuickTime (H.264 1080i 10Mbits).xml",             "interlaced", _PLAIN),
    ("QuickTime (H.264 Source Resolution 50Mbits).xml", "source res", _PLAIN),
    ("QuickTime (H.264 1080p 50Mbits).xml",             "locked 1080p", _PLAIN),
    ("QuickTime (H.264 Proxy 2Mbits).xml",              "proxy", _PLAIN),
    ("QuickTime (ProRes 422).xml",                      "not h264",
     "<preset><codec>ProRes</codec></preset>"),
    ("QuickTime (H.264 720p 8Mbits).xml",               "avchd 720p", _AVCHD),
]
scores = {label: sc(_mkpreset(name, body)) for name, label, body in cases}
check("non-h264 rejected", scores["not h264"] == -1000)
check("source res beats locked 1080p",
      scores["source res"] > scores["locked 1080p"],
      f"{scores['source res']} vs {scores['locked 1080p']}")
check("locked progressive beats interlaced",
      scores["locked 1080p"] > scores["interlaced"],
      f"{scores['locked 1080p']} vs {scores['interlaced']}")
check("interlaced is never the top pick",
      scores["interlaced"] < max(v for v in scores.values() if v > -1000),
      str(scores))
check("proxy ranks low", scores["proxy"] < scores["source res"])
check("AVCHD loses to a plain H.264 profile",
      scores["avchd 720p"] < scores["locked 1080p"],
      f"{scores['avchd 720p']} vs {scores['locked 1080p']}")
check("AVCHD even loses to interlaced — it refuses ordinary 24.000p plates",
      scores["avchd 720p"] < scores["interlaced"],
      f"{scores['avchd 720p']} vs {scores['interlaced']}")
check("codec is read from the XML, not the filename",
      "AVCHD" in compat.preset_codec(_mkpreset("anything.xml", _AVCHD)),
      compat.preset_codec(_mkpreset("anything.xml", _AVCHD)))
check("a preset that only names its codec inside is still found",
      sc(_mkpreset("QuickTime (Movie).xml", _PLAIN)) > -1000)

print("\nTLS — verification must never be silently disabled")
from flame_io_gen import net as _net
ctx = _net.context()
import ssl as _ssl
check("verification stays on", ctx.verify_mode == _ssl.CERT_REQUIRED,
      str(ctx.verify_mode))
check("hostname checking stays on", ctx.check_hostname is True)
check("the bundle in use is named", bool(_net.ca_source()), _net.ca_source())
check("no code path disables verification",
      "CERT_NONE" not in (ROOT / "flame_io_gen" / "net.py").read_text())
check("an SSL error gets an actionable explanation",
      "keychain" in _net.explain(Exception("CERTIFICATE_VERIFY_FAILED")))
check("a non-SSL error is passed through unchanged",
      _net.explain(Exception("boom")) == "boom")

print("\nthread safety — this class of bug ABORTS Flame, it does not raise")
import ast as _ast, threading as _th

src = (ROOT / "flame_io_gen" / "actions.py").read_text()
tree = _ast.parse(src)
fns = {n.name: n for n in _ast.walk(tree) if isinstance(n, _ast.FunctionDef)}

def calls_in(fn):
    out = set()
    for n in _ast.walk(fn):
        if isinstance(n, _ast.Call):
            f = n.func
            if isinstance(f, _ast.Attribute):
                out.add(f.attr)
            elif isinstance(f, _ast.Name):
                out.add(f.id)
    return out

worker = calls_in(fns["_run_job"])
check("_run_job never exports (that crashed Flame)",
      "export_clip" not in worker, str(sorted(worker)))
check("_run_job imports back via the main-thread marshaller",
      "import_to_batch" in worker, str(sorted(worker)))
check("_launch does the export itself, on the main thread",
      "export_clip" in calls_in(fns["_launch"]))
launch_src = _ast.get_source_segment(src, fns["_launch"]) or ""
check("export precedes the thread start in _launch",
      launch_src.index("export_clip") < launch_src.index("Thread("))

err = {}
def _offthread():
    try:
        compat.export_clip(object(), "/tmp/nope")
    except Exception as exc:
        err["msg"] = str(exc)
t = _th.Thread(target=_offthread); t.start(); t.join()
check("export_clip refuses to run off the main thread",
      "main thread" in err.get("msg", ""), err.get("msg", "no error raised"))

marshalled = []
_real = compat.on_main_thread
compat.on_main_thread = lambda fn: marshalled.append(fn)
t = _th.Thread(target=lambda: compat.notify("from a worker")); t.start(); t.join()
compat.on_main_thread = _real
check("notify from a worker is marshalled to the main thread",
      len(marshalled) == 1, str(len(marshalled)))

print("\nhook registration — the thing that was silently failing")
import importlib, subprocess                                  # noqa: E402

hook = importlib.import_module("flame_io_gen_hook")
check("flame_io_gen_hook imports", hook is not None)
check("exposes get_batch_custom_ui_actions",
      callable(getattr(hook, "get_batch_custom_ui_actions", None)))
check("exposes get_media_panel_custom_ui_actions",
      callable(getattr(hook, "get_media_panel_custom_ui_actions", None)))
check("package imported cleanly (no fallback menu)", hook._ERROR is None,
      (hook._ERROR or "").splitlines()[-1] if hook._ERROR else "")

menu = hook.get_batch_custom_ui_actions()
check("menu is a list of one group", isinstance(menu, list) and len(menu) == 1)
check("group is named AI", menu[0]["name"] == "AI", menu[0]["name"])

acts = {a["name"]: a for a in menu[0]["actions"]}
check("Edit with AI is top level",
      "Edit with AI..." in acts and "hierarchy" not in acts["Edit with AI..."])
for t in ("Test Export Only", "Test Connection", "Run Self Test"):
    check(f"{t} sits under Testing",
          acts.get(t, {}).get("hierarchy") == ["Testing"],
          str(acts.get(t, {}).get("hierarchy")))
check("Edit with AI is ordered first",
      acts["Edit with AI..."]["order"] == 1)
check("testing entries are ordered",
      [acts[t]["order"] for t in
       ("Test Export Only", "Test Connection", "Run Self Test")] == [1, 2, 3])
for a in menu[0]["actions"]:
    check(f"{a['name']} has isVisible+execute",
          callable(a.get("isVisible")) and callable(a.get("execute")))

check("actions.py does NOT define the hook names",
      not any(hasattr(importlib.import_module("flame_io_gen.actions"), n)
              for n in ("get_batch_custom_ui_actions",
                        "get_media_panel_custom_ui_actions")))

print("\nloose-module import — how Flame actually scans the folder")
# Flame imports each .py it finds as a top-level module. Relative imports die
# there, which is exactly what hid the menu. Each module must survive it.
for mod in ("compat", "models", "client", "config", "providers", "actions"):
    r = subprocess.run(
        [sys.executable, "-c",
         "import sys,types;"
         "f=types.ModuleType('flame');"
         "f.PyClip=f.PyClipNode=type('C',(),{});"
         "sys.modules['flame']=f;"
         f"sys.path.insert(0,{str(ROOT / 'flame_io_gen')!r});"
         f"import {mod}"],
        capture_output=True, text=True)
    check(f"{mod}.py imports standalone", r.returncode == 0,
          r.stderr.strip().splitlines()[-1] if r.returncode else "")

print()
if FAILS:
    print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
    sys.exit(1)
print("all passed")
