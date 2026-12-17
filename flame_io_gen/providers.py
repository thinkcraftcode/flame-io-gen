"""Service registry. Each provider exposes the same calls, so the dialog,
limits panel and Batch import never change. Venice is the default: one key
reaches most vendors' models, and its model list is fetched live."""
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
    except net.HTTPError:
        raise                      # keeps the service's field-level reply
    except Exception as exc:
        raise RuntimeError(net.explain(exc)) from None

class Google:
    """Gemini Omni video editing, via the Interactions API."""
    key_name, label = "google_api_key", "Google Gemini Omni"
    max_upload_mb = 1900          # Files API, not inline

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
    max_upload_mb = 16            # Runway's inline limit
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

class Venice:
    """Venice.ai — one key, most global video models.

    Pattern: POST /video/queue returns a queue_id, then POST /video/retrieve
    is polled until the result arrives. Only models that take an input video
    are offered here: video-to-video, edit and upscale.

    The model list is fetched live, because Venice's own docs say to discover
    IDs and capabilities from /models rather than hardcoding them.
    """
    key_name, label = "venice_api_key", "Venice"
    API = "https://api.venice.ai/api/v1"
    DEFAULT_MAX_MB = 25          # encoded size; overridable in config

    # Venice model ids are prefixed by family. Map the known ones to a vendor
    # name; anything new falls back to its first id segment.
    VENDORS = {
        "seedance": "ByteDance", "kling": "Kuaishou", "ltx": "Lightricks",
        "vidu": "Vidu", "pixverse": "PixVerse", "flux": "Black Forest Labs",
        "happywan": "HappyWan", "wan": "Alibaba", "grok": "xAI",
        "hailuo": "MiniMax", "minimax": "MiniMax", "veo": "Google",
        "runway": "Runway", "sora": "OpenAI", "luma": "Luma",
        "topaz": "Topaz", "starlight": "Topaz",
    }

    # A model is offered when it accepts an input video. Capability field
    # names are not documented, so check the plausible ones and fall back to
    # the id. Self test prints what was found so this can be tightened.
    _VIDEO_IN = ("video-to-video", "video_to_video", "v2v", "upscale",
                 "-edit", "_edit")
    _VIDEO_OUT_ONLY = ("text-to-video", "image-to-video",
                       "reference-to-video", "t2v", "i2v", "r2v")

    _constraints: dict = {}

    def _headers(self, key):
        return {"Authorization": f"Bearer {key}",
                "Content-Type": "application/json"}

    # --- model discovery --------------------------------------------------
    def _vendor_for(self, model_id: str) -> str:
        low = model_id.lower()
        for prefix, vendor in self.VENDORS.items():
            if low.startswith(prefix) or f"-{prefix}" in low:
                return vendor
        return model_id.split("-")[0].replace("_", " ").title()

    def _mode_for(self, model_id: str, spec: dict) -> str | None:
        """'v2v', 'edit', 'upscale', or None when it takes no input video."""
        low = model_id.lower()
        caps = " ".join(str(spec.get(k, "")) for k in
                        ("modes", "capabilities", "type", "constraints",
                         "supported_inputs", "traits")).lower()
        # Venice writes capabilities as prose ("Video to Video"), ids with
        # hyphens. Normalise separators so one match rule serves both.
        blob = (low + " " + caps).replace("_", "-").replace(" ", "-")

        if "upscale" in blob:
            return "upscale"
        if "edit" in blob:
            return "edit"
        if any(h in blob for h in ("video-to-video", "video_to_video", "v2v")):
            return "v2v"
        if any(h in low for h in self._VIDEO_OUT_ONLY):
            return None
        return None

    def list_models(self, key):
        if not key:
            return {}                   # no key yet: do not stall the dialog
        try:
            body = _req(f"{self.API}/models?type=video", headers=self._headers(key))
            payload = json.loads(body)
        except Exception:
            return {}

        entries = payload.get("data") or payload.get("models") or []
        out: dict[str, dict] = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            mid = entry.get("id") or entry.get("model") or entry.get("name")
            if not mid:
                continue
            spec = entry.get("model_spec") or entry.get("spec") or entry
            mode = self._mode_for(str(mid), spec if isinstance(spec, dict) else {})
            if mode is None:
                continue

            constraints = spec.get("constraints") if isinstance(spec, dict) else {}
            constraints = constraints if isinstance(constraints, dict) else {}
            durations = (constraints.get("durations")
                         or spec.get("durations") or [])
            secs = []
            for d in durations:
                digits = "".join(c for c in str(d) if c.isdigit())
                if digits:
                    secs.append(int(digits))
            resolutions = (constraints.get("resolutions")
                           or spec.get("resolutions")
                           or ["720p", "1080p"])

            pretty = str(mid).replace("-", " ").title()
            self._constraints[str(mid)] = constraints
            out[str(mid)] = {
                "label": pretty,
                "vendor": self._vendor_for(str(mid)),
                "mode": mode,
                "max_seconds": max(secs) if secs else 10,
                "fps": None,                       # Venice keeps source fps
                "resolutions": (["source"] if mode == "upscale"
                                else [str(r) for r in resolutions]),
                "no_prompt": mode == "upscale",
            }
        return out

    # --- the job ------------------------------------------------------------
    def run(self, key, model, src, prompt, resolution, say, w=1920, h=1080,
            out_format=None, seconds=None, raw=False, max_mb=None):
        p = pathlib.Path(src)
        data = p.read_bytes()
        encoded = base64.b64encode(data).decode()
        size_mb = len(encoded) / 1e6
        cap = float(max_mb if max_mb is not None else self.DEFAULT_MAX_MB)

        if not raw and size_mb > cap:
            raise RuntimeError(
                f"Encoded clip is {size_mb:.1f} MB, over the {cap:.0f} MB cap. "
                "Shorten the range, or tick Raw to send it anyway.")
        if raw and size_mb > cap:
            say(f"sending {size_mb:.0f} MB uncapped")

        body: dict = {
            "model": model,
            "video_url": "data:video/mp4;base64," + encoded,
        }
        if prompt:
            body["prompt"] = prompt
        if resolution in ("360p", "480p", "720p", "1080p", "4k", "2160p"):
            body["resolution"] = resolution
        elif resolution and resolution.endswith("x"):          # upscale models
            body["upscale_factor"] = int(resolution.rstrip("x"))

        # Build only the fields this model declares. Venice rejects the whole
        # request for an unsupported one — gemini-omni video-to-video does not
        # take aspect_ratio at all.
        limits = self._constraints.get(model, {})
        allowed_ratios = limits.get("aspect_ratios") or []
        if allowed_ratios:
            wanted_ratio = "9:16" if h > w else "16:9"
            if wanted_ratio in allowed_ratios:
                body["aspect_ratio"] = wanted_ratio

        allowed_res = limits.get("resolutions") or []
        if "resolution" in body and allowed_res and body["resolution"] not in allowed_res:
            del body["resolution"]

        allowed_durations = [str(d) for d in (limits.get("durations") or [])]
        wanted = f"{int(round(seconds))}s" if seconds else None
        if allowed_durations:
            if wanted not in allowed_durations:
                wanted = allowed_durations[0]
            ladder = [wanted] + [d for d in allowed_durations if d != wanted]
        else:
            ladder = [d for d in (wanted, "5s") if d]

        queued = None
        last = None
        for duration in dict.fromkeys(ladder):
            body["duration"] = duration

            # Venice names the offending field and why. Act on that instead of
            # retrying the same request with a different guess.
            for _ in range(4):
                try:
                    queued = json.loads(_req(f"{self.API}/video/queue",
                                             json.dumps(body).encode(),
                                             self._headers(key)))
                    break
                except net.HTTPError as exc:
                    last = exc
                    if exc.status != 400:
                        raise RuntimeError(str(exc)) from None
                    problems = exc.field_problems()
                    if not problems:
                        break
                    fixed = False
                    for field, message in problems.items():
                        low = message.lower()
                        if "does not support" in low and field in body:
                            say(f"{field} not supported by this model — dropping it")
                            del body[field]
                            fixed = True
                        elif field == "duration" and "positive number" in low:
                            if seconds:
                                body["duration"] = int(max(1, round(seconds)))
                                fixed = True
                    if not fixed:
                        break
                except RuntimeError as exc:
                    last = exc
                    raise
            if queued is not None:
                break
        if queued is None:
            raise RuntimeError(str(last) if last else "Venice refused the job")

        queue_id = queued.get("queue_id") or queued.get("id")
        if not queue_id:
            raise RuntimeError(f"No queue_id in Venice's reply: {str(queued)[:300]}")

        say("generating")
        started = time.time()
        deadline = started + 1800
        last_told = 0.0
        while time.time() < deadline:
            # There is no completion estimate in the API, so report elapsed
            # time rather than leaving the status line silent for minutes.
            waited = time.time() - started
            if waited - last_told >= 30:
                last_told = waited
                say(f"generating — {int(waited // 60)}m{int(waited % 60):02d}s "
                    f"elapsed (gives up at 30m)")

            payload = json.dumps({"queue_id": queue_id, "model": model}).encode()
            raw_body = _req(f"{self.API}/video/retrieve", payload,
                            self._headers(key))

            # Retrieve returns the MP4 itself once ready, otherwise JSON status.
            if raw_body[:4] == b"\x00\x00\x00\x18" or b"ftyp" in raw_body[:16]:
                return ("bytes:" + queue_id, (key, raw_body))

            try:
                status = json.loads(raw_body)
            except Exception:
                return ("bytes:" + queue_id, (key, raw_body))

            state = str(status.get("status") or status.get("state") or "").lower()
            if status.get("download_url"):
                return status["download_url"], key
            if state in ("failed", "error", "cancelled"):
                raise RuntimeError(status.get("error") or state)
            time.sleep(8)

        raise RuntimeError(
            f"Venice did not finish within 30 minutes (queue_id {queue_id}). "
            "The job may still complete on their side.")

    def download(self, key, uri, dest):
        dest = pathlib.Path(dest)
        if isinstance(key, tuple):            # bytes came back with the job
            _, payload = key
            dest.write_bytes(payload)
            return dest
        dest.write_bytes(_req(uri))
        return dest


PROVIDERS = {"venice": Venice(), "google": Google(), "runway": Runway()}
DEFAULT = "venice"
