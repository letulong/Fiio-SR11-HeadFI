#!/usr/bin/env python3
# =============================================================================
# FiiO SR11 ZenStream — Live "NAA" LCD Patch Deployer v2 (no reflash, reversible)
# =============================================================================
# Uploads a patched mq_ui, bind-mounts it over /usr/bin/mq_ui, restarts mq_ui,
# and installs a SELF-HEALING hook into the wifi-watchdog daemon loop so the
# bind-mount is restored within ~5s after every reboot. Also restores
# audio_mode=naa + SYSCONFIG.WORK_MODE=11 so the vendor boot chain lands in
# NAA mode and the LCD keeps showing "NAA".
#
# Verified live on hardware (2026-10-25): knob menu AND main screen show NAA.
#
# Requirements: device root FTP (21) and telnet (23) reachable — same access
# model as tools/deploy_client.py / tools/deploy_to_device.py.
#
# Usage:
#   python3 tools/lcd_naa_deploy.py 192.168.1.73 [path/to/mq_ui_patched]
#        [--rollback]   restore stock mq_ui, remove watchdog hook
#
# Manual rollback on device:
#   sh /tmp/naa_rollback.sh   (uploaded by this tool)
# =============================================================================
import ftplib
import io
import sys
import hashlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deploy_client import PureTelnet

REMOTE_TMP = "/usr/data/fiio/patch"
REMOTE_BIN = f"{REMOTE_TMP}/mq_ui_naa"
WD = "/usr/data/fiio/scripts/fiio-wifi-watchdog.sh"

HOOK_SH = f"""#!/bin/sh
set -e
if grep -q mq_ui_naa "{WD}"; then echo HOOK_ALREADY; exit 0; fi
kill $(pgrep -f "fiio-wifi-watchdog.sh daemon") 2>/dev/null || true
sleep 1
cp "{WD}" "{WD}.bak_naa"
sed -i '/^        watchdog_cycle$/a\\
        # [mq_ui_naa] self-healing NAA LCD patch: re-bind after reboot\\
        if [ -f {REMOTE_BIN} ] \\&\\& ! grep -q " /usr/bin/mq_ui " /proc/mounts 2>/dev/null; then mount --bind {REMOTE_BIN} /usr/bin/mq_ui 2>/dev/null \\&\\& killall mq_ui 2>/dev/null; fi' "{WD}"
sh -n "{WD}" || {{ cp "{WD}.bak_naa" "{WD}"; echo SYNTAX_ERR; exit 1; }}
echo "naa" > /usr/data/fiio/audio_mode
sqlite3 /usr/data/fiio/db/sysconfig.db "UPDATE SYSCONFIG SET WORK_MODE=11 WHERE ID=1;"
nohup sh "{WD}" daemon >/dev/null 2>&1 &
sleep 2
pgrep -f "fiio-wifi-watchdog.sh daemon" >/dev/null && echo WATCHDOG_RUNNING
echo HOOK_INSTALLED
"""

ROLLBACK_SH = f"""#!/bin/sh
if [ -f "{WD}.bak_naa" ]; then
    kill $(pgrep -f "fiio-wifi-watchdog.sh daemon") 2>/dev/null || true
    sleep 1
    cp "{WD}.bak_naa" "{WD}"
    nohup sh "{WD}" daemon >/dev/null 2>&1 &
fi
umount /usr/bin/mq_ui 2>/dev/null
killall mq_ui 2>/dev/null
echo ROLLBACK_DONE
"""


def telnet_shell(host, cmds, wait=1.2):
    tn = PureTelnet(host, 23, timeout=10)
    try:
        initial = tn.read_until(["login:", "Password:", "#", "$", ">"], timeout=6)
        if "login:" in initial:
            tn.write("root\n")
            p = tn.read_until(["Password:", "#", "$", ">"], timeout=4)
            if "Password:" in p:
                tn.write("root\n")
                tn.read_until(["#", "$", ">"], timeout=4)
        elif "Password:" in initial:
            tn.write("root\n")
            tn.read_until(["#", "$", ">"], timeout=4)
        out = ""
        for c in cmds:
            _ok, _rc, chunk_out = tn.run_cmd_status(c, timeout=max(15, int(wait * 10)))
            out += chunk_out
        return out
    finally:
        tn.close()


def main():
    host = None
    local_bin = None
    rollback = "--rollback" in sys.argv
    for a in sys.argv[1:]:
        if not a.startswith("--"):
            if host is None:
                host = a
            elif local_bin is None:
                local_bin = a
    if not host:
        print(__doc__)
        sys.exit(2)
    if not local_bin:
        local_bin = "/tmp/mq_ui_naa"

    if rollback:
        print(telnet_shell(host, ["sh /tmp/naa_rollback.sh 2>/dev/null || echo NO_SCRIPT",
                                  "md5sum /usr/bin/mq_ui"]))
        print("[i] Rolled back to stock mq_ui + watchdog (verify md5 = "
              "577960ff70fe1a63438dcb61b4084a3b).")
        return

    md5 = hashlib.md5(open(local_bin, "rb").read()).hexdigest()
    print(f"[*] Uploading {local_bin} (md5 {md5}) to {host}:{REMOTE_BIN}")

    ftp = ftplib.FTP(host, timeout=10)
    ftp.login("root", "root")
    try:
        ftp.mkd(REMOTE_TMP)
    except ftplib.error_perm:
        pass
    with open(local_bin, "rb") as f:
        ftp.storbinary(f"STOR {REMOTE_BIN}", f)
    for name, body in (("/tmp/naa_hook.sh", HOOK_SH.encode("utf-8")),
                       ("/tmp/naa_rollback.sh", ROLLBACK_SH.encode("utf-8"))):
        ftp.storbinary(f"STOR {name}", io.BytesIO(body))
    import os
    lcd_local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lcd_label-mipsel")
    if os.path.exists(lcd_local):
        with open(lcd_local, "rb") as f:
            ftp.storbinary("STOR /usr/data/bin/lcd_label", f)
        print("[*] lcd_label tool uploaded (/usr/data/bin/lcd_label)")
    ftp.quit()
    print("[*] Upload done. Bind-mount + watchdog hook + restart mq_ui ...")

    out = telnet_shell(host, [
        f"md5sum {REMOTE_BIN}",
        f"chmod 755 {REMOTE_BIN}",
        "umount /usr/bin/mq_ui 2>/dev/null; true",
        f"mount --bind {REMOTE_BIN} /usr/bin/mq_ui && echo BINDMOUNT_OK",
        "md5sum /usr/bin/mq_ui",
        "sh /tmp/naa_hook.sh",
        "killall mq_ui 2>/dev/null; echo MQUI_KILLED",
    ], wait=2.0)
    print(out)

    ok = md5 in out and "BINDMOUNT_OK" in out and ("HOOK_INSTALLED" in out or "HOOK_ALREADY" in out)
    if ok:
        print("[✓] NAA LCD patch is live AND self-healing (survives reboots).")
        print("    Select NAA mode (knob or Web UI) if not already — LCD shows NAA.")
        print("    Rollback: python3 tools/lcd_naa_deploy.py " + host + " --rollback")
    else:
        print("[!] Could not confirm everything — check output above.")


if __name__ == "__main__":
    main()
