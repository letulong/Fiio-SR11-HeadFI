#!/usr/bin/env python3
import unittest, os, subprocess, tempfile, shutil, json

for git_path in [r"C:\Program Files\Git\bin", r"C:\Program Files\Git\usr\bin"]:
    if os.path.exists(git_path) and git_path not in os.environ.get("PATH", ""):
        os.environ["PATH"] = git_path + os.pathsep + os.environ.get("PATH", "")

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
API_CGI = os.path.join(REPO_DIR, "src", "www", "cgi-bin", "api.cgi")

class TestServiceControl(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="test_srv_")
        self.bin_dir = os.path.join(self.test_dir, "bin")
        os.makedirs(self.bin_dir, exist_ok=True)

        # Build clean PATH without systemctl for platform-independent missing systemd tests
        if os.name == "nt":
            # On Windows, systemctl is inherently absent, so current PATH is already systemctl-free
            self.no_sysctl_dir = os.environ.get("PATH", "")
        else:
            self.no_sysctl_dir = os.path.join(self.test_dir, "no_sysctl_bin")
            os.makedirs(self.no_sysctl_dir, exist_ok=True)
            for d in ("/bin", "/usr/bin"):
                if os.path.exists(d):
                    for f in os.listdir(d):
                        if f != "systemctl":
                            src = os.path.join(d, f)
                            dst = os.path.join(self.no_sysctl_dir, f)
                            if not os.path.exists(dst):
                                try:
                                    os.symlink(src, dst)
                                except Exception:
                                    pass

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_get_services_descriptions_truthful(self):
        """get_services must not contain hardcoded ARMv8 or AMPAK AP6359S vendor claims."""
        env = dict(os.environ)
        env["PATH"] = f"/bin:/usr/bin{os.pathsep}{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=get_services"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)

        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        services = data.get("services", {})

        roon_desc = services.get("roonbridge", {}).get("desc", "")
        self.assertNotIn("ARMv8", roon_desc)

        bt_desc = services.get("bluealsa", {}).get("desc", "")
        self.assertNotIn("AMPAK AP6359S", bt_desc)

    def test_toggle_service_fails_when_systemctl_missing(self):
        """toggle_service must return error when systemctl is unavailable on host platform."""
        env = dict(os.environ)
        env["PATH"] = self.no_sysctl_dir
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=toggle_service&service=mpd&state=on"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"

        res = subprocess.run(
            ["bash", API_CGI.replace('\\', '/')],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        self.assertEqual(res.returncode, 0, f"api.cgi failed: {res.stderr}")
        self.assertTrue("{" in res.stdout, f"No JSON in stdout. stdout={res.stdout!r}, stderr={res.stderr!r}")
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)

        self.assertEqual(data.get("status"), "error")
        self.assertIn("systemd", data.get("message", "").lower())

    def test_service_profile_fails_when_systemctl_missing(self):
        """service_profile must return error when systemctl is unavailable."""
        env = dict(os.environ)
        env["PATH"] = self.no_sysctl_dir
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=service_profile&profile=all_on"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"

        res = subprocess.run(
            ["bash", API_CGI.replace('\\', '/')],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        self.assertEqual(res.returncode, 0, f"api.cgi failed: {res.stderr}")
        self.assertTrue("{" in res.stdout, f"No JSON in stdout. stdout={res.stdout!r}, stderr={res.stderr!r}")
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)

        self.assertEqual(data.get("status"), "error")
        self.assertIn("systemd", data.get("message", "").lower())

    def test_toggle_service_fails_if_service_fails_to_start(self):
        """toggle_service must check real active state with systemctl and report error if service is inactive."""
        # Mock systemctl where start succeeds, but is-active returns non-zero (failed service)
        mock_systemctl = os.path.join(self.bin_dir, "systemctl")
        with open(mock_systemctl, "w") as f:
            f.write("""#!/bin/sh
if [ "$1" = "is-active" ]; then
    exit 3 # inactive / failed
fi
exit 0
""")
        os.chmod(mock_systemctl, 0o755)

        env = dict(os.environ)
        env["PATH"] = f"{self.bin_dir}{os.pathsep}{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=toggle_service&service=mpd&state=on"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)

        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)

        self.assertEqual(data.get("status"), "error")
        self.assertEqual(data.get("active"), False)

if __name__ == "__main__":
    unittest.main()
