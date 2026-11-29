import unittest, os, subprocess, tempfile, shutil, json

for git_path in [r"C:\Program Files\Git\bin", r"C:\Program Files\Git\usr\bin"]:
    if os.path.exists(git_path) and git_path not in os.environ.get("PATH", ""):
        os.environ["PATH"] = git_path + os.pathsep + os.environ.get("PATH", "")

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
API_CGI = os.path.join(REPO_DIR, "src", "www", "cgi-bin", "api.cgi")

class TestFiioWorkMode(unittest.TestCase):
    def test_get_work_mode_returns_json(self):
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=get_work_mode"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        self.assertEqual(data.get("status"), "ok")
        self.assertIn("work_mode", data)
        self.assertIn("mode_name", data)

    def test_set_work_mode_validates_input(self):
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=set_work_mode&mode=invalid_mode"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        self.assertEqual(data.get("status"), "error")

    def test_set_work_mode_success(self):
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=set_work_mode&mode=airplay"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        self.assertEqual(data.get("status"), "ok")
        self.assertEqual(data.get("work_mode"), "airplay")

    def test_set_work_mode_naa_fails_without_daemon(self):
        """set_work_mode naa must fail and return NAA_START_FAILED when daemon is not alive."""
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=set_work_mode&mode=naa"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["NAA_MOCK_SUCCESS"] = "0"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        self.assertEqual(data.get("status"), "error")
        self.assertEqual(data.get("code"), "NAA_START_FAILED")

    def test_set_work_mode_naa_success_with_verification(self):
        """set_work_mode naa must succeed when daemon is verified running."""
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=set_work_mode&mode=naa"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["NAA_MOCK_SUCCESS"] = "1"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        self.assertEqual(data.get("status"), "ok")
        self.assertEqual(data.get("work_mode_id"), 8)
        self.assertEqual(data.get("work_mode"), "naa")
        self.assertIn("HQPlayer NAA", data.get("mode_name"))

    def test_set_work_mode_squeezelite_success(self):
        """set_work_mode squeezelite must succeed when verified."""
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=set_work_mode&mode=squeezelite"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["SQUEEZE_MOCK_SUCCESS"] = "1"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        self.assertEqual(data.get("status"), "ok")
        self.assertEqual(data.get("work_mode_id"), 9)
        self.assertEqual(data.get("work_mode"), "squeezelite")

    def test_audio_mode_persistence_and_cleanup(self):
        """set_work_mode manages persistent /tmp/audio_mode or /usr/data/fiio/audio_mode."""
        audio_mode_file = "/usr/data/fiio/audio_mode" if os.path.isdir("/usr/data/fiio") else "/tmp/audio_mode"

        # 1. Switch to NAA -> creates audio_mode containing 'naa'
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "POST"
        env["QUERY_STRING"] = "action=set_work_mode&mode=naa"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["NAA_MOCK_SUCCESS"] = "1"
        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        self.assertTrue(os.path.exists(audio_mode_file), "audio_mode file must exist after setting NAA")
        with open(audio_mode_file, "r") as f:
            self.assertEqual(f.read().strip(), "naa")

        # 2. Switch to local -> PERSISTS 'local' (F1 fix, audit 2026-11-15).
        # The old expectation (file removed on local) was the root cause of
        # the device reverting to NAA: deleting the file made the first-boot
        # seed re-assert "naa" on the next reboot, overriding the owner's
        # choice. Cleanup now only applies to invalid modes.
        env["QUERY_STRING"] = "action=set_work_mode&mode=local"
        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        self.assertTrue(os.path.exists(audio_mode_file), "audio_mode must persist when switching to local (F1 fix)")
        with open(audio_mode_file, "r") as f:
            self.assertEqual(f.read().strip(), "local")

        # 3. Non-AirPlay alias forms must persist too ("naa:8"-style regression)
        env["SQUEEZE_MOCK_SUCCESS"] = "1"  # lms has no real backend in tests
        for alias, expected in (("pure_naa", "naa"), ("spotify", "airplay"), ("pure_bt", "bt"), ("lms", "squeezelite")):
            env["QUERY_STRING"] = f"action=set_work_mode&mode={alias}"
            res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(res.returncode, 0)
            with open(audio_mode_file, "r") as f:
                self.assertEqual(f.read().strip(), expected, f"mode={alias} must persist as {expected}")

        # 4. Invalid mode -> handler errors out BEFORE the persistence block;
        # the previously persisted mode must be left untouched.
        env["QUERY_STRING"] = "action=set_work_mode&mode=bogus_mode"
        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        self.assertIn("error", res.stdout)
        with open(audio_mode_file, "r") as f:
            self.assertEqual(f.read().strip(), "squeezelite", "invalid mode must not touch persisted audio_mode")

    def test_work_mode_11_without_audio_mode_stays_mix(self):
        """WORK_MODE=11 without audio_mode must report mix and not guess NAA."""
        audio_mode_file = "/usr/data/fiio/audio_mode" if os.path.isdir("/usr/data/fiio") else "/tmp/audio_mode"
        if os.path.exists(audio_mode_file):
            os.remove(audio_mode_file)

        env = dict(os.environ)
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=get_work_mode"
        env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
        env["MOCK_WORK_MODE"] = "11"

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        self.assertEqual(data.get("work_mode"), "mix")
        self.assertEqual(data.get("work_mode_id"), 11)

if __name__ == "__main__":
    unittest.main()
