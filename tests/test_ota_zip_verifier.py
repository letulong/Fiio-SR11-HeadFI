#!/usr/bin/env python3
"""Hermetic round-trip test for tools/verify_ota_zip.py (N74).

Builds a tiny OTA zip following the EXACT pack_ota format (1MB-chunk hash
chain, ota_md5_*/ota_sha256_* sidecars, ota_update.in anchors, ota_config.in,
.ok sentinel, file-info lists), then asserts:
  1. the verifier PASSES on a well-formed zip,
  2. it FAILS when one chunk byte is corrupted (self-consistent file-info
     lists are NOT enough — that was the self-referential hole),
  3. it FAILS on a second ota_v* directory,
  4. it FAILS when the required sha256 sidecar is stripped from the rootfs,
  5. it FAILS when the hash chain is broken (chunk filename carries wrong prev-md5).
No mksquashfs / base zip / device needed — runs anywhere, CI included.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
VERIFY = os.path.join(REPO_ROOT, "tools", "verify_ota_zip.py")
CHUNK = 1024 * 1024  # match pack_ota.CHUNK_SIZE semantics


def md5(b):
    return hashlib.md5(b).hexdigest()


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def build_ota_zip(path, image_bytes=None, kernel_bytes=None):
    """Emit a minimal-but-faithful pack_ota-format zip for the given images."""
    image_bytes = image_bytes or (b"\xAB" * (CHUNK + 12345))  # 2 chunks
    kernel_bytes = kernel_bytes or b"\xCD" * (64 * 1024)       # 1 chunk
    img_full_md5 = md5(image_bytes)
    img_full_sha = sha256(image_bytes)
    kern_full_md5 = md5(kernel_bytes)

    root_md5_lines, root_sha_lines, chunk_names = [], [], []

    def add_image(img_name, data, full_md5, root_md5_lines, root_sha_lines):
        # pack_ota writes chunk files AND their sidecar lists INSIDE the
        # ota_v dir (out_dir == main_os/ota_v{ver})
        prev = full_md5
        idx = 0
        lines_m, lines_s = [], []
        for off in range(0, len(data), CHUNK):
            chunk = data[off:off + CHUNK]
            fname = f"main_os/ota_v700/{img_name}.{idx:04d}.{prev}"
            chunk_names.append((fname, chunk))
            lines_m.append(md5(chunk))
            lines_s.append(sha256(chunk))
            prev = md5(chunk)
            idx += 1
        root_md5_lines.extend(lines_m)
        root_sha_lines.extend(lines_s)
        return (f"main_os/ota_v700/ota_md5_{img_name}.{full_md5}", "\n".join(lines_m) + "\n"), \
               (f"main_os/ota_v700/ota_sha256_{img_name}.{sha256(data)}",
                "\n".join(lines_s) + "\n")

    md5_side, sha_side = add_image("rootfs.squashfs", image_bytes, img_full_md5,
                                   root_md5_lines, root_sha_lines)
    kern_md5_side, _ = add_image("xImage", kernel_bytes, kern_full_md5,
                                 root_md5_lines, root_sha_lines)

    ota_update = (
        "ota_version=700\n\n"
        "img_type=kernel\nimg_name=xImage\n"
        f"img_size={len(kernel_bytes)}\nimg_md5={kern_full_md5}\n\n"
        "img_type=rootfs\nimg_name=rootfs.squashfs\n"
        f"img_size={len(image_bytes)}\nimg_md5={img_full_md5}\n"
    )
    members = {
        "main_os/ota_v700/ota_v700.ok": b"",
        "main_os/ota_v700/ota_update.in": ota_update.encode(),
        md5_side[0]: md5_side[1].encode(),
        sha_side[0]: sha_side[1].encode(),
        kern_md5_side[0]: kern_md5_side[1].encode(),
        "ota_config.in": b"current_version=700\nrecovery_version=9\n",
        "md5_file_info.txt": b"",
        "sha256_file_info.txt": b"",
    }
    for fname, data in chunk_names:
        members[fname] = data

    # file-info lists cover every member except themselves (pack_ota semantics)
    m_lines, s_lines = [], []
    for fname, data in members.items():
        if fname in ("md5_file_info.txt", "sha256_file_info.txt"):
            continue
        m_lines.append(f"{md5(data)}  {fname}")
        s_lines.append(f"{sha256(data)}  {fname}")
    members["md5_file_info.txt"] = ("\n".join(m_lines) + "\n").encode()
    members["sha256_file_info.txt"] = ("\n".join(s_lines) + "\n").encode()

    with zipfile.ZipFile(path, "w") as zf:
        for fname, data in members.items():
            zf.writestr(fname, data)
    return {"img_md5": img_full_md5, "chunk0": chunk_names[0][0]}


class TestOtaZipVerifier(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ota_verify_test_")
        cls.good = build_ota_zip(os.path.join(cls.tmp, "good.zip"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _run(self, zpath):
        return subprocess.run([sys.executable, VERIFY, zpath],
                              capture_output=True, text=True)

    def _rebuild(self, name, mutate):
        """Copy the good zip, apply mutate(dict members) -> dict, rewrite."""
        with zipfile.ZipFile(self.good_zip_path()) as zf:
            members = {n: zf.read(n) for n in zf.namelist()}
        mutate(members)
        out = os.path.join(self.tmp, name)
        with zipfile.ZipFile(out, "w") as zf:
            for n, d in members.items():
                zf.writestr(n, d)
        return out

    def good_zip_path(self):
        return os.path.join(self.tmp, "good.zip")

    def test_1_well_formed_zip_passes(self):
        res = self._run(self.good_zip_path())
        self.assertEqual(res.returncode, 0,
                         f"well-formed zip must PASS\n{res.stdout}\n{res.stderr}")
        self.assertIn("external anchors", res.stdout)

    def test_2_corrupt_chunk_fails_despite_consistent_fileinfo(self):
        def mutate(m):
            n = self.good["chunk0"]
            data = bytearray(m[n]); data[5] ^= 0xFF
            m[n] = bytes(data)  # file_info lists now intentionally stale →
            # also regenerate the file-info lists so ONLY the anchors catch it
            m_lines = [f"{md5(d)}  {fn}" for fn, d in m.items()
                       if fn not in ("md5_file_info.txt", "sha256_file_info.txt")]
            s_lines = [f"{sha256(d)}  {fn}" for fn, d in m.items()
                       if fn not in ("md5_file_info.txt", "sha256_file_info.txt")]
            m["md5_file_info.txt"] = ("\n".join(m_lines) + "\n").encode()
            m["sha256_file_info.txt"] = ("\n".join(s_lines) + "\n").encode()
        z = self._rebuild("corrupt.zip", mutate)
        res = self._run(z)
        self.assertNotEqual(res.returncode, 0,
                            "corrupt chunk must FAIL even with consistent file-info lists")
        self.assertIn("FAIL", res.stdout)

    def test_3_second_ota_v_dir_fails(self):
        def mutate(m):
            m["main_os/ota_v999/ota_v999.ok"] = b""
        res = self._run(self._rebuild("twovdirs.zip", mutate))
        self.assertNotEqual(res.returncode, 0, "two ota_v dirs must FAIL")

    def test_4_missing_required_sha_sidecar_fails(self):
        def mutate(m):
            key = next(k for k in m if k.startswith("main_os/ota_v700/ota_sha256_rootfs.squashfs."))
            del m[key]
        res = self._run(self._rebuild("nosha.zip", mutate))
        self.assertNotEqual(res.returncode, 0, "stripped rootfs sha sidecar must FAIL")

    def test_5_broken_hash_chain_fails(self):
        def mutate(m):
            # rename chunk 1 so its filename no longer carries chunk 0's md5
            names = [n for n in m if ".0001." in n and "rootfs.squashfs" in n]
            n = names[0]
            base, idx, _ = n.rsplit(".", 2)
            m[base + "." + idx + "." + "0" * 32] = m.pop(n)
        res = self._run(self._rebuild("badchain.zip", mutate))
        self.assertNotEqual(res.returncode, 0, "broken hash chain must FAIL")

    def test_6_ota_config_version_mismatch_fails(self):
        def mutate(m):
            m["ota_config.in"] = b"current_version=999\nrecovery_version=9\n"
            m_lines = [f"{md5(d)}  {fn}" for fn, d in m.items()
                       if fn not in ("md5_file_info.txt", "sha256_file_info.txt")]
            s_lines = [f"{sha256(d)}  {fn}" for fn, d in m.items()
                       if fn not in ("md5_file_info.txt", "sha256_file_info.txt")]
            m["md5_file_info.txt"] = ("\n".join(m_lines) + "\n").encode()
            m["sha256_file_info.txt"] = ("\n".join(s_lines) + "\n").encode()
        res = self._run(self._rebuild("badver.zip", mutate))
        self.assertNotEqual(res.returncode, 0, "ota_config.in current_version mismatch must FAIL")
        self.assertIn("ota_config.in current_version", res.stdout)

    def test_7_appledouble_member_in_zip_fails(self):
        def mutate(m):
            m["main_os/ota_v700/._ota_update.in"] = b"\x00\x05\x16\x07"
        res = self._run(self._rebuild("appledouble.zip", mutate))
        self.assertNotEqual(res.returncode, 0, "AppleDouble ._ member in zip must FAIL")
        self.assertIn("macOS metadata files", res.stdout)


if __name__ == "__main__":
    unittest.main()
