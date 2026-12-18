"""Google Gemini Omni client — the Interactions API."""
from __future__ import annotations
import base64
import json
import pathlib
import time
import urllib.error
import urllib.request

try:
    from . import net
except ImportError:
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import net

API = "https://generativelanguage.googleapis.com"

LOG: list[dict] = []
_MAX_LOG = 20


def _record(url, payload, ok, detail):
    LOG.append({"url": url,
                "request": payload,
                "ok": ok,
                "response": detail[:4000] if isinstance(detail, str) else detail})
    del LOG[:-_MAX_LOG]


def dump() -> str:
    """The exchanges so far, with the API key stripped, for an error log."""
    import re
    text = json.dumps(LOG, indent=2, default=str)
    return re.sub(r'(key=)[^&"\s]+', r'\1<redacted>', text)
UPLOAD_TIMEOUT = 600
EDIT_TIMEOUT = 900


def _request(url, data=None, headers=None, method=None, timeout=300,
             note=None):
    req = urllib.request.Request(url, data=data, headers=headers or {},
                                 method=method)
    sent = note
    if sent is None and data and len(data) < 8000:
        try:
            sent = json.loads(data)
        except Exception:
            sent = f"<{len(data)} bytes>"
    elif sent is None:
        sent = f"<{len(data) if data else 0} bytes>"
    try:
        with urllib.request.urlopen(req, timeout=timeout,
                                    context=net.context()) as resp:
            body = resp.read()
            _record(url, sent, True, body[:2000].decode("utf-8", "replace"))
            return body, resp.headers
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            msg = json.loads(body)["error"]["message"]
        except Exception:
            msg = body[:500]
        _record(url, sent, False, body)
        if exc.code == 429 and "limit: 0" in msg:
            raise RuntimeError(
                "This model is not available on your Google plan — the quota "
                "is zero, so no amount of waiting will help. Enable billing "
                "for the API key's project at "
                "https://aistudio.google.com/rate-limit\n\n" + msg) from None
        raise RuntimeError(f"HTTP {exc.code}: {msg}") from None
    except Exception as exc:
        _record(url, sent, False, f"{type(exc).__name__}: {exc}")
        raise RuntimeError(net.explain(exc)) from None


def upload(api_key: str, path) -> dict:
    """Resumable upload."""
    p = pathlib.Path(path)
    size = p.stat().st_size

    _, head = _request(
        f"{API}/upload/v1beta/files?key={api_key}",
        json.dumps({"file": {"display_name": p.name}}).encode(),
        {"X-Goog-Upload-Protocol": "resumable",
         "X-Goog-Upload-Command": "start",
         "X-Goog-Upload-Header-Content-Length": str(size),
         "X-Goog-Upload-Header-Content-Type": "video/mp4",
         "Content-Type": "application/json"},
        timeout=60)

    location = head.get("X-Goog-Upload-URL")
    if not location:
        raise RuntimeError("Files API did not return an upload URL")

    body, _ = _request(location, p.read_bytes(),
                       {"X-Goog-Upload-Command": "upload, finalize",
                        "X-Goog-Upload-Offset": "0"},
                       timeout=UPLOAD_TIMEOUT)
    return json.loads(body)["file"]


def wait_until_active(api_key: str, file_res: dict, on_status=None,
                      poll: int = 3, limit: int = 300) -> dict:
    """A freshly uploaded video is PROCESSING; using it before it is ACTIVE fails."""
    name = file_res.get("name", "")
    deadline = time.time() + limit
    while file_res.get("state") == "PROCESSING" and time.time() < deadline:
        if on_status:
            on_status("processing upload")
        time.sleep(poll)
        body, _ = _request(f"{API}/v1beta/{name}?key={api_key}", timeout=30)
        file_res = json.loads(body)
    if file_res.get("state") == "FAILED":
        raise RuntimeError("Google could not process the uploaded video")
    return file_res


def edit_video(api_key: str, model: str, file_uri: str, prompt: str,
               resolution: str | None = None, aspect_ratio: str | None = None,
               timeout: int = EDIT_TIMEOUT) -> dict:
    """Edit an uploaded video."""
    response_format: dict = {"type": "video", "delivery": "uri"}
    if resolution in ("360p", "720p", "1080p", "4k"):
        response_format["resolution"] = resolution
    if aspect_ratio in ("16:9", "9:16"):
        response_format["aspect_ratio"] = aspect_ratio

    content = [
        {"type": "video", "uri": file_uri},
        {"type": "text", "text": prompt},
    ]
    shapes = [
        [{"type": "user_input", "content": content}],
        content,
    ]

    last = None
    for shape in shapes:
        payload = {"model": model, "input": shape,
                   "response_format": response_format}
        try:
            body, _ = _request(f"{API}/v1beta/interactions",
                               json.dumps(payload).encode(),
                               {"x-goog-api-key": api_key,
                                "Content-Type": "application/json"},
                               timeout=timeout)
            return json.loads(body)
        except RuntimeError as exc:
            last = exc
            if "HTTP 400" not in str(exc):
                raise
    raise RuntimeError(f"{last}  (tried both documented input shapes)")


def extract_output(interaction: dict) -> tuple[str | None, str | None]:
    """(uri, base64_data) for the produced video."""
    for step in reversed(interaction.get("steps", []) or []):
        if step.get("type") != "model_output":
            continue
        for item in step.get("content", []) or []:
            if item.get("type") == "video":
                return item.get("uri"), item.get("data")
    return None, None


def download(api_key: str, uri: str, dest) -> pathlib.Path:
    """Fetch a result URI."""
    dest = pathlib.Path(dest)

    if uri.startswith(f"{API}/v1beta/files/") or "/files/" in uri:
        name = "files/" + uri.rstrip("/").split("/files/")[-1].split(":")[0]
        deadline = time.time() + 300
        while time.time() < deadline:
            body, _ = _request(f"{API}/v1beta/{name}?key={api_key}", timeout=30)
            state = json.loads(body).get("state")
            if state == "ACTIVE":
                break
            if state == "FAILED":
                raise RuntimeError("Google reported the result file as FAILED")
            time.sleep(3)
        uri = f"{API}/v1beta/{name}:download?alt=media"

    sep = "&" if "?" in uri else "?"
    data, _ = _request(f"{uri}{sep}key={api_key}", timeout=UPLOAD_TIMEOUT)
    dest.write_bytes(data)
    return dest


def write_base64(data: str, dest) -> pathlib.Path:
    dest = pathlib.Path(dest)
    dest.write_bytes(base64.b64decode(data))
    return dest
