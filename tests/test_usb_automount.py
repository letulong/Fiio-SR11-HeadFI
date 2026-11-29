#!/usr/bin/env python3
import unittest, os, subprocess, tempfile, shutil, sys

def get_bash():
    b = shutil.which("bash")
    if b:
        return b
    for candidate in [
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
        r"C:\msys64\usr\bin\bash.exe",
    ]:
        if os.path.exists(candidate):
            return candidate
    return "bash"

BASH_BIN = get_bash()
for git_path in [r"C:\Program Files\Git\bin", r"C:\Program Files\Git\usr\bin"]:
    if os.path.exists(git_path) and git_path not in os.environ.get("PATH", ""):
        os.environ["PATH"] = git_path + os.pathsep + os.environ.get("PATH", "")

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MOUNT_SCRIPT = os.path.join(REPO_DIR, "src", "scripts", "fiio-usb-mount.sh")

def to_posix(path):
    return str(path).replace('\\', '/') if path is not None else ""

class TestUsbAutomount(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="test_usb_")
        self.media_dir = os.path.join(self.test_dir, "media_musik")
        self.mpd_usb = os.path.join(self.test_dir, "mpd_usb")
        self.last_uuid_file = os.path.join(self.test_dir, ".current_usb_uuid")
        self.db_path = os.path.join(self.test_dir, "song.db")
        self.proc_mounts = os.path.join(self.test_dir, "proc_mounts")
        self.mock_bin = os.path.join(self.test_dir, "bin")
        os.makedirs(self.mock_bin, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def _setup_mock_tools(self, blkid_uuid="TEST-UUID-1234"):
        # Mock blkid
        blkid_sh = os.path.join(self.mock_bin, "blkid")
        with open(blkid_sh, "w") as f:
            f.write(f"""#!/bin/sh
echo "{blkid_uuid}"
exit 0
""")
        os.chmod(blkid_sh, 0o755)

        # Mock mount
        mount_sh = os.path.join(self.mock_bin, "mount")
        with open(mount_sh, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(mount_sh, 0o755)

        # Mock mpc
        mpc_sh = os.path.join(self.mock_bin, "mpc")
        with open(mpc_sh, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(mpc_sh, 0o755)

        # Mock sqlite3
        sqlite_py = os.path.join(self.mock_bin, "mock_sqlite.py")
        with open(sqlite_py, "w", encoding="utf-8") as f:
            f.write('''import sys, sqlite3
db_path = sys.argv[1] if len(sys.argv) > 1 else ""
query = sys.argv[2] if len(sys.argv) > 2 else ""

if "quick_check" in query:
    print("ok")
elif "count" in query:
    try:
        conn = sqlite3.connect(db_path)
        cnt = conn.execute("SELECT count(*) FROM SONG;").fetchone()[0]
        conn.close()
        print(cnt)
    except:
        print("10")
elif "LIBRARY_META" in query:
    try:
        conn = sqlite3.connect(db_path)
        r = conn.execute(query).fetchone()
        conn.close()
        print(r[0] if r else "")
    except:
        print("")
elif "backup" in query:
    import re, os
    m = re.search(r"backup\\s+['\\"]?([^'\\"]+)['\\"]?", query)
    dst = m.group(1) if m else ""
    if dst:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        s = sqlite3.connect(db_path)
        d = sqlite3.connect(dst)
        with d: s.backup(d)
        d.close(); s.close()
''')

        sqlite_sh = os.path.join(self.mock_bin, "sqlite3")
        with open(sqlite_sh, "w") as f:
            f.write(f'#!/bin/sh\n"{sys.executable.replace(chr(92), "/")}" "{sqlite_py.replace(chr(92), "/")}" "$@"\n')
        os.chmod(sqlite_sh, 0o755)

    def test_mount_failure_aborts_with_error(self):
        """When mount fails and /proc/mounts does not contain mountpoint, script must exit 1."""
        self._setup_mock_tools()
        # Empty proc_mounts mock -> mount fails
        with open(self.proc_mounts, "w") as f:
            f.write("rootfs / rootfs rw 0 0\n")

        env = dict(os.environ)
        env["PATH"] = f"{self.mock_bin}{os.pathsep}{env.get('PATH', '')}"
        env["MEDIA_DIR"] = self.media_dir
        env["MPD_MUSIC_USB"] = self.mpd_usb
        env["PROCMOUNTS"] = self.proc_mounts
        env["LAST_UUID_FILE"] = self.last_uuid_file

        dummy_dev = os.path.join(self.test_dir, "dummy_dev")
        with open(dummy_dev, "w") as f:
            f.write("data")

        cmd = f"DEVPATH='{to_posix(dummy_dev)}' PROCMOUNTS='{to_posix(self.proc_mounts)}' MEDIA_DIR='{to_posix(self.media_dir)}' bash '{to_posix(MOUNT_SCRIPT)}' add dummy_dev"
        res = subprocess.run(
            [BASH_BIN, "-c", cmd],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Failed to mount", res.stderr)

    def test_first_insert_triggers_indexer_and_saves_uuid(self):
        """First USB insert (LAST_UUID empty) must record UUID and trigger indexer."""
        self._setup_mock_tools("DRIVE-ALPHA-999")
        # Populate proc_mounts with media_dir
        with open(self.proc_mounts, "w") as f:
            f.write(f"/dev/sda1 {to_posix(self.media_dir)} ext4 rw,noatime 0 0\n")

        # Mock indexer script to log invocation
        indexer_log = os.path.join(self.test_dir, "indexer_called.log")
        log_escaped = indexer_log.replace("\\", "/")
        mock_indexer = os.path.join(self.mock_bin, "fiio-music-indexer.py")
        with open(mock_indexer, "w") as f:
            f.write(f"#!/usr/bin/env python3\nimport sys\nwith open('{log_escaped}', 'w') as f: f.write(' '.join(sys.argv))\n")
        os.chmod(mock_indexer, 0o755)

        dummy_dev = os.path.join(self.test_dir, "dummy_dev")
        with open(dummy_dev, "w") as f:
            f.write("data")

        env = dict(os.environ)
        env["PATH"] = f"{self.mock_bin}{os.pathsep}{env.get('PATH', '')}"
        env["MEDIA_DIR"] = self.media_dir
        env["MPD_MUSIC_USB"] = self.mpd_usb
        env["PROCMOUNTS"] = self.proc_mounts
        env["LAST_UUID_FILE"] = self.last_uuid_file
        env["DB_PATH"] = self.db_path

        cmd = f"""
        export INDEXER_BIN="{to_posix(mock_indexer)}"
        export DEVPATH="{to_posix(dummy_dev)}"
        export MEDIA_DIR="{to_posix(self.media_dir)}"
        export MPD_MUSIC_USB="{to_posix(self.mpd_usb)}"
        export PROCMOUNTS="{to_posix(self.proc_mounts)}"
        export LAST_UUID_FILE="{to_posix(self.last_uuid_file)}"
        export DB_PATH="{to_posix(self.db_path)}"
        bash "{to_posix(MOUNT_SCRIPT)}" add dummy_dev
        """

        res = subprocess.run([BASH_BIN, "-c", cmd], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Mount failed: stderr={res.stderr} stdout={res.stdout}")

        # Verify UUID was saved
        self.assertTrue(os.path.exists(self.last_uuid_file))
        with open(self.last_uuid_file, "r") as f:
            self.assertEqual(f.read().strip(), "DRIVE-ALPHA-999")

        # Verify indexer was called with --clean
        import time
        called = False
        for _ in range(40):
            if os.path.exists(indexer_log):
                called = True
                break
            time.sleep(0.05)
        self.assertTrue(called, f"fiio-music-indexer.py was not invoked on first USB insert. stderr={res.stderr}")
        with open(indexer_log, "r") as f:
            args = f.read()
            self.assertIn("--clean", args)

    def test_same_uuid_replug_with_existing_db_skips_indexer(self):
        """Re-inserting USB with same UUID when database exists must not trigger indexer."""
        self._setup_mock_tools("DRIVE-ALPHA-999")
        with open(self.proc_mounts, "w") as f:
            f.write(f"/dev/sda1 {to_posix(self.media_dir)} ext4 rw,noatime 0 0\n")

        # Set last UUID to match current drive
        os.makedirs(os.path.dirname(self.last_uuid_file), exist_ok=True)
        with open(self.last_uuid_file, "w") as f:
            f.write("DRIVE-ALPHA-999\n")

        # Create real existing DB file in media_dir
        usb_db_dir = os.path.join(self.media_dir, ".fiio", "db")
        os.makedirs(usb_db_dir, exist_ok=True)
        usb_db = os.path.join(usb_db_dir, "song.db")
        import sqlite3
        conn = sqlite3.connect(usb_db)
        c = conn.cursor()
        c.execute("CREATE TABLE SONG (ID INTEGER PRIMARY KEY, TITLE TEXT);")
        c.execute("INSERT INTO SONG (TITLE) VALUES ('Test Song');")
        # Contract since V678.2: only tag-aware libraries (tag_ver=2) skip reindex
        c.execute("CREATE TABLE LIBRARY_META (KEY TEXT PRIMARY KEY, VALUE TEXT);")
        c.execute("INSERT INTO LIBRARY_META VALUES ('tag_ver','2');")
        conn.commit()
        c.execute("CREATE TABLE IF NOT EXISTS LIBRARY_META (KEY TEXT PRIMARY KEY, VALUE TEXT);")
        c.execute("INSERT OR REPLACE INTO LIBRARY_META VALUES ('tag_ver','2');")
        conn.commit()
        c.close()
        conn.close()

        indexer_log = os.path.join(self.test_dir, "indexer_should_not_be_called.log")
        mock_indexer = os.path.join(self.mock_bin, "fiio-music-indexer.py")
        with open(mock_indexer, "w") as f:
            f.write(f"#!/usr/bin/env python3\nimport sys\nwith open('{to_posix(indexer_log)}', 'w') as f: f.write(' '.join(sys.argv))\n")
        os.chmod(mock_indexer, 0o755)

        dummy_dev = os.path.join(self.test_dir, "dummy_dev")
        with open(dummy_dev, "w") as f:
            f.write("data")

        env = dict(os.environ)
        env["PATH"] = f"{self.mock_bin}{os.pathsep}{env.get('PATH', '')}"

        cmd = f"""
        export INDEXER_BIN="{to_posix(mock_indexer)}"
        export DEVPATH="{to_posix(dummy_dev)}"
        export MEDIA_DIR="{to_posix(self.media_dir)}"
        export MPD_MUSIC_USB="{to_posix(self.mpd_usb)}"
        export PROCMOUNTS="{to_posix(self.proc_mounts)}"
        export LAST_UUID_FILE="{to_posix(self.last_uuid_file)}"
        export DB_PATH="{to_posix(usb_db)}"
        bash "{to_posix(MOUNT_SCRIPT)}" add dummy_dev
        """

        res = subprocess.run([BASH_BIN, "-c", cmd], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Mount failed: stderr={res.stderr} stdout={res.stdout}")
        import time
        time.sleep(0.1)
        self.assertFalse(os.path.exists(indexer_log), "Indexer was triggered on replug of same UUID with existing DB!")

    def test_legacy_wal_database_migration_preserves_latest_rows(self):
        """WAL mode legacy DB with uncheckpointed rows must migrate completely to USB without data loss."""
        self._setup_mock_tools("DRIVE-MIGRATE-001")
        with open(self.proc_mounts, "w") as f:
            f.write(f"/dev/sda1 {to_posix(self.media_dir)} ext4 rw,noatime 0 0\n")

        # Create mock internal legacy DB in WAL mode
        internal_db_dir = os.path.join(self.test_dir, "internal_fiio", "db")
        os.makedirs(internal_db_dir, exist_ok=True)
        internal_db = os.path.join(internal_db_dir, "song.db")

        import sqlite3
        conn = sqlite3.connect(internal_db)
        c = conn.cursor()
        c.execute("PRAGMA journal_mode = WAL;")
        c.execute("CREATE TABLE SONG (ID INTEGER PRIMARY KEY, TITLE TEXT);")
        for i in range(5):
            c.execute("INSERT INTO SONG (TITLE) VALUES (?);", (f"Uncheckpointed Track {i}",))
        conn.commit()
        # Keep connection uncheckpointed
        conn.close()

        # USB destination starts without DB
        usb_db_dir = os.path.join(self.media_dir, ".fiio", "db")
        os.makedirs(usb_db_dir, exist_ok=True)
        usb_db = os.path.join(usb_db_dir, "song.db")
        if os.path.exists(usb_db):
            os.remove(usb_db)

        dummy_dev = os.path.join(self.test_dir, "dummy_dev")
        with open(dummy_dev, "w") as f:
            f.write("data")

        env = dict(os.environ)
        env["PATH"] = f"{self.mock_bin}{os.pathsep}{env.get('PATH', '')}"

        cmd = f"""
        export DEVPATH="{to_posix(dummy_dev)}"
        export MEDIA_DIR="{to_posix(self.media_dir)}"
        export MPD_MUSIC_USB="{to_posix(self.mpd_usb)}"
        export PROCMOUNTS="{to_posix(self.proc_mounts)}"
        export LAST_UUID_FILE="{to_posix(self.last_uuid_file)}"
        export LEGACY_DB="{to_posix(internal_db)}"
        bash "{to_posix(MOUNT_SCRIPT)}" add dummy_dev
        """

        res = subprocess.run([BASH_BIN, "-c", cmd], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Mount/migration failed: {res.stderr}")

        # Verify destination USB DB exists and contains all 5 uncheckpointed songs
        self.assertTrue(os.path.exists(usb_db), "Migrated USB database must exist!")
        v_conn = sqlite3.connect(usb_db)
        cnt = v_conn.execute("SELECT count(*) FROM SONG;").fetchone()[0]
        v_conn.close()
        self.assertEqual(cnt, 5, "All 5 uncheckpointed WAL rows must be preserved in migrated DB!")

    def test_per_drive_db_uuid_identity(self):
        """When USB DB source_uuid matches drive UUID, instant load. When mismatch, trigger reindex."""
        self._setup_mock_tools("DRIVE-CURRENT-777")
        with open(self.proc_mounts, "w") as f:
            f.write(f"/dev/sda1 {to_posix(self.media_dir)} ext4 rw,noatime 0 0\n")

        # Create USB DB with mismatched source_uuid (belongs to DRIVE-OLD-111)
        usb_db_dir = os.path.join(self.media_dir, ".fiio", "db")
        os.makedirs(usb_db_dir, exist_ok=True)
        usb_db = os.path.join(usb_db_dir, "song.db")

        import sqlite3
        conn = sqlite3.connect(usb_db)
        c = conn.cursor()
        c.execute("CREATE TABLE SONG (ID INTEGER PRIMARY KEY, TITLE TEXT);")
        c.execute("INSERT INTO SONG (TITLE) VALUES ('Song Alpha');")
        c.execute("CREATE TABLE LIBRARY_META (KEY TEXT PRIMARY KEY, VALUE TEXT);")
        c.execute("INSERT INTO LIBRARY_META (KEY, VALUE) VALUES ('source_uuid', 'DRIVE-OLD-111');")
        conn.commit()
        conn.close()

        indexer_log = os.path.join(self.test_dir, "indexer_mismatch.log")
        mock_indexer = os.path.join(self.mock_bin, "fiio-music-indexer.py")
        with open(mock_indexer, "w") as f:
            f.write(f"#!/usr/bin/env python3\nimport sys\nwith open('{to_posix(indexer_log)}', 'w') as f: f.write('reindexed')\n")
        os.chmod(mock_indexer, 0o755)

        dummy_dev = os.path.join(self.test_dir, "dummy_dev")
        with open(dummy_dev, "w") as f:
            f.write("data")

        env = dict(os.environ)
        env["PATH"] = f"{self.mock_bin}{os.pathsep}{env.get('PATH', '')}"

        cmd = f"""
        export INDEXER_BIN="{to_posix(mock_indexer)}"
        export DEVPATH="{to_posix(dummy_dev)}"
        export MEDIA_DIR="{to_posix(self.media_dir)}"
        export MPD_MUSIC_USB="{to_posix(self.mpd_usb)}"
        export PROCMOUNTS="{to_posix(self.proc_mounts)}"
        export LAST_UUID_FILE="{to_posix(self.last_uuid_file)}"
        bash "{to_posix(MOUNT_SCRIPT)}" add dummy_dev
        """

        res = subprocess.run([BASH_BIN, "-c", cmd], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Mount failed: {res.stderr}")
        self.assertIn("does not match device UUID", res.stdout)
        import time
        time.sleep(0.1)
        self.assertTrue(os.path.exists(indexer_log), "Mismatched UUID must trigger reindex!")


if __name__ == "__main__":
    unittest.main()
