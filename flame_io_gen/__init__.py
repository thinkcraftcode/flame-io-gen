"""flame-io-gen — route Flame clips out to generative video services and back.

Flame hook package. Adds a right-click "AI > Edit with AI..." action in Batch
and the Media Panel. Stdlib only: nothing is installed into Flame's Python.

Install without admin: see install.sh, or copy this folder into
  /opt/Autodesk/user/<user>/python/        (Linux)
  ~/Library/Preferences/Autodesk/<...>/python/   (macOS, see install.sh)
then Flame menu: Python > Rescan Python Hooks.
"""
from .hook import get_batch_custom_ui_actions, get_media_panel_custom_ui_actions  # noqa
