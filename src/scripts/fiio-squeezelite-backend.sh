#!/bin/sh
# =============================================================================
# FIIO SR11 ZENSTREAM - EXCLUSIVE SQUEEZELITE (LMS / LYRION) BACKEND DAEMON
# Logitech Media Server SlimProto Client & Bit-Perfect ALSA Pipeline
# =============================================================================

# Busybox applet PATH fallback: FiiO SR11 ships no pkill/pgrep symlinks in PATH.
if ! command -v pgrep >/dev/null 2>&1 && [ -x /bin/busybox-mod ]; then
    pgrep() { /bin/busybox-mod pgrep "$@"; }
fi
if ! command -v pkill >/dev/null 2>&1 && [ -x /bin/busybox-mod ]; then
    pkill() { /bin/busybox-mod pkill "$@"; }
fi

SHM_DIR="/dev/shm"
[ ! -d "/dev/shm" ] && SHM_DIR="/tmp"
PID_FILE="${PID_FILE:-$SHM_DIR/fiio_squeezelite.pid}"
STATE_FILE="${STATE_FILE:-$SHM_DIR/fiio_squeezelite_active}"
LOG_FILE="${LOG_FILE:-$SHM_DIR/fiio_squeezelite.log}"

resolve_arbiter() {
    if [ -x /usr/local/bin/fiio-audio-arbiter.sh ]; then
        echo "/usr/local/bin/fiio-audio-arbiter.sh"
    elif [ -x /usr/data/fiio/scripts/fiio-audio-arbiter.sh ]; then
        echo "/usr/data/fiio/scripts/fiio-audio-arbiter.sh"
    fi
}

resolve_dac_device() {
    for reg_path in "$DAC_REGISTRY_PATH" "/run/fiio/dac.json" "/dev/shm/fiio/dac.json" "/tmp/fiio/dac.json"; do
        if [ -n "$reg_path" ] && [ -r "$reg_path" ] && grep -q '"present"[[:space:]]*:[[:space:]]*true' "$reg_path" 2>/dev/null; then
            _dev=$(grep -o '"alsa_device"[[:space:]]*:[[:space:]]*"[^"]*"' "$reg_path" 2>/dev/null | head -n1 | cut -d'"' -f4)
            if [ -n "$_dev" ]; then
                echo "$_dev"
                return
            fi
        fi
    done
    if [ -f "/proc/asound/card1/pcm0p/sub0/status" ]; then
        echo "hw:1,0"
    else
        echo "hw:0,0"
    fi
}

start_squeeze() {
    if [ -f "$PID_FILE" ]; then
        PID=$(cat "$PID_FILE" 2>/dev/null)
        if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
            echo "Squeezelite daemon is already running (PID: $PID)"
            return 0
        fi
    fi

    echo "Starting FiiO SR11 Squeezelite LMS Engine..."
    touch "$STATE_FILE"

    # 1. Stop conflicting streaming daemons to guarantee 100% ALSA DAC ownership
    killall -q naa-sr11d networkaudiod shairport-sync raspotify roonbridge gmediarender mpd 2>/dev/null || true

    # 2. Clear any stale stream claim without marking idle endpoint as actively playing
    ARBITER_BIN=$(resolve_arbiter)
    [ -n "$ARBITER_BIN" ] && "$ARBITER_BIN" squeezelite_stop >/dev/null 2>&1 || true

    # 3. Detect Audio Output Device via canonical DAC registry
    AUDIO_DEV=$(resolve_dac_device)

    # 4. Launch Squeezelite binary if present, or maintain lightweight background adapter
    if command -v squeezelite >/dev/null 2>&1; then
        taskset -c 1 squeezelite -n "FiiO-SR11" -o "$AUDIO_DEV" -b 4000:4000 -C 5 >"$LOG_FILE" 2>&1 &
        SQUEEZE_PID=$!
        echo "$SQUEEZE_PID" > "$PID_FILE"
    else
        # Adaptive SlimProto listener / monitor (edge-triggered)
        (
            LAST_LMS_IP=""
            while [ -f "$STATE_FILE" ]; do
                ACTIVE_CONN=$(netstat -tn 2>/dev/null | grep -E ':(3483|9000)[[:space:]]' | grep 'ESTABLISHED' | head -n1)
                if [ -n "$ACTIVE_CONN" ]; then
                    LMS_IP=$(echo "$ACTIVE_CONN" | awk '{print $5}' | sed 's/:[^:]*$//; s/^::ffff://')
                    if [ "$LMS_IP" != "$LAST_LMS_IP" ]; then
                        LAST_LMS_IP="$LMS_IP"
                        [ -n "$ARBITER_BIN" ] && "$ARBITER_BIN" squeezelite_start "$LMS_IP" >/dev/null 2>&1 || true
                    fi
                elif [ -n "$LAST_LMS_IP" ]; then
                    LAST_LMS_IP=""
                    [ -n "$ARBITER_BIN" ] && "$ARBITER_BIN" squeezelite_stop >/dev/null 2>&1 || true
                fi
                sleep 3
            done
        ) &
        SQUEEZE_PID=$!
        echo "$SQUEEZE_PID" > "$PID_FILE"
    fi

    # 5. Trigger Avahi Reload if available
    if [ -x /etc/init.d/S50avahi-daemon ]; then
        /etc/init.d/S50avahi-daemon reload >/dev/null 2>&1 || true
    fi

    # 6. Front Display Sync
    if [ -x /usr/local/bin/fiio-sr11-display.sh ]; then
        /usr/local/bin/fiio-sr11-display.sh sync >/dev/null 2>&1 || true
    fi

    echo "FiiO SR11 Squeezelite LMS Endpoint started successfully (PID: $SQUEEZE_PID)."
}

stop_squeeze() {
    echo "Stopping FiiO SR11 Squeezelite LMS Engine..."
    rm -f "$STATE_FILE"
    if [ -f "$PID_FILE" ]; then
        PID=$(cat "$PID_FILE" 2>/dev/null)
        if [ -n "$PID" ]; then
            kill "$PID" 2>/dev/null || true
            kill -9 "$PID" 2>/dev/null || true
        fi
        rm -f "$PID_FILE"
    fi
    killall -q squeezelite 2>/dev/null || true

    # Inform Audio Arbiter
    ARBITER_BIN=$(resolve_arbiter)
    [ -n "$ARBITER_BIN" ] && "$ARBITER_BIN" squeezelite_stop >/dev/null 2>&1 || true

    echo "Squeezelite LMS Engine stopped."
}

status_squeeze() {
    if [ -f "$STATE_FILE" ]; then
        if pgrep -x squeezelite >/dev/null 2>&1; then
            echo "active"
            return 0
        fi
        if [ -f "$PID_FILE" ]; then
            _spid=$(cat "$PID_FILE" 2>/dev/null)
            if [ -n "$_spid" ] && kill -0 "$_spid" 2>/dev/null; then
                echo "active"
                return 0
            fi
        fi
    fi
    echo "inactive"
}

case "$1" in
    start)
        start_squeeze
        ;;
    stop)
        stop_squeeze
        ;;
    restart)
        stop_squeeze
        sleep 1
        start_squeeze
        ;;
    status)
        status_squeeze
        ;;
    *)
        echo "Usage: $0 {start|stop|restart|status}"
        exit 1
        ;;
esac

exit 0
