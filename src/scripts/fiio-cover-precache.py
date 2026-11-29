#!/usr/bin/env python3
import sqlite3, os, hashlib, time, subprocess, sys, importlib.util

DB_PATH = os.environ.get("DB_PATH", "/usr/data/fiio/db/song.db")
CACHE_DIR = os.environ.get("COVER_CACHE_DIR", "/www/covers" if os.path.isdir("/www") else "/var/www/html/covers")
os.makedirs(CACHE_DIR, exist_ok=True)

if not os.path.exists(DB_PATH):
    sys.exit(0)

# Import cover extraction engine in-process to avoid expensive subprocess spawning
extract_to_file = None
script_dir = os.path.dirname(os.path.abspath(__file__))
extract_candidates = [
    os.path.join(script_dir, "fiio-cover-extract.py"),
    "/usr/local/bin/fiio-cover-extract.py",
    "/usr/data/fiio/scripts/fiio-cover-extract.py"
]
for candidate in extract_candidates:
    if os.path.isfile(candidate):
        try:
            spec = importlib.util.spec_from_file_location("fiio_cover_extract", candidate)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if hasattr(mod, "extract_to_file"):
                extract_to_file = mod.extract_to_file
                break
        except Exception:
            pass

conn = sqlite3.connect(DB_PATH)
c = conn.cursor()
c.execute("""
    SELECT min(PATH), coalesce(nullif(ALBUM,''), nullif(NAME,''), 'Unknown')
    FROM SONG
    WHERE PATH IS NOT NULL
    GROUP BY coalesce(nullif(ALBUM,''), nullif(NAME,''));
""")
rows = c.fetchall()
conn.close()

print(f"Pre-caching covers for {len(rows)} unique albums...")
count = 0
extracted = 0

for p, alb in rows:
    if not p or not os.path.exists(p):
        continue
    thash = hashlib.md5(p.encode('utf-8')).hexdigest()[:16]
    thumb_file = os.path.join(CACHE_DIR, f"thumb_{thash}.jpg")
    trk_file = os.path.join(CACHE_DIR, f"trk_{thash}.jpg")
    
    if os.path.exists(thumb_file) and os.path.getsize(thumb_file) > 100:
        continue
        
    try:
        success = False
        if extract_to_file is not None:
            success = extract_to_file(p, trk_file)
        else:
            ok = subprocess.run(['/usr/local/bin/fiio-cover-extract.py', p, trk_file], timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            success = (ok.returncode == 0)

        if success:
            extracted += 1
        count += 1
        if count % 20 == 0:
            # Yield CPU to audio daemon
            time.sleep(0.05)
    except Exception:
        continue

print(f"Pre-caching complete! Processed {count} albums, newly extracted {extracted} covers.")
