# flame-io-gen: instructions for AI coding assistants

A Python hook for Autodesk Flame that sends a clip to a generative video
service and imports the result back beside its source.

## Before changing anything

Read `README.md` and `docs/flame-notes.md`.

## Rules

- Standard library only. Nothing is installed into Flame's Python.
- `flame_io_gen_hook.py` stays at the top level of the hook folder.
- Flame's API, Qt and the exporter run on the main thread only. Network work
  runs on the worker thread. Breaking this crashes Flame.
- Export presets are read-only.
- Never commit an API key. Never add an option that turns off certificate
  checking.
- Build API requests from the service's published documentation, not from
  guesses. Link the page you used in the pull request.
- No code comments. One-line docstrings at most.
- `README.md` and `docs/` describe how the tool works now. No development
  history, no accounts of past bugs.
- The menu stays at three items: Edit with AI, Import Last Result, Run Self
  Test.
- Results are named `<original>_ai-gen_<yymmdd_hhmm>`.

## Adding a service

One class in `flame_io_gen/providers.py` with `key_name`, `label`,
`list_models`, `run` and `download`, registered in `PROVIDERS`. Add its key to
`config.py` and the Settings dialog, and a test like
`tests/test_higgsfield_e2e.py` that runs it against a local server.

## Tests

All must pass before a pull request. None need Flame, a key or a network
service.

```bash
python3 tests/test_offline.py
python3 tests/test_venice_e2e.py
python3 tests/test_higgsfield_e2e.py
python3 tests/test_fal_e2e.py
python3 tests/test_job_e2e.py
pip install PySide6-Essentials
QT_QPA_PLATFORM=offscreen python3 tests/test_dialog.py
```

Passing tests do not prove a change works in Flame. Say in the pull request
which Flame version and platform it was run on, or that it was not.

## Committing

Run `python3 tools/stamp.py` before committing so the self test names the
build.
