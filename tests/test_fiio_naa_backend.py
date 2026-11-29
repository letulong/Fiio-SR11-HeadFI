#!/usr/bin/env python3
import unittest
import os
import subprocess
import tempfile
import shutil
import json

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
NAA_BACKEND = os.path.join(REPO_DIR, "src", "scripts", "fiio-naa-backend.sh")
DISPLAY_SCRIPT = os.path.join(REPO_DIR, "src", "scripts", "fiio-sr11-display.py")
API_CGI = os.path.join(REPO_DIR, "src", "www", "cgi-bin", "api.cgi")

def to_posix(path):
    return str(path).replace('\\', '/') if path is not None else ""

class TestFiioNaaBackend(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="test_naa_")
        self.mock_bin = os.path.join(self.test_dir, "bin")
        os.makedirs(self.mock_bin, exist_ok=True)
        self.sysctl_log = os.path.join(self.test_dir, "sysctl.log")
        self.taskset_log = os.path.join(self.test_dir, "taskset.log")
        self.chrt_log = os.path.join(self.test_dir, "chrt.log")

        # Mock sysctl
        with open(os.path.join(self.mock_bin, "sysctl"), "w") as f:
            f.write(f"""#!/bin/sh
echo "$@" >> "{to_posix(self.sysctl_log)}"
exit 0
""")
        os.chmod(os.path.join(self.mock_bin, "sysctl"), 0o755)

        # Mock taskset
        with open(os.path.join(self.mock_bin, "taskset"), "w") as f:
            f.write(f"""#!/bin/sh
echo "$@" >> "{to_posix(self.taskset_log)}"
exit 0
""")
        os.chmod(os.path.join(self.mock_bin, "taskset"), 0o755)

        # Mock chrt
        with open(os.path.join(self.mock_bin, "chrt"), "w") as f:
            f.write(f"""#!/bin/sh
echo "$@" >> "{to_posix(self.chrt_log)}"
exit 0
""")
        os.chmod(os.path.join(self.mock_bin, "chrt"), 0o755)

        # Mock naa-sr11d daemon that keeps running
        self.mock_naa = os.path.join(self.mock_bin, "naa-sr11d")
        with open(self.mock_naa, "w") as f:
            f.write("#!/bin/sh\nexec sleep 30\n")
        os.chmod(self.mock_naa, 0o755)

        # Mock killall
        with open(os.path.join(self.mock_bin, "killall"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(os.path.join(self.mock_bin, "killall"), 0o755)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_start_naa_tunes_buffers_and_sets_affinity(self):
        """start_naa must preserve 8MB baseline buffer tuning and pin to Core 1."""
        env = dict(os.environ)
        env["PATH"] = f"{to_posix(self.mock_bin)}{os.pathsep}{env.get('PATH', '')}"
        
        state_file = os.path.join(self.test_dir, "fiio_naa_active")
        pid_file = os.path.join(self.test_dir, "fiio_naa.pid")
        log_file = os.path.join(self.test_dir, "naa.log")
        
        # Override file paths inside script execution
        cmd = f"""
        STATE_FILE="{to_posix(state_file)}"
        PID_FILE="{to_posix(pid_file)}"
        LOG_FILE="{to_posix(log_file)}"
        sh "{to_posix(NAA_BACKEND)}" start
        """
        res = subprocess.run(["sh", "-c", cmd], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)

        # Verify sysctl was called with 8MB audiophile baseline tuning
        self.assertTrue(os.path.exists(self.sysctl_log), "sysctl was not called by start_naa")
        with open(self.sysctl_log, "r") as f:
            sysctl_calls = f.read()
        self.assertIn("net.core.rmem_max=8388608", sysctl_calls)
        self.assertIn("net.core.wmem_max=8388608", sysctl_calls)

        # Verify taskset was called with core 1 affinity
        self.assertTrue(os.path.exists(self.taskset_log), "taskset was not called by start_naa")
        with open(self.taskset_log, "r") as f:
            taskset_calls = f.read()
        self.assertIn("-cp 1", taskset_calls)

        # Cleanup background beacon and mock daemon if started
        daemon_pid_file = "/dev/shm/naa-sr11d.pid" if os.path.isdir("/dev/shm") else "/tmp/naa-sr11d.pid"
        for pf in (pid_file, daemon_pid_file):
            if os.path.exists(pf):
                with open(pf, "r") as f:
                    bpid = f.read().strip()
                if bpid.isdigit():
                    subprocess.run(["kill", "-9", bpid], stderr=subprocess.DEVNULL)

    def test_start_naa_idle_does_not_leave_active_stream_true(self):
        """start_naa while idle must not leave fiio_active_stream.json active=true."""
        env = dict(os.environ)
        env["PATH"] = f"{to_posix(self.mock_bin)}{os.pathsep}{env.get('PATH', '')}"
        state_file = os.path.join(self.test_dir, "fiio_naa_active")
        pid_file = os.path.join(self.test_dir, "fiio_naa.pid")
        log_file = os.path.join(self.test_dir, "naa.log")
        stream_file = os.path.join(self.test_dir, "fiio_active_stream.json")
        daemon_pid_file = "/dev/shm/naa-sr11d.pid" if os.path.isdir("/dev/shm") else "/tmp/naa-sr11d.pid"

        cmd = f"""
        STATE_FILE="{to_posix(state_file)}"
        PID_FILE="{to_posix(pid_file)}"
        LOG_FILE="{to_posix(log_file)}"
        STREAM_FILE="{to_posix(stream_file)}"
        sh "{to_posix(NAA_BACKEND)}" start
        """
        res = subprocess.run(["sh", "-c", cmd], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        if os.path.exists(stream_file):
            with open(stream_file, "r") as f:
                data = json.load(f)
            self.assertFalse(data.get("active", False))

        for pf in (pid_file, daemon_pid_file):
            if os.path.exists(pf):
                with open(pf, "r") as f:
                    bpid = f.read().strip()
                if bpid.isdigit():
                    subprocess.run(["kill", "-9", bpid], stderr=subprocess.DEVNULL)

    def test_start_naa_fails_when_binary_missing(self):
        """start_naa must hard-fail and exit non-zero if naa-sr11d is missing."""
        empty_bin = os.path.join(self.test_dir, "empty_bin")
        os.makedirs(empty_bin, exist_ok=True)
        env = dict(os.environ)
        env["PATH"] = f"{to_posix(empty_bin)}{os.pathsep}/bin{os.pathsep}/usr/bin"
        state_file = os.path.join(self.test_dir, "fiio_naa_active_missing")
        pid_file = os.path.join(self.test_dir, "fiio_naa_missing.pid")
        log_file = os.path.join(self.test_dir, "naa.log")

        cmd = f"""
        STATE_FILE="{to_posix(state_file)}"
        PID_FILE="{to_posix(pid_file)}"
        LOG_FILE="{to_posix(log_file)}"
        NAA_BIN=""
        sh "{to_posix(NAA_BACKEND)}" start
        """
        res = subprocess.run(["sh", "-c", cmd], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("NAA_ENGINE_MISSING", res.stdout)
        self.assertFalse(os.path.exists(state_file), "STATE_FILE must not be created when daemon is missing")

    def test_status_naa_requires_running_process(self):
        """status_naa returns inactive if no process running even if state file exists."""
        state_file = os.path.join(self.test_dir, "fiio_naa_active_dummy")
        with open(state_file, "w") as f:
            f.write("")
        cmd = f"""
        STATE_FILE="{to_posix(state_file)}"
        sh "{to_posix(NAA_BACKEND)}" status
        """
        res = subprocess.run(["sh", "-c", cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout.strip(), "inactive")

    def test_stop_naa_restores_network_buffers(self):
        """stop_naa must restore standard sysctl buffer values."""
        env = dict(os.environ)
        env["PATH"] = f"{to_posix(self.mock_bin)}{os.pathsep}{env.get('PATH', '')}"

        cmd = f'sh "{to_posix(NAA_BACKEND)}" stop'
        res = subprocess.run(["sh", "-c", cmd], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0)

        self.assertTrue(os.path.exists(self.sysctl_log))
        with open(self.sysctl_log, "r") as f:
            sysctl_calls = f.read()
        self.assertIn("net.core.rmem_max=8388608", sysctl_calls)

    def test_display_dsd_rate_badges(self):
        """fiio-sr11-display.py must format DSD rates into 11.2M, 5.6M, 2.8M."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("fiio_display", DISPLAY_SCRIPT)
        disp_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(disp_mod)

        # Test DSD256 (native rate 11289600 or DoP rate 705600)
        disp_mod.get_hw_params = lambda: {"card": 1, "rate": "705600", "format": "DSD_U32_BE"}
        disp_mod.get_stream_info = lambda: None
        disp_mod.get_config = lambda: {"out_dev": "usb", "vol_mode": "bitperfect", "dsd_mode": "native"}

        state = disp_mod.format_display_state()
        self.assertEqual(state["format"], "DSD")
        self.assertEqual(state["sample_rate"], "11.2M")

        # Test DSD128 (native rate 5644800 or DoP rate 352800)
        disp_mod.get_hw_params = lambda: {"card": 1, "rate": "352800", "format": "DSD_U32_BE"}
        state = disp_mod.format_display_state()
        self.assertEqual(state["format"], "DSD")
        self.assertEqual(state["sample_rate"], "5.6M")

        # Test DSD64 (native rate 2822400 or DoP rate 176400)
        disp_mod.get_hw_params = lambda: {"card": 1, "rate": "176400", "format": "DSD_U32_BE"}
        state = disp_mod.format_display_state()
        self.assertEqual(state["format"], "DSD")
        self.assertEqual(state["sample_rate"], "2.8M")

        # Test Hi-Res PCM 384k
        disp_mod.get_hw_params = lambda: {"card": 1, "rate": "384000", "format": "S32_LE"}
        state = disp_mod.format_display_state()
        self.assertEqual(state["format"], "PCM")
        self.assertEqual(state["sample_rate"], "384k")

    def test_api_cgi_reports_dsd256_for_naa_stream(self):
        """api.cgi must report DSD256 • 11.2 MHz when ALSA rate is 705600 or 11289600 with DSD format."""
        env = dict(os.environ)
        env["REQUEST_METHOD"] = "GET"
        env["QUERY_STRING"] = "action=player_status"
        env["HW_MODE"] = "naa"
        env["ALSA_IS_RUNNING"] = "true"
        env["ALSA_FMT"] = "DSD_U32_BE"
        env["ALSA_RATE"] = "705600"
        env["HQP_CLIENT"] = "192.168.1.46"

        res = subprocess.run(["bash", to_posix(API_CGI)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"api.cgi failed: {res.stderr}")
        body = res.stdout[res.stdout.find("{"):]
        data = json.loads(body)
        ext = data.get("external_stream", {})
        self.assertEqual(ext.get("service"), "naa")
        self.assertIn("DSD256 • 11.2 MHz", ext.get("format", ""))
        self.assertIn("192.168.1.46", ext.get("source", ""))

if __name__ == "__main__":
    unittest.main()
