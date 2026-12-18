"""The Higgsfield path against a local server that follows the published API."""
import json, os, sys, tempfile, threading, types, pathlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
flame = types.ModuleType("flame")
flame.PyClip = flame.PyClipNode = flame.PySegment = type("C", (), {})
sys.modules["flame"] = flame
from flame_io_gen import providers

FAILS = []
def check(label, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{'  ' + str(detail) if detail else ''}")
    if not cond:
        FAILS.append(label)

MP4 = b"\0\0\0\x18ftypisom" + b"v" * 9000
S = {"auth": [], "submit": None, "put": None, "polls": 0, "outcome": "completed"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _json(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def _body(self):
        return self.rfile.read(int(self.headers.get("Content-Length", 0)))

    def _authed(self):
        S["auth"].append(self.headers.get("Authorization"))
        if self.headers.get("Authorization") != "Key ID:SECRET":
            self._json(401, {"error": "Invalid credentials"}); return False
        return True

    def do_POST(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        if not self._authed(): return
        body = json.loads(self._body() or b"{}")
        if self.path == "/files/generate-upload-url":
            return self._json(200, {"public_url": base + "/public/in.mp4",
                                    "upload_url": base + "/storage/in.mp4?sig=abc",
                                    "content_type": body.get("content_type"),
                                    "upload_headers": {"Content-Type": "video/mp4",
                                                       "x-amz-tagging": "retention=temporary"}})
        if self.path.startswith(("/kling-video/", "/bytedance/")):
            kling = self.path.startswith("/kling-video/")
            allowed = ({"prompt", "video_urls", "mode", "elements", "image_urls"} if kling else
                       {"prompt", "video_url", "video_urls", "audio_urls", "image_urls",
                        "resolution", "bitrate_mode", "generate_audio"})
            source = body.get("video_urls") if kling else body.get("video_url")
            if set(body) - allowed or not source or (kling and len(source) != 1):
                return self._json(422, {"error": f"invalid request: {sorted(set(body) - allowed)}"})
            S["submit"] = (self.path, body)
            return self._json(200, {"status": "queued", "request_id": "r-1"})
        if self.path.endswith("/video-edit"):
            extra = set(body) - {"mode", "prompt", "duration", "video_url", "audio_urls",
                                 "image_urls", "resolution", "dynamic_range", "generate_audio"}
            if extra or body.get("duration") != -1 or not body.get("prompt"):
                return self._json(422, {"error": f"invalid request: {sorted(extra)}"})
            S["submit"] = (self.path, body)
            return self._json(200, {"status": "queued", "request_id": "r-1",
                                    "status_url": base + "/requests/r-1/status",
                                    "cancel_url": base + "/requests/r-1/cancel"})
        self._json(404, {"error": "not found"})

    def do_PUT(self):
        S["put"] = (self.path, {k.lower(): v for k, v in self.headers.items()}, self._body())
        self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()

    def do_GET(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        if self.path == "/out.mp4":
            self.send_response(200); self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(MP4))); self.end_headers()
            return self.wfile.write(MP4)
        if not self._authed(): return
        S["polls"] += 1
        if S["polls"] < 3:
            return self._json(200, {"status": "in_progress", "request_id": "r-1"})
        if S["outcome"] == "completed":
            return self._json(200, {"status": "completed", "request_id": "r-1",
                                    "video": {"url": base + "/out.mp4"}})
        self._json(200, {"status": S["outcome"], "request_id": "r-1",
                         "error": "content policy"})


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
providers.POLL_SECONDS = 0.01
Hf = providers.PROVIDERS["higgsfield"]
Hf.API = f"http://127.0.0.1:{srv.server_port}"

job = pathlib.Path(tempfile.mkdtemp())
src = job / "plate.mp4"; src.write_bytes(MP4)
said = []

print("1. an edit job, start to finish")
uri, key = Hf.run("ID:SECRET", "alibaba/happy-wan/video-edit", str(src),
                  "make the lantern amber", "720p", said.append)
out = Hf.download(key, uri, job / "plate_ai-gen_261218_1200.mp4")
check("the plate is PUT to the presigned URL with its headers",
      S["put"] and S["put"][2] == MP4 and S["put"][1].get("x-amz-tagging") == "retention=temporary")
check("no API credentials go to the storage URL", "authorization" not in (S["put"][1] if S["put"] else {}))
check("the edit is submitted as documented",
      S["submit"] and S["submit"][0] == "/alibaba/happy-wan/video-edit"
      and S["submit"][1] == {"prompt": "make the lantern amber", "duration": -1,
                             "video_url": Hf.API + "/public/in.mp4", "resolution": "720p"},
      S["submit"])
check("every API call carries Key id:secret", set(S["auth"]) == {"Key ID:SECRET"}, set(S["auth"]))
check("the result is downloaded", out.read_bytes() == MP4)
check("progress is reported", any("generating" in m for m in said), said)

print("2. a resolution the model lacks is left out")
S["polls"] = 0
Hf.run("ID:SECRET", "alibaba/happy-wan/video-edit", str(src), "x", "4k", said.append)
check("4k is not sent to the 1080p model", "resolution" not in S["submit"][1], S["submit"][1])

print("2b. each model family gets the body its documentation specifies")
pub = Hf.API + "/public/in.mp4"
for model, res, secs, want in (
        ("bytedance/seedance-2.5/video-edit", "1080p", 5,
         {"prompt": "x", "video_url": pub, "resolution": "1080p"}),
        ("kling-video/o3/video-edit", "4k", 5,
         {"prompt": "x", "video_urls": [pub], "mode": "4k"}),
        ("kling-video/omni/video-edit", "pro", 5,
         {"prompt": "x", "video_urls": [pub], "mode": "pro"}),
        ("alibaba/happy-wan-prime/video-edit", "4k", 5,
         {"prompt": "x", "video_url": pub, "duration": -1, "resolution": "4k"})):
    S["polls"], S["submit"] = 0, None
    Hf.run("ID:SECRET", model, str(src), "x", res, said.append, seconds=secs)
    check(model, S["submit"] and S["submit"][0] == "/" + model and S["submit"][1] == want,
          S["submit"])
S["put"] = None
for model, secs, word in (("kling-video/omni/video-edit", 12, "at most 10"),
                          ("kling-video/o3/video-edit", 2, "at least 3")):
    try:
        Hf.run("ID:SECRET", model, str(src), "x", "pro", said.append, seconds=secs)
        check(f"{model} refuses a {secs}s clip", False)
    except RuntimeError as exc:
        check(f"{model} refuses a {secs}s clip before uploading",
              word in str(exc) and S["put"] is None, exc)

print("3. failures are reported in plain words")
for bad, expect in (("nokey", "key_id:key_secret"), ("ID:WRONG", "401")):
    try:
        Hf.run(bad, "alibaba/happy-wan/video-edit", str(src), "x", "720p", said.append)
        check(f"key {bad!r} is refused", False)
    except RuntimeError as exc:
        check(f"key {bad!r} is refused with a reason", expect in str(exc), exc)
S["polls"], S["outcome"] = 0, "nsfw"
try:
    Hf.run("ID:SECRET", "alibaba/happy-wan/video-edit", str(src), "x", "720p", said.append)
    check("a rejected generation stops the job", False)
except RuntimeError as exc:
    check("a rejected generation stops the job", "nsfw" in str(exc) and "content policy" in str(exc), exc)
mov = job / "plate.mov"; mov.write_bytes(MP4)
try:
    Hf.run("ID:SECRET", "alibaba/happy-wan/video-edit", str(mov), "x", "720p", said.append)
    check("a non-MP4 export is refused before upload", False)
except RuntimeError as exc:
    check("a non-MP4 export is refused before upload", "MP4" in str(exc), exc)

print()
if FAILS:
    print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}"); sys.exit(1)
print("all passed")
