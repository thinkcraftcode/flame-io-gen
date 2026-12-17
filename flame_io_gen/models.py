"""Model list + limits. Live list from the API; static limits as fallback."""
import json, urllib.request
API = "https://generativelanguage.googleapis.com/v1beta"

# Verify against Google's docs — sources disagree on some numbers.
# Editing an UPLOADED video is capped at 10 seconds, not the 15 that applies
# to Omni's own generated clips. Sending more gets the clip trimmed or the
# request refused, so the limits panel must show 10.
KNOWN = {
    "gemini-omni-1.2-flash": {"label": "Gemini Omni 1.2 Flash (latest)",
        "max_seconds": 10, "fps": 24,
        "resolutions": ["360p", "720p", "1080p", "4k"]},
    "gemini-omni-1.1-flash": {"label": "Gemini Omni 1.1 Flash",
        "max_seconds": 10, "fps": 24,
        "resolutions": ["360p", "720p", "1080p", "4k"]},
}
RES_H = {"360p": 360, "720p": 720, "1080p": 1080, "4k": 2160}

def list_models(api_key):
    if not api_key:
        return dict(KNOWN)        # no key yet: do not stall the dialog on a
                                  # doomed network call before it can open
    try:
        with urllib.request.urlopen(f"{API}/models?key={api_key}&pageSize=200", timeout=10) as r:
            names = [m["name"].split("/")[-1] for m in json.load(r).get("models", [])]
        found = [n for n in names if "omni" in n]
    except Exception:
        found = []
    out = {n: KNOWN.get(n, {"label": n, "max_seconds": 15, "fps": 24,
                            "resolutions": ["1080p"]}) for n in found}
    return out or dict(KNOWN)

def preflight(src_w, src_h, src_fps, n_frames, model, resolution):
    """Return list of (field, sent, returned, changed) rows for the limits panel."""
    secs = n_frames / src_fps
    out_secs = min(secs, model["max_seconds"])
    out_h = RES_H[resolution]
    return [
        ("Resolution", f"{src_w}x{src_h}", resolution, out_h != src_h),
        ("Frame rate", f"{src_fps:g}", f"{model['fps']}", abs(src_fps - model["fps"]) > .01),
        ("Duration", f"{secs:.1f}s", f"{out_secs:.1f}s", out_secs < secs),
    ]


def encoded_estimate_mb(w: int, h: int, seconds: float) -> float:
    """Rough encoded size of the H.264 export, plus base64's one-third
    overhead. Only needs to be close enough to warn before sending."""
    pixels = max(w * h, 1)
    mbps = 8.0 if pixels <= 1280 * 720 else 16.0 if pixels <= 1920 * 1080 else 45.0
    megabytes = mbps * max(seconds, 0.1) / 8.0
    return megabytes * 4 / 3
