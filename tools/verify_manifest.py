#!/usr/bin/env python3
"""Verify firmware_manifest.json against the on-disk artifacts.

N75 (MUSE audit 21/11): the old version was cwd-fragile (bare
'firmware_manifest.json'), never checked the manifest's own pin fields
(version / git_commit / dirty), and could not run from any other
directory or against a different checkout. Now:

  --manifest <path>   manifest to verify (default: repo-relative)
  --root <dir>        directory the artifact paths resolve against
                      (default: the manifest's directory; artifact paths
                      are treated as relative to it)
  --skip-pin          do not fail on pin-field problems (used when
                      verifying a historical manifest snapshot)

Pin checks (skipped with --skip-pin): dirty must be false, git_commit
must be a full 40-hex sha, and both kernel sha256 entries must agree.
"""
import argparse
import hashlib
import json
import os
import re
import sys

DEFAULT_NAME = "firmware_manifest.json"
REPO_DEFAULT = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=None,
                    help="path to firmware_manifest.json (default: <repo>/firmware_manifest.json)")
    ap.add_argument("--root", default=None,
                    help="root dir that artifact paths resolve against (default: manifest dir)")
    ap.add_argument("--skip-pin", action="store_true",
                    help="do not fail on manifest pin fields (historical snapshots)")
    args = ap.parse_args()

    manifest_file = args.manifest or os.path.normpath(os.path.join(REPO_DEFAULT, DEFAULT_NAME))
    if not os.path.isfile(manifest_file):
        print(f"FATAL: {manifest_file} not found! (pass --manifest <path>)")
        sys.exit(1)
    root = args.root or os.path.dirname(os.path.abspath(manifest_file))

    with open(manifest_file, 'r', encoding='utf-8') as f:
        mf = json.load(f)

    has_error = False
    required_keys = ['rootfs', 'recovery', 'kernel']

    # Pin fields (N75): the manifest describes a build — a dirty tree or a
    # truncated commit sha makes provenance unverifiable.
    if not args.skip_pin:
        if mf.get('dirty') is not False:
            print(f"ERROR: manifest dirty flag is {mf.get('dirty')!r} (expected false)")
            has_error = True
        commit = mf.get('git_commit', '')
        if not re.fullmatch(r'[0-9a-f]{40}', str(commit)):
            print(f"ERROR: git_commit is not a full 40-hex sha: {commit!r}")
            has_error = True
        k_ota = mf.get('ota_kernel_sha256')
        k_lan = mf.get('lan_kernel_sha256')
        if k_ota and k_lan and k_ota != k_lan:
            print("ERROR: ota_kernel_sha256 != lan_kernel_sha256 (same xImage must hash identically)")
            has_error = True

    for key in required_keys:
        if key not in mf:
            print(f"ERROR: Missing section '{key}' in {manifest_file}!")
            has_error = True
            continue

        item = mf[key]
        path = item.get('path')
        if not path:
            print(f"ERROR: section '{key}' has no path!")
            has_error = True
            continue
        full = path if os.path.isabs(path) else os.path.normpath(os.path.join(root, path))
        if not os.path.isfile(full):
            print(f"ERROR: Target file '{full}' for '{key}' does not exist!")
            has_error = True
            continue

        with open(full, 'rb') as f:
            data = f.read()

        size = len(data)
        md5 = hashlib.md5(data).hexdigest()
        sha256 = hashlib.sha256(data).hexdigest()

        size_ok = (size == item.get('size'))
        md5_ok = (md5 == item.get('md5'))
        sha256_ok = (sha256 == item.get('sha256'))

        print(f"Checking {full} ({key}):")
        print(f"  Size:   {size} (manifest: {item.get('size')}) -> {'MATCH' if size_ok else 'MISMATCH!'}")
        print(f"  MD5:    {md5} (manifest: {item.get('md5')}) -> {'MATCH' if md5_ok else 'MISMATCH!'}")
        print(f"  SHA256: {sha256} (manifest: {item.get('sha256')}) -> {'MATCH' if sha256_ok else 'MISMATCH!'}")

        if not (size_ok and md5_ok and sha256_ok):
            has_error = True

    if has_error:
        print("\n[FAIL] Firmware manifest verification FAILED!")
        sys.exit(1)
    print("\n[SUCCESS] All manifest artifacts verified with 100% integrity.")
    sys.exit(0)


if __name__ == '__main__':
    main()
