#!/usr/bin/env python3
# =============================================================================
# FiiO SR11 ZenStream Edition - Telnet Deployment Engine
# =============================================================================
# Pure Python socket-based Telnet client (Python 3.8 - 3.13+ compatible).
# Eliminates telnetlib dependency and reliably verifies remote exit codes.
# =============================================================================

import socket, select, time, sys, os, re

IAC  = bytes([255]) # Interpret As Command
DONT = bytes([254])
DO   = bytes([253])
WONT = bytes([252])
WILL = bytes([251])

class PureTelnet:
    """
    Lightweight, robust Telnet client implementation using standard socket and select.
    Handles RFC 854 IAC negotiation and accurately captures remote shell exit codes.
    """
    def __init__(self, host, port=23, timeout=10):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setblocking(False)
        self.buf = bytearray()

    def _process_iac(self, data):
        """Processes and responds to Telnet IAC negotiation sequences."""
        res = bytearray()
        i = 0
        n = len(data)
        while i < n:
            if data[i:i+1] == IAC:
                if i + 1 >= n:
                    break
                cmd = data[i+1:i+2]
                if cmd in (DO, DONT, WILL, WONT):
                    if i + 2 >= n:
                        break
                    opt = data[i+2:i+3]
                    try:
                        if cmd == DO:
                            self.sock.sendall(IAC + WONT + opt)
                        elif cmd == WILL:
                            self.sock.sendall(IAC + DONT + opt)
                    except Exception:
                        pass
                    i += 3
                elif cmd == IAC:
                    res.append(255)
                    i += 2
                else:
                    i += 2
            else:
                res.append(data[i])
                i += 1
        return bytes(res)

    def read_until(self, expected_list, timeout=None):
        """Reads from socket until one of the expected substrings appears in buffer."""
        if timeout is None:
            timeout = self.timeout
        start = time.time()
        while time.time() - start < timeout:
            text = self.buf.decode('latin1', 'ignore')
            for exp in expected_list:
                if exp in text:
                    idx = text.index(exp) + len(exp)
                    chunk = text[:idx]
                    self.buf = bytearray(text[idx:].encode('latin1'))
                    return chunk
            r, _, _ = select.select([self.sock], [], [], 0.1)
            if r:
                try:
                    raw = self.sock.recv(4096)
                    if not raw:
                        break
                    clean = self._process_iac(raw)
                    self.buf.extend(clean)
                except Exception:
                    break
        return self.buf.decode('latin1', 'ignore')

    def write(self, data):
        """Sends data string or bytes to remote shell."""
        if isinstance(data, str):
            data = data.encode('utf-8')
        self.sock.sendall(data)

    def run_cmd_status(self, cmd, timeout=30):
        """
        Executes command on remote shell and captures exact exit code.
        Returns: (success: bool, exit_code: int, output: str)
        """
        # Strictly capture exit code in subshell on target device
        marker = "___EXIT_VAL:"
        full_cmd = f"({cmd}); __rc=$?; echo \"{marker}${{__rc}}___\"; unset __rc\n"
        self.write(full_cmd)

        start = time.time()
        output = ""
        while time.time() - start < timeout:
            chunk = self.read_until([marker], timeout=1)
            output += chunk
            if marker in output:
                rest = self.read_until(["___"], timeout=2)
                output += rest
                try:
                    val_str = output.split(marker)[1].split("___")[0].strip()
                    code = int(val_str)
                    return (code == 0, code, output)
                except (IndexError, ValueError) as e:
                    return (False, -1, f"Failed to parse exit status: {e}\n{output}")
        return (False, -2, f"Command timed out after {timeout}s: {cmd}\nOutput so far:\n{output}")

    def run_cmd(self, cmd, timeout=30):
        """Executes command and returns True only if remote exit code is 0."""
        success, code, output = self.run_cmd_status(cmd, timeout=timeout)
        if not success:
            print(f"[FAIL] Command failed (exit code {code}): {cmd}")
            if output:
                clean_lines = [l for l in output.splitlines() if not l.startswith("(__rc=")]
                print(f"[FAIL] Remote output: {' '.join(clean_lines[-3:])}")
            return False
        return True

    def close(self):
        """Closes socket connection safely."""
        try:
            self.sock.close()
        except Exception:
            pass


def deploy_runtime(device_ip, host_addr):
    """
    Executes full verified deployment manifest over Telnet connection.
    device_ip: IP or hostname of target FiiO SR11
    host_addr: <host_ip>:<http_port> serving local staging server
    """
    print(f"[INFO] Opening Telnet connection to {device_ip}:23...")
    tn = PureTelnet(device_ip, 23, timeout=10)

    try:
        # 1. Handshake & Authentication
        initial = tn.read_until(["login:", "Password:", "#", "$", ">"], timeout=6)
        if "login:" in initial:
            print("[INFO] Authenticating as root...")
            tn.write("root\n")
            pwd_check = tn.read_until(["Password:", "#", "$", ">"], timeout=4)
            if "Password:" in pwd_check:
                tn.write("root\n")
                tn.read_until(["#", "$", ">"], timeout=4)
        elif "Password:" in initial:
            tn.write("root\n")
            tn.read_until(["#", "$", ">"], timeout=4)

        print("[INFO] Shell prompt acquired. Preparing target directories...")

        prep_dirs = [
            "mkdir -p /www/cgi-bin /www/icons",
            "mkdir -p /usr/data/fiio/www_patch/cgi-bin /usr/data/fiio/www_patch/icons",
            "mkdir -p /usr/local/bin /usr/data/fiio/scripts"
        ]
        for d in prep_dirs:
            if not tn.run_cmd(d):
                raise RuntimeError(f"Directory preparation failed: {d}")

        # 2. Runtime Manifest: (Source on staging server, Target path, is_executable, syntax_check_type)
        manifest = [
            # Web UI Assets
            ("/www/index.html", "/www/index.html", False, None),
            ("/www/index.html", "/usr/data/fiio/www_patch/index.html", False, None),
            ("/www/kiosk.html", "/www/kiosk.html", False, None),
            ("/www/kiosk.html", "/usr/data/fiio/www_patch/kiosk.html", False, None),
            ("/www/manifest.json", "/www/manifest.json", False, None),
            ("/www/manifest.json", "/usr/data/fiio/www_patch/manifest.json", False, None),
            ("/www/icon.svg", "/www/icon.svg", False, None),
            ("/www/icon.svg", "/usr/data/fiio/www_patch/icon.svg", False, None),
            # API CGI
            ("/www/cgi-bin/api.cgi", "/www/cgi-bin/api.cgi", True, "sh"),
            ("/www/cgi-bin/api.cgi", "/usr/data/fiio/www_patch/cgi-bin/api.cgi", True, "sh"),
            # Audio & Hardware Scripts
            ("/scripts/fiio-platform.sh", "/usr/local/bin/fiio-platform.sh", True, "sh"),
            ("/scripts/fiio-platform.sh", "/usr/data/fiio/scripts/fiio-platform.sh", True, "sh"),
            ("/scripts/fiio-apply-config.sh", "/usr/local/bin/fiio-apply-config.sh", True, "sh"),
            ("/scripts/fiio-apply-config.sh", "/usr/data/fiio/scripts/fiio-apply-config.sh", True, "sh"),
            ("/scripts/fiio-audio-arbiter.sh", "/usr/local/bin/fiio-audio-arbiter.sh", True, "sh"),
            ("/scripts/fiio-audio-arbiter.sh", "/usr/data/fiio/scripts/fiio-audio-arbiter.sh", True, "sh"),
            ("/scripts/fiio-naa-backend.sh", "/usr/local/bin/fiio-naa-backend.sh", True, "sh"),
            ("/scripts/fiio-naa-backend.sh", "/usr/data/fiio/scripts/fiio-naa-backend.sh", True, "sh"),
            ("/scripts/fiio-squeezelite-backend.sh", "/usr/local/bin/fiio-squeezelite-backend.sh", True, "sh"),
            ("/scripts/fiio-squeezelite-backend.sh", "/usr/data/fiio/scripts/fiio-squeezelite-backend.sh", True, "sh"),
            ("/scripts/fiio-local-player.sh", "/usr/local/bin/fiio-local-player.sh", True, "sh"),
            ("/scripts/fiio-local-player.sh", "/usr/data/fiio/scripts/fiio-local-player.sh", True, "sh"),
            ("/scripts/fiio-music-indexer.py", "/usr/local/bin/fiio-music-indexer.py", True, "py"),
            ("/scripts/fiio-music-indexer.py", "/usr/data/fiio/scripts/fiio-music-indexer.py", True, "py"),
            ("/scripts/fiio-music-indexer.sh", "/usr/local/bin/fiio-music-indexer.sh", True, "sh"),
            ("/scripts/fiio-music-indexer.sh", "/usr/data/fiio/scripts/fiio-music-indexer.sh", True, "sh"),
            ("/scripts/fiio-cover-extract.py", "/usr/local/bin/fiio-cover-extract.py", True, "py"),
            ("/scripts/fiio-cover-extract.py", "/usr/data/fiio/scripts/fiio-cover-extract.py", True, "py"),
            ("/scripts/fiio-cover-precache.py", "/usr/local/bin/fiio-cover-precache.py", True, "py"),
            ("/scripts/fiio-cover-precache.py", "/usr/data/fiio/scripts/fiio-cover-precache.py", True, "py"),
            ("/scripts/fiio-usb-mount.sh", "/usr/local/bin/fiio-usb-mount.sh", True, "sh"),
            ("/scripts/fiio-usb-mount.sh", "/usr/data/fiio/scripts/fiio-usb-mount.sh", True, "sh"),
            ("/scripts/fiio-ram-preload.sh", "/usr/local/bin/fiio-ram-preload.sh", True, "sh"),
            ("/scripts/fiio-ram-preload.sh", "/usr/data/fiio/scripts/fiio-ram-preload.sh", True, "sh"),
            ("/scripts/fiio-bluetooth-init.sh", "/usr/local/bin/fiio-bluetooth-init.sh", True, "sh"),
            ("/scripts/fiio-bluetooth-init.sh", "/usr/data/fiio/scripts/fiio-bluetooth-init.sh", True, "sh"),
            ("/scripts/fiio-bluetooth-monitor.py", "/usr/local/bin/fiio-bluetooth-monitor.py", True, "py"),
            ("/scripts/fiio-bluetooth-monitor.py", "/usr/data/fiio/scripts/fiio-bluetooth-monitor.py", True, "py"),
            ("/scripts/wifi-scan.py", "/usr/local/bin/wifi-scan.py", True, "py"),
            ("/scripts/wifi-scan.py", "/usr/data/fiio/scripts/wifi-scan.py", True, "py"),
            ("/scripts/wifi-scan.sh", "/usr/local/bin/wifi-scan.sh", True, "sh"),
            ("/scripts/wifi-scan.sh", "/usr/data/fiio/scripts/wifi-scan.sh", True, "sh"),
            ("/scripts/fiio-config-validator.py", "/usr/local/bin/fiio-config-validator.py", True, "py"),
            ("/scripts/fiio-config-validator.py", "/usr/data/fiio/scripts/fiio-config-validator.py", True, "py"),
            ("/scripts/fiio-sr11-display.py", "/usr/local/bin/fiio-sr11-display.py", True, "py"),
            ("/scripts/fiio-sr11-display.py", "/usr/data/fiio/scripts/fiio-sr11-display.py", True, "py"),
            ("/scripts/fiio-sr11-display.sh", "/usr/local/bin/fiio-sr11-display.sh", True, "sh"),
            ("/scripts/fiio-sr11-display.sh", "/usr/data/fiio/scripts/fiio-sr11-display.sh", True, "sh"),
            ("/scripts/fiio-wifi-watchdog.sh", "/usr/local/bin/fiio-wifi-watchdog.sh", True, "sh"),
            ("/scripts/fiio-wifi-watchdog.sh", "/usr/data/fiio/scripts/fiio-wifi-watchdog.sh", True, "sh"),
            ("/scripts/fiio-system-tune.sh", "/usr/local/bin/fiio-system-tune.sh", True, "sh"),
            ("/scripts/fiio-system-tune.sh", "/usr/data/fiio/scripts/fiio-system-tune.sh", True, "sh"),
            ("/scripts/fiio-migrate-legacy.sh", "/usr/local/bin/fiio-migrate-legacy.sh", True, "sh"),
            ("/scripts/fiio-migrate-legacy.sh", "/usr/data/fiio/scripts/fiio-migrate-legacy.sh", True, "sh"),
            ("/scripts/fiio-dac-detect.sh", "/usr/local/bin/fiio-dac-detect.sh", True, "sh"),
            ("/scripts/fiio-dac-detect.sh", "/usr/data/fiio/scripts/fiio-dac-detect.sh", True, "sh"),
            ("/scripts/airplay-detect-dac.sh", "/usr/local/bin/airplay-detect-dac.sh", True, "sh"),
            ("/scripts/airplay-detect-dac.sh", "/usr/data/fiio/scripts/airplay-detect-dac.sh", True, "sh"),
        ]

        print(f"[INFO] Deploying {len(manifest)} runtime files...")
        # Stage persistent /usr/data/fiio/* entries first so RO SquashFS targets
        # (/www/*, /usr/local/bin/*) can fall back to bind-mounting them.
        ordered_manifest = sorted(
            manifest,
            key=lambda item: 0 if item[1].startswith("/usr/data/") else 1,
        )
        for src_rel, dst_path, is_exec, syntax_type in ordered_manifest:
            if dst_path.startswith("/www/"):
                persist_path = "/usr/data/fiio/www_patch/" + dst_path[len("/www/"):]
            elif dst_path.startswith("/usr/local/bin/"):
                persist_path = "/usr/data/fiio/scripts/" + dst_path[len("/usr/local/bin/"):]
            else:
                persist_path = None

            if persist_path:
                # On SquashFS firmware (/www and /usr/local/bin are RO), write directly
                # only when writable or already bind-mounted; otherwise bind-mount the
                # persistent copy if the RO target file exists.
                ro_cmd = (
                    f"if [ -w {dst_path} ] || ([ ! -e {dst_path} ] && [ -w $(dirname {dst_path}) ]); then "
                    f"wget -q -O {dst_path} http://{host_addr}{src_rel}; "
                    f"elif [ -f {persist_path} ] && [ -e {dst_path} ]; then "
                    f"umount {dst_path} 2>/dev/null || true; "
                    f"mount -o bind {persist_path} {dst_path}; "
                    f"elif [ -f {persist_path} ]; then true; "
                    f"else false; fi"
                )
                if not tn.run_cmd(ro_cmd):
                    raise RuntimeError(f"Overlay/download failed: {src_rel} -> {dst_path}")
                # Check syntax/exec on the effective path (persist_path if dst_path doesn't exist on RO squashfs)
                check_path = f"$([ -e {dst_path} ] && echo {dst_path} || echo {persist_path})"
                if not tn.run_cmd(f"[ -s {check_path} ]"):
                    raise RuntimeError(f"File verification failed (empty or missing): {dst_path}")
                if is_exec:
                    tn.run_cmd(f"chmod 755 {persist_path} 2>/dev/null || true; if [ -w {dst_path} ]; then chmod 755 {dst_path}; fi")
                    if not tn.run_cmd(f"[ -x {check_path} ]"):
                        raise RuntimeError(f"Executable check failed: {dst_path}")
                if syntax_type == "sh":
                    if not tn.run_cmd(f"sh -n {check_path}"):
                        raise RuntimeError(f"Shell syntax check failed on target: {dst_path}")
                elif syntax_type == "py":
                    if not tn.run_cmd(f"if command -v python3 >/dev/null 2>&1; then python3 -m py_compile {check_path}; else true; fi"):
                        raise RuntimeError(f"Python compilation failed on target: {dst_path}")
                continue

            download_cmd = f"wget -q -O {dst_path} http://{host_addr}{src_rel}"
            if not tn.run_cmd(download_cmd):
                raise RuntimeError(f"Download failed: {src_rel} -> {dst_path}")

            # Verify file exists and non-empty
            if not tn.run_cmd(f"[ -s {dst_path} ]"):
                raise RuntimeError(f"File verification failed (empty or missing): {dst_path}")

            # Verify executable permissions
            if is_exec:
                if not tn.run_cmd(f"chmod 755 {dst_path} && [ -x {dst_path} ]"):
                    raise RuntimeError(f"chmod 755 failed: {dst_path}")

            # Verify file syntax on target
            if syntax_type == "sh":
                if not tn.run_cmd(f"sh -n {dst_path}"):
                    raise RuntimeError(f"Shell syntax check failed on target: {dst_path}")
            elif syntax_type == "py":
                # Validate python compilation if python3 binary is available
                if not tn.run_cmd(f"if command -v python3 >/dev/null 2>&1; then python3 -m py_compile {dst_path}; else true; fi"):
                    raise RuntimeError(f"Python compilation failed on target: {dst_path}")

        # 3. Deploy UI Icons Package (safe on both RW rootfs and RO SquashFS)
        print("[INFO] Deploying and unpacking UI icon package...")
        icon_cmd = (
            f"wget -q -O /tmp/icons.tar.gz http://{host_addr}/icons.tar.gz && "
            "tar -xzf /tmp/icons.tar.gz -C /usr/data/fiio/www_patch/ && "
            "if [ -w /www/icons ] || ([ ! -e /www/icons ] && [ -w /www ]); then "
            "tar -xzf /tmp/icons.tar.gz -C /www/; "
            "elif [ -d /www/icons ]; then "
            "umount /www/icons 2>/dev/null || true; "
            "mount -o bind /usr/data/fiio/www_patch/icons /www/icons; "
            "fi && "
            "rm -f /tmp/icons.tar.gz"
        )
        if not tn.run_cmd(icon_cmd):
            raise RuntimeError("Icon package transfer or extraction failed")
        if not tn.run_cmd("[ -d /usr/data/fiio/www_patch/icons ] && [ $(ls -1 /usr/data/fiio/www_patch/icons | wc -l) -gt 20 ]"):
            raise RuntimeError("Icon directory verification failed")

        # 4. Deploy Udev Rules & Systemd Units (Platform capability-aware)
        print("[INFO] Checking for udev rule support...")
        if tn.run_cmd("[ -d /etc/udev/rules.d ]"):
            udev_files = [
                ("/etc/udev/rules.d/99-fiio-usb-storage.rules", "/etc/udev/rules.d/99-fiio-usb-storage.rules"),
                ("/etc/udev/rules.d/99-fiio-usb-audio.rules", "/etc/udev/rules.d/99-fiio-usb-audio.rules")
            ]
            for src_rel, dst_path in udev_files:
                if not tn.run_cmd(f"wget -q -O {dst_path} http://{host_addr}{src_rel} && [ -s {dst_path} ]"):
                    raise RuntimeError(f"Failed to deploy udev rule: {dst_path}")
            tn.run_cmd("if command -v udevadm >/dev/null 2>&1; then udevadm control --reload-rules; fi")
        else:
            # Fallback for Busybox mdev
            if tn.run_cmd("[ -f /etc/mdev.conf ]"):
                mdev_entry = "sd[a-z][0-9]* 0:0 660 */usr/local/bin/fiio-usb-mount.sh $ACTION $MDEV"
                tn.run_cmd(f"grep -q 'fiio-usb-mount.sh' /etc/mdev.conf || echo '{mdev_entry}' >> /etc/mdev.conf")
            else:
                print("[SKIP] Neither /etc/udev/rules.d nor /etc/mdev.conf found. Skipping hotplug device rules.")

        print("[INFO] Checking for systemd configuration support...")
        if tn.run_cmd("[ -d /etc/systemd/system ]"):
            systemd_files = [
                ("/etc/systemd/system/fiio-zram.service", "/etc/systemd/system/fiio-zram.service"),
                ("/etc/systemd/system/fiio-cover-precache.service", "/etc/systemd/system/fiio-cover-precache.service"),
                ("/etc/systemd/system/fiio-bluetooth-init.service", "/etc/systemd/system/fiio-bluetooth-init.service"),
                ("/etc/systemd/system/fiio-bluetooth-monitor.service", "/etc/systemd/system/fiio-bluetooth-monitor.service"),
                ("/etc/systemd/system/fiio-wifi-watchdog.service", "/etc/systemd/system/fiio-wifi-watchdog.service"),
                ("/etc/systemd/system/fiio-usb-mount@.service", "/etc/systemd/system/fiio-usb-mount@.service"),
                ("/etc/systemd/system/fiio-audio-reconfigure.service", "/etc/systemd/system/fiio-audio-reconfigure.service"),
                ("/etc/systemd/system/mpd.service.d/override.conf", "/etc/systemd/system/mpd.service.d/override.conf"),
                ("/etc/systemd/system.conf.d/10-audiophile-isolation.conf", "/etc/systemd/system.conf.d/10-audiophile-isolation.conf")
            ]
            for src_rel, dst_path in systemd_files:
                if not tn.run_cmd(f"mkdir -p $(dirname {dst_path}) && wget -q -O {dst_path} http://{host_addr}{src_rel} && [ -s {dst_path} ]"):
                    raise RuntimeError(f"Failed to deploy required systemd unit: {dst_path}")
            tn.run_cmd("systemctl daemon-reload 2>/dev/null || true")
        else:
            print("[SKIP] Target does not use systemd (embedded Busybox init detected). Skipping systemd units.")

        # 5. Initialize Hardware Capabilities and Safe Audio Configuration
        print("[INFO] Initializing hardware capability detection and applying initial tuning...")
        if not tn.run_cmd("/usr/local/bin/fiio-migrate-legacy.sh"):
            raise RuntimeError("Legacy runtime migration failed (/usr/local/bin/fiio-migrate-legacy.sh)")

        if not tn.run_cmd("/usr/local/bin/fiio-platform.sh"):
            print("[WARN] fiio-platform.sh returned non-zero, using fail-safe mode")

        if not tn.run_cmd("/usr/local/bin/fiio-apply-config.sh"):
            raise RuntimeError("Initial audio configuration apply failed (/usr/local/bin/fiio-apply-config.sh)")

        # 6. Apply Unified Audiophile Kernel Buffers & System Tuning (Single Source of Truth)
        print("[INFO] Applying unified kernel buffers and system tuning via fiio-system-tune.sh...")
        if not tn.run_cmd("/usr/local/bin/fiio-system-tune.sh"):
            print("[WARN] fiio-system-tune.sh returned non-zero, applying fallback tuning...")
            fallback_opts = [
                "echo 8388608 > /proc/sys/net/core/rmem_max 2>/dev/null || true",
                "echo 8388608 > /proc/sys/net/core/wmem_max 2>/dev/null || true",
                "echo 262144 > /proc/sys/net/core/rmem_default 2>/dev/null || true",
                "echo 262144 > /proc/sys/net/core/wmem_default 2>/dev/null || true",
                "echo 60 > /proc/sys/vm/swappiness 2>/dev/null || true",
                "for d in /sys/block/sd*/queue/read_ahead_kb; do [ -f \"$d\" ] && echo 512 > \"$d\"; done 2>/dev/null || true",
                "sync"
            ]
            for opt in fallback_opts:
                tn.run_cmd(opt)

        print("[SUCCESS] All files and audiophile configurations verified and active!")
    finally:
        tn.close()


def main():
    device = os.environ.get("DEVICE_IP", sys.argv[1] if len(sys.argv) > 1 else "sr11.local")
    host = os.environ.get("HOST_ADDR", sys.argv[2] if len(sys.argv) > 2 else "127.0.0.1:8999")
    try:
        deploy_runtime(device, host)
    except Exception as e:
        print(f"\n[ERROR] Deployment failed: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
