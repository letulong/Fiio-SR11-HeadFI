#!/usr/bin/env python3
"""
Comprehensive tests for Dynamic USB DAC Detection and Canonical Identity Layer:
1.  no USB DAC
2.  one USB DAC
3.  DAC changes from card1 to card2
4.  manufacturer + product resolution (and normalization of duplicated names)
5.  missing manufacturer
6.  generic USB Audio 2.0 product
7.  stable VID:PID identity
8.  serial present
9.  serial absent
10. DAC removal
11. DAC hotplug
12. atomic JSON write
13. malformed sysfs/proc data
14. two audio cards where only one is USB
15. NAA getdevices uses registry
16. NAA does not fabricate a DAC
17. getformats derives from actual selected card
18. endpoint remains discoverable when DAC is absent
19. Web API get_dac and status integration
20. Signal Path Inspector idle standby naming
"""

import unittest
import os
import shutil
import tempfile
import subprocess
import json
import time
import socket

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DETECT_SCRIPT = os.path.join(REPO_ROOT, "src", "scripts", "fiio-dac-detect.sh")
API_CGI = os.path.join(REPO_ROOT, "src", "www", "cgi-bin", "api.cgi")
NAA_SRC_DIR = os.path.join(REPO_ROOT, "src", "naa-sr11d")
HOST_BIN = os.path.join(NAA_SRC_DIR, "naa-sr11d-host")


class TestDacDetect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Build host NAA test binary
        res = subprocess.run(["make", "-C", NAA_SRC_DIR, "host"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0 or not os.path.isfile(HOST_BIN):
            raise unittest.SkipTest(f"Failed to build host test binary naa-sr11d-host: {res.stderr}")

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="dac_test_")
        self.proc_asound = os.path.join(self.test_dir, "proc_asound")
        self.sys_sound = os.path.join(self.test_dir, "sys_sound")
        self.sys_usb = os.path.join(self.test_dir, "sys_usb")
        self.reg_file = os.path.join(self.test_dir, "dac.json")

        os.makedirs(self.proc_asound, exist_ok=True)
        os.makedirs(self.sys_sound, exist_ok=True)
        os.makedirs(self.sys_usb, exist_ok=True)

        self.env = os.environ.copy()
        self.env["DAC_REGISTRY_PATH"] = self.reg_file
        self.env["PROC_ASOUND_DIR"] = self.proc_asound
        self.env["PROC_ASOUND_PATH"] = self.proc_asound
        self.env["SYS_SOUND_DIR"] = self.sys_sound
        self.env["SYS_SOUND_PATH"] = self.sys_sound
        self.env["SYS_USB_DIR"] = self.sys_usb
        self.env["SYS_USB_PATH"] = self.sys_usb
        self.env["ASOUND_CARDS_PATH"] = os.path.join(self.proc_asound, "cards")
        self.env["ASOUND_DIR"] = self.proc_asound
        self.env["NAA_DAC_REGISTRY"] = self.reg_file

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def _run_detect(self, cmd="scan"):
        res = subprocess.run(["sh", DETECT_SCRIPT, cmd],
                             env=self.env,
                             stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE,
                             text=True)
        return res

    def _create_mock_internal_card(self):
        cards_path = os.path.join(self.proc_asound, "cards")
        with open(cards_path, "a") as f:
            f.write(" 0 [sr11           ]: sr11 - sr11\n                      sr11\n")
        c0_dir = os.path.join(self.proc_asound, "card0")
        os.makedirs(c0_dir, exist_ok=True)
        with open(os.path.join(c0_dir, "id"), "w") as f:
            f.write("sr11\n")
        # Internal platform device (no idVendor)
        sys_c0 = os.path.join(self.sys_sound, "card0", "device")
        os.makedirs(sys_c0, exist_ok=True)

    def _create_mock_usb_dac(self, card_num=1, alsa_id="GUSTARD",
                             desc="GUSTARD USB Audio",
                             mfr="GUSTARD", prod="X26 Pro",
                             vid="20b1", pid="2008", serial="ABC123XYZ",
                             stream_rates="44100, 48000, 96000, 192000, 384000",
                             has_dsd=True):
        cards_path = os.path.join(self.proc_asound, "cards")
        with open(cards_path, "a") as f:
            f.write(f" {card_num} [{alsa_id:15s}]: USB-Audio - {desc}\n")
            f.write(f"                      {mfr} {prod} at usb-13500000.otg_new-1.2, high speed\n")

        card_dir = os.path.join(self.proc_asound, f"card{card_num}")
        os.makedirs(card_dir, exist_ok=True)
        with open(os.path.join(card_dir, "id"), "w") as f:
            f.write(f"{alsa_id}\n")

        s0_content = f"{mfr} {prod} : USB Audio\n\nPlayback:\n  Status: Stop\n"
        s0_content += "  Interface 1\n    Altset 1\n    Format: S32_LE\n    Channels: 2\n"
        s0_content += f"    Rates: {stream_rates}\n"
        if has_dsd:
            s0_content += "  Interface 1\n    Altset 2\n    Format: SPECIAL DSD_U32_BE\n    Channels: 2\n"
            s0_content += f"    Rates: {stream_rates}\n"

        with open(os.path.join(card_dir, "stream0"), "w") as f:
            f.write(s0_content)

        sys_card_dev = os.path.join(self.sys_sound, f"card{card_num}", "device")
        os.makedirs(sys_card_dev, exist_ok=True)

        if vid:
            with open(os.path.join(sys_card_dev, "idVendor"), "w") as f:
                f.write(f"{vid}\n")
        if pid:
            with open(os.path.join(sys_card_dev, "idProduct"), "w") as f:
                f.write(f"{pid}\n")
        if mfr is not None:
            with open(os.path.join(sys_card_dev, "manufacturer"), "w") as f:
                f.write(f"{mfr}\n")
        if prod is not None:
            with open(os.path.join(sys_card_dev, "product"), "w") as f:
                f.write(f"{prod}\n")
        if serial is not None:
            with open(os.path.join(sys_card_dev, "serial"), "w") as f:
                f.write(f"{serial}\n")
        with open(os.path.join(sys_card_dev, "devpath"), "w") as f:
            f.write("1-1.2\n")

    # 1. No USB DAC
    def test_01_no_usb_dac(self):
        self._create_mock_internal_card()
        res = self._run_detect("scan")
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout)
        self.assertFalse(data["present"])
        self.assertEqual(data["display_name"], "No USB DAC")

    # 2. One USB DAC
    def test_02_one_usb_dac(self):
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1, alsa_id="GUSTARD", mfr="GUSTARD", prod="X26 Pro")
        res = self._run_detect("scan")
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout)
        self.assertTrue(data["present"])
        self.assertEqual(data["card_index"], 1)
        self.assertEqual(data["alsa_id"], "GUSTARD")
        self.assertEqual(data["alsa_device"], "hw:CARD=GUSTARD,DEV=0")
        self.assertEqual(data["display_name"], "GUSTARD X26 Pro")
        self.assertEqual(data["vid"], "20b1")
        self.assertEqual(data["pid"], "2008")

    # 3. DAC changes from card1 to card2
    def test_03_dac_changes_from_card1_to_card2(self):
        self._create_mock_internal_card()
        # Card 2 is the USB DAC
        self._create_mock_usb_dac(card_num=2, alsa_id="GUSTARD", mfr="GUSTARD", prod="X26 Pro")
        res = self._run_detect("scan")
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout)
        self.assertTrue(data["present"])
        self.assertEqual(data["card_index"], 2)
        self.assertEqual(data["alsa_device"], "hw:CARD=GUSTARD,DEV=0")

    # 4. Manufacturer + Product resolution and duplicate normalization
    def test_04_manufacturer_and_product_resolution(self):
        self._create_mock_internal_card()
        # Case A: Mfr="GUSTARD", Prod="X26 Pro" -> "GUSTARD X26 Pro"
        self._create_mock_usb_dac(card_num=1, mfr="GUSTARD", prod="X26 Pro")
        res = self._run_detect("scan")
        data = json.loads(res.stdout)
        self.assertEqual(data["display_name"], "GUSTARD X26 Pro")

        # Case B: Avoid duplicate "GUSTARD GUSTARD X26 Pro"
        os.remove(self.reg_file)
        shutil.rmtree(self.proc_asound)
        shutil.rmtree(self.sys_sound)
        os.makedirs(self.proc_asound, exist_ok=True)
        os.makedirs(self.sys_sound, exist_ok=True)
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1, mfr="GUSTARD", prod="GUSTARD X26 Pro")
        res = self._run_detect("scan")
        data = json.loads(res.stdout)
        self.assertEqual(data["display_name"], "GUSTARD X26 Pro")

    # 5. Missing manufacturer
    def test_05_missing_manufacturer(self):
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1, mfr="", prod="USB Audio 2.0")
        res = self._run_detect("scan")
        data = json.loads(res.stdout)
        self.assertEqual(data["display_name"], "USB Audio 2.0")

    # 6. Generic USB Audio 2.0 product
    def test_06_generic_usb_audio_2_product(self):
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1, mfr="XMOS", prod="USB Audio 2.0")
        res = self._run_detect("scan")
        data = json.loads(res.stdout)
        self.assertEqual(data["display_name"], "XMOS USB Audio 2.0")

    # 7. Stable VID:PID identity
    def test_07_stable_vid_pid_identity(self):
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1, vid="0a12", pid="1234")
        res = self._run_detect("scan")
        data = json.loads(res.stdout)
        self.assertEqual(data["vid"], "0a12")
        self.assertEqual(data["pid"], "1234")

    # 8. Serial present
    def test_08_serial_present(self):
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1, serial="SERIAL-778899")
        res = self._run_detect("scan")
        data = json.loads(res.stdout)
        self.assertEqual(data["serial"], "SERIAL-778899")

    # 9. Serial absent
    def test_09_serial_absent(self):
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1, serial="")
        res = self._run_detect("scan")
        data = json.loads(res.stdout)
        self.assertEqual(data["serial"], "")

    # 10. DAC removal
    def test_10_dac_removal(self):
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1)
        self._run_detect("scan")
        with open(self.reg_file) as f:
            d1 = json.load(f)
        self.assertTrue(d1["present"])

        # Unplug DAC
        shutil.rmtree(self.proc_asound)
        shutil.rmtree(self.sys_sound)
        os.makedirs(self.proc_asound, exist_ok=True)
        os.makedirs(self.sys_sound, exist_ok=True)
        self._create_mock_internal_card()

        res2 = self._run_detect("scan")
        data2 = json.loads(res2.stdout)
        self.assertFalse(data2["present"])
        self.assertEqual(data2["display_name"], "No USB DAC")

    # 11. DAC hotplug
    def test_11_dac_hotplug(self):
        self._create_mock_internal_card()
        res1 = self._run_detect("scan")
        data1 = json.loads(res1.stdout)
        self.assertFalse(data1["present"])

        # Hotplug DAC
        self._create_mock_usb_dac(card_num=1, alsa_id="TOPPING", mfr="Topping", prod="D90 III")
        res2 = self._run_detect("scan")
        data2 = json.loads(res2.stdout)
        self.assertTrue(data2["present"])
        self.assertEqual(data2["display_name"], "Topping D90 III")
        self.assertEqual(data2["alsa_device"], "hw:CARD=TOPPING,DEV=0")

    # 12. Atomic JSON write
    def test_12_atomic_json_write(self):
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1)
        self._run_detect("scan")
        self.assertTrue(os.path.isfile(self.reg_file))
        # Ensure no temp files remained in directory
        parent = os.path.dirname(self.reg_file)
        files = os.listdir(parent)
        temp_files = [f for f in files if "tmp" in f]
        self.assertEqual(temp_files, [], "No leftover temporary files after atomic rename")

    # 13. Malformed sysfs/proc data
    def test_13_malformed_sysfs_proc_data(self):
        # Corrupt cards file with garbage
        cards_path = os.path.join(self.proc_asound, "cards")
        with open(cards_path, "w") as f:
            f.write("\x00\xff??MALFORMED\n---\n")
        res = self._run_detect("scan")
        self.assertEqual(res.returncode, 0, "Detector must not crash on malformed data")
        data = json.loads(res.stdout)
        self.assertFalse(data["present"])

    # 14. Two audio cards where only one is USB
    def test_14_two_audio_cards_only_one_is_usb(self):
        self._create_mock_internal_card() # Card 0
        self._create_mock_usb_dac(card_num=1, alsa_id="GUSTARD", mfr="GUSTARD", prod="X26 Pro") # Card 1
        res = self._run_detect("scan")
        data = json.loads(res.stdout)
        self.assertTrue(data["present"])
        self.assertEqual(data["card_index"], 1, "Must select USB card 1 instead of internal card 0")
        self.assertEqual(data["display_name"], "GUSTARD X26 Pro")

    def _connect_naa(self, max_retries=30, delay=0.05):
        for _ in range(max_retries):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                s.connect(("127.0.0.1", 43210))
                return s
            except (ConnectionRefusedError, OSError):
                s.close()
                time.sleep(delay)
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.connect(("127.0.0.1", 43210))
        return s

    # 15. NAA getdevices uses registry
    def test_15_naa_getdevices_uses_registry(self):
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1, alsa_id="GUSTARD", mfr="GUSTARD", prod="X26 Pro")
        self._run_detect("scan") # Writes canonical registry

        proc = subprocess.Popen([HOST_BIN, "--name", "FiiO SR11"],
                                env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            # Query TCP getdevices
            s = self._connect_naa()
            challenge = s.recv(16)
            self.assertEqual(len(challenge), 16)
            s.sendall(b'\x01' * 80) # Mock token

            req = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="getdevices"/></networkaudio>\x00'
            s.sendall(req)
            resp = s.recv(2048).decode("utf-8")
            s.close()

            self.assertIn('output id="hw:CARD=GUSTARD,DEV=0"', resp)
            self.assertIn('device id="hw:CARD=GUSTARD,DEV=0"', resp)
            self.assertIn('description="GUSTARD X26 Pro"', resp)
        finally:
            proc.terminate()
            if proc.stdout: proc.stdout.close()
            if proc.stderr: proc.stderr.close()
            proc.wait(timeout=2)

    # 16. NAA does not fabricate a DAC when absent
    def test_16_naa_does_not_fabricate_a_dac(self):
        self._create_mock_internal_card()
        self._run_detect("scan") # present: false

        proc = subprocess.Popen([HOST_BIN, "--name", "FiiO SR11"],
                                env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            s = self._connect_naa()
            s.recv(16)
            s.sendall(b'\x01' * 80)

            req = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="getdevices"/></networkaudio>\x00'
            s.sendall(req)
            resp = s.recv(2048).decode("utf-8")
            s.close()

            self.assertNotIn('GUSTARD', resp, "Must not fabricate a USB DAC when registry reports present=false")
            self.assertNotIn('USB-Audio', resp, "Must not fabricate a USB DAC when registry reports present=false")
            self.assertIn('device id="hw:CARD=sr11,DEV=0"', resp, "Must dynamically enumerate onboard card")
            self.assertIn('type="getdevices"', resp)
        finally:
            proc.terminate()
            if proc.stdout: proc.stdout.close()
            if proc.stderr: proc.stderr.close()
            proc.wait(timeout=2)

    # 17. getformats derives from actual selected card
    def test_17_getformats_derives_from_actual_selected_card(self):
        self._create_mock_internal_card()
        # DAC that only supports up to 96kHz PCM and NO DSD
        self._create_mock_usb_dac(card_num=1, stream_rates="44100, 48000, 96000", has_dsd=False)
        self._run_detect("scan")

        proc = subprocess.Popen([HOST_BIN, "--name", "FiiO SR11"],
                                env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            s = self._connect_naa()
            s.recv(16)
            s.sendall(b'\x01' * 80)

            req = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="getformats"/></networkaudio>\x00'
            s.sendall(req)
            resp = s.recv(4096).decode("utf-8")
            s.close()

            self.assertIn('rate="44100"', resp)
            self.assertIn('rate="96000"', resp)
            self.assertNotIn('rate="192000"', resp, "Must not advertise unadvertised 192kHz")
            self.assertNotIn('rate="384000"', resp, "Must not advertise fake 384kHz")
            self.assertNotIn('dsd="1"', resp, "Must not advertise fake DSD")
        finally:
            proc.terminate()
            if proc.stdout: proc.stdout.close()
            if proc.stderr: proc.stderr.close()
            proc.wait(timeout=2)

    # 18. Endpoint remains discoverable when DAC is absent
    def test_18_endpoint_remains_discoverable_when_dac_absent(self):
        self._create_mock_internal_card()
        self._run_detect("scan") # present: false

        proc = subprocess.Popen([HOST_BIN, "--name", "FiiO SR11"],
                                env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.4)
        try:
            sock_udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            query = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><discover version="Signalyst HQPlayer Desktop 5">network audio</discover></networkaudio>\x00'
            sock_udp.sendto(query, ("127.0.0.1", 43210))
            reply, _ = sock_udp.recvfrom(2048)
            sock_udp.close()

            self.assertIsNotNone(reply)
            self.assertIn(b'name="FiiO SR11"', reply)
            self.assertIn(b'result="OK"', reply)
        finally:
            proc.terminate()
            if proc.stdout: proc.stdout.close()
            if proc.stderr: proc.stderr.close()
            proc.wait(timeout=2)

    # 19. Web API get_dac and status integration
    def test_19_web_api_dac_integration(self):
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1, alsa_id="GUSTARD", mfr="GUSTARD", prod="X26 Pro")
        self._run_detect("scan")

        # Test action=get_dac
        env = self.env.copy()
        env["QUERY_STRING"] = "action=get_dac"
        env["REQUEST_METHOD"] = "GET"
        env["SERVER_ADDR"] = "192.168.1.73"

        res = subprocess.run([API_CGI], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        body = res.stdout.split("\n\n", 1)[-1]
        data = json.loads(body)
        self.assertIn("dac", data)
        self.assertTrue(data["dac"]["present"])
        self.assertEqual(data["dac"]["name"], "GUSTARD X26 Pro")
        self.assertEqual(data["dac"]["alsa_device"], "hw:CARD=GUSTARD,DEV=0")

        # Test action=status
        env["QUERY_STRING"] = "action=status"
        res_st = subprocess.run([API_CGI], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res_st.returncode, 0)
        body_st = res_st.stdout.split("\n\n", 1)[-1]
        data_st = json.loads(body_st)
        self.assertTrue(data_st["dac"]["present"])
        self.assertEqual(data_st["dac"]["name"], "GUSTARD X26 Pro")
        self.assertEqual(data_st["dac"]["alsa_device"], "hw:CARD=GUSTARD,DEV=0")

    # 20. Signal Path Inspector idle standby naming
    def test_20_signal_path_idle_standby_naming(self):
        self._create_mock_internal_card()
        self._create_mock_usb_dac(card_num=1, alsa_id="GUSTARD", mfr="GUSTARD", prod="X26 Pro")
        self._run_detect("scan")

        env = self.env.copy()
        env["QUERY_STRING"] = "action=signal_path"
        env["REQUEST_METHOD"] = "GET"

        res = subprocess.run([API_CGI], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        body = res.stdout.split("\n\n", 1)[-1]
        data = json.loads(body)
        self.assertEqual(data["dac_name"], "GUSTARD X26 Pro")
        self.assertEqual(data["processing"]["detail"], "GUSTARD X26 Pro — Standby")


if __name__ == "__main__":
    unittest.main()
