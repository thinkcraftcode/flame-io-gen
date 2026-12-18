# flame-io-gen

Send a clip from Autodesk Flame to a generative video service and get the
result back in the same Batch.

Flame 2027.2, macOS and Linux. A Python hook using the standard library only;
no admin rights needed.

| | Status |
|---|---|
| Flame 2027.2, macOS, Venice | Working end to end |
| Linux | Untested |
| Runway, Google direct | Untested against the live services |

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/thinkcraftcode/flame-io-gen/main/install.sh | bash
```

Then in Flame: **Python → Rescan Python Hooks**. Run the same line to update.

## Use

Right-click a clip in Batch or the Media Panel:

```
AI
├── Edit with AI...        send the clip, get the result back in Batch
├── Import Last Result     re-import the newest result
└── Run Self Test          Flame API, connections, export presets
```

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
│  Duration        17.3s         10.0s     ◀amber│
│  Upload size     ~130 MB       over cap  ◀amber│
│  Save to  [ /Users/Shared/flame-io-gen ] [...] │
│                                                │
│        [ Settings... ]   [ Cancel ]  [ Send ]  │
└────────────────────────────────────────────────┘
```

Anything the service will change is amber before you send. After Send, the
job runs in the background and the result lands in the first reel of the
current Batch.

## Services

| Service | Models | Key |
|---|---|---|
| Venice *(default)* | Video-to-video, edit and upscale models from most vendors, listed live | [venice.ai](https://venice.ai/settings/api/models) |
| Google | Gemini Omni | Google AI Studio, paid plan |
| Runway | Gen-4 Aleph; Ruby (SDR to 16-bit HDR) | Runway |

Upload limits: Venice 25 MB (**Raw** overrides it), Runway 16 MB. A clip over
the limit is re-encoded with `ffmpeg` if it is installed; otherwise the job
stops and says so.

## Output

Each job gets a `<yymmdd_hhmm>` folder under **Save to**, holding the
exported plate, the result and a log. The result is named
`<original>_ai-gen_<yymmdd_hhmm>`, on disk and in Flame.

Default folder: `/Users/Shared/flame-io-gen` on macOS, `~/flame-io-gen` on
Linux. On macOS, Flame cannot read `~/Documents` or `~/Desktop`.

## Settings

**Settings...** holds the API keys, a CA bundle override and an export preset
override, stored in `~/.config/flame-io-gen/config.json` (mode 600).
`FLAME_IOGEN_VENICE_KEY`, `FLAME_IOGEN_GOOGLE_KEY` and
`FLAME_IOGEN_RUNWAY_KEY` override the file for a facility-wide key.

## Before client work

Footage leaves the building. Clear it against the NDA and security policy of
whoever owns the plate.

## Contributing

Most wanted: a run on Linux, a live Runway job, a live Google job.

1. Read [docs/flame-notes.md](docs/flame-notes.md). Two rules crash Flame if
   broken: the hook file stays at the top level of the hook folder, and the
   Flame API is only touched on the main thread.
2. Run the tests. None need Flame, a key or a network service:

   ```bash
   python3 tests/test_offline.py
   python3 tests/test_venice_e2e.py
   python3 tests/test_job_e2e.py
   pip install PySide6-Essentials
   QT_QPA_PLATFORM=offscreen python3 tests/test_dialog.py
   ```
3. To add a service, write one class in `flame_io_gen/providers.py` with
   `list_models`, `run` and `download`.
4. For a bug report, attach `selftest.txt` from **Run Self Test** and the
   job's `error.log`. Keys are redacted; check the prompt and file names are
   fine to share.

Never commit a key, and never add an option that turns off certificate
checking.
