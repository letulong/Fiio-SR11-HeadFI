#!/usr/bin/env python3
import os, sys, time, sqlite3, json, shutil, gc
from mutagen import File

MUSIC_DIR = os.environ.get("MUSIC_DIR", "/media/MUSIK")
STATUS_FILE = os.environ.get("STATUS_FILE", "/tmp/indexing_status.json")

# Prevent concurrent indexer double-spawns
LOCK_FILE = os.environ.get("INDEXER_LOCK", "/tmp/fiio_music_indexer.lock")
lock_fd = None
if os.name != "nt":
    try:
        import fcntl
        lock_fd = open(LOCK_FILE, "a")
        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (IOError, OSError):
        print("[WARN] Another music indexer process is already running. Exiting.", file=sys.stderr)
        sys.exit(0)

def is_real_mount(path):
    if not os.path.exists(path):
        return False
    try:
        with open("/proc/mounts", "r") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and os.path.realpath(parts[1]) == os.path.realpath(path):
                    return True
    except Exception:
        pass
    try:
        if os.path.ismount(path):
            return True
    except Exception:
        pass
    return False

# USB-centric storage: Always store music library database on USB hard drive to protect NAND flash
if "DB_DIR" in os.environ:
    DB_DIR = os.environ["DB_DIR"]
elif is_real_mount(MUSIC_DIR):
    DB_DIR = os.path.join(MUSIC_DIR, ".fiio", "db")
elif os.environ.get("FIIO_TEST_MODE") == "1" or "unittest" in sys.modules or "pytest" in sys.modules:
    DB_DIR = os.path.join(MUSIC_DIR, ".fiio", "db")
else:
    print(f"[FATAL] Music directory '{MUSIC_DIR}' is not a mounted filesystem. Refusing to scan to protect NAND flash.", file=sys.stderr)
    try:
        temp_file = STATUS_FILE + ".tmp"
        with open(temp_file, "w") as f:
            json.dump({"indexing": False, "count": 0, "phase": "failed_missing_music_mount"}, f)
        os.replace(temp_file, STATUS_FILE)
    except Exception:
        pass
    sys.exit(1)

DB_PATH = os.environ.get("DB_PATH", os.path.join(DB_DIR, "song.db"))
CANDIDATE_PATH = os.path.join(DB_DIR, "song_candidate.db")

def write_status(indexing, count, cur_dir="", cur_file="", phase="scanning", elapsed=0, completed_at=0):
    try:
        temp_file = STATUS_FILE + ".tmp"
        with open(temp_file, "w") as f:
            json.dump({
                "indexing": indexing,
                "count": count,
                "dir": cur_dir,
                "file": cur_file,
                "phase": phase,
                "elapsed": round(elapsed, 1),
                "completed_at": completed_at
            }, f)
        os.replace(temp_file, STATUS_FILE)
        os.chmod(STATUS_FILE, 0o664)
    except Exception:
        pass

# Determine existing song count to prevent destructive overwrite if USB is unmounted
old_song_count = 0
if os.path.exists(DB_PATH):
    try:
        oc = sqlite3.connect(DB_PATH)
        old_song_count = oc.execute("SELECT COUNT(*) FROM SONG;").fetchone()[0]
        oc.close()
    except Exception:
        old_song_count = 0

# Guard 1: Verify MUSIC_DIR exists and is readable
if not os.path.exists(MUSIC_DIR) or not os.path.isdir(MUSIC_DIR):
    msg = f"[ERROR] Music source directory {MUSIC_DIR} does not exist or is not a directory."
    print(msg, file=sys.stderr)
    write_status(False, old_song_count, "", "", "failed_missing_music_dir", 0)
    sys.exit(1)

try:
    os.listdir(MUSIC_DIR)
except PermissionError:
    msg = f"[ERROR] Music source directory {MUSIC_DIR} is not readable (Permission denied)."
    print(msg, file=sys.stderr)
    write_status(False, old_song_count, "", "", "failed_permission_denied", 0)
    sys.exit(1)

os.makedirs(DB_DIR, exist_ok=True)
if os.path.exists(CANDIDATE_PATH):
    try:
        os.remove(CANDIDATE_PATH)
        for ext in ("-wal", "-shm"):
            if os.path.exists(CANDIDATE_PATH + ext):
                os.remove(CANDIDATE_PATH + ext)
    except Exception:
        pass

conn = sqlite3.connect(CANDIDATE_PATH)
c = conn.cursor()

c.execute("PRAGMA journal_mode = WAL;")
c.execute("PRAGMA synchronous = NORMAL;")

c.execute('''
CREATE TABLE IF NOT EXISTS SONG (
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
c.execute("CREATE TABLE IF NOT EXISTS SONG_SEARCH (ID INT PRIMARY KEY, NORM_TEXT TEXT);")
c.execute("CREATE TABLE IF NOT EXISTS MY_LOVE (ID INTEGER PRIMARY KEY AUTOINCREMENT, PATH TEXT UNIQUE, NAME TEXT, TITLE TEXT, ALBUM TEXT, ARTIST TEXT, GENRE TEXT, DISC TEXT, TRACK TEXT, IS_CUE INTEGER, IS_ISO INTEGER, IS_DSD INTEGER, OFFSET INTEGER, DURATION INTEGER, ADD_TIME INTEGER, SAMPLE_RATE INTEGER, BIT_PER_SAMPLE INTEGER, CHANNELS INTEGER, BIT_RATE INTEGER);")
c.execute("CREATE TABLE IF NOT EXISTS RECENT_PLAY (ID INTEGER PRIMARY KEY AUTOINCREMENT, SONG_ID INTEGER, PATH TEXT UNIQUE, PLAY_TIME INTEGER);")
c.execute("CREATE VIEW IF NOT EXISTS LIST_SONG_0 AS SELECT * FROM SONG;")
c.execute("CREATE INDEX IF NOT EXISTS idx_song_path ON SONG(PATH);")
c.execute("CREATE INDEX IF NOT EXISTS idx_song_album ON SONG(ALBUM);")
c.execute("CREATE INDEX IF NOT EXISTS idx_song_artist ON SONG(ARTIST);")
c.execute("CREATE INDEX IF NOT EXISTS idx_song_search_norm ON SONG_SEARCH(NORM_TEXT);")
conn.commit()

# Always preserve user favorites and play history from existing database (even on --clean rescan)
if os.path.exists(DB_PATH) and "--reset-user-data" not in sys.argv:
    try:
        c.execute("ATTACH DATABASE ? AS old_db;", (DB_PATH,))
        c.execute("INSERT OR IGNORE INTO MY_LOVE SELECT * FROM old_db.MY_LOVE;")
        c.execute("INSERT OR IGNORE INTO RECENT_PLAY SELECT * FROM old_db.RECENT_PLAY;")
        c.execute("DETACH DATABASE old_db;")
        conn.commit()
    except Exception as e:
        print(f"[WARN] Note: could not migrate previous favorites/recent: {e}")

SUPPORTED_EXTS = {".flac", ".dsf", ".dff", ".wav", ".mp3", ".m4a", ".aac", ".alac", ".ogg", ".ape", ".wma"}

start_time = time.time()
count = 0
last_ui_update = 0
traversal_errors = []

write_status(True, 0, "", "", "scanning", 0)

for root, dirs, files in os.walk(MUSIC_DIR):
    dirs[:] = [d for d in dirs if not d.startswith(".")]
    
    for f in files:
        if f.startswith("."):
            continue
        ext = os.path.splitext(f)[1].lower()
        if ext in SUPPORTED_EXTS:
            path = os.path.join(root, f)
            title = os.path.splitext(f)[0]
            album = "Unknown Album"
            artist = "Unknown Artist"
            genre = ""
            disc = "1"
            track = "1"
            duration = 0
            is_dsd = 1 if ext in {".dsf", ".dff"} else 0
            sample_rate = 44100
            bit_per_sample = 16
            channels = 2
            bit_rate = 0

            try:
                audio = File(path)
                if audio is not None:
                    if audio.info:
                        duration = int(getattr(audio.info, "length", 0))
                        sample_rate = getattr(audio.info, "sample_rate", 44100)
                        channels = getattr(audio.info, "channels", 2)
                        bit_rate = getattr(audio.info, "bitrate", 0)
                        bit_per_sample = getattr(audio.info, "bits_per_sample", 16)
                        if is_dsd and sample_rate and sample_rate >= 2822400:
                            is_dsd = 1
                            bit_per_sample = 1

                    tags = getattr(audio, "tags", None)
                    if tags:
                        def get_tag(k_list):
                            for k in k_list:
                                if k in tags:
                                    v = tags[k]
                                    if isinstance(v, list) and v:
                                        return str(v[0])
                                    return str(v)
                            return None

                        t_val = get_tag(["title", "TITLE", "tit2", "TIT2"])
                        if t_val: title = t_val
                        
                        al_val = get_tag(["album", "ALBUM", "talb", "TALB"])
                        if al_val: album = al_val
                        
                        ar_val = get_tag(["artist", "ARTIST", "tpe1", "TPE1", "albumartist", "ALBUMARTIST"])
                        if ar_val: artist = ar_val
                        
                        gn_val = get_tag(["genre", "GENRE", "tcon", "TCON"])
                        if gn_val: genre = gn_val
                        
                        tr_val = get_tag(["tracknumber", "TRACKNUMBER", "trck", "TRCK"])
                        if tr_val: track = tr_val
                        
                        dc_val = get_tag(["discnumber", "DISCNUMBER", "tpos", "TPOS"])
                        if dc_val: disc = dc_val
            except Exception as e:
                traversal_errors.append(f"{path}: {e}")

            now_ts = int(time.time())
            try:
                c.execute('''
                    INSERT OR REPLACE INTO SONG (
                        PATH, NAME, TITLE, ALBUM, ARTIST, GENRE, DISC, TRACK,
                        IS_CUE, IS_ISO, IS_DSD, OFFSET, DURATION, ADD_TIME,
                        SAMPLE_RATE, BIT_PER_SAMPLE, CHANNELS, BIT_RATE
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    path, f, title, album, artist, genre, disc, track,
                    0, 0, is_dsd, 0, duration, now_ts,
                    sample_rate, bit_per_sample, channels, bit_rate
                ))
                count += 1
            except Exception:
                pass

            now = time.time()
            if count % 25 == 0 or (now - last_ui_update) >= 1.0:
                conn.commit()
                write_status(True, count, os.path.basename(root), f, "scanning", now - start_time)
                last_ui_update = now

conn.commit()

# Populate SONG_SEARCH & Indexes
write_status(True, count, "", "", "indexing_search", time.time() - start_time)
c.execute("DELETE FROM SONG_SEARCH;")
c.execute("INSERT OR REPLACE INTO SONG_SEARCH (ID, NORM_TEXT) SELECT ID, lower(coalesce(nullif(TITLE, ''), NAME, '') || ' ' || coalesce(ARTIST, '') || ' ' || coalesce(ALBUM, '')) FROM SONG;")
c.execute("CREATE INDEX IF NOT EXISTS idx_song_dsd ON SONG(IS_DSD);")
c.execute("CREATE INDEX IF NOT EXISTS idx_song_samplerate ON SONG(SAMPLE_RATE);")

# Authoritative User-State Reconciliation (Mirror active DB before promotion)
# Active database is the ground truth for user actions (Favorites added/removed, playback history) during scan.
if os.path.exists(DB_PATH) and "--reset-user-data" not in sys.argv:
    try:
        conn.commit()
        sync_conn = sqlite3.connect(DB_PATH, timeout=5.0)
        sync_cur = sync_conn.cursor()
        
        # Read active favorites
        sync_cur.execute("""
            SELECT PATH, NAME, TITLE, ALBUM, ARTIST, GENRE, DISC, TRACK, IS_CUE, IS_ISO, IS_DSD, OFFSET, DURATION, ADD_TIME, SAMPLE_RATE, BIT_PER_SAMPLE, CHANNELS, BIT_RATE
            FROM MY_LOVE;
        """)
        act_fav_rows = sync_cur.fetchall()
        
        # Read active recent play
        sync_cur.execute("SELECT SONG_ID, PATH, PLAY_TIME FROM RECENT_PLAY;")
        act_rec_rows = sync_cur.fetchall()
        sync_conn.close()

        # Mirror MY_LOVE: delete candidate rows and mirror exact active state
        c.execute("DELETE FROM MY_LOVE;")
        c.executemany("""
            INSERT INTO MY_LOVE (PATH, NAME, TITLE, ALBUM, ARTIST, GENRE, DISC, TRACK, IS_CUE, IS_ISO, IS_DSD, OFFSET, DURATION, ADD_TIME, SAMPLE_RATE, BIT_PER_SAMPLE, CHANNELS, BIT_RATE)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, act_fav_rows)

        # Mirror RECENT_PLAY: delete candidate rows and mirror exact active state
        c.execute("DELETE FROM RECENT_PLAY;")
        c.executemany("INSERT INTO RECENT_PLAY (SONG_ID, PATH, PLAY_TIME) VALUES (?, ?, ?);", act_rec_rows)

        # Verify mirror count consistency
        new_fav_cnt = c.execute("SELECT count(*) FROM MY_LOVE;").fetchone()[0]
        new_rec_cnt = c.execute("SELECT count(*) FROM RECENT_PLAY;").fetchone()[0]

        if new_fav_cnt != len(act_fav_rows) or new_rec_cnt != len(act_rec_rows):
            raise RuntimeError(f"User state count mismatch: fav({len(act_fav_rows)}->{new_fav_cnt}), rec({len(act_rec_rows)}->{new_rec_cnt})")
        conn.commit()

    except Exception as e:
        conn.close()
        if os.path.exists(CANDIDATE_PATH):
            try:
                os.remove(CANDIDATE_PATH)
                for ext in ("-wal", "-shm"):
                    if os.path.exists(CANDIDATE_PATH + ext):
                        os.remove(CANDIDATE_PATH + ext)
            except Exception:
                pass
        msg = f"[FATAL] User-state synchronization failed: {e}. Aborting promotion to protect user favorites/history."
        print(msg, file=sys.stderr)
        write_status(False, old_song_count, "", "", "failed_user_state_sync", time.time() - start_time)
        sys.exit(1)

# Write LIBRARY_META provenance
c.execute("CREATE TABLE IF NOT EXISTS LIBRARY_META (KEY TEXT PRIMARY KEY, VALUE TEXT);")
c.execute("INSERT OR REPLACE INTO LIBRARY_META (KEY, VALUE) VALUES ('schema_version', '1.0');")
c.execute("INSERT OR REPLACE INTO LIBRARY_META (KEY, VALUE) VALUES ('indexed_at', ?);", (str(int(time.time())),))
c.execute("INSERT OR REPLACE INTO LIBRARY_META (KEY, VALUE) VALUES ('song_count', ?);", (str(count),))
uuid_file = "/usr/data/fiio/.current_usb_uuid"
if os.path.exists(uuid_file):
    try:
        with open(uuid_file, "r") as uf:
            curr_uuid = uf.read().strip()
            if curr_uuid:
                c.execute("INSERT OR REPLACE INTO LIBRARY_META (KEY, VALUE) VALUES ('source_uuid', ?);", (curr_uuid,))
    except Exception:
        pass

# Synchronize RECENT_PLAY.SONG_ID with new SONG.ID based on PATH
c.execute('''
    UPDATE RECENT_PLAY
    SET SONG_ID = (SELECT s.ID FROM SONG s WHERE s.PATH = RECENT_PLAY.PATH)
    WHERE EXISTS (SELECT 1 FROM SONG s WHERE s.PATH = RECENT_PLAY.PATH);
''')
if "--prune-dead" in sys.argv:
    c.execute("DELETE FROM RECENT_PLAY WHERE NOT EXISTS (SELECT 1 FROM SONG s WHERE s.PATH = RECENT_PLAY.PATH);")
    c.execute("DELETE FROM MY_LOVE WHERE NOT EXISTS (SELECT 1 FROM SONG s WHERE s.PATH = MY_LOVE.PATH);")
conn.commit()

# Semantic Validation Guard 1: Never destroy an existing library with a 0-song scan
if old_song_count > 0 and count == 0 and "--force-empty" not in sys.argv:
    conn.close()
    if os.path.exists(CANDIDATE_PATH):
        try:
            os.remove(CANDIDATE_PATH)
            for ext in ("-wal", "-shm"):
                if os.path.exists(CANDIDATE_PATH + ext):
                    os.remove(CANDIDATE_PATH + ext)
        except Exception:
            pass
    msg = f"[ERROR] Semantic validation failed: scan found 0 songs while existing library has {old_song_count} songs. Aborting swap to protect library."
    print(msg, file=sys.stderr)
    write_status(False, old_song_count, "", "", "failed_zero_songs_guard", time.time() - start_time)
    sys.exit(1)

# Semantic Validation Guard 2: Library collapse anomaly guard
# If existing library had > 100 songs and new scan found less than 50%, require --force-shrink
if old_song_count > 100 and count < (old_song_count * 0.5) and "--force-shrink" not in sys.argv:
    conn.close()
    if os.path.exists(CANDIDATE_PATH):
        try:
            os.remove(CANDIDATE_PATH)
            for ext in ("-wal", "-shm"):
                if os.path.exists(CANDIDATE_PATH + ext):
                    os.remove(CANDIDATE_PATH + ext)
        except Exception:
            pass
    msg = f"[ERROR] Library collapse anomaly guard triggered: scan found {count} songs, but existing library had {old_song_count} songs (>50% drop). Use --force-shrink to override. Aborting swap."
    print(msg, file=sys.stderr)
    write_status(False, old_song_count, "", "", "failed_library_collapse_anomaly", time.time() - start_time)
    sys.exit(1)

# Verify Database Integrity Before Atomic Swap
c.execute("PRAGMA integrity_check;")
check_res = c.fetchone()
if not check_res or check_res[0].lower() != "ok":
    conn.close()
    raise RuntimeError(f"Database integrity check failed: {check_res}")

# Checkpoint candidate WAL back to main candidate db file
c.execute("PRAGMA wal_checkpoint(TRUNCATE);")
conn.commit()
c.close()
conn.close()
del c, conn
gc.collect()

# Remove candidate's -wal and -shm files now that candidate is checkpointed
for ext in ("-wal", "-shm"):
    if os.path.exists(CANDIDATE_PATH + ext):
        try:
            os.remove(CANDIDATE_PATH + ext)
        except Exception:
            pass

# Sanity verification: candidate opens cleanly as self-contained database
sanity_conn = sqlite3.connect(CANDIDATE_PATH)
s_cur = sanity_conn.cursor()
cand_count = s_cur.execute("SELECT COUNT(*) FROM SONG;").fetchone()[0]
s_cur.close()
sanity_conn.close()
del s_cur, sanity_conn
gc.collect()

# Safe online backup of existing active database before replacement (WAL-safe)
if os.path.exists(DB_PATH):
    try:
        src_conn = sqlite3.connect(DB_PATH, timeout=5.0)
        dst_conn = sqlite3.connect(DB_PATH + ".bak")
        with dst_conn:
            src_conn.backup(dst_conn)
        dst_conn.close()
        try:
            src_conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except Exception:
            pass
        src_conn.close()
    except Exception as e:
        print(f"[WARN] Failed to create WAL-safe library backup: {e}", file=sys.stderr)

# Force garbage collection to ensure all SQLite handles are released before swap
try: del src_conn, dst_conn
except Exception: pass
gc.collect()


# Atomic Swap: replace active database with verified candidate
promoted = False
for attempt in range(3):
    try:
        os.replace(CANDIDATE_PATH, DB_PATH)
        promoted = True
        break
    except (PermissionError, OSError) as e:
        time.sleep(0.1)
        gc.collect()

if not promoted:
    if os.name == "nt":
        # Windows file locking fallback for test harness on Windows NTFS
        try:
            shutil.copy2(CANDIDATE_PATH, DB_PATH)
            os.remove(CANDIDATE_PATH)
            promoted = True
        except Exception:
            pass
    if not promoted:
        print(f"[FATAL] Atomic replacement of active database failed! Preserving candidate ({CANDIDATE_PATH}) and existing database ({DB_PATH}).", file=sys.stderr)
        write_status(False, count, "", "", "error_swap_failed", time.time() - start_time)
        sys.exit(1)

# Generate fresh counts cache on USB drive immediately after promotion
try:
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    counts_row = conn.execute("SELECT count(distinct ALBUM), count(distinct ARTIST), count(*), sum(case when SAMPLE_RATE > 48000 or BIT_PER_SAMPLE > 16 or IS_DSD = 1 then 1 else 0 end), sum(case when IS_DSD = 1 then 1 else 0 end) FROM SONG;").fetchone()
    conn.close()
    if counts_row:
        counts_str = f"{counts_row[0] or 0}|{counts_row[1] or 0}|{counts_row[2] or 0}|{counts_row[3] or 0}|{counts_row[4] or 0}"
        counts_file = os.path.join(DB_DIR, "counts.cache")
        with open(counts_file, "w") as cf:
            cf.write(counts_str)
        # Wipe stale flash/memory caches
        for p in ("/dev/shm/counts.cache", "/tmp/counts.cache", "/usr/data/fiio/counts.cache"):
            if os.path.exists(p):
                try: os.remove(p)
                except Exception: pass
except Exception as e:
    print(f"[WARN] Failed to generate counts cache: {e}", file=sys.stderr)

# Rebuild collections.json cache on the USB drive
try:
    import urllib.request
    with urllib.request.urlopen('http://127.0.0.1/cgi-bin/api.cgi?action=collections&nocache=1', timeout=10) as resp:
        cdata = resp.read()
        if cdata and len(cdata) > 10:
            target_coll = os.path.join(DB_DIR, "collections.json")
            with open(target_coll, 'wb') as cf:
                cf.write(cdata)
except Exception:
    pass

# Link database to standard path on internal runtime for legacy players (zero flash space)
if DB_PATH.startswith(MUSIC_DIR):
    flash_db = "/usr/data/fiio/db/song.db"
    try:
        os.makedirs(os.path.dirname(flash_db), exist_ok=True)
        if os.path.islink(flash_db) or os.path.exists(flash_db):
            os.remove(flash_db)
        os.symlink(DB_PATH, flash_db)
    except Exception:
        pass

# Apply targeted permissions only to generated database and status files (never chown entire vendor tree)
for f_path in (DB_PATH, DB_PATH + ".bak", os.path.join(os.path.dirname(DB_PATH), "collections.json"), STATUS_FILE):
    if os.path.exists(f_path):
        try:
            os.chmod(f_path, 0o664)
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                import pwd, grp
                try:
                    uid = pwd.getpwnam("www-data").pw_uid
                    gid = grp.getgrnam("www-data").gr_gid
                    os.chown(f_path, uid, gid)
                except Exception:
                    pass
        except Exception:
            pass

elapsed = time.time() - start_time
print(f"Indexing completed! Total {count} tracks indexed into {DB_PATH} in {elapsed:.2f} seconds.")

write_status(False, count, "", "", "completed", elapsed, int(time.time()))
