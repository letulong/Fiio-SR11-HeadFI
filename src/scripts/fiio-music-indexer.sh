#!/bin/sh
# =============================================================================
# FiiO SR11 ZenStream — Pure POSIX Shell Music Indexer (no Python required)
# =============================================================================
# The device firmware ships no python interpreter, so fiio-music-indexer.py
# could never actually run there. This indexer fills the same SONG /
# SONG_SEARCH schema the web UI queries using only busybox + the sqlite3 CLI.
#
# Metadata policy (v1, tag-less by design):
#   ARTIST = grandparent folder   (/MUSIK/Artist/Album/track.flac)
#   ALBUM  = parent folder
#   TITLE  = filename without extension (leading "NN " / "NN." kept in TRACK)
#   IS_DSD = 1 for .dsf/.dff, IS_ISO = 1 for .iso (Hi-Res tab)
# Usage: fiio-music-indexer.sh [music_dir]   (default /media/MUSIK)
# =============================================================================

MUSIC_DIR="${1:-${MUSIC_DIR:-/media/MUSIK}}"
DB_PATH="${DB_PATH:-$MUSIC_DIR/.fiio/db/song.db}"
LOCK_DIR="${LOCK_DIR:-/dev/shm}"
[ ! -d "$LOCK_DIR" ] && LOCK_DIR="/tmp"
LOCK="$LOCK_DIR/fiio_indexer.lock"
SQL_BATCH="${SQL_BATCH:-/tmp/fiio_indexer_$$.sql}"
DB_NEW=""
ZS_TAGS_BIN="${ZS_TAGS_BIN:-/usr/data/bin/zs_tags}"
LAST_UUID_FILE="${LAST_UUID_FILE:-/usr/data/fiio/.current_usb_uuid}"
FLASH_DB_LINK="${FLASH_DB_LINK:-/usr/data/fiio/db/song.db}"

log() { echo "[indexer] $*"; }

if ! command -v pgrep >/dev/null 2>&1 && [ -x /bin/busybox-mod ]; then
    pgrep() { /bin/busybox-mod pgrep "$@"; }
fi

# Single-instance guard (mkdir is atomic everywhere, incl. busybox).
# A leftover lock from a killed run is stolen when no other indexer lives.
if ! mkdir "$LOCK" 2>/dev/null; then
    _others=$(pgrep -f "fiio-music-indexer" 2>/dev/null | grep -vw "$$" | wc -l)
    if [ "${_others:-0}" -ge 1 ] 2>/dev/null; then
        log "another indexer run is active — exiting"
        exit 0
    fi
    log "stale lock detected — reclaiming"
    rm -rf "$LOCK"
    mkdir "$LOCK" 2>/dev/null || { log "cannot reclaim lock — exiting"; exit 0; }
fi
trap 'rm -rf "$LOCK"; rm -f "$SQL_BATCH"; [ -n "$DB_NEW" ] && rm -f "$DB_NEW" "${DB_NEW}-wal" "${DB_NEW}-shm"' EXIT INT TERM

if [ ! -d "$MUSIC_DIR" ]; then
    log "music dir not found: $MUSIC_DIR"
    exit 1
fi

# Build into a side database and swap atomically at the end, so the
# library keeps serving the old DB for the whole duration of a rescan.
DB_NEW="$DB_PATH.new.$$"
mkdir -p "$(dirname "$DB_PATH")" 2>/dev/null
sqlite3 "$DB_NEW" "CREATE TABLE IF NOT EXISTS SONG (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    PATH TEXT UNIQUE, NAME TEXT, TITLE TEXT, ALBUM TEXT, ARTIST TEXT,
    GENRE TEXT, DISC TEXT, TRACK TEXT,
    IS_CUE INTEGER DEFAULT 0, IS_ISO INTEGER DEFAULT 0, IS_DSD INTEGER DEFAULT 0,
    OFFSET INTEGER DEFAULT 0, DURATION INTEGER DEFAULT 0, ADD_TIME INTEGER DEFAULT 0,
    SAMPLE_RATE INTEGER DEFAULT 44100, BIT_PER_SAMPLE INTEGER DEFAULT 16,
    CHANNELS INTEGER DEFAULT 2, BIT_RATE INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS SONG_SEARCH (ID INT PRIMARY KEY, NORM_TEXT TEXT);
CREATE TABLE IF NOT EXISTS MY_LOVE (
    ID INTEGER PRIMARY KEY AUTOINCREMENT, PATH TEXT UNIQUE, NAME TEXT, TITLE TEXT,
    ALBUM TEXT, ARTIST TEXT, GENRE TEXT, DISC TEXT, TRACK TEXT,
    IS_CUE INTEGER, IS_ISO INTEGER, IS_DSD INTEGER, OFFSET INTEGER,
    DURATION INTEGER, ADD_TIME INTEGER, SAMPLE_RATE INTEGER,
    BIT_PER_SAMPLE INTEGER, CHANNELS INTEGER, BIT_RATE INTEGER
);
CREATE TABLE IF NOT EXISTS RECENT_PLAY (
    ID INTEGER PRIMARY KEY AUTOINCREMENT, SONG_ID INTEGER, PATH TEXT UNIQUE, PLAY_TIME INTEGER
);
CREATE VIEW IF NOT EXISTS LIST_SONG_0 AS SELECT * FROM SONG;
CREATE INDEX IF NOT EXISTS idx_song_path ON SONG(PATH);
CREATE INDEX IF NOT EXISTS idx_song_album ON SONG(ALBUM);
CREATE INDEX IF NOT EXISTS idx_song_artist ON SONG(ARTIST);
CREATE INDEX IF NOT EXISTS idx_song_search_norm ON SONG_SEARCH(NORM_TEXT);" 2>/dev/null || {
    log "cannot open database at $DB_PATH"; exit 1; }


NOW=$(date +%s)
echo "BEGIN;" > "$SQL_BATCH"

# Escape single quotes for SQL string literals
sqlesc() { printf '%s' "$1" | sed "s/'/''/g"; }

find "$MUSIC_DIR" -type f \( -iname '*.flac' -o -iname '*.mp3' -o -iname '*.wav' \
    -o -iname '*.m4a' -o -iname '*.aac' -o -iname '*.alac' -o -iname '*.aiff' -o -iname '*.ape' \
    -o -iname '*.dsf' -o -iname '*.dff' -o -iname '*.wv' -o -iname '*.ogg' -o -iname '*.wma' -o -iname '*.iso' \) 2>/dev/null | \
while IFS= read -r fpath; do
    fname="${fpath##*/}"
    case "$fname" in .*) continue ;; esac
    fext="${fname##*.}"
    fbase="${fname%.*}"
    fext_lower=$(printf '%s' "$fext" | tr '[:upper:]' '[:lower:]')

    parent="${fpath%/*}"
    album_dir="${parent##*/}"
    grand="${parent%/*}"
    artist_dir="${grand##*/}"
    case "$artist_dir" in
        "$MUSIC_DIR"|"") artist_dir="$album_dir" ;;
    esac
    [ -z "$album_dir" ] && album_dir="Unknown Album"
    [ -z "$artist_dir" ] && artist_dir="Unknown Artist"

    IS_DSD=0; IS_ISO=0
    case "$fext_lower" in
        dsf|dff) IS_DSD=1 ;;
        iso) IS_ISO=1 ;;
    esac

    # Track number from a leading "01 - ", "01. ", "01 " filename prefix
    track=""
    case "$fbase" in
        [0-9][0-9]" "*|[0-9][0-9]"."*|[0-9][0-9]"-"*)
            track=$(printf '%s' "$fbase" | cut -c1-2)
            ;;
    esac

    # Real embedded tags first (native zs_tags reader) — international-standard
    # metadata; folder-derived values above remain as fallback for untagged files.
    TAG_RATE=""; TAG_BITS=""; TAG_DUR=""
    if [ -x "$ZS_TAGS_BIN" ]; then
        TAGS=$("$ZS_TAGS_BIN" "$fpath" 2>/dev/null)
        case "$TAGS" in
            *"|"*"|"*"|"*)
                OLDIFS=$IFS; IFS='|'
                set -f
                set -- ${TAGS}"|__END__"
                set +f
                IFS=$OLDIFS
                [ $# -ge 2 ] && [ -n "$1" ] && fbase="$1"
                [ $# -ge 3 ] && [ -n "$2" ] && album_dir="$2"
                [ $# -ge 4 ] && [ -n "$3" ] && artist_dir="$3"
                [ $# -ge 5 ] && [ -n "$4" ] && track="$4"
                [ $# -ge 6 ] && case "$5" in ''|*[!0-9]*) ;; *) TAG_RATE="$5" ;; esac
                [ $# -ge 7 ] && case "$6" in ''|*[!0-9]*) ;; *) TAG_BITS="$6" ;; esac
                [ $# -ge 8 ] && case "$7" in ''|*[!0-9]*) ;; *) TAG_DUR="$7" ;; esac
                ;;
        esac
    fi

    E_PATH=$(sqlesc "$fpath")
    E_NAME=$(sqlesc "$fname")
    E_TITLE=$(sqlesc "$fbase")
    E_ALBUM=$(sqlesc "$album_dir")
    E_ARTIST=$(sqlesc "$artist_dir")
    E_TRACK=$(sqlesc "$track")

    echo "INSERT OR REPLACE INTO SONG (PATH,NAME,TITLE,ALBUM,ARTIST,TRACK,IS_DSD,IS_ISO,ADD_TIME,SAMPLE_RATE,BIT_PER_SAMPLE,DURATION) VALUES ('$E_PATH','$E_NAME','$E_TITLE','$E_ALBUM','$E_ARTIST','$E_TRACK',$IS_DSD,$IS_ISO,$NOW,${TAG_RATE:-44100},${TAG_BITS:-16},${TAG_DUR:-0});" >> "$SQL_BATCH"
done

# The while ran in a pipeline subshell — execute its SQL file from the parent
if [ -s "$SQL_BATCH" ]; then
    echo "COMMIT;" >> "$SQL_BATCH"
    sqlite3 "$DB_NEW" < "$SQL_BATCH" 2>/dev/null
fi

# Search index & extra indexes rebuilt in one set-based pass
sqlite3 "$DB_NEW" "INSERT OR REPLACE INTO SONG_SEARCH (ID, NORM_TEXT)
    SELECT ID, lower(coalesce(nullif(TITLE,''), NAME, '') || ' ' || coalesce(ARTIST, '') || ' ' || coalesce(ALBUM, '')) FROM SONG;
CREATE INDEX IF NOT EXISTS idx_song_dsd ON SONG(IS_DSD);
CREATE INDEX IF NOT EXISTS idx_song_samplerate ON SONG(SAMPLE_RATE);" 2>/dev/null

# Preserve MY_LOVE favorites & RECENT_PLAY history from existing active DB
if [ -f "$DB_PATH" ]; then
    E_OLD_DB=$(sqlesc "$DB_PATH")
    HAS_LOVE=$(sqlite3 "$DB_PATH" "SELECT 1 FROM sqlite_master WHERE type='table' AND name='MY_LOVE';" 2>/dev/null)
    HAS_REC=$(sqlite3 "$DB_PATH" "SELECT 1 FROM sqlite_master WHERE type='table' AND name='RECENT_PLAY';" 2>/dev/null)
    if [ "$HAS_LOVE" = "1" ]; then
        if ! sqlite3 "$DB_NEW" "ATTACH DATABASE '$E_OLD_DB' AS old_db;
            INSERT OR IGNORE INTO MY_LOVE (PATH,NAME,TITLE,ALBUM,ARTIST,GENRE,DISC,TRACK,IS_CUE,IS_ISO,IS_DSD,OFFSET,DURATION,ADD_TIME,SAMPLE_RATE,BIT_PER_SAMPLE,CHANNELS,BIT_RATE)
            SELECT PATH,NAME,TITLE,ALBUM,ARTIST,GENRE,DISC,TRACK,IS_CUE,IS_ISO,IS_DSD,OFFSET,DURATION,ADD_TIME,SAMPLE_RATE,BIT_PER_SAMPLE,CHANNELS,BIT_RATE FROM old_db.MY_LOVE;
            DETACH DATABASE old_db;" 2>/dev/null; then
            log "failed to preserve MY_LOVE from $DB_PATH — aborting swap"
            exit 1
        fi
    fi
    if [ "$HAS_REC" = "1" ]; then
        if ! sqlite3 "$DB_NEW" "ATTACH DATABASE '$E_OLD_DB' AS old_db;
            INSERT OR IGNORE INTO RECENT_PLAY (SONG_ID,PATH,PLAY_TIME)
            SELECT SONG_ID,PATH,PLAY_TIME FROM old_db.RECENT_PLAY;
            DETACH DATABASE old_db;" 2>/dev/null; then
            log "failed to preserve RECENT_PLAY from $DB_PATH — aborting swap"
            exit 1
        fi
        sqlite3 "$DB_NEW" "UPDATE RECENT_PLAY
            SET SONG_ID = (SELECT s.ID FROM SONG s WHERE s.PATH = RECENT_PLAY.PATH)
            WHERE EXISTS (SELECT 1 FROM SONG s WHERE s.PATH = RECENT_PLAY.PATH);" 2>/dev/null || true
    fi
fi

COUNT=$(sqlite3 "$DB_NEW" "SELECT COUNT(*) FROM SONG;" 2>/dev/null)
if [ "${COUNT:-0}" -gt 0 ] 2>/dev/null; then
    # Mark this library as built by the tag-aware indexer (schema & provenance markers)
    SRC_UUID=""
    [ -f "$LAST_UUID_FILE" ] && SRC_UUID=$(tr -d '\r\n' < "$LAST_UUID_FILE" 2>/dev/null)
    E_UUID=$(sqlesc "$SRC_UUID")
    sqlite3 "$DB_NEW" "CREATE TABLE IF NOT EXISTS LIBRARY_META (KEY TEXT PRIMARY KEY, VALUE TEXT);
        INSERT OR REPLACE INTO LIBRARY_META VALUES ('schema_version','1.0');
        INSERT OR REPLACE INTO LIBRARY_META VALUES ('tag_ver','2');
        INSERT OR REPLACE INTO LIBRARY_META VALUES ('indexed_at','$NOW');
        INSERT OR REPLACE INTO LIBRARY_META VALUES ('song_count','$COUNT');" 2>/dev/null
    if [ -n "$E_UUID" ]; then
        sqlite3 "$DB_NEW" "INSERT OR REPLACE INTO LIBRARY_META VALUES ('source_uuid','$E_UUID');" 2>/dev/null
    fi
    sync
    mv -f "$DB_NEW" "$DB_PATH" 2>/dev/null && DB_NEW=""
    # Refresh counts.cache beside DB and clear stale caches
    COUNTS_STR=$(sqlite3 "$DB_PATH" "SELECT count(distinct ALBUM)||'|'||count(distinct ARTIST)||'|'||count(*)||'|'||coalesce(sum(case when SAMPLE_RATE > 48000 or BIT_PER_SAMPLE > 16 or IS_DSD = 1 then 1 else 0 end),0)||'|'||coalesce(sum(case when IS_DSD = 1 then 1 else 0 end),0) FROM SONG;" 2>/dev/null)
    if [ -n "$COUNTS_STR" ]; then
        printf '%s' "$COUNTS_STR" > "$(dirname "$DB_PATH")/counts.cache" 2>/dev/null || true
        rm -f /dev/shm/counts.cache /tmp/counts.cache /usr/data/fiio/counts.cache 2>/dev/null || true
    fi
    # Avoid replacing /usr/data/fiio/db/song.db with a USB symlink that crash-loops mq_ui on USB-less boot
    if [ "$FLASH_DB_LINK" != "/usr/data/fiio/db/song.db" ]; then
        case "$DB_PATH" in
            "$MUSIC_DIR"*)
                if [ -d "$(dirname "$FLASH_DB_LINK")" ] || mkdir -p "$(dirname "$FLASH_DB_LINK")" 2>/dev/null; then
                    ln -snf "$DB_PATH" "$FLASH_DB_LINK" 2>/dev/null || true
                fi
                ;;
        esac
    else
        [ -L /usr/data/fiio/db/song.db ] && rm -f /usr/data/fiio/db/song.db 2>/dev/null || true
    fi
    log "indexed $COUNT tracks from $MUSIC_DIR into $DB_PATH (atomic swap done)"
else
    log "no tracks found — keeping previous library intact"
fi
