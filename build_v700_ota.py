#!/usr/bin/env python3
"""
FiiO SR11 ZenStream — V700 Custom OTA Builder (reproducible, macOS-native)

Rebuilds a flashable custom firmware from the STOCK v630 OTA zip, injecting the
full ZenStream feature set that was previously only live-deployed:

  - Native HQPlayer NAA daemon  (naa-sr11d, md5 3f57efc6 - golden of record)
  - AirPlay 2 receiver          (shairport-sync 4.3.4 soft-float mipsel)
  - Vendor AirPlay neutralizer  (libnoavahi.so + mq_player_wrap + bind-mount)
  - Watchdog self-heal          (dbus/avahi/nqptp/shairport/NAA/USB/LCD)
  - Web UI + api.cgi + busybox-mod + avahi services + zs_tags + audiophile tuning

Architecture notes (see audit):
  /usr/data is a persistent UBI partition mounted OVER the squashfs and only
  seeded on first boot by S98FIIO.  A fresh flash must therefore seed /usr/data
  from the read-only squashfs.  This build bakes a seed source under
  /usr/project/zenstream/ plus a /usr/project/zenstream-seed.sh that fills the
  gaps idempotently (never clobbers a live-deployed newer file).

Usage:
    python3 build_v700_ota.py [--base-zip /path/to/SR11_update_*.zip] [--version 700]

Output:
    FiiO_SR11_ZenStream_V700_Custom_OTA.zip
"""

import sys
import struct
import shutil
import hashlib
import tempfile
import subprocess
import argparse
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
TOOLS_DIR = REPO_ROOT / "tools"
SRC = REPO_ROOT / "src"

# Canonical component sources (all verified against the on-device golden state
# where a golden md5 was recorded).
SCRIPTS_DIR = SRC / "scripts"
WWW_DIR = SRC / "www"
FIOCFG = SRC / "etc" / "fiio_config.json"
AVAHI_SERVICES = SRC / "etc" / "avahi" / "services"

# Golden NAA daemon of record: 3f57efc6 (2026-11-29, rebuilt with zig 0.13.0
# after C concurrency/bounds/overflow fixes; was 0430dcef batch-2g, 7297d475
# batch-2b, ee9ce9f2 batch-1, a3a54d8e pre-batch).
# Provenance: merged source WITHOUT pacing (no -DZS_FLOW_PACING) + 8MB ring +
# ETIMEDOUT fix + aplay buffer 100ms/20ms. A clean checkout always seeds the
# image from tools/naa-sr11d-golden and never from a stale/host-built binary.
NAA_BIN = TOOLS_DIR / "naa-sr11d-golden"                       # b9526e5e golden (md5-pinned)
NAA_BIN_MD5 = "2e964d649531adfef7541ef2c431c182"
SQUEEZELITE_BIN = SRC / "squeezelite" / "squeezelite-mipsel"   # 24b8881c static mipsel (FLAC/PCM/DSD)
SQUEEZELITE_BIN_MD5 = "24b8881c0b9a151ab311e2bd6bc3c2b6"
SHAIRPORT_434 = SRC / "airplay" / "shairport-sync-4.3.4-mipsel-sf"   # soft-float (full w/ symtab)
SHAIRPORT_339 = SRC / "airplay" / "shairport-sync-3.3.9-mipsel-hf-bigstack"  # rollback
NQPTP = SRC / "airplay" / "nqptp-1.2.4-mipsel-sf"
ALSA_MIN = SRC / "airplay" / "alsa_min.conf"                   # ed7bc5eb
LIB_NOAVAHI = SRC / "airplay" / "libnoavahi.so"                # 17050c0b (NAN2008 + FP64A)
LIB_NOAVAHI_MD5 = "17050c0b319469e0b41e2c95b5cf0f38"
LIB_DLNAFIX = SRC / "airplay" / "libdlnafix.so"                # 854b3867 (NAN2008 + FP64A)
LIB_DLNAFIX_MD5 = "854b3867688f949dd28315fd3a57b43b"
DLNA_PROXY = SRC / "dlna" / "dlna_proxy"                       # 17aae252 (BubbleUPnP guard)
DLNA_PROXY_MD5 = "f74a0f161c6fdb3c1b7234ede5749906"
MQ_WRAP = SRC / "airplay" / "mq_player_wrap"                   # 27de2bed
ZSDISPLAYD = TOOLS_DIR / "zs_displayd-mipsel"                  # 1db1880e
ZSDISPLAYD_MD5 = "1db1880ec192ed53da6c8a9a602dfdcf"
ZS_TAGS = SRC / "zs-tags" / "zs_tags"                          # bee75ce5
ZS_TAGS_MD5 = "bee75ce55b9fc2478d29fcf8fa534e57"
BUSYBOX_MOD = REPO_ROOT / "busybox-mod"

# Preflight list (Z7): every canonical input must exist BEFORE the builder
# touches the rootfs — fail with the missing filename, never mid-overlay.
CANONICAL_INPUTS = [NAA_BIN, SQUEEZELITE_BIN, SHAIRPORT_434, SHAIRPORT_339, NQPTP, ALSA_MIN,
                    LIB_NOAVAHI, LIB_DLNAFIX, DLNA_PROXY, MQ_WRAP, ZSDISPLAYD,
                    ZS_TAGS, BUSYBOX_MOD, FIOCFG]

PINNED_INPUT_MD5S = (
    ("naa-sr11d golden", NAA_BIN, NAA_BIN_MD5),
    ("squeezelite-mipsel", SQUEEZELITE_BIN, SQUEEZELITE_BIN_MD5),
    ("libnoavahi.so", LIB_NOAVAHI, LIB_NOAVAHI_MD5),
    ("libdlnafix.so", LIB_DLNAFIX, LIB_DLNAFIX_MD5),
    ("dlna_proxy", DLNA_PROXY, DLNA_PROXY_MD5),
    ("zs_displayd-mipsel", ZSDISPLAYD, ZSDISPLAYD_MD5),
    ("zs_tags", ZS_TAGS, ZS_TAGS_MD5),
)


def preflight_inputs() -> None:
    missing = [str(p) for p in CANONICAL_INPUTS if not p.is_file()]
    if missing:
        print("[FATAL] missing canonical builder input(s):")
        for m in missing:
            print(f"        {m}")
        sys.exit(1)
    for label, path, expected in PINNED_INPUT_MD5S:
        actual = hashlib.md5(path.read_bytes()).hexdigest()
        if actual != expected:
            print(f"[FATAL] {label} md5 mismatch: {path}")
            print(f"        expected {expected}, got {actual}")
            sys.exit(1)
        print(f"[preflight] {label} md5 OK ({actual})")


# --------------------------------------------------------------------------
# shairport-sync 4.3.4: strip debug/symtab/section-table by truncating the ELF
# at the end of the last PT_LOAD segment. The Linux ELF loader only reads the
# program headers, so the ~63MB of trailing symtab/debug is dead weight.
# --------------------------------------------------------------------------
def truncate_elf_ptload(src: Path, dst: Path) -> str:
    data = src.read_bytes()
    if data[:4] != b"\x7fELF":
        raise RuntimeError(f"{src} is not an ELF file")
    e_phoff = struct.unpack_from("<I", data, 0x1C)[0]
    e_phentsize = struct.unpack_from("<H", data, 0x2A)[0]
    e_phnum = struct.unpack_from("<H", data, 0x2C)[0]
    max_end = 0
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type = struct.unpack_from("<I", data, off)[0]
        if p_type == 1:  # PT_LOAD
            p_offset = struct.unpack_from("<I", data, off + 4)[0]
            p_filesz = struct.unpack_from("<I", data, off + 16)[0]
            max_end = max(max_end, p_offset + p_filesz)
    trunc = data[:max_end]
    dst.write_bytes(trunc)
    return hashlib.md5(trunc).hexdigest()


# --------------------------------------------------------------------------
# Embedded runtime files
# --------------------------------------------------------------------------
SEED_SCRIPT = r'''#!/bin/sh
# ZenStream V700 — idempotent first-boot / OTA-upgrade seed for /usr/data (UBI).
# Copies missing files on every boot (preserving live-deployed newer tweaks),
# and refreshes all binaries/scripts whenever a newer V700 squashfs build
# (.seed_id mismatch) is flashed over an earlier V700 installation.

FORCE_UPGRADE=0
if [ -f /usr/project/zenstream/.seed_id ]; then
    _new_id=$(cat /usr/project/zenstream/.seed_id 2>/dev/null)
    _old_id=$(cat /usr/data/fiio/.seed_id 2>/dev/null)
    [ "$_new_id" != "$_old_id" ] && FORCE_UPGRADE=1
fi

seed_file() {
    src="$1"; dst="$2"
    if [ "$FORCE_UPGRADE" -eq 1 ] || [ ! -e "$dst" ]; then
        mkdir -p "$(dirname "$dst")" 2>/dev/null
        cp -f "$src" "$dst" 2>/dev/null || return 1
        chmod 755 "$dst" 2>/dev/null
    fi
}

# Native daemons / binaries
seed_file /usr/project/zenstream/bin/naa-sr11d              /usr/data/bin/naa-sr11d
seed_file /usr/project/zenstream/bin/squeezelite            /usr/data/bin/squeezelite
seed_file /usr/project/zenstream/bin/shairport-sync         /usr/data/bin/shairport-sync
seed_file /usr/project/zenstream/bin/shairport-sync-339-bak /usr/data/bin/shairport-sync-339-bak
seed_file /usr/project/zenstream/bin/nqptp                  /usr/data/bin/nqptp
seed_file /usr/project/zenstream/bin/zs_displayd            /usr/data/bin/zs_displayd
seed_file /usr/project/zenstream/bin/zs_tags                /usr/data/bin/zs_tags
seed_file /usr/project/zenstream/bin/dlna_proxy             /usr/data/bin/dlna_proxy

# Configs (preserve live tweaks unless upgrading or missing)
seed_file /usr/project/zenstream/etc/alsa_min.conf          /usr/data/etc/alsa_min.conf
if [ "$FORCE_UPGRADE" -eq 1 ] || [ ! -e /usr/data/etc/shairport-sync.conf ]; then
    mkdir -p /usr/data/etc 2>/dev/null
    cp -f /usr/project/zenstream/etc/shairport-sync.conf /usr/data/etc/shairport-sync.conf 2>/dev/null || true
    chmod 644 /usr/data/etc/shairport-sync.conf 2>/dev/null || true
fi

# Runtime scripts — persistent canonical copy (watchdog bind-mounts them over
# /usr/local/bin so future live updates take effect everywhere)
for s in /usr/local/bin/*; do
    [ -f "$s" ] || continue
    seed_file "$s" "/usr/data/fiio/scripts/$(basename "$s")"
done

# Vendor AirPlay neutralizer + DLNA BubbleUPnP freeze guard
seed_file /usr/project/zenstream/fiio/bin/mq_player_wrap    /usr/data/fiio/bin/mq_player_wrap
seed_file /usr/project/zenstream/fiio/lib/libnoavahi.so     /usr/data/fiio/lib/libnoavahi.so
seed_file /usr/project/zenstream/fiio/lib/libdlnafix.so     /usr/data/fiio/lib/libdlnafix.so
if [ -f /usr/data/fiio/bin/mq_player_wrap ] && ! grep -qs 'libdlnafix.so' /usr/data/fiio/bin/mq_player_wrap 2>/dev/null; then
    cp -f /usr/project/zenstream/fiio/bin/mq_player_wrap /usr/data/fiio/bin/mq_player_wrap 2>/dev/null || true
    chmod 755 /usr/data/fiio/bin/mq_player_wrap 2>/dev/null || true
fi
if ! grep -q ' /usr/bin/mq_player ' /proc/mounts 2>/dev/null; then
    seed_file /usr/bin/mq_player /usr/data/fiio/player/mq_player
fi

if [ "$FORCE_UPGRADE" -eq 1 ] && [ -f /usr/project/zenstream/.seed_id ]; then
    rm -rf /usr/data/www_patch /usr/data/fiio/www_patch /usr/data/www /usr/data/fiio/avahi_services 2>/dev/null || true
    mkdir -p /usr/data/fiio 2>/dev/null
    cp -f /usr/project/zenstream/.seed_id /usr/data/fiio/.seed_id 2>/dev/null || true
fi

# Default engine = NAA (authoritative for boot restore)
if [ ! -f /usr/data/fiio/audio_mode ]; then
    echo "naa" > /usr/data/fiio/audio_mode 2>/dev/null
fi
if [ ! -f /usr/data/fiio/last_audio_mode ]; then
    echo "naa" > /usr/data/fiio/last_audio_mode 2>/dev/null
fi

exit 0
'''

FIIO_INIT = r'''#!/bin/sh

/etc/fiio_config/usrdata_cfg_check.sh 2>/dev/null &
/usr/project/switch_usb.sh 0 2>/dev/null &
echo 0 > /proc/sys/kernel/printk
mkdir -p /usr/data/fiio/log 2>/dev/null
mount -t tmpfs -o size=4M,noatime tmpfs /usr/data/fiio/log 2>/dev/null || true
cp -f /usr/project/config/zlog.conf /usr/data/fiio/log/zlog.conf 2>/dev/null || true
rm -f /usr/data/fiio/ota_patch.json /usr/data/fiio/ota_upgrade /usr/data/fiio/ota_url /usr/data/fiio/bt_state

# ZenStream V700: seed persistent /usr/data from the read-only squashfs.
# Must run AFTER S21mount_ubifs (which S98FIIO does before calling us) and
# BEFORE the watchdog, which reads /usr/data/fiio/scripts + audio_mode.
/usr/project/zenstream-seed.sh 2>/dev/null || true

export PATH="/usr/data/bin:/usr/local/bin:/bin:/sbin:/usr/bin:/usr/sbin"
export LD_LIBRARY_PATH="/usr/lib:/usr/lib/pulseaudio/:/usr/data/lib"

if [ -d "/etc/product_version/SR11" ]; then
    hostname sr11 2>/dev/null
    /usr/sbin/avahi-daemon -r 2>/dev/null &

    # ZenStream Web Services (busybox httpd, custom /www)
    /bin/busybox-mod httpd -p 80 -h /www 2>/dev/null &
    /bin/busybox-mod httpd -p 8080 -h /www 2>/dev/null &

    # Owner management access (Z4: gated behind explicit debug flag — telnet
    # (login required) + writable-anonymous-FTP must never be on by default;
    # matches the V640 builder gate, Part 7 item 6, audit 23/10).
    if [ -f /usr/data/fiio/enable_debug ] || [ -f /etc/enable_debug ]; then
        /bin/busybox-mod telnetd -p 23 -l /bin/login 2>/dev/null &
        /bin/busybox-mod tcpsvd -vE 0.0.0.0 21 /bin/busybox-mod ftpd -w / 2>/dev/null &
    fi

    # Guard against dangling song.db symlinks or unsupported WORK_MODE values
    # (e.g. 9 from earlier V700 LMS) BEFORE starting watchdog or mq_ui.
    [ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db 2>/dev/null || true
    if [ -f /usr/data/fiio/db/sysconfig.db ] && command -v sqlite3 >/dev/null 2>&1; then
        _boot_wm=$(sqlite3 /usr/data/fiio/db/sysconfig.db "SELECT WORK_MODE FROM SYSCONFIG WHERE ID=1;" 2>/dev/null)
        case "$_boot_wm" in
            1|2|4|5|6|11) ;;
            *) sqlite3 /usr/data/fiio/db/sysconfig.db "UPDATE SYSCONFIG SET WORK_MODE = 11 WHERE ID = 1;" 2>/dev/null || true ;;
        esac
    fi

    # Idempotent config + tuning BEFORE watchdog and vendor pipeline
    if [ -x /usr/data/fiio/scripts/fiio-migrate-legacy.sh ]; then
        /usr/data/fiio/scripts/fiio-migrate-legacy.sh >/dev/null 2>&1 || true
    elif [ -x /usr/local/bin/fiio-migrate-legacy.sh ]; then
        /usr/local/bin/fiio-migrate-legacy.sh >/dev/null 2>&1 || true
    fi
    if [ -x /usr/data/fiio/scripts/fiio-apply-config.sh ]; then
        /usr/data/fiio/scripts/fiio-apply-config.sh >/dev/null 2>&1 || true
    elif [ -x /usr/local/bin/fiio-apply-config.sh ]; then
        /usr/local/bin/fiio-apply-config.sh >/dev/null 2>&1 || true
    fi
    if [ -x /usr/data/fiio/scripts/fiio-system-tune.sh ]; then
        /usr/data/fiio/scripts/fiio-system-tune.sh >/dev/null 2>&1 || true
    elif [ -x /usr/local/bin/fiio-system-tune.sh ]; then
        /usr/local/bin/fiio-system-tune.sh >/dev/null 2>&1 || true
    fi

    # ZenStream watchdog: vendor-stack self-heal (dbus/avahi/nqptp), AirPlay 2
    # receiver, vendor-AirPlay neutralization, NAA autostart, USB library, LCD.
    if [ -x /usr/data/fiio/scripts/fiio-wifi-watchdog.sh ]; then
        /usr/data/fiio/scripts/fiio-wifi-watchdog.sh daemon >/dev/null 2>&1 &
    elif [ -x /usr/local/bin/fiio-wifi-watchdog.sh ]; then
        /usr/local/bin/fiio-wifi-watchdog.sh daemon >/dev/null 2>&1 &
    fi

    # Vendor audio pipeline (mq_ui supervises mq_player; watchdog neutralizes
    # vendor AirPlay via bind-mounted wrapper).
    mq_ui &
    sleep 3
    while true; do
        if ! pidof mq_ui >/dev/null 2>&1; then
            echo "$(date) - mq_ui Restarting" >> /usr/data/fiio/log/process_failed.txt
            killall mq_player 2>/dev/null
            mq_ui &
        fi
        sleep 5
    done &
else
    echo 0 > /sys/bus/platform/drivers/pwm-backlight/backlight/backlight/backlight/brightness
    mq_ui &
    sleep 2
    mq_player &
    while true; do
        if ! pidof mq_ui >/dev/null 2>&1; then
            killall mq_player 2>/dev/null
            mq_ui &
            sleep 2
            mq_player &
        fi
        sleep 5
    done &
fi
'''

DEFAULT_SHAIRPORT_CONF = """general = {
    name = "FIIO SR11 AirPlay";
    port = 5050;
    audio_backend_buffer_desired_length = 13230;
};
sessioncontrol = {
    run_this_before_entering_active_state = "/usr/local/bin/fiio-audio-arbiter.sh airplay_start";
    run_this_after_exiting_active_state = "/usr/local/bin/fiio-audio-arbiter.sh airplay_stop";
    wait_for_completion = "yes";
};
alsa = { output_device = "plughw:1,0"; output_format = "S16_LE"; output_rate = 44100; use_mmap_if_available = "no"; };
"""


def run(cmd, **kw):
    print("  + " + " ".join(str(c) for c in cmd))
    return subprocess.run(cmd, **kw)


def overlay(rootfs: Path, work: Path) -> None:
    seed = rootfs / "usr" / "project" / "zenstream"
    for d in [seed / "bin", seed / "etc", seed / "fiio" / "bin",
              seed / "fiio" / "lib", seed / "fiio" / "scripts"]:
        d.mkdir(parents=True, exist_ok=True)

    print("[overlay] truncating shairport-sync 4.3.4 (soft-float)...")
    sh434_md5 = truncate_elf_ptload(SHAIRPORT_434, seed / "bin" / "shairport-sync")
    print(f"    shairport-sync truncated md5 = {sh434_md5}")

    print("[overlay] binaries -> /usr/project/zenstream/bin/ (seed source)")
    # Z7: verify the golden md5 immediately before seeding — never ship a
    # binary whose identity does not match the pinned golden of record.
    naa_md5 = hashlib.md5(NAA_BIN.read_bytes()).hexdigest()
    if naa_md5 != NAA_BIN_MD5:
        print(f"[FATAL] NAA golden md5 changed mid-build: expected {NAA_BIN_MD5}, got {naa_md5}")
        sys.exit(1)
    shutil.copy2(NAA_BIN, seed / "bin" / "naa-sr11d")
    sq_md5 = hashlib.md5(SQUEEZELITE_BIN.read_bytes()).hexdigest()
    if sq_md5 != SQUEEZELITE_BIN_MD5:
        print(f"[FATAL] Squeezelite md5 changed mid-build: expected {SQUEEZELITE_BIN_MD5}, got {sq_md5}")
        sys.exit(1)
    shutil.copy2(SQUEEZELITE_BIN, seed / "bin" / "squeezelite")
    shutil.copy2(SHAIRPORT_339, seed / "bin" / "shairport-sync-339-bak")
    shutil.copy2(NQPTP, seed / "bin" / "nqptp")
    shutil.copy2(ZSDISPLAYD, seed / "bin" / "zs_displayd")
    shutil.copy2(ZS_TAGS, seed / "bin" / "zs_tags")
    shutil.copy2(DLNA_PROXY, seed / "bin" / "dlna_proxy")
    for b in (seed / "bin").iterdir():
        b.chmod(0o755)

    print("[overlay] configs -> /usr/project/zenstream/etc/")
    shutil.copy2(ALSA_MIN, seed / "etc" / "alsa_min.conf")
    (seed / "etc" / "shairport-sync.conf").write_text(DEFAULT_SHAIRPORT_CONF)
    for c in (seed / "etc").iterdir():
        c.chmod(0o644)

    print("[overlay] neutralizer + dlna fix -> /usr/project/zenstream/fiio/")
    shutil.copy2(LIB_NOAVAHI, seed / "fiio" / "lib" / "libnoavahi.so")
    shutil.copy2(LIB_DLNAFIX, seed / "fiio" / "lib" / "libdlnafix.so")
    shutil.copy2(MQ_WRAP, seed / "fiio" / "bin" / "mq_player_wrap")
    (seed / "fiio" / "bin" / "mq_player_wrap").chmod(0o755)
    (seed / "fiio" / "lib" / "libnoavahi.so").chmod(0o644)
    (seed / "fiio" / "lib" / "libdlnafix.so").chmod(0o644)

    print("[overlay] scripts -> /usr/local/bin/ (read-only + seed source)")
    lbin = rootfs / "usr" / "local" / "bin"
    lbin.mkdir(parents=True, exist_ok=True)
    for stale in lbin.glob("._*"):
        stale.unlink(missing_ok=True)
    for s in sorted(SCRIPTS_DIR.glob("*")):
        if s.is_file() and not s.name.startswith("._") and s.name != ".DS_Store":
            shutil.copy2(s, lbin / s.name)
            (lbin / s.name).chmod(0o755)

    print("[overlay] web UI -> /www/")
    www = rootfs / "www"
    if www.exists():
        shutil.rmtree(www)
    shutil.copytree(
        WWW_DIR,
        www,
        ignore=shutil.ignore_patterns("._*", ".DS_Store", "__pycache__", "*.pyc"),
    )
    www.chmod(0o755)
    # cgi + sh executable, static files readable, directories traversable
    for p in www.rglob("*"):
        if p.is_dir():
            p.chmod(0o755)
        elif p.is_file():
            if p.suffix in (".cgi", ".sh") or "cgi-bin" in p.parts:
                p.chmod(0o755)
            else:
                p.chmod(0o644)

    print("[overlay] busybox-mod -> /bin/")
    shutil.copy2(BUSYBOX_MOD, rootfs / "bin" / "busybox-mod")
    (rootfs / "bin" / "busybox-mod").chmod(0o755)

    print("[overlay] fiio_config.json + avahi services -> /etc/")
    shutil.copy2(FIOCFG, rootfs / "etc" / "fiio_config.json")
    (rootfs / "etc" / "fiio_config.json").chmod(0o644)
    avahi_dst = rootfs / "etc" / "avahi" / "services"
    avahi_dst.mkdir(parents=True, exist_ok=True)
    for stale in avahi_dst.glob("._*"):
        stale.unlink(missing_ok=True)
    for s in sorted(AVAHI_SERVICES.glob("*.service")):
        if s.is_file() and not s.name.startswith("._"):
            shutil.copy2(s, avahi_dst / s.name)
            (avahi_dst / s.name).chmod(0o644)

    print("[overlay] seed script + patched fiio_init.sh")
    seed_h = hashlib.md5()
    seed_inputs = (
        list((seed / "bin").glob("*"))
        + list((seed / "etc").glob("*"))
        + list((seed / "fiio" / "bin").glob("*"))
        + list((seed / "fiio" / "lib").glob("*"))
        + list(lbin.glob("*"))
        + list((rootfs / "www").rglob("*"))
    )
    for p in sorted(seed_inputs, key=lambda x: str(x)):
        if p.is_file() and not p.name.startswith("._"):
            seed_h.update(str(p.relative_to(rootfs)).encode("utf-8"))
            seed_h.update(p.read_bytes())
    (seed / ".seed_id").write_text(seed_h.hexdigest() + "\n")
    (seed / ".seed_id").chmod(0o644)
    (rootfs / "usr" / "project" / "zenstream-seed.sh").write_text(SEED_SCRIPT)
    (rootfs / "usr" / "project" / "zenstream-seed.sh").chmod(0o755)
    (rootfs / "usr" / "project" / "fiio_init.sh").write_text(FIIO_INIT)
    (rootfs / "usr" / "project" / "fiio_init.sh").chmod(0o755)

    print("[overlay] version stamp -> V700")
    (rootfs / "etc" / "product_version" / "version.in").write_text("700\n")
    (rootfs / "etc" / "ota_info").write_text("ota_version=700\nota_site=sr11pack.fiio.net\ntype=user\n")

    print("[overlay] mq_ui LCD 'NAA' label patch")
    mq_ui = rootfs / "usr" / "bin" / "mq_ui"
    if mq_ui.exists():
        r = run([sys.executable, str(TOOLS_DIR / "lcd_naa_patch.py"), str(mq_ui), str(mq_ui)],
                capture_output=True, text=True)
        print("    " + (r.stdout or r.stderr).strip())
        if r.returncode != 0:
            raise RuntimeError("mq_ui NAA patch failed — refusing to ship broken binary")




def verify_base_zip_anchors(base_zip: Path) -> None:
    """N73: verify the STOCK base zip's rootfs section against its own
    ota_update.in anchors (chunk count, per-chunk FiiO hash-chain naming,
    reconstructed size+md5) BEFORE unsquashfs. Mirrors the logic of
    tools/verify_ota_zip.py but scoped to the base rootfs image."""
    import re
    import zipfile
    pat = re.compile(r"^(rootfs\.squashfs)\.(\d{4})\.([0-9a-f]{32})$")
    with zipfile.ZipFile(base_zip) as z:
        names = z.namelist()
        vdirs = sorted({m.group(1) for n in names
                        for m in [re.match(r"main_os/(ota_v\d+)/", n)] if m})
        if len(vdirs) != 1:
            print(f"[FATAL] base zip: expected 1 main_os/ota_v* dir, found {vdirs}")
            sys.exit(1)
        vdir = vdirs[0]
        upd = f"main_os/{vdir}/ota_update.in"
        if upd not in names:
            print(f"[FATAL] base zip: {upd} missing")
            sys.exit(1)
        size = md5_full = None
        for line in z.read(upd).decode("utf-8", errors="replace").splitlines():
            if line.startswith("img_size="):
                size = int(line.split("=", 1)[1])
            elif line.startswith("img_md5="):
                md5_full = line.split("=", 1)[1].strip()
        chunk_names = sorted(
            (n for n in names if n.startswith(f"main_os/{vdir}/") and pat.match(n.rsplit("/", 1)[1])),
            key=lambda n: int(pat.match(n.rsplit("/", 1)[1]).group(2)))
        if not chunk_names:
            print("[FATAL] base zip: no rootfs chunks found")
            sys.exit(1)
        # Chain rule (vendor, verified empirically on the stock v630 zip):
        # chunk N's filename carries md5(chunk N-1); chunk 0000 carries the
        # full-image md5. Per-chunk md5 for the chain — the full-image md5 is
        # a SEPARATE running hash over the concatenation (conflating the two
        # is exactly the bug this function had on first write).
        prev = md5_full
        buf_len = 0
        h = hashlib.md5()
        for i, n in enumerate(chunk_names):
            m = pat.match(n.rsplit("/", 1)[1])
            if int(m.group(2)) != i:
                print(f"[FATAL] base zip: chunk index gap at {i} ({m.group(2)})")
                sys.exit(1)
            if m.group(3) != prev:
                print(f"[FATAL] base zip: hash-chain broken at chunk {i:04d} "
                      f"(name carries {m.group(3)}, expected {prev})")
                sys.exit(1)
            data = z.read(n)
            h.update(data)
            buf_len += len(data)
            prev = hashlib.md5(data).hexdigest()
        if size is not None and buf_len != size:
            print(f"[FATAL] base zip: reconstructed size {buf_len} != img_size {size}")
            sys.exit(1)
        if md5_full and h.hexdigest() != md5_full:
            print(f"[FATAL] base zip: reconstructed md5 {h.hexdigest()} != img_md5 {md5_full}")
            sys.exit(1)
        print(f"[base-anchors] OK: {vdir}, {len(chunk_names)} chunks, "
              f"{buf_len:,} bytes, md5 {h.hexdigest()[:8]}… matches ota_update.in")



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-zip", default=None,
                    help="Stock SR11 update zip (default: auto-detect SR11_update_*.zip next to repo)")
    ap.add_argument("--version", type=int, default=700)
    ap.add_argument("--output", default=None)
    ap.add_argument("--skip-extract", action="store_true",
                    help="reuse an already-extracted rootfs under --extract-dir")
    ap.add_argument("--extract-dir", default="/tmp/v700_rootfs")
    args = ap.parse_args()

    ver = args.version
    out_zip = Path(args.output) if args.output else REPO_ROOT / f"FiiO_SR11_ZenStream_V{ver}_Custom_OTA.zip"

    # Z7: canonical inputs + golden md5 must check out before any heavy work.
    preflight_inputs()

    # Locate stock base zip
    base = Path(args.base_zip) if args.base_zip else None
    if base is None or not base.exists():
        cands = sorted(REPO_ROOT.parent.glob("SR11_update_*.zip"))
        cands += sorted(REPO_ROOT.glob("SR11_update_*.zip"))
        if not cands:
            print("[FATAL] stock SR11_update_*.zip not found — pass --base-zip")
            sys.exit(1)
        base = cands[0]
    base = base.resolve()
    print(f"[base] {base}")

    # N73: verify the BASE zip against its own ota_update.in anchors BEFORE
    # any extraction — chunk count, per-chunk hash-chain naming, and the
    # reconstructed image's size+md5 must all match. A truncated/stale base
    # zip used to fail only later (or worse, produce a structurally-valid
    # partial squashfs).
    verify_base_zip_anchors(base)

    rootfs = Path(args.extract_dir)
    base_md5 = hashlib.md5(base.read_bytes()).hexdigest()
    stamp = rootfs / ".zs_build_stamp"
    if args.skip_extract:
        if (rootfs / "usr" / "project" / "fiio_init.sh").exists():
            if stamp.exists() and stamp.read_text().strip() == base_md5:
                print(f"[skip-extract] reuse {rootfs} (base md5 {base_md5[:8]}… matches stamp)")
            else:
                print(f"[FATAL] --skip-extract: {rootfs} was extracted from a DIFFERENT base zip "
                      f"(stamp {stamp.read_text().strip()[:8] if stamp.exists() else 'missing'}… != "
                      f"current {base_md5[:8]}…) — remove --skip-extract or the extract dir.")
                sys.exit(1)
        else:
            print(f"[FATAL] --skip-extract: {rootfs} has no extracted rootfs.")
            sys.exit(1)
    if not args.skip_extract or not (rootfs / "usr" / "project" / "fiio_init.sh").exists():
        work = Path(tempfile.mkdtemp(prefix="v700_extract_"))
        try:
            print("[extract] concat + unsquashfs stock v630 rootfs ...")
            # concat main_os/ota_v*/rootfs.squashfs.* in numeric order
            import zipfile
            chunks = []
            with zipfile.ZipFile(base) as z:
                for n in z.namelist():
                    if "/rootfs.squashfs." in n and n.startswith("main_os/"):
                        idx = int(n.rsplit(".", 2)[1])
                        chunks.append((idx, n))
            chunks.sort()
            sqfs = work / "rootfs.squashfs"
            with open(sqfs, "wb") as out:
                with zipfile.ZipFile(base) as z:
                    for _, n in chunks:
                        out.write(z.read(n))
            print(f"    concat squashfs: {sqfs.stat().st_size} bytes, md5={hashlib.md5(sqfs.read_bytes()).hexdigest()}")
            if rootfs.exists():
                shutil.rmtree(rootfs)
            r = run([str(TOOLS_DIR / "unsquashfs"), "-d", str(rootfs), str(sqfs)], capture_output=True, text=True)
            if r.returncode != 0:
                print(r.stderr)
                sys.exit(1)
            print("    unsquashfs OK")
            stamp.write_text(base_md5)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    print("[overlay] injecting ZenStream V700 components ...")
    overlay(rootfs, rootfs)

    # Build squashfs + package OTA via pack_ota.py
    print(f"[package] pack_ota.py -> {out_zip.name}")
    r = run([sys.executable, str(TOOLS_DIR / "pack_ota.py"),
             "--rootfs", str(rootfs),
             "--base-zip", str(base),
             "--version", str(ver),
             "--output", str(out_zip),
             "--tools-dir", str(TOOLS_DIR)])
    if r.returncode != 0:
        print("[FATAL] pack_ota.py failed")
        sys.exit(1)

    print(f"[verify] verify_ota_zip.py")
    r = run([sys.executable, str(TOOLS_DIR / "verify_ota_zip.py"), str(out_zip)])
    if r.returncode != 0:
        print("[FATAL] OTA verification FAILED")
        sys.exit(1)

    print("=" * 60)
    print(f"[SUCCESS] {out_zip.name} ({out_zip.stat().st_size/1024/1024:.2f} MB)")
    print("=" * 60)


if __name__ == "__main__":
    main()
