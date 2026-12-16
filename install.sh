#!/usr/bin/env bash
# flame-io-gen installer — no admin rights needed.
#
#   curl -fsSL https://raw.githubusercontent.com/thinkcraftcode/flame-io-gen/main/install.sh | bash
#
# or, from a clone:   ./install.sh
#
# Installs into Flame's per-user Python hook folder, which Flame reads without
# any root access. Re-run it to update; it overwrites the package in place.
set -euo pipefail

PKG="flame_io_gen"
REPO="https://github.com/thinkcraftcode/flame-io-gen"
BRANCH="${BRANCH:-main}"

# --- find Flame's user python folder ----------------------------------------
# Linux:  /opt/Autodesk/user/<user>/python
# macOS:  /Applications/Autodesk/flame_<ver>/... is admin-owned, so we use the
#         per-user shared folder instead and point Flame at it via the env var.
case "$(uname -s)" in
  Linux)
    CANDIDATES=(
      "/opt/Autodesk/user/${USER}/python"
      "/opt/Autodesk/shared/python"
    )
    ;;
  Darwin)
    CANDIDATES=(
      "${HOME}/Library/Preferences/Autodesk/flame/python"
      "/Users/Shared/Autodesk/python"
    )
    ;;
  *) echo "Unsupported OS: $(uname -s)" >&2; exit 1 ;;
esac

DEST=""
for c in "${CANDIDATES[@]}"; do
  if [ -d "$c" ] && [ -w "$c" ]; then DEST="$c"; break; fi
done

# Nothing writable found: fall back to a private folder and tell Flame about it.
if [ -z "$DEST" ]; then
  DEST="${HOME}/.flame-python"
  mkdir -p "$DEST"
  FALLBACK=1
fi

# --- fetch ------------------------------------------------------------------
if [ -d "$PKG" ]; then
  SRC="$(pwd)/$PKG"                      # running from a clone
else
  TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
  echo "Fetching $REPO ($BRANCH)..."
  curl -fsSL "$REPO/archive/refs/heads/$BRANCH.tar.gz" | tar -xz -C "$TMP"
  SRC="$(find "$TMP" -maxdepth 2 -type d -name "$PKG" | head -1)"
fi
[ -n "$SRC" ] || { echo "Could not locate $PKG" >&2; exit 1; }

# --- install ----------------------------------------------------------------
rm -rf "${DEST:?}/$PKG"
cp -R "$SRC" "$DEST/$PKG"
find "$DEST/$PKG" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true

echo
echo "Installed to $DEST/$PKG"
if [ "${FALLBACK:-0}" = "1" ]; then
  echo
  echo "No writable Flame python folder was found, so it went to a private one."
  echo "Add this to the environment Flame launches from, then restart Flame:"
  echo
  echo "    export DL_PYTHON_HOOK_PATH=\"$DEST\""
fi
echo
echo "Next: in Flame, Python > Rescan Python Hooks."
echo "Then right-click a clip in Batch > AI > Edit with AI..."
