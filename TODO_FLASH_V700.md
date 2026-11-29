# TODO — FLASH V700 (handoff cho phiên sau / zCode)

> Ghi: 2026-11-12 tối · Cập nhật **2026-11-15**: re-flash live thành công bằng audit-fixed tools · Trạng thái: **V700 (md5 rootfs `40631e37`) chứa FIX F1 "tự revert về NAA" ĐÃ CHẠY TRÊN THIẾT BỊ · verified end-to-end 2 reboots · ONLINE tại 192.168.1.30 (DHCP)**

---

## 0b.  CẬP NHẬT 2026-11-15 — re-flash + fix F1 (đọc cái này trước)

- **Báo cáo người dùng "hay bị chuyển mode về NAA" = 3 tầng lỗi** (chi tiết: SECURITY_AUDIT_V700_FLASH_TOOLS.md §6):
  1. `api.cgi` persistence `case "$MODE:$TARGET_ID"` không match → xóa `audio_mode` → seed ghi lại `naa`.
  2. Watchdog `case 8|11) NAA_WANTED=1` blanket — squeezelite cũng ghi DB=11 → reboot là watchdog tự start NAA.
  3. AirPlay bị remap `TARGET_ID 5→1` + `get_work_mode` không có engine-truth cho airplay → UI báo nhầm mode.
  Cả 3 đã fix, 19/19 test suite PASS, **verified live**: chọn BT → reboot → vẫn BT (không NAA); chọn NAA → reboot → watchdog tự khôi phục NAA.
- **Bài học lớn (persistent shadow-copies):** flash firmware mới KHÔNG tự cập nhật các file persistent — `/usr/data/fiio/scripts/` (bind-mount đè `/usr/local/bin/`) và `/usr/data/fiio/www_patch/cgi-bin/api.cgi` (bind-mount đè `/www/cgi-bin/api.cgi`) giữ bản cũ. **Sau mỗi lần flash có đổi script/api.cgi phải live-deploy bản mới vào 2 chỗ đó** (đã làm cho watchdog `663559d3` + api.cgi `6ed7f8d3`).
- **Artifact mới trong repo** (đã whitelist .gitignore): `rec_v700.squashfs` (recovery audit-fixed, generator `tools/make_recovery_v700.py`), `v700_rootfs.squashfs`, `xImage_v700`. Zip mới md5 `76847f05…`; zip cũ (11-12) archive `…_preF1fix_20261112.zip`.
- **Device giờ DHCP**: hiện `192.168.1.30` (mDNS `sr11.local` follow). Tools flash đều có `--device-ip/--host-ip`.
- **Quy tắc mới:** lệnh `reboot` trên device PHẢI đi qua `run_cmd` (marker) — gửi raw + đóng socket ngay = reboot thất bại âm thầm (đã gặp live).
- **2026-11-15 — NAA discovery fail (HQPlayer không thấy SR11) — 2 nguyên nhân chồng nhau:**
  1. `fiio-system-tune.sh` cũng bị persistent shadow như watchdog — fix ARP-flux (`arp_ignore=1/announce=2`) **chưa bao giờ chạy thật trên máy** dù nằm trong squashfs. Đã live-deploy `b6438bc5` vào `/usr/data/fiio/scripts/` + chạy ngay. **Luật: mọi script đổi trong squashfs đều phải live-deploy vào `/usr/data/fiio/scripts/`.**
  2. `naa-sr11d` kẹt state sau khi client đứt giữa handshake (`closed during handshake`) → ngừng trả lời discovery mãi (daemon sống nhưng điếc). Fix: restart backend (`fiio-naa-backend.sh start` sau `killall naa-sr11d`) → log lại `[NAA-DISC] Sent single discovery XML reply` = đã hồi. **Luật: HQPlayer không thấy SR11 → restart NAA backend, rồi Cmd+Q + mở lại HQPlayer.**
  - Kiểm chứng nhanh từ Mac: `echo 'payload' | nc -u -w2 192.168.1.30 43210` với payload `<networkaudio><discover version="X">network audio</discover></networkaudio>` — device phải reply XML `name="FiiO SR11"`.
- **2026-11-15 (buổi chiều) — AUDIT "chuẩn quốc tế" NAA + KHÓA CỨNG transport/DAC hot-swap:**
  - *Verdict protocol:* discovery/getdevices/getformats/start/trigger-16B/teardown khớp protocol v5 mà HQPlayer Desktop 5 chấp nhận (capture golden + pcap stock V640 = raw push + ACK-only, không có trigger app-level để so). Trigger `buffer_fill` (fill-ratio) verified đang phát 384k/32 với 0 xrun — không đổi semantics vì đang đúng.
  - *DAC hot-swap:* daemon re-scan registry+ALSA trên MỖI getdevices/getformats/start; `fiio-dac-detect.sh daemon` cập nhật `/run/fiio/dac.json` mỗi 2s (atomic write); rút DAC giữa chừng → EPIPE/stall 5s → teardown pipeline → HQPlayer tự reconnect; status quay về DISCOVERABLE. Đổi DAC = bấm phát lại ở HQPlayer là xong.
  - *5/5 script persistent trên device khớp md5 repo* (system-tune, watchdog, naa-backend, dac-detect, airplay-detect-dac) — rủi ro shadow-copy đã đóng.
  - **Self-heal watchdog (mới)**: `naa_selfheal_check()` chạy mỗi cycle (đặt ĐẦU watchdog_cycle — các lối return sớm Ethernet/WiFi-active không còn bỏ qua nó): mode=naa + daemon sống + KHÔNG session ESTABLISHED + probe discovery localhost không thấy naa.log tăng → `fiio-naa-backend.sh restart`; kèm guard hồi sinh dac-detect daemon. 6/6 unit test (tests/test_naa_selfheal.py).
  - **md5 mới sau rebuild (guard vào squashfs cho fresh flash):** zip `0c93076d…` · rootfs `24b4b36f…` · rec_v700 `0acb0bad…` (host 192.168.1.29) · watchdog src `37929efa…`. Thiết bị hiện tại KHÔNG cần flash lại — persistent copy đã chạy guard (md5 37929efa), boot sau vẫn giữ.
- **2026-11-15 (tối) — AIRPLAY SESSION TAKEOVER + MERGE 2 ENTRY (báo cáo người dùng "chuyển airplay về lại NAA" + "nền không tĩnh" + "2 tên AirPlay"):**
  - *Gốc rễ:* macOS Sound picker chọn AirPlay KHÔNG qua web UI → audio_mode vẫn "naa" + naa-sr11d vẫn sống → UI báo NAA + 2 engine giành DAC (nhiễu nền). Arbiter có event airplay_start/stop nhưng shairport-sync.conf KHÔNG wire hook (airplay-detect-dac.sh regen conf không có on-start).
  - *Fix 1 — session takeover:* wire hook on-start/on-stop vào airplay-detect-dac.sh + build template; arbiter airplay_start giờ: audio_mode=airplay + DB WORK_MODE=5 + STOP NAA backend (DAC exclusive — hết dual-engine nhiễu); naa_start: kill session shairport cũ + audio_mode=naa. Verified live: takeover + return qua kmsg.
  - *Fix 2 — merge 2 entry:* vendor "FIIO SR11" (_raop) chết hẳn nhờ **sửa stub libnoavahi đúng tận gốc**: .so cũ là static-PIE → loader uClibc từ chối âm thầm (maps=0, LD_PRELOAD vô dụng suốt từ trước!) → rebuild zig `-shared -nostdlib` + **patch 2 byte .MIPS.abiflags (fp_abi=2/FPXX, cpr=6) khớp vendor** → stub interpose thật (maps=5) → avahi_client_new=NULL → vendor entry biến mất khỏi picker (verified dns-sd). Entry của mình rename "FIIO SR11 AirPlay" → **"FIIO SR11"** (watchdog publish + airplay-detect-dac template + build).
  - *Bài học mount:* /usr/local/bin là squashfs RO — arbiter/backends/dac-detect/airplay-detect-dac thiếu trong danh sách per-file bind-mount của watchdog → live-deploy không tới nơi. Đã thêm 5 script vào loop.
  - *md5 rebuild V700.2-final:* zip `f10501ab…` · rootfs `e5db3735…` · rec_v700 `168b1de8…` · watchdog `5dd1a2b0…` · arbiter `9bfd95df…` · libnoavahi (patched abiflags) — fresh flash mang đủ toàn bộ.
  - **2026-11-15 (đêm) — ĐO "NỀN KHÔNG TĨNH" + share-readiness:**
    - *Digital chain pristine:* DAC = **ASYNC USB Audio** (Feedback Format 16.16, Momentary freq khóa 384000), 0 USB error, single writer, bit-perfect S32_LE/384k → nhiễu nền KHÔNG phải digital, nằm ở domain analog/EMI/nguồn.
    - *A/B EMI:* WiFi radio đã tắt (wlan0 down) + suppress auto-reconnect 1h qua `/dev/shm/fiio_wifi_retry_ts` (SHM_DIR thật = `/dev/shm`, KHÔNG phải `/dev/shm/fiio`). Chờ tai người dùng A/B: tĩnh hơn = WiFi EMI (lock permanently trong system-tune); không đổi = domain DAC/nguồn USB (phần cứng).
    - *Chú ý watchdog:* `hotspot_auto=true` → ensure_wifi_station sẽ re-up WiFi theo timestamp throttle (đã kênh 1h).
    - *Share-readiness audit (trước push GitHub):* quét secrets/PII toàn repo — KHÔNG có password/PII dạng nghiêm trọng; MAC thật chỉ còn trong docs + 1 chỗ hardcode đã dynamic hóa: **watchdog deviceid TXT giờ đọc MAC eth1 runtime** (trước đây hardcode MAC máy owner → firmware không portable giữa các máy SR11). Repo 238MB pack, file lớn nhất 75MB < limit 100MB GitHub. md5 mới sau rebuild: zip `f5da28ce…` · rootfs `0eb13689…` · rec_v700 `f88a848c…`.
  - **2026-11-15 (đêm, tiếp) — WIFI RADIO POLICY (fix thiết kế "tắt cứng WiFi"):** câu hỏi owner "tắt wifi lỡ user xài wifi sao" → policy mới `"wifi_radio_policy"` trong fiio_config.json: `"always"` (default — WiFi-first users KHÔNG bị ảnh hưởng gì) | `"ethernet_standby"` (radio tắt khi eth1 live, tự bật khi rút dây — không bao giờ mất wireless fallback). Áp trong fiio-system-tune.sh (link state) + watchdog tôn trọng policy (skip station maintenance/rescue khi eth1 live). Owner máy này = ethernet_standby. 4/4 unit test mới (tests/test_wifi_radio_policy.py). **Bẫy đã gặp:** watchdog đọc `$CONFIG_FILE` = `/etc/fiio_config.json` factory (không có key!) — helper phải check `/usr/data/fiio/config/` TRƯỚC. md5: zip `aa23c8fd…` · rootfs `ca5365ee…` · rec_v700 `f913284f…` · watchdog `7ec4350a…`.
  - **2026-11-15 (đêm, mode matrix) — SQUEEZELITE REVERT + BOOT-TIME PATH:** matrix 7 mode: local/bt/dlna/airplay/roon PASS sạch (persistence + engine-truth airplay  dù DB=1 remap); squeezelite FAIL (audio_mode stale "naa" + reported mix). 3 nguyên nhân xếp lớp: (1) binary squeezelite KHÔNG tồn tại — engine = VENDOR mq_player spawn ở WORK_MODE 9/11 (không phải custom binary!); (2) api.cgi zs_apply_mode: engine start fail → `exit 0` nhảy qua persistence → audio_mode đứng im (fix: async fallthrough — persistence luôn chạy, sync mode giữ exit cho tests); (3) **fiio-apply-config boot-recovery**: check binary /usr/data/bin/squeezelite (không tồn tại, engine vendor spawn SAU khi apply-config chạy) → rm audio_mode + DB=1 MỖI BOOT (fix: bỏ rm-fallback squeeze branch — backend tự resolve, giữ owner mode). **Bài học lớn:** apply-config chạy từ squashfs TRƯỚC khi watchdog mount persistent copies → live-deploy không với tới boot-time code → bắt buộc flash rootfs mới (V700.4).
  - **2026-11-15 (đêm, cuối) — SPLIT-BRAIN CONFIG CLOBBER (root cause cuối cùng của mọi "revert"):** `fiio-apply-config.sh` sync `/etc/fiio_config.json` (factory) đè `/usr/data/fiio/config/fiio_config.json` (persistent owner config) MỖI LÚC CHẠY (boot + watchdog cycle) khi 2 file khác nhau → mọi owner setting (wifi_radio_policy...) bị reset về factory. Fix: 3 dòng sync (fiio_config/mpd/asound) → **seed-only** (chỉ copy khi persistent THIẾU — fresh flash); apply-config + api.cgi giờ ưu tiên đọc persistent config; api.cgi thêm MODE_SEQ serialization (chuyển mode nhanh liên tiếp = stale workers tự abort tại checkpoint, last-intent-wins — race test 5 switch liên tiếp PASSED); get/save_fiio_config hiển thị + preserve wifi_radio_policy (shell-grep path hoạt động KHÔNG cần python). **Canary verified: ethernet_standby SURVIVES reboot + watchdog cycles, wlan0 down đúng policy.** md5 V700.5: zip `2751c8fd…` xem manifest · rootfs `3f3880d1…` · rec_v700 `1d23c3b2…` — ĐÃ FLASH lên thiết bị. Suite 22/22.
  - ** SAVE-STATE (15/11 khuya) — BỮA MAI LÀM TIẾP THEO THỨ TỰ:**
    1. `for t in tests/test_*.py; do python3 "$t" >/dev/null 2>&1 && echo OK || echo FAIL: $t; done` — **suite chưa chạy lại sau merge 0ee5d21** (merge naa-sr11d streaming fixes từ remote — naa_control.c/naa_discovery.c = bản golden; protocol test đã update theo).
    2. `git push origin main` — **merge đã giải quyết divergence** (remote có 8 commits naa fixes; local 51+merge). Trước đó push bị reject vì divergence — ĐỪNG force-push, merge đã xử lý .
    3. Checklist test thật (cần thiết bị): cắm lại USB DAC → HQPlayer Cmd+Q → nghe A/B nền tĩnh (WiFi đang OFF theo policy ethernet_standby); BT phone test; LMS server test squeezelite; AirPlay picker → "FIIO SR11".
    4. LCD: idle giờ SILENT (màn hình stock rate+volume) — zs_displayd mới md5 `158620a1` đã live; mq_ui label mode-11 vẫn "NAA" (nếu anh vẫn thấy NAA trên màn mode → revert lcd_naa_patch, 5 phút).
    5. AirPlay session: **entry fallback 40ED ĐÃ KHÔNG TÁI XUẤT HIỆN sau boot sạch V700.7 (17/11 verified)** — hiện chỉ còn 1 entry `_airplay "FIIO SR11"` (dns-sd verified sau reboot). Binary-patch mq_player CHỈ cần nếu entry quay lại (hướng dẫn §0b). Còn lại: buffer/latency tuning, test AirPlay playback thật.
    - **Device IP giờ DHCP: 192.168.1.86** (đổi từ .30 — mDNS sr11.local luôn follow). USB DAC đã cắm lại (registry present:true, card 1) — NAA tự re-scan khi HQPlayer connect (getformats).
    - md5 V700.7 (đã flash + bit-perfect): zip `faaccc3d…` · rootfs `a786497e…` · rec_v700 `7a991eb7…` · zs_displayd `158620a1…` · naa-sr11d golden `3aab6b0a…`.
  - **2026-11-17 — NEW GOLDEN naa-sr11d `17ffec8d` (validated live) — fix gốc "HQPlayer không thấy device":**
    - *Bệnh thật:* golden cũ `3aab6b0a` join multicast ONCE lúc boot — daemon start TRƯỚC DHCP cấp IP → join fail âm thầm → điếc multicast discovery vĩnh viễn (unicast vẫn trả lời = giả khỏe; self-heal guard unicast cũng không phát hiện). HQPlayer list trống dù mọi check khác xanh.
    - *Giải pháp:* merged source (b27ac88 "auto multicast refresh") đã có re-join mỗi 5s — build mipsel mới `17ffec8d`, protocol suite PASS, deploy + verify: IGMP eth1 có C70000E0 + C700C0EF (LƯU Ý: /proc/net/igmp little-endian — pattern đúng là C7…, không phải E0… như các lần check sai trước), multicast từ Mac đến → daemon nhận + reply (verified naa.log), full NAA path start result="1" + trigger 16B .
    - *Provenance:* golden cũ KHÔNG tái lập từ source nào (36 builds quét — xem CHANGELOG) → binary mới = golden mới validated live; cũ retire.
    - *md5 V700.8 (đã flash + bit-perfect):* zip `8abf0cd0…` · rootfs `0996359d…` · rec_v700 `739a1cef…` (--host 192.168.1.87) · naa-sr11d `17ffec8d…`.
    - ** V700.8 RETIRED — binary mới gây streaming regression (17/11):** HQPlayer connect + start OK nhưng **tự abort sau ~983KB** (reproduced bằng burst-test client `tools/burst_test_hqplayer.py` — 3.9MB rồi BrokenPipe). Root cause: binary mới (merged source) báo **ring-fill thật (0→0.98)** trong trigger 16B; HQPlayer throttle theo fill → ring full → không drain kịp → HQPlayer abort. **Golden cũ `3aab6b0a` reply fill=0.000 luôn** → HQPlayer pump thoải mái (Nov 15 đã nghe 384k/32). **V700.9 ĐÃ FLASH: golden restored** (`d0c6b9a9` bit-perfect) + watchdog tự heal thêm **IGMP membership check** (`C70000E0` thiếu = restart backend — fix deafness join-once của golden ở script level, không đụng binary). md5 V700.9: zip `2d4658aa…` · rootfs `d0c6b9a9…` · rec `cb94d374…` · watchdog `3a56417f…`. Binary experimental `17ffec8d` giữ ở `/tmp` + merge source — KHÔNG deploy cho tới khi pacing theo netbuftime (TODO phiên 31/10: binary `074559b5` SHANLING checkout — checkout đó bị ghi đè binary 3aab6b0a, pacing source chưa commit!) được port + validate. **Bài học: validate streaming bằng burst-test trước khi thay golden.**
    - *Device IP giờ `.86`, Mac `.87` — HTTP server restart trên .87:8765.*
  - ** BLOCKER (21/11 sáng): USB DAC ĐÃ RÚT KHỎI MÁY** — registry `present:false`, USB tree không có DAC, NAA primary fallback = internal codec sr11. **Play không ăn vì KHÔNG CÓ DAC output qua USB.** Không có USB disconnect event trong kmsg của boot này (DAC mất TRƯỚC boot) → rút vật lý (hoặc dây lỏng). **Fix: cắm lại USB DAC** → dac-detect daemon tự re-detect (verified 15/11 & 17/11 sáng) → NAA getformats re-scan → HQPlayer re-handshake. Cơ chế hot-swap đầy đủ đã verified 15/11.
  - *Còn lại cho phiên AirPlay:* test AirPlay playback thật từ iPhone/Mac (hooks fire khi session thật), noise floor đo lại sau khi exclusive-arbitration chạy, qualitas buffer/latency tuning.
  - ** OPEN — vendor entry fallback (phát hiện cuối phiên):** stub avahi chết đúng thiết kế, nhưng shairport 1.1.2 embedded trong mq_player có **fallback mDNS riêng (không qua avahi)** → entry `_raop._tcp 40ED98132054@FIIO SR11` vẫn xuất hiện (MAC thật của eth1). Tên trùng 100% với entry AirPlay-2 của mình ("FIIO SR11") — macOS có thể gộp theo tên (cần user xác nhận trên picker). Nếu không gộp: **phiên sau patch binary mq_player** — kill hàm register embedded (GOT/string xref `_raop._tcp` @ vaddr 0x69b43c; ghidra thiếu native decompiler cho darwin/arm64 + NAN2008 gate → cần RE thủ công hoặc ghidra mips lane khác). Patch target: hàm register của embedded backend → `li v0,0; jr ra` (return success-không-advertise, không respawn loop). KHÔNG patch libavahi-client (avahi-publish-service của mình cũng dùng nó).

- Bảng md5 đầy đủ: SECURITY_AUDIT_V700_FLASH_TOOLS.md §7.

---

## 0.  KẾT QUẢ FLASH THỰC TẾ (2026-11-12 21:48)

Thiết bị **FiiO SR11 đã được nạp thành công Firmware ZenStream V700** qua kênh Autonomous Recovery Flasher:
- **Phân vùng Main OS RootFS:** `/dev/mtd2` (128MB) nạp SquashFS V700 (59,580,416 bytes), MD5 `313981b22b8671703371f9824e9655d0` (bit-perfect read-back).
- **Phân vùng Kernel:** `/dev/mtd1` (8MB) nạp Kernel V700 (4,014,144 bytes), MD5 `66e17c032ba3bd79f6bb4223f76c20ec` (bit-perfect read-back).
- **Phân vùng Boot:** `ota:kernel` (active).
- **Xác nhận phiên bản chạy thực tế:** `cat /etc/product_version/version.in` = `700`.
- **Dịch vụ hoạt động:**
  - `naa-sr11d` + `zs_displayd` (LCD nhãn NAA).
  - AirPlay 2: `shairport-sync 4.3.4 soft-float` (port 5050) + `nqptp` + mDNS quảng bá `FIIO SR11 AirPlay`.
  - Vendor AirPlay bị vô hiệu hoá triệt để qua `mq_player_wrap` + `libnoavahi.so`.
  - Cơ chế chống ARP-flux (`arp_ignore=1`, `arp_announce=2`, metric `eth1=10`) chạy tự động trong kernel.

---

## 1. ĐÃ XONG — bản firmware V700 sẵn sàng

- **File:** `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` (71 MiB)
- **MD5:** `21724d2a4628118356b1b33eaa3dba13`
- **SHA-256:** `570566b284485c137633886f75167d55d8765d5337d5c88274e975cb54b6a1ec`
- **Build script:** `build_v700_ota.py` (reproducible, macOS-native, tự verify)
- Đã verify 100%: 10/10 file khớp golden md5 (naa-sr11d `3aab6b0a`, shairport-sync 4.3.4 soft-float `0e78510c`, watchdog `7dae8754`, naa-backend `485bbb3a`, alsa_min.conf `72c1e5c4`, libnoavahi `c7192050`, mq_player_wrap `280a6a0c`, mq_ui patch `bbea88a4`...), shell syntax OK, hash-chain OTA 88/88 khớp.

**Nội dung V700 (đóng vào squashfs + seed `/usr/data` lần đầu boot):**
- NAA daemon `naa-sr11d` (384k/32) · AirPlay 2 `shairport-sync 4.3.4 soft-float` · `nqptp` · `alsa_min.conf` · `libnoavahi.so` + `mq_player_wrap` (vô hiệu hoá vendor AirPlay) · watchdog self-heal · web UI + api.cgi · busybox-mod · seed script `/usr/project/zenstream-seed.sh` · fiio_init.sh patch · mq_ui LCD "NAA".

---

## 2. BLOCKER — vì sao chưa flash được

Thiết bị **đang chạy ngon** (mDNS vẫn quảng bá NAA + AirPlay 2) nhưng **không kết nối được qua TCP**.

**Nguyên nhân gốc rễ = ARP-flux:**
- SR11 có **2 interface cùng subnet 192.168.1.x**: `eth1` (LAN Ethernet, MAC `40:ed:98:13:20:54`, IP 221) + `wlan0` (WiFi, MAC `54:78:c9:63:e2:1c`, IP 222).
- Linux với 2 interface cùng subnet → kernel **trả lời ARP bằng SAI MAC** (lúc WiFi, lúc LAN, hoán đổi liên tục).
- Hệ quả: Mac lưu sai MAC → mọi TCP (telnet 23 / http 80 / NAA 43210 / AirPlay 5050) đều `No route to host`, dù **mDNS + ARP vẫn sống**.

**Triệu chứng nhận diện (đã xác minh):**
```bash
# Trên Mac:
arp -a | grep -iE "40:ed:98|54:78:c9"
# -> cả 2 IP 221 & 222 đều trỏ về 54:78:c9 (MAC WiFi) = ARP-flux
nc -v 192.168.1.221 23   # -> "No route to host"
```

**Lịch sử:** đây là bệnh cũ ở save-state 3 (TODO_NAA_SILENCE.md), zCode từng fix tay bằng `ip route ... metric 10/200` nhưng **QUÊN LƯU VÀO SCRIPT** → sau khi cúp nguồn là tái phát.

---

## 3. ĐÃ VÁ — ARP-flux prevention đã đưa vào V700

Đã thêm vào `src/scripts/fiio-system-tune.sh` (chạy lúc boot + mỗi chu kỳ watchdog):

```sh
if [ -d /sys/class/net/eth1 ] && [ -d /sys/class/net/wlan0 ]; then
    echo 1 > /proc/sys/net/ipv4/conf/all/arp_ignore
    echo 2 > /proc/sys/net/ipv4/conf/all/arp_announce
    ip route replace 192.168.1.0/24 dev eth1 metric 10
    ip route replace 192.168.1.0/24 dev wlan0 metric 200
fi
```

→ **Sau khi flash V700, bệnh ARP-flux sẽ KHÔNG BAO GIỜ tái phát** (fix chạy tự động mỗi boot). Đây là điểm khác biệt so với mọi bản OTA cũ (V640/V678 không có fix này).

---

## 4. QUY TRÌNH FLASH (cho phiên sau)

### Bước 0 — Chạm được vào thiết bị (gỡ ARP-flux tạm thời)

Vì ARP-flux làm mất kết nối nên **phải chạm được vào máy trước** (chicken-and-egg). Thử theo thứ tự:

1. **Kiểm tra đèn LED cổng LAN trên SR11** — phải SÁNG/NHÁY. Nếu tắt: cắm lại dây LAN thật chặt, thử dây khác, thử cổng khác trên router.
2. **Cúp nguồn "sạch"**: rút điện 60 giây → cắm lại → chờ 3 phút.
3. Nếu vẫn ARP-flux, chạy trên **Mac** (cần mật khẩu sudo của chủ máy):
   ```bash
   sudo route -n flush; sudo arp -d -a
   # rồi ping để trigger ARP lại; nếu vẫn sai MAC thì:
   sudo arp -s 192.168.1.221 40:ed:98:13:20:54   # ép đúng MAC Ethernet
   ```
4. **Ưu tiên dùng cổng LAN (221)** vì Ethernet ổn định hơn WiFi cho việc flash.

### Bước 1 — Flash full OTA V700

**Cách A (khuyến nghị — web UI Local Update):**
1. Mở trình duyệt → `http://192.168.1.221` (hoặc `http://sr11.local`).
2. System Settings → Firmware Update → **Local Update** → chọn `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` → Upgrade.
3. Máy tự flash (rootfs + kernel) rồi reboot (~2 phút).

**Cách B (telnet + HTTP):**
```bash
# Trên Mac: mở HTTP server chứa zip
cd "/Users/letulong/Desktop/ZCODE-FIIO SR11/FiiO-SR11-ZenStream"
python3 -m http.server 8765 &
# Trên thiết bị (telnet root/root @ 192.168.1.221):
mkdir -p /tmp/ota_pkg
wget -q -O /tmp/ota_pkg/v700.zip http://<MAC_IP>:8765/FiiO_SR11_ZenStream_V700_Custom_OTA.zip
cd /tmp/ota_pkg && unzip -o v700.zip
# zip giải nén ra: ota_config.in + main_os/ota_v700/...  → dùng thư mục main_os/ota_v700
/etc/ota_bin/local_ota_update.sh /tmp/ota_pkg
# (nếu local_ota_update.sh đòi thư mục chứa ota_config.in thì trỏ đúng thư mục cha)
reboot
```

**Cách C (Lab — run_autonomous_lan_flash.py) — RETIRED 22/11 (N71, chủ máy: "Xóa đi"):** tool + make_recovery_auto.py đã XÓA (erase-then-stream không read-back); dùng autonomous_flash_v700.py:
Cần telnet trước (Phase 1) + direct Ethernet 192.168.137.x (Phase 2). Chỉ dùng khi A/B không được.

### Bước 2 — Verify sau flash

- `cat /etc/product_version/version.in` → phải ra `700`.
- NAA: HQPlayer phát 384k/32 (nhớ **Cmd+Q + mở lại HQPlayer** sau khi restart naa-sr11d).
- AirPlay: Mac picker thấy **"FIIO SR11 AirPlay"** (KHÔNG chọn "FIIO SR11" — vendor).
- telnet `root/root` @ `sr11.local` còn sống.

---

## 5. FILE + MD5 GOLDEN (kiểm tra đức tin)

| File | MD5 |
|---|---|
| `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` | `21724d2a4628118356b1b33eaa3dba13` |
| `src/naa-sr11d/naa-sr11d` | `3aab6b0aa6f70c07a8d16287f5a24806` |
| `src/scripts/fiio-naa-backend.sh` | `485bbb3abe688b43757bad54bcb684fc` |
| `src/scripts/fiio-wifi-watchdog.sh` | `7dae8754de6e20f875873d78aa274651` |
| `src/scripts/fiio-system-tune.sh` | `b6438bc5f861c296fcbc08ece7a6ef7f` (có fix ARP-flux) |
| `src/airplay/alsa_min.conf` | `72c1e5c4f3e5b87b7e829fc410532b2b` |
| `src/airplay/libnoavahi.so` | `c71920505dde99911db67c9ea2310363` |
| `src/airplay/mq_player_wrap` | `280a6a0cd79e7080d6fa1de3968fa66a` |

---

## 6. LƯU Ý VẬN HÀNH (đừng tái phạm)

1. **Luật cũ còn hiệu lực:** cấm `printf %f` trong mọi code MIPS (X2000 soft-float) — xem TODO_NAA_SILENCE.md.
2. **Restart naa-sr11d → phải Cmd+Q + mở lại HQPlayer** trên Mac (HQPlayer không tự hồi socket NAA chết).
3. **Transfer file lớn** lên máy: `killall mq_player` trước (giải phóng ~119MB RAM), check `df -h /usr/data`.
4. **Sau flash V700, mọi custom sống trong squashfs + seed `/usr/data`** — không cần live-deploy lại; live-deploy chỉ để cập nhật nóng sau này.
5. **BT LDAC + Menu mode LCD (nút xoay)** vẫn là backlog, chưa làm.
