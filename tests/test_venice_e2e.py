"""End-to-end test of the Venice path against a local server that behaves the
way docs.venice.ai specifies and the way real replies from the box looked.

    python3 tests/test_venice_e2e.py

Real urllib, real request/response parsing, real polling and download — only
the host is fake. The validation replies are copied verbatim from failed
jobs, so the corrections are tested against what Venice actually says.
"""
import json, os, sys, tempfile, threading, types, pathlib
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
fake = types.ModuleType("flame")
fake.PyClip = fake.PyClipNode = type("C", (), {})
sys.modules["flame"] = fake

from flame_io_gen import net, providers                       # noqa: E402
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fake_venice import MP4, ENUM, State, serve              # noqa: E402

FAILS = []
def check(label, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{'  ' + str(detail) if detail else ''}")
    if not cond:
        FAILS.append(label)


def run_job(st, seconds=2.17, resolution="720p", constraints=True, w=1920, h=1080):
    srv, port = serve(st)
    V = providers.Venice()
    V.API = f"http://127.0.0.1:{port}/api/v1"
    V.POLL_SECONDS = 0.01
    providers.Venice._constraints = {}
    if constraints:
        V.list_models("KEY")
    job = pathlib.Path(tempfile.mkdtemp())
    src = job / "tst050.mp4"
    src.write_bytes(MP4)
    said = []
    try:
        uri, key = V.run("KEY", "gemini-omni-flash-1-1-video-to-video", src,
                         "add falling confetti", resolution, said.append,
                         w=w, h=h, seconds=seconds, max_mb=25)
        out = V.download(key, uri, job / "result.mp4")
        return {"ok": True, "out": out, "said": said, "V": V}
    except Exception as exc:
        return {"ok": False, "err": str(exc), "said": said, "V": V}
    finally:
        srv.shutdown()


print("\n1. the job that failed on the box: v2v model, 2.17s clip, 720p")
st = State()
r = run_job(st)
check("the job completes", r["ok"], r.get("err"))
if r["ok"]:
    check("the result file is the video", r["out"].read_bytes() == MP4)
    check("first request already fits: no wasted 400s",
          len(st.queue_bodies) == 1, st.queue_bodies)
    check("duration is the clip length as an enum string",
          st.queue_bodies[-1]["duration"] == "2s", st.queue_bodies[-1])
    check("no aspect_ratio is sent to a model that lacks it",
          "aspect_ratio" not in st.queue_bodies[-1])
    check("the wildcard the model lists is not what gets sent",
          st.queue_bodies[-1]["duration"] not in ("Auto", "auto", "-1"))
    check("the artist is told the typical time",
          any("typically 2m25s" in m for m in r["said"]), r["said"])

print("\n2. same job with no model constraints known (list call failed)")
st = State()
r = run_job(st, constraints=False)
check("still completes", r["ok"], r.get("err"))
check("still sends a real duration first",
      st.queue_bodies and st.queue_bodies[0]["duration"] == "2s", st.queue_bodies)

print("\n3. a model that returns a pre-signed download_url")
st = State(use_download_url=True)
r = run_job(st)
check("completes via the download_url", r["ok"], r.get("err"))
if r["ok"]:
    check("the file is fetched from the URL", r["out"].read_bytes() == MP4)

print("\n4. Venice is briefly at capacity while polling")
st = State(fail_polls=2)
r = run_job(st)
check("503s are ridden out, not fatal", r["ok"], r.get("err"))

print("\n5. the provider rejects the video")
st = State(reject_422=True)
r = run_job(st)
check("stops at once", not r["ok"])
check("and says why, in the service's words",
      "provider rejected" in r.get("err", ""), r.get("err"))

print("\n6. a wrong API key")
st = State()
srv, port = serve(st)
V = providers.Venice(); V.API = f"http://127.0.0.1:{port}/api/v1"
providers.Venice._constraints = {}
job = pathlib.Path(tempfile.mkdtemp()); (job / "c.mp4").write_bytes(MP4)
try:
    V.run("WRONG", "m", job / "c.mp4", "p", "720p", lambda m: None, seconds=2)
    err = ""
except Exception as exc:
    err = str(exc)
srv.shutdown()
check("fails immediately with the reason", "401" in err, err)

print("\n7. sub-second and long clips still produce a legal duration")
V = providers.Venice()
for secs, first in ((0.4, "1s"), (2.17, "2s"), (2.6, "3s"), (9.9, "10s"), (80, "45s")):
    ladder = V._durations_for("unknown-model", secs)
    check(f"{secs}s clip tries {first} first", ladder[0] == first, ladder)
    check(f"{secs}s ladder is all legal enum strings",
          all(isinstance(d, str) and d in ENUM for d in ladder), ladder)

print("\n8. the exchange log tells the story without drowning in polls")
st = State(polls_before_done=40)
net.LOG.clear()
r = run_job(st)
labels = [e["url"] for e in net.LOG]
check("forty polls completed", r["ok"] and st.polls >= 40, st.polls)
check("the queue request is still in the log",
      any(u.endswith("/video/queue") for u in labels), labels)
check("milestones are recorded",
      "venice queued" in labels and "venice returned the video" in labels, labels)
check("no key or video bytes leak into the dump",
      "KEY" not in net.dump() and "ftypisom" not in net.dump())

print()
if FAILS:
    print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
    sys.exit(1)
print("all passed")
