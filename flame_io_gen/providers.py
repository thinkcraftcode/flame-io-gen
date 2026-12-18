"""Service registry."""
import json, time, base64, pathlib, urllib.request
try:
    from . import models as G, client as GC, net
except ImportError:
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import models as G, client as GC
    import net

def _req(url, data=None, headers=None, method=None):
    try:
        body, _ = net.request(url, data=data, headers=headers, method=method)
        return body
    except net.HTTPError:
        raise
    except Exception as exc:
        raise RuntimeError(net.explain(exc)) from None

POLL_SECONDS = 3

class Google:
    """Gemini Omni video editing, via the Interactions API."""
    key_name, label = "google_api_key", "Google Gemini Omni"
    max_upload_mb = 1900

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
    """Runway API."""
    key_name, label = "runway_api_key", "Runway"
    max_upload_mb = 16
    API = "https://api.dev.runwayml.com/v1"
    MODELS = {
        "gen4_aleph": {"label": "Gen-4 Aleph", "max_seconds": 30, "min_seconds": 2,
                       "fps": None, "max_fps": 30, "resolutions": ["1080p"], "max_mb": 16},
        "aleph2": {"label": "Aleph 2 (verify)", "max_seconds": 30, "min_seconds": 2,
                   "fps": None, "max_fps": 30, "resolutions": ["1080p"], "max_mb": 16},
    }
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
            endpoint = "video_to_video"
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
            time.sleep(POLL_SECONDS)

    def download(self, key, uri, dest):
        data = _req(uri)
        if data[:2] == b"PK":
            import zipfile, io
            folder = pathlib.Path(dest).with_suffix("")
            zipfile.ZipFile(io.BytesIO(data)).extractall(folder)
            exrs = sorted(folder.rglob("*.exr"))
            return exrs[0] if exrs else folder
        ext = ".mov" if data[4:8] == b"ftyp" and b"qt" in data[8:12] else pathlib.Path(dest).suffix
        dest = pathlib.Path(dest).with_suffix(ext); dest.write_bytes(data); return dest

class Venice:
    """Venice.ai — one key, most global video models."""
    key_name, label = "venice_api_key", "Venice"
    API = "https://api.venice.ai/api/v1"
    DEFAULT_MAX_MB = 25
    POLL_SECONDS = POLL_SECONDS

    VENDORS = {
        "seedance": "ByteDance", "kling": "Kuaishou", "ltx": "Lightricks",
        "vidu": "Vidu", "pixverse": "PixVerse", "flux": "Black Forest Labs",
        "happywan": "HappyWan", "wan": "Alibaba", "grok": "xAI",
        "hailuo": "MiniMax", "minimax": "MiniMax", "veo": "Google",
        "runway": "Runway", "sora": "OpenAI", "luma": "Luma",
        "topaz": "Topaz", "starlight": "Topaz",
    }

    _VIDEO_IN = ("video-to-video", "video_to_video", "v2v", "upscale",
                 "-edit", "_edit")
    _VIDEO_OUT_ONLY = ("text-to-video", "image-to-video",
                       "reference-to-video", "t2v", "i2v", "r2v")

    _constraints: dict = {}

    def _headers(self, key):
        return {"Authorization": f"Bearer {key}",
                "Content-Type": "application/json"}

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
            return {}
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
                "fps": None,
                "resolutions": (["source"] if mode == "upscale"
                                else [str(r) for r in resolutions]),
                "no_prompt": mode == "upscale",
            }
        return out

    _OPTIONAL = ("aspect_ratio", "resolution", "negative_prompt", "audio",
                 "upscale_factor")
    _MIME = {".mp4": "video/mp4", ".m4v": "video/mp4",
             ".mov": "video/quicktime", ".webm": "video/webm"}

    def _durations_for(self, model, seconds):
        """Values to try for duration, most likely first."""
        import math
        secs = float(seconds or 0) or 5.0
        nearest = int(min(45, max(1, round(secs))))
        up = int(min(45, max(1, math.ceil(secs))))
        down = int(min(45, max(1, math.floor(secs))))
        ladder = [f"{nearest}s", f"{up}s", f"{down}s"]

        listed = [str(d) for d in
                  (self._constraints.get(model, {}).get("durations") or [])]
        numeric = []
        for d in listed:
            digits = "".join(c for c in d if c.isdigit())
            if digits and d.strip().lower().endswith("s"):
                numeric.append((abs(int(digits) - secs), f"{int(digits)}s"))
        ladder += [d for _, d in sorted(numeric)]
        ladder += [d for d in listed if not any(c.isdigit() for c in d)]
        return list(dict.fromkeys(ladder))

    def _queue(self, key, body, durations, say):
        """POST /video/queue, correcting the request from the service's own validation replies."""
        step = 0
        swapped_mime = False
        last = None
        for _ in range(len(durations) + len(self._OPTIONAL) + 3):
            body["duration"] = durations[step]
            try:
                raw = _req(f"{self.API}/video/queue",
                           json.dumps(body).encode(), self._headers(key))
                return json.loads(raw)
            except net.HTTPError as exc:
                last = exc
                if exc.status == 413:
                    raise RuntimeError(
                        "Venice refused the clip as too large (its limit is "
                        "25 MB). Shorten the range or lower the Output "
                        "resolution.") from None
                if exc.status != 400:
                    raise RuntimeError(exc.describe()) from None

                progressed = False
                for field, messages in exc.field_problems().items():
                    root = field.split(".")[0]
                    if root == "duration":
                        if step + 1 < len(durations):
                            say(f"duration {durations[step]} refused — "
                                f"trying {durations[step + 1]}")
                            step += 1
                            progressed = True
                    elif root in self._OPTIONAL and root in body:
                        say(f"this model does not take {root} — dropping it")
                        del body[root]
                        progressed = True
                    elif root == "video_url" and not swapped_mime:
                        head, _, tail = body["video_url"].partition(";base64,")
                        body["video_url"] = "data:video/mp4;base64," + tail
                        swapped_mime = True
                        progressed = head != "data:video/mp4"
                if not progressed:
                    raise RuntimeError(exc.describe()) from None
        raise RuntimeError(last.describe() if last else "Venice refused the job")

    def run(self, key, model, src, prompt, resolution, say, w=1920, h=1080,
            out_format=None, seconds=None, raw=False, max_mb=None):
        p = pathlib.Path(src)
        encoded = base64.b64encode(p.read_bytes()).decode()
        size_mb = len(encoded) / 1e6
        cap = float(max_mb if max_mb is not None else self.DEFAULT_MAX_MB)
        if not raw and size_mb > cap:
            raise RuntimeError(
                f"Encoded clip is {size_mb:.1f} MB, over the {cap:.0f} MB cap. "
                "Shorten the range, or tick Raw to send it anyway.")
        if raw and size_mb > cap:
            say(f"sending {size_mb:.0f} MB uncapped")

        limits = self._constraints.get(model, {})
        mime = self._MIME.get(p.suffix.lower(), "video/mp4")
        body: dict = {"model": model,
                      "video_url": f"data:{mime};base64,{encoded}"}
        if prompt:
            body["prompt"] = prompt

        res = str(resolution or "").strip().lower()
        if res.endswith("x") and res[:-1].isdigit():
            body["upscale_factor"] = int(res[:-1])
        elif res and res != "source":
            listed = [str(r).lower() for r in (limits.get("resolutions") or [])]
            if not listed or res in listed:
                body["resolution"] = res

        ratios = [str(r) for r in (limits.get("aspect_ratios") or [])]
        if ratios:
            want = "9:16" if h > w else "16:9"
            if want in ratios:
                body["aspect_ratio"] = want

        queued = self._queue(key, body, self._durations_for(model, seconds), say)
        queue_id = queued.get("queue_id") or queued.get("id")
        if not queue_id:
            raise RuntimeError(
                f"Venice accepted the job but returned no queue_id: "
                f"{str(queued)[:300]}")
        download_url = queued.get("download_url")
        net.note("venice queued", {"queue_id": queue_id,
                                   "has_download_url": bool(download_url),
                                   "duration": body.get("duration")})
        say(f"queued ({body.get('duration')}) — generating")

        return self._wait(key, model, queue_id, download_url,
                          p.parent / "venice_result.mp4", say), key

    def _wait(self, key, model, queue_id, download_url, landing, say,
              poll=None, limit=1800):
        """Poll /video/retrieve until the video exists."""
        poll = self.POLL_SECONDS if poll is None else poll
        payload = json.dumps({"queue_id": queue_id, "model": model}).encode()
        started = time.time()
        last_told = -999.0
        last_state = None
        strikes = 0
        done_without_file = 0

        while time.time() - started < limit:
            try:
                raw, headers = net.request(f"{self.API}/video/retrieve",
                                           payload, self._headers(key),
                                           record=False)
                strikes = 0
            except net.HTTPError as exc:
                if exc.status in (422, 400, 401, 403):
                    raise RuntimeError(
                        "Venice rejected the job: " + exc.describe()) from None
                strikes += 1
                if strikes >= 4:
                    raise RuntimeError(
                        f"Venice stopped answering for job {queue_id}: "
                        + exc.describe()) from None
                time.sleep(poll)
                continue
            except Exception as exc:
                strikes += 1
                if strikes >= 4:
                    raise RuntimeError(
                        f"Lost contact with Venice for job {queue_id}: {exc}")
                time.sleep(poll)
                continue

            ctype = str((headers.get("Content-Type") if headers else "") or "").lower()
            looks_binary = (ctype.startswith("video/")
                            or "octet-stream" in ctype
                            or b"ftyp" in raw[:32])
            status = None
            if not looks_binary:
                try:
                    status = json.loads(raw)
                except Exception:
                    looks_binary = len(raw) > 4096

            if looks_binary:
                landing = pathlib.Path(landing)
                landing.write_bytes(raw)
                net.note("venice returned the video",
                         f"{len(raw)} bytes, content-type {ctype or 'unknown'}")
                return "file://" + str(landing)

            state = str((status or {}).get("status") or "").upper()
            if state != last_state:
                net.note("venice status", status)
                last_state = state

            if state == "COMPLETED":
                url = download_url or self._find_url(status)
                if url:
                    return url
                done_without_file += 1
                if done_without_file >= 5:
                    raise RuntimeError(
                        "Venice reports COMPLETED but returned no video: "
                        + str(status)[:300])
                time.sleep(poll)
                continue
            if state in ("FAILED", "ERROR", "CANCELLED", "REJECTED"):
                raise RuntimeError(f"Venice reports {state}: {str(status)[:300]}")

            waited = time.time() - started
            if waited - last_told >= poll:
                last_told = waited
                typical = (status or {}).get("average_execution_time")
                eta = ""
                if isinstance(typical, (int, float)) and typical > 0:
                    t = typical / 1000.0
                    eta = f", typically {int(t // 60)}m{int(t % 60):02d}s"
                say(f"generating — {int(waited // 60)}m{int(waited % 60):02d}s "
                    f"elapsed{eta}")
            time.sleep(poll)

        raise RuntimeError(
            f"Venice did not finish within {limit // 60} minutes "
            f"(queue_id {queue_id}). The job may still complete on their side.")

    @staticmethod
    def _find_url(obj):
        """First http(s) URL anywhere in a reply, preferring *url keys."""
        if isinstance(obj, dict):
            for k, v in obj.items():
                if "url" in str(k).lower() and isinstance(v, str) \
                        and v.startswith("http"):
                    return v
            for v in obj.values():
                found = Venice._find_url(v)
                if found:
                    return found
        elif isinstance(obj, list):
            for v in obj:
                found = Venice._find_url(v)
                if found:
                    return found
        return None

    def download(self, key, uri, dest):
        dest = pathlib.Path(dest)
        if uri.startswith("file://"):
            src = pathlib.Path(uri[len("file://"):])
            if src != dest:
                try:
                    src.replace(dest)
                except OSError:
                    dest.write_bytes(src.read_bytes())
            return dest
        try:
            body, _ = net.request(uri, timeout=600)
        except net.HTTPError as exc:
            if exc.status not in (401, 403):
                raise RuntimeError("Download failed: " + exc.describe()) from None
            body, _ = net.request(uri, headers=self._headers(key), timeout=600)
        dest.write_bytes(body)
        return dest


class Higgsfield:
    """Higgsfield API. The key is entered as key_id:key_secret."""
    key_name, label = "higgsfield_api_key", "Higgsfield"
    max_upload_mb = 1900
    API = "https://api.higgsfield.ai"
    MODELS = {
        "bytedance/seedance-2.5/video-edit": {
            "label": "ByteDance — Seedance 2.5 Edit", "max_seconds": 30, "fps": None,
            "resolutions": ["1080p", "720p", "480p"],
            "video_field": "video_url", "option": "resolution"},
        "kling-video/o3/video-edit": {
            "label": "Kling — O3 Edit", "min_seconds": 3, "max_seconds": 15.5,
            "fps": None, "resolutions": ["pro", "std", "4k"],
            "video_field": "video_urls", "option": "mode", "max_mb": 200},
        "kling-video/omni/video-edit": {
            "label": "Kling — Omni Edit", "min_seconds": 3, "max_seconds": 10,
            "fps": None, "resolutions": ["pro", "std"],
            "video_field": "video_urls", "option": "mode", "max_mb": 200},
        "alibaba/happy-wan/video-edit": {
            "label": "Alibaba — Happy Wan Edit", "max_seconds": 45, "fps": None,
            "resolutions": ["1080p", "720p", "480p"],
            "video_field": "video_url", "option": "resolution", "duration": -1},
        "alibaba/happy-wan-prime/video-edit": {
            "label": "Alibaba — Happy Wan Prime Edit", "max_seconds": 45, "fps": None,
            "resolutions": ["4k", "1080p", "720p", "480p"],
            "video_field": "video_url", "option": "resolution", "duration": -1},
    }
    FAILED = ("failed", "nsfw", "canceled")

    def _h(self, key):
        if ":" not in key:
            raise RuntimeError(
                "The Higgsfield key must be entered as key_id:key_secret "
                "(both parts, joined by a colon) in Settings.")
        return {"Authorization": f"Key {key}", "Content-Type": "application/json"}

    def list_models(self, key):
        return dict(self.MODELS)

    def _call(self, url, body=None, key=None):
        data = json.dumps(body).encode() if body is not None else None
        try:
            raw, _ = net.request(url, data=data, headers=self._h(key), timeout=120)
        except net.HTTPError as exc:
            raise RuntimeError("Higgsfield: " + exc.describe()) from None
        return json.loads(raw)

    def _upload(self, key, path):
        if path.suffix.lower() != ".mp4":
            raise RuntimeError(
                f"Higgsfield accepts MP4 uploads only; the export is {path.suffix}. "
                "Pin an MP4 export preset in Settings.")
        slot = self._call(f"{self.API}/files/generate-upload-url",
                          {"content_type": "video/mp4"}, key)
        headers = dict(slot.get("upload_headers") or {})
        headers.setdefault("Content-Type", "video/mp4")
        try:
            net.request(slot["upload_url"], data=path.read_bytes(),
                        headers=headers, method="PUT", timeout=900,
                        record=False)
        except net.HTTPError as exc:
            raise RuntimeError("Higgsfield upload failed: " + exc.describe()) from None
        return slot["public_url"]

    def _check(self, spec, path, seconds):
        label = spec.get("label", "This model")
        lo, hi = spec.get("min_seconds"), spec.get("max_seconds")
        if seconds and lo and seconds < lo:
            raise RuntimeError(f"{label} needs at least {lo:g} seconds; "
                               f"the clip is {seconds:.1f}s. Nothing was uploaded.")
        if seconds and hi and seconds > hi:
            raise RuntimeError(f"{label} takes at most {hi:g} seconds; "
                               f"the clip is {seconds:.1f}s. Set In/Out to a "
                               "shorter range. Nothing was uploaded.")
        cap = spec.get("max_mb")
        size = path.stat().st_size / 1e6
        if cap and size > cap:
            raise RuntimeError(f"{label} takes files up to {cap} MB; the export "
                               f"is {size:.0f} MB. Nothing was uploaded.")

    def run(self, key, model, src, prompt, resolution, say, seconds=None, limit=3600):
        spec = self.MODELS.get(model)
        if spec is None:
            raise RuntimeError(f"Unknown Higgsfield model: {model}")
        self._h(key)
        self._check(spec, pathlib.Path(src), seconds)
        video_url = self._upload(key, pathlib.Path(src))
        body = {"prompt": prompt}
        if spec["video_field"] == "video_urls":
            body["video_urls"] = [video_url]
        else:
            body["video_url"] = video_url
        if "duration" in spec:
            body["duration"] = spec["duration"]
        if resolution in spec["resolutions"]:
            body[spec["option"]] = resolution
        job = self._call(f"{self.API}/{model}", body, key)
        request_id = job["request_id"]
        say("queued — generating")
        started = time.time()
        while time.time() - started < limit:
            state = self._call(f"{self.API}/requests/{request_id}/status", key=key)
            status = str(state.get("status", "")).lower()
            if status == "completed":
                url = (state.get("video") or {}).get("url")
                if not url:
                    raise RuntimeError("Higgsfield reports completed but returned "
                                       "no video: " + str(state)[:300])
                return url, key
            if status in self.FAILED:
                raise RuntimeError(f"Higgsfield reports {status}: "
                                   f"{state.get('error') or 'no reason given'}")
            waited = time.time() - started
            say(f"generating — {int(waited // 60)}m{int(waited % 60):02d}s elapsed")
            time.sleep(POLL_SECONDS)
        raise RuntimeError("Higgsfield did not finish within an hour.")

    def download(self, key, uri, dest):
        dest = pathlib.Path(dest)
        try:
            body, _ = net.request(uri, timeout=600)
        except net.HTTPError as exc:
            raise RuntimeError("Download failed: " + exc.describe()) from None
        dest.write_bytes(body)
        return dest


PROVIDERS = {"venice": Venice(), "google": Google(), "runway": Runway(),
             "higgsfield": Higgsfield()}
DEFAULT = "venice"
