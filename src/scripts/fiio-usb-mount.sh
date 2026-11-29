#!/bin/sh
# =============================================================================
# Busybox applet PATH fallback: FiiO SR11 ships no pkill/pgrep symlinks in PATH.
if ! command -v pgrep >/dev/null 2>&1; then
    pgrep() { /bin/busybox-mod pgrep "$@"; }
fi
if ! command -v pkill >/dev/null 2>&1; then
    pkill() { /bin/busybox-mod pkill "$@"; }
fi
# FIIO SR11 ZENSTREAM - INTELLIGENT MULTI-USB AUTO-MOUNT & LIBRARY SYNC
# Architecture: USB-Centric Database with NAND Flash Protection & Multi-Drive
# =============================================================================
ACTION="${1:-add}"
DEV="${2:-sda1}"

[ -z "$DEV" ] && DEV="sda1"
DEVPATH="${DEVPATH:-/dev/$DEV}"
MEDIA_DIR="${MEDIA_DIR:-/media/MUSIK}"
MPD_MUSIC_USB="${MPD_MUSIC_USB:-/var/lib/mpd/music/USB}"
LAST_UUID_FILE="${LAST_UUID_FILE:-/usr/data/fiio/.current_usb_uuid}"
LEGACY_DB="${LEGACY_DB:-/usr/data/fiio/db/song.db}"
PROCMOUNTS="${PROCMOUNTS:-/proc/mounts}"

case "$ACTION" in
    add)
        [ ! -b "$DEVPATH" ] && [ ! -f "$DEVPATH" ] && exit 0
        mkdir -p "$MEDIA_DIR"
        mkdir -p "$MPD_MUSIC_USB"
        
        # 1. Mount physical drive
        if ! grep -F -qs "$MEDIA_DIR" "$PROCMOUNTS"; then
            FSTYPE=$(blkid -o value -s TYPE "$DEVPATH" 2>/dev/null || true)
            case "$FSTYPE" in
                *"TYPE="*) FSTYPE=$(echo "$FSTYPE" | sed -n 's/.*TYPE="\([^"]*\)".*/\1/p' | head -n 1) ;;
                *" "*|*":"*|*"="*) FSTYPE="" ;;
            esac
            if [ -n "$FSTYPE" ] && [ "$FSTYPE" != "exfat" ]; then
                mount -t "$FSTYPE" -o noatime,nodiratime,errors=continue "$DEVPATH" "$MEDIA_DIR" 2>/dev/null || mount "$DEVPATH" "$MEDIA_DIR" 2>/dev/null
            else
                mount -o noatime "$DEVPATH" "$MEDIA_DIR" 2>/dev/null || mount "$DEVPATH" "$MEDIA_DIR" 2>/dev/null
            fi
        fi
        
        # Verify mount succeeded before proceeding
        if ! grep -F -qs "$MEDIA_DIR" "$PROCMOUNTS"; then
            echo "[ERROR] Failed to mount $DEVPATH at $MEDIA_DIR" >&2
            exit 1
        fi

        # 2. Ensure bind mount for MPD
        if ! grep -F -qs "$MPD_MUSIC_USB" "$PROCMOUNTS"; then
            mount --bind "$MEDIA_DIR" "$MPD_MUSIC_USB" 2>/dev/null || true
        fi

        # 2b. Audiophile I/O Elevator & Read-Ahead Optimization (Zero Disk Jitter)
        BASE_BLOCK=$(echo "$DEV" | sed -E 's/p[0-9]+$//; s/[0-9]+$//')
        if [ -n "$BASE_BLOCK" ] && [ -d "/sys/block/$BASE_BLOCK" ]; then
            if [ -f "/sys/block/$BASE_BLOCK/queue/scheduler" ]; then
                for sched in deadline noop mq-deadline none; do
                    if grep -q "$sched" "/sys/block/$BASE_BLOCK/queue/scheduler" 2>/dev/null; then
                        echo "$sched" > "/sys/block/$BASE_BLOCK/queue/scheduler" 2>/dev/null || true
                        break
                    fi
                done
            fi
            if [ -f "/sys/block/$BASE_BLOCK/queue/read_ahead_kb" ]; then
                echo 512 > "/sys/block/$BASE_BLOCK/queue/read_ahead_kb" 2>/dev/null || true
            fi
        fi
        
        # 3. Ensure symlinks for legacy paths
        ln -snf "$MEDIA_DIR" /tmp/udisk1 2>/dev/null || true
        ln -snf "$MEDIA_DIR" /tmp/udisk0 2>/dev/null || true
        
        # 4. One-time Migration: If internal legacy DB exists on flash but USB has none, migrate to USB (WAL-safe)
        mkdir -p "$MEDIA_DIR/.fiio/db" 2>/dev/null || true
        [ ! -f "$LEGACY_DB" ] && [ -f "/usr/data/fiio/song.db" ] && LEGACY_DB="/usr/data/fiio/song.db"
        if [ ! -f "$MEDIA_DIR/.fiio/db/song.db" ] && [ -f "$LEGACY_DB" ] && [ ! -L "$LEGACY_DB" ]; then
            echo "[MIGRATE] Migrating legacy internal DB to USB storage (WAL-safe)..."
            MIG_OK=0
            PY_BIN=""
            for cand in python3 python; do
                if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import sqlite3" >/dev/null 2>&1; then
                    PY_BIN=$(command -v "$cand")
                    break
                fi
            done
            if [ -n "$PY_BIN" ]; then
                "$PY_BIN" -c "
import sqlite3, sys
src_p, dst_p = sys.argv[1], sys.argv[2]
s = sqlite3.connect(src_p, timeout=10.0)
try: s.execute('PRAGMA wal_checkpoint(TRUNCATE);')
except: pass
d = sqlite3.connect(dst_p)
with d: s.backup(d)
d.close(); s.close()
" "$LEGACY_DB" "$MEDIA_DIR/.fiio/db/song.db" 2>/dev/null && MIG_OK=1
            fi
            
            if [ "$MIG_OK" -eq 0 ] && command -v sqlite3 >/dev/null 2>&1; then
                sqlite3 "$LEGACY_DB" "PRAGMA wal_checkpoint(TRUNCATE);" 2>/dev/null || true
                sqlite3 "$LEGACY_DB" ".backup '$MEDIA_DIR/.fiio/db/song.db'" 2>/dev/null && MIG_OK=1
            fi
            
            if [ "$MIG_OK" -eq 0 ]; then
                cp -p "$LEGACY_DB" "$MEDIA_DIR/.fiio/db/song.db" 2>/dev/null && MIG_OK=1
            fi
            
            if [ -f "$MEDIA_DIR/.fiio/db/song.db" ]; then
                CHK=$(sqlite3 "$MEDIA_DIR/.fiio/db/song.db" "PRAGMA quick_check;" 2>/dev/null || echo "error")
                SRC_CNT=$(sqlite3 "$LEGACY_DB" "SELECT count(*) FROM SONG;" 2>/dev/null || echo "0")
                DST_CNT=$(sqlite3 "$MEDIA_DIR/.fiio/db/song.db" "SELECT count(*) FROM SONG;" 2>/dev/null || echo "-1")
                if [ "$CHK" = "ok" ] && [ "$DST_CNT" -ge "$SRC_CNT" ] && [ "$DST_CNT" -ge 0 ]; then
                    rm -f "$LEGACY_DB" "$LEGACY_DB-wal" "$LEGACY_DB-shm" 2>/dev/null || true
                    rm -f /usr/data/fiio/song.db* 2>/dev/null || true
                    echo "[MIGRATE] Migration successful ($DST_CNT tracks). Removed internal DB to free NAND flash."
                else
                    echo "[MIGRATE WARN] Migration verification failed ($CHK, src:$SRC_CNT, dst:$DST_CNT). Retaining internal DB."
                fi
            fi
        fi

        # 5. Locate active database on USB drive
        USB_DB=""
        for cand in "$MEDIA_DIR/.fiio/db/song.db" "$MEDIA_DIR/.fiio/song.db" "$MEDIA_DIR/.zenstream/song.db" "$MEDIA_DIR/song.db"; do
            if [ -f "$cand" ]; then
                USB_DB="$cand"
                break
            fi
        done

        # 6. Multi-Drive & Health Gate: Instant Load if drive has healthy database
        DEV_UUID=$(blkid -s UUID -o value "$DEVPATH" 2>/dev/null || true)
        case "$DEV_UUID" in
            *"UUID="*) DEV_UUID=$(echo "$DEV_UUID" | sed -n 's/.*UUID="\([^"]*\)".*/\1/p' | head -n 1) ;;
        esac
        [ -z "$DEV_UUID" ] && DEV_UUID=$(blkid -s PARTUUID -o value "$DEVPATH" 2>/dev/null || true)
        [ -z "$DEV_UUID" ] && DEV_UUID="UNKNOWN"
        LAST_UUID=$(cat "$LAST_UUID_FILE" 2>/dev/null || echo "")

        NEED_INDEX=1
        if [ -n "$USB_DB" ] && [ -f "$USB_DB" ]; then
            # Verify DB integrity and song count
            DB_HEALTH=$(sqlite3 "$USB_DB" "PRAGMA quick_check;" 2>/dev/null || echo "corrupt")
            DB_SONGS=$(sqlite3 "$USB_DB" "SELECT count(*) FROM SONG;" 2>/dev/null || echo "0")
            
            # UUID Provenance Check
            DB_UUID=""
            if command -v sqlite3 >/dev/null 2>&1; then
                DB_UUID=$(sqlite3 "$USB_DB" "SELECT VALUE FROM LIBRARY_META WHERE KEY='source_uuid';" 2>/dev/null || echo "")
            fi
            
            UUID_MATCH=1
            if [ -n "$DEV_UUID" ] && [ "$DEV_UUID" != "UNKNOWN" ] && [ -n "$DB_UUID" ]; then
                if [ "$DEV_UUID" != "$DB_UUID" ]; then
                    UUID_MATCH=0
                    echo "[USB WARN] Per-drive DB UUID ($DB_UUID) does not match device UUID ($DEV_UUID). Reindexing required."
                fi
            fi

            if [ "$DB_HEALTH" = "ok" ] && [ "$DB_SONGS" -gt 0 ] && [ "$UUID_MATCH" -eq 1 ]; then
                # Healthy AND tag-aware database: instant load. A DB from the
                # older folder-based indexer (no tag_ver) is upgraded once so
                # albums/artists come from real embedded tags.
                DB_TAGVER=$(sqlite3 "$USB_DB" "SELECT VALUE FROM LIBRARY_META WHERE KEY='tag_ver';" 2>/dev/null)
                if [ "$DB_TAGVER" = "2" ]; then
                    NEED_INDEX=0
                else
                    echo "[USB] Library predates the tag-aware indexer — one-time tag upgrade."
                fi
                # Never link /usr/data/fiio/db/song.db to USB (dangling link crash-loops mq_ui at boot)
                [ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db 2>/dev/null || true
                echo "[USB] Healthy per-drive library detected ($DB_SONGS tracks). Instant load active!"
            elif [ "$UUID_MATCH" -eq 1 ]; then
                echo "[USB WARN] Per-drive DB found but failed health gate ($DB_HEALTH, $DB_SONGS tracks). Reindexing required."
            fi
        fi

        if [ -n "$DEV_UUID" ] && [ "$DEV_UUID" != "UNKNOWN" ]; then
            mkdir -p "$(dirname "$LAST_UUID_FILE")" 2>/dev/null || true
            echo "$DEV_UUID" > "$LAST_UUID_FILE"
        fi

        # 7. Trigger indexer only if required
        if [ "$NEED_INDEX" -eq 1 ]; then
            if [ -z "$INDEXER_BIN" ] || [ ! -e "$INDEXER_BIN" ]; then
                # The SR11 firmware ships NO python — the .py indexer never
                # runs there. Prefer the pure-shell indexer on-device; keep
                # the python one for hosts that have the interpreter.
                if ! command -v python3 >/dev/null 2>&1 && ! command -v python >/dev/null 2>&1; then
                    if [ -e "/usr/local/bin/fiio-music-indexer.sh" ]; then
                        INDEXER_BIN="/usr/local/bin/fiio-music-indexer.sh"
                    elif [ -e "/usr/data/fiio/scripts/fiio-music-indexer.sh" ]; then
                        INDEXER_BIN="/usr/data/fiio/scripts/fiio-music-indexer.sh"
                    fi
                fi
                if [ -z "$INDEXER_BIN" ] || [ ! -e "$INDEXER_BIN" ]; then
                    if [ -e "/usr/local/bin/fiio-music-indexer.py" ]; then
                        INDEXER_BIN="/usr/local/bin/fiio-music-indexer.py"
                    elif [ -e "/usr/data/fiio/scripts/fiio-music-indexer.py" ]; then
                        INDEXER_BIN="/usr/data/fiio/scripts/fiio-music-indexer.py"
                    elif command -v fiio-music-indexer.py >/dev/null 2>&1; then
                        INDEXER_BIN=$(command -v fiio-music-indexer.py)
                    else
                        INDEXER_BIN=""
                    fi
                fi
            fi
            if [ -n "$INDEXER_BIN" ]; then
                case "$INDEXER_BIN" in
                    *.sh)
                        # Pure-shell indexer: no interpreter needed on-device
                        nohup sh "$INDEXER_BIN" "$MEDIA_DIR" > /tmp/indexer.log 2>&1 &
                        ;;
                    *)
                        PY_CMD="python3"
                        if ! "$PY_CMD" --version >/dev/null 2>&1; then
                            if python --version >/dev/null 2>&1; then
                                PY_CMD="python"
                            fi
                        fi
                        nohup "$PY_CMD" "$INDEXER_BIN" --clean > /tmp/indexer.log 2>&1 &
                        ;;
                esac
            fi
        fi
        
        # 8. Update MPD in background
        mpc update USB >/dev/null 2>&1 &
        ;;
    remove)
        # Safe Eject Protocol: Stop indexer (both .py and .sh) -> Checkpoint WAL -> Sync -> Unmount
        pkill -f "fiio-music-indexer" 2>/dev/null || true
        killall -q zs_tags 2>/dev/null || true
        
        # Flush SQLite WAL journal to database file on USB
        for db in "$MEDIA_DIR/.fiio/db/song.db" "$MEDIA_DIR/.fiio/song.db" "$MEDIA_DIR/song.db"; do
            if [ -f "$db" ]; then
                sqlite3 "$db" "PRAGMA wal_checkpoint(TRUNCATE);" 2>/dev/null || true
            fi
        done
        sync
        
        # Unlink USB database symlink and wipe transient memory/flash caches
        [ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db 2>/dev/null || true
        rm -f /usr/data/fiio/counts.cache /dev/shm/counts.cache /tmp/counts.cache 2>/dev/null || true
        rm -f /usr/data/fiio/collections.json /dev/shm/fiio_status_cache.json /tmp/fiio_status_cache.json 2>/dev/null || true
        rm -f /tmp/udisk0 /tmp/udisk1 2>/dev/null || true
        rm -f "${SHM_DIR:-/dev/shm}/fiio_usb_hooked_$(basename "$DEVPATH")" "/tmp/fiio_usb_hooked_$(basename "$DEVPATH")" 2>/dev/null || true
        
        # Attempt clean unmount, fall back to lazy unmount only if busy
        umount "$MPD_MUSIC_USB" 2>/dev/null || umount -l "$MPD_MUSIC_USB" 2>/dev/null || true
        umount "$MEDIA_DIR" 2>/dev/null || umount -l "$MEDIA_DIR" 2>/dev/null || true
        
        mpc update >/dev/null 2>&1 &
        ;;
esac
exit 0
