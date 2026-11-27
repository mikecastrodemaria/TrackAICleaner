#!/usr/bin/env bash
# ──────────────────────────────────────────────
#  TrackWasher — Start (macOS / Linux)
# ──────────────────────────────────────────────
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"
VENV_PY="$VENV_DIR/bin/python"

# A venv is usable only if its interpreter still runs and streamlit imports.
# The folder can outlive the Python it was built from (removed version,
# unplugged drive, moved project), so checking that it exists is not enough.
venv_ok() {
    [ -x "$VENV_PY" ] && "$VENV_PY" -c "import streamlit" >/dev/null 2>&1
}

if ! venv_ok; then
    echo ""
    if [ -d "$VENV_DIR" ]; then
        echo "  The virtual environment in .venv is broken or incomplete. Rebuilding it..."
    else
        echo "  Virtual environment not found. Creating it..."
    fi
    "$SCRIPT_DIR/install.sh"
    if ! venv_ok; then
        echo "  [ERROR] The virtual environment still does not work. See the messages above."
        exit 1
    fi
fi

echo ""
echo "  TrackWasher — Starting Streamlit UI..."
echo "  ─────────────────────────────────────────"
echo ""

# "python -m streamlit" always runs with the venv interpreter. The bin/streamlit
# script carries an absolute path to it, which goes stale if the venv moves.
exec "$VENV_PY" -m streamlit run "$SCRIPT_DIR/trackwasher.py" --server.headless=false
