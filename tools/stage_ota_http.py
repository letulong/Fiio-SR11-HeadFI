#!/usr/bin/env python3
"""
Stage a ZenStream OTA zip into the HTTP layout the vendor updater expects.

The OTA zip nests the main-OS payload under main_os/ota_v700/, but
/etc/ota_bin/network_ota_update.sh fetches:

    $ota_site/ota_config.in
    $ota_site/ota_v<ver>/ota_v<ver>.ok
    $ota_v<ver>/ota_update.in
    $ota_v<ver>/{xImage,rootfs.squashfs}.NNNN.<md5>

Usage:
    python3 tools/stage_ota_http.py FiiO_SR11_ZenStream_V700_Custom_OTA.zip [-o ota_http]
    python3 -m http.server 8765 --directory ota_http
"""
import argparse
import re
import sys
import zipfile
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("zip", help="OTA zip file")
    ap.add_argument("-o", "--out", default="ota_http", help="staging directory (default ota_http/)")
    args = ap.parse_args()

    zpath = Path(args.zip)
    out = Path(args.out)
    if not zpath.exists():
        print(f"[FATAL] zip not found: {zpath}")
        sys.exit(1)
    if out.exists():
        print(f"[FATAL] output dir already exists: {out} — remove it first (stale build guard).")
        sys.exit(1)

    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        cfgs = [n for n in names if n == "ota_config.in"]
        vdirs = sorted(set((m.group(1), m.group(2)) for n in names
                           for m in [re.match(r"^(main_os|recovery)/(ota_v\d+)/", n)] if m))
        if not cfgs or not vdirs:
            print("[FATAL] zip does not look like a ZenStream OTA package")
            sys.exit(1)

        staged = []
        # Top-level ota_config.in
        out.mkdir(parents=True)
        (out / "ota_config.in").write_bytes(z.read(cfgs[0]))
        staged.append("ota_config.in")

        # Flatten <section>/ota_v<N>/ -> ota_v<N>/ (main_os first = flash target)
        for section, vdir in vdirs:
            members = [n for n in names if n.startswith(f"{section}/{vdir}/")]
            target = out / vdir
            if target.exists():
                # recovery/ota_v9 vs main_os/ota_v700 never collide (different N),
                # but guard anyway: main_os wins, skip later duplicates.
                continue
            target.mkdir()
            for n in members:
                dest = target / Path(n).name
                dest.write_bytes(z.read(n))
            staged.append(f"{vdir}/ ({len(members)} files, from {section}/)")

    print(f"[+] Staged in {out}/:")
    for s in staged:
        print(f"      {s}")
    print(f"[i] Serve with:  python3 -m http.server 8765 --directory {out}")
    print("[i] Then run:    python3 tools/flash_v700.py")


if __name__ == "__main__":
    main()
