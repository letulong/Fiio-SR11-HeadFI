#!/usr/bin/env python3
"""Tests for fiio-local-player.sh and Python-less / MPD-less api.cgi endpoints."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_PLAYER = REPO_ROOT / "src" / "scripts" / "fiio-local-player.sh"
API_CGI = REPO_ROOT / "src" / "www" / "cgi-bin" / "api.cgi"
SH_BIN = shutil.which("sh") or "/bin/sh"


class TestLocalPlayerAndApi(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp(prefix="sr11_lp_test_")
        self.bin_dir = os.path.join(self.td, "bin")
        self.state_dir = os.path.join(self.td, "state")
        self.music_dir = os.path.join(self.td, "music")
        os.makedirs(self.bin_dir, exist_ok=True)
        os.makedirs(self.state_dir, exist_ok=True)
        os.makedirs(self.music_dir, exist_ok=True)

        self.track1 = os.path.join(self.music_dir, "01.flac")
        self.track2 = os.path.join(self.music_dir, "02.flac")
        Path(self.track1).write_bytes(b"fLaC1")
        Path(self.track2).write_bytes(b"fLaC2")

        # Mock ffmpeg: writes dummy PCM stream until killed
        self.mock_ffmpeg = os.path.join(self.bin_dir, "ffmpeg")
        Path(self.mock_ffmpeg).write_text(
            "#!/bin/sh\n"
            "out=\"\"\n"
            "for a in \"$@\"; do out=\"$a\"; done\n"
            "cat /dev/zero 2>/dev/null | head -c 4096 > \"$out\" 2>/dev/null || true\n"
            "sleep 10\n",
            encoding="utf-8",
        )
        os.chmod(self.mock_ffmpeg, 0o755)

        # Mock aplay: records invocations and sleeps cleanly on TERM
        self.aplay_log = os.path.join(self.td, "aplay.log")
        self.mock_aplay = os.path.join(self.bin_dir, "aplay")
        Path(self.mock_aplay).write_text(
            f"#!/bin/sh\n"
            f"printf '%s\\n' \"$*\" >> \"{self.aplay_log}\"\n"
            "trap 'exit 0' TERM INT\n"
            "sleep 10 &\nwait $!\n",
            encoding="utf-8",
        )
        os.chmod(self.mock_aplay, 0o755)

    def tearDown(self):
        subprocess.run([SH_BIN, str(LOCAL_PLAYER), "stop"], env=self._env(), check=False)
        shutil.rmtree(self.td, ignore_errors=True)

    def _env(self):
        env = dict(os.environ)
        env["LOCAL_PLAYER_STATE_DIR"] = self.state_dir
        env["FFMPEG_BIN"] = self.mock_ffmpeg
        env["APLAY_BIN"] = self.mock_aplay
        env["SYSCONFIG_DB_PATH"] = os.path.join(self.td, "missing.db")
        env["CANONICAL_DAC_JSON"] = os.path.join(self.td, "missing_dac.json")
        env["NAA_BACKEND"] = os.path.join(self.td, "missing_naa.sh")
        env["SQ_BACKEND"] = os.path.join(self.td, "missing_sq.sh")
        env["DISPLAY_SH"] = os.path.join(self.td, "missing_disp.sh")
        return env

    def test_queue_play_pause_resume_next_prev_stop(self):
        env = self._env()
        qfile = os.path.join(self.td, "queue.txt")
        Path(qfile).write_text(f"{self.track1}\n{self.track2}\n", encoding="utf-8")

        r = subprocess.run([SH_BIN, str(LOCAL_PLAYER), "play_queue", qfile, "0"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        time.sleep(0.2)

        st = subprocess.check_output([SH_BIN, str(LOCAL_PLAYER), "status"], env=env, text=True).strip()
        parts = st.split("|")
        self.assertEqual(parts[0], "playing")
        self.assertEqual(parts[1], self.track1)
        self.assertEqual(parts[3], "0")
        self.assertEqual(parts[4], "2")

        subprocess.run([SH_BIN, str(LOCAL_PLAYER), "next"], env=env, check=True)
        time.sleep(0.2)
        st2 = subprocess.check_output([SH_BIN, str(LOCAL_PLAYER), "status"], env=env, text=True).strip().split("|")
        self.assertEqual(st2[0], "playing")
        self.assertEqual(st2[1], self.track2)
        self.assertEqual(st2[3], "1")

        subprocess.run([SH_BIN, str(LOCAL_PLAYER), "pause"], env=env, check=True)
        st_p = subprocess.check_output([SH_BIN, str(LOCAL_PLAYER), "status"], env=env, text=True).strip().split("|")
        self.assertEqual(st_p[0], "paused")

        subprocess.run([SH_BIN, str(LOCAL_PLAYER), "resume"], env=env, check=True)
        time.sleep(0.2)
        st_r = subprocess.check_output([SH_BIN, str(LOCAL_PLAYER), "status"], env=env, text=True).strip().split("|")
        self.assertEqual(st_r[0], "playing")
        self.assertEqual(st_r[1], self.track2)

        subprocess.run([SH_BIN, str(LOCAL_PLAYER), "prev"], env=env, check=True)
        time.sleep(0.2)
        st_pv = subprocess.check_output([SH_BIN, str(LOCAL_PLAYER), "status"], env=env, text=True).strip().split("|")
        self.assertEqual(st_pv[1], self.track1)

        subprocess.run([SH_BIN, str(LOCAL_PLAYER), "stop"], env=env, check=True)
        st_s = subprocess.check_output([SH_BIN, str(LOCAL_PLAYER), "status"], env=env, text=True).strip().split("|")
        self.assertEqual(st_s[0], "idle")

    def test_api_cgi_without_mpc_handles_set_output_and_play_control(self):
        # Provide minimal POSIX tools WITHOUT mpc/python in PATH to mirror FiiO SR11 device
        min_bin = os.path.join(self.td, "min_bin")
        os.makedirs(min_bin, exist_ok=True)
        for cmd in ("sh", "cat", "grep", "awk", "sed", "cut", "tr", "head", "tail", "wc",
                    "basename", "dirname", "mkdir", "rm", "cp", "mv", "chmod", "date", "usleep", "sleep", "printf"):
            src = shutil.which(cmd)
            if src:
                dst = os.path.join(min_bin, cmd)
                if not os.path.exists(dst):
                    os.symlink(src, dst)

        cfg = os.path.join(self.td, "fiio_config.json")
        Path(cfg).write_text('{\n  "out_dev": "usb",\n  "vol_mode": "bitperfect"\n}\n', encoding="utf-8")

        dac_json = os.path.join(self.td, "dac.json")
        Path(dac_json).write_text('{"present": true, "alsa_device": "hw:CARD=DAC,DEV=0"}', encoding="utf-8")

        env = dict(os.environ)
        env["PATH"] = min_bin
        env["CONFIG_FILE"] = cfg
        env["CANONICAL_DAC_JSON"] = dac_json
        env["LOCAL_PLAYER"] = str(LOCAL_PLAYER)
        env["LOCAL_PLAYER_STATE_DIR"] = self.state_dir
        env["FFMPEG_BIN"] = self.mock_ffmpeg
        env["APLAY_BIN"] = self.mock_aplay
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=set_output&dev=coax"

        r_coax = subprocess.run([SH_BIN, str(API_CGI)], env=env, capture_output=True, text=True)
        j_coax = json.loads(r_coax.stdout.split("\n\n", 1)[1])
        self.assertEqual(j_coax["status"], "ok")
        self.assertEqual(j_coax["mode"], "coax")
        self.assertIn('"out_dev": "coax"', Path(cfg).read_text(encoding="utf-8"))

        env["QUERY_STRING"] = "action=set_output&dev=both"
        r_both = subprocess.run([SH_BIN, str(API_CGI)], env=env, capture_output=True, text=True)
        j_both = json.loads(r_both.stdout.split("\n\n", 1)[1])
        self.assertEqual(j_both["status"], "error")

        # get_settings works cleanly without python
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=get_settings"
        r_gs = subprocess.run([SH_BIN, str(API_CGI)], env=env, capture_output=True, text=True)
        j_gs = json.loads(r_gs.stdout.split("\n\n", 1)[1])
        self.assertEqual(j_gs["status"], "ok")
        self.assertEqual(j_gs["out_dev"], "coax")

        # set_output usb with missing DAC must error and NOT clobber config
        Path(dac_json).write_text('{"present": false}', encoding="utf-8")
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=set_output&dev=usb"
        r_usb_err = subprocess.run([SH_BIN, str(API_CGI)], env=env, capture_output=True, text=True)
        j_usb_err = json.loads(r_usb_err.stdout.split("\n\n", 1)[1])
        self.assertEqual(j_usb_err["status"], "error")
        self.assertIn('"out_dev": "coax"', Path(cfg).read_text(encoding="utf-8"))

        # signal_path works cleanly without python
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=signal_path"
        r_sp = subprocess.run([SH_BIN, str(API_CGI)], env=env, capture_output=True, text=True)
        j_sp = json.loads(r_sp.stdout.split("\n\n", 1)[1])
        self.assertEqual(j_sp["status"], "ok")
        self.assertEqual(j_sp["vol_mode"], "bitperfect")

    def test_rapid_track_switch_does_not_leave_old_track_or_fallback(self):
        env = self._env()
        dac_json = os.path.join(self.td, "dac.json")
        Path(dac_json).write_text('{"present": true, "alsa_id": "DAC"}', encoding="utf-8")
        env["CANONICAL_DAC_JSON"] = dac_json
        subprocess.run([SH_BIN, str(LOCAL_PLAYER), "play_file", self.track1], env=env, check=True)
        time.sleep(0.02)
        subprocess.run([SH_BIN, str(LOCAL_PLAYER), "play_file", self.track2], env=env, check=True)
        time.sleep(0.25)
        st = subprocess.check_output([SH_BIN, str(LOCAL_PLAYER), "status"], env=env, text=True).strip().split("|")
        self.assertEqual(st[0], "playing")
        self.assertEqual(st[1], self.track2)
        aplay_calls = Path(self.aplay_log).read_text(encoding="utf-8")
        self.assertIn("hw:CARD=DAC,DEV=0", aplay_calls)
        self.assertNotIn("plughw:CARD=DAC,DEV=0", aplay_calls)

    def test_recent_returns_valid_json_when_recent_table_missing(self):
        if not shutil.which("sqlite3"):
            self.skipTest("sqlite3 not installed")
        db_path = os.path.join(self.td, "song.db")
        subprocess.run(
            ["sqlite3", db_path, "CREATE TABLE SONG (ID INTEGER PRIMARY KEY, TITLE TEXT, NAME TEXT, ARTIST TEXT, ALBUM TEXT, PATH TEXT, DURATION INTEGER, SAMPLE_RATE INTEGER, IS_DSD INTEGER, BIT_PER_SAMPLE INTEGER, TRACK TEXT);"],
            check=True,
        )
        env = dict(os.environ)
        env["DB_PATH"] = db_path
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=recent"
        r = subprocess.run([SH_BIN, str(API_CGI)], env=env, capture_output=True, text=True)
        j = json.loads(r.stdout.split("\n\n", 1)[1])
        self.assertEqual(j, [])


if __name__ == "__main__":
    unittest.main()
