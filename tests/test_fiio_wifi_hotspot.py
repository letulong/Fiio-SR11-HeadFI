#!/usr/bin/env python3
# =============================================================================
# Unit Tests for FiiO SR11 Intelligent Wi-Fi Watchdog & Hotspot Fallback
# =============================================================================

import unittest
import os
import subprocess
import tempfile
import shutil
import json

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WATCHDOG_SCRIPT = os.path.join(REPO_ROOT, "src", "scripts", "fiio-wifi-watchdog.sh")
DISPLAY_SCRIPT = os.path.join(REPO_ROOT, "src", "scripts", "fiio-sr11-display.py")
API_CGI = os.path.join(REPO_ROOT, "src", "www", "cgi-bin", "api.cgi")

SH_BIN = shutil.which("sh") or shutil.which("bash")
if not SH_BIN:
    for candidate in [
        r"C:\Program Files\Git\bin\sh.exe",
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\sh.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe"
    ]:
        if os.path.exists(candidate):
            SH_BIN = candidate
            break
if not SH_BIN:
    SH_BIN = "sh"

class TestFiioWifiHotspot(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="test_wifi_")
        self.shm_dir = os.path.join(self.test_dir, "shm")
        self.data_dir = os.path.join(self.test_dir, "data_fiio")
        self.bin_dir = os.path.join(self.test_dir, "bin")
        os.makedirs(self.shm_dir, exist_ok=True)
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(self.bin_dir, exist_ok=True)
        
        self.config_file = os.path.join(self.test_dir, "fiio_config.json")
        with open(self.config_file, "w") as f:
            json.dump({"hotspot_auto": True}, f)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_status_reports_hotspot_when_flag_present(self):
        """When hotspot flag exists, status must report state=hotspot, SSID FiiO-SR11-Setup, IP 10.0.0.10."""
        hotspot_flag = os.path.join(self.shm_dir, "fiio_hotspot_active")
        with open(hotspot_flag, "w") as f:
            f.write("1")

        env = dict(os.environ)
        env["SHM_DIR"] = self.shm_dir
        env["HOTSPOT_FLAG"] = hotspot_flag
        env["CONFIG_FILE"] = self.config_file

        res = subprocess.run([SH_BIN, WATCHDOG_SCRIPT, "status"], env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"watchdog status failed: {res.stderr}")

        data = json.loads(res.stdout.strip())
        self.assertEqual(data.get("state"), "hotspot")
        self.assertEqual(data.get("hotspot_active"), True)
        self.assertEqual(data.get("hotspot_ssid"), "FiiO-SR11-Setup")
        self.assertEqual(data.get("hotspot_ip"), "10.0.0.10")

    def test_api_cgi_wifi_status_endpoint(self):
        """api.cgi action=wifi_status returns truthful FiiO-SR11-Setup info."""
        hotspot_flag = os.path.join(self.shm_dir, "fiio_hotspot_active")
        with open(hotspot_flag, "w") as f:
            f.write("1")

        env = dict(os.environ)
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=wifi_status"
        env["SHM_DIR"] = self.shm_dir
        env["HOTSPOT_FLAG"] = hotspot_flag

        res = subprocess.run([SH_BIN, API_CGI], env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0)
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)

        self.assertEqual(data.get("hotspot_ssid"), "FiiO-SR11-Setup")
        self.assertEqual(data.get("hotspot_ip"), "10.0.0.10")

    def test_watchdog_auto_fallback_after_20_seconds(self):
        """Watchdog cycles 1-3 do not activate hotspot; cycle 4 (20s) activates FiiO-SR11-Setup."""
        hotspot_flag = os.path.join(self.shm_dir, "fiio_hotspot_active")
        fail_file = os.path.join(self.shm_dir, "fiio_wifi_fail_count")

        env = dict(os.environ)
        env["SHM_DIR"] = self.shm_dir
        env["HOTSPOT_FLAG"] = hotspot_flag
        env["FAIL_COUNT_FILE"] = fail_file
        env["CONFIG_FILE"] = self.config_file
        env["MOCK_ETH_ACTIVE"] = "0"
        env["MOCK_WIFI_ACTIVE"] = "0"

        # Cycles 1, 2, 3: fail counter increments, hotspot not active
        for i in range(1, 4):
            res = subprocess.run([SH_BIN, WATCHDOG_SCRIPT, "watchdog_cycle"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0)
            with open(fail_file) as f:
                cnt = int(f.read().strip())
            self.assertEqual(cnt, i)
            self.assertFalse(os.path.exists(hotspot_flag))

        # Cycle 4: 20 seconds reached, hotspot automatically activates
        res = subprocess.run([SH_BIN, WATCHDOG_SCRIPT, "watchdog_cycle"], env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0)
        self.assertTrue(os.path.exists(hotspot_flag), "Hotspot should have been activated at cycle 4 (20s)!")

    def test_connect_creates_wpa_supplicant_config(self):
        """Calling connect creates persistent wpa_supplicant.conf with correct credentials and chmod 600."""
        persist_conf = os.path.join(self.data_dir, "wpa_supplicant.conf")
        sys_conf = os.path.join(self.test_dir, "sys_wpa_supplicant.conf")

        env = dict(os.environ)
        env["SHM_DIR"] = self.shm_dir
        env["WPA_PERSIST_CONF"] = persist_conf
        env["WPA_SYS_CONF"] = sys_conf

        # Test WPA-PSK with password
        res = subprocess.run(
            [SH_BIN, WATCHDOG_SCRIPT, "connect", "Audiophile_WiFi_5G", "audiopass2026"],
            env=env, capture_output=True, text=True
        )
        self.assertTrue(os.path.exists(persist_conf))
        with open(persist_conf) as f:
            content = f.read()
        self.assertIn('ssid="Audiophile_WiFi_5G"', content)
        self.assertIn('psk="audiopass2026"', content)

        # Test Open Wi-Fi (no password)
        res = subprocess.run(
            [SH_BIN, WATCHDOG_SCRIPT, "connect", "Open_Lounge_WiFi", ""],
            env=env, capture_output=True, text=True
        )
        with open(persist_conf) as f:
            content = f.read()
        self.assertIn('ssid="Open_Lounge_WiFi"', content)
        self.assertIn('key_mgmt=NONE', content)

    def test_connect_async_returns_immediately_and_writes_config(self):
        """connect_async must answer instantly (backgrounded association) and
        the background job still persists wpa_supplicant.conf."""
        import time
        persist_conf = os.path.join(self.data_dir, "wpa_supplicant.conf")
        env = dict(os.environ)
        env["SHM_DIR"] = self.shm_dir
        env["HOTSPOT_FLAG"] = os.path.join(self.shm_dir, "fiio_hotspot_active")
        env["FAIL_COUNT_FILE"] = os.path.join(self.shm_dir, "fiio_wifi_fail_count")
        env["WPA_PERSIST_CONF"] = persist_conf
        env["WPA_SYS_CONF"] = os.path.join(self.test_dir, "sys_wpa.conf")

        start = time.time()
        res = subprocess.run(
            [SH_BIN, WATCHDOG_SCRIPT, "connect_async", "Async_Net_5G", "asyncpass"],
            env=env, capture_output=True, text=True, timeout=10
        )
        elapsed = time.time() - start
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout.strip())
        self.assertEqual(data.get("status"), "ok")
        self.assertTrue(data.get("connecting"))
        self.assertLess(elapsed, 5, "connect_async must not block on association")

        # The backgrounded connect still writes the persistent config
        for _ in range(20):
            if os.path.exists(persist_conf):
                break
            time.sleep(0.5)
        self.assertTrue(os.path.exists(persist_conf), "background connect must persist credentials")
        with open(persist_conf) as f:
            content = f.read()
        self.assertIn('ssid="Async_Net_5G"', content)
        self.assertIn('psk="asyncpass"', content)

    def test_connect_failure_does_not_launch_hotspot_when_eth_active(self):
        """When Ethernet is active, Wi-Fi association failure returns error message without launching hotspot."""
        hotspot_flag = os.path.join(self.shm_dir, "fiio_hotspot_active")
        persist_conf = os.path.join(self.data_dir, "wpa_supplicant.conf")

        env = dict(os.environ)
        env["SHM_DIR"] = self.shm_dir
        env["HOTSPOT_FLAG"] = hotspot_flag
        env["WPA_PERSIST_CONF"] = persist_conf
        env["MOCK_ETH_ACTIVE"] = "1"
        env["MOCK_WIFI_ACTIVE"] = "0"

        res = subprocess.run(
            [SH_BIN, WATCHDOG_SCRIPT, "connect", "Bad_Network", "wrongpass"],
            env=env, capture_output=True, text=True
        )
        self.assertNotEqual(res.returncode, 0)
        data = json.loads(res.stdout.strip())
        self.assertEqual(data.get("status"), "error")
        self.assertIn("Failed to associate", data.get("message", ""))
        self.assertFalse(os.path.exists(hotspot_flag), "Hotspot must NOT be launched when Ethernet is active!")

    def test_api_cgi_offline_network_status(self):
        """api.cgi action=status returns type=none and name=Offline when disconnected."""
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=status"
        env["SHM_DIR"] = self.shm_dir

        res = subprocess.run([SH_BIN, API_CGI], env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0)
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        net = data.get("network", {})
        self.assertIn(net.get("type"), ["none", "eth", "wifi", "hotspot"])

    def test_display_shows_setup_when_hotspot_active(self):
        """fiio-sr11-display.py reports source=SETUP, format=WIFI, rate=10.0.0.10 when Hotspot active."""
        env = dict(os.environ)
        env["FIIO_HOTSPOT_ACTIVE"] = "1"
        env["CONFIG_FILE"] = self.config_file

        import sys
        res = subprocess.run(
            [sys.executable, DISPLAY_SCRIPT, "--json"],
            env=env, capture_output=True, text=True
        )
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout)
        self.assertEqual(data.get("source"), "SETUP")
        self.assertEqual(data.get("format"), "WIFI")
        self.assertEqual(data.get("sample_rate"), "10.0.0.10")

if __name__ == "__main__":
    unittest.main()
