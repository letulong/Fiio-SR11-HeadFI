# FULL AUDIT REPORT — ZenStream V700.10 (đêm 15→21/11/2026)

> Mục đích: tài liệu audit standalone cho reviewer độc lập (MUSE AUDIT / người / AI khác).
> Mọi kết luận đều kèm lệnh verify lại được. Trạng thái device: **V700.10 đã flash, bit-perfect ×2**.

---

## 1. SYSTEM OVERVIEW (kiến trúc chạy thật trên SR11)

```
┌─ HQPlayer (Mac, NAA client) ──TCP 43210──► naa-sr11d (golden 3aab6b0a) ──► aplay ──► USB DAC (card1)
│
├─ AirPlay 2 sender (Mac/iPhone) ──► shairport-sync 4.3.4 :5050 (watchdog-kept) ──► cùng USB DAC
│
├─ LMS/Lyrion server (LAN) ──► vendor squeezelite (trong mq_player, WORK_MODE 9) ──► DAC
│
├─ vendor modes (BT/DLNA/Roon/Local) ──► mq_player vendor stack (WORK_MODE 1/2/4/6)
│
└─ web UI api.cgi (/www/cgi-bin/api.cgi) ── điều phối mode qua DB WORK_MODE + /usr/data/fiio/audio_mode
     ├── zs_apply_mode: persistence (raw $MODE) → MODE_SEQ checkpoints → engines start/stop
     ├── watchdog daemon: self-heals (dbus/avahi/nqptp/shairport/NAA autostart/dedup/IGMP)
     └── fiio-audio-arbiter.sh: airplay_start/stop takeover, squeezelite_start/stop events
```

**Config system (SAU fix split-brain)**:
- `/usr/data/fiio/config/fiio_config.json` = LIVE owner config (authoritative)
- `/etc/fiio_config.json` = factory defaults (squashfs) — chỉ seed khi persistent thiếu
- Readers ưu tiên live: watchdog, system-tune, zs_displayd; api.cgi get/save = live (fixed)
- `fiio-apply-config.sh` sync = seed-only (never clobber)

**Audio modes → DB WORK_MODE + engines**:
| Mode | audio_mode | DB | Engine |
|---|---|---|---|
| local | local | 1 | vendor local |
| bt | bt | 2 | vendor BT |
| dlna | dlna | 4 | vendor DLNA |
| airplay | airplay | 1 (remap 5→1 chủ đích) | shairport-sync 4.3.4 (vendor stack chết, vô hình) |
| roon | roon | 6 | vendor Roon |
| naa | naa | 11 | naa-sr11d golden 3aab6b0a |
| squeezelite | squeezelite | **9** (native) | vendor squeezelite (spawn trong mq_player) |

---

## 2. FINDINGS & FIXES — đầy đủ, kèm evidence

### F1 ( đã fix): Mode persistence — "tự revert về NAA"
- **3 tầng lỗi**: (1) api.cgi persistence `case "$MODE:$TARGET_ID"` không match nhánh số → xóa audio_mode; (2) watchdog blanket `8|11 → NAA autostart` đè lựa chọn squeezelite; (3) airplay remap 5→1 + get_work_mode không có engine-truth airplay.
- **Fix**: persistence switch trên raw `$MODE` (aliases + numeric); watchdog DB=11 phân engine theo audio_mode (squeezelite có autostart riêng — lần đầu); get_work_mode engine-truth airplay.
- **Evidence**: matrix 7 mode PASS; BT/NAA/squeezelite persistence qua reboot thật; `tests/test_fiio_work_mode.py` 8/8.

### F2 ( đã fix): Config split-brain clobber
- `fiio-apply-config.sh` sync factory `/etc` đè persistent `/usr/data` **mỗi lần chạy** (boot + watchdog cycle) → mọi owner setting (wifi_radio_policy...) reset về factory.
- **Fix**: 3 dòng sync (fiio_config/mpd/asound) → **seed-only** (chỉ copy khi persistent thiếu); api.cgi cả get+save ưu tiên live persistent config.
- **Evidence**: canary `canary_probe` flip→"always" ×2 qua reboot trước fix; **ethernet_standby SURVIVES flash+boot+watchdog cycles sau fix** (verified 2 chu kỳ flash liên tiếp).

### F3 ( đã fix): mq_player instance leak — 7 chồng chất
- Nhiều nguồn spawn (vendor init, fiio_init, per-switch handler, per-save apply-config) + không ai dọn instance cũ. Mỗi instance ~135MB VSZ + AirPlay-1 receiver thread.
- **Fix**: watchdog dedup guard — giữ NEWEST (start tick cao nhất), SIGKILL phần còn lại.
- **Evidence**: 7 → 1 verified live; boot V700.10 mới = MQ=1 ngay từ đầu (dedup trong squashfs).

### F4 ( đã fix): LCD label sai cho airplay + squeezelite
- AirPlay burst vẽ "LOCAL" (remap 5→1 trước khi vẽ); squeezelite hiển thị "NAA" (DB=11 trùng label patch của naa).
- **Fix**: LCD burst capture `LCD_TARGET` pre-remap; squeezelite → vendor-native DB=9 (LCD label LMS gốc).
- **Evidence**: code review + live switch verified; user xác nhận visual pending.

### F5 ( đã fix): LCD idle badge "NAA" che màn hình stock
- zs_displayd vẽ "  NAA  " + heartbeat re-assert 5s khi idle → che màn hình stock (rate+volume) vĩnh viễn.
- **Fix**: idle branch SILENT — vendor stock screen (bit rate + volume) hiện through; `lcd_rate=true` opt-in cho overlay rate đàm phán thật.
- **Evidence**: host --once 5/5 paths (idle=silent, playing=vendor, lcd_rate=384K, squeezelite=LMS, vendor=silent) + device --once silent; user visual pending.

### F6 ( đã fix ở script level): NAA discovery deafness (join-once)
- Golden naa-sr11d join multicast ONCE lúc startup; start trước DHCP → join fail âm thầm → điếc multicast vĩnh viễn, unicast probe vẫn OK (giả khỏe).
- **Fix (script level)**: watchdog IGMP membership guard — `C70000E0` thiếu trong /proc/net/igmp (LITTLE-ENDIAN! pattern sai ban đầu = false zero) → restart backend.
- **Đã thử fix binary**: rebuild từ merged source (có re-join 5s sẵn) → **streaming regression** (F7) → binary RETIRED, giữ `#ifdef ZS_FLOW_PACING` cho phiên sau.
- **Evidence**: IGMP verified C70000E0+C700C0EF trên eth1 sau deploy; multicast discover nhận+reply (naa.log); burst test start result=1 + trigger 16B .

### F7 ( RETIRED — binary pacing gây abort, needs cross-gdb)
- Binary rebuild từ merged source: HQPlayer connect+start OK nhưng **tự abort sau ~983KB** (reproduced deterministically bằng `tools/burst_test_hqplayer.py`: 3.9MB rồi device đóng connection).
- **Root cause theo dữ liệu**: binary mới báo ring-fill thật (0→0.98) trong trigger 16B; HQPlayer throttle theo fill → ring 4-8MB không drain kịp (consumer paced realtime) → daemon wedge/teardown. Golden cũ báo fill=0.000 luôn → HQPlayer pump free → stream ổn.
- **Giữ lại**: `#ifdef ZS_FLOW_PACING` trong source (deferred triggers + netbuftime target + ring 8MB) — phiên sau cần **cross-gdb mipsel** hoặc burst-test harness trên host có paced sink để debug đúng, rồi mới promote.
- **Lưu ý**: ring ETIMEDOUT fix (F-ET) GIỮ LẠI — 20ms no-signal là trường hợp bình thường, không fatal.

### F8 ( đã fix): Flasher double-fault — flash nhầm artifact cũ
- Phase-3 reboot = raw sendall → fail âm thầm (device không reboot) → flasher báo SUCCESS nhầm, NAND giữ bản cũ + boot flag chỉ vào recovery mới.
- Preflight chỉ so SIZE → artifact stale cùng size lọt qua.
- **Fix**: phase-3 reboot qua run_cmd (marker method); preflight cross-check md5 vs `rec_v700_manifest.json` (stale không thể lọt).
- **Evidence**: rebuild → flash → mtd2 read-back bit-perfect ×2; manifest cross-check in preflight log.

### F9 ( đã fix): CI đỏ từ tháng 10 (giấu 3 tuần vì chỉ pass local)
- 2 protocol tests build naa-sr11d-host: daemon spawn `aplay` thật — CI có aplay nhưng chết ngay (không ALSA device) → start fail → tests đỏ. Mac không có aplay → pass local = đỏ bị che.
- **Fix**: test harness cài stub `aplay` (drain stdin) + `chrt` đúng args (stub đầu tiên shift sai → exec "85" chết — đã fix).
- **Evidence**: CI run `44079682647` success sau khi đỏ liên tiếp từ 29/10; suite 22/22 local.

### F10 ( đã fix): www_patch live-deploy EBUSY trap
- Bind-mount gắn theo INODE — `mv` file mới lên www_patch source = inode mới nhưng mount vẫn trỏ inode cũ → live-deploy vô hiệu + `mv` EBUSY trên mount source.
- **Fix**: watchdog remount-on-content-mismatch (cmp) cho api.cgi + index.html; deploy method = in-place `cat >` (giữ inode).
- **Evidence**: md5 /www/cgi-bin/api.cgi = new (6bbafcd7) sau in-place deploy; watchdog cmp block added.

### F11 ( đã fix): mq_player dedup — xem F3 (trùng, gộp)
- (F3 = mq_player dedup; giữ đánh số liên tục trong commits.)

### F12 ( open — theo dõi): AirPlay-1 fallback entry
- Entry `_raop 40ED98132054@FIIO SR11` (embedded mDNS fallback của mq_player) **không tái xuất hiện sau boot sạch V700.7** (verified dns-sd 17/11). Nếu tái phát: binary-patch mq_player theo hướng dẫn TODO §0b.

### F13 ( known-by-design): api không auth mặc định
- poweroff/shutdown/reboot/wifi_connect qua API LAN không auth (web_auth opt-in C5) — chủ trương LAN tin cậy, đã document trong SECURITY.md. Flag cho reviewer share.

### F14 ( cosmetic): device clock NTP-synced (2026 ) sau khi có Ethernet; log timestamps giờ có nghĩa.

---

## 3. LMS/SQUEEZELITE MODE — trạng thái chi tiết (audit riêng theo yêu cầu)

| Thành phần | Trạng thái | Verify |
|---|---|---|
| Mode switch/persist/reboot (DB=9 native) |  | `sqlite3 ... "SELECT WORK_MODE..."` = 9 sau reboot |
| LCD label |  native LMS label (hết nhầm NAA) | user visual |
| Vendor engine spawn |  mq_player spawns squeezelite (SQ-UP at boot) | `pidof squeezelite` |
| Watchdog autostart |  SQUEEZE_WANTED path (DB=11 legacy) + vendor native DB=9 | kmsg |
| apply-config boot-recovery |  không còn rm audio_mode (F1-related fix) | code + live |
| Backend monitor (adaptive SlimProto) |  chạy khi không có binary | `pgrep -f fiio-squeezelite-backend` |
| **Audio streaming end-to-end** |  **UNTESTABLE — KHÔNG có LMS server trên LAN** (scanned 3483/9000 × 254 IPs) | cần Lyrion server |
| Binary squeezelite standalone |  KHÔNG tồn tại (V678 limitation; engine = vendor) | — |
| avahi `_slimproto._tcp` advertisement | → ĐÃ GỠ (sai nghĩa — advertise device làm LMS server) | dns-sd |

---

## 4. VERIFY COMMANDS (reviewer chạy lại được)

```bash
# 0. Device reachable (IP DHCP — luôn resolve qua mDNS)
dscacheutil -q host -a name sr11.local | grep ip_address

# 1. NAND integrity (V700.10 rootfs, size 59580416)
python3 - << 'EOF'
import sys; sys.path.insert(0,'tools')
import autonomous_flash_v700 as af, hashlib, os
s = af.connect_telnet('192.168.1.84', timeout=8)   # IP có thể đổi — dùng mDNS
sz = os.path.getsize('v700_rootfs.squashfs')
local = hashlib.md5(open('v700_rootfs.squashfs','rb').read()).hexdigest()
out,_ = af.run_cmd(s, f'head -c {sz} /dev/mtd2 | md5sum', deadline=180)
import re; dev = re.search(r'([0-9a-f]{32})', out).group(1)
print('mtd2:', dev, '| local:', local, '|', '' if dev==local else '')
EOF

# 2. Suite
for t in tests/test_*.py; do python3 "$t" >/dev/null 2>&1 && echo OK || echo "FAIL: $t"; done | sort | uniq -c

# 3. OTA integrity
python3 tools/verify_ota_zip.py FiiO_SR11_ZenStream_V700_Custom_OTA.zip

# 4. Mode persistence (sau reboot)
telnet 192.168.1.84   # root/root
cat /usr/data/fiio/audio_mode; sqlite3 /usr/data/fiio/db/sysconfig.db "SELECT WORK_MODE FROM SYSCONFIG WHERE ID=1;"
curl -s -H 'X-Requested-With: ZenStream' 'http://192.168.1.84/cgi-bin/api.cgi?action=get_work_mode'

# 5. NAA discovery multicast (HQPlayer phải đang MỞ)
python3 - << 'EOF'
import socket
q = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><discover version="Signalyst HQPlayer Desktop 5">network audio</discover></networkaudio>\x00'
rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); rx.settimeout(5); rx.bind(('0.0.0.0',0))
import struct
for g in ('224.0.0.199','239.192.0.199'):
    t = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    t.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 4)
    t.sendto(q, (g, 43210)); t.close()
try:
    d, a = rx.recvfrom(4096)
    print('REPLY:', b'name="FiiO SR11"' in d)
except socket.timeout:
    print('NO REPLY — daemon điếc, restart: fiio-naa-backend.sh restart')
EOF

# 6. IGMP membership (LITTLE-ENDIAN hex!)
grep -E "C70000E0|C700C0EF" /proc/net/igmp   # trên device qua telnet

# 7. mq_player dedup (phải = 1)
pidof mq_player | wc -w

# 8. AirPlay entry (1 _airplay, 0 _raop FIIO)
dns-sd -B _airplay._tcp local   # Ctrl-C
dns-sd -B _raop._tcp local      # Ctrl-C
```

---

## 5. OPEN ITEMS (cho phiên sau — thứ tự ưu tiên)

1. **User visual/ear tests**: DAC replug  done; LCD idle stock screen; AirPlay playback thật từ Mac/iPhone; BT phone test; LMS server (cần cài Lyrion trên LAN); nghe A/B WiFi on/off.
2. **40ED fallback entry**: không tái phát sau boot sạch V700.7+ (verified). Nếu tái phát: binary-patch mq_player — hướng dẫn đầy đủ TODO §0b (string xref `_raop._tcp` @ vaddr 0x69b43c).
3. **Pacing port (ZS_FLOW_PACING)**: code sẵn trong source (compiled out). Cần: cross-gdb mipsel (segfault without log — suspect pending_flag stack pointer) HOẶC burst-test harness có paced sink trên host. Sau khi pin down → burst-test validate → promote thành golden mới.
4. **naa-sr11d provenance**: golden cũ 3aab6b0a KHÔNG tái lập từ source (36 builds quét) — binary = artifact of record; golden mới (nếu có) phải burst-test validate trước khi promote.
5. **AirPlay buffer/latency tuning** (sau khi playback thật ổn).
6. **GitHub repo hygiene** (optional): 75MB shairport binary + 71MB zip + 59MB squashfs — cân nhắc Git LFS hoặc GitHub Releases nếu repo phình.

---

## 6. COMMITS (đã push origin/main)

```
418bcbb fix(lms): mq_player instance dedup guard + remove misleading _slimproto advertisement
5b31cf2 docs: V700.5 config split-brain root cause + canary verification notes
121529a feat(lcd): idle NAA no longer paints a badge - stock vendor screen shows through
a5b4308 fix(naa): revert runtime to golden streaming semantics - paced build segfaults without a log
266edd2 docs: USB DAC physically absent - NAA playback blocker (replug required)
24ce061 revert(naa): restore golden 3aab6b0a - new binary caused HQPlayer streaming abort
1edd23a feat(naa): new golden naa-sr11d 17ffec8d - multicast auto-refresh fixes discovery deafness
7fd0ad0 fix(ci): fake chrt dropped only one arg - the child died before reaching the stub aplay
116d797 fix(ci): deterministic aplay/chrt stubs in naa protocol test harness
58e1948 docs: fallback AirPlay entry did not reappear after clean V700.7 boot
ec306b8 merge + docs (save-state)
8cac250 feat(v700): mode-persistence deep fix + AirPlay session takeover + single AirPlay entry + flash tools hardening
... (50+ commits tổng)
```

---

## 7. DEVICE STATE SNAPSHOT (ngay trước commit tài liệu này)

- **Version**: 700 (V700.10, rootfs `0d842472` bit-perfect ×2)
- **Mode**: naa (audio_mode=naa, DB=11, NAA-UP)
- **USB DAC**: cắm lại, registry `present:true` card 1, NAA re-scan ready (getformats dynamic)
- **WiFi radio**: DOWN (ethernet_standby — EMI hygiene, A/B listening pending)
- **mq_player**: 1 instance (dedup guard)
- **Engines**: naa-sr11d + shairport-sync + zs_displayd UP; vendor AirPlay-1 receiver UNADVERTISED (stub neutralizer + không fallback entry)
- **Known quirk**: HQPlayer cần Cmd+Q sau reboot device (luật số 2)
