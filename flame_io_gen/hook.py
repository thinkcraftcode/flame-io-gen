"""Flame entry points. Runs the network job on a thread so Flame stays usable."""
import os, threading, time, pathlib
import flame
from . import config, dialog
from .providers import PROVIDERS, DEFAULT

def _export_clip(clip, out_dir, in_f, out_f):
    """Export the selection to an H.264 mp4 via Flame's exporter.
    TODO(verify on 2027): preset path; 2026 fallback uses the same API."""
    exp = flame.PyExporter(); exp.foreground = True
    preset = os.path.join(flame.PyExporter.get_presets_dir(
        flame.PyExporter.PresetVisibility.Autodesk, flame.PyExporter.PresetType.Movie),
        "QuickTime", "QuickTime (8-bit H.264).xml")
    exp.export(clip, preset, out_dir)
    return next(pathlib.Path(out_dir).glob("*.mov"), None) or next(pathlib.Path(out_dir).glob("*.mp4"))

def _import_to_batch(path, label):
    def _do():
        b = flame.batch
        clip = b.import_clip(str(path), "Schematic Reel 1")
        clip.name = label
    flame.schedule_idle_event(_do)   # must touch Flame from its main thread

def _run_job(clip, opts, cfg):
    job = pathlib.Path(cfg["work_dir"]) / time.strftime("%Y%m%d_%H%M%S"); job.mkdir(parents=True)
    say = lambda s: flame.schedule_idle_event(lambda: flame.messages.show_in_console(f"{opts['service']}: {s}", "info", 6))
    prov = PROVIDERS[opts["service"]]; key = cfg[prov.key_name]
    try:
        say("exporting"); src = _export_clip(clip, str(job), opts["in"], opts["out"])
        say("uploading")
        kw = {"w": opts["w"], "h": opts["h"], "out_format": opts.get("out_format")} if opts["service"] == "runway" else {}
        uri, k = prov.run(key, opts["model"], src, opts["prompt"], opts["resolution"], say, **kw)
        out = prov.download(k, uri, job / "result.mp4")
        _import_to_batch(out, f"{opts['service']}_{opts['model']}_{opts['resolution']}")
        say("done — new clip in Batch")
    except Exception as e:
        say(f"failed: {e}")

def _launch(selection):
    cfg = config.load()
    opts = dialog.OptionsDialog(selection[0], PROVIDERS, cfg).run()
    if not opts: return
    prov = PROVIDERS[opts["service"]]
    if not cfg[prov.key_name]:
        cfg[prov.key_name] = dialog.ask_key(prov.label)
        if not cfg[prov.key_name]: return
        config.save(cfg)
    threading.Thread(target=_run_job, args=(selection[0], opts, cfg), daemon=True).start()

def _is_clip(sel):
    return len(sel) == 1 and isinstance(sel[0], (flame.PyClipNode, flame.PyClip))

def get_batch_custom_ui_actions():
    return [{"name": "AI", "actions": [
        {"name": "Edit with AI...", "isVisible": _is_clip, "execute": _launch}]}]

def get_media_panel_custom_ui_actions():
    return get_batch_custom_ui_actions()
