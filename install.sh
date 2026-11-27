#!/usr/bin/env bash
# ──────────────────────────────────────────────
#  TrackWasher — Install (macOS / Linux)
# ──────────────────────────────────────────────
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"
VENV_PY="$VENV_DIR/bin/python"

echo ""
echo "  TrackWasher — Installer"
echo "  ─────────────────────────────────"

# Check Python
if command -v python3 &>/dev/null; then
    PY=python3
elif command -v python &>/dev/null; then
    PY=python
else
    echo "  [ERROR] Python 3 not found. Install it from https://www.python.org"
    exit 1
fi

PY_VERSION=$($PY --version 2>&1)
echo "  Using $PY_VERSION"

# Create the venv, or rebuild it when its interpreter no longer runs
# (the Python it was built from was removed, or sits on a drive that is gone).
if [ ! -d "$VENV_DIR" ]; then
    echo "  Creating virtual environment..."
    $PY -m venv "$VENV_DIR"
elif ! "$VENV_PY" -c "" >/dev/null 2>&1; then
    echo "  Existing virtual environment is broken. Rebuilding it..."
    $PY -m venv --clear "$VENV_DIR"
else
    echo "  Virtual environment already exists."
fi

# Install with the venv's own interpreter (no activation needed)
echo "  Installing dependencies..."
"$VENV_PY" -m pip install --upgrade pip -q
"$VENV_PY" -m pip install -r "$SCRIPT_DIR/requirements.txt" -q

echo ""
echo "  Done! Run the app with:"
echo "    ./start.sh"
echo ""
