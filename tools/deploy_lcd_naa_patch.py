#!/usr/bin/env python3
# =============================================================================
# FiiO SR11 ZenStream — Live "NAA" LCD Patch Deployer (no reflash, reversible)
# =============================================================================
# Uploads a patched mq_ui to the device, bind-mounts it over /usr/bin/mq_ui and
# restarts mq_ui (the init supervisor respawns it automatically). The LCD source
# line then renders "  NAA  " whenever WORK_MODE == 11 (HQPlayer NAA / LMS mode).
#
# Requirements: device root FTP (21) and telnet (23) reachable — same access
# model as tools/deploy_client.py / tools/deploy_to_device.py.
#
# Usage:
#   python3 tools/deploy_lcd_naa_patch.py 192.168.1.73 [path/to/mq_ui_patched]
#        [--rollback]          remove the bind-mount and restart stock mq_ui
#        [--ensure-work-mode]  force SYSCONFIG.WORK_MODE=11 before restarting
#
# Rollback is always:  umount /usr/bin/mq_ui ; killall mq_ui
# =============================================================================
import ftplib
import sys
import hashlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deploy_client import PureTelnet

REMOTE_TMP = "/usr/data/fiio/patch"
REMOTE_BIN = f"{REMOTE_TMP}/mq_ui_naa"


def telnet_shell(host, cmds, timeout=8):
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
            _ok, _rc, chunk_out = tn.run_cmd_status(c, timeout=max(10, int(timeout)))
            out += chunk_out
        return out
    finally:
        tn.close()


def main():
    host = None
    local_bin = None
    rollback = "--rollback" in sys.argv
    ensure_wm = "--ensure-work-mode" in sys.argv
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
        out = telnet_shell(host, ["umount /usr/bin/mq_ui 2>/dev/null; echo UMOUNT_RC=$?",
                                  "killall mq_ui 2>/dev/null; echo KILL_RC=$?",
                                  "md5sum /usr/bin/mq_ui"])
        print(out)
        print("[i] Rolled back to stock mq_ui (verify md5 above).")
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
    ftp.quit()
    print("[*] Upload done. Bind-mounting over /usr/bin/mq_ui and restarting mq_ui ...")

    cmds = [
        f"md5sum {REMOTE_BIN}",
        f"chmod 755 {REMOTE_BIN}",
        "mkdir -p /usr/bin 2>/dev/null; true",
        "umount /usr/bin/mq_ui 2>/dev/null; true",
        f"mount --bind {REMOTE_BIN} /usr/bin/mq_ui && echo BINDMOUNT_OK",
        "md5sum /usr/bin/mq_ui",
    ]
    if ensure_wm:
        cmds.append('sqlite3 /usr/data/fiio/db/sysconfig.db '
                    '"UPDATE SYSCONFIG SET WORK_MODE=11 WHERE ID=1;" 2>/dev/null; true')
    cmds.append("killall mq_ui 2>/dev/null; echo MQUI_KILLED")
    out = telnet_shell(host, cmds)
    print(out)

    if md5 in out and "BINDMOUNT_OK" in out:
        print("[✓] Patched mq_ui is live. Look at the front LCD — it should now read")
        print("    '  NAA  ' on the source line (WORK_MODE 11). Audio keeps playing.")
        print("    Rollback anytime:  python3 tools/deploy_lcd_naa_patch.py " + host + " --rollback")
    else:
        print("[!] Could not confirm the bind-mount. Check output above.")


if __name__ == "__main__":
    main()
