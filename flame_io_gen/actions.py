"""The menu actions themselves.

Registration lives in flame_io_gen_hook.py, one level up — Flame only finds
get_*_custom_ui_actions in a top-level .py file. This module deliberately does
NOT define those names, so Flame importing it standalone registers nothing
twice.

Everything that touches the network runs on a worker thread so Flame stays
usable; everything that touches Flame goes back through compat.on_main_thread.
"""
from __future__ import annotations
import os, pathlib, threading, time, traceback

import flame                                   # noqa: F401  (present in Flame)
try:
    from . import compat, config, transcode
    from .providers import PROVIDERS
except ImportError:            # Flame imported this file as a loose module
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import compat, config, transcode
    from providers import PROVIDERS

TARGET = (2027, 2)          # the only version this is built for


def _dialog():
    """Imported on use, not on load. It pulls in PySide, and a PySide failure
    at load time would cost the whole menu instead of one action."""
    try:
        from . import dialog
    except ImportError:
        import dialog                                  # loose-module fallback
    return dialog


def _run_job(src, job, opts, cfg):
    """Network half of the job. Runs on a worker thread, and therefore must
    never touch Flame — the export already happened on the main thread, and
    the import back is marshalled there by compat.import_to_batch."""
    prov = PROVIDERS[opts["service"]]
    key = cfg[prov.key_name]
    stage = {"name": prov.label.split()[0]}
    trail: list[str] = []

    def say(msg, where=None):
        if where:
            stage["name"] = where
        trail.append(f"{stage['name']}: {msg}")
        compat.notify(f"{stage['name']}: {msg}")

    try:
        # A Flame H.264 export of a few megabytes goes out untouched — the
        # normal path, and it needs no re-encoder. Only a heavy export, which
        # means Flame fell back to ProRes, has to be re-encoded first.
        budget = float(getattr(prov, "max_upload_mb", 0)
                       or cfg.get("venice_max_mb") or 25)
        must, size_mb = transcode.needed(src, budget)
        if must:
            say(f"export is {size_mb:.0f} MB, over the {budget:.0f} MB limit")
            src, note = transcode.to_h264(
                src, pathlib.Path(job) / "upload.mp4",
                resolution=opts.get("resolution"),
                source_height=opts.get("h") or 1080,
                on_status=say)
            say(note)
        else:
            say(f"export is {size_mb:.1f} MB — sending as-is")

        ok, why = compat.playable(str(src))
        if not ok:
            raise RuntimeError(f"nothing usable to upload ({why})")

        say("uploading")
        kw = {"w": opts["w"], "h": opts["h"]}
        if opts["service"] == "runway":
            kw["out_format"] = opts.get("out_format")
        elif opts["service"] == "venice":
            kw["seconds"] = opts.get("seconds")
            kw["raw"] = opts.get("raw", False)
            kw["max_mb"] = cfg.get("venice_max_mb")
        else:
            kw.pop("w"); kw.pop("h")
        uri, dl_key = prov.run(key, opts["model"], src, opts["prompt"],
                               opts["resolution"], say, **kw)

        say("downloading")
        out = pathlib.Path(prov.download(
            dl_key, uri, job / config.result_name(src, opts["stamp"])))

        # Judge the result leniently. playable() exists to catch the empty
        # stubs Flame leaves after a failed export; a service's file may be a
        # perfectly good video in a container that check does not know. Only
        # something that cannot be a video stops the job here.
        size = out.stat().st_size if out.exists() else 0
        if size < 4096:
            head = out.read_bytes()[:200] if out.exists() else b""
            raise RuntimeError(
                f"the service returned {size} bytes, which is not a video: "
                f"{head.decode('utf-8', 'replace')}")
        ok, why = compat.playable(str(out))
        say(f"received {size / 1e6:.1f} MB"
            + ("" if ok else f" (unrecognised header: {why}) — importing anyway"))

        def _imported(ok, message):
            trail.append(("imported: " if ok else "NOT imported: ") + message)
            try:
                (job / "job.log").write_text(
                    f"build: {compat.BUILD}\nresult: {out}\n\n"
                    + "\n".join(trail) + "\n")
            except Exception:
                pass

        say("importing into Batch")
        compat.import_to_batch(str(out), out.stem, on_done=_imported)
    except Exception as exc:
        say(f"failed: {exc}")
        print(traceback.format_exc())
        limits = getattr(prov, "_constraints", {}).get(opts.get("model"))
        report = (f"stage: {stage['name']}\n"
                  f"build: {compat.BUILD}\n"
                  f"model: {opts.get('model')}\n"
                  f"model constraints: {limits}\n"
                  f"clip: {opts.get('w')}x{opts.get('h')}, "
                  f"{opts.get('seconds')}s, output {opts.get('resolution')}\n\n"
                  "progress:\n" + "\n".join(f"  {t}" for t in trail)
                  + "\n\n" + traceback.format_exc())
        for label, mod in (("client", "client"), ("net", "net")):
            try:                   # the exact bytes we sent and got back
                try:
                    m = __import__(f"flame_io_gen.{mod}", fromlist=[mod])
                except ImportError:
                    m = __import__(mod)
                text = m.dump()
                if text and text.strip() not in ("[]", ""):
                    report += (f"\n\n{label} exchanges (keys redacted):\n"
                               + text)
            except Exception:
                continue
        (job / "error.log").write_text(report)
        compat.notify(f"details written to {job / 'error.log'}", "error", 15)


def _launch(selection):
    dialog = _dialog()
    cfg = config.load()
    clip = selection[0]

    opts = dialog.OptionsDialog(clip, PROVIDERS, cfg).run()
    if not opts:
        return

    prov = PROVIDERS[opts["service"]]
    if not cfg[prov.key_name]:
        cfg[prov.key_name] = dialog.ask_key(prov.label)
        if not cfg[prov.key_name]:
            return
        config.save(cfg)

    changed = False
    if opts.get("model") and cfg.get("default_model") != opts["model"]:
        cfg["default_model"] = opts["model"]
        cfg["default_service"] = opts["service"]
        changed = True
    if opts.get("work_dir") and opts["work_dir"] != cfg.get("work_dir"):
        cfg["work_dir"] = opts["work_dir"]          # remembered for next time
        changed = True
    if changed:
        config.save(cfg)
    opts["stamp"] = config.stamp()

    # The export happens HERE, on the main thread, before any thread starts.
    # Flame's exporter drives a progress dialog; running it on a worker thread
    # aborts the application. It is quick, so the brief block is the price of
    # not losing the artist's session.
    try:
        job = config.job_dir(cfg, opts["stamp"])
    except Exception as exc:
        compat.notify(f"Flame: cannot write to the output folder: {exc}",
                      "error", 15)
        _dialog().show_report(
            f"Output folder is not writable\n\n{cfg.get('work_dir')}\n\n"
            f"{exc}\n\nChange it in Settings...")
        return

    ok_pin, why_pin = compat.pin_is_sane(cfg.get("export_preset", ""))
    if not ok_pin:
        compat.notify(f"Flame: unpinning the export preset — {why_pin}",
                      "warning", 10)
        cfg["export_preset"] = ""
        cfg["export_combo"] = ""
        config.save(cfg)

    compat.notify("Flame: exporting")
    try:
        def _remember(combo, used_preset):
            changed = False
            if cfg.get("export_combo") != combo:
                cfg["export_combo"] = combo; changed = True
            # Pin the preset that actually produced a file, so the next job
            # does not walk the list and raise a modal per failure again.
            if cfg.get("export_preset") != used_preset:
                cfg["export_preset"] = used_preset; changed = True
            if changed:
                config.save(cfg)

        src = compat.export_clip(clip, str(job),
                                 remembered=cfg.get("export_combo") or None,
                                 on_success=_remember,
                                 pinned=bool(cfg.get("export_preset")))
    except Exception as exc:
        compat.notify(f"Flame: export failed: {exc}", "error", 12)
        (job / "error.log").write_text("stage: Flame export\n"
                                       f"build: {compat.BUILD}\n\n"
                                       + traceback.format_exc())
        _dialog().show_report(f"Export failed\n\n{exc}")
        return

    ok, why = compat.playable(src)
    if not ok:
        compat.notify(f"Flame: export produced an unusable file ({why})",
                      "error", 12)
        _dialog().show_report(
            f"Export produced an unusable file\n\n{src}\n{why}\n\n"
            "Nothing was uploaded.")
        return

    # Only the network half runs off-thread.
    threading.Thread(target=_run_job, args=(src, job, opts, cfg),
                     daemon=True).start()


def _self_test(selection):
    """Prints what the API probe resolved and writes it beside the job folder.
    Run this first on any new Flame version and send me the report."""
    clip = selection[0] if selection else None
    report = compat.probe(clip)
    if not compat.at_least(*TARGET):
        report += (f"\n\nNOTE: built for Flame {TARGET[0]}.{TARGET[1]}; this "
                   f"reports {'.'.join(map(str, compat.version()))}.")
    print(report)
    out = pathlib.Path(config.load()["work_dir"]) / "selftest.txt"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report)
        compat.notify(f"Self test written to {out}", "info", 10)
    except Exception:
        compat.notify("Self test printed to the shell", "info", 10)
    try:
        _dialog().show_report(report)
    except Exception:
        pass                 # the report is already printed and on disk


def _preset_report() -> str:
    """What the preset's own name/path patterns are, and whether they had to
    be flattened. Flame builds directories from these, and the resulting
    modal was blocking exports."""
    preset = compat.find_movie_preset()
    if not preset:
        return "patterns: no preset\n"
    lines = [f"          codec = {compat.preset_codec(preset)}"]
    for tag, text in compat.preset_patterns(preset):
        lines.append(f"          {tag} = {text}")
    _, note = compat.sanitised_preset(preset)
    return ("patterns:\n" + "\n".join(lines) + "\n" if lines
            else "patterns: none found\n") + f"flatten : {note}\n"


def _test_export(selection):
    """Export the selection and stop. No upload, no key, no service — so a
    Flame-side failure can never be mistaken for an API one again."""
    clip = selection[0]
    cfg = config.load()
    job = config.job_dir(cfg, "export_test_" + time.strftime("%H%M%S"))
    try:
        combo = {}
        path = compat.export_clip(
            clip, str(job), remembered=cfg.get("export_combo") or None,
            on_success=lambda c, pr: combo.update(used=c, preset=pr))
        size = pathlib.Path(path).stat().st_size / 1e6
        try:
            flags = compat._configure_exporter(flame.PyExporter())
        except Exception:
            flags = []
        msg = (f"Export OK\n\nbuild : {compat.BUILD}\n"
               f"source: {type(clip).__name__}\n"
               f"preset: {combo.get('preset', compat.find_movie_preset())}\n"
               f"flags : {', '.join(flags) or 'none applied'}\n"
               f"combo : {combo.get('used', '?')}\n"
               f"folder: {job}\n"
               + _preset_report() +
               f"wrote : {path}\n        {size:.1f} MB")
        if combo.get("used"):
            cfg["export_combo"] = combo["used"]
            if combo.get("preset"):
                cfg["export_preset"] = combo["preset"]
            config.save(cfg)       # one export call next time, one less modal
    except Exception as exc:
        msg = (f"Export FAILED\n\nbuild : {compat.BUILD}\n"
               f"source: {type(clip).__name__}\n\n{exc}")
    print(msg)
    (job / "export_test.txt").write_text(msg)
    _dialog().show_report(msg)


def _test_connection(_selection):
    """Reach the services over TLS and stop. No clip, no export, no upload —
    isolates certificate problems from everything else."""
    try:
        from . import net
    except ImportError:
        import net

    lines = ["Connection test", "=" * 46,
             f"build     : {compat.BUILD}",
             f"CA bundle : {net.ca_source()}", ""]
    for label, url in (
            ("Google  ", "https://generativelanguage.googleapis.com/v1beta/models"),
            ("Runway  ", "https://api.dev.runwayml.com/v1"),
            ("GitHub  ", "https://api.github.com")):
        try:
            net.request(url, timeout=20)
            lines.append(f"{label}: OK")
        except Exception as exc:
            text = str(exc)
            if "HTTP 4" in text or "403" in text or "401" in text:
                lines.append(f"{label}: TLS OK (server replied {text.splitlines()[0]})")
            elif "CERTIFICATE_VERIFY_FAILED" in text:
                lines.append(f"{label}: TLS FAILED — certificate not trusted")
            else:
                lines.append(f"{label}: {text.splitlines()[0]}")

    if any("TLS FAILED" in ln for ln in lines):
        lines += ["", "Flame's Python does not read the macOS keychain.",
                  "If this machine is behind TLS-inspecting VPN software, put",
                  "its root certificate in a .pem and set 'ca_bundle' in",
                  "~/.config/flame-io-gen/config.json (or Settings...)."]
    report = "\n".join(lines)
    print(report)
    _dialog().show_report(report)


def _list_presets(_selection):
    """Every export preset considered, best first, with the codec and profile
    each one resolves to. Pin one in Settings if the automatic choice is
    wrong for this plate's frame rate."""
    ranked = compat.rank_presets(40)
    lines = ["Export presets considered", "=" * 58,
             f"build  : {compat.BUILD}",
             f"flame  : {'.'.join(map(str, compat.version()))}",
             f"pinned : {config.load().get('export_preset') or '(none)'}", ""]
    if not ranked:
        lines.append("None found under the preset roots.")
    for score, path in ranked:
        lines.append(f"[{score:>5}] {os.path.basename(path)}")
        lines.append(f"         {compat.preset_codec(path)}")
        lines.append(f"         {path}")
    report = "\n".join(lines)
    print(report)
    try:
        out = pathlib.Path(config.load()["work_dir"]) / "export_presets.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report)
    except Exception:
        pass
    _dialog().show_report(report)


def _latest_result():
    """Newest finished result under the output folder, or None."""
    root = pathlib.Path(config.load()["work_dir"]).expanduser()
    found = []
    try:
        for job in root.iterdir():
            if not job.is_dir():
                continue
            for f in list(job.glob(f"*{config.TAG}*")) + list(job.glob("result.*")):
                if (f.suffix.lower() in (".mp4", ".mov", ".webm")
                        and not f.stem.endswith("_flame")
                        and f.stat().st_size > 4096):
                    found.append(f)
    except Exception:
        pass
    return max(found, key=lambda f: f.stat().st_mtime) if found else None


def _import_last(_selection):
    """Import the newest result again. Costs nothing — no upload, no
    generation — so the import step can be fixed or retried on a file that
    already exists."""
    try:
        from . import transcode
    except ImportError:
        import transcode
    latest = _latest_result()
    if latest is None:
        _dialog().show_report("No finished result found under\n"
                              f"{config.load()['work_dir']}")
        return
    label = latest.stem if config.TAG in latest.stem else "ai_" + latest.parent.name
    ok, message = compat.import_result(str(latest), label)
    report = (f"Import last result\n{'=' * 50}\n"
              f"build : {compat.BUILD}\n"
              f"file  : {latest}\n"
              f"inside: {transcode.describe(latest)}\n"
              f"ffmpeg: {transcode.find_ffmpeg() or 'not installed'}\n"
              f"avconvert: {transcode.find_avconvert() or 'not found'}\n\n"
              + ("OK — " if ok else "FAILED — ") + message)
    print(report)
    try:
        (latest.parent / "import_test.txt").write_text(report)
    except Exception:
        pass
    _dialog().show_report(report)


def _is_clip(selection):
    if len(selection) != 1:
        return False
    types = tuple(t for t in (getattr(flame, "PyClipNode", None),
                              getattr(flame, "PyClip", None),
                              getattr(flame, "PySegment", None)) if t)
    return isinstance(selection[0], types) if types else False


def _always(selection):
    return True


def _guard(fn):
    """Flame swallows exceptions raised by a menu action: the item appears,
    you click it, and absolutely nothing happens — no dialog, no error. Every
    action goes through here so a failure is at least visible."""
    def wrapped(selection):
        try:
            return fn(selection)
        except Exception as exc:
            compat.notify(f"{fn.__name__.lstrip('_')} failed: {exc}", "error", 12)
            print("[flame-io-gen] " + traceback.format_exc())
            try:
                _dialog().show_report(
                    f"{fn.__name__.lstrip('_')} failed\n\n"
                    + traceback.format_exc())
            except Exception:
                pass
    wrapped.__name__ = fn.__name__
    return wrapped


# One table, so an action cannot be written and then forgotten: menu() is
# built from it, and the tests assert every entry here is reachable.
#   (label, handler name, visibility, submenu)
_MENU = (
    ("Edit with AI...",      "_launch",          "_is_clip", None),
    ("Import Last Result",   "_import_last",     "_always",  None),
    ("Test Export Only",     "_test_export",     "_is_clip", "Testing"),
    ("Test Connection",      "_test_connection", "_always",  "Testing"),
    ("List Export Presets",  "_list_presets",    "_always",  "Testing"),
    ("Run Self Test",        "_self_test",       "_always",  "Testing"),
)


def menu():
    """One AI group: the real action first, the testing ones after it.

    Flame 2023.2+ is documented to place an action inside a submenu via a
    "hierarchy" key, but this Flame ignores it and lists everything flat, so
    the submenu is a nicety rather than something to rely on.
    """
    actions = []
    for order, (label, handler, visible, submenu) in enumerate(_MENU, start=1):
        entry = {
            "name": label,
            "order": order,
            "isVisible": globals()[visible],
            "execute": _guard(globals()[handler]),
        }
        if submenu:
            entry["hierarchy"] = [submenu]
        actions.append(entry)
    return [{"name": "AI", "actions": actions}]


