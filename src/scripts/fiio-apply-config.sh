#!/bin/sh
# =============================================================================
# ZENSTREAM AUDIOPHILE CONFIGURATION DAEMON (UAPP ENGINE)
# Applies deep audiophile hardware, ALSA, kernel, and MPD configurations.
# Safe across FiiO SR11 (Ingenic X2000), Amlogic S905X, and Generic Linux.
# =============================================================================
CONFIG_FILE="${1:-/usr/data/fiio/config/fiio_config.json}"
# fall back to the factory /etc copy when the persistent config is absent
[ -f "$CONFIG_FILE" ] || CONFIG_FILE=/etc/fiio_config.json
LAST_GOOD_FILE="${LAST_GOOD_FILE:-/etc/fiio_config.last-good.json}"
MPD_CONF="${MPD_CONF:-/etc/mpd.conf}"
ASOUND_CONF="${ASOUND_CONF:-/etc/asound.conf}"

# Source platform & ALSA capability abstraction layer
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$SCRIPT_DIR/fiio-platform.sh" ]; then
    . "$SCRIPT_DIR/fiio-platform.sh"
elif [ -f "/usr/local/bin/fiio-platform.sh" ]; then
    . "/usr/local/bin/fiio-platform.sh"
else
    # Fallback minimal resolver if platform script is missing
    CPU_CORES=$(grep -c '^processor' /proc/cpuinfo 2>/dev/null || echo 1)
    [ "$CPU_CORES" -le 0 ] && CPU_CORES=1
    PLATFORM_ID="generic_failsafe"
    HAS_MALI_GPU="false"
    HAS_HDMI_AUDIO="false"
    USB_IRQ_PIN_SUPPORTED="false"
    AUDIO_AFFINITY_CORE=""
fi

# Locate unified configuration schema validator
VALIDATOR=""
if [ -f "$SCRIPT_DIR/fiio-config-validator.py" ]; then
    VALIDATOR="$SCRIPT_DIR/fiio-config-validator.py"
elif [ -f "/usr/local/bin/fiio-config-validator.py" ]; then
    VALIDATOR="/usr/local/bin/fiio-config-validator.py"
elif [ -f "/usr/data/fiio/scripts/fiio-config-validator.py" ]; then
    VALIDATOR="/usr/data/fiio/scripts/fiio-config-validator.py"
fi

# If CONFIG_FILE does not exist, check if LAST_GOOD_FILE exists
if [ ! -f "$CONFIG_FILE" ] && [ -f "$LAST_GOOD_FILE" ]; then
    echo "[WARN] Config file $CONFIG_FILE not found, recovering from $LAST_GOOD_FILE" >&2
    cp "$LAST_GOOD_FILE" "$CONFIG_FILE" 2>/dev/null || true
elif [ ! -f "$CONFIG_FILE" ]; then
    if [ -z "$VALIDATOR" ]; then
        echo "[FATAL] Config file $CONFIG_FILE not found and validator is missing!" >&2
        exit 1
    fi
    echo "[INFO] No existing config found. Generating known-safe SR11 defaults..." >&2
    mkdir -p "$(dirname "$CONFIG_FILE")" /usr/data/fiio/config 2>/dev/null || true
    VAL_ARG="$VALIDATOR"
    CFG_ARG="$CONFIG_FILE"
    if command -v cygpath >/dev/null 2>&1; then
        VAL_ARG=$(cygpath -w "$VALIDATOR" 2>/dev/null || echo "$VALIDATOR")
        CFG_ARG=$(cygpath -w "$CONFIG_FILE" 2>/dev/null || echo "$CONFIG_FILE")
    fi
    PYTHON_BIN="python3"
    command -v python3 >/dev/null 2>&1 || PYTHON_BIN="python"
    if ! "$PYTHON_BIN" "$VAL_ARG" --write-defaults "$CFG_ARG"; then
        echo "[FATAL] Failed to write defaults to $CONFIG_FILE!" >&2
        exit 1
    fi
    if ! "$PYTHON_BIN" "$VAL_ARG" "$CFG_ARG" --strict; then
        echo "[FATAL] Generated defaults in $CONFIG_FILE failed strict validation!" >&2
        rm -f "$CONFIG_FILE"
        exit 1
    fi
    cp -p "$CONFIG_FILE" "/usr/data/fiio/config/$(basename "$CONFIG_FILE")" 2>/dev/null || true
    cp -p "$CONFIG_FILE" "$LAST_GOOD_FILE" 2>/dev/null || true
fi

if [ ! -f "$CONFIG_FILE" ]; then
    echo "[FATAL] Configuration file $CONFIG_FILE missing and could not be established!" >&2
    exit 1
fi

# Ensure permissions on CONFIG_FILE are safe (max 0644, not world-writable)
chmod 644 "$CONFIG_FILE" 2>/dev/null || true

# Parse and validate JSON config strictly without eval
PYTHON_BIN=""
if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
fi

CONFIG_ENV=""
if [ -n "$PYTHON_BIN" ] && [ -n "$VALIDATOR" ]; then
    VAL_ARG="$VALIDATOR"
    CFG_ARG="$CONFIG_FILE"
    if command -v cygpath >/dev/null 2>&1; then
        VAL_ARG=$(cygpath -w "$VALIDATOR" 2>/dev/null || echo "$VALIDATOR")
        CFG_ARG=$(cygpath -w "$CONFIG_FILE" 2>/dev/null || echo "$CONFIG_FILE")
    fi
    CONFIG_ENV=$("$PYTHON_BIN" "$VAL_ARG" "$CFG_ARG" --env 2>/dev/null)
fi

# If parsing failed and last-good exists, attempt recovery with Python
if [ -z "$CONFIG_ENV" ] && [ -f "$LAST_GOOD_FILE" ] && [ "$CONFIG_FILE" != "$LAST_GOOD_FILE" ] && [ -n "$VALIDATOR" ] && [ -n "$PYTHON_BIN" ]; then
    echo "[WARN] Failed to validate $CONFIG_FILE. Attempting recovery from $LAST_GOOD_FILE" >&2
    CONFIG_ENV=$("$PYTHON_BIN" "$VALIDATOR" "$LAST_GOOD_FILE" --env 2>/dev/null)
    if [ -n "$CONFIG_ENV" ]; then
        cp "$LAST_GOOD_FILE" "$CONFIG_FILE" 2>/dev/null || true
    fi
fi

# Fallback: Lightweight POSIX awk parser for embedded target when Python is absent
if [ -z "$CONFIG_ENV" ] && [ -f "$CONFIG_FILE" ] && command -v awk >/dev/null 2>&1; then
    CONFIG_ENV=$(tr ',' '\n' < "$CONFIG_FILE" 2>/dev/null | awk -F: '/"/ { gsub(/[", {}\[\]\r]/, "", $1); gsub(/[", {}\[\]\r]/, "", $2); gsub(/^[ \t]+|[ \t]+$/, "", $1); gsub(/^[ \t]+|[ \t]+$/, "", $2); if ($1 != "" && $2 != "") print toupper($1) "=" $2 }' 2>/dev/null)
fi

if [ -z "$CONFIG_ENV" ] && [ ! -f "$CONFIG_FILE" ]; then
    echo "[ERROR] Configuration file $CONFIG_FILE not found and could not be established" >&2
    exit 1
fi

# Source the strictly sanitized variables safely without eval
while IFS='=' read -r key val; do
    case "$key" in
        OUT_DEV|USB_TWEAK|USB_LATENCY|DAC_POWER_LOCK|USB_IRQ_PIN|DSD_MODE|D2P_FILTER|DSD_GAIN|VOL_MODE|VOL_LOCK|RESAMPLE_MODE|SOX_QUALITY|SOX_PHASE|SOX_DITHER|RAM_CACHE|GAPLESS|BUFFER_FILL|HDMI_MODE|CPU_GOV|RT_PRIORITY|CORE_AFFINITY|WIFI_POWER_SAVE|RAM_PLAYBACK|WIFI_RADIO_POLICY|HOTSPOT_AUTO|WEB_AUTH|WORK_MODE)
            clean_val=$(echo "$val" | tr -cd 'a-zA-Z0-9_')
            export "$key=$clean_val"
            ;;
    esac
done <<EOF
$CONFIG_ENV
EOF

# Sensible Defaults if unset
[ -z "$OUT_DEV" ] && OUT_DEV="usb"
[ -z "$USB_TWEAK" ] && USB_TWEAK="tweak3"
[ -z "$USB_LATENCY" ] && USB_LATENCY="audiophile_deep"
[ -z "$DAC_POWER_LOCK" ] && DAC_POWER_LOCK="true"
[ -z "$USB_IRQ_PIN" ] && USB_IRQ_PIN="true"
[ -z "$DSD_MODE" ] && DSD_MODE="dop"
[ -z "$D2P_FILTER" ] && D2P_FILTER="30khz"
[ -z "$DSD_GAIN" ] && DSD_GAIN="6db"
[ -z "$VOL_MODE" ] && VOL_MODE="bitperfect"
[ -z "$VOL_LOCK" ] && VOL_LOCK="true"
[ -z "$RESAMPLE_MODE" ] && RESAMPLE_MODE="native"
[ -z "$SOX_QUALITY" ] && SOX_QUALITY="very_high"
[ -z "$SOX_PHASE" ] && SOX_PHASE="linear"
[ -z "$SOX_DITHER" ] && SOX_DITHER="none"
[ -z "$RAM_CACHE" ] && RAM_CACHE="4mb"
[ -z "$GAPLESS" ] && GAPLESS="true"
[ -z "$BUFFER_FILL" ] && BUFFER_FILL="50"
[ -z "$HDMI_MODE" ] && HDMI_MODE="pure_audio"
[ -z "$CPU_GOV" ] && CPU_GOV="performance"
[ -z "$RT_PRIORITY" ] && RT_PRIORITY="sched_rr"
[ -z "$CORE_AFFINITY" ] && CORE_AFFINITY="isolated"
[ -z "$WIFI_POWER_SAVE" ] && WIFI_POWER_SAVE="false"
[ -z "$RAM_PLAYBACK" ] && RAM_PLAYBACK="false"
[ -z "$HOTSPOT_AUTO" ] && HOTSPOT_AUTO="true"

# 1. Map USB Buffer Latency & ALSA Period Timing
case "$USB_LATENCY" in
    "ultra_low")
        BUF_TIME="20000"
        PERIOD_TIME="5000"
        ;;
    "low")
        BUF_TIME="50000"
        PERIOD_TIME="12500"
        ;;
    "balanced")
        BUF_TIME="200000"
        PERIOD_TIME="50000"
        ;;
    *)
        # audiophile_deep (Safe Buffer)
        BUF_TIME="500000"
        PERIOD_TIME="125000"
        ;;
esac

# 2. Map DSD Bitstream Engine
case "$DSD_MODE" in
    "native")
        DSD_USB="yes"
        DOP_VAL="no"
        ;;
    "pcm"|"d2p")
        DSD_USB="no"
        DOP_VAL="no"
        ;;
    *)
        # dop or dop11
        DSD_USB="yes"
        DOP_VAL="yes"
        ;;
esac

# 3. Map Volume & Mixer Strategy
case "$VOL_MODE" in
    "hardware")
        MIXER_TYPE="hardware"
        ;;
    "software")
        MIXER_TYPE="software"
        ;;
    *)
        # bitperfect
        MIXER_TYPE="none"
        ;;
esac

# 4. Map Format & Resampling Mode
FORMAT_LINE=""
case "$RESAMPLE_MODE" in
    "fixed_192")
        FORMAT_LINE="    format          \"192000:24:2\""
        ;;
    "fixed_384")
        FORMAT_LINE="    format          \"384000:32:2\""
        ;;
    *)
        FORMAT_LINE=""
        ;;
esac

# 5. Map RAM Cache Buffer (safely scaled to hardware capability)
case "$RAM_CACHE" in
    "512mb")
        AUDIO_BUF="65536"
        ;;
    "256mb")
        AUDIO_BUF="32768"
        ;;
    "64mb"|"8mb")
        AUDIO_BUF="8192"
        ;;
    "16mb"|"4mb")
        AUDIO_BUF="4096"
        ;;
    *)
        # Default low-RAM baseline for SR11
        AUDIO_BUF="4096"
        ;;
esac

# Clamp audio buffer on low-RAM platforms (e.g. Ingenic X2000)
if [ -n "$DEFAULT_AUDIO_BUF_KB" ] && [ "$AUDIO_BUF" -gt "$DEFAULT_AUDIO_BUF_KB" ]; then
    AUDIO_BUF="$DEFAULT_AUDIO_BUF_KB"
fi

# 6. Map Gapless
if [ "$GAPLESS" = "false" ]; then
    GAPLESS_LINE="gapless_mp3_playback \"no\""
else
    GAPLESS_LINE="gapless_mp3_playback \"yes\""
fi

# 7. Generate Candidate MPD Configuration
NEW_CONF="/tmp/mpd.conf.cand.$$.$RANDOM"
cat << EOF > "$NEW_CONF"
music_directory     "/var/lib/mpd/music"
playlist_directory  "/var/lib/mpd/playlists"
db_file             "/var/lib/mpd/tag_cache"
log_file            "/var/log/mpd/mpd.log"
pid_file            "/run/mpd/pid"
state_file          "/var/lib/mpd/state"
sticker_file        "/var/lib/mpd/sticker.sql"

user                "mpd"
bind_to_address     "0.0.0.0"
port                "6600"
log_level           "default"
restore_paused      "yes"
auto_update         "yes"
follow_outside_symlinks "yes"
follow_inside_symlinks  "yes"
$GAPLESS_LINE
buffer_before_play  "${BUFFER_FILL}%"
replaygain          "off"
EOF

# Dynamic ALSA Output Device Mapping & Availability via Canonical DAC Registry
HAS_USB_DAC=false
USB_DEV_STR=""
USB_DAC_NAME=""

# Run canonical DAC detector if available
for dscript in "/usr/data/fiio/scripts/fiio-dac-detect.sh" "/usr/local/bin/fiio-dac-detect.sh" "$(dirname "$0")/fiio-dac-detect.sh"; do
    if [ -x "$dscript" ]; then
        "$dscript" scan >/dev/null 2>&1 || true
        break
    fi
done

# Read canonical DAC registry if present
for reg_path in "$DAC_REGISTRY_PATH" "/run/fiio/dac.json" "/dev/shm/fiio/dac.json" "/tmp/fiio/dac.json"; do
    if [ -n "$reg_path" ] && [ -f "$reg_path" ]; then
        if grep -q '"present"[[:space:]]*:[[:space:]]*true' "$reg_path" 2>/dev/null; then
            _c_dev=$(grep -o '"alsa_device"[[:space:]]*:[[:space:]]*"[^"]*"' "$reg_path" 2>/dev/null | head -n1 | cut -d'"' -f4)
            _c_idx=$(grep -o '"card_index"[[:space:]]*:[[:space:]]*[0-9]*' "$reg_path" 2>/dev/null | head -n1 | tr -d ' "card_index:')
            _c_name=$(grep -o '"display_name"[[:space:]]*:[[:space:]]*"[^"]*"' "$reg_path" 2>/dev/null | head -n1 | cut -d'"' -f4)
            [ -n "$_c_dev" ] && USB_DEV_STR="$_c_dev"
            [ -n "$_c_idx" ] && USB_DAC_CARD="$_c_idx"
            [ -n "$_c_name" ] && USB_DAC_NAME=$(printf '%s' "$_c_name" | tr -d '"\\\r\n')
            HAS_USB_DAC=true
            break
        fi
    fi
done

if [ -n "$USB_ALSA_IDENT" ]; then
    USB_DEV_STR="$USB_ALSA_IDENT"
    HAS_USB_DAC=true
elif [ -z "$USB_DEV_STR" ] && [ -n "$USB_DAC_CARD" ]; then
    USB_DEV_STR="hw:$USB_DAC_CARD,0"
    HAS_USB_DAC=true
fi

HAS_INTERNAL=false
INTERNAL_DEV_STR=""
if [ -n "$INTERNAL_ALSA_IDENT" ]; then
    INTERNAL_DEV_STR="$INTERNAL_ALSA_IDENT"
    HAS_INTERNAL=true
elif [ -n "$INTERNAL_CARD" ]; then
    INTERNAL_DEV_STR="hw:$INTERNAL_CARD,0"
    HAS_INTERNAL=true
fi

# Append USB DAC Output Block (Only when physical DAC is present)
if [ "$HAS_USB_DAC" = "true" ]; then
    SAFE_DAC_NAME=$(printf '%s' "${USB_DAC_NAME:-ZenStream USB DAC}" | tr -d '"\\\r\n')
    cat << EOF >> "$NEW_CONF"

# Direct ALSA Bit-Perfect USB DAC Output
audio_output {
    type            "alsa"
    name            "${SAFE_DAC_NAME}"
    device          "$USB_DEV_STR"
    mixer_type      "$MIXER_TYPE"
    replay_gain_handler "none"
    auto_resample   "no"
    auto_channels   "no"
    auto_format     "no"
    dsd_usb         "$DSD_USB"
    dop             "$DOP_VAL"
    dsd_gain        "$DSD_GAIN"
    buffer_time     "$BUF_TIME"
    period_time     "$PERIOD_TIME"
$FORMAT_LINE
}
EOF
fi

# Append Internal Audio Output Block (HDMI / S/PDIF / Coaxial)
if [ "$HAS_INTERNAL" = "true" ] || [ "$HAS_HDMI_AUDIO" = "true" ]; then
    cat << EOF >> "$NEW_CONF"

# Direct ALSA Internal Digital Output
audio_output {
    type            "alsa"
    name            "ZenStream Internal Audio"
    device          "${INTERNAL_DEV_STR:-hw:0,0}"
    mixer_type      "none"
    auto_resample   "no"
    auto_channels   "no"
    auto_format     "no"
}
EOF
fi

# Fallback: If neither USB DAC nor internal audio detected, provide safe null output
if [ "$HAS_USB_DAC" = "false" ] && [ "$HAS_INTERNAL" = "false" ]; then
    cat << EOF >> "$NEW_CONF"

# Fail-safe Null Output (No audio device connected)
audio_output {
    type            "null"
    name            "ZenStream Null Output"
}
EOF
fi

# Append SoX Studio Resampler Block (Only if not native bypass)
if [ "$RESAMPLE_MODE" != "native" ]; then
    SOX_Q="very high"
    [ "$SOX_QUALITY" = "high" ] && SOX_Q="high"
    
    if [ "$SOX_PHASE" = "linear" ]; then
        # Standard quality preset (phase_response is implicit 50% linear phase)
        cat << EOF >> "$NEW_CONF"

# SoX High-End Studio Resampling Engine (Linear Phase)
resampler {
    plugin          "soxr"
    quality         "$SOX_Q"
    threads         "1"
    dither_type     "$SOX_DITHER"
}
EOF
    else
        # In MPD, phase_response requires quality "custom"
        PHASE_VAL="50"
        [ "$SOX_PHASE" = "minimum" ] && PHASE_VAL="0"
        [ "$SOX_PHASE" = "intermediate" ] && PHASE_VAL="25"
        cat << EOF >> "$NEW_CONF"

# SoX High-End Studio Resampling Engine (Custom Phase Response)
resampler {
    plugin          "soxr"
    quality         "custom"
    precision       "28"
    phase_response  "$PHASE_VAL"
    threads         "1"
    dither_type     "$SOX_DITHER"
}
EOF
    fi
fi

# Append RAM Buffer and Connection Parameters
MAX_OUT_BUF="${DEFAULT_MAX_OUTPUT_BUF_KB:-65536}"
cat << EOF >> "$NEW_CONF"

# Audiophile RAM Buffer
audio_buffer_size       "$AUDIO_BUF"
max_output_buffer_size  "$MAX_OUT_BUF"
max_connections         "50"
EOF

# 8. Validate Candidate Configuration Before Applying (Capability-based)
validate_mpd_config() {
    local conf="$1"
    [ -f "$conf" ] || return 1

    if ! command -v mpd >/dev/null 2>&1; then
        # MPD not installed in current environment; verify basic structural integrity
        grep -q 'audio_output {' "$conf" || return 1
        return 0
    fi

    # Capability 1: mpd --test supported by custom or modern builds
    if mpd --help 2>&1 | grep -q -- '--test'; then
        mpd --no-daemon --stderr --test "$conf" 2>/dev/null
        return $?
    fi

    # Capability 2: Fallback syntax verification (balanced curly braces and required blocks)
    local open_braces close_braces
    open_braces=$(grep -o '{' "$conf" | wc -l)
    close_braces=$(grep -o '}' "$conf" | wc -l)
    if [ "$open_braces" -ne "$close_braces" ]; then
        echo "[ERROR] Unbalanced braces in candidate MPD config: $open_braces open vs $close_braces closed" >&2
        return 1
    fi

    if ! grep -q 'audio_output {' "$conf"; then
        echo "[ERROR] Candidate MPD config missing audio_output block" >&2
        return 1
    fi

    return 0
}

if ! validate_mpd_config "$NEW_CONF"; then
    echo "[ERROR] Candidate MPD configuration validation failed! Aborting without modifying $MPD_CONF" >&2
    rm -f "$NEW_CONF"
    exit 1
fi

RESTART_NEEDED=0
if [ -f "$MPD_CONF" ]; then
    if ! cmp -s "$NEW_CONF" "$MPD_CONF"; then
        cp "$NEW_CONF" "$MPD_CONF"
        RESTART_NEEDED=1
    fi
else
    mkdir -p "$(dirname "$MPD_CONF")" 2>/dev/null || true
    cp "$NEW_CONF" "$MPD_CONF"
    RESTART_NEEDED=1
fi
rm -f "$NEW_CONF"

if [ "$RESTART_NEEDED" -eq 1 ]; then
    MPD_RESTART_OK=0
    if [ "$TEST_FAIL_MPD_RESTART" = "1" ]; then
        MPD_RESTART_OK=0
    elif [ "$FIIO_TEST_MODE" = "1" ]; then
        MPD_RESTART_OK=1
    elif command -v systemctl >/dev/null 2>&1; then
        if systemctl restart mpd >/dev/null 2>&1 && systemctl is-active --quiet mpd; then
            MPD_RESTART_OK=1
        fi
    elif [ -x /etc/init.d/mpd ]; then
        if /etc/init.d/mpd restart >/dev/null 2>&1; then
            MPD_RESTART_OK=1
        fi
    elif command -v mpd >/dev/null 2>&1; then
        # Standalone or mock testing environment
        MPD_RESTART_OK=1
    else
        # No MPD installed in environment
        MPD_RESTART_OK=1
    fi

    if [ "$MPD_RESTART_OK" -ne 1 ]; then
        echo "[ERROR] Core audio daemon (MPD) failed to restart or become active!" >&2
        exit 1
    fi
    sleep 0.5
fi

# 9. Output Routing via MPC using Stable Output Names
if command -v mpc >/dev/null 2>&1; then
    if [ "$OUT_DEV" = "usb" ]; then
        mpc outputs 2>/dev/null | while read -r line; do
            out_id=$(echo "$line" | sed -n 's/^Output \([0-9][0-9]*\) (\(.*\)) is .*/\1/p')
            out_name=$(echo "$line" | sed -n 's/^Output \([0-9][0-9]*\) (\(.*\)) is .*/\2/p')
            if [ "$out_name" = "ZenStream USB DAC" ]; then
                mpc enable "$out_id" >/dev/null 2>&1 || true
            else
                mpc disable "$out_id" >/dev/null 2>&1 || true
            fi
        done
    elif [ "$OUT_DEV" = "hdmi" ] || [ "$OUT_DEV" = "spdif" ] || [ "$OUT_DEV" = "spdif_coax" ] || [ "$OUT_DEV" = "spdif_opt" ] || [ "$OUT_DEV" = "coax" ] || [ "$OUT_DEV" = "opt" ] || [ "$OUT_DEV" = "internal" ]; then
        mpc outputs 2>/dev/null | while read -r line; do
            out_id=$(echo "$line" | sed -n 's/^Output \([0-9][0-9]*\) (\(.*\)) is .*/\1/p')
            out_name=$(echo "$line" | sed -n 's/^Output \([0-9][0-9]*\) (\(.*\)) is .*/\2/p')
            if [ "$out_name" = "ZenStream Internal Audio" ]; then
                mpc enable "$out_id" >/dev/null 2>&1 || true
            else
                mpc disable "$out_id" >/dev/null 2>&1 || true
            fi
        done
    elif [ "$OUT_DEV" = "both" ]; then
        mpc outputs 2>/dev/null | while read -r line; do
            out_id=$(echo "$line" | sed -n 's/^Output \([0-9][0-9]*\) .*/\1/p')
            [ -n "$out_id" ] && mpc enable "$out_id" >/dev/null 2>&1 || true
        done
    fi
fi

# 9b. Dynamic Master ALSA Configuration
DEFAULT_ALSA_CARD=""
if [ "$OUT_DEV" = "hdmi" ] || [ "$OUT_DEV" = "spdif" ] || [ "$OUT_DEV" = "coax" ] || [ "$OUT_DEV" = "opt" ] || [ "$OUT_DEV" = "internal" ]; then
    [ -n "$INTERNAL_CARD" ] && DEFAULT_ALSA_CARD="$INTERNAL_CARD"
fi
if [ -z "$DEFAULT_ALSA_CARD" ]; then
    if [ -n "$USB_DAC_CARD" ]; then
        DEFAULT_ALSA_CARD="$USB_DAC_CARD"
    elif [ -n "$INTERNAL_CARD" ]; then
        DEFAULT_ALSA_CARD="$INTERNAL_CARD"
    fi
fi

if [ -n "$DEFAULT_ALSA_CARD" ]; then
    mkdir -p "$(dirname "$ASOUND_CONF")" 2>/dev/null || true
    cat << EOF > "$ASOUND_CONF"
# ZenStream Audiophile Master ALSA Configuration
# Managed dynamically by fiio-apply-config.sh

pcm.!default {
    type hw
    card $DEFAULT_ALSA_CARD
    device 0
}

ctl.!default {
    type hw
    card $DEFAULT_ALSA_CARD
}
EOF
fi

# Only configure usbdac ALSA alias if physical USB DAC card is detected
if [ -n "$USB_DAC_CARD" ]; then
    cat << EOF >> "$ASOUND_CONF"

pcm.usbdac {
    type hw
    card $USB_DAC_CARD
    device 0
}

ctl.usbdac {
    type hw
    card $USB_DAC_CARD
}
EOF
fi

if [ -n "$INTERNAL_CARD" ]; then
    cat << EOF >> "$ASOUND_CONF"

pcm.internal_audio {
    type hw
    card $INTERNAL_CARD
    device 0
}

ctl.internal_audio {
    type hw
    card $INTERNAL_CARD
}
EOF
fi

# 10. Volume Mode Enforcement & Hardware Lock
if [ "$VOL_LOCK" = "true" ] || [ "$VOL_MODE" = "bitperfect" ]; then
    if command -v mpc >/dev/null 2>&1; then
        mpc volume 100 >/dev/null 2>&1 || true
    fi
    # Set ALSA hardware mixer volume to 100% unmute on physical USB DAC if supported
    if [ -n "$USB_DAC_CARD" ] && command -v amixer >/dev/null 2>&1; then
        amixer -c "$USB_DAC_CARD" sset Master 100% unmute >/dev/null 2>&1 || \
        amixer -c "$USB_DAC_CARD" sset PCM 100% unmute >/dev/null 2>&1 || true
    fi
fi

# 11. CPU Scaling Governor
if [ -d /sys/devices/system/cpu/cpufreq ]; then
    echo "$CPU_GOV" | tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor >/dev/null 2>&1 || true
fi

# 12. HDMI Screen Blank (Only on hardware with Mali GPU / Framebuffer)
if [ "$HAS_MALI_GPU" = "true" ] && [ -f /sys/class/graphics/fb0/blank ]; then
    if [ "$HDMI_MODE" = "pure_audio" ]; then
        echo 1 > /sys/class/graphics/fb0/blank 2>/dev/null || true
    else
        echo 0 > /sys/class/graphics/fb0/blank 2>/dev/null || true
    fi
fi

# 13. Wi-Fi Power Save Lock
if command -v iw >/dev/null 2>&1; then
    if [ "$WIFI_POWER_SAVE" = "true" ] || [ "$WIFI_POWER_SAVE" = "on" ]; then
        iw dev wlan0 set power_save on 2>/dev/null || true
    else
        iw dev wlan0 set power_save off 2>/dev/null || true
    fi
fi

# 14. USB Audio Kernel Module Tweaks (Safe check against existing parameters)
if [ -d /sys/module/snd_usb_audio/parameters ] || [ -d /etc/modprobe.d ]; then
    mkdir -p /etc/modprobe.d 2>/dev/null || true
    _usb_opts=""
    case "$USB_TWEAK" in
        "tweak1")
            [ -f /sys/module/snd_usb_audio/parameters/lowlatency ] && _usb_opts="lowlatency=0"
            ;;
        "tweak2")
            [ -f /sys/module/snd_usb_audio/parameters/lowlatency ] && _usb_opts="$_usb_opts lowlatency=1"
            [ -f /sys/module/snd_usb_audio/parameters/autoclock ] && _usb_opts="$_usb_opts autoclock=1"
            ;;
        "tweak3")
            [ -f /sys/module/snd_usb_audio/parameters/lowlatency ] && _usb_opts="$_usb_opts lowlatency=1"
            [ -f /sys/module/snd_usb_audio/parameters/autoclock ] && _usb_opts="$_usb_opts autoclock=1"
            [ -f /sys/module/snd_usb_audio/parameters/implicit_fb ] && _usb_opts="$_usb_opts implicit_fb=1"
            ;;
    esac
    _usb_opts=$(echo "$_usb_opts" | sed 's/^ //')
    if [ -n "$_usb_opts" ]; then
        echo "options snd-usb-audio $_usb_opts" > /etc/modprobe.d/snd-usb-audio.conf 2>/dev/null || true
    else
        rm -f /etc/modprobe.d/snd-usb-audio.conf 2>/dev/null || true
    fi
fi

# 15. USB DMA Interrupt Pinning (Only if supported on platform)
# The IRQ is pinned to the same core the platform profile reserves for audio
# (AUDIO_AFFINITY_CORE from fiio-platform.sh). The legacy literal mask 4
# (core 2) is kept only as a fallback when the profile names no audio core.
IRQ_AFFINITY_MASK="4"
if [ -n "$AUDIO_AFFINITY_CORE" ]; then
    IRQ_AFFINITY_MASK=$((1 << AUDIO_AFFINITY_CORE))
fi
if [ "$USB_IRQ_PIN" = "true" ] && [ "$USB_IRQ_PIN_SUPPORTED" = "true" ] && [ -n "$FIXED_USB_IRQ" ]; then
    if [ -f "/proc/irq/$FIXED_USB_IRQ/smp_affinity" ]; then
        echo "$IRQ_AFFINITY_MASK" > "/proc/irq/$FIXED_USB_IRQ/smp_affinity" 2>/dev/null || true
    fi
fi

# 16. DAC Continuous Power (Targeted to the active USB Audio DAC only)
if [ -n "$USB_DAC_CARD" ]; then
    DAC_SYSFS=$(readlink -f "/sys/class/sound/card$USB_DAC_CARD/device" 2>/dev/null)
    [ -f "$DAC_SYSFS/../power/control" ] && DAC_SYSFS=$(readlink -f "$DAC_SYSFS/..")
    if [ -f "$DAC_SYSFS/power/control" ]; then
        if [ "$DAC_POWER_LOCK" = "true" ]; then
            echo on > "$DAC_SYSFS/power/control" 2>/dev/null || true
            [ -f "$DAC_SYSFS/power/autosuspend" ] && echo -1 > "$DAC_SYSFS/power/autosuspend" 2>/dev/null || true
        else
            echo auto > "$DAC_SYSFS/power/control" 2>/dev/null || true
            [ -f "$DAC_SYSFS/power/autosuspend" ] && echo 2 > "$DAC_SYSFS/power/autosuspend" 2>/dev/null || true
        fi
    fi
fi

# 17. Real-Time Scheduling & CPU Core Affinity Isolation for MPD Thread
MPD_PID=$(pgrep -x mpd | head -n1)
if [ -n "$MPD_PID" ]; then
    case "$RT_PRIORITY" in
        "sched_fifo")
            chrt -f -p 50 "$MPD_PID" >/dev/null 2>&1 || true
            ;;
        "other")
            chrt -o -p 0 "$MPD_PID" >/dev/null 2>&1 || true
            ;;
        *)
            # sched_rr default
            chrt -r -p 50 "$MPD_PID" >/dev/null 2>&1 || true
            ;;
    esac

    if [ "$CORE_AFFINITY" = "isolated" ] && [ -n "$AUDIO_AFFINITY_CORE" ]; then
        if command -v taskset >/dev/null 2>&1; then
            taskset -cp "$AUDIO_AFFINITY_CORE" "$MPD_PID" >/dev/null 2>&1 || true
        elif [ -x /bin/busybox-mod ]; then
            /bin/busybox-mod taskset "$((1 << AUDIO_AFFINITY_CORE))" -p "$MPD_PID" >/dev/null 2>&1 || true
        fi
    elif [ "$CPU_CORES" -gt 1 ]; then
        if command -v taskset >/dev/null 2>&1; then
            taskset -cp "0-$((CPU_CORES - 1))" "$MPD_PID" >/dev/null 2>&1 || true
        elif [ -x /bin/busybox-mod ]; then
            /bin/busybox-mod taskset "$(((1 << CPU_CORES) - 1))" -p "$MPD_PID" >/dev/null 2>&1 || true
        fi
    fi
fi

# 18. RAM Memory Playback Cache Setup
mkdir -p /dev/shm/fiio_ram_cache 2>/dev/null
chmod 777 /dev/shm/fiio_ram_cache 2>/dev/null

# 19. Sync Front Panel Display (FiiO SR11 LCD) & Hardware SYSCONFIG DB
_SYSDB="${SYSCONFIG_DB_PATH:-/usr/data/fiio/db/sysconfig.db}"
if [ -z "$TEST_DIR" ] && [ -f "$_SYSDB" ] && command -v sqlite3 >/dev/null 2>&1; then
    _db_out=3
    case "$OUT_DEV" in
        coax|opt|spdif|internal|hdmi) _db_out=4 ;;
    esac
    _db_dsd=2
    case "$DSD_MODE" in
        native) _db_dsd=1 ;;
        d2p|pcm) _db_dsd=3 ;;
    esac
    sqlite3 "$_SYSDB" "UPDATE SYSCONFIG SET OUT_DEV = $_db_out, DSD_MODE = $_db_dsd WHERE ID = 1;" 2>/dev/null || true
    if [ "$_db_out" = "4" ] && command -v amixer >/dev/null 2>&1; then
        amixer -c 0 cset numid=19 13 >/dev/null 2>&1 || true
    fi
fi

if [ -x "$SCRIPT_DIR/fiio-sr11-display.sh" ]; then
    "$SCRIPT_DIR/fiio-sr11-display.sh" sync 2>/dev/null || true
elif [ -x "/usr/local/bin/fiio-sr11-display.sh" ]; then
    /usr/local/bin/fiio-sr11-display.sh sync 2>/dev/null || true
elif [ -x "/usr/data/fiio/scripts/fiio-sr11-display.sh" ]; then
    /usr/data/fiio/scripts/fiio-sr11-display.sh sync 2>/dev/null || true
fi

# 20. Sync Persistent Configuration on FiiO SR11 flash partition (M8: cmp -s before flash write)
if [ -d "/usr/data/fiio" ]; then
    mkdir -p /usr/data/fiio/config 2>/dev/null || true
    if [ -f "$CONFIG_FILE" ]; then
        # 2026-11-15: /usr/data/fiio/config/fiio_config.json is the PERSISTENT
        # owner config - the old unconditional cp CLOBBERED it with the factory
        # /etc copy on every apply run (boot + watchdog), reverting owner
        # settings like wifi_radio_policy. Seed-only now: copy the factory
        # defaults ONLY when the persistent copy is missing (fresh flash).
        if [ ! -s /usr/data/fiio/config/fiio_config.json ]; then
            cp -f "$CONFIG_FILE" /usr/data/fiio/config/fiio_config.json 2>/dev/null || true
        fi
    fi
    if [ -f "$MPD_CONF" ]; then
        if [ ! -s /usr/data/fiio/config/mpd.conf ]; then
            cp -f "$MPD_CONF" /usr/data/fiio/config/mpd.conf 2>/dev/null || true
        fi
    fi
    if [ -f "$ASOUND_CONF" ]; then
        if [ ! -s /usr/data/fiio/config/asound.conf ]; then
            cp -f "$ASOUND_CONF" /usr/data/fiio/config/asound.conf 2>/dev/null || true
        fi
    fi
fi

# 21. Intelligent Fallback Wi-Fi Hotspot & Watchdog Daemon Management
WATCHDOG_BIN=""
if [ -x "$SCRIPT_DIR/fiio-wifi-watchdog.sh" ]; then
    WATCHDOG_BIN="$SCRIPT_DIR/fiio-wifi-watchdog.sh"
elif [ -x "/usr/local/bin/fiio-wifi-watchdog.sh" ]; then
    WATCHDOG_BIN="/usr/local/bin/fiio-wifi-watchdog.sh"
elif [ -x "/usr/data/fiio/scripts/fiio-wifi-watchdog.sh" ]; then
    WATCHDOG_BIN="/usr/data/fiio/scripts/fiio-wifi-watchdog.sh"
fi

if [ -n "$WATCHDOG_BIN" ] && [ -z "$TEST_DIR" ] && [ "${MPD_CONF:-/etc/mpd.conf}" = "/etc/mpd.conf" ]; then
    if [ "$HOTSPOT_AUTO" = "true" ]; then
        if ! pgrep -f "fiio-wifi-watchdog.sh daemon" >/dev/null 2>&1; then
            nohup "$WATCHDOG_BIN" daemon >/dev/null 2>&1 &
        fi
    else
        pkill -f "fiio-wifi-watchdog.sh daemon" 2>/dev/null || true
    fi
fi

# Ensure persistent Avahi mDNS services are published (M7: stage from rootfs before mounting tmpfs)
if [ -z "$TEST_DIR" ]; then
    mkdir -p /usr/data/fiio/avahi_services 2>/dev/null || true
    if ! mount | grep -q 'etc/avahi/services'; then
        if [ -d /etc/avahi/services ]; then
            cp -f /etc/avahi/services/*.service /usr/data/fiio/avahi_services/ 2>/dev/null || true
        fi
        mount -t tmpfs tmpfs /etc/avahi/services 2>/dev/null || true
    fi
    if [ -d /usr/data/fiio/avahi_services ]; then
        cp -f /usr/data/fiio/avahi_services/*.service /etc/avahi/services/ 2>/dev/null || true
    fi
    killall -HUP avahi-daemon 2>/dev/null || true
fi

# 22. Restore Custom Audio Mode on Boot (serialized with fiio-wifi-watchdog.sh)
SQLITE_BIN="sqlite3"
[ -x /usr/data/bin/sqlite3 ] && SQLITE_BIN="/usr/data/bin/sqlite3"
[ -x /usr/bin/sqlite3 ] && SQLITE_BIN="/usr/bin/sqlite3"
_BOOT_SHM="/dev/shm"
[ ! -d "$_BOOT_SHM" ] && _BOOT_SHM="/tmp"
_RESTORE_DONE="$_BOOT_SHM/fiio_boot_mode_restored"
_RESTORE_LOCK="$_BOOT_SHM/fiio_boot_mode_restore.lock"
if [ -n "$SQLITE_BIN" ] && [ -f /usr/data/fiio/db/sysconfig.db ] && [ -z "$TEST_DIR" ] && [ ! -f "$_RESTORE_DONE" ]; then
    if mkdir "$_RESTORE_LOCK" 2>/dev/null; then
        if [ ! -f "$_RESTORE_DONE" ]; then
            BOOT_WM=$("$SQLITE_BIN" /usr/data/fiio/db/sysconfig.db 'SELECT WORK_MODE FROM SYSCONFIG WHERE ID=1;' 2>/dev/null)
            AUDIO_MODE=""
            [ -f /usr/data/fiio/audio_mode ] && AUDIO_MODE=$(cat /usr/data/fiio/audio_mode 2>/dev/null | tr -d '\r\n')
            [ -z "$AUDIO_MODE" ] && [ -f /tmp/audio_mode ] && AUDIO_MODE=$(cat /tmp/audio_mode 2>/dev/null | tr -d '\r\n')

            case "$BOOT_WM" in
                8|9|11)
                    if [ "$AUDIO_MODE" = "naa" ] || [ "$BOOT_WM" = "8" ]; then
                        NAA_SCRIPT=""
                        [ -x /usr/data/fiio/scripts/fiio-naa-backend.sh ] && NAA_SCRIPT="/usr/data/fiio/scripts/fiio-naa-backend.sh"
                        [ -z "$NAA_SCRIPT" ] && [ -x /usr/local/bin/fiio-naa-backend.sh ] && NAA_SCRIPT="/usr/local/bin/fiio-naa-backend.sh"
                        if [ -n "$NAA_SCRIPT" ] && [ -x /usr/data/bin/naa-sr11d ]; then
                            echo "Restoring saved NAA work mode on boot..."
                            "$NAA_SCRIPT" start >/dev/null 2>&1 || true
                        else
                            echo "[BOOT-RECOVERY] $(date) - NAA engine missing or corrupt on boot, falling back to Local USB mode" >> /usr/data/fiio/log/boot_recovery.log 2>/dev/null || true
                            rm -f /usr/data/fiio/audio_mode /tmp/audio_mode 2>/dev/null || true
                            "$SQLITE_BIN" /usr/data/fiio/db/sysconfig.db 'UPDATE SYSCONFIG SET WORK_MODE=1 WHERE ID=1;' 2>/dev/null || true
                        fi
                    elif [ "$AUDIO_MODE" = "squeezelite" ] || [ "$BOOT_WM" = "9" ]; then
                        SQ_SCRIPT=""
                        [ -x /usr/data/fiio/scripts/fiio-squeezelite-backend.sh ] && SQ_SCRIPT="/usr/data/fiio/scripts/fiio-squeezelite-backend.sh"
                        [ -z "$SQ_SCRIPT" ] && [ -x /usr/local/bin/fiio-squeezelite-backend.sh ] && SQ_SCRIPT="/usr/local/bin/fiio-squeezelite-backend.sh"
                        if [ -n "$SQ_SCRIPT" ]; then
                            echo "Restoring saved Squeezelite work mode on boot..."
                            "$SQ_SCRIPT" start >/dev/null 2>&1 || true
                        else
                            echo "[BOOT-RECOVERY] $(date) - squeezelite backend script missing, keeping saved mode anyway" >> /usr/data/fiio/log/boot_recovery.log 2>/dev/null || true
                        fi
                    elif [ "$BOOT_WM" = "11" ]; then
                        echo "WORK_MODE 11 without audio_mode on boot: staying in stock MIX mode"
                    fi
                    ;;
            esac
            touch "$_RESTORE_DONE" 2>/dev/null || true
        fi
        rmdir "$_RESTORE_LOCK" 2>/dev/null || true
    fi
fi

exit 0
