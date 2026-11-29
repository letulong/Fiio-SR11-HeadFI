#!/usr/bin/env python3
import unittest, os, subprocess, tempfile, shutil, json

for git_path in [r"C:\Program Files\Git\bin", r"C:\Program Files\Git\usr\bin"]:
    if os.path.exists(git_path) and git_path not in os.environ.get("PATH", ""):
        os.environ["PATH"] = git_path + os.pathsep + os.environ.get("PATH", "")

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ARBITER_SCRIPT = os.path.join(REPO_DIR, "src", "scripts", "fiio-audio-arbiter.sh")
API_CGI = os.path.join(REPO_DIR, "src", "www", "cgi-bin", "api.cgi")

class TestArbiterStateRestoration(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.status_file = os.path.join(self.test_dir, "status.json")
        self.state_file = os.path.join(self.test_dir, "mpd_state")
        self.mpc_log = os.path.join(self.test_dir, "mpc_calls.log")
        self.mock_bin_dir = os.path.join(self.test_dir, "bin")
        os.makedirs(self.mock_bin_dir, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def _create_mock_mpc(self, mpd_status_output):
        mock_mpc = os.path.join(self.mock_bin_dir, "mpc")
        log_posix = self.mpc_log.replace("\\", "/")
        with open(mock_mpc, "w") as f:
            f.write(f"""#!/bin/sh
echo "$@" >> "{log_posix}"
if [ "$1" = "status" ]; then
    cat <<'EOF'
Artist - Title
{mpd_status_output} #1/10 0:30/3:45 (13%)
volume:100%   repeat: off   random: off   single: off   consume: off
EOF
    exit 0
fi
exit 0
""")
        os.chmod(mock_mpc, 0o755)
        return mock_mpc

    def test_clean_status_removes_state_backup(self):
        """clean_status cleans up status file and state backup."""
        with open(self.state_file, "w") as f:
            f.write("playing")

        env = dict(os.environ)
        env["STATUS_FILE"] = self.status_file.replace("\\", "/")
        env["STATE_BACKUP"] = self.state_file.replace("\\", "/")
        
        # Call stop event
        res = subprocess.run(
            ["bash", ARBITER_SCRIPT.replace("\\", "/"), "airplay_stop"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        self.assertEqual(res.returncode, 0)
        self.assertFalse(os.path.exists(self.state_file))

    def test_playing_mpd_pauses_on_takeover_and_resumes_on_stop(self):
        """When MPD is playing, stream start pauses MPD, and stream stop resumes MPD."""
        self._create_mock_mpc("[playing]")

        env = dict(os.environ)
        env["PATH"] = f"{self.mock_bin_dir}{os.pathsep}{env.get('PATH', '')}"
        env["STATUS_FILE"] = self.status_file.replace("\\", "/")
        env["STATE_BACKUP"] = self.state_file.replace("\\", "/")

        # 1. AirPlay starts
        res = subprocess.run(
            ["bash", ARBITER_SCRIPT.replace("\\", "/"), "airplay_start"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        self.assertEqual(res.returncode, 0)

        # Verify pause was called and state_backup saved
        self.assertTrue(os.path.exists(self.state_file))
        with open(self.state_file, "r") as f:
            self.assertEqual(f.read().strip(), "playing")

        with open(self.mpc_log, "r") as f:
            log_content = f.read()
        self.assertIn("pause", log_content)

        # 2. AirPlay stops
        res = subprocess.run(
            ["bash", ARBITER_SCRIPT.replace("\\", "/"), "airplay_stop"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        self.assertEqual(res.returncode, 0)

        # Verify play was resumed
        with open(self.mpc_log, "r") as f:
            log_content = f.read()
        self.assertIn("play", log_content)
        self.assertFalse(os.path.exists(self.state_file))

    def test_paused_mpd_does_not_resume_on_stream_stop(self):
        """When MPD is paused/stopped before stream, stream stop must NOT resume MPD."""
        self._create_mock_mpc("[paused]")

        env = dict(os.environ)
        env["PATH"] = f"{self.mock_bin_dir}{os.pathsep}{env.get('PATH', '')}"
        env["STATUS_FILE"] = self.status_file.replace("\\", "/")
        env["STATE_BACKUP"] = self.state_file.replace("\\", "/")

        # 1. Spotify starts
        res = subprocess.run(
            ["bash", ARBITER_SCRIPT.replace("\\", "/"), "spotify_start"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        self.assertEqual(res.returncode, 0)

        # Verify state_backup was NOT created as playing
        self.assertFalse(os.path.exists(self.state_file))

        # Clear mpc log
        with open(self.mpc_log, "w") as f:
            f.write("")

        # 2. Spotify stops
        res = subprocess.run(
            ["bash", ARBITER_SCRIPT.replace("\\", "/"), "spotify_stop"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        self.assertEqual(res.returncode, 0)

        # Verify play was NEVER called
        with open(self.mpc_log, "r") as f:
            log_content = f.read()
        self.assertNotIn("play", log_content)

    def test_signal_path_truthful_codec_badges(self):
        """Signal path API must distinguish lossy compressed streams from bitperfect lossless."""
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=signal_path"
        env["STATUS_FILE"] = self.status_file.replace("\\", "/")
        
        # Mock proc asound playing state
        card_dir = os.path.join(self.test_dir, "card0", "pcm0p", "sub0")
        os.makedirs(card_dir, exist_ok=True)
        hw_file = os.path.join(card_dir, "hw_params")
        with open(hw_file, "w") as f:
            f.write("access: MMAP_INTERLEAVED\nformat: S32_LE\nrate: 44100 (44100/1)\n")

        # 1. Test Spotify Connect active stream
        with open(self.status_file, "w") as f:
            json.dump({
                "active": True,
                "service": "spotify",
                "display_name": "Spotify Connect",
                "format": "Spotify Connect (320 kbps Vorbis)",
                "source": "Spotify Application Stream"
            }, f)

        status_file_posix = self.status_file.replace('\\', '/')
        api_cgi_posix = API_CGI.replace('\\', '/')
        cmd = f"SHM_FILE='{status_file_posix}' HW_RAW='access: MMAP\\nrate: 44100\\nformat: S32_LE' bash '{api_cgi_posix}'"
        res = subprocess.run(
            ["bash", "-c", cmd],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        self.assertEqual(data["quality"], "lossy_compressed")
        self.assertIn("COMPRESSED AUDIO STREAM", data["quality_badge"])
        self.assertNotIn("BIT-PERFECT", data["quality_badge"])

    def test_airplay_detect_dac_valid_shairport_conf_and_no_rewrite(self):
        """airplay-detect-dac.sh emits sessioncontrol hooks, quoted auto rate, general buffer <=66150, and skips unchanged writes."""
        import time
        detect_sh = os.path.join(REPO_DIR, "src", "scripts", "airplay-detect-dac.sh")
        asound = os.path.join(self.test_dir, "asound")
        card_dir = os.path.join(asound, "card1", "pcm0p", "sub0")
        os.makedirs(card_dir, exist_ok=True)
        with open(os.path.join(asound, "card1", "id"), "w") as f:
            f.write("AB13X\n")
        with open(os.path.join(card_dir, "hw_params"), "w") as f:
            f.write("closed\n")
        with open(os.path.join(asound, "card1", "stream0"), "w") as f:
            f.write("AB13X USB Audio\n  Interface 1\n    Format: S16_LE\n    Rates: 48000\n")

        conf_path = os.path.join(self.test_dir, "shairport-sync.conf")
        cache_path = os.path.join(self.test_dir, "airplay_dac_cache")
        env = dict(os.environ)
        env["CONF"] = conf_path
        env["PROC_ASOUND"] = asound
        env["AIRPLAY_DAC_CACHE"] = cache_path

        res1 = subprocess.run(["sh", detect_sh], env=env, capture_output=True, text=True)
        self.assertEqual(res1.returncode, 0, res1.stderr)
        with open(conf_path, "r") as f:
            conf = f.read()
        self.assertIn('sessioncontrol = {', conf)
        self.assertIn('run_this_before_entering_active_state = "/usr/local/bin/fiio-audio-arbiter.sh airplay_start";', conf)
        self.assertIn('run_this_after_exiting_active_state = "/usr/local/bin/fiio-audio-arbiter.sh airplay_stop";', conf)
        self.assertIn('output_rate = "auto";', conf)
        self.assertIn('audio_backend_buffer_desired_length = 13230;', conf)
        self.assertNotIn('on-start =', conf)

        mtime1 = os.stat(conf_path).st_mtime_ns
        time.sleep(0.05)
        res2 = subprocess.run(["sh", detect_sh], env=env, capture_output=True, text=True)
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertEqual(os.stat(conf_path).st_mtime_ns, mtime1, "unchanged config must not be rewritten")

    def test_arbiter_json_escapes_bluetooth_metadata_and_naa_idle(self):
        """fiio-audio-arbiter.sh escapes quotes in bt_start metadata and naa_idle clears active stream."""
        env = dict(os.environ)
        env["STATUS_FILE"] = self.status_file
        env["STATE_BACKUP"] = self.state_file
        env["AUDIO_MODE_FILE"] = os.path.join(self.test_dir, "audio_mode")

        res = subprocess.run(
            ["bash", ARBITER_SCRIPT, "bt_start", 'Mac "Studio"', 'Track \\ "Live"'],
            env=env, capture_output=True, text=True
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(self.status_file, "r") as f:
            parsed = json.load(f)
        self.assertEqual(parsed["service"], "bluetooth")
        self.assertIn("Live", parsed["display_name"])

        res_idle = subprocess.run(
            ["bash", ARBITER_SCRIPT, "naa_idle"],
            env=env, capture_output=True, text=True
        )
        self.assertEqual(res_idle.returncode, 0, res_idle.stderr)
        self.assertFalse(os.path.exists(self.status_file))
        with open(env["AUDIO_MODE_FILE"], "r") as f:
            self.assertEqual(f.read().strip(), "naa")

if __name__ == "__main__":
    unittest.main()
