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
if [ -z "$LOG_FILE" ]; then
    if [ -d "/usr/data/fiio/log" ] && [ -w "/usr/data/fiio/log" ]; then
        LOG_FILE="/usr/data/fiio/log/squeezelite.log"
    else
        LOG_FILE="$SHM_DIR/fiio_squeezelite.log"
    fi
fi

resolve_arbiter() {
    if [ -x /usr/local/bin/fiio-audio-arbiter.sh ]; then
        echo "/usr/local/bin/fiio-audio-arbiter.sh"
    elif [ -x /usr/data/fiio/scripts/fiio-audio-arbiter.sh ]; then
        echo "/usr/data/fiio/scripts/fiio-audio-arbiter.sh"
    fi
}

resolve_squeezelite_bin() {
    for _bin in /usr/data/bin/squeezelite /usr/bin/squeezelite; do
        if [ -x "$_bin" ]; then
            echo "$_bin"
            return 0
        fi
    done
    command -v squeezelite 2>/dev/null || true
}

read_cfg_val() {
    _key="$1"
    _cfg="${CONFIG_FILE:-}"
    [ -z "$_cfg" ] && [ -s /usr/data/fiio/config/fiio_config.json ] && _cfg="/usr/data/fiio/config/fiio_config.json"
    [ -z "$_cfg" ] && _cfg="/etc/fiio_config.json"
    [ -r "$_cfg" ] || return 0
    grep -o "\"$_key\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" "$_cfg" 2>/dev/null | head -n1 | cut -d'"' -f4
}

is_spdif_selected() {
    _out=$(read_cfg_val "out_dev")
    case "$_out" in
        coax|opt|spdif|internal|hdmi) return 0 ;;
        usb) return 1 ;;
    esac
    if [ -f "${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}" ] && command -v sqlite3 >/dev/null 2>&1; then
        _oid=$(sqlite3 "${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}" 'SELECT OUT_DEV FROM SYSCONFIG WHERE ID=1;' 2>/dev/null)
        case "$_oid" in
            1|2|4) return 0 ;;
        esac
    fi
    return 1
}

resolve_net_mac() {
    for _if in eth1 wlan0 eth0; do
        if [ -r "/sys/class/net/$_if/address" ]; then
            _mac=$(cat "/sys/class/net/$_if/address" 2>/dev/null | tr -d '\r\n ')
            case "$_mac" in
                ""|00:00:00:00:00:00) ;;
                *) echo "$_mac"; return 0 ;;
            esac
        fi
    done
    echo "02:f1:10:53:11:01"
}

resolve_dac_device() {
    if is_spdif_selected; then
        echo "hw:0,4"
        return
    fi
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
        echo "hw:0,4"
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

    # 3. Detect Audio Output Device via canonical DAC registry + out_dev routing
    AUDIO_DEV=$(resolve_dac_device)
    if [ "$AUDIO_DEV" = "hw:0,4" ] && command -v amixer >/dev/null 2>&1; then
        amixer -c 0 cset numid=19 13 >/dev/null 2>&1 || true
    fi

    SQ_BIN=$(resolve_squeezelite_bin)
    if [ -n "$SQ_BIN" ]; then
        if [ -r /usr/share/alsa/alsa.conf ]; then
            export ALSA_CONFIG_PATH=/usr/share/alsa/alsa.conf
        elif [ -r /usr/data/etc/alsa_min.conf ]; then
            export ALSA_CONFIG_PATH=/usr/data/etc/alsa_min.conf
        else
            export ALSA_CONFIG_PATH=/usr/share/alsa/alsa.conf
        fi
        export ALSA_PLUGIN_DIR=/usr/lib/alsa-lib

        _ram=$(read_cfg_val "ram_cache")
        case "$_ram" in
            8mb) _buf="8192:8192" ;;
            2mb) _buf="2048:2048" ;;
            *)   _buf="4000:4000" ;;
        esac

        _dsd=$(read_cfg_val "dsd_mode")
        _dsd_arg=""
        if [ "$AUDIO_DEV" = "hw:0,4" ]; then
            # S/PDIF TX (hw:0,4) supports PCM up to 192kHz + DoP; never native DSD
            _alsa_arg="80:4::0"
            _rate_arg="-r 44100-192000"
            if [ "$_dsd" = "dop" ] || [ "$_dsd" = "native" ]; then
                _dsd_arg="-D"
            fi
        else
            _alsa_arg="80:4::1"
            _rate_arg=""
            case "$_dsd" in
                native) _dsd_arg="-D 0:u32be" ;;
                dop)    _dsd_arg="-D" ;;
                d2p|pcm|off) _dsd_arg="" ;;
                *)      _dsd_arg="-D" ;;
            esac
        fi

        _mac=$(resolve_net_mac)
        # shellcheck disable=SC2086
        if command -v taskset >/dev/null 2>&1; then
            taskset -c 1 "$SQ_BIN" -n "FiiO-SR11" -M "FiiO SR11" -m "$_mac" -o "$AUDIO_DEV" \
                -a "$_alsa_arg" $_rate_arg -b "$_buf" -c flac,pcm,ogg,dsd $_dsd_arg -C 5 \
                >"$LOG_FILE" 2>&1 &
        elif [ -x /bin/busybox-mod ] && /bin/busybox-mod taskset 2 true >/dev/null 2>&1; then
            /bin/busybox-mod taskset 2 "$SQ_BIN" -n "FiiO-SR11" -M "FiiO SR11" -m "$_mac" -o "$AUDIO_DEV" \
                -a "$_alsa_arg" $_rate_arg -b "$_buf" -c flac,pcm,ogg,dsd $_dsd_arg -C 5 \
                >"$LOG_FILE" 2>&1 &
        else
            "$SQ_BIN" -n "FiiO-SR11" -M "FiiO SR11" -m "$_mac" -o "$AUDIO_DEV" \
                -a "$_alsa_arg" $_rate_arg -b "$_buf" -c flac,pcm,ogg,dsd $_dsd_arg -C 5 \
                >"$LOG_FILE" 2>&1 &
        fi
        SQUEEZE_PID=$!
        echo "$SQUEEZE_PID" > "$PID_FILE"
        if [ -d /usr/data/fiio ]; then
            echo "squeezelite" > /usr/data/fiio/last_audio_mode 2>/dev/null || true
        fi
    else
        echo "FATAL: squeezelite binary not found" >&2
        rm -f "$STATE_FILE" "$PID_FILE"
        return 1
    fi

    # 5. Trigger Avahi Reload if available
    if [ -x /etc/init.d/S50avahi-daemon ]; then
        /etc/init.d/S50avahi-daemon reload >/dev/null 2>&1 &
    fi

    # 6. Front Display Sync (non-blocking)
    if [ -x /usr/local/bin/fiio-sr11-display.sh ]; then
        /usr/local/bin/fiio-sr11-display.sh sync >/dev/null 2>&1 &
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
