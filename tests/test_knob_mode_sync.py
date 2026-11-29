#!/usr/bin/env python3
"""Unit tests for two-way parallel mode synchronization (knob mq_ui <-> Web UI api.cgi)."""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WATCHDOG = REPO / "src" / "scripts" / "fiio-wifi-watchdog.sh"
API_CGI = REPO / "src" / "www" / "cgi-bin" / "api.cgi"


def extract_knob_sync() -> str:
    src = WATCHDOG.read_text(encoding="utf-8")
    m = re.search(r"# === KNOB MODE SYNC BEGIN ===.*?# === KNOB MODE SYNC END ===", src, re.S)
    if not m:
        raise RuntimeError("KNOB MODE SYNC block not found in fiio-wifi-watchdog.sh")
    return m.group(0)


class TestKnobModeSync(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="knob_sync_test_"))
        self.db = self.tmp / "sysconfig.db"
        self.am = self.tmp / "audio_mode"
        self.last_am = self.tmp / "last_audio_mode"
        self.gen = self.tmp / ".mode_apply_gen"
        self.busy = self.tmp / ".mode_apply_busy"
        self.last_db = self.tmp / ".watchdog_last_db_wm"
        self.last_gen = self.tmp / ".watchdog_last_mode_gen"
        self.stream = self.tmp / "fiio_active_stream.json"
        self.procs = self.tmp / "procs.txt"
        self.netstat_out = self.tmp / "netstat.txt"
        self.calls = self.tmp / "calls.log"

        self.procs.write_text("", encoding="utf-8")
        self.netstat_out.write_text("", encoding="utf-8")
        self.calls.write_text("", encoding="utf-8")

        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE SYSCONFIG (ID INTEGER PRIMARY KEY, WORK_MODE INT);")
        conn.execute("INSERT INTO SYSCONFIG (ID, WORK_MODE) VALUES (1, 6);")
        conn.commit()
        conn.close()

        self.naa_backend = self.tmp / "naa_backend.sh"
        self.naa_backend.write_text(
            f"""#!/bin/sh
echo "naa:$1" >> "{self.calls}"
if [ "$1" = "start" ]; then
    grep -q naa-sr11d "{self.procs}" || echo "naa-sr11d" >> "{self.procs}"
elif [ "$1" = "stop" ]; then
    grep -v naa-sr11d "{self.procs}" > "{self.procs}.tmp" 2>/dev/null || true
    mv "{self.procs}.tmp" "{self.procs}"
fi
""",
            encoding="utf-8",
        )
        self.naa_backend.chmod(0o755)

        self.sq_backend = self.tmp / "sq_backend.sh"
        self.sq_backend.write_text(
            f"""#!/bin/sh
echo "sq:$1" >> "{self.calls}"
if [ "$1" = "stop" ]; then
    grep -v squeezelite "{self.procs}" > "{self.procs}.tmp" 2>/dev/null || true
    mv "{self.procs}.tmp" "{self.procs}"
fi
""",
            encoding="utf-8",
        )
        self.sq_backend.chmod(0o755)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def set_db_wm(self, wm: int):
        conn = sqlite3.connect(self.db)
        conn.execute("UPDATE SYSCONFIG SET WORK_MODE = ? WHERE ID = 1;", (wm,))
        conn.commit()
        conn.close()

    def get_db_wm(self) -> int:
        conn = sqlite3.connect(self.db)
        row = conn.execute("SELECT WORK_MODE FROM SYSCONFIG WHERE ID = 1;").fetchone()
        conn.close()
        return int(row[0])

    def run_sync(self):
        block = extract_knob_sync()
        script = f"""
set -u
SHM_DIR="{self.tmp}"
log_msg() {{ echo "LOG:$*" >> "{self.calls}"; }}
pidof() {{
    for p in "$@"; do
        if grep -qx "$p" "{self.procs}" 2>/dev/null; then
            echo 999
            return 0
        fi
    done
    return 1
}}
netstat() {{
    cat "{self.netstat_out}" 2>/dev/null
}}
{block}
sync_knob_mode
"""
        env = dict(os.environ)
        env.update({
            "KNOB_SYNC_DB": str(self.db),
            "KNOB_AUDIO_MODE_FILE": str(self.am),
            "KNOB_LAST_AUDIO_MODE_FILE": str(self.last_am),
            "KNOB_MODE_GEN_FILE": str(self.gen),
            "KNOB_MODE_BUSY_FILE": str(self.busy),
            "KNOB_LAST_DB_WM_FILE": str(self.last_db),
            "KNOB_LAST_GEN_FILE": str(self.last_gen),
            "KNOB_STREAM_FILE": str(self.stream),
            "KNOB_NAA_BACKEND": str(self.naa_backend),
            "KNOB_SQ_BACKEND": str(self.sq_backend),
        })
        res = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_knob_switches_between_roon_naa_and_local_in_sync(self):
        # Baseline: Roon (6)
        self.am.write_text("roon\n", encoding="utf-8")
        self.gen.write_text("1\n", encoding="utf-8")
        self.run_sync()
        self.assertEqual(self.am.read_text(encoding="utf-8").strip(), "roon")

        # Turn physical knob to NAA (WORK_MODE=11, .mode_apply_gen stays 1)
        self.set_db_wm(11)
        self.run_sync()
        self.assertEqual(self.am.read_text(encoding="utf-8").strip(), "naa")
        self.assertIn("naa-sr11d", self.procs.read_text(encoding="utf-8"))
        self.assertIn("naa:start", self.calls.read_text(encoding="utf-8"))

        # Turn physical knob back to Roon (WORK_MODE=6) with stale airplay banner present
        self.stream.write_text('{"active": true, "service": "airplay"}', encoding="utf-8")
        self.set_db_wm(6)
        self.run_sync()
        self.assertEqual(self.am.read_text(encoding="utf-8").strip(), "roon")
        self.assertNotIn("naa-sr11d", self.procs.read_text(encoding="utf-8"))
        self.assertIn("naa:stop", self.calls.read_text(encoding="utf-8"))
        self.assertFalse(self.stream.exists(), "stale external stream banner must clear on Roon switch")

        # Turn physical knob to Local (WORK_MODE=1)
        self.set_db_wm(1)
        self.run_sync()
        self.assertEqual(self.am.read_text(encoding="utf-8").strip(), "local")

    def test_web_ui_airplay_remap_is_not_clobbered_by_watchdog(self):
        # Baseline in Roon (6), gen=1
        self.am.write_text("roon\n", encoding="utf-8")
        self.gen.write_text("1\n", encoding="utf-8")
        self.run_sync()

        # Simulate Web UI switching to AirPlay (DB=1 remap, audio_mode=airplay, gen=2)
        self.gen.write_text("2\n", encoding="utf-8")
        self.am.write_text("airplay\n", encoding="utf-8")
        self.set_db_wm(1)
        self.run_sync()
        self.assertEqual(self.am.read_text(encoding="utf-8").strip(), "airplay")
        self.assertEqual(self.last_db.read_text(encoding="utf-8").strip(), "1")

        # Steady tick with same DB=1 and gen=2 still preserves airplay
        self.run_sync()
        self.assertEqual(self.am.read_text(encoding="utf-8").strip(), "airplay")

        # Busy lock skips watchdog reconciliation cleanly
        self.busy.write_text("2\n", encoding="utf-8")
        self.set_db_wm(11)
        self.run_sync()
        self.assertEqual(self.am.read_text(encoding="utf-8").strip(), "airplay")
        self.busy.unlink()
        self.run_sync()
        self.assertEqual(self.am.read_text(encoding="utf-8").strip(), "naa")

    def test_active_airplay_stream_prevents_naa_yank(self):
        self.am.write_text("airplay\n", encoding="utf-8")
        self.gen.write_text("1\n", encoding="utf-8")
        self.set_db_wm(5)
        self.run_sync()

        self.netstat_out.write_text("tcp 0 0 192.168.1.32:5050 192.168.1.31:55555 ESTABLISHED\n", encoding="utf-8")
        self.set_db_wm(11)
        self.run_sync()
        self.assertNotIn("naa:start", self.calls.read_text(encoding="utf-8"))
        # Must NOT lose DB=11 once AirPlay :5050 session disconnects
        self.netstat_out.write_text("", encoding="utf-8")
        self.run_sync()
        self.assertEqual(self.am.read_text(encoding="utf-8").strip(), "naa")
        self.assertIn("naa:start", self.calls.read_text(encoding="utf-8"))

    def test_web_ui_busy_lock_prevents_pre_db_race_and_double_apply(self):
        # Baseline: Roon (6), gen=1
        self.am.write_text("roon\n", encoding="utf-8")
        self.gen.write_text("1\n", encoding="utf-8")
        self.run_sync()

        # Web UI starts switching to NAA: bumps busy+gen synchronously BEFORE DB is updated
        self.busy.write_text("2\n", encoding="utf-8")
        self.gen.write_text("2\n", encoding="utf-8")
        self.run_sync()
        self.assertEqual(self.last_db.read_text(encoding="utf-8").strip(), "6")
        self.assertNotIn("naa:start", self.calls.read_text(encoding="utf-8"))

        # Async worker updates audio_mode + DB=11, then clears busy lock
        self.am.write_text("naa\n", encoding="utf-8")
        self.set_db_wm(11)
        self.busy.unlink()
        self.run_sync()
        self.assertEqual(self.last_gen.read_text(encoding="utf-8").strip(), "2")
        self.assertEqual(self.last_db.read_text(encoding="utf-8").strip(), "11")
        self.assertNotIn("naa:start", self.calls.read_text(encoding="utf-8"))

    def test_get_work_mode_does_not_rewrite_db_after_knob_turn(self):
        # Suppose knob switched WORK_MODE=6 (roon) while stale audio_mode=naa still exists briefly
        self.set_db_wm(6)
        mock_bin = self.tmp / "bin"
        mock_bin.mkdir()
        pidof_mock = mock_bin / "pidof"
        pidof_mock.write_text("#!/bin/sh\n[ \"$1\" = \"naa-sr11d\" ] && exit 0 || exit 1\n", encoding="utf-8")
        pidof_mock.chmod(0o755)
        audio_mode_target = "/usr/data/fiio/audio_mode" if os.path.isdir("/usr/data/fiio") else "/tmp/audio_mode"
        prev_am = Path(audio_mode_target).read_text(encoding="utf-8") if os.path.exists(audio_mode_target) else None
        try:
            Path(audio_mode_target).write_text("naa\n", encoding="utf-8")
            env = dict(os.environ)
            env["PATH"] = f"{mock_bin}{os.pathsep}{env.get('PATH', '')}"
            env["REQUEST_METHOD"] = "GET"
            env["QUERY_STRING"] = "action=get_work_mode"
            env["SYSCONFIG_DB_PATH"] = str(self.db)
            res = subprocess.run(["bash", str(API_CGI)], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0)
            self.assertEqual(self.get_db_wm(), 6, "get_work_mode must never rewrite knob's DB WORK_MODE back to 11")
        finally:
            if prev_am is not None:
                Path(audio_mode_target).write_text(prev_am, encoding="utf-8")
            elif os.path.exists(audio_mode_target):
                os.unlink(audio_mode_target)


if __name__ == "__main__":
    unittest.main()
