#!/usr/bin/env python3
"""
Canonical & Unified Deployment Pipeline for FiiO SR11 ZenStream
Builds native MIPS daemon (naa-sr11d), deploys web assets, backend scripts,
avahi services, verifies checksums and runs post-deployment sanity checks.
"""

import os
import sys
import ftplib
import socket
import time
import hashlib
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
DEVICE_HOST = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('SR11_IP', '192.168.1.73')

def get_file_md5(filepath):
    h = hashlib.md5()
    with open(filepath, 'rb') as f:
        while chunk := f.read(8192):
            h.update(chunk)
    return h.hexdigest()

def ftp_upload(local_path, remote_path):
    print(f"  [FTP] Uploading {local_path.name} -> {remote_path}...")
    ftp = ftplib.FTP(DEVICE_HOST, timeout=10)
    ftp.login('root', 'root')
    with open(local_path, 'rb') as f:
        ftp.storbinary(f'STOR {remote_path}', f)
    ftp.quit()

from tools.remote_exec import run_remote_cmd

def telnet_cmd(cmd, timeout=10):
    return run_remote_cmd(DEVICE_HOST, cmd, timeout=timeout)

def build_naa_daemon():
    print("[1/6] Building native naa-sr11d daemon for Ingenic X2000 MIPS...")
    naa_dir = REPO_ROOT / "src" / "naa-sr11d"
    import shutil
    zig_bin = shutil.which("zig") or str(Path.home() / ".zig" / "zig")
    make_cmd = ["make", "-C", str(naa_dir)]
    if os.path.isfile(zig_bin):
        make_cmd.append(f"ZIG={zig_bin}")
    res = subprocess.run(make_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        print(f"[ERROR] Failed to compile naa-sr11d:\n{res.stderr}")
        sys.exit(1)
    bin_path = naa_dir / "naa-sr11d"
    if not bin_path.is_file():
        print("[ERROR] Compiled binary naa-sr11d not found!")
        sys.exit(1)
    local_md5 = get_file_md5(bin_path)
    print(f"  [+] naa-sr11d built successfully (Size: {bin_path.stat().st_size} bytes, MD5: {local_md5})")
    # Provenance: the freshly built daemon must equal the pinned golden of
    # record — a drift here means source and pin disagree (never deploy that).
    golden = REPO_ROOT / "tools" / "naa-sr11d-golden"
    pin = get_file_md5(golden)
    if local_md5 != pin:
        print(f"[ERROR] built naa-sr11d md5 {local_md5} != golden pin {pin} "
              f"(tools/naa-sr11d-golden stale or source drifted) — refusing to deploy")
        sys.exit(1)
    print(f"  [+] matches golden pin {pin}")
    return bin_path, local_md5

def main():
    print(f"============================================================")
    print(f" Deploying FiiO SR11 ZenStream Stack to {DEVICE_HOST}")
    print(f"============================================================")
    
    # 1. Build daemon
    naa_bin, local_md5 = build_naa_daemon()

    # 2. Setup writable directories & bind mounts
    print("\n[2/6] Ensuring writable directories and stopping running daemons...")
    telnet_cmd(
        "/usr/data/fiio/scripts/fiio-naa-backend.sh stop 2>/dev/null || true; "
        "mkdir -p /usr/data/bin /tmp/avahi_services /tmp/cgi-bin /usr/data/fiio/avahi_services "
        "/usr/data/fiio/scripts /usr/data/fiio/log /usr/data/fiio/www_patch/cgi-bin && "
        "if ! mount | grep -q 'etc/avahi/services'; then mount -t tmpfs tmpfs /etc/avahi/services 2>/dev/null || true; fi"
    )
    
    # 3. Upload files to writable persistent/tmpfs targets
    files_to_upload = [
        # Binary daemon (persistent UBIFS)
        ("src/naa-sr11d/naa-sr11d", [
            "/usr/data/bin/naa-sr11d"
        ]),
        # Web UI (persistent UBIFS patch directory)
        ("src/www/index.html", [
            "/usr/data/fiio/www_patch/index.html"
        ]),
        ("src/www/cgi-bin/api.cgi", [
            "/usr/data/fiio/www_patch/cgi-bin/api.cgi",
            "/usr/data/fiio/www_patch/api.cgi"
        ]),
        # Backend scripts (persistent UBIFS scripts directory)
        ("src/scripts/fiio-naa-backend.sh", [
            "/usr/data/fiio/scripts/fiio-naa-backend.sh"
        ]),
        ("src/scripts/fiio-squeezelite-backend.sh", [
            "/usr/data/fiio/scripts/fiio-squeezelite-backend.sh"
        ]),
        ("src/scripts/fiio-sr11-display.py", [
            "/usr/data/fiio/scripts/fiio-sr11-display.py"
        ]),
        ("src/scripts/fiio-audio-arbiter.sh", [
            "/usr/data/fiio/scripts/fiio-audio-arbiter.sh"
        ]),
        ("src/scripts/fiio-system-tune.sh", [
            "/usr/data/fiio/scripts/fiio-system-tune.sh"
        ]),
        ("src/scripts/fiio-wifi-watchdog.sh", [
            "/usr/data/fiio/scripts/fiio-wifi-watchdog.sh"
        ]),
        ("src/scripts/wifi-scan.sh", [
            "/usr/data/fiio/scripts/wifi-scan.sh",
        ]),
        ("src/scripts/fiio-platform.sh", [
            "/usr/data/fiio/scripts/fiio-platform.sh",
            "/usr/data/fiio/fiio-platform.sh"
        ]),
        ("src/scripts/fiio-sr11-display.sh", [
            "/usr/data/fiio/scripts/fiio-sr11-display.sh",
        ]),
        ("src/scripts/fiio-apply-config.sh", [
            "/usr/data/fiio/scripts/fiio-apply-config.sh",
        ]),
        ("src/scripts/fiio-dac-detect.sh", [
            "/usr/data/fiio/scripts/fiio-dac-detect.sh",
            "/usr/data/bin/fiio-dac-detect.sh"
        ]),
        # Z5: the AirPlay name/deviceid fix lives in this script
        ("src/scripts/airplay-detect-dac.sh", [
            "/usr/data/fiio/scripts/airplay-detect-dac.sh"
        ]),
        # N115/N5/N7/N10/N11: the tag reader the library indexer calls
        ("src/zs-tags/zs_tags", [
            "/usr/data/bin/zs_tags"
        ]),
        # Avahi services (tmpfs /etc/avahi/services + persistent /usr/data/fiio/avahi_services)
        ("src/etc/avahi/services/networkaudio.service", [
            "/etc/avahi/services/networkaudio.service",
            "/usr/data/fiio/avahi_services/networkaudio.service"
        ])
    ]
    
    # N72: preflight EVERY local path BEFORE uploading anything — the old
    # in-loop check let ~15 files upload before dying on the first missing
    # entry (partial deploy, no rollback).
    print("\n[preflight] verifying every local input exists...")
    _missing = [lr for lr, _r in files_to_upload if not (REPO_ROOT / lr).is_file()]
    if _missing:
        for miss in _missing:
            print(f"[ERROR] Local file missing: {REPO_ROOT / miss}")
        sys.exit(1)
    print(f"    all {len(files_to_upload)} inputs present")

    print("\n[3/6] Uploading runtime components via FTP...")
    for local_rel, remotes in files_to_upload:
        local_path = REPO_ROOT / local_rel
        for r in remotes:
            ftp_upload(local_path, r)
            
    # 4. Apply permissions and verify checksums
    print("\n[4/6] Setting permissions and verifying checksums...")
    check_script = (
        "chmod 755 /usr/data/bin/naa-sr11d /usr/data/bin/zs_tags /usr/data/bin/fiio-dac-detect.sh "
        "/usr/data/fiio/fiio-platform.sh /usr/data/fiio/scripts/* "
        "/usr/data/fiio/www_patch/cgi-bin/api.cgi /usr/data/fiio/www_patch/api.cgi 2>/dev/null && "
        "for s in wifi-scan.sh fiio-sr11-display.sh fiio-apply-config.sh fiio-wifi-watchdog.sh "
        "fiio-audio-arbiter.sh fiio-naa-backend.sh fiio-squeezelite-backend.sh fiio-system-tune.sh "
        "fiio-platform.sh fiio-dac-detect.sh airplay-detect-dac.sh; do "
        "  if [ -f \"/usr/data/fiio/scripts/$s\" ] && [ -e \"/usr/local/bin/$s\" ]; then "
        "    if ! cmp -s \"/usr/data/fiio/scripts/$s\" \"/usr/local/bin/$s\" 2>/dev/null; then "
        "      umount \"/usr/local/bin/$s\" 2>/dev/null || true; "
        "      mount --bind \"/usr/data/fiio/scripts/$s\" \"/usr/local/bin/$s\" 2>/dev/null || true; "
        "    fi; "
        "  fi; "
        "done && "
        "if ! mount | grep -q '/www/cgi-bin/api.cgi'; then mount --bind /usr/data/fiio/www_patch/cgi-bin/api.cgi /www/cgi-bin/api.cgi 2>/dev/null || true; fi && "
        "if ! mount | grep -q '/www/index.html'; then mount --bind /usr/data/fiio/www_patch/index.html /www/index.html 2>/dev/null || true; fi && "
        "md5sum /usr/data/bin/naa-sr11d"
    )
    remote_md5_out = telnet_cmd(check_script)
    print("  Remote MD5 output:\n ", remote_md5_out.strip())
    if local_md5 not in remote_md5_out:
        print(f"[ERROR] MD5 mismatch! Local: {local_md5}, Remote:\n{remote_md5_out}")
        sys.exit(1)
    print("  [+] NAA checksum verified! Local and remote binaries match perfectly.")

    # N72 (full): verify the remote MD5 of EVERY deployed file — the old
    # script verified only the NAA binary and prayed for the rest.
    print("  [N72] Verifying remote md5 of every deployed target...")
    verify_map = []
    for local_rel, remotes in files_to_upload:
        lp = REPO_ROOT / local_rel
        lm = get_file_md5(lp)
        for r in remotes:
            verify_map.append((r, lm))
    mismatches = []
    expected_map = dict(verify_map)
    chunk = []

    def check_chunk(paths):
        out = telnet_cmd("md5sum " + " ".join(paths) + " 2>/dev/null", timeout=25)
        got = {}
        for line in out.strip().splitlines():
            parts = line.split()
            if len(parts) == 2:
                got[parts[1]] = parts[0]
        for rpath in paths:
            if rpath not in got:
                mismatches.append((rpath, expected_map[rpath], "MISSING on device"))
            elif got[rpath] != expected_map[rpath]:
                mismatches.append((rpath, expected_map[rpath], got[rpath]))

    for r, lm in verify_map:
        chunk.append(r)
        if len(chunk) == 8:
            check_chunk(chunk)
            chunk = []
    if chunk:
        check_chunk(chunk)
    if mismatches:
        for rpath, expected, got in mismatches:
            print(f"  [ERROR] remote md5 mismatch {rpath}: expected {expected}, got {got}")
        sys.exit(1)
    print(f"  [+] all {len(verify_map)} deployed targets verified by md5")

    # 5. Shell syntax validation
    print("\n[5/6] Validating shell script syntax on target...")
    syntax_script = (
        "sh -n /usr/data/fiio/scripts/fiio-naa-backend.sh && "
        "sh -n /usr/data/fiio/scripts/fiio-squeezelite-backend.sh && "
        "sh -n /usr/data/fiio/scripts/fiio-audio-arbiter.sh && "
        "sh -n /usr/data/fiio/scripts/fiio-wifi-watchdog.sh && "
        "sh -n /usr/data/fiio/scripts/fiio-apply-config.sh && "
        "sh -n /usr/data/fiio/scripts/fiio-system-tune.sh && "
        "sh -n /usr/data/fiio/scripts/fiio-dac-detect.sh && "
        "sh -n /usr/data/fiio/scripts/airplay-detect-dac.sh && "
        "sh -n /usr/data/fiio/scripts/wifi-scan.sh && "
        "sh -n /www/cgi-bin/api.cgi && "
        "echo '[OK] Shell syntax verified on target.'"
    )
    res = telnet_cmd(syntax_script)
    print(" ", res.strip())
    
    # 6. Avahi reload and diagnostics
    print("\n[6/6] Reloading Avahi mDNS and verifying service status...")
    # N111 (device finding 22/11): overwriting the watchdog script while its
    # daemon is RUNNING leaves the old process executing stale code (busybox
    # ash reads scripts lazily) — the old instance kept publishing the old
    # AirPlay name until manually restarted. Restart it as part of deploy.
    post_script = (
        "killall fiio-wifi-watchdog.sh 2>/dev/null || true; "
        "killall avahi-publish-service 2>/dev/null || true; "
        "setsid /usr/data/fiio/scripts/fiio-wifi-watchdog.sh daemon >/dev/null 2>&1 </dev/null & "
        "sleep 1; "
        "killall -HUP avahi-daemon 2>/dev/null || true; "
        "if [ \"$(cat /usr/data/fiio/audio_mode 2>/dev/null)\" = 'naa' ]; then "
        "  /usr/data/fiio/scripts/fiio-naa-backend.sh restart 2>/dev/null || true; "
        "fi; "
        "/usr/data/fiio/scripts/fiio-dac-detect.sh scan 2>/dev/null || true; "
        "netstat -ln 2>/dev/null | grep 43210 || echo 'Port 43210 idle (will open when mode 8 active)'"
    )
    res = telnet_cmd(post_script)
    print(" ", res.strip())
    
    print(f"\n============================================================")
    print(f" [SUCCESS] Deployment to {DEVICE_HOST} completed!")
    print(f"============================================================")

if __name__ == '__main__':
    main()
