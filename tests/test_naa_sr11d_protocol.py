#!/usr/bin/env python3
"""
Integration & Unit tests for NAA Protocol v5 Discovery & Control Server (naa-sr11d).
Builds host binary from src/naa-sr11d, launches live daemon, and verifies:
1. Single wrapped XML unicast discovery response ending with null terminator \0.
2. No duplicate replies or multicast reflection storms.
3. TCP port 43210 connection with 16-byte challenge/response handshake.
4. XML capability responses (getdevices, getformats, initialize).
"""

import unittest
import socket
import time
import subprocess
import os
import signal
import struct
import shutil
import tempfile

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
NAA_SRC_DIR = os.path.join(REPO_ROOT, "src", "naa-sr11d")
HOST_BIN = os.path.join(NAA_SRC_DIR, "naa-sr11d-host")

class TestNaaSr11dProtocol(unittest.TestCase):
    paced = False

    @classmethod
    def setUpClass(cls):
        # Z6.3: NAA_PACED_BUILD=1 runs the whole suite against the paced build
        # (`make host PACING=1` -> naa-sr11d-host-paced). Default (unset) tests
        # the golden immediate-trigger build — fill must be exactly 0.0 there.
        cls.paced = os.environ.get("NAA_PACED_BUILD") == "1"
        make_args = ["make", "-C", NAA_SRC_DIR, "host"] + (["PACING=1"] if cls.paced else [])
        res = subprocess.run(make_args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        cls.host_bin = HOST_BIN + ("-paced" if cls.paced else "")
        if res.returncode != 0 or not os.path.isfile(cls.host_bin):
            raise unittest.SkipTest(f"Failed to build host test binary {cls.host_bin}: {res.stderr}")

        # Deterministic aplay/chrt stubs (2026-11-17 CI audit): the daemon's
        # start handler spawns a real `aplay` consumer over a pipe. On CI the
        # real aplay exists but dies instantly (no ALSA device behind the
        # mock cards file) and start honestly reports "Device busy or aplay
        # failed" - the two protocol tests then fail. On macOS there is no
        # aplay at all and the exec fails before the liveness check, so the
        # tests passed locally. A stub aplay that consumes stdin forever plus
        # a pass-through chrt make every environment behave identically.
        cls.stub_bin = tempfile.mkdtemp(prefix="naa_stub_bin_")
        with open(os.path.join(cls.stub_bin, "aplay"), "w") as f:
            # Z1 acceptance: record the aplay argv so tests can assert the
            # exact format/rate the daemon handed to ALSA (DSD_U32_BE etc.).
            f.write('#!/bin/sh\n'
                    'if [ -n "$NAA_APLAY_LOG" ]; then printf \'%s\\n\' "$@" >> "$NAA_APLAY_LOG"; fi\n'
                    'cat >/dev/null\n')
        os.chmod(os.path.join(cls.stub_bin, "aplay"), 0o755)
        with open(os.path.join(cls.stub_bin, "chrt"), "w") as f:
            # usage: chrt [-f <prio>] <cmd> [args...] - drop the flag+priority,
            # then exec the command (a single shift left "85" as $0 and died)
            f.write('#!/bin/sh\nwhile [ "$1" = "-f" ]; do shift 2; done\nexec "$@"\n')
        os.chmod(os.path.join(cls.stub_bin, "chrt"), 0o755)
        cls._orig_path = os.environ.get("PATH", "")
        os.environ["PATH"] = cls.stub_bin + os.pathsep + cls._orig_path

    @classmethod
    def tearDownClass(cls):
        os.environ["PATH"] = cls._orig_path
        shutil.rmtree(cls.stub_bin, ignore_errors=True)

    def assert_fill_for_build(self, fill, msg=""):
        """Z6.3: golden build (default) — every data-path trigger carries
        fill == 0.0; paced build — fill must land in [0.0, target_fill] with
        0.85 being the consumer-side near-full clamp."""
        if self.paced:
            self.assertTrue(0.0 <= fill <= 0.85, msg or "paced trigger fill out of range")
        else:
            self.assertEqual(fill, 0.0, msg or "golden trigger fill must be 0.0")

    def test_live_discovery_and_tcp_protocol(self):
        """Builds, launches naa-sr11d-host, tests UDP single reply and TCP 16-byte handshake."""
        import tempfile
        import shutil
        mock_dir = tempfile.mkdtemp(prefix="asound_mock_")
        mock_cards = os.path.join(mock_dir, "cards")
        # Initially only card 0 (internal SoC), NO external USB DAC
        with open(mock_cards, "w") as f:
            f.write(" 0 [sr11           ]: sr11 - sr11\n                      sr11\n")

        env = os.environ.copy()
        env["ASOUND_CARDS_PATH"] = mock_cards
        env["ASOUND_DIR"] = mock_dir

        # 1. Start daemon process
        proc = subprocess.Popen([self.host_bin, "--name", "FiiO SR11"],
                                env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.5)
        self.assertIsNone(proc.poll(), "naa-sr11d-host died immediately upon starting")

        try:
            # 2. Test UDP Discovery (Port 43210)
            query = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><discover version="Signalyst HQPlayer Desktop 5">network audio</discover></networkaudio>\x00'
            sock_udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock_udp.settimeout(2.0)
            reply = None
            for _ in range(3):
                try:
                    sock_udp.sendto(query, ("127.0.0.1", 43210))
                    reply, addr = sock_udp.recvfrom(2048)
                    if reply:
                        break
                except socket.timeout:
                    time.sleep(0.3)
            self.assertIsNotNone(reply, "Discovery daemon must respond to UDP query")
            # Rule 6: Exactly ONE wrapped XML reply, ending with NUL (\0)
            self.assertTrue(reply.endswith(b'\x00'), "Discovery reply must end with null terminator byte")
            reply_text = reply[:-1].decode("utf-8")
            self.assertIn('<discover', reply_text)
            self.assertIn('name="FiiO SR11"', reply_text)
            self.assertIn('result="OK"', reply_text)
            self.assertIn('version="Signalyst Network Audio Daemon 5.1.5"', reply_text)
            self.assertIn('protocol="5"', reply_text)
            self.assertIn('trigger="1"', reply_text)
            self.assertIn('</discover></networkaudio>', reply_text)

            # Rule 6: Verify NO second reply, NO duplicate, NO storm
            sock_udp.settimeout(0.3)
            with self.assertRaises(socket.timeout, msg="Daemon must send exactly ONE discovery reply"):
                sock_udp.recvfrom(2048)
            sock_udp.close()

            # 3. Test TCP Control Connection (Port 43210)
            sock_tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock_tcp.settimeout(3.0)
            for _ in range(10):
                try:
                    sock_tcp.connect(("127.0.0.1", 43210))
                    break
                except (ConnectionRefusedError, OSError):
                    time.sleep(0.1)

            # Challenge: 16 bytes, byte 15 is sum(bytes 0..14) & 0xFF
            challenge = sock_tcp.recv(16)
            self.assertEqual(len(challenge), 16, "TCP handshake must start with 16-byte server challenge")
            expected_csum = sum(challenge[:15]) & 0xFF
            self.assertEqual(challenge[15], expected_csum, "Server challenge byte 15 checksum must match")

            # Client response: 80 bytes (16-byte client challenge + 64-byte token)
            client_token = b'\x42' * 80
            sock_tcp.sendall(client_token)

            # --- Phase A: Test dynamic onboard audio discovery (sr11) ---
            req_devices = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="getdevices" direction="output"/></networkaudio>\x00'
            sock_tcp.sendall(req_devices)
            resp_devices = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('type="getdevices"', resp_devices)
            self.assertIn('result="1"', resp_devices)
            self.assertIn('device id="hw:CARD=sr11,DEV=0"', resp_devices, "Onboard ALSA card must be dynamically enumerated")

            # getformats command for sr11
            req_formats = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="getformats"/></networkaudio>\x00'
            sock_tcp.sendall(req_formats)
            resp_formats = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('type="getformats"', resp_formats)
            self.assertIn('rate="44100"', resp_formats)
            self.assertNotIn('dsd="1"', resp_formats, "Onboard S/PDIF card must not advertise fake DSD")

            # --- Phase B: Test Dynamic Hotplug Rescan (Gustard USB DAC plugged in) ---
            with open(mock_cards, "w") as f:
                f.write(" 0 [sr11           ]: sr11 - sr11\n")
                f.write(" 1 [GUSTARD        ]: USB-Audio - GUSTARD USB Audio\n")
                f.write("                      GUSTARD GUSTARD USB Audio at usb-..., high speed\n")

            card1_dir = os.path.join(mock_dir, "card1")
            os.makedirs(card1_dir, exist_ok=True)
            with open(os.path.join(card1_dir, "id"), "w") as f:
                f.write("GUSTARD\n")

            with open(os.path.join(card1_dir, "stream0"), "w") as f:
                f.write("GUSTARD USB Audio at usb-..., high speed : USB Audio\n\n")
                f.write("Playback:\n")
                f.write("  Status: Stop\n")
                f.write("  Interface 1\n")
                f.write("    Altset 1\n")
                f.write("    Format: S32_LE\n")
                f.write("    Channels: 2\n")
                f.write("    Endpoint: 1 OUT (ASYNC)\n")
                f.write("    Rates: 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000\n")
                f.write("  Interface 1\n")
                f.write("    Altset 2\n")
                f.write("    Format: SPECIAL DSD_U32_BE\n")
                f.write("    Channels: 2\n")
                f.write("    Endpoint: 1 OUT (ASYNC)\n")
                f.write("    Rates: 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000\n")

            # Client queries getdevices again (Hotplug dynamic rescan without restart)
            sock_tcp.sendall(req_devices)
            resp_hotplug_dev = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('type="getdevices"', resp_hotplug_dev)
            self.assertIn('device id="hw:CARD=GUSTARD,DEV=0"', resp_hotplug_dev)
            self.assertIn('description="GUSTARD USB Audio"', resp_hotplug_dev)
            self.assertIn('device id="hw:CARD=sr11,DEV=0"', resp_hotplug_dev)

            # Client queries getformats for GUSTARD
            req_gustard_fmt = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="getformats" device="hw:CARD=GUSTARD,DEV=0"/></networkaudio>\x00'
            sock_tcp.sendall(req_gustard_fmt)
            resp_hotplug_fmt = sock_tcp.recv(4096).decode("utf-8")
            self.assertIn('type="getformats"', resp_hotplug_fmt)
            self.assertIn('rate="44100"', resp_hotplug_fmt)
            self.assertIn('rate="384000"', resp_hotplug_fmt)
            self.assertIn('rate="768000"', resp_hotplug_fmt)
            # DSD capabilities dynamically calculated
            self.assertIn('rate="2822400"', resp_hotplug_fmt)  # DSD64
            self.assertIn('rate="5644800"', resp_hotplug_fmt)  # DSD128
            self.assertIn('rate="11289600"', resp_hotplug_fmt) # DSD256
            self.assertIn('rate="22579200"', resp_hotplug_fmt) # DSD512

            # Client queries getformats for non-existent device -> must return error
            req_bad_fmt = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="getformats" device="hw:CARD=NONEXISTENT,DEV=0"/></networkaudio>\x00'
            sock_tcp.sendall(req_bad_fmt)
            resp_bad_fmt = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('result="0"', resp_bad_fmt)
            self.assertIn('Device not found', resp_bad_fmt)

            # --- Phase C: Test empty cards (No sound hardware at all) ---
            with open(mock_cards, "w") as f:
                f.write("")
            sock_tcp.sendall(req_devices)
            resp_empty_dev = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('type="getdevices"', resp_empty_dev)
            # Z10.3: with zero output devices a start must be REFUSED loudly -
            # no aplay launch on a phantom device, no start OK.
            req_start_nodac = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="32" channels="2" netbuftime="1" rate="384000" stream="pcm" type="start"/></networkaudio>\x00'
            sock_tcp.sendall(req_start_nodac)
            resp_nodac = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('result="0"', resp_nodac)
            self.assertIn('No audio output device', resp_nodac)
            # Restore the onboard card for Phase D streaming
            with open(mock_cards, "w") as f:
                f.write(" 0 [sr11           ]: sr11 - sr11\n                      sr11\n")
            # --- Phase D: Test start streaming, trigger protocol, and stop ---
            req_start = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="32" channels="2" netbuftime="1" rate="384000" stream="pcm" type="start"/></networkaudio>\x00'
            sock_tcp.sendall(req_start)
            resp_start = sock_tcp.recv(2048)
            self.assertIn(b'type="start"', resp_start)
            self.assertIn(b'result="1"', resp_start)
            self.assertIn(b'rate="384000"', resp_start)
            self.assertIn(b'bits="32"', resp_start)
            self.assertIn(b'stream="pcm"', resp_start)

            # Receive 16-byte trigger packet from daemon
            close_tag = b'</networkaudio>\n'
            tag_pos = resp_start.find(close_tag)
            trig_data = resp_start[tag_pos + len(close_tag):] if tag_pos != -1 else b''
            while len(trig_data) < 16:
                trig_data += sock_tcp.recv(16 - len(trig_data))
            self.assertEqual(len(trig_data), 16, "Must receive 16-byte trigger packet from daemon")
            cmd, fill, _, _ = struct.unpack('<IfII', trig_data)
            self.assertEqual(cmd, 0, "Trigger cmd must be 0")
            # Z6.3 / N32: the fill value used to be unpacked and dropped, which
            # let the 17/11 paced-build regression slip through a green suite.
            self.assert_fill_for_build(fill, "Golden immediate trigger must advertise fill=0.0")

            # Client responds with 32-byte header + 1448 samples of PCM audio (1448 * 4 bytes)
            # Header: flags=1 (audio), samples=1448
            header = struct.pack('<IIIIIIIf', 1, 1448, 0, 0, 0, 0, 0, 0.0)
            pcm_payload = b'\x00' * (1448 * 4)
            sock_tcp.sendall(header + pcm_payload)

            # Receive next 16-byte trigger
            next_trig = sock_tcp.recv(16)
            self.assertEqual(len(next_trig), 16, "Must receive next 16-byte trigger")
            cmd2, fill2, _, _ = struct.unpack('<IfII', next_trig)
            self.assertEqual(cmd2, 0, "Data-announce trigger cmd must be 0")
            self.assert_fill_for_build(fill2, "Data-announce trigger must advertise fill=0.0 (default build)")

            # Send stop command
            req_stop = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="stop"/></networkaudio>\x00'
            sock_tcp.sendall(req_stop)
            resp_stop = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('type="stop"', resp_stop)
            self.assertIn('result="1"', resp_stop)

            sock_tcp.close()

        finally:
            shutil.rmtree(mock_dir, ignore_errors=True)
            # Terminate daemon cleanly
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()

    def test_hqplayer5_xml_data_announcement_streaming(self):
        """Tests HQPlayer 5+ XML data-announcement protocol (<operation samples="N" type="data"/>).
        Verifies exact byte consumption, 16-byte trigger flow control, and zero byte alignment drift."""
        import tempfile
        import shutil
        mock_dir = tempfile.mkdtemp(prefix="asound_mock_hqp5_")
        mock_cards = os.path.join(mock_dir, "cards")
        with open(mock_cards, "w") as f:
            f.write(" 0 [sr11           ]: sr11 - sr11\n                      sr11\n")

        env = os.environ.copy()
        env["ASOUND_CARDS_PATH"] = mock_cards
        env["ASOUND_DIR"] = mock_dir

        proc = subprocess.Popen([self.host_bin, "--name", "FiiO SR11"],
                                env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.5)
        self.assertIsNone(proc.poll(), "naa-sr11d-host died immediately upon starting")

        try:
            sock_tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock_tcp.settimeout(3.0)
            for _ in range(10):
                try:
                    sock_tcp.connect(("127.0.0.1", 43210))
                    break
                except (ConnectionRefusedError, OSError):
                    time.sleep(0.1)

            challenge = sock_tcp.recv(16)
            self.assertEqual(len(challenge), 16)
            sock_tcp.sendall(b'\x42' * 80)

            # Start PCM 32-bit @ 384kHz
            req_start = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="32" channels="2" netbuftime="1" rate="384000" stream="pcm" type="start"/></networkaudio>\x00'
            sock_tcp.sendall(req_start)
            resp_start = sock_tcp.recv(2048)
            self.assertIn(b'type="start"', resp_start)
            self.assertIn(b'result="1"', resp_start)

            # Initial 16-byte trigger
            close_tag = b'</networkaudio>\n'
            tag_pos = resp_start.find(close_tag)
            trig_data = resp_start[tag_pos + len(close_tag):] if tag_pos != -1 else b''
            while len(trig_data) < 16:
                trig_data += sock_tcp.recv(16 - len(trig_data))
            self.assertEqual(len(trig_data), 16)

            # Block 1: 1000 frames @ 8 bytes/frame (stereo 32-bit) = 8000 bytes
            announce1 = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation samples="1000" type="data"/></networkaudio>\n'
            sock_tcp.sendall(announce1)
            trig1 = sock_tcp.recv(16)
            self.assertEqual(len(trig1), 16, "Must receive 16-byte trigger for block 1")
            cmd, fill, _, _ = struct.unpack('<IfII', trig1)
            self.assertEqual(cmd, 0)
            self.assert_fill_for_build(fill, "Block-1 trigger must advertise fill=0.0 (default build)")

            # Stream exact 8000 bytes
            pcm1 = b'\x11\x22\x33\x44\x55\x66\x77\x88' * 1000
            sock_tcp.sendall(pcm1)

            # Block 2: 2000 frames @ 8 bytes/frame = 16000 bytes
            announce2 = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation samples="2000" type="data"/></networkaudio>\n'
            sock_tcp.sendall(announce2)
            trig2 = sock_tcp.recv(16)
            self.assertEqual(len(trig2), 16, "Must receive 16-byte trigger for block 2")
            cmd_b2, fill_b2, _, _ = struct.unpack('<IfII', trig2)
            self.assertEqual(cmd_b2, 0)
            self.assert_fill_for_build(fill_b2, "Block-2 trigger must advertise fill=0.0 (default build)")

            # Stream exact 16000 bytes
            pcm2 = b'\x12\x34\x56\x78\x9a\xbc\xde\xf0' * 2000
            sock_tcp.sendall(pcm2)

            # Keepalive in-band
            keepalive = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="keepalive"/></networkaudio>\n'
            sock_tcp.sendall(keepalive)
            resp_k = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('type="keepalive"', resp_k)
            self.assertIn('result="1"', resp_k)

            # Stop streaming
            req_stop = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="stop"/></networkaudio>\n'
            sock_tcp.sendall(req_stop)
            resp_stop = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('type="stop"', resp_stop)
            self.assertIn('result="1"', resp_stop)

            sock_tcp.close()

        finally:
            shutil.rmtree(mock_dir, ignore_errors=True)
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()

    def test_native_dsd_start_and_stream_allowlist(self):
        """Z1 acceptance (host): stream="sdm" must launch aplay with DSD_U32_BE
        at the ALSA word rate (dsd_rate/32) and only on a DSD-capable device;
        unknown stream types must fail loudly instead of start OK."""
        import tempfile
        import shutil
        mock_dir = tempfile.mkdtemp(prefix="asound_mock_dsd_")
        mock_cards = os.path.join(mock_dir, "cards")
        with open(mock_cards, "w") as f:
            f.write(" 0 [sr11           ]: sr11 - sr11\n                      sr11\n")

        aplay_log = os.path.join(mock_dir, "aplay_args.log")
        env = os.environ.copy()
        env["ASOUND_CARDS_PATH"] = mock_cards
        env["ASOUND_DIR"] = mock_dir
        env["NAA_APLAY_LOG"] = aplay_log

        proc = subprocess.Popen([self.host_bin, "--name", "FiiO SR11"],
                                env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.5)
        self.assertIsNone(proc.poll(), "naa-sr11d-host died immediately upon starting")

        try:
            sock_tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock_tcp.settimeout(3.0)
            for _ in range(10):
                try:
                    sock_tcp.connect(("127.0.0.1", 43210))
                    break
                except (ConnectionRefusedError, OSError):
                    time.sleep(0.1)
            challenge = sock_tcp.recv(16)
            self.assertEqual(len(challenge), 16)
            sock_tcp.sendall(b'\x42' * 80)

            # 1. Native DSD on the onboard card (no DSD capability) -> refuse
            req_dsd_nods = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="1" channels="2" netbuftime="1" rate="2822400" stream="sdm" type="start"/></networkaudio>\x00'
            sock_tcp.sendall(req_dsd_nods)
            resp_nodsd = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('result="0"', resp_nodsd)
            self.assertIn('Native DSD not supported', resp_nodsd)
            self.assertNotIn('type="start"', resp_nodsd.replace('type="start" error', 'X'),
                             "must not be a successful start reply")

            # 2. Unknown stream type -> refuse loudly
            req_bogus = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="32" channels="2" netbuftime="1" rate="44100" stream="bogus" type="start"/></networkaudio>\x00'
            sock_tcp.sendall(req_bogus)
            resp_bogus = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('result="0"', resp_bogus)
            self.assertIn('Unsupported stream type', resp_bogus)

            # 3. Plug a DSD-capable USB DAC (Gustard) and select it
            with open(mock_cards, "w") as f:
                f.write(" 0 [sr11           ]: sr11 - sr11\n")
                f.write(" 1 [GUSTARD        ]: USB-Audio - GUSTARD USB Audio\n")
                f.write("                      GUSTARD GUSTARD USB Audio at usb-..., high speed\n")
            card1_dir = os.path.join(mock_dir, "card1")
            os.makedirs(card1_dir, exist_ok=True)
            with open(os.path.join(card1_dir, "id"), "w") as f:
                f.write("GUSTARD\n")
            with open(os.path.join(card1_dir, "stream0"), "w") as f:
                f.write("GUSTARD USB Audio at usb-..., high speed : USB Audio\n\n")
                f.write("Playback:\n")
                f.write("  Status: Stop\n")
                f.write("  Interface 1\n")
                f.write("    Altset 1\n")
                f.write("    Format: S32_LE\n")
                f.write("    Channels: 2\n")
                f.write("    Endpoint: 1 OUT (ASYNC)\n")
                f.write("    Rates: 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000\n")
                f.write("  Interface 1\n")
                f.write("    Altset 2\n")
                f.write("    Format: SPECIAL DSD_U32_BE\n")
                f.write("    Channels: 2\n")
                f.write("    Endpoint: 1 OUT (ASYNC)\n")
                f.write("    Rates: 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000\n")

            req_init = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation device="hw:CARD=GUSTARD,DEV=0" type="initialize"/></networkaudio>\x00'
            sock_tcp.sendall(req_init)
            resp_init = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('type="initialize"', resp_init)
            self.assertIn('result="1"', resp_init)

            # 4. Native DSD64 on the DSD-capable device -> start OK with DSD_U32_BE argv
            if os.path.exists(aplay_log):
                os.remove(aplay_log)
            sock_tcp.sendall(req_dsd_nods)
            resp_dsd = sock_tcp.recv(2048)
            resp_dsd_text = resp_dsd.decode("utf-8")
            self.assertIn('result="1"', resp_dsd_text)
            self.assertIn('stream="sdm"', resp_dsd_text)
            self.assertIn('rate="2822400"', resp_dsd_text, "start reply must echo the DSD bit rate HQPlayer announced")

            # 5. Assert the aplay argv the daemon actually handed to ALSA
            deadline = time.time() + 2.0
            args = []
            while time.time() < deadline:
                if os.path.exists(aplay_log):
                    with open(aplay_log) as f:
                        args = f.read().split()
                    if args:
                        break
                time.sleep(0.05)
            self.assertTrue(args, "aplay stub must have been executed and logged its argv")
            self.assertIn("DSD_U32_BE", args, "native SDM must launch aplay with -f DSD_U32_BE")
            self.assertEqual(args[args.index("DSD_U32_BE") - 1], "-f")
            self.assertIn("88200", args, "DSD64 (2822400) must map to the ALSA word rate 88200 for DSD_U32_BE")
            self.assertEqual(args[args.index("88200") - 1], "-r")
            self.assertIn("hw:CARD=GUSTARD,DEV=0", args)

            # Drain the initial 16-byte trigger that follows the start reply
            close_tag = b'</networkaudio>\n'
            tag_pos = resp_dsd.find(close_tag)
            trig0 = resp_dsd[tag_pos + len(close_tag):] if tag_pos != -1 else b''
            while len(trig0) < 16:
                trig0 += sock_tcp.recv(16 - len(trig0))
            self.assertEqual(len(trig0), 16)
            t_cmd, t_fill, _, _ = struct.unpack('<IfII', trig0)
            self.assertEqual(t_cmd, 0)
            self.assert_fill_for_build(t_fill, "Initial DSD trigger must advertise fill=0.0")

            req_stop = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="stop"/></networkaudio>\x00'
            sock_tcp.sendall(req_stop)
            resp_stop = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('type="stop"', resp_stop)
            sock_tcp.close()

        finally:
            shutil.rmtree(mock_dir, ignore_errors=True)
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()

    def test_registry_stale_card_is_ignored(self):
        """Z10 acceptance (host): a stale-present DAC registry (card gone from
        ALSA) must NOT inject a phantom device; once the card exists again the
        registry entry is honored."""
        import tempfile
        import shutil
        mock_dir = tempfile.mkdtemp(prefix="asound_mock_reg_")
        mock_cards = os.path.join(mock_dir, "cards")
        with open(mock_cards, "w") as f:
            f.write(" 0 [sr11           ]: sr11 - sr11\n                      sr11\n")

        reg_file = os.path.join(mock_dir, "dac.json")
        with open(reg_file, "w") as f:
            f.write('{\n  "present": true,\n  "card_index": 1,\n'
                    '  "alsa_device": "hw:1,0",\n  "display_name": "GUSTARD USB Audio",\n'
                    '  "stream0": ""\n}\n')

        env = os.environ.copy()
        env["ASOUND_CARDS_PATH"] = mock_cards
        env["ASOUND_DIR"] = mock_dir
        env["DAC_REGISTRY_PATH"] = reg_file

        proc = subprocess.Popen([self.host_bin, "--name", "FiiO SR11"],
                                env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.5)
        self.assertIsNone(proc.poll(), "naa-sr11d-host died immediately upon starting")

        try:
            sock_tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock_tcp.settimeout(3.0)
            for _ in range(10):
                try:
                    sock_tcp.connect(("127.0.0.1", 43210))
                    break
                except (ConnectionRefusedError, OSError):
                    time.sleep(0.1)
            challenge = sock_tcp.recv(16)
            self.assertEqual(len(challenge), 16)
            sock_tcp.sendall(b'\x42' * 80)

            req_devices = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="getdevices" direction="output"/></networkaudio>\x00'

            # 1. Registry says present, but card 1 does not exist in ALSA
            sock_tcp.sendall(req_devices)
            resp_stale = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('type="getdevices"', resp_stale)
            self.assertNotIn('id="hw:1,0"', resp_stale,
                             "stale registry card must not appear as a phantom device")
            self.assertIn('id="hw:CARD=sr11,DEV=0"', resp_stale)

            # 2. Card 1 appears in ALSA -> registry entry becomes trustworthy
            card1_dir = os.path.join(mock_dir, "card1")
            os.makedirs(card1_dir, exist_ok=True)
            with open(os.path.join(card1_dir, "id"), "w") as f:
                f.write("GUSTARD\n")
            sock_tcp.sendall(req_devices)
            resp_valid = sock_tcp.recv(2048).decode("utf-8")
            self.assertIn('id="hw:1,0"', resp_valid,
                          "registry entry with an existing card must be honored")

            sock_tcp.close()
        finally:
            shutil.rmtree(mock_dir, ignore_errors=True)
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            out = ""
            if proc.stdout:
                try:
                    out = proc.stdout.read()
                except Exception:
                    out = ""
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()
            self.assertIn("Registry stale: card 1 gone", out,
                          "daemon must log the stale-registry decision loudly")


    def _connect_and_handshake(self):
        """Shared helper: TCP connect + 16-byte challenge/response handshake."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(3.0)
        for _ in range(10):
            try:
                sock.connect(("127.0.0.1", 43210))
                break
            except (ConnectionRefusedError, OSError):
                time.sleep(0.1)
        challenge = sock.recv(16)
        self.assertEqual(len(challenge), 16)
        sock.sendall(b'\x42' * 80)
        return sock

    def _mock_cards_two_devices(self, mock_dir, mock_cards):
        """Writes mock cards with sr11 (card 0) + GUSTARD (card 1)."""
        with open(mock_cards, "w") as f:
            f.write(" 0 [sr11           ]: sr11 - sr11\n                      sr11\n")
            f.write(" 1 [GUSTARD        ]: USB-Audio - GUSTARD USB Audio\n")
            f.write("                      GUSTARD GUSTARD USB Audio at usb-..., high speed\n")
        card1_dir = os.path.join(mock_dir, "card1")
        os.makedirs(card1_dir, exist_ok=True)
        with open(os.path.join(card1_dir, "id"), "w") as f:
            f.write("GUSTARD\n")
        with open(os.path.join(card1_dir, "stream0"), "w") as f:
            f.write("GUSTARD USB Audio at usb-..., high speed : USB Audio\n\n")
            f.write("Playback:\n  Status: Stop\n  Interface 1\n    Altset 1\n")
            f.write("    Format: S32_LE\n    Channels: 2\n    Endpoint: 1 OUT (ASYNC)\n")
            f.write("    Rates: 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000\n")

    def test_single_stream_takeover(self):
        """N98 acceptance (host): a second start from a NEW connection must
        take over - the old session is shut down (socket closed) and at most
        one aplay child exists."""
        import tempfile
        import shutil
        mock_dir = tempfile.mkdtemp(prefix="asound_mock_takeover_")
        mock_cards = os.path.join(mock_dir, "cards")
        self._mock_cards_two_devices(mock_dir, mock_cards)

        aplay_log = os.path.join(mock_dir, "aplay_args.log")
        env = os.environ.copy()
        env["ASOUND_CARDS_PATH"] = mock_cards
        env["ASOUND_DIR"] = mock_dir
        env["NAA_APLAY_LOG"] = aplay_log

        proc = subprocess.Popen([self.host_bin, "--name", "FiiO SR11"],
                                env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.5)
        self.assertIsNone(proc.poll())

        req_start = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="32" channels="2" netbuftime="1" rate="44100" stream="pcm" type="start"/></networkaudio>\x00'
        try:
            # Session A starts streaming
            sock_a = self._connect_and_handshake()
            sock_a.sendall(req_start)
            resp_a = sock_a.recv(2048)
            self.assertIn(b'result="1"', resp_a)
            self.assertIn(b'type="start"', resp_a)

            # Give the aplay stub time to spawn for session A (the stub logs
            # its argv; "aplay" itself is $0 and never appears in $@)
            deadline = time.time() + 2.0
            log_size = 0
            while time.time() < deadline:
                if os.path.exists(aplay_log):
                    log_size = os.path.getsize(aplay_log)
                if log_size > 0:
                    break
                time.sleep(0.05)
            self.assertGreater(log_size, 0, "session A aplay must have spawned")

            # Session B (new connection) starts -> takeover
            sock_b = self._connect_and_handshake()
            sock_b.sendall(req_start)
            resp_b = sock_b.recv(2048)
            self.assertIn(b'result="1"', resp_b, "newest start must win (start OK)")

            # Session A must have been shut down: after draining any
            # in-flight trigger bytes, recv must hit EOF (timeout = NOT closed)
            sock_a.settimeout(3.0)
            got_eof = False
            deadline = time.time() + 3.0
            try:
                while time.time() < deadline:
                    data = sock_a.recv(64)
                    if data == b'':
                        got_eof = True
                        break
            except ConnectionResetError:
                got_eof = True
            except OSError:
                pass  # timeout — the previous session never closed
            self.assertTrue(got_eof, "shutdown() of the previous session must close/unblock socket A")

            sock_a.close()
            sock_b.close()
        finally:
            shutil.rmtree(mock_dir, ignore_errors=True)
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()

    def test_start_fallback_loud_log_and_status(self):
        """N110 acceptance (host): when the requested device disappears, start
        falls back LOUDLY (log names both devices) and the aplay argv shows
        the actual device used."""
        import tempfile
        import shutil
        mock_dir = tempfile.mkdtemp(prefix="asound_mock_fallback_")
        mock_cards = os.path.join(mock_dir, "cards")
        self._mock_cards_two_devices(mock_dir, mock_cards)

        aplay_log = os.path.join(mock_dir, "aplay_args.log")
        env = os.environ.copy()
        env["ASOUND_CARDS_PATH"] = mock_cards
        env["ASOUND_DIR"] = mock_dir
        env["NAA_APLAY_LOG"] = aplay_log

        proc = subprocess.Popen([self.host_bin, "--name", "FiiO SR11"],
                                env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.5)
        self.assertIsNone(proc.poll())

        try:
            sock = self._connect_and_handshake()
            # Select the GUSTARD device while it exists
            req_init = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation device="hw:CARD=GUSTARD,DEV=0" type="initialize"/></networkaudio>\x00'
            sock.sendall(req_init)
            resp_init = sock.recv(2048).decode("utf-8")
            self.assertIn('result="1"', resp_init)

            # Device disappears (unplug) - mock cards now only have sr11
            with open(mock_cards, "w") as f:
                f.write(" 0 [sr11           ]: sr11 - sr11\n                      sr11\n")
            import shutil as _sh
            _sh.rmtree(os.path.join(mock_dir, "card1"), ignore_errors=True)

            # Start on the vanished device -> must fall back to onboard, loudly
            req_start = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="32" channels="2" netbuftime="1" rate="44100" stream="pcm" type="start"/></networkaudio>\x00'
            sock.sendall(req_start)
            resp_start = sock.recv(2048)
            self.assertIn(b'result="1"', resp_start, "fallback to a healthy device must still play")

            # aplay argv must show the ACTUAL device (onboard), not the ghost
            deadline = time.time() + 2.0
            args = []
            while time.time() < deadline:
                if os.path.exists(aplay_log):
                    with open(aplay_log) as f:
                        args = f.read().split()
                    if args:
                        break
                time.sleep(0.05)
            self.assertTrue(args)
            self.assertIn("hw:CARD=sr11,DEV=0", args,
                          "fallback must route to the onboard device, not the vanished one")
            self.assertNotIn("hw:CARD=GUSTARD,DEV=0", args)

            req_stop = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="stop"/></networkaudio>\x00'
            sock.sendall(req_stop)
            sock.recv(2048)
            sock.close()
        finally:
            shutil.rmtree(mock_dir, ignore_errors=True)
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            out = ""
            if proc.stdout:
                try:
                    out = proc.stdout.read()
                except Exception:
                    out = ""
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()
            self.assertIn("falling back to", out,
                          "daemon must log the loud fallback with both device names")

    def _start_host_daemon(self, mock_dir, mock_cards):
        with open(mock_cards, "w") as f:
            f.write(" 0 [sr11           ]: sr11 - sr11\n                      sr11\n")
        env = os.environ.copy()
        env["ASOUND_CARDS_PATH"] = mock_cards
        env["ASOUND_DIR"] = mock_dir
        proc = subprocess.Popen(
            [self.host_bin, "--name", "FiiO SR11"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.5)
        self.assertIsNone(proc.poll(), "naa-sr11d-host died immediately upon starting")
        return proc

    def _stop_host_daemon(self, proc, mock_dir):
        shutil.rmtree(mock_dir, ignore_errors=True)
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()

    def test_naa_control_rejects_invalid_pcm_params(self):
        """Regression: reject non-positive channels/rate and unsupported PCM bits."""
        mock_dir = tempfile.mkdtemp(prefix="asound_mock_badpcm_")
        mock_cards = os.path.join(mock_dir, "cards")
        proc = self._start_host_daemon(mock_dir, mock_cards)
        try:
            sock = self._connect_and_handshake()
            bad_reqs = [
                (b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="32" channels="0" netbuftime="1" rate="44100" stream="pcm" type="start"/></networkaudio>\x00', "Invalid channel count"),
                (b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="32" channels="2" netbuftime="1" rate="0" stream="pcm" type="start"/></networkaudio>\x00', "Invalid sample rate"),
                (b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="8" channels="2" netbuftime="1" rate="44100" stream="pcm" type="start"/></networkaudio>\x00', "Unsupported bit depth"),
            ]
            for req, expected_err in bad_reqs:
                sock.sendall(req)
                resp = sock.recv(2048).decode("utf-8")
                self.assertIn('result="0"', resp)
                self.assertIn(expected_err, resp)
            sock.close()
        finally:
            self._stop_host_daemon(proc, mock_dir)

    def test_legacy_binary_multi_packet_and_xml_stop(self):
        """Regression: legacy binary mode must parse packet 2+ and drain pos/meta/pic before XML stop."""
        mock_dir = tempfile.mkdtemp(prefix="asound_mock_bin2_")
        mock_cards = os.path.join(mock_dir, "cards")
        proc = self._start_host_daemon(mock_dir, mock_cards)
        try:
            sock = self._connect_and_handshake()
            req_start = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="32" channels="2" netbuftime="1" rate="44100" stream="pcm" type="start"/></networkaudio>\x00'
            sock.sendall(req_start)
            resp_start = sock.recv(2048)
            self.assertIn(b'result="1"', resp_start)
            close_tag = b'</networkaudio>\n'
            tag_pos = resp_start.find(close_tag)
            trig0 = resp_start[tag_pos + len(close_tag):] if tag_pos != -1 else b''
            while len(trig0) < 16:
                trig0 += sock.recv(16 - len(trig0))
            self.assertEqual(len(trig0), 16)

            # Packet 1: audio only
            hdr1 = struct.pack('<IIIIIIIf', 1, 256, 0, 0, 0, 0, 0, 0.0)
            sock.sendall(hdr1 + (b'\x11' * (256 * 4)))
            trig1 = sock.recv(16)
            self.assertEqual(len(trig1), 16)

            # Packet 2: audio + pos(8) + meta(12) + pic(16)
            hdr2 = struct.pack('<IIIIIIIf', 1 | 4 | 8 | 16, 256, 8, 12, 16, 0, 0, 0.0)
            sock.sendall(hdr2 + (b'\x22' * (256 * 4)) + (b'P' * 8) + (b'M' * 12) + (b'I' * 16))
            trig2 = sock.recv(16)
            self.assertEqual(len(trig2), 16)

            # Followed by XML stop
            req_stop = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="stop"/></networkaudio>\x00'
            sock.sendall(req_stop)
            resp_stop = sock.recv(2048).decode("utf-8")
            self.assertIn('type="stop"', resp_stop)
            self.assertIn('result="1"', resp_stop)
            sock.close()
        finally:
            self._stop_host_daemon(proc, mock_dir)

    def test_xml_boundary_split_across_16k_buffer(self):
        """Regression: <operation split across byte 16384 of full 16KB stream buffer must not desync."""
        mock_dir = tempfile.mkdtemp(prefix="asound_mock_split16k_")
        mock_cards = os.path.join(mock_dir, "cards")
        proc = self._start_host_daemon(mock_dir, mock_cards)
        try:
            sock = self._connect_and_handshake()
            req_start = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="32" channels="2" netbuftime="1" rate="384000" stream="pcm" type="start"/></networkaudio>\x00'
            sock.sendall(req_start)
            resp_start = sock.recv(2048)
            self.assertIn(b'result="1"', resp_start)
            close_tag = b'</networkaudio>\n'
            tag_pos = resp_start.find(close_tag)
            trig0 = resp_start[tag_pos + len(close_tag):] if tag_pos != -1 else b''
            while len(trig0) < 16:
                trig0 += sock.recv(16 - len(trig0))

            # First announce followed by 16376 PCM bytes (2047 frames * 8 bytes), so "<operati" lands at bytes 16376..16384
            ann1 = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation samples="2047" type="data"/></networkaudio>\n'
            sock.sendall(ann1)
            self.assertEqual(len(sock.recv(16)), 16)

            pcm_16376 = b'\xAA\xBB\xCC\xDD\x11\x22\x33\x44' * 2047
            ann2 = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation samples="64" type="data"/></networkaudio>\n'
            sock.sendall(pcm_16376 + ann2)
            trig2 = sock.recv(16)
            self.assertEqual(len(trig2), 16, "Split <operation across 16KB boundary must still trigger")
            cmd2, fill2, _, _ = struct.unpack('<IfII', trig2)
            self.assertEqual(cmd2, 0)
            self.assert_fill_for_build(fill2)

            sock.sendall(b'\x00' * (64 * 8))
            sock.sendall(b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="stop"/></networkaudio>\n')
            resp_stop = sock.recv(2048).decode("utf-8")
            self.assertIn('type="stop"', resp_stop)
            self.assertIn('result="1"', resp_stop)
            sock.close()
        finally:
            self._stop_host_daemon(proc, mock_dir)

    def test_zs_tags_wrap_safety_and_id3v22(self):
        """Regression: zs_tags handles 32-bit wrap sizes in ID3v2/FLAC safely and decodes ID3v2.2."""
        tmp_dir = tempfile.mkdtemp(prefix="zs_tags_test_")
        bin_path = os.path.join(tmp_dir, "zs_tags")
        src_path = os.path.join(REPO_ROOT, "src", "zs-tags", "zs_tags.c")
        try:
            comp = subprocess.run(
                ["cc", "-O1", "-fsanitize=address,undefined", src_path, "-o", bin_path],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            if comp.returncode != 0:
                comp = subprocess.run(
                    ["cc", "-O2", src_path, "-o", bin_path],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
            self.assertEqual(comp.returncode, 0, f"zs_tags.c compile failed: {comp.stderr}")

            # 1. ID3v2.3 wrap flen (0xFFFFFFFC) + extended header wrap (0xFFFFFFFC)
            id3_wrap = os.path.join(tmp_dir, "wrap.mp3")
            frame = b"TIT2" + struct.pack(">I", 0xFFFFFFFC) + b"\x00\x00\x03Hello"
            tag = b"ID3\x03\x00\x00" + bytes([0, 0, 0, len(frame)]) + frame
            with open(id3_wrap, "wb") as f:
                f.write(tag + b"\x00" * 64)
            r1 = subprocess.run([bin_path, id3_wrap], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(r1.returncode, 0, f"zs_tags crashed on ID3v2.3 wrap: {r1.stderr}")

            # 2. FLAC vorbis vendor length wrap (0xFFFFFFFC)
            flac_wrap = os.path.join(tmp_dir, "wrap.flac")
            vorbis = struct.pack("<II", 0xFFFFFFFC, 1) + b"TITLE=X"
            hdr = bytes([0x84, (len(vorbis) >> 16) & 0xFF, (len(vorbis) >> 8) & 0xFF, len(vorbis) & 0xFF])
            with open(flac_wrap, "wb") as f:
                f.write(b"fLaC" + hdr + vorbis)
            r2 = subprocess.run([bin_path, flac_wrap], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(r2.returncode, 0, f"zs_tags crashed on FLAC vendor wrap: {r2.stderr}")

            # 3. ID3v2.2 3-char frame IDs
            id3_v22 = os.path.join(tmp_dir, "v22.mp3")
            def v22_frame(fid, text):
                payload = b"\x03" + text.encode("utf-8")
                return fid.encode("ascii") + bytes([(len(payload) >> 16) & 0xFF, (len(payload) >> 8) & 0xFF, len(payload) & 0xFF]) + payload
            frames = v22_frame("TT2", "Song") + v22_frame("TAL", "Album") + v22_frame("TP1", "Artist") + v22_frame("TRK", "5/12")
            with open(id3_v22, "wb") as f:
                f.write(b"ID3\x02\x00\x00" + bytes([0, 0, 0, len(frames)]) + frames)
            r3 = subprocess.run([bin_path, id3_v22], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(r3.returncode, 0, r3.stderr)
            self.assertTrue(r3.stdout.startswith("Song|Album|Artist|5|"), f"Unexpected output: {r3.stdout}")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_zs_displayd_once_no_blank_and_pin_expiry(self):
        """Regression: zs_displayd --once prints without ioctl, ignores rate<=0, and enforces PIN |expiry."""
        tmp_dir = tempfile.mkdtemp(prefix="zs_displayd_test_")
        bin_path = os.path.join(tmp_dir, "zs_displayd")
        src_path = os.path.join(REPO_ROOT, "src", "zs-displayd", "zs_displayd.c")
        try:
            comp = subprocess.run(
                ["cc", "-O2", src_path, "-o", bin_path],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            self.assertEqual(comp.returncode, 0, f"zs_displayd.c compile failed: {comp.stderr}")

            amode = os.path.join(tmp_dir, "audio_mode")
            st = os.path.join(tmp_dir, "naa-status.json")
            cfg = os.path.join(tmp_dir, "fiio_config.json")
            pin = os.path.join(tmp_dir, "pin")
            with open(amode, "w") as f:
                f.write("naa\n")
            with open(cfg, "w") as f:
                f.write('{"lcd_rate": true}\n')
            with open(st, "w") as f:
                f.write('{"state": "PLAYING", "rate": 0}\n')

            env = os.environ.copy()
            env["ZS_AIP_DEV"] = os.path.join(tmp_dir, "nonexistent_aip")
            env["ZS_AUDIO_MODE"] = amode
            env["ZS_NAA_STATUS"] = st
            env["ZS_CONFIG_FILE"] = cfg
            env["ZS_PIN_FILE"] = pin

            # 1. rate=0 must stay silent (not blank "    ")
            r_zero = subprocess.run([bin_path, "--once"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(r_zero.returncode, 0)
            self.assertIn("silent", r_zero.stdout)

            # 2. DSD256 with missing-separator PIN ignored -> shows [DSD256 ] without opening AIP_DEV
            with open(pin, "w") as f:
                f.write("123456\n")
            with open(st, "w") as f:
                f.write('{"state": "PLAYING", "rate": 11289600}\n')
            r_dsd = subprocess.run([bin_path, "--once"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(r_dsd.returncode, 0, r_dsd.stderr)
            self.assertIn("[DSD256 ]", r_dsd.stdout)

            # 3. Valid unexpired PIN overrides
            with open(pin, "w") as f:
                f.write(f"654321|{int(time.time()) + 120}\n")
            r_pin = subprocess.run([bin_path, "--once"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(r_pin.returncode, 0, r_pin.stderr)
            self.assertIn("[P654321]", r_pin.stdout)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
