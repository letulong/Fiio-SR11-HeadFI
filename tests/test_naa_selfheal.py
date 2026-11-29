#!/usr/bin/env python3
"""Unit tests for the watchdog NAA self-heal guard (fiio-wifi-watchdog.sh).

Extracts the naa_selfheal_check() function (NAA SELF-HEAL BEGIN/END markers)
and runs it in a bash sandbox with mocked pidof/netstat/pgrep/nc/sleep so all
device paths are simulated. Scenarios:
  1. mode != naa            -> no restart
  2. daemon not running     -> no restart (autostart path owns it)
  3. HQPlayer session open  -> no restart (never disturb a playing stream)
  4. healthy daemon         -> probe logged -> no restart, dac-detect kept
  5. deaf daemon            -> probe unanswered -> backend restart fired
     + missing dac-detect daemon -> started
"""
import os
import time
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WATCHDOG = REPO / "src" / "scripts" / "fiio-wifi-watchdog.sh"


def extract_function() -> str:
    src = WATCHDOG.read_text(encoding="utf-8")
    m = re.search(r"# === NAA SELF-HEAL BEGIN ===.*?# === NAA SELF-HEAL END ===", src, re.S)
    if not m:
        raise RuntimeError("SELF-HEAL block not found in watchdog script")
    return m.group(0)


class TestNaaSelfHeal(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="naa_selfheal_test_"))
        self.log = self.tmp / "naa.log"
        self.log.write_text("seed line\n", encoding="utf-8")
        self.calls = self.tmp / "calls"  # mock backend-restart marker
        self.calls.write_text("", encoding="utf-8")
        self.dacd_calls = self.tmp / "dacd_calls"
        self.dacd_calls.write_text("", encoding="utf-8")
        self.state = self.tmp / "selfheal_state"

        # mock nc: appends a line to the log iff mock replies (healthy daemon)
        mock_nc = self.tmp / "mock_nc.sh"
        self.nc_replies = self.tmp / "nc_replies"
        self.nc_replies.write_text("1", encoding="utf-8")
        mock_nc.write_text(
            f'#!/bin/sh\ncat > /dev/null\n'
            f'[ "$(cat "{self.nc_replies}")" = "1" ] '
            f'&& echo "probe logged" >> "{self.log}"\nexit 0\n',
            encoding="utf-8",
        )
        mock_nc.chmod(mock_nc.stat().st_mode | stat.S_IEXEC)

        # environment for the extracted function
        self.env = dict(os.environ)
        self.env.update({
            "NAA_LOG_FILE": str(self.log),
            "NAA_NC": f"{self.tmp}/mock_nc.sh",
            "NAA_SELFHEAL_STATE": str(self.state),
            "NAA_SELFHEAL_EVERY": "1",  # run every invocation in tests
            "NAA_AUDIO_MODE_FILE": str(self.tmp / "audio_mode"),
            "NAA_SELFHEAL_MOCKDIR": str(self.tmp),
            "NAA_BACKEND_SCRIPT": str(self.tmp / "backend.sh"),
            "NAA_DACDETECT_SCRIPT": str(self.tmp / "dacdetect.sh"),
            "NAA_PROC_MARKER": str(self.tmp / "procs.txt"),
            "NAA_IGMP_FILE": str(self.tmp / "igmp"),
        })

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_guard(self) -> str:
        """Source the extracted function with mocks and execute it."""
        # audio_mode file path override: the function hardcodes the two
        # canonical paths, so emulate them with bind-overrides in bash:
        # copy the function and rewrite the two paths to the test file.
        block = extract_function().replace(
            "/usr/data/fiio/audio_mode", self.env["NAA_AUDIO_MODE_FILE"]
        ).replace(
            "/usr/data/fiio/scripts/fiio-naa-backend.sh", self.env["NAA_BACKEND_SCRIPT"]
        ).replace(
            "/usr/data/fiio/scripts/fiio-dac-detect.sh", self.env["NAA_DACDETECT_SCRIPT"]
        ).replace(
            "/usr/local/bin/fiio-naa-backend.sh", self.env["NAA_BACKEND_SCRIPT"]
        ).replace(
            "/usr/local/bin/fiio-dac-detect.sh", self.env["NAA_DACDETECT_SCRIPT"]
        )
        # backend restart mock: touch marker
        (self.tmp / "backend.sh").write_text(
            f'#!/bin/sh\necho "restart $@" >> "{self.calls}"\nexit 0\n', encoding="utf-8"
        )
        (self.tmp / "backend.sh").chmod(0o755)
        (self.tmp / "dacdetect.sh").write_text(
            f'#!/bin/sh\necho "daemon $@" >> "{self.dacd_calls}"\nexit 0\n', encoding="utf-8"
        )
        (self.tmp / "dacdetect.sh").chmod(0o755)

        procs = self.env["NAA_PROC_MARKER"]
        script = f"""
set -u
{block}

# ---- mocks (bash functions shadow PATH binaries) ----
pidof() {{
    case "$1" in
        naa-sr11d) grep -q naa-sr11d "{procs}" && return 0 || return 1 ;;
        *) return 1 ;;
    esac
}}
pgrep() {{
    case "$*" in
        *"fiio-dac-detect.sh daemon"*) grep -q dacd "{procs}" && return 0 || return 1 ;;
        *) return 1 ;;
    esac
}}
netstat() {{
    grep -q session-open "{procs}" && printf 'tcp  0  0 192.168.1.30:43210  192.168.1.29:5 // ESTABLISHED\\n' || true
}}
log_msg() {{ echo "LOGMSG: $*" >> "{self.tmp}/watchdog.log"; }}
sleep() {{ :; }}   # keep tests instant
naa_selfheal_check
"""
        # run with /dev/shm fallback state inside tmp (state path overridden)
        return subprocess.run(
            ["bash", "-c", script], env=self.env, capture_output=True, text=True
        )

    def set_state(self, *, mode="naa", daemon=False, session=False, dacd=False, log_grows=None):
        procs = []
        if daemon:
            procs.append("naa-sr11d")
        if session:
            procs.append("session-open")
        if dacd:
            procs.append("dacd")
        (self.tmp / "procs.txt").write_text("\n".join(procs), encoding="utf-8")
        (self.tmp / "audio_mode").write_text(mode + "\n", encoding="utf-8")
        if log_grows is not None:
            self.nc_replies.write_text("1" if log_grows else "0", encoding="utf-8")
        # igmp stub: healthy = NAA group present; None = file missing (no-op)
        igmp = self.tmp / "igmp"
        if dacd is None and daemon:
            igmp.write_text("C70000E0\n", encoding="utf-8")
        else:
            igmp.unlink(missing_ok=True)

    def test_1_other_mode_no_action(self):
        self.set_state(mode="bt", daemon=True, log_grows=False)
        self.run_guard()
        self.assertEqual(self.calls.read_text().strip(), "", "must not restart when mode != naa")

    def test_2_daemon_dead_no_action(self):
        self.set_state(mode="naa", daemon=False, log_grows=False)
        self.run_guard()
        self.assertEqual(self.calls.read_text().strip(), "", "dead daemon is autostart's job, not self-heal")

    def test_3_playing_session_protected(self):
        self.set_state(mode="naa", daemon=True, session=True, log_grows=False)
        self.run_guard()
        self.assertEqual(self.calls.read_text().strip(), "", "must NEVER restart while HQPlayer session is open")

    def test_4_healthy_daam_no_restart(self):
        self.set_state(mode="naa", daemon=True, session=False, dacd=True, log_grows=True)
        self.run_guard()
        self.assertEqual(self.calls.read_text().strip(), "", "healthy daemon must not be restarted")
        self.assertEqual(self.dacd_calls.read_text().strip(), "", "dac-detect must not be duplicated")

    def test_5_deaf_daemon_restarts_backend(self):
        self.set_state(mode="naa", daemon=True, session=False, dacd=False, log_grows=False)
        self.run_guard()
        self.assertIn("restart", self.calls.read_text(), "deaf daemon must trigger backend restart")
        wd_log = (self.tmp / "watchdog.log").read_text()
        self.assertIn("discovery deaf", wd_log)
        # after a backend restart the backend itself relaunches dac-detect —
        # the guard intentionally returns early (no double-start)

    def test_6_healthy_daemon_recovers_dead_dacdetect(self):
        self.set_state(mode="naa", daemon=True, session=False, dacd=False, log_grows=True)
        self.run_guard()
        self.assertEqual(self.calls.read_text().strip(), "", "healthy daemon must not be restarted")
        # dac-detect is launched as a background job — poll for its marker
        deadline = time.time() + 3
        while time.time() < deadline and not self.dacd_calls.read_text().strip():
            time.sleep(0.05)
        self.assertIn("daemon", self.dacd_calls.read_text(), "dead dac-detect must be started by the guard")


if __name__ == "__main__":
    unittest.main(verbosity=2)
