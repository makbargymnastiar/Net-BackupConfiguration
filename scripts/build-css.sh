#!/usr/bin/env sh
# Build node_manager/static/css/app.css from node_manager/static/src/app.css
# with the Tailwind standalone CLI (no Node.js needed).
# Run it after changing any Tailwind class in templates/ or static/js/.
#   ./scripts/build-css.sh          one-off minified build
#   ./scripts/build-css.sh --watch  rebuild on every save
set -eu
VERSION="v4.1.11"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TOOLS="$ROOT/.tools"
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) ASSET="tailwindcss-linux-x64" ;;
  Linux-aarch64) ASSET="tailwindcss-linux-arm64" ;;
  Darwin-arm64) ASSET="tailwindcss-macos-arm64" ;;
  Darwin-x86_64) ASSET="tailwindcss-macos-x64" ;;
  MINGW*|MSYS*|CYGWIN*) ASSET="tailwindcss-windows-x64.exe" ;;
  *) echo "Unsupported platform: $(uname -s)-$(uname -m)" >&2; exit 1 ;;
esac
BIN="$TOOLS/$VERSION-$ASSET"
if [ ! -x "$BIN" ]; then
  mkdir -p "$TOOLS"
  echo "Downloading Tailwind CLI $VERSION ($ASSET)..."
  curl -fsSL -o "$BIN" "https://github.com/tailwindlabs/tailwindcss/releases/download/$VERSION/$ASSET"
  chmod +x "$BIN"
fi
cd "$ROOT/node_manager"
if [ "${1:-}" = "--watch" ]; then
  exec "$BIN" -i static/src/app.css -o static/css/app.css --watch
fi
"$BIN" -i static/src/app.css -o static/css/app.css --minify
