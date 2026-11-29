#!/usr/bin/env python3
import unittest, os, subprocess, tempfile, shutil, json, sqlite3

for git_path in [r"C:\Program Files\Git\bin", r"C:\Program Files\Git\usr\bin"]:
    if os.path.exists(git_path) and git_path not in os.environ.get("PATH", ""):
        os.environ["PATH"] = git_path + os.pathsep + os.environ.get("PATH", "")

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
API_CGI = os.path.join(REPO_DIR, "src", "www", "cgi-bin", "api.cgi")

class TestTelemetryTruthfulness(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="test_telem_")
        self.db_dir = os.path.join(self.test_dir, "db")
        os.makedirs(self.db_dir, exist_ok=True)
        self.db_path = os.path.join(self.db_dir, "song.db")
        self.status_file = os.path.join(self.test_dir, "status.json")
        self.bin_dir = os.path.join(self.test_dir, "bin")
        os.makedirs(self.bin_dir, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_status_telemetry_reports_unknown_when_metrics_unavailable(self):
        """When system memory or disk tools are unavailable, telemetry must report unknown, not fabricated 945MB/14G."""
        # Create empty mock tools in isolated PATH
        for tool in ("free", "df", "zramctl", "chrt"):
            p = os.path.join(self.bin_dir, tool)
            with open(p, "w") as f:
                f.write("#!/bin/sh\nexit 1\n")
            os.chmod(p, 0o755)

        env = dict(os.environ)
        env["PATH"] = f"{self.bin_dir}{os.pathsep}{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=get_settings"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["STATUS_FILE"] = self.status_file.replace('\\', '/')
        env["DB_PATH"] = self.db_path.replace('\\', '/')

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"api.cgi failed: {res.stderr}")

        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        telem = data.get("telemetry", {})

        self.assertEqual(telem.get("ram_total"), "unknown")
        self.assertEqual(telem.get("ram_used"), "unknown")
        self.assertEqual(telem.get("ram_free"), "unknown")
        self.assertEqual(telem.get("zram_info"), "inactive")
        self.assertEqual(telem.get("emmc_total"), "unknown")
        self.assertNotIn("945", telem.get("ram_total", ""))
        self.assertNotIn("14G", telem.get("emmc_total", ""))

    def test_vacuum_db_reports_actual_song_count(self):
        """vacuum_db must query SELECT count(*) FROM SONG and report truthful count, never hardcoded 22,800."""
        # Seed test db with 7 songs
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("CREATE TABLE SONG (ID INTEGER PRIMARY KEY, TITLE TEXT);")
        for i in range(7):
            c.execute("INSERT INTO SONG (TITLE) VALUES (?);", (f"Track {i}",))
        conn.commit()
        c.close()
        conn.close()

        env = dict(os.environ)
        env["PATH"] = f"/bin:/usr/bin{os.pathsep}{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=vacuum_db"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["DB_PATH"] = self.db_path.replace('\\', '/')

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"vacuum_db failed: {res.stderr}")

        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)

        self.assertEqual(data.get("status"), "ok")
        self.assertEqual(data.get("count"), 7)
        self.assertIn("7 bài", data.get("message", ""))
        self.assertNotIn("22,800", data.get("message", ""))
        self.assertNotIn("22800", data.get("message", ""))

    def test_signal_path_unverified_when_alsa_closed_or_not_observable(self):
        """When ALSA is closed/not observable, signal_path must report UNVERIFIED, not fabricate 44100Hz/Bit-Perfect."""
        # Setup active lossless external stream (e.g. DLNA or AirPlay)
        with open(self.status_file, "w") as f:
            json.dump({
                "active": True,
                "service": "shairport-sync",
                "display_name": "AirPlay 2",
                "format": "Apple Lossless (ALAC 16-bit/44.1kHz)",
                "source": "AirPlay Network Stream"
            }, f)

        env = dict(os.environ)
        env["PATH"] = f"/bin:/usr/bin{os.pathsep}{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=signal_path"
        env["STATUS_FILE"] = self.status_file.replace('\\', '/')
        env["HW_RAW"] = "closed"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"signal_path failed: {res.stderr}")

        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)

        self.assertEqual(data.get("quality"), "direct_unverified")
        self.assertIn("UNVERIFIED BIT-PERFECT", data.get("quality_badge", ""))
        self.assertEqual(data.get("alsa", {}).get("rate"), "not_observable")
        self.assertEqual(data.get("alsa", {}).get("format"), "not_observable")
        self.assertEqual(data.get("alsa", {}).get("access"), "not_observable")

    def test_signal_path_verified_bitperfect_when_rate_observed(self):
        """When ALSA hardware rate is observable and unattenuated, emit PURPLE STAR • LOSSLESS BIT-PERFECT VERIFIED."""
        # No lossy external stream
        with open(self.status_file, "w") as f:
            json.dump({"active": False}, f)

        hw_content = "access: MMAP_INTERLEAVED\nformat: S32_LE\nrate: 192000 (192000/1)\n"

        # Fake config with bitperfect vol_mode and native resample
        cfg_path = os.path.join(self.test_dir, "fiio_config.json")
        with open(cfg_path, "w") as f:
            json.dump({"vol_mode": "bitperfect", "resample_mode": "native"}, f)

        env = dict(os.environ)
        env["PATH"] = f"/bin:/usr/bin{os.pathsep}{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=signal_path"
        env["CONFIG_FILE"] = cfg_path.replace('\\', '/')
        env["STATUS_FILE"] = self.status_file.replace('\\', '/')
        env["HW_RAW"] = hw_content
        env["USB_DAC_CARD"] = "0"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"signal_path failed: {res.stderr}")

        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)

        self.assertEqual(data.get("quality"), "bitperfect")
        self.assertIn("LOSSLESS BIT-PERFECT VERIFIED", data.get("quality_badge", ""))
        self.assertEqual(data.get("alsa", {}).get("rate"), "192000 Hz")
        self.assertEqual(data.get("alsa", {}).get("format"), "S32_LE")

    def test_alsa_hw_params_reports_truthful_rt_status(self):
        """alsa_hw_params must inspect chrt or report truthful status, never hardcoded 'RT Priority Enabled'."""
        env = dict(os.environ)
        env["PATH"] = f"/bin:/usr/bin{os.pathsep}{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=alsa_hw_params"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)

        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)

        rt_prio = data.get("realtime_prio", "")
        self.assertNotEqual(rt_prio, "RT Priority Enabled", "RT priority was hardcoded!")
        self.assertTrue(rt_prio in ["Disabled", "Standard (SCHED_OTHER)"] or "Active" in rt_prio or "Configured" in rt_prio)

    def test_player_status_standby_does_not_fabricate_rates(self):
        """When no stream is active (AirPlay/Roon standby), player_status must not fabricate 44100/192000."""
        with open(self.status_file, "w") as f:
            json.dump({"active": False}, f)
        env = dict(os.environ)
        env["PATH"] = f"/bin:/usr/bin{os.pathsep}{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=player_status"
        env["STATUS_FILE"] = self.status_file.replace('\\', '/')
        env["MOCK_WORK_MODE"] = "6"
        res = subprocess.run(["sh", API_CGI], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout[res.stdout.find("{"):])
        self.assertFalse(data.get("is_playing"))
        self.assertEqual(data["track"]["sample_rate"], 0)
        self.assertEqual(data["track"]["bit_depth"], 0)

    def test_alsa_hw_params_reports_configured_resampler_truthfully(self):
        cfg_path = os.path.join(self.test_dir, "fiio_config.json")
        with open(cfg_path, "w") as f:
            json.dump({"resample_mode": "fixed_192", "dac_power_lock": False}, f)
        env = dict(os.environ)
        env["PATH"] = f"/bin:/usr/bin{os.pathsep}{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=alsa_hw_params"
        env["CONFIG_FILE"] = cfg_path
        res = subprocess.run(["sh", API_CGI], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout[res.stdout.find("{"):])
        self.assertIn("192", data.get("resampling", ""))
        self.assertIn("Autosuspend Allowed", data.get("usb_autosuspend", ""))

if __name__ == "__main__":
    unittest.main()
