#!/usr/bin/env python3
"""
FiiO SR11 OTA Firmware Packager
Automates SquashFS LZO compilation, chunk splitting with MD5 hash-chain
(the FiiO on-device format) plus SHA-256 dual-integrity sidecars,
manifest generation, and ZIP packaging for USB/OTA flashing.
"""

import os
import sys
import shutil
import hashlib
import zipfile
import argparse
import tempfile
import subprocess
from pathlib import Path

CHUNK_SIZE = 1048576  # 1 MB
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
FIXED_SQFS_EPOCH = "1700000000"

def md5_bytes(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()

def md5_file(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()

def build_squashfs(source_dir: str, out_squashfs: str, mksquashfs_bin: str):
    print(f"[BUILD] Compressing {source_dir} -> {out_squashfs} using SquashFS 4.0 (LZO)...")
    # Strip any AppleDouble / Finder metadata files before packing so they
    # never enter the device squashfs regardless of mksquashfs wildcard support.
    for root, _, files in os.walk(source_dir):
        for f in files:
            if f.startswith("._") or f == ".DS_Store":
                try:
                    os.unlink(os.path.join(root, f))
                except OSError:
                    pass
    cmd = [
        mksquashfs_bin,
        source_dir,
        out_squashfs,
        "-comp", "lzo",
        "-b", "131072",
        "-no-xattrs",
        "-all-root",
        "-repro-time", FIXED_SQFS_EPOCH,
        "-noappend"
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0 and "-repro-time" in (res.stderr or ""):
        # Fallback for older mksquashfs without -repro-time
        cmd = [c for c in cmd if c not in ("-repro-time", FIXED_SQFS_EPOCH)]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        print("[ERROR] mksquashfs failed:")
        print(res.stderr)
        sys.exit(1)
    print(f"[BUILD] SquashFS generated: {os.path.getsize(out_squashfs):,} bytes")

def process_image_chunks(image_path: str, img_name: str, out_dir: str):
    """
    Splits image into 1MB chunks and produces FiiO hash-chained files:
    - {img_name}.0000.{FULL_MD5}
    - {img_name}.0001.{MD5_OF_CHUNK_0}
    - ...
    - ota_md5_{img_name}.{FULL_MD5}
    """
    total_size = os.path.getsize(image_path)
    full_md5 = md5_file(image_path)
    full_sha256 = sha256_file(image_path)
    
    os.makedirs(out_dir, exist_ok=True)
    
    chunk_md5_list = []
    chunk_sha256_list = []
    chunk_files = []
    
    prev_md5 = full_md5
    chunk_idx = 0
    
    with open(image_path, "rb") as f:
        while True:
            chunk = f.read(CHUNK_SIZE)
            if not chunk:
                break
            
            c_md5 = md5_bytes(chunk)
            chunk_filename = f"{img_name}.{chunk_idx:04d}.{prev_md5}"
            chunk_filepath = os.path.join(out_dir, chunk_filename)
            
            with open(chunk_filepath, "wb") as cf:
                cf.write(chunk)
                
            chunk_files.append((chunk_filename, chunk_filepath))
            chunk_md5_list.append(c_md5)
            chunk_sha256_list.append(sha256_bytes(chunk))
            
            prev_md5 = c_md5
            chunk_idx += 1
            
    # Write ota_md5_{img_name}.{FULL_MD5}
    list_filename = f"ota_md5_{img_name}.{full_md5}"
    list_filepath = os.path.join(out_dir, list_filename)
    with open(list_filepath, "w", newline="\n") as lf:
        for m in chunk_md5_list:
            lf.write(m + "\n")

    # Write ota_sha256_{img_name}.{FULL_SHA256} (dual-integrity sidecar;
    # one SHA-256 per chunk, in chunk order, same layout as the MD5 list)
    sha_list_filename = f"ota_sha256_{img_name}.{full_sha256}"
    sha_list_filepath = os.path.join(out_dir, sha_list_filename)
    with open(sha_list_filepath, "w", newline="\n") as sf:
        for s in chunk_sha256_list:
            sf.write(s + "\n")

    return total_size, full_md5, chunk_files, (list_filename, list_filepath), full_sha256, (sha_list_filename, sha_list_filepath)

def main():
    parser = argparse.ArgumentParser(description="FiiO SR11 OTA Firmware Packager (Custom V630 Edition)")
    parser.add_argument("--rootfs", required=True, help="Path to rootfs.squashfs or rootfs directory")
    parser.add_argument("--base-zip", default="SR11_update_v630.zip", help="Path to base update zip for kernel/recovery (e.g. SR11_update_v630.zip)")
    parser.add_argument("--version", type=int, default=630, help="Firmware version number (e.g. 630)")
    parser.add_argument("--output", default="FiiO_SR11_ZenStream_V630_Custom_OTA.zip", help="Output OTA zip filename")
    parser.add_argument("--tools-dir", default=None, help="Directory containing mksquashfs")
    
    args = parser.parse_args()
    
    script_dir = Path(__file__).resolve().parent
    tools_dir = Path(args.tools_dir) if args.tools_dir else script_dir
    mksquashfs_bin = str(tools_dir / "mksquashfs")
    
    work_dir = Path(tempfile.mkdtemp(prefix="ota_pack_work_"))
    try:
        staging_dir = work_dir / "staging"
        staging_dir.mkdir()

        # 1. Prepare rootfs.squashfs
        rootfs_input = Path(args.rootfs)
        rootfs_squashfs = work_dir / "rootfs.squashfs"

        if rootfs_input.is_dir():
            if not os.path.exists(mksquashfs_bin):
                print(f"[ERROR] mksquashfs binary not found at {mksquashfs_bin}")
                sys.exit(1)
            build_squashfs(str(rootfs_input), str(rootfs_squashfs), mksquashfs_bin)
        elif rootfs_input.is_file():
            shutil.copy2(rootfs_input, rootfs_squashfs)
        else:
            print(f"[ERROR] Invalid --rootfs: {args.rootfs}")
            sys.exit(1)

        # 2. Extract Kernel & Recovery from Base Zip
        base_zip_path = Path(args.base_zip)
        if not base_zip_path.exists():
            # Check parent directory or alternative names (v630 / v636 / SR11_update_*.zip)
            candidates = [
                script_dir.parent.parent / args.base_zip,
                script_dir.parent / args.base_zip,
                Path("SR11_update_v630.zip"),
                Path("SR11_update_v636.zip"),
                script_dir.parent / "SR11_update_v630.zip",
                script_dir.parent / "SR11_update_v636.zip",
            ]
            candidates.extend(sorted(script_dir.parent.parent.glob("SR11_update_*.zip")))
            candidates.extend(sorted(script_dir.parent.glob("SR11_update_*.zip")))
            found_base = False
            for c in candidates:
                if c.exists():
                    base_zip_path = c
                    found_base = True
                    break
            if not found_base:
                print(f"[ERROR] Base zip not found: {args.base_zip} (checked candidates: {[str(c) for c in candidates]})")
                sys.exit(1)

        print(f"[BASE] Extracting kernel and recovery from {base_zip_path}...")
        kernel_chunks = []
        kernel_md5_file = None
        kernel_meta_block = ""
        with zipfile.ZipFile(base_zip_path, "r") as bz:
            # Extract recovery/ (skip AppleDouble / .DS_Store)
            for item in bz.namelist():
                bname = os.path.basename(item)
                if bname.startswith("._") or bname == ".DS_Store":
                    continue
                if item.startswith("recovery/"):
                    bz.extract(item, staging_dir)

            # Extract kernel chunks from base main_os
            base_main_os = [m for m in bz.namelist() if m.startswith("main_os/") and "xImage" in m]
            for item in base_main_os:
                fname = Path(item).name
                if fname.startswith("._"):
                    continue
                extracted_path = bz.extract(item, work_dir)
                if "ota_md5_xImage" in fname:
                    kernel_md5_file = extracted_path
                elif "xImage." in fname:
                    kernel_chunks.append(extracted_path)

            # Read kernel metadata from base ota_update.in
            for item in bz.namelist():
                if item.startswith("main_os/") and item.endswith("ota_update.in"):
                    content = bz.read(item).decode("utf-8")
                    kernel_lines = []
                    in_kernel = False
                    for line in content.splitlines():
                        if "img_type=kernel" in line:
                            in_kernel = True
                        if in_kernel:
                            kernel_lines.append(line)
                            if "img_md5=" in line:
                                break
                    kernel_meta_block = "\n".join(kernel_lines)
                    break

        if not kernel_chunks or not kernel_meta_block:
            print(f"[ERROR] Base zip {base_zip_path} is missing main_os kernel chunks or kernel metadata")
            sys.exit(1)

        # 3. Process rootfs chunks
        v_tag = f"ota_v{args.version}"
        main_os_dir = staging_dir / "main_os" / v_tag
        main_os_dir.mkdir(parents=True)

        print(f"[CHUNKS] Splitting rootfs into 1MB hash-chained chunks for {v_tag}...")
        r_size, r_md5, r_chunks, (r_list_name, r_list_path), r_sha256, (r_sha_list_name, r_sha_list_path) = process_image_chunks(
            str(rootfs_squashfs), "rootfs.squashfs", str(main_os_dir)
        )
        print(f"[CHUNKS] Rootfs MD5: {r_md5}, Chunks: {len(r_chunks)}")
        print(f"[CHUNKS] Rootfs SHA-256: {r_sha256}")

        # Copy kernel chunks into main_os_dir
        print(f"[KERNEL] Injecting kernel into {v_tag}...")
        for kc in sorted(kernel_chunks):
            shutil.copy2(kc, main_os_dir / Path(kc).name)
        if kernel_md5_file:
            shutil.copy2(kernel_md5_file, main_os_dir / Path(kernel_md5_file).name)

        # Create signal file ota_v{ver}.ok
        (main_os_dir / f"{v_tag}.ok").touch()

        # 4. Generate ota_update.in
        ota_update_path = main_os_dir / "ota_update.in"
        with open(ota_update_path, "w", newline="\n") as out_f:
            out_f.write(f"ota_version={args.version}\n\n")
            out_f.write(kernel_meta_block + "\n\n")
            out_f.write("img_type=rootfs\n")
            out_f.write("img_name=rootfs.squashfs\n")
            out_f.write(f"img_size={r_size}\n")
            out_f.write(f"img_md5={r_md5}\n")
        print(f"[MANIFEST] Generated {ota_update_path.name}")

        # 5. Generate ota_config.in
        ota_config_path = staging_dir / "ota_config.in"
        with open(ota_config_path, "w", newline="\n") as ocf:
            ocf.write(f"current_version={args.version}\n")
            ocf.write("recovery_version=9\n")

        # 6. Generate md5_file_info.txt
        print("[CHECKSUMS] Calculating md5_file_info.txt for all package contents...")
        all_files = []
        for root, _, files in os.walk(staging_dir):
            for f in sorted(files):
                if f.startswith("._") or f == ".DS_Store":
                    continue
                full_p = os.path.join(root, f)
                rel_p = os.path.relpath(full_p, staging_dir).replace("\\", "/")
                all_files.append((rel_p, full_p))

        md5_info_path = staging_dir / "md5_file_info.txt"
        with open(md5_info_path, "w", newline="\n") as mif:
            for rel_p, full_p in sorted(all_files):
                file_hash = md5_file(full_p)
                mif.write(f"{file_hash}  {rel_p}\n")

        # Dual integrity: SHA-256 sidecar over every staged file,
        # including md5_file_info.txt itself.
        print("[CHECKSUMS] Calculating sha256_file_info.txt (dual integrity)...")
        sha256_info_path = staging_dir / "sha256_file_info.txt"
        with open(sha256_info_path, "w", newline="\n") as sif:
            for rel_p, full_p in sorted(all_files):
                sif.write(f"{sha256_file(full_p)}  {rel_p}\n")
            sif.write(f"{sha256_file(str(md5_info_path))}  md5_file_info.txt\n")

        # 7. Package deterministic ZIP (fixed mtime, sorted entries)
        out_zip_path = Path(args.output).resolve()
        out_zip_path.parent.mkdir(parents=True, exist_ok=True)

        zip_entries = list(all_files) + [
            ("md5_file_info.txt", str(md5_info_path)),
            ("sha256_file_info.txt", str(sha256_info_path)),
        ]
        print(f"[ZIP] Creating final OTA archive at {out_zip_path}...")
        with zipfile.ZipFile(out_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for rel_p, full_p in sorted(zip_entries):
                zi = zipfile.ZipInfo(rel_p, date_time=FIXED_ZIP_TIME)
                zi.compress_type = zipfile.ZIP_DEFLATED
                st_mode = os.stat(full_p).st_mode & 0xFFFF
                zi.external_attr = st_mode << 16
                with open(full_p, "rb") as fp:
                    zf.writestr(zi, fp.read())

        zip_size_mb = os.path.getsize(out_zip_path) / (1024 * 1024)
        print("=" * 60)
        print(f"[SUCCESS] OTA Firmware Package Built Successfully!")
        print(f"  Target File:     {out_zip_path}")
        print(f"  Size:            {zip_size_mb:.2f} MB")
        print(f"  Version:         {args.version}")
        print(f"  Rootfs MD5:      {r_md5}")
        print(f"  Rootfs SHA-256:  {r_sha256}")
        print(f"  Rootfs Size:     {r_size:,} bytes ({len(r_chunks)} chunks)")
        print("=" * 60)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

if __name__ == "__main__":
    main()
