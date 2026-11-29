#!/usr/bin/env python3
import sys, os, mutagen
from mutagen.flac import FLAC
from mutagen.mp4 import MP4

try:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 10000000  # 10 MP limit to prevent OOM decompression bombs
    from io import BytesIO
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

def write_and_thumbnail(data_or_file, out_file):
    os.makedirs(os.path.dirname(out_file), exist_ok=True)
    is_bytes = isinstance(data_or_file, (bytes, bytearray))
    
    if is_bytes:
        with open(out_file, 'wb') as f:
            f.write(data_or_file)
    else:
        with open(data_or_file, 'rb') as sf, open(out_file, 'wb') as df:
            df.write(sf.read())

    if HAS_PIL:
        try:
            fname = os.path.basename(out_file)
            if fname.startswith(('trk_', 'alb_')):
                thumb_name = 'thumb_' + fname[4:]
            else:
                thumb_name = 'thumb_' + fname
            thumb_path = os.path.join(os.path.dirname(out_file), thumb_name)
            
            if is_bytes:
                im = Image.open(BytesIO(data_or_file))
            else:
                im = Image.open(data_or_file)
                
            if im.mode in ('RGBA', 'LA', 'P'):
                im = im.convert('RGB')
            im.thumbnail((240, 240), Image.Resampling.LANCZOS)
            im.save(thumb_path, 'JPEG', quality=82, optimize=True)
        except Exception:
            pass

def extract_to_file(audio_path, out_file):
    if not audio_path or not os.path.exists(audio_path):
        return False
        
    candidates = [audio_path] if os.path.isfile(audio_path) else []
    folder = audio_path if os.path.isdir(audio_path) else os.path.dirname(audio_path)
    
    # 1. Search folder for standard image files first
    if os.path.exists(folder):
        std_names = ['cover.jpg', 'folder.jpg', 'front.jpg', 'cover.png', 'folder.png', 'front.png', 'cover.jpeg', 'folder.jpeg', 'album.jpg', 'artwork.jpg']
        files_map = {f.lower(): f for f in os.listdir(folder)}
        for s in std_names:
            if s in files_map:
                src_img = os.path.join(folder, files_map[s])
                try:
                    write_and_thumbnail(src_img, out_file)
                    return True
                except Exception:
                    pass
                    
        # Check for any single image file
        any_imgs = [f for f in os.listdir(folder) if f.lower().endswith(('.jpg', '.jpeg', '.png')) and not f.startswith('.')]
        if any_imgs:
            src_img = os.path.join(folder, any_imgs[0])
            try:
                write_and_thumbnail(src_img, out_file)
                return True
            except Exception:
                pass
                
        # Gather audio files in the folder for embedded cover extraction
        for f in os.listdir(folder):
            if f.lower().endswith(('.flac', '.mp3', '.m4a', '.dsf', '.dff', '.wav', '.aiff', '.ape')):
                full = os.path.join(folder, f)
                if full not in candidates:
                    candidates.append(full)
            if len(candidates) >= 5:
                break
                
    # 2. Extract embedded tags from candidates
    for path in candidates:
        try:
            mf = mutagen.File(path)
            if not mf:
                continue
            data = None
            if isinstance(mf, FLAC) and mf.pictures:
                data = mf.pictures[0].data
            elif hasattr(mf, 'tags') and mf.tags:
                if hasattr(mf.tags, 'getall'):
                    pics = mf.tags.getall('APIC')
                    if pics and pics[0].data:
                        data = pics[0].data
                if not data:
                    for k in mf.tags.keys():
                        if k.startswith('APIC') or k.startswith('covr'):
                            v = mf.tags[k]
                            if hasattr(v, 'data'):
                                data = v.data
                            elif isinstance(v, (bytes, bytearray)):
                                data = bytes(v)
                            elif isinstance(v, list) and v and isinstance(v[0], (bytes, bytearray)):
                                data = bytes(v[0])
                            if data and len(data) > 100:
                                break
            elif isinstance(mf, MP4) and mf.tags and 'covr' in mf.tags:
                covers = mf.tags['covr']
                if covers:
                    data = bytes(covers[0])
                    
            if data and len(data) > 100:
                write_and_thumbnail(data, out_file)
                return True
        except Exception:
            continue
            
    return False

if __name__ == '__main__':
    if len(sys.argv) < 3:
        sys.exit(1)
    target_path = sys.argv[1]
    output_cache_path = sys.argv[2]
    ok = extract_to_file(target_path, output_cache_path)
    sys.exit(0 if ok else 1)
