"""A local stand-in for api.venice.ai that behaves as docs.venice.ai specifies
and replies to bad requests with bodies copied verbatim from real failures."""
import json, threading
from http.server import BaseHTTPRequestHandler, HTTPServer

MP4 = b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00" + b"v" * 20000
ENUM = {f"{n}s" for n in range(1, 46)} | {"60s", "-1", "1 gen", "auto", "Auto"}

# Verbatim from error logs on the Flame box.
ASPECT = {"details": {"_errors": [], "aspect_ratio": {"_errors": [
            "This model does not support aspect_ratio"]}},
          "error": "Invalid request parameters",
          "issues": [{"code": "custom",
                      "message": "This model does not support aspect_ratio",
                      "path": ["aspect_ratio"]}]}
DURATION = {"details": {"_errors": [], "duration": {"_errors": [
              "duration must be a positive number (input video duration in seconds)",
              "duration must not exceed 300 seconds for upscale models"]}},
            "error": "Invalid request parameters",
            "issues": [
              {"code": "custom", "path": ["duration"], "message":
               "duration must be a positive number (input video duration in seconds)"},
              {"code": "custom", "path": ["duration"], "message":
               "duration must not exceed 300 seconds for upscale models"}]}


class State:
    def __init__(self, **kw):
        self.polls_before_done = 3
        self.use_download_url = False
        self.fail_polls = 0            # 503s before answering
        self.reject_422 = False
        self.queue_bodies = []
        self.polls = 0
        self.__dict__.update(kw)


def make_handler(st, port_ref):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _json(self, code, obj):
            raw = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers(); self.wfile.write(raw)

        def _video(self):
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(MP4)))
            self.end_headers(); self.wfile.write(MP4)

        def do_GET(self):
            if self.path.startswith("/signed/"):
                return self._video()
            if self.path.startswith("/api/v1/models"):
                return self._json(200, {"data": [
                    {"id": "gemini-omni-flash-1-1-video-to-video",
                     "model_spec": {"constraints": {
                         "model_type": "video-to-video", "video_input": True,
                         "resolutions": ["360p", "720p", "1080p", "4k"],
                         "durations": ["Auto"]}}},
                    {"id": "gemini-omni-flash-1-1-text-to-video",
                     "model_spec": {"constraints": {
                         "model_type": "text-to-video", "video_input": False,
                         "aspect_ratios": ["16:9", "9:16"],
                         "durations": ["4s", "6s"]}}}]})
            self._json(404, {"error": "not found"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            if self.headers.get("Authorization") != "Bearer KEY":
                return self._json(401, {"error": "Authentication failed"})

            if self.path == "/api/v1/video/queue":
                st.queue_bodies.append({k: v for k, v in body.items()
                                        if k != "video_url"})
                problems = {"details": {"_errors": []}, "issues": [],
                            "error": "Invalid request parameters"}
                if "aspect_ratio" in body:
                    problems["details"].update(
                        {k: v for k, v in ASPECT["details"].items() if k != "_errors"})
                    problems["issues"] += ASPECT["issues"]
                d = body.get("duration")
                if not isinstance(d, str) or d not in ENUM:
                    return self._json(400, {"error": "Invalid request parameters",
                        "details": {"duration": {"_errors": ["Invalid enum value"]}},
                        "issues": [{"path": ["duration"],
                                    "message": "Invalid enum value"}]})
                digits = "".join(c for c in d if c.isdigit())
                if d.startswith("-") or not digits or int(digits) <= 0:
                    problems["details"].update(
                        {k: v for k, v in DURATION["details"].items() if k != "_errors"})
                    problems["issues"] += DURATION["issues"]
                if not str(body.get("video_url", "")).startswith("data:video/"):
                    problems["issues"].append({"path": ["video_url"],
                                               "message": "Invalid video_url"})
                if problems["issues"]:
                    return self._json(400, problems)
                reply = {"model": body["model"], "queue_id": "q-1"}
                if st.use_download_url:
                    reply["download_url"] = \
                        f"http://127.0.0.1:{port_ref[0]}/signed/out.mp4"
                return self._json(200, reply)

            if self.path == "/api/v1/video/retrieve":
                if set(body) - {"queue_id", "model", "delete_media_on_completion"}:
                    return self._json(400, {"error": "additionalProperties"})
                st.polls += 1
                if st.reject_422:
                    return self._json(422, {"provider_content_policy": {
                        "message": "The provider rejected this video.",
                        "credits_refunded": True}})
                if st.polls <= st.fail_polls:
                    return self._json(503, {"error": "Model at capacity"})
                if st.polls - st.fail_polls <= st.polls_before_done:
                    return self._json(200, {"status": "PROCESSING",
                                            "average_execution_time": 145000,
                                            "execution_duration": 53200})
                if st.use_download_url:
                    return self._json(200, {"status": "COMPLETED",
                                            "average_execution_time": 145000,
                                            "execution_duration": 150000})
                return self._video()
            self._json(404, {"error": "not found"})
    return H


def serve(st):
    port_ref = [0]
    srv = HTTPServer(("127.0.0.1", 0), make_handler(st, port_ref))
    port_ref[0] = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port_ref[0]


