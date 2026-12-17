#!/usr/bin/env bash
# Jalankan seluruh unit/contract test A dan B (tanpa broker).
# Butuh Python 3.12+ dan dependency dari requirements-dev.txt masing-masing app.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON:-python3}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Python tidak ditemukan: $PYTHON_BIN" >&2
  exit 1
fi

if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)'; then
  echo "Butuh Python 3.12+. Set PYTHON=python3.12 atau jalankan lewat container python:3.12-slim." >&2
  exit 1
fi

for suite in app-a app-b; do
  echo "== $suite =="
  (
    cd "$ROOT_DIR/$suite"
    "$PYTHON_BIN" scripts/gen_proto.py
    "$PYTHON_BIN" -m pytest -q
  )
done
