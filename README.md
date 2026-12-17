# flame-io-gen

Route a clip out of Autodesk Flame to a generative video service, and get the
result back as a new node in the same Batch setup.

**Status: untested in Flame.** The code is complete and parses, but no part of
it has run inside a real Flame yet. Lines marked `TODO(verify)` are educated
guesses about Google's and Runway's request shapes and about Flame 2027's
export and clip APIs. Expect to fix a few of those on first run.

Built for **Flame 2027.2**. Linux and macOS.

No version number is hardcoded anywhere: the running version is read at
runtime and the export preset is chosen from that version's own folder.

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

```bash
curl -fsSL https://raw.githubusercontent.com/thinkcraftcode/flame-io-gen/main/install.sh | bash
```

Then in Flame: **Python > Rescan Python Hooks**.

Or from a clone, which is better if you want to pull updates:

```bash
git clone https://github.com/thinkcraftcode/flame-io-gen.git && cd flame-io-gen && ./install.sh
```

Updating later is then `git pull && ./install.sh`.

The installer writes to `/opt/Autodesk/shared/python`, which is user-writable
on a normal Flame install, so no sudo. If nothing writable is found it falls
back to `~/.flame-python` and prints the `DL_PYTHON_HOOK_PATH` line to add to
Flame's launch environment.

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
| Google (default) | Gemini Omni 1.2 / 1.1 Flash | yes, **10 s max** | 360p / 720p / 1080p / 4K, 24 fps |
| Runway | Gen-4 Aleph | yes, 2–30 s, ≤30 fps | source res capped at 1080p, source fps |
| Runway | Ruby — SDR to 16-bit HDR | yes, no prompt | EXR sequence, ProRes HDR, or MP4 |

Notes:
- Omni editing uses the **Interactions API**
  (`POST /v1beta/interactions`), not `:predictLongRunning`. The latter answers
  `Wrong input type. Check values property for help.`
- Uploaded clips for editing are capped at **10 seconds** — the 15 s figure
  applies to Omni's own generated clips, not yours.
- Uploaded-video editing is unavailable in the EEA, Switzerland and the UK.
- Veo is deliberately absent. It generates new shots but cannot edit an
  existing plate, so it does not fit this workflow.
- Runway clips are sent inline and must be under 16 MB. Keep test ranges short.
- Ruby needs a Runway Max or Enterprise plan.
- Ruby's EXRs are **linear BT.2020**. Tag them correctly on import or they will
  look wrong in Flame.

## API keys

**Settings...** in the Edit with AI window holds both keys and the export
preset override. First use of a service also prompts, if no key is set.

Keys are stored per service in `~/.config/flame-io-gen/config.json`, mode 600.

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
flame_io_gen_hook.py   the hook Flame reads — must sit at the TOP LEVEL of the
                       hook folder, beside the package, never inside it
flame_io_gen/
  actions.py     the menu actions; runs the job on a worker thread
  compat.py      resolves the Flame API at runtime; version fallbacks; self test
  dialog.py      the options window (PySide6, PySide2 fallback)
  providers.py   one class per service — add a service here, nothing else changes
  models.py      model list + the pre-flight limits calculation
  client.py      Google upload / long-running-operation / download
  config.py      per-service keys, env-var override
install.sh       no-admin installer
tests/           offline checks — no Flame, no network, no keys needed
```

## Why there is a loose .py beside the package

Flame scans its hook folder and imports each `.py` it finds as a top-level
module, looking for `get_batch_custom_ui_actions` and
`get_media_panel_custom_ui_actions`. A package does not work for this: the
relative imports fail when Flame imports its files standalone, and **Flame
drops the hook without saying anything** — no menu, no error in the UI.

So registration lives in `flame_io_gen_hook.py` at the top level, and every
module inside the package also survives being imported standalone. Both are
covered by the tests.

To see what Flame thinks of a hook, launch it from a Terminal — import errors
and `TabError`s print there and nowhere else.

Python also caches imported modules, so Flame's **Rescan Python Hooks**
re-imports the top-level file but keeps the old `flame_io_gen.*` in memory —
you reinstall, rescan, and silently keep running the previous code. The hook
file purges its own package from `sys.modules` on load to prevent that, and
the self test prints a `build` line so you can always confirm which code is
running.

## Menu

| Action | What it does |
|---|---|
| Edit with AI... | the real thing: export, upload, generate, import |
| Test Export Only | exports and stops — no key, no network, no service |
| Run Self Test | prints the build, the resolved API, presets and clip info |

**Test Export Only exists because of a real misdiagnosis.** Flame's exporter
raised `Wrong input type. Check values property for help.`, the status line
had already been labelled with the service name, and two rounds went into
debugging Google's API before the traceback showed the call had never left
Flame. Status messages are now labelled by stage, and the export path can be
tested on its own.

## TLS inside Flame

Flame's bundled Python does not read the macOS keychain, so every https call
fails with `unable to get local issuer certificate` until a CA bundle is
found. `net.py` resolves one in order: `SSL_CERT_FILE`, the `ca_bundle`
config value, certifi, `/etc/ssl/cert.pem`, and finally a bundle exported
from the macOS keychains — which is the only one carrying a **corporate root
installed by TLS-inspecting VPN software**, the usual case on a facility
machine.

Verification is never disabled, and a test asserts that. Client plates leave
the building over these connections; an unverified link is not a fix.

**AI > Test Connection** reports the bundle in use and reaches each service.

## The main-thread rule

**Flame's API may only be touched from Flame's main thread.** Breaking this
does not raise a Python exception you can catch — Flame aborts with SIGABRT
and the artist loses their session. It cost one crash on a live project here:
`PyExporter.export()` drives a progress dialog, which updates the macOS
application menu, which from a worker thread is an `NSInternalInconsistency`
"API misuse" abort.

So the split is:

| Runs where | What |
|---|---|
| main thread | the dialog, `export_clip`, importing the result back |
| worker thread | upload, generate, download — network only, never Flame |

`compat.export_clip` refuses to run off the main thread rather than risk it,
`compat.notify` marshals itself across, and `compat.import_to_batch` goes
through `schedule_idle_event`. The test suite asserts the split statically,
so it cannot quietly regress.

## Flame's "Directory Creation Failed" modal

A Flame export preset carries its own name and path patterns, and Flame
expands them into subdirectories under the export folder. When it cannot
create one it raises a modal that blocks the export until someone clicks it —
which defeats the whole point of a job that runs while the artist works, and
it fires once per export call.

So `compat.sanitised_preset` reads the chosen preset, and if any pattern
contains directory components it writes a flattened copy to
`~/.config/flame-io-gen/presets/` — name patterns reduced to their last
component, path patterns emptied — and exports with that. The original
preset on disk is never modified, and the unflattened one remains as a
fallback. **Test Export Only** prints the patterns it found and what it did.

## Where output goes

`~/Documents/flame-io-gen/<timestamp>/` — the exported plate, the result, and
`error.log` if anything failed. Change it in **Settings...**; anyone still on
the old home-directory path is moved automatically.

The folder is created and proven writable from Python before Flame is pointed
at it, so a permissions problem surfaces as a message rather than Flame's own
modal "Directory Creation Failed" dialog, which blocks the export until
someone clicks it.

## When a job fails

`~/flame-io-gen-jobs/<timestamp>/error.log` holds the traceback **and every
API exchange** — the exact request bodies and responses, with the key
redacted. Send that rather than the one-line console message; the console
only carries the service's summary, which is rarely enough to act on.

## Tests

```bash
python3 tests/test_offline.py                                    # no deps

pip install PySide6-Essentials
QT_QPA_PLATFORM=offscreen python3 tests/test_dialog.py           # builds the UI
```

The first stubs the `flame` module and exercises the compat fallbacks, the
limits arithmetic, the provider contract and hook registration. The second
builds the real dialog headless and walks every service and model — worth the
PySide install, because a single bad enum there makes the menu item do
nothing at all in Flame with no error anywhere. It will not tell you the script works in
Flame, but it catches the breakages that are embarrassing to find there.

Adding a service means adding one class to `providers.py` with `list_models`,
`run` and `download`. The dialog, limits panel and Batch import pick it up
automatically.

## Roadmap

- [x] Confirm a no-admin install target on macOS (`/opt/Autodesk/shared/python`)
- [x] Stop hardcoding the Flame API — runtime resolution plus a self test
- [x] Offline test harness
- [x] Get the menu to actually register (top-level hook file, not a package)
- [x] PySide6 strict enums; headless dialog test; every action reports failures
- [ ] **Run Self Test on the 2027.2 box** and fix whatever reports MISSING
- [ ] First successful round-trip in Flame (Google, short clip)
- [ ] Verify the Omni edit request/response shape against Google's docs
- [ ] Confirm Ruby's endpoint and model id
- [ ] Runway hosted upload, to get past the 16 MB inline cap
- [ ] Submit to Logik Portal once tested
