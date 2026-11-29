#!/usr/bin/env python3
"""
FiiO SR11 Live Production Deployment Script
Deploys ZenStream audiophile UI, runtime scripts, kernel buffers, and real-time scheduling overlays.
"""
import http.server
import socketserver
import threading
import time
import os
import sys
import tarfile
import urllib.request
import json
import socket
import io
from sr11_exec import exec_cmd, exec_cmd_verified, get_live_ip

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
HTTP_PORT = 8999

def get_local_ip_for(target_ip):
    """Dynamically determine the host IP that routes to target_ip."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((target_ip, 80))
        return s.getsockname()[0]
    finally:
        s.close()

def main():
    target_ip = get_live_ip()
    print(f"[DEPLOY] Target FiiO SR11 IP: {target_ip}")

    host_ip = get_local_ip_for(target_ip)
    print(f"[DEPLOY] Host PC IP reaching target: {host_ip}")

    # Step 1: Package entire update into an atomic tar bundle with LF normalization
    bundle_tar = os.path.join(REPO_ROOT, "src", "zenstream_bundle.tar")
    print("[DEPLOY] Packaging update bundle (Web UI + scripts + icons)...")
    TEXT_EXTENSIONS = {'.cgi', '.sh', '.py', '.html', '.json', '.css', '.js', '.svg', '.conf', '.txt'}
    
    def add_tree_with_lf_normalization(tar, src_dir, arc_prefix):
        for root, dirs, files in os.walk(src_dir):
            if '__pycache__' in root:
                continue
            rel_path = os.path.relpath(root, src_dir)
            arc_dir = arc_prefix if rel_path == '.' else os.path.normpath(os.path.join(arc_prefix, rel_path)).replace('\\', '/')
            if rel_path != '.':
                ti = tarfile.TarInfo(name=arc_dir)
                ti.type = tarfile.DIRTYPE
                ti.mode = 0o755
                ti.mtime = int(time.time())
                tar.addfile(ti)
            for f in sorted(files):
                if f.endswith('.pyc') or f.startswith('._') or f == '.DS_Store':
                    continue
                file_path = os.path.join(root, f)
                arc_file = os.path.normpath(os.path.join(arc_dir, f)).replace('\\', '/')
                ext = os.path.splitext(f)[1]
                with open(file_path, 'rb') as fp:
                    content = fp.read()
                if ext in TEXT_EXTENSIONS:
                    content = content.replace(b'\r\n', b'\n')
                ti = tarfile.TarInfo(name=arc_file)
                ti.size = len(content)
                ti.mtime = int(time.time())
                if ext in {'.cgi', '.sh', '.py'}:
                    ti.mode = 0o755
                else:
                    ti.mode = 0o644
                tar.addfile(ti, io.BytesIO(content))

    with tarfile.open(bundle_tar, "w") as tar:
        add_tree_with_lf_normalization(tar, os.path.join(REPO_ROOT, "src", "www"), "www_patch")
        add_tree_with_lf_normalization(tar, os.path.join(REPO_ROOT, "src", "scripts"), "scripts")

    # Step 2: Start staging HTTP server
    print(f"[DEPLOY] Starting HTTP staging server on port {HTTP_PORT} (reaching via {host_ip})...")
    class StagingHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=os.path.join(REPO_ROOT, "src"), **kwargs)
        def log_message(self, format, *args):
            pass

    httpd = socketserver.TCPServer(("0.0.0.0", HTTP_PORT), StagingHandler)
    server_thread = threading.Thread(target=httpd.serve_forever)
    server_thread.daemon = True
    server_thread.start()
    time.sleep(0.5)

    try:
        # Step 3: Prepare remote directories
        print("[DEPLOY] Preparing remote directories...")
        exec_cmd("mkdir -p /usr/data/fiio/www_patch/cgi-bin /usr/data/fiio/www_patch/icons /usr/data/fiio/scripts /usr/data/fiio/db", host=target_ip)

        # Step 4: Download and unpack update bundle atomically
        print("[DEPLOY] Downloading and extracting bundle to /usr/data/fiio/...")
        commands = [
            f"wget -q -O /tmp/bundle.tar http://{host_ip}:{HTTP_PORT}/zenstream_bundle.tar",
            "tar -xf /tmp/bundle.tar -C /usr/data/fiio/",
            "chmod 755 /usr/data/fiio/scripts/* /usr/data/fiio/www_patch/cgi-bin/*",
            "cp -f /usr/data/fiio/www_patch/cgi-bin/api.cgi /usr/data/fiio/www_patch/api.cgi 2>/dev/null || true",
            "rm -f /tmp/bundle.tar",
            "[ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db || true",
            "[ -L /usr/data/fiio/song.db ] && rm -f /usr/data/fiio/song.db || true"
        ]

        batch_cmd = " && ".join(commands)
        stg_ok, stg_rc, stg_out = exec_cmd_verified(batch_cmd, timeout=45.0, host=target_ip)
        if not stg_ok:
            print(f"[FATAL] Staging failed on device (exit code {stg_rc})!")
            print(f"Details: {stg_out}")
            sys.exit(1)
        print("  [SUCCESS] All files staged on device.")

        # Step 7: Apply ZenStream init & bind-mounts
        print("[DEPLOY] Executing init_zenstream_system on device...")
        init_ok, init_rc, init_out = exec_cmd_verified("/usr/data/fiio/scripts/fiio-wifi-watchdog.sh init", timeout=20.0, host=target_ip)
        if not init_ok:
            print(f"[FATAL] init_zenstream_system failed (exit code {init_rc}): {init_out}")
            sys.exit(1)

        # Step 8: Restart Watchdog Daemon cleanly
        print("[DEPLOY] Restarting FiiO Wi-Fi Watchdog Daemon...")
        exec_cmd("killall fiio-wifi-watchdog.sh 2>/dev/null || true", host=target_ip)
        exec_cmd("setsid /usr/data/fiio/scripts/fiio-wifi-watchdog.sh daemon >/dev/null 2>&1 </dev/null &", host=target_ip)
        time.sleep(1.5)

        # Step 9: Live Verification
        print("\n[DEPLOY] === LIVE SYSTEM VERIFICATION ===")

        # 9a. Verify mount overlays
        mounts = exec_cmd("mount | grep -E 'www|usr/local/bin'", host=target_ip)
        print("[DEPLOY] Active Overlays:")
        overlay_lines = mounts.strip().splitlines()
        for line in overlay_lines:
            print(f"  {line}")

        required_overlays = ["api.cgi", "index.html", "fiio-usb-mount.sh", "fiio-music-indexer.py"]
        missing_overlays = [req for req in required_overlays if not any(req in line for line in overlay_lines)]
        if missing_overlays:
            print(f"[FATAL] Required overlays missing from mount table: {missing_overlays}")
            sys.exit(1)

        # 9b. Verify socket buffers & wireless power management
        rmem = exec_cmd("cat /proc/sys/net/core/rmem_max", host=target_ip).strip()
        wmem = exec_cmd("cat /proc/sys/net/core/wmem_max", host=target_ip).strip()
        wl_pm = exec_cmd("wl -i wlan0 PM 2>/dev/null || echo N/A", host=target_ip).strip()
        print(f"[DEPLOY] Audiophile Kernel Buffers: rmem_max={rmem}, wmem_max={wmem}")
        print(f"[DEPLOY] Broadcom Wi-Fi Power Save: {wl_pm} (0 = Disabled / Minimal Latency Mode)")

        # 9c. Verify mq_player Real-Time Scheduling
        raw_pids = exec_cmd("pidof mq_player", host=target_ip).strip().splitlines()
        pids = [l.strip() for l in raw_pids if l.strip().isdigit() or (l.strip() and all(c.isdigit() or c.isspace() for c in l.strip()))]
        if pids:
            pid = pids[-1].split()[0]
            chrt_info = exec_cmd(f"chrt -p {pid}", host=target_ip).strip()
            nice_info = exec_cmd(f"ps -o pid,nice,comm | grep {pid}", host=target_ip).strip()
            print(f"[DEPLOY] Audio Player Process (PID {pid}):")
            print(f"  {chrt_info}")
            print(f"  Nice level: {nice_info}")

        # 9d. Verify HTTP Endpoints
        print("[DEPLOY] Testing HTTP API Endpoints...")
        status_url = f"http://{target_ip}/cgi-bin/api.cgi?action=status"
        try:
            req = urllib.request.urlopen(status_url, timeout=4)
            st_data = json.loads(req.read().decode('utf-8'))
            print("  [OK] /cgi-bin/api.cgi?action=status:")
            print(f"       Device: {st_data.get('device')}")
            print(f"       Version: {st_data.get('version')}")
            print(f"       Network: {st_data.get('network', {}).get('name')} ({st_data.get('ip')})")
            print(f"       USB Mounted: {st_data.get('usb', {}).get('mounted')} ({st_data.get('usb', {}).get('name')})")
            print(f"       Song Count: {st_data.get('song_count')}")
        except Exception as e:
            print(f"[FATAL] Status endpoint verification failed: {e}")
            sys.exit(1)

        sig_url = f"http://{target_ip}/cgi-bin/api.cgi?action=signal_path"
        try:
            req = urllib.request.urlopen(sig_url, timeout=4)
            sig_data = json.loads(req.read().decode('utf-8'))
            print("  [OK] /cgi-bin/api.cgi?action=signal_path:")
            print(f"       Quality Badge: {sig_data.get('quality_badge')}")
            print(f"       ALSA Rate: {sig_data.get('alsa', {}).get('rate')}")
        except Exception as e:
            print(f"  [WARN] Signal path endpoint error: {e}")

        wifi_url = f"http://{target_ip}/cgi-bin/api.cgi?action=wifi_status"
        try:
            req = urllib.request.urlopen(wifi_url, timeout=4)
            wf_data = json.loads(req.read().decode('utf-8'))
            print("  [OK] /cgi-bin/api.cgi?action=wifi_status:")
            print(f"       State: {wf_data.get('state')}")
            print(f"       SSID: {wf_data.get('ssid')}")
            print(f"       IP: {wf_data.get('ip')}")
        except Exception as e:
            print(f"  [WARN] Wifi status endpoint error: {e}")

        print("\n============================================================")
        print(" [ALL SYSTEMS OPERATIONAL] FiiO SR11 Live Deployment Completed!")
        print(f" Web UI: http://{target_ip}/")
        print("============================================================")

    finally:
        if os.path.exists(bundle_tar):
            os.remove(bundle_tar)
        httpd.shutdown()

if __name__ == "__main__":
    main()
