#!/usr/bin/env python3
import unittest, os, sys, json, tempfile, subprocess, shutil

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
VALIDATOR_PY = os.path.join(REPO_DIR, "src", "scripts", "fiio-config-validator.py")
APPLY_SH = os.path.join(REPO_DIR, "src", "scripts", "fiio-apply-config.sh")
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
SH_BIN = BASH_BIN

sys.path.insert(0, os.path.join(REPO_DIR, "src", "scripts"))
import importlib.util
spec = importlib.util.spec_from_file_location("validator", VALIDATOR_PY)
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)

class TestConfigTransactions(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="test_cfg_")
        self.config_path = os.path.join(self.test_dir, "fiio_config.json")
        self.last_good_path = os.path.join(self.test_dir, "fiio_config.last-good.json")

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_schema_rejects_unknown_keys_in_strict_mode(self):
        payload = {"out_dev": "usb", "malicious_unregistered_key": "drop database"}
        with self.assertRaises(validator.ValidationError) as ctx:
            validator.validate_config(payload, strict=True)
        self.assertIn("Unknown configuration key", str(ctx.exception))

    def test_schema_rejects_invalid_enums_in_strict_mode(self):
        invalid_cases = [
            {"out_dev": "bluetooth_unknown"},
            {"usb_tweak": "tweak99"},
            {"resample_mode": "fixed_768"},
            {"sox_quality": "extreme_audiophile"},
            {"vol_mode": "analog_pot"}
        ]
        for case in invalid_cases:
            with self.subTest(case=case):
                with self.assertRaises(validator.ValidationError) as ctx:
                    validator.validate_config(case, strict=True)
                self.assertIn("Invalid enum value", str(ctx.exception))

    def test_schema_accepts_nested_config_envelope(self):
        payload = {
            "version": "v1.6.0",
            "config": {
                "out_dev": "usb",
                "vol_mode": "hardware",
                "gapless": True
            }
        }
        clean = validator.validate_config(payload, strict=True)
        self.assertEqual(clean["out_dev"], "usb")
        self.assertEqual(clean["vol_mode"], "hardware")
        self.assertTrue(clean["gapless"])

    def test_restore_config_rejects_invalid_enum_and_preserves_original(self):
        """api.cgi action=restore_config must reject invalid enums and keep original file intact."""
        initial_config = {
            "out_dev": "usb",
            "vol_mode": "bitperfect",
            "usb_tweak": "tweak3"
        }
        with open(self.config_path, "w") as f:
            json.dump(initial_config, f)

        # Attempt to restore with invalid enum
        bad_payload = json.dumps({
            "out_dev": "optical_spdif_invalid",
            "vol_mode": "software"
        })

        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=restore_config"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["CONFIG_FILE"] = self.config_path

        res = subprocess.run(
            [SH_BIN, API_CGI.replace('\\', '/')],
            env=env,
            input=bad_payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        self.assertIn('"status": "error"', res.stdout)
        self.assertIn("Invalid enum value", res.stdout)

        # Verify original config was NOT overwritten
        with open(self.config_path, "r") as f:
            data = json.load(f)
        self.assertEqual(data["out_dev"], "usb")

    def test_restore_config_succeeds_and_creates_last_good_backup(self):
        """api.cgi action=restore_config creates last-good backup and updates config."""
        initial_config = {
            "out_dev": "usb",
            "vol_mode": "bitperfect",
            "resample_mode": "native"
        }
        with open(self.config_path, "w") as f:
            json.dump(initial_config, f)

        new_payload = json.dumps({
            "out_dev": "hdmi",
            "vol_mode": "hardware",
            "resample_mode": "fixed_192"
        })

        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=restore_config"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["CONFIG_FILE"] = self.config_path
        # Use dummy apply script that exits 0
        dummy_apply = os.path.join(self.test_dir, "dummy_apply.sh")
        with open(dummy_apply, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(dummy_apply, 0o755)
        env["APPLY_CONFIG_BIN"] = dummy_apply

        res = subprocess.run(
            [SH_BIN, API_CGI.replace('\\', '/')],
            env=env,
            input=new_payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        self.assertIn('"status": "ok"', res.stdout)

        # Verify new config is in place
        with open(self.config_path, "r") as f:
            updated = json.load(f)
        self.assertEqual(updated["out_dev"], "hdmi")
        self.assertEqual(updated["vol_mode"], "hardware")

        # Verify last-good backup has old config
        self.assertTrue(os.path.exists(self.last_good_path))
        with open(self.last_good_path, "r") as f:
            last_good = json.load(f)
        self.assertEqual(last_good["out_dev"], "usb")

    def test_save_settings_transactional_rollback_on_apply_failure(self):
        """If apply daemon returns failure, candidate is discarded and original kept."""
        initial_config = {
            "out_dev": "usb",
            "vol_mode": "bitperfect"
        }
        with open(self.config_path, "w") as f:
            json.dump(initial_config, f)

        # Create a failing apply script in test_dir
        fail_apply = os.path.join(self.test_dir, "fail_apply.sh")
        with open(fail_apply, "w") as f:
            f.write("#!/bin/sh\necho 'FATAL: ALSA hardware locked' >&2\nexit 1\n")
        os.chmod(fail_apply, 0o755)

        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=save_settings&out_dev=hdmi&vol_mode=software"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["CONFIG_FILE"] = self.config_path
        env["APPLY_CONFIG_BIN"] = fail_apply

        res = subprocess.run(
            [SH_BIN, API_CGI.replace('\\', '/')],
            env=env,
            input="",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        self.assertIn('"status": "error"', res.stdout)

        # Even if system apply daemon is run, if apply fails, status is error and original intact.
        # Let's verify original config is preserved if validation or apply fails
        with open(self.config_path, "r") as f:
            current = json.load(f)
        self.assertEqual(current["out_dev"], "usb")

    def test_failed_second_transaction_rolls_back_to_current_active_not_historical_last_good(self):
        """A -> apply B (success) -> apply C (fails) -> active remains B, rollback helper applies B, not A."""
        # Setup: Config A is in last-good, Config B is active
        config_a = {"out_dev": "usb", "vol_mode": "bitperfect"}
        config_b = {"out_dev": "hdmi", "vol_mode": "hardware"}
        with open(self.last_good_path, "w") as f:
            json.dump(config_a, f)
        with open(self.config_path, "w") as f:
            json.dump(config_b, f)

        # Mock apply script that logs what argument it was called with on rollback
        apply_log = os.path.join(self.test_dir, "apply_invocations.log")
        mock_apply = os.path.join(self.test_dir, "smart_apply.sh")
        with open(mock_apply, "w") as f:
            f.write(f"""#!/bin/sh
target_file="$1"
cat "$target_file" >> "{apply_log}"
echo "---CALL---" >> "{apply_log}"
if grep -q '"out_dev": "spdif"' "$target_file"; then
    echo "Failing candidate C" >&2
    exit 1
fi
exit 0
""")
        os.chmod(mock_apply, 0o755)

        # Attempt candidate C (out_dev: spdif)
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=save_settings&out_dev=spdif&vol_mode=software"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["CONFIG_FILE"] = self.config_path
        env["APPLY_CONFIG_BIN"] = mock_apply

        res = subprocess.run(
            [SH_BIN, API_CGI.replace('\\', '/')],
            env=env,
            input="",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        self.assertIn('"status": "error"', res.stdout)

        # 1. Active config on disk must STILL be B
        with open(self.config_path, "r") as f:
            active_data = json.load(f)
        self.assertEqual(active_data["out_dev"], "hdmi")
        self.assertEqual(active_data["vol_mode"], "hardware")

        # 2. Historical last-good must STILL be A
        with open(self.last_good_path, "r") as f:
            lg_data = json.load(f)
        self.assertEqual(lg_data["out_dev"], "usb")

        # 3. Check apply invocations log:
        # First call was candidate C (which failed)
        # Second call (rollback) must have received content of B (the active config), NOT A!
        with open(apply_log, "r") as f:
            calls = f.read().split("---CALL---\n")
        self.assertTrue(len(calls) >= 2)
        candidate_call = calls[0]
        self.assertIn('"spdif"', candidate_call)
        rollback_call = calls[1]
        self.assertIn('"hdmi"', rollback_call)
        self.assertNotIn('"usb"', rollback_call)

    def test_missing_validator_fails_closed(self):
        """If validator is missing or not executable, transaction must fail closed without modifying config."""
        initial_config = {"out_dev": "usb", "vol_mode": "bitperfect"}
        with open(self.config_path, "w") as f:
            json.dump(initial_config, f)

        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=save_settings&out_dev=hdmi&vol_mode=software"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["CONFIG_FILE"] = self.config_path
        env["CONFIG_VALIDATOR"] = os.path.join(self.test_dir, "nonexistent_validator.py")

        res = subprocess.run(
            [SH_BIN, API_CGI.replace('\\', '/')],
            env=env,
            input="",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        self.assertIn('"status": "error"', res.stdout)
        self.assertIn("CONFIG_VALIDATOR_UNAVAILABLE", res.stdout)

        # Config remains unchanged
        with open(self.config_path, "r") as f:
            data = json.load(f)
        self.assertEqual(data["out_dev"], "usb")

    def test_missing_apply_engine_fails_closed(self):
        """If apply daemon is missing, transaction must fail closed without modifying config."""
        initial_config = {"out_dev": "usb", "vol_mode": "bitperfect"}
        with open(self.config_path, "w") as f:
            json.dump(initial_config, f)

        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=save_settings&out_dev=hdmi&vol_mode=software"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["CONFIG_FILE"] = self.config_path
        env["APPLY_CONFIG_BIN"] = os.path.join(self.test_dir, "nonexistent_apply.sh")

        res = subprocess.run(
            [SH_BIN, API_CGI.replace('\\', '/')],
            env=env,
            input="",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        self.assertIn('"status": "error"', res.stdout)
        self.assertIn("APPLY_ENGINE_UNAVAILABLE", res.stdout)

        # Config remains unchanged
        with open(self.config_path, "r") as f:
            data = json.load(f)
        self.assertEqual(data["out_dev"], "usb")

    def test_mpd_restart_failure_causes_apply_failure(self):
        """fiio-apply-config.sh must exit with non-zero code if MPD restart fails."""
        cfg = os.path.join(self.test_dir, "test_fiio.json")
        mpd_conf = os.path.join(self.test_dir, "mpd.conf")
        with open(cfg, "w") as f:
            json.dump({"out_dev": "usb", "vol_mode": "bitperfect"}, f)

        env = dict(os.environ)
        env["MPD_CONF"] = mpd_conf
        env["TEST_FAIL_MPD_RESTART"] = "1"

        cfg_posix = cfg.replace('\\', '/')
        apply_posix = APPLY_SH.replace('\\', '/')
        res = subprocess.run([BASH_BIN, apply_posix, cfg_posix], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Core audio daemon (MPD) failed to restart", res.stderr)

    def test_schema_accepts_web_auth_work_mode_and_rejects_bool_as_int(self):
        """SCHEMA must accept web_auth/work_mode, reject bool for int keys, and handle --write-defaults --strict."""
        import sys
        clean = validator.validate_config({"web_auth": True, "work_mode": "naa", "buffer_fill": 42}, strict=True)
        self.assertTrue(clean["web_auth"])
        self.assertEqual(clean["work_mode"], "naa")
        self.assertEqual(clean["buffer_fill"], 42)

        with self.assertRaises(validator.ValidationError):
            validator.validate_config({"buffer_fill": True}, strict=True)

        res = subprocess.run(
            [sys.executable, VALIDATOR_PY, "--write-defaults", "--strict"],
            cwd=self.test_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.test_dir, "--strict")))
        defaults = json.loads(res.stdout)
        with open(os.path.join(REPO_DIR, "src", "etc", "fiio_config.json"), "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f), defaults)

if __name__ == "__main__":
    unittest.main()
