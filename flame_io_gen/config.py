import json, os, pathlib, sys, time

CFG = pathlib.Path.home() / ".config" / "flame-io-gen" / "config.json"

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
    "fal_api_key": "",
    "default_service": "venice",
    "default_model": "",
    "venice_max_mb": 25,
    "ca_bundle": "",
    "export_preset": "",
    "export_combo": "",
    "work_dir": str(WORK_DIR),
}


def load():
    d = dict(DEFAULTS)
    if CFG.exists():
        try:
            d.update(json.loads(CFG.read_text()))
        except Exception:
            pass

    if not d.get("preset_follows_output"):
        d["export_preset"] = ""
        d["preset_follows_output"] = True
    if d.get("work_dir") in _OLD_WORK_DIRS:
        d["work_dir"] = str(WORK_DIR)

    d["google_api_key"] = os.environ.get(
        "FLAME_IOGEN_GOOGLE_KEY", d.get("google_api_key") or d.get("api_key", ""))
    d["runway_api_key"] = os.environ.get(
        "FLAME_IOGEN_RUNWAY_KEY", d["runway_api_key"])
    d.pop("higgsfield_api_key", None)
    if d.get("default_service") == "higgsfield":
        d["default_service"], d["default_model"] = "venice", ""
    d["fal_api_key"] = os.environ.get(
        "FLAME_IOGEN_FAL_KEY", d.get("fal_api_key", ""))
    d["venice_api_key"] = os.environ.get(
        "FLAME_IOGEN_VENICE_KEY", d.get("venice_api_key", ""))
    return d


def save(d):
    CFG.parent.mkdir(parents=True, exist_ok=True)
    CFG.write_text(json.dumps(d, indent=2))
    os.chmod(CFG, 0o600)


def job_dir(cfg, name):
    root = pathlib.Path(cfg.get("work_dir") or WORK_DIR).expanduser()
    job, n = root / name, 1
    while job.exists() and any(job.iterdir()):
        n += 1
        job = root / f"{name}_{n}"
    job.mkdir(parents=True, exist_ok=True)
    probe = job / ".writable"
    probe.write_bytes(b"")
    try:
        probe.unlink()
    except OSError:
        pass
    return job
