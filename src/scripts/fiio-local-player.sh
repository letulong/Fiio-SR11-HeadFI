#!/bin/sh
# =============================================================================
# FIIO SR11 ZENSTREAM — LOCAL USB AUDIO PLAYER (Zero-Python / ffmpeg + aplay)
# Provides real USB HDD playback, queue management, pause/resume/seek, and
# ALSA exclusivity arbitration on FiiO SR11 hardware without MPD/mpc.
# =============================================================================

STATE_DIR="${LOCAL_PLAYER_STATE_DIR:-/dev/shm/fiio_local_player}"
[ ! -d /dev/shm ] && [ -z "$LOCAL_PLAYER_STATE_DIR" ] && STATE_DIR="/tmp/fiio_local_player"

FFMPEG_BIN="${FFMPEG_BIN:-ffmpeg}"
APLAY_BIN="${APLAY_BIN:-aplay}"
SQLITE_BIN="${SQLITE_BIN:-sqlite3}"
[ ! -x /usr/bin/sqlite3 ] || [ "$SQLITE_BIN" != "sqlite3" ] || SQLITE_BIN="/usr/bin/sqlite3"
SYSCONFIG_DB="${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}"
DISPLAY_SH="${DISPLAY_SH:-/usr/local/bin/fiio-sr11-display.sh}"
NAA_BACKEND="${NAA_BACKEND:-/usr/local/bin/fiio-naa-backend.sh}"
SQ_BACKEND="${SQ_BACKEND:-/usr/local/bin/fiio-squeezelite-backend.sh}"
DAC_JSON="${CANONICAL_DAC_JSON:-/run/fiio/dac.json}"

QUEUE_FILE="$STATE_DIR/queue"
STATE_FILE="$STATE_DIR/state"
INDEX_FILE="$STATE_DIR/index"
CUR_FILE="$STATE_DIR/current_path"
START_FILE="$STATE_DIR/start_ts"
SEEK_FILE="$STATE_DIR/seek_sec"
WORKER_PID_FILE="$STATE_DIR/worker.pid"
PIPE_PID_FILE="$STATE_DIR/pipe.pid"
APLAY_PID_FILE="$STATE_DIR/aplay.pid"
FFMPEG_PID_FILE="$STATE_DIR/ffmpeg.pid"
GEN_FILE="$STATE_DIR/gen"
LOCK_DIR="$STATE_DIR/.cmd.lock"
LOG_FILE="$STATE_DIR/player.log"

mkdir -p "$STATE_DIR" 2>/dev/null || true

log_lp() {
    printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*" >> "$LOG_FILE" 2>/dev/null || true
    if [ -f "$LOG_FILE" ] && [ "$(wc -l < "$LOG_FILE" 2>/dev/null || echo 0)" -gt 200 ] 2>/dev/null; then
        tail -n 120 "$LOG_FILE" > "${LOG_FILE}.tmp" 2>/dev/null && mv -f "${LOG_FILE}.tmp" "$LOG_FILE" 2>/dev/null || true
    fi
}

bump_gen() {
    _g=$(cat "$GEN_FILE" 2>/dev/null | tr -dc '0-9')
    [ -z "$_g" ] && _g=0
    _g=$((_g + 1))
    echo "$_g" > "$GEN_FILE" 2>/dev/null || true
}

acquire_lock() {
    _lk_i=0
    while [ "$_lk_i" -lt 40 ]; do
        if mkdir "$LOCK_DIR" 2>/dev/null; then
            return 0
        fi
        usleep 25000 2>/dev/null || sleep 1
        _lk_i=$((_lk_i + 1))
    done
    rmdir "$LOCK_DIR" 2>/dev/null || true
    mkdir "$LOCK_DIR" 2>/dev/null || true
}

release_lock() {
    rmdir "$LOCK_DIR" 2>/dev/null || true
}

read_pid_file() {
    _pf="$1"
    [ -f "$_pf" ] || return 0
    _p=$(cat "$_pf" 2>/dev/null | tr -dc '0-9')
    rm -f "$_pf" 2>/dev/null || true
    if [ -n "$_p" ] && [ "$_p" -gt 1 ] 2>/dev/null && [ "$_p" != "$$" ]; then
        printf '%s\n' "$_p"
    fi
}

collect_state_pids() {
    # Find any worker/ffmpeg/aplay still holding our state dir or FIFOs (handles orphan/FIFO deadlocks)
    for _cm in /proc/[0-9]*/cmdline; do
        [ -r "$_cm" ] || continue
        _cp=${_cm#/proc/}; _cp=${_cp%%/*}
        [ "$_cp" = "$$" ] && continue
        _cmd=$(tr '\0' ' ' < "$_cm" 2>/dev/null)
        case "$_cmd" in
            *"$STATE_DIR"*)
                printf '%s\n' "$_cp"
                ;;
            *fiio-local-player.sh\ _worker*)
                [ -z "$LOCAL_PLAYER_STATE_DIR" ] && printf '%s\n' "$_cp"
                ;;
        esac
    done
}

stop_pipeline() {
    _pids=""
    for _pf in "$APLAY_PID_FILE" "$FFMPEG_PID_FILE" "$PIPE_PID_FILE"; do
        _p=$(read_pid_file "$_pf")
        [ -n "$_p" ] && _pids="$_pids $_p"
    done
    _alive=""
    for _p in $_pids; do
        if kill -0 "$_p" 2>/dev/null; then
            kill -TERM "$_p" 2>/dev/null || true
            _alive="$_alive $_p"
        fi
    done
    if [ -n "$_alive" ]; then
        _wi=0
        while [ "$_wi" -lt 8 ]; do
            _still=""
            for _p in $_alive; do
                kill -0 "$_p" 2>/dev/null && _still="$_still $_p"
            done
            [ -z "$_still" ] && break
            usleep 25000 2>/dev/null || sleep 1
            _wi=$((_wi + 1))
        done
        for _p in $_alive; do
            kill -KILL "$_p" 2>/dev/null || true
        done
    fi
    rm -f "$STATE_DIR"/pcm.*.fifo 2>/dev/null || true
}

stop_worker() {
    bump_gen
    _wp=$(read_pid_file "$WORKER_PID_FILE")
    if [ -n "$_wp" ] && kill -0 "$_wp" 2>/dev/null; then
        kill -TERM "$_wp" 2>/dev/null || true
    fi
    stop_pipeline
    _extra=$(collect_state_pids)
    if [ -n "$_extra" ]; then
        for _p in $_extra; do
            [ "$_p" != "$$" ] && kill -TERM "$_p" 2>/dev/null || true
        done
        usleep 30000 2>/dev/null || true
        for _p in $_extra; do
            [ "$_p" != "$$" ] && kill -KILL "$_p" 2>/dev/null || true
        done
    fi
    if [ -n "$_wp" ] && kill -0 "$_wp" 2>/dev/null; then
        kill -KILL "$_wp" 2>/dev/null || true
    fi
}

claim_audio_hardware() {
    # Fast-path: if no streaming daemon is running and audio_mode is already local, skip redundant daemon/DB work
    _need_stop=0
    if command -v pidof >/dev/null 2>&1; then
        pidof hqplayer_naa naa-sr11d squeezelite shairport-sync bluealsa-aplay minidlnad upmpdcli >/dev/null 2>&1 && _need_stop=1
    else
        _need_stop=1
    fi
    if [ "$_need_stop" -eq 1 ]; then
        [ -x "$NAA_BACKEND" ] && "$NAA_BACKEND" stop >/dev/null 2>&1 || true
        [ -x "$SQ_BACKEND" ] && "$SQ_BACKEND" stop >/dev/null 2>&1 || true
        killall -TERM shairport-sync squeezelite bluealsa-aplay 2>/dev/null || true
    fi
    if [ -n "$LOCAL_PLAYER_STATE_DIR" ]; then
        return 0
    fi
    _cur_am=$(cat /usr/data/fiio/audio_mode 2>/dev/null | tr -d '\r\n')
    if [ "$_cur_am" != "local" ] || [ "$_need_stop" -eq 1 ]; then
        for _af in /usr/data/fiio/audio_mode /tmp/audio_mode; do
            mkdir -p "$(dirname "$_af")" 2>/dev/null || true
            echo "local" > "$_af" 2>/dev/null || true
        done
        # Synchronize watchdog state markers to WORK_MODE=1 so watchdog does not fight local playback
        if [ -d /dev/shm/fiio ]; then
            echo "1" > /dev/shm/fiio/.watchdog_last_db_wm 2>/dev/null || true
            echo "local" > /dev/shm/fiio/.watchdog_last_am 2>/dev/null || true
        fi
        if [ -f "$SYSCONFIG_DB" ] && command -v "$SQLITE_BIN" >/dev/null 2>&1; then
            _cur_wm=$("$SQLITE_BIN" "$SYSCONFIG_DB" "SELECT WORK_MODE FROM SYSCONFIG WHERE ID = 1;" 2>/dev/null | tr -dc '0-9')
            [ "$_cur_wm" != "1" ] && "$SQLITE_BIN" "$SYSCONFIG_DB" "UPDATE SYSCONFIG SET WORK_MODE = 1 WHERE ID = 1;" 2>/dev/null || true
        fi
        if [ -x "$DISPLAY_SH" ]; then
            "$DISPLAY_SH" sync </dev/null >/dev/null 2>&1 &
        fi
    fi
}

resolve_alsa_pair() {
    # Outputs "<primary_dev>|<fallback_dev>|<out_dev_id>"
    _out_id="3"
    if [ -f "$SYSCONFIG_DB" ] && command -v "$SQLITE_BIN" >/dev/null 2>&1; then
        _v=$("$SQLITE_BIN" "$SYSCONFIG_DB" 'SELECT OUT_DEV FROM SYSCONFIG WHERE ID = 1;' 2>/dev/null | tr -dc '0-9')
        [ -n "$_v" ] && _out_id="$_v"
    fi
    _lp_cfg="${CONFIG_FILE:-}"
    [ -z "$_lp_cfg" ] && [ -s /usr/data/fiio/config/fiio_config.json ] && _lp_cfg="/usr/data/fiio/config/fiio_config.json"
    [ -z "$_lp_cfg" ] && _lp_cfg="/etc/fiio_config.json"
    if [ -r "$_lp_cfg" ]; then
        _cfg_out=$(grep -o '"out_dev"[[:space:]]*:[[:space:]]*"[^"]*"' "$_lp_cfg" 2>/dev/null | head -n1 | cut -d'"' -f4)
        case "$_cfg_out" in
            coax|opt|spdif) _out_id="4" ;;
            usb) _out_id="3" ;;
        esac
    fi
    if [ "$_out_id" = "1" ] || [ "$_out_id" = "2" ] || [ "$_out_id" = "4" ]; then
        echo "hw:0,4|plughw:0,4|$_out_id"
        return 0
    fi
    _card_id=""
    if [ -f "$DAC_JSON" ]; then
        _pres=$(grep -oE '"present"[[:space:]]*:[[:space:]]*(true|false)' "$DAC_JSON" 2>/dev/null | head -n1 | awk -F: '{gsub(/[ ,]/,"",$2); print $2}')
        if [ "$_pres" = "true" ]; then
            _card_id=$(grep -oE '"alsa_id"[[:space:]]*:[[:space:]]*"[^"]+"' "$DAC_JSON" 2>/dev/null | head -n1 | cut -d'"' -f4)
            _card_idx=$(grep -oE '"card_index"[[:space:]]*:[[:space:]]*[0-9]+' "$DAC_JSON" 2>/dev/null | head -n1 | tr -dc '0-9')
            if [ -n "$_card_id" ]; then
                echo "hw:CARD=${_card_id},DEV=0|plughw:CARD=${_card_id},DEV=0|3"
                return 0
            elif [ -n "$_card_idx" ]; then
                echo "hw:${_card_idx},0|plughw:${_card_idx},0|3"
                return 0
            fi
        fi
    fi
    if [ -f /proc/asound/cards ] && grep -qE '^ *[1-9][0-9]* \[' /proc/asound/cards 2>/dev/null; then
        _c=$(awk '/^ *[1-9][0-9]* \[/{print $1; exit}' /proc/asound/cards 2>/dev/null)
        [ -n "$_c" ] && { echo "hw:${_c},0|plughw:${_c},0|3"; return 0; }
    fi
    echo "hw:0,4|plughw:0,4|$_out_id"
}

play_single_track() {
    _track="$1"
    _seek="$2"
    _my_gen="$3"
    case "$_seek" in ''|*[!0-9]*) _seek=0 ;; esac

    _pair=$(resolve_alsa_pair)
    _hw_dev=$(printf '%s' "$_pair" | cut -d'|' -f1)
    _plug_dev=$(printf '%s' "$_pair" | cut -d'|' -f2)
    _out_id=$(printf '%s' "$_pair" | cut -d'|' -f3)

    _pcm_codec="pcm_s32le"
    _alsa_buf_us="80000"
    if [ -n "$_lp_cfg" ] && [ -r "$_lp_cfg" ]; then
        _rcfg=$(grep -o '"ram_cache"[[:space:]]*:[[:space:]]*"[^"]*"' "$_lp_cfg" 2>/dev/null | head -n1 | cut -d'"' -f4)
        case "$_rcfg" in
            8mb) _alsa_buf_us="160000" ;;
            2mb) _alsa_buf_us="40000" ;;
        esac
    fi
    if [ "$_out_id" = "1" ] || [ "$_out_id" = "2" ] || [ "$_out_id" = "4" ]; then
        # FiiO SR11 S/PDIF TX (hw:0,4) hardware accepts 16/24-bit max (rejects S32_LE)
        _pcm_codec="pcm_s24le"
        command -v amixer >/dev/null 2>&1 && amixer -c 0 cset numid=19 13 >/dev/null 2>&1 || true
    fi

    _ar_opt=""
    case "$_track" in
        *.dsf|*.DSF|*.dff|*.DFF|*.iso|*.ISO)
            if [ "$_out_id" = "1" ] || [ "$_out_id" = "2" ] || [ "$_out_id" = "4" ]; then
                _ar_opt="-ar 176400"
            else
                _hw_dev="$_plug_dev"
            fi
            ;;
        *)
            if [ "$_out_id" = "1" ] || [ "$_out_id" = "2" ] || [ "$_out_id" = "4" ]; then
                # Ingenic S/PDIF tops out at 192kHz
                _sr=""
                if [ -f "${DB_PATH:-/usr/data/fiio/db/song.db}" ] && command -v "$SQLITE_BIN" >/dev/null 2>&1; then
                    _esc=$(printf '%s' "$_track" | sed "s/'/''/g")
                    _sr=$("$SQLITE_BIN" "${DB_PATH:-/usr/data/fiio/db/song.db}" "SELECT SAMPLE_RATE FROM SONG WHERE PATH = '$_esc' LIMIT 1;" 2>/dev/null | tr -dc '0-9')
                fi
                [ -n "$_sr" ] && [ "$_sr" -gt 192000 ] 2>/dev/null && _ar_opt="-ar 192000"
            fi
            ;;
    esac

    _run_pipe() {
        _dev="$1"
        [ "$(cat "$GEN_FILE" 2>/dev/null)" = "$_my_gen" ] || return 143
        _fifo="$STATE_DIR/pcm.$$.fifo"
        rm -f "$_fifo" 2>/dev/null || true
        mkfifo "$_fifo" 2>/dev/null || return 1

        _ff_ss=""
        [ "$_seek" -gt 0 ] 2>/dev/null && _ff_ss="-ss $_seek"

        # Fast-open bit-perfect transport pipeline (-analyzeduration 0 -probesize 512k + ALSA DMA buffer)
        # shellcheck disable=SC2086
        "$FFMPEG_BIN" -v error -nostdin -analyzeduration 0 -probesize 512k $_ff_ss -vn -i "$_track" $_ar_opt -f wav -c:a "$_pcm_codec" -y "$_fifo" </dev/null >/dev/null 2>>"$LOG_FILE" &
        _fpid=$!
        echo "$_fpid" > "$FFMPEG_PID_FILE"

        _ap_cmd="$APLAY_BIN -D $_dev -B $_alsa_buf_us -q $_fifo"
        if command -v taskset >/dev/null 2>&1; then
            _ap_cmd="taskset -c 1 $_ap_cmd"
        elif [ -x /bin/busybox-mod ] && /bin/busybox-mod taskset 2 true >/dev/null 2>&1; then
            _ap_cmd="/bin/busybox-mod taskset 2 $_ap_cmd"
        fi
        # shellcheck disable=SC2086
        $_ap_cmd </dev/null >>"$LOG_FILE" 2>&1 &
        _apid=$!
        echo "$_apid" > "$APLAY_PID_FILE"
        command -v chrt >/dev/null 2>&1 && chrt -r -p 50 "$_apid" </dev/null >/dev/null 2>&1 || true
        command -v ionice >/dev/null 2>&1 && ionice -c 2 -n 0 -p "$_apid" </dev/null >/dev/null 2>&1 || true

        wait "$_apid" 2>/dev/null
        _arc=$?
        kill -TERM "$_fpid" 2>/dev/null || true
        wait "$_fpid" 2>/dev/null || true
        rm -f "$APLAY_PID_FILE" "$FFMPEG_PID_FILE" "$_fifo" 2>/dev/null || true
        return $_arc
    }

    _t0=$(date +%s)
    _run_pipe "$_hw_dev"
    _rc=$?
    _dt=$(($(date +%s) - _t0))

    # Retry via plughw ONLY if format was rejected while this exact worker generation is still active
    if [ "$_rc" -ne 0 ] && [ "$_rc" -lt 128 ] && [ "$_dt" -le 2 ] && [ "$_hw_dev" != "$_plug_dev" ]; then
        if [ "$(cat "$GEN_FILE" 2>/dev/null)" = "$_my_gen" ] && [ "$(cat "$STATE_FILE" 2>/dev/null)" = "playing" ]; then
            log_lp "hw dev $_hw_dev failed quickly (rc=$_rc), retrying $_plug_dev"
            _run_pipe "$_plug_dev"
            _rc=$?
        fi
    fi
    return $_rc
}

run_worker() {
    echo "$$" > "$WORKER_PID_FILE"
    trap 'stop_pipeline; rm -f "$WORKER_PID_FILE"; exit 0' TERM INT

    _my_gen=$(cat "$GEN_FILE" 2>/dev/null | tr -dc '0-9')
    [ -z "$_my_gen" ] && _my_gen=0
    _idx=$(cat "$INDEX_FILE" 2>/dev/null | tr -dc '0-9')
    [ -z "$_idx" ] && _idx=0
    _seek=$(cat "$SEEK_FILE" 2>/dev/null | tr -dc '0-9')
    [ -z "$_seek" ] && _seek=0

    while :; do
        [ "$(cat "$GEN_FILE" 2>/dev/null)" = "$_my_gen" ] || exit 0
        [ -f "$QUEUE_FILE" ] || break
        _line=$((_idx + 1))
        _track=$(sed -n "${_line}p" "$QUEUE_FILE" 2>/dev/null)
        [ -z "$_track" ] && break

        if [ ! -f "$_track" ]; then
            log_lp "Skipping missing file: $_track"
            _idx=$((_idx + 1))
            _seek=0
            echo "$_idx" > "$INDEX_FILE"
            echo "0" > "$SEEK_FILE"
            continue
        fi

        echo "$_idx" > "$INDEX_FILE"
        echo "$_seek" > "$SEEK_FILE"
        printf '%s\n' "$_track" > "$CUR_FILE"
        date +%s > "$START_FILE"
        echo "playing" > "$STATE_FILE"
        log_lp "Playing [$_idx] seek=${_seek}s: $_track"

        play_single_track "$_track" "$_seek" "$_my_gen"
        _prc=$?

        [ "$(cat "$GEN_FILE" 2>/dev/null)" = "$_my_gen" ] || exit 0
        _cur_st=$(cat "$STATE_FILE" 2>/dev/null)
        [ "$_cur_st" = "playing" ] || break
        if [ "$_prc" -ne 0 ]; then
            log_lp "Track playback exited rc=$_prc — advancing"
        fi
        _idx=$((_idx + 1))
        _seek=0
        echo "$_idx" > "$INDEX_FILE"
        echo "0" > "$SEEK_FILE"
    done

    if [ "$(cat "$GEN_FILE" 2>/dev/null)" = "$_my_gen" ] && [ "$(cat "$STATE_FILE" 2>/dev/null)" = "playing" ]; then
        echo "idle" > "$STATE_FILE"
        rm -f "$CUR_FILE" 2>/dev/null || true
    fi
    rm -f "$WORKER_PID_FILE" 2>/dev/null || true
}

start_from_state() {
    claim_audio_hardware
    date +%s > "$START_FILE"
    echo "playing" > "$STATE_FILE"
    nohup sh "$0" _worker </dev/null >/dev/null 2>&1 &
    # Wait briefly until worker registers its PID (max ~120ms)
    _w=0
    while [ ! -f "$WORKER_PID_FILE" ] && [ "$_w" -lt 8 ]; do
        usleep 15000 2>/dev/null || sleep 1
        _w=$((_w + 1))
    done
}

compute_position_sec() {
    _st=$(cat "$STATE_FILE" 2>/dev/null)
    _sk=$(cat "$SEEK_FILE" 2>/dev/null | tr -dc '0-9')
    [ -z "$_sk" ] && _sk=0
    if [ "$_st" = "playing" ] && [ -f "$START_FILE" ]; then
        _st0=$(cat "$START_FILE" 2>/dev/null | tr -dc '0-9')
        _now=$(date +%s)
        if [ -n "$_st0" ] && [ "$_now" -ge "$_st0" ] 2>/dev/null; then
            echo $((_sk + _now - _st0))
            return 0
        fi
    fi
    echo "$_sk"
}

CMD="$1"
case "$CMD" in
    _worker)
        run_worker
        ;;
    play_file)
        _path="$2"
        _seek="${3:-0}"
        [ -n "$_path" ] && [ -f "$_path" ] || { echo "Missing audio file" >&2; exit 1; }
        acquire_lock
        echo "stopping" > "$STATE_FILE"
        stop_worker
        printf '%s\n' "$_path" > "$QUEUE_FILE"
        echo "0" > "$INDEX_FILE"
        echo "$_seek" > "$SEEK_FILE"
        printf '%s\n' "$_path" > "$CUR_FILE"
        start_from_state
        release_lock
        ;;
    play_queue)
        _qsrc="$2"
        _start_idx="${3:-0}"
        case "$_start_idx" in ''|*[!0-9]*) _start_idx=0 ;; esac
        [ -n "$_qsrc" ] && [ -s "$_qsrc" ] || { echo "Empty queue" >&2; exit 1; }
        acquire_lock
        echo "stopping" > "$STATE_FILE"
        stop_worker
        cp -f "$_qsrc" "$QUEUE_FILE" 2>/dev/null || { release_lock; exit 1; }
        echo "$_start_idx" > "$INDEX_FILE"
        echo "0" > "$SEEK_FILE"
        _first=$(sed -n "$((_start_idx + 1))p" "$QUEUE_FILE" 2>/dev/null)
        printf '%s\n' "$_first" > "$CUR_FILE"
        start_from_state
        release_lock
        ;;
    pause)
        acquire_lock
        if [ "$(cat "$STATE_FILE" 2>/dev/null)" = "playing" ]; then
            _pos=$(compute_position_sec)
            echo "$_pos" > "$SEEK_FILE"
            echo "paused" > "$STATE_FILE"
            stop_worker
            log_lp "Paused at ${_pos}s"
        fi
        release_lock
        ;;
    resume|play)
        acquire_lock
        _st=$(cat "$STATE_FILE" 2>/dev/null)
        if [ "$_st" != "playing" ] && [ -s "$QUEUE_FILE" ]; then
            stop_worker
            start_from_state
        fi
        release_lock
        ;;
    toggle)
        _st=$(cat "$STATE_FILE" 2>/dev/null)
        if [ "$_st" = "playing" ]; then
            exec "$0" pause
        elif [ -s "$QUEUE_FILE" ]; then
            exec "$0" resume
        fi
        ;;
    next)
        [ -s "$QUEUE_FILE" ] || exit 1
        acquire_lock
        _tot=$(wc -l < "$QUEUE_FILE" 2>/dev/null | tr -dc '0-9')
        _idx=$(cat "$INDEX_FILE" 2>/dev/null | tr -dc '0-9')
        [ -z "$_idx" ] && _idx=0
        _next=$((_idx + 1))
        if [ -n "$_tot" ] && [ "$_next" -lt "$_tot" ] 2>/dev/null; then
            echo "stopping" > "$STATE_FILE"
            stop_worker
            echo "$_next" > "$INDEX_FILE"
            echo "0" > "$SEEK_FILE"
            _nxt=$(sed -n "$((_next + 1))p" "$QUEUE_FILE" 2>/dev/null)
            printf '%s\n' "$_nxt" > "$CUR_FILE"
            start_from_state
            release_lock
        else
            release_lock
            exec "$0" stop
        fi
        ;;
    prev)
        [ -s "$QUEUE_FILE" ] || exit 1
        acquire_lock
        _idx=$(cat "$INDEX_FILE" 2>/dev/null | tr -dc '0-9')
        [ -z "$_idx" ] && _idx=0
        _pos=$(compute_position_sec)
        if [ "${_pos:-0}" -le 4 ] && [ "$_idx" -gt 0 ] 2>/dev/null; then
            _idx=$((_idx - 1))
        fi
        echo "stopping" > "$STATE_FILE"
        stop_worker
        echo "$_idx" > "$INDEX_FILE"
        echo "0" > "$SEEK_FILE"
        _prv=$(sed -n "$((_idx + 1))p" "$QUEUE_FILE" 2>/dev/null)
        printf '%s\n' "$_prv" > "$CUR_FILE"
        start_from_state
        release_lock
        ;;
    seek)
        [ -s "$QUEUE_FILE" ] || exit 1
        acquire_lock
        _sec="${2:-0}"
        case "$_sec" in ''|*[!0-9]*) _sec=0 ;; esac
        echo "$_sec" > "$SEEK_FILE"
        if [ "$(cat "$STATE_FILE" 2>/dev/null)" = "playing" ]; then
            echo "stopping" > "$STATE_FILE"
            stop_worker
            start_from_state
        fi
        release_lock
        ;;
    stop)
        acquire_lock
        echo "idle" > "$STATE_FILE"
        stop_worker
        rm -f "$CUR_FILE" "$START_FILE" "$SEEK_FILE" 2>/dev/null || true
        release_lock
        ;;
    status)
        _st=$(cat "$STATE_FILE" 2>/dev/null)
        [ -z "$_st" ] && _st="idle"
        # Guard stale worker crash
        if [ "$_st" = "playing" ] && [ -f "$WORKER_PID_FILE" ]; then
            _wp=$(cat "$WORKER_PID_FILE" 2>/dev/null | tr -dc '0-9')
            if [ -n "$_wp" ] && ! kill -0 "$_wp" 2>/dev/null; then
                _st="idle"
                echo "idle" > "$STATE_FILE"
            fi
        fi
        _cur=$(cat "$CUR_FILE" 2>/dev/null)
        _pos=$(compute_position_sec)
        _idx=$(cat "$INDEX_FILE" 2>/dev/null | tr -dc '0-9')
        _tot=0
        [ -f "$QUEUE_FILE" ] && _tot=$(wc -l < "$QUEUE_FILE" 2>/dev/null | tr -dc '0-9')
        printf '%s|%s|%s|%s|%s\n' "$_st" "$_cur" "${_pos:-0}" "${_idx:-0}" "${_tot:-0}"
        ;;
    *)
        echo "Usage: $0 {play_file <path>|play_queue <file> [idx]|pause|resume|toggle|next|prev|seek <sec>|stop|status}" >&2
        exit 1
        ;;
esac
