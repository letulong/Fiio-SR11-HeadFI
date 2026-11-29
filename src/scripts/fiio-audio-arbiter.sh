#!/bin/sh
# =============================================================================
# FIIO SR11 ZENSTREAM - INTELLIGENT AUDIOPHILE AUDIO ARBITER
# Manages exclusive DAC access across MPD, AirPlay 2, Spotify Connect, Roon
# =============================================================================
STATUS_FILE="${STATUS_FILE:-/dev/shm/fiio_active_stream.json}"
STATE_BACKUP="${STATE_BACKUP:-/dev/shm/fiio_mpd_state_before_stream}"
SYSCONFIG_DB="${SYSCONFIG_DB:-/usr/data/fiio/db/sysconfig.db}"
EVENT="$1"

json_escape() {
    printf '%s' "$1" | tr '\r\n' '  ' | sed 's/\\/\\\\/g; s/"/\\"/g'
}

sync_display() {
    if [ -x /usr/local/bin/fiio-sr11-display.sh ]; then
        /usr/local/bin/fiio-sr11-display.sh sync 2>/dev/null || true
    elif [ -x /usr/data/fiio/scripts/fiio-sr11-display.sh ]; then
        /usr/data/fiio/scripts/fiio-sr11-display.sh sync 2>/dev/null || true
    fi
}

set_audio_mode_file() {
    local target_mode="$1"
    local am_file="${AUDIO_MODE_FILE:-/usr/data/fiio/audio_mode}"
    [ -z "$AUDIO_MODE_FILE" ] && [ ! -d /usr/data/fiio ] && am_file="/tmp/audio_mode"
    mkdir -p "$(dirname "$am_file")" 2>/dev/null || true
    if [ "$(cat "$am_file" 2>/dev/null | tr -d '\r\n')" != "$target_mode" ]; then
        echo "$target_mode" > "$am_file" 2>/dev/null || true
        echo "[ARBITER] audio_mode -> $target_mode" > /dev/kmsg 2>/dev/null || true
    fi
}

clean_status() {
    local prev_state=""
    if [ -f "$STATE_BACKUP" ]; then
        prev_state=$(cat "$STATE_BACKUP" 2>/dev/null || true)
    elif [ -f /tmp/fiio_mpd_state_before_stream ]; then
        prev_state=$(cat /tmp/fiio_mpd_state_before_stream 2>/dev/null || true)
    fi

    # If cannot rm due to directory sticky bit permissions across different users, overwrite with active: false
    if [ -e "$STATUS_FILE" ] && [ ! -L "$STATUS_FILE" ]; then
        echo '{"active": false}' > "$STATUS_FILE" 2>/dev/null || true
        chmod 666 "$STATUS_FILE" 2>/dev/null || true
    fi
    rm -f "$STATUS_FILE" 2>/dev/null || true
    if [ -L /tmp/fiio_active_stream.json ]; then
        rm -f /tmp/fiio_active_stream.json 2>/dev/null || true
    elif [ -e /tmp/fiio_active_stream.json ]; then
        echo '{"active": false}' > /tmp/fiio_active_stream.json 2>/dev/null || true
        chmod 666 /tmp/fiio_active_stream.json 2>/dev/null || true
        rm -f /tmp/fiio_active_stream.json 2>/dev/null || true
    fi
    rm -f "$STATE_BACKUP" /tmp/fiio_mpd_state_before_stream 2>/dev/null || true

    # Only restore playback if MPD was actively playing before stream takeover
    if [ "$prev_state" = "playing" ] && command -v mpc >/dev/null 2>&1; then
        sleep 0.5
        mpc play >/dev/null 2>&1 || true
    fi

    # Sync FiiO SR11 front display
    sync_display
}

write_status() {
    local service
    local name
    local format
    local source
    service=$(json_escape "$1")
    name=$(json_escape "$2")
    format=$(json_escape "$3")
    source=$(json_escape "$4")
    
    # Gracefully stop local player or pause MPD to release ALSA DAC
    for _lp in /usr/local/bin/fiio-local-player.sh /usr/data/fiio/scripts/fiio-local-player.sh; do
        if [ -x "$_lp" ]; then
            "$_lp" pause >/dev/null 2>&1 || true
            break
        fi
    done
    if mpc status 2>/dev/null | grep -q "\[playing\]"; then
        echo "playing" > "$STATE_BACKUP"
        mpc pause >/dev/null 2>&1 || true
    fi
    
    cat <<EOF > "$STATUS_FILE"
{
  "active": true,
  "service": "$service",
  "display_name": "$name",
  "format": "$format",
  "source": "$source",
  "timestamp": $(date +%s)
}
EOF
    chmod 666 "$STATUS_FILE" 2>/dev/null || true
    ln -sf "$STATUS_FILE" /tmp/fiio_active_stream.json 2>/dev/null || true

    # Sync FiiO SR11 front display
    sync_display
}

# 1. Handle Shairport-Sync (AirPlay) Events
#
# AirPlay session-aware mode arbitration (2026-11-15 audit): the macOS sound
# picker selects AirPlay OUTSIDE the web UI, so nothing used to update
# audio_mode — the stale "naa" file plus a live naa-sr11d then made the whole
# stack report NAA again (owner report "chuyển airplay nó về lại NAA"), and
# the two engines fought over the USB DAC (non-quiet noise floor).
# On session start the AirPlay receiver takes exclusive ownership:
#   audio_mode=airplay + DB WORK_MODE=5 + NAA backend stopped.
# On session end the mode STAYS airplay — never resurrect NAA automatically
# (2026-11-08 law); the owner returns to NAA via the web UI or HQPlayer.
if [ "$EVENT" = "airplay_start" ]; then
    write_status "airplay" "Apple AirPlay 2" "Apple Lossless ALAC (44.1 kHz / 16-bit)" "Apple Device AirPlay Stream"

    set_audio_mode_file "airplay"

    sqlite_bin="sqlite3"
    [ -x /usr/data/bin/sqlite3 ] && sqlite_bin="/usr/data/bin/sqlite3"
    if [ -f "$SYSCONFIG_DB" ] && command -v "$sqlite_bin" >/dev/null 2>&1; then
        "$sqlite_bin" "$SYSCONFIG_DB" "UPDATE SYSCONFIG SET WORK_MODE = 5 WHERE ID = 1;" >/dev/null 2>&1 || true
    fi

    # Exclusive DAC access: a live NAA engine must go when AirPlay takes over.
    if pidof naa-sr11d >/dev/null 2>&1; then
        if [ -x /usr/local/bin/fiio-naa-backend.sh ]; then
            /usr/local/bin/fiio-naa-backend.sh stop >/dev/null 2>&1 || true
        elif [ -x /usr/data/fiio/scripts/fiio-naa-backend.sh ]; then
            /usr/data/fiio/scripts/fiio-naa-backend.sh stop >/dev/null 2>&1 || true
        fi
        echo "[ARBITER] NAA backend stopped — AirPlay owns the DAC" > /dev/kmsg 2>/dev/null || true
    fi
    exit 0
fi

if [ "$EVENT" = "airplay_stop" ]; then
    clean_status
    exit 0
fi

# 2. Handle Librespot (Spotify Connect) Events
if [ -n "$PLAYER_EVENT" ]; then
    case "$PLAYER_EVENT" in
        sink)
            if [ "$SINK_STATUS" = "running" ]; then
                write_status "spotify" "Spotify Connect" "Spotify Connect (320 kbps Vorbis)" "Spotify Application Stream"
            elif [ "$SINK_STATUS" = "closed" ]; then
                clean_status
            fi
            ;;
        playing|start)
            write_status "spotify" "Spotify Connect" "Spotify Connect (320 kbps Vorbis)" "Spotify Application Stream"
            ;;
        stopped|stop)
            clean_status
            ;;
    esac
    exit 0
fi

# 3. Handle Bluetooth A2DP Sink Events
if [ "$EVENT" = "bluetooth_start" ] || [ "$EVENT" = "bt_start" ]; then
    BT_NAME="${2:-Thiết Bị Bluetooth}"
    BT_TITLE="${3:-Bluetooth Audio Stream}"
    write_status "bluetooth" "$BT_TITLE" "Bluetooth A2DP (Lossy SBC/AAC)" "$BT_NAME"
    exit 0
fi

if [ "$EVENT" = "bluetooth_stop" ] || [ "$EVENT" = "bt_stop" ]; then
    clean_status
    exit 0
fi

# 4. Direct CLI invocations (e.g. testing or manual control)
case "$EVENT" in
    naa_idle)
        # Endpoint started/ready without active audio playback: end any stale
        # AirPlay takeover, clear active stream flag, and persist audio_mode=naa.
        if grep -q '"service"[[:space:]]*:[[:space:]]*"airplay"' "$STATUS_FILE" 2>/dev/null; then
            pidof shairport-sync >/dev/null 2>&1 && killall shairport-sync 2>/dev/null || true
            echo "[ARBITER] AirPlay session ended — NAA endpoint ready" > /dev/kmsg 2>/dev/null || true
        fi
        clean_status
        set_audio_mode_file "naa"
        ;;
    naa_start|hqp_start)
        HQP_SRC="${2:-HQPlayer Host}"

        # Owner-level switch back to NAA (web UI or HQPlayer activity): if an
        # AirPlay session is still holding the DAC, end it BEFORE writing the
        # new status — the watchdog respawns the idle receiver in ~5s.
        if grep -q '"service"[[:space:]]*:[[:space:]]*"airplay"' "$STATUS_FILE" 2>/dev/null; then
            pidof shairport-sync >/dev/null 2>&1 && killall shairport-sync 2>/dev/null || true
            echo "[ARBITER] AirPlay session ended — NAA takes the DAC" > /dev/kmsg 2>/dev/null || true
        fi

        write_status "naa" "HQPlayer NAA Stream" "Direct ALSA Bit-Perfect (DSD/PCM)" "$HQP_SRC"
        set_audio_mode_file "naa"

        sqlite_bin="sqlite3"
        [ -x /usr/data/bin/sqlite3 ] && sqlite_bin="/usr/data/bin/sqlite3"
        if [ -f "$SYSCONFIG_DB" ] && command -v "$sqlite_bin" >/dev/null 2>&1; then
            _cur_wm=$("$sqlite_bin" "$SYSCONFIG_DB" "SELECT WORK_MODE FROM SYSCONFIG WHERE ID = 1;" 2>/dev/null | tr -d '\r\n')
            if [ "$_cur_wm" = "5" ]; then
                "$sqlite_bin" "$SYSCONFIG_DB" "UPDATE SYSCONFIG SET WORK_MODE = 11 WHERE ID = 1;" >/dev/null 2>&1 || true
            fi
        fi
        ;;
    naa_stop|hqp_stop)
        clean_status
        ;;
    squeezelite_start|squeeze_start|lms_start)
        LMS_SRC="${2:-Logitech Media Server}"
        write_status "squeezelite" "Squeezelite LMS Stream" "Direct ALSA Bit-Perfect (FLAC/DSD/PCM)" "$LMS_SRC"
        ;;
    squeezelite_stop|squeeze_stop|lms_stop)
        clean_status
        ;;
    spotify_start)
        write_status "spotify" "Spotify Connect" "Spotify Connect (320 kbps Vorbis)" "Spotify Application Stream"
        ;;
    spotify_stop)
        clean_status
        ;;
    clear|stop)
        clean_status
        ;;
esac

exit 0
