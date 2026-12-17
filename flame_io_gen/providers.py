"""Service registry. Each provider exposes the same five calls, so the dialog,
limits panel and Batch import never change. Google is the default."""
import json, time, base64, pathlib, urllib.request
try:
    from . import models as G, client as GC, net
except ImportError:            # Flame imported this file as a loose module
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import models as G, client as GC
    import net

def _req(url, data=None, headers=None, method=None):
    try:
        body, _ = net.request(url, data=data, headers=headers, method=method)
        return body
    except Exception as exc:
        raise RuntimeError(net.explain(exc)) from None

class Google:
    """Gemini Omni video editing, via the Interactions API."""
    key_name, label = "google_api_key", "Google Gemini Omni"

    def list_models(self, key):
        return G.list_models(key)

    def run(self, key, model, src, prompt, resolution, say, w=1920, h=1080,
            out_format=None):
        f = GC.upload(key, src)
        f = GC.wait_until_active(key, f, on_status=say)

        say("generating")
        aspect = "9:16" if h > w else "16:9"
        interaction = GC.edit_video(key, model, f["uri"], prompt,
                                    resolution=resolution, aspect_ratio=aspect)

        uri, data = GC.extract_output(interaction)
        if not uri and not data:
            status = interaction.get("status", "unknown")
            raise RuntimeError(
                f"No video in the response (status: {status}). "
                "Uploaded-video editing is unavailable in the EEA, "
                "Switzerland and the UK.")
        return (uri or ("b64:" + data)), key

    def download(self, key, uri, dest):
        if uri.startswith("b64:"):
            return GC.write_base64(uri[4:], dest)
        return GC.download(key, uri, dest)


class Runway:
    """Runway API. Edits come back at the clip's own resolution, max 1080p, same fps.
    Input: 2-30 s, 30 fps or lower, under 16 MB when sent inline."""
    key_name, label = "runway_api_key", "Runway"
    API = "https://api.dev.runwayml.com/v1"
    MODELS = {
        "gen4_aleph": {"label": "Gen-4 Aleph", "max_seconds": 30, "min_seconds": 2,
                       "fps": None, "max_fps": 30, "resolutions": ["1080p"], "max_mb": 16},
        # TODO(verify id): Aleph 2 is listed by resellers; confirm the official model id.
        "aleph2": {"label": "Aleph 2 (verify)", "max_seconds": 30, "min_seconds": 2,
                   "fps": None, "max_fps": 30, "resolutions": ["1080p"], "max_mb": 16},
    }
    # Ruby: SDR -> 16-bit HDR. No prompt. Max/Enterprise plans only.
    # TODO(verify): official endpoint + model id for conversion of an uploaded clip.
    RUBY = {"ruby": {"label": "Ruby — SDR to 16-bit HDR", "max_seconds": 30, "min_seconds": 2,
                     "fps": None, "max_fps": 30, "resolutions": ["source"], "max_mb": 16,
                     "no_prompt": True}}
    FORMATS = {"EXR sequence (16-bit half, linear BT.2020)": "hdr_exr_sequence",
               "ProRes HDR (12-bit)": "hdr_prores",
               "MP4 (SDR)": None}
    RATIOS = ["1280:720", "720:1280", "1104:832", "832:1104", "960:960", "1584:672", "848:480", "640:480"]

    def _h(self, key):
        return {"Authorization": f"Bearer {key}", "X-Runway-Version": "2024-11-06",
                "Content-Type": "application/json"}

    def list_models(self, key): return {**self.MODELS, **self.RUBY}

    def _ratio(self, w, h):
        a = w / h
        return min(self.RATIOS, key=lambda r: abs(int(r.split(":")[0]) / int(r.split(":")[1]) - a))

    def run(self, key, model, src, prompt, resolution, say, w=1920, h=1080, out_format=None):
        p = pathlib.Path(src)
        if p.stat().st_size > 16 * 1024 * 1024:
            raise RuntimeError("Clip is over Runway's 16 MB inline limit — shorten the range.")
        uri = "data:video/mp4;base64," + base64.b64encode(p.read_bytes()).decode()
        if model == "ruby":
            body = {"model": "ruby", "videoUri": uri}
            endpoint = "video_to_video"   # TODO(verify): Ruby may have its own endpoint
        else:
            body = {"model": model, "videoUri": uri, "promptText": prompt, "ratio": self._ratio(w, h)}
            endpoint = "video_to_video"
        if out_format: body["outputFormat"] = out_format
        task = json.loads(_req(f"{self.API}/{endpoint}", json.dumps(body).encode(), self._h(key)))["id"]
        say("generating")
        while True:
            t = json.loads(_req(f"{self.API}/tasks/{task}", headers=self._h(key)))
            if t["status"] == "SUCCEEDED": return t["output"][0], key
            if t["status"] in ("FAILED", "CANCELLED"): raise RuntimeError(t.get("failure", t["status"]))
            time.sleep(8)

    def download(self, key, uri, dest):
        data = _req(uri)
        if data[:2] == b"PK":   # EXR sequences arrive as a zip of frames
            import zipfile, io
            folder = pathlib.Path(dest).with_suffix("")
            zipfile.ZipFile(io.BytesIO(data)).extractall(folder)
            exrs = sorted(folder.rglob("*.exr"))
            return exrs[0] if exrs else folder   # Flame imports the sequence from frame one
        ext = ".mov" if data[4:8] == b"ftyp" and b"qt" in data[8:12] else pathlib.Path(dest).suffix
        dest = pathlib.Path(dest).with_suffix(ext); dest.write_bytes(data); return dest

PROVIDERS = {"google": Google(), "runway": Runway()}
DEFAULT = "google"
