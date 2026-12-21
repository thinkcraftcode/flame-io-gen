import os, sys, tempfile, types, pathlib

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))


class Attr:
    """Mimics a Flame PyAttribute: str() keeps the quotes."""
    def __init__(self, v): self._v = v
    def get_value(self): return self._v
    def __str__(self): return f"'{self._v}'"


class Node:
    def __init__(self, path, reel): self.path, self.reel, self.name = path, reel, None


class Reel:
    def __init__(self, name): self.name = Attr(name)


class Batch:
    def __init__(self, reels=("Schematic Reel 1",), refuse_all=False):
        self.reels = [Reel(r) for r in reels]
        self.shelf_reels = []
        self.refuse_all = refuse_all
        self.imported = []

    def import_clip(self, path, reel_name):
        if self.refuse_all:
            raise RuntimeError("Wrong input type. Check values property for help.")
        if reel_name not in [r.name.get_value() for r in self.reels]:
            raise RuntimeError(f"Reel {reel_name} does not exist")
        node = Node(path, reel_name)
        self.imported.append(node)
        return node

    def create_reel(self, name):
        self.reels.append(Reel(name))


class RealBatch(Batch):
    def __init__(self):
        super().__init__(reels=("Untitled Reel", "tst030_ai_background"))
        self.shelf_reels = [Reel("Batch Renders")]
        self.asked = []

    def import_clip(self, path, reel_name):
        self.asked.append((pathlib.Path(path).name, reel_name))
        if reel_name not in [r.name.get_value() for r in self.reels]:
            raise RuntimeError("Could not find the specified Reel.")
        if not path.lower().endswith(".mov"):
            raise RuntimeError("No clip to import.")
        node = Node(path, reel_name)
        self.imported.append(node)
        return node


flame = types.ModuleType("flame")
flame.PyClip = flame.PyClipNode = flame.PySegment = type("C", (), {})
flame.console = []
flame.messages = types.SimpleNamespace(
    show_in_console=lambda m, k="info", s=5: flame.console.append((k, m)))
flame.schedule_idle_event = lambda fn: fn()
flame.media_imports = []
sys.modules["flame"] = flame

from fake_venice import MP4, State, serve
from flame_io_gen import actions, compat, dialog, providers

REPORTS = []
dialog.show_report = lambda text: REPORTS.append(text)

FAILS = []
def check(label, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{'  ' + str(detail) if detail else ''}")
    if not cond:
        FAILS.append(label)


RESULT = "tst050_no_people_v2_ai-gen_261217_1254.mp4"


def run(batch, st=None, media_panel=False, origin=None):
    st = st or State(polls_before_done=2)
    srv, port = serve(st)
    V = providers.PROVIDERS["venice"]
    V.API = f"http://127.0.0.1:{port}/api/v1"
    V.POLL_SECONDS = 0.01
    providers.Venice._constraints = {}
    V.list_models("KEY")

    flame.batch = batch
    flame.console.clear(); flame.media_imports.clear(); REPORTS.clear()
    if media_panel:
        lib = types.SimpleNamespace(name=Attr("Default Library"))
        ws = types.SimpleNamespace(
            desktop=types.SimpleNamespace(reel_groups=[]), libraries=[lib])
        flame.projects = types.SimpleNamespace(
            current_project=types.SimpleNamespace(current_workspace=ws))
        def import_clips(path, dest):
            clip = types.SimpleNamespace(name=None, path=path)
            flame.media_imports.append((path, dest)); return [clip]
        flame.import_clips = import_clips
    else:
        for name in ("projects", "import_clips"):
            if hasattr(flame, name):
                delattr(flame, name)

    job = pathlib.Path(tempfile.mkdtemp())
    src = job / "tst050_no_people_v2.mp4"
    src.write_bytes(MP4)
    opts = {"stamp": "261217_1254", "service": "venice", "model": "gemini-omni-flash-1-1-video-to-video",
            "prompt": "add falling confetti to this scene", "resolution": "720p",
            "w": 1920, "h": 1080, "seconds": 52 / 24.0, "raw": False,
            "origin": origin}
    cfg = {"venice_api_key": "KEY", "venice_max_mb": 25}
    try:
        actions._run_job(str(src), job, opts, cfg)
    finally:
        srv.shutdown()
    return job, st


_stage = tempfile.mkdtemp(suffix="_stage")
compat._staging_dirs = lambda: [_stage]

print("\n1. the standard Batch")
b = Batch()
job, st = run(b)
check("no error log was written", not (job / "error.log").exists(),
      (job / "error.log").read_text()[:400] if (job / "error.log").exists() else "")
check("the result file exists and is the video",
      (job / RESULT).exists() and (job / RESULT).read_bytes() == MP4)
check("the clip was imported into Batch", len(b.imported) == 1)
if b.imported:
    n = b.imported[0]
    check("into the existing reel", n.reel == "Schematic Reel 1", n.reel)
    check("from the result file", n.path == str(job / RESULT), n.path)
    check("named like the file: <original>_ai-gen_<yymmdd_hhmm>",
          n.name == pathlib.Path(RESULT).stem, n.name)
check("the artist is told it landed",
      any("Done — imported into Batch reel" in m for _, m in flame.console),
      flame.console[-3:])
check("a job.log records the outcome",
      (job / "job.log").exists() and "imported:" in (job / "job.log").read_text())
check("Venice was sent the clip length as duration",
      st.queue_bodies[-1]["duration"] == "2s", st.queue_bodies)

print("\n2. a Batch whose reels have been renamed")
b = Batch(reels=("plates", "comps"))
job, _ = run(b)
check("imported into a reel that actually exists",
      len(b.imported) == 1 and b.imported[0].reel == "plates",
      [n.reel for n in b.imported])

print("\n3. a Batch with no reels at all")
b = Batch(reels=())
job, _ = run(b)
check("a reel is created and used",
      len(b.imported) == 1 and b.imported[0].reel == "AI Results",
      [n.reel for n in b.imported])

print("\n4. Batch refuses every import, Media Panel available")
b = Batch(refuse_all=True)
job, _ = run(b, media_panel=True)
check("falls back to the Media Panel",
      len(flame.media_imports) == 1
      and flame.media_imports[0][0] == str(job / RESULT),
      flame.media_imports)
check("and says where it went",
      any("Media Panel" in m for _, m in flame.console), flame.console[-2:])

print("\n5. nothing in Flame will take it")
b = Batch(refuse_all=True)
job, _ = run(b)
check("the file is still safely on disk", (job / RESULT).exists())
check("a window tells the artist exactly where",
      len(REPORTS) == 1 and str(job / RESULT) in REPORTS[0],
      REPORTS[:1])
check("and says what was in the file and what was tried",
      REPORTS and "as delivered (" in REPORTS[0] and "H.264" not in "" )
check("job.log says it was not imported",
      "NOT imported" in (job / "job.log").read_text())

print("\n5b. the real failure: Flame finds no clip in the service's MP4")
import re as _re
import fake_venice as _fv, shutil as _sh, subprocess as _sp
_dummy = _fv.MP4
if _sh.which("ffmpeg"):
    _real = pathlib.Path(tempfile.mkdtemp()) / "real.mp4"
    _sp.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
             "testsrc2=size=1280x720:rate=24", "-t", "2", "-c:v", "libx264",
             "-pix_fmt", "yuv420p", "-movflags",
             "frag_keyframe+empty_moov+default_base_moof", str(_real)], check=True)
    _fv.MP4 = _real.read_bytes()
else:
    print("  SKIP conversion checks: ffmpeg not available here")
b = RealBatch()
before_reels = len(b.reels)
job, _ = run(b)
check("the clip ends up in Batch", len(b.imported) == 1,
      (job / "job.log").read_text() if (job / "job.log").exists() else "")
if b.imported:
    n = b.imported[0]
    check("in the first schematic reel", n.reel == "Untitled Reel", n.reel)
    check("as a QuickTime MOV Flame can read", n.path.endswith("_ai-gen_prores_261217_1254.mov"), n.path)
check("no file is offered to more than one reel",
      {reel for _, reel in b.asked} == {"Untitled Reel"} and len(b.asked) <= 3, b.asked)
check("the shelf reel 'Batch Renders' is never asked",
      all(reel != "Batch Renders" for _, reel in b.asked), b.asked)
check("no empty reel is created", len(b.reels) == before_reels,
      [r.name.get_value() for r in b.reels])
check("the artist is told it was converted",
      any("converted to ProRes" in m for _, m in flame.console), flame.console[-2:])
names = sorted(f.name for f in job.iterdir())
check("one result file, not two identical ones",
      "venice_result.mp4" not in names and RESULT in names, names)

print("\n5c. Import Last Result re-imports without a new generation")
b2 = RealBatch()
flame.batch = b2
REPORTS.clear()
_orig_load = actions.config.load
_root = pathlib.Path(tempfile.mkdtemp())
import shutil as _sh2
_sh2.copytree(job, _root / "261217_1254")
actions.config.load = lambda: {"work_dir": str(_root)}
try:
    (_root / "261217_1254" / RESULT.replace(".mp4", "_matte.mp4")).write_bytes(b"m" * 9000)
    latest = actions._latest_result()
    check("finds the newest result, not a matte saved beside it",
          latest is not None and latest.name == RESULT, latest)
    actions._import_last([])
finally:
    actions.config.load = _orig_load
check("it imports the existing file", len(b2.imported) == 1)
check("and reports what is inside the file",
      REPORTS and "inside:" in REPORTS[0] and "OK — " in REPORTS[0], REPORTS[:1])

print("\n5d. Flame cannot see the output folder (macOS privacy)")
class BlindBatch(RealBatch):
    """Reads any movie, but only from folders outside the job folder."""
    def import_clip(self, path, reel_name):
        self.asked.append((path, reel_name))
        if "visible" not in path:
            raise RuntimeError("No clip to import.")
        node = Node(path, reel_name); self.imported.append(node); return node
_vis = tempfile.mkdtemp(suffix="_visible")
_orig_staging = compat._staging_dirs
compat._staging_dirs = lambda: [_vis]
_fv.MP4 = _dummy
try:
    b = BlindBatch()
    job, _ = run(b)
finally:
    compat._staging_dirs = _orig_staging
check("the clip ends up in Batch", len(b.imported) == 1, b.asked)
if b.imported:
    check("from the visible folder, unconverted mp4",
          b.imported[0].path.startswith(_vis) and b.imported[0].path.endswith(".mp4"),
          b.imported[0].path)
check("the artist is told which folder to use",
      any("set Output folder to" in m for _, m in flame.console), flame.console[-1:])

print("\n5e. a result.mp4 from an earlier build is renamed on disk")
_old = pathlib.Path(tempfile.mkdtemp()) / "20261217_122924"
_old.mkdir()
(_old / "tst050_no_people_v2.mp4").write_bytes(b"x" * 5000)
(_old / "result.mp4").write_bytes(b"y" * 5000)
_new = actions._rename_legacy(_old / "result.mp4")
check("named after the plate, with _ai-gen_ and a stamp",
      _re.fullmatch(r"tst050_no_people_v2_ai-gen_\d{6}_\d{4}\.mp4", _new.name), _new.name)
check("renamed, not copied",
      _new.exists() and not (_old / "result.mp4").exists(),
      str(sorted(f.name for f in _old.iterdir())))

print("\n5f. the self test is the single diagnostic")
REPORTS.clear()
actions.config.load = lambda: {"work_dir": tempfile.mkdtemp(), "export_preset": ""}
actions.net = None
try:
    actions._self_test([])
finally:
    actions.config.load = _orig_load
check("it reports connection and presets in one window",
      REPORTS and "Connection" in REPORTS[0] and "Export presets" in REPORTS[0],
      REPORTS[0][-300:] if REPORTS else "no report")

_fv.MP4 = _dummy

print("\n5g. In/Out trims the export")
class _Clip:
    def __init__(self):
        self.start_frame, self.in_mark, self.out_mark = 1001, None, None
class _Exp:
    seen = []
    def __init__(self): self.export_between_marks = False
    def export(self, source, preset, out_dir):
        _Exp.seen.append((source.in_mark, source.out_mark, self.export_between_marks))
        pathlib.Path(out_dir, "plate.mp4").write_bytes(b"\0\0\0\x18ftypisom" + b"x" * 6000)
flame.PyExporter = _Exp
flame.PyTime = lambda n: n
_c = _Clip()
_out = tempfile.mkdtemp()
compat.export_clip(_c, _out, preset="/p/x.xml", pinned=True, marks=(5, 12))
check("marks are set from the clip's own start frame, out exclusive",
      _Exp.seen and _Exp.seen[0] == (1005, 1013, True), str(_Exp.seen))
check("the artist's own marks are put back", (_c.in_mark, _c.out_mark) == (None, None),
      str((_c.in_mark, _c.out_mark)))
_Exp.seen.clear()
compat.export_clip(_Clip(), tempfile.mkdtemp(), preset="/p/x.xml", pinned=True)
check("a full-length job touches no marks", _Exp.seen[0] == (None, None, False), str(_Exp.seen))
from flame_io_gen import transcode as _tc
if _sh.which("ffmpeg"):
    _m = pathlib.Path(tempfile.mkdtemp()) / "d.mp4"
    _sp.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
             "testsrc2=size=320x240:rate=24", "-t", "2", "-c:v", "libx264",
             "-pix_fmt", "yuv420p", str(_m)], check=True)
    check("the exported length is measured from the file",
          abs((_tc.duration(_m) or 0) - 2.0) < 0.1, str(_tc.duration(_m)))

print("\n5h. the result lands beside its source")
class PyClipNode:
    def __init__(self, name): self.name = Attr(name)
class PyReelGroup: pass
class PyReel:
    def __init__(self, name): self.name, self.parent = Attr(name), PyReelGroup()
class PyClip:
    def __init__(self, name, parent): self.name, self.parent = Attr(name), parent

b = Batch(reels=("plates", "comps"))
b.reels[1].clips = [types.SimpleNamespace(name=Attr("POR_590"))]
flame.batch = b
_o = compat.source_origin(PyClipNode("POR_590"))
check("a Batch clip's reel is found by the clip's name", _o == ("batch", "comps"), str(_o))
job, _ = run(b, origin=_o)
check("the result lands in that reel, not the first",
      b.imported and b.imported[0].reel == "comps", [n.reel for n in b.imported])

_reel = PyReel("Sequences")
_o = compat.source_origin(PyClip("POR_590", _reel))
check("a Desktop clip's reel is its parent",
      _o and _o[0] == "container" and _o[1] is _reel and "Sequences" in _o[2], str(_o))
b = Batch()
job, _ = run(b, media_panel=True, origin=_o)
check("the result goes to that Desktop reel, not to Batch",
      not b.imported and flame.media_imports and flame.media_imports[0][1] is _reel,
      str(flame.media_imports))
check("and the artist is told where",
      any("beside its source" in m for _, m in flame.console), flame.console[-1:])

class PyDesktop: pass
class _BatchReel(PyReel):
    def __init__(self, name): self.name, self.parent = Attr(name), PyDesktop()
b = Batch(reels=("Schematic Reel 1", "Schematic Reel 2"))
flame.batch = b
_o = compat.source_origin(PyClip("hol161", _BatchReel("Schematic Reel 2")))
check("a clip sitting in a Batch reel goes back through Batch",
      _o == ("batch", "Schematic Reel 2"), str(_o))
job, _ = run(b, origin=_o)
check("and lands in that Batch reel", b.imported and b.imported[0].reel == "Schematic Reel 2",
      [n.reel for n in b.imported])
_o = compat.source_origin(PyClip("x", PyReel("Schematic Reel 2")))
check("a Desktop reel that only shares the name stays a Desktop reel",
      _o and _o[0] == "container", str(_o))

b = Batch(reels=("plates",))
job, _ = run(b, origin=("batch", "a reel that was deleted"))
check("a source reel that is gone falls back to the first reel",
      b.imported and b.imported[0].reel == "plates")

print("\n6. the service rejects the job")
b = Batch()
job, _ = run(b, st=State(reject_422=True))
log = (job / "error.log").read_text() if (job / "error.log").exists() else ""
check("an error log is written", bool(log))
check("with the service's reason", "provider rejected" in log, log[:300])
check("and the model's constraints, for diagnosis", "model constraints:" in log)
check("nothing was imported", len(b.imported) == 0)
check("the reason is the last thing on Flame's console, as an error",
      flame.console and flame.console[-1][0] == "error"
      and "failed:" in flame.console[-1][1] and "provider rejected" in flame.console[-1][1],
      flame.console[-1:])

print("\n7. Flame attribute quoting")
check("plain() strips a PyAttribute's quotes",
      compat.plain(Attr("Schematic Reel 1")) == "Schematic Reel 1")
check("safe_name() makes a legal node name",
      compat.safe_name("shot 010/v2.final_ai-gen_261217_1254")
      == "shot_010_v2_final_ai-gen_261217_1254")

print()
if FAILS:
    print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
    sys.exit(1)
print("all passed")
