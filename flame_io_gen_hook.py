"""flame-io-gen — Flame hook entry point."""
import os
import sys
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

for _name in [m for m in list(sys.modules)
              if m == "flame_io_gen" or m.startswith("flame_io_gen.")]:
    del sys.modules[_name]

_ERROR = None
try:
    from flame_io_gen import actions as _actions
except Exception:
    _ERROR = traceback.format_exc()
    print("[flame-io-gen] failed to load:\n" + _ERROR)


def _fallback(_selection):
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
