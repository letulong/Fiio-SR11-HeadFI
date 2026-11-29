#!/usr/bin/env python3
"""Full pack_ota -> verify_ota_zip round trip (N76) on a TINY synthetic rootfs.

Uses the real mksquashfs + the real stock base zip (for kernel/recovery
sections) when available; SKIPS cleanly in CI without them. Asserts the
packed zip passes the N74 external-anchor verifier end to end.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PACK = REPO_ROOT / "tools" / "pack_ota.py"
VERIFY = REPO_ROOT / "tools" / "verify_ota_zip.py"
MKSQ = REPO_ROOT / "tools" / "mksquashfs"
UNSQ = REPO_ROOT / "tools" / "unsquashfs"
BASE_ZIPS = sorted(REPO_ROOT.parent.glob("SR11_update_*.zip")) + sorted(REPO_ROOT.glob("SR11_update_*.zip"))


class TestPackOtaRoundTrip(unittest.TestCase):
    def setUp(self):
        if not MKSQ.is_file():
            self.skipTest(f"mksquashfs not present: {MKSQ}")
        if not BASE_ZIPS:
            self.skipTest("stock base zip not present in workspace")
        self.base = BASE_ZIPS[0]
        self.tmp = tempfile.mkdtemp(prefix="pack_ota_rt_")
        rootfs = Path(self.tmp) / "rootfs"
        (rootfs / "etc").mkdir(parents=True)
        (rootfs / "usr" / "bin").mkdir(parents=True)
        (rootfs / "etc" / "product_version").mkdir(parents=True)
        (rootfs / "etc" / "product_version" / "version.in").write_text("700\n")
        (rootfs / "etc" / "ota_info").write_text("ota_version=700\n")
        (rootfs / "usr" / "bin" / "hello").write_text("#!/bin/sh\necho hi\n")
        (rootfs / "etc" / "dummy.conf").write_text("key=value\n" * 100)
        # Regression seed: AppleDouble / Finder junk must be stripped before packing
        (rootfs / "etc" / "._dummy.conf").write_bytes(b"\x00\x05\x16\x07junk")
        (rootfs / ".DS_Store").write_bytes(b"Bud1junk")
        self.rootfs = str(rootfs)
        self.out = os.path.join(self.tmp, "rt_ota.zip")
        self.out2 = os.path.join(self.tmp, "rt_ota_2.zip")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pack_then_verify_round_trip(self):
        r1 = subprocess.run([sys.executable, str(PACK),
                             "--rootfs", self.rootfs,
                             "--base-zip", str(self.base),
                             "--version", "700",
                             "--output", self.out,
                             "--tools-dir", str(REPO_ROOT / "tools")],
                            capture_output=True, text=True, cwd=str(REPO_ROOT))
        self.assertEqual(r1.returncode, 0,
                         f"pack_ota failed:\n{r1.stdout[-2000:]}\n{r1.stderr[-2000:]}")
        self.assertTrue(os.path.isfile(self.out), "packed zip missing")

        r2 = subprocess.run([sys.executable, str(VERIFY), self.out],
                            capture_output=True, text=True)
        self.assertEqual(r2.returncode, 0,
                         f"verify_ota_zip failed on packed zip:\n{r2.stdout[-2000:]}\n{r2.stderr[-2000:]}")
        self.assertIn("external anchors", r2.stdout)

        # Verify no ._ or .DS_Store files leaked into packed squashfs
        if UNSQ.is_file():
            sqfs_path = os.path.join(self.tmp, "reconstructed.squashfs")
            with zipfile.ZipFile(self.out) as z:
                chunks = sorted(
                    (n for n in z.namelist() if n.startswith("main_os/ota_v700/rootfs.squashfs.")),
                    key=lambda n: int(n.rsplit(".", 2)[1]),
                )
                with open(sqfs_path, "wb") as f:
                    for c in chunks:
                        f.write(z.read(c))
            ls_res = subprocess.run([str(UNSQ), "-l", sqfs_path], capture_output=True, text=True)
            self.assertEqual(ls_res.returncode, 0, ls_res.stderr)
            leaked = [l for l in ls_res.stdout.splitlines() if "/._" in l or l.endswith(".DS_Store")]
            self.assertEqual(leaked, [], f"macOS metadata leaked into squashfs: {leaked}")

        # Verify deterministic output across back-to-back builds
        r3 = subprocess.run([sys.executable, str(PACK),
                             "--rootfs", self.rootfs,
                             "--base-zip", str(self.base),
                             "--version", "700",
                             "--output", self.out2,
                             "--tools-dir", str(REPO_ROOT / "tools")],
                            capture_output=True, text=True, cwd=str(REPO_ROOT))
        self.assertEqual(r3.returncode, 0, r3.stderr)
        h1 = hashlib.sha256(Path(self.out).read_bytes()).hexdigest()
        h2 = hashlib.sha256(Path(self.out2).read_bytes()).hexdigest()
        self.assertEqual(h1, h2, "pack_ota output must be deterministic across runs")


if __name__ == "__main__":
    unittest.main()
