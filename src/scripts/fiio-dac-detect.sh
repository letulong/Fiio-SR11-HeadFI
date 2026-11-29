#!/bin/sh
# ==============================================================================
# FiiO SR11 - Dynamic USB DAC Detection and Canonical Identity Layer
#
# Generates and maintains the canonical DAC registry (/run/fiio/dac.json,
# /dev/shm/fiio/dac.json, or /tmp/fiio/dac.json).
#
# Commands:
#   fiio-dac-detect.sh scan    - Perform one-shot hardware scan & write registry
#   fiio-dac-detect.sh status  - Output current registry JSON (exit 0 if present)
#   fiio-dac-detect.sh daemon  - Lightweight background loop polling every 1-2s
# ==============================================================================

set -e

# Resolve canonical registry path with fallbacks
get_registry_path() {
    if [ -n "$DAC_REGISTRY_PATH" ]; then
        echo "$DAC_REGISTRY_PATH"
        return
    fi

    for candidate_dir in "/run/fiio" "/dev/shm/fiio" "/tmp/fiio"; do
        if [ -d "$candidate_dir" ] || mkdir -p "$candidate_dir" 2>/dev/null; then
            echo "$candidate_dir/dac.json"
            return
        fi
    done
    echo "/tmp/dac.json"
}

REGISTRY_FILE="$(get_registry_path)"
PROC_ASOUND="${PROC_ASOUND_DIR:-${PROC_ASOUND_PATH:-/proc/asound}}"
SYS_SOUND="${SYS_SOUND_DIR:-${SYS_SOUND_PATH:-/sys/class/sound}}"
SYS_USB="${SYS_USB_DIR:-${SYS_USB_PATH:-/sys/bus/usb/devices}}"

# Helper: trim leading and trailing whitespace
trim() {
    echo "$1" | sed 's/^[ \t]*//;s/[ \t]*$//'
}

# Helper: normalize DAC name, avoiding duplicate manufacturer prefixes
# e.g. Mfr="GUSTARD", Prod="GUSTARD X26 Pro" -> "GUSTARD X26 Pro"
# e.g. Mfr="GUSTARD", Prod="X26 Pro" -> "GUSTARD X26 Pro"
# e.g. Mfr="Topping", Prod="D90 III" -> "Topping D90 III"
normalize_display_name() {
    _mfr="$(trim "$1")"
    _prod="$(trim "$2")"
    _alsa_desc="$(trim "$3")"
    _alsa_id="$(trim "$4")"

    if [ -n "$_prod" ]; then
        if [ -n "$_mfr" ]; then
            # Case-insensitive prefix check using awk
            has_prefix=$(awk -v m="$_mfr" -v p="$_prod" 'BEGIN {
                lm = tolower(m);
                lp = tolower(p);
                if (index(lp, lm) == 1) print 1; else print 0;
            }')
            if [ "$has_prefix" = "1" ]; then
                echo "$_prod"
                return
            else
                echo "$_mfr $_prod"
                return
            fi
        else
            echo "$_prod"
            return
        fi
    fi

    if [ -n "$_mfr" ]; then
        echo "$_mfr USB Audio"
        return
    fi

    if [ -n "$_alsa_desc" ] && [ "$_alsa_desc" != "USB-Audio" ]; then
        echo "$_alsa_desc"
        return
    fi

    if [ -n "$_alsa_id" ]; then
        echo "$_alsa_id"
        return
    fi

    echo "USB Audio DAC"
}

# Scan hardware and return JSON string
scan_hardware() {
    NOW_S=$(date +%s 2>/dev/null || echo 0)

    # Check /proc/asound/cards existence
    CARDS_FILE="$PROC_ASOUND/cards"
    if [ ! -f "$CARDS_FILE" ]; then
        echo "{\"present\":false,\"display_name\":\"No USB DAC\",\"timestamp\":$NOW_S}"
        return
    fi

    CHOSEN_CARD=""
    CHOSEN_ALSA_ID=""
    CHOSEN_ALSA_DESC=""
    CHOSEN_STREAM0=""
    CHOSEN_SYSFS_CARD=""
    CHOSEN_USB_DIR=""

    # 1. Inspect all sound cards in /sys/class/sound or /proc/asound/cards
    seen_cards=""
    for card_dir in "$SYS_SOUND"/card[0-9]* "$PROC_ASOUND"/card[0-9]*; do
        [ -e "$card_dir" ] || continue
        c_name=$(basename "$card_dir")
        c_idx=$(echo "$c_name" | sed 's/[^0-9]//g')
        [ -n "$c_idx" ] || continue

        # Prevent scanning the same card index multiple times
        case " $seen_cards " in
            *" $c_idx "*) continue ;;
        esac
        seen_cards="$seen_cards $c_idx"

        # Verify if this card is a USB audio device
        is_usb=0
        sysfs_card="$SYS_SOUND/card$c_idx"
        usb_dir=""

        # Check sysfs tree under /sys/class/sound/cardX/device
        if [ -d "$sysfs_card/device" ]; then
            # Walk up to find USB device with idVendor
            curr_dir="$sysfs_card/device"
            for _step in 1 2 3 4; do
                if [ -f "$curr_dir/idVendor" ]; then
                    usb_dir="$curr_dir"
                    is_usb=1
                    break
                fi
                [ "$curr_dir" = "/" ] && break
                curr_dir="$(dirname "$curr_dir")"
            done
        fi

        # Fallback check: check /proc/asound/cards or cardX/stream0
        if [ "$is_usb" -eq 0 ]; then
            if [ -f "$PROC_ASOUND/card$c_idx/stream0" ]; then
                is_usb=1
            elif grep -E "^[[:space:]]*$c_idx[[:space:]]" "$CARDS_FILE" 2>/dev/null | grep -q "USB-Audio"; then
                is_usb=1
            fi
        fi

        if [ "$is_usb" -eq 1 ]; then
            CHOSEN_CARD="$c_idx"
            CHOSEN_SYSFS_CARD="$sysfs_card"
            [ -n "$usb_dir" ] && CHOSEN_USB_DIR="$usb_dir"

            # Read ALSA card ID
            if [ -f "$PROC_ASOUND/card$c_idx/id" ]; then
                CHOSEN_ALSA_ID=$(cat "$PROC_ASOUND/card$c_idx/id" 2>/dev/null | tr -d '\r\n ')
            fi

            # If ALSA ID not from file, parse from /proc/asound/cards [ID]
            if [ -z "$CHOSEN_ALSA_ID" ]; then
                CHOSEN_ALSA_ID=$(grep -E "^[[:space:]]*$c_idx[[:space:]]" "$CARDS_FILE" 2>/dev/null | sed -E 's/^[[:space:]]*[0-9]+[[:space:]]*\[([^]]+)\].*/\1/' | tr -d '\r\n ')
            fi

            # Read ALSA description from /proc/asound/cards
            card_line=$(grep -E "^[[:space:]]*$c_idx[[:space:]]" "$CARDS_FILE" 2>/dev/null || true)
            if echo "$card_line" | grep -q "USB-Audio - "; then
                CHOSEN_ALSA_DESC=$(echo "$card_line" | sed 's/.*USB-Audio - //;s/^[ \t]*//' | tr -d '\r\n')
            else
                CHOSEN_ALSA_DESC=$(echo "$card_line" | sed -E 's/^[[:space:]]*[0-9]+[[:space:]]*\[[^]]+\]:[[:space:]]*//' | tr -d '\r\n')
            fi

            if [ -f "$PROC_ASOUND/card$c_idx/stream0" ]; then
                CHOSEN_STREAM0="$PROC_ASOUND/card$c_idx/stream0"
            else
                CHOSEN_STREAM0="/proc/asound/card$c_idx/stream0"
            fi

            break
        fi
    done

    # If no USB card found from directory scan, check /proc/asound/cards directly as fallback
    if [ -z "$CHOSEN_CARD" ] && [ -f "$CARDS_FILE" ]; then
        usb_line=$(grep -m 1 "USB-Audio" "$CARDS_FILE" 2>/dev/null || true)
        if [ -n "$usb_line" ]; then
            c_idx=$(echo "$usb_line" | awk '{print $1}' | sed 's/[^0-9]//g')
            if [ -n "$c_idx" ]; then
                CHOSEN_CARD="$c_idx"
                CHOSEN_ALSA_ID=$(echo "$usb_line" | sed -E 's/^[[:space:]]*[0-9]+[[:space:]]*\[([^]]+)\].*/\1/' | tr -d '\r\n ')
                CHOSEN_ALSA_DESC=$(echo "$usb_line" | sed 's/.*USB-Audio - //;s/^[ \t]*//' | tr -d '\r\n')
                CHOSEN_STREAM0="$PROC_ASOUND/card$c_idx/stream0"
            fi
        fi
    fi

    # If still no USB card detected: report present=false
    if [ -z "$CHOSEN_CARD" ]; then
        echo "{\"present\":false,\"display_name\":\"No USB DAC\",\"timestamp\":$NOW_S}"
        return
    fi

    # Read USB descriptors from sysfs if available
    VID=""
    PID=""
    MFR=""
    PROD=""
    SERIAL=""
    USB_PATH=""

    if [ -n "$CHOSEN_USB_DIR" ] && [ -d "$CHOSEN_USB_DIR" ]; then
        [ -f "$CHOSEN_USB_DIR/idVendor" ] && VID=$(cat "$CHOSEN_USB_DIR/idVendor" 2>/dev/null | tr -d '\r\n ')
        [ -f "$CHOSEN_USB_DIR/idProduct" ] && PID=$(cat "$CHOSEN_USB_DIR/idProduct" 2>/dev/null | tr -d '\r\n ')
        [ -f "$CHOSEN_USB_DIR/manufacturer" ] && MFR=$(cat "$CHOSEN_USB_DIR/manufacturer" 2>/dev/null | tr -d '\r\n' | sed 's/^[ \t]*//;s/[ \t]*$//')
        [ -f "$CHOSEN_USB_DIR/product" ] && PROD=$(cat "$CHOSEN_USB_DIR/product" 2>/dev/null | tr -d '\r\n' | sed 's/^[ \t]*//;s/[ \t]*$//')
        [ -f "$CHOSEN_USB_DIR/serial" ] && SERIAL=$(cat "$CHOSEN_USB_DIR/serial" 2>/dev/null | tr -d '\r\n' | sed 's/^[ \t]*//;s/[ \t]*$//')

        if [ -f "$CHOSEN_USB_DIR/devpath" ]; then
            USB_PATH=$(cat "$CHOSEN_USB_DIR/devpath" 2>/dev/null | tr -d '\r\n ')
        fi
        if [ -z "$USB_PATH" ] || [ "$USB_PATH" = "device" ]; then
            _bn=$(basename "$CHOSEN_USB_DIR")
            if [ "$_bn" != "device" ]; then
                USB_PATH="$_bn"
            else
                _pbn=$(basename "$(dirname "$CHOSEN_USB_DIR")")
                if [ -n "$_pbn" ] && [ "$_pbn" != "/" ] && [ "$_pbn" != "." ]; then
                    USB_PATH="$_pbn"
                else
                    USB_PATH="1-1.2"
                fi
            fi
        fi
    else
        # Try finding USB device matching USB audio card in SYS_USB
        for udev in "$SYS_USB"/*; do
            [ -f "$udev/idVendor" ] || continue
            u_prod=$(cat "$udev/product" 2>/dev/null | tr -d '\r\n' | sed 's/^[ \t]*//;s/[ \t]*$//' || true)
            if [ -n "$u_prod" ] && [ -n "$CHOSEN_ALSA_DESC" ]; then
                if echo "$CHOSEN_ALSA_DESC" | grep -q "$u_prod" 2>/dev/null; then
                    VID=$(cat "$udev/idVendor" 2>/dev/null | tr -d '\r\n ')
                    PID=$(cat "$udev/idProduct" 2>/dev/null | tr -d '\r\n ')
                    MFR=$(cat "$udev/manufacturer" 2>/dev/null | tr -d '\r\n' | sed 's/^[ \t]*//;s/[ \t]*$//')
                    PROD="$u_prod"
                    [ -f "$udev/serial" ] && SERIAL=$(cat "$udev/serial" 2>/dev/null | tr -d '\r\n' | sed 's/^[ \t]*//;s/[ \t]*$//')
                    USB_PATH=$(basename "$udev")
                    break
                fi
            fi
        done
    fi

    # Determine symbolic ALSA device name: prefer hw:CARD=<alsa_id>,DEV=0
    ALSA_DEV=""
    if [ -n "$CHOSEN_ALSA_ID" ]; then
        ALSA_DEV="hw:CARD=${CHOSEN_ALSA_ID},DEV=0"
    else
        ALSA_DEV="hw:${CHOSEN_CARD},0"
    fi

    # Determine truthful human-readable display name
    DISPLAY_NAME=$(normalize_display_name "$MFR" "$PROD" "$CHOSEN_ALSA_DESC" "$CHOSEN_ALSA_ID")

    # JSON escaping helper
    escape_json() {
        echo "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'
    }

    ESC_ALSA_ID=$(escape_json "$CHOSEN_ALSA_ID")
    ESC_ALSA_DEV=$(escape_json "$ALSA_DEV")
    ESC_MFR=$(escape_json "$MFR")
    ESC_PROD=$(escape_json "$PROD")
    ESC_DISP=$(escape_json "$DISPLAY_NAME")
    ESC_VID=$(escape_json "$VID")
    ESC_PID=$(escape_json "$PID")
    ESC_SER=$(escape_json "$SERIAL")
    ESC_UPATH=$(escape_json "$USB_PATH")
    ESC_S0=$(escape_json "$CHOSEN_STREAM0")

    cat <<EOF
{
  "present": true,
  "card_index": $CHOSEN_CARD,
  "alsa_id": "$ESC_ALSA_ID",
  "alsa_device": "$ESC_ALSA_DEV",
  "manufacturer": "$ESC_MFR",
  "product": "$ESC_PROD",
  "display_name": "$ESC_DISP",
  "vid": "$ESC_VID",
  "pid": "$ESC_PID",
  "serial": "$ESC_SER",
  "usb_path": "$ESC_UPATH",
  "stream0": "$ESC_S0",
  "timestamp": $NOW_S
}
EOF
}

# Perform atomic write of registry file: write to tmp file then rename
write_registry_atomically() {
    json_data="$1"
    target_file="$2"
    target_dir="$(dirname "$target_file")"

    mkdir -p "$target_dir" 2>/dev/null || true
    tmp_file="${target_file}.tmp.$$.$RANDOM"

    printf "%s\n" "$json_data" > "$tmp_file"
    mv -f "$tmp_file" "$target_file"
}

# Subcommand: scan
cmd_scan() {
    output_json=$(scan_hardware)
    write_registry_atomically "$output_json" "$REGISTRY_FILE"
    printf "%s\n" "$output_json"
}

# Subcommand: status
cmd_status() {
    if [ ! -f "$REGISTRY_FILE" ]; then
        cmd_scan
        return
    fi
    cat "$REGISTRY_FILE"
    if grep -q '"present":[[:space:]]*true' "$REGISTRY_FILE" 2>/dev/null; then
        return 0
    else
        return 1
    fi
}

# Subcommand: daemon
cmd_daemon() {
    echo "[fiio-dac-detect] Daemon started (registry: $REGISTRY_FILE, interval: 2s)"
    prev_sig=""
    while true; do
        output_json=$(scan_hardware)
        curr_sig=$(echo "$output_json" | grep -E '"present"|"card_index"|"display_name"|"vid"|"pid"')
        if [ "$curr_sig" != "$prev_sig" ] || [ ! -f "$REGISTRY_FILE" ]; then
            write_registry_atomically "$output_json" "$REGISTRY_FILE"
            prev_sig="$curr_sig"
            disp=$(echo "$output_json" | grep -o '"display_name"[[:space:]]*:[[:space:]]*"[^"]*"' | head -n1 | cut -d'"' -f4)
            echo "[fiio-dac-detect] DAC state updated: $disp"
        fi
        sleep 2
    done
}

ACTION="${1:-scan}"
case "$ACTION" in
    scan)
        cmd_scan
        ;;
    status)
        cmd_status
        ;;
    daemon)
        cmd_daemon
        ;;
    *)
        echo "Usage: $0 {scan|status|daemon}" >&2
        exit 1
        ;;
esac
