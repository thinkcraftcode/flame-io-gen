# Flame rules this code depends on

Non-obvious constraints, stated as rules. Breaking any of them fails in a way
that is hard to trace: silently, or by taking Flame down.

## The hook must be a top-level .py file

Flame scans its hook folder and imports each `.py` as a top-level module,
looking for `get_batch_custom_ui_actions` and
`get_media_panel_custom_ui_actions`. Put those inside a package and the
relative imports fail on import; Flame then drops the hook with no menu and
no error in the UI.

`flame_io_gen_hook.py` is the only registration point. Every module inside
the package also survives being imported standalone, because that is how
Flame loads them.

## Flame's API is main-thread only

Breaking this does not raise a catchable exception — Flame aborts with
SIGABRT and the artist loses their session. `PyExporter.export()` drives a
progress dialog, which updates the macOS application menu, which off the main
thread is an `NSInternalInconsistency` "API misuse" abort.

| Main thread | Worker thread |
|---|---|
| the dialog, `export_clip`, importing the result | upload, generate, download |

`compat.export_clip` refuses to run off the main thread, `compat.notify`
marshals itself across, `compat.import_to_batch` goes through
`schedule_idle_event`. The test suite asserts the split statically.

## Export presets

Nothing is pinned to a version number: the running version is read at runtime
and presets are scored, strongly preferring that version's own folder. A
preset from another version's folder is rejected by Flame with `Wrong input
type. Check values property for help.` — the same message it gives for a
source object it will not accept, which makes the two easy to confuse.

`PyExporter` wants a `PyClip`. A Batch selection is a `PyClipNode` and a
timeline selection a `PySegment`, so `export_clip` unwraps to the `PyClip`
they carry and caches whichever source and call form worked.

What decides a preset is the encoder profile it points at, from a real
2027.2 listing:

| Profile | Meaning |
|---|---|
| `HIGH / default.cdxprof`, `MAIN / *_apple_*` | consumer device profiles — permissive about frame rate, modest bitrate. **Prefer these.** |
| `hdtv_*_*mbits` | AVCHD. Fixed frame-rate/resolution table; refuses 24.000p. |
| `p2_*`, `*intra*`, `*class_*`, `rp2027`, LongG | broadcast acquisition codecs. Constrained *and* 100 Mbps+ — a Panasonic AVC-Ultra preset writes 26 MB for two seconds. |

A pin is set automatically by whichever preset first produced a file, so
`compat.pin_is_sane` drops one that scores below `PIN_FLOOR` rather than
honouring a bad choice forever.

Presets are judged by their XML contents, not their filename: Flame does not
reliably name the codec in the file name, so a content check finds more
candidates and identifies the profile. **AVCHD profiles are rejected.** They
carry a fixed table of allowed frame rate and resolution pairs and refuse
24.000p at 1280x720 — an ordinary plate — with "Unsupported combination of
frame rate and resolution for selected codec and profile". 23.976 passes,
which makes the failure look intermittent. Blu-ray and XDCAM profiles are
penalised for the same reason.

**A file on disk is not a successful export.** Flame can fail an export and
still leave a stub behind. `compat.playable` requires a non-trivial size and
an MP4/QuickTime header, and `export_clip` only considers files that the
current attempt created — otherwise a leftover from a previous attempt counts
as success, a broken clip is uploaded, and the service answers with an error
about its own request, pointing the investigation at the wrong system.

A codec rejection is not a problem with the source object, so `export_clip`
moves to the next preset instead of retrying the same one with other source
and call forms — each retry only raises another modal.

A preset also carries its own name and path patterns, which Flame expands
into subdirectories under the output folder. When it cannot create one it
raises a modal that blocks the export until someone clicks it, once per
export call. `compat.sanitised_preset` writes a flattened copy to
`~/.config/flame-io-gen/presets/` — name patterns reduced to their last
component, path patterns emptied. The original on disk is never touched.

## Don't fight the presets — normalise afterwards

A box's H.264 presets may all point at constrained delivery profiles (AVCHD,
Baseline_RIM) that refuse 24.000p at any resolution, while accepting 23.976 —
so the same preset looks like it works one day and not the next. Chasing a
preset that satisfies both the codec and the service is a dead end.

Instead `export_clip` walks the ranked presets until one writes a playable
file, including non-H.264 codecs at a lower rank, and `transcode.to_h264`
re-encodes the result with ffmpeg before anything is uploaded. ProRes has no
frame-rate table, so Flame can always write it; ffmpeg turns 26 MB of it into
under 1 MB of H.264 at the requested output height.

## Venice, as specified

From docs.venice.ai, and confirmed by real replies:

- `POST /video/queue` — `duration` is a **string** from an enum (`"1s"`…`"45s"`,
  `"60s"`, plus wildcards). For a model that takes an input video it must be
  that video's length, e.g. `"2s"`; the wildcards are refused even when the
  model's own `durations` list says `["Auto"]`. `aspect_ratio` and
  `resolution` are each refused by models that lack them. A 400 costs nothing,
  so the request is corrected from the reply and resent.
- `POST /video/retrieve` — HTTP 200 JSON `{status, average_execution_time,
  execution_duration}` while working; HTTP 200 `video/mp4`, the file itself,
  when done. If the queue reply carried a `download_url`, that is fetched
  once status is `COMPLETED` instead. 422 is a rejection, 503 is "busy".
- Validation replies can carry several messages for one field. Keep them all.

`tests/fake_venice.py` is a local server that behaves this way and answers
bad requests with bodies copied from real failures. `tests/test_job_e2e.py`
runs the whole job against it with a fake Flame, including Batches whose
reels are renamed, missing, or refusing imports.

## TLS

Flame's bundled Python does not read the macOS keychain, so https fails with
`unable to get local issuer certificate` until a CA bundle is found.
`net.py` resolves one in order: `SSL_CERT_FILE`, the `ca_bundle` config
value, certifi, `/etc/ssl/cert.pem`, then a bundle exported from the macOS
keychains — the last being the only one that carries a corporate root from
TLS-inspecting VPN software.

Verification is never disabled, and a test asserts `CERT_NONE` appears
nowhere. Client footage travels over these links.

## Qt

Flame ships PySide6. Its enums are strict: a bare int where Qt wants an enum
raises `TypeError`, and inside Flame that surfaces as the menu item doing
nothing at all. `dialog.py` resolves every enum by name with a PySide2
fallback. `tests/test_dialog.py` builds the real window headless.

## Reloading

Python caches imported modules, so **Rescan Python Hooks** re-imports the
top-level file but keeps the old `flame_io_gen.*` in memory — you reinstall,
rescan, and keep running the previous code. The hook file purges its own
package from `sys.modules` on load. `compat.BUILD` carries a git stamp that
the self test prints, so the running code can always be identified; refresh
it with `tools/stamp.py` before committing.

## Debugging

Launch Flame from a Terminal. Python import errors and `TabError`s print
there and nowhere else.

A failed job writes `<Save to folder>/<yymmdd_hhmm>/error.log` with the
stage, the build, the traceback, and every API request and response with the
key redacted.

## Where output goes

On macOS, Flame cannot read `~/Documents` or `~/Desktop` (per-application
privacy protection): the folder does not appear in its browser and
`import_clip` answers "No clip to import". Output defaults to
`/Users/Shared/flame-io-gen`; on Linux, `~/flame-io-gen`. Results are named
`<original>_ai-gen_<yymmdd_hhmm>.<ext>` inside a `<yymmdd_hhmm>` job folder.
