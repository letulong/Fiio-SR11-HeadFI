#!/bin/sh
# =============================================================================
# FiiO SR11 Front Display Control Wrapper
# Custom Firmware V630 Edition
# =============================================================================

# Busybox applet PATH fallback: FiiO SR11 ships no pkill/pgrep symlinks in PATH.
if ! command -v pgrep >/dev/null 2>&1; then
    pgrep() { /bin/busybox-mod pgrep "$@"; }
fi
if ! command -v pkill >/dev/null 2>&1; then
    pkill() { /bin/busybox-mod pkill "$@"; }
fi
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PY_SCRIPT="$SCRIPT_DIR/fiio-sr11-display.py"
[ ! -f "$PY_SCRIPT" ] && PY_SCRIPT="/usr/local/bin/fiio-sr11-display.py"
[ ! -f "$PY_SCRIPT" ] && PY_SCRIPT="/usr/data/fiio/scripts/fiio-sr11-display.py"

PY_BIN="python3"
if ! "$PY_BIN" --version >/dev/null 2>&1; then
    if python --version >/dev/null 2>&1; then
        PY_BIN="python"
    fi
fi

case "$1" in
    start|--daemon)
        pkill -f "fiio-sr11-display.py" 2>/dev/null || true
        if [ -f "$PY_SCRIPT" ]; then
            nohup "$PY_BIN" "$PY_SCRIPT" --daemon >/dev/null 2>&1 &
            echo "FiiO SR11 Display Daemon Started"
        fi
        ;;
    stop)
        pkill -f "fiio-sr11-display.py" 2>/dev/null || true
        echo "FiiO SR11 Display Daemon Stopped"
        ;;
    status)
        if [ -f "$PY_SCRIPT" ]; then
            "$PY_BIN" "$PY_SCRIPT" --json
        elif [ -f "/dev/shm/fiio_display.json" ]; then
            cat "/dev/shm/fiio_display.json"
        else
            echo '{"status": "unknown"}'
        fi
        ;;
    sync|*)
        if [ -f "$PY_SCRIPT" ]; then
            "$PY_BIN" "$PY_SCRIPT"
        fi
        ;;
esac
exit 0
