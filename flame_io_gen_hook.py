"""flame-io-gen — Flame hook entry point.

This file must sit at the TOP LEVEL of Flame's python hook folder, next to the
flame_io_gen/ package. Flame scans that folder for .py files and imports each
one looking for get_*_custom_ui_actions, so the registration has to live in a
plain module, not inside a package — a package's relative imports fail when
Flame imports its files standalone, and Flame then drops the hook without
telling you.

Everything real lives in flame_io_gen/. This file only finds it and forwards.
"""
import os
import sys
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# Python caches imported modules, and Flame's "Rescan Python Hooks" re-imports
# this file but leaves flame_io_gen.* in sys.modules. The result is that you
# reinstall, rescan, and keep running the OLD code with no sign of it. Purging
# here means a rescan genuinely reloads, with no Flame restart.
for _name in [m for m in list(sys.modules)
              if m == "flame_io_gen" or m.startswith("flame_io_gen.")]:
    del sys.modules[_name]

_ERROR = None
try:
    from flame_io_gen import actions as _actions
except Exception:                       # never raise out of a hook module
    _ERROR = traceback.format_exc()
    print("[flame-io-gen] failed to load:\n" + _ERROR)


def _fallback(_selection):
    """Shown instead of the real menu when the package could not be imported,
    so the failure is visible in Flame rather than only in the shell."""
    msg = _ERROR or "unknown import error"
    print("[flame-io-gen] " + msg)
    try:
        import flame
        flame.messages.show_in_console(
            "flame-io-gen failed to load — see the shell for the traceback",
            "error", 10)
    except Exception:
        pass


def _menu():
    if _ERROR is not None:
        return [{"name": "AI",
                 "actions": [{"name": "flame-io-gen failed to load",
                              "isVisible": lambda s: True,
                              "execute": _fallback}]}]
    return _actions.menu()


def get_batch_custom_ui_actions():
    return _menu()


def get_media_panel_custom_ui_actions():
    return _menu()
