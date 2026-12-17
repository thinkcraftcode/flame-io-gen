# flame-io-gen

Route a clip out of Autodesk Flame to a generative video service, and get the
result back as a new node in the same Batch setup.

**Status: untested in Flame.** The code is complete and parses, but no part of
it has run inside a real Flame yet. Lines marked `TODO(verify)` are educated
guesses about Google's and Runway's request shapes and about Flame 2027's
export and clip APIs. Expect to fix a few of those on first run.

Built for **Flame 2027.2**, tested back to **2026.2**. Linux and macOS.

Autodesk's Python API reference is not published anywhere checkable from
outside a Flame install, and the names drift between releases. So the package
does not hardcode API calls — `compat.py` resolves each one at runtime with
ordered fallbacks, and **AI > Run Self Test** prints exactly what resolved.
Run that first on any new machine.

**Install target, verified on macOS:** `/opt/Autodesk/shared/python`. Flame
Family installs under `/opt/Autodesk` on macOS as well as Linux, and that
folder is user-writable on a normal install, so no sudo is needed. It is read
for every installed Flame version.

## Install (no admin rights)

This repo is **private**, so there is no anonymous download — a
`raw.githubusercontent.com` one-liner returns 404. Clone it first:

```bash
git clone https://github.com/thinkcraftcode/flame-io-gen.git && cd flame-io-gen && ./install.sh
```

(One line on purpose — split across two, a paste that joins them becomes
`git clone URL cd flame-io-gen`, and git answers `fatal: Too many arguments`.)

Then in Flame: **Python > Rescan Python Hooks**.

On a headless box with no git credentials, use a personal access token:

```bash
GITHUB_TOKEN=ghp_xxx ./install.sh
```

The installer writes to `/opt/Autodesk/shared/python`, which is user-writable
on a normal Flame install, so no sudo. If nothing writable is found it falls
back to `~/.flame-python` and prints the `DL_PYTHON_HOOK_PATH` line to add to
Flame's launch environment. To update later: `git pull && ./install.sh`.

If this ever goes public, the one-line curl install comes back.

## Use

**First, on any new machine:** right-click anything → **AI → Run Self Test**.
It prints the Flame version, which API calls resolved, the export preset it
found and the PySide version, and writes the same to
`~/flame-io-gen-jobs/selftest.txt`. If a line says MISSING or NOT FOUND, that
is the thing to fix — send me the report.

Then, to use it: right-click a clip in Batch (or the Media Panel) →
**AI → Edit with AI...**

```
┌─ Edit with AI ─────────────────────────────────┐
│  Prompt   ┌──────────────────────────────────┐ │
│           │ Describe the edit                │ │
│           └──────────────────────────────────┘ │
│  Service  [ Google Gemini Omni           ▾ ]   │
│  Model    [ Gemini Omni 1.2 Flash (latest) ▾ ] │
│  Output   [ 4k                           ▾ ]   │
│  In       [    1 ]                             │
│  Out      [  432 ]                             │
│                                                │
│  Limits          Sent          Returned        │
│  Resolution      3840x2160     4k              │
│  Frame rate      25            24        ◀amber│
│  Duration        17.3s         15.0s     ◀amber│
│                                                │
│                         [ Cancel ]  [ Send ]   │
└────────────────────────────────────────────────┘
```

Anything the service will change is highlighted in amber before you send, so a
4K plate never comes back as a surprise 1080p. Send closes the window and the
job runs in the background — Flame stays usable. The result imports to the
current Batch schematic, named `<service>_<model>_<resolution>`.

## Services

| Service | Model | Takes your plate? | Returns |
|---|---|---|---|
| Google (default) | Gemini Omni 1.2 / 1.1 Flash | yes, up to 15 s | 720p / 1080p / 4K, 24 fps |
| Runway | Gen-4 Aleph | yes, 2–30 s, ≤30 fps | source res capped at 1080p, source fps |
| Runway | Ruby — SDR to 16-bit HDR | yes, no prompt | EXR sequence, ProRes HDR, or MP4 |

Notes:
- Veo is deliberately absent. It generates new shots but cannot edit an
  existing plate, so it does not fit this workflow.
- Runway clips are sent inline and must be under 16 MB. Keep test ranges short.
- Ruby needs a Runway Max or Enterprise plan.
- Ruby's EXRs are **linear BT.2020**. Tag them correctly on import or they will
  look wrong in Flame.

## API keys

First use of a service prompts for its key. Keys are stored per service in
`~/.config/flame-io-gen/config.json`, mode 600.

For a facility-wide key later, set these in Flame's launch environment — they
override the personal file with no code change:

```
FLAME_IOGEN_GOOGLE_KEY
FLAME_IOGEN_RUNWAY_KEY
```

## Before using this on client work

Footage leaves the building. Clear it against the NDA and security policy of
whoever owns the plate.

## Layout

```
flame_io_gen/
  hook.py        Flame menu entry points; runs the job on a worker thread
  compat.py      resolves the Flame API at runtime; version fallbacks; self test
  dialog.py      the options window (PySide6, PySide2 fallback)
  providers.py   one class per service — add a service here, nothing else changes
  models.py      model list + the pre-flight limits calculation
  client.py      Google upload / long-running-operation / download
  config.py      per-service keys, env-var override
install.sh       no-admin installer
tests/           offline checks — no Flame, no network, no keys needed
```

## Tests

```bash
python3 tests/test_offline.py
```

Stubs the `flame` module and exercises the compat fallbacks, the limits
arithmetic and the provider contract. It will not tell you the script works in
Flame, but it catches the breakages that are embarrassing to find there.

Adding a service means adding one class to `providers.py` with `list_models`,
`run` and `download`. The dialog, limits panel and Batch import pick it up
automatically.

## Roadmap

- [x] Confirm a no-admin install target on macOS (`/opt/Autodesk/shared/python`)
- [x] Stop hardcoding the Flame API — runtime resolution plus a self test
- [x] Offline test harness
- [ ] **Run Self Test on the 2027.2 box** and fix whatever reports MISSING
- [ ] First successful round-trip in Flame (Google, short clip)
- [ ] Verify the Omni edit request/response shape against Google's docs
- [ ] Confirm Ruby's endpoint and model id
- [ ] Runway hosted upload, to get past the 16 MB inline cap
- [ ] Submit to Logik Portal once tested
