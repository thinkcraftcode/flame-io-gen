"""The menu actions themselves."""
from __future__ import annotations
import os, pathlib, re, threading, time, traceback

import flame
try:
    from . import compat, config, transcode, models as M
    from .providers import PROVIDERS
except ImportError:
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import compat, config, transcode
    import models as M
    from providers import PROVIDERS


def _dialog():
    """Imported on use, not on load."""
    try:
        from . import dialog
    except ImportError:
        import dialog
    return dialog


def _run_job(src, job, opts, cfg):
    """Network half of the job."""
    prov = PROVIDERS[opts["service"]]
    key = cfg[prov.key_name]
    stage = {"name": prov.label.split()[0]}
    trail: list[str] = []

    def say(msg, where=None):
        if where:
            stage["name"] = where
        line = f"{stage['name']}: {msg}"
        beat = ": generating — "
        if beat in line and trail and beat in trail[-1]:
            trail[-1] = line
        else:
            trail.append(line)
        compat.notify(line)

    try:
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
        used = opts.get("export_preset")
        if used:
            say(f"exported with {pathlib.Path(used).stem}")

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
        elif opts["service"] == "higgsfield":
            kw = {"seconds": opts.get("seconds")}
        else:
            kw.pop("w"); kw.pop("h")
        uri, dl_key = prov.run(key, opts["model"], src, opts["prompt"],
                               opts["resolution"], say, **kw)

        say("downloading")
        out = pathlib.Path(prov.download(
            dl_key, uri, job / config.result_name(src, opts["stamp"])))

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
        compat.import_to_batch(str(out), out.stem, on_done=_imported,
                               origin=opts.get("origin"))
    except Exception as exc:
        failure = f"{stage['name']}: failed: {exc}"
        trail.append(failure)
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
            try:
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
        print(f"[flame-io-gen] details written to {job / 'error.log'}")
        compat.notify(failure, "error", 60)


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
        cfg["work_dir"] = opts["work_dir"]
        changed = True
    if changed:
        config.save(cfg)
    opts["stamp"] = config.stamp()
    try:
        opts["origin"] = compat.source_origin(clip)
    except Exception:
        opts["origin"] = None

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
            opts["export_preset"] = used_preset
            if cfg.get("export_combo") != combo:
                cfg["export_combo"] = combo
                config.save(cfg)

        chosen = None
        if not cfg.get("export_preset"):
            wanted = min(M.height_of(opts.get("resolution"), 1080),
                         int(opts.get("h") or 1080))
            chosen, _ = compat.preset_for_height(wanted)

        opts["in"], opts["out"] = sorted((opts["in"], opts["out"]))
        trimmed = opts["in"] > 1 or opts["out"] < opts["frames"]
        src = compat.export_clip(clip, str(job), preset=chosen,
                                 remembered=cfg.get("export_combo") or None,
                                 on_success=_remember,
                                 pinned=bool(cfg.get("export_preset")),
                                 marks=(opts["in"], opts["out"]) if trimmed else None)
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

    try:
        from . import transcode
    except ImportError:
        import transcode
    measured = transcode.duration(src)
    if measured:
        fps = opts["seconds"] and (opts["out"] - opts["in"] + 1) / opts["seconds"]
        if trimmed and fps and abs(measured - opts["seconds"]) > 1.5 / fps:
            _dialog().show_report(
                "In/Out was not applied\n\n"
                f"Asked for frames {opts['in']}-{opts['out']} "
                f"({opts['seconds']:.2f}s); Flame exported {measured:.2f}s.\n\n"
                f"{src}\n\nNothing was uploaded.")
            return
        opts["seconds"] = measured

    threading.Thread(target=_run_job, args=(src, job, opts, cfg),
                     daemon=True).start()


def _self_test(selection):
    """The one diagnostic: resolved Flame API, connection to each service, and the export presets."""
    clip = selection[0] if selection else None
    report = compat.probe(clip)
    for section in (_connection_report, _presets_report):
        try:
            report += "\n\n" + section()
        except Exception as exc:
            report += f"\n\n{section.__name__} failed: {exc}"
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
        pass


def _connection_report() -> str:
    """Reach the services over TLS and stop."""
    try:
        from . import net
    except ImportError:
        import net

    lines = ["Connection", "-" * 46,
             f"CA bundle : {net.ca_source()}"]
    for label, url in (
            ("Venice  ", "https://api.venice.ai/api/v1/models?type=video"),
            ("fal.ai  ", "https://api.fal.ai/v1/models?limit=1"),
            ("Google  ", "https://generativelanguage.googleapis.com/v1beta/models"),
            ("Runway  ", "https://api.dev.runwayml.com/v1"),
            ("Higgsfield", "https://api.higgsfield.ai/requests/00000000-0000-0000-0000-000000000000/status"),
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
    return "\n".join(lines)


def _presets_report() -> str:
    """Every export preset considered, best first, with the codec and profile each one resolves to."""
    ranked = compat.rank_presets(40)
    lines = ["Export presets, best first", "-" * 46,
             f"pinned : {config.load().get('export_preset') or '(none)'}"]
    if not ranked:
        lines.append("None found under the preset roots.")
    for score, path in ranked:
        lines.append(f"[{score:>5}] {os.path.basename(path)}")
        lines.append(f"         {compat.preset_codec(path)}")
        lines.append(f"         {path}")
    return "\n".join(lines)


def _latest_result():
    """Newest finished result under the output folder, or None."""
    root = pathlib.Path(config.load()["work_dir"]).expanduser()
    found = []
    try:
        for job in root.iterdir():
            if not job.is_dir():
                continue
            for f in list(job.glob(f"*{config.TAG}*")) + list(job.glob("result.*")):
                named = re.search(r"_\d{6}_\d{4}$", f.stem) or f.stem == "result"
                if (f.suffix.lower() in (".mp4", ".mov", ".webm") and named
                        and "_prores" not in f.stem
                        and f.stat().st_size > 4096):
                    found.append(f)
    except Exception:
        pass
    return max(found, key=lambda f: f.stat().st_mtime) if found else None


def _rename_legacy(result):
    job = result.parent
    plates = [f for f in job.iterdir()
              if f.suffix.lower() in (".mp4", ".mov") and f != result
              and not f.stem.startswith(("result", "venice_result"))
              and "_prores" not in f.stem]
    origin = plates[0] if plates else job
    when = time.strftime("%y%m%d_%H%M", time.localtime(result.stat().st_mtime))
    target = job / config.result_name(origin, when, result.suffix)
    try:
        result.rename(target)
        return target
    except OSError:
        return result


def _import_last(_selection):
    """Import the newest result again."""
    try:
        from . import transcode
    except ImportError:
        import transcode
    latest = _latest_result()
    if latest is None:
        _dialog().show_report("No finished result found under\n"
                              f"{config.load()['work_dir']}")
        return
    if config.TAG not in latest.stem:
        latest = _rename_legacy(latest)
    ok, message = compat.import_result(str(latest), latest.stem)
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


_MENU = (
    ("Edit with AI...",      "_launch",          "_is_clip"),
    ("Import Last Result",   "_import_last",     "_always"),
    ("Run Self Test",        "_self_test",       "_always"),
)


def menu():
    """One flat AI group, generated from _MENU so no action can be written and then left out of the menu."""
    return [{"name": "AI", "actions": [
        {"name": label, "order": order, "isVisible": globals()[visible],
         "execute": _guard(globals()[handler])}
        for order, (label, handler, visible) in enumerate(_MENU, start=1)]}]
