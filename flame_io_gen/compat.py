"""Flame API compatibility layer.

Target: Flame 2027.2. Nothing here is pinned to a version number — the running
version is read at runtime and everything keys off that.

Why this file exists: Autodesk's Python API reference is not published in a
form that can be checked from outside a Flame install, and the names drift
between releases. So nothing here hardcodes a single call. Every function
tries the documented name first, then known alternates, then degrades to
something harmless. `probe()` reports exactly what resolved on this machine,
which is what the "Run Self Test" menu item prints.

Rule for anything added here: never raise into Flame's UI thread. A hook that
throws on load can get the whole package ignored.
"""
from __future__ import annotations
import os, glob, pathlib, threading, traceback

BUILD = "4cd51ad (2026-12-17)"          # replaced at commit time; see tools/stamp.py

try:
    import flame
except ImportError:          # importable outside Flame for testing
    flame = None


# --- version ------------------------------------------------------------
def version() -> tuple[int, int, int]:
    """(major, minor, patch). (0,0,0) when it cannot be determined."""
    if flame is None:
        return (0, 0, 0)
    for getter in ("get_version", "get_version_major"):
        fn = getattr(flame, getter, None)
        if not callable(fn):
            continue
        try:
            if getter == "get_version":
                parts = str(fn()).split(".")
            else:
                parts = [fn()]
                for extra in ("get_version_minor", "get_version_patch"):
                    g = getattr(flame, extra, None)
                    if callable(g):
                        parts.append(g())
            nums = []
            for p in parts[:3]:
                digits = "".join(ch for ch in str(p) if ch.isdigit())
                nums.append(int(digits) if digits else 0)
            while len(nums) < 3:
                nums.append(0)
            return tuple(nums[:3])            # type: ignore[return-value]
        except Exception:
            continue
    return (0, 0, 0)


def at_least(major: int, minor: int = 0) -> bool:
    v = version()
    return v[0] > major or (v[0] == major and v[1] >= minor)


# --- threads --------------------------------------------------------------
# Flame's UI, Qt and the macOS main menu may only be touched from the main
# thread. Doing otherwise does not raise a Python error — it aborts the whole
# application with NSInternalInconsistencyException and the artist loses their
# session. Anything that can reach the UI goes through on_main_thread.
def is_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


# --- talking to the artist ----------------------------------------------
def notify(message: str, kind: str = "info", seconds: int = 6) -> None:
    """Status line in Flame's console. Never raises, always main-thread."""
    print(f"[flame-io-gen] {message}")

    def _show():
        try:
            msgs = getattr(flame, "messages", None)
            show = getattr(msgs, "show_in_console", None) if msgs else None
            if callable(show):
                show(message, kind, seconds)
        except Exception:
            pass

    if is_main_thread():
        _show()
    else:
        on_main_thread(_show)


def on_main_thread(fn) -> None:
    """Run fn on Flame's main thread. Touching Flame from a worker thread is
    the quickest way to crash the application, so every import and UI call
    from the job thread goes through here."""
    sched = getattr(flame, "schedule_idle_event", None)
    if callable(sched):
        try:
            sched(fn)
            return
        except Exception:
            pass
    fn()                                       # outside Flame, or no scheduler


# --- export --------------------------------------------------------------
# Preset layout moves between releases, so we search rather than hardcode, and
# we rank what we find. Flame's preset folder is full of broadcast-delivery
# presets — interlaced, resolution-locked, low bitrate — and the first match
# alphabetically is usually the worst possible thing to feed a vision model.
_INTERLACED = ("1080i", "720i", "576i", "480i", "interlac")
_LOCKED_RES = ("1080", "720", "576", "480", "2048", "3840", "4096", "2160")


def _version_tag() -> str:
    v = version()
    return f"{v[0]}.{v[1]}" if v[0] else ""


def _preset_text(path: str) -> str:
    """The preset's own XML, lowercased. Cheap: these files are small."""
    try:
        if os.path.getsize(path) > 400_000:
            return ""
        with open(path, "r", errors="replace") as fh:
            return fh.read().lower()
    except Exception:
        return ""


# Scoring is based on a real listing from a 2027.2 box. What matters is the
# encoder profile the preset points at, not its name:
#
#   HIGH / default.cdxprof, MAIN / *_apple_*   consumer device profiles,
#                                              permissive about frame rate
#   hdtv_*_*mbits                              AVCHD — fixed rate/size table
#   p2_*, *intra*, *class_*, rp2027, LongG     broadcast acquisition codecs,
#                                              constrained and 100 Mbps+
#
# A Panasonic AVC-Ultra preset exports a 26 MB file for two seconds and still
# refuses some frame rates, which is the worst of both.
_PERMISSIVE = ("default.cdxprof", "_apple_", ">high<", "profile>high",
               "main_apple", "high_apple")
_CONSTRAINED = ("avchd", "baseline_rim", "p2_", "intra", "long_gop", "longg",
                "class_", "rp2027", "xdcam", "avc-ultra", "avcultra",
                "blu-ray", "bluray", "dvcpro", "hdtv_")
_BIG_RASTER = ("(2k)", "(4k)", "2160", "4096", "3840", "_2k_", "_4k_")


def _version_tag() -> str:
    v = version()
    return f"{v[0]}.{v[1]}" if v[0] else ""


def _preset_text(path: str) -> str:
    """The preset's own XML, lowercased. Cheap: these files are small."""
    try:
        if os.path.getsize(path) > 400_000:
            return ""
        with open(path, "r", errors="replace") as fh:
            return fh.read().lower()
    except Exception:
        return ""


# Flame stores the real encoder profile in a .cdxprof the preset only points
# at, so the preset XML can contain no hint of AVCHD while using it. These
# profile names are the ones that carry a fixed frame-rate/resolution table.
_CONSTRAINED_PROFILES = ("avchd", "baseline_rim", "blu-ray", "bluray",
                         "xdcam", "avc-intra", "avcintra", "dvcpro")


def _score_preset(path: str) -> int:
    """Higher is better. Wanted: an unconstrained H.264 device profile at a
    sane raster, progressive, small enough to upload."""
    name = os.path.basename(path).lower()
    body = _preset_text(path)
    haystack = name + " " + body

    is_h264 = any(h in haystack for h in ("h.264", "h264"))
    other_codec = any(c in haystack for c in
                      ("prores", "dnxhr", "dnxhd", "h.265", "hevc", "mpeg-4",
                       "mpeg4", "photo-jpeg", "photojpeg", "motion jpeg"))
    if not is_h264 and not other_codec:
        return -1000

    # Non-H.264 only after every H.264 preset: it exports fine but is far too
    # large to send without a re-encoder, which a locked-down box may lack.
    score = 0 if is_h264 else -900

    if any(marker in haystack for marker in _PERMISSIVE):
        score += 600            # accepts ordinary frame rates, modest bitrate
    if any(marker in haystack for marker in _CONSTRAINED):
        score -= 800            # fixed frame-rate tables, or 100 Mbps+
    if any(i in name for i in _INTERLACED):
        score -= 500
    if any(r in name for r in _BIG_RASTER):
        score -= 300            # the services cap at 1080p anyway

    tag = _version_tag()
    if tag:
        if f"/{tag}" in path or f"/{tag}." in path:
            score += 1000
        elif "/presets/20" in path:
            score -= 800        # another version's folder: Flame rejects it

    if path.lower().endswith(".xml") and "/mp4/" in path.lower():
        score += 100            # an .mp4 is what every service wants

    if "proxy" in name or "thumbnail" in name:
        score -= 300
    return score


def _preset_roots() -> list[str]:
    roots: list[str] = []
    exporter = getattr(flame, "PyExporter", None)
    if exporter is not None:
        getter = getattr(exporter, "get_presets_dir", None)
        vis = getattr(exporter, "PresetVisibility", None)
        typ = getattr(exporter, "PresetType", None)
        if callable(getter) and vis is not None and typ is not None:
            for v in ("Autodesk", "Shared", "Project"):
                for t in ("Movie", "Sequence_Publish", "Image_Sequence"):
                    try:
                        roots.append(getter(getattr(vis, v), getattr(typ, t)))
                    except Exception:
                        continue
        base = getattr(exporter, "get_presets_base_dir", None)
        if callable(base) and vis is not None:
            for v in ("Autodesk", "Shared", "Project"):
                try:
                    roots.append(base(getattr(vis, v)))
                except Exception:
                    continue
    roots += ["/opt/Autodesk/shared/export/presets", "/opt/Autodesk/presets"]
    return roots


def rank_presets(limit: int = 0) -> list[tuple[int, str]]:
    """All H.264 presets found, best first."""
    found: dict[str, int] = {}
    seen_roots: set[str] = set()
    for root in _preset_roots():
        if not root or root in seen_roots or not os.path.isdir(root):
            continue
        seen_roots.add(root)
        for path in glob.glob(os.path.join(root, "**", "*.xml"), recursive=True):
            # Skip obvious non-movie presets before reading anything.
            low = path.lower()
            if "movie" not in low and "quicktime" not in low and "mp4" not in low:
                continue
            score = _score_preset(path)
            if score > -1000:
                found[path] = score
    ranked = sorted(found.items(), key=lambda kv: (-kv[1], kv[0]))
    out = [(sc, pa) for pa, sc in ranked]
    return out[:limit] if limit else out


PIN_FLOOR = 500          # below this a pinned preset is not worth keeping


def pin_is_sane(path: str) -> tuple[bool, str]:
    """Whether a pinned preset still deserves to be pinned.

    A pin is set automatically by whichever preset first produced a file, and
    an early version of the ranking pinned a Panasonic broadcast codec that
    writes 26 MB for two seconds. A pin that now scores badly is dropped
    rather than honoured forever.
    """
    if not path:
        return True, ""
    if not os.path.isfile(path):
        return False, "the pinned preset no longer exists"
    score = _score_preset(path)
    if score < PIN_FLOOR:
        return False, (f"the pinned preset scores {score} "
                       f"({preset_codec(path)}) — below the bar for a usable "
                       "upload")
    return True, ""


def find_movie_preset() -> str | None:
    """Best H.264 preset available, or an override from the config file."""
    try:
        from . import config
    except ImportError:
        try:
            import config
        except ImportError:
            config = None
    if config is not None:
        try:
            override = config.load().get("export_preset", "")
            if override and os.path.isfile(override):
                return override
        except Exception:
            pass

    ranked = rank_presets(1)
    return ranked[0][1] if ranked else None


def exportable_sources(clip) -> list:
    """PyExporter wants a PyClip. A Batch selection is a PyClipNode and a
    timeline selection a PySegment, neither of which it accepts, so unwrap to
    whatever PyClip they carry. Returns (label, object) pairs, best first."""
    import inspect
    out = [("self", clip)]
    for attr in ("clip", "media", "sequence"):
        val = getattr(clip, attr, None)
        # skip only bound methods and functions; a Flame object is neither,
        # and a blanket callable() check would drop legitimate wrappers
        if val is None or inspect.isroutine(val):
            continue
        out.append((attr, val))
    for attr in ("clips", "sequences"):
        val = getattr(clip, attr, None)
        try:
            if val and not isinstance(val, str) and len(val):
                out.append((f"{attr}[0]", val[0]))
        except Exception:
            continue

    seen, uniq = set(), []
    for label, c in out:
        if id(c) not in seen:
            seen.add(id(c))
            uniq.append((label, c))
    return uniq


# Flame's exporter pops modal dialogs ("Directory Creation Failed",
# overwrite warnings) that block a background job and alarm the artist. The
# attribute names differ between releases, so set whatever exists.
_EXPORTER_FLAGS = {
    "foreground": True,
    "warn_on_overwrite": False,
    "warn_on_directory_creation": False,
    "use_top_video_track": True,
}


def _configure_exporter(exporter) -> list[str]:
    applied = []
    for name, value in _EXPORTER_FLAGS.items():
        if not hasattr(exporter, name):
            continue
        try:
            setattr(exporter, name, value)
            applied.append(name)
        except Exception:
            continue
    return applied


def exporter_attributes() -> list[str]:
    """Public attribute names on PyExporter, for the self test — the names
    are undocumented and move between releases."""
    try:
        return sorted(a for a in dir(flame.PyExporter()) if not a.startswith("_"))
    except Exception:
        return []


# --- preset introspection -------------------------------------------------
# Presets are read, never rewritten. An earlier version flattened anything
# whose tag looked path-like, which emptied rootPath and pathSuffix — the
# preset's pointer to its own codec profile (.cdxprof) — and produced a
# zero-byte export. Read only.
_PATTERN_HINTS = ("namepattern", "pathpattern", "destination", "nameprefix",
                  "filename")


def preset_codec(path: str) -> str:
    """Codec and profile as the preset states them, including the profile it
    only points at by filename. Used by the preset listing."""
    body = _preset_text(path)
    if not body:
        return "unreadable"
    bits = []
    for token in ("h.264", "h264", "h.265", "hevc", "prores", "dnxhr",
                  "dnxhd", "mpeg-4", "photo-jpeg"):
        if token in body:
            bits.append(token.upper())
            break
    for profile in _CONSTRAINED_PROFILES + ("high", "main", "baseline"):
        if profile in body:
            bits.append(profile.upper())
    # The real encoder profile usually lives in a .cdxprof the preset names.
    for marker in (".cdxprof",):
        at = body.find(marker)
        if at > 0:
            start = body.rfind("/", 0, at) + 1
            bits.append(body[start:at + len(marker)])
            break
    return " / ".join(dict.fromkeys(bits)) or "unknown"


def preset_patterns(path: str) -> list[tuple[str, str]]:
    """(tag, text) for elements that look like output naming, for the export
    test. Informational only."""
    import xml.etree.ElementTree as ET
    out = []
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return out
    for el in root.iter():
        text = (el.text or "").strip()
        if not text or len(text) > 300:
            continue
        if any(h in el.tag.lower() for h in _PATTERN_HINTS):
            out.append((el.tag, text))
    return out


_MOVIE_EXTS = ("mov", "mp4", "m4v", "MOV", "MP4", "M4V")
_MIN_MOVIE_BYTES = 4096


def _movies_in(out_dir: str) -> set[str]:
    return {p for ext in _MOVIE_EXTS
            for p in glob.glob(os.path.join(out_dir, f"*.{ext}"))}


def playable(path: str) -> tuple[bool, str]:
    """Whether a file Flame left behind is actually a usable movie.

    Flame can fail an export and still leave a stub on disk. Treating the
    file's existence as success meant a broken clip was uploaded to the
    service, which then rejected it with an error about its own request —
    sending the investigation to the wrong system entirely.
    """
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        return False, str(exc)
    if size < _MIN_MOVIE_BYTES:
        return False, f"only {size} bytes"
    try:
        with open(path, "rb") as fh:
            head = fh.read(64)
    except OSError as exc:
        return False, str(exc)
    if b"ftyp" not in head and b"moov" not in head:
        return False, "no MP4/QuickTime header"
    return True, f"{size / 1e6:.1f} MB"


def export_clip(clip, out_dir: str, preset: str | None = None,
                remembered: str | None = None, on_success=None,
                pinned: bool = False) -> str:
    """Export one clip to out_dir as a movie. Returns the written file path.

    MUST run on Flame's main thread. The exporter raises a progress dialog,
    which updates the macOS application menu; from a worker thread that is an
    'API misuse' NSException and Flame aborts with SIGABRT, losing the
    artist's session. Calling this off the main thread is refused outright
    rather than risking that.

    Flame answers "Wrong input type. Check values property for help." for both
    a source it will not take and a preset from another version's folder, so
    on failure this reports exactly what it tried.
    """
    if flame is not None and not is_main_thread():
        raise RuntimeError(
            "export_clip must run on Flame's main thread — exporting from a "
            "worker thread crashes Flame. This is a bug in the caller.")

    preset = preset or find_movie_preset()
    if not preset:
        raise RuntimeError(
            "No H.264 export preset found. Run AI > Run Self Test and send "
            "the report — the preset folder layout differs on this machine.")

    os.makedirs(out_dir, exist_ok=True)
    if not os.path.isdir(out_dir):
        raise RuntimeError(f"Could not create the export folder: {out_dir}")

    # Try the ranked presets in order. A box can carry several H.264 presets
    # whose real encoder profile differs, and only some accept a given frame
    # rate — a 24.000p plate is refused by every AVCHD profile at any
    # resolution. Stopping at the first preset would strand the job.
    presets = [preset]
    if not pinned:
        for _, candidate in rank_presets(8):
            if candidate not in presets:
                presets.append(candidate)
    # Pinned means pinned: one preset, one attempt, no dialogs from the walk.

    wraps = {"single": lambda c: c, "list": lambda c: [c]}
    combos = [(src_label, src, w_label)
              for src_label, src in exportable_sources(clip)
              for w_label in ("single", "list")]

    # A combination that worked before goes first, and on success we stop.
    # Each failed attempt can raise its own modal in Flame, so the fewer
    # attempts the better once the right one is known.
    if remembered:
        combos.sort(key=lambda c: f"{c[0]}|{c[2]}" != remembered)

    attempts: list[str] = []
    for use_preset in presets:
        tag = os.path.basename(use_preset)
        for src_label, source, w_label in combos:
            kind = type(source).__name__
            before = _movies_in(out_dir)      # only judge files this attempt made
            exporter = flame.PyExporter()
            _configure_exporter(exporter)
            failed = None
            try:
                exporter.export(wraps[w_label](source), use_preset, out_dir)
            except Exception as exc:
                failed = str(exc)

            fresh = _movies_in(out_dir) - before
            good = []
            for path in fresh:
                ok, why = playable(path)
                if ok:
                    good.append(path)
                else:
                    attempts.append(f"  [{tag}] {src_label} ({kind}) as "
                                    f"{w_label}: wrote an unusable file ({why})")

            if good:
                if on_success:
                    on_success(f"{src_label}|{w_label}", use_preset)
                return max(good, key=os.path.getmtime)

            if failed is not None:
                attempts.append(
                    f"  [{tag}] {src_label} ({kind}) as {w_label}: {failed}")
                low = failed.lower()
                if ("unsupported combination" in low
                        or "cannot export clip" in low
                        or "unsupported" in low):
                    break          # the preset is wrong, not the source: each
                                   # retry only raises another modal
            elif not fresh:
                attempts.append(f"  [{tag}] {src_label} ({kind}) as {w_label}: "
                                "returned, but wrote no movie")

    raise RuntimeError(
        "Flame would not export this selection.\n"
        f"flame : {'.'.join(map(str, version()))}\n"
        f"presets tried: {len(presets)}\n"
        "tried:\n" + "\n".join(attempts) +
        "\n\nIf every preset reports an unsupported frame rate, this plate's "
        "rate is outside what any installed H.264 profile accepts. Run "
        "AI > Testing > List Export Presets and pin a working one in "
        "Settings.")


# --- clip metadata --------------------------------------------------------
def _first_attr(obj, names, default=None):
    for n in names:
        if not hasattr(obj, n):
            continue
        try:
            v = getattr(obj, n)
            v = v() if callable(v) else v
            if v is not None:
                return v
        except Exception:
            continue
    return default


def _to_number(value, default: float) -> float:
    """Flame returns wrapped types and strings like '23.976 fps'."""
    if value is None:
        return default
    for probe in (value, getattr(value, "frame", None),
                  getattr(value, "value", None)):
        if probe is None:
            continue
        try:
            return float(probe)
        except (TypeError, ValueError):
            pass
    text = "".join(ch for ch in str(value) if ch.isdigit() or ch == ".")
    try:
        return float(text)
    except ValueError:
        return default


def clip_info(clip) -> dict:
    """Width, height, fps and frame count, with sane fallbacks."""
    return {
        "width":  int(_to_number(_first_attr(clip, ("width",)), 1920)),
        "height": int(_to_number(_first_attr(clip, ("height",)), 1080)),
        "fps":    _to_number(_first_attr(clip, ("frame_rate", "framerate")), 24.0),
        "frames": int(_to_number(_first_attr(clip, ("duration", "no_of_frames")), 1)),
        "name":   str(_first_attr(clip, ("name",), "clip")),
    }


# --- import back into Batch ----------------------------------------------
def plain(value) -> str:
    """Text of a Flame attribute. str() on a PyAttribute keeps the quotes —
    "'Schematic Reel 1'" — which then matches no reel by name."""
    getter = getattr(value, "get_value", None)
    if callable(getter):
        try:
            value = getter()
        except Exception:
            pass
    return str(value).strip().strip("'\"")


def safe_name(label: str, limit: int = 96) -> str:
    cleaned = "".join(c if (c.isalnum() or c in "_-") else "_" for c in label)
    while "__" in cleaned:
        cleaned = cleaned.replace("__", "_")
    return cleaned.strip("_")[:limit] or "ai_result"


def _batch_reel_names(batch) -> list[str]:
    """Schematic reels only. import_clip takes those by name; a shelf reel
    such as 'Batch Renders' answers "Could not find the specified Reel"."""
    names: list[str] = []
    try:
        for reel in (getattr(batch, "reels", None) or []):
            name = plain(getattr(reel, "name", ""))
            if name and name not in names:
                names.append(name)
    except Exception:
        pass
    return names


_NO_CLIP = ("no clip to import", "no clip", "unsupported", "cannot read",
            "invalid media")


def _import_file(path: str, label: str) -> tuple[bool, str, list[str], bool]:
    """One file, every destination. Returns (ok, message, tried, unreadable).

    `unreadable` means Flame looked inside the file and found no clip — a
    verdict on the file, not on the destination, so asking every other reel
    the same question only adds noise and the caller should convert instead.
    """
    tried: list[str] = []
    unreadable = False
    batch = getattr(flame, "batch", None)
    importer = getattr(batch, "import_clip", None) if batch is not None else None

    if callable(importer):
        existing = _batch_reel_names(batch)
        candidates = list(existing)
        if not candidates:
            candidates = ["Schematic Reel 1"]

        for reel_name in candidates:
            try:
                node = importer(path, reel_name)
            except Exception as exc:
                tried.append(f"Batch reel '{reel_name}': {exc}")
                if any(k in str(exc).lower() for k in _NO_CLIP):
                    unreadable = True
                    break
                continue
            if node is None:
                tried.append(f"Batch reel '{reel_name}': returned nothing")
                continue
            try:
                node.name = label
            except Exception:
                pass
            return True, f"imported into Batch reel '{reel_name}' as {label}", tried, False

        # Only make a reel when the Batch truly has none; an empty new reel
        # beside existing ones helps nobody.
        creator = getattr(batch, "create_reel", None)
        if not existing and not unreadable and callable(creator):
            try:
                creator("AI Results")
                node = importer(path, "AI Results")
                if node is not None:
                    try:
                        node.name = label
                    except Exception:
                        pass
                    return True, (f"imported into new Batch reel 'AI Results' "
                                  f"as {label}"), tried, False
            except Exception as exc:
                tried.append(f"new Batch reel: {exc}")
                if any(k in str(exc).lower() for k in _NO_CLIP):
                    unreadable = True
    else:
        tried.append("no Batch with import_clip is available")

    if unreadable:
        return False, "", tried, True

    media_import = getattr(flame, "import_clips", None)
    if callable(media_import):
        destinations = []
        try:
            ws = flame.projects.current_project.current_workspace
            for group in (ws.desktop.reel_groups or []):
                for reel in (group.reels or []):
                    destinations.append((f"Desktop reel '{plain(reel.name)}'", reel))
            for lib in (ws.libraries or []):
                destinations.append((f"library '{plain(lib.name)}'", lib))
        except Exception as exc:
            tried.append(f"finding a Media Panel destination: {exc}")
        empties = 0
        for where, dest in destinations[:4]:
            try:
                clips = media_import(path, dest)
            except Exception as exc:
                tried.append(f"{where}: {exc}")
                continue
            if clips:
                try:
                    clips[0].name = label
                except Exception:
                    pass
                return True, (f"imported into the Media Panel, {where}, as "
                              f"{label}"), tried, False
            tried.append(f"{where}: returned nothing")
            empties += 1
            if empties >= 2:           # the file, not the destination
                return False, "", tried, True
    return False, "", tried, unreadable


def _staging_dirs() -> list[str]:
    """Places outside the artist's protected home folders. On macOS, Documents
    and Desktop are privacy-protected per application, and Flame reads media
    through helper services that may not be allowed in even when Python is —
    the folder then simply does not exist as far as Flame is concerned."""
    out = []
    for base in ("/Users/Shared", "/var/tmp", "/tmp"):
        if not os.path.isdir(base):
            continue
        d = os.path.join(base, "flame-io-gen")
        try:
            os.makedirs(d, exist_ok=True)
            probe = os.path.join(d, ".w")
            open(probe, "w").close()
            os.remove(probe)
            out.append(d)
        except OSError:
            continue
    return out


def import_result(path: str, label: str) -> tuple[bool, str]:
    """Bring a finished file into Flame. MUST run on the main thread.

    The file is tried as it came. If Flame finds no clip in it — its movie
    reader is stricter than a desktop player's — the file is rewritten as
    ProRes in a QuickTime MOV and tried again. The message always says what
    was in the file, what was tried, and where the file is.
    """
    try:
        from . import transcode
    except ImportError:
        import transcode

    label = safe_name(label)
    what = transcode.describe(path)

    ok, message, tried, unreadable = _import_file(path, label)
    if ok:
        return True, message

    notes = [f"as delivered ({what}):"] + [f"  {t}" for t in tried]

    # Same file, from a folder Flame is sure to be able to see.
    import shutil
    source = path
    src = os.path.abspath(path)
    job = os.path.basename(os.path.dirname(src))
    for folder in _staging_dirs():
        if src.startswith(folder + os.sep):
            continue
        staged = os.path.join(folder, f"{job}_{os.path.basename(src)}")
        try:
            shutil.copyfile(src, staged)
        except OSError as exc:
            notes.append(f"copy to {folder}: {exc}")
            continue
        ok, message, tried2, _ = _import_file(staged, label)
        if ok:
            return True, (message + f" (from {staged} — Flame could not see "
                          f"{os.path.dirname(src)}; set Output folder to "
                          f"{folder} in Settings)")
        notes += [f"copied to {staged}:"] + [f"  {t}" for t in tried2]
        source = staged                  # convert next to a visible copy
        break

    converted, how = transcode.for_flame(source)
    notes += [f"  {h}" for h in how]
    if converted:
        ok, message, tried2, _ = _import_file(str(converted), label)
        if ok:
            return True, message + " (converted to ProRes — Flame could not read the original)"
        notes += [f"converted ({transcode.describe(converted)}):"]
        notes += [f"  {t}" for t in tried2]

    for leftover in {source, str(converted) if converted else source} - {path}:
        try:
            os.remove(leftover)          # no strays outside the job folder
        except OSError:
            pass
    return False, ("could not import it automatically.\n\nThe finished file "
                   f"is here — drag it into Flame:\n{path}\n\n"
                   + "\n".join(notes))


def import_to_batch(path: str, label: str, on_done=None) -> None:
    """Schedule import_result on Flame's main thread and report the outcome
    where the artist will see it."""
    def _do():
        try:
            ok, message = import_result(path, label)
        except Exception:
            ok, message = False, (f"import crashed.\n\nThe finished file is "
                                  f"here:\n{path}\n\n{traceback.format_exc()}")
        print(f"[flame-io-gen] {message}")
        notify(("Done — " if ok else "Finished, but ") + message.splitlines()[0],
               "info" if ok else "warning", 15)
        if on_done:
            try:
                on_done(ok, message)
            except Exception:
                pass
        if not ok:                      # never leave the artist guessing
            try:
                try:
                    from . import dialog
                except ImportError:
                    import dialog
                dialog.show_report("The result is ready, but " + message)
            except Exception:
                pass
    on_main_thread(_do)


# --- menu syntax ----------------------------------------------------------
# Autodesk's submenu syntax is not in any page that can be read from outside
# a Flame install, but Flame ships the canonical example on disk. Rather than
# guess the key name, read it from the machine that knows.
_MENU_DOCS = ("custom_actions_hook.py", "custom_menu_structure.py")


def menu_syntax_hints(max_lines: int = 14) -> list[str]:
    hits: list[str] = []
    roots = ["/opt/Autodesk"]
    for root in roots:
        if not os.path.isdir(root):
            continue
        for doc in _MENU_DOCS:
            for path in glob.glob(os.path.join(root, "**", doc),
                                  recursive=True)[:4]:
                try:
                    with open(path, "r", errors="replace") as fh:
                        for n, line in enumerate(fh, 1):
                            low = line.lower()
                            if ("hierarchy" in low or "submenu" in low
                                    or '"order"' in low or "'order'" in low):
                                hits.append(f"{os.path.basename(path)}:{n}: "
                                            + line.strip()[:120])
                                if len(hits) >= max_lines:
                                    return hits
                except Exception:
                    continue
    return hits


# --- self test -----------------------------------------------------------
def probe(clip=None) -> str:
    """Human-readable report of what resolved on this machine."""
    lines = ["flame-io-gen self test", "=" * 48]
    lines.append(f"build              : {BUILD}")
    lines.append(f"flame module       : {'yes' if flame else 'NOT IMPORTABLE'}")
    lines.append(f"version            : {'.'.join(map(str, version()))}")

    for name in ("messages", "schedule_idle_event", "batch", "PyExporter",
                 "projects"):
        lines.append(f"flame.{name:<13}: {'yes' if hasattr(flame, name) else 'MISSING'}")

    show = getattr(getattr(flame, "messages", None), "show_in_console", None)
    lines.append(f"show_in_console    : {'yes' if callable(show) else 'MISSING'}")

    batch = getattr(flame, "batch", None)
    lines.append(f"batch.import_clip  : "
                 f"{'yes' if callable(getattr(batch, 'import_clip', None)) else 'MISSING'}")

    try:
        try:
            from . import net
        except ImportError:
            import net
        lines.append(f"CA bundle          : {net.ca_source()}")
    except Exception as exc:
        lines.append(f"CA bundle          : unresolved ({exc})")

    hints = menu_syntax_hints()
    if hints:
        lines.append("menu syntax (from Flame's own example files):")
        lines += [f"  {h}" for h in hints]
    else:
        lines.append("menu syntax     : no example files found under /opt/Autodesk")

    try:
        try:
            from . import transcode
        except ImportError:
            import transcode
        ok, where = transcode.available()
        lines.append(f"ffmpeg             : {where}")
        if not ok:
            lines.append("  REQUIRED: Flame's H.264 presets may refuse this")
            lines.append("  plate's frame rate, in which case the export is")
            lines.append("  ProRes and must be re-encoded before upload.")
            lines.append("  Install with: brew install ffmpeg")
            for place in transcode.searched():
                lines.append(f"    looked in {place}")
    except Exception as exc:
        lines.append(f"ffmpeg             : unknown ({exc})")

    attrs = exporter_attributes()
    if attrs:
        lines.append("PyExporter attrs   : " + ", ".join(attrs))

    preset = find_movie_preset()
    lines.append(f"H.264 preset       : {preset or 'NOT FOUND'}")
    ranked = rank_presets(6)
    if ranked:
        lines.append("  candidates (best first, score in brackets):")
        for score, path in ranked:
            lines.append(f"   [{score:>4}] {os.path.basename(path)}")
        lines.append('  pin one with "export_preset" in '
                     '~/.config/flame-io-gen/config.json')

    try:
        from PySide6 import __version__ as pv
        lines.append(f"PySide             : 6 ({pv})")
    except ImportError:
        try:
            from PySide2 import __version__ as pv
            lines.append(f"PySide             : 2 ({pv})")
        except ImportError:
            lines.append("PySide             : NEITHER 6 NOR 2")

    if clip is not None:
        lines.append("-" * 48)
        lines.append(f"selected clip type : {type(clip).__name__}")
        for k, v in clip_info(clip).items():
            lines.append(f"  {k:<17}: {v}")
        present = [a for a in ("width", "height", "frame_rate", "duration",
                               "bit_depth", "ratio", "name")
                   if hasattr(clip, a)]
        lines.append(f"  attrs present    : {', '.join(present) or 'none'}")

    lines.append("=" * 48)
    return "\n".join(lines)
