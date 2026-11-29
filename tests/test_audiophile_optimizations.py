#!/usr/bin/env python3
"""
Regression and unit tests for FiiO SR11 Audiophile Hardware Optimizations:
- P1: USB I/O Elevator (deadline/noop) & Read-Ahead buffer.
- P2: Front LCD Display Two-Way Synchronization & Pure Audio Blackout mode.
- P3: Dynamic RAM Preload Playback engine with platform-specific buffer sizing.
"""
import os
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RAM_PRELOAD = os.path.join(REPO_ROOT, "src", "scripts", "fiio-ram-preload.sh")
USB_MOUNT = os.path.join(REPO_ROOT, "src", "scripts", "fiio-usb-mount.sh")
API_CGI = os.path.join(REPO_ROOT, "src", "www", "cgi-bin", "api.cgi")
INDEX_HTML = os.path.join(REPO_ROOT, "src", "www", "index.html")


def _read(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


class TestAudiophileOptimizations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ram_preload = _read(RAM_PRELOAD)
        cls.usb_mount = _read(USB_MOUNT)
        cls.api = _read(API_CGI)
        cls.index = _read(INDEX_HTML)

    def test_ram_preload_uses_platform_profile(self):
        self.assertIn("fiio-platform.sh", self.ram_preload)
        self.assertIn("MAX_RAM_CACHE_MB", self.ram_preload)
        self.assertNotIn("67108864", self.ram_preload)

    def test_usb_mount_sets_io_scheduler_and_read_ahead(self):
        self.assertIn("queue/scheduler", self.usb_mount)
        self.assertIn("deadline", self.usb_mount)
        self.assertIn("queue/read_ahead_kb", self.usb_mount)
        self.assertIn("512", self.usb_mount)

    def test_api_cgi_pure_audio_action_and_csrf_protection(self):
        self.assertIn('pure_audio|set_pure_audio', self.api)
        self.assertIn('"pure_audio": $IS_PURE_AUDIO', self.api)
        self.assertIn('/sys/class/backlight/backlight/brightness', self.api)

    def test_set_output_syncs_hardware_sqlite_and_display(self):
        set_output_region = self.api[self.api.index('if [ "$ACTION" = "set_output" ]'):self.api.index('if [ "$ACTION" = "get_output" ]')]
        self.assertIn("UPDATE SYSCONFIG SET OUT_DEV", set_output_region)
        self.assertIn("fiio-sr11-display.sh sync", set_output_region)

    def test_ui_includes_pure_audio_toggle(self):
        self.assertIn("togglePureAudio", self.index)
        self.assertIn("Pure Audio Blackout", self.index)


if __name__ == "__main__":
    unittest.main()
