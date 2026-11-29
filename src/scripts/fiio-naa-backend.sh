#!/bin/sh
# =============================================================================
# FIIO SR11 ZENSTREAM - EXCLUSIVE HQPLAYER NAA BACKEND & BEACON DAEMON
# Signalyst Network Audio Adapter (NAA) v5.1.5 Native Supervisor
# Tuned for Ingenic X2000 (MIPS Dual-Core @ 1.2GHz, ~86MB RAM)
# Strict adherence to Master Brief: Hard-fail, single reply, /proc/sys tuning
# =============================================================================

# Busybox applet PATH fallback: FiiO SR11 ships no pkill/pgrep symlinks in PATH.
if ! command -v pgrep >/dev/null 2>&1; then
    pgrep() { /bin/busybox-mod pgrep "$@"; }
fi
if ! command -v pkill >/dev/null 2>&1; then
    pkill() { /bin/busybox-mod pkill "$@"; }
fi
if ! command -v stat >/dev/null 2>&1 && [ -x /bin/busybox-mod ]; then
    stat() { /bin/busybox-mod stat "$@"; }
fi
SHM_DIR="/dev/shm"
[ ! -d "/dev/shm" ] && SHM_DIR="/tmp"

PID_FILE="${PID_FILE:-$SHM_DIR/fiio_naa.pid}"
STATE_FILE="${STATE_FILE:-$SHM_DIR/fiio_naa_active}"
STREAM_FILE="${STREAM_FILE:-$SHM_DIR/fiio_active_stream.json}"

if [ -z "$LOG_FILE" ]; then
    if [ -d "/usr/data/fiio/log" ] && [ -w "/usr/data/fiio/log" ]; then
        LOG_FILE="/usr/data/fiio/log/naa.log"
    elif [ -d "$SHM_DIR" ] && [ -w "$SHM_DIR" ]; then
        LOG_FILE="$SHM_DIR/fiio_naa.log"
    else
        LOG_FILE="/tmp/fiio_naa.log"
    fi
fi

NAA_PORT=43210
DEVICE_NAME="FiiO SR11 NAA"
NAA_CORE=1

tune_network_buffers() {
    # Preserve 8MB audiophile baseline; socket buffer sizing is handled locally inside daemon
    if command -v sysctl >/dev/null 2>&1; then
        sysctl -w net.core.rmem_max=8388608 >/dev/null 2>&1 || true
        sysctl -w net.core.wmem_max=8388608 >/dev/null 2>&1 || true
        sysctl -w net.ipv4.tcp_low_latency=1 >/dev/null 2>&1 || true
    fi
    # Direct /proc/sys writes since Busybox lacks sysctl
    [ -w /proc/sys/net/core/rmem_max ] && echo 8388608 > /proc/sys/net/core/rmem_max 2>/dev/null || true
    [ -w /proc/sys/net/core/wmem_max ] && echo 8388608 > /proc/sys/net/core/wmem_max 2>/dev/null || true
    [ -w /proc/sys/net/ipv4/tcp_low_latency ] && echo 1 > /proc/sys/net/ipv4/tcp_low_latency 2>/dev/null || true
}

restore_network_buffers() {
    if command -v sysctl >/dev/null 2>&1; then
        sysctl -w net.core.rmem_max=8388608 >/dev/null 2>&1 || true
        sysctl -w net.core.wmem_max=8388608 >/dev/null 2>&1 || true
    fi
    # Stop = rerun fiio-system-tune.sh to restore audiophile baseline 8MB (Part 7 item 2)
    if [ -x /usr/local/bin/fiio-system-tune.sh ]; then
        /usr/local/bin/fiio-system-tune.sh >/dev/null 2>&1 || true
    elif [ -x /usr/data/fiio/scripts/fiio-system-tune.sh ]; then
        /usr/data/fiio/scripts/fiio-system-tune.sh >/dev/null 2>&1 || true
    fi
    [ -w /proc/sys/net/core/rmem_max ] && echo 8388608 > /proc/sys/net/core/rmem_max 2>/dev/null || true
    [ -w /proc/sys/net/core/wmem_max ] && echo 8388608 > /proc/sys/net/core/wmem_max 2>/dev/null || true
}

cleanup_mq_player_shim() {
    # If any previous bind-mount shim is present, unmount it cleanly
    if grep -q "mq_player_shim" /proc/mounts 2>/dev/null; then
        umount -l /usr/bin/mq_player 2>/dev/null || true
    fi
    rm -f /usr/data/bin/mq_player_shim /usr/data/bin/mq_player.orig 2>/dev/null || true

    # Clean circular broken symlinks to song.db that break db_manager & mq_ui
    [ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db 2>/dev/null || true

    # Keep vendor mq_player running in WORK_MODE=11 (MIX) idle state.
    # When mq_ui is alive it owns mq_player's lifecycle and POSIX mqueue IPC:
    # never spawn a competing mq_player copy that would race mq_ui or get
    # killed by watchdog dedup, breaking knob mode switches (e.g. NAA -> BT).
    if ! pgrep -x "mq_player" >/dev/null 2>&1 && ! pidof mq_ui >/dev/null 2>&1; then
        /usr/bin/mq_player >/dev/null 2>&1 &
    fi
}


start_naa() {
    # 0. Hard-fail check: verify NAA engine binary exists BEFORE touching any marker
    NAA_BIN="${NAA_BIN:-}"
    if [ -z "$NAA_BIN" ]; then
        if [ -x /usr/data/bin/naa-sr11d ]; then
            NAA_BIN="/usr/data/bin/naa-sr11d"
        elif command -v naa-sr11d >/dev/null 2>&1; then
            NAA_BIN=$(command -v naa-sr11d)
        fi
    fi

    if [ -z "$NAA_BIN" ]; then
        echo "NAA_ENGINE_MISSING"
        rm -f "$STATE_FILE" "$STREAM_FILE" "$SHM_DIR/naa-sr11d.pid" 2>/dev/null || true
        exit 1
    fi

    # Atomic single-instance lock so concurrent start requests never kill a
    # booting naa-sr11d mid-handshake or spawn duplicate monitor loops.
    START_LOCK="${SHM_DIR}/fiio_naa_start.lock"
    _lock_try=0
    while ! mkdir "$START_LOCK" 2>/dev/null; do
        _lock_try=$((_lock_try + 1))
        if [ "$_lock_try" -ge 50 ]; then
            _l_now=$(date +%s 2>/dev/null || echo 0)
            _l_mt=$(stat -c %Y "$START_LOCK" 2>/dev/null || stat -f %m "$START_LOCK" 2>/dev/null || echo 0)
            case "$_l_now" in ''|*[!0-9]*) _l_now=0 ;; esac
            case "$_l_mt" in ''|*[!0-9]*) _l_mt=0 ;; esac
            if [ "$_l_now" -gt 0 ] && [ "$_l_mt" -gt 0 ] && [ $((_l_now - _l_mt)) -ge 15 ]; then
                rmdir "$START_LOCK" 2>/dev/null || rm -rf "$START_LOCK" 2>/dev/null || true
                continue
            fi
            break
        fi
        sleep 0.1
    done

    if [ -f "$PID_FILE" ]; then
        PID=$(cat "$PID_FILE" 2>/dev/null)
        if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null && (pgrep -f "naa-sr11d" >/dev/null 2>&1 || pgrep -x "naa-sr11d" >/dev/null 2>&1); then
            echo "HQPlayer NAA daemon is already running (PID: $PID)"
            rmdir "$START_LOCK" 2>/dev/null || true
            return 0
        fi
        [ -n "$PID" ] && kill "$PID" 2>/dev/null || true
        rm -f "$PID_FILE" 2>/dev/null || true
    fi

    echo "Starting FiiO SR11 Exclusive HQPlayer NAA Engine..."
    
    # 1. Stop conflicting streaming daemons and isolate ALSA audio ownership
    cleanup_mq_player_shim
    killall -q shairport-sync raspotify roonbridge gmediarender mpd 2>/dev/null || true
    
    # 2. Apply Network TCP Socket Buffer Tuning via direct /proc/sys
    tune_network_buffers

    # 2.5 Anti-dropout: force Wi-Fi power-save OFF for the whole NAA session.
    # Power-save sleep windows on wlan0 delay packets in 100-300ms bursts and
    # are a classic cause of audible dropouts at high rates (buffers drain
    # faster than the radio wakes). Best-effort: skip silently if unavailable.
    if command -v iw >/dev/null 2>&1; then
        iw dev wlan0 set power_save off >/dev/null 2>&1 \
            && echo "Wi-Fi power-save disabled for NAA streaming" || true
    fi
    if command -v nmcli >/dev/null 2>&1; then
        _nm_prof=$(nmcli -t -f NAME,DEVICE connection show --active 2>/dev/null | grep ':wlan0' | head -n1 | cut -d: -f1)
        [ -n "$_nm_prof" ] && nmcli connection modify "$_nm_prof" 802-11-wireless.powersave 2 >/dev/null 2>&1 || true
    fi

    # 2.6 Anti-scan: When Ethernet is active, suppress wpa_supplicant background scanning
    # Periodic scans (LEGACY_SCAN) every 7.5s cause SDIO interrupts and packet drops on Ingenic X2000
    if ifconfig eth0 2>/dev/null | grep -q "inet addr:" || ifconfig eth1 2>/dev/null | grep -q "inet addr:"; then
        if command -v wpa_cli >/dev/null 2>&1; then
            wpa_cli -p /var/run/wpa_supplicant -i wlan0 scan_interval 999999 >/dev/null 2>&1 || true
            echo "Wi-Fi background scanning suppressed (Ethernet active)"
        fi
    fi

    # 3. Inform Audio Arbiter (endpoint ready, idle until HQPlayer streams)
    ARBITER_BIN=""
    if [ -x /usr/local/bin/fiio-audio-arbiter.sh ]; then
        ARBITER_BIN="/usr/local/bin/fiio-audio-arbiter.sh"
    elif [ -x /usr/data/fiio/scripts/fiio-audio-arbiter.sh ]; then
        ARBITER_BIN="/usr/data/fiio/scripts/fiio-audio-arbiter.sh"
    fi
    if [ -n "$ARBITER_BIN" ]; then
        "$ARBITER_BIN" naa_idle >/dev/null 2>&1 || true
    fi

    # 3.5. Launch DAC detector daemon in background if available
    if [ -x /usr/data/fiio/scripts/fiio-dac-detect.sh ]; then
        /usr/data/fiio/scripts/fiio-dac-detect.sh scan >/dev/null 2>&1 || true
        if ! pgrep -f "fiio-dac-detect.sh daemon" >/dev/null 2>&1; then
            /usr/data/fiio/scripts/fiio-dac-detect.sh daemon >/dev/null 2>&1 &
        fi
    elif [ -x /usr/local/bin/fiio-dac-detect.sh ]; then
        /usr/local/bin/fiio-dac-detect.sh scan >/dev/null 2>&1 || true
        if ! pgrep -f "fiio-dac-detect.sh daemon" >/dev/null 2>&1; then
            /usr/local/bin/fiio-dac-detect.sh daemon >/dev/null 2>&1 &
        fi
    fi

    # 4. Launch Native NAA Daemon (naa-sr11d) redirecting logs to file
    killall -q naa-sr11d networkaudiod 2>/dev/null || true
    mkdir -p /usr/data/fiio/log 2>/dev/null || true
    mkdir -p "$(dirname "$LOG_FILE")" 2>/dev/null || true

    # Read Audiophile Tweaks from persistent canonical config (fall back to /etc)
    _cfg="${ZS_CONFIG_FILE:-}"
    [ -z "$_cfg" ] && [ -s /usr/data/fiio/config/fiio_config.json ] && _cfg="/usr/data/fiio/config/fiio_config.json"
    [ -z "$_cfg" ] && _cfg="/etc/fiio_config.json"
    _cfg_out=""
    _cfg_dsd=""
    _cfg_ram=""
    if [ -r "$_cfg" ]; then
        _cfg_out=$(grep -o '"out_dev"[[:space:]]*:[[:space:]]*"[^"]*"' "$_cfg" 2>/dev/null | head -n1 | cut -d'"' -f4)
        _cfg_dsd=$(grep -o '"dsd_mode"[[:space:]]*:[[:space:]]*"[^"]*"' "$_cfg" 2>/dev/null | head -n1 | cut -d'"' -f4)
        _cfg_ram=$(grep -o '"ram_cache"[[:space:]]*:[[:space:]]*"[^"]*"' "$_cfg" 2>/dev/null | head -n1 | cut -d'"' -f4)
    fi
    case "$_cfg_out" in
        coax|opt|spdif|internal|hdmi)
            export ZS_OUT_DEV="$_cfg_out"
            command -v amixer >/dev/null 2>&1 && amixer -c 0 cset numid=19 13 >/dev/null 2>&1 || true
            ;;
        usb|both)
            export ZS_OUT_DEV="$_cfg_out"
            ;;
        *)
            if [ -z "$ZS_OUT_DEV" ] && [ -f "${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}" ] && command -v sqlite3 >/dev/null 2>&1; then
                _oid=$(sqlite3 "${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}" 'SELECT OUT_DEV FROM SYSCONFIG WHERE ID=1;' 2>/dev/null)
                case "$_oid" in
                    1|2|4)
                        export ZS_OUT_DEV="coax"
                        command -v amixer >/dev/null 2>&1 && amixer -c 0 cset numid=19 13 >/dev/null 2>&1 || true
                        ;;
                    *) export ZS_OUT_DEV="usb" ;;
                esac
            else
                export ZS_OUT_DEV="${ZS_OUT_DEV:-usb}"
            fi
            ;;
    esac
    [ -n "$_cfg_dsd" ] && export ZS_DSD_MODE="${ZS_DSD_MODE:-$_cfg_dsd}"
    case "$_cfg_ram" in
        8mb) _def_netbuf=5000; export ZS_RING_MB="${ZS_RING_MB:-8}" ;;
        2mb) _def_netbuf=1600; export ZS_RING_MB="${ZS_RING_MB:-2}" ;;
        *)   _def_netbuf=3200; export ZS_RING_MB="${ZS_RING_MB:-4}" ;;
    esac

    # Display-lead compensation tuned 2026-11-08 (owner-verified "gần khớp").
    # ZS_NETBUFTIME_MS in the environment still overrides this default.
    ZS_NETBUFTIME_MS="${ZS_NETBUFTIME_MS:-$_def_netbuf}" "$NAA_BIN" >> "$LOG_FILE" 2>&1 &
    NAA_DAEMON_PID=$!
    echo "$NAA_DAEMON_PID" > "$SHM_DIR/naa-sr11d.pid"

    # Core affinity (normal scheduler, no chrt FIFO 85)
    if command -v taskset >/dev/null 2>&1; then
        taskset -cp "$NAA_CORE" "$NAA_DAEMON_PID" 2>/dev/null || true
    elif [ -x /bin/busybox-mod ]; then
        /bin/busybox-mod taskset "$((1 << NAA_CORE))" -p "$NAA_DAEMON_PID" 2>/dev/null || true
    fi

    # Verify daemon process is actually alive
    sleep 0.5
    if ! kill -0 "$NAA_DAEMON_PID" 2>/dev/null; then
        echo "NAA_START_FAILED"
        rm -f "$SHM_DIR/naa-sr11d.pid" "$STATE_FILE" 2>/dev/null || true
        rmdir "$START_LOCK" 2>/dev/null || true
        exit 1
    fi

    # Persist the last active engine on non-volatile storage: after a reboot,
    # /tmp/audio_mode and the config may be gone, and the watchdog then fails
    # to autostart NAA ("bấm play lại báo lỗi" incident 2026-10-31).
    mkdir -p /usr/data/fiio 2>/dev/null || true
    echo "naa" > /usr/data/fiio/last_audio_mode 2>/dev/null || true

    # Marker touched ONLY after process verified alive
    touch "$STATE_FILE"

    # 5. Launch Monitor Loop in Background (Standard scheduler, core affinity)
    (
        trap '' HUP
        if command -v taskset >/dev/null 2>&1; then
            taskset -cp "$NAA_CORE" "$$" 2>/dev/null || true
        elif [ -x /bin/busybox-mod ]; then
            /bin/busybox-mod taskset "$((1 << NAA_CORE))" -p "$$" 2>/dev/null || true
        fi

        LAST_CLIENT=""
        LAST_STREAM_ACTIVE=false
        while [ -f "$STATE_FILE" ]; do
            # Liveness check: If daemon crashed, drop state immediately
            if ! kill -0 "$NAA_DAEMON_PID" 2>/dev/null && ! pgrep -f "naa-sr11d" >/dev/null 2>&1; then
                rm -f "$STATE_FILE" "$STREAM_FILE" "$SHM_DIR/naa-sr11d.pid" 2>/dev/null || true
                break
            fi

            # Check for active TCP connection from HQPlayer
            ACTIVE_CONN=$(netstat -tn 2>/dev/null | grep -E ":${NAA_PORT}[[:space:]]" | grep 'ESTABLISHED' | head -n1)
            if [ -n "$ACTIVE_CONN" ]; then
                CLIENT_IP=$(echo "$ACTIVE_CONN" | awk '{print $5}' | sed 's/:[^:]*$//; s/^::ffff://')
                
                # Check ALSA hardware params for active stream format & rate (DAC card first)
                ALSA_FMT="Direct ALSA"
                ALSA_RATE=""
                HW_CANDIDATES=""
                for reg_path in "$DAC_REGISTRY_PATH" "/run/fiio/dac.json" "/dev/shm/fiio/dac.json" "/tmp/fiio/dac.json"; do
                    if [ -n "$reg_path" ] && [ -r "$reg_path" ] && grep -q '"present"[[:space:]]*:[[:space:]]*true' "$reg_path" 2>/dev/null; then
                        _dac_idx=$(grep -o '"card_index"[[:space:]]*:[[:space:]]*[0-9]*' "$reg_path" 2>/dev/null | head -n1 | tr -d ' "card_index:')
                        [ -n "$_dac_idx" ] && HW_CANDIDATES="/proc/asound/card${_dac_idx}/pcm0p/sub0/hw_params"
                        break
                    fi
                done
                for hw_f in $HW_CANDIDATES /proc/asound/card*/pcm*p/sub*/hw_params; do
                    if [ -n "$hw_f" ] && [ -f "$hw_f" ]; then
                        HW_PARAMS=$(cat "$hw_f" 2>/dev/null | grep -v 'closed' | head -n10)
                        if [ -n "$HW_PARAMS" ]; then
                            FMT=$(echo "$HW_PARAMS" | grep '^format:' | awk '{print $2}')
                            RATE=$(echo "$HW_PARAMS" | grep '^rate:' | awk '{print $2}' | cut -d' ' -f1)
                            [ -n "$FMT" ] && ALSA_FMT="$FMT"
                            [ -n "$RATE" ] && ALSA_RATE="$RATE"
                            break
                        fi
                    fi
                done

                # Telemetry truthfulness: only claim active Bit-Perfect Streaming when real stream is flowing
                IS_STREAMING=false
                if [ -n "$ALSA_RATE" ] && [ "$ALSA_RATE" != "closed" ] && [ "$ALSA_RATE" != "0" ]; then
                    STREAM_SOURCE="HQPlayer Bit-Perfect Streaming"
                    IS_STREAMING=true
                else
                    STREAM_SOURCE="HQPlayer Endpoint active — idle"
                    IS_STREAMING=false
                fi

                # Update stream state json for display and web dashboard
                cat <<JSON > "$STREAM_FILE"
{"active": $IS_STREAMING, "service": "naa", "display_name": "HQPlayer NAA", "client_ip": "$CLIENT_IP", "format": "$ALSA_FMT", "rate": "$ALSA_RATE", "source": "$STREAM_SOURCE"}
JSON

                if [ "$IS_STREAMING" = "true" ]; then
                    if [ "$LAST_STREAM_ACTIVE" != "true" ] || [ "$CLIENT_IP" != "$LAST_CLIENT" ]; then
                        LAST_STREAM_ACTIVE=true
                        LAST_CLIENT="$CLIENT_IP"
                        if [ -n "$ARBITER_BIN" ]; then
                            "$ARBITER_BIN" naa_start "$CLIENT_IP" >/dev/null 2>&1 || true
                        fi
                        if [ -x /usr/local/bin/fiio-sr11-display.sh ]; then
                            /usr/local/bin/fiio-sr11-display.sh sync >/dev/null 2>&1 || true
                        fi
                    fi
                else
                    if [ "$LAST_STREAM_ACTIVE" = "true" ]; then
                        LAST_STREAM_ACTIVE=false
                        if [ -n "$ARBITER_BIN" ]; then
                            "$ARBITER_BIN" naa_stop >/dev/null 2>&1 || true
                        fi
                        if [ -x /usr/local/bin/fiio-sr11-display.sh ]; then
                            /usr/local/bin/fiio-sr11-display.sh sync >/dev/null 2>&1 || true
                        fi
                    fi
                fi
            else
                if [ -n "$LAST_CLIENT" ] || [ "$LAST_STREAM_ACTIVE" = "true" ]; then
                    LAST_CLIENT=""
                    LAST_STREAM_ACTIVE=false
                    rm -f "$STREAM_FILE" 2>/dev/null || true
                    if [ -n "$ARBITER_BIN" ]; then
                        "$ARBITER_BIN" naa_stop >/dev/null 2>&1 || true
                    fi
                    if [ -x /usr/local/bin/fiio-sr11-display.sh ]; then
                        /usr/local/bin/fiio-sr11-display.sh sync >/dev/null 2>&1 || true
                    fi
                fi
            fi
            sleep 3
        done
    ) >/dev/null 2>&1 &
    BEACON_PID=$!
    echo "$BEACON_PID" > "$PID_FILE"
    rmdir "$START_LOCK" 2>/dev/null || true

    # 6. Trigger Avahi Reload if available
    if [ -x /etc/init.d/S50avahi-daemon ]; then
        /etc/init.d/S50avahi-daemon reload >/dev/null 2>&1 || true
    fi

    # 7. Front Display Sync
    if [ -x /usr/local/bin/fiio-sr11-display.sh ]; then
        /usr/local/bin/fiio-sr11-display.sh sync >/dev/null 2>&1 || true
    fi

    echo "FiiO SR11 HQPlayer NAA Endpoint started successfully (PID: $BEACON_PID)."
}

stop_naa() {
    echo "Stopping FiiO SR11 HQPlayer NAA Engine..."
    killall -q naa-sr11d networkaudiod 2>/dev/null || true
    cleanup_mq_player_shim
    pkill -f "fiio-dac-detect.sh daemon" 2>/dev/null || true
    rm -f "$SHM_DIR/naa-sr11d.pid" 2>/dev/null || true
    rm -f "$STATE_FILE" "$STREAM_FILE"
    if [ -f "$PID_FILE" ]; then
        PID=$(cat "$PID_FILE" 2>/dev/null)
        if [ -n "$PID" ]; then
            kill "$PID" 2>/dev/null || true
            kill -9 "$PID" 2>/dev/null || true
        fi
        rm -f "$PID_FILE"
    fi

    # Restore network buffers to baseline
    restore_network_buffers

    # Restore Wi-Fi scanning interval
    if command -v wpa_cli >/dev/null 2>&1; then
        wpa_cli -p /var/run/wpa_supplicant -i wlan0 scan_interval 5 >/dev/null 2>&1 || true
        wpa_cli -p /var/run/wpa_supplicant -i wlan0 reconnect >/dev/null 2>&1 || true
    fi

    # Inform Audio Arbiter
    if [ -x /usr/local/bin/fiio-audio-arbiter.sh ]; then
        /usr/local/bin/fiio-audio-arbiter.sh naa_stop >/dev/null 2>&1 || true
    elif [ -x /usr/data/fiio/scripts/fiio-audio-arbiter.sh ]; then
        /usr/data/fiio/scripts/fiio-audio-arbiter.sh naa_stop >/dev/null 2>&1 || true
    fi

    if [ -x /usr/local/bin/fiio-sr11-display.sh ]; then
        /usr/local/bin/fiio-sr11-display.sh sync >/dev/null 2>&1 || true
    fi

    echo "HQPlayer NAA Engine stopped."
}

status_naa() {
    if (pgrep -f "naa-sr11d" >/dev/null 2>&1 || pgrep -x "naa-sr11d" >/dev/null 2>&1) && [ -f "$STATE_FILE" ]; then
        echo "active"
    else
        echo "inactive"
    fi
}

case "$1" in
    start)
        start_naa
        ;;
    stop)
        stop_naa
        ;;
    restart)
        stop_naa
        sleep 1
        start_naa
        ;;
    status)
        status_naa
        ;;
    *)
        echo "Usage: $0 {start|stop|restart|status}"
        exit 1
        ;;
esac

exit 0
