# flame-io-gen

Send a clip from Autodesk Flame to a generative video service and get the
result back in the same Batch.

Flame 2025.2 to 2027.2, macOS and Linux. A Python hook using the standard library only;
no admin rights needed.

| | Status |
|---|---|
| Flame 2027.2, macOS, Venice | Working end to end |
| Flame 2025.2, Linux, Venice | Working end to end |
| fal.ai, Runway, Google direct, Higgsfield | Untested against the live services |

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/thinkcraftcode/flame-io-gen/main/install.sh | bash
```

Then in Flame: **Python → Rescan Python Hooks**. 

## Use

Right-click a clip in Batch or the Media Panel:

```
AI
├── Edit with AI...        send the clip, get the result back in Batch
├── Import Last Result     re-import the newest result
└── Run Self Test          Flame API, connections, export presets
```

**Edit with AI** opens one window:

<img width="606" height="512" alt="Edit With AI prompt modal" src="https://github.com/user-attachments/assets/443b2e17-4abb-4ad2-8914-42fa403db339" />

Anything the service will change is amber before you send. After Send, the
job runs in the background.

The result lands beside its source:

| Source | Result goes to |
|---|---|
| Clip on a Desktop reel or in a library | The same reel or library |
| Clip in the Batch schematic | The Batch reel holding that clip, with a new clip node |
| Source reel not found | The first reel of the current Batch |

In/Out sends only that range of the clip.

## Services

| Service | Models | Key |
|---|---|---|
| Venice *(default)* | Video-to-video, edit and upscale models from most vendors, listed live | [venice.ai](https://venice.ai/settings/api/models) |
| fal.ai | Edit, upscale, reframe, matte, depth and SDR-to-HDR models from most vendors, listed live from fal's catalog | fal.ai/dashboard/keys |
| Google | Gemini Omni | Google AI Studio, paid plan |
| Runway | Gen-4 Aleph; Ruby (SDR to 16-bit HDR) | Runway |
| Higgsfield | Seedance 2.5 Edit, Kling O3 Edit, Kling Omni Edit, Happy Wan Edit, Happy Wan Prime Edit | console.higgsfield.ai, entered as `key_id:key_secret` |

The clip is exported as H.264 at the largest stock Flame preset that fits
the chosen Output, up to 1080p; the **Sent as** row shows the size. To send
larger, save your own movie export preset in Flame and set its path under
**Settings... → Export preset**.

fal.ai and Higgsfield store the uploaded clip at a link anyone holding the
link can open.

Upload limits: Venice 25 MB (**Raw** overrides it), Runway 16 MB. A clip over
the limit is re-encoded with `ffmpeg` if it is installed; otherwise the job
stops and says so.

## Output

Each job gets a `<yymmdd_hhmm>` folder under **Save to**, holding the
exported plate, the result and a log. The result is named
`<original>_ai-gen_<yymmdd_hhmm>`, on disk and in Flame. A result Flame could
only read after conversion to ProRes is named `<original>_ai-gen_prores_<yymmdd_hhmm>`.

Default folder: `/Users/Shared/flame-io-gen` on macOS, `~/flame-io-gen` on
Linux. On macOS, Flame cannot read `~/Documents` or `~/Desktop`.

## Settings

**Settings...** holds the API keys, a CA bundle override and an export preset
override, stored in `~/.config/flame-io-gen/config.json` (mode 600).
`FLAME_IOGEN_VENICE_KEY`, `FLAME_IOGEN_FAL_KEY`, `FLAME_IOGEN_GOOGLE_KEY`,
`FLAME_IOGEN_RUNWAY_KEY` and `FLAME_IOGEN_HIGGSFIELD_KEY` override the file for a facility-wide key.

## Before client work

Footage leaves the building. Clear it against the NDA and security policy of
whoever owns the plate.

## Contributing

Most wanted: a live job on fal.ai, Runway, Google and Higgsfield.

1. Read [docs/flame-notes.md](docs/flame-notes.md). Two rules crash Flame if
   broken: the hook file stays at the top level of the hook folder, and the
   Flame API is only touched on the main thread.
2. Run the tests. None need Flame, a key or a network service:

   ```bash
   python3 tests/test_offline.py
   python3 tests/test_venice_e2e.py
   python3 tests/test_higgsfield_e2e.py
   python3 tests/test_fal_e2e.py
   python3 tests/test_job_e2e.py
   pip install PySide6-Essentials
   QT_QPA_PLATFORM=offscreen python3 tests/test_dialog.py
   ```
3. To add a service, write one class in `flame_io_gen/providers.py` with
   `list_models`, `run` and `download`.
4. For a bug report, attach `selftest.txt` from **Run Self Test** and the
   job's `error.log`. Keys are redacted; check the prompt and file names are
   fine to share.

To contribute, fork the repository, make the change on a branch and open a
pull request.

Working with an AI coding assistant: `CLAUDE.md` holds the project rules.
Claude Code reads it automatically; for other assistants, point them at it
first.

Never commit a key, and never add an option that turns off certificate
checking.
