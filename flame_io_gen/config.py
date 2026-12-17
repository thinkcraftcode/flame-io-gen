import json, os, pathlib, sys, time

CFG = pathlib.Path.home() / ".config" / "flame-io-gen" / "config.json"

# Output must be somewhere Flame itself can read. On macOS the home folders
# (Documents, Desktop) are privacy-protected per application and Flame cannot
# see into them, so the shared folder is used. Linux has no such barrier.
if sys.platform == "darwin":
    WORK_DIR = pathlib.Path("/Users/Shared/flame-io-gen")
else:
    WORK_DIR = pathlib.Path.home() / "flame-io-gen"
_OLD_WORK_DIRS = {str(pathlib.Path.home() / "flame-io-gen-jobs"),
                  str(pathlib.Path.home() / "Documents" / "flame-io-gen")}
TAG = "_ai-gen_"


def stamp() -> str:
    """yymmdd_hhmm — shared by a job's folder and its result file."""
    return time.strftime("%y%m%d_%H%M")


def result_name(source, when: str, ext: str = ".mp4") -> str:
    """<original name>_ai-gen_<yymmdd_hhmm>.<ext>"""
    return f"{pathlib.Path(str(source)).stem}{TAG}{when}{ext}"

DEFAULTS = {
    "venice_api_key": "", "google_api_key": "", "runway_api_key": "",
    "default_service": "venice",
    "default_model": "",        # remembered per service
    "venice_max_mb": 25,        # encoded-size cap; Raw on the dialog bypasses
    "ca_bundle": "",        # pin a CA bundle .pem if TLS fails
    "export_preset": "",    # pin an absolute .xml path to override ranking
    "export_combo": "",     # cached "<source attr>|<single|list>" that worked
    "work_dir": str(WORK_DIR),
}


def load():
    d = dict(DEFAULTS)
    if CFG.exists():
        try:
            d.update(json.loads(CFG.read_text()))
        except Exception:
            pass            # a corrupt config must not stop the plugin loading

    # Move anyone still pointing at the old default, but never touch a path
    # the artist chose themselves.
    if d.get("work_dir") in _OLD_WORK_DIRS:
        d["work_dir"] = str(WORK_DIR)

    # A facility-wide key in the environment overrides the personal file.
    d["google_api_key"] = os.environ.get(
        "FLAME_IOGEN_GOOGLE_KEY", d.get("google_api_key") or d.get("api_key", ""))
    d["runway_api_key"] = os.environ.get(
        "FLAME_IOGEN_RUNWAY_KEY", d["runway_api_key"])
    d["venice_api_key"] = os.environ.get(
        "FLAME_IOGEN_VENICE_KEY", d.get("venice_api_key", ""))
    return d


def save(d):
    CFG.parent.mkdir(parents=True, exist_ok=True)
    CFG.write_text(json.dumps(d, indent=2))
    os.chmod(CFG, 0o600)


def job_dir(cfg, name):
    """Create and return a job folder, verified writable before Flame is
    pointed at it — Flame's own 'Directory Creation Failed' dialog blocks the
    whole export behind a modal."""
    root = pathlib.Path(cfg.get("work_dir") or WORK_DIR).expanduser()
    job, n = root / name, 1
    while job.exists() and any(job.iterdir()):   # second job in one minute
        n += 1
        job = root / f"{name}_{n}"
    job.mkdir(parents=True, exist_ok=True)
    probe = job / ".writable"
    probe.write_bytes(b"")          # raises here, with a real path, not in Flame
    try:
        probe.unlink()
    except OSError:
        pass                        # deletion may be restricted; harmless
    return job
