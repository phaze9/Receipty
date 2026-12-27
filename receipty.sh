#!/bin/sh
set -eu

# Launcher for the workspace server from a checkout. Always runs the
# checkout's .venv so all server and extraction dependencies (including
# pymupdf for PDFs) are present. Fail loudly instead of falling back to
# another interpreter — a fallback venv without the documents extra yields
# broken PDF/DOCX extraction (methods like "unavailable:pymupdf").
RECEIPTY_PROJECT="${RECEIPTY_PROJECT:-$(pwd)}"
if [ "$#" -eq 0 ]; then
    printf 'Usage: %s WORKSPACE [--port PORT]\n' "$0" >&2
    exit 2
fi

RECEIPTY_PYTHON="$RECEIPTY_PROJECT/.venv/bin/python"
if [ ! -x "$RECEIPTY_PYTHON" ]; then
    printf 'error: Receipty virtualenv not found: %s\n' "$RECEIPTY_PYTHON" >&2
    printf 'Create it with:\n  cd %s\n  python3 -m venv .venv\n  .venv/bin/pip install -e ".[dev,documents]"\n' "$RECEIPTY_PROJECT" >&2
    exit 1
fi

export PYTHONPATH="$RECEIPTY_PROJECT/src${PYTHONPATH:+:$PYTHONPATH}"
exec "$RECEIPTY_PYTHON" -m receipty serve "$@"