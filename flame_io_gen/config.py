import json, os, pathlib
CFG = pathlib.Path.home() / ".config" / "flame-io-gen" / "config.json"
DEFAULTS = {"google_api_key": "", "runway_api_key": "", "default_service": "google",
            "default_model": "gemini-omni-1.2-flash",
            "ca_bundle": "",       # pin a CA bundle .pem if TLS fails
            "export_preset": "",   # pin an absolute .xml path to override preset ranking
            "work_dir": str(pathlib.Path.home() / "flame-io-gen-jobs")}

def load():
    d = dict(DEFAULTS)
    if CFG.exists():
        d.update(json.loads(CFG.read_text()))
    # Company-wide key later: env var overrides the personal file.
    d["google_api_key"] = os.environ.get("FLAME_IOGEN_GOOGLE_KEY", d.get("google_api_key") or d.get("api_key", ""))
    d["runway_api_key"] = os.environ.get("FLAME_IOGEN_RUNWAY_KEY", d["runway_api_key"])
    return d

def save(d):
    CFG.parent.mkdir(parents=True, exist_ok=True)
    CFG.write_text(json.dumps(d, indent=2)); os.chmod(CFG, 0o600)
