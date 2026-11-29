#!/usr/bin/env python3
"""Verify a packed FiiO OTA zip against EXTERNAL anchors (N74, MUSE 21/11).

The old verifier only checked zip members against the md5/sha256 file_info
lists that pack_ota generated from the very same staged files — a zip whose
content was wrong but internally consistent passed ("self-referential").
This version verifies against anchors independent of those lists, per image
section found in the zip (main_os/ota_v700 = rootfs + xImage kernel, and any
recovery/ota_v9 section):

  1. exactly ONE ota_v* dir per section prefix (+ its .ok sentinel inside)
  2. ota_config.in current_version matches the main_os ota_v directory
  3. ota_update.in img_size/img_md5 per image — the RECONSTRUCTED image
     (chunks concatenated) must match BOTH size and full MD5
  4. FiiO hash-chain naming: chunk NNNN carries in its filename the MD5 of
     chunk NNNN-1 (chunk 0000 carries the full-image MD5) — recomputed, walked
  5. ota_md5_{img}.{full_md5} per-chunk sidecar verified count+content, and
     its filename suffix must equal ota_update.in's img_md5 anchor
  6. ota_sha256_{img}.{full_sha} sidecar REQUIRED (was only a warning) and
     verified per chunk

Exit 0 = all anchors hold; exit 1 = any failure.
"""
import hashlib
import os
import re
import sys
import zipfile

CHUNK_PAT = re.compile(r"^(.+)\.(\d{4})\.([0-9a-f]{32})$")


def md5(b):
    return hashlib.md5(b).hexdigest()


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def parse_ota_update(text):
    """Parse ota_update.in into image sections: [{img_type, img_name, size, md5}]."""
    sections = []
    cur = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if k == "img_type":
            if cur:
                sections.append(cur)
            cur = {"img_type": v}
        elif k == "img_name":
            cur["img_name"] = v
        elif k == "img_size":
            cur["size"] = int(v)
        elif k == "img_md5":
            cur["md5"] = v
    if cur:
        sections.append(cur)
    return sections


def verify_image(zf, namelist, base_dir, section, errors):
    img = section.get("img_name")
    if not img:
        errors.append(f"{base_dir}: ota_update.in section without img_name")
        return

    pat = re.compile(re.escape(img) + r"\.(\d{4})\.([0-9a-f]{32})$")
    chunk_names = [n for n in namelist if n.startswith(base_dir + "/") and pat.match(n.rsplit("/", 1)[1])]
    chunk_names.sort(key=lambda n: int(CHUNK_PAT.match(n.rsplit("/", 1)[1]).group(2)))

    if not chunk_names:
        errors.append(f"{base_dir}/{img}: no chunk files found")
        return

    # MD5 sidecar (ota_md5_{img}.{full_md5}) — its filename suffix must match
    # the ota_update.in anchor (independent sources must agree).
    list_name = next((n for n in namelist
                      if n.startswith(f"{base_dir}/ota_md5_{img}.")), None)
    if not list_name:
        errors.append(f"{base_dir}: ota_md5_{img}.* sidecar missing")
        return
    anchor_md5 = section.get("md5")
    list_full_md5 = list_name.rsplit(".", 1)[1]
    if anchor_md5 and list_full_md5 != anchor_md5:
        errors.append(f"{base_dir}/{img}: sidecar full-md5 {list_full_md5} != "
                      f"ota_update.in img_md5 {anchor_md5}")
    listed_md5 = zf.read(list_name).decode("utf-8", errors="replace").split()
    if len(listed_md5) != len(chunk_names):
        errors.append(f"{base_dir}/{img}: sidecar lists {len(listed_md5)} chunk md5 "
                      f"for {len(chunk_names)} chunks")
        return

    # Walk the chain + reconstruct the image (the EXTERNAL anchor)
    buf = bytearray()
    prev = anchor_md5
    for i, name in enumerate(chunk_names):
        m = CHUNK_PAT.match(name.rsplit("/", 1)[1])
        idx = int(m.group(2))
        name_prev = m.group(3)
        if idx != i:
            errors.append(f"{base_dir}/{img}: chunk index gap — expected {i:04d}, found {idx:04d}")
            return
        data = zf.read(name)
        buf.extend(data)
        if name_prev != prev:
            errors.append(f"{base_dir}/{img}: hash-chain broken at chunk {i:04d} "
                          f"(filename carries {name_prev}, expected {prev})")
            return
        actual = md5(data)
        if actual != listed_md5[i]:
            errors.append(f"{base_dir}/{img}: chunk {i:04d} content md5 {actual} != sidecar {listed_md5[i]}")
            return
        prev = actual

    size = section.get("size")
    if size is not None and len(buf) != size:
        errors.append(f"{base_dir}/{img}: reconstructed size {len(buf)} != img_size {size}")
    if anchor_md5 and md5(buf) != anchor_md5:
        errors.append(f"{base_dir}/{img}: reconstructed md5 {md5(buf)} != img_md5 {anchor_md5}")

    # SHA-256 sidecar: REQUIRED for images WE package (rootfs in main_os —
    # pack_ota writes it); OPTIONAL for vendor-format sections (kernel xImage
    # and the whole recovery/ tree come from the stock base zip, MD5-only).
    # When present, it is verified per chunk in every case.
    sha_name = next((n for n in namelist
                     if n.startswith(f"{base_dir}/ota_sha256_{img}.")), None)
    sha_required = (base_dir.startswith("main_os/") and section.get("img_type") == "rootfs")
    if not sha_name:
        if sha_required:
            errors.append(f"{base_dir}: ota_sha256_{img}.* sidecar MISSING (required)")
            return
        print(f"  {base_dir}/{img}: sha256 sidecar absent (vendor MD5-only format) — skipped")
        return
    listed_sha = zf.read(sha_name).decode("utf-8", errors="replace").split()
    if len(listed_sha) != len(chunk_names):
        errors.append(f"{base_dir}/{img}: sha sidecar lists {len(listed_sha)} entries "
                      f"for {len(chunk_names)} chunks")
        return
    for i, name in enumerate(chunk_names):
        if sha256(zf.read(name)) != listed_sha[i]:
            errors.append(f"{base_dir}/{img}: chunk {i:04d} sha256 mismatch")
            return

    print(f"  {base_dir}/{img}: {len(chunk_names)} chunks, {len(buf):,} bytes = anchor, "
          f"md5 chain + sidecars OK")


def verify_ota(zf_path):
    if not zipfile.is_zipfile(zf_path):
        print(f"FATAL: '{zf_path}' is not a readable zip!")
        sys.exit(1)

    errors = []
    with zipfile.ZipFile(zf_path, 'r') as zf:
        namelist = set(zf.namelist())
        print(f"Total files in OTA zip: {len(namelist)}")

        # Reject stray AppleDouble / macOS metadata members in the zip
        stray_meta = sorted(n for n in namelist if os.path.basename(n).startswith("._") or os.path.basename(n) == ".DS_Store")
        if stray_meta:
            errors.append(f"macOS metadata files present in zip: {stray_meta[:5]}")

        # Every section prefix (main_os/, recovery/, ...) with exactly ONE ota_v* dir
        section_dirs = sorted({m.group(1) for n in namelist
                               for m in [re.match(r"([^/]+)/ota_v\d+/", n)] if m})
        if not section_dirs:
            errors.append("no <prefix>/ota_v*/ image directory in zip")

        main_v = None
        for prefix in section_dirs:
            vdirs = sorted({m.group(1) for n in namelist
                            for m in [re.match(re.escape(prefix) + r"/(ota_v\d+)/", n)] if m})
            print(f"  [{prefix}] ota_v dirs: {vdirs}")
            if len(vdirs) != 1:
                errors.append(f"{prefix}: expected exactly 1 ota_v dir, found {vdirs}")
                continue
            base = f"{prefix}/{vdirs[0]}"
            if f"{base}/{vdirs[0]}.ok" not in namelist:
                errors.append(f"{base}: sentinel {vdirs[0]}.ok missing")
            if prefix == "main_os":
                main_v = vdirs[0]
            upd = f"{base}/ota_update.in"
            if upd not in namelist:
                errors.append(f"{base}: ota_update.in missing")
                continue
            for section in parse_ota_update(zf.read(upd).decode("utf-8", errors="replace")):
                verify_image(zf, namelist, base, section, errors)

        # ota_config.in (zip root): current_version anchors the main_os image
        if "ota_config.in" not in namelist:
            errors.append("ota_config.in missing")
        elif main_v:
            cfg = zf.read("ota_config.in").decode("utf-8", errors="replace")
            m = re.search(r"current_version=(\d+)", cfg)
            if not m:
                errors.append("ota_config.in has no current_version")
            elif f"ota_v{m.group(1)}" != main_v:
                errors.append(f"ota_config.in current_version {m.group(1)} != {main_v}")

        # file-info lists (keep: catch stray members not covered by anchors)
        for list_file, hasher in (("md5_file_info.txt", md5), ("sha256_file_info.txt", sha256)):
            if list_file not in namelist:
                errors.append(f"{list_file} missing from OTA zip!")
                continue
            lines = [l.strip() for l in zf.read(list_file).decode("utf-8", errors="replace").splitlines() if l.strip()]
            ok = 0
            for l in lines:
                parts = l.split()
                if len(parts) != 2:
                    errors.append(f"{list_file}: malformed line '{l}'")
                    continue
                expected, fname = parts
                if fname not in namelist:
                    errors.append(f"{list_file}: '{fname}' missing from zip")
                    continue
                if hasher(zf.read(fname)) != expected:
                    errors.append(f"{list_file}: hash mismatch for '{fname}'")
                    continue
                ok += 1
            print(f"  {list_file}: {ok}/{len(lines)} entries verified")

    if errors:
        print()
        for e in errors:
            print(f"ERROR: {e}")
        print("\n[FAIL] OTA Zip verification FAILED!")
        sys.exit(1)
    print("\n[SUCCESS] OTA Zip verified against external anchors (size/md5-chain/sha256 sidecar).")
    sys.exit(0)


if __name__ == '__main__':
    target_zip = sys.argv[1] if len(sys.argv) > 1 else "FiiO_SR11_ZenStream_V640_Custom_OTA.zip"
    verify_ota(target_zip)
