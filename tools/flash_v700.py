#!/usr/bin/env python3
"""
FiiO SR11 ZenStream V700 — Network OTA Flasher (vendor flow, audit-fixed)

Streams the official-style OTA layout (ota_config.in + ota_v700/ chunks) over
LAN HTTP into the vendor updater (/etc/ota_bin/network_ota_update.sh), which
flashes rootfs+kernel with its own hash-chain checks.

Audit fixes (SECURITY_AUDIT_V700_FLASH_TOOLS.md, 2026-11-15):
  F5  preflight now validates the FULL server layout before touching the
      device: ota_config.in content, ota_v700.ok sentinel, ota_update.in
      parsed, and every rootfs/kernel chunk HEAD-checked against its
      expected size (1 MiB chunks, last one the remainder).
  F7  /etc/ota_info ota_version is bind-mounted to 678 — a value BELOW the
      server's current_version (700) on purpose: vendor's
      local_get_current_version() reads ota_version from /etc/ota_info and
      refuses to run when current >= server version (also allows re-flashing
      700 -> 700). Documented here instead of being a mystery constant; the
      vendor "ota not update" exit is now reported as a no-op, not a failure.
  F6/F8 device commands use a completion marker (___ZS_DONE_<rc>___) so long
      transfers can't be cut off by a read timeout; no bare except; reads
      verified via marker instead of one blind recv().

Staging the HTTP server layout (zip has main_os/ota_v700/, vendor wants
<site>/ota_v700/):
    python3 tools/stage_ota_http.py FiiO_SR11_ZenStream_V700_Custom_OTA.zip
    python3 -m http.server 8765 --directory ota_http
"""
import argparse
import hashlib
import re
import socket
import sys
import time
import urllib.request

DEVICE_IP = "192.168.1.221"
HOST_IP = "192.168.1.198"
PORT = 8765

# F7: device-side ota_version must be < server current_version for the vendor
# updater to proceed. 678 (the last vendor build) satisfies 678 < 700 and
# allows repeat flashes of the same V700 build.
DEVICE_OTA_VERSION = 678
SERVER_VERSION = "700"

MARKER = "___ZS_DONE_"
MARKER_RE = re.compile(r"___ZS_DONE_(\d+)___")
VERSION_RE = re.compile(r"(?m)^(\d{3,4})\s*$")
CHUNK = 1048576


def extract_version(out: str):
    m = VERSION_RE.search(out)
    return m.group(1) if m else None


def http_get(url: str, timeout: float = 5) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as res:
        return res.read()


def http_head_size(url: str, timeout: float = 5) -> int:
    req = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return int(res.headers.get("Content-Length", 0))


def parse_ota_update(data: bytes):
    """Parse ota_update.in -> list of {type,name,size,md5}."""
    imgs, cur = [], None
    for raw in data.decode("utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip()
        if key == "ota_version":
            continue
        if key == "img_type":
            cur = {"type": val}
            imgs.append(cur)
        elif cur is not None and key in ("img_name", "img_size", "img_md5"):
            cur[key.replace("img_", "")] = int(val) if key == "img_size" else val
    for img in imgs:
        for k in ("name", "size", "md5"):
            if k not in img:
                raise ValueError(f"ota_update.in missing img_{k}")
    return imgs


def preflight(host_ip: str, port: int, server_version: str = SERVER_VERSION) -> list:
    """F5: full server layout validation before touching the device."""
    base = f"http://{host_ip}:{port}"
    print("[*] Preflight — validating OTA server layout ...")

    cfg = http_get(f"{base}/ota_config.in").decode("utf-8", errors="replace")
    m = re.search(r"current_version=(\d+)", cfg)
    if not m or m.group(1) != server_version:
        print(f"  [FATAL] ota_config.in has current_version={m.group(1) if m else '?'} "
              f"(expected {server_version}) — wrong build on server.")
        sys.exit(1)
    print(f"  [+] ota_config.in: current_version={m.group(1)}")

    ok_url = f"{base}/ota_v{server_version}/ota_v{server_version}.ok"
    http_get(ok_url)
    print(f"  [+] ota_v{server_version}/ota_v{server_version}.ok sentinel present")

    upd = http_get(f"{base}/ota_v{server_version}/ota_update.in")
    imgs = parse_ota_update(upd)
    print(f"  [+] ota_update.in parsed: {len(imgs)} image(s)")

    for img in imgs:
        n_chunks = (img["size"] + CHUNK - 1) // CHUNK

        # Vendor hash-chain naming (network_ota_update.sh download loop):
        #   name(chunk 0)        = img_md5          (chain seed)
        #   name(chunk i >= 1)   = content_md5(chunk i-1)
        # content_md5(chunk i)  = line (i+1) of ota_md5_<img>.<img_md5>
        md5_list = http_get(
            f"{base}/ota_v{server_version}/ota_md5_{img['name']}.{img['md5']}"
        ).decode("ascii").split()
        if len(md5_list) != n_chunks:
            print(f"  [FATAL] ota_md5 list for {img['name']}: {len(md5_list)} entries, "
                  f"expected {n_chunks} chunks")
            sys.exit(1)

        total = 0
        for i in range(n_chunks):
            expect_size = min(CHUNK, img["size"] - i * CHUNK)
            chain_name = img["md5"] if i == 0 else md5_list[i - 1]
            name = f"{img['name']}.{i:04d}.{chain_name}"
            url = f"{base}/ota_v{server_version}/{name}"
            got = http_head_size(url)
            if got != expect_size:
                print(f"  [FATAL] chunk {name}: server {got} bytes, expected {expect_size}")
                sys.exit(1)
            # content check too — server is localhost, transfer is cheap
            content_md5 = hashlib.md5(http_get(url)).hexdigest()
            if content_md5 != md5_list[i]:
                print(f"  [FATAL] chunk {name}: content md5 {content_md5}, "
                      f"expected {md5_list[i]}")
                sys.exit(1)
            total += got
        if total != img["size"]:
            print(f"  [FATAL] {img['name']}: chunk total {total} != declared {img['size']}")
            sys.exit(1)
        print(f"  [+] {img['name']}: {n_chunks} chunks, {total} bytes — "
              f"hash-chain + per-chunk md5 verified (image md5 {img['md5'][:8]}...)")

    return imgs


def connect_telnet(host: str, timeout: int = 10) -> socket.socket:
    s = socket.socket()
    s.settimeout(timeout)
    s.connect((host, 23))
    time.sleep(0.3)
    s.sendall(b"\n")
    init = b""
    while b"#" not in init and b"$" not in init:
        try:
            chunk = s.recv(1024)
            if not chunk:
                break
            init += chunk
            if b"login:" in init or b"Login:" in init:
                s.sendall(b"root\n")
                init = b""
            elif b"Password:" in init or b"password:" in init:
                s.sendall(b"root\n")
                init = b""
        except socket.timeout:
            break
    return s


def run_cmd(s: socket.socket, cmd: str, deadline: float = 60.0):
    """F6: completion-marker based command runner (see autonomous_flash_v700.py).
    Marker is re-checked every poll, even when recv idles."""
    s.settimeout(1.0)
    payload = f"({cmd}; echo {MARKER}$?___)\n"
    s.sendall(payload.encode("utf-8"))
    buf = ""
    start = time.time()
    last_data = start
    while time.time() - start < deadline:
        m = MARKER_RE.search(buf)
        if m:
            return buf, int(m.group(1))
        try:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk.decode("utf-8", errors="replace")
            last_data = time.time()
        except socket.timeout:
            if time.time() - last_data > max(15.0, deadline):
                break
    return buf, None


def flash_device(device_ip: str, host_ip: str, port: int, imgs: list, server_version: str = SERVER_VERSION) -> None:
    print(f"[*] Connecting to SR11 at {device_ip}:23 ...")
    s = connect_telnet(device_ip)
    out, rc = run_cmd(s, "cat /etc/product_version/version.in")
    print(f"[+] Current device version: {extract_version(out) or '?'}")

    # F7: bind-mount an ota_info whose ota_version < server_version so the
    # vendor updater proceeds (and same-version re-flash works). Ephemeral —
    # the bind-mount vanishes on reboot, no persistent config touched.
    setup_cmd = (
        "killall mq_player 2>/dev/null; true; "
        "rm -rf /tmp/ota* /tmp/ota_wget_msg; "
        "cat << 'EOF' > /tmp/ota_info\n"
        f"ota_version={DEVICE_OTA_VERSION}\n"
        f"ota_site=http://{host_ip}:{port}\n"
        "type=user\n"
        "EOF\n"
        "umount /etc/ota_info 2>/dev/null; true; "
        "mount --bind /tmp/ota_info /etc/ota_info && cat /etc/ota_info\n"
    )
    print(f"[*] Configuring OTA site via bind-mount (ota_version={DEVICE_OTA_VERSION} < {server_version} gate) ...")
    out, rc = run_cmd(s, setup_cmd, deadline=30.0)
    if rc != 0 or "ota_site" not in out:
        print(f"  [FATAL] bind-mount failed (rc={rc}). Device untouched, aborting.")
        s.close()
        sys.exit(1)

    print("\n" + "=" * 60)
    print("[*] STARTING NETWORK OTA FLASH (DO NOT DISCONNECT POWER!) ...")
    print("=" * 60 + "\n")

    out, rc = run_cmd(s, "sh /etc/ota_bin/network_ota_update.sh", deadline=900.0)
    # Connection may drop mid-run if the device reboots itself; fall back to
    # whatever output we captured.
    buf = out.replace("\r", "")
    print(buf)  # full vendor log

    if "ota update ok" in buf or "rootfs update done" in buf:
        flash_ok = True
    elif "ota not update" in buf or "version_is_new" in buf:
        print("\n[*] Vendor reports server version is not newer than device — "
              "nothing flashed, no reboot needed.")
        run_cmd(s, "umount /etc/ota_info 2>/dev/null; true")
        s.close()
        return
    else:
        flash_ok = False

    if not flash_ok or rc != 0:
        print(f"\n[-] FLASH FAILED or incomplete (rc={rc}). Cleaning bind-mount and refusing to reboot.")
        run_cmd(s, "umount /etc/ota_info 2>/dev/null; rm -f /tmp/ota_info 2>/dev/null; true")
        s.close()
        sys.exit(1)

    print("\n" + "=" * 60)
    print("[+] FLASH VERIFIED SUCCESSFUL! ISSUING REBOOT ...")
    print("=" * 60 + "\n")

    # N77: the old raw `sendall(b"reboot\n")` could return while the device
    # never actually rebooted (command swallowed). Use the marker-based
    # run_cmd so we get the real completion; a dropped connection at reboot
    # time is fine and expected.
    try:
        _out, reboot_rc = run_cmd(s, "reboot", deadline=30.0)
        print(f"[*] reboot command completed (rc={reboot_rc})")
    except Exception as exc:  # connection drop during reboot is expected
        print(f"[*] connection closed during reboot (expected): {exc}")
    try:
        s.close()
    except Exception:
        pass

    print("[*] Device is rebooting. Waiting 45 seconds before probing ...")
    time.sleep(45)

    reboot_ok = False
    for attempt in range(30):
        probe = socket.socket()
        probe.settimeout(2.0)
        try:
            probe.connect((device_ip, 23))
            probe.close()
            print(f"[+] Device responded on port 23 at attempt {attempt + 1}!")
            reboot_ok = True
            break
        except Exception:
            time.sleep(2.0)

    if not reboot_ok:
        print("[-] Device not responding yet. Please check LAN LED.")
        sys.exit(1)

    time.sleep(3.0)
    s2 = connect_telnet(device_ip)
    out, rc = run_cmd(
        s2,
        "cat /etc/product_version/version.in; uptime; ps | head -30",
        deadline=30.0,
    )
    s2.close()
    print("\n" + "=" * 60)
    print("[+] POST-FLASH DEVICE VERIFICATION:")
    print("=" * 60)
    print("\n".join(l for l in out.splitlines() if MARKER not in l))
    # N77: success used to be printed regardless of the version that came
    # back — a device rebooting into its OLD firmware still exited 0.
    ver = extract_version(out)
    if ver != server_version:
        print(f"\n[-] POST-FLASH VERSION MISMATCH: device reports {ver!r}, expected {server_version}. "
              f"Reporting FAILURE.")
        sys.exit(1)
    print(f"[+] Device confirmed running V{server_version}.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--device-ip", default=DEVICE_IP)
    ap.add_argument("--host-ip", default=HOST_IP)
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--version", default=SERVER_VERSION)
    args = ap.parse_args()

    imgs = preflight(args.host_ip, args.port, args.version)
    flash_device(args.device_ip, args.host_ip, args.port, imgs, args.version)


if __name__ == "__main__":
    main()
