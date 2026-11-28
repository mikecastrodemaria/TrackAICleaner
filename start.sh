#!/usr/bin/env bash
# ──────────────────────────────────────────────
#  TrackWasher — Start (macOS / Linux)
# ──────────────────────────────────────────────
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"
VENV_PY="$VENV_DIR/bin/python"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SCRIPT_DIR/trackwasher.py" | head -n 1)"

# ── Display helpers ───────────────────────────
# Colours and animation only on a real terminal; NO_COLOR=1 turns them off.
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ] && [ "${TERM:-dumb}" != "dumb" ]; then
    FANCY=1
    RESET=$'\033[0m'; BOLD=$'\033[1m'; DIM=$'\033[2m'
    PINK=$'\033[38;5;204m'; VIOLET=$'\033[38;5;141m'
    GREEN=$'\033[38;5;114m'; YELLOW=$'\033[38;5;221m'; RED=$'\033[38;5;203m'
else
    FANCY=0
    RESET=""; BOLD=""; DIM=""; PINK=""; VIOLET=""; GREEN=""; YELLOW=""; RED=""
fi

# Pink-to-violet gradient, one colour per letter (256-colour codes: they also
# work in terminals without true colour, such as the macOS Terminal).
GRADIENT=(197 198 199 200 201 165 171 135 141 99 105)
ROW1=("▀█▀" "█▀█" "▄▀█" "█▀▀" "█▄▀" "█ █ █" "▄▀█" "█▀" "█ █" "█▀▀" "█▀█")
ROW2=(" █ " "█▀▄" "█▀█" "█▄▄" "█ █" "▀▄▀▄▀" "█▀█" "▄█" "█▀█" "██▄" "█▀▄")
BARS=("▁" "▂" "▃" "▄" "▅" "▆" "▇" "█")

banner_row() {
    local i=0 letter
    printf "   "
    for letter in "$@"; do
        if [ "$FANCY" = 1 ]; then
            printf "\033[1;38;5;%sm%s%s " "${GRADIENT[$i]}" "$letter" "$RESET"
        else
            printf "%s " "$letter"
        fi
        i=$((i + 1))
    done
    printf "\n"
}

# A row of equalizer bars. $1 shifts the pattern, which makes it dance.
equalizer() {
    local shift=$1 i level
    for i in 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21; do
        level=$(( (i * 3 + shift * 2 + (i % 3) * 2) % 14 ))
        [ "$level" -gt 7 ] && level=$((14 - level))
        if [ "$FANCY" = 1 ]; then
            printf "\033[38;5;%sm%s" "${GRADIENT[$((i / 2))]}" "${BARS[$level]}"
        else
            printf "%s" "${BARS[$level]}"
        fi
    done
    printf "%s" "$RESET"
}

banner() {
    printf "\n"
    banner_row "${ROW1[@]}"
    banner_row "${ROW2[@]}"
    printf "\n   %s  %sv%s%s\n" "$(equalizer 0)" "$BOLD" "${VERSION:-?}" "$RESET"
    printf "   %sPre-mastering & audio enhancement for AI-generated music%s\n\n" "$DIM" "$RESET"
}

ok()   { printf "   %s✔%s  %s\n" "$GREEN" "$RESET" "$1"; }
warn() { printf "   %s●%s  %s\n" "$YELLOW" "$RESET" "$1"; }
fail() { printf "   %s✘%s  %s\n" "$RED" "$RESET" "$1"; }

show_cursor() { [ "$FANCY" = 1 ] && printf "\033[?25h"; return 0; }
trap show_cursor EXIT

# ── Environment check ─────────────────────────
# A venv is usable only if its interpreter still runs and streamlit imports.
# The folder can outlive the Python it was built from (removed version,
# unplugged drive, moved project), so checking that it exists is not enough.
# On success VERSIONS holds "<python version> <streamlit version>".
VERSIONS=""
venv_probe() {
    [ -x "$VENV_PY" ] && "$VENV_PY" -c \
        "import platform, streamlit; print(platform.python_version(), streamlit.__version__)" 2>/dev/null
}

# Runs the probe while the equalizer dances (the import takes a second or two).
check_venv() {
    local out status frame=0
    if [ "$FANCY" != 1 ]; then
        VERSIONS="$(venv_probe)" || return 1
        return 0
    fi
    out="$(mktemp)"
    venv_probe >"$out" &
    local pid=$!
    printf "\033[?25l"
    while kill -0 "$pid" 2>/dev/null; do
        printf "\r   %s  %sChecking the Python environment...%s" "$(equalizer $frame)" "$DIM" "$RESET"
        frame=$((frame + 1))
        sleep 0.08
    done
    printf "\r\033[K"
    show_cursor
    if wait "$pid"; then status=0; else status=1; fi
    VERSIONS="$(cat "$out")"
    rm -f "$out"
    return $status
}

banner

if ! check_venv; then
    if [ -d "$VENV_DIR" ]; then
        warn "The virtual environment in .venv is broken or incomplete. Rebuilding it..."
    else
        warn "No virtual environment yet. Creating it..."
    fi
    "$SCRIPT_DIR/install.sh"
    if ! check_venv; then
        fail "The virtual environment still does not work. See the messages above."
        exit 1
    fi
fi

ok "Python ${VERSIONS%% *}  ${DIM}(.venv)${RESET}"
ok "Streamlit ${VERSIONS##* }"
ok "TrackWasher ${VERSION:-?} ready"
printf "\n   %s♪%s  Opening the app in your browser. %sCtrl+C stops it.%s\n\n" "$VIOLET" "$RESET" "$DIM" "$RESET"

# "python -m streamlit" always runs with the venv interpreter. The bin/streamlit
# script carries an absolute path to it, which goes stale if the venv moves.
exec "$VENV_PY" -m streamlit run "$SCRIPT_DIR/trackwasher.py" --server.headless=false
