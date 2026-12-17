# flame-io-gen

Send a clip from Autodesk Flame to a generative video service and get the
result back as a node in the same Batch setup.

Flame 2027.2, macOS and Linux. Python hook, standard library only — nothing
is installed into Flame's Python.

> Working, but not yet proven end to end: every stage runs except the
> generation itself, which is waiting on a paid Google plan.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/thinkcraftcode/flame-io-gen/main/install.sh | bash
```

Then in Flame: **Python → Rescan Python Hooks**.

Or clone it, which makes updating `git pull && ./install.sh`:

```bash
git clone https://github.com/thinkcraftcode/flame-io-gen.git && cd flame-io-gen && ./install.sh
```

Installs to `/opt/Autodesk/shared/python`, which is user-writable on a normal
Flame install — no sudo. Falls back to `~/.flame-python` and prints the
`DL_PYTHON_HOOK_PATH` line to add if it finds nothing writable.

## Use

Right-click a clip in Batch or the Media Panel:

```
AI
├── Edit with AI...
├── Test Export Only        export and stop — no key, no network
├── Test Connection         reach each service, report the CA bundle
├── List Export Presets     every preset, with its codec and profile
└── Run Self Test           build, resolved API, presets, clip info
```

The testing entries ask to sit in a `Testing` submenu, which Flame 2023.2+
documents but this one ignores, so they list flat.

**Edit with AI** opens one window:

```
┌─ Edit with AI ─────────────────────────────────┐
│  Prompt   ┌──────────────────────────────────┐ │
│           │ Describe the edit                │ │
│           └──────────────────────────────────┘ │
│  Service  [ Venice                       ▾ ]   │
│  Model    [ ByteDance — Seedance 2.0 (v2v) ▾ ] │
│  Output   [ 1080p                        ▾ ]   │
│           [ ] Raw — send uncapped              │
│  In       [    1 ]   Out  [  240 ]             │
│                                                │
│  Limits          Sent          Returned        │
│  Resolution      3840x2160     1080p     ◀amber│
│  Frame rate      25            24        ◀amber│
│  Duration        17.3s         10.0s     ◀amber│
│  Upload size     ~130 MB       over cap  ◀amber│
│                                                │
│        [ Settings... ]   [ Cancel ]  [ Send ]  │
└────────────────────────────────────────────────┘
```

Anything the service will change is amber before you send. Send closes the
window; the export is quick and blocking, then upload and generation run in
the background while you keep working. The result imports to the current
Batch schematic.

## Services

| Service | Models | Input | Returns |
|---|---|---|---|
| Venice *(default)* | most vendors, fetched live | ≤ model max | per model |
| Google | Gemini Omni 1.2 / 1.1 Flash | ≤ 10 s | 360p–4K, 24 fps |
| Runway | Gen-4 Aleph | 2–30 s, ≤ 30 fps | source res to 1080p |
| Runway | Ruby — SDR to 16-bit HDR | no prompt | EXR, ProRes HDR, or MP4 |

**Venice** reaches most vendors' models through one key. The model list is
fetched from `GET /models?type=video` rather than hardcoded, and filtered to
those that take an input video — video-to-video, edit and upscale. The
dropdown lists them vendor-first:

```
Model  [ ByteDance — Seedance 2.0 V2V   (v2v)     ]
       [ Kuaishou — Kling O3 Pro Edit   (edit)    ]
       [ Topaz — Starlight Upscale      (upscale) ]
```

A Flame H.264 export of a few megabytes is sent untouched — the normal path,
needing nothing installed. Only a heavy export is re-encoded first, which
means Flame fell back to ProRes because its H.264 presets refused the plate's
frame rate; that re-encode needs `ffmpeg`, and without it the job stops and
says so rather than uploading something the service will reject.

Venice takes the plate inline as base64, so the window shows the estimated
upload size and blocks past a cap (25 MB by default, `venice_max_mb` in
config). **Raw — send uncapped** overrides it per job.

- Runway clips are sent inline and must be under 16 MB.
- Ruby needs a Runway Max or Enterprise plan, and its EXRs are linear
  BT.2020 — tag them on import.
- Veo is absent on purpose: it generates new shots but cannot edit a plate.

## Settings

**Settings...** in the Edit window holds all three API keys, the output
folder, an export preset override and a CA bundle override.

Pinning a preset in **Export preset** makes it the only one used — no
ranking, no walking the list, one export call and no dialogs from failed
attempts. Whichever preset first produces a usable file is pinned
automatically. **AI → Testing → List Export Presets** shows what is
available, with the codec and profile each resolves to. Stored in
`~/.config/flame-io-gen/config.json`, mode 600.

A facility-wide key set in `FLAME_IOGEN_VENICE_KEY`,
`FLAME_IOGEN_GOOGLE_KEY` or `FLAME_IOGEN_RUNWAY_KEY` overrides the file.

## Output

`/Users/Shared/flame-io-gen/<yymmdd_hhmm>/` on macOS, `~/flame-io-gen/` on Linux (change it under **Save to** on the popup) — the exported plate, the result, and
`error.log` if a job failed. The log carries the stage, the build, and every
API request and response with the key redacted.

## Before client work

Footage leaves the building. Clear it against the NDA and security policy of
whoever owns the plate.

## Layout

```
flame_io_gen_hook.py   the hook Flame reads — must stay at the top level of
                       the hook folder, beside the package, never inside it
flame_io_gen/
  actions.py     menu actions; splits main-thread and worker-thread work
  compat.py      resolves the Flame API at runtime; presets; self test
  dialog.py      the Edit window and Settings (PySide6, PySide2 fallback)
  providers.py   one class per service — add a service here, nothing else
  models.py      model list and the pre-flight limits calculation
  client.py      Google Files + Interactions API
  net.py         HTTP with a CA bundle Flame's Python can actually use
  config.py      keys, paths, cached probes
install.sh       no-admin installer
tests/           offline checks, plus a headless dialog test
docs/            Flame-specific constraints worth reading before editing
```

Adding a service means one class in `providers.py` with `list_models`, `run`
and `download`. The dialog, limits panel and Batch import pick it up.

## Tests

```bash
python3 tests/test_offline.py      # logic, presets, threading rules
python3 tests/test_venice_e2e.py   # the Venice API path, against a local server
python3 tests/test_job_e2e.py      # the whole job, with a fake Flame

pip install PySide6-Essentials
QT_QPA_PLATFORM=offscreen python3 tests/test_dialog.py  # builds the real UI
```

[docs/flame-notes.md](docs/flame-notes.md) — the non-obvious Flame rules this
code depends on. Read it before changing `compat.py` or `actions.py`.
