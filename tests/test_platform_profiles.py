#!/usr/bin/env python3
"""
Target-profile regression tests for GitHub issue #1 (P0):
Separate FiiO SR11 and FPT S905X3 hardware profiles.

Locks the safety invariant in both directions:
- S905X-only tuning (USB IRQ 22 pinning, 4-core affinity, large RAM buffers)
  must never be reachable from the FiiO SR11 profile.
- Consumers (apply-config, wifi-watchdog, api.cgi, Web UI) must take tuning
  values from fiio-platform.sh instead of hardcoded literals, so a profile
  value cannot be silently bypassed.
- Unknown hardware must fall back to the generic fail-safe profile, which
  applies no proprietary IRQ/core tuning at all.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest

for git_path in [r"C:\Program Files\Git\bin", r"C:\Program Files\Git\usr\bin"]:
    if os.path.exists(git_path) and git_path not in os.environ.get("PATH", ""):
        os.environ["PATH"] = git_path + os.pathsep + os.environ.get("PATH", "")

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PLATFORM_SH = os.path.join(REPO_ROOT, "src", "scripts", "fiio-platform.sh")
APPLY_CONFIG = os.path.join(REPO_ROOT, "src", "scripts", "fiio-apply-config.sh")
WIFI_WATCHDOG = os.path.join(REPO_ROOT, "src", "scripts", "fiio-wifi-watchdog.sh")
API_CGI = os.path.join(REPO_ROOT, "src", "www", "cgi-bin", "api.cgi")
INDEX_HTML = os.path.join(REPO_ROOT, "src", "www", "index.html")
PACK_OTA = os.path.join(REPO_ROOT, "tools", "pack_ota.py")


def _read(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def _profile_segment(text, platform_id, next_marker):
    """Return the platform.sh branch text for one PLATFORM_ID assignment."""
    start = text.index(f'PLATFORM_ID="{platform_id}"')
    end = text.index(next_marker, start) if next_marker else len(text)
    return text[start:end]


class TestPlatformProfiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.platform = _read(PLATFORM_SH)
        cls.apply_config = _read(APPLY_CONFIG)
        cls.watchdog = _read(WIFI_WATCHDOG)
        cls.api = _read(API_CGI)
        cls.index = _read(INDEX_HTML)

    def test_sr11_profile_disables_usb_irq_pinning(self):
        seg = _profile_segment(self.platform, "fiio_sr11", 'PLATFORM_ID="s905x_box"')
        self.assertIn('USB_IRQ_PIN_SUPPORTED="false"', seg)
        self.assertIn('FIXED_USB_IRQ=""', seg)

    def test_sr11_profile_audio_core_is_core1_not_core3(self):
        seg = _profile_segment(self.platform, "fiio_sr11", 'PLATFORM_ID="s905x_box"')
        self.assertIn('AUDIO_AFFINITY_CORE="1"', seg)
        self.assertNotIn('AUDIO_AFFINITY_CORE="3"', seg)

    def test_s905x_profile_owns_irq22_and_core3(self):
        seg = _profile_segment(self.platform, "s905x_box", 'PLATFORM_ID="generic_failsafe"')
        self.assertIn('FIXED_USB_IRQ="22"', seg)
        self.assertIn('AUDIO_AFFINITY_CORE="3"', seg)
        self.assertIn('USB_IRQ_PIN_SUPPORTED="true"', seg)

    def test_apply_config_irq_mask_derived_from_profile(self):
        # The USB IRQ affinity mask must be computed from AUDIO_AFFINITY_CORE,
        # never written as the legacy literal for core 2.
        self.assertIn("1 << AUDIO_AFFINITY_CORE", self.apply_config)
        self.assertNotIn('echo 4 > "/proc/irq', self.apply_config)

    def test_watchdog_pins_via_platform_profile(self):
        self.assertIn("fiio-platform.sh", self.watchdog)
        self.assertIn("AUDIO_AFFINITY_CORE", self.watchdog)
        self.assertNotIn("taskset -p 2 ", self.watchdog)

    def test_set_hdmi_mode_is_capability_gated(self):
        start = self.api.index('if [ "$ACTION" = "set_hdmi_mode" ]')
        fb0 = self.api.index("/sys/class/graphics/fb0/blank", start)
        gate_region = self.api[start:fb0]
        self.assertIn("HAS_HDMI_AUDIO", gate_region)

    def test_status_json_exposes_hdmi_capability(self):
        self.assertIn('"has_hdmi_audio": ${HAS_HDMI_AUDIO:-false}', self.api)

    def test_ui_hides_hdmi_video_controls_without_capability(self):
        self.assertIn("data.has_hdmi_audio === false", self.index)
        self.assertIn("fiio-hdmi", self.index)

    @unittest.skipUnless(shutil.which("sh"), "sh not available")
    def test_platform_detection_fails_safe_on_unknown_hardware(self):
        res = subprocess.run(
            ["sh", PLATFORM_SH, "--json"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["platform_id"], "generic_failsafe")
        self.assertIs(data["usb_irq_pin_supported"], False)
        self.assertEqual(data["audio_affinity_core"], "none")


class TestPackOtaSha256Sidecar(unittest.TestCase):
    def test_process_image_chunks_writes_sha256_sidecar(self):
        spec = importlib.util.spec_from_file_location("pack_ota", PACK_OTA)
        pack_ota = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pack_ota)

        tmp = tempfile.mkdtemp(prefix="sr11_pack_ota_test_")
        try:
            payload = os.urandom(1024 * 1024 + 12345)  # two chunks
            img = os.path.join(tmp, "rootfs.squashfs")
            with open(img, "wb") as f:
                f.write(payload)
            out_dir = os.path.join(tmp, "out")

            size, full_md5, chunks, md5_list, full_sha256, sha_list = \
                pack_ota.process_image_chunks(img, "rootfs.squashfs", out_dir)

            self.assertEqual(size, len(payload))
            self.assertEqual(full_md5, hashlib.md5(payload).hexdigest())
            self.assertEqual(full_sha256, hashlib.sha256(payload).hexdigest())
            self.assertEqual(len(chunks), 2)

            # MD5 list keeps the legacy FiiO format (name carries full MD5)
            self.assertEqual(md5_list[0], f"ota_md5_rootfs.squashfs.{full_md5}")
            self.assertTrue(os.path.exists(md5_list[1]))

            # SHA-256 sidecar: name carries full SHA-256, one hash per chunk
            self.assertEqual(sha_list[0], f"ota_sha256_rootfs.squashfs.{full_sha256}")
            with open(sha_list[1], "r") as f:
                lines = [l.strip() for l in f if l.strip()]
            self.assertEqual(len(lines), 2)
            self.assertEqual(lines[0], hashlib.sha256(payload[:1024 * 1024]).hexdigest())
            self.assertEqual(lines[1], hashlib.sha256(payload[1024 * 1024:]).hexdigest())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
