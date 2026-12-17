"""The whole job, export handed in, clip handed back: upload -> queue -> poll
-> download -> import into Batch. A fake Flame stands in for the application
and tests/fake_venice.py for the service; everything between is the real code.

    python3 tests/test_job_e2e.py

The import step is tested against Batches that are NOT laid out the way the
code would like — renamed reels, no reels, an import that refuses — because
the artist's setup is not under our control and "nothing came back" is the
one outcome that must never happen silently.
"""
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


flame = types.ModuleType("flame")
flame.PyClip = flame.PyClipNode = flame.PySegment = type("C", (), {})
flame.console = []
flame.messages = types.SimpleNamespace(
    show_in_console=lambda m, k="info", s=5: flame.console.append((k, m)))
flame.schedule_idle_event = lambda fn: fn()
flame.media_imports = []
sys.modules["flame"] = flame

from fake_venice import MP4, State, serve                        # noqa: E402
from flame_io_gen import actions, compat, dialog, providers      # noqa: E402

REPORTS = []
dialog.show_report = lambda text: REPORTS.append(text)   # never block on a modal

FAILS = []
def check(label, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{'  ' + str(detail) if detail else ''}")
    if not cond:
        FAILS.append(label)


def run(batch, st=None, media_panel=False):
    st = st or State(polls_before_done=2)
    srv, port = serve(st)
    V = providers.PROVIDERS["venice"]
    V.API = f"http://127.0.0.1:{port}/api/v1"
    V.POLL_SECONDS = 0.01
    providers.Venice._constraints = {}
    V.list_models("KEY")                       # as the dialog does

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
    opts = {"service": "venice", "model": "gemini-omni-flash-1-1-video-to-video",
            "prompt": "add falling confetti to this scene", "resolution": "720p",
            "w": 1920, "h": 1080, "seconds": 52 / 24.0, "raw": False}
    cfg = {"venice_api_key": "KEY", "venice_max_mb": 25}
    try:
        actions._run_job(str(src), job, opts, cfg)
    finally:
        srv.shutdown()
    return job, st


print("\n1. the standard Batch")
b = Batch()
job, st = run(b)
check("no error log was written", not (job / "error.log").exists(),
      (job / "error.log").read_text()[:400] if (job / "error.log").exists() else "")
check("the result file exists and is the video",
      (job / "result.mp4").exists() and (job / "result.mp4").read_bytes() == MP4)
check("the clip was imported into Batch", len(b.imported) == 1)
if b.imported:
    n = b.imported[0]
    check("into the existing reel", n.reel == "Schematic Reel 1", n.reel)
    check("from the result file", n.path == str(job / "result.mp4"), n.path)
    check("with a Flame-safe name", n.name and n.name.replace("_", "").isalnum(), n.name)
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
      and flame.media_imports[0][0] == str(job / "result.mp4"),
      flame.media_imports)
check("and says where it went",
      any("Media Panel" in m for _, m in flame.console), flame.console[-2:])

print("\n5. nothing in Flame will take it")
b = Batch(refuse_all=True)
job, _ = run(b)
check("the file is still safely on disk", (job / "result.mp4").exists())
check("a window tells the artist exactly where",
      len(REPORTS) == 1 and str(job / "result.mp4") in REPORTS[0],
      REPORTS[:1])
check("and lists what was tried", REPORTS and "Tried:" in REPORTS[0])
check("job.log says it was not imported",
      "NOT imported" in (job / "job.log").read_text())

print("\n6. the service rejects the job")
b = Batch()
job, _ = run(b, st=State(reject_422=True))
log = (job / "error.log").read_text() if (job / "error.log").exists() else ""
check("an error log is written", bool(log))
check("with the service's reason", "provider rejected" in log, log[:300])
check("and the model's constraints, for diagnosis", "model constraints:" in log)
check("nothing was imported", len(b.imported) == 0)

print("\n7. Flame attribute quoting")
check("plain() strips a PyAttribute's quotes",
      compat.plain(Attr("Schematic Reel 1")) == "Schematic Reel 1")
check("safe_name() makes a legal node name",
      compat.safe_name("venice_gemini-omni-flash-1-1-video-to-video")
      == "venice_gemini_omni_flash_1_1_video_to_video")

print()
if FAILS:
    print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
    sys.exit(1)
print("all passed")
