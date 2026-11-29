#!/bin/sh
# =============================================================================
# FIIO SR11 ZENSTREAM - RAM MEMORY PLAYBACK & DISK SPIN-DOWN ENGINE
# Preloads audio tracks into RAM shared memory (/dev/shm) and spins down USB HDD
# =============================================================================

CACHE_DIR="/dev/shm/fiio_ram_cache"
mkdir -p "$CACHE_DIR" 2>/dev/null
chmod 755 "$CACHE_DIR" 2>/dev/null

TRACK_PATH="$1"
SPIN_DOWN="$2"

if [ -z "$TRACK_PATH" ] || [ ! -f "$TRACK_PATH" ]; then
    echo '{"status": "error", "message": "File not found"}'
    exit 1
fi

FILE_SIZE=$(stat -c%s "$TRACK_PATH" 2>/dev/null || echo 0)
SHM_FREE_KB=$(df -k /dev/shm | tail -1 | awk '{print $4}')
SHM_FREE_BYTES=$((SHM_FREE_KB * 1024))

# Dynamic RAM Cache Limit from Platform Profile (SR11 Low-RAM Safety)
SCRIPT_DIR=$(dirname "$0" 2>/dev/null || echo ".")
if [ -f "$SCRIPT_DIR/fiio-platform.sh" ]; then
    . "$SCRIPT_DIR/fiio-platform.sh" >/dev/null 2>&1 || true
elif [ -f "/usr/local/bin/fiio-platform.sh" ]; then
    . "/usr/local/bin/fiio-platform.sh" >/dev/null 2>&1 || true
fi

MAX_CACHE_MB="${MAX_RAM_CACHE_MB:-16}"
MAX_CACHE_BYTES=$((MAX_CACHE_MB * 1024 * 1024))
MIN_FREE_RESERVE=$((8 * 1024 * 1024)) # Keep at least 8MB free in /dev/shm for OS

# Safe RAM cache space check
if [ "$FILE_SIZE" -gt "$MAX_CACHE_BYTES" ] || [ "$FILE_SIZE" -gt $((SHM_FREE_BYTES - MIN_FREE_RESERVE)) ]; then
    echo '{"status": "skipped", "message": "Track exceeds available RAM cache space"}'
    exit 0
fi

BASENAME=$(basename "$TRACK_PATH")
TRK_HASH=$(echo -n "$TRACK_PATH" | md5sum 2>/dev/null | cut -d' ' -f1 | head -c 8)
[ -z "$TRK_HASH" ] && TRK_HASH="00000000"
DEST="$CACHE_DIR/${TRK_HASH}_$BASENAME"

# Clean old cache tracks to keep RAM footprint strictly bounded
rm -f "$CACHE_DIR"/* 2>/dev/null

# Copy file into RAM tmpfs
cp -f "$TRACK_PATH" "$DEST" 2>/dev/null
chmod 644 "$DEST" 2>/dev/null

# Spin down mechanical USB HDD if requested
if [ "$SPIN_DOWN" = "true" ] || [ "$SPIN_DOWN" = "1" ]; then
    USB_DEV=$(grep -m 1 '/media/MUSIK' /proc/mounts 2>/dev/null | awk '{print $1}')
    [ -z "$USB_DEV" ] && USB_DEV=$(grep -m 1 'udisk' /proc/mounts 2>/dev/null | awk '{print $1}')
    if [ -n "$USB_DEV" ]; then
        PARENT=$(basename "$USB_DEV" | sed -E 's/p[0-9]+$//; s/[0-9]+$//')
        DEV_NODE="/dev/$PARENT"
        if [ -b "$DEV_NODE" ]; then
            sync
            /usr/sbin/hdparm -y "$DEV_NODE" >/dev/null 2>&1 || true
        fi
    fi
fi

echo "{\"status\": \"ok\", \"cached_path\": \"$DEST\", \"size\": $FILE_SIZE}"
exit 0
