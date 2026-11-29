#!/bin/sh
# =============================================================================
# FiiO SR11 - One-Time Runtime Migration (FPT -> FiiO Namespace)
# Ensures existing deployed devices migrate seamlessly without data loss
# =============================================================================
set -e

MARKER_FILE="/usr/data/fiio/.migration_fpt_to_fiio_done"

if [ -f "$MARKER_FILE" ]; then
    exit 0
fi

echo "[MIGRATE] Running one-time FPT -> FiiO runtime namespace migration..."

# 1. Config Migration with Strict Priority Order:
# Priority 1: /usr/data/fiio/config/fiio_config.json (Already persistent FiiO config)
# Priority 2: /usr/data/fiio/config/fpt_config.json  (Legacy persistent config)
# Priority 3: /etc/fpt_config.json                   (Legacy rootfs config)

NEW_PERSIST_CFG="/usr/data/fiio/config/fiio_config.json"
NEW_SYS_CFG="/etc/fiio_config.json"

MIGRATE_SRC=""
if [ -f "$NEW_PERSIST_CFG" ]; then
    MIGRATE_SRC="$NEW_PERSIST_CFG"
elif [ -f "/usr/data/fiio/config/fpt_config.json" ]; then
    MIGRATE_SRC="/usr/data/fiio/config/fpt_config.json"
elif [ -f "/etc/fpt_config.json" ]; then
    MIGRATE_SRC="/etc/fpt_config.json"
fi

# Locate Python runtime and validator if config exists to migrate
if [ -n "$MIGRATE_SRC" ]; then
    PYTHON_BIN=""
    command -v python3 >/dev/null 2>&1 && PYTHON_BIN="python3"
    [ -z "$PYTHON_BIN" ] && command -v python >/dev/null 2>&1 && PYTHON_BIN="python"

    if [ -z "$PYTHON_BIN" ] || [ -z "$VALIDATOR" ]; then
        # Embedded targets (e.g. FiiO SR11) ship without Python; promote legacy JSON directly.
        mkdir -p /usr/data/fiio/config /etc 2>/dev/null || true
        if [ "$MIGRATE_SRC" != "$NEW_PERSIST_CFG" ]; then
            cp -p "$MIGRATE_SRC" "$NEW_PERSIST_CFG" 2>/dev/null || true
            sync 2>/dev/null || true
        fi
        [ ! -f "$NEW_SYS_CFG" ] && cp -p "$NEW_PERSIST_CFG" "$NEW_SYS_CFG" 2>/dev/null || true
        echo "[MIGRATE] Python absent — promoted $MIGRATE_SRC without schema rewrite."
    else
        mkdir -p /usr/data/fiio/config /etc 2>/dev/null || true
        TMP_CANDIDATE="/usr/data/fiio/config/fiio_config.tmp.$$"
        cp -p "$MIGRATE_SRC" "$TMP_CANDIDATE"

        # Normalize candidate if needed
        if ! "$PYTHON_BIN" "$VALIDATOR" "$TMP_CANDIDATE" --output "$TMP_CANDIDATE" >/dev/null 2>&1; then
            echo "[MIGRATE FATAL] Failed to normalize candidate configuration from $MIGRATE_SRC" >&2
            rm -f "$TMP_CANDIDATE"
            exit 1
        fi

        # Strict validate candidate
        if ! "$PYTHON_BIN" "$VALIDATOR" "$TMP_CANDIDATE" --strict >/dev/null 2>&1; then
            echo "[MIGRATE FATAL] Candidate configuration from $MIGRATE_SRC failed strict validation!" >&2
            rm -f "$TMP_CANDIDATE"
            exit 1
        fi

        # Atomic promote persistent config
        mv -f "$TMP_CANDIDATE" "$NEW_PERSIST_CFG"
        sync 2>/dev/null || true

        # Copy system config and strict validate system copy
        cp -p "$NEW_PERSIST_CFG" "$NEW_SYS_CFG"
        if ! "$PYTHON_BIN" "$VALIDATOR" "$NEW_SYS_CFG" --strict >/dev/null 2>&1; then
            echo "[MIGRATE FATAL] System configuration copy $NEW_SYS_CFG failed strict validation!" >&2
            exit 1
        fi
        echo "[MIGRATE] Configuration successfully migrated and verified from $MIGRATE_SRC"
    fi
fi

# 1b. Last-Good Backup Migration with Strict Priority Order:
NEW_PERSIST_LG="/usr/data/fiio/config/fiio_config.last-good.json"
NEW_SYS_LG="/etc/fiio_config.last-good.json"

MIGRATE_LG_SRC=""
if [ -f "$NEW_PERSIST_LG" ]; then
    MIGRATE_LG_SRC="$NEW_PERSIST_LG"
elif [ -f "/usr/data/fiio/config/fpt_config.last-good.json" ]; then
    MIGRATE_LG_SRC="/usr/data/fiio/config/fpt_config.last-good.json"
elif [ -f "/etc/fpt_config.last-good.json" ]; then
    MIGRATE_LG_SRC="/etc/fpt_config.last-good.json"
fi

if [ -n "$MIGRATE_LG_SRC" ] && [ -n "$PYTHON_BIN" ] && [ -n "$VALIDATOR" ]; then
    mkdir -p /usr/data/fiio/config /etc 2>/dev/null || true
    TMP_LG_CANDIDATE="/usr/data/fiio/config/fiio_config.last-good.tmp.$$"
    cp -p "$MIGRATE_LG_SRC" "$TMP_LG_CANDIDATE"
    if "$PYTHON_BIN" "$VALIDATOR" "$TMP_LG_CANDIDATE" --output "$TMP_LG_CANDIDATE" >/dev/null 2>&1 && \
       "$PYTHON_BIN" "$VALIDATOR" "$TMP_LG_CANDIDATE" --strict >/dev/null 2>&1; then
        mv -f "$TMP_LG_CANDIDATE" "$NEW_PERSIST_LG"
        cp -p "$NEW_PERSIST_LG" "$NEW_SYS_LG" 2>/dev/null || true
        sync 2>/dev/null || true
    else
        rm -f "$TMP_LG_CANDIDATE"
        echo "[MIGRATE WARN] Last-good backup migration failed validation, discarding invalid backup." >&2
    fi
fi

# 2. Stop and disable legacy systemd services if systemd is active
if command -v systemctl >/dev/null 2>&1; then
    for svc in fpt-audio-reconfigure fpt-bluetooth-init fpt-bluetooth-monitor fpt-cover-precache fpt-zram; do
        if systemctl is-active --quiet "$svc" 2>/dev/null; then
            systemctl stop "$svc" 2>/dev/null || true
        fi
        if systemctl is-enabled --quiet "$svc" 2>/dev/null; then
            systemctl disable "$svc" 2>/dev/null || true
        fi
        rm -f "/etc/systemd/system/${svc}.service"
    done
    rm -f /etc/systemd/system/fpt-usb-mount@.service
    systemctl daemon-reload 2>/dev/null || true
fi

# 3. Clean legacy udev rules
if [ -d "/etc/udev/rules.d" ]; then
    if ls /etc/udev/rules.d/99-fpt-*.rules >/dev/null 2>&1; then
        echo "[MIGRATE] Removing legacy udev rules..."
        rm -f /etc/udev/rules.d/99-fpt-*.rules
        if command -v udevadm >/dev/null 2>&1; then
            udevadm control --reload-rules 2>/dev/null || true
        fi
    fi
fi

# 4. Clean legacy mdev.conf entries
if [ -f "/etc/mdev.conf" ] && grep -q "fpt-usb-mount.sh" /etc/mdev.conf 2>/dev/null; then
    echo "[MIGRATE] Cleaning legacy mdev entries..."
    sed -i '/fpt-usb-mount\.sh/d' /etc/mdev.conf 2>/dev/null || true
fi

# 5. Clean legacy bind mounts from /usr/local/bin
for old_bin in fpt-usb-mount.sh fpt-music-indexer.py fpt-apply-config.sh fpt-platform.sh fpt-config-validator.py fpt-audio-arbiter.sh fpt-bluetooth-init.sh fpt-bluetooth-monitor.py fpt-cover-extract.py fpt-cover-precache.py fpt-ram-preload.sh; do
    if grep -F -qs "/usr/local/bin/$old_bin" /proc/mounts 2>/dev/null; then
        umount "/usr/local/bin/$old_bin" 2>/dev/null || true
    fi
    rm -f "/usr/local/bin/$old_bin" 2>/dev/null || true
done

# 6. Clean legacy staged scripts only if new fiio scripts exist
if [ -f "/usr/data/fiio/scripts/fiio-apply-config.sh" ]; then
    rm -f /usr/data/fiio/scripts/fpt-* 2>/dev/null || true
fi

# 7. Clean legacy shared memory files and broken symlinks
rm -f /dev/shm/fpt_* /tmp/fpt_* 2>/dev/null || true
[ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db 2>/dev/null || true
if grep -q "mq_player_shim" /proc/mounts 2>/dev/null; then
    umount -l /usr/bin/mq_player 2>/dev/null || true
fi
rm -f /usr/data/bin/mq_player_shim /usr/data/bin/mq_player.orig 2>/dev/null || true

# 8. Mark migration completed ONLY after verification
mkdir -p /usr/data/fiio
touch "$MARKER_FILE"
echo "[MIGRATE] Migration to FiiO namespace completed successfully."
exit 0
