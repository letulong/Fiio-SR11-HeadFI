#!/usr/bin/env python3
"""Regression tests for boot song.db symlink safety, USB blkid/retry, and DLNA anti-freeze fix."""

import os
import re
import struct
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


class TestBootSymlinkSafety(unittest.TestCase):
    def test_no_song_db_symlink_creation(self):
        for rel in (
            "src/www/cgi-bin/api.cgi",
            "src/scripts/fiio-usb-mount.sh",
            "src/scripts/fiio-music-indexer.sh",
        ):
            txt = (REPO / rel).read_text(encoding="utf-8", errors="replace")
            self.assertNotRegex(
                txt,
                r"ln\s+[^\n]*\s+/usr/data/fiio/db/song\.db",
                f"{rel} must never symlink /usr/data/fiio/db/song.db",
            )

    def test_boot_cleans_dangling_song_db_symlink(self):
        ota_py = (REPO / "build_v700_ota.py").read_text(encoding="utf-8")
        self.assertIn("[ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db", ota_py)

    def test_usb_mount_and_watchdog_retry(self):
        usb_sh = (REPO / "src/scripts/fiio-usb-mount.sh").read_text(encoding="utf-8")
        self.assertIn('TYPE="\\([^"]*\\)"', usb_sh)
        self.assertIn('UUID="\\([^"]*\\)"', usb_sh)
        wd_sh = (REPO / "src/scripts/fiio-wifi-watchdog.sh").read_text(encoding="utf-8")
        self.assertIn("fiio-usb-mount.sh", wd_sh)
        self.assertIn("grep -qs ' /media/MUSIK ' /proc/mounts", wd_sh)


class TestDlnaBubbleUpnpFix(unittest.TestCase):
    def test_wrapper_loads_libdlnafix_and_dlna_proxy(self):
        wrap = (REPO / "src/airplay/mq_player_wrap").read_text(encoding="utf-8")
        self.assertIn("/usr/data/fiio/lib/libnoavahi.so", wrap)
        self.assertIn("/usr/data/fiio/lib/libdlnafix.so", wrap)
        self.assertIn("/usr/data/bin/dlna_proxy", wrap)
        self.assertIn('exec /usr/data/fiio/player/mq_player "$@"', wrap)

    def test_dlna_binaries_valid_mips_elfs(self):
        lib = (REPO / "src/airplay/libdlnafix.so").read_bytes()
        self.assertEqual(lib[:4], b"\x7fELF")
        e_flags, = struct.unpack_from("<I", lib, 36)
        self.assertEqual(e_flags, 0x70001407, "libdlnafix.so must match mq_player NAN2008+FP64A ABI")

        proxy = (REPO / "src/dlna/dlna_proxy").read_bytes()
        self.assertEqual(proxy[:4], b"\x7fELF")
        e_type, = struct.unpack_from("<H", proxy, 16)
        self.assertEqual(e_type, 2, "dlna_proxy must be an ET_EXEC MIPS executable")

    def test_proxy_handles_scpd_setnext_and_seturi(self):
        c_src = (REPO / "src/dlna/dlna_proxy.c").read_text(encoding="utf-8")
        self.assertIn("SetNextAVTransportURI", c_src)
        self.assertIn("401", c_src)
        self.assertIn('send_synthetic_soap(host_hdr, "Stop"', c_src)
        self.assertIn("recover_mq_player()", c_src)

    def test_builder_pins_dlna_artifacts(self):
        ota_py = (REPO / "build_v700_ota.py").read_text(encoding="utf-8")
        self.assertIn("LIB_DLNAFIX", ota_py)
        self.assertIn("DLNA_PROXY", ota_py)
        self.assertIn("/usr/data/bin/dlna_proxy", ota_py)
        self.assertIn("/usr/data/fiio/lib/libdlnafix.so", ota_py)


if __name__ == "__main__":
    unittest.main()
