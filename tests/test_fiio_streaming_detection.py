#!/usr/bin/env python3
import unittest, os, subprocess, tempfile, shutil, json, sqlite3

for git_path in [r"C:\Program Files\Git\bin", r"C:\Program Files\Git\usr\bin"]:
    if os.path.exists(git_path) and git_path not in os.environ.get("PATH", ""):
        os.environ["PATH"] = git_path + os.pathsep + os.environ.get("PATH", "")

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
API_CGI = os.path.join(REPO_DIR, "src", "www", "cgi-bin", "api.cgi")

class TestFiiOStreamingDetection(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="test_stream_")
        self.db_dir = os.path.join(self.test_dir, "usr", "data", "fiio", "db")
        os.makedirs(self.db_dir, exist_ok=True)
        self.sys_db = os.path.join(self.db_dir, "sysconfig.db")
        
        # Initialize SQLite sysconfig.db with default WORK_MODE = 5 (AirPlay)
        conn = sqlite3.connect(self.sys_db)
        c = conn.cursor()
        c.execute("CREATE TABLE SYSCONFIG (ID INTEGER PRIMARY KEY, WORK_MODE INT, VOLUME INT);")
        c.execute("INSERT INTO SYSCONFIG (ID, WORK_MODE, VOLUME) VALUES (1, 5, 100);")
        conn.commit()
        conn.close()

        self.bin_dir = os.path.join(self.test_dir, "bin")
        os.makedirs(self.bin_dir, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_airplay_standby_metadata_truthful(self):
        """When in AirPlay mode (5) without active client, player_status reports standby metadata."""
        env = dict(os.environ)
        env["PATH"] = f"/bin:/usr/bin{os.pathsep}{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=player_status"
        env["SYS_DB"] = self.sys_db.replace('\\', '/')

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"api.cgi failed: {res.stderr}")
        
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        self.assertEqual(data.get("status"), "ok")
        self.assertFalse(data.get("is_playing"))
        self.assertIn("AirPlay", data.get("track", {}).get("title", ""))

    def test_airplay_active_stream_detected(self):
        """When AirPlay client is connected (mocked netstat), player_status reports is_playing=true and wireless metadata."""
        # Mock netstat to simulate active AirPlay connection on port 5000
        netstat_bin = os.path.join(self.bin_dir, "netstat")
        with open(netstat_bin, "w") as f:
            f.write("#!/bin/sh\n")
            f.write("echo 'tcp 0 0 192.168.50.235:5000 192.168.50.158:54321 ESTABLISHED'\n")
        os.chmod(netstat_bin, 0o755)

        env = dict(os.environ)
        env["PATH"] = f"{self.bin_dir}{os.pathsep}/bin:/usr/bin{os.pathsep}{env.get('PATH', '')}"
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=player_status"
        env["SYS_DB"] = self.sys_db.replace('\\', '/')

        res = subprocess.run(["bash", API_CGI.replace('\\', '/')], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"api.cgi failed: {res.stderr}")

        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        self.assertEqual(data.get("status"), "ok")
        self.assertTrue(data.get("is_playing"))
        ext = data.get("external_stream", {})
        self.assertTrue(ext.get("active"))
        self.assertEqual(ext.get("service"), "airplay")
        self.assertIn("192.168.50.158", ext.get("source", ""))
        self.assertEqual(data.get("track", {}).get("sample_rate"), 0)

if __name__ == '__main__':
    unittest.main()
