#!/usr/bin/env python3
import unittest, os, sqlite3, subprocess, tempfile, shutil, threading, time, sys

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
INDEXER_SCRIPT = os.path.join(REPO_DIR, "src", "scripts", "fiio-music-indexer.py")
PYTHON_BIN = sys.executable

class TestIndexerSafety(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.db_dir = os.path.join(self.test_dir, "db")
        os.makedirs(self.db_dir, exist_ok=True)
        self.db_path = os.path.join(self.db_dir, "song.db")
        self.music_dir = os.path.join(self.test_dir, "music")
        os.makedirs(self.music_dir, exist_ok=True)
        self.status_file = os.path.join(self.test_dir, "status.json")

        # Initialize existing database with 5 songs, favorites, and recent play
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute('''
            CREATE TABLE SONG (
                ID INTEGER PRIMARY KEY AUTOINCREMENT,
                PATH TEXT UNIQUE,
                NAME TEXT,
                TITLE TEXT,
                ALBUM TEXT,
                ARTIST TEXT,
                GENRE TEXT,
                DISC TEXT,
                TRACK TEXT,
                IS_CUE INTEGER DEFAULT 0,
                IS_ISO INTEGER DEFAULT 0,
                IS_DSD INTEGER DEFAULT 0,
                OFFSET INTEGER DEFAULT 0,
                DURATION INTEGER DEFAULT 0,
                ADD_TIME INTEGER DEFAULT 0,
                SAMPLE_RATE INTEGER DEFAULT 44100,
                BIT_PER_SAMPLE INTEGER DEFAULT 16,
                CHANNELS INTEGER DEFAULT 2,
                BIT_RATE INTEGER DEFAULT 0
            );
        ''')
        c.execute("CREATE TABLE MY_LOVE (ID INTEGER PRIMARY KEY AUTOINCREMENT, PATH TEXT UNIQUE, NAME TEXT, TITLE TEXT, ALBUM TEXT, ARTIST TEXT, GENRE TEXT, DISC TEXT, TRACK TEXT, IS_CUE INTEGER, IS_ISO INTEGER, IS_DSD INTEGER, OFFSET INTEGER, DURATION INTEGER, ADD_TIME INTEGER, SAMPLE_RATE INTEGER, BIT_PER_SAMPLE INTEGER, CHANNELS INTEGER, BIT_RATE INTEGER);")
        c.execute("CREATE TABLE RECENT_PLAY (ID INTEGER PRIMARY KEY AUTOINCREMENT, SONG_ID INTEGER, PATH TEXT UNIQUE, PLAY_TIME INTEGER);")
        for i in range(1, 6):
            c.execute("INSERT INTO SONG (PATH, TITLE, ARTIST) VALUES (?, ?, ?);", (f"/media/song{i}.flac", f"Song {i}", "Artist A"))
            c.execute("INSERT INTO MY_LOVE (PATH, TITLE) VALUES (?, ?);", (f"/media/song{i}.flac", f"Song {i}"))
            c.execute("INSERT INTO RECENT_PLAY (SONG_ID, PATH, PLAY_TIME) VALUES (?, ?, ?);", (i, f"/media/song{i}.flac", 1000 + i))
        conn.commit()
        conn.close()

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_missing_music_mount_does_not_replace_existing_db(self):
        """If music mount does not exist, indexer must exit with error and preserve database."""
        non_existent_music = os.path.join(self.test_dir, "unmounted_usb")
        env = dict(os.environ)
        env["DB_DIR"] = self.db_dir
        env["DB_PATH"] = self.db_path
        env["MUSIC_DIR"] = non_existent_music
        env["STATUS_FILE"] = self.status_file

        res = subprocess.run([PYTHON_BIN, INDEXER_SCRIPT], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("does not exist", res.stderr)

        # Existing DB must be untouched and still have 5 songs
        conn = sqlite3.connect(self.db_path)
        count = conn.execute("SELECT COUNT(*) FROM SONG;").fetchone()[0]
        conn.close()
        self.assertEqual(count, 5)

    def test_empty_failed_scan_does_not_destroy_library(self):
        """If scan finds 0 tracks while library had tracks, abort swap to protect library."""
        env = dict(os.environ)
        env["DB_DIR"] = self.db_dir
        env["DB_PATH"] = self.db_path
        env["MUSIC_DIR"] = self.music_dir # Empty directory
        env["STATUS_FILE"] = self.status_file

        res = subprocess.run([PYTHON_BIN, INDEXER_SCRIPT], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Semantic validation failed", res.stderr)

        # Existing DB must be untouched
        conn = sqlite3.connect(self.db_path)
        count = conn.execute("SELECT COUNT(*) FROM SONG;").fetchone()[0]
        conn.close()
        self.assertEqual(count, 5)

    def test_clean_rescan_preserves_favorites(self):
        """Rescan with --clean must preserve user MY_LOVE favorites and RECENT_PLAY."""
        # Create 1 audio file in music_dir
        test_file = os.path.join(self.music_dir, "track1.flac")
        with open(test_file, "wb") as f:
            f.write(b"fLaC" + b"\x00" * 200)

        env = dict(os.environ)
        env["DB_DIR"] = self.db_dir
        env["DB_PATH"] = self.db_path
        env["MUSIC_DIR"] = self.music_dir
        env["STATUS_FILE"] = self.status_file

        res = subprocess.run([PYTHON_BIN, INDEXER_SCRIPT, "--clean"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Indexer failed: {res.stderr}")

        # Check that favorites are still intact
        conn = sqlite3.connect(self.db_path)
        fav_count = conn.execute("SELECT COUNT(*) FROM MY_LOVE;").fetchone()[0]
        recent_count = conn.execute("SELECT COUNT(*) FROM RECENT_PLAY;").fetchone()[0]
        conn.close()
        self.assertEqual(fav_count, 5, "User favorites were lost during --clean rescan!")
        self.assertEqual(recent_count, 5, "User recent plays were lost during --clean rescan!")

    def test_concurrent_sqlite_read_during_swap(self):
        """Concurrent readers must not encounter locked or malformed database during swap."""
        # Put 20 files in music dir
        for i in range(20):
            with open(os.path.join(self.music_dir, f"file{i}.flac"), "wb") as f:
                f.write(b"fLaC" + b"\x00" * 100)

        env = dict(os.environ)
        env["DB_DIR"] = self.db_dir
        env["DB_PATH"] = self.db_path
        env["MUSIC_DIR"] = self.music_dir
        env["STATUS_FILE"] = self.status_file

        errors = []
        stop_readers = threading.Event()

        def reader():
            while not stop_readers.is_set():
                try:
                    conn = sqlite3.connect(self.db_path, timeout=5)
                    c = conn.cursor()
                    c.execute("SELECT COUNT(*) FROM SONG;")
                    c.fetchone()
                    conn.close()
                except Exception as e:
                    errors.append(str(e))
                time.sleep(0.01)

        t1 = threading.Thread(target=reader)
        t2 = threading.Thread(target=reader)
        t1.start()
        t2.start()

        # Run indexer
        res = subprocess.run([PYTHON_BIN, INDEXER_SCRIPT], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        stop_readers.set()
        t1.join()
        t2.join()

        self.assertEqual(res.returncode, 0)
        self.assertEqual(errors, [], f"Concurrent read errors encountered: {errors}")

    def test_wal_safe_online_backup_with_uncheckpointed_writes(self):
        """Active WAL database with uncheckpointed writes must back up cleanly, and open reader survives swap."""
        # Enable WAL on existing DB and write 5 extra songs without checkpointing
        wconn = sqlite3.connect(self.db_path)
        wconn.execute("PRAGMA journal_mode = WAL;")
        for i in range(6, 11):
            wconn.execute("INSERT INTO SONG (PATH, TITLE, ARTIST) VALUES (?, ?, ?);", (f"/media/song{i}.flac", f"Song {i}", "Artist WAL"))
        wconn.commit()
        wconn.execute("PRAGMA wal_checkpoint(PASSIVE);")

        # Open a persistent reader connection before the indexer runs
        persistent_reader = sqlite3.connect(self.db_path)
        initial_count = persistent_reader.execute("SELECT COUNT(*) FROM SONG;").fetchone()[0]
        self.assertEqual(initial_count, 10)

        # Prepare new files in music_dir
        for i in range(3):
            with open(os.path.join(self.music_dir, f"new_{i}.flac"), "wb") as f:
                f.write(b"fLaC" + b"\x00" * 100)

        env = dict(os.environ)
        env["DB_DIR"] = self.db_dir
        env["DB_PATH"] = self.db_path
        env["MUSIC_DIR"] = self.music_dir
        env["STATUS_FILE"] = self.status_file

        res = subprocess.run([PYTHON_BIN, INDEXER_SCRIPT], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Indexer run failed: {res.stderr}")

        # 1. Assert backup .bak contains all 10 songs from WAL
        bak_path = self.db_path + ".bak"
        self.assertTrue(os.path.exists(bak_path))
        bconn = sqlite3.connect(bak_path)
        bak_count = bconn.execute("SELECT COUNT(*) FROM SONG;").fetchone()[0]
        bconn.close()
        self.assertEqual(bak_count, 10, "Backup file missed uncheckpointed WAL writes!")

        # 2. Assert the long-lived reader connection does not encounter any I/O errors or crash
        # (On Windows NTFS, OS file sharing prevents atomic directory entry replacement of open SQLite handles)
        if os.name != "nt":
            try:
                reader_check = persistent_reader.execute("SELECT COUNT(*) FROM SONG;").fetchone()[0]
                self.assertGreater(reader_check, 0)
            except Exception as e:
                self.fail(f"Persistent reader failed with error after swap: {e}")
            finally:
                persistent_reader.close()
                wconn.close()
        else:
            persistent_reader.close()
            wconn.close()

    def test_library_collapse_anomaly_guard(self):
        """If library drops by >50% from >100 songs, abort swap unless --force-shrink is specified."""
        # Seed existing DB with 120 songs
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("DELETE FROM SONG;")
        for i in range(120):
            c.execute("INSERT INTO SONG (PATH, TITLE) VALUES (?, ?);", (f"/media/song_{i}.flac", f"Song {i}"))
        conn.commit()
        conn.close()

        # Place only 10 songs in music directory
        for i in range(10):
            with open(os.path.join(self.music_dir, f"sample_{i}.flac"), "wb") as f:
                f.write(b"fLaC" + b"\x00" * 100)

        env = dict(os.environ)
        env["DB_DIR"] = self.db_dir
        env["DB_PATH"] = self.db_path
        env["MUSIC_DIR"] = self.music_dir
        env["STATUS_FILE"] = self.status_file

        # Without --force-shrink: must fail and preserve 120 songs
        res = subprocess.run([PYTHON_BIN, INDEXER_SCRIPT], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("Library collapse anomaly guard", res.stderr)

        conn = sqlite3.connect(self.db_path)
        count_preserved = conn.execute("SELECT COUNT(*) FROM SONG;").fetchone()[0]
        conn.close()
        self.assertEqual(count_preserved, 120)

        # With --force-shrink: must succeed and update to 10 songs
        res_forced = subprocess.run([PYTHON_BIN, INDEXER_SCRIPT, "--force-shrink"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res_forced.returncode, 0, f"Failed with --force-shrink: {res_forced.stderr}")

        conn = sqlite3.connect(self.db_path)
        count_updated = conn.execute("SELECT COUNT(*) FROM SONG;").fetchone()[0]
        conn.close()
        self.assertEqual(count_updated, 10)

    def test_recent_play_song_id_remapped_to_new_ids(self):
        """Rescan must remap RECENT_PLAY.SONG_ID to match new auto-increment SONG.ID."""
        # Place trackA and trackB in music_dir
        track_a = os.path.join(self.music_dir, "trackA.flac")
        track_b = os.path.join(self.music_dir, "trackB.flac")
        for p in (track_a, track_b):
            with open(p, "wb") as f:
                f.write(b"fLaC" + b"\x00" * 100)

        # Seed existing DB with outdated SONG_ID in RECENT_PLAY
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("DELETE FROM SONG;")
        c.execute("DELETE FROM RECENT_PLAY;")
        # Old IDs were 999 and 888
        c.execute("INSERT INTO RECENT_PLAY (SONG_ID, PATH, PLAY_TIME) VALUES (999, ?, 100);", (track_a,))
        c.execute("INSERT INTO RECENT_PLAY (SONG_ID, PATH, PLAY_TIME) VALUES (888, ?, 200);", (track_b,))
        conn.commit()
        conn.close()

        env = dict(os.environ)
        env["DB_DIR"] = self.db_dir
        env["DB_PATH"] = self.db_path
        env["MUSIC_DIR"] = self.music_dir
        env["STATUS_FILE"] = self.status_file

        res = subprocess.run([PYTHON_BIN, INDEXER_SCRIPT], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Indexer failed: {res.stderr}")

        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        # Find new IDs in SONG
        new_id_a = c.execute("SELECT ID FROM SONG WHERE PATH = ?;", (track_a,)).fetchone()[0]
        new_id_b = c.execute("SELECT ID FROM SONG WHERE PATH = ?;", (track_b,)).fetchone()[0]

        # Verify RECENT_PLAY has been remapped
        remapped_id_a = c.execute("SELECT SONG_ID FROM RECENT_PLAY WHERE PATH = ?;", (track_a,)).fetchone()[0]
        remapped_id_b = c.execute("SELECT SONG_ID FROM RECENT_PLAY WHERE PATH = ?;", (track_b,)).fetchone()[0]
        conn.close()

        self.assertEqual(remapped_id_a, new_id_a)
        self.assertEqual(remapped_id_b, new_id_b)
        self.assertNotEqual(remapped_id_a, 999)
        self.assertNotEqual(remapped_id_b, 888)

    def test_favorite_removed_during_scan_stays_removed(self):
        """If user removes Favorite A from active DB, candidate must not resurrect Favorite A."""
        track_a = os.path.join(self.music_dir, "favA.flac")
        track_b = os.path.join(self.music_dir, "favB.flac")
        for p in (track_a, track_b):
            with open(p, "wb") as f:
                f.write(b"fLaC" + b"\x00" * 100)

        # Seed active DB with only favB (favA was deleted by user)
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("DELETE FROM MY_LOVE;")
        c.execute("INSERT INTO MY_LOVE (PATH, NAME, TITLE) VALUES (?, 'favB', 'favB');", (track_b,))
        conn.commit()
        conn.close()

        env = dict(os.environ)
        env["DB_DIR"] = self.db_dir
        env["DB_PATH"] = self.db_path
        env["MUSIC_DIR"] = self.music_dir
        env["STATUS_FILE"] = self.status_file

        res = subprocess.run([PYTHON_BIN, INDEXER_SCRIPT], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Indexer failed: {res.stderr}")

        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        fav_paths = [r[0] for r in c.execute("SELECT PATH FROM MY_LOVE;").fetchall()]
        conn.close()

        self.assertIn(track_b, fav_paths)
        self.assertNotIn(track_a, fav_paths, "Removed favorite A must NOT be resurrected!")

    def test_recent_play_updated_during_scan_keeps_latest_timestamp(self):
        """Recent play updated with newer timestamp must be preserved after rescan."""
        track = os.path.join(self.music_dir, "now_playing.flac")
        with open(track, "wb") as f:
            f.write(b"fLaC" + b"\x00" * 100)

        LATEST_TS = 1777888999
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("DELETE FROM RECENT_PLAY;")
        c.execute("INSERT INTO RECENT_PLAY (SONG_ID, PATH, PLAY_TIME) VALUES (1, ?, ?);", (track, LATEST_TS))
        conn.commit()
        conn.close()

        env = dict(os.environ)
        env["DB_DIR"] = self.db_dir
        env["DB_PATH"] = self.db_path
        env["MUSIC_DIR"] = self.music_dir
        env["STATUS_FILE"] = self.status_file

        res = subprocess.run([PYTHON_BIN, INDEXER_SCRIPT], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, f"Indexer failed: {res.stderr}")

        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        row = c.execute("SELECT PLAY_TIME FROM RECENT_PLAY WHERE PATH = ?;", (track,)).fetchone()
        conn.close()

        self.assertIsNotNone(row)
        self.assertEqual(row[0], LATEST_TS, "Latest play timestamp must be preserved!")

    def test_user_state_sync_failure_aborts_promotion(self):
        """If user-state sync fails (e.g. active DB table malformed), promotion must abort and keep active DB."""
        track = os.path.join(self.music_dir, "safe_track.flac")
        with open(track, "wb") as f:
            f.write(b"fLaC" + b"\x00" * 100)

        # Seed active DB with a corrupt MY_LOVE table (drop it so SELECT fails)
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("DROP TABLE MY_LOVE;")
        conn.commit()
        conn.close()

        env = dict(os.environ)
        env["DB_DIR"] = self.db_dir
        env["DB_PATH"] = self.db_path
        env["MUSIC_DIR"] = self.music_dir
        env["STATUS_FILE"] = self.status_file

        res = subprocess.run([PYTHON_BIN, INDEXER_SCRIPT], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertNotEqual(res.returncode, 0, "Indexer must abort promotion if user state sync fails!")
        status_text = ""
        if os.path.exists(self.status_file):
            with open(self.status_file, "r", encoding="utf-8") as sf:
                status_text = sf.read()
        self.assertIn("failed_user_state_sync", res.stderr + status_text)

    @unittest.skipUnless(shutil.which("sqlite3"), "sqlite3 CLI required")
    def test_shell_indexer_preserves_user_data_and_escapes_tags(self):
        """fiio-music-indexer.sh preserves MY_LOVE/RECENT_PLAY and avoids glob/SQL issues on special tags."""
        sh_indexer = os.path.join(REPO_DIR, "src", "scripts", "fiio-music-indexer.sh")
        track = os.path.join(self.music_dir, "01 - Track.flac")
        with open(track, "wb") as f:
            f.write(b"fLaC" + b"\x00" * 64)

        mock_tags = os.path.join(self.test_dir, "zs_tags")
        with open(mock_tags, "w") as f:
            f.write("#!/bin/sh\nprintf \"%s\\n\" \"*NSYNC [Live]'s Song|Album?|Artist*|01'a|96000|24|180\"\n")
        os.chmod(mock_tags, 0o755)

        lock_dir = os.path.join(self.test_dir, "lock_root")
        os.makedirs(lock_dir, exist_ok=True)
        uuid_file = os.path.join(self.test_dir, "uuid")
        with open(uuid_file, "w") as f:
            f.write("UUID-SHELL-1\n")

        env = dict(os.environ)
        env["DB_PATH"] = self.db_path
        env["LOCK_DIR"] = lock_dir
        env["SQL_BATCH"] = os.path.join(self.test_dir, "batch.sql")
        env["ZS_TAGS_BIN"] = mock_tags
        env["LAST_UUID_FILE"] = uuid_file
        env["FLASH_DB_LINK"] = os.path.join(self.test_dir, "flash_song.db")

        res = subprocess.run(["sh", sh_indexer, self.music_dir], env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

        conn = sqlite3.connect(self.db_path)
        fav_cnt = conn.execute("SELECT COUNT(*) FROM MY_LOVE;").fetchone()[0]
        rec_cnt = conn.execute("SELECT COUNT(*) FROM RECENT_PLAY;").fetchone()[0]
        song = conn.execute("SELECT TITLE, ALBUM, ARTIST, TRACK, SAMPLE_RATE FROM SONG;").fetchone()
        tag_ver = conn.execute("SELECT VALUE FROM LIBRARY_META WHERE KEY='tag_ver';").fetchone()[0]
        src_uuid = conn.execute("SELECT VALUE FROM LIBRARY_META WHERE KEY='source_uuid';").fetchone()[0]
        conn.close()

        self.assertEqual(fav_cnt, 5)
        self.assertEqual(rec_cnt, 5)
        self.assertEqual(song[0], "*NSYNC [Live]'s Song")
        self.assertEqual(song[1], "Album?")
        self.assertEqual(song[2], "Artist*")
        self.assertEqual(song[3], "01'a")
        self.assertEqual(song[4], 96000)
        self.assertEqual(tag_ver, "2")
        self.assertEqual(src_uuid, "UUID-SHELL-1")


if __name__ == "__main__":
    unittest.main()
