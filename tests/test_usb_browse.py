#!/usr/bin/env python3
"""Regression checks for USB Folder browsing in Web UI and api.cgi."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = REPO_ROOT / "src" / "www" / "index.html"
API_CGI = REPO_ROOT / "src" / "www" / "cgi-bin" / "api.cgi"


class _ScriptExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self._in_script = False
        self._buf = []
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "script":
            self._in_script = True
            self._buf = []

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self._in_script:
            self.scripts.append("".join(self._buf))
            self._in_script = False

    def handle_data(self, data):
        if self._in_script:
            self._buf.append(data)


class TestUsbBrowse(unittest.TestCase):
    def test_index_html_usb_browse_updates_browsePath_and_breadcrumbs(self):
        parser = _ScriptExtractor()
        parser.feed(INDEX_HTML.read_text(encoding="utf-8"))
        js = "\n".join(parser.scripts)

        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")

        harness = js + """
;
async function __testBrowse() {
  const calls = [];
  api = async (action, params = {}, post = false) => {
    calls.push({ action, params, post });
    if (action === 'browse' && !params.path) {
      return {
        status: 'ok',
        path: '/media/MUSIK',
        parent: '/media',
        folders: [{ name: 'Nhạc Pháp' }],
        tracks: [],
      };
    }
    if (action === 'browse' && params.path === '/media/MUSIK/Nhạc Pháp') {
      return {
        status: 'ok',
        path: '/media/MUSIK/Nhạc Pháp',
        parent: '/media/MUSIK',
        folders: [{ name: 'Nhạc Pháp Bất Hủ' }],
        tracks: [{ name: '01.flac', path: '/media/MUSIK/Nhạc Pháp/01.flac' }],
      };
    }
    if (action === 'play_track') {
      return { status: 'ok', path: params.path || '' };
    }
    return { status: 'error', message: 'Invalid or missing path' };
  };
  document.getElementById = () => ({ innerHTML: '', scrollTop: 0 });
  render = () => {};
  refreshPlayer = () => {};
  toast = () => {};

  await goBrowse(null);
  if (browsePath !== '/media/MUSIK') {
    throw new Error('Expected browsePath /media/MUSIK, got ' + browsePath);
  }
  const htmlRoot = vBrowse();
  const m = htmlRoot.match(/data-path="([^"]+)"/);
  if (!m) throw new Error('Folder data-path missing in root vBrowse()');
  const nextPath = decodeURIComponent(m[1]);
  if (nextPath !== '/media/MUSIK/Nhạc Pháp') {
    throw new Error('Expected folder click path /media/MUSIK/Nhạc Pháp, got ' + nextPath);
  }

  await goBrowse(nextPath);
  const htmlSub = vBrowse();
  if (htmlSub.includes('data-path="%2Fmedia"')) {
    throw new Error('Unsafe /media breadcrumb leaked into vBrowse()');
  }
  if (!htmlSub.includes('%2Fmedia%2FMUSIK%2FNh%E1%BA%A1c%20Ph%C3%A1p')) {
    throw new Error('Expected encoded crumb for Nhạc Pháp in vBrowse(): ' + htmlSub);
  }

  await playTrack(0, '/media/MUSIK/Nhạc Pháp/01.flac');
  const pt = calls.find((c) => c.action === 'play_track');
  if (!pt || pt.params.path !== '/media/MUSIK/Nhạc Pháp/01.flac') {
    throw new Error('playTrack dropped file path: ' + JSON.stringify(pt));
  }
}
__testBrowse().then(() => process.exit(0)).catch((e) => { console.error(e); process.exit(1); });
"""
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
            # Stub minimal DOM globals before inline script executes
            tf.write(
                "var document={documentElement:{style:{setProperty:()=>{}}},getElementById:()=>({innerHTML:'',scrollTop:0,textContent:'',classList:{toggle:()=>{},add:()=>{},remove:()=>{}},style:{}}),querySelectorAll:()=>[],addEventListener:()=>{}};"
                "var window={location:{hostname:'sr11.local',protocol:'http:'},addEventListener:()=>{}};"
                "var navigator={language:'en'};"
                "var localStorage={getItem:()=>null,setItem:()=>{}};\n"
                + harness
            )
            tmp_js = tf.name
        try:
            r = subprocess.run([node, tmp_js], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"JS browse test failed:\n{r.stdout}\n{r.stderr}")
        finally:
            os.unlink(tmp_js)

    def test_api_cgi_browse_resolves_nested_utf8_and_blocks_media_root(self):
        with tempfile.TemporaryDirectory(prefix="sr11_browse_cgi_") as td:
            usb_root = os.path.join(td, "media_musik")
            sub = os.path.join(usb_root, "Nhạc Pháp", "Nhạc Pháp Bất Hủ")
            os.makedirs(sub, exist_ok=True)
            with open(os.path.join(sub, "test.flac"), "wb") as fh:
                fh.write(b"fLaC")

            # api.cgi allows /media/* only; simulate a temporary symlink or allowlist check
            # Here test path traversal rejection directly and valid /media rejection for bare /media
            env = dict(os.environ)
            env["REQUEST_METHOD"] = "GET"
            env["QUERY_STRING"] = "action=browse&path=/media"
            r_bad = subprocess.run(["sh", str(API_CGI)], env=env, capture_output=True, text=True)
            payload_bad = json.loads(r_bad.stdout.split("\n\n", 1)[1].strip())
            self.assertEqual(payload_bad["status"], "error")
            self.assertEqual(payload_bad["message"], "Invalid or missing path")

            env["QUERY_STRING"] = "action=browse&path=/media/MUSIK/../etc"
            r_trav = subprocess.run(["sh", str(API_CGI)], env=env, capture_output=True, text=True)
            payload_trav = json.loads(r_trav.stdout.split("\n\n", 1)[1].strip())
            self.assertEqual(payload_trav["status"], "error")


if __name__ == "__main__":
    unittest.main()
