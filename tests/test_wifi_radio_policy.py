#!/usr/bin/env python3
"""Unit tests for the wifi_radio_policy block in fiio-system-tune.sh.

Extracts the block (WiFi radio policy BEGIN/END markers) and runs it in a
bash sandbox with:
  * a fake sysfs tree (NET_SYSFS override) for carrier/link state,
  * mocked ifconfig/ip that record their invocations,
  * an overridden config + retry-timestamp path.
Scenarios:
  1. policy "always"            -> radio untouched
  2. ethernet_standby, eth live -> wlan0 down + wifi retry suppressed 1h
  3. ethernet_standby, eth dead -> wlan0 up (wireless fallback takes over)
  4. ethernet_standby, no eth1  -> wlan0 up (failsafe for WiFi-only units)
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SYSTEM_TUNE = REPO / "src" / "scripts" / "fiio-system-tune.sh"


def extract_block() -> str:
    src = SYSTEM_TUNE.read_text(encoding="utf-8")
    m = re.search(r"# ---- WiFi radio policy BEGIN .*?# ---- WiFi radio policy END ----", src, re.S)
    if not m:
        raise RuntimeError("WiFi radio policy block not found")
    return m.group(0)


class TestWifiRadioPolicy(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wifi_policy_test_"))
        self.sysfs = self.tmp / "sys" / "class" / "net"
        (self.sysfs / "eth1").mkdir(parents=True, exist_ok=True)
        (self.sysfs / "wlan0").mkdir(parents=True, exist_ok=True)
        self.calls = self.tmp / "calls"
        self.calls.write_text("", encoding="utf-8")
        self.retry_ts = self.tmp / "fiio_wifi_retry_ts"
        self.config = self.tmp / "fiio_config.json"
        self.env = dict(os.environ)
        self.env.update({
            "NET_SYSFS": str(self.sysfs),
            "WIFI_RADIO_CONFIG": str(self.config),
            "WIFI_RETRY_TS_PATH": str(self.retry_ts),
        })

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_block(self) -> subprocess.CompletedProcess:
        block = extract_block()
        # drop the trailing self-invocation (exact line match — the function
        # DEFINITION "wifi_radio_apply() {" must survive intact)
        block = re.sub(r"\nwifi_radio_apply\n", "\n", block)
        script = f"""
set -u
{block}

ifconfig() {{
    case "$1" in
        eth1) if [ -f "{self.tmp}/eth1_has_ip" ]; then echo "inet addr:192.168.1.30"; fi ;;
    esac
}}
ip() {{
    echo "ip $*" >> "{self.calls}"
}}
wifi_radio_apply
    """
        return subprocess.run(["bash", "-c", script], env=self.env, capture_output=True, text=True)

    def set_state(self, *, policy="always", eth_carrier=None, eth_has_ip=False):
        self.config.write_text('{{"wifi_radio_policy": "{}"}}'.format(policy), encoding="utf-8")
        if eth_carrier is None:
            (self.sysfs / "eth1" / "carrier").unlink(missing_ok=True)
        else:
            (self.sysfs / "eth1" / "carrier").write_text(str(eth_carrier), encoding="utf-8")
        if eth_has_ip:
            (self.tmp / "eth1_has_ip").write_text("1", encoding="utf-8")
        else:
            (self.tmp / "eth1_has_ip").unlink(missing_ok=True)

    def calls_text(self) -> str:
        return self.calls.read_text()

    def test_1_policy_always_no_action(self):
        self.set_state(policy="always", eth_carrier=1, eth_has_ip=True)
        r = self.run_block()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls_text(), "", "policy always must never touch the radio")

    def test_2_standby_eth_live_wlan_down_and_retry_suppressed(self):
        self.set_state(policy="ethernet_standby", eth_carrier=1, eth_has_ip=True)
        r = self.run_block()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ip link set wlan0 down", self.calls_text())
        self.assertNotIn("ip link set wlan0 up", self.calls_text(), "radio must stay down while Ethernet is live")
        # retry timestamp must be suppressed ~1h ahead (Unix epoch matching watchdog)
        self.assertTrue(self.retry_ts.exists(), "retry timestamp must be written")
        val = int(self.retry_ts.read_text().strip())
        import time
        self.assertGreaterEqual(val, int(time.time()) + 3500, "retry must be pushed ~1h ahead in Unix epoch")

    def test_3_standby_eth_dead_wlan_up(self):
        self.set_state(policy="ethernet_standby", eth_carrier=0)
        r = self.run_block()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ip link set wlan0 up", self.calls_text())
        self.assertNotIn("ip link set wlan0 down", self.calls_text())
        self.assertFalse(self.retry_ts.exists(), "no suppression when radio is up")

    def test_4_standby_no_eth1_wlan_up_failsafe(self):
        # WiFi-only unit: eth1 missing entirely -> radio must come up
        self.set_state(policy="ethernet_standby", eth_carrier=None)
        shutil.rmtree(self.sysfs / "eth1")
        r = self.run_block()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ip link set wlan0 up", self.calls_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
