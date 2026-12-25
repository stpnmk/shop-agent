#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export UV_PYTHON_PREFERENCE="${UV_PYTHON_PREFERENCE:-only-managed}"
uv run --frozen pytest -q -m 'not live'
uv run --frozen ruff check .
uv run --frozen ruff format --check .
