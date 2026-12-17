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

print("\nvenice builds the request to fit the model, and heeds its reply")
import json as _vj, tempfile as _vt, pathlib as _vp
from flame_io_gen import net as _vnet

_REJECT = ('{"details":{"aspect_ratio":{"_errors":["This model does not '
           'support aspect_ratio"]}},"error":"Invalid request parameters",'
           '"issues":[{"code":"custom","message":"This model does not support '
           'aspect_ratio","path":["aspect_ratio"]}]}')

_err = _vnet.HTTPError(400, "Invalid request parameters", _REJECT)
check("the offending field is readable from the reply",
      _err.field_problems() == {"aspect_ratio":
                                "This model does not support aspect_ratio"},
      str(_err.field_problems()))

_sent = []
def _fake_req(url, data=None, headers=None, method=None):
    body = _vj.loads(data) if data else None
    _sent.append((url, body))
    if url.endswith("/video/queue"):
        if "aspect_ratio" in body:
            raise _vnet.HTTPError(400, "Invalid request parameters", _REJECT)
        return _vj.dumps({"queue_id": "q"}).encode()
    return _vj.dumps({"status": "completed",
                      "download_url": "https://x/o.mp4"}).encode()


from flame_io_gen import providers as _pm
_real_req = _pm._req
_pm._req = _fake_req
try:
    _V = _pm.Venice()
    _clip = _vp.Path(_vt.mkdtemp()) / "c.mp4"
    _clip.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"z" * 9000)

    _V._constraints = {"m": {"aspect_ratios": [], "resolutions": ["720p"],
                             "durations": ["2s", "4s"]}}
    _sent.clear()
    _V.run("k", "m", _clip, "p", "720p", lambda m, **kw: None,
           w=1920, h=1080, seconds=2)
    _queues = [b for u, b in _sent if u.endswith("/video/queue")]
    check("a model that takes no aspect_ratio is never sent one",
          all("aspect_ratio" not in b for b in _queues), str(_queues[0].keys()))
    check("it succeeds in a single request", len(_queues) == 1, str(len(_queues)))
    check("duration comes from the model's own list",
          _queues[0]["duration"] == "2s", str(_queues[0]["duration"]))

    _V._constraints = {"m": {"aspect_ratios": ["16:9"], "resolutions": ["720p"],
                             "durations": ["2s"]}}
    _sent.clear()
    _V.run("k", "m", _clip, "p", "720p", lambda m, **kw: None,
           w=1920, h=1080, seconds=2)
    _queues = [b for u, b in _sent if u.endswith("/video/queue")]
    check("when the service rejects a field it is dropped and retried",
          len(_queues) == 2 and "aspect_ratio" not in _queues[1],
          str([sorted(b) for b in _queues]))
    check("the retry is not another blind guess at duration",
          _queues[0]["duration"] == _queues[1]["duration"])
finally:
    _pm._req = _real_req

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

print("\ncodec ranking — H.264 first, other codecs as a fallback")
import tempfile as _tf2, os as _os2
_d2 = _tf2.mkdtemp()
def _mk2(name, body):
    path = _os2.path.join(_d2, name); open(path, "w").write(body); return path

_h264 = _mk2("movie_h264.xml", "<p><codec>H.264</codec><profile>High</profile></p>")
_avchd = _mk2("movie_avchd.xml",
              "<p><codec>H.264</codec>"
              "<pathSuffix>/profiles/x/Baseline_RIM_20Mbits.cdxprof</pathSuffix></p>")
_prores = _mk2("movie_prores.xml", "<p><codec>Apple ProRes 422</codec></p>")
_tiff = _mk2("movie_tiff.xml", "<p><codec>TIFF</codec></p>")

check("plain H.264 ranks first",
      compat._score_preset(_h264) > compat._score_preset(_prores))
check("ProRes is usable, not rejected",
      compat._score_preset(_prores) > -1000, str(compat._score_preset(_prores)))
check("a constrained profile named only in a .cdxprof path is caught",
      compat._score_preset(_avchd) < compat._score_preset(_h264),
      f"{compat._score_preset(_avchd)} vs {compat._score_preset(_h264)}")
check("even a constrained H.264 is tried before ProRes — it needs no "
      "re-encoder",
      compat._score_preset(_avchd) > compat._score_preset(_prores),
      f"{compat._score_preset(_avchd)} vs {compat._score_preset(_prores)}")
check("a still-image codec is rejected", compat._score_preset(_tiff) == -1000)
check("presets are never rewritten",
      not hasattr(compat, "sanitised_preset"))

print("\nthe real preset list from a 2027.2 box ranks correctly")
import tempfile as _rt, os as _ro
_rr = _rt.mkdtemp()
def _real_preset(rel, profile):
    full = _ro.path.join(_rr, "presets/2027.2/export/presets/flame/movie_file", rel)
    _ro.makedirs(_ro.path.dirname(full), exist_ok=True)
    open(full, "w").write("<preset><codec>H.264</codec>"
                          f"<pathSuffix>/profiles/x/{profile}</pathSuffix></preset>")
    return full

with _mock.patch.object(compat, "version", lambda: (2027, 2, 0)):
    _apple = _real_preset("MP4/Apple TV (720p).xml",
                          "MAIN main_apple_4_5mbits.cdxprof")
    _ultra = _real_preset("Panasonic/Panasonic AVC-Ultra (2K).xml",
                          "p2_2k_intra_422.cdxprof")
    _qt720 = _real_preset("QuickTime/QuickTime (H.264 720p 8Mbits).xml",
                          "hdtv_720p_8mbits.cdxprof")
    _iphone_i = _real_preset("MP4/Apple iPhone (1080i).xml",
                             "HIGH high_apple_5mbits.cdxprof")
    s_apple, s_ultra = compat._score_preset(_apple), compat._score_preset(_ultra)
    s_qt, s_int = compat._score_preset(_qt720), compat._score_preset(_iphone_i)

    check("a permissive device profile wins", s_apple > s_ultra and s_apple > s_qt,
          f"apple {s_apple}, ultra {s_ultra}, qt {s_qt}")
    check("the broadcast intra codec that wrote 26MB ranks last",
          s_ultra < s_qt and s_ultra < s_int, f"ultra {s_ultra}")
    check("AVCHD ranks below a permissive profile", s_qt < s_apple)
    check("interlaced ranks below progressive", s_int < s_apple)

    check("a bad pin is dropped", compat.pin_is_sane(_ultra)[0] is False)
    check("the reason names the score", "scores" in compat.pin_is_sane(_ultra)[1])
    check("a good pin is kept", compat.pin_is_sane(_apple)[0] is True)
    check("a pin that vanished is dropped",
          compat.pin_is_sane("/nope/gone.xml")[0] is False)
    check("no pin is fine", compat.pin_is_sane("")[0] is True)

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

print("\npreset ranking basics")
import tempfile as _tfp, os as _osp
_pd = _tfp.mkdtemp()

def _mkpreset(name, body):
    path = _osp.path.join(_pd, name)
    open(path, "w").write(body)
    return path

sc = compat._score_preset
_permissive = _mkpreset("Apple TV (720p).xml",
    "<p><codec>H.264</codec><pathSuffix>/x/main_apple_4_5mbits.cdxprof</pathSuffix></p>")
_avchd = _mkpreset("QuickTime (H.264 720p 8Mbits).xml",
    "<p><codec>H.264</codec><pathSuffix>/x/hdtv_720p_8mbits.cdxprof</pathSuffix></p>")
_interlaced = _mkpreset("Apple iPhone (1080i).xml",
    "<p><codec>H.264</codec><pathSuffix>/x/high_apple_5mbits.cdxprof</pathSuffix></p>")
_proxy = _mkpreset("H.264 Proxy.xml",
    "<p><codec>H.264</codec><pathSuffix>/x/default.cdxprof</pathSuffix></p>")
_stills = _mkpreset("TIFF.xml", "<p><codec>TIFF</codec></p>")

check("a still-image codec is rejected", sc(_stills) == -1000)
check("a permissive profile beats a constrained one",
      sc(_permissive) > sc(_avchd), f"{sc(_permissive)} vs {sc(_avchd)}")
check("interlaced is never the top pick",
      sc(_interlaced) < sc(_permissive),
      f"{sc(_interlaced)} vs {sc(_permissive)}")
check("proxy ranks below a normal device profile",
      sc(_proxy) < sc(_permissive), f"{sc(_proxy)} vs {sc(_permissive)}")

print("\ncodec ranking — H.264 first, other codecs as a fallback")
import tempfile as _tf2, os as _os2
_d2 = _tf2.mkdtemp()
def _mk2(name, body):
    path = _os2.path.join(_d2, name); open(path, "w").write(body); return path

_h264 = _mk2("movie_h264.xml", "<p><codec>H.264</codec><profile>High</profile></p>")
_avchd = _mk2("movie_avchd.xml",
              "<p><codec>H.264</codec>"
              "<pathSuffix>/profiles/x/Baseline_RIM_20Mbits.cdxprof</pathSuffix></p>")
_prores = _mk2("movie_prores.xml", "<p><codec>Apple ProRes 422</codec></p>")
_tiff = _mk2("movie_tiff.xml", "<p><codec>TIFF</codec></p>")

check("plain H.264 ranks first",
      compat._score_preset(_h264) > compat._score_preset(_prores))
check("ProRes is usable, not rejected",
      compat._score_preset(_prores) > -1000, str(compat._score_preset(_prores)))
check("a constrained profile named only in a .cdxprof path is caught",
      compat._score_preset(_avchd) < compat._score_preset(_h264),
      f"{compat._score_preset(_avchd)} vs {compat._score_preset(_h264)}")
check("even a constrained H.264 is tried before ProRes — it needs no "
      "re-encoder",
      compat._score_preset(_avchd) > compat._score_preset(_prores),
      f"{compat._score_preset(_avchd)} vs {compat._score_preset(_prores)}")
check("a still-image codec is rejected", compat._score_preset(_tiff) == -1000)
check("presets are never rewritten",
      not hasattr(compat, "sanitised_preset"))

print("\nthe real preset list from a 2027.2 box ranks correctly")
import tempfile as _rt, os as _ro
_rr = _rt.mkdtemp()
def _real_preset(rel, profile):
    full = _ro.path.join(_rr, "presets/2027.2/export/presets/flame/movie_file", rel)
    _ro.makedirs(_ro.path.dirname(full), exist_ok=True)
    open(full, "w").write("<preset><codec>H.264</codec>"
                          f"<pathSuffix>/profiles/x/{profile}</pathSuffix></preset>")
    return full

with _mock.patch.object(compat, "version", lambda: (2027, 2, 0)):
    _apple = _real_preset("MP4/Apple TV (720p).xml",
                          "MAIN main_apple_4_5mbits.cdxprof")
    _ultra = _real_preset("Panasonic/Panasonic AVC-Ultra (2K).xml",
                          "p2_2k_intra_422.cdxprof")
    _qt720 = _real_preset("QuickTime/QuickTime (H.264 720p 8Mbits).xml",
                          "hdtv_720p_8mbits.cdxprof")
    _iphone_i = _real_preset("MP4/Apple iPhone (1080i).xml",
                             "HIGH high_apple_5mbits.cdxprof")
    s_apple, s_ultra = compat._score_preset(_apple), compat._score_preset(_ultra)
    s_qt, s_int = compat._score_preset(_qt720), compat._score_preset(_iphone_i)

    check("a permissive device profile wins", s_apple > s_ultra and s_apple > s_qt,
          f"apple {s_apple}, ultra {s_ultra}, qt {s_qt}")
    check("the broadcast intra codec that wrote 26MB ranks last",
          s_ultra < s_qt and s_ultra < s_int, f"ultra {s_ultra}")
    check("AVCHD ranks below a permissive profile", s_qt < s_apple)
    check("interlaced ranks below progressive", s_int < s_apple)

    check("a bad pin is dropped", compat.pin_is_sane(_ultra)[0] is False)
    check("the reason names the score", "scores" in compat.pin_is_sane(_ultra)[1])
    check("a good pin is kept", compat.pin_is_sane(_apple)[0] is True)
    check("a pin that vanished is dropped",
          compat.pin_is_sane("/nope/gone.xml")[0] is False)
    check("no pin is fine", compat.pin_is_sane("")[0] is True)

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

_AVCHD = "<preset><codec>H.264</codec><profile>H264_AVCHD_20</profile></preset>"

check("codec is read from the XML, not the filename",
      "AVCHD" in compat.preset_codec(_mkpreset("anything.xml", _AVCHD)),
      compat.preset_codec(_mkpreset("anything.xml", _AVCHD)))
check("a preset that names its codec only inside is still found",
      compat._score_preset(_mkpreset(
          "QuickTime (Movie).xml",
          "<p><codec>H.264</codec>"
          "<pathSuffix>/x/default.cdxprof</pathSuffix></p>")) > -1000)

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

print("\ntranscode — Flame's export is normalised before it is sent")
from flame_io_gen import transcode as _tc
check("target height clamps to the source", _tc.target_height("4k", 1080) == 1080)
check("a smaller target is honoured", _tc.target_height("720p", 2160) == 720)
check("'source' leaves the frame alone", _tc.target_height("source", 1080) is None)
check("an unknown label leaves the frame alone",
      _tc.target_height("weird", 1080) is None)
import tempfile as _tct, os as _tco
_tmp = _tct.mkdtemp()
_fake = _tco.path.join(_tmp, "in.mov")
open(_fake, "wb").write(b"\x00\x00\x00\x20ftypqt  " + b"z" * 9000)
_out, _note = _tc.to_h264(_fake, _tco.path.join(_tmp, "out.mp4"))
check("a file ffmpeg cannot read is passed through, not lost",
      _tco.path.exists(str(_out)), f"{_out} / {_note}")
check("the reason is explained", bool(_note), _note)

print("  -- a small export skips the re-encode entirely --")
_small = _tco.path.join(_tmp, "small.mov")
open(_small, "wb").write(b"\x00\x00\x00\x20ftypqt  " + b"z" * 2_000_000)
_must, _mb = _tc.needed(_small, 25)
check("a 2 MB export needs no ffmpeg", _must is False, f"{_mb:.1f} MB")
_big = _tco.path.join(_tmp, "big.mov")
open(_big, "wb").write(b"\x00\x00\x00\x20ftypqt  " + b"z" * 26_000_000)
check("a 26 MB export does need re-encoding", _tc.needed(_big, 25)[0] is True)
check("base64 overhead is allowed for",
      _tc.needed(_big, 40)[0] is False and _tc.needed(_big, 30)[0] is True,
      f"{_tc.needed(_big, 30)}")

_real_find = _tc.find_ffmpeg
_tc.find_ffmpeg = lambda: None
try:
    _tc.to_h264(_big, _tco.path.join(_tmp, "out2.mp4"))
    _raised = ""
except RuntimeError as exc:
    _raised = str(exc)
finally:
    _tc.find_ffmpeg = _real_find
check("a missing ffmpeg stops a too-large job rather than uploading it",
      "too large to send" in _raised, _raised[:90])
check("the message suggests fixes that need no admin rights",
      "shorten the range" in _raised and "Settings" in _raised)
check("the search path is reportable", len(_tc.searched()) > 5)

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
actions_mod = importlib.import_module("flame_io_gen.actions")

# The bug this guards: an action was written, tested, and never added to the
# menu, because the insertion was a string replace that silently missed.
check("every action in the table is in the menu",
      {label for label, *_ in actions_mod._MENU} == set(acts),
      str(set(acts) ^ {label for label, *_ in actions_mod._MENU}))
check("every handler the table names exists",
      all(callable(getattr(actions_mod, h, None))
          for _, h, _, _ in actions_mod._MENU))
check("List Export Presets is reachable", "List Export Presets" in acts,
      str(sorted(acts)))
check("Edit with AI is top level and first",
      "hierarchy" not in acts["Edit with AI..."]
      and acts["Edit with AI..."]["order"] == 1)
for t in ("Test Export Only", "Test Connection", "List Export Presets",
          "Run Self Test"):
    check(f"{t} sits under Testing",
          acts.get(t, {}).get("hierarchy") == ["Testing"],
          str(acts.get(t, {}).get("hierarchy")))
check("orders are unique and sequential",
      sorted(a["order"] for a in acts.values()) == list(range(1, len(acts) + 1)))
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
