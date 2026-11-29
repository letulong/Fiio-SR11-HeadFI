#!/usr/bin/env python3
# =============================================================================
# C5 — Control-Plane Authentication Tests (API key + LCD pairing PIN)
# Simulates the production busybox-httpd CGI environment (GATEWAY_INTERFACE).
# =============================================================================

import os
import re
import json
import shutil
import tempfile
import unittest
import subprocess

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
API_CGI = os.path.join(REPO_ROOT, "src", "www", "cgi-bin", "api.cgi")
DISPLAY_SCRIPT = os.path.join(REPO_ROOT, "src", "scripts", "fiio-sr11-display.py")


class TestC5Authentication(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="test_c5_")
        self.key_file = os.path.join(self.test_dir, "api_key")
        self.pin_file = os.path.join(self.test_dir, "pairing_pin")
        self.rate_file = os.path.join(self.test_dir, "pairing_rate")
        self.base_env = dict(os.environ)
        # Production CGI environment markers (busybox httpd always sets these)
        self.base_env["GATEWAY_INTERFACE"] = "CGI/1.1"
        self.base_env["SERVER_SOFTWARE"] = "busybox-httpd"
        self.base_env["FIIO_API_KEY_FILE"] = self.key_file
        self.base_env["FIIO_PAIRING_PIN_FILE"] = self.pin_file
        self.base_env["FIIO_PAIRING_RATE_FILE"] = self.rate_file
        # Auth is opt-in (owner runs the device without a pass); tests opt in.
        self.base_env["FIIO_WEB_AUTH"] = "1"

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def run_cgi(self, query, method="GET", extra_headers=None):
        env = dict(self.base_env)
        env["REQUEST_METHOD"] = method
        env["QUERY_STRING"] = query
        env.update(extra_headers or {})
        return subprocess.run(
            ["bash", API_CGI],
            env=env,
            input="",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
        )

    # ---------------------------------------------------------------- gate
    def test_default_is_no_auth_over_cgi(self):
        """Owner's chosen default: production CGI without web_auth config must
        NOT require any key — the device stays password-free on the LAN."""
        env = dict(self.base_env)
        del env["FIIO_WEB_AUTH"]
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=pair_begin"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        res = subprocess.run(
            ["bash", API_CGI],
            env=env,
            input="",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
        )
        # No auth gate, and pairing truthfully reports it is disabled
        self.assertNotIn("401 Unauthorized", res.stdout)
        self.assertNotIn("auth_required", res.stdout)
        self.assertIn("auth_disabled", res.stdout)

    def test_mutating_action_without_key_is_401_over_cgi(self):
        """Reboot attempt over CGI without any key must be rejected (C5)."""
        res = self.run_cgi(
            "action=reboot",
            method="POST",
            extra_headers={"HTTP_X_REQUESTED_WITH": "ZenStream"},
        )
        self.assertIn("Status: 401 Unauthorized", res.stdout)
        self.assertIn("auth_required", res.stdout)

    def test_mutating_action_with_wrong_key_is_401(self):
        res = self.run_cgi(
            "action=reboot&key=definitely-wrong-key",
            method="POST",
            extra_headers={"HTTP_X_REQUESTED_WITH": "ZenStream"},
        )
        self.assertIn("Status: 401 Unauthorized", res.stdout)

    def test_mutating_action_with_valid_key_passes(self):
        with open(self.key_file, "w") as f:
            f.write("unit-test-key-123")
        res = self.run_cgi(
            "action=clear_stream&key=unit-test-key-123",
            method="POST",
            extra_headers={"HTTP_X_REQUESTED_WITH": "ZenStream"},
        )
        self.assertNotIn("401 Unauthorized", res.stdout)
        self.assertNotIn("auth_required", res.stdout)

    def test_key_via_header_is_accepted(self):
        with open(self.key_file, "w") as f:
            f.write("header-key-456")
        res = self.run_cgi(
            "action=clear_stream",
            method="POST",
            extra_headers={
                "HTTP_X_REQUESTED_WITH": "ZenStream",
                "HTTP_X_FIIO_KEY": "header-key-456",
            },
        )
        self.assertNotIn("401 Unauthorized", res.stdout)

    def test_public_status_needs_no_auth(self):
        """Read-only telemetry stays public so dashboards/kiosk keep working."""
        res = self.run_cgi("action=status")
        self.assertEqual(res.returncode, 0)
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        self.assertIn(data.get("network", {}).get("type"), ["none", "eth", "wifi", "hotspot"])

    # ------------------------------------------------------------- pairing
    def _begin_pairing(self):
        res = self.run_cgi(
            "action=pair_begin",
            method="POST",
            extra_headers={"HTTP_X_REQUESTED_WITH": "ZenStream"},
        )
        self.assertEqual(res.returncode, 0)
        self.assertIn("pin_required", res.stdout)
        # The PIN itself must NEVER travel through the HTTP response —
        # it exists only on the device LCD (and, for the test, in the PIN file).
        self.assertNotIn('"pin"', res.stdout.replace("pin_required", ""))
        with open(self.pin_file) as f:
            pin = f.read().strip().split("|")[0]
        self.assertRegex(pin, r"^\d{6}$")
        return pin

    def test_pair_endpoints_require_post_and_csrf(self):
        res_get = self.run_cgi("action=pair_begin", method="GET")
        self.assertIn("Status: 405 Method Not Allowed", res_get.stdout)
        res_get_pair = self.run_cgi("action=pair&pin=123456", method="GET")
        self.assertIn("Status: 405 Method Not Allowed", res_get_pair.stdout)
        res_csrf = self.run_cgi("action=pair_begin", method="POST")
        self.assertIn("Status: 403 Forbidden", res_csrf.stdout)

    def test_pair_flow_returns_api_key_and_persists_it(self):
        pin = self._begin_pairing()
        res = self.run_cgi(
            f"action=pair&pin={pin}",
            method="POST",
            extra_headers={"HTTP_X_REQUESTED_WITH": "ZenStream"},
        )
        self.assertIn('"paired": true', res.stdout)
        self.assertIn("Set-Cookie: fiio_key=", res.stdout)
        self.assertIn("SameSite=Lax", res.stdout)
        m = re.search(r'"api_key": "([A-Za-z0-9]+)"', res.stdout)
        self.assertIsNotNone(m, res.stdout)
        with open(self.key_file) as f:
            self.assertEqual(f.read().strip(), m.group(1))

    def test_wrong_pin_is_rejected_and_counted(self):
        self._begin_pairing()
        res = self.run_cgi(
            "action=pair&pin=000000",
            method="POST",
            extra_headers={"HTTP_X_REQUESTED_WITH": "ZenStream"},
        )
        self.assertIn("Status: 401 Unauthorized", res.stdout)
        self.assertIn("bad_pin", res.stdout)
        with open(self.pin_file) as f:
            fails = f.read().strip().split("|")[2]
        self.assertEqual(int(fails), 1)

    def test_pin_invalidated_after_five_failures(self):
        self._begin_pairing()
        for _ in range(5):
            res = self.run_cgi(
                "action=pair&pin=111111",
                method="POST",
                extra_headers={"HTTP_X_REQUESTED_WITH": "ZenStream"},
            )
        self.assertIn("Status: 401 Unauthorized", res.stdout)
        self.assertFalse(os.path.exists(self.pin_file), "PIN file must be destroyed after 5 failed attempts")

    def test_pairing_rate_limited_after_flood(self):
        self._begin_pairing()
        for _ in range(20):
            self.run_cgi(
                "action=pair&pin=222222",
                method="POST",
                extra_headers={"HTTP_X_REQUESTED_WITH": "ZenStream"},
            )
        res = self.run_cgi(
            "action=pair_begin",
            method="POST",
            extra_headers={"HTTP_X_REQUESTED_WITH": "ZenStream"},
        )
        self.assertIn("Status: 429 Too Many Requests", res.stdout)

    def test_save_settings_preserves_web_auth_enabled(self):
        cfg_path = os.path.join(self.test_dir, "fiio_config.json")
        with open(cfg_path, "w") as f:
            json.dump({"out_dev": "usb", "web_auth": True}, f)
        apply_sh = os.path.join(self.test_dir, "apply.sh")
        with open(apply_sh, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(apply_sh, 0o755)
        with open(self.key_file, "w") as f:
            f.write("valid-key-xyz")
        env = dict(self.base_env)
        del env["FIIO_WEB_AUTH"]
        env["TEST_DIR"] = self.test_dir
        env["CONFIG_FILE"] = cfg_path
        env["APPLY_CONFIG_BIN"] = apply_sh
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=save_settings"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["HTTP_X_FIIO_KEY"] = "valid-key-xyz"
        payload = json.dumps({"out_dev": "usb", "dsd_mode": "native"})
        env["CONTENT_LENGTH"] = str(len(payload))
        res = subprocess.run(
            ["sh", API_CGI],
            env=env,
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
        )
        self.assertEqual(res.returncode, 0)
        self.assertIn('"status": "ok"', res.stdout)
        with open(cfg_path) as f:
            saved = json.load(f)
        self.assertTrue(saved.get("web_auth"), "save_settings must preserve web_auth=True")
        self.assertEqual(saved.get("dsd_mode"), "native")

    # ------------------------------------------------------------- display
    def test_display_shows_pairing_pin(self):
        env = dict(os.environ)
        env["FIIO_PAIRING_PIN"] = "424242"
        env["CONFIG_FILE"] = os.path.join(self.test_dir, "fiio_config.json")
        with open(env["CONFIG_FILE"], "w") as f:
            json.dump({}, f)
        res = subprocess.run(
            ["python3", DISPLAY_SCRIPT, "--json"],
            env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout)
        self.assertEqual(data.get("source"), "PAIR")
        self.assertEqual(data.get("format"), "PIN")
        self.assertEqual(data.get("sample_rate"), "424242")

    def test_expired_pin_file_is_ignored_by_display(self):
        pin_path = os.path.join(self.test_dir, "expired_pin")
        with open(pin_path, "w") as f:
            f.write("999999|1|0")  # expiry in the past
        env = dict(os.environ)
        env["FIIO_PAIRING_PIN_FILE"] = pin_path
        env["FIIO_HOTSPOT_ACTIVE"] = "1"
        env["CONFIG_FILE"] = os.path.join(self.test_dir, "fiio_config.json")
        with open(env["CONFIG_FILE"], "w") as f:
            json.dump({}, f)
        res = subprocess.run(
            ["python3", DISPLAY_SCRIPT, "--json"],
            env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout)
        self.assertNotEqual(data.get("source"), "PAIR")


if __name__ == "__main__":
    unittest.main()
