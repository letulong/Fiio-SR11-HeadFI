#!/bin/sh

# FiiO SR11 / ZenStream Audiophile Management API (CGI)

if ! command -v stat >/dev/null 2>&1 && [ -x /bin/busybox-mod ]; then
    stat() { /bin/busybox-mod stat "$@"; }
fi

# Source platform & ALSA capability abstraction layer
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$SCRIPT_DIR/../../scripts/fiio-platform.sh" ]; then
    . "$SCRIPT_DIR/../../scripts/fiio-platform.sh"
elif [ -f "/usr/local/bin/fiio-platform.sh" ]; then
    . "/usr/local/bin/fiio-platform.sh"
elif [ -f "/usr/data/fiio/scripts/fiio-platform.sh" ]; then
    . "/usr/data/fiio/scripts/fiio-platform.sh"
elif [ -f "/usr/data/fiio/fiio-platform.sh" ]; then
    . "/usr/data/fiio/fiio-platform.sh"
fi

# Locate configuration schema validator and apply daemon
if [ -z "$CONFIG_VALIDATOR" ]; then
    if [ -f "$SCRIPT_DIR/../../scripts/fiio-config-validator.py" ]; then
        CONFIG_VALIDATOR="$SCRIPT_DIR/../../scripts/fiio-config-validator.py"
    elif [ -f "/usr/local/bin/fiio-config-validator.py" ]; then
        CONFIG_VALIDATOR="/usr/local/bin/fiio-config-validator.py"
    elif [ -f "/usr/data/fiio/scripts/fiio-config-validator.py" ]; then
        CONFIG_VALIDATOR="/usr/data/fiio/scripts/fiio-config-validator.py"
    fi
fi

if [ -z "$APPLY_CONFIG_BIN" ]; then
    if [ -f "$SCRIPT_DIR/../../scripts/fiio-apply-config.sh" ]; then
        APPLY_CONFIG_BIN="$SCRIPT_DIR/../../scripts/fiio-apply-config.sh"
    elif [ -x "/usr/local/bin/fiio-apply-config.sh" ]; then
        APPLY_CONFIG_BIN="/usr/local/bin/fiio-apply-config.sh"
    elif [ -x "/root/fiio-apply-config.sh" ]; then
        APPLY_CONFIG_BIN="/root/fiio-apply-config.sh"
    elif [ -x "/usr/data/fiio/scripts/fiio-apply-config.sh" ]; then
        APPLY_CONFIG_BIN="/usr/data/fiio/scripts/fiio-apply-config.sh"
    fi
fi

if [ -z "$LOCAL_PLAYER" ]; then
    if [ -x "$SCRIPT_DIR/../../scripts/fiio-local-player.sh" ]; then
        LOCAL_PLAYER="$SCRIPT_DIR/../../scripts/fiio-local-player.sh"
    elif [ -x "/usr/local/bin/fiio-local-player.sh" ]; then
        LOCAL_PLAYER="/usr/local/bin/fiio-local-player.sh"
    elif [ -x "/usr/data/fiio/scripts/fiio-local-player.sh" ]; then
        LOCAL_PLAYER="/usr/data/fiio/scripts/fiio-local-player.sh"
    fi
fi

CONFIG_FILE="${CONFIG_FILE:-/etc/fiio_config.json}"
# live config preference (2026-11-15): the persistent owner config wins over
# the factory /etc copy when it exists
[ -s /usr/data/fiio/config/fiio_config.json ] && CONFIG_FILE=/usr/data/fiio/config/fiio_config.json
PY_BIN=""
_PY_CHECKED=0
detect_py_bin() {
    [ "$_PY_CHECKED" -eq 1 ] && return 0
    _PY_CHECKED=1
    if command -v python3 >/dev/null 2>&1 && python3 --version >/dev/null 2>&1; then
        PY_BIN="python3"
    elif command -v python >/dev/null 2>&1 && python --version >/dev/null 2>&1; then
        PY_BIN="python"
    fi
}


# Same-Origin Policy enforcement (No wildcard CORS)
REQ_ORIGIN="$HTTP_ORIGIN"
if [ -n "$REQ_ORIGIN" ]; then
    ORIGIN_HOST=$(echo "$REQ_ORIGIN" | sed -E 's|^https?://([^/:]+).*|\1|')
    CURR_HOST=$(echo "${HTTP_HOST:-$SERVER_NAME}" | cut -d: -f1)
    # Strictly validate Origin against current host or server IP; disallow arbitrary localhost origins (M9)
    if [ "$ORIGIN_HOST" = "$CURR_HOST" ] || ([ -n "$SERVER_ADDR" ] && [ "$ORIGIN_HOST" = "$SERVER_ADDR" ]) || ([ "$CURR_HOST" = "localhost" ] && [ "$ORIGIN_HOST" = "localhost" ]); then
        echo "Access-Control-Allow-Origin: $REQ_ORIGIN"
        echo "Access-Control-Allow-Credentials: true"
        echo "Access-Control-Allow-Headers: X-Requested-With, Content-Type, Accept"
        echo "Access-Control-Allow-Methods: GET, POST, OPTIONS"
    fi
fi

if [ "$REQUEST_METHOD" = "OPTIONS" ]; then
    echo "Content-Type: text/plain"
    echo ""
    exit 0
fi

QS="$QUERY_STRING"

# Merge the POST body into the query string: busybox httpd keeps them separate,
# so params sent in a POST body (auth key, wifi credentials, PIN) would never
# reach get_param(). Read once here; wifi_connect below reuses $POST_BODY.
POST_BODY=""
if [ "$REQUEST_METHOD" = "POST" ] && [ -n "$CONTENT_LENGTH" ] && [ "$CONTENT_LENGTH" -gt 0 ] 2>/dev/null; then
    POST_BODY=$(head -c "$CONTENT_LENGTH" 2>/dev/null || cat)
    case "$POST_BODY" in
        "{"*) ;;
        *) [ -n "$POST_BODY" ] && QS="${QS:+$QS&}$POST_BODY" ;;
    esac
fi

# Disallow test mocks in production CGI environment
if [ -n "$GATEWAY_INTERFACE" ] || [ -n "$SERVER_SOFTWARE" ]; then
    unset NAA_MOCK_SUCCESS SQUEEZE_MOCK_SUCCESS
fi

# Fast POSIX query param extraction (zero subshells when plain ASCII; URL decode only on % or +)
get_param() {
    _gp_raw=""
    _gp_old_ifs="$IFS"
    IFS='&'
    for _gp_kv in $QS; do
        case "$_gp_kv" in
            "$1"=*) _gp_raw="${_gp_kv#*=}"; break ;;
        esac
    done
    IFS="$_gp_old_ifs"
    [ -n "$_gp_raw" ] || return 0
    case "$_gp_raw" in
        *%*|*+*)
            if command -v perl >/dev/null 2>&1; then
                printf '%s\n' "$_gp_raw" | perl -pe 's/\+/ /g; s/%([0-9a-fA-F]{2})/chr(hex($1))/eg' 2>/dev/null
            elif command -v busybox-mod >/dev/null 2>&1; then
                busybox-mod httpd -d "$_gp_raw" 2>/dev/null || printf '%b' "$(printf '%s' "$_gp_raw" | sed 's/\\/\\\\/g; s/+/ /g; s/%\([0-9a-fA-F]\{2\}\)/\\x\1/g')" 2>/dev/null
            else
                printf '%b' "$(printf '%s' "$_gp_raw" | sed 's/\\/\\\\/g; s/+/ /g; s/%\([0-9a-fA-F]\{2\}\)/\\x\1/g')" 2>/dev/null || printf '%s' "$_gp_raw"
            fi
            ;;
        *)
            printf '%s' "$_gp_raw"
            ;;
    esac
}

# Language-aware status/error message helper (defaults to English for international UI)
msg_l() {
    if [ -z "${LANG_REQ:-}" ]; then
        LANG_REQ=$(get_param "lang")
        [ -z "$LANG_REQ" ] && LANG_REQ="en"
    fi
    case "$LANG_REQ" in
        vi|VI|vn|VN) printf '%s' "$2" ;;
        *) printf '%s' "$1" ;;
    esac
}

# Engine-truth work-mode resolution shared by status / player_status /
# get_work_mode: vendor DB row corrected by the actually-running engine.
# Prints "<id> <key>".
resolve_work_mode() {
    _wm=5
    _db="${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}"
    if [ -f "$_db" ] && command -v sqlite3 >/dev/null 2>&1; then
        _v=$(sqlite3 "$_db" 'SELECT WORK_MODE FROM SYSCONFIG WHERE ID=1;' 2>/dev/null)
        [ -n "$_v" ] && _wm="$_v"
    fi
    _am=""
    for _af in /usr/data/fiio/audio_mode /tmp/audio_mode; do
        if [ -f "$_af" ]; then
            _am=$(tr -d '\r\n' < "$_af" 2>/dev/null)
            [ -n "$_am" ] && break
        fi
    done
    if [ "$_am" = "naa" ] && pidof naa-sr11d >/dev/null 2>&1; then _wm=8; fi
    if [ "$_am" = "squeezelite" ] && pidof squeezelite >/dev/null 2>&1; then _wm=9; fi
    if [ "$_wm" = "1" ] && [ "$_am" = "airplay" ] && pidof shairport-sync >/dev/null 2>&1; then _wm=5; fi
    case "$_wm" in
        1) echo "1 local";;
        2) echo "2 bt";;
        4) echo "4 dlna";;
        5) echo "5 airplay";;
        6) echo "6 roon";;
        8) echo "8 naa";;
        9) echo "9 squeezelite";;
        11) echo "11 mix";;
        *) echo "5 airplay";;
    esac
}

# Make arbitrary device-reported strings safe inside JSON string literals
# (a USB label like LABEL="MUSIK-750G" otherwise breaks the whole document)
json_escape() {
    printf '%s' "$1" | tr -d '\r\n\t' | sed 's/\\/\\\\/g; s/"/\\"/g'
}

# Genuine station IP on wlan0 — hotspot leftovers (10.0.0.10 primary and the
# 192.168.237.1 factory alias on wlan0:1) are not client addresses.
get_wlan_client_ip() {
    _ip_out=$(ip -4 addr show wlan0 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 \
      | grep -vE "^(10\.0\.0\.10|192\.168\.237\.1|127\.0\.0\.1)$" | head -n1)
    [ -n "$_ip_out" ] || _ip_out=$(ifconfig wlan0 2>/dev/null | awk '/inet addr:/{print $2}' | cut -d: -f2 \
      | grep -vE "^(10\.0\.0\.10|192\.168\.237\.1|127\.0\.0\.1)$" | head -n1)
    printf '%s' "$_ip_out"
}

# Safe privilege escalation wrapper: fail-closed in production if unprivileged (M10)
run_privileged() {
    if [ "$(id -u 2>/dev/null)" = "0" ]; then
        "$@"
    elif [ -n "$TEST_DIR" ] || [ -z "$GATEWAY_INTERFACE" ]; then
        # Allow unit/integration test harness to execute mocks directly
        "$@"
    elif command -v sudo >/dev/null 2>&1; then
        sudo -n "$@" 2>/dev/null
    else
        return 1
    fi
}

ACTION=$(get_param "action")

# Path confinement: ensures target path is strictly within approved audio/storage directories
is_safe_audio_path() {
    _p="$1"
    [ -z "$_p" ] && return 1
    case "$_p" in
        *..*|*/..|../*) return 1 ;;
    esac
    case "$_p" in
        /media/*|/tmp/udisk*|/var/lib/mpd/music*)
            return 0
            ;;
        *)
            return 1
            ;;
    esac
}

# Resolve symlinks inside audio paths and fail closed if target escapes allowlist
resolve_safe_audio_path() {
    _raw="$1"
    is_safe_audio_path "$_raw" || return 1
    _real=$(readlink -f "$_raw" 2>/dev/null)
    if [ -n "$_real" ]; then
        is_safe_audio_path "$_real" || return 1
        printf '%s' "$_real"
        return 0
    elif [ ! -L "$_raw" ]; then
        printf '%s' "$_raw"
        return 0
    fi
    return 1
}

# Enforce POST and CSRF validation for state-changing administrative endpoints
is_mutating_action() {
    case "$1" in
        reboot|poweroff|shutdown|restart_audio|eject_usb|save_settings|save_fiio_config|set_work_mode|audio_settings|wifi_connect|wifi_disconnect|wifi_reconnect|hotspot_start|hotspot_stop|set_output|set_hdmi_mode|pure_audio|set_pure_audio|toggle_service|service_profile|clear_stream|restore_config|vacuum_db|rescan_library|rescan|play_control|player_cmd|play_track|play_album|play_artist|play_folder|play_radio|favorite_toggle|pair_begin|pair)
            return 0
            ;;
        sleep_timer)
            _cmd=$(get_param "cmd")
            if [ "$_cmd" = "set" ] || [ "$_cmd" = "cancel" ]; then
                return 0
            fi
            return 1
            ;;
        *)
            return 1
            ;;
    esac
}

is_same_origin_host() {
    _cand="$1"
    [ -z "$_cand" ] && return 1
    _curr=$(echo "${HTTP_HOST:-$SERVER_NAME}" | cut -d: -f1)
    if [ -n "$_curr" ] && [ "$_cand" = "$_curr" ]; then
        return 0
    fi
    if [ -n "$SERVER_ADDR" ] && [ "$_cand" = "$SERVER_ADDR" ]; then
        return 0
    fi
    if [ "$_curr" = "localhost" ] && [ "$_cand" = "localhost" ]; then
        return 0
    fi
    return 1
}

if is_mutating_action "$ACTION"; then
    if [ "$REQUEST_METHOD" != "POST" ]; then
        echo "Status: 405 Method Not Allowed"
        echo "Content-Type: application/json"
        echo ""
        echo '{"status": "error", "message": "Method Not Allowed: Action requires POST"}'
        exit 0
    fi

    # Verify CSRF: Require exact custom header or strictly validated same-origin
    CSRF_OK=0
    if [ "$HTTP_X_REQUESTED_WITH" = "ZenStream" ]; then
        CSRF_OK=1
    elif [ -n "$HTTP_ORIGIN" ]; then
        O_HOST=$(echo "$HTTP_ORIGIN" | sed -E 's|^https?://([^/:]+).*|\1|')
        if is_same_origin_host "$O_HOST"; then
            CSRF_OK=1
        fi
    elif [ -n "$HTTP_REFERER" ]; then
        R_HOST=$(echo "$HTTP_REFERER" | sed -E 's|^https?://([^/:]+).*|\1|')
        if is_same_origin_host "$R_HOST"; then
            CSRF_OK=1
        fi
    fi

    if [ "$CSRF_OK" -ne 1 ]; then
        echo "Status: 403 Forbidden"
        echo "Content-Type: application/json"
        echo ""
        echo '{"status": "error", "message": "CSRF validation failed: Missing or invalid origin"}'
        exit 0
    fi
fi

# =============================================================================
# C5 — Control-Plane Authentication (API key + LCD pairing PIN)
# Mutating actions require a device API key. Bootstrap = 6-digit PIN shown on
# the front LCD (proof of physical presence), exchanged once for the key.
# =============================================================================
AUTH_KEY_FILE="${FIIO_API_KEY_FILE:-/usr/data/fiio/api_key}"
PIN_FILE="${FIIO_PAIRING_PIN_FILE:-${SHM_DIR:-/dev/shm}/fiio_pairing_pin}"
PIN_RATE_FILE="${FIIO_PAIRING_RATE_FILE:-${SHM_DIR:-/dev/shm}/fiio_pairing_rate}"
PIN_TTL=300
PIN_MAX_FAILS=5
PIN_RATE_MAX=20
PIN_RATE_WINDOW=600

gen_random_token() {
    # LC_ALL=C: macOS tr aborts on invalid UTF-8 from /dev/urandom otherwise
    LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom 2>/dev/null | head -c 43
}

gen_random_pin() {
    LC_ALL=C tr -dc '0-9' < /dev/urandom 2>/dev/null | head -c 6
}

ensure_api_key() {
    if [ ! -s "$AUTH_KEY_FILE" ]; then
        mkdir -p "$(dirname "$AUTH_KEY_FILE")" 2>/dev/null
        gen_random_token > "$AUTH_KEY_FILE.new" 2>/dev/null
        if [ ! -s "$AUTH_KEY_FILE.new" ]; then
            printf '%s%s' "$(date +%s)" "$$" > "$AUTH_KEY_FILE.new" 2>/dev/null
        fi
        mv -f "$AUTH_KEY_FILE.new" "$AUTH_KEY_FILE" 2>/dev/null || return 1
    fi
    chmod 600 "$AUTH_KEY_FILE" 2>/dev/null
    [ -s "$AUTH_KEY_FILE" ]
}

read_provided_key() {
    # 1) Explicit header, 2) pairing cookie, 3) query param (tooling fallback)
    if [ -n "$HTTP_X_FIIO_KEY" ]; then
        printf '%s' "$HTTP_X_FIIO_KEY"
        return 0
    fi
    if [ -n "$HTTP_COOKIE" ]; then
        CK=$(printf '%s' "$HTTP_COOKIE" | tr ';' '\n' | sed -n 's/^[[:space:]]*fiio_key=//p' | head -n 1)
        [ -n "$CK" ] && { printf '%s' "$CK"; return 0; }
    fi
    get_param "key"
}

auth_fail() {
    echo "Status: 401 Unauthorized"
    echo "Content-Type: application/json"
    echo ""
    printf '{"status": "error", "error": "auth_required", "message": "Control action requires authentication. Pair via the PIN shown on the device display."}\n'
    exit 0
}

pair_rate_blocked() {
    # Sliding-window cap on failed PIN attempts to blunt online guessing floods
    [ -s "$PIN_RATE_FILE" ] || return 1
    IFS='|' read -r RATE_N RATE_T < "$PIN_RATE_FILE" 2>/dev/null
    NOW=$(date +%s)
    case "$RATE_N" in ''|*[!0-9]*) return 1 ;; esac
    case "$RATE_T" in ''|*[!0-9]*) return 1 ;; esac
    [ "$NOW" -le $((RATE_T + PIN_RATE_WINDOW)) ] || return 1
    [ "$RATE_N" -ge "$PIN_RATE_MAX" ]
}

pair_rate_bump() {
    NOW=$(date +%s)
    RATE_N=0
    if [ -s "$PIN_RATE_FILE" ]; then
        IFS='|' read -r RATE_N RATE_T < "$PIN_RATE_FILE" 2>/dev/null
        case "$RATE_T" in ''|*[!0-9]*) RATE_T=0 ;; esac
        [ "$NOW" -le $((RATE_T + PIN_RATE_WINDOW)) ] 2>/dev/null || RATE_N=0
    fi
    printf '%s|%s' "$((RATE_N + 1))" "$NOW" > "$PIN_RATE_FILE" 2>/dev/null || true
}

# Web authentication is OPT-IN and OFF by default (single-owner device on a
# trusted LAN — the owner decided no pass is wanted). Enable by writing
# "web_auth": true into fiio_config.json, or FIIO_WEB_AUTH=1 for tests.
web_auth_enabled() {
    [ "$FIIO_WEB_AUTH" = "1" ] && return 0
    [ "$FIIO_WEB_AUTH" = "0" ] && return 1
    for CFG_CAND in "$CONFIG_FILE" /usr/data/fiio/config/fiio_config.json /etc/fiio_config.json; do
        if [ -f "$CFG_CAND" ]; then
            if grep -q '"web_auth"[[:space:]]*:[[:space:]]*false' "$CFG_CAND" 2>/dev/null; then
                return 1
            fi
            if grep -q '"web_auth"[[:space:]]*:[[:space:]]*true' "$CFG_CAND" 2>/dev/null; then
                return 0
            fi
        fi
    done
    return 1
}

# When enabled, enforce the key over the real CGI interface only (busybox httpd
# always sets GATEWAY_INTERFACE). Local CLI / unit-test invocations run as root
# already and stay exempt — mirrors the run_privileged() trust boundary above.
if web_auth_enabled && { [ -n "$GATEWAY_INTERFACE" ] || [ -n "$SERVER_SOFTWARE" ]; } && is_mutating_action "$ACTION" && [ "$ACTION" != "pair_begin" ] && [ "$ACTION" != "pair" ]; then
    ensure_api_key || auth_fail
    PROVIDED_KEY=$(read_provided_key)
    STORED_KEY=$(cat "$AUTH_KEY_FILE" 2>/dev/null)
    [ -z "$PROVIDED_KEY" ] || [ "$PROVIDED_KEY" != "$STORED_KEY" ] && auth_fail
fi

# Pairing endpoints are meaningless while auth is off — say so instead of
# silently generating PINs nobody will be asked for.
if { [ "$ACTION" = "pair_begin" ] || [ "$ACTION" = "pair" ]; } && ! web_auth_enabled; then
    echo "Status: 403 Forbidden"
    echo "Content-Type: application/json"
    echo ""
    printf '{"status": "error", "error": "auth_disabled", "message": "Web authentication is disabled on this device."}\n'
    exit 0
fi

case "$ACTION" in
    pair_begin)
        pair_rate_blocked && {
            echo "Status: 429 Too Many Requests"
            echo "Content-Type: application/json"
            echo ""
            printf '{"status": "error", "error": "rate_limited", "message": "Too many pairing attempts. Wait 10 minutes."}\n'
            exit 0
        }
        PIN=$(LC_ALL=C tr -dc '0-9' < /dev/urandom 2>/dev/null | head -c 6)
        case "$PIN" in
            ??????) : ;;
            *)
                # N81 (MUSE audit): fail CLOSED - without a random PIN there is
                # NO pairing session at all; the old date-based fallback was
                # predictable (unix epoch tail).
                echo "Content-Type: application/json"
                echo ""
                echo '{"status": "error", "error": "rng_unavailable", "message": "Không tạo được PIN ngẫu nhiên an toàn. Thử lại."}'
                exit 0
                ;;
        esac
        NOW=$(date +%s)
        ( umask 077 && printf '%s|%s|0' "$PIN" "$((NOW + PIN_TTL))" > "$PIN_FILE" ) 2>/dev/null || true
        # Best-effort LCD refresh so the PIN shows up promptly
        for DSP in /usr/local/bin/fiio-sr11-display.sh /usr/data/fiio/scripts/fiio-sr11-display.sh; do
            if [ -x "$DSP" ]; then
                "$DSP" sync >/dev/null 2>&1 &
                break
            fi
        done
        echo "Content-Type: application/json"
        echo ""
        printf '{"status": "ok", "pin_required": true, "expires_in": %s, "message": "Enter the 6-digit PIN currently shown on the SR11 display."}\n' "$PIN_TTL"
        exit 0
        ;;
    pair)
        pair_rate_blocked && {
            echo "Status: 429 Too Many Requests"
            echo "Content-Type: application/json"
            echo ""
            printf '{"status": "error", "error": "rate_limited", "message": "Too many pairing attempts. Wait 10 minutes."}\n'
            exit 0
        }
        SUP_PIN=$(get_param "pin")
        PAIRED=0
        if [ -n "$SUP_PIN" ] && [ -s "$PIN_FILE" ]; then
            IFS='|' read -r PIN EXP FAILS < "$PIN_FILE" 2>/dev/null
            NOW=$(date +%s)
            case "$EXP" in ''|*[!0-9]*) EXP=0 ;; esac
            if [ "$NOW" -le "$EXP" ]; then
                if [ "$SUP_PIN" = "$PIN" ]; then
                    PAIRED=1
                else
                    case "$FAILS" in ''|*[!0-9]*) FAILS=0 ;; esac
                    FAILS=$((FAILS + 1))
                    if [ "$FAILS" -ge "$PIN_MAX_FAILS" ]; then
                        rm -f "$PIN_FILE" 2>/dev/null
                    else
                        ( umask 077 && printf '%s|%s|%s' "$PIN" "$EXP" "$FAILS" > "$PIN_FILE" ) 2>/dev/null || true
                    fi
                fi
            else
                rm -f "$PIN_FILE" 2>/dev/null
            fi
        fi
        if [ "$PAIRED" -eq 1 ]; then
            rm -f "$PIN_FILE" 2>/dev/null
            if ! ensure_api_key; then
                echo "Status: 500 Internal Server Error"
                echo "Content-Type: application/json"
                echo ""
                printf '{"status": "error", "message": "Could not persist API key"}\n'
                exit 0
            fi
            API_KEY=$(cat "$AUTH_KEY_FILE" 2>/dev/null)
            echo "Content-Type: application/json"
            echo "Set-Cookie: fiio_key=$API_KEY; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax"
            echo ""
            printf '{"status": "ok", "paired": true, "api_key": "%s"}\n' "$API_KEY"
        else
            # Every failed pairing attempt counts toward the flood cap —
            # including those against an already-invalidated PIN.
            pair_rate_bump
            echo "Status: 401 Unauthorized"
            echo "Content-Type: application/json"
            echo ""
            printf '{"status": "error", "error": "bad_pin", "message": "Wrong or expired PIN. A new PIN appears on the display after re-requesting pairing."}\n'
        fi
        exit 0
        ;;
esac

if [ "$ACTION" != "stream" ] && [ "$ACTION" != "cover" ]; then
    echo "Cache-Control: no-cache, no-store, must-revalidate"
fi

# Detect active USB Mount
PROC_MOUNTS="${PROC_MOUNTS:-/proc/mounts}"
USB_MOUNT=""
for m in /media/MUSIK /tmp/udisk1 /tmp/udisk0; do
    if grep -F -qs "$m" "$PROC_MOUNTS" 2>/dev/null; then
        USB_MOUNT="$m"
        break
    fi
done
if [ -z "$USB_MOUNT" ]; then
    USB_DEV_MNT=$(grep -E '^/dev/sd[a-z][0-9]*' "$PROC_MOUNTS" 2>/dev/null | awk '{print $2}' | head -n1)
    [ -n "$USB_DEV_MNT" ] && [ -d "$USB_DEV_MNT" ] && USB_MOUNT="$USB_DEV_MNT"
fi

# Dynamic USB-centric Database Path Resolution
if [ -z "$DB_PATH" ]; then
    if [ -n "$USB_MOUNT" ]; then
        for cand in "$USB_MOUNT/.fiio/db/song.db" "$USB_MOUNT/.fiio/song.db" "$USB_MOUNT/.zenstream/song.db" "$USB_MOUNT/song.db"; do
            if [ -f "$cand" ]; then
                DB_PATH="$cand"
                break
            fi
        done
        # Fallback to locating on USB drive or existing flash db
        if [ -z "$DB_PATH" ]; then
            if [ -f "/usr/data/fiio/db/song.db" ]; then
                DB_PATH="/usr/data/fiio/db/song.db"
            else
                DB_PATH="$USB_MOUNT/.fiio/db/song.db"
            fi
        fi
        # Never overwrite /usr/data/fiio/db/song.db with a symlink to USB: if USB is unplugged
        # on next boot, mq_ui hits ENOENT on the dangling link and crash-loops at the FIIO logo.
        [ -L /usr/data/fiio/db/song.db ] && [ ! -e /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db 2>/dev/null || true
    else
        # When USB is unplugged: DO NOT retain stale database path or flash cache
        DB_PATH=""
        rm -f /usr/data/fiio/counts.cache /dev/shm/counts.cache 2>/dev/null || true
    fi
fi
HAS_SEARCH_IDX=0
case "$ACTION" in
    albums|artists|hires|library|favorites)
        case "$QS" in
            *search=*)
                if [ -f "$DB_PATH" ]; then
                    HAS_SEARCH_IDX=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT 1 FROM sqlite_master WHERE type='table' AND name='SONG_SEARCH' LIMIT 1;" 2>/dev/null || echo 0)
                    [ -z "$HAS_SEARCH_IDX" ] && HAS_SEARCH_IDX=0
                fi
                ;;
        esac
        ;;
esac

# Dynamic Canonical DAC Registry Loader
load_canonical_dac() {
    CANONICAL_DAC_PRESENT=false
    DAC_NAME="No USB DAC"
    DAC_ALSA_DEV=""
    DAC_CARD_IDX=""
    DAC_VID=""
    DAC_PID=""
    DAC_SERIAL=""
    DAC_STREAM0=""
    DAC_ALSA_ID=""

    # 1. Resolve canonical registry file
    REG_FILE=""
    if [ -n "$DAC_REGISTRY_PATH" ] && [ -f "$DAC_REGISTRY_PATH" ]; then
        REG_FILE="$DAC_REGISTRY_PATH"
    fi
    if [ -z "$REG_FILE" ]; then
        for cand in "/run/fiio/dac.json" "/dev/shm/fiio/dac.json" "/tmp/fiio/dac.json"; do
            if [ -f "$cand" ]; then
                REG_FILE="$cand"
                break
            fi
        done
    fi

    # 2. If registry not found, try running detector once
    if [ -z "$REG_FILE" ]; then
        for dscript in "/usr/data/fiio/scripts/fiio-dac-detect.sh" "/usr/local/bin/fiio-dac-detect.sh" "./src/scripts/fiio-dac-detect.sh" "$(dirname "$0")/../../scripts/fiio-dac-detect.sh"; do
            if [ -x "$dscript" ]; then
                "$dscript" scan >/dev/null 2>&1 || true
                break
            fi
        done
        for cand in "/run/fiio/dac.json" "/dev/shm/fiio/dac.json" "/tmp/fiio/dac.json"; do
            if [ -f "$cand" ]; then
                REG_FILE="$cand"
                break
            fi
        done
    fi

    if [ -n "$REG_FILE" ] && [ -f "$REG_FILE" ]; then
        if grep -q '"present"[[:space:]]*:[[:space:]]*true' "$REG_FILE" 2>/dev/null; then
            CANONICAL_DAC_PRESENT=true
            _name=$(grep -o '"display_name"[[:space:]]*:[[:space:]]*"[^"]*"' "$REG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            [ -n "$_name" ] && DAC_NAME="$_name"
            _dev=$(grep -o '"alsa_device"[[:space:]]*:[[:space:]]*"[^"]*"' "$REG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            [ -n "$_dev" ] && DAC_ALSA_DEV="$_dev"
            _aid=$(grep -o '"alsa_id"[[:space:]]*:[[:space:]]*"[^"]*"' "$REG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            [ -n "$_aid" ] && DAC_ALSA_ID="$_aid"
            _idx=$(grep -o '"card_index"[[:space:]]*:[[:space:]]*[0-9]*' "$REG_FILE" 2>/dev/null | head -n1 | tr -d ' "card_index:')
            [ -n "$_idx" ] && DAC_CARD_IDX="$_idx"
            _vid=$(grep -o '"vid"[[:space:]]*:[[:space:]]*"[^"]*"' "$REG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            [ -n "$_vid" ] && DAC_VID="$_vid"
            _pid=$(grep -o '"pid"[[:space:]]*:[[:space:]]*"[^"]*"' "$REG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            [ -n "$_pid" ] && DAC_PID="$_pid"
            _ser=$(grep -o '"serial"[[:space:]]*:[[:space:]]*"[^"]*"' "$REG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            [ -n "$_ser" ] && DAC_SERIAL="$_ser"
            _s0=$(grep -o '"stream0"[[:space:]]*:[[:space:]]*"[^"]*"' "$REG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            [ -n "$_s0" ] && DAC_STREAM0="$_s0"
        fi
    else
        # Fallback to direct /proc/asound inspection
        _p_asound="${PROC_ASOUND_DIR:-${PROC_ASOUND_PATH:-/proc/asound}}"
        if [ -f "$_p_asound/cards" ] && grep -q "USB-Audio" "$_p_asound/cards"; then
            _u_line=$(grep -m 1 "USB-Audio" "$_p_asound/cards")
            DAC_CARD_IDX=$(echo "$_u_line" | awk '{print $1}' | sed 's/[^0-9]//g')
            _u_id=$(echo "$_u_line" | sed -E 's/^[[:space:]]*[0-9]+[[:space:]]*\[([^]]+)\].*/\1/' | tr -d '\r\n ')
            _u_desc=$(echo "$_u_line" | sed 's/.*USB-Audio - //;s/^[ \t]*//' | tr -d '\r\n')
            [ -n "$_u_desc" ] && DAC_NAME="$_u_desc" || DAC_NAME="USB Audio DAC"
            [ -n "$_u_id" ] && DAC_ALSA_ID="$_u_id"
            [ -n "$_u_id" ] && DAC_ALSA_DEV="hw:CARD=$_u_id,DEV=0" || DAC_ALSA_DEV="hw:$DAC_CARD_IDX,0"
            CANONICAL_DAC_PRESENT=true
        fi
    fi
}

# Unified Hardware & Network Streaming Detector (AirPlay, DLNA, Roon, MPD)
detect_active_streaming() {
    EXT_STREAM_ACTIVE=false
    EXT_SERVICE=""
    EXT_DISP_NAME=""
    EXT_FORMAT=""
    EXT_SOURCE=""
    STREAM_ALSA_RATE=""
    STREAM_ALSA_BITS=""
    STREAM_ALSA_ACCESS=""

    # 1. Highest Priority: Override from SHM/tmp if present (test harness & custom daemons)
    SHM_FILE="${STATUS_FILE:-${SHM_FILE:-/dev/shm/fiio_active_stream.json}}"
    [ ! -f "$SHM_FILE" ] && [ -f "/tmp/fiio_active_stream.json" ] && SHM_FILE="/tmp/fiio_active_stream.json"
    if [ -f "$SHM_FILE" ]; then
        if grep -q '"active"[[:space:]]*:[[:space:]]*true' "$SHM_FILE" 2>/dev/null; then
            EXT_STREAM_ACTIVE=true
            EXT_SERVICE=$(grep -o '"service"[[:space:]]*:[[:space:]]*"[^"]*"' "$SHM_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            EXT_DISP_NAME=$(grep -o '"display_name"[[:space:]]*:[[:space:]]*"[^"]*"' "$SHM_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            EXT_FORMAT=$(grep -o '"format"[[:space:]]*:[[:space:]]*"[^"]*"' "$SHM_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            EXT_SOURCE=$(grep -o '"source"[[:space:]]*:[[:space:]]*"[^"]*"' "$SHM_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            return 0
        fi
    fi

    # 1.1 Read native NAA daemon telemetry status file
    NAA_STAT="/dev/shm/fiio/naa-status.json"
    [ ! -f "$NAA_STAT" ] && [ -f "/tmp/naa-status.json" ] && NAA_STAT="/tmp/naa-status.json"
    if [ -f "$NAA_STAT" ]; then
        _nst=$(grep -o '"state"[[:space:]]*:[[:space:]]*"[^"]*"' "$NAA_STAT" 2>/dev/null | head -n1 | cut -d'"' -f4)
        if [ "$_nst" = "CONNECTED" ] || [ "$_nst" = "CONFIGURED" ] || [ "$_nst" = "STREAMING" ]; then
            EXT_STREAM_ACTIVE=true
            EXT_SERVICE="naa"
            EXT_DISP_NAME="Signalyst HQPlayer NAA"
            _ncl=$(grep -o '"client"[[:space:]]*:[[:space:]]*"[^"]*"' "$NAA_STAT" 2>/dev/null | head -n1 | cut -d'"' -f4)
            [ -n "$_ncl" ] && EXT_SOURCE="HQPlayer Desktop ($_ncl)" || EXT_SOURCE="HQPlayer Desktop"
            _nfmt=$(grep -o '"format"[[:space:]]*:[[:space:]]*"[^"]*"' "$NAA_STAT" 2>/dev/null | head -n1 | cut -d'"' -f4)
            _nrate=$(grep -o '"rate"[[:space:]]*:[[:space:]]*[0-9]*' "$NAA_STAT" 2>/dev/null | head -n1 | tr -d ' "rate:')
            [ -n "$_nfmt" ] && [ -n "$_nrate" ] && [ "$_nrate" -gt 0 ] && EXT_FORMAT="$_nfmt (${_nrate} Hz)" || EXT_FORMAT="$_nst"
            return 0
        fi
    fi

    # 2. Query Authentic FiiO WORK_MODE from SQLite
    if [ -z "$HW_MODE" ]; then
        HW_MODE=5
        SYS_DB="/usr/data/fiio/db/sysconfig.db"
        SQLITE_BIN="sqlite3"
        [ -x /usr/data/bin/sqlite3 ] && SQLITE_BIN="/usr/data/bin/sqlite3"
        [ -x /usr/bin/sqlite3 ] && SQLITE_BIN="/usr/bin/sqlite3"
        if [ -f "$SYS_DB" ] && command -v "$SQLITE_BIN" >/dev/null 2>&1; then
            _wm=$("$SQLITE_BIN" "$SYS_DB" "SELECT WORK_MODE FROM SYSCONFIG WHERE ID=1;" 2>/dev/null)
            [ -n "$_wm" ] && HW_MODE="$_wm"
        fi
        _das_am=""
        for _daf in /usr/data/fiio/audio_mode /tmp/audio_mode; do
            if [ -f "$_daf" ]; then
                _das_am=$(tr -d '\r\n' < "$_daf" 2>/dev/null)
                [ -n "$_das_am" ] && break
            fi
        done
        if [ "$_das_am" = "naa" ] && pidof naa-sr11d >/dev/null 2>&1; then HW_MODE=8; fi
        if [ "$_das_am" = "squeezelite" ] && pidof squeezelite >/dev/null 2>&1; then HW_MODE=9; fi
        if [ "$HW_MODE" = "1" ] && [ "$_das_am" = "airplay" ] && pidof shairport-sync >/dev/null 2>&1; then HW_MODE=5; fi
    fi

    # 3. Detect Real ALSA Hardware State (Physical playback through DAC/SPDIF)
    ALSA_IS_RUNNING=false
    for _st in /proc/asound/card*/pcm*p/sub*/status; do
        if [ -f "$_st" ] && grep -q -i -E "running|prepared" "$_st" 2>/dev/null; then
            ALSA_IS_RUNNING=true
            _hp="$(dirname "$_st")/hw_params"
            if [ -f "$_hp" ] && ! grep -q "closed" "$_hp" 2>/dev/null; then
                STREAM_ALSA_RATE=$(grep "rate:" "$_hp" 2>/dev/null | awk '{print $2}')
                STREAM_ALSA_BITS=$(grep "format:" "$_hp" 2>/dev/null | awk '{print $2}')
                STREAM_ALSA_ACCESS=$(grep "access:" "$_hp" 2>/dev/null | awk '{print $2}')
            fi
            break
        fi
    done
    if [ "$ALSA_IS_RUNNING" = "false" ] && [ -f /proc/asound/card0/stream0 ]; then
        if grep -q "Status: Running" /proc/asound/card0/stream0 2>/dev/null; then
            ALSA_IS_RUNNING=true
        fi
    fi
    if [ "$ALSA_IS_RUNNING" = "false" ]; then
        _mq_pid=$(pidof mq_player 2>/dev/null)
        if [ -n "$_mq_pid" ] && ls -l "/proc/$_mq_pid/fd" 2>/dev/null | grep -q "snd/pcm"; then
            ALSA_IS_RUNNING=true
        fi
    fi

    # 4-5. Detect Active Network Streaming Connections ONLY for matching external mode (avoids 3-4 netstat walks on local/naa/bt)
    AIRPLAY_CLIENT=""
    ROON_CLIENT=""
    DLNA_CLIENT=""
    case "$HW_MODE" in
        8|naa) # Signalyst HQPlayer NAA
            if [ -n "$HQP_CLIENT" ] || [ "$ALSA_IS_RUNNING" = "true" ] || [ "$ALSA_RUNNING" = "true" ]; then
                EXT_STREAM_ACTIVE=true
                EXT_SERVICE="naa"
                EXT_DISP_NAME="Signalyst HQPlayer NAA"
                if [ -n "$HQP_CLIENT" ]; then
                    EXT_SOURCE="HQPlayer Desktop ($HQP_CLIENT)"
                else
                    EXT_SOURCE="HQPlayer Desktop / Embedded"
                fi
                if [ -n "$STREAM_FORMAT_DISPLAY" ]; then
                    EXT_FORMAT="$STREAM_FORMAT_DISPLAY"
                elif [ -n "$ALSA_FMT" ] && echo "$ALSA_FMT" | grep -qi "dsd"; then
                    EXT_FORMAT="DSD256 • 11.2 MHz (Bit-Perfect)"
                else
                    EXT_FORMAT="HQPlayer Network Audio Stream"
                fi
            fi
            ;;
        9|squeezelite|lms) # Squeezelite / LMS
            if [ -n "$LMS_CLIENT" ] || [ "$ALSA_IS_RUNNING" = "true" ] || [ "$ALSA_RUNNING" = "true" ]; then
                EXT_STREAM_ACTIVE=true
                EXT_SERVICE="squeezelite"
                EXT_DISP_NAME="Squeezelite / LMS"
                EXT_SOURCE="Lyrion Music Server (LMS)"
                EXT_FORMAT="${STREAM_FORMAT_DISPLAY:-Squeezelite PCM Audio}"
            fi
            ;;
        5) # Apple AirPlay
            _ap_conn=$(netstat -tn 2>/dev/null | grep -E ':(5000)\s+' | grep 'ESTABLISHED' | head -n1)
            [ -n "$_ap_conn" ] && AIRPLAY_CLIENT=$(echo "$_ap_conn" | awk '{print $5}' | cut -d: -f1)
            if [ -n "$AIRPLAY_CLIENT" ] || [ "$ALSA_IS_RUNNING" = "true" ]; then
                EXT_STREAM_ACTIVE=true
                EXT_SERVICE="airplay"
                EXT_DISP_NAME="Apple AirPlay Lossless"
                if [ -n "$AIRPLAY_CLIENT" ]; then
                    EXT_SOURCE="AirPlay Device ($AIRPLAY_CLIENT)"
                else
                    EXT_SOURCE="MacBook / iOS Device"
                fi
                EXT_FORMAT="Apple Lossless ALAC (44.1 kHz / 16-bit)"
            fi
            ;;
        4) # DLNA / UPnP
            _dl_conn=$(netstat -tn 2>/dev/null | grep -E ':(49152|8200)\s+' | grep 'ESTABLISHED' | head -n1)
            [ -n "$_dl_conn" ] && DLNA_CLIENT=$(echo "$_dl_conn" | awk '{print $5}' | cut -d: -f1)
            if [ -n "$DLNA_CLIENT" ] || [ "$ALSA_IS_RUNNING" = "true" ]; then
                EXT_STREAM_ACTIVE=true
                EXT_SERVICE="dlna"
                EXT_DISP_NAME="DLNA / UPnP Stream"
                if [ -n "$DLNA_CLIENT" ]; then
                    EXT_SOURCE="DLNA Media Controller ($DLNA_CLIENT)"
                else
                    EXT_SOURCE="DLNA / UPnP Media Renderer"
                fi
                EXT_FORMAT="Lossless Audio Stream"
            fi
            ;;
        6) # Roon Ready
            _ns_out=$(netstat -tn 2>/dev/null)
            _rn_conn=$(printf '%s\n' "$_ns_out" | grep -E ':(9111|9200|9300|9330|9331|9332)[[:space:]]+' | grep 'ESTABLISHED' | head -n1)
            if [ -z "$_rn_conn" ]; then
                # libroon.so RAAT server binds an ephemeral TCP port (not fixed 9111..9300)
                _rn_conn=$(printf '%s\n' "$_ns_out" | awk '/ESTABLISHED/ && $4 !~ /:(21|22|23|53|80|8080|5000|5050|6600|43210)$/ && $5 !~ /^127\.0\.0\.1:/ {print; exit}')
            fi
            [ -n "$_rn_conn" ] && ROON_CLIENT=$(echo "$_rn_conn" | awk '{print $5}' | cut -d: -f1)
            if [ -n "$ROON_CLIENT" ] || [ "$ALSA_IS_RUNNING" = "true" ]; then
                EXT_STREAM_ACTIVE=true
                EXT_SERVICE="roon"
                EXT_DISP_NAME="Roon Ready RAAT"
                if [ -n "$ROON_CLIENT" ]; then
                    EXT_SOURCE="Roon Core Server ($ROON_CLIENT)"
                else
                    EXT_SOURCE="Roon Core Endpoint"
                fi
                EXT_FORMAT="Roon Advanced Audio Transport (Bit-Perfect)"
            fi
            ;;
        *)
            ;;
    esac
}

# 1. System Status Endpoint
if [ "$ACTION" = "status" ]; then
    echo "Content-Type: application/json"
    echo ""
    
    STATUS_CACHE_FILE="${STATUS_CACHE_FILE:-/dev/shm/fiio_status_cache.json}"
    [ ! -d "/dev/shm" ] && [ "$STATUS_CACHE_FILE" = "/dev/shm/fiio_status_cache.json" ] && STATUS_CACHE_FILE="/tmp/fiio_status_cache.json"
    NOW_S=$(date +%s 2>/dev/null || echo 0)
    if [ -f "$STATUS_CACHE_FILE" ] && [ "$NOW_S" -gt 0 ]; then
        CACHE_MTIME=$(stat -c %Y "$STATUS_CACHE_FILE" 2>/dev/null || echo 0)
        CACHE_AGE=$((NOW_S - CACHE_MTIME))
        if [ "$CACHE_AGE" -ge 0 ] && [ "$CACHE_AGE" -lt 3 ]; then
            cat "$STATUS_CACHE_FILE"
            exit 0
        fi
    fi
    
    _rwm=$(resolve_work_mode)
    STATUS_WM_ID=${_rwm%% *}
    STATUS_WM=${_rwm##* }

    IP="$SERVER_ADDR"
    if [ -z "$IP" ] || [ "$IP" = "127.0.0.1" ] || [ "$IP" = "0.0.0.0" ]; then
        IP=$(get_wlan_client_ip)
    fi
    if [ -z "$IP" ]; then
        IP=$(ip -4 addr show eth1 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | head -n1)
    fi
    if [ -z "$IP" ]; then
        IP=$(ifconfig eth1 2>/dev/null | awk '/inet addr:/{print $2}' | cut -d: -f2 | head -n1)
    fi
    if [ -z "$IP" ]; then
        IP=$(ip route get 1.1.1.1 2>/dev/null | awk '{print $7; exit}')
    fi
    [ -z "$IP" ] && IP="sr11.local"
    
    UPTIME=$(uptime | sed 's/"/\\"/g')
    MEM_TOTAL=$(grep MemTotal /proc/meminfo 2>/dev/null | awk '{print $2}')
    MEM_FREE=$(grep MemFree /proc/meminfo 2>/dev/null | awk '{print $2}')
    MEM_AVAIL=$(grep MemAvailable /proc/meminfo 2>/dev/null | awk '{print $2}')
    [ -z "$MEM_AVAIL" ] && MEM_AVAIL="$MEM_FREE"
    [ -z "$MEM_TOTAL" ] && MEM_TOTAL=0
    [ -z "$MEM_AVAIL" ] && MEM_AVAIL=0
    
    USB_MOUNTED=false
    USB_DEV=""
    USB_PATH="/media/MUSIK"
    USB_TOTAL="0"
    USB_USED="0"
    USB_FREE="0"
    USB_PERCENT="0%"
    USB_NAME="No USB Connected"
    USB_LABEL=""
    USB_UUID=""
    
    USB_DEV=$(grep -m 1 '/media/MUSIK' "$PROC_MOUNTS" 2>/dev/null | awk '{print $1}')
    [ -z "$USB_DEV" ] && USB_DEV=$(grep -m 1 'udisk' "$PROC_MOUNTS" 2>/dev/null | awk '{print $1}')
    
    if [ -n "$USB_DEV" ] && [ -b "$USB_DEV" ]; then
        USB_MOUNTED=true
        _USB_META="/dev/shm/fiio_usb_meta_${USB_DEV##*/}"
        _USB_LOADED=0
        if [ -z "$TEST_DIR" ] && [ -f "$_USB_META" ] && [ "$NOW_S" -gt 0 ] 2>/dev/null; then
            _UM_AGE=$((NOW_S - $(stat -c %Y "$_USB_META" 2>/dev/null || echo 0)))
            if [ "$_UM_AGE" -ge 0 ] && [ "$_UM_AGE" -lt 30 ]; then
                IFS='|' read -r USB_VENDOR USB_MODEL USB_LABEL USB_UUID < "$_USB_META" 2>/dev/null && _USB_LOADED=1
            fi
        fi
        if [ "$_USB_LOADED" -eq 0 ]; then
            PARENT=$(lsblk -no PKNAME "$USB_DEV" 2>/dev/null)
            [ -z "$PARENT" ] && PARENT=$(basename "$USB_DEV" | sed 's/[0-9]*$//')
            USB_VENDOR=$(cat /sys/block/$PARENT/device/vendor 2>/dev/null | xargs)
            USB_MODEL=$(cat /sys/block/$PARENT/device/model 2>/dev/null | xargs)
            USB_LABEL=$(lsblk -no LABEL "$USB_DEV" 2>/dev/null)
            USB_UUID=$(lsblk -no UUID "$USB_DEV" 2>/dev/null)
            if [ -z "$USB_LABEL" ] && [ -z "$USB_UUID" ]; then
                _BLK=$(blkid "$USB_DEV" 2>/dev/null)
                USB_LABEL=$(printf '%s\n' "$_BLK" | sed -n 's/.*LABEL="\([^"]*\)".*/\1/p')
                USB_UUID=$(printf '%s\n' "$_BLK" | sed -n 's/.*UUID="\([^"]*\)".*/\1/p')
            fi
            [ -z "$TEST_DIR" ] && printf '%s|%s|%s|%s\n' "$USB_VENDOR" "$USB_MODEL" "$USB_LABEL" "$USB_UUID" > "$_USB_META" 2>/dev/null || true
        fi
        DF_INFO=$(df -h /media/MUSIK 2>/dev/null | tail -n 1)
        USB_TOTAL=$(echo "$DF_INFO" | awk '{print $2}')
        USB_USED=$(echo "$DF_INFO" | awk '{print $3}')
        USB_FREE=$(echo "$DF_INFO" | awk '{print $4}')
        USB_PERCENT=$(echo "$DF_INFO" | awk '{print $5}')
        
        USB_NAME=""
        [ -n "$USB_VENDOR" ] && USB_NAME="$USB_VENDOR"
        [ -n "$USB_MODEL" ] && USB_NAME="${USB_NAME:+$USB_NAME }$USB_MODEL"
        [ -n "$USB_LABEL" ] && USB_NAME="${USB_NAME:+$USB_NAME (}$USB_LABEL${USB_NAME:+)}"
        [ -z "$USB_NAME" ] && USB_NAME="USB Storage ($USB_TOTAL)"
    fi
    
    load_canonical_dac
    if [ "$CANONICAL_DAC_PRESENT" = "true" ]; then
        ACTIVE_CARD="$DAC_CARD_IDX"
    else
        ACTIVE_CARD="${USB_DAC_CARD:-$INTERNAL_CARD}"
    fi

    STREAM_STATUS="Idle / Standby"
    SAMPLE_RATE="Closed"
    BIT_DEPTH="Closed"
    AUDIO_FORMAT="PCM"
    
    if [ -n "$ACTIVE_CARD" ] && [ -f "/proc/asound/card$ACTIVE_CARD/stream0" ]; then
        STREAM_INFO=$(cat "/proc/asound/card$ACTIVE_CARD/stream0" 2>/dev/null)
        if echo "$STREAM_INFO" | grep -q "Status: Running"; then
            STREAM_STATUS="Playing (Active Stream)"
            SAMPLE_RATE=$(echo "$STREAM_INFO" | grep "Momentary freq" | head -n 1 | awk '{print $4, $5}')
            AUDIO_FORMAT=$(echo "$STREAM_INFO" | grep "Format:" | tail -n 1 | awk '{print $2}')
        fi
    fi
    if [ "$STREAM_STATUS" = "Idle / Standby" ] && [ -f "/proc/asound/card0/pcm4p/sub0/hw_params" ]; then
        _spdif_hp=$(cat "/proc/asound/card0/pcm4p/sub0/hw_params" 2>/dev/null)
        if [ -n "$_spdif_hp" ] && ! echo "$_spdif_hp" | grep -q "closed"; then
            STREAM_STATUS="Playing (S/PDIF Active)"
            _sp_r=$(echo "$_spdif_hp" | grep "^rate:" | awk '{print $2}')
            _sp_f=$(echo "$_spdif_hp" | grep "^format:" | awk '{print $2}')
            [ -n "$_sp_r" ] && SAMPLE_RATE="$_sp_r Hz"
            [ -n "$_sp_f" ] && BIT_DEPTH="$_sp_f" && AUDIO_FORMAT="$_sp_f"
        fi
    fi
    
    detect_active_streaming
    AUDIO_MODE=""
    for af in /usr/data/fiio/audio_mode /tmp/audio_mode; do
        if [ -f "$af" ]; then
            AUDIO_MODE=$(cat "$af" 2>/dev/null | tr -d '\r\n')
            [ -n "$AUDIO_MODE" ] && break
        fi
    done
    if [ "$EXT_STREAM_ACTIVE" = "true" ]; then
        [ "$STREAM_STATUS" = "Idle / Standby" ] && STREAM_STATUS="Playing ($EXT_DISP_NAME)"
    elif [ "$STATUS_WM" = "naa" ] || [ "$AUDIO_MODE" = "naa" ]; then
        NAA_STAT="/dev/shm/fiio/naa-status.json"
        [ ! -f "$NAA_STAT" ] && [ -f "/tmp/naa-status.json" ] && NAA_STAT="/tmp/naa-status.json"
        if [ -f "$NAA_STAT" ]; then
            _nst=$(grep -o '"state"[[:space:]]*:[[:space:]]*"[^"]*"' "$NAA_STAT" 2>/dev/null | head -n1 | cut -d'"' -f4)
            if [ "$_nst" = "NAA Ready — No DAC" ]; then
                STREAM_STATUS="NAA Ready — No DAC"
            fi
        fi
    fi
    
    BRIGHTNESS="5"
    if [ -f "/sys/class/backlight/backlight/brightness" ]; then
        BRIGHTNESS=$(cat "/sys/class/backlight/backlight/brightness" 2>/dev/null || echo 5)
    elif [ -f "/sys/bus/platform/drivers/pwm-backlight/backlight/backlight/backlight/brightness" ]; then
        BRIGHTNESS=$(cat "/sys/bus/platform/drivers/pwm-backlight/backlight/backlight/backlight/brightness" 2>/dev/null || echo 5)
    fi
    IS_PURE_AUDIO=false
    RGB_ST=1
    if [ -f "/usr/data/fiio/db/sysconfig.db" ] && command -v sqlite3 >/dev/null 2>&1; then
        RGB_ST=$(sqlite3 /usr/data/fiio/db/sysconfig.db "SELECT RGB_STATUS FROM SYSCONFIG WHERE ID=1;" 2>/dev/null || echo 1)
    fi
    if [ "$BRIGHTNESS" -le 1 ] 2>/dev/null && [ "$RGB_ST" = "0" ]; then
        IS_PURE_AUDIO=true
    fi
    
    SONG_COUNT=0
    if [ -f "$DB_PATH" ]; then
        _SC_CACHE="/dev/shm/fiio_song_count"
        _DB_SIG=$(stat -c '%Y_%s' "$DB_PATH" 2>/dev/null || echo "")
        _C_RES=""
        if [ -z "$TEST_DIR" ] && [ -n "$_DB_SIG" ] && [ -f "$_SC_CACHE" ]; then
            read -r _C_SIG _C_VAL < "$_SC_CACHE" 2>/dev/null || true
            [ "$_C_SIG" = "$_DB_SIG" ] && [ -n "$_C_VAL" ] && _C_RES="$_C_VAL"
        fi
        if [ -n "$_C_RES" ]; then
            SONG_COUNT="$_C_RES"
        else
            SONG_COUNT=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT COUNT(*) FROM SONG;" 2>/dev/null || echo 0)
            [ -z "$TEST_DIR" ] && [ -n "$_DB_SIG" ] && printf '%s %s\n' "$_DB_SIG" "${SONG_COUNT:-0}" > "$_SC_CACHE" 2>/dev/null || true
        fi
    fi

    HAS_COVER=false
    [ -f "/usr/data/fiio/cover.jpg" ] && HAS_COVER=true
    
    NET_TYPE="none"
    NET_NAME="Offline"
    NET_IP="$IP"
    NET_SIGNAL=0
    
    ETH_IP=$(ip -4 addr show eth1 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | head -n1)
    [ -z "$ETH_IP" ] && ETH_IP=$(ifconfig eth1 2>/dev/null | awk '/inet addr:/{print $2}' | cut -d: -f2 | head -n1)
    if [ -z "$ETH_IP" ]; then
        ETH_IP=$(ip -4 addr show eth0 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | head -n1)
        [ -z "$ETH_IP" ] && ETH_IP=$(ifconfig eth0 2>/dev/null | awk '/inet addr:/{print $2}' | cut -d: -f2 | head -n1)
    fi
    
    WLAN_IP=$(get_wlan_client_ip)
    
    IS_HOTSPOT=""
    if [ "$WLAN_IP" = "10.0.0.10" ]; then
        IS_HOTSPOT="true"
    elif [ -f "/dev/shm/fiio_hotspot_active" ] || [ -f "/tmp/fiio_hotspot_active" ]; then
        if [ -z "$WLAN_IP" ] || [ "$WLAN_IP" = "10.0.0.10" ]; then
            IS_HOTSPOT="true"
        else
            rm -f /dev/shm/fiio_hotspot_active /tmp/fiio_hotspot_active 2>/dev/null || true
        fi
    elif command -v nmcli >/dev/null 2>&1; then
        IS_HOTSPOT=$(nmcli -t -f NAME,DEVICE connection show --active 2>/dev/null | grep -E "FiiO-SR11-Hotspot|FiiO-SR11-Hotspot" || true)
    fi
    
    NET_TYPE="none"
    NET_NAME="Offline"
    NET_IP=""
    NET_SIGNAL=0
    NET_IF="eth1"
    NET_SPEED=""
    if [ -n "$ETH_IP" ] && [ "$ETH_IP" != "127.0.0.1" ]; then
        NET_TYPE="eth"
        NET_NAME="LAN Ethernet"
        NET_IP="$ETH_IP"
        NET_SIGNAL=100
        NET_IF="eth1"
        [ -f /sys/class/net/eth1/speed ] || NET_IF="eth0"
        _eth_spd=$(cat "/sys/class/net/$NET_IF/speed" 2>/dev/null || true)
        case "$_eth_spd" in ''|*[!0-9]*) NET_SPEED="" ;; *) [ "$_eth_spd" -gt 0 ] 2>/dev/null && NET_SPEED="${_eth_spd} Mbps" || NET_SPEED="" ;; esac
    elif [ -n "$IS_HOTSPOT" ]; then
        NET_TYPE="hotspot"
        NET_NAME="FiiO-SR11-Setup"
        NET_IP="10.0.0.10"
        NET_SIGNAL=100
        NET_IF="wlan0"
        NET_SPEED="SoftAP"
    elif [ -n "$WLAN_IP" ] && [ "$WLAN_IP" != "127.0.0.1" ]; then
        NET_TYPE="wifi"
        NET_IF="wlan0"
        SSID_NAME=""
        NET_SIGNAL=""
        if command -v nmcli >/dev/null 2>&1; then
            SSID_NAME=$(nmcli -t -f active,ssid dev wifi 2>/dev/null | grep '^yes:' | cut -d: -f2 | head -n1)
            NET_SIGNAL=$(nmcli -t -f in-use,signal dev wifi 2>/dev/null | grep '^\*' | cut -d: -f2 | head -n1)
        elif command -v iw >/dev/null 2>&1; then
            SSID_NAME=$(iw dev wlan0 link 2>/dev/null | awk -F': ' '/SSID/{print $2}')
        elif command -v iwgetid >/dev/null 2>&1; then
            SSID_NAME=$(iwgetid -r 2>/dev/null)
        elif command -v wpa_cli >/dev/null 2>&1; then
            SSID_NAME=$(wpa_cli -i wlan0 status 2>/dev/null | grep "^ssid=" | cut -d= -f2)
        fi
        if [ -z "$NET_SIGNAL" ] && [ -f /proc/net/wireless ]; then
            _wl_lvl=$(awk '/wlan0/{gsub(/\./,"",$4); print $4}' /proc/net/wireless 2>/dev/null | head -n1)
            case "$_wl_lvl" in
                -[0-9]*) _sig=$((2 * (_wl_lvl + 100))); [ "$_sig" -lt 0 ] && _sig=0; [ "$_sig" -gt 100 ] && _sig=100; NET_SIGNAL="$_sig" ;;
                [0-9]*) [ "$_wl_lvl" -le 100 ] && NET_SIGNAL="$_wl_lvl" ;;
            esac
        fi
        [ -z "$SSID_NAME" ] && SSID_NAME="Wi-Fi"
        NET_NAME="$SSID_NAME"
        NET_IP="$WLAN_IP"
        case "$NET_SIGNAL" in ''|*[!0-9]*) NET_SIGNAL=0 ;; esac
        NET_SPEED="Wi-Fi"
    fi
    
    RAW_T=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || true)
    if [ -n "$RAW_T" ] && [ "$RAW_T" -gt 0 ] 2>/dev/null; then
        CPU_TEMP="$((RAW_T / 1000))°C"
    else
        CPU_TEMP="—"
    fi
    RAW_F=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null || true)
    if [ -n "$RAW_F" ] && [ "$RAW_F" -gt 0 ] 2>/dev/null; then
        STATUS_CPU_FREQ="$((RAW_F / 1000)) MHz"
    else
        STATUS_CPU_FREQ="unknown"
    fi
    STATUS_CPU_GOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || true)
    [ -z "$STATUS_CPU_GOV" ] && STATUS_CPU_GOV="unknown"
    HAS_CPUFREQ=false
    [ -d /sys/devices/system/cpu/cpu0/cpufreq ] && HAS_CPUFREQ=true

    STATUS_OUT_MODE="usb"
    if [ -f "$CONFIG_FILE" ]; then
        _cfg_out=$(grep -oE '"out_dev"[[:space:]]*:[[:space:]]*"[a-z_]+"' "$CONFIG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
        [ -n "$_cfg_out" ] && STATUS_OUT_MODE="$_cfg_out"
    fi
    if command -v mpc >/dev/null 2>&1; then
        _mpc_o=$(mpc outputs 2>/dev/null)
        _u_on=$(echo "$_mpc_o" | grep -E "ZenStream USB DAC.*is enabled" || true)
        _i_on=$(echo "$_mpc_o" | grep -E "ZenStream Internal Audio.*is enabled" || true)
        if [ -n "$_u_on" ] && [ -n "$_i_on" ]; then
            STATUS_OUT_MODE="both"
        elif [ -n "$_i_on" ]; then
            [ "$STATUS_OUT_MODE" = "usb" ] && STATUS_OUT_MODE="internal"
        elif [ -n "$_u_on" ]; then
            STATUS_OUT_MODE="usb"
        fi
    elif [ -f "${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}" ] && command -v sqlite3 >/dev/null 2>&1; then
        _out_id=$(sqlite3 "${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}" 'SELECT OUT_DEV FROM SYSCONFIG WHERE ID=1;' 2>/dev/null)
        case "$_out_id" in
            1) STATUS_OUT_MODE="coax" ;;
            2) STATUS_OUT_MODE="opt" ;;
            3) STATUS_OUT_MODE="usb" ;;
            4)
                case "$STATUS_OUT_MODE" in
                    coax|opt|spdif) ;;
                    *) STATUS_OUT_MODE="coax" ;;
                esac
                ;;
        esac
    fi
    
    STATUS_JSON=$(cat <<EOF
{
  "device": "$(json_escape "${PLATFORM_NAME:-FiiO SR11 ZenStream}")",
  "platform": "$(json_escape "${PLATFORM_ID:-fiio_sr11}")",
  "has_hdmi_audio": ${HAS_HDMI_AUDIO:-false},
  "has_cpufreq": ${HAS_CPUFREQ:-false},
  "version": "v1.7.7",
  "ip": "$(json_escape "$IP")",
  "cpu_temp": "$(json_escape "$CPU_TEMP")",
  "cpu_freq": "$(json_escape "$STATUS_CPU_FREQ")",
  "cpu_gov": "$(json_escape "$STATUS_CPU_GOV")",
  "output_mode": "$(json_escape "$STATUS_OUT_MODE")",
  "work_mode_id": ${STATUS_WM_ID:-5},
  "work_mode": "$(json_escape "${STATUS_WM:-airplay}")",
  "network": {
    "type": "$(json_escape "$NET_TYPE")",
    "name": "$(json_escape "$NET_NAME")",
    "ip": "$(json_escape "$NET_IP")",
    "signal": ${NET_SIGNAL:-0},
    "interface": "$(json_escape "$NET_IF")",
    "speed": "$(json_escape "$NET_SPEED")"
  },
  "uptime": "$UPTIME",
  "memory": {
    "total_kb": $MEM_TOTAL,
    "available_kb": $MEM_AVAIL
  },
  "usb": {
    "mounted": $USB_MOUNTED,
    "device": "$(json_escape "$USB_DEV")",
    "name": "$(json_escape "$USB_NAME")",
    "label": "$(json_escape "$USB_LABEL")",
    "uuid": "$(json_escape "$USB_UUID")",
    "path": "$(json_escape "$USB_PATH")",
    "total": "$(json_escape "$USB_TOTAL")",
    "used": "$(json_escape "$USB_USED")",
    "free": "$(json_escape "$USB_FREE")",
    "percent": "$(json_escape "$USB_PERCENT")"
  },
  "dac": {
    "present": $CANONICAL_DAC_PRESENT,
    "name": "$(json_escape "$DAC_NAME")",
    "alsa_device": "$(json_escape "$DAC_ALSA_DEV")",
    "vid": "$(json_escape "$DAC_VID")",
    "pid": "$(json_escape "$DAC_PID")",
    "serial": "$(json_escape "$DAC_SERIAL")",
    "status": "$(json_escape "$STREAM_STATUS")",
    "rate": "$(json_escape "$SAMPLE_RATE")",
    "format": "$(json_escape "$AUDIO_FORMAT")"
  },
  "active_dac": "$(json_escape "$DAC_NAME")",
  "external_stream": {
    "active": $EXT_STREAM_ACTIVE,
    "service": "$(json_escape "$EXT_SERVICE")",
    "display_name": "$(json_escape "$EXT_DISP_NAME")",
    "format": "$(json_escape "$EXT_FORMAT")",
    "source": "$(json_escape "$EXT_SOURCE")"
  },
  "brightness": $BRIGHTNESS,
  "pure_audio": $IS_PURE_AUDIO,
  "has_cover": $HAS_COVER,
  "song_count": $SONG_COUNT
}
EOF
)
    echo "$STATUS_JSON"
    TMP_STATUS="${STATUS_CACHE_FILE}.tmp.$$.$RANDOM"
    echo "$STATUS_JSON" > "$TMP_STATUS" 2>/dev/null || true
    chmod 644 "$TMP_STATUS" 2>/dev/null || true
    mv -f "$TMP_STATUS" "$STATUS_CACHE_FILE" 2>/dev/null || true
    exit 0
fi

# 1.1 Canonical DAC Endpoint
if [ "$ACTION" = "get_dac" ] || [ "$ACTION" = "dac_info" ]; then
    echo "Content-Type: application/json"
    echo ""
    load_canonical_dac
    cat <<EOF
{
  "dac": {
    "present": $CANONICAL_DAC_PRESENT,
    "name": "$(json_escape "$DAC_NAME")",
    "alsa_device": "$(json_escape "$DAC_ALSA_DEV")",
    "vid": "$(json_escape "$DAC_VID")",
    "pid": "$(json_escape "$DAC_PID")",
    "serial": "$(json_escape "$DAC_SERIAL")"
  }
}
EOF
    exit 0
fi

# 2. Cover Art Endpoint (Fast Cache + Track Embedded First + Folder Fallback)
if [ "$ACTION" = "cover" ]; then
    FILE_PARAM=$(get_param "file")
    SIZE_PARAM=$(get_param "size")
    
    if [ -n "$FILE_PARAM" ]; then
        CACHE_DIR="/tmp/covers"
        mkdir -p "$CACHE_DIR" 2>/dev/null
        # Cap tmpfs cover cache so RAM never grows unbounded
        if [ "$(ls -1 "$CACHE_DIR" 2>/dev/null | wc -l)" -gt 100 ] 2>/dev/null; then
            ls -1t "$CACHE_DIR" 2>/dev/null | tail -n +71 | while IFS= read -r _old_c; do
                rm -f "$CACHE_DIR/$_old_c" 2>/dev/null || true
            done
        fi
        
        # Resolve real path (handling CUE virtual tracks, relative MPD paths, USB/ prefix)
        RESOLVED_PATH="$FILE_PARAM"
        if [ ! -e "$RESOLVED_PATH" ]; then
            CUE_BASE=$(echo "$FILE_PARAM" | sed -E 's/\.cue\/track[0-9]+/\.cue/i')
            if [ -f "$CUE_BASE" ]; then
                RESOLVED_PATH="$CUE_BASE"
            else
                CLEAN_P=$(echo "$FILE_PARAM" | sed -E 's|^/?USB/||' | sed -E 's/\.cue\/track[0-9]+/\.cue/i')
                for prefix in "/media/MUSIK" "/tmp/udisk0" "/tmp/udisk1" "/var/lib/mpd/music"; do
                    if [ -e "$prefix/$CLEAN_P" ]; then
                        RESOLVED_PATH="$prefix/$CLEAN_P"
                        break
                    fi
                done
            fi
        fi

        if [ -n "$RESOLVED_PATH" ]; then
            _safe_p=$(resolve_safe_audio_path "$RESOLVED_PATH" 2>/dev/null) || _safe_p=""
            RESOLVED_PATH="$_safe_p"
        fi

        # Track-specific cache file based on exact audio file path
        if [ -n "$RESOLVED_PATH" ] && [ -f "$RESOLVED_PATH" ]; then
            TRK_HASH=$(echo -n "$RESOLVED_PATH" | md5sum | cut -d' ' -f1 | head -c 16)
            TRK_CACHE="$CACHE_DIR/trk_${TRK_HASH}.jpg"
            THUMB_CACHE="$CACHE_DIR/thumb_${TRK_HASH}.jpg"
            
            # 1. Return cached thumbnail if requested
            if [ "$SIZE_PARAM" = "thumb" ] && [ -s "$THUMB_CACHE" ]; then
                echo "Content-Type: image/jpeg"
                echo "Cache-Control: public, max-age=604800, immutable"
                echo ""
                cat "$THUMB_CACHE"
                exit 0
            fi

            # 2. Return cached track embedded cover if exists and valid
            if [ -s "$TRK_CACHE" ]; then
                SERV_FILE="$TRK_CACHE"
                if [ "$SIZE_PARAM" = "thumb" ] && [ -s "$THUMB_CACHE" ]; then
                    SERV_FILE="$THUMB_CACHE"
                fi
                echo "Content-Type: image/jpeg"
                echo "Cache-Control: public, max-age=604800, immutable"
                echo ""
                cat "$SERV_FILE"
                exit 0
            fi
            
            # 3. Extract embedded artwork directly from this specific file
            detect_py_bin
            if [ -n "$PY_BIN" ] && [ -f "/usr/local/bin/fiio-cover-extract.py" ]; then
                "$PY_BIN" /usr/local/bin/fiio-cover-extract.py "$RESOLVED_PATH" "$TRK_CACHE" 2>/dev/null
            elif [ -x /usr/bin/ffmpeg ]; then
                ffmpeg -nostdin -y -i "$RESOLVED_PATH" -an -vcodec copy -frames:v 1 -update 1 "$TRK_CACHE" </dev/null >/dev/null 2>&1
            fi
            
            if [ "$SIZE_PARAM" = "thumb" ] && [ -s "$THUMB_CACHE" ]; then
                echo "Content-Type: image/jpeg"
                echo "Cache-Control: public, max-age=604800, immutable"
                echo ""
                cat "$THUMB_CACHE"
                exit 0
            elif [ -s "$TRK_CACHE" ]; then
                echo "Content-Type: image/jpeg"
                echo "Cache-Control: public, max-age=604800, immutable"
                echo ""
                cat "$TRK_CACHE"
                exit 0
            fi
        fi
        
        # 4. If file has no embedded artwork, check folder-level cover
        if [ -n "$RESOLVED_PATH" ]; then
        if [ -d "$RESOLVED_PATH" ]; then
            DIR_PATH="$RESOLVED_PATH"
        else
            DIR_PATH=$(dirname "$RESOLVED_PATH")
        fi
        
        DIR_HASH=$(echo -n "$DIR_PATH" | md5sum | cut -d' ' -f1 | head -c 16)
        ALB_CACHE="$CACHE_DIR/alb_${DIR_HASH}.jpg"
        ALB_THUMB="$CACHE_DIR/thumb_${DIR_HASH}.jpg"
        
        if [ "$SIZE_PARAM" = "thumb" ] && [ -s "$ALB_THUMB" ]; then
            echo "Content-Type: image/jpeg"
            echo "Cache-Control: public, max-age=604800, immutable"
            echo ""
            cat "$ALB_THUMB"
            exit 0
        fi
        
        if [ -s "$ALB_CACHE" ]; then
            echo "Content-Type: image/jpeg"
            echo "Cache-Control: public, max-age=604800, immutable"
            echo ""
            cat "$ALB_CACHE"
            exit 0
        fi
        
        # Standard folder image filenames
        for c in "Cover.jpg" "cover.jpg" "folder.jpg" "Folder.jpg" "front.jpg" "Front.jpg" "cover.png" "folder.png" "Cover.png" "album.jpg" "artwork.jpg" "cover.jpeg" "folder.jpeg"; do
            if [ -f "$DIR_PATH/$c" ] && resolve_safe_audio_path "$DIR_PATH/$c" >/dev/null 2>&1; then
                cp "$DIR_PATH/$c" "$ALB_CACHE" 2>/dev/null
                MIME="image/jpeg"
                case "$c" in *.png) MIME="image/png" ;; esac
                echo "Content-Type: $MIME"
                echo "Cache-Control: public, max-age=604800, immutable"
                echo ""
                cat "$DIR_PATH/$c"
                exit 0
            fi
        done
        
        # If directory has single image
        if [ -d "$RESOLVED_PATH" ]; then
            ANY_IMG=$(find "$DIR_PATH" -maxdepth 1 -type f \( -iname "*.jpg" -o -iname "*.jpeg" -o -iname "*.png" \) 2>/dev/null | head -n 1)
            if [ -n "$ANY_IMG" ] && [ -f "$ANY_IMG" ] && resolve_safe_audio_path "$ANY_IMG" >/dev/null 2>&1; then
                cp "$ANY_IMG" "$ALB_CACHE" 2>/dev/null
                MIME="image/jpeg"
                case "$ANY_IMG" in *.png) MIME="image/png" ;; esac
                echo "Content-Type: $MIME"
                echo "Cache-Control: public, max-age=604800, immutable"
                echo ""
                cat "$ANY_IMG"
                exit 0
            fi
        fi
        fi
    fi
    
    if [ -f "/usr/data/fiio/cover.jpg" ]; then
        echo "Content-Type: image/jpeg"
        echo "Cache-Control: public, max-age=86400"
        echo ""
        cat "/usr/data/fiio/cover.jpg"
        exit 0
    fi
    
    echo "Content-Type: image/svg+xml"
    echo "Cache-Control: public, max-age=86400"
    echo ""
    cat <<EOF
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">
  <defs>
    <radialGradient id="vinyl" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#181a20"/>
      <stop offset="40%" stop-color="#121316"/>
      <stop offset="70%" stop-color="#1c1e24"/>
      <stop offset="95%" stop-color="#0e0f12"/>
      <stop offset="100%" stop-color="#0a0a0c"/>
    </radialGradient>
    <linearGradient id="gold" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#f5d470"/>
      <stop offset="100%" stop-color="#d4af37"/>
    </linearGradient>
  </defs>
  <circle cx="200" cy="200" r="195" fill="url(#vinyl)" stroke="#333" stroke-width="2"/>
  <circle cx="200" cy="200" r="160" fill="none" stroke="#222" stroke-width="1"/>
  <circle cx="200" cy="200" r="130" fill="none" stroke="#252525" stroke-width="1"/>
  <circle cx="200" cy="200" r="100" fill="none" stroke="#222" stroke-width="1"/>
  <circle cx="200" cy="200" r="75" fill="#0d0e12" stroke="url(#gold)" stroke-width="3"/>
  <circle cx="200" cy="200" r="15" fill="#111" stroke="#444" stroke-width="2"/>
  <text x="200" y="195" fill="url(#gold)" font-family="system-ui, sans-serif" font-size="12" font-weight="700" letter-spacing="2" text-anchor="middle">FIIO ZENSTREAM</text>
  <text x="200" y="215" fill="#888" font-family="system-ui, sans-serif" font-size="9" letter-spacing="1" text-anchor="middle">AUDIOPHILE PRO</text>
</svg>
EOF
    exit 0
fi
# 3. Categories Summary Endpoint (Counts for All Tabs - Dynamic SQL)
if [ "$ACTION" = "categories_summary" ] || [ "$ACTION" = "categories" ]; then
    echo "Content-Type: application/json"
    echo ""
    FAV_COUNT=0
    REC_COUNT=0
    if [ -n "$USB_MOUNT" ] && [ -n "$DB_PATH" ] && [ -f "$DB_PATH" ]; then
        USER_COUNTS=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT (SELECT count(*) FROM MY_LOVE), (SELECT count(*) FROM RECENT_PLAY);" 2>/dev/null)
        FAV_COUNT=$(echo "$USER_COUNTS" | cut -d'|' -f1)
        REC_COUNT=$(echo "$USER_COUNTS" | cut -d'|' -f2)
        
        COUNTS_CACHE=""
        [ -n "$USB_MOUNT" ] && [ -s "$USB_MOUNT/.fiio/db/counts.cache" ] && COUNTS_CACHE="$USB_MOUNT/.fiio/db/counts.cache"
        [ -z "$COUNTS_CACHE" ] && [ -s "/dev/shm/counts.cache" ] && COUNTS_CACHE="/dev/shm/counts.cache"
        
        COUNTS=""
        [ -n "$COUNTS_CACHE" ] && COUNTS=$(cat "$COUNTS_CACHE" 2>/dev/null)
        if [ -z "$COUNTS" ]; then
            COUNTS=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT count(distinct ALBUM), count(distinct ARTIST), count(*), sum(case when SAMPLE_RATE > 48000 or BIT_PER_SAMPLE > 16 or IS_DSD = 1 then 1 else 0 end), sum(case when IS_DSD = 1 then 1 else 0 end) FROM SONG;" 2>/dev/null)
            if [ -n "$COUNTS" ]; then
                [ -n "$USB_MOUNT" ] && [ -d "$USB_MOUNT/.fiio/db" ] && echo "$COUNTS" > "$USB_MOUNT/.fiio/db/counts.cache" 2>/dev/null || true
                echo "$COUNTS" > "/dev/shm/counts.cache" 2>/dev/null || true
            fi
        fi
        ALB_CNT=$(echo "$COUNTS" | cut -d'|' -f1)
        ART_CNT=$(echo "$COUNTS" | cut -d'|' -f2)
        SNG_CNT=$(echo "$COUNTS" | cut -d'|' -f3)
        HRS_CNT=$(echo "$COUNTS" | cut -d'|' -f4)
        DSD_CNT=$(echo "$COUNTS" | cut -d'|' -f5)
        [ -z "$ALB_CNT" ] && ALB_CNT=0
        [ -z "$ART_CNT" ] && ART_CNT=0
        [ -z "$SNG_CNT" ] && SNG_CNT=0
        [ -z "$HRS_CNT" ] && HRS_CNT=0
        [ -z "$DSD_CNT" ] && DSD_CNT=0
        [ -z "$FAV_COUNT" ] && FAV_COUNT=0
        [ -z "$REC_COUNT" ] && REC_COUNT=0
        
        COLL_CNT=$(find "$USB_MOUNT" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | grep -vE '/(\.|\$|System|lost\+found)' | wc -l)
        [ -z "$COLL_CNT" ] && COLL_CNT=0
        
        echo "{\"total_songs\":$SNG_CNT,\"total_albums\":$ALB_CNT,\"total_artists\":$ART_CNT,\"albums\":$ALB_CNT,\"artists\":$ART_CNT,\"hires\":$HRS_CNT,\"dsd\":$DSD_CNT,\"collections\":$COLL_CNT,\"favorites\":$FAV_COUNT,\"recent\":$REC_COUNT}"
    else
        echo "{\"total_songs\":0,\"total_albums\":0,\"total_artists\":0,\"albums\":0,\"artists\":0,\"hires\":0,\"dsd\":0,\"collections\":0,\"favorites\":0,\"recent\":0}"
    fi
    exit 0
fi

# 4. Collections List Endpoint (Dynamic Top-Level USB Folders Detection)
if [ "$ACTION" = "collections" ]; then
    echo "Content-Type: application/json"
    echo ""
    if [ -z "$USB_MOUNT" ] || [ ! -d "$USB_MOUNT" ]; then
        echo "[]"
        exit 0
    fi
    NO_CACHE=$(get_param "nocache")
    if [ "$NO_CACHE" != "1" ] && [ -s "$USB_MOUNT/.fiio/db/collections.json" ]; then
        cat "$USB_MOUNT/.fiio/db/collections.json"
        exit 0
    fi
    UDISK_ROOT="$USB_MOUNT"
    
    COLLECTIONS_JSON="["
    FIRST=1
    if [ -d "$UDISK_ROOT" ]; then
        for d in "$UDISK_ROOT"/*; do
            if [ -d "$d" ]; then
                FNAME=$(basename "$d")
                case "$FNAME" in
                    lost+found|\$*|\.*|System*|System\ Volume\ Information) continue ;;
                esac
                F_ESC=$(echo "$FNAME" | sed "s/'/''/g")
                COUNT=0
                SAMPLE_PATH=""
                if [ -f "$DB_PATH" ]; then
                    INFO=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT count(*), coalesce(min(PATH), '') FROM SONG WHERE PATH LIKE '%/' || '$F_ESC' || '/%';" 2>/dev/null)
                    COUNT=$(echo "$INFO" | cut -d'|' -f1)
                    SAMPLE_PATH=$(echo "$INFO" | cut -d'|' -f2)
                fi
                [ -z "$COUNT" ] && COUNT=0
                [ "$COUNT" -eq 0 ] && continue
                [ $FIRST -eq 0 ] && COLLECTIONS_JSON="$COLLECTIONS_JSON,"
                FIRST=0
                F_JSON=$(json_escape "$FNAME")
                SP_JSON=$(json_escape "$SAMPLE_PATH")
                COLLECTIONS_JSON="$COLLECTIONS_JSON{\"folder\":\"$F_JSON\",\"title\":\"$F_JSON\",\"desc\":\"Collection $F_JSON\",\"count\":$COUNT,\"sample_path\":\"$SP_JSON\"}"
            fi
        done
    fi
    COLLECTIONS_JSON="$COLLECTIONS_JSON]"
    echo "$COLLECTIONS_JSON"
    exit 0
fi

# 5. Collection Songs (Songs inside a Specific Root Collection)
if [ "$ACTION" = "collection_songs" ]; then
    echo "Content-Type: application/json"
    echo ""
    FOLDER=$(get_param "folder")
    LIMIT=$(get_param "limit")
    case "$LIMIT" in ''|*[!0-9]*) LIMIT=200 ;; esac
    OFFSET=$(get_param "offset")
    case "$OFFSET" in ''|*[!0-9]*) OFFSET=0 ;; esac
    SEARCH=$(get_param "search")
    
    if [ -f "$DB_PATH" ] && [ -n "$FOLDER" ]; then
        F_ESC=$(echo "$FOLDER" | sed "s/'/''/g")
        WHERE_CLAUSE="WHERE PATH LIKE '%/' || '$F_ESC' || '/%'"
        if [ -n "$SEARCH" ]; then
            S_ESC=$(echo "$SEARCH" | sed "s/'/''/g")
            WHERE_CLAUSE="$WHERE_CLAUSE AND (TITLE LIKE '%$S_ESC%' OR NAME LIKE '%$S_ESC%' OR ARTIST LIKE '%$S_ESC%' OR ALBUM LIKE '%$S_ESC%')"
        fi
        /usr/bin/sqlite3 "$DB_PATH" "SELECT coalesce(json_group_array(json_object(
            'id', ID,
            'title', coalesce(nullif(TITLE, ''), NAME, 'Unknown Title'),
            'artist', coalesce(nullif(ARTIST, ''), 'Unknown Artist'),
            'album', coalesce(nullif(ALBUM, ''), 'Unknown Album'),
            'path', PATH,
            'duration', DURATION,
            'sample_rate', SAMPLE_RATE,
            'is_dsd', IS_DSD,
            'bits', BIT_PER_SAMPLE,
            'track', TRACK
        )), '[]') FROM (SELECT ID, TITLE, NAME, ARTIST, ALBUM, PATH, DURATION, SAMPLE_RATE, IS_DSD, BIT_PER_SAMPLE, TRACK FROM SONG $WHERE_CLAUSE ORDER BY PATH ASC LIMIT $LIMIT OFFSET $OFFSET);" 2>/dev/null
        exit 0
    fi
    echo "[]"
    exit 0
fi

# 6. Albums Gallery with Alphabet Filtering & Sorting
if [ "$ACTION" = "albums" ]; then
    echo "Content-Type: application/json"
    echo ""
    LIMIT=$(get_param "limit")
    case "$LIMIT" in ''|*[!0-9]*) LIMIT=80 ;; esac
    OFFSET=$(get_param "offset")
    case "$OFFSET" in ''|*[!0-9]*) OFFSET=0 ;; esac
    SEARCH=$(get_param "search")
    LETTER=$(get_param "letter")
    LETTER=$(echo "$LETTER" | tr -cd 'a-zA-Z0-9#')
    SORT=$(get_param "sort")
    
    if [ -f "$DB_PATH" ]; then
        WHERE_CLAUSE="WHERE ALBUM IS NOT NULL AND ALBUM != ''"
        
        if [ -n "$LETTER" ] && [ "$LETTER" != "all" ]; then
            if [ "$LETTER" = "num" ] || [ "$LETTER" = "#" ]; then
                WHERE_CLAUSE="$WHERE_CLAUSE AND (SUBSTR(ALBUM, 1, 1) GLOB '[0-9]*' OR SUBSTR(ALBUM, 1, 1) GLOB '[^a-zA-Z0-9]*')"
            else
                L_ESC=$(echo "$LETTER" | tr '[:lower:]' '[:upper:]')
                l_esc=$(echo "$LETTER" | tr '[:upper:]' '[:lower:]')
                WHERE_CLAUSE="$WHERE_CLAUSE AND (ALBUM LIKE '$L_ESC%' OR ALBUM LIKE '$l_esc%')"
            fi
        fi
        
        if [ -n "$SEARCH" ]; then
            S_ESC=$(echo "$SEARCH" | sed "s/'/''/g")
            S_LOWER=$(echo "$S_ESC" | tr '[:upper:]' '[:lower:]')
            if [ "$HAS_SEARCH_IDX" = "1" ]; then
                WHERE_CLAUSE="$WHERE_CLAUSE AND ALBUM IN (SELECT s.ALBUM FROM SONG_SEARCH ss JOIN SONG s ON s.ID = ss.ID WHERE ss.NORM_TEXT LIKE '%$S_LOWER%')"
            else
                WHERE_CLAUSE="$WHERE_CLAUSE AND (ALBUM LIKE '%$S_ESC%' OR ARTIST LIKE '%$S_ESC%')"
            fi
        fi
        
        ORDER_BY="ORDER BY c DESC"
        if [ "$SORT" = "az" ] || [ "$SORT" = "title" ]; then
            ORDER_BY="ORDER BY ALBUM ASC"
        elif [ "$SORT" = "artist" ]; then
            ORDER_BY="ORDER BY ARTIST ASC, ALBUM ASC"
        fi
        
        /usr/bin/sqlite3 "$DB_PATH" "SELECT coalesce(json_group_array(json_object(
            'album', ALBUM,
            'name', ALBUM,
            'artist', coalesce(nullif(ARTIST, ''), 'Various Artists'),
            'count', c,
            'path', min_p
        )), '[]') FROM (SELECT ALBUM, coalesce(nullif(ARTIST, ''), 'Various Artists') as ARTIST, count(*) as c, min(PATH) as min_p FROM SONG $WHERE_CLAUSE GROUP BY ALBUM, ARTIST $ORDER_BY LIMIT $LIMIT OFFSET $OFFSET);" 2>/dev/null
        exit 0
    fi
    echo "[]"
    exit 0
fi

# 7. Album Detail Endpoint (International Standard Album Page)
if [ "$ACTION" = "album_detail" ]; then
    echo "Content-Type: application/json"
    echo ""
    ALBUM=$(get_param "album")
    ARTIST=$(get_param "artist")
    if [ -f "$DB_PATH" ] && [ -n "$ALBUM" ]; then
        A_ESC=$(echo "$ALBUM" | sed "s/'/''/g")
        AR_ESC=$(echo "$ARTIST" | sed "s/'/''/g")
        
        FILTER="WHERE ALBUM = '$A_ESC'"
        case "$ARTIST" in
            ""|"Various Artists"|"Unknown Artist"|"Nhiều nghệ sĩ"|"Nhiều Nghệ Sĩ"|"Nghệ sĩ không rõ"|"Chưa rõ nghệ sĩ"|"V.A.")
                ;;
            *)
                FILTER="$FILTER AND ARTIST = '$AR_ESC'"
                ;;
        esac
        
        /usr/bin/sqlite3 "$DB_PATH" "SELECT json_object(
            'album', '$A_ESC',
            'total_tracks', count(*),
            'total_duration', sum(DURATION),
            'artist', coalesce(nullif(min(ARTIST), ''), 'Various Artists'),
            'path', min(PATH),
            'songs', json_group_array(json_object(
                'id', ID,
                'title', coalesce(nullif(TITLE, ''), NAME, 'Unknown Title'),
                'artist', coalesce(nullif(ARTIST, ''), 'Unknown Artist'),
                'album', ALBUM,
                'path', PATH,
                'duration', DURATION,
                'sample_rate', SAMPLE_RATE,
                'is_dsd', IS_DSD,
                'bits', BIT_PER_SAMPLE,
                'track', TRACK
            ))
        ) FROM (SELECT * FROM SONG $FILTER ORDER BY PATH ASC, cast(TRACK as integer) ASC, ID ASC);" 2>/dev/null
        exit 0
    fi
    echo "{}"
    exit 0
fi

# 8. Artists Gallery with Alphabet Filtering & Sorting
if [ "$ACTION" = "artists" ]; then
    echo "Content-Type: application/json"
    echo ""
    LIMIT=$(get_param "limit")
    case "$LIMIT" in ''|*[!0-9]*) LIMIT=80 ;; esac
    OFFSET=$(get_param "offset")
    case "$OFFSET" in ''|*[!0-9]*) OFFSET=0 ;; esac
    SEARCH=$(get_param "search")
    LETTER=$(get_param "letter")
    LETTER=$(echo "$LETTER" | tr -cd 'a-zA-Z0-9#')
    SORT=$(get_param "sort")
    
    if [ -f "$DB_PATH" ]; then
        WHERE_CLAUSE="WHERE ARTIST IS NOT NULL AND ARTIST != ''"
        
        if [ -n "$LETTER" ] && [ "$LETTER" != "all" ]; then
            if [ "$LETTER" = "num" ] || [ "$LETTER" = "#" ]; then
                WHERE_CLAUSE="$WHERE_CLAUSE AND (SUBSTR(ARTIST, 1, 1) GLOB '[0-9]*' OR SUBSTR(ARTIST, 1, 1) GLOB '[^a-zA-Z0-9]*')"
            else
                L_ESC=$(echo "$LETTER" | tr '[:lower:]' '[:upper:]')
                l_esc=$(echo "$LETTER" | tr '[:upper:]' '[:lower:]')
                WHERE_CLAUSE="$WHERE_CLAUSE AND (ARTIST LIKE '$L_ESC%' OR ARTIST LIKE '$l_esc%')"
            fi
        fi
        
        if [ -n "$SEARCH" ]; then
            S_ESC=$(echo "$SEARCH" | sed "s/'/''/g")
            S_LOWER=$(echo "$S_ESC" | tr '[:upper:]' '[:lower:]')
            if [ "$HAS_SEARCH_IDX" = "1" ]; then
                WHERE_CLAUSE="$WHERE_CLAUSE AND (ARTIST IN (SELECT s.ARTIST FROM SONG_SEARCH ss JOIN SONG s ON s.ID = ss.ID WHERE ss.NORM_TEXT LIKE '%$S_LOWER%') OR ARTIST LIKE '%$S_ESC%')"
            else
                WHERE_CLAUSE="$WHERE_CLAUSE AND (ARTIST LIKE '%$S_ESC%')"
            fi
        fi
        
        ORDER_BY="ORDER BY c DESC"
        if [ "$SORT" = "az" ] || [ "$SORT" = "name" ]; then
            ORDER_BY="ORDER BY ARTIST ASC"
        fi
        
        /usr/bin/sqlite3 "$DB_PATH" "SELECT coalesce(json_group_array(json_object(
            'artist', ARTIST,
            'count', c,
            'path', min_p
        )), '[]') FROM (SELECT ARTIST, count(*) as c, min(PATH) as min_p FROM SONG $WHERE_CLAUSE GROUP BY ARTIST $ORDER_BY LIMIT $LIMIT OFFSET $OFFSET);" 2>/dev/null
        exit 0
    fi
    echo "[]"
    exit 0
fi

# 9. Artist Detail Endpoint (International Standard Artist Page with Discography & Songs)
if [ "$ACTION" = "artist_detail" ]; then
    echo "Content-Type: application/json"
    echo ""
    ARTIST=$(get_param "artist")
    if [ -f "$DB_PATH" ] && [ -n "$ARTIST" ]; then
        AR_ESC=$(echo "$ARTIST" | sed "s/'/''/g")
        /usr/bin/sqlite3 "$DB_PATH" "SELECT json_object(
            'artist', '$AR_ESC',
            'total_tracks', (SELECT count(*) FROM SONG WHERE ARTIST = '$AR_ESC'),
            'sample_path', (SELECT min(PATH) FROM SONG WHERE ARTIST = '$AR_ESC'),
            'albums', (SELECT coalesce(json_group_array(json_object('album', ALBUM, 'count', c, 'path', min_p)), '[]') FROM (SELECT ALBUM, count(*) as c, min(PATH) as min_p FROM SONG WHERE ARTIST = '$AR_ESC' AND ALBUM NOT IN ('未知专辑', 'Unknown Album', '') GROUP BY ALBUM ORDER BY ALBUM ASC)),
            'songs', (SELECT coalesce(json_group_array(json_object('id', ID, 'title', coalesce(nullif(TITLE, ''), NAME), 'album', ALBUM, 'artist', ARTIST, 'path', PATH, 'duration', DURATION, 'sample_rate', SAMPLE_RATE, 'is_dsd', IS_DSD, 'bits', BIT_PER_SAMPLE, 'track', TRACK)), '[]') FROM (SELECT * FROM SONG WHERE ARTIST = '$AR_ESC' ORDER BY ALBUM ASC, cast(TRACK as integer) ASC, PATH ASC))
        );" 2>/dev/null
        exit 0
    fi
    echo "{}"
    exit 0
fi

# 9b. Song Detail Endpoint (Audiophile Technical Metadata Inspector)
if [ "$ACTION" = "song_detail" ] || [ "$ACTION" = "track_detail" ]; then
    echo "Content-Type: application/json"
    echo ""
    TRACK_ID=$(get_param "id")
    case "$TRACK_ID" in ''|*[!0-9]*) TRACK_ID="" ;; esac
    TRACK_PATH=$(get_param "path")
    
    # Auto-detect currently playing song from MPD if no ID and no PATH passed
    if [ -z "$TRACK_ID" ] && [ -z "$TRACK_PATH" ]; then
        CUR_REL_FILE=$(mpc -f "%file%" current 2>/dev/null)
        [ -z "$CUR_REL_FILE" ] && CUR_REL_FILE=$(mpc playlist -f "%file%" 2>/dev/null | head -n 1)
        if [ -n "$CUR_REL_FILE" ]; then
            CLEAN_RP=$(echo "$CUR_REL_FILE" | sed -E 's|^/?USB/||')
            CUE_CLEAN=$(echo "$CLEAN_RP" | sed -E 's/\.cue\/track[0-9]+/\.cue/i')
            if [ -f "$DB_PATH" ]; then
                RP_ESC=$(echo "$CLEAN_RP" | sed "s/'/''/g")
                MATCH_ID=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT ID FROM SONG WHERE PATH LIKE '%/$RP_ESC' OR PATH LIKE '%$RP_ESC' LIMIT 1;" 2>/dev/null)
                if [ -z "$MATCH_ID" ]; then
                    CUE_ESC=$(echo "$CUE_CLEAN" | sed "s/'/''/g")
                    MATCH_ID=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT ID FROM SONG WHERE PATH LIKE '%/$CUE_ESC' OR PATH LIKE '%$CUE_ESC' LIMIT 1;" 2>/dev/null)
                fi
                if [ -n "$MATCH_ID" ]; then
                    TRACK_ID="$MATCH_ID"
                fi
            fi
            if [ -z "$TRACK_ID" ]; then
                for prefix in "/media/MUSIK" "/tmp/udisk0" "/tmp/udisk1" "/var/lib/mpd/music"; do
                    if [ -e "$prefix/$CLEAN_RP" ]; then
                        TRACK_PATH="$prefix/$CLEAN_RP"
                        break
                    elif [ -e "$prefix/$CUE_CLEAN" ]; then
                        TRACK_PATH="$prefix/$CUE_CLEAN"
                        break
                    fi
                done
            fi
        fi
    fi
    
    # Active DAC Detection: Prioritize dynamically resolved USB DAC from canonical registry
    load_canonical_dac
    if [ "$CANONICAL_DAC_PRESENT" = "true" ]; then
        DAC_IDENT="${DAC_ALSA_DEV:-hw:1,0}"
        DAC_INFO="$DAC_NAME ($DAC_IDENT)"
    elif [ -n "$INTERNAL_CARD" ] || [ -n "$INTERNAL_ID" ]; then
        INT_IDENT="${INTERNAL_ALSA_IDENT:-hw:0,0}"
        INT_NAME="${INTERNAL_NAME:-Internal Audio Out}"
        DAC_INFO="$INT_NAME ($INT_IDENT)"
    else
        DAC_INFO="No USB DAC Connected"
    fi

    if [ -f "$DB_PATH" ]; then
        FILTER=""
        if [ -n "$TRACK_ID" ]; then
            FILTER="WHERE ID = $TRACK_ID"
        elif [ -n "$TRACK_PATH" ]; then
            P_ESC=$(echo "$TRACK_PATH" | sed "s/'/''/g")
            FILTER="WHERE PATH = '$P_ESC'"
        fi
        
        if [ -n "$FILTER" ]; then
            ROW=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT json_object(
                'id', ID,
                'title', coalesce(nullif(TITLE, ''), NAME, 'Unknown Title'),
                'artist', coalesce(nullif(ARTIST, ''), 'Unknown Artist'),
                'album', coalesce(nullif(ALBUM, ''), 'Single / Unknown Album'),
                'genre', coalesce(nullif(GENRE, ''), 'Audiophile'),
                'disc', coalesce(nullif(DISC, ''), '1'),
                'track', coalesce(nullif(TRACK, ''), '1'),
                'duration', DURATION,
                'sample_rate', SAMPLE_RATE,
                'bits', BIT_PER_SAMPLE,
                'channels', CHANNELS,
                'bit_rate', BIT_RATE,
                'is_dsd', IS_DSD,
                'is_iso', IS_ISO,
                'is_cue', IS_CUE,
                'path', PATH
            ) FROM SONG $FILTER LIMIT 1;" 2>/dev/null)
            
            if [ -n "$ROW" ] && [ "$ROW" != "" ]; then
                ACTUAL_PATH=$(echo "$ROW" | grep -o '"path":"[^"]*"' | head -n1 | cut -d'"' -f4)
                FILE_SIZE="Unknown"
                if [ -n "$ACTUAL_PATH" ] && [ -f "$ACTUAL_PATH" ]; then
                    FILE_SIZE=$(ls -lh "$ACTUAL_PATH" 2>/dev/null | awk '{print $5}')
                fi
                EXT=$(echo "$ACTUAL_PATH" | awk -F. '{print toupper($NF)}')
                SD_BP=false
                if [ -f "$CONFIG_FILE" ] && grep -q '"vol_mode"[[:space:]]*:[[:space:]]*"bitperfect"' "$CONFIG_FILE" 2>/dev/null && ! grep -q '"resample_mode"[[:space:]]*:[[:space:]]*"fixed_' "$CONFIG_FILE" 2>/dev/null; then
                    SD_BP=true
                fi
                
                cat <<EOF
{
  "status": "ok",
  "data": $ROW,
  "file_size": "$(json_escape "$FILE_SIZE")",
  "codec": "$(json_escape "$EXT")",
  "dac": "$(json_escape "$DAC_INFO")",
  "bitperfect": $SD_BP
}
EOF
                exit 0
            fi
        fi
    fi
    
    # Fallback when file exists on disk but is not in SQLite database
    if [ -n "$TRACK_PATH" ] && resolve_safe_audio_path "$TRACK_PATH" >/dev/null 2>&1 && [ -f "$TRACK_PATH" ]; then
        FILE_SIZE=$(ls -lh "$TRACK_PATH" 2>/dev/null | awk '{print $5}')
        EXT=$(echo "$TRACK_PATH" | awk -F. '{print toupper($NF)}')
        T_BASE=$(basename "$TRACK_PATH")
        IS_DSD=0
        case "$EXT" in
            DSF|DFF|ISO) IS_DSD=1 ;;
        esac
        SD_BP=false
        if [ -f "$CONFIG_FILE" ] && grep -q '"vol_mode"[[:space:]]*:[[:space:]]*"bitperfect"' "$CONFIG_FILE" 2>/dev/null && ! grep -q '"resample_mode"[[:space:]]*:[[:space:]]*"fixed_' "$CONFIG_FILE" 2>/dev/null; then
            SD_BP=true
        fi
        cat <<EOF
{
  "status": "ok",
  "data": {
    "id": 0,
    "title": "$(json_escape "$T_BASE")",
    "artist": "Unknown Artist",
    "album": "Unknown Album",
    "genre": "",
    "disc": "1",
    "track": "1",
    "duration": 0,
    "sample_rate": 0,
    "bits": 0,
    "channels": 0,
    "bit_rate": 0,
    "is_dsd": $IS_DSD,
    "is_iso": 0,
    "is_cue": 0,
    "path": "$(json_escape "$TRACK_PATH")"
  },
  "file_size": "$(json_escape "$FILE_SIZE")",
  "codec": "$(json_escape "$EXT")",
  "dac": "$(json_escape "$DAC_INFO")",
  "bitperfect": $SD_BP
}
EOF
        exit 0
    fi
    echo "{\"status\": \"error\", \"message\": \"Không tìm thấy thông tin bài hát\"}"
    exit 0
fi
# 9c. Play All Songs of Artist via MPD
if [ "$ACTION" = "play_artist" ]; then
    echo "Content-Type: application/json"
    echo ""
    ARTIST=$(get_param "artist")
    if [ -f "$DB_PATH" ] && [ -n "$ARTIST" ]; then
        AR_ESC=$(echo "$ARTIST" | sed "s/'/''/g")
        if command -v mpc >/dev/null 2>&1; then
            mpc clear >/dev/null 2>&1
            /usr/bin/sqlite3 "$DB_PATH" "SELECT PATH FROM SONG WHERE ARTIST = '$AR_ESC' ORDER BY ALBUM ASC, cast(TRACK as integer) ASC, ID ASC LIMIT 200;" 2>/dev/null | while read -r line; do
                RP=$(echo "$line" | sed 's|^/media/MUSIK/||' | sed 's|^/tmp/udisk[01]/||')
                mpc add "USB/$RP" >/dev/null 2>&1
            done
            mpc play >/dev/null 2>&1
        elif [ -n "$LOCAL_PLAYER" ]; then
            _Q_TMP="/dev/shm/fiio_lp_q_$$"
            /usr/bin/sqlite3 "$DB_PATH" "SELECT PATH FROM SONG WHERE ARTIST = '$AR_ESC' ORDER BY ALBUM ASC, cast(TRACK as integer) ASC, ID ASC LIMIT 200;" 2>/dev/null > "$_Q_TMP"
            if [ -s "$_Q_TMP" ] && run_privileged "$LOCAL_PLAYER" play_queue "$_Q_TMP" 0 >/dev/null 2>&1; then
                rm -f "$_Q_TMP" 2>/dev/null || true
            else
                rm -f "$_Q_TMP" 2>/dev/null || true
                echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'Failed to play artist tracks' 'Không thể phát danh sách bài hát của nghệ sĩ')")\"}"
                exit 0
            fi
        else
            echo "{\"status\": \"error\", \"code\": \"player_unavailable\", \"message\": \"$(json_escape "$(msg_l 'Internal local player unavailable' 'Trình phát nội bộ không khả dụng')")\"}"
            exit 0
        fi
        echo "{\"status\": \"ok\", \"message\": \"$(json_escape "$(msg_l 'Queued artist tracks' 'Đã nạp toàn bộ danh mục bài hát của ca sĩ vào hàng đợi!')")\", \"artist\": \"$(json_escape "$ARTIST")\"}"
        exit 0
    fi
    echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'No tracks found for artist' 'Không tìm thấy bài hát của ca sĩ')")\"}"
    exit 0
fi

# 10. Hi-Res & DSD Master Endpoint
if [ "$ACTION" = "hires" ]; then
    echo "Content-Type: application/json"
    echo ""
    TYPE=$(get_param "type")
    LIMIT=$(get_param "limit")
    case "$LIMIT" in ''|*[!0-9]*) LIMIT=150 ;; esac
    OFFSET=$(get_param "offset")
    case "$OFFSET" in ''|*[!0-9]*) OFFSET=0 ;; esac
    SEARCH=$(get_param "search")
    
    if [ -f "$DB_PATH" ]; then
        if [ "$TYPE" = "dsd" ]; then
            WHERE_CLAUSE="WHERE IS_DSD = 1"
        elif [ "$TYPE" = "192k" ]; then
            WHERE_CLAUSE="WHERE (IS_DSD = 0 OR IS_DSD IS NULL) AND SAMPLE_RATE >= 192000"
        elif [ "$TYPE" = "96k" ]; then
            WHERE_CLAUSE="WHERE (IS_DSD = 0 OR IS_DSD IS NULL) AND SAMPLE_RATE >= 88200 AND SAMPLE_RATE < 192000"
        elif [ "$TYPE" = "pcm" ]; then
            WHERE_CLAUSE="WHERE (IS_DSD = 0 OR IS_DSD IS NULL) AND (SAMPLE_RATE > 48000 OR BIT_PER_SAMPLE > 16)"
        else
            WHERE_CLAUSE="WHERE IS_DSD = 1 OR SAMPLE_RATE > 48000 OR BIT_PER_SAMPLE > 16"
        fi
        
        if [ -n "$SEARCH" ]; then
            S_ESC=$(echo "$SEARCH" | sed "s/'/''/g")
            S_LOWER=$(echo "$S_ESC" | tr '[:upper:]' '[:lower:]')
            if [ "$HAS_SEARCH_IDX" = "1" ]; then
                WHERE_CLAUSE="$WHERE_CLAUSE AND ID IN (SELECT ID FROM SONG_SEARCH WHERE NORM_TEXT LIKE '%$S_LOWER%')"
            else
                WHERE_CLAUSE="$WHERE_CLAUSE AND (TITLE LIKE '%$S_ESC%' OR NAME LIKE '%$S_ESC%' OR ARTIST LIKE '%$S_ESC%' OR ALBUM LIKE '%$S_ESC%')"
            fi
        fi
        
        /usr/bin/sqlite3 "$DB_PATH" "SELECT coalesce(json_group_array(json_object(
            'id', ID,
            'title', coalesce(nullif(TITLE, ''), NAME, 'Unknown Title'),
            'artist', coalesce(nullif(ARTIST, ''), 'Unknown Artist'),
            'album', coalesce(nullif(ALBUM, ''), 'Unknown Album'),
            'path', PATH,
            'duration', DURATION,
            'sample_rate', SAMPLE_RATE,
            'is_dsd', IS_DSD,
            'bits', BIT_PER_SAMPLE,
            'track', TRACK
        )), '[]') FROM (SELECT ID, TITLE, NAME, ARTIST, ALBUM, PATH, DURATION, SAMPLE_RATE, IS_DSD, BIT_PER_SAMPLE, TRACK FROM SONG $WHERE_CLAUSE ORDER BY IS_DSD DESC, SAMPLE_RATE DESC, BIT_PER_SAMPLE DESC LIMIT $LIMIT OFFSET $OFFSET);" 2>/dev/null
        exit 0
    fi
    echo "[]"
    exit 0
fi

# 11. Master Tracks Library (All 22,569 Songs Searchable & Sortable)
if [ "$ACTION" = "wifi_saved" ] || [ "$ACTION" = "wifi_reconnect" ]; then
    echo "Content-Type: application/json"
    echo ""
    # This action sits before the global WIFI_MGR resolution — resolve locally
    WMGR=""
    for w in /usr/data/fiio/scripts/fiio-wifi-watchdog.sh /usr/local/bin/fiio-wifi-watchdog.sh "$SCRIPT_DIR/../../scripts/fiio-wifi-watchdog.sh"; do
        [ -x "$w" ] && WMGR="$w" && break
    done
    if [ "$ACTION" = "wifi_saved" ]; then
        if [ -n "$WMGR" ]; then
            run_privileged "$WMGR" saved_wifi
        else
            printf '{"ssid":"","has_password":false}\n'
        fi
    else
        if [ -n "$WMGR" ] && "$WMGR" 2>/dev/null | grep -q "reconnect_saved"; then
            run_privileged "$WMGR" reconnect_saved
        else
            printf '{"status":"error","message":"Wi-Fi manager not supported"}\n'
        fi
    fi
    exit 0
fi

if [ "$ACTION" = "browse" ]; then
    echo "Content-Type: application/json"
    echo ""
    BROWSE_PATH=$(get_param "path")
    [ -z "$BROWSE_PATH" ] && BROWSE_PATH="$USB_MOUNT"
    [ -z "$BROWSE_PATH" ] && BROWSE_PATH="/media/MUSIK"
    if [ ! -d "$BROWSE_PATH" ] || ! resolve_safe_audio_path "$BROWSE_PATH" >/dev/null 2>&1; then
        printf '{"status":"error","message":"Invalid or missing path"}\n'
        exit 0
    fi
    PARENT=$(dirname "$BROWSE_PATH")
    printf '{"status":"ok","path":"%s","parent":"%s","folders":[' "$(json_escape "$BROWSE_PATH")" "$(json_escape "$PARENT")"
    _bf=1
    for _d in "$BROWSE_PATH"/*/; do
        [ -d "$_d" ] || continue
        _n=${_d%/}; _n=${_n##*/}
        case "$_n" in .*|'$RECYCLE.BIN'|'System Volume Information') continue ;; esac
        [ $_bf -eq 0 ] && printf ','
        printf '{"name":"%s"}' "$(json_escape "$_n")"
        _bf=0
    done
    printf '],"tracks":['
    _bf=1
    for _f in "$BROWSE_PATH"/*; do
        [ -f "$_f" ] || continue
        case "${_f##*.}" in
            flac|FLAC|mp3|MP3|wav|WAV|m4a|M4A|aac|AAC|dsf|DSF|dff|DFF|ape|APE|ogg|OGG|wv|WV|aiff|AIFF) ;;
            *) continue ;;
        esac
        [ $_bf -eq 0 ] && printf ','
        printf '{"name":"%s","path":"%s"}' "$(json_escape "${_f##*/}")" "$(json_escape "$_f")"
        _bf=0
    done
    printf ']}\n'
    exit 0
fi

if [ "$ACTION" = "library" ]; then
    echo "Content-Type: application/json"
    echo ""
    LIMIT=$(get_param "limit")
    case "$LIMIT" in ''|*[!0-9]*) LIMIT=500 ;; esac
    OFFSET=$(get_param "offset")
    case "$OFFSET" in ''|*[!0-9]*) OFFSET=0 ;; esac
    SEARCH=$(get_param "search")
    SORT=$(get_param "sort")
    
    if [ -f "$DB_PATH" ] && [ -x /usr/bin/sqlite3 ]; then
        if [ -n "$SEARCH" ]; then
            SEARCH_CLEAN=$(echo "$SEARCH" | sed "s/'/''/g")
            SEARCH_LOWER=$(echo "$SEARCH_CLEAN" | tr '[:upper:]' '[:lower:]')
            if [ "$HAS_SEARCH_IDX" = "1" ]; then
                SQL_WHERE="WHERE ID IN (SELECT ID FROM SONG_SEARCH WHERE NORM_TEXT LIKE '%$SEARCH_LOWER%')"
            else
                SQL_WHERE="WHERE TITLE LIKE '%$SEARCH_CLEAN%' OR NAME LIKE '%$SEARCH_CLEAN%' OR ARTIST LIKE '%$SEARCH_CLEAN%' OR ALBUM LIKE '%$SEARCH_CLEAN%'"
            fi
        else
            SQL_WHERE=""
        fi
        
        ORDER_BY="ORDER BY ID ASC"
        if [ "$SORT" = "title" ]; then
            ORDER_BY="ORDER BY TITLE ASC"
        elif [ "$SORT" = "artist" ]; then
            ORDER_BY="ORDER BY ARTIST ASC"
        elif [ "$SORT" = "album" ]; then
            ORDER_BY="ORDER BY ALBUM ASC"
        elif [ "$SORT" = "duration" ]; then
            ORDER_BY="ORDER BY DURATION DESC"
        fi
        
        /usr/bin/sqlite3 "$DB_PATH" "SELECT coalesce(json_group_array(json_object(
            'id', ID,
            'title', coalesce(nullif(TITLE, ''), NAME, 'Unknown Title'),
            'artist', coalesce(nullif(ARTIST, ''), 'Unknown Artist'),
            'album', coalesce(nullif(ALBUM, ''), 'Unknown Album'),
            'path', PATH,
            'duration', DURATION,
            'sample_rate', SAMPLE_RATE,
            'is_dsd', IS_DSD,
            'bits', BIT_PER_SAMPLE,
            'track', TRACK
        )), '[]') FROM (SELECT ID, TITLE, NAME, ARTIST, ALBUM, PATH, DURATION, SAMPLE_RATE, IS_DSD, BIT_PER_SAMPLE, TRACK FROM SONG $SQL_WHERE $ORDER_BY LIMIT $LIMIT OFFSET $OFFSET);" 2>/dev/null
        exit 0
    fi
    
    echo "[]"
    exit 0
fi

# 11b. Smart Favorites / MY_LOVE Toggle Endpoint
if [ "$ACTION" = "favorite_toggle" ]; then
    echo "Content-Type: application/json"
    echo ""
    TRACK_PATH=$(get_param "path")
    TRACK_ID=$(get_param "id")
    
    if [ -f "$DB_PATH" ]; then
        CLEAN_P=$(echo "$TRACK_PATH" | sed "s/'/''/g")
        CLEAN_NORM=$(echo "$CLEAN_P" | sed 's|/tmp/udisk0/|/tmp/udisk1/|g')
        
        TARGET_PATH=""
        if [ -n "$CLEAN_P" ]; then
            TARGET_PATH=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT PATH FROM SONG WHERE PATH = '$CLEAN_P' OR PATH = '$CLEAN_NORM' LIMIT 1;" 2>/dev/null)
        fi
        if [ -z "$TARGET_PATH" ] && [ -n "$TRACK_ID" ] && [ "$TRACK_ID" -gt 0 ] 2>/dev/null; then
            TARGET_PATH=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT PATH FROM SONG WHERE ID = $TRACK_ID UNION SELECT PATH FROM LIST_SONG_0 WHERE ID = $TRACK_ID LIMIT 1;" 2>/dev/null)
        fi
        
        if [ -n "$TARGET_PATH" ]; then
            TP_ESC=$(echo "$TARGET_PATH" | sed "s/'/''/g")
            EXISTING_ID=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT ID FROM MY_LOVE WHERE PATH = '$TP_ESC' LIMIT 1;" 2>/dev/null)
            
            if [ -n "$EXISTING_ID" ]; then
                /usr/bin/sqlite3 "$DB_PATH" "DELETE FROM MY_LOVE WHERE ID = $EXISTING_ID;" 2>/dev/null
                FAV_COUNT=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT count(*) FROM MY_LOVE;" 2>/dev/null || echo 0)
                echo "{\"status\": \"ok\", \"is_fav\": false, \"fav_count\": $FAV_COUNT, \"message\": \"Đã xóa khỏi Danh Sách Yêu Thích\"}"
                exit 0
            else
                /usr/bin/sqlite3 "$DB_PATH" "INSERT OR REPLACE INTO MY_LOVE (PATH, NAME, TITLE, ALBUM, ARTIST, GENRE, DISC, TRACK, IS_CUE, IS_ISO, IS_DSD, OFFSET, DURATION, ADD_TIME, SAMPLE_RATE, BIT_PER_SAMPLE, CHANNELS, BIT_RATE) SELECT PATH, NAME, TITLE, ALBUM, ARTIST, GENRE, DISC, TRACK, IS_CUE, IS_ISO, IS_DSD, OFFSET, DURATION, strftime('%s','now'), SAMPLE_RATE, BIT_PER_SAMPLE, CHANNELS, BIT_RATE FROM SONG WHERE PATH = '$TP_ESC' LIMIT 1;" 2>/dev/null
                FAV_COUNT=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT count(*) FROM MY_LOVE;" 2>/dev/null || echo 0)
                echo "{\"status\": \"ok\", \"is_fav\": true, \"fav_count\": $FAV_COUNT, \"message\": \"Đã thêm vào Danh Sách Yêu Thích\"}"
                exit 0
            fi
        fi
    fi
    echo "{\"status\": \"error\", \"message\": \"Không tìm thấy bài hát để cập nhật Yêu Thích\"}"
    exit 0
fi

# 11c. Favorites List Endpoint (Dynamic SQLite MY_LOVE)
if [ "$ACTION" = "favorites" ]; then
    echo "Content-Type: application/json"
    echo ""
    LIMIT=$(get_param "limit")
    case "$LIMIT" in ''|*[!0-9]*) LIMIT=100 ;; esac
    OFFSET=$(get_param "offset")
    case "$OFFSET" in ''|*[!0-9]*) OFFSET=0 ;; esac
    SEARCH=$(get_param "search")
    
    if [ -f "$DB_PATH" ]; then
        SQL_WHERE=""
        if [ -n "$SEARCH" ]; then
            SEARCH_CLEAN=$(echo "$SEARCH" | sed "s/'/''/g")
            SEARCH_LOWER=$(echo "$SEARCH_CLEAN" | tr '[:upper:]' '[:lower:]')
            if [ "$HAS_SEARCH_IDX" = "1" ]; then
                SQL_WHERE="WHERE PATH IN (SELECT s.PATH FROM SONG_SEARCH ss JOIN SONG s ON s.ID = ss.ID WHERE ss.NORM_TEXT LIKE '%$SEARCH_LOWER%')"
            else
                SQL_WHERE="WHERE TITLE LIKE '%$SEARCH_CLEAN%' OR NAME LIKE '%$SEARCH_CLEAN%' OR ARTIST LIKE '%$SEARCH_CLEAN%' OR ALBUM LIKE '%$SEARCH_CLEAN%'"
            fi
        fi
        /usr/bin/sqlite3 "$DB_PATH" "SELECT coalesce(json_group_array(json_object(
            'id', ID,
            'title', coalesce(nullif(TITLE, ''), NAME, 'Unknown Title'),
            'artist', coalesce(nullif(ARTIST, ''), 'Unknown Artist'),
            'album', coalesce(nullif(ALBUM, ''), 'Unknown Album'),
            'path', PATH,
            'duration', DURATION,
            'sample_rate', SAMPLE_RATE,
            'is_dsd', IS_DSD,
            'bits', BIT_PER_SAMPLE,
            'track', TRACK,
            'is_fav', 1
        )), '[]') FROM (SELECT ID, TITLE, NAME, ARTIST, ALBUM, PATH, DURATION, SAMPLE_RATE, IS_DSD, BIT_PER_SAMPLE, TRACK FROM MY_LOVE $SQL_WHERE ORDER BY ID DESC LIMIT $LIMIT OFFSET $OFFSET);" 2>/dev/null
        exit 0
    fi
    echo "[]"
    exit 0
fi

# 11d. Recent Tracks Endpoint (Last 100 Dynamic Tracks)
if [ "$ACTION" = "recent" ]; then
    echo "Content-Type: application/json"
    echo ""
    LIMIT=$(get_param "limit")
    case "$LIMIT" in ''|*[!0-9]*) LIMIT=100 ;; esac
    OFFSET=$(get_param "offset")
    case "$OFFSET" in ''|*[!0-9]*) OFFSET=0 ;; esac
    
    if [ -f "$DB_PATH" ]; then
        _rec_out=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT coalesce(json_group_array(json_object(
            'id', s.ID,
            'title', coalesce(nullif(s.TITLE, ''), s.NAME, 'Unknown Title'),
            'artist', coalesce(nullif(s.ARTIST, ''), 'Unknown Artist'),
            'album', coalesce(nullif(s.ALBUM, ''), 'Unknown Album'),
            'path', s.PATH,
            'duration', s.DURATION,
            'sample_rate', s.SAMPLE_RATE,
            'is_dsd', s.IS_DSD,
            'bits', s.BIT_PER_SAMPLE,
            'track', s.TRACK,
            'is_fav', (CASE WHEN m.ID IS NOT NULL THEN 1 ELSE 0 END)
        )), '[]') FROM RECENT_PLAY r JOIN SONG s ON r.PATH = s.PATH LEFT JOIN MY_LOVE m ON s.PATH = m.PATH ORDER BY r.PLAY_TIME DESC LIMIT $LIMIT OFFSET $OFFSET;" 2>/dev/null)
        [ -n "$_rec_out" ] && printf '%s\n' "$_rec_out" || echo "[]"
        exit 0
    fi
    echo "[]"
    exit 0
fi

# 12. FiiO SR11 Dedicated Master Audiophile Settings Endpoints
if [ "$ACTION" = "get_settings" ] || [ "$ACTION" = "get_fiio_config" ]; then
    detect_py_bin
    echo "Content-Type: application/json"
    echo ""
    
    # Read saved config or defaults
    OUT_DEV="usb"
    USB_TWEAK="tweak3"
    USB_LATENCY="audiophile_deep"
    DAC_POWER_LOCK="true"
    USB_IRQ_PIN="true"
    DSD_MODE="dop"
    D2P_FILTER="30khz"
    DSD_GAIN="6db"
    VOL_MODE="bitperfect"
    VOL_LOCK="true"
    RESAMPLE_MODE="native"
    SOX_QUALITY="very_high"
    SOX_PHASE="linear"
    SOX_DITHER="none"
    RAM_CACHE="4mb"
    GAPLESS="true"
    BUFFER_FILL="50"
    HDMI_MODE="pure_audio"
    CPU_GOV="performance"
    RT_PRIO="sched_rr"
    CORE_AFF="isolated"
    WIFI_PS="false"
    HOTSPOT_AUTO="true"
    RAM_PLAYBACK="false"
    WIFI_RADIO_POLICY="always"
    
    if [ -f "$CONFIG_FILE" ]; then
        if [ -n "$PY_BIN" ]; then
            _CONF_LINES=$("$PY_BIN" -c "
import json
try:
    with open('$CONFIG_FILE') as f:
        c = json.load(f)
    var_map = {
        'out_dev': 'OUT_DEV', 'usb_tweak': 'USB_TWEAK', 'usb_latency': 'USB_LATENCY',
        'dac_power_lock': 'DAC_POWER_LOCK', 'usb_irq_pin': 'USB_IRQ_PIN',
        'dsd_mode': 'DSD_MODE', 'd2p_filter': 'D2P_FILTER', 'dsd_gain': 'DSD_GAIN',
        'vol_mode': 'VOL_MODE', 'vol_lock': 'VOL_LOCK', 'resample_mode': 'RESAMPLE_MODE',
        'sox_quality': 'SOX_QUALITY', 'sox_phase': 'SOX_PHASE', 'sox_dither': 'SOX_DITHER',
        'ram_cache': 'RAM_CACHE', 'gapless': 'GAPLESS', 'buffer_fill': 'BUFFER_FILL',
        'hdmi_mode': 'HDMI_MODE', 'cpu_gov': 'CPU_GOV', 'rt_priority': 'RT_PRIO',
        'core_affinity': 'CORE_AFF', 'wifi_power_save': 'WIFI_PS',
        'wifi_radio_policy': 'WIFI_RADIO_POLICY',
        'hotspot_auto': 'HOTSPOT_AUTO', 'ram_playback': 'RAM_PLAYBACK'
    }
    for k, var in var_map.items():
        if k in c:
            val = str(c[k]).lower() if isinstance(c[k], bool) else str(c[k])
            print(f'{var}={val}')
except Exception:
    pass
" 2>/dev/null)
        else
            _CONF_LINES=$(awk -F: '/"/ {
                k=$1; v=$2;
                gsub(/[", \t]/, "", k);
                gsub(/[", \t\r]/, "", v);
                if (k == "out_dev") print "OUT_DEV=" v;
                else if (k == "usb_tweak") print "USB_TWEAK=" v;
                else if (k == "usb_latency") print "USB_LATENCY=" v;
                else if (k == "dac_power_lock") print "DAC_POWER_LOCK=" v;
                else if (k == "usb_irq_pin") print "USB_IRQ_PIN=" v;
                else if (k == "dsd_mode") print "DSD_MODE=" v;
                else if (k == "d2p_filter") print "D2P_FILTER=" v;
                else if (k == "dsd_gain") print "DSD_GAIN=" v;
                else if (k == "vol_mode") print "VOL_MODE=" v;
                else if (k == "vol_lock") print "VOL_LOCK=" v;
                else if (k == "resample_mode") print "RESAMPLE_MODE=" v;
                else if (k == "sox_quality") print "SOX_QUALITY=" v;
                else if (k == "sox_phase") print "SOX_PHASE=" v;
                else if (k == "sox_dither") print "SOX_DITHER=" v;
                else if (k == "ram_cache") print "RAM_CACHE=" v;
                else if (k == "gapless") print "GAPLESS=" v;
                else if (k == "buffer_fill") print "BUFFER_FILL=" v;
                else if (k == "hdmi_mode") print "HDMI_MODE=" v;
                else if (k == "cpu_gov") print "CPU_GOV=" v;
                else if (k == "rt_priority") print "RT_PRIO=" v;
                else if (k == "core_affinity") print "CORE_AFF=" v;
                else if (k == "wifi_power_save") print "WIFI_PS=" v;
                else if (k == "wifi_radio_policy") print "WIFI_RADIO_POLICY=" v;
                else if (k == "hotspot_auto") print "HOTSPOT_AUTO=" v;
                else if (k == "ram_playback") print "RAM_PLAYBACK=" v;
            }' "$CONFIG_FILE" 2>/dev/null)
        fi
        while IFS='=' read -r __k __v; do
            case "$__k" in
                OUT_DEV) OUT_DEV="$__v" ;;
                USB_TWEAK) USB_TWEAK="$__v" ;;
                USB_LATENCY) USB_LATENCY="$__v" ;;
                DAC_POWER_LOCK) DAC_POWER_LOCK="$__v" ;;
                USB_IRQ_PIN) USB_IRQ_PIN="$__v" ;;
                DSD_MODE) DSD_MODE="$__v" ;;
                D2P_FILTER) D2P_FILTER="$__v" ;;
                DSD_GAIN) DSD_GAIN="$__v" ;;
                VOL_MODE) VOL_MODE="$__v" ;;
                VOL_LOCK) VOL_LOCK="$__v" ;;
                RESAMPLE_MODE) RESAMPLE_MODE="$__v" ;;
                SOX_QUALITY) SOX_QUALITY="$__v" ;;
                SOX_PHASE) SOX_PHASE="$__v" ;;
                SOX_DITHER) SOX_DITHER="$__v" ;;
                RAM_CACHE) RAM_CACHE="$__v" ;;
                GAPLESS) GAPLESS="$__v" ;;
                BUFFER_FILL) BUFFER_FILL="$__v" ;;
                HDMI_MODE) HDMI_MODE="$__v" ;;
                CPU_GOV) CPU_GOV="$__v" ;;
                RT_PRIO) RT_PRIO="$__v" ;;
                CORE_AFF) CORE_AFF="$__v" ;;
                WIFI_PS) WIFI_PS="$__v" ;;
                WIFI_RADIO_POLICY) WIFI_RADIO_POLICY="$__v" ;;
                HOTSPOT_AUTO) HOTSPOT_AUTO="$__v" ;;
                RAM_PLAYBACK) RAM_PLAYBACK="$__v" ;;
            esac
        done <<EOF
$_CONF_LINES
EOF
        [ -z "$WIFI_RADIO_POLICY" ] && WIFI_RADIO_POLICY="always"
        [ "$RT_PRIO" = "true" ] && RT_PRIO="sched_rr"
    fi
    
    # Live Telemetry
    RAW_T=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || true)
    if [ -n "$RAW_T" ] && [ "$RAW_T" -gt 0 ] 2>/dev/null; then
        CPU_TEMP="$((RAW_T / 1000))°C"
    else
        CPU_TEMP="unknown"
    fi
    RAW_F=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null || true)
    if [ -n "$RAW_F" ] && [ "$RAW_F" -gt 0 ] 2>/dev/null; then
        CPU_FREQ="$((RAW_F / 1000)) MHz"
    else
        CPU_FREQ="unknown"
    fi
    LIVE_GOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || true)
    [ -z "$LIVE_GOV" ] && LIVE_GOV="unknown"
    
    MEM_INFO=$(free -m 2>/dev/null | awk '/Mem:/{print $2"|"$3"|"$7}')
    RAM_TOT=$(echo "$MEM_INFO" | cut -d'|' -f1)
    RAM_USED=$(echo "$MEM_INFO" | cut -d'|' -f2)
    RAM_FREE=$(echo "$MEM_INFO" | cut -d'|' -f3)

    if [ -n "$RAM_TOT" ] && [ "$RAM_TOT" -gt 0 ] 2>/dev/null; then
        RAM_TOT_DISP="${RAM_TOT} MB"
        RAM_USED_DISP="${RAM_USED:-0} MB"
        RAM_FREE_DISP="${RAM_FREE:-0} MB"
    else
        RAM_TOT_DISP="unknown"
        RAM_USED_DISP="unknown"
        RAM_FREE_DISP="unknown"
    fi

    ZRAM_DATA=$(zramctl --noheadings --output DISKSIZE,DATA,COMPR 2>/dev/null | head -n1)
    if [ -n "$ZRAM_DATA" ]; then
        ZRAM_SIZE=$(echo "$ZRAM_DATA" | awk '{print $1}')
        ZRAM_USED=$(echo "$ZRAM_DATA" | awk '{print $2}')
        ZRAM_COMP=$(echo "$ZRAM_DATA" | awk '{print $3}')
        ZRAM_INFO="${ZRAM_SIZE} (zstd: ${ZRAM_USED} -> ${ZRAM_COMP})"
    else
        ZRAM_INFO="inactive"
    fi
    
    DF_ROOT=$(df -h / 2>/dev/null | awk 'NR==2{print $2"|"$3"|"$4}')
    EMMC_TOT=$(echo "$DF_ROOT" | cut -d'|' -f1)
    EMMC_USED=$(echo "$DF_ROOT" | cut -d'|' -f2)
    EMMC_FREE=$(echo "$DF_ROOT" | cut -d'|' -f3)
    
    USB_DEV=$(grep -m 1 '/media/MUSIK' "$PROC_MOUNTS" 2>/dev/null | awk '{print $1}')
    if [ -n "$USB_DEV" ] && [ -b "$USB_DEV" ]; then
        PARENT=$(lsblk -no PKNAME "$USB_DEV" 2>/dev/null)
        [ -z "$PARENT" ] && PARENT=$(basename "$USB_DEV" | sed 's/[0-9]*$//')
        USB_VENDOR=$(cat /sys/block/$PARENT/device/vendor 2>/dev/null | xargs)
        USB_MODEL=$(cat /sys/block/$PARENT/device/model 2>/dev/null | xargs)
        USB_LABEL=$(lsblk -no LABEL "$USB_DEV" 2>/dev/null)
        [ -z "$USB_LABEL" ] && USB_LABEL=$(blkid "$USB_DEV" 2>/dev/null | sed -n 's/.*LABEL="\([^"]*\)".*/\1/p')
        DF_USB=$(df -h /media/MUSIK 2>/dev/null | awk 'NR==2{print $2"|"$3"|"$4}')
        USB_TOT=$(echo "$DF_USB" | cut -d'|' -f1)
        USB_USED=$(echo "$DF_USB" | cut -d'|' -f2)
        USB_FREE=$(echo "$DF_USB" | cut -d'|' -f3)
        
        USB_NAME=""
        [ -n "$USB_VENDOR" ] && USB_NAME="$USB_VENDOR"
        [ -n "$USB_MODEL" ] && USB_NAME="${USB_NAME:+$USB_NAME }$USB_MODEL"
        [ -n "$USB_LABEL" ] && USB_NAME="${USB_NAME:+$USB_NAME (}$USB_LABEL${USB_NAME:+)}"
        [ -z "$USB_NAME" ] && USB_NAME="USB Storage"
        USB_DISK_INFO="$USB_NAME (${USB_USED:-0} / ${USB_TOT:-0}, free ${USB_FREE:-0})"
    else
        USB_DISK_INFO="No External Storage Connected"
    fi
    
    # Direct ALSA Hardware Stream Inspection
    ACTIVE_CARD="${USB_DAC_CARD:-$INTERNAL_CARD}"
    [ -z "$ACTIVE_CARD" ] && ACTIVE_CARD=0
    
    DAC_STREAM_FILE="/proc/asound/card$ACTIVE_CARD/stream0"
    DAC_HW_FILE="/proc/asound/card$ACTIVE_CARD/pcm0p/sub0/hw_params"
    
    DAC_NAME="${USB_ALSA_NAME:-${INTERNAL_NAME:-Direct ALSA Audio Engine}}"
    
    STREAM_SPEED="Unknown"
    STREAM_ASYNC="Unknown"
    STREAM_ACTIVE="ALSA Standby"
    
    if [ -f "$DAC_STREAM_FILE" ]; then
        CARD_TITLE=$(head -n 1 "$DAC_STREAM_FILE" 2>/dev/null)
        [ -n "$CARD_TITLE" ] && DAC_NAME=$(echo "$CARD_TITLE" | cut -d' ' -f1-4)
        if grep -iq "high-speed" "$DAC_STREAM_FILE" 2>/dev/null; then
            STREAM_SPEED="High Speed 480 Mbps (125 µs)"
        elif grep -iq "full-speed" "$DAC_STREAM_FILE" 2>/dev/null; then
            STREAM_SPEED="Full Speed 12 Mbps (1 ms)"
        fi
        if grep -iq "async" "$DAC_STREAM_FILE" 2>/dev/null; then
            STREAM_ASYNC="Asynchronous Clock"
        elif grep -iq "sync" "$DAC_STREAM_FILE" 2>/dev/null; then
            STREAM_ASYNC="Synchronous Clock"
        fi
    fi
    
    if [ -f "$DAC_HW_FILE" ]; then
        HW_CONTENT=$(cat "$DAC_HW_FILE" 2>/dev/null)
        if echo "$HW_CONTENT" | grep -q "closed"; then
            STREAM_ACTIVE="ALSA Standby"
        else
            HW_RATE=$(echo "$HW_CONTENT" | grep "^rate:" | awk '{print $2}')
            HW_FMT=$(echo "$HW_CONTENT" | grep "^format:" | awk '{print $2}')
            HW_PER=$(echo "$HW_CONTENT" | grep "^period_size:" | awk '{print $2}')
            if [ -n "$HW_RATE" ]; then
                STREAM_ACTIVE="Streaming: ${HW_RATE} Hz • ${HW_FMT} • Buffer ${HW_PER} frames"
            fi
        fi
    fi
    
    cat <<EOF
{
  "status": "ok",
  "out_dev": "$OUT_DEV",
  "usb_tweak": "$USB_TWEAK",
  "usb_latency": "$USB_LATENCY",
  "dac_power_lock": $DAC_POWER_LOCK,
  "usb_irq_pin": $USB_IRQ_PIN,
  "dsd_mode": "$DSD_MODE",
  "d2p_filter": "$D2P_FILTER",
  "dsd_gain": "$DSD_GAIN",
  "vol_mode": "$VOL_MODE",
  "vol_lock": $VOL_LOCK,
  "resample_mode": "$RESAMPLE_MODE",
  "sox_quality": "$SOX_QUALITY",
  "sox_phase": "$SOX_PHASE",
  "sox_dither": "$SOX_DITHER",
  "ram_cache": "$RAM_CACHE",
  "gapless": $GAPLESS,
  "buffer_fill": "$BUFFER_FILL",
  "hdmi_mode": "$HDMI_MODE",
  "cpu_gov": "$LIVE_GOV",
  "rt_priority": "$RT_PRIO",
  "core_affinity": "$CORE_AFF",
  "wifi_power_save": $WIFI_PS,
  "wifi_radio_policy": "$WIFI_RADIO_POLICY",
  "hotspot_auto": $HOTSPOT_AUTO,
  "ram_playback": $RAM_PLAYBACK,
  "telemetry": {
    "board": "${BOARD_NAME:-$PLATFORM_NAME}",
    "cpu_name": "${CPU_MODEL:-$CPU_ARCH Processor}",
    "cpu_temp": "$CPU_TEMP",
    "cpu_freq": "$CPU_FREQ",
    "cpu_gov": "$LIVE_GOV",
    "ram_total": "$RAM_TOT_DISP",
    "ram_used": "$RAM_USED_DISP",
    "ram_free": "$RAM_FREE_DISP",
    "zram_info": "$ZRAM_INFO",
    "emmc_total": "${EMMC_TOT:-unknown}",
    "emmc_used": "${EMMC_USED:-unknown}",
    "emmc_free": "${EMMC_FREE:-unknown}",
    "usb_disk": "$USB_DISK_INFO",
    "active_dac": "$DAC_NAME",
    "dac_speed": "$STREAM_SPEED",
    "dac_mode": "$STREAM_ASYNC",
    "stream_status": "$STREAM_ACTIVE"
  }
}
EOF
    exit 0
fi

# 13. Save Dedicated FiiO Settings Endpoint (UAPP Advanced Tweak Engine)
if [ "$ACTION" = "save_settings" ] || [ "$ACTION" = "save_fiio_config" ]; then
    detect_py_bin
    echo "Content-Type: application/json"
    echo ""
    
    SET_OUT=$(get_param "out_dev")
    SET_TWEAK=$(get_param "usb_tweak")
    SET_LAT=$(get_param "usb_latency")
    SET_DAC_PWR=$(get_param "dac_power_lock")
    SET_IRQ_PIN=$(get_param "usb_irq_pin")
    SET_DSD=$(get_param "dsd_mode")
    SET_D2P_FILT=$(get_param "d2p_filter")
    SET_DSD_GAIN=$(get_param "dsd_gain")
    SET_WIFI_RADIO=$(get_param "wifi_radio_policy")
    case "$SET_WIFI_RADIO" in
        always|ethernet_standby) ;;
        *)
            # preserve the current policy when the client does not send it
            SET_WIFI_RADIO=$(grep -oE '"wifi_radio_policy"[[:space:]]*:[[:space:]]*"[a-z_]+"' "$CONFIG_FILE" 2>/dev/null | head -1 | grep -oE '[a-z_]+"$' | tr -d '"')
            [ -z "$SET_WIFI_RADIO" ] && SET_WIFI_RADIO="always"
            ;;
    esac
    SET_VOL_MODE=$(get_param "vol_mode")
    SET_VOL_LOCK=$(get_param "vol_lock")
    SET_RESAMPLE=$(get_param "resample_mode")
    SET_SOX_Q=$(get_param "sox_quality")
    SET_SOX_P=$(get_param "sox_phase")
    SET_SOX_D=$(get_param "sox_dither")
    SET_RAM=$(get_param "ram_cache")
    SET_GAPLESS=$(get_param "gapless")
    SET_BUF_FILL=$(get_param "buffer_fill")
    SET_HDMI=$(get_param "hdmi_mode")
    SET_CPU_GOV=$(get_param "cpu_gov")
    SET_RT=$(get_param "rt_priority")
    SET_CORE=$(get_param "core_affinity")
    SET_WIFI_PS=$(get_param "wifi_power_save")
    SET_RAM_PLAY=$(get_param "ram_playback")
    SET_WEB_AUTH=$(get_param "web_auth")
    RAW_SET_OUT="$SET_OUT"

    CUR_WEB_AUTH="false"
    if web_auth_enabled; then
        CUR_WEB_AUTH="true"
    fi
    case "$SET_WEB_AUTH" in
        true|1) SET_WEB_AUTH="true" ;;
        false|0) SET_WEB_AUTH="false" ;;
        *) SET_WEB_AUTH="$CUR_WEB_AUTH" ;;
    esac
    
    # Sanitization & Fallbacks
    [ -z "$SET_OUT" ] && SET_OUT="usb"
    [ -z "$SET_TWEAK" ] && SET_TWEAK="tweak3"
    [ -z "$SET_LAT" ] && SET_LAT="audiophile_deep"
    [ "$SET_DAC_PWR" != "false" ] && SET_DAC_PWR="true"
    [ "$SET_IRQ_PIN" != "false" ] && SET_IRQ_PIN="true"
    [ -z "$SET_DSD" ] && SET_DSD="dop"
    [ -z "$SET_D2P_FILT" ] && SET_D2P_FILT="30khz"
    [ -z "$SET_DSD_GAIN" ] && SET_DSD_GAIN="6db"
    [ -z "$SET_VOL_MODE" ] && SET_VOL_MODE="bitperfect"
    [ "$SET_VOL_LOCK" != "false" ] && SET_VOL_LOCK="true"
    [ -z "$SET_RESAMPLE" ] && SET_RESAMPLE="native"
    [ -z "$SET_SOX_Q" ] && SET_SOX_Q="very_high"
    [ -z "$SET_SOX_P" ] && SET_SOX_P="linear"
    [ -z "$SET_SOX_D" ] && SET_SOX_D="none"
    [ -z "$SET_RAM" ] && SET_RAM="4mb"
    [ "$SET_GAPLESS" != "false" ] && SET_GAPLESS="true"
    [ -z "$SET_BUF_FILL" ] && SET_BUF_FILL="50"
    [ -z "$SET_HDMI" ] && SET_HDMI="pure_audio"
    [ -z "$SET_CPU_GOV" ] && SET_CPU_GOV="performance"
    [ -z "$SET_RT" ] && SET_RT="sched_rr"
    [ "$SET_RT" = "true" ] && SET_RT="sched_rr"
    [ -z "$SET_CORE" ] && SET_CORE="isolated"
    [ "$SET_WIFI_PS" = "on" ] && SET_WIFI_PS="true"
    [ "$SET_WIFI_PS" != "true" ] && SET_WIFI_PS="false"
    [ "$SET_RAM_PLAY" != "true" ] && SET_RAM_PLAY="false"
    
    # Prepare candidate configuration (promote read-only /etc config to writable /usr/data)
    if [ "$CONFIG_FILE" = "/etc/fiio_config.json" ] && [ ! -w "$CONFIG_FILE" ]; then
        mkdir -p /usr/data/fiio/config 2>/dev/null || true
        [ -f "$CONFIG_FILE" ] && [ ! -f /usr/data/fiio/config/fiio_config.json ] && cp -f "$CONFIG_FILE" /usr/data/fiio/config/fiio_config.json 2>/dev/null || true
        CONFIG_FILE="/usr/data/fiio/config/fiio_config.json"
    fi
    SET_HOTSPOT_AUTO=$(get_param "hotspot_auto")
    case "$SET_HOTSPOT_AUTO" in
        true|1) SET_HOTSPOT_AUTO="true" ;;
        false|0) SET_HOTSPOT_AUTO="false" ;;
        *)
            if grep -q '"hotspot_auto"[[:space:]]*:[[:space:]]*false' "$CONFIG_FILE" 2>/dev/null; then
                SET_HOTSPOT_AUTO="false"
            else
                SET_HOTSPOT_AUTO="true"
            fi
            ;;
    esac
    CANDIDATE_FILE="${CONFIG_FILE}.candidate.$$"
    LAST_GOOD_FILE="${CONFIG_FILE%.*}.last-good.json"
    
    PAYLOAD=""
    if [ "$REQUEST_METHOD" = "POST" ] && [ -z "$RAW_SET_OUT" ]; then
        # Read JSON POST body when form/query params were not supplied.
        PAYLOAD="$POST_BODY"
        [ -z "$PAYLOAD" ] && [ -z "$CONTENT_LENGTH" ] && PAYLOAD=$(cat 2>/dev/null)
        case "$(printf '%s' "$PAYLOAD" | tr -d ' \t\r\n')" in
            "{"*) ;;
            *) PAYLOAD="" ;;
        esac
    fi

    if [ -n "$PAYLOAD" ]; then
        printf "%s\n" "$PAYLOAD" > "$CANDIDATE_FILE"
        if [ "$CUR_WEB_AUTH" = "true" ] && ! grep -q '"web_auth"' "$CANDIDATE_FILE" 2>/dev/null; then
            if [ -n "$PY_BIN" ] && command -v "$PY_BIN" >/dev/null 2>&1; then
                "$PY_BIN" -c '
import json, sys
p = sys.argv[1]
with open(p, "r", encoding="utf-8") as f:
    d = json.load(f)
if isinstance(d, dict) and "web_auth" not in d:
    d["web_auth"] = True
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
' "$CANDIDATE_FILE" 2>/dev/null || true
            else
                _wa_tmp=$(tr -d '\r\n' < "$CANDIDATE_FILE" 2>/dev/null | sed 's/}[[:space:]]*$/,"web_auth":true}/')
                [ -n "$_wa_tmp" ] && printf '%s\n' "$_wa_tmp" > "$CANDIDATE_FILE"
            fi
        fi
    else
        cat <<EOF > "$CANDIDATE_FILE"
{
  "out_dev": "$SET_OUT",
  "usb_tweak": "$SET_TWEAK",
  "usb_latency": "$SET_LAT",
  "dac_power_lock": $SET_DAC_PWR,
  "usb_irq_pin": $SET_IRQ_PIN,
  "dsd_mode": "$SET_DSD",
  "d2p_filter": "$SET_D2P_FILT",
  "dsd_gain": "$SET_DSD_GAIN",
  "vol_mode": "$SET_VOL_MODE",
  "vol_lock": $SET_VOL_LOCK,
  "resample_mode": "$SET_RESAMPLE",
  "sox_quality": "$SET_SOX_Q",
  "sox_phase": "$SET_SOX_P",
  "sox_dither": "$SET_SOX_D",
  "ram_cache": "$SET_RAM",
  "gapless": $SET_GAPLESS,
  "buffer_fill": ${SET_BUF_FILL:-50},
  "hdmi_mode": "$SET_HDMI",
  "cpu_gov": "$SET_CPU_GOV",
  "rt_priority": "$SET_RT",
  "core_affinity": "$SET_CORE",
  "wifi_power_save": $SET_WIFI_PS,
  "ram_playback": $SET_RAM_PLAY,
  "wifi_radio_policy": "$SET_WIFI_RADIO",
  "hotspot_auto": $SET_HOTSPOT_AUTO,
  "web_auth": $SET_WEB_AUTH
}
EOF
    fi

    if [ -z "$CONFIG_VALIDATOR" ] || [ ! -f "$CONFIG_VALIDATOR" ]; then
        rm -f "$CANDIDATE_FILE"
        echo "{\"status\": \"error\", \"code\": \"CONFIG_VALIDATOR_UNAVAILABLE\", \"message\": \"$(json_escape "$(msg_l 'Configuration validator unavailable' 'Bộ xác thực cấu hình không khả dụng')")\"}"
        exit 0
    fi

    if [ -z "$APPLY_CONFIG_BIN" ] || [ ! -f "$APPLY_CONFIG_BIN" ]; then
        rm -f "$CANDIDATE_FILE"
        echo "{\"status\": \"error\", \"code\": \"APPLY_ENGINE_UNAVAILABLE\", \"message\": \"$(json_escape "$(msg_l 'Hardware configuration apply engine unavailable' 'Tiến trình áp dụng cấu hình phần cứng không khả dụng')")\"}"
        exit 0
    fi

    # Snapshot current active configuration for exact transaction rollback
    SNAPSHOT_FILE="${CONFIG_FILE}.rollback.$$.json"
    if [ -f "$CONFIG_FILE" ]; then
        cp -f "$CONFIG_FILE" "$SNAPSHOT_FILE" 2>/dev/null || true
    fi

    if [ -n "$PY_BIN" ]; then
        VALIDATION_OUT=$("$PY_BIN" "$CONFIG_VALIDATOR" "$CANDIDATE_FILE" --strict --output "$CANDIDATE_FILE" 2>&1)
        VALIDATION_RC=$?
    else
        # Embedded device without Python: validate JSON framing & expected config keys
        if grep -q '{' "$CANDIDATE_FILE" 2>/dev/null && grep -q '}' "$CANDIDATE_FILE" 2>/dev/null && grep -q '"out_dev"' "$CANDIDATE_FILE" 2>/dev/null; then
            VALIDATION_OUT=""
            VALIDATION_RC=0
        else
            VALIDATION_OUT="Invalid JSON config payload"
            VALIDATION_RC=1
        fi
    fi

    if [ "$VALIDATION_RC" -ne 0 ]; then
        rm -f "$CANDIDATE_FILE" "$SNAPSHOT_FILE"
        ERR_MSG=$(echo "$VALIDATION_OUT" | tr '\n' ' ' | sed 's/"/\\"/g')
        echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'Invalid configuration data' 'Dữ liệu cấu hình không hợp lệ')"): $ERR_MSG\"}"
        exit 0
    fi

    APPLY_ERR=$(run_privileged "$APPLY_CONFIG_BIN" "$CANDIDATE_FILE" 2>&1)
    APPLY_RC=$?

    if [ "$APPLY_RC" -eq 0 ]; then
        if [ -f "$SNAPSHOT_FILE" ]; then
            cp -f "$SNAPSHOT_FILE" "$LAST_GOOD_FILE" 2>/dev/null || true
            rm -f "$SNAPSHOT_FILE"
        fi
        # Ensure persistent writable config directory exists on device
        mkdir -p "$(dirname "$CONFIG_FILE")" 2>/dev/null || true
        mv -f "$CANDIDATE_FILE" "$CONFIG_FILE" 2>/dev/null || cp -f "$CANDIDATE_FILE" /usr/data/fiio/config/fiio_config.json 2>/dev/null || true
        rm -f "$CANDIDATE_FILE" 2>/dev/null || true
        chmod 644 "$CONFIG_FILE" 2>/dev/null || true
        rm -f /dev/shm/fiio_status_cache.json /tmp/fiio_status_cache.json 2>/dev/null || true
        echo "{\"status\": \"ok\", \"message\": \"$(json_escape "$(msg_l 'Audio tweaks saved and applied!' 'Đã lưu và áp dụng toàn bộ tinh chỉnh âm thanh thành công!')")\"}"
    else
        rm -f "$CANDIDATE_FILE"
        if [ -f "$SNAPSHOT_FILE" ]; then
            run_privileged "$APPLY_CONFIG_BIN" "$SNAPSHOT_FILE" >/dev/null 2>&1 || true
            rm -f "$SNAPSHOT_FILE"
        fi
        ERR_MSG=$(echo "$APPLY_ERR" | tr '\n' ' ' | sed 's/"/\\"/g')
        echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'Failed to apply tweaks; restored previous safe config' 'Áp dụng cấu hình thất bại, đã giữ nguyên cấu hình an toàn trước đó')"): $ERR_MSG\"}"
    fi
    exit 0
fi

# 13b. Safe USB Eject Endpoint
if [ "$ACTION" = "eject_usb" ]; then
    echo "Content-Type: application/json"
    echo ""
    
    FORCE=$(get_param "force")
    
    # 1. Terminate background indexer and wait up to 3 seconds for exit
    pkill -f "fiio-music-indexer" 2>/dev/null || true
    _wait_idx=0
    while pgrep -f "fiio-music-indexer" >/dev/null 2>&1 && [ "$_wait_idx" -lt 6 ]; do
        usleep 500000 2>/dev/null || sleep 1 2>/dev/null || true
        _wait_idx=$((_wait_idx + 1))
    done
    
    # 2. Checkpoint SQLite database if present
    if [ -n "$USB_MOUNT" ]; then
        for db in "$USB_MOUNT/.fiio/db/song.db" "$USB_MOUNT/.fiio/song.db"; do
            [ -f "$db" ] && (/usr/bin/sqlite3 "$db" "PRAGMA wal_checkpoint(TRUNCATE);" 2>/dev/null || sqlite3 "$db" "PRAGMA wal_checkpoint(TRUNCATE);" 2>/dev/null || python3 -c "import sqlite3; c=sqlite3.connect('$db'); c.execute('PRAGMA wal_checkpoint(TRUNCATE);'); c.close()" 2>/dev/null || true)
        done
    fi
    sync
    
    # 3. Perform unmount
    UNMNT_OK=0
    umount /var/lib/mpd/music/USB 2>/dev/null || true
    
    if [ -n "$USB_MOUNT" ]; then
        # Safe Eject protocol: ALWAYS attempt normal unmount first. NEVER do lazy unmount silently.
        if umount "$USB_MOUNT" 2>/dev/null; then
            UNMNT_OK=1
        elif [ "$FORCE" = "1" ] || [ "$FORCE" = "true" ]; then
            umount -l "$USB_MOUNT" 2>/dev/null || true
            UNMNT_OK=2  # lazy unmount forced by user
        else
            UNMNT_OK=0  # busy, refuse to declare safe
        fi
    else
        UNMNT_OK=1
    fi
    
    if [ "$UNMNT_OK" -eq 1 ]; then
        [ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db 2>/dev/null || true
        rm -f /usr/data/fiio/counts.cache /dev/shm/counts.cache /tmp/counts.cache /dev/shm/fiio_status_cache.json /tmp/fiio_status_cache.json 2>/dev/null || true
        rm -f /tmp/udisk0 /tmp/udisk1 2>/dev/null || true
        echo "{\"status\": \"ok\", \"message\": \"$(json_escape "$(msg_l 'Database flushed, synced, and USB storage safely ejected.' 'Đã flush database, đồng bộ dữ liệu và ngắt kết nối USB an toàn. Anh có thể rút ổ cứng.')")\"}"
    elif [ "$UNMNT_OK" -eq 2 ]; then
        [ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db 2>/dev/null || true
        rm -f /usr/data/fiio/counts.cache /dev/shm/counts.cache /tmp/counts.cache /dev/shm/fiio_status_cache.json /tmp/fiio_status_cache.json 2>/dev/null || true
        rm -f /tmp/udisk0 /tmp/udisk1 2>/dev/null || true
        echo "{\"status\": \"warn\", \"message\": \"$(json_escape "$(msg_l 'Drive busy; lazy unmount forced. Wait a few seconds before unplugging.' 'Ổ cứng đang bận nhưng đã ngắt cưỡng bức (lazy unmount). Hãy đợi vài giây trước khi rút để tránh mất dữ liệu.')")\"}"
    else
        echo "{\"status\": \"busy\", \"message\": \"$(json_escape "$(msg_l 'USB storage is busy. Stop playback first or use Force Eject. Do NOT unplug immediately.' 'Ổ cứng đang bận và có tiến trình đang truy cập. Vui lòng dừng phát nhạc hoặc sử dụng Buộc ngắt kết nối (Force Eject). KHÔNG rút ổ cứng ngay.')")\"}"
    fi
    exit 0
fi

# 13c. Optimize & Vacuum SQLite Database
if [ "$ACTION" = "vacuum_db" ]; then
    echo "Content-Type: application/json"
    echo ""
    if [ -f "$DB_PATH" ]; then
        SONG_COUNT=""
        if command -v sqlite3 >/dev/null 2>&1; then
            sqlite3 "$DB_PATH" "VACUUM; ANALYZE; PRAGMA optimize;" 2>/dev/null
            SONG_COUNT=$(sqlite3 "$DB_PATH" "SELECT count(*) FROM SONG;" 2>/dev/null)
        elif [ -x "$HOME/bin/sqlite3" ]; then
            "$HOME/bin/sqlite3" "$DB_PATH" "VACUUM; ANALYZE; PRAGMA optimize;" 2>/dev/null
            SONG_COUNT=$("$HOME/bin/sqlite3" "$DB_PATH" "SELECT count(*) FROM SONG;" 2>/dev/null)
        fi
        if [ -z "$SONG_COUNT" ]; then
            PY_EXEC="python3"
            ! command -v python3 >/dev/null 2>&1 && command -v python >/dev/null 2>&1 && PY_EXEC="python"
            [ ! -x "$PY_EXEC" ] && [ -x "$HOME/bin/python3" ] && PY_EXEC="$HOME/bin/python3"
            [ ! -x "$PY_EXEC" ] && [ -x "/c/Program Files/Python315/python.exe" ] && PY_EXEC="/c/Program Files/Python315/python.exe"
            export DB_PATH
            SONG_COUNT=$("$PY_EXEC" -c "import sqlite3, os; c=sqlite3.connect(os.environ.get('DB_PATH','')); print(c.execute('SELECT count(*) FROM SONG').fetchone()[0])" 2>/dev/null || echo "0")
        fi
        [ -z "$SONG_COUNT" ] && SONG_COUNT="0"
        echo "{\"status\": \"ok\", \"count\": $SONG_COUNT, \"message\": \"Đã dọn dẹp và tối ưu hóa cơ sở dữ liệu kho nhạc ($SONG_COUNT bài) thành công!\"}"
    else
        echo "{\"status\": \"error\", \"message\": \"Không tìm thấy cơ sở dữ liệu kho nhạc.\"}"
    fi
    exit 0
fi

# 13d. Rescan Library Endpoint
if [ "$ACTION" = "rescan_library" ] || [ "$ACTION" = "rescan" ]; then
    echo "Content-Type: application/json"
    echo ""
    if [ -z "$USB_MOUNT" ] || [ ! -d "$USB_MOUNT" ]; then
        echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'No USB storage connected; cannot scan library.' 'Chưa kết nối ổ cứng USB. Không thể quét thư viện.')")\"}"
        exit 0
    fi
    pkill -f "fiio-music-indexer" 2>/dev/null || true
    rm -f "$USB_MOUNT/.fiio/db/counts.cache" "$USB_MOUNT/.fiio/db/collections.json" 2>/dev/null || true
    rm -f /usr/data/fiio/counts.cache /usr/data/fiio/collections.json /dev/shm/counts.cache /tmp/counts.cache /tmp/indexing_status.json
    INDEXER_SH=""
    for _ix in /usr/data/fiio/scripts/fiio-music-indexer.sh /usr/local/bin/fiio-music-indexer.sh "$SCRIPT_DIR/../../scripts/fiio-music-indexer.sh"; do
        [ -f "$_ix" ] && INDEXER_SH="$_ix" && break
    done
    INDEXER_PY=""
    for _ix in /usr/data/fiio/scripts/fiio-music-indexer.py /usr/local/bin/fiio-music-indexer.py "$SCRIPT_DIR/../../scripts/fiio-music-indexer.py"; do
        [ -f "$_ix" ] && INDEXER_PY="$_ix" && break
    done
    detect_py_bin
    rm -f /dev/shm/fiio_song_count /dev/shm/counts.cache /dev/shm/fiio_status_cache 2>/dev/null || true
    if [ -n "$PY_BIN" ] && [ -n "$INDEXER_PY" ]; then
        nohup "$PY_BIN" "$INDEXER_PY" </dev/null > /tmp/indexer.log 2>&1 &
    elif [ -n "$INDEXER_SH" ]; then
        nohup sh "$INDEXER_SH" "$USB_MOUNT" </dev/null > /tmp/indexer.log 2>&1 &
    else
        echo '{"status": "error", "message": "Không tìm thấy tiến trình quét thư viện nhạc"}'
        exit 0
    fi
    command -v mpc >/dev/null 2>&1 && mpc update USB </dev/null >/dev/null 2>&1 &
    echo "{\"status\": \"ok\", \"message\": \"Bắt đầu quét lại toàn bộ kho nhạc từ ổ cứng USB...\"}"
    exit 0
fi

# 13e. Real-time Music Indexing / Scan Status Endpoint
if [ "$ACTION" = "scan_status" ] || [ "$ACTION" = "indexing_status" ]; then
    echo "Content-Type: application/json"
    echo ""
    
    IS_RUNNING=false
    if pgrep -f "fiio-music-indexer" >/dev/null 2>&1; then
        IS_RUNNING=true
    fi
    
    STATUS_FILE="/tmp/indexing_status.json"
    if [ -f "$STATUS_FILE" ]; then
        STATUS_CONTENT=$(cat "$STATUS_FILE" 2>/dev/null)
        if [ -n "$STATUS_CONTENT" ]; then
            echo "$STATUS_CONTENT" | sed "s/\"indexing\": [a-z]*/\"indexing\": $IS_RUNNING/"
            exit 0
        fi
    fi
    
    echo "{\"indexing\": $IS_RUNNING, \"count\": 0, \"dir\": \"\", \"file\": \"\", \"phase\": \"idle\", \"elapsed\": 0}"
    exit 0
fi

# 15. System Reboot & Poweroff
if [ "$ACTION" = "reboot" ]; then
    echo "Content-Type: application/json"
    echo ""
    echo "{\"status\": \"rebooting\", \"message\": \"FiiO SR11 đang khởi động lại trong giây lát...\"}"
    sync
    sleep 1
    (run_privileged /bin/systemctl reboot || run_privileged reboot || reboot) &
    exit 0
fi

if [ "$ACTION" = "poweroff" ] || [ "$ACTION" = "shutdown" ]; then
    echo "Content-Type: application/json"
    echo ""
    echo "{\"status\": \"poweroff\", \"message\": \"FiiO SR11 đang đồng bộ đĩa và tắt nguồn an toàn...\"}"
    sync
    sleep 1
    (run_privileged /bin/systemctl poweroff || run_privileged poweroff || poweroff) &
    exit 0
fi

# 16. Restart Audio Daemon
if [ "$ACTION" = "restart_audio" ]; then
    echo "Content-Type: application/json"
    echo ""
    killall mq_player 2>/dev/null || true
    sleep 1
    if ! pidof mq_ui >/dev/null 2>&1; then
        /usr/bin/mq_player >/dev/null 2>&1 &
    fi
    echo "{\"status\": \"ok\", \"message\": \"$(json_escape "$(msg_l 'Restarted FiiO SR11 audio service' 'Đã khởi động lại dịch vụ âm thanh FiiO SR11')")\"}"
    exit 0
fi

# 18. Audiophile Hardware & Tuning Settings (Backward Compatible)
if [ "$ACTION" = "audio_settings" ]; then
    CFG_FILE="/usr/data/fiio/audio_tweaks.json"
    SET_DSD=$(get_param "dsd")
    SET_BP=$(get_param "bitperfect")
    SET_BUF=$(get_param "buffer")
    SET_OUT=$(get_param "output")

    if [ -n "$SET_DSD" ] || [ -n "$SET_BP" ] || [ -n "$SET_BUF" ] || [ -n "$SET_OUT" ]; then
        # N86: allowlist every field BEFORE it touches the file — the old
        # unquoted ${SET_BP:-true} interpolation let a JSON-break payload
        # inject arbitrary keys into audio_tweaks.json (served back verbatim).
        # Atomic write (tmp + mv) so a crashed request never tears the file.
        case "$SET_BP" in true|false) BP_VAL="$SET_BP" ;; *) BP_VAL="true" ;; esac
        case "$SET_DSD" in native|dop|dop11|pcm|d2p|[0-9]*) DSD_VAL="$SET_DSD" ;; *) DSD_VAL="2" ;; esac
        case "$SET_BUF" in [A-Za-z0-9_]*) BUF_VAL="$SET_BUF" ;; *) BUF_VAL="audiophile_8mb" ;; esac
        case "$SET_OUT" in [0-9]*) OUT_VAL="$SET_OUT" ;; *) OUT_VAL="3" ;; esac
        mkdir -p /usr/data/fiio
        cat <<EOF > "${CFG_FILE}.tmp"
{
  "dsd_mode": "$DSD_VAL",
  "bitperfect": $BP_VAL,
  "buffer_size": "$BUF_VAL",
  "output_device": "$OUT_VAL"
}
EOF
        if ! mv "${CFG_FILE}.tmp" "$CFG_FILE" 2>/dev/null; then
            cat "${CFG_FILE}.tmp" > "$CFG_FILE" 2>/dev/null || true
            rm -f "${CFG_FILE}.tmp"
        fi
        if [ "$BP_VAL" = "true" ]; then
            sqlite3 /usr/data/fiio/db/sysconfig.db "UPDATE SYSCONFIG SET VOL_MODE = 0, VOLUME = 100 WHERE ID = 1;" 2>/dev/null
            amixer set Master 100% unmute 2>/dev/null
            amixer set PCM 100% unmute 2>/dev/null
            for card in /proc/asound/card[0-9]*; do
                [ -d "$card" ] || continue
                cnum=$(basename "$card" | tr -d 'card')
                amixer -c "$cnum" set Master 100% unmute 2>/dev/null
                amixer -c "$cnum" set PCM 100% unmute 2>/dev/null
            done
            sysctl -w net.core.rmem_max=8388608 2>/dev/null
            sysctl -w net.core.wmem_max=8388608 2>/dev/null
        fi
    fi

    echo "Content-Type: application/json"
    echo ""
    if [ -f "$CFG_FILE" ]; then
        cat "$CFG_FILE"
    else
        cat <<EOF
{
  "dsd_mode": "2",
  "bitperfect": true,
  "buffer_size": "audiophile_8mb",
  "output_device": "3"
}
EOF
    fi
    exit 0
fi

# 15. Browse Folder (Volumio Tree Explorer)
if [ "$ACTION" = "browse_folder" ]; then
    REQ_DIR=$(get_param "dir")
    if [ -n "$REQ_DIR" ] && ! resolve_safe_audio_path "$REQ_DIR" >/dev/null 2>&1; then
        REQ_DIR=""
    fi
    if [ -z "$REQ_DIR" ] || [ ! -d "$REQ_DIR" ]; then
        REQ_DIR="/media/MUSIK"
        [ ! -d "$REQ_DIR" ] && REQ_DIR="/tmp/udisk1"
        [ ! -d "$REQ_DIR" ] && REQ_DIR="/tmp/udisk0"
    fi
    if [ ! -e /tmp/udisk0 ] && [ -d /tmp/udisk1 ]; then
        ln -sf /tmp/udisk1 /tmp/udisk0 2>/dev/null
    fi
    
    echo "Content-Type: application/json"
    echo ""
    CUR_JSON=$(echo "$REQ_DIR" | sed 's/\\/\\\\/g; s/"/\\"/g')
    echo "{"
    echo "  \"current_dir\": \"$CUR_JSON\","
    echo "  \"items\": ["
    FIRST=1
    
    for d in "$REQ_DIR"/*; do
        [ -d "$d" ] || continue
        BN=$(basename "$d")
        case "$BN" in
            \$*|\.*|lost+found|System\ Volume\ Information) continue ;;
        esac
        BN_JSON=$(echo "$BN" | sed 's/\\/\\\\/g; s/"/\\"/g')
        D_JSON=$(echo "$d" | sed 's/\\/\\\\/g; s/"/\\"/g')
        [ $FIRST -eq 0 ] && echo ","
        FIRST=0
        printf '    {"type": "dir", "name": "%s", "path": "%s"}' "$BN_JSON" "$D_JSON"
    done
    
    for f in "$REQ_DIR"/*; do
        [ -f "$f" ] || continue
        case "$f" in
            *.flac|*.FLAC|*.dsf|*.DSF|*.dff|*.DFF|*.wav|*.WAV|*.mp3|*.MP3|*.m4a|*.M4A|*.aac|*.AAC|*.ape|*.APE|*.iso|*.ISO|*.cue|*.CUE|*.ogg|*.OGG|*.wv|*.WV)
                BN=$(basename "$f")
                SZ=$(ls -lh "$f" 2>/dev/null | awk '{print $5}')
                BN_JSON=$(echo "$BN" | sed 's/\\/\\\\/g; s/"/\\"/g')
                F_JSON=$(echo "$f" | sed 's/\\/\\\\/g; s/"/\\"/g')
                [ $FIRST -eq 0 ] && echo ","
                FIRST=0
                printf '    {"type": "file", "name": "%s", "path": "%s", "size": "%s"}' "$BN_JSON" "$F_JSON" "$SZ"
                ;;
        esac
    done
    echo ""
    echo "  ]"
    echo "}"
    exit 0
fi

# 16. Play Entire Folder via MPD
if [ "$ACTION" = "play_folder" ]; then
    echo "Content-Type: application/json"
    echo ""
    DIR_PATH=$(get_param "dir")
    if [ -n "$DIR_PATH" ] && resolve_safe_audio_path "$DIR_PATH" >/dev/null 2>&1 && [ -d "$DIR_PATH" ]; then
        if command -v mpc >/dev/null 2>&1; then
            RP=$(echo "$DIR_PATH" | sed 's|^/media/MUSIK/||' | sed 's|^/tmp/udisk[01]/||' | sed 's|^/var/lib/mpd/music/||')
            mpc clear >/dev/null 2>&1
            mpc add "USB/$RP" >/dev/null 2>&1
            mpc play >/dev/null 2>&1
        elif [ -n "$LOCAL_PLAYER" ]; then
            _Q_TMP="/dev/shm/fiio_lp_q_$$"
            : > "$_Q_TMP"
            for _af in "$DIR_PATH"/*; do
                [ -f "$_af" ] || continue
                case "${_af##*.}" in
                    flac|FLAC|mp3|MP3|wav|WAV|m4a|M4A|aac|AAC|dsf|DSF|dff|DFF|ape|APE|ogg|OGG|wv|WV|aiff|AIFF)
                        printf '%s\n' "$_af" >> "$_Q_TMP"
                        ;;
                esac
            done
            if [ -s "$_Q_TMP" ] && run_privileged "$LOCAL_PLAYER" play_queue "$_Q_TMP" 0 >/dev/null 2>&1; then
                rm -f "$_Q_TMP" 2>/dev/null || true
            else
                rm -f "$_Q_TMP" 2>/dev/null || true
                echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'No valid audio files found in folder' 'Không tìm thấy tệp nhạc hợp lệ trong thư mục')")\"}"
                exit 0
            fi
        else
            echo "{\"status\": \"error\", \"code\": \"player_unavailable\", \"message\": \"$(json_escape "$(msg_l 'Internal local player unavailable' 'Trình phát nội bộ không khả dụng')")\"}"
            exit 0
        fi
        echo "{\"status\": \"ok\", \"message\": \"$(json_escape "$(msg_l 'Queued folder tracks' 'Đã nạp toàn bộ thư mục vào danh sách phát!')")\", \"dir\": \"$(json_escape "$DIR_PATH")\"}"
        exit 0
    fi
    echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'Folder does not exist or is invalid' 'Thư mục không tồn tại hoặc không hợp lệ.')")\"}"
    exit 0
fi

# 17. Hardware Player Control: Play Track via MPD or Local USB Player
if [ "$ACTION" = "play_track" ]; then
    echo "Content-Type: application/json"
    echo ""
    
    TRACK_PATH=$(get_param "path")
    TRACK_ID=$(get_param "id")
    case "$TRACK_ID" in ''|*[!0-9]*) TRACK_ID="" ;; esac
    REAL_PATH=""
    
    if [ -n "$TRACK_PATH" ]; then
        if resolve_safe_audio_path "$TRACK_PATH" >/dev/null 2>&1; then
            REAL_PATH="$TRACK_PATH"
        else
            echo '{"status": "error", "message": "Invalid track path"}'
            exit 0
        fi
    elif [ -n "$TRACK_ID" ] && [ -f "$DB_PATH" ]; then
        REAL_PATH=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT PATH FROM SONG WHERE ID = $TRACK_ID LIMIT 1;" 2>/dev/null)
    fi
    
    if [ -n "$REAL_PATH" ] && [ -f "$REAL_PATH" -o -n "$(command -v mpc 2>/dev/null)" ]; then
        if command -v mpc >/dev/null 2>&1; then
            RP=$(echo "$REAL_PATH" | sed 's|^/media/MUSIK/||' | sed 's|^/tmp/udisk[01]/||' | sed 's|^/var/lib/mpd/music/||')
            mpc clear >/dev/null 2>&1
            mpc add "USB/$RP" >/dev/null 2>&1
            mpc play >/dev/null 2>&1
        elif [ -n "$LOCAL_PLAYER" ]; then
            _Q_TMP="/dev/shm/fiio_lp_q_$$"
            : > "$_Q_TMP"
            _parent_d=$(dirname "$REAL_PATH")
            _q_idx=0
            _matched_idx=0
            _found_target=0
            if [ -d "$_parent_d" ]; then
                for _sf in "$_parent_d"/*; do
                    [ -f "$_sf" ] || continue
                    case "${_sf##*.}" in
                        flac|FLAC|mp3|MP3|wav|WAV|m4a|M4A|aac|AAC|dsf|DSF|dff|DFF|ape|APE|ogg|OGG|wv|WV|aiff|AIFF)
                            printf '%s\n' "$_sf" >> "$_Q_TMP"
                            if [ "$_sf" = "$REAL_PATH" ]; then
                                _matched_idx=$_q_idx
                                _found_target=1
                            fi
                            _q_idx=$((_q_idx + 1))
                            ;;
                    esac
                done
            fi
            if [ "$_found_target" -eq 0 ]; then
                printf '%s\n' "$REAL_PATH" > "$_Q_TMP"
                _matched_idx=0
            fi
            if run_privileged "$LOCAL_PLAYER" play_queue "$_Q_TMP" "$_matched_idx" </dev/null >/dev/null 2>&1; then
                rm -f "$_Q_TMP" 2>/dev/null || true
            else
                rm -f "$_Q_TMP" 2>/dev/null || true
                echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'Failed to play selected track' 'Không thể phát tệp nhạc đã chọn')")\"}"
                exit 0
            fi
        else
            echo "{\"status\": \"error\", \"code\": \"player_unavailable\", \"message\": \"$(json_escape "$(msg_l 'Internal local player unavailable' 'Trình phát nội bộ không khả dụng')")\"}"
            exit 0
        fi
        
        if [ -f "$DB_PATH" ]; then
            P_ESC=$(echo "$REAL_PATH" | sed "s/'/''/g")
            /usr/bin/sqlite3 "$DB_PATH" "CREATE TABLE IF NOT EXISTS RECENT_PLAY (ID INTEGER PRIMARY KEY AUTOINCREMENT, SONG_ID INTEGER UNIQUE, PATH TEXT UNIQUE, PLAY_TIME INTEGER); INSERT OR REPLACE INTO RECENT_PLAY (SONG_ID, PATH, PLAY_TIME) SELECT ID, PATH, strftime('%s','now') FROM SONG WHERE PATH = '$P_ESC' LIMIT 1; DELETE FROM RECENT_PLAY WHERE ID NOT IN (SELECT ID FROM RECENT_PLAY ORDER BY PLAY_TIME DESC LIMIT 100);" </dev/null >/dev/null 2>&1 &
        fi
        echo "{\"status\": \"ok\", \"message\": \"Playing track\", \"path\": \"$(json_escape "$REAL_PATH")\"}"
    else
        echo "{\"status\": \"error\", \"message\": \"Track not found\"}"
    fi
    exit 0
fi

# 17b. Play Whole Album via MPD or Local USB Player
if [ "$ACTION" = "play_album" ]; then
    echo "Content-Type: application/json"
    echo ""
    ALBUM=$(get_param "album")
    if [ -n "$ALBUM" ] && [ -f "$DB_PATH" ]; then
        A_ESC=$(echo "$ALBUM" | sed "s/'/''/g")
        if command -v mpc >/dev/null 2>&1; then
            mpc clear >/dev/null 2>&1
            /usr/bin/sqlite3 "$DB_PATH" "SELECT PATH FROM SONG WHERE ALBUM = '$A_ESC' ORDER BY cast(TRACK as integer) ASC, ID ASC;" 2>/dev/null | while IFS= read -r p; do
                [ -z "$p" ] && continue
                RP=$(echo "$p" | sed 's|^/media/MUSIK/||' | sed 's|^/tmp/udisk[01]/||')
                mpc add "USB/$RP" >/dev/null 2>&1
            done
            mpc play >/dev/null 2>&1
        elif [ -n "$LOCAL_PLAYER" ]; then
            _Q_TMP="/dev/shm/fiio_lp_q_$$"
            /usr/bin/sqlite3 "$DB_PATH" "SELECT PATH FROM SONG WHERE ALBUM = '$A_ESC' ORDER BY cast(TRACK as integer) ASC, ID ASC;" 2>/dev/null > "$_Q_TMP"
            if [ -s "$_Q_TMP" ] && run_privileged "$LOCAL_PLAYER" play_queue "$_Q_TMP" 0 >/dev/null 2>&1; then
                rm -f "$_Q_TMP" 2>/dev/null || true
            else
                rm -f "$_Q_TMP" 2>/dev/null || true
                echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'No playable tracks found in album' 'Không tìm thấy bài hát hợp lệ trong album')")\"}"
                exit 0
            fi
        else
            echo "{\"status\": \"error\", \"code\": \"player_unavailable\", \"message\": \"$(json_escape "$(msg_l 'Internal local player unavailable' 'Trình phát nội bộ không khả dụng')")\"}"
            exit 0
        fi
        echo "{\"status\": \"ok\", \"message\": \"Playing album $(json_escape "$ALBUM")\"}"
    else
        echo "{\"status\": \"error\", \"message\": \"Album not specified\"}"
    fi
    exit 0
fi

# 17c. Play Allowlisted Live Radio Stream via MPD
if [ "$ACTION" = "play_radio" ]; then
    echo "Content-Type: application/json"
    echo ""
    RADIO_URL=$(get_param "url")
    RADIO_NAME=$(get_param "title")
    case "$RADIO_URL" in
        http://stream.radioparadise.com/flac|\
        http://stream.radioparadise.com/mellow-flac|\
        http://stream.radioparadise.com/rock-flac|\
        http://stream.radioparadise.com/global-flac|\
        http://radio.linn.co.uk:8003/autodj|\
        http://radio.linn.co.uk:8000/autodj|\
        http://server9.nexuscast.com:8056/stream)
            if command -v mpc >/dev/null 2>&1 && mpc clear >/dev/null 2>&1 && mpc add "$RADIO_URL" >/dev/null 2>&1 && mpc play >/dev/null 2>&1; then
                echo "{\"status\": \"ok\", \"message\": \"Playing radio stream $(json_escape "${RADIO_NAME:-$RADIO_URL}")\", \"url\": \"$(json_escape "$RADIO_URL")\"}"
            else
                echo '{"status": "error", "message": "MPD playback failed for radio stream"}'
            fi
            ;;
        *)
            echo '{"status": "error", "message": "Invalid or unapproved radio stream URL"}'
            ;;
    esac
    exit 0
fi

# 18. Hardware Player Status & Real-time Live Sync (MPD + SQLite)
if [ "$ACTION" = "player_status" ]; then
    echo "Content-Type: application/json"
    echo ""
    _rwm=$(resolve_work_mode)
    PS_WM_ID=${_rwm%% *}
    PS_WM=${_rwm##* }
    
    detect_active_streaming
    
    MPC_STAT=$(mpc status 2>/dev/null)
    IS_PLAYING=false
    if echo "$MPC_STAT" | grep -q '\[playing\]'; then
        IS_PLAYING=true
    fi

    load_canonical_dac
    if [ "$CANONICAL_DAC_PRESENT" = "true" ]; then
        DAC_NAME="$DAC_NAME"
    elif [ -f /proc/asound/cards ] && grep -q "sr11" /proc/asound/cards; then
        DAC_NAME="FiiO SR11 Coaxial/Optical Digital Out"
    else
        DAC_NAME="No USB DAC Connected"
    fi
    
    if [ "$EXT_STREAM_ACTIVE" = "true" ]; then
        IS_PLAYING=true
        CUR_REL_FILE=""
        CUR_TITLE="$EXT_DISP_NAME"
        CUR_ARTIST="$EXT_SOURCE"
        CUR_ALBUM="$EXT_FORMAT"
    elif [ "${PS_WM_ID:-$HW_MODE}" != "1" ]; then
        CUR_REL_FILE=""
        case "${PS_WM_ID:-$HW_MODE}" in
            5)
                CUR_TITLE="Apple AirPlay Receiver"
                CUR_ARTIST="Ready (AirPlay Standby)"
                CUR_ALBUM="FiiO ZenStream Bit-Perfect"
                ;;
            4)
                CUR_TITLE="DLNA / UPnP Receiver"
                CUR_ARTIST="Ready (DLNA Standby)"
                CUR_ALBUM="FiiO ZenStream Bit-Perfect"
                ;;
            6)
                CUR_TITLE="Roon Ready Endpoint"
                CUR_ARTIST="Ready (Roon Standby)"
                CUR_ALBUM="FiiO ZenStream Bit-Perfect"
                ;;
            8)
                CUR_TITLE="HQPlayer NAA Receiver"
                CUR_ARTIST="Ready (NAA Port 43210)"
                CUR_ALBUM="Signalyst Network Audio Adapter"
                ;;
            9)
                CUR_TITLE="Squeezelite / LMS Receiver"
                CUR_ARTIST="Ready (Lyrion / SlimProto)"
                CUR_ALBUM="FiiO ZenStream Bit-Perfect"
                ;;
            11)
                CUR_TITLE="Multi-Protocol Mixer (MIX)"
                CUR_ARTIST="Ready (DLNA / AirPlay / Roon)"
                CUR_ALBUM="FiiO ZenStream Bit-Perfect"
                ;;
        esac
    else
        if command -v mpc >/dev/null 2>&1; then
            MPC_LINE=$(mpc current -f "%file%<SEP>%title%<SEP>%artist%<SEP>%album%" 2>/dev/null)
            CUR_REL_FILE=$(echo "$MPC_LINE" | awk -F'<SEP>' '{print $1}')
            CUR_TITLE=$(echo "$MPC_LINE" | awk -F'<SEP>' '{print $2}')
            CUR_ARTIST=$(echo "$MPC_LINE" | awk -F'<SEP>' '{print $3}')
            CUR_ALBUM=$(echo "$MPC_LINE" | awk -F'<SEP>' '{print $4}')
        elif [ -n "$LOCAL_PLAYER" ]; then
            _lp_raw=$("$LOCAL_PLAYER" status 2>/dev/null)
            _lp_st=$(printf '%s' "$_lp_raw" | cut -d'|' -f1)
            _lp_path=$(printf '%s' "$_lp_raw" | cut -d'|' -f2)
            _lp_pos=$(printf '%s' "$_lp_raw" | cut -d'|' -f3)
            [ "$_lp_st" = "playing" ] && IS_PLAYING=true
            if [ -n "$_lp_path" ]; then
                CUR_REL_FILE="$_lp_path"
                CUR_TITLE=$(basename "$_lp_path")
                POS_SEC="${_lp_pos:-0}"
            fi
        fi
    fi
    
    # If stopped or paused without current file, fallback to active playlist item
    if [ -z "$CUR_REL_FILE" ] && command -v mpc >/dev/null 2>&1; then
        MPC_PL_LINE=$(mpc playlist -f "%file%<SEP>%title%<SEP>%artist%<SEP>%album%" 2>/dev/null | head -n 1)
        CUR_REL_FILE=$(echo "$MPC_PL_LINE" | awk -F'<SEP>' '{print $1}')
        [ -z "$CUR_TITLE" ] && CUR_TITLE=$(echo "$MPC_PL_LINE" | awk -F'<SEP>' '{print $2}')
        [ -z "$CUR_ARTIST" ] && CUR_ARTIST=$(echo "$MPC_PL_LINE" | awk -F'<SEP>' '{print $3}')
        [ -z "$CUR_ALBUM" ] && CUR_ALBUM=$(echo "$MPC_PL_LINE" | awk -F'<SEP>' '{print $4}')
    fi
    
    calc_sec() {
        str="$1"
        [ -z "$str" ] && echo 0 && return
        p1=$(echo "$str" | cut -d: -f1)
        p2=$(echo "$str" | cut -d: -f2)
        p3=$(echo "$str" | cut -d: -f3)
        if [ -n "$p3" ]; then
            echo $((p1 * 3600 + p2 * 60 + p3))
        elif [ -n "$p2" ]; then
            echo $((p1 * 60 + p2))
        else
            echo 0
        fi
    }
    
    if [ -n "$MPC_STAT" ]; then
        TIME_LINE=$(echo "$MPC_STAT" | grep -E '^\[(playing|paused)\]' | awk '{print $3}')
        CUR_POS_STR=$(echo "$TIME_LINE" | cut -d/ -f1)
        TOT_DUR_STR=$(echo "$TIME_LINE" | cut -d/ -f2)
        POS_SEC=$(calc_sec "$CUR_POS_STR")
        DUR_SEC=$(calc_sec "$TOT_DUR_STR")
    else
        [ -z "$POS_SEC" ] && POS_SEC=0
        [ -z "$DUR_SEC" ] && DUR_SEC=0
    fi
    
    SR=0
    BITS=0
    BR=0
    IS_DSD=false
    FULL_PATH=""
    
    if [ -n "$CUR_REL_FILE" ]; then
        CLEAN_RP=$(echo "$CUR_REL_FILE" | sed -E 's|^/?USB/||')
        CUE_CLEAN=$(echo "$CLEAN_RP" | sed -E 's/\.cue\/track[0-9]+/\.cue/i')
        
        # Fast RAM cache for track metadata to eliminate repeated SQLite hits during continuous playback
        TRACK_CACHE="/dev/shm/fiio_track_meta_cache"
        DB_META=""
        if [ -f "$TRACK_CACHE" ]; then
            CACHED_KEY=$(head -n 1 "$TRACK_CACHE" 2>/dev/null)
            if [ "$CACHED_KEY" = "KEY:$CUR_REL_FILE" ]; then
                DB_META=$(tail -n +2 "$TRACK_CACHE" 2>/dev/null)
            fi
        fi

        if [ -z "$DB_META" ] && [ -f "$DB_PATH" ]; then
            DB_ESC=$(echo "$CLEAN_RP" | sed "s/'/''/g")
            DB_META=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT replace(TITLE, '|', '-'), replace(ARTIST, '|', '-'), replace(ALBUM, '|', '-'), SAMPLE_RATE, BIT_PER_SAMPLE, BIT_RATE, IS_DSD, replace(PATH, '|', '/'), DURATION FROM SONG WHERE PATH LIKE '%/$DB_ESC' OR PATH LIKE '%$DB_ESC' LIMIT 1;" 2>/dev/null)
            if [ -z "$DB_META" ]; then
                CUE_ESC=$(echo "$CUE_CLEAN" | sed "s/'/''/g")
                DB_META=$(/usr/bin/sqlite3 "$DB_PATH" "SELECT replace(TITLE, '|', '-'), replace(ARTIST, '|', '-'), replace(ALBUM, '|', '-'), SAMPLE_RATE, BIT_PER_SAMPLE, BIT_RATE, IS_DSD, replace(PATH, '|', '/'), DURATION FROM SONG WHERE PATH LIKE '%/$CUE_ESC' OR PATH LIKE '%$CUE_ESC' LIMIT 1;" 2>/dev/null)
            fi
            if [ -n "$DB_META" ]; then
                TMP_TC="${TRACK_CACHE}.tmp.$$.$RANDOM"
                printf "KEY:%s\n%s\n" "$CUR_REL_FILE" "$DB_META" > "$TMP_TC" 2>/dev/null || true
                chmod 644 "$TMP_TC" 2>/dev/null || true
                mv -f "$TMP_TC" "$TRACK_CACHE" 2>/dev/null || true
            fi
        fi
            if [ -n "$DB_META" ]; then
                DTITLE=$(echo "$DB_META" | cut -d'|' -f1)
                DARTIST=$(echo "$DB_META" | cut -d'|' -f2)
                DALBUM=$(echo "$DB_META" | cut -d'|' -f3)
                SR=$(echo "$DB_META" | cut -d'|' -f4)
                BITS=$(echo "$DB_META" | cut -d'|' -f5)
                BR=$(echo "$DB_META" | cut -d'|' -f6)
                ISDSD_VAL=$(echo "$DB_META" | cut -d'|' -f7)
                FULL_PATH=$(echo "$DB_META" | cut -d'|' -f8)
                DUR_VAL=$(echo "$DB_META" | cut -d'|' -f9)
                [ -n "$DTITLE" ] && CUR_TITLE="$DTITLE"
                [ -n "$DARTIST" ] && CUR_ARTIST="$DARTIST"
                [ -n "$DALBUM" ] && CUR_ALBUM="$DALBUM"
                [ "$ISDSD_VAL" = "1" ] && IS_DSD=true
                [ -n "$DUR_VAL" ] && [ "$DUR_VAL" -gt 0 ] && DUR_SEC="$DUR_VAL"
            fi
        
        # Physical path fallback if SQLite has no match
        if [ -z "$FULL_PATH" ]; then
            if [ -e "$CUR_REL_FILE" ]; then
                FULL_PATH="$CUR_REL_FILE"
            fi
            if [ -z "$FULL_PATH" ]; then
            for prefix in "/media/MUSIK" "/tmp/udisk0" "/tmp/udisk1" "/var/lib/mpd/music"; do
                if [ -e "$prefix/$CLEAN_RP" ]; then
                    FULL_PATH="$prefix/$CLEAN_RP"
                    break
                elif [ -e "$prefix/$CUE_CLEAN" ]; then
                    FULL_PATH="$prefix/$CUE_CLEAN"
                    break
                fi
            done
            fi
        fi
        
        # Check DSD status by extension or sample rate
        case "$FULL_PATH" in
            *.dsf|*.DSF|*.dff|*.DFF|*.iso|*.ISO) IS_DSD=true ;;
        esac
        [ -n "$SR" ] && [ "$SR" -ge 2822400 ] && IS_DSD=true
    fi
    
    if [ "$EXT_STREAM_ACTIVE" = "true" ]; then
        if [ -n "$STREAM_ALSA_RATE" ]; then
            SR="$STREAM_ALSA_RATE"
            case "$STREAM_ALSA_BITS" in
                *32*) BITS=32 ;;
                *24*) BITS=24 ;;
                *16*) BITS=16 ;;
                [0-9]*) BITS="$STREAM_ALSA_BITS" ;;
                *) BITS=0 ;;
            esac
            [ "$BITS" -gt 0 ] 2>/dev/null && BR=$((SR * BITS * 2)) || BR=0
        else
            SR=0
            BITS=0
            BR=0
        fi
    fi
    
    [ -z "$CUR_TITLE" ] && CUR_TITLE=$(basename "$CUR_REL_FILE")
    [ -z "$CUR_TITLE" ] && CUR_TITLE="FiiO ZenStream Master"
    [ -z "$CUR_ARTIST" ] && CUR_ARTIST="Audiophile Bit-Perfect"
    [ -z "$CUR_ALBUM" ] && CUR_ALBUM="Hi-Res Master"
    
    TITLE_ESC=$(json_escape "$CUR_TITLE")
    ARTIST_ESC=$(json_escape "$CUR_ARTIST")
    ALBUM_ESC=$(json_escape "$CUR_ALBUM")
    PATH_ESC=$(json_escape "$FULL_PATH")
    
    cat <<EOF
{
  "status": "ok",
  "is_playing": $IS_PLAYING,
  "work_mode_id": ${PS_WM_ID:-5},
  "work_mode": "$(json_escape "${PS_WM:-airplay}")",
  "dac_name": "$(json_escape "$DAC_NAME")",
  "external_stream": {
    "active": $EXT_STREAM_ACTIVE,
    "service": "$(json_escape "$EXT_SERVICE")",
    "display_name": "$(json_escape "$EXT_DISP_NAME")",
    "format": "$(json_escape "$EXT_FORMAT")",
    "source": "$(json_escape "$EXT_SOURCE")"
  },
  "position_sec": $POS_SEC,
  "position_ms": $((POS_SEC * 1000)),
  "track": {
    "title": "$TITLE_ESC",
    "artist": "$ARTIST_ESC",
    "album": "$ALBUM_ESC",
    "path": "$PATH_ESC",
    "duration": ${DUR_SEC:-0},
    "sample_rate": ${SR:-0},
    "bit_depth": ${BITS:-0},
    "bitrate": ${BR:-0},
    "is_dsd": $IS_DSD
  }
}
EOF
    exit 0
fi
# 19. Hardware Player Commands (toggle, next, prev, seek, play, pause)
if [ "$ACTION" = "play_control" ] || [ "$ACTION" = "player_cmd" ]; then
    echo "Content-Type: application/json"
    echo ""
    
    CMD=$(get_param "cmd")
    if ! command -v mpc >/dev/null 2>&1; then
        if [ -z "$LOCAL_PLAYER" ]; then
            echo "{\"status\": \"error\", \"code\": \"player_unavailable\", \"message\": \"$(json_escape "$(msg_l 'Internal local player unavailable' 'Trình phát nội bộ không khả dụng')")\"}"
            exit 0
        fi
        case "$CMD" in
            next|prev|toggle|play|pause|resume|stop)
                run_privileged "$LOCAL_PLAYER" "$CMD" >/dev/null 2>&1
                echo "{\"status\": \"ok\", \"cmd\": \"$CMD\"}"
                ;;
            seek)
                POS=$(get_param "pos")
                case "$POS" in ''|*[!0-9]*) POS=0 ;; esac
                run_privileged "$LOCAL_PLAYER" seek "$POS" >/dev/null 2>&1
                echo "{\"status\": \"ok\", \"cmd\": \"seek\", \"pos_sec\": $POS}"
                ;;
            *)
                echo "{\"status\": \"error\", \"message\": \"Unknown cmd\"}"
                ;;
        esac
        exit 0
    fi
    
    if [ "$CMD" = "next" ]; then
        mpc next >/dev/null 2>&1
        echo "{\"status\": \"ok\", \"cmd\": \"next\"}"
    elif [ "$CMD" = "prev" ]; then
        mpc prev >/dev/null 2>&1
        echo "{\"status\": \"ok\", \"cmd\": \"prev\"}"
    elif [ "$CMD" = "toggle" ]; then
        mpc toggle >/dev/null 2>&1
        echo "{\"status\": \"ok\", \"cmd\": \"toggle\"}"
    elif [ "$CMD" = "play" ]; then
        mpc play >/dev/null 2>&1
        echo "{\"status\": \"ok\", \"cmd\": \"play\"}"
    elif [ "$CMD" = "pause" ]; then
        mpc pause >/dev/null 2>&1
        echo "{\"status\": \"ok\", \"cmd\": \"pause\"}"
    elif [ "$CMD" = "seek" ]; then
        POS=$(get_param "pos")
        case "$POS" in ''|*[!0-9]*) POS=0 ;; esac
        mpc seek "$POS" >/dev/null 2>&1
        echo "{\"status\": \"ok\", \"cmd\": \"seek\", \"pos_sec\": $POS}"
    else
        echo "{\"status\": \"error\", \"message\": \"Unknown cmd\"}"
    fi
    exit 0
fi

# 16. Audio Stream Endpoint
if [ "$ACTION" = "stream" ]; then
    FILE_PARAM=$(get_param "file")
    
    # N79 (MUSE audit): resolve symlinks - a planted symlink on the USB
    # stick must not read outside the music allowlist. Fail closed when
    # readlink -f is unavailable.
    REAL_PATH=$(readlink -f "$FILE_PARAM" 2>/dev/null)
    if [ -n "$REAL_PATH" ] && is_safe_audio_path "$REAL_PATH" && [ -f "$REAL_PATH" ]; then
        FILE_PARAM="$REAL_PATH"
    elif [ -n "$FILE_PARAM" ] && is_safe_audio_path "$FILE_PARAM" && [ -f "$FILE_PARAM" ] && [ ! -L "$FILE_PARAM" ]; then
        : # regular file inside the allowlist, not a symlink
    else
        echo "Status: 403 Forbidden"
        echo "Content-Type: application/json"
        echo ""
        echo '{"error": "Access denied or file not found"}'
        exit 0
    fi
        MIME="audio/flac"
        case "$FILE_PARAM" in
            *.mp3) MIME="audio/mpeg" ;;
            *.wav) MIME="audio/wav" ;;
            *.m4a|*.aac) MIME="audio/mp4" ;;
            *.dsf|*.dff) MIME="application/octet-stream" ;;
            *.ape) MIME="audio/x-ape" ;;
        esac
        FILE_SZ=$(ls -ln "$FILE_PARAM" 2>/dev/null | awk '{print $5}')
        [ -z "$FILE_SZ" ] && FILE_SZ=$(wc -c < "$FILE_PARAM" 2>/dev/null)
        echo "Content-Type: $MIME"
        echo "Content-Length: $FILE_SZ"
        echo "Accept-Ranges: bytes"
        echo "Cache-Control: public, max-age=86400"
        echo ""
        cat "$FILE_PARAM"
        exit 0
fi



# 17. Wi-Fi Endpoints (Audiophile Network Manager)
WIFI_MGR=""
if [ -x "/usr/data/fiio/scripts/fiio-wifi-watchdog.sh" ]; then
    WIFI_MGR="/usr/data/fiio/scripts/fiio-wifi-watchdog.sh"
elif [ -x "/usr/local/bin/fiio-wifi-watchdog.sh" ]; then
    WIFI_MGR="/usr/local/bin/fiio-wifi-watchdog.sh"
elif [ -x "$SCRIPT_DIR/../../scripts/fiio-wifi-watchdog.sh" ]; then
    WIFI_MGR="$SCRIPT_DIR/../../scripts/fiio-wifi-watchdog.sh"
fi

if [ "$ACTION" = "wifi_status" ]; then
    echo "Content-Type: application/json"
    echo ""
    if [ -n "$WIFI_MGR" ]; then
        "$WIFI_MGR" status
        exit 0
    fi

    WIFI_DEV=$(nmcli -t -f DEVICE,TYPE,STATE,CONNECTION dev 2>/dev/null | grep -E "^wlan0" | head -n1)
    W_STATE=$(echo "$WIFI_DEV" | cut -d: -f3)
    W_CONN=$(echo "$WIFI_DEV" | cut -d: -f4)
    W_IP=$(get_wlan_client_ip)
    W_SIGNAL="0"
    IS_CONN="false"
    IS_HOTSPOT="false"
    
    if [ "$W_IP" = "10.0.0.10" ] || { [ -z "$W_IP" ] && { [ -f "/dev/shm/fiio_hotspot_active" ] || [ -f "/tmp/fiio_hotspot_active" ]; }; }; then
        IS_HOTSPOT="true"
        W_STATE="hotspot"
        W_CONN="FiiO-SR11-Setup"
        W_IP="10.0.0.10"
        W_SIGNAL="100"
    elif [ -n "$W_IP" ] && [ "$W_IP" != "10.0.0.10" ] && [ "$W_IP" != "127.0.0.1" ]; then
        IS_CONN="true"
        W_STATE="connected"
        rm -f /dev/shm/fiio_hotspot_active /tmp/fiio_hotspot_active 2>/dev/null || true
        [ -z "$W_CONN" ] && W_CONN=$(wpa_cli -i wlan0 status 2>/dev/null | grep "^ssid=" | cut -d= -f2)
        [ -z "$W_CONN" ] && W_CONN="Wi-Fi"
        if [ -f /proc/net/wireless ]; then
            _wl_lvl=$(awk '/wlan0/{gsub(/\./,"",$4); print $4}' /proc/net/wireless 2>/dev/null | head -n1)
            case "$_wl_lvl" in
                -[0-9]*) _sig=$((2 * (_wl_lvl + 100))); [ "$_sig" -lt 0 ] && _sig=0; [ "$_sig" -gt 100 ] && _sig=100; W_SIGNAL="$_sig" ;;
                [0-9]*) [ "$_wl_lvl" -le 100 ] && W_SIGNAL="$_wl_lvl" ;;
            esac
        fi
    elif [ "$W_STATE" = "connected" ] && [ -n "$W_CONN" ]; then
        IS_CONN="true"
        W_SIGNAL=$(nmcli -t -f IN-USE,SIGNAL dev wifi list 2>/dev/null | grep -E "^\*:" | cut -d: -f2 | head -n1)
        case "$W_SIGNAL" in ''|*[!0-9]*) W_SIGNAL="0" ;; esac
    fi
    printf '{"device":"wlan0","state":"%s","connected":%s,"ssid":"%s","ip":"%s","signal":%s,"hotspot_active":%s,"hotspot_ssid":"FiiO-SR11-Setup","hotspot_ip":"10.0.0.10"}\n' "$(json_escape "$W_STATE")" "$IS_CONN" "$(json_escape "$W_CONN")" "$(json_escape "$W_IP")" "$W_SIGNAL" "$IS_HOTSPOT"
    exit 0
fi

if [ "$ACTION" = "wifi_scan" ]; then
    ifconfig wlan0 up 2>/dev/null
    wpa_cli -i wlan0 scan 2>/dev/null
    sleep 1
    echo "Content-Type: application/json"
    echo ""
    if [ -x "/usr/data/fiio/scripts/wifi-scan.sh" ]; then
        /usr/data/fiio/scripts/wifi-scan.sh
    elif [ -x "/usr/local/bin/wifi-scan.sh" ]; then
        /usr/local/bin/wifi-scan.sh
    elif [ -x "$SCRIPT_DIR/../../scripts/wifi-scan.sh" ]; then
        "$SCRIPT_DIR/../../scripts/wifi-scan.sh"
    elif [ -x "/usr/local/bin/wifi-scan.py" ] && command -v python3 >/dev/null 2>&1; then
        /usr/local/bin/wifi-scan.py
    elif [ -x "/usr/data/fiio/scripts/wifi-scan.py" ] && command -v python3 >/dev/null 2>&1; then
        "/usr/data/fiio/scripts/wifi-scan.py"
    else
        # Embedded Busybox awk Wi-Fi scanner fallback
        wpa_cli -i wlan0 scan_results 2>/dev/null | awk -F'\t' '
        NR > 1 && $5 != "" {
            dbm = $3 + 0;
            sig = 2 * (dbm + 100);
            if (sig < 0) sig = 0;
            if (sig > 100) sig = 100;
            sec = ($4 ~ /WPA/) ? "WPA2" : "Open";
            ssid = $5;
            gsub(/"/, "\\\"", ssid);
            if (!seen[ssid] || sig > best_sig[ssid]) {
                seen[ssid] = 1;
                best_sig[ssid] = sig;
                best_sec[ssid] = sec;
                best_bssid[ssid] = $1;
                best_chan[ssid] = $2;
            }
        }
        END {
            printf("[");
            first = 1;
            for (s in seen) {
                if (!first) printf(",");
                printf("{\"ssid\":\"%s\",\"signal\":%d,\"security\":\"%s\",\"bssid\":\"%s\",\"channel\":\"%s\"}",
                       s, best_sig[s], best_sec[s], best_bssid[s], best_chan[s]);
                first = 0;
            }
            printf("]\n");
        }' 2>/dev/null || echo "[]"
    fi
    exit 0
fi

if [ "$ACTION" = "wifi_connect" ]; then
    echo "Content-Type: application/json"
    echo ""
    
    # Read payload from stdin (POST body) — reuse the merged capture when present
    if [ -n "$POST_BODY" ]; then
        BODY="$POST_BODY"
    elif [ -n "$CONTENT_LENGTH" ] && [ "$CONTENT_LENGTH" -gt 0 ] 2>/dev/null; then
        BODY=$(head -c "$CONTENT_LENGTH" 2>/dev/null || cat)
    else
        BODY=$(cat 2>/dev/null)
    fi

    SSID=""
    PASS=""
    if command -v python3 >/dev/null 2>&1; then
        detect_py_bin
        WIFI_CONF=$(FIIO_WIFI_BODY="$BODY" "$PY_BIN" -c '
import os, json, urllib.parse
body = os.environ.get("FIIO_WIFI_BODY", "").strip()
ssid = ""
password = ""
if body.startswith("{"):
    try:
        d = json.loads(body)
        ssid = str(d.get("ssid", ""))
        password = str(d.get("password", ""))
    except Exception:
        pass
else:
    try:
        params = urllib.parse.parse_qs(body)
        ssid = params.get("ssid", [""])[0]
        password = params.get("password", [""])[0]
    except Exception:
        pass

if not ssid:
    qs = os.environ.get("QUERY_STRING", "")
    params = urllib.parse.parse_qs(qs)
    ssid = params.get("ssid", [""])[0]
    if not password:
        password = params.get("password", [""])[0]
elif not password:
    qs = os.environ.get("QUERY_STRING", "")
    params = urllib.parse.parse_qs(qs)
    password = params.get("password", [""])[0]

clean_ssid = ssid.replace("\n", "").replace("\r", "")
clean_pass = password.replace("\n", "").replace("\r", "")
print(f"SSID={clean_ssid}")
print(f"PASS={clean_pass}")
' 2>/dev/null)
        while IFS='=' read -r k v; do
            [ "$k" = "SSID" ] && SSID="$v"
            [ "$k" = "PASS" ] && PASS="$v"
        done <<EOF
$WIFI_CONF
EOF
    else
        # Embedded BusyBox POSIX shell parser (no python needed)
        urldecode() {
            printf '%b' "$(echo "$1" | sed 's/\\/\\\\/g; s/+/ /g; s/%\([0-9a-fA-F]\{2\}\)/\\x\1/g')"
        }
        BODY_FLAT=$(printf '%s' "$BODY" | tr -d '\r\n' | sed 's/^[[:space:]]*//')
        case "$BODY_FLAT" in
            "{"*)
                SSID=$(printf '%s' "$BODY_FLAT" | sed -n 's/.*"ssid"[[:space:]]*:[[:space:]]*"\(\([^"\\]\|\\.\)*\)".*/\1/p' | sed 's/\\"/"/g; s/\\\\/\\/g')
                PASS=$(printf '%s' "$BODY_FLAT" | sed -n 's/.*"password"[[:space:]]*:[[:space:]]*"\(\([^"\\]\|\\.\)*\)".*/\1/p' | sed 's/\\"/"/g; s/\\\\/\\/g')
                ;;
            *)
                RAW_SSID=$(echo "$BODY" | grep -o -E '(^|&)ssid=[^&]+' | head -n1 | cut -d= -f2-)
                RAW_PASS=$(echo "$BODY" | grep -o -E '(^|&)password=[^&]*' | head -n1 | cut -d= -f2-)
                [ -n "$RAW_SSID" ] && SSID=$(urldecode "$RAW_SSID")
                [ -n "$RAW_PASS" ] && PASS=$(urldecode "$RAW_PASS")
                ;;
        esac
        if [ -z "$SSID" ]; then
            RAW_SSID=$(echo "$QS" | grep -o -E '(^|&)ssid=[^&]+' | head -n1 | cut -d= -f2-)
            [ -n "$RAW_SSID" ] && SSID=$(urldecode "$RAW_SSID")
        fi
        if [ -z "$PASS" ]; then
            RAW_PASS=$(echo "$QS" | grep -o -E '(^|&)password=[^&]*' | head -n1 | cut -d= -f2-)
            [ -n "$RAW_PASS" ] && PASS=$(urldecode "$RAW_PASS")
        fi
    fi

    if [ -z "$SSID" ]; then
        echo '{"status": "error", "message": "SSID cannot be empty"}'
        exit 0
    fi

    if [ -n "$WIFI_MGR" ]; then
        # Prefer background association: a synchronous connect holds this
        # request open for 25-35s across a network transition and the browser
        # reports "API unreachable" even though the connect succeeds.
        if "$WIFI_MGR" 2>/dev/null | grep -q "connect_async"; then
            run_privileged "$WIFI_MGR" connect_async "$SSID" "$PASS"
        else
            run_privileged "$WIFI_MGR" connect "$SSID" "$PASS"
        fi
        PASS=""
        BODY=""
        WIFI_CONF=""
        exit 0
    fi

    # Turn down hotspot mode if active before connecting as client
    run_privileged nmcli connection down FiiO-SR11-Hotspot >/dev/null 2>&1 || true
    run_privileged nmcli connection down FiiO-SR11-Hotspot >/dev/null 2>&1 || true
    
    # Delete any stale connection profile for this SSID to avoid conflicts
    run_privileged nmcli connection delete -- "$SSID" >/dev/null 2>&1 || true
    
    if [ -n "$PASS" ]; then
        OUT=$(run_privileged nmcli dev wifi connect -- "$SSID" password "$PASS" 2>&1)
    else
        OUT=$(run_privileged nmcli dev wifi connect -- "$SSID" 2>&1)
    fi
    RES=$?
    
    # Immediately wipe credentials from memory
    PASS=""
    BODY=""
    WIFI_CONF=""
    
    if [ $RES -eq 0 ]; then
        sleep 2
        IP=$(ip -4 addr show wlan0 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | head -n1)
        run_privileged nmcli connection down FiiO-SR11-Hotspot >/dev/null 2>&1 || true
        printf '{"status": "ok", "message": "Connected successfully", "ssid": "%s", "ip": "%s"}\n' "$(json_escape "$SSID")" "$(json_escape "$IP")"
    else
        # Re-activate setup hotspot so user keeps access
        run_privileged nmcli connection up FiiO-SR11-Hotspot >/dev/null 2>&1 || run_privileged nmcli connection up FiiO-SR11-Hotspot >/dev/null 2>&1 || true
        CLEAN_ERR=$(json_escape "$OUT")
        printf '{"status": "error", "message": "%s"}\n' "$CLEAN_ERR"
    fi
    exit 0
fi

if [ "$ACTION" = "wifi_disconnect" ]; then
    echo "Content-Type: application/json"
    echo ""
    if [ -n "$WIFI_MGR" ]; then
        run_privileged "$WIFI_MGR" disconnect
        exit 0
    fi
    OUT=$(run_privileged nmcli dev disconnect wlan0 2>&1)
    echo '{"status": "ok", "message": "Wi-Fi disconnected"}'
    exit 0
fi

if [ "$ACTION" = "hotspot_start" ]; then
    echo "Content-Type: application/json"
    echo ""
    if [ -n "$WIFI_MGR" ]; then
        run_privileged "$WIFI_MGR" hotspot_start >/dev/null 2>&1
    elif command -v nmcli >/dev/null 2>&1; then
        run_privileged nmcli connection up FiiO-SR11-Hotspot >/dev/null 2>&1 || run_privileged nmcli connection up FiiO-SR11-Hotspot >/dev/null 2>&1
    fi
    echo '{"status": "ok", "message": "Đã kích hoạt Wi-Fi Hotspot FiiO-SR11-Setup (Mạng mở không mật khẩu, IP: 10.0.0.10)"}'
    exit 0
fi

if [ "$ACTION" = "hotspot_stop" ]; then
    echo "Content-Type: application/json"
    echo ""
    if [ -n "$WIFI_MGR" ]; then
        run_privileged "$WIFI_MGR" hotspot_stop >/dev/null 2>&1
    elif command -v nmcli >/dev/null 2>&1; then
        run_privileged nmcli connection down FiiO-SR11-Hotspot >/dev/null 2>&1 || run_privileged nmcli connection down FiiO-SR11-Hotspot >/dev/null 2>&1
    fi
    echo '{"status": "ok", "message": "Đã tắt Wi-Fi Hotspot"}'
    exit 0
fi


# 18. FiiO SR11 Audio Output Routing & HDMI Control (Dynamic Output Name Resolution)
if [ "$ACTION" = "set_output" ]; then
    echo "Content-Type: application/json"
    echo ""
    DEV=$(get_param "dev")

    if command -v mpc >/dev/null 2>&1; then
        USB_OUT_ID=""
        INTERNAL_OUT_ID=""
        while IFS='|' read -r id name state; do
            if [ "$name" = "ZenStream USB DAC" ]; then
                USB_OUT_ID="$id"
            elif [ "$name" = "ZenStream Internal Audio" ]; then
                INTERNAL_OUT_ID="$id"
            fi
        done <<EOF
$(mpc outputs 2>/dev/null | sed -E -n 's/^Output ([0-9]+) \((.+)\) is (.+)$/\1|\2|\3/p')
EOF

        _out_ok=1
        if [ "$DEV" = "usb" ]; then
            if [ -n "$USB_OUT_ID" ]; then
                mpc enable "$USB_OUT_ID" >/dev/null 2>&1
                [ -n "$INTERNAL_OUT_ID" ] && mpc disable "$INTERNAL_OUT_ID" >/dev/null 2>&1
                echo "{\"status\": \"ok\", \"mode\": \"usb\", \"output_id\": $USB_OUT_ID, \"device\": \"$(json_escape "${USB_ALSA_IDENT:-hw:USB}")\", \"message\": \"Đã chuyển sang ngõ xuất USB DAC Bit-Perfect\"}"
            else
                _out_ok=0
                echo '{"status": "error", "mode": "usb", "message": "Chưa kết nối USB DAC hoặc ngõ xuất USB chưa sẵn sàng"}'
            fi
        elif [ "$DEV" = "hdmi" ] || [ "$DEV" = "spdif" ] || [ "$DEV" = "internal" ] || [ "$DEV" = "coax" ] || [ "$DEV" = "opt" ]; then
            if [ -n "$INTERNAL_OUT_ID" ]; then
                [ -n "$USB_OUT_ID" ] && mpc disable "$USB_OUT_ID" >/dev/null 2>&1
                mpc enable "$INTERNAL_OUT_ID" >/dev/null 2>&1
                echo "{\"status\": \"ok\", \"mode\": \"$DEV\", \"output_id\": $INTERNAL_OUT_ID, \"device\": \"$(json_escape "${INTERNAL_ALSA_IDENT:-hw:Internal}")\", \"message\": \"Đã chuyển sang ngõ xuất kỹ thuật số nội bộ\"}"
            else
                _out_ok=0
                echo "{\"status\": \"error\", \"mode\": \"$DEV\", \"message\": \"Không tìm thấy ngõ xuất âm thanh nội bộ\"}"
            fi
        elif [ "$DEV" = "both" ]; then
            [ -n "$USB_OUT_ID" ] && mpc enable "$USB_OUT_ID" >/dev/null 2>&1
            [ -n "$INTERNAL_OUT_ID" ] && mpc enable "$INTERNAL_OUT_ID" >/dev/null 2>&1
            echo '{"status": "ok", "mode": "both", "message": "Đã kích hoạt xuất song song cả USB DAC và ngõ nội bộ"}'
        else
            _out_ok=0
            echo '{"status": "error", "message": "Invalid output dev"}'
        fi
    else
        # Embedded FiiO SR11 hardware routing (no MPD): manage SYSCONFIG.OUT_DEV & fiio_config.json
        _out_ok=0
        case "$DEV" in
            usb)
                load_canonical_dac
                if [ "$CANONICAL_DAC_PRESENT" = "true" ]; then
                    _out_ok=1
                    _m_usb=$(msg_l "Switched output to USB DAC (Bit-Perfect)" "Đã chuyển sang ngõ xuất USB DAC Bit-Perfect")
                    echo "{\"status\": \"ok\", \"mode\": \"usb\", \"device\": \"$(json_escape "${DAC_ALSA_DEV:-plughw:1,0}")\", \"message\": \"$(json_escape "$_m_usb")\"}"
                else
                    _m_nousb=$(msg_l "USB DAC not connected or not ready" "Chưa kết nối USB DAC hoặc ngõ xuất USB chưa sẵn sàng")
                    echo "{\"status\": \"error\", \"mode\": \"usb\", \"message\": \"$(json_escape "$_m_nousb")\"}"
                fi
                ;;
            coax|opt|spdif|internal|hdmi)
                _out_ok=1
                _m_spdif=$(msg_l "Switched digital output to S/PDIF ($DEV)" "Đã chuyển sang ngõ xuất kỹ thuật số S/PDIF ($DEV)")
                echo "{\"status\": \"ok\", \"mode\": \"$DEV\", \"device\": \"hw:0,4\", \"message\": \"$(json_escape "$_m_spdif")\"}"
                ;;
            both)
                _m_both=$(msg_l "FiiO SR11 supports only 1 digital output at a time (USB / Coaxial / Optical)" "FiiO SR11 chỉ hỗ trợ chọn 1 ngõ ra số tại một thời điểm (USB / Coaxial / Optical)")
                echo "{\"status\": \"error\", \"mode\": \"both\", \"message\": \"$(json_escape "$_m_both")\"}"
                ;;
            *)
                echo '{"status": "error", "message": "Invalid output dev"}'
                ;;
        esac
        if [ "$_out_ok" -eq 1 ]; then
            if [ "$CONFIG_FILE" = "/etc/fiio_config.json" ] && [ -d "/usr/data/fiio" ] && [ ! -s /usr/data/fiio/config/fiio_config.json ] && [ -f /etc/fiio_config.json ]; then
                mkdir -p /usr/data/fiio/config 2>/dev/null || true
                cp -f /etc/fiio_config.json /usr/data/fiio/config/fiio_config.json 2>/dev/null && CONFIG_FILE=/usr/data/fiio/config/fiio_config.json
            fi
            if [ -f "$CONFIG_FILE" ]; then
                sed 's/\("out_dev"[ \t]*:[ \t]*"\)[^"]*"/\1'"$DEV"'"/' "$CONFIG_FILE" > "${CONFIG_FILE}.tmp.$$" 2>/dev/null && \
                    mv -f "${CONFIG_FILE}.tmp.$$" "$CONFIG_FILE" 2>/dev/null || rm -f "${CONFIG_FILE}.tmp.$$" 2>/dev/null
            fi
        fi
    fi

    # Update FiiO Hardware SQLite sysconfig.db & ALSA S/PDIF mux on valid output change
    if [ "${_out_ok:-0}" -eq 1 ]; then
        _sysdb="${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}"
        if [ -f "$_sysdb" ] && command -v sqlite3 >/dev/null 2>&1; then
            if [ "$DEV" = "usb" ]; then
                sqlite3 "$_sysdb" "UPDATE SYSCONFIG SET OUT_DEV = 3 WHERE ID = 1;" 2>/dev/null || true
            else
                sqlite3 "$_sysdb" "UPDATE SYSCONFIG SET OUT_DEV = 4 WHERE ID = 1;" 2>/dev/null || true
                command -v amixer >/dev/null 2>&1 && amixer -c 0 cset numid=19 13 >/dev/null 2>&1 || true
            fi
        fi
        # Recycle active streaming backend asynchronously so new output takes effect immediately
        if [ -f "/usr/data/fiio/db/sysconfig.db" ] || pidof naa-sr11d >/dev/null 2>&1 || pidof squeezelite >/dev/null 2>&1; then
            (
                [ -x /usr/data/fiio/scripts/airplay-detect-dac.sh ] && /usr/data/fiio/scripts/airplay-detect-dac.sh >/dev/null 2>&1 || true
                if pidof naa-sr11d >/dev/null 2>&1; then
                    for _nb in /usr/local/bin/fiio-naa-backend.sh /usr/data/fiio/scripts/fiio-naa-backend.sh; do
                        [ -x "$_nb" ] && { "$_nb" restart >/dev/null 2>&1 || true; break; }
                    done
                elif pidof squeezelite >/dev/null 2>&1; then
                    for _sb in /usr/local/bin/fiio-squeezelite-backend.sh /usr/data/fiio/scripts/fiio-squeezelite-backend.sh; do
                        [ -x "$_sb" ] && { "$_sb" restart >/dev/null 2>&1 || true; break; }
                    done
                elif pidof shairport-sync >/dev/null 2>&1; then
                    killall shairport-sync avahi-publish-service 2>/dev/null || true
                fi
                pidof mq_player >/dev/null 2>&1 && killall mq_player 2>/dev/null || true
                [ -x /usr/local/bin/fiio-sr11-display.sh ] && /usr/local/bin/fiio-sr11-display.sh sync >/dev/null 2>&1 || true
            ) </dev/null >/dev/null 2>&1 &
        fi
    fi
    # Restart local USB player onto the newly selected ALSA device if currently playing
    if [ "${_out_ok:-0}" -eq 1 ] && ! command -v mpc >/dev/null 2>&1 && [ -n "$LOCAL_PLAYER" ]; then
        _lp_cur=$("$LOCAL_PLAYER" status 2>/dev/null | cut -d'|' -f1)
        if [ "$_lp_cur" = "playing" ]; then
            "$LOCAL_PLAYER" pause </dev/null >/dev/null 2>&1 || true
            "$LOCAL_PLAYER" resume </dev/null >/dev/null 2>&1 || true
        fi
    fi
    rm -f /dev/shm/fiio_status_cache.json /tmp/fiio_status_cache.json 2>/dev/null || true
    exit 0
fi

if [ "$ACTION" = "get_output" ]; then
    echo "Content-Type: application/json"
    echo ""
    if command -v mpc >/dev/null 2>&1; then
        USB_STATE="disabled"
        INTERNAL_STATE="disabled"
        USB_ID=""
        INTERNAL_ID=""
        while IFS='|' read -r id name state; do
            if [ "$name" = "ZenStream USB DAC" ]; then
                USB_STATE="$state"
                USB_ID="$id"
            elif [ "$name" = "ZenStream Internal Audio" ]; then
                INTERNAL_STATE="$state"
                INTERNAL_ID="$id"
            fi
        done <<EOF
$(mpc outputs 2>/dev/null | sed -E -n 's/^Output ([0-9]+) \((.+)\) is (.+)$/\1|\2|\3/p')
EOF

        MODE="none"
        if [ "$USB_STATE" = "enabled" ] && [ "$INTERNAL_STATE" = "enabled" ]; then
            MODE="both"
        elif [ "$USB_STATE" = "enabled" ]; then
            MODE="usb"
        elif [ "$INTERNAL_STATE" = "enabled" ]; then
            MODE="internal"
        fi
        printf '{"status": "ok", "mode": "%s", "usb_dac": "%s", "internal": "%s", "usb_id": "%s", "internal_id": "%s", "usb_ident": "%s"}\n' "$MODE" "$USB_STATE" "$INTERNAL_STATE" "$USB_ID" "$INTERNAL_ID" "${USB_ALSA_IDENT:-none}"
    else
        load_canonical_dac
        MODE="usb"
        if [ -f "$CONFIG_FILE" ]; then
            _cfg_o=$(grep -oE '"out_dev"[[:space:]]*:[[:space:]]*"[a-z_]+"' "$CONFIG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
            [ -n "$_cfg_o" ] && MODE="$_cfg_o"
        fi
        [ -f "${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}" ] && command -v sqlite3 >/dev/null 2>&1 && {
            _out_id=$(sqlite3 "${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}" 'SELECT OUT_DEV FROM SYSCONFIG WHERE ID=1;' 2>/dev/null)
            case "$_out_id" in
                1) MODE="coax" ;;
                2) MODE="opt" ;;
                3) MODE="usb" ;;
                4)
                    case "$MODE" in
                        coax|opt|spdif) ;;
                        *) MODE="coax" ;;
                    esac
                    ;;
            esac
        }
        USB_STATE="disabled"
        INTERNAL_STATE="disabled"
        [ "$MODE" = "usb" ] && [ "$CANONICAL_DAC_PRESENT" = "true" ] && USB_STATE="enabled"
        [ "$MODE" != "usb" ] && INTERNAL_STATE="enabled"
        printf '{"status": "ok", "mode": "%s", "usb_dac": "%s", "internal": "%s", "usb_ident": "%s"}\n' "$MODE" "$USB_STATE" "$INTERNAL_STATE" "$(json_escape "${DAC_ALSA_DEV:-none}")"
    fi
    exit 0
fi

if [ "$ACTION" = "set_hdmi_mode" ]; then
    echo "Content-Type: application/json"
    echo ""
    if [ "$HAS_HDMI_AUDIO" != "true" ]; then
        _m_nohdmi=$(msg_l "HDMI audio output is not supported on this platform" "Platform này không có ngõ xuất HDMI — điều khiển HDMI bị vô hiệu")
        echo "{\"status\": \"error\", \"code\": \"not_supported\", \"message\": \"$(json_escape "$_m_nohdmi")\"}"
        exit 0
    fi
    MODE=$(get_param "mode")
    if [ "$MODE" = "pure_audio" ]; then
        echo 1 > /sys/class/graphics/fb0/blank 2>/dev/null || true
        echo '{"status": "ok", "mode": "pure_audio", "message": "Đã bật Audiophile Pure Audio: Tắt tín hiệu video HDMI để triệt tiêu nhiễu RF"}'
    elif [ "$MODE" = "display_on" ]; then
        echo 0 > /sys/class/graphics/fb0/blank 2>/dev/null || true
        echo '{"status": "ok", "mode": "display_on", "message": "Đã bật cổng hiển thị video HDMI"}'
    fi
    exit 0
fi

# 18.1b FiiO SR11 Pure Audio Blackout Mode (EMI Reduction & Backlight/RGB Dimm)
if [ "$ACTION" = "pure_audio" ] || [ "$ACTION" = "set_pure_audio" ]; then
    echo "Content-Type: application/json"
    echo ""
    ENABLED=$(get_param "enabled")
    CURR_BRIGHTNESS=5
    [ -f "/sys/class/backlight/backlight/brightness" ] && CURR_BRIGHTNESS=$(cat "/sys/class/backlight/backlight/brightness" 2>/dev/null || echo 5)
    PREV_B_FILE="/tmp/pure_audio_prev_brightness"

    if [ "$ENABLED" = "true" ] || [ "$ENABLED" = "1" ] || { [ -z "$ENABLED" ] && [ "$CURR_BRIGHTNESS" -gt 1 ]; }; then
        # Pure Audio Blackout: minimal EMI, lowest backlight, RGB OFF
        [ "$CURR_BRIGHTNESS" -gt 1 ] 2>/dev/null && echo "$CURR_BRIGHTNESS" > "$PREV_B_FILE" 2>/dev/null || true
        [ -f "/sys/class/backlight/backlight/brightness" ] && echo 1 > /sys/class/backlight/backlight/brightness 2>/dev/null || true
        if [ -f "/usr/data/fiio/db/sysconfig.db" ] && command -v sqlite3 >/dev/null 2>&1; then
            sqlite3 /usr/data/fiio/db/sysconfig.db "UPDATE SYSCONFIG SET LIGHT_LEVEL = 1, RGB_STATUS = 0 WHERE ID = 1;" 2>/dev/null || true
        fi
        echo '{"status": "ok", "pure_audio": true, "brightness": 1, "rgb_status": 0, "message": "Đã kích hoạt chế độ Pure Audio Blackout (Giảm tối đa nhiễu EMI)"}'
    else
        # Standard Display & RGB: Restore previous user brightness or default to 5
        RESTORE_B=5
        if [ -f "$PREV_B_FILE" ]; then
            SAVED_B=$(cat "$PREV_B_FILE" 2>/dev/null || echo 5)
            [ -n "$SAVED_B" ] && [ "$SAVED_B" -gt 1 ] 2>/dev/null && RESTORE_B="$SAVED_B"
            rm -f "$PREV_B_FILE" 2>/dev/null || true
        fi
        [ -f "/sys/class/backlight/backlight/brightness" ] && echo "$RESTORE_B" > /sys/class/backlight/backlight/brightness 2>/dev/null || true
        if [ -f "/usr/data/fiio/db/sysconfig.db" ] && command -v sqlite3 >/dev/null 2>&1; then
            sqlite3 /usr/data/fiio/db/sysconfig.db "UPDATE SYSCONFIG SET LIGHT_LEVEL = 2, RGB_STATUS = 1 WHERE ID = 1;" 2>/dev/null || true
        fi
        echo "{\"status\": \"ok\", \"pure_audio\": false, \"brightness\": $RESTORE_B, \"rgb_status\": 1, \"message\": \"Đã trở về chế độ hiển thị tiêu chuẩn\"}"
    fi
    exit 0
fi

# 18.2 FiiO SR11 Hardware Streaming Mode Engine (Direct Ingenic IPC)
if [ "$ACTION" = "get_work_mode" ]; then
    echo "Content-Type: application/json"
    echo ""
    WM=5
    [ -n "$MOCK_WORK_MODE" ] && WM="$MOCK_WORK_MODE"
    DB_FILE="${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}"
    if [ -f "$DB_FILE" ] && command -v sqlite3 >/dev/null 2>&1; then
        _val=$(sqlite3 "$DB_FILE" 'SELECT WORK_MODE FROM SYSCONFIG WHERE ID=1;' 2>/dev/null)
        [ -n "$_val" ] && WM="$_val"
    fi
    MODE_KEY="airplay"
    MODE_NAME="Apple AirPlay (Spotify / Apple Music)"
    AUDIO_MODE=""
    for af in /usr/data/fiio/audio_mode /tmp/audio_mode; do
        if [ -f "$af" ]; then
            AUDIO_MODE=$(cat "$af" 2>/dev/null | tr -d '\r\n')
            [ -n "$AUDIO_MODE" ] && break
        fi
    done

    # Engine truth beats a stale vendor DB row for display, WITHOUT mutating
    # SYSCONFIG during a read-only GET (rewriting WORK_MODE=11 here would race
    # with hardware knob / mq_ui mode switches before the watchdog reconciles).
    if [ "$AUDIO_MODE" = "naa" ] && (pidof naa-sr11d >/dev/null 2>&1 || [ "$NAA_MOCK_SUCCESS" = "1" ]); then
        WM=8
    elif [ "$AUDIO_MODE" = "squeezelite" ] && (pidof squeezelite >/dev/null 2>&1 || [ "$SQUEEZE_MOCK_SUCCESS" = "1" ]); then
        WM=9
    elif [ "$AUDIO_MODE" = "airplay" ] && (pidof shairport-sync >/dev/null 2>&1 || [ "$AIRPLAY_MOCK_SUCCESS" = "1" ]); then
        # F1 fix (audit 2026-11-15): AirPlay runs as the standalone
        # shairport-sync receiver; the vendor DB row deliberately stays
        # "local" (the 5->1 remap keeps the broken vendor stack off), so
        # report engine truth without rewriting the vendor row.
        WM=5
    fi

    case "$WM" in
        1) MODE_KEY="local"; MODE_NAME="USB Storage Player";;
        2) MODE_KEY="bt"; MODE_NAME="Bluetooth Audio A2DP";;
        4) MODE_KEY="dlna"; MODE_NAME="DLNA / UPnP Streamer";;
        5) MODE_KEY="airplay"; MODE_NAME="Apple AirPlay (Spotify / Apple Music)";;
        6) MODE_KEY="roon"; MODE_NAME="Roon Ready Endpoint";;
        8) MODE_KEY="naa"; MODE_NAME="HQPlayer NAA Exclusive Output";;
        9) MODE_KEY="squeezelite"; MODE_NAME="Squeezelite / LMS Streaming";;
        11)
            # WORK_MODE 11 represents MIX display on VA LCD. Resolve active engine via audio_mode + process verification
            if [ "$AUDIO_MODE" = "naa" ] && (pidof naa-sr11d >/dev/null 2>&1 || [ "$NAA_MOCK_SUCCESS" = "1" ]); then
                WM=8
                MODE_KEY="naa"
                MODE_NAME="HQPlayer NAA Exclusive Output"
            elif [ "$AUDIO_MODE" = "squeezelite" ] && (pidof squeezelite >/dev/null 2>&1 || [ "$SQUEEZE_MOCK_SUCCESS" = "1" ]); then
                WM=9
                MODE_KEY="squeezelite"
                MODE_NAME="Squeezelite / LMS Streaming"
            elif [ "$AUDIO_MODE" = "airplay" ] && (pidof shairport-sync >/dev/null 2>&1 || [ "$AIRPLAY_MOCK_SUCCESS" = "1" ]); then
                WM=5
                MODE_KEY="airplay"
                MODE_NAME="Apple AirPlay (Spotify / Apple Music)"
            else
                # WORK_MODE 11 without audio_mode -> do not guess NAA; stays MIX stock
                MODE_KEY="mix"
                MODE_NAME="Multi-Room MIX"
            fi
            ;;
    esac
    cat <<EOJ
{
  "status": "ok",
  "work_mode_id": $WM,
  "work_mode": "$MODE_KEY",
  "mode_name": "$MODE_NAME"
}
EOJ
    exit 0
fi

if [ "$ACTION" = "set_work_mode" ]; then
    echo "Content-Type: application/json"
    echo ""
    MODE=$(get_param "mode")
    TARGET_ID=5
    MODE_NAME="Apple AirPlay (Spotify / Apple Music)"
    case "$MODE" in
        local|pure_mpd|1)
            TARGET_ID=1
            MODE_NAME="USB Storage Player"
            ;;
        bt|pure_bt|2)
            TARGET_ID=2
            MODE_NAME="Bluetooth Audio A2DP"
            ;;
        dlna|pure_dlna|4)
            TARGET_ID=4
            MODE_NAME="DLNA / UPnP Streamer"
            ;;
        airplay|spotify|pure_airplay|pure_spotify|5)
            TARGET_ID=5
            MODE_NAME="Apple AirPlay (Spotify / Apple Music)"
            ;;
        roon|pure_roon|6)
            TARGET_ID=6
            MODE_NAME="Roon Ready Endpoint"
            ;;
        naa|pure_naa|8)
            TARGET_ID=8
            MODE_NAME="HQPlayer NAA Exclusive Output"
            ;;
        squeezelite|lms|pure_lms|9)
            TARGET_ID=9
            MODE_NAME="Squeezelite / LMS Streaming"
            ;;
        *)
            _m_bad=$(msg_l "Invalid work mode" "Chế độ không hợp lệ")
            echo "{\"status\": \"error\", \"message\": \"$(json_escape "$_m_bad")\"}"
            exit 0
            ;;
    esac
    
    # LCD burst label target: captured BEFORE the vendor remap below so the
    # AirPlay burst draws AIRPLAY (the post-remap TARGET_ID=1 would draw
    # the wrong " LOCAL " label).
    LCD_TARGET=$TARGET_ID
    # Modern AirPlay is the standalone shairport-sync receiver (watchdog-kept,
    # port 5050). Selecting AirPlay must NOT resurrect the broken vendor stack
    # (mq_player classic AirPlay on port 5000) — map it to local vendor-wise.
    if [ "$TARGET_ID" = "5" ]; then
        TARGET_ID=1
    fi

    # Apply the mode. Over the real CGI the backend orchestration runs in the
    # background so the UI gets an instant answer (a full NAA start with port
    # verification takes ~7s); engine-truth status polling confirms the result.
    MODE_ASYNC=0
    { [ -n "$GATEWAY_INTERFACE" ] || [ -n "$SERVER_SOFTWARE" ]; } && MODE_ASYNC=1
    MODE_BUSY_FILE="${MODE_BUSY_FILE:-/dev/shm/.mode_apply_busy}"
    [ ! -d "/dev/shm" ] && [ "$MODE_BUSY_FILE" = "/dev/shm/.mode_apply_busy" ] && MODE_BUSY_FILE="/tmp/.mode_apply_busy"
    zs_apply_mode() {
    echo "$MODE_SEQ" > "$MODE_BUSY_FILE" 2>/dev/null || true
    trap '[ "$(cat "$MODE_BUSY_FILE" 2>/dev/null)" = "$MODE_SEQ" ] && rm -f "$MODE_BUSY_FILE" 2>/dev/null || true' EXIT
    AUDIO_MODE_FILE="/usr/data/fiio/audio_mode"
    [ ! -d "/usr/data/fiio" ] && AUDIO_MODE_FILE="/tmp/audio_mode"
    mkdir -p /usr/data/fiio 2>/dev/null || true
    case "$MODE" in
        airplay|spotify|pure_airplay|pure_spotify|5) echo "airplay" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
        naa|pure_naa|8) echo "naa" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
        squeezelite|lms|pure_lms|9) echo "squeezelite" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
        bt|pure_bt|2) echo "bt" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
        dlna|pure_dlna|4) echo "dlna" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
        roon|pure_roon|6) echo "roon" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
        local|pure_mpd|1) echo "local" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
        *) rm -f /usr/data/fiio/audio_mode /tmp/audio_mode 2>/dev/null || true ;;
    esac

    # Stale-worker checkpoint: a newer mode switch supersedes this worker.
    MODE_SEQ_FILE="${MODE_SEQ_FILE:-/dev/shm/.mode_apply_gen}"
    mode_seq_check() {
        [ -n "$MODE_SEQ" ] && [ -f "$MODE_SEQ_FILE" ] || return 0
        [ "$(cat "$MODE_SEQ_FILE" 2>/dev/null)" = "$MODE_SEQ" ] && return 0
        echo "[MODE] superseded by a newer switch - aborting stale apply" > /dev/kmsg 2>/dev/null || true
        exit 0
    }
    mode_seq_check

    # 0a. Update SYSCONFIG.WORK_MODE immediately BEFORE daemon teardown so mq_ui
    # and the front LCD update promptly. Custom engines (8=naa, 9=squeezelite)
    # BOTH map to vendor WORK_MODE=11 (MIX/idle) because stock mq_ui only accepts
    # (1,2,4,5,6,11) — writing 9 to SYSCONFIG caused mq_ui to hang/crash-loop.
    DB_FILE="/usr/data/fiio/db/sysconfig.db"
    SQLITE_BIN="sqlite3"
    [ -x /usr/data/bin/sqlite3 ] && SQLITE_BIN="/usr/data/bin/sqlite3"
    [ -x /usr/bin/sqlite3 ] && SQLITE_BIN="/usr/bin/sqlite3"
    if [ -f "$DB_FILE" ] && command -v "$SQLITE_BIN" >/dev/null 2>&1; then
        HW_WM="$TARGET_ID"
        case "$TARGET_ID" in
            8|9) HW_WM=11 ;;
        esac
        "$SQLITE_BIN" "$DB_FILE" "UPDATE SYSCONFIG SET WORK_MODE = $HW_WM WHERE ID = 1;" 2>/dev/null || true
    fi

    # 0b. Immediately trigger front LCD label burst so mobile switches reflect on the screen right away
    LCD_LABEL=""
    case "${LCD_TARGET:-$TARGET_ID}" in
        1) LCD_LABEL=" LOCAL " ;;
        2) LCD_LABEL="  BT   " ;;
        4) LCD_LABEL=" DLNA  " ;;
        5) LCD_LABEL="AIRPLAY" ;;
        6) LCD_LABEL=" ROON  " ;;
        8) LCD_LABEL="  NAA  " ;;
        9) LCD_LABEL="  LMS  " ;;
    esac
    if [ -n "$LCD_LABEL" ] && [ -x /usr/data/bin/lcd_label ]; then
        (
            _i=0
            while [ "$_i" -lt 20 ]; do
                /usr/data/bin/lcd_label "$LCD_LABEL" /dev/aip_ioctl >/dev/null 2>&1
                sleep 0.25
                _i=$((_i + 1))
            done
        ) </dev/null >/dev/null 2>&1 &
    fi

    # Locate backend supervisor scripts
    NAA_BACKEND=""
    for b in /usr/local/bin/fiio-naa-backend.sh /usr/data/fiio/scripts/fiio-naa-backend.sh; do
        [ -x "$b" ] && { NAA_BACKEND="$b"; break; }
    done
    SQUEEZE_BACKEND=""
    for b in /usr/local/bin/fiio-squeezelite-backend.sh /usr/data/fiio/scripts/fiio-squeezelite-backend.sh; do
        [ -x "$b" ] && { SQUEEZE_BACKEND="$b"; break; }
    done

    # Stop local USB player whenever switching to any streaming mode
    if [ "$TARGET_ID" != "1" ] && [ -n "$LOCAL_PLAYER" ]; then
        "$LOCAL_PLAYER" stop >/dev/null 2>&1 || true
    fi

    # Clear stale external-stream banner when entering non-NAA/non-LMS modes unless AirPlay :5050 is active
    [ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db 2>/dev/null || true
    case "$TARGET_ID" in
        8|9) : ;;
        *)
            if ! netstat -tn 2>/dev/null | grep -q ":5050[[:space:]].*ESTABLISHED"; then
                _ap_shm="/dev/shm/fiio_active_stream.json"
                [ -f "$_ap_shm" ] && { echo '{"active": false}' > "$_ap_shm" 2>/dev/null || true; rm -f "$_ap_shm" 2>/dev/null || true; }
                [ -e /tmp/fiio_active_stream.json ] && rm -f /tmp/fiio_active_stream.json 2>/dev/null || true
            fi
            ;;
    esac

    # Recycle mq_player BEFORE starting custom daemons (NAA/Squeezelite) so mq_player
    # releases USB DAC ALSA handles & completes any vendor network reset prior to startup.
    if command -v killall >/dev/null 2>&1 && { [ -x /usr/bin/mq_player ] || [ -x /usr/data/fiio/player/mq_player ]; }; then
        killall mq_player 2>/dev/null || true
        if ! pidof mq_ui >/dev/null 2>&1; then
            _mqw=0
            while [ "$_mqw" -lt 3 ] && ! pidof mq_player >/dev/null 2>&1; do
                sleep 0.4
                _mqw=$((_mqw + 1))
            done
            pidof mq_player >/dev/null 2>&1 || /usr/bin/mq_player >/dev/null 2>&1 &
        fi
    fi
    rm -f /dev/shm/fiio_status_cache.json /tmp/fiio_status_cache.json 2>/dev/null || true

    # Restore Ethernet DHCP immediately if mq_player cycle tore down eth1
    for _eif in eth1 eth0; do
        if [ -r "/sys/class/net/$_eif/carrier" ] && [ "$(cat "/sys/class/net/$_eif/carrier" 2>/dev/null)" = "1" ]; then
            if ! ifconfig "$_eif" 2>/dev/null | grep -q "inet addr:"; then
                ifconfig "$_eif" up 2>/dev/null || true
                udhcpc -i "$_eif" -x hostname:FIIO_SR11 -n -t 3 -T 1 >/dev/null 2>&1 &
            fi
        fi
    done

    mode_seq_check

    if [ "$TARGET_ID" = "8" ]; then
        [ -n "$SQUEEZE_BACKEND" ] && "$SQUEEZE_BACKEND" stop >/dev/null 2>&1 || true
        mode_seq_check
        _stopwait=0
        while [ "$_stopwait" -lt 20 ] && pidof squeezelite >/dev/null 2>&1; do
            sleep 0.1
            _stopwait=$((_stopwait + 1))
        done

        if [ -n "$NAA_BACKEND" ]; then
            "$NAA_BACKEND" start >/dev/null 2>&1 || true
        elif [ "$NAA_MOCK_SUCCESS" != "1" ]; then
            _m_nna=$(msg_l "fiio-naa-backend.sh not found" "Không tìm thấy fiio-naa-backend.sh trên hệ thống")
            echo "{\"status\": \"error\", \"code\": \"NAA_START_FAILED\", \"message\": \"$(json_escape "$_m_nna")\"}"
            [ "$MODE_ASYNC" = "1" ] || exit 0
        fi

        NAA_RUNNING=false
        if [ "$NAA_MOCK_SUCCESS" = "1" ]; then
            NAA_RUNNING=true
        else
            for i in 1 2 3 4 5 6; do
                if pidof naa-sr11d >/dev/null 2>&1 && \
                   (netstat -ln 2>/dev/null | grep -q ':43210' || lsof -i :43210 >/dev/null 2>&1); then
                    NAA_RUNNING=true
                    break
                fi
                sleep 0.5
            done
        fi

        if [ "$NAA_RUNNING" != "true" ]; then
            _m_naf=$(msg_l "Failed to start NAA daemon on port 43210" "Không thể khởi động daemon NAA trên cổng 43210")
            echo "{\"status\": \"error\", \"code\": \"NAA_START_FAILED\", \"message\": \"$(json_escape "$_m_naf")\"}"
            [ "$MODE_ASYNC" = "1" ] || exit 0
        fi

    elif [ "$TARGET_ID" = "9" ]; then
        [ -n "$NAA_BACKEND" ] && "$NAA_BACKEND" stop >/dev/null 2>&1 || true
        mode_seq_check
        _stopwait=0
        while [ "$_stopwait" -lt 20 ] && pidof naa-sr11d >/dev/null 2>&1; do
            sleep 0.1
            _stopwait=$((_stopwait + 1))
        done

        if [ -n "$SQUEEZE_BACKEND" ]; then
            "$SQUEEZE_BACKEND" start >/dev/null 2>&1 || true
        elif [ "$SQUEEZE_MOCK_SUCCESS" != "1" ]; then
            _m_nsq=$(msg_l "fiio-squeezelite-backend.sh not found" "Không tìm thấy fiio-squeezelite-backend.sh trên hệ thống")
            echo "{\"status\": \"error\", \"code\": \"SQUEEZELITE_START_FAILED\", \"message\": \"$(json_escape "$_m_nsq")\"}"
            [ "$MODE_ASYNC" = "1" ] || exit 0
        fi

        SQ_RUNNING=false
        if [ "$SQUEEZE_MOCK_SUCCESS" = "1" ]; then
            SQ_RUNNING=true
        else
            for i in 1 2 3 4; do
                if pidof squeezelite >/dev/null 2>&1; then
                    SQ_RUNNING=true
                    break
                fi
                sleep 0.5
            done
        fi

        if [ "$SQ_RUNNING" != "true" ]; then
            _m_sqf=$(msg_l "Failed to start Squeezelite LMS daemon" "Không thể khởi động Squeezelite LMS daemon")
            echo "{\"status\": \"error\", \"code\": \"SQUEEZELITE_START_FAILED\", \"message\": \"$(json_escape "$_m_sqf")\"}"
            [ "$MODE_ASYNC" = "1" ] || exit 0
        fi

    else
        [ -n "$NAA_BACKEND" ] && "$NAA_BACKEND" stop >/dev/null 2>&1 || true
        [ -n "$SQUEEZE_BACKEND" ] && "$SQUEEZE_BACKEND" stop >/dev/null 2>&1 || true
        mode_seq_check
        _stopwait=0
        while [ "$_stopwait" -lt 20 ] && { pidof naa-sr11d >/dev/null 2>&1 || pidof squeezelite >/dev/null 2>&1; }; do
            sleep 0.1
            _stopwait=$((_stopwait + 1))
        done
    fi

    mode_seq_check

    case "$MODE" in
        airplay|spotify|pure_airplay|pure_spotify)
            if ! pidof shairport-sync >/dev/null 2>&1; then
                [ -x /usr/data/fiio/scripts/airplay-detect-dac.sh ] && \
                    /usr/data/fiio/scripts/airplay-detect-dac.sh >/dev/null 2>&1 || true
                if [ -x /usr/data/bin/shairport-sync ]; then
                    killall avahi-publish-service 2>/dev/null || true
                    ALSA_CONFIG_PATH=/usr/data/etc/alsa_min.conf \
                        setsid /usr/data/bin/shairport-sync >/tmp/aps.log 2>&1 </dev/null &
                fi
            fi
            _apwait=0
            while [ "$_apwait" -lt 12 ] && ! pidof shairport-sync >/dev/null 2>&1; do
                sleep 0.5
                _apwait=$((_apwait + 1))
            done
            if ! pidof shairport-sync >/dev/null 2>&1; then
                echo "[MODE] shairport-sync did not come up in 6s - watchdog will heal" > /dev/kmsg 2>/dev/null || true
            fi
            ;;
    esac

    mode_seq_check

    }
    # Concurrency serialization (2026-11-15 audit): rapid mode switches spawn
    # overlapping detached workers that race on audio_mode/DB/engine state.
    # Every request bumps MODE_SEQ; a worker aborts at its checkpoints when a
    # newer intent exists (last-intent-wins).
    MODE_SEQ_FILE="${MODE_SEQ_FILE:-/dev/shm/.mode_apply_gen}"
    # N19: atomic mint via mkdir lock — the old cat-then-echo let two
    # concurrent CGI requests mint the SAME sequence number, and both workers
    # then passed every checkpoint (the check only compares equality).
    MODE_LOCK="${MODE_SEQ_FILE}.lock"
    MODE_SEQ=""
    _seq_try=0
    while [ "$_seq_try" -lt 20 ]; do
        if mkdir "$MODE_LOCK" 2>/dev/null; then
            MODE_SEQ=$(( $(cat "$MODE_SEQ_FILE" 2>/dev/null || echo 0) + 1 ))
            # Mark busy BEFORE advancing .mode_apply_gen so watchdog never snapshots pre-apply DB
            echo "$MODE_SEQ" > "$MODE_BUSY_FILE" 2>/dev/null || true
            echo "$MODE_SEQ" > "$MODE_SEQ_FILE" 2>/dev/null || true
            rmdir "$MODE_LOCK" 2>/dev/null || true
            break
        fi
        _seq_try=$((_seq_try + 1))
        sleep 0.05
    done
    if [ -z "$MODE_SEQ" ]; then
        # N113: >1s of contention usually means a CGI died holding the mkdir
        # lock (killed between mkdir and rmdir). Self-heal the stale lock once,
        # retry atomically; only mint non-atomically as the last resort.
        rmdir "$MODE_LOCK" 2>/dev/null || true
        if mkdir "$MODE_LOCK" 2>/dev/null; then
            MODE_SEQ=$(( $(cat "$MODE_SEQ_FILE" 2>/dev/null || echo 0) + 1 ))
            echo "$MODE_SEQ" > "$MODE_BUSY_FILE" 2>/dev/null || true
            echo "$MODE_SEQ" > "$MODE_SEQ_FILE" 2>/dev/null || true
            rmdir "$MODE_LOCK" 2>/dev/null || true
        else
            MODE_SEQ=$(( $(cat "$MODE_SEQ_FILE" 2>/dev/null || echo 0) + 1 ))
            echo "$MODE_SEQ" > "$MODE_BUSY_FILE" 2>/dev/null || true
            echo "$MODE_SEQ" > "$MODE_SEQ_FILE" 2>/dev/null || true
        fi
    fi
    export MODE_SEQ
    if [ "$MODE_ASYNC" = "1" ]; then
        # Fully detach: with any inherited fd open, busybox httpd keeps the
        # connection (and the browser's JSON parse) open until the worker
        # exits — stdin must be closed too, hence </dev/null on every hop.
        # 2026-11-21 (MUSE Z3): exactly ONE worker per request - the previous
        # duplicate spawn made every mode switch run full orchestration twice
        # (two workers racing stop/start on the same engines).
        ( zs_apply_mode ) </dev/null >/dev/null 2>&1 &
    else
        zs_apply_mode
    fi

    _m_sw=$(msg_l "Switched FiiO SR11 to $MODE_NAME" "Đã chuyển FiiO SR11 sang chế độ $MODE_NAME thành công")
    cat <<EOJ
{
  "status": "ok",
  "work_mode_id": $TARGET_ID,
  "work_mode": "$MODE",
  "mode_name": "$MODE_NAME",
  "message": "$(json_escape "$_m_sw")"
}
EOJ
    exit 0
fi

# 19. Streaming Services Management (On/Off Menu & Audiophile Profiles)
if [ "$ACTION" = "get_services" ]; then
    echo "Content-Type: application/json"
    echo ""
    
    detect_active_streaming
    
    check_srv() {
        case "$1" in
            networkaudiod|naa)
                if pidof naa-sr11d >/dev/null 2>&1 || pidof networkaudiod >/dev/null 2>&1; then
                    echo "true"
                else
                    echo "false"
                fi
                ;;
            squeezelite)
                if pidof squeezelite >/dev/null 2>&1; then
                    echo "true"
                else
                    echo "false"
                fi
                ;;
            *)
                if pidof "$1" >/dev/null 2>&1 || systemctl is-active "$1.service" >/dev/null 2>&1; then
                    echo "true"
                else
                    echo "false"
                fi
                ;;
        esac
    }
    
    ROON=$(check_srv "roonbridge")
    SPOTIFY=$(check_srv "raspotify")
    AIRPLAY=$(check_srv "shairport-sync")
    DLNA=$(check_srv "gmediarender")
    HQP=$(check_srv "networkaudiod")
    SQUEEZE=$(check_srv "squeezelite")
    MYMPD=$(check_srv "mympd")
    MPD=$(check_srv "mpd")
    BT=$(check_srv "bluealsa")
    
    cat <<EOJ
{
  "status": "ok",
  "active_stream": {
    "active": $EXT_STREAM_ACTIVE,
    "service": "$EXT_SERVICE",
    "display_name": "$EXT_DISP_NAME",
    "format": "$EXT_FORMAT",
    "source": "$EXT_SOURCE"
  },
  "services": {
    "roonbridge": {"name": "Roon Bridge", "service": "roonbridge.service", "active": $ROON, "desc": "Roon Ready Bit-Perfect endpoint"},
    "raspotify": {"name": "Spotify Connect", "service": "raspotify.service", "active": $SPOTIFY, "desc": "320kbps Ogg Vorbis streaming trực tiếp"},
    "shairport-sync": {"name": "AirPlay 2", "service": "shairport-sync.service", "active": $AIRPLAY, "desc": "16-bit/44.1kHz ALAC lossless không dây"},
    "bluealsa": {"name": "Bluetooth Audio A2DP", "service": "bluealsa.service", "active": $BT, "desc": "Bluetooth Audio A2DP Sink trực tiếp vào ALSA DAC"},
    "gmediarender": {"name": "DLNA / UPnP", "service": "gmediarender.service", "active": $DLNA, "desc": "MConnect, BubbleUPnP, foobar2000, Audirvana"},
    "networkaudiod": {"name": "HQPlayer NAA", "service": "networkaudiod.service", "active": $HQP, "desc": "Signalyst NAA v5.1.5 DSD / PCM network audio adapter"},
    "squeezelite": {"name": "Squeezelite LMS", "service": "squeezelite.service", "active": $SQUEEZE, "desc": "Logitech Media Server / Lyrion endpoint"},
    "mympd": {"name": "myMPD Web Portal", "service": "mympd.service", "active": $MYMPD, "desc": "Giao diện quản lý thư viện nhạc trên cổng 8080"},
    "mpd": {"name": "MPD Audio Engine", "service": "mpd.service", "active": $MPD, "desc": "Music Player Daemon lõi giải mã Bit-Perfect ALSA"}
  }
}
EOJ
    exit 0
fi

if [ "$ACTION" = "toggle_service" ]; then
    echo "Content-Type: application/json"
    echo ""
    if ! command -v systemctl >/dev/null 2>&1; then
        echo '{"status": "error", "message": "Quản lý dịch vụ yêu cầu systemd (systemctl không khả dụng trên platform này)"}'
        exit 0
    fi
    SRV=$(get_param "service")
    STATE=$(get_param "state")
    
    case "$SRV" in
        bluealsa)
            if [ "$STATE" = "on" ]; then
                run_privileged systemctl start bluetooth.service bluealsa.service bluealsa-aplay.service fiio-bluetooth-init.service fiio-bluetooth-monitor.service >/dev/null 2>&1
                run_privileged systemctl enable bluetooth.service bluealsa.service bluealsa-aplay.service fiio-bluetooth-init.service fiio-bluetooth-monitor.service >/dev/null 2>&1
                if systemctl is-active --quiet bluealsa.service 2>/dev/null || systemctl is-active --quiet bluetooth.service 2>/dev/null; then
                    echo '{"status": "ok", "service": "bluealsa", "active": true, "message": "Đã khởi động Bluetooth A2DP Sink thành công"}'
                else
                    echo '{"status": "error", "service": "bluealsa", "active": false, "message": "Không thể khởi động Bluetooth A2DP Sink (kiểm tra systemctl)"}'
                fi
            elif [ "$STATE" = "off" ]; then
                run_privileged systemctl stop bluealsa-aplay.service bluealsa.service fiio-bluetooth-monitor.service >/dev/null 2>&1
                run_privileged systemctl disable bluealsa-aplay.service bluealsa.service fiio-bluetooth-monitor.service >/dev/null 2>&1
                echo '{"status": "ok", "service": "bluealsa", "active": false, "message": "Đã dừng Bluetooth A2DP Sink thành công"}'
            else
                echo '{"status": "error", "message": "Invalid state"}'
            fi
            ;;
        roonbridge|raspotify|shairport-sync|gmediarender|networkaudiod|squeezelite|mympd|mpd)
            if [ "$STATE" = "on" ]; then
                run_privileged systemctl start "$SRV.service" >/dev/null 2>&1
                run_privileged systemctl enable "$SRV.service" >/dev/null 2>&1
                if systemctl is-active --quiet "$SRV.service" 2>/dev/null; then
                    echo "{\"status\": \"ok\", \"service\": \"$SRV\", \"active\": true, \"message\": \"Đã khởi động dịch vụ $SRV thành công\"}"
                else
                    echo "{\"status\": \"error\", \"service\": \"$SRV\", \"active\": false, \"message\": \"Không thể khởi động dịch vụ $SRV (kiểm tra systemctl status)\"}"
                fi
            elif [ "$STATE" = "off" ]; then
                run_privileged systemctl stop "$SRV.service" >/dev/null 2>&1
                run_privileged systemctl disable "$SRV.service" >/dev/null 2>&1
                echo "{\"status\": \"ok\", \"service\": \"$SRV\", \"active\": false, \"message\": \"Đã dừng dịch vụ $SRV thành công\"}"
            else
                echo '{"status": "error", "message": "Invalid state"}'
            fi
            ;;
        *)
            echo '{"status": "error", "message": "Unknown service name"}'
            ;;
    esac
    exit 0
fi

if [ "$ACTION" = "service_profile" ]; then
    echo "Content-Type: application/json"
    echo ""
    if ! command -v systemctl >/dev/null 2>&1; then
        echo '{"status": "error", "message": "Cấu hình profile dịch vụ yêu cầu systemd"}'
        exit 0
    fi
    PROF=$(get_param "profile")
    case "$PROF" in
        all_on)
            run_privileged systemctl start roonbridge.service raspotify.service shairport-sync.service bluealsa.service gmediarender.service networkaudiod.service squeezelite.service mympd.service mpd.service bluealsa-aplay.service fiio-bluetooth-init.service fiio-bluetooth-monitor.service >/dev/null 2>&1
            /usr/local/bin/fiio-audio-arbiter.sh clear >/dev/null 2>&1 || true
            echo '{"status": "ok", "profile": "all_on", "message": "Đã kích hoạt toàn bộ 9 dịch vụ Streaming với cơ chế Auto-Arbitration"}'
            ;;
        pure_bt|pure_bluetooth)
            run_privileged systemctl stop roonbridge.service raspotify.service shairport-sync.service gmediarender.service networkaudiod.service squeezelite.service >/dev/null 2>&1
            mpc pause >/dev/null 2>&1 || true
            run_privileged systemctl start bluetooth.service bluealsa.service bluealsa-aplay.service fiio-bluetooth-init.service fiio-bluetooth-monitor.service >/dev/null 2>&1
            /usr/local/bin/fiio-audio-arbiter.sh clear >/dev/null 2>&1 || true
            echo '{"status": "ok", "profile": "pure_bt", "message": "Đã tối ưu cấu hình Pure Bluetooth A2DP Hi-Fi (Tắt các dịch vụ mạng nền)"}'
            ;;
        pure_roon)
            run_privileged systemctl stop raspotify.service shairport-sync.service bluealsa.service bluealsa-aplay.service fiio-bluetooth-monitor.service gmediarender.service networkaudiod.service squeezelite.service >/dev/null 2>&1
            mpc pause >/dev/null 2>&1 || true
            run_privileged systemctl start roonbridge.service >/dev/null 2>&1
            /usr/local/bin/fiio-audio-arbiter.sh clear >/dev/null 2>&1 || true
            echo '{"status": "ok", "profile": "pure_roon", "message": "Đã tối ưu cấu hình Pure Roon (Đã tắt các dịch vụ nền khác)"}'
            ;;
        pure_hqp)
            run_privileged systemctl stop roonbridge.service raspotify.service shairport-sync.service bluealsa.service bluealsa-aplay.service fiio-bluetooth-monitor.service gmediarender.service squeezelite.service >/dev/null 2>&1
            mpc pause >/dev/null 2>&1 || true
            run_privileged systemctl start networkaudiod.service >/dev/null 2>&1
            /usr/local/bin/fiio-audio-arbiter.sh clear >/dev/null 2>&1 || true
            echo '{"status": "ok", "profile": "pure_hqp", "message": "Đã tối ưu cấu hình Pure HQPlayer NAA (Tắt các dịch vụ mạng nền)"}'
            ;;
        pure_mpd)
            run_privileged systemctl stop roonbridge.service raspotify.service shairport-sync.service bluealsa.service bluealsa-aplay.service fiio-bluetooth-monitor.service gmediarender.service networkaudiod.service squeezelite.service >/dev/null 2>&1
            run_privileged systemctl start mpd.service mympd.service >/dev/null 2>&1
            /usr/local/bin/fiio-audio-arbiter.sh clear >/dev/null 2>&1 || true
            echo '{"status": "ok", "profile": "pure_mpd", "message": "Đã kích hoạt Pure MPD / myMPD cho ổ cứng gắn ngoài"}'
            ;;
        pure_airplay)
            run_privileged systemctl stop roonbridge.service raspotify.service bluealsa.service bluealsa-aplay.service fiio-bluetooth-monitor.service gmediarender.service networkaudiod.service squeezelite.service >/dev/null 2>&1
            mpc pause >/dev/null 2>&1 || true
            run_privileged systemctl start shairport-sync.service >/dev/null 2>&1
            /usr/local/bin/fiio-audio-arbiter.sh clear >/dev/null 2>&1 || true
            echo '{"status": "ok", "profile": "pure_airplay", "message": "Đã tối ưu cấu hình Pure AirPlay 2 (Apple Lossless ALAC)"}'
            ;;
        pure_spotify)
            run_privileged systemctl stop roonbridge.service shairport-sync.service bluealsa.service bluealsa-aplay.service fiio-bluetooth-monitor.service gmediarender.service networkaudiod.service squeezelite.service >/dev/null 2>&1
            mpc pause >/dev/null 2>&1 || true
            run_privileged systemctl start raspotify.service >/dev/null 2>&1
            /usr/local/bin/fiio-audio-arbiter.sh clear >/dev/null 2>&1 || true
            echo '{"status": "ok", "profile": "pure_spotify", "message": "Đã tối ưu cấu hình Pure Spotify Connect (320kbps Ogg Vorbis)"}'
            ;;
        *)
            echo '{"status": "error", "message": "Invalid profile"}'
            ;;
    esac
    exit 0
fi

if [ "$ACTION" = "clear_stream" ]; then
    echo "Content-Type: application/json"
    echo ""
    echo '{"active": false}' > /dev/shm/fiio_active_stream.json 2>/dev/null || true
    echo '{"active": false}' > /tmp/fiio_active_stream.json 2>/dev/null || true
    /usr/local/bin/fiio-audio-arbiter.sh clear >/dev/null 2>&1 || true
    echo '{"status": "ok", "message": "Đã giải phóng trạng thái dòng phát ngoài và trả quyền ALSA DAC cho MPD"}'
    exit 0
fi

# 20. ALSA Kernel Hardware Inspector
if [ "$ACTION" = "alsa_hw_params" ]; then
    echo "Content-Type: application/json"
    echo ""
    
    # Resolve active card dynamically from canonical registry
    load_canonical_dac
    if [ "$CANONICAL_DAC_PRESENT" = "true" ]; then
        ACTIVE_CARD="$DAC_CARD_IDX"
        CARD_NAME="$DAC_NAME"
    else
        ACTIVE_CARD="${USB_DAC_CARD:-$INTERNAL_CARD}"
        [ -z "$ACTIVE_CARD" ] && ACTIVE_CARD=0
        CARD_NAME="${USB_ALSA_NAME:-${INTERNAL_NAME:-Internal Audio}}"
    fi
    
    if [ -z "$HW_RAW" ]; then
        _cfg_out_hw=$(grep -oE '"out_dev"[[:space:]]*:[[:space:]]*"[a-z0-9_]+"' "$CONFIG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
        case "$_cfg_out_hw" in
            coax|opt|spdif|internal|hdmi)
                [ -f "/proc/asound/card0/pcm4p/sub0/hw_params" ] && HW_RAW=$(cat "/proc/asound/card0/pcm4p/sub0/hw_params" 2>/dev/null)
                ;;
        esac
        if [ -z "$HW_RAW" ] || echo "$HW_RAW" | grep -q "closed"; then
            [ -f "/proc/asound/card$ACTIVE_CARD/pcm0p/sub0/hw_params" ] && HW_RAW=$(cat "/proc/asound/card$ACTIVE_CARD/pcm0p/sub0/hw_params" 2>/dev/null)
        fi
        if { [ -z "$HW_RAW" ] || echo "$HW_RAW" | grep -q "closed"; } && [ -f "/proc/asound/card0/pcm4p/sub0/hw_params" ]; then
            _sp_hw=$(cat "/proc/asound/card0/pcm4p/sub0/hw_params" 2>/dev/null)
            [ -n "$_sp_hw" ] && ! echo "$_sp_hw" | grep -q "closed" && HW_RAW="$_sp_hw"
        fi
    fi
    
    RATE="Closed"
    BITS="Closed"
    CHANNELS="Closed"
    STATE="STANDBY (Hardware Clock Idle)"
    
    if [ -n "$HW_RAW" ] && ! echo "$HW_RAW" | grep -q "closed"; then
        r_val=$(echo "$HW_RAW" | grep "rate:" | awk '{print $2}')
        [ -n "$r_val" ] && RATE="$r_val Hz"
        f_val=$(echo "$HW_RAW" | grep "format:" | awk '{print $2}')
        [ -n "$f_val" ] && BITS="$f_val"
        c_val=$(echo "$HW_RAW" | grep "channels:" | awk '{print $2}')
        [ -n "$c_val" ] && CHANNELS="$c_val Channels"
        STATE="ACTIVE (Direct Hardware MMAP)"
    fi
    
    HW_RAW_ESC=$(echo "$HW_RAW" | sed 's/"/\\"/g' | tr '\n' ' ')
    [ -z "$HW_RAW_ESC" ] && HW_RAW_ESC="closed"
    
    LIVE_GOV="unknown"
    [ -f /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor ] && LIVE_GOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null)
    [ -z "$LIVE_GOV" ] && LIVE_GOV="unknown"

    ALSA_RESAMPLE="Unknown"
    ALSA_USB_SUSPEND="Unknown"
    if [ -f "$CONFIG_FILE" ]; then
        _cfg_res=$(grep -oE '"resample_mode"[[:space:]]*:[[:space:]]*"[a-z0-9_]+"' "$CONFIG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
        case "$_cfg_res" in
            native|"") ALSA_RESAMPLE="None (Direct ALSA Kernel Access)" ;;
            fixed_192) ALSA_RESAMPLE="SoX Resampler (192 kHz / 24-bit)" ;;
            fixed_384) ALSA_RESAMPLE="SoX Resampler (384 kHz / 32-bit)" ;;
            *) ALSA_RESAMPLE="$_cfg_res" ;;
        esac
        if grep -q '"dac_power_lock"[[:space:]]*:[[:space:]]*true' "$CONFIG_FILE" 2>/dev/null; then
            ALSA_USB_SUSPEND="Selective DAC Lock (Configured)"
        elif grep -q '"dac_power_lock"[[:space:]]*:[[:space:]]*false' "$CONFIG_FILE" 2>/dev/null; then
            ALSA_USB_SUSPEND="Kernel Default (Autosuspend Allowed)"
        fi
    fi
    
    RT_STATUS="Disabled"
    _cfg_rt=$(grep -oE '"rt_priority"[[:space:]]*:[[:space:]]*"[a-z0-9_]+"' "$CONFIG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
    [ -z "$_cfg_rt" ] && _cfg_rt="$RT_PRIO"
    AUDIO_PID=$(pidof mpd naa-sr11d squeezelite shairport-sync 2>/dev/null | awk '{print $1}')
    if [ -n "$AUDIO_PID" ]; then
        CHRT_OUT=$(chrt -p "$AUDIO_PID" 2>/dev/null)
        if echo "$CHRT_OUT" | grep -qE "SCHED_FIFO|SCHED_RR"; then
            RT_PRIO_VAL=$(echo "$CHRT_OUT" | grep -i "current priority:" | awk '{print $NF}')
            RT_POLICY=$(echo "$CHRT_OUT" | grep -i "current scheduling policy:" | awk '{print $NF}')
            RT_STATUS="Active ($RT_POLICY prio $RT_PRIO_VAL)"
        else
            RT_STATUS="Standard (SCHED_OTHER)"
        fi
    elif [ "$_cfg_rt" = "sched_rr" ] || [ "$_cfg_rt" = "sched_fifo" ]; then
        RT_STATUS="Configured ($_cfg_rt, Standby)"
    fi

    cat <<EOJ
{
  "status": "ok",
  "card_num": $ACTIVE_CARD,
  "card_name": "$(json_escape "$CARD_NAME")",
  "state": "$(json_escape "$STATE")",
  "rate": "$(json_escape "$RATE")",
  "bit_depth": "$(json_escape "$BITS")",
  "channels": "$(json_escape "$CHANNELS")",
  "resampling": "$(json_escape "$ALSA_RESAMPLE")",
  "hw_params_raw": "$HW_RAW_ESC",
  "governor": "$(json_escape "$LIVE_GOV (${CPU_CORES:-1} Cores)")",
  "usb_autosuspend": "$(json_escape "$ALSA_USB_SUSPEND")",
  "realtime_prio": "$(json_escape "$RT_STATUS")"
}
EOJ
    exit 0
fi

# 21. Roon-Style Audiophile Signal Path Inspector (Unified Schema)
if [ "$ACTION" = "signal_path" ]; then
    echo "Content-Type: application/json"
    echo ""
    
    # 1. Detect External Streaming via unified engine
    detect_active_streaming
    
    # 2. Dynamic DAC Hardware Resolution via canonical registry
    load_canonical_dac
    if [ "$CANONICAL_DAC_PRESENT" = "true" ]; then
        ACTIVE_CARD="$DAC_CARD_IDX"
    else
        ACTIVE_CARD="${USB_DAC_CARD:-$INTERNAL_CARD}"
    fi
    [ -z "$ACTIVE_CARD" ] && ACTIVE_CARD=0
    
    # 3. Detect Real ALSA Hardware State
    if [ -z "$HW_RAW" ]; then
        _cfg_out_hw=$(grep -oE '"out_dev"[[:space:]]*:[[:space:]]*"[a-z0-9_]+"' "$CONFIG_FILE" 2>/dev/null | head -n1 | cut -d'"' -f4)
        case "$_cfg_out_hw" in
            coax|opt|spdif|internal|hdmi)
                [ -f "/proc/asound/card0/pcm4p/sub0/hw_params" ] && HW_RAW=$(cat "/proc/asound/card0/pcm4p/sub0/hw_params" 2>/dev/null)
                ;;
        esac
        if [ -z "$HW_RAW" ] || echo "$HW_RAW" | grep -q "closed"; then
            [ -f "/proc/asound/card$ACTIVE_CARD/pcm0p/sub0/hw_params" ] && HW_RAW=$(cat "/proc/asound/card$ACTIVE_CARD/pcm0p/sub0/hw_params" 2>/dev/null)
        fi
        if { [ -z "$HW_RAW" ] || echo "$HW_RAW" | grep -q "closed"; } && [ -f "/proc/asound/card0/pcm4p/sub0/hw_params" ]; then
            _sp_hw=$(cat "/proc/asound/card0/pcm4p/sub0/hw_params" 2>/dev/null)
            [ -n "$_sp_hw" ] && ! echo "$_sp_hw" | grep -q "closed" && HW_RAW="$_sp_hw"
        fi
    fi
    
    IS_PLAYING=0
    ALSA_RATE="Closed"
    ALSA_FMT="Closed"
    ALSA_ACCESS="None"
    
    if [ -n "$HW_RAW" ] && ! echo "$HW_RAW" | grep -q "closed"; then
        IS_PLAYING=1
        r_val=$(echo "$HW_RAW" | grep "rate:" | awk '{print $2}')
        [ -n "$r_val" ] && ALSA_RATE="$r_val Hz"
        f_val=$(echo "$HW_RAW" | grep "format:" | awk '{print $2}')
        [ -n "$f_val" ] && ALSA_FMT="$f_val"
        a_val=$(echo "$HW_RAW" | grep "access:" | awk '{print $2}')
        [ -n "$a_val" ] && ALSA_ACCESS="$a_val"
    fi

    if [ "$EXT_STREAM_ACTIVE" = "true" ]; then
        IS_PLAYING=1
        if [ "$ALSA_RATE" = "Closed" ]; then
            if [ -n "$STREAM_ALSA_RATE" ]; then
                ALSA_RATE="$STREAM_ALSA_RATE Hz"
                [ -n "$STREAM_ALSA_BITS" ] && ALSA_FMT="$STREAM_ALSA_BITS"
                [ -n "$STREAM_ALSA_ACCESS" ] && ALSA_ACCESS="$STREAM_ALSA_ACCESS"
            else
                ALSA_RATE="not_observable"
                ALSA_FMT="not_observable"
                ALSA_ACCESS="not_observable"
            fi
        fi
    fi
    
    # 4. Check Config (pure POSIX — no python subprocess)
    CONF_FILE="${CONFIG_FILE:-/etc/fiio_config.json}"
    SOX_MODE="native"
    DSD_MODE="dop"
    VOL_MODE="bitperfect"
    RAM_PLAY="false"
    if [ -f "$CONF_FILE" ]; then
        _v=$(sed -n 's/.*"resample_mode"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$CONF_FILE" 2>/dev/null | head -n1)
        [ -n "$_v" ] && SOX_MODE="$_v"
        _v=$(sed -n 's/.*"dsd_mode"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$CONF_FILE" 2>/dev/null | head -n1)
        [ -n "$_v" ] && DSD_MODE="$_v"
        _v=$(sed -n 's/.*"vol_mode"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$CONF_FILE" 2>/dev/null | head -n1)
        [ -n "$_v" ] && VOL_MODE="$_v"
        if grep -q '"ram_playback"[[:space:]]*:[[:space:]]*true' "$CONF_FILE" 2>/dev/null; then
            RAM_PLAY="true"
        fi
    fi
    
    # 5. Determine Quality Badge & Pipeline Description
    if [ "$IS_PLAYING" -eq 1 ]; then
        if [ "$EXT_STREAM_ACTIVE" = "true" ] && { [ "$EXT_SERVICE" = "spotify" ] || [ "$EXT_SERVICE" = "bluetooth" ]; }; then
            STAR_COLOR="#eab308"
            STAR_LABEL="AMBER • COMPRESSED AUDIO STREAM (LOSSLESS BYPASS NOT APPLICABLE)"
            QUALITY_KEY="lossy_compressed"
            if [ "$EXT_SERVICE" = "spotify" ]; then
                PROC_ENGINE="Spotify Connect (Ogg Vorbis 320 kbps)"
                PROC_DETAIL="Lossy compressed audio stream decoded direct to ALSA"
                SRC_CODEC="Ogg Vorbis (320 kbps)"
            else
                PROC_ENGINE="Bluetooth A2DP (Lossy SBC/AAC)"
                PROC_DETAIL="Lossy compressed Bluetooth stream to ALSA sink"
                SRC_CODEC="Bluetooth Audio (SBC/AAC)"
            fi
            SRC_BITS="$ALSA_FMT"
            SRC_RATE="$ALSA_RATE"
            SRC_DETAIL="$EXT_SOURCE"
        elif [ "$SOX_MODE" = "native" ] || [ -z "$SOX_MODE" ] || [ "$SOX_MODE" = "bypass" ]; then
            if [ "$VOL_MODE" = "software" ]; then
                STAR_COLOR="#3b82f6"
                STAR_LABEL="BLUE STAR • DIRECT ALSA (SOFTWARE ATTENUATED)"
                QUALITY_KEY="direct_softvol"
                PROC_ENGINE="DIRECT ALSA (SOFT-VOL)"
                PROC_DETAIL="MPD Software Mixer Attenuation"
            elif [ "$ALSA_RATE" = "not_observable" ] || [ "$ALSA_RATE" = "Closed" ]; then
                STAR_COLOR="#a855f7"
                STAR_LABEL="DIRECT ALSA — UNVERIFIED BIT-PERFECT"
                QUALITY_KEY="direct_unverified"
                PROC_ENGINE="DIRECT ALSA (UNVERIFIED)"
                PROC_DETAIL="Bit-perfect bypass active; ALSA hardware state not observable"
            else
                STAR_COLOR="#a855f7"
                STAR_LABEL="PURPLE STAR • LOSSLESS BIT-PERFECT VERIFIED"
                QUALITY_KEY="bitperfect"
                PROC_ENGINE="DIRECT BIT-PERFECT"
                PROC_DETAIL="0dB Digital Attenuation, Bypass DSP • Hardware Verified"
            fi
            SRC_CODEC="PCM"
            SRC_BITS="$ALSA_FMT"
            SRC_RATE="$ALSA_RATE"
            SRC_DETAIL="Active Audio Stream"
            if [ "$EXT_STREAM_ACTIVE" = "true" ]; then
                SRC_CODEC="$EXT_DISP_NAME"
                SRC_DETAIL="$EXT_SOURCE"
            fi
        else
            STAR_COLOR="#10b981"
            STAR_LABEL="STUDIO ENHANCED • RESAMPLED"
            QUALITY_KEY="resampled"
            PROC_ENGINE="SoX Studio Resampler"
            PROC_DETAIL="High-Precision Polyphase Sinc Filter"
            SRC_CODEC="PCM"
            SRC_BITS="$ALSA_FMT"
            SRC_RATE="$ALSA_RATE"
            SRC_DETAIL="Active Audio Stream"
            if [ "$EXT_STREAM_ACTIVE" = "true" ]; then
                SRC_CODEC="$EXT_DISP_NAME"
                SRC_DETAIL="$EXT_SOURCE"
            fi
        fi
    else
        STAR_COLOR="#94a3b8"
        STAR_LABEL="SLATE STAR • STANDBY / IDLE"
        QUALITY_KEY="standby"
        PROC_ENGINE="Bypass"
        PROC_DETAIL="${DAC_NAME} — Standby"
        SRC_CODEC="Standby"
        SRC_BITS="-"
        SRC_RATE="-"
        SRC_DETAIL="No active stream"
    fi
    
    SUBDEV_STR="${USB_ALSA_IDENT:-hw:$ACTIVE_CARD,0}"
    
    cat <<EOJ
{
  "status": "ok",
  "quality": "$(json_escape "$QUALITY_KEY")",
  "quality_badge": "$(json_escape "$STAR_LABEL")",
  "quality_label": "$(json_escape "$STAR_LABEL")",
  "quality_color": "$(json_escape "$STAR_COLOR")",
  "dac_name": "$(json_escape "$DAC_NAME")",
  "source": {
    "codec": "$(json_escape "$SRC_CODEC")",
    "bits": "$(json_escape "$SRC_BITS")",
    "rate": "$(json_escape "$SRC_RATE")",
    "detail": "$(json_escape "$SRC_DETAIL")"
  },
  "processing": {
    "engine": "$(json_escape "$PROC_ENGINE")",
    "detail": "$(json_escape "$PROC_DETAIL")"
  },
  "alsa": {
    "format": "$(json_escape "$ALSA_FMT")",
    "rate": "$(json_escape "$ALSA_RATE")",
    "subdevice": "$(json_escape "$SUBDEV_STR")",
    "access": "$(json_escape "$ALSA_ACCESS")"
  },
  "dac": {
    "present": $CANONICAL_DAC_PRESENT,
    "name": "$(json_escape "$DAC_NAME")",
    "alsa_device": "$(json_escape "$DAC_ALSA_DEV")",
    "vid": "$(json_escape "$DAC_VID")",
    "pid": "$(json_escape "$DAC_PID")",
    "serial": "$(json_escape "$DAC_SERIAL")"
  },
  "external_active": $EXT_STREAM_ACTIVE,
  "external_service": "$(json_escape "$EXT_SERVICE")",
  "external_name": "$(json_escape "$EXT_DISP_NAME")",
  "external_format": "$(json_escape "$EXT_FORMAT")",
  "external_source": "$(json_escape "$EXT_SOURCE")",
  "alsa_rate": "$(json_escape "$ALSA_RATE")",
  "alsa_format": "$(json_escape "$ALSA_FMT")",
  "sox_mode": "$(json_escape "${SOX_MODE:-native}")",
  "dsd_mode": "$(json_escape "${DSD_MODE:-dop}")",
  "vol_mode": "$(json_escape "${VOL_MODE:-bitperfect}")",
  "ram_playback": "$(json_escape "${RAM_PLAY:-false}")"
}
EOJ
    exit 0
fi

# 22. Backup & Restore Configuration
if [ "$ACTION" = "backup_config" ]; then
    echo "Content-Type: application/json"
    echo "Content-Disposition: attachment; filename=zenstream_backup_$(date +%Y%m%d_%H%M%S).json"
    echo ""
    
    CFG_JSON="{}"
    for _bc_cand in "$CONFIG_FILE" /usr/data/fiio/config/fiio_config.json /etc/fiio_config.json; do
        if [ -s "$_bc_cand" ]; then
            CFG_JSON=$(cat "$_bc_cand" 2>/dev/null)
            [ -n "$CFG_JSON" ] && break
        fi
    done
    [ -z "$CFG_JSON" ] && CFG_JSON="{}"
    
    cat <<EOJ
{
  "device": "$(json_escape "${PLATFORM_NAME:-FiiO SR11 ZenStream}")",
  "platform": "$(json_escape "${PLATFORM_ID:-fiio_sr11}")",
  "version": "v1.7.7",
  "export_date": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "config": $CFG_JSON
}
EOJ
    exit 0
fi

if [ "$ACTION" = "restore_config" ]; then
    detect_py_bin
    echo "Content-Type: application/json"
    echo ""
    
    # N82: same fix as save_settings — see comment there
    if [ "$CONFIG_FILE" = "/etc/fiio_config.json" ] && [ ! -w "$CONFIG_FILE" ]; then
        mkdir -p /usr/data/fiio/config 2>/dev/null || true
        [ -f "$CONFIG_FILE" ] && [ ! -f /usr/data/fiio/config/fiio_config.json ] && cp -f "$CONFIG_FILE" /usr/data/fiio/config/fiio_config.json 2>/dev/null || true
        CONFIG_FILE="/usr/data/fiio/config/fiio_config.json"
    fi
    PAYLOAD="$POST_BODY"
    [ -z "$PAYLOAD" ] && PAYLOAD=$(cat)
    if [ -n "$PAYLOAD" ]; then
        if [ -z "$CONFIG_VALIDATOR" ] || [ ! -f "$CONFIG_VALIDATOR" ]; then
            echo "{\"status\": \"error\", \"code\": \"CONFIG_VALIDATOR_UNAVAILABLE\", \"message\": \"$(json_escape "$(msg_l 'Configuration validator unavailable' 'Bộ xác thực cấu hình không khả dụng')")\"}"
            exit 0
        fi

        if [ -z "$APPLY_CONFIG_BIN" ] || [ ! -f "$APPLY_CONFIG_BIN" ]; then
            echo "{\"status\": \"error\", \"code\": \"APPLY_ENGINE_UNAVAILABLE\", \"message\": \"$(json_escape "$(msg_l 'Hardware configuration apply engine unavailable' 'Tiến trình áp dụng cấu hình phần cứng không khả dụng')")\"}"
            exit 0
        fi

        CANDIDATE_FILE="${CONFIG_FILE}.restore.$$"
        LAST_GOOD_FILE="${CONFIG_FILE%.*}.last-good.json"
        SNAPSHOT_FILE="${CONFIG_FILE}.rollback.$$.json"
        
        # Snapshot current active configuration
        if [ -f "$CONFIG_FILE" ]; then
            cp -f "$CONFIG_FILE" "$SNAPSHOT_FILE" 2>/dev/null || true
        fi

        printf "%s\n" "$PAYLOAD" > "$CANDIDATE_FILE"

        # Unwrap backup_config wrapper { ..., "config": { ... } } if present
        if grep -q '"config"[[:space:]]*:' "$CANDIDATE_FILE" 2>/dev/null; then
            if [ -n "$PY_BIN" ] && command -v "$PY_BIN" >/dev/null 2>&1; then
                "$PY_BIN" -c '
import json, sys
p = sys.argv[1]
with open(p, "r", encoding="utf-8") as f:
    d = json.load(f)
if isinstance(d, dict) and isinstance(d.get("config"), dict):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d["config"], f, indent=2)
' "$CANDIDATE_FILE" 2>/dev/null || true
            else
                _unw=$(awk '
                    /"config"[[:space:]]*:/ && !started {
                        sub(/^.*"config"[[:space:]]*:[[:space:]]*/, "")
                        started=1
                    }
                    started {
                        for (i=1; i<=length($0); i++) {
                            ch = substr($0, i, 1)
                            if (ch == "{") depth++
                            else if (ch == "}") depth--
                            printf "%s", ch
                            if (depth == 0) { printf "\n"; exit }
                        }
                        printf "\n"
                    }
                ' "$CANDIDATE_FILE" 2>/dev/null)
                [ -n "$_unw" ] && printf '%s\n' "$_unw" > "$CANDIDATE_FILE"
            fi
        fi
        
        if [ -n "$PY_BIN" ]; then
            VALIDATION_OUT=$("$PY_BIN" "$CONFIG_VALIDATOR" "$CANDIDATE_FILE" --strict --output "$CANDIDATE_FILE" 2>&1)
            VALIDATION_RC=$?
        else
            if grep -q '{' "$CANDIDATE_FILE" 2>/dev/null && grep -q '}' "$CANDIDATE_FILE" 2>/dev/null && grep -q '"out_dev"' "$CANDIDATE_FILE" 2>/dev/null; then
                VALIDATION_OUT=""
                VALIDATION_RC=0
            else
                VALIDATION_OUT="Invalid JSON config payload"
                VALIDATION_RC=1
            fi
        fi
        
        if [ "$VALIDATION_RC" -eq 0 ]; then
            APPLY_ERR=$(run_privileged "$APPLY_CONFIG_BIN" "$CANDIDATE_FILE" 2>&1)
            APPLY_RC=$?
            
            if [ "$APPLY_RC" -eq 0 ]; then
                if [ -f "$SNAPSHOT_FILE" ]; then
                    cp -f "$SNAPSHOT_FILE" "$LAST_GOOD_FILE" 2>/dev/null || true
                    rm -f "$SNAPSHOT_FILE"
                fi
                mkdir -p "$(dirname "$CONFIG_FILE")" 2>/dev/null || true
                mv -f "$CANDIDATE_FILE" "$CONFIG_FILE" 2>/dev/null || cp -f "$CANDIDATE_FILE" /usr/data/fiio/config/fiio_config.json 2>/dev/null || true
                rm -f "$CANDIDATE_FILE" /dev/shm/fiio_status_cache.json /tmp/fiio_status_cache.json 2>/dev/null || true
                chmod 644 "$CONFIG_FILE" 2>/dev/null || true
                echo "{\"status\": \"ok\", \"message\": \"$(json_escape "$(msg_l 'Configuration restored and applied to hardware' 'Đã khôi phục thành công cấu hình hợp lệ và áp dụng phần cứng')")\"}"
            else
                rm -f "$CANDIDATE_FILE"
                if [ -f "$SNAPSHOT_FILE" ]; then
                    run_privileged "$APPLY_CONFIG_BIN" "$SNAPSHOT_FILE" >/dev/null 2>&1 || true
                    rm -f "$SNAPSHOT_FILE"
                fi
                ERR_MSG=$(echo "$APPLY_ERR" | tr '\n' ' ' | sed 's/"/\\"/g')
                echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'Restore failed during hardware apply' 'Khôi phục thất bại khi áp dụng vào phần cứng')"): $ERR_MSG\"}"
            fi
        else
            rm -f "$CANDIDATE_FILE" "$SNAPSHOT_FILE"
            ERR_MSG=$(echo "$VALIDATION_OUT" | tr '\n' ' ' | sed 's/"/\\"/g')
            echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'Invalid configuration payload' 'Dữ liệu cấu hình không hợp lệ')"): $ERR_MSG\"}"
        fi
    else
        echo "{\"status\": \"error\", \"message\": \"$(json_escape "$(msg_l 'Empty configuration payload' 'Không nhận được payload dữ liệu')")\"}"
    fi
    exit 0
fi

# 23. Audiophile Sleep Timer Control
if [ "$ACTION" = "sleep_timer" ]; then
    echo "Content-Type: application/json"
    echo ""
    CMD=$(get_param "cmd")
    MINUTES=$(get_param "min")
    TIMER_FILE="/dev/shm/fiio_sleep_timer.json"
    VOL_FILE="/dev/shm/fiio_sleep_timer_vol"
    PID_FILE="/dev/shm/fiio_sleep_timer.pid"

    stop_sleep_watcher() {
        if [ -f "$PID_FILE" ]; then
            _old_pid=$(cat "$PID_FILE" 2>/dev/null)
            case "$_old_pid" in
                ''|*[!0-9]*) ;;
                *) kill "$_old_pid" 2>/dev/null || true ;;
            esac
            rm -f "$PID_FILE" 2>/dev/null || true
        fi
        pkill -f "fiio-sleep-timer-watcher" 2>/dev/null || true
    }
    
    if [ "$CMD" = "set" ]; then
        # Validate minutes: integer between 1 and 1440 (max 24h)
        case "$MINUTES" in
            ''|*[!0-9]*) MINUTES=30 ;;
            *)
                if [ "$MINUTES" -lt 1 ]; then
                    MINUTES=1
                elif [ "$MINUTES" -gt 1440 ]; then
                    MINUTES=1440
                fi
                ;;
        esac

        # Save initial volume level to restore later
        INIT_VOL=$(mpc status 2>/dev/null | grep -o 'volume: *[0-9]*%' | tr -dc '0-9')
        [ -z "$INIT_VOL" ] && INIT_VOL="100"
        echo "$INIT_VOL" > "$VOL_FILE" 2>/dev/null || true

        TARGET_TS=$(($(date +%s) + MINUTES * 60))
        cat <<EOF > "$TIMER_FILE"
{
  "active": true,
  "minutes": $MINUTES,
  "target_timestamp": $TARGET_TS,
  "start_timestamp": $(date +%s),
  "initial_volume": $INIT_VOL
}
EOF
        chmod 644 "$TIMER_FILE" 2>/dev/null || true
        stop_sleep_watcher
        (
            SEC=$((MINUTES * 60))
            if [ "$SEC" -gt 30 ]; then
                sleep $((SEC - 30))
            fi
            # Smooth 30-second fade-out from initial volume
            CURR_VOL="$INIT_VOL"
            [ -z "$CURR_VOL" ] && CURR_VOL=100
            for step in 75 50 25 10 0; do
                faded_vol=$((CURR_VOL * step / 100))
                mpc volume "$faded_vol" >/dev/null 2>&1
                sleep 6
            done
            if command -v mpc >/dev/null 2>&1; then
                mpc stop >/dev/null 2>&1
                # Restore original volume level
                RESTORE_VOL=$(cat "$VOL_FILE" 2>/dev/null || echo 100)
                case "$RESTORE_VOL" in ''|*[!0-9]*) RESTORE_VOL=100 ;; esac
                mpc volume "$RESTORE_VOL" >/dev/null 2>&1
            fi
            [ -n "$LOCAL_PLAYER" ] && "$LOCAL_PLAYER" stop >/dev/null 2>&1 || true
            [ -x /usr/local/bin/fiio-naa-backend.sh ] && /usr/local/bin/fiio-naa-backend.sh stop >/dev/null 2>&1 || true
            [ -x /usr/local/bin/fiio-squeezelite-backend.sh ] && /usr/local/bin/fiio-squeezelite-backend.sh stop >/dev/null 2>&1 || true
            killall -TERM squeezelite shairport-sync 2>/dev/null || true
            [ -f /usr/data/fiio/db/sysconfig.db ] && command -v sqlite3 >/dev/null 2>&1 && \
                sqlite3 /usr/data/fiio/db/sysconfig.db "UPDATE SYSCONFIG SET WORK_MODE = 1 WHERE ID = 1;" 2>/dev/null || true
            rm -f "$TIMER_FILE" "$PID_FILE" "$VOL_FILE" 2>/dev/null
        ) </dev/null >/dev/null 2>&1 &
        echo "$!" > "$PID_FILE" 2>/dev/null || true
        echo "{\"status\": \"ok\", \"message\": \"$(json_escape "$(msg_l "Sleep timer activated for $MINUTES minutes" "Đã kích hoạt hẹn giờ tắt nhạc sau $MINUTES phút")")\", \"target_ts\": $TARGET_TS, \"remaining_sec\": $((MINUTES * 60))}"
    elif [ "$CMD" = "cancel" ]; then
        stop_sleep_watcher
        rm -f "$TIMER_FILE"
        RESTORE_VOL=$(cat "$VOL_FILE" 2>/dev/null || echo "")
        case "$RESTORE_VOL" in ''|*[!0-9]*) RESTORE_VOL="" ;; esac
        if [ -n "$RESTORE_VOL" ]; then
            mpc volume "$RESTORE_VOL" >/dev/null 2>&1 || true
            rm -f "$VOL_FILE" 2>/dev/null
        fi
        echo "{\"status\": \"ok\", \"message\": \"$(json_escape "$(msg_l 'Sleep timer cancelled' 'Đã hủy hẹn giờ tắt nhạc')")\"}"
    elif [ "$CMD" = "status" ] || [ -z "$CMD" ]; then
        if [ -f "$TIMER_FILE" ] && grep -q '"active": true' "$TIMER_FILE" 2>/dev/null; then
            TARGET_TS=$(sed -n 's/.*"target_timestamp":[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$TIMER_FILE" | head -n1)
            NOW_TS=$(date +%s)
            REMAINING_SEC=0
            if [ -n "$TARGET_TS" ] && [ "$TARGET_TS" -gt "$NOW_TS" ] 2>/dev/null; then
                REMAINING_SEC=$((TARGET_TS - NOW_TS))
            fi
            printf '{"status": "ok", "active": true, "target_timestamp": %s, "remaining_sec": %s}\n' "${TARGET_TS:-0}" "$REMAINING_SEC"
        else
            echo '{"status": "ok", "active": false, "remaining_sec": 0}'
        fi
    else
        echo '{"status": "error", "message": "Invalid command"}'
    fi
    exit 0
fi

# Fallback
echo "Content-Type: application/json"
echo ""
echo "{\"error\": \"Invalid action\"}"
