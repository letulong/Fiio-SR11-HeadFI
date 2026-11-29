#!/usr/bin/env python3
import unittest, os, subprocess, tempfile, shutil, json

for git_path in [r"C:\Program Files\Git\bin", r"C:\Program Files\Git\usr\bin"]:
    if os.path.exists(git_path) and git_path not in os.environ.get("PATH", ""):
        os.environ["PATH"] = git_path + os.pathsep + os.environ.get("PATH", "")

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
API_CGI = os.path.join(REPO_DIR, "src", "www", "cgi-bin", "api.cgi")

class TestApiSecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_api_sec_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_post_without_csrf_is_forbidden(self):
        """Mutating action without valid CSRF header or matching origin must return 403."""
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=reboot"
        env["HTTP_X_REQUESTED_WITH"] = "evil-origin"
        env["SERVER_ADDR"] = "192.168.1.50"
        env["SERVER_NAME"] = "sr11.local"

        res = subprocess.run(
            ["bash", API_CGI.replace('\\', '/')],
            env=env,
            input="",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        self.assertIn("Status: 403 Forbidden", res.stdout)
        self.assertIn("CSRF validation failed", res.stdout)

    def test_post_with_arbitrary_localhost_origin_is_forbidden(self):
        """Arbitrary localhost/127.0.0.1 Origin/Referer must NOT bypass CSRF when host is LAN IP."""
        for hdr in ("HTTP_ORIGIN", "HTTP_REFERER"):
            for origin in ("http://localhost:3000", "http://127.0.0.1:8080"):
                env = dict(os.environ)
                env["REQUEST_METHOD"] = "POST"
                env["QUERY_STRING"] = "action=reboot"
                env["HTTP_HOST"] = "192.168.1.50"
                env["SERVER_ADDR"] = "192.168.1.50"
                env[hdr] = origin
                res = subprocess.run(["sh", API_CGI], env=env, input="", stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                self.assertIn("Status: 403 Forbidden", res.stdout, f"Bypassed CSRF via {hdr}={origin}")

    def test_post_with_exact_zenstream_header_passes_csrf(self):
        """Mutating action with HTTP_X_REQUESTED_WITH=ZenStream must pass CSRF validation."""
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=clear_stream"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["SERVER_ADDR"] = "192.168.1.50"

        res = subprocess.run(
            ["bash", API_CGI.replace('\\', '/')],
            env=env,
            input="",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        self.assertNotIn("403 Forbidden", res.stdout)

    def test_save_settings_applies_json_post_payload(self):
        """save_settings with JSON POST body must persist JSON values, not reset to defaults."""
        cfg = os.path.join(self.tmp, "fiio_config.json")
        with open(cfg, "w") as f:
            json.dump({"out_dev": "usb", "dsd_mode": "dop"}, f)
        apply_sh = os.path.join(self.tmp, "apply.sh")
        with open(apply_sh, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(apply_sh, 0o755)
        payload = json.dumps({"out_dev": "hdmi", "dsd_mode": "native", "cpu_gov": "schedutil"})
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=save_settings"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["CONTENT_LENGTH"] = str(len(payload))
        env["CONFIG_FILE"] = cfg
        env["APPLY_CONFIG_BIN"] = apply_sh
        res = subprocess.run(["sh", API_CGI], env=env, input=payload, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertIn('"status": "ok"', res.stdout)
        with open(cfg) as f:
            saved = json.load(f)
        self.assertEqual(saved["out_dev"], "hdmi")
        self.assertEqual(saved["dsd_mode"], "native")
        self.assertEqual(saved["cpu_gov"], "schedutil")

    def test_play_track_and_folder_reject_unsafe_paths(self):
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        for q in (
            "action=play_track&path=/etc/passwd",
            "action=play_track&path=/media/MUSIK/../../etc/passwd",
            "action=play_folder&dir=/etc",
        ):
            env["QUERY_STRING"] = q
            res = subprocess.run(["sh", API_CGI], env=env, input="", stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            data = json.loads(res.stdout[res.stdout.find("{"):])
            self.assertEqual(data.get("status"), "error", f"Unsafe path allowed for {q}")

    def test_seek_sanitizes_non_numeric_pos(self):
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["QUERY_STRING"] = 'action=play_control&cmd=seek&pos=0,"injected":true'
        res = subprocess.run(["sh", API_CGI], env=env, input="", stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        data = json.loads(res.stdout[res.stdout.find("{"):])
        self.assertEqual(data.get("pos_sec"), 0)
        self.assertNotIn("injected", data)

    def test_set_output_accepts_coax_and_opt(self):
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        mpc = os.path.join(bin_dir, "mpc")
        with open(mpc, "w") as f:
            f.write('#!/bin/sh\nif [ "$1" = "outputs" ]; then\n  echo "Output 1 (ZenStream USB DAC) is enabled"\n  echo "Output 2 (ZenStream Internal Audio) is disabled"\nfi\nexit 0\n')
        os.chmod(mpc, 0o755)
        for dev in ("coax", "opt"):
            env = dict(os.environ)
            env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
            env["REQUEST_METHOD"] = "POST"
            env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
            env["QUERY_STRING"] = f"action=set_output&dev={dev}"
            res = subprocess.run(["sh", API_CGI], env=env, input="", stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            data = json.loads(res.stdout[res.stdout.find("{"):])
            self.assertEqual(data.get("status"), "ok", f"set_output failed for {dev}: {res.stdout}")
            self.assertEqual(data.get("mode"), dev)

    def test_backup_config_reads_active_config_file(self):
        cfg = os.path.join(self.tmp, "custom_fiio.json")
        with open(cfg, "w") as f:
            json.dump({"out_dev": "spdif", "dsd_mode": "native"}, f)
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=backup_config"
        env["CONFIG_FILE"] = cfg
        res = subprocess.run(["sh", API_CGI], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        data = json.loads(res.stdout[res.stdout.find("{"):])
        self.assertEqual(data["config"]["out_dev"], "spdif")
        self.assertEqual(data["config"]["dsd_mode"], "native")


if __name__ == "__main__":
    unittest.main()
