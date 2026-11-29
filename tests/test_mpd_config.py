#!/usr/bin/env python3
import unittest, os, subprocess, tempfile, shutil

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
APPLY_SCRIPT = os.path.join(REPO_DIR, "src", "scripts", "fiio-apply-config.sh")
API_CGI = os.path.join(REPO_DIR, "src", "www", "cgi-bin", "api.cgi")

def get_bash():
    b = shutil.which("bash")
    if b:
        return b
    for candidate in [
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
        r"C:\msys64\usr\bin\bash.exe",
    ]:
        if os.path.exists(candidate):
            return candidate
    return "bash"

BASH_BIN = get_bash()

class TestMpdConfigGeneration(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.config_json = os.path.join(self.test_dir, "fiio_config.json")
        self.mpd_conf = os.path.join(self.test_dir, "mpd.conf")
        self.asound_conf = os.path.join(self.test_dir, "asound.conf")

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_linear_soxr_omits_phase_response(self):
        """When sox_phase is linear, phase_response must NOT be in the resampler block, and file must exist."""
        with open(self.config_json, "w") as f:
            f.write('''{
                "resample_mode": "fixed_192",
                "sox_quality": "very_high",
                "sox_phase": "linear"
            }''')

        env = dict(os.environ)
        env["FIIO_TEST_MODE"] = "1"
        env["MPD_CONF"] = self.mpd_conf.replace("\\", "/")
        env["ASOUND_CONF"] = self.asound_conf.replace("\\", "/")
        cfg_posix = self.config_json.replace('\\', '/')
        apply_posix = APPLY_SCRIPT.replace('\\', '/')
        res = subprocess.run([BASH_BIN, apply_posix, cfg_posix], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Script failed: {res.stderr}")

        # Unconditional assertion: generated MPD configuration MUST exist
        self.assertTrue(os.path.exists(self.mpd_conf), "MPD candidate configuration was not generated!")
        with open(self.mpd_conf) as f:
            content = f.read()

        self.assertIn('plugin          "soxr"', content)
        self.assertIn('quality         "very high"', content)
        self.assertNotIn("phase_response", content)
        self.assertIn('replaygain          "off"', content)

    def test_custom_soxr_when_minimum_phase(self):
        """When sox_phase is minimum, resampler quality must be 'custom' and have phase_response 0."""
        with open(self.config_json, "w") as f:
            f.write('''{
                "resample_mode": "fixed_192",
                "sox_quality": "very_high",
                "sox_phase": "minimum"
            }''')

        env = dict(os.environ)
        env["FIIO_TEST_MODE"] = "1"
        env["MPD_CONF"] = self.mpd_conf.replace("\\", "/")
        env["ASOUND_CONF"] = self.asound_conf.replace("\\", "/")
        cfg_posix = self.config_json.replace('\\', '/')
        apply_posix = APPLY_SCRIPT.replace('\\', '/')
        res = subprocess.run([BASH_BIN, apply_posix, cfg_posix], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Script failed: {res.stderr}")

        # Unconditional assertion
        self.assertTrue(os.path.exists(self.mpd_conf), "MPD candidate configuration was not generated!")
        with open(self.mpd_conf) as f:
            content = f.read()

        self.assertIn('plugin          "soxr"', content)
        self.assertIn('quality         "custom"', content)
        self.assertIn('phase_response  "0"', content)

    def test_dynamic_output_resolution_in_api(self):
        """API set_output and get_output must resolve by name regardless of dynamic IDs."""
        bin_dir = os.path.join(self.test_dir, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        fake_mpc = os.path.join(bin_dir, "mpc")

        # Fake mpc simulating output ID 3 for USB DAC, output ID 0 for Internal Audio
        with open(fake_mpc, "w") as f:
            f.write('''#!/bin/sh
if [ "$1" = "outputs" ]; then
    echo "Output 3 (ZenStream USB DAC) is enabled"
    echo "Output 0 (ZenStream Internal Audio) is disabled"
    exit 0
fi
if [ "$1" = "enable" ] || [ "$1" = "disable" ]; then
    echo "OK $@" >> /tmp/fake_mpc_calls.log
    exit 0
fi
exit 0
''')
        os.chmod(fake_mpc, 0o755)

        env = dict(os.environ)
        env["FIIO_TEST_MODE"] = "1"
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=get_output"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"

        res = subprocess.run([BASH_BIN, API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        self.assertIn('"mode": "usb"', res.stdout)
        self.assertIn('"usb_id": "3"', res.stdout)
        self.assertIn('"internal_id": "0"', res.stdout)

    def test_dsd_gain_and_dither_configured(self):
        """fiio-apply-config.sh must apply dsd_gain to audio_output and dither_type to resampler."""
        with open(self.config_json, "w") as f:
            f.write('''{
                "dsd_gain": "3db",
                "resample_mode": "fixed_192",
                "sox_quality": "very_high",
                "sox_phase": "linear",
                "sox_dither": "shaped"
            }''')

        env = dict(os.environ)
        env["FIIO_TEST_MODE"] = "1"
        env["MPD_CONF"] = self.mpd_conf.replace("\\", "/")
        env["ASOUND_CONF"] = self.asound_conf.replace("\\", "/")
        env["USB_DAC_CARD"] = "1"
        cfg_posix = self.config_json.replace('\\', '/')
        apply_posix = APPLY_SCRIPT.replace('\\', '/')
        res = subprocess.run([BASH_BIN, apply_posix, cfg_posix], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Script failed: {res.stderr}")

        with open(self.mpd_conf) as f:
            content = f.read()

        self.assertIn('dsd_gain        "3db"', content)
        self.assertIn('dither_type     "shaped"', content)

if __name__ == "__main__":
    unittest.main()
