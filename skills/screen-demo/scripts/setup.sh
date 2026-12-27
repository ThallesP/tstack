#!/usr/bin/env bash
# One-time, idempotent setup: playwright-core + Chromium headless shell for recorder.mjs, a venv
# with numpy + OpenCV for compose.py. Everything stays in the skill dir except the browser
# (~/.cache/ms-playwright). Set CHROMIUM_PATH to use a Chromium you already have.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

command -v node >/dev/null || { echo "screen-demo: needs node 18+" >&2; exit 1; }
command -v ffmpeg >/dev/null || { echo "screen-demo: needs ffmpeg (apt install ffmpeg / brew install ffmpeg)" >&2; exit 1; }

[ -d node_modules/playwright-core ] || npm install --silent --no-audit --no-fund
[ -n "${CHROMIUM_PATH:-}" ] || node node_modules/playwright-core/cli.js install --only-shell chromium >/dev/null

if ! .venv/bin/python -c "import cv2, numpy" 2>/dev/null; then
  UV="$(command -v uv || true)"
  if [ -z "$UV" ]; then
    curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="$ROOT/.bin" sh >/dev/null
    UV="$ROOT/.bin/uv"
  fi
  "$UV" venv -q --allow-existing .venv
  "$UV" pip install -q --python .venv/bin/python numpy opencv-python-headless
fi

echo "screen-demo ready. Compose with: $ROOT/.venv/bin/python $ROOT/scripts/compose.py"
