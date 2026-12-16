"""Gemini Omni client — stdlib only, so nothing installs into Flame's Python.
TODO(verify): request/response shape of the Interactions API for video edit.
The upload + long-running-operation pattern below is Google's standard one."""
import json, time, urllib.request, pathlib
API = "https://generativelanguage.googleapis.com"

def _req(url, data=None, headers=None, method=None):
    r = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(r, timeout=300) as resp:
        return resp.read(), resp.headers

def upload(api_key, path):
    p = pathlib.Path(path); size = p.stat().st_size
    _, h = _req(f"{API}/upload/v1beta/files?key={api_key}", json.dumps({"file": {"display_name": p.name}}).encode(),
        {"X-Goog-Upload-Protocol": "resumable", "X-Goog-Upload-Command": "start",
         "X-Goog-Upload-Header-Content-Length": str(size),
         "X-Goog-Upload-Header-Content-Type": "video/mp4", "Content-Type": "application/json"})
    body, _ = _req(h["X-Goog-Upload-URL"], p.read_bytes(),
        {"X-Goog-Upload-Command": "upload, finalize", "X-Goog-Upload-Offset": "0"})
    return json.loads(body)["file"]

def start_edit(api_key, model, file_uri, prompt, resolution):
    payload = {"instances": [{"prompt": prompt, "video": {"uri": file_uri}}],
               "parameters": {"resolution": resolution}}
    body, _ = _req(f"{API}/v1beta/models/{model}:predictLongRunning?key={api_key}",
                   json.dumps(payload).encode(), {"Content-Type": "application/json"})
    return json.loads(body)["name"]

def wait(api_key, op_name, on_status=None, poll=10):
    while True:
        body, _ = _req(f"{API}/v1beta/{op_name}?key={api_key}")
        op = json.loads(body)
        if op.get("done"):
            if "error" in op: raise RuntimeError(op["error"].get("message", op["error"]))
            return op["response"]
        if on_status: on_status("generating")
        time.sleep(poll)

def download(api_key, uri, dest):
    sep = "&" if "?" in uri else "?"
    data, _ = _req(f"{uri}{sep}key={api_key}")
    pathlib.Path(dest).write_bytes(data); return dest
