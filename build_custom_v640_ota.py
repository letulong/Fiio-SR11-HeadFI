#!/usr/bin/env python3
"""
Automated Build & Package Pipeline for FiiO SR11 ZenStream Custom V640 OTA Firmware
Uses Windows-native SquashFS-tools-ng (gensquashfs.exe with LZO) and pack_ota.py.
"""

import os
import sys
import shutil
import tempfile
import zipfile
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
TOOLS_DIR = REPO_ROOT / "tools"
WIN64_GENSQFS = TOOLS_DIR / "win64" / "squashfs-tools-ng-1.3.2-mingw64" / "bin" / "gensquashfs.exe"
UNSQUASHFS = TOOLS_DIR / "unsquashfs"
MKSQUASHFS = TOOLS_DIR / "mksquashfs"
EXTRACTED_DIR = REPO_ROOT / "extracted_rootfs"
MANIFEST_FILE = REPO_ROOT / "manifest_zenstream.txt"
OUTPUT_SQFS = REPO_ROOT / "zenstream_rootfs.squashfs"
FINAL_ZIP = REPO_ROOT / "FiiO_SR11_ZenStream_V640_Custom_OTA.zip"
VERSION = 640


def resolve_base_zip() -> Path:
    candidates = [REPO_ROOT / "SR11_update_v630.zip"]
    candidates.extend(sorted(REPO_ROOT.glob("SR11_update_*.zip")))
    candidates.extend(sorted(REPO_ROOT.parent.glob("SR11_update_*.zip")))
    for c in candidates:
        if c.is_file():
            return c.resolve()
    print("[FATAL] Stock SR11_update_*.zip not found in repo root or parent directory.")
    sys.exit(1)


BASE_ZIP = REPO_ROOT / "SR11_update_v630.zip"


def ensure_extracted_rootfs():
    if (EXTRACTED_DIR / "usr" / "project").is_dir():
        return
    base_zip = resolve_base_zip()
    if not UNSQUASHFS.is_file():
        print(f"[FATAL] {EXTRACTED_DIR} missing and {UNSQUASHFS} not available to extract {base_zip.name}.")
        sys.exit(1)
    print(f"[0/5] Extracting stock rootfs from {base_zip.name} into {EXTRACTED_DIR}...")
    work = Path(tempfile.mkdtemp(prefix="v640_extract_"))
    try:
        with zipfile.ZipFile(base_zip, "r") as z:
            chunks = sorted(
                (int(n.rsplit(".", 2)[1]), n)
                for n in z.namelist()
                if "/rootfs.squashfs." in n and n.startswith("main_os/")
            )
            if not chunks:
                print(f"[FATAL] No main_os/*/rootfs.squashfs.* chunks found in {base_zip}")
                sys.exit(1)
            sqfs = work / "rootfs.squashfs"
            with open(sqfs, "wb") as out:
                for _, name in chunks:
                    out.write(z.read(name))
        if EXTRACTED_DIR.exists():
            shutil.rmtree(EXTRACTED_DIR)
        res = subprocess.run(
            [str(UNSQUASHFS), "-d", str(EXTRACTED_DIR), str(sqfs)],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            print(f"[FATAL] unsquashfs failed: {res.stderr}")
            sys.exit(1)
    finally:
        shutil.rmtree(work, ignore_errors=True)

def prepare_rootfs():
    ensure_extracted_rootfs()
    print("[1/5] Injecting ZenStream components into extracted_rootfs...")
    
    # 1. busybox-mod
    bb_mod_src = REPO_ROOT / "busybox-mod"
    if bb_mod_src.exists():
        (EXTRACTED_DIR / "bin").mkdir(parents=True, exist_ok=True)
        shutil.copy2(bb_mod_src, EXTRACTED_DIR / "bin" / "busybox-mod")
        (EXTRACTED_DIR / "bin" / "busybox-mod").chmod(0o755)
        print("  [+] bin/busybox-mod injected")
    else:
        # N70: never warn-and-continue a binary the init script execs
        # unconditionally (telnetd/ftpd/httpd) — a missing busybox-mod must
        # abort the build, not ship an OTA that boot-loops.
        print("[FATAL] busybox-mod not found in repo root — refusing to build!")
        sys.exit(1)

    # 2. www (strip AppleDouble / Finder metadata)
    www_dst = EXTRACTED_DIR / "www"
    if www_dst.exists():
        shutil.rmtree(www_dst)
    shutil.copytree(
        REPO_ROOT / "src" / "www",
        www_dst,
        ignore=shutil.ignore_patterns("._*", ".DS_Store", "__pycache__", "*.pyc"),
    )
    www_dst.chmod(0o755)
    for p in www_dst.rglob("*"):
        if p.is_dir():
            p.chmod(0o755)
        elif p.is_file():
            p.chmod(0o755 if (p.suffix in (".cgi", ".sh") or "cgi-bin" in p.parts) else 0o644)
    print("  [+] www (ZenStream Web UI & api.cgi) injected")

    # 3. usr/local/bin
    local_bin = EXTRACTED_DIR / "usr" / "local" / "bin"
    local_bin.mkdir(parents=True, exist_ok=True)
    for stale in local_bin.glob("._*"):
        stale.unlink(missing_ok=True)
    for s in sorted((REPO_ROOT / "src" / "scripts").glob("*")):
        if s.is_file() and not s.name.startswith("._") and s.name != ".DS_Store":
            shutil.copy2(s, local_bin / s.name)
            (local_bin / s.name).chmod(0o755)
    print("  [+] usr/local/bin (Watchdog, Hardware tune, Display scripts) injected")
    # 3b. etc/fiio_config.json canonical defaults
    etc_cfg = REPO_ROOT / "src" / "etc" / "fiio_config.json"
    if etc_cfg.exists():
        (EXTRACTED_DIR / "etc").mkdir(parents=True, exist_ok=True)
        shutil.copy2(etc_cfg, EXTRACTED_DIR / "etc" / "fiio_config.json")
        (EXTRACTED_DIR / "etc" / "fiio_config.json").chmod(0o644)
        print("  [+] etc/fiio_config.json canonical defaults injected")

    # 3c. etc/avahi/services (Part 7 item 7)
    avahi_src = REPO_ROOT / "src" / "etc" / "avahi" / "services"
    if avahi_src.exists():
        avahi_dst = EXTRACTED_DIR / "etc" / "avahi" / "services"
        avahi_dst.mkdir(parents=True, exist_ok=True)
        for stale in avahi_dst.glob("._*"):
            stale.unlink(missing_ok=True)
        for s in sorted(avahi_src.glob("*.service")):
            if s.is_file() and not s.name.startswith("._"):
                shutil.copy2(s, avahi_dst / s.name)
                (avahi_dst / s.name).chmod(0o644)
        print("  [+] etc/avahi/services/*.service injected")

    # 3d. naa-sr11d native daemon binary (prefer pinned golden) + zs_tags
    golden_naa = TOOLS_DIR / "naa-sr11d-golden"
    naa_bin_src = golden_naa if golden_naa.is_file() else (REPO_ROOT / "src" / "naa-sr11d" / "naa-sr11d")
    if not naa_bin_src.exists():
        print("  [*] Building naa-sr11d for MIPS...")
        subprocess.run(["make", "-C", str(REPO_ROOT / "src" / "naa-sr11d")], check=True)
    if naa_bin_src.exists():
        target_usr_data_bin = EXTRACTED_DIR / "usr" / "data" / "bin"
        target_usr_data_bin.mkdir(parents=True, exist_ok=True)
        shutil.copy2(naa_bin_src, target_usr_data_bin / "naa-sr11d")
        shutil.copy2(naa_bin_src, local_bin / "naa-sr11d")
        (target_usr_data_bin / "naa-sr11d").chmod(0o755)
        (local_bin / "naa-sr11d").chmod(0o755)
        print(f"  [+] usr/data/bin/naa-sr11d and usr/local/bin/naa-sr11d injected ({naa_bin_src.name})")
    zs_tags_src = REPO_ROOT / "src" / "zs-tags" / "zs_tags"
    if zs_tags_src.is_file():
        target_usr_data_bin = EXTRACTED_DIR / "usr" / "data" / "bin"
        target_usr_data_bin.mkdir(parents=True, exist_ok=True)
        shutil.copy2(zs_tags_src, target_usr_data_bin / "zs_tags")
        (target_usr_data_bin / "zs_tags").chmod(0o755)
        print("  [+] usr/data/bin/zs_tags injected")

    # 4. Clean fiio_init.sh
    clean_init_code = '''#!/bin/sh

/etc/fiio_config/usrdata_cfg_check.sh 2>/dev/null &
/usr/project/switch_usb.sh 0 2>/dev/null &
echo 0 > /proc/sys/kernel/printk
mkdir -p /usr/data/fiio/log 2>/dev/null
mount -t tmpfs -o size=4M,noatime tmpfs /usr/data/fiio/log 2>/dev/null || true
cp -f /usr/project/config/zlog.conf /usr/data/fiio/log/zlog.conf 2>/dev/null || true
rm -f /usr/data/fiio/ota_patch.json
rm -f /usr/data/fiio/ota_upgrade
rm -f /usr/data/fiio/ota_url
rm -f /usr/data/fiio/bt_state

COREDUMP_FLAG="0"
if [ "$COREDUMP_FLAG" == "1" ]; then
    ulimit -c unlimited
    echo "/usr/data/fiio/log/core.%e.%t" | tee /proc/sys/kernel/core_pattern
fi

export LD_LIBRARY_PATH="/usr/lib:/usr/lib/pulseaudio/:/usr/data/lib"

if [ "$COREDUMP_FLAG" == "1" ]; then
    PROCESS_MQ_UI="/usr/data/mq_ui"
    PROCESS_MQ_PLAYER="/usr/data/mq_player"
else
    PROCESS_MQ_UI="mq_ui"
    PROCESS_MQ_PLAYER="mq_player"
fi

if [ -d "/etc/product_version/SR11" ]; then
    hostname sr11 2>/dev/null
    /usr/sbin/avahi-daemon -r 2>/dev/null &

    # Start ZenStream Web Services
    /bin/busybox-mod httpd -p 80 -h /www 2>/dev/null &
    /bin/busybox-mod httpd -p 8080 -h /www 2>/dev/null &

    # Gate debug services behind explicit flag (Part 7 item 6)
    if [ -f /usr/data/fiio/enable_debug ] || [ -f /etc/enable_debug ]; then
        /bin/busybox-mod telnetd -p 23 -l /bin/login 2>/dev/null &
        /bin/busybox-mod tcpsvd -vE 0.0.0.0 21 /bin/busybox-mod ftpd -w / 2>/dev/null &
    fi

    # Start Wi-Fi Watchdog & Rescue Hotspot Daemon
    if [ -x /usr/data/fiio/scripts/fiio-wifi-watchdog.sh ]; then
        /usr/data/fiio/scripts/fiio-wifi-watchdog.sh daemon >/dev/null 2>&1 &
    elif [ -x /usr/local/bin/fiio-wifi-watchdog.sh ]; then
        /usr/local/bin/fiio-wifi-watchdog.sh daemon >/dev/null 2>&1 &
    fi

    # Ensure legacy migration runs synchronously before audio startup
    if [ -x /usr/local/bin/fiio-migrate-legacy.sh ]; then
        /usr/local/bin/fiio-migrate-legacy.sh >/dev/null 2>&1 || true
    fi

    # Ensure deterministic configuration is materialized & validated
    if [ -x /usr/local/bin/fiio-apply-config.sh ]; then
        /usr/local/bin/fiio-apply-config.sh >/dev/null 2>&1 || true
    fi

    # System & Hardware Tuning
    if [ -x /usr/local/bin/fiio-system-tune.sh ]; then
        /usr/local/bin/fiio-system-tune.sh >/dev/null 2>&1 || true
    fi

    # Boot restoration of saved WORK_MODE (Part 7 item 4)
    SQLITE_BIN=""
    for sb in /usr/data/bin/sqlite3 /usr/bin/sqlite3 sqlite3; do
        if command -v "$sb" >/dev/null 2>&1; then
            SQLITE_BIN="$sb"
            break
        fi
    done
    if [ -n "$SQLITE_BIN" ] && [ -f /usr/data/fiio/db/sysconfig.db ]; then
        BOOT_WM=$("$SQLITE_BIN" /usr/data/fiio/db/sysconfig.db 'SELECT WORK_MODE FROM SYSCONFIG WHERE ID=1;' 2>/dev/null)
        AUDIO_MODE=""
        [ -f /usr/data/fiio/audio_mode ] && AUDIO_MODE=$(cat /usr/data/fiio/audio_mode 2>/dev/null | tr -d '\r\n')
        case "$BOOT_WM" in
            8|9|11)
                if [ "$AUDIO_MODE" = "naa" ] || [ "$BOOT_WM" = "8" ]; then
                    if [ -x /usr/data/bin/naa-sr11d ]; then
                        echo "Restoring saved NAA work mode on boot..."
                        /usr/data/fiio/scripts/fiio-naa-backend.sh start >/dev/null 2>&1 || true
                    else
                        echo "[BOOT-RECOVERY] $(date) - NAA engine missing or corrupt on boot, falling back to Local USB mode" >> /usr/data/fiio/log/boot_recovery.log 2>/dev/null || true
                        echo "NAA engine missing on boot, falling back to Local USB mode"
                        rm -f /usr/data/fiio/audio_mode 2>/dev/null || true
                        "$SQLITE_BIN" /usr/data/fiio/db/sysconfig.db 'UPDATE SYSCONFIG SET WORK_MODE=1 WHERE ID=1;' 2>/dev/null || true
                    fi
                elif [ "$AUDIO_MODE" = "squeezelite" ] || [ "$BOOT_WM" = "9" ]; then
                    # Squeezelite is launched by vendor mq_player at WORK_MODE 9/11
                    # (no standalone /usr/data/bin/squeezelite binary exists); never
                    # wipe audio_mode or reset WORK_MODE=1 on boot.
                    echo "Restoring saved Squeezelite work mode on boot..."
                    /usr/data/fiio/scripts/fiio-squeezelite-backend.sh start >/dev/null 2>&1 || true
                elif [ "$BOOT_WM" = "11" ]; then
                    echo "WORK_MODE 11 without audio_mode on boot: staying in stock MIX mode"
                fi
                ;;
        esac
    fi

    # Start official audio pipeline
    mq_ui &
    sleep 3

    while true; do
        if ! pgrep -x "$PROCESS_MQ_UI" > /dev/null; then
            echo "Process '$PROCESS_MQ_UI' is not running. Restarting..."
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
        if ! pgrep -x "$PROCESS_MQ_UI" > /dev/null; then
            killall mq_player 2>/dev/null
            mq_ui &
            sleep 2
            mq_player &
        fi
        sleep 5
    done &
fi
'''
    with open(EXTRACTED_DIR / "usr" / "project" / "fiio_init.sh", "w", newline="\n", encoding="utf-8") as f:
        f.write(clean_init_code)
    print("  [+] usr/project/fiio_init.sh rewritten cleanly")

    # 5. Clean S43wifi_bcm_init_config (official stock)
    s43_clean = '''#!/bin/sh
# config wifi

getmac() {
    if [ -f /usr/data/macaddr.txt ]; then
        macaddr=$(cat /usr/data/macaddr.txt | sed 's/[^0-9|a-z]//g')
        if [ "${#macaddr}" == "12" ]; then
            echo "${macaddr:0:2}:${macaddr:2:2}:${macaddr:4:2}:${macaddr:6:2}:${macaddr:8:2}:${macaddr:10:2}"
            return 0
        fi
    fi
    macaddr=`get_burn_partition_macaddr.sh 2>/dev/null`
    if [ $? = 0 ] && [ -n "$macaddr" ]; then
        echo "${macaddr:0:2}:${macaddr:2:2}:${macaddr:4:2}:${macaddr:6:2}:${macaddr:8:2}:${macaddr:10:2}"
        return 0
    fi
    if [ -f /sys/class/misc/efuse-string-version/dev ]; then
        macaddr=$(cmd_efuse read CHIP_ID 2>/dev/null | sed 's/[^0-9|a-z]//g')
        echo "d0:31:10:${macaddr:0:2}:${macaddr:2:2}:${macaddr:4:2}"
        return 0
    fi
    echo "d0:31:10:00:11:22"
    return 0
}

set_wifi_mac(){
    count=0
    while [ ! -e "/sys/class/net/wlan0/address" ]; do
        if [ "$count" != "100" ]; then
            let count=count+1
            sleep 0.03
        else
            exit 1
        fi
    done

    wpa_conf=/usr/data/wpa_supplicant.conf
    if [ ! -f "$wpa_conf" ]; then
        echo "ctrl_interface=/var/run/wpa_supplicant" > "$wpa_conf"
        echo "update_config=1" >> "$wpa_conf"
        echo "country=VN" >> "$wpa_conf"
    fi

    macaddr=`getmac`
    if [ ! -f /usr/data/macaddr.txt ]; then
        echo "$macaddr" > /usr/data/macaddr.txt
    fi
    ifconfig eth1 hw ether "$macaddr" 2>/dev/null || true
}

case "$1" in
    start)
        set_wifi_mac
        ;;
    stop)
        wifi_down.sh 2>/dev/null || true
        ;;
    *)
        echo "Usage: $0 {start|stop}"
        exit 1
        ;;
esac
exit $?
'''
    with open(EXTRACTED_DIR / "etc" / "init.d" / "S43wifi_bcm_init_config", "w", newline="\n", encoding="utf-8") as f:
        f.write(s43_clean)
    print("  [+] etc/init.d/S43wifi_bcm_init_config cleaned (zero WIFI-LONG)")

    # 6. Version stamp
    with open(EXTRACTED_DIR / "etc" / "product_version" / "version.in", "w", newline="\n") as f:
        f.write(f"{VERSION}\n")
    with open(EXTRACTED_DIR / "etc" / "ota_info", "w", newline="\n") as f:
        f.write(f"ota_version={VERSION}\nota_site=sr11pack.fiio.net\ntype=user\n")
    print(f"  [+] Product version updated to V{VERSION}")

    # 7. Strict syntax check on generated scripts
    sh_bin = shutil.which("bash") or shutil.which("sh")
    if not sh_bin:
        for candidate in [r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\bin\sh.exe"]:
            if os.path.isfile(candidate):
                sh_bin = candidate
                break
    if sh_bin:
        res1 = subprocess.run([sh_bin, "-n", str(EXTRACTED_DIR / "usr" / "project" / "fiio_init.sh")], capture_output=True, text=True)
        if res1.returncode != 0:
            raise RuntimeError(f"fiio_init.sh syntax check failed: {res1.stderr}")
        res2 = subprocess.run([sh_bin, "-n", str(EXTRACTED_DIR / "etc" / "init.d" / "S43wifi_bcm_init_config")], capture_output=True, text=True)
        if res2.returncode != 0:
            raise RuntimeError(f"S43wifi_bcm_init_config syntax check failed: {res2.stderr}")
        print("  [+] Verified shell syntax (sh -n) on generated init and wifi scripts")

def _use_win64_gensquashfs() -> bool:
    return (
        os.name == "nt"
        and WIN64_GENSQFS.is_file()
        and (REPO_ROOT / "manifest_base.txt").is_file()
    )


def generate_manifest():
    if not _use_win64_gensquashfs():
        print("[2/5] Skipping Windows gensquashfs manifest (using mksquashfs directly).")
        return
    print("[2/5] Generating manifest_zenstream.txt with precise permissions...")
    manifest_entries = []
    
    # Read existing base manifest entries
    with open(REPO_ROOT / "manifest_base.txt", "r", encoding="utf-8") as f:
        for line in f:
            line_str = line.strip()
            if not line_str:
                continue
            # Filter out entries we will override
            parts = line_str.split(None, 4)
            if len(parts) >= 2:
                path = parts[1]
                if path.startswith("www") or path.startswith("usr/local/bin") or path == "bin/busybox-mod":
                    continue
                if path == "etc/init.d/S43wifi_bcm_init_config" or path == "usr/project/fiio_init.sh":
                    manifest_entries.append(f"file {path} 0755 0 0\n")
                    continue
                if path == "etc/product_version/version.in" or path == "etc/ota_info":
                    manifest_entries.append(f"file {path} 0644 0 0\n")
                    continue
            manifest_entries.append(line)

    # Add bin/busybox-mod
    manifest_entries.append("file etc/fiio_config.json 0644 0 0\n")
    manifest_entries.append("file bin/busybox-mod 0755 0 0\n")

    # Add usr/local/bin
    manifest_entries.append("dir usr/local 0755 0 0\n")
    manifest_entries.append("dir usr/local/bin 0755 0 0\n")
    for s in sorted((EXTRACTED_DIR / "usr" / "local" / "bin").glob("*")):
        if not s.name.startswith("._") and s.name != ".DS_Store":
            manifest_entries.append(f"file usr/local/bin/{s.name} 0755 0 0\n")

    # Add www directory and all its files recursively
    for root, dirs, files in os.walk(EXTRACTED_DIR / "www"):
        rel_root = os.path.relpath(root, EXTRACTED_DIR).replace("\\", "/")
        manifest_entries.append(f"dir {rel_root} 0755 0 0\n")
        for file in sorted(files):
            if file.startswith("._") or file == ".DS_Store":
                continue
            rel_file = f"{rel_root}/{file}".replace("\\", "/")
            mode = "0755" if file.endswith(".cgi") or file.endswith(".sh") else "0644"
            manifest_entries.append(f"file {rel_file} {mode} 0 0\n")

    # Deduplicate while preserving order
    seen = set()
    final_manifest = []
    for m in manifest_entries:
        key = m.split(None, 2)[:2]
        key_str = " ".join(key)
        if key_str not in seen:
            seen.add(key_str)
            final_manifest.append(m)

    with open(MANIFEST_FILE, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(final_manifest)
    print(f"  [+] Manifest written: {len(final_manifest)} items")

def patch_mq_ui_naa():
    """Bake the NAA LCD label patch into the OTA (v1.7.7+).

    The stock mq_ui renders the 7-char source line from a WORK_MODE-indexed
    token table at file offset 0x1AB470; replacing '  MIX  ' with '  NAA  '
    (same 8 bytes incl NUL) makes WORK_MODE 11 display NAA on the physical
    LCD. Binary-proven via the mq_ui font jump table (see SECURITY_AUDIT
    notes + tools/lcd_naa_patch.py). Idempotent: skips when already patched.
    """
    mq_ui = EXTRACTED_DIR / "usr" / "bin" / "mq_ui"
    if not mq_ui.exists():
        print("[!] usr/bin/mq_ui not found in extracted_rootfs — skipping NAA patch")
        return
    res = subprocess.run(
        [sys.executable, str(TOOLS_DIR / "lcd_naa_patch.py"), str(mq_ui), str(mq_ui)],
        capture_output=True, text=True,
    )
    print(res.stdout.strip())
    if res.returncode != 0:
        print("[FATAL] mq_ui NAA patch failed — refusing to ship an unpatched/broken binary")
        sys.exit(1)

def build_squashfs():
    print("[3/5] Building SquashFS 4.0 image (LZO, 128KB block size)...")
    if OUTPUT_SQFS.exists():
        OUTPUT_SQFS.unlink()
    if _use_win64_gensquashfs():
        cmd = [
            str(WIN64_GENSQFS),
            "-c", "lzo",
            "-b", "131072",
            "-F", str(MANIFEST_FILE),
            "-D", str(EXTRACTED_DIR),
            str(OUTPUT_SQFS)
        ]
    elif MKSQUASHFS.is_file() or shutil.which("mksquashfs"):
        mksq = str(MKSQUASHFS) if MKSQUASHFS.is_file() else shutil.which("mksquashfs")
        cmd = [
            mksq,
            str(EXTRACTED_DIR),
            str(OUTPUT_SQFS),
            "-comp", "lzo",
            "-b", "131072",
            "-no-xattrs",
            "-all-root",
            "-repro-time", "1700000000",
            "-noappend",
        ]
    else:
        print("[FATAL] No squashfs builder available (neither gensquashfs.exe on Windows nor tools/mksquashfs).")
        sys.exit(1)
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 and "-repro-time" in (res.stderr or ""):
        cmd = [c for c in cmd if c not in ("-repro-time", "1700000000")]
        res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"[ERROR] squashfs build failed: {res.stderr}")
        sys.exit(1)
    size_mb = OUTPUT_SQFS.stat().st_size / (1024 * 1024)
    print(f"  [+] SquashFS created: {OUTPUT_SQFS.name} ({size_mb:.2f} MB)")

def package_ota():
    print(f"[4/5] Chunking and packaging OTA archive (Version V{VERSION})...")
    base_zip = resolve_base_zip()
    pack_script = TOOLS_DIR / "pack_ota.py"
    cmd = [
        sys.executable, str(pack_script),
        "--rootfs", str(OUTPUT_SQFS),
        "--base-zip", str(base_zip),
        "--version", str(VERSION),
        "--output", str(FINAL_ZIP),
        "--tools-dir", str(TOOLS_DIR),
    ]
    res = subprocess.run(cmd)
    if res.returncode != 0:
        print("[ERROR] pack_ota.py failed")
        sys.exit(1)

def verify_ota():
    print("[5/5] Verifying final OTA ZIP archive...")
    res = subprocess.run([sys.executable, str(TOOLS_DIR / "verify_ota_zip.py"), str(FINAL_ZIP)])
    if res.returncode != 0:
        print("[FATAL] OTA verification FAILED")
        sys.exit(1)
    size_mb = FINAL_ZIP.stat().st_size / (1024 * 1024)
    print("=" * 60)
    print(f"[SUCCESS] Custom Firmware Built: {FINAL_ZIP.name}")
    print(f"  Size:    {size_mb:.2f} MB")
    print(f"  Version: V{VERSION}")
    print("=" * 60)

# N71 (owner decision 22/11: "Xóa đi"): the V640 erase-first flash path is
# RETIRED — make_recovery_auto.py (erase-then-stream mtd1/mtd2/mtd4, no
# read-back before erase) and run_autonomous_lan_flash.py were deleted. The
# V700 pattern (download→verify→erase→write→read-back, boot-flag read-back)
# in tools/make_recovery_v700.py + tools/autonomous_flash_v700.py is the only
# supported flash path. Recovery generation is no longer a build step.

if __name__ == "__main__":
    if "--release" in sys.argv:
        status_res = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, cwd=str(REPO_ROOT))
        if status_res.returncode == 0:
            ignored_targets = (
                "firmware_manifest.json", ".tar", "zenstream_rootfs.squashfs",
                "recovery_rootfs_auto.squashfs", "FiiO_SR11_ZenStream_V640_Custom_OTA.zip",
                "manifest_zenstream.txt"
            )
            dirty = [l for l in status_res.stdout.splitlines() if not any(l.strip().endswith(tgt) for tgt in ignored_targets)]
            if dirty:
                print("[FATAL] Release build requires a clean git working tree! Uncommitted changes detected:")
                for d in dirty:
                    print(f"  {d}")
                sys.exit(1)
    prepare_rootfs()
    patch_mq_ui_naa()
    generate_manifest()
    build_squashfs()
    package_ota()
    verify_ota()
