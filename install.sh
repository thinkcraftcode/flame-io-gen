#!/usr/bin/env bash
# flame-io-gen installer — no admin rights needed.
#
# The repo is PRIVATE, so raw.githubusercontent.com returns 404 without a
# token. Install by cloning first:
#
#   git clone https://github.com/thinkcraftcode/flame-io-gen.git
#   cd flame-io-gen && ./install.sh
#
# On a headless box with no git credentials, set a personal access token:
#
#   GITHUB_TOKEN=ghp_xxx ./install.sh
#
# Installs into Flame's Python hook folder, which Flame reads without any root
# access. Re-run it to update; it overwrites the package in place.
set -euo pipefail

PKG="flame_io_gen"
REPO="https://github.com/thinkcraftcode/flame-io-gen"
BRANCH="${BRANCH:-main}"
# Flame's launch environment does not always export USER, and set -u turns
# that into a crash before anything useful happens.
WHO="${USER:-$(id -un)}"

# --- find Flame's python hook folder -----------------------------------------
# Same layout on both platforms: Flame Family installs under /opt/Autodesk on
# macOS as well as Linux. /opt/Autodesk/shared/python is user-writable on a
# normal install, so no sudo is needed; it is read for every installed version.
# A per-user folder wins if this box has one.
case "$(uname -s)" in
  Linux|Darwin)
    CANDIDATES=(
      "/opt/Autodesk/user/${WHO}/python"
      "/opt/Autodesk/shared/python"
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
# Private repo, so an unauthenticated download is not an option. Order:
# a clone we are already sitting in, then gh, then a token, then give up with
# instructions rather than a bare 404.
SRC=""
if [ -d "$PKG" ]; then
  SRC="$(pwd)/$PKG"
else
  TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
  if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    echo "Fetching with gh..."
    gh repo clone "thinkcraftcode/flame-io-gen" "$TMP/repo" -- --depth 1 --branch "$BRANCH" >/dev/null 2>&1 || true
  elif [ -n "${GITHUB_TOKEN:-}" ]; then
    echo "Fetching with GITHUB_TOKEN..."
    curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" \
         "https://api.github.com/repos/thinkcraftcode/flame-io-gen/tarball/$BRANCH" \
      | tar -xz -C "$TMP" || true
  fi
  SRC="$(find "$TMP" -maxdepth 3 -type d -name "$PKG" 2>/dev/null | head -1)"
fi

if [ -z "$SRC" ]; then
  cat >&2 <<MSG

Could not fetch $PKG. The repository is private, so there is no anonymous
download. Do this instead:

    git clone $REPO.git
    cd flame-io-gen && ./install.sh

Or, with a personal access token:

    GITHUB_TOKEN=ghp_xxx ./install.sh

MSG
  exit 1
fi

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
