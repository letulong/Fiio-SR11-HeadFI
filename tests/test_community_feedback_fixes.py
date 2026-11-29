import json
import os
import sqlite3
import stat
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
API_CGI = str(REPO_ROOT / "src" / "www" / "cgi-bin" / "api.cgi")
INDEX_HTML = REPO_ROOT / "src" / "www" / "index.html"
SQUEEZELITE_BIN = REPO_ROOT / "src" / "squeezelite" / "squeezelite-mipsel"
SQ_BACKEND = REPO_ROOT / "src" / "scripts" / "fiio-squeezelite-backend.sh"
WATCHDOG_SH = REPO_ROOT / "src" / "scripts" / "fiio-wifi-watchdog.sh"
BUILD_OTA = REPO_ROOT / "build_v700_ota.py"


class TestCommunityFeedbackFixes(unittest.TestCase):
    def test_squeezelite_binary_is_valid_mipsel_static_elf(self):
        self.assertTrue(SQUEEZELITE_BIN.is_file(), "squeezelite-mipsel must exist")
        hdr = SQUEEZELITE_BIN.read_bytes()[:20]
        self.assertEqual(hdr[:4], b"\x7fELF")
        self.assertEqual(hdr[4], 1, "must be ELF32")
        self.assertEqual(hdr[5], 1, "must be little-endian")
        e_machine = struct.unpack_from("<H", hdr, 18)[0]
        self.assertEqual(e_machine, 8, "must be MIPS (EM_MIPS=8)")

    def test_squeezelite_backend_usb_vs_spdif_and_ram_cache(self):
        with tempfile.TemporaryDirectory(prefix="sq_test_") as tmp:
            t = Path(tmp)
            stub_bin = t / "bin"
            stub_bin.mkdir()
            args_log = t / "sq_args.log"
            sq_stub = stub_bin / "squeezelite"
            sq_stub.write_text(
                f'#!/bin/sh\necho "ALSA=$ALSA_CONFIG_PATH ARGS=$*" > "{args_log}"\nsleep 2\n'
            )
            sq_stub.chmod(0o755)
            # taskset/amixer passthrough stubs
            (stub_bin / "taskset").write_text('#!/bin/sh\nshift 2\nexec "$@"\n')
            (stub_bin / "taskset").chmod(0o755)
            amixer_log = t / "amixer.log"
            (stub_bin / "amixer").write_text(f'#!/bin/sh\necho "$*" >> "{amixer_log}"\n')
            (stub_bin / "amixer").chmod(0o755)

            cfg = t / "fiio_config.json"
            cfg.write_text(json.dumps({
                "out_dev": "coax",
                "dsd_mode": "dop",
                "ram_cache": "8mb",
            }))
            env = os.environ.copy()
            env["PATH"] = f"{stub_bin}:{env.get('PATH', '')}"
            env["CONFIG_FILE"] = str(cfg)
            env["PID_FILE"] = str(t / "sq.pid")
            env["STATE_FILE"] = str(t / "sq.active")
            env["LOG_FILE"] = str(t / "sq.log")
            env["DAC_REGISTRY_PATH"] = str(t / "missing_dac.json")

            res = subprocess.run(["sh", str(SQ_BACKEND), "start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            # Wait briefly for background stub to write its argv
            import time
            for _ in range(20):
                if args_log.exists():
                    break
                time.sleep(0.05)
            subprocess.run(["sh", str(SQ_BACKEND), "stop"], env=env, capture_output=True, text=True)

            logged = args_log.read_text()
            self.assertIn("ALSA=/usr/share/alsa/alsa.conf", logged)
            self.assertIn("-o hw:0,4", logged)
            self.assertIn("-a 80:4::0", logged)
            self.assertIn("-r 44100-192000", logged)
            self.assertIn("-b 8192:8192", logged)
            self.assertIn("-D", logged)
            self.assertIn("numid=19 13", amixer_log.read_text())

    def test_set_output_spdif_writes_out_dev_4_and_english_msg(self):
        with tempfile.TemporaryDirectory(prefix="spdif_test_") as tmp:
            t = Path(tmp)
            db = t / "sysconfig.db"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE SYSCONFIG (ID INTEGER PRIMARY KEY, WORK_MODE INT, OUT_DEV INT, DSD_MODE INT);")
            conn.execute("INSERT INTO SYSCONFIG VALUES (1, 1, 3, 2);")
            conn.commit()
            conn.close()

            cfg = t / "fiio_config.json"
            cfg.write_text('{"out_dev": "usb"}\n')

            env = os.environ.copy()
            env["REQUEST_METHOD"] = "POST"
            env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
            env["SYSCONFIG_DB_PATH"] = str(db)
            env["CONFIG_FILE"] = str(cfg)
            env["QUERY_STRING"] = "action=set_output&dev=coax&lang=en"

            res = subprocess.run(["sh", API_CGI], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            body = json.loads(res.stdout[res.stdout.find("{"):])
            self.assertEqual(body["status"], "ok")
            self.assertEqual(body["mode"], "coax")
            self.assertIn("Switched digital output", body["message"])
            self.assertNotIn("Đã chuyển", body["message"])

            conn = sqlite3.connect(db)
            out_dev = conn.execute("SELECT OUT_DEV FROM SYSCONFIG WHERE ID=1;").fetchone()[0]
            conn.close()
            self.assertEqual(out_dev, 4, "S/PDIF Coaxial/Optical must write OUT_DEV=4 (SPDIF_TX)")

            # get_output preserves coax when OUT_DEV=4
            env["REQUEST_METHOD"] = "GET"
            env["QUERY_STRING"] = "action=get_output&lang=en"
            res2 = subprocess.run(["sh", API_CGI], env=env, capture_output=True, text=True)
            body2 = json.loads(res2.stdout[res2.stdout.find("{"):])
            self.assertEqual(body2["mode"], "coax")
            self.assertEqual(body2["internal"], "enabled")

    def test_set_work_mode_squeezelite_guards_sysconfig_db_at_11(self):
        api_text = Path(API_CGI).read_text(encoding="utf-8")
        self.assertIn("8|9) HW_WM=11 ;;", api_text)
        init_text = BUILD_OTA.read_text(encoding="utf-8")
        self.assertIn("1|2|4|5|6|11", init_text)
        self.assertIn(".seed_id", init_text)
        self.assertIn("SQUEEZELITE_BIN", init_text)

    def test_index_html_mobile_and_tweaks_fixes(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn("flex-direction:column;height:100vh;height:100dvh", html)
        self.assertIn("saveCfg(true)", html)
        self.assertIn("st.has_cpufreq === true", html)
        self.assertIn("const merged = {lang, ...params}", html)
        self.assertIn("LOW-LATENCY 2 MB", html)

    def test_watchdog_has_eth_dhcp_self_heal(self):
        wd = WATCHDOG_SH.read_text(encoding="utf-8")
        self.assertIn("ensure_eth_dhcp()", wd)
        self.assertIn("udhcpc -i", wd)

    def test_config_validator_accepts_spdif_variants(self):
        validator = REPO_ROOT / "src" / "scripts" / "fiio-config-validator.py"
        with tempfile.TemporaryDirectory(prefix="val_test_") as tmp:
            for dev in ("coax", "opt", "internal"):
                p = Path(tmp) / f"cfg_{dev}.json"
                p.write_text(json.dumps({"out_dev": dev}), encoding="utf-8")
                res = subprocess.run(
                    ["python3", str(validator), str(p), "--strict", "--output", str(p)],
                    capture_output=True, text=True
                )
                self.assertEqual(res.returncode, 0, f"{dev}: {res.stderr} {res.stdout}")
                self.assertEqual(json.loads(p.read_text())["out_dev"], dev)

    def test_api_cgi_album_detail_compilation_and_save_ro_promotion(self):
        with tempfile.TemporaryDirectory(prefix="cgi_alb_") as tmp:
            t = Path(tmp)
            db = t / "song.db"
            conn = sqlite3.connect(db)
            conn.execute(
                "CREATE TABLE SONG (ID INTEGER PRIMARY KEY, TITLE TEXT, NAME TEXT, ARTIST TEXT, "
                "ALBUM TEXT, PATH TEXT, DURATION INT, SAMPLE_RATE INT, IS_DSD INT, BIT_PER_SAMPLE INT, TRACK TEXT);"
            )
            conn.execute("INSERT INTO SONG VALUES (1,'Track A','A.flac','Artist 1','Comp Album','/media/MUSIK/a.flac',200,96000,0,24,'1');")
            conn.execute("INSERT INTO SONG VALUES (2,'Track B','B.flac','Artist 2','Comp Album','/media/MUSIK/b.flac',210,96000,0,24,'2');")
            conn.commit()
            conn.close()

            env = os.environ.copy()
            env["REQUEST_METHOD"] = "GET"
            env["DB_PATH"] = str(db)
            env["QUERY_STRING"] = "action=album_detail&album=Comp+Album&artist=Nhi%E1%BB%81u+ngh%E1%BB%87+s%C4%A9"
            res = subprocess.run(["sh", API_CGI], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            body = json.loads(res.stdout[res.stdout.find("{"):])
            self.assertEqual(body["total_tracks"], 2)

        api_text = Path(API_CGI).read_text(encoding="utf-8")
        self.assertIn("pcm4p/sub0/hw_params", api_text)
        self.assertIn("/usr/data/fiio/scripts/fiio-platform.sh", api_text)
        self.assertIn("squeezelite", api_text)

    def test_index_html_and_native_audit_guards(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn("z-index:110", html)
        self.assertIn('id="mobTel"', html)
        self.assertIn("Array.isArray(r)", html)
        self.assertIn("setCfg('vol_mode','hardware')", html)

        dlna_c = (REPO_ROOT / "src" / "dlna" / "dlna_proxy.c").read_text(encoding="utf-8")
        self.assertIn('0\\r\\n\\r\\n', dlna_c)
        self.assertIn('unsetenv("LD_PRELOAD")', dlna_c)
        self.assertIn("setsid()", dlna_c)

        naa_c = (REPO_ROOT / "src" / "naa-sr11d" / "naa_control.c").read_text(encoding="utf-8")
        self.assertIn("S24_3LE", naa_c)
        self.assertIn("rb->bpf", naa_c)
        self.assertIn("is_dsd_native", naa_c)


if __name__ == "__main__":
    unittest.main()
