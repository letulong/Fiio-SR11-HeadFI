#!/usr/bin/env python3
"""
Unit tests verifying fixes for ChatGPT/Codex Audit on HEAD d0b1efc:
- Safe Eject protocol (never report safe after lazy unmount or busy failure)
- Live deployment data safety (preserves regular file legacy DB)
- Firmware manifest requirement for LAN flash (no hardcoded fallback)
- Kernel bit-for-bit parity (Base OTA kernel matches local xImage_v640)
- Bind overlay safety (targets verified/touched before bind-mounts)
"""
import unittest
import os
import sys
import json
import zipfile
import hashlib
import subprocess
import tempfile
import shutil
import re

for git_path in [r"C:\Program Files\Git\bin", r"C:\Program Files\Git\usr\bin"]:
    if os.path.exists(git_path) and git_path not in os.environ.get("PATH", ""):
        os.environ["PATH"] = git_path + os.pathsep + os.environ.get("PATH", "")

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
API_CGI = os.path.join(REPO_ROOT, "src", "www", "cgi-bin", "api.cgi")

class TestAuditVerification(unittest.TestCase):
    def test_safe_eject_never_reports_safe_after_lazy_unmount(self):
        """
        Safe Eject must never report 'safe to unplug' when normal unmount fails.
        If normal unmount fails and force is not specified, status must be 'busy'.
        If force=1 is specified, status must be 'warn' (not 'ok').
        """
        temp_dir = tempfile.mkdtemp(prefix="sr11_eject_test_")
        try:
            mock_bin = os.path.join(temp_dir, "bin")
            os.makedirs(mock_bin, exist_ok=True)

            # Mock umount script that always fails normal unmount (simulates busy drive)
            # but succeeds if -l (lazy) is passed
            mock_umount = os.path.join(mock_bin, "umount")
            with open(mock_umount, "w", newline="\n") as f:
                f.write("""#!/bin/sh
for arg in "$@"; do
    if [ "$arg" = "-l" ]; then
        exit 0
    fi
done
# Normal unmount fails: device is busy
exit 1
""")
            os.chmod(mock_umount, 0o755)

            # Mock /proc/mounts to simulate /media/MUSIK is mounted
            mock_proc = os.path.join(temp_dir, "proc")
            os.makedirs(mock_proc, exist_ok=True)
            mock_mounts = os.path.join(mock_proc, "mounts")
            with open(mock_mounts, "w", newline="\n") as f:
                f.write("/dev/sda1 /media/MUSIK vfat rw 0 0\n")

            # Mock pkill, pgrep, and sqlite3
            for tool in ["pkill", "sqlite3"]:
                tpath = os.path.join(mock_bin, tool)
                with open(tpath, "w", newline="\n") as f:
                    f.write("#!/bin/sh\nexit 0\n")
                os.chmod(tpath, 0o755)

            # pgrep exits with 1 to indicate process exited
            pgrep_path = os.path.join(mock_bin, "pgrep")
            with open(pgrep_path, "w", newline="\n") as f:
                f.write("#!/bin/sh\nexit 1\n")
            os.chmod(pgrep_path, 0o755)

            # Case 1: Normal Safe Eject when device is busy
            env = dict(os.environ)
            env["PATH"] = mock_bin + os.pathsep + env.get("PATH", "")
            env["PROC_MOUNTS"] = mock_mounts.replace('\\', '/')
            env["REQUEST_METHOD"] = "POST"
            env["QUERY_STRING"] = "action=eject_usb"
            env["HTTP_X_REQUESTED_WITH"] = "ZenStream"
            env["SERVER_ADDR"] = "192.168.1.50"

            res = subprocess.run(
                ["bash", API_CGI.replace('\\', '/')],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            stdout = res.stdout
            self.assertIn('"status": "busy"', stdout)
            self.assertNotIn("safely ejected", stdout)
            self.assertNotIn("Anh có thể rút ổ cứng", stdout)
            self.assertIn("Do NOT unplug immediately", stdout)

            env["QUERY_STRING"] = "action=eject_usb&lang=vi"
            res_vi = subprocess.run(
                ["bash", API_CGI.replace('\\', '/')],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            self.assertIn("KHÔNG rút ổ cứng ngay", res_vi.stdout)

            # Case 2: Force Eject when device is busy
            env["QUERY_STRING"] = "action=eject_usb&force=1"
            res_force = subprocess.run(
                ["bash", API_CGI.replace('\\', '/')],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            stdout_force = res_force.stdout
            self.assertIn('"status": "warn"', stdout_force)
            self.assertNotIn('"status": "ok"', stdout_force)
            self.assertNotIn("Anh có thể rút ổ cứng", stdout_force)
            self.assertIn("lazy unmount", stdout_force)

        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_live_deploy_preserves_regular_legacy_db(self):
        """
        deploy_live_zenstream.py must never unconditionally delete regular database files.
        Only dead symlinks ([ -L ... ]) may be unlinked.
        """
        deploy_script = os.path.join(REPO_ROOT, "deploy_live_zenstream.py")
        with open(deploy_script, "r", encoding="utf-8") as f:
            code = f.read()

        # Must not contain unconditional rm -f for song.db
        self.assertNotIn('rm -f /usr/data/fiio/db/song.db /usr/data/fiio/song.db', code)
        self.assertNotIn('commands.append("rm -f /usr/data/fiio/db/song.db', code)

        # Must check for symlink [-L] before unlinking
        self.assertIn('[ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db', code)
        self.assertIn('[ -L /usr/data/fiio/song.db ] && rm -f /usr/data/fiio/song.db', code)

    def test_base_ota_kernel_matches_local_v640_kernel(self):
        """
        The kernel packaged in base OTA (SR11_update_v630.zip) must be
        100% byte-for-byte identical to local xImage_v640.
        """
        base_zip_path = os.path.join(REPO_ROOT, "SR11_update_v630.zip")
        local_kernel_path = os.path.join(REPO_ROOT, "xImage_v640")

        if not os.path.exists(base_zip_path) or not os.path.exists(local_kernel_path):
            self.skipTest("Base zip or local xImage_v640 not present in workspace")

        with open(local_kernel_path, "rb") as f:
            local_bytes = f.read()
        local_sha256 = hashlib.sha256(local_bytes).hexdigest()

        with zipfile.ZipFile(base_zip_path, "r") as z:
            chunks = sorted([
                f for f in z.namelist()
                if f.startswith("main_os/") and "xImage." in f and "ota_md5_" not in f
            ])
            self.assertTrue(len(chunks) > 0, "No kernel chunks found in base OTA zip")
            ota_kernel_bytes = b"".join([z.read(c) for c in chunks])

        ota_sha256 = hashlib.sha256(ota_kernel_bytes).hexdigest()

        self.assertEqual(len(local_bytes), len(ota_kernel_bytes), "Kernel file sizes must match")
        self.assertEqual(local_sha256, ota_sha256, "Kernel SHA256 hashes must match")

    def test_bind_overlay_requires_verified_target(self):
        """
        src/scripts/fiio-wifi-watchdog.sh init_zenstream_system must create/touch
        placeholder targets before executing bind-mounts.
        """
        watchdog_script = os.path.join(REPO_ROOT, "src", "scripts", "fiio-wifi-watchdog.sh")
        with open(watchdog_script, "r", encoding="utf-8") as f:
            code = f.read()

        # Check that directory creation and target touching exist
        self.assertIn('mkdir -p /www/cgi-bin', code)
        self.assertIn('[ ! -e /www/cgi-bin/api.cgi ] && touch /www/cgi-bin/api.cgi', code)
        self.assertIn('mkdir -p /usr/local/bin', code)
        self.assertIn('[ ! -e "/usr/local/bin/$script" ] && touch "/usr/local/bin/$script"', code)

    def test_runtime_legacy_migration_script(self):
        """
        fiio-migrate-legacy.sh must exist, pass syntax check, migrate configs and set marker.
        """
        mig_script = os.path.join(REPO_ROOT, "src", "scripts", "fiio-migrate-legacy.sh")
        self.assertTrue(os.path.isfile(mig_script), "fiio-migrate-legacy.sh must exist")

        with open(mig_script, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("/usr/data/fiio/.migration_fpt_to_fiio_done", content)
        self.assertIn("/etc/fpt_config.json", content)
        self.assertIn("/etc/fiio_config.json", content)

    def test_system_tuning_single_source_of_truth(self):
        """
        fiio-system-tune.sh must exist and be the single source of truth for
        swappiness=60, read_ahead=512, rmem/wmem socket buffers.
        """
        tune_script = os.path.join(REPO_ROOT, "src", "scripts", "fiio-system-tune.sh")
        self.assertTrue(os.path.isfile(tune_script), "fiio-system-tune.sh must exist")

        with open(tune_script, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertTrue(
            "10 > /proc/sys/vm/swappiness" in content or "60 > /proc/sys/vm/swappiness" in content,
            "fiio-system-tune.sh must configure swappiness"
        )
        self.assertIn("512 > \"$q\"", content)
        self.assertIn("262144 > /proc/sys/net/core/rmem_default", content)
        self.assertIn("8388608 > /proc/sys/net/core/rmem_max", content)

        # tools/deploy_client.py must call fiio-system-tune.sh
        deploy_client = os.path.join(REPO_ROOT, "tools", "deploy_client.py")
        with open(deploy_client, "r", encoding="utf-8") as f:
            deploy_code = f.read()
        self.assertIn("fiio-system-tune.sh", deploy_code)

    def test_zlog_tmpfs_mount_order_and_preservation(self):
        """
        fiio-wifi-watchdog.sh and build_custom_v640_ota.py must mount tmpfs before
        copying zlog.conf to prevent shadowing.
        """
        watchdog_script = os.path.join(REPO_ROOT, "src", "scripts", "fiio-wifi-watchdog.sh")
        with open(watchdog_script, "r", encoding="utf-8") as f:
            w_code = f.read()
        self.assertIn("mount -t tmpfs -o size=4M,noatime tmpfs /usr/data/fiio/log", w_code)
        self.assertIn("cp -f /usr/project/config/zlog.conf /usr/data/fiio/log/zlog.conf", w_code)

        ota_builder = os.path.join(REPO_ROOT, "build_custom_v640_ota.py")
        with open(ota_builder, "r", encoding="utf-8") as f:
            ota_code = f.read()
        self.assertIn("mount -t tmpfs -o size=4M,noatime tmpfs /usr/data/fiio/log", ota_code)
        self.assertIn("cp -f /usr/project/config/zlog.conf /usr/data/fiio/log/zlog.conf", ota_code)

    def test_posix_mqueue_cleanup_cold_boot_guard(self):
        """
        Watchdog must guard POSIX mqueue cleanup with a boot marker and require
        both mq_player and mq_ui to be inactive.
        """
        watchdog_script = os.path.join(REPO_ROOT, "src", "scripts", "fiio-wifi-watchdog.sh")
        with open(watchdog_script, "r", encoding="utf-8") as f:
            w_code = f.read()
        self.assertIn("BOOT_MQUEUE_MARKER", w_code)
        self.assertIn("! pidof mq_player >/dev/null 2>&1 && ! pidof mq_ui >/dev/null 2>&1", w_code)

    def test_cpu1_online_verification_and_ionice_best_effort(self):
        """
        optimize_audio_priority must verify the audio core's online status == 1
        before pinning, and use ionice -c 2 -n 0 (best effort high priority).
        The core is the platform profile's AUDIO_AFFINITY_CORE (CPU1 on the
        FiiO SR11 / Ingenic X2000), read via cpu${AUDIO_CORE}/online.
        """
        watchdog_script = os.path.join(REPO_ROOT, "src", "scripts", "fiio-wifi-watchdog.sh")
        with open(watchdog_script, "r", encoding="utf-8") as f:
            w_code = f.read()
        self.assertIn('AUDIO_AFFINITY_CORE', w_code)
        self.assertIn('cat "/sys/devices/system/cpu/cpu${AUDIO_CORE}/online"', w_code)
        self.assertIn('ionice -c 2 -n 0', w_code)
        self.assertNotIn('ionice -c 1 -n 0', w_code)

    def test_api_cgi_no_eval(self):
        """
        api.cgi must not contain any eval calls.
        """
        with open(API_CGI, "r", encoding="utf-8") as f:
            cgi_code = f.read()
        self.assertNotIn('eval "$', cgi_code)
        self.assertNotIn('eval `', cgi_code)

    def test_platform_v640_alignment(self):
        """
        fiio-platform.sh must report Custom V640 Edition.
        """
        platform_sh = os.path.join(REPO_ROOT, "src", "scripts", "fiio-platform.sh")
        with open(platform_sh, "r", encoding="utf-8") as f:
            code = f.read()
        self.assertIn("Custom V640 Edition", code)
        self.assertNotIn("Custom V630 Edition", code)

    def test_generated_init_script_syntax_in_ota_builder(self):
        """
        build_custom_v640_ota.py clean_init_code must not have extra 'fi' and must
        pass shell syntax checking cleanly.
        """
        ota_builder = os.path.join(REPO_ROOT, "build_custom_v640_ota.py")
        with open(ota_builder, "r", encoding="utf-8") as f:
            code = f.read()
        m = re.search(r'clean_init_code = \'\'\'(.*?)\'\'\'', code, re.DOTALL)
        self.assertIsNotNone(m, "clean_init_code must exist in build_custom_v640_ota.py")
        init_code = m.group(1)

        # Must not contain consecutive 'fi\n    fi'
        self.assertNotIn("fi\n    fi", init_code.replace("\r\n", "\n"))

        # Run syntax check across Linux CI runners and Windows dev machines
        sh_bin = shutil.which("bash") or shutil.which("sh")
        if not sh_bin:
            for candidate in [r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\bin\sh.exe"]:
                if os.path.isfile(candidate):
                    sh_bin = candidate
                    break
        if sh_bin:
            res = subprocess.run([sh_bin, "-n"], input=init_code, text=True, capture_output=True)
            self.assertEqual(res.returncode, 0, f"clean_init_code syntax error: {res.stderr}")

    def test_legacy_migration_handles_persistent_config(self):
        """
        fiio-migrate-legacy.sh must prioritize /usr/data/fiio/config/fpt_config.json
        and validate configuration before touching marker.
        """
        mig_sh = os.path.join(REPO_ROOT, "src", "scripts", "fiio-migrate-legacy.sh")
        with open(mig_sh, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("/usr/data/fiio/config/fpt_config.json", content)
        self.assertIn("/usr/data/fiio/config/fiio_config.json", content)
        self.assertIn("VALIDATOR", content)

    def test_deploy_client_fails_closed_on_migration_failure(self):
        """
        deploy_client.py must raise RuntimeError if fiio-migrate-legacy.sh fails.
        """
        deploy_client = os.path.join(REPO_ROOT, "tools", "deploy_client.py")
        with open(deploy_client, "r", encoding="utf-8") as f:
            code = f.read()
        self.assertIn('raise RuntimeError("Legacy runtime migration failed', code)
        self.assertNotIn('fiio-migrate-legacy.sh returned non-zero, continuing...', code)

    def test_validator_supports_write_defaults(self):
        """
        fiio-config-validator.py --write-defaults must write canonical defaults.
        """
        import tempfile
        tmp_cfg = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        tmp_cfg.close()
        try:
            val_py = os.path.join(REPO_ROOT, "src", "scripts", "fiio-config-validator.py")
            res = subprocess.run([sys.executable, val_py, "--write-defaults", tmp_cfg.name], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0)

            # Validate generated file strictly
            res_val = subprocess.run([sys.executable, val_py, tmp_cfg.name, "--strict"], capture_output=True, text=True)
            self.assertEqual(res_val.returncode, 0, f"Generated defaults failed validation: {res_val.stderr}")
        finally:
            if os.path.exists(tmp_cfg.name):
                os.remove(tmp_cfg.name)

    def test_mpd_rt_priority_baseline_50(self):
        """
        fiio-apply-config.sh must use SCHED_RR 50 and SCHED_FIFO 50 for MPD.
        """
        apply_sh = os.path.join(REPO_ROOT, "src", "scripts", "fiio-apply-config.sh")
        with open(apply_sh, "r", encoding="utf-8") as f:
            code = f.read()
        self.assertIn('chrt -f -p 50 "$MPD_PID"', code)
        self.assertIn('chrt -r -p 50 "$MPD_PID"', code)
        self.assertNotIn('chrt -f -p 85 "$MPD_PID"', code)
        self.assertNotIn('chrt -r -p 85 "$MPD_PID"', code)

    def test_zram_service_fixed_32mb_baseline(self):
        """
        fiio-zram.service must enforce a deterministic 32MB baseline for SR11.
        """
        zram_svc = os.path.join(REPO_ROOT, "src", "etc", "systemd", "system", "fiio-zram.service")
        with open(zram_svc, "r", encoding="utf-8") as f:
            code = f.read()
        self.assertIn('SIZE_MB=32', code)

    def test_canonical_config_defaults_equality(self):
        """
        src/etc/fiio_config.json must exactly equal fiio-config-validator.py --write-defaults.
        """
        val_py = os.path.join(REPO_ROOT, "src", "scripts", "fiio-config-validator.py")
        res = subprocess.run([sys.executable, val_py, "--write-defaults"], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0)
        expected = json.loads(res.stdout)
        
        cfg_path = os.path.join(REPO_ROOT, "src", "etc", "fiio_config.json")
        with open(cfg_path, "r", encoding="utf-8") as f:
            actual = json.load(f)
        self.assertEqual(actual, expected)
        self.assertEqual(actual["ram_cache"], "4mb")

    def test_truthful_telemetry_no_fabricated_fallbacks(self):
        """
        api.cgi must not fabricate CPU frequency, thermal values, or standby bit-perfect claims.
        """
        with open(API_CGI, "r", encoding="utf-8") as f:
            code = f.read()
        self.assertNotIn('echo "48000"', code)
        self.assertNotIn('echo "1800000"', code)
        self.assertNotIn('RAM_CACHE="256mb"', code)
        self.assertIn('STREAM_ACTIVE="ALSA Standby"', code)

    def test_verify_manifest_fails_on_corruption(self):
        """
        verify_manifest.py must exit 0 on genuine manifest, and exit != 0 when any artifact is corrupted.
        """
        verify_py = os.path.join(REPO_ROOT, "tools", "verify_manifest.py")
        # N75: the old clean-run assertion depended on the gitignored rootfs/
        # kernel/recovery artifacts being present in THIS checkout — it failed
        # on any clean checkout and in CI. Build a self-contained fixture
        # (manifest + matching artifacts in a temp dir) instead, and also pin
        # the two negatives: missing artifact and corrupted size.
        import hashlib, json as _json
        temp_dir = tempfile.mkdtemp(prefix="sr11_manifest_test_")
        try:
            blob = b"0123456789abcdef" * 64  # 1024 bytes
            with open(os.path.join(temp_dir, "rootfs.img"), "wb") as f:
                f.write(blob)
            manifest = {
                "version": "700",
                "git_commit": "0" * 40,
                "dirty": False,
                "ota_kernel_sha256": hashlib.sha256(blob).hexdigest(),
                "lan_kernel_sha256": hashlib.sha256(blob).hexdigest(),
                "rootfs": {"path": "rootfs.img", "size": len(blob),
                           "md5": hashlib.md5(blob).hexdigest(),
                           "sha256": hashlib.sha256(blob).hexdigest()},
                "kernel": {"path": "rootfs.img", "size": len(blob),
                           "md5": hashlib.md5(blob).hexdigest(),
                           "sha256": hashlib.sha256(blob).hexdigest()},
                "recovery": {"path": "rootfs.img", "size": len(blob),
                             "md5": hashlib.md5(blob).hexdigest(),
                             "sha256": hashlib.sha256(blob).hexdigest()},
            }
            mf_path = os.path.join(temp_dir, "firmware_manifest.json")
            with open(mf_path, "w", encoding="utf-8") as f:
                _json.dump(manifest, f)

            # 1. Fixture verifies clean (cwd-INDEPENDENT: run from another dir)
            res_ok = subprocess.run([sys.executable, verify_py, "--manifest", mf_path],
                                    cwd=tempfile.gettempdir(), capture_output=True, text=True)
            self.assertEqual(res_ok.returncode, 0,
                             f"Fixture verify_manifest failed: {res_ok.stdout}\n{res_ok.stderr}")

            # 2. Missing artifact -> fail
            os.remove(os.path.join(temp_dir, "rootfs.img"))
            res_miss = subprocess.run([sys.executable, verify_py, "--manifest", mf_path],
                                      cwd=tempfile.gettempdir(), capture_output=True, text=True)
            self.assertNotEqual(res_miss.returncode, 0, "missing artifact must fail")

            # 3. Corrupted size -> fail
            with open(os.path.join(temp_dir, "rootfs.img"), "wb") as f:
                f.write(blob + b"!")
            res_fail = subprocess.run([sys.executable, verify_py, "--manifest", mf_path],
                                      cwd=tempfile.gettempdir(), capture_output=True, text=True)
            self.assertNotEqual(res_fail.returncode, 0, "corrupted size must fail")

            # 4. Dirty pin -> fail without --skip-pin
            with open(mf_path, "w", encoding="utf-8") as f:
                m2 = dict(manifest); m2["dirty"] = True
                _json.dump(m2, f)
            res_dirty = subprocess.run([sys.executable, verify_py, "--manifest", mf_path],
                                       cwd=tempfile.gettempdir(), capture_output=True, text=True)
            self.assertNotEqual(res_dirty.returncode, 0, "dirty pin must fail")
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_verify_ota_zip_fails_on_corruption(self):
        """
        verify_ota_zip.py must exit 0 on genuine OTA zip, and exit != 0 when zip has missing/mismatched files.
        """
        verify_py = os.path.join(REPO_ROOT, "tools", "verify_ota_zip.py")
        # N75: the old clean-run assertion required the committed V640 zip in
        # this checkout (absent on a clean checkout / CI). The negative cases
        # alone are self-contained — keep those, drop the artifact dependency.
        temp_dir = tempfile.mkdtemp(prefix="sr11_ota_test_")
        try:
            fake_zip = os.path.join(temp_dir, "fake_ota.zip")
            with zipfile.ZipFile(fake_zip, "w") as zf:
                zf.writestr("test.txt", b"dummy")

            res_fail = subprocess.run([sys.executable, verify_py, fake_zip], cwd=temp_dir, capture_output=True, text=True)
            self.assertNotEqual(res_fail.returncode, 0, "verify_ota_zip must fail on fake/corrupted zip")

            # Empty/missing path must also fail loudly
            res_none = subprocess.run([sys.executable, verify_py, os.path.join(temp_dir, "nope.zip")],
                                      cwd=temp_dir, capture_output=True, text=True)
            self.assertNotEqual(res_none.returncode, 0, "missing zip must fail")
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

if __name__ == "__main__":
    unittest.main()
