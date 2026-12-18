#!/usr/bin/env bash
set -euo pipefail

PKG="flame_io_gen"
HOOK="flame_io_gen_hook.py"     # must land at the top level of the hook folder
REPO="https://github.com/thinkcraftcode/flame-io-gen"
BRANCH="${BRANCH:-main}"
WHO="${USER:-$(id -un)}"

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

if [ -z "$DEST" ]; then
  DEST="${HOME}/.flame-python"
  mkdir -p "$DEST"
  FALLBACK=1
fi

SRC=""
if [ -d "$PKG" ]; then
  SRC="$(pwd)/$PKG"
else
  TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
  echo "Fetching $REPO ($BRANCH)..."
  curl -fsSL "$REPO/archive/refs/heads/$BRANCH.tar.gz" 2>/dev/null \
    | tar -xz -C "$TMP" 2>/dev/null || true
  SRC="$(find "$TMP" -maxdepth 3 -type d -name "$PKG" 2>/dev/null | head -1)"

  if [ -z "$SRC" ] && command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    echo "Fetching with gh..."
    gh repo clone "thinkcraftcode/flame-io-gen" "$TMP/repo" -- --depth 1 --branch "$BRANCH" >/dev/null 2>&1 || true
  fi
  if [ -z "$SRC" ] && [ -n "${GITHUB_TOKEN:-}" ]; then
    echo "Fetching with GITHUB_TOKEN..."
    curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" \
         "https://api.github.com/repos/thinkcraftcode/flame-io-gen/tarball/$BRANCH" \
      | tar -xz -C "$TMP" || true
  fi
  [ -n "$SRC" ] || SRC="$(find "$TMP" -maxdepth 3 -type d -name "$PKG" 2>/dev/null | head -1)"
fi

if [ -z "$SRC" ]; then
  cat >&2 <<MSG

Could not fetch $PKG. Try cloning instead:

    git clone $REPO.git && cd flame-io-gen && ./install.sh

If the repo is private, use a personal access token:

    GITHUB_TOKEN=ghp_xxx ./install.sh

MSG
  exit 1
fi

rm -rf "${DEST:?}/$PKG"
cp -R "$SRC" "$DEST/$PKG"
find "$DEST/$PKG" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true

HOOK_SRC="$(dirname "$SRC")/$HOOK"
[ -f "$HOOK_SRC" ] || HOOK_SRC="$(find "$(dirname "$SRC")" -maxdepth 2 -name "$HOOK" 2>/dev/null | head -1)"
if [ -n "$HOOK_SRC" ] && [ -f "$HOOK_SRC" ]; then
  cp "$HOOK_SRC" "$DEST/$HOOK"
else
  echo "WARNING: $HOOK not found — Flame will show no menu without it." >&2
fi

echo
echo "Installed:"
echo "  $DEST/$HOOK      <- the hook Flame reads"
echo "  $DEST/$PKG/      <- the package"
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
