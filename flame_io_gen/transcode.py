"""Normalise whatever Flame exported into something a service will accept.

Flame's H.264 presets on a given box may all use constrained delivery
profiles (AVCHD and friends) that refuse ordinary frame rates such as
24.000p. The workaround is to let Flame write a format it can always produce
— ProRes — and re-encode here. A 2-second 1080p ProRes MOV is around 26 MB,
which the services reject; the same clip as H.264 is a couple of MB.

ffmpeg does the work. When it is missing the original file is passed through
unchanged, with a reason the caller can show.
"""
from __future__ import annotations
import os
import pathlib
import shutil
import subprocess

_CANDIDATES = (
    "/usr/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/opt/homebrew/bin/ffmpeg",
    "/opt/local/bin/ffmpeg", "/sw/bin/ffmpeg",
    # Flame ships its own media tooling, and artists often keep a build in
    # their home directory.
    "/opt/Autodesk/io/bin/ffmpeg", "/opt/Autodesk/mediaconverter/ffmpeg",
    os.path.expanduser("~/ffmpeg/ffmpeg"), os.path.expanduser("~/bin/ffmpeg"),
    "/Applications/ffmpeg", "/usr/local/opt/ffmpeg/bin/ffmpeg",
)
_GLOBS = ("/opt/Autodesk/*/bin/ffmpeg", "/opt/Autodesk/*/ffmpeg",
          os.path.expanduser("~/ffmpeg/*/ffmpeg"))

_HEIGHTS = {"360p": 360, "480p": 480, "540p": 540, "720p": 720,
            "1080p": 1080, "1440p": 1440, "2160p": 2160, "4k": 2160}


def find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for path in _CANDIDATES:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    import glob as _glob
    for pattern in _GLOBS:
        for path in _glob.glob(pattern):
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
    return None


def searched() -> list[str]:
    """Where find_ffmpeg looked, for the self test."""
    return ["$PATH"] + list(_CANDIDATES) + list(_GLOBS)


def available() -> tuple[bool, str]:
    exe = find_ffmpeg()
    return (True, exe) if exe else (False, "not found")


def target_height(resolution, source_height: int) -> int | None:
    """Height to scale to, or None to leave the frame alone."""
    key = str(resolution or "").strip().lower()
    if key in _HEIGHTS:
        return min(_HEIGHTS[key], source_height) or None
    digits = "".join(c for c in key if c.isdigit())
    if digits:
        return min(int(digits), source_height) or None
    return None


def needed(src, budget_mb: float) -> tuple[bool, float]:
    """Whether the export must be re-encoded to fit the service's limit.

    base64 inflates by about a third, so the file itself has to sit under
    roughly three quarters of the service's byte limit.
    """
    size_mb = pathlib.Path(src).stat().st_size / 1e6
    return size_mb > budget_mb * 0.72, size_mb


def to_h264(src, dest, resolution=None, source_height: int = 1080,
            crf: int = 20, on_status=None) -> tuple[pathlib.Path, str]:
    """Re-encode to H.264 in MP4. Returns (path, note).

    Only called when the export is too large to send as it stands — a Flame
    H.264 export of a couple of megabytes goes straight out untouched, which
    is the normal path and needs no ffmpeg at all.

    Audio is dropped: none of these models use it and it only adds bytes.
    """
    src = pathlib.Path(src)
    dest = pathlib.Path(dest)
    before = src.stat().st_size / 1e6

    exe = find_ffmpeg()
    if not exe:
        raise RuntimeError(
            f"The export is {before:.0f} MB, too large to send, and there is "
            "no ffmpeg here to re-encode it.\n\n"
            "This happens when Flame falls back to ProRes because its H.264 "
            "presets refuse the plate's frame rate.\n\n"
            "Without admin rights: shorten the range, pick a lower Output "
            "resolution, or pin a working H.264 preset in Settings — "
            "AI > Testing > List Export Presets shows which are available.")

    cmd = [exe, "-y", "-loglevel", "error", "-i", str(src), "-an"]
    height = target_height(resolution, source_height)
    if height:
        # -2 keeps the width even, which H.264 requires.
        cmd += ["-vf", f"scale=-2:{height}"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dest)]

    if on_status:
        on_status("re-encoding to H.264")
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    except Exception as exc:
        return src, f"ffmpeg could not run ({exc}) — sending the export as-is"

    if done.returncode != 0 or not dest.exists() or dest.stat().st_size < 4096:
        detail = (done.stderr or "").strip().splitlines()
        return src, ("ffmpeg failed — sending the export as-is"
                     + (f" ({detail[-1][:200]})" if detail else ""))

    after = dest.stat().st_size / 1e6
    return dest, (f"re-encoded {before:.0f} MB → {after:.1f} MB H.264"
                  + (f" at {height}p" if height else ""))
