"""The fal.ai path against a local server that follows the published API."""
import json, os, sys, tempfile, threading, types, pathlib, urllib.parse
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
EDIT = "fal-ai/kling-video/o3/pro/video-to-video/edit"
OMNI = "google/gemini-omni-flash/v1.2/edit"
UPSCALE = "topaz/upscale/video/precision"
MASK = "bria/video/erase/mask-edit"
LIPSYNC = "fal-ai/sync-lipsync/v3"


def openapi(endpoint, props, required):
    return {"openapi": "3.0.4",
            "paths": {"/" + endpoint: {"post": {"requestBody": {"content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/In"}}}}}}},
            "components": {"schemas": {"In": {"properties": props, "required": required}}}}

MUSE = "meta/muse-video-2/video-to-video"
WAN_A, WAN_B = "fal-ai/wan/v2.7/edit-video", "fal-ai/wan/v2.2-a14b/video-to-video"
UP25 = "lightricks/ltx-2.5/upscale"


def aliased(props, required):
    doc = openapi("fal-ai/marble-dune/video-to-video", props, required)
    return doc


ALPHA, REFRAME = "lightricks/ltx-2.5/alpha-gen", "lightricks/ltx-2.5/reframe"

HDR = "lightricks/ltx-2.5/hdr"

DEPTH, HIDE = "fal-ai/depth-anything-video", "fal-ai/wan-vace-14b/reframe"

CATALOG = {
    DEPTH: ("Depth Anything Video", openapi(DEPTH, {
        "video_url": {"type": "string"},
        "resolution": {"enum": ["auto", "360p", "480p", "720p", "1080p"], "default": "auto"}},
        ["video_url"])),
    HIDE: ("Wan VACE 14B", openapi(HIDE, {"video_url": {"type": "string"},
                                          "prompt": {"type": "string"}}, ["video_url", "prompt"])),
    HDR: ("LTX 2.5 SDR to HDR v2", openapi(HDR, {
        "video_url": {"type": "string"},
        "output_colorspace": {"enum": ["acescg", "acescct"], "default": "acescg"}}, ["video_url"])),
    ALPHA: ("LTX 2.5 AlphaGen V2", openapi(ALPHA, {
        "video_url": {"type": "string"}, "keyframes": {"anyOf": [{"type": "array"}, {"type": "null"}]}},
        ["video_url"])),
    REFRAME: ("LTX 2.5 Reframe", openapi(REFRAME, {
        "video_url": {"type": "string"},
        "aspect_ratio": {"enum": ["1:1", "4:5", "5:4", "9:16", "16:9"], "default": "16:9"},
        "resolution": {"enum": ["720p", "1080p", "1080x1920", "1920x1080"], "default": "1080p"}},
        ["video_url"])),
    MUSE: ("Muse Video 2 Video to Video", aliased({
        "prompt": {"type": "string"}, "video_urls": {"type": "array"}}, ["prompt", "video_urls"])),
    WAN_A: ("Wan", openapi(WAN_A, {"prompt": {"type": "string"}, "video_url": {"type": "string"}},
                           ["prompt", "video_url"])),
    WAN_B: ("Wan", openapi(WAN_B, {"prompt": {"type": "string"}, "video_url": {"type": "string"}},
                           ["prompt", "video_url"])),
    UP25: ("LTX 2.5 Upscale", openapi(UP25, {
        "video_url": {"type": "string"}, "resolution": {"enum": ["1080p", "4k", "8k"]}},
        ["video_url", "resolution"])),
    EDIT: ("Kling O3 Edit Video [Pro]", openapi(EDIT, {
        "prompt": {"type": "string"}, "video_url": {"type": "string"},
        "keep_audio": {"type": "boolean", "default": True}}, ["prompt", "video_url"])),
    OMNI: ("Gemini Omni Flash 1.2 Edit Video", openapi(OMNI, {
        "prompt": {"type": "string"}, "video_url": {"type": "string"},
        "resolution": {"anyOf": [{"enum": ["720p", "1080p", "4k"]}, {"type": "null"}]}},
        ["prompt", "video_url"])),
    UPSCALE: ("Topaz Upscale Video Precision", openapi(UPSCALE, {
        "video_url": {"type": "string"}, "upscale_factor": {"type": "number", "default": 2}},
        ["video_url", "upscale_factor"])),
    MASK: ("Erase by mask", openapi(MASK, {
        "video_url": {"type": "string"}, "mask_video_url": {"type": "string"}},
        ["video_url", "mask_video_url"])),
    LIPSYNC: ("sync-3 Lipsync", openapi(LIPSYNC, {
        "video_url": {"type": "string"}, "audio_url": {"type": "string"}},
        ["video_url", "audio_url"])),
}
S = {"auth": set(), "submit": None, "put": None, "polls": 0, "fail": None,
     "catalog_calls": 0, "paths": []}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _json(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def _authed(self):
        S["auth"].add(self.headers.get("Authorization"))
        if self.headers.get("Authorization") != "Key GOOD":
            self._json(401, {"detail": "Invalid credentials"}); return False
        return True

    def do_GET(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        url = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(url.query)
        S["paths"].append(url.path)
        if url.path in ("/cutout.mov", "/matte.mp4", "/hlg.mov", "/frames.zip"):
            data = {"/cutout.mov": b"MOV", "/matte.mp4": b"MATTE", "/hlg.mov": b"HLG",
                    "/frames.zip": b"PK"}[url.path] + MP4
            self.send_response(200); self.send_header("Content-Length", str(len(data)))
            self.end_headers(); return self.wfile.write(data)
        if url.path == "/out.mp4":
            self.send_response(200); self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(MP4))); self.end_headers()
            return self.wfile.write(MP4)
        if not self._authed(): return
        if url.path == "/v1/models":
            S["catalog_calls"] += 1
            if "endpoint_id" in q:
                S["asked"] = max(S.get("asked", 0), len(q["endpoint_id"]))
                if any(e not in CATALOG for e in q["endpoint_id"]):
                    return self._json(404, {"error": {"type": "not_found",
                                                      "message": "Endpoint(s) not found"}})
                return self._json(200, {"has_more": False, "next_cursor": None, "models": [
                    {"endpoint_id": e, "metadata": {"display_name": CATALOG[e][0]},
                     "openapi": CATALOG[e][1]} for e in q["endpoint_id"] if e in CATALOG]})
            ids = list(CATALOG) + ["fal-ai/retired/video-edit"]
            page = ids[:3] if "cursor" not in q else ids[3:]
            return self._json(200, {"models": [{"endpoint_id": e} for e in page],
                                    "has_more": "cursor" not in q,
                                    "next_cursor": None if "cursor" in q else "Mg"})
        if url.path.endswith("/status"):
            if "/v2/" in url.path or "/o3/" in url.path or "/v1.2/" in url.path:
                return self._json(405, {"detail": "Method Not Allowed"})
            S["polls"] += 1
            if S["polls"] < 3:
                return self._json(200, {"status": "IN_QUEUE", "queue_position": 2})
            state = {"status": "COMPLETED", "request_id": "r-1"}
            if S["fail"]:
                state.update(error=S["fail"], error_type="content_policy_violation")
            return self._json(200, state)
        if "/requests/" in url.path and S.get("hdr"):
            return self._json(200, {"video": {"url": base + "/hlg.mov"},
                                    "exr_frames": {"url": base + "/frames.zip"}})
        if "/requests/" in url.path and S.get("alpha"):
            return self._json(200, {"matte_video": {"url": base + "/matte.mp4"},
                                    "cutout_video": {"url": base + "/cutout.mov"}})
        if "/requests/" in url.path:
            return self._json(200, {"video": {"url": base + "/out.mp4",
                                              "content_type": "video/mp4"}})
        self._json(404, {"detail": "not found"})

    def do_POST(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        if not self._authed(): return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        url = urllib.parse.urlparse(self.path)
        if url.path == "/storage/upload/initiate":
            S["initiate"] = (url.query, body)
            return self._json(200, {"upload_url": base + "/put/in.mp4?signature=abc",
                                    "file_url": base + "/files/in.mp4"})
        endpoint = url.path.strip("/")
        if endpoint in CATALOG:
            schema = CATALOG[endpoint][1]["components"]["schemas"]["In"]
            missing = [f for f in schema["required"]
                       if f not in body and "default" not in schema["properties"][f]]
            extra = set(body) - set(schema["properties"])
            if missing or extra:
                return self._json(422, {"detail": [{"loc": ["body", (missing or sorted(extra))[0]],
                                                    "msg": "field required" if missing else "extra"}]})
            S["submit"] = (endpoint, body)
            app = "/".join(endpoint.split("/")[:2])
            return self._json(200, {"request_id": "r-1", "queue_position": 0,
                                    "status_url": f"{base}/{app}/requests/r-1/status",
                                    "response_url": f"{base}/{app}/requests/r-1"})
        self._json(404, {"detail": "not found"})

    def do_PUT(self):
        S["put"] = ({k.lower(): v for k, v in self.headers.items()},
                    self.rfile.read(int(self.headers.get("Content-Length", 0))))
        self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
providers.POLL_SECONDS = 0.01
F = providers.PROVIDERS["fal"]
F.QUEUE = F.REST = base
F.CATALOG = base + "/v1/models"
cache = pathlib.Path(tempfile.mkdtemp()) / "fal_models.json"
F._cache_file = lambda: cache

job = pathlib.Path(tempfile.mkdtemp())
src = job / "plate.mp4"; src.write_bytes(MP4)
said = []

print("1. the model list comes from fal's catalog")
check("no key, no list and no request", F.list_models("") == {} and S["catalog_calls"] == 0)
models = F.list_models("GOOD")
check("edit and upscale models that need only a clip and a prompt are offered",
      set(models) == {EDIT, OMNI, UPSCALE, MUSE, WAN_A, WAN_B, UP25, ALPHA, REFRAME, HDR, DEPTH},
      sorted(models))
check("a depth model is offered with its own sizes, and no prompt",
      models[DEPTH]["mode"] == "depth" and models[DEPTH]["no_prompt"]
      and models[DEPTH]["resolutions"][-1] == "1080p", models[DEPTH])
check("a model taken off the list stays off", HIDE not in models)
check("one retired id in a batch does not lose the rest", MUSE in models and UP25 in models)
check("schemas are asked for at most ten at a time", S.get("asked", 0) <= 10, S.get("asked"))
check("two models with the same name are told apart",
      models[WAN_A]["label"] != models[WAN_B]["label"] and "v2.7" in models[WAN_A]["label"],
      (models[WAN_A]["label"], models[WAN_B]["label"]))
check("a required resolution is offered as the Output choice",
      models[UP25]["resolutions"] == ["1080p", "4k", "8k"])
check("a model needing a mask, and a lipsync model, are left out",
      MASK not in models and LIPSYNC not in models)
check("names and vendors are filled in",
      models[EDIT]["label"] == "Kling O3 Edit Video [Pro]" and models[EDIT]["vendor"] == "Kling"
      and models[OMNI]["vendor"] == "Google" and models[UPSCALE]["vendor"] == "Topaz",
      [(m["vendor"], m["label"]) for m in models.values()])
check("Output choices come from the model's own schema",
      models[OMNI]["resolutions"] == ["720p", "1080p", "4k"]
      and models[EDIT]["resolutions"] == ["source"], [m["resolutions"] for m in models.values()])
check("an upscaler asks for no prompt", models[UPSCALE]["no_prompt"] and not models[EDIT]["no_prompt"])
calls = S["catalog_calls"]
F.list_models("GOOD")
providers.Fal._specs = {}
F.list_models("GOOD")
check("the list is cached in memory and on disk", S["catalog_calls"] == calls and cache.exists())

print("2. an edit job, start to finish")
uri, key = F.run("GOOD", EDIT, str(src), "make the lantern amber", "source", said.append)
out = F.download(key, uri, job / "plate_ai-gen_261220_2000.mp4")
check("the upload is initiated as documented",
      S["initiate"] == ("storage_type=fal-cdn-v3",
                        {"file_name": "plate.mp4", "content_type": "video/mp4"}), S["initiate"])
check("the plate is PUT to the signed URL without the API key",
      S["put"] and S["put"][1] == MP4 and "authorization" not in S["put"][0])
check("the job is submitted to the full endpoint with only the fields it takes",
      S["submit"] == (EDIT, {"video_url": base + "/files/in.mp4",
                             "prompt": "make the lantern amber"}), S["submit"])
check("status is polled on the owner/app URL, not the full endpoint path",
      "/fal-ai/kling-video/requests/r-1/status" in S["paths"]
      and not any("/o3/" in p and "/requests/" in p for p in S["paths"]), S["paths"][-4:])
check("the result is downloaded", out.read_bytes() == MP4)
check("queue position is shown", any("queue position 2" in m for m in said), said)
check("every API call carries Key <key>", S["auth"] == {"Key GOOD"}, S["auth"])

print("3. each model gets only what its schema allows")
S["polls"] = 0
F.run("GOOD", OMNI, str(src), "x", "4k", said.append)
check("a resolution the model lists is sent",
      S["submit"][1] == {"video_url": base + "/files/in.mp4", "prompt": "x", "resolution": "4k"},
      S["submit"])
S["polls"] = 0
F.run("GOOD", UPSCALE, str(src), "ignored", "source", said.append)
check("an upscaler gets the clip alone", S["submit"][1] == {"video_url": base + "/files/in.mp4"},
      S["submit"])

S["polls"] = 0
F.run("GOOD", MUSE, str(src), "x", "source", said.append)
check("a model that takes a list of videos gets a list of one",
      S["submit"] == (MUSE, {"video_urls": [base + "/files/in.mp4"], "prompt": "x"}), S["submit"])

print("3b. reframe and alpha")
S["polls"] = 0
F.run("GOOD", REFRAME, str(src), "", "1080x1920", said.append)
check("a WxH Output sets the matching aspect ratio",
      S["submit"] == (REFRAME, {"video_url": base + "/files/in.mp4",
                                "resolution": "1080x1920", "aspect_ratio": "9:16"}), S["submit"])
S["polls"] = 0
F.run("GOOD", REFRAME, str(src), "", "1080p", said.append)
check("a plain Output leaves the aspect ratio to the model",
      S["submit"][1] == {"video_url": base + "/files/in.mp4", "resolution": "1080p"}, S["submit"])
S["polls"], S["alpha"] = 0, True
uri, key = F.run("GOOD", ALPHA, str(src), "", "source", said.append)
got = F.download(key, uri, job / "plate_ai-gen_261220_2200.mp4")
S["alpha"] = False
check("the ProRes cutout is the result, kept as a .mov",
      got.name == "plate_ai-gen_261220_2200.mov" and got.read_bytes().startswith(b"MOV"), got.name)
matte = job / "plate_ai-gen_261220_2200_matte.mp4"
check("the matte is saved beside it", matte.exists() and matte.read_bytes().startswith(b"MATTE"),
      sorted(f.name for f in job.iterdir()))

S["polls"], S["hdr"] = 0, True
uri, key = F.run("GOOD", HDR, str(src), "", "source", said.append)
got = F.download(key, uri, job / "plate_ai-gen_261220_2210.mp4")
S["hdr"] = False
check("SDR to HDR sends the clip alone", S["submit"] == (HDR, {"video_url": base + "/files/in.mp4"}),
      S["submit"])
check("the HDR movie is the result", got.name == "plate_ai-gen_261220_2210.mov"
      and got.read_bytes().startswith(b"HLG"), got.name)
frames = job / "plate_ai-gen_261220_2210_exr-frames.zip"
check("the EXR frames are saved beside it as a zip",
      frames.exists() and frames.read_bytes().startswith(b"PK"),
      sorted(f.name for f in job.iterdir()))

print("4. failures are reported in plain words")
S["put"] = None
try:
    F.run("GOOD", EDIT, str(src), "  ", "source", said.append)
    check("a missing prompt stops the job", False)
except RuntimeError as exc:
    check("a missing prompt stops the job before upload",
          "needs a prompt" in str(exc) and S["put"] is None, exc)
S["polls"], S["fail"] = 0, "The content was flagged by the safety checker."
try:
    F.run("GOOD", EDIT, str(src), "x", "source", said.append)
    check("a failed generation stops the job", False)
except RuntimeError as exc:
    check("a failed generation gives fal's reason", "safety checker" in str(exc), exc)
S["fail"] = None
try:
    F.run("GOOD", "fal-ai/gone/edit", str(src), "x", "source", said.append)
    check("a model no longer listed is refused", False)
except RuntimeError as exc:
    check("a model no longer listed is refused", "no longer lists" in str(exc), exc)
providers.Fal._specs = {}; cache.unlink()
check("a wrong key gives an empty list, not a crash", F.list_models("BAD") == {})

print()
if FAILS:
    print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}"); sys.exit(1)
print("all passed")
