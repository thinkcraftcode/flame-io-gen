# Flame rules for contributors

Each of these fails silently or takes Flame down if broken.

## Hook file

- `flame_io_gen_hook.py` is the only file Flame reads for menu entries. It
  must sit at the top level of the hook folder, beside the package.
- Every module in the package must also import standalone.
- The hook file clears `flame_io_gen.*` from `sys.modules` on load, so
  **Rescan Python Hooks** picks up new code.

## Threads

Flame's API, Qt and the exporter run on the main thread only. Calling them
from a worker thread aborts Flame.

| Main thread | Worker thread |
|---|---|
| the dialog, `compat.export_clip`, importing the result | upload, generate, download |

Use `compat.notify` and `compat.import_to_batch` from a worker; both hand
off to the main thread.

## Export presets

- Presets are read-only. Never rewrite a preset's XML.
- Presets are ranked by the encoder profile they point at, read from the XML:

  | Profile | Rank |
  |---|---|
  | `HIGH / default.cdxprof`, `MAIN / *_apple_*` | preferred |
  | AVCHD (`hdtv_*mbits`), Blu-ray, XDCAM | avoided: they refuse 24.000p |
  | `p2_*`, `*intra*`, `*class_*`, LongG | avoided: very high bitrate |

- Only presets from the running Flame version's folder are used.
- The preset is chosen per job by `compat.preset_for_height`: the largest
  stock size not above the chosen Output. A preset set in Settings overrides it.
- `PyExporter` takes a `PyClip`; `export_clip` unwraps other selections.
- A file on disk is not proof of an export. Check it with `compat.playable`.
- In/Out is applied by setting the clip's `in_mark`/`out_mark` (out is
  exclusive) with `export_between_marks`, then restoring the clip's own
  marks. The exported file's length is measured before upload.

## Import

- `flame.batch.import_clip(path, reel)` takes schematic reels by name, not
  shelf reels.
- The result goes to the source's own reel (`compat.source_origin`): a Media
  Panel clip's `parent`, or for a Batch clip node the Batch reel holding a
  clip of the same name. The first Batch reel is the fallback.
- On macOS, Flame cannot read `~/Documents` or `~/Desktop`. Output goes to
  `/Users/Shared/flame-io-gen` (Linux: `~/flame-io-gen`).

## Venice API

- `POST /video/queue`: `duration` is a string such as `"2s"` and must match
  the input clip's length. Send `resolution` and `aspect_ratio` only when the
  model's constraints list them.
- `POST /video/retrieve`: returns JSON status while working and the
  `video/mp4` file itself when done. 422 is a rejection, 503 means busy.
- `tests/fake_venice.py` is a local server with this behaviour.

## TLS

- Flame's Python does not read the macOS keychain. `net.py` finds a CA
  bundle in this order: `SSL_CERT_FILE`, the `ca_bundle` setting, certifi,
  `/etc/ssl/cert.pem`, the macOS keychains.
- Certificate checking is never turned off.

## Qt

Flame ships PySide6, which rejects bare ints where it expects an enum.
Resolve enums by name, as `dialog.py` does.

## Debugging

- Launch Flame from a terminal to see Python import errors.
- **AI → Run Self Test** prints the build (`compat.BUILD`), the resolved API,
  connections and presets.
- A failed job writes `error.log` in its job folder, with keys redacted.
- Run `tools/stamp.py` before committing to refresh the build stamp.
