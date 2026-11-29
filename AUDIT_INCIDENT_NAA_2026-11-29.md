# INCIDENT LOG — "NAA kẹt không chơi được" + Bluetooth (29/11/2026) — dành cho Antigravity audit

**Viết bởi:** zcode (session 29/11) · **Device:** FiiO SR11 ZenStream V700 · IP hiện tại **192.168.1.32** (DHCP, trước đây .84) · MAC `40:ed:98:13:20:54`
**Mục đích:** bản ghi đầy đủ, evidence verbatim, các giả thuyết đã test/bỏ, các thay đổi đã deploy — để **Antigravity audit độc lập** mà không cần đoán lại.
**Quy tắc đứng (nhắc lại):** SR11 CHỈ LÀ TRANSPORTER — DAC/AMP ngoài phạm vi chẩn đoán chất âm.

---

## 1. TIMELINE 29/11 (mọi commit đã push GitHub main)

| Giờ (+07) | Commit / sự kiện | Nội dung |
|---|---|---|
| sáng | `6836160` | Batch 2h: zs_tags N115/N5/N7/N10/N11 (ASAN-verified), scope: **giữ nguyên mọi mode** (quyết owner) |
| ~12:00 | `e2b34e1` | Deploy zs_tags lên máy (IP mới .32); 24/24 md5 on-device |
| chiều | `9c8b653` | **N118 v1** — BT session arbitration trigger theo **A2DP connection** |
| chiều | `a1400b1` | **N118 v2** — trigger theo STREAM event (bap.log offset tailer) |
| chiều | — | **INCIDENT: owner "NAA LỖI KẸT KO CHƠI ĐC"** (do v1/v2 auto-steal — xem §3) |
| chiều | `0a0d066` | **N118 v3 (hiện hành) — NO auto-steal** + simulated-client verification: daemon+DAC PASS 100% |
| tối | `b1869de`, `accfd7e` (23/11) | Batch 2g/2f trước đó: N116 graceful shutdown (self-pipe/poll), N73 anchors… |

 **Trung thực:** trong ngày 29/11 golden NAA KHÔNG đổi (giữ `0430dcef` từ 23/11); nhưng watchdog + api.cgi + zs_tags đã thay đổi và deploy nhiều lần (v1→v2→v3). Mọi thay đổi đều đã commit; KHÔNG có thay đổi lậu ngoài git.

## 2. SYMPTOM (owner report)

1. "a đang phát thử bluetooth k đc kìa" — BT từ Mac không phát được
2. Sau các fix BT: **"NAA LỖI KẸT KO CHƠI ĐC"** → "bấm play vẫn bị kẹt ko play đc"
3. Khi hỏi chi tiết: **"Play nhưng bị Stuck"** (HQPlayer Desktop treo khi bấm play) · Backend setting: **"Không rõ"**

## 3. CHUỖI SỰ CỐ BT → NAA (nguyên nhân gốc do zcode — nhận trách nhiệm)

### 3.1 BT diagnose (đúng)
BT stack sống hoàn toàn: `brcm_patchram_plus` (BCM4345C5 firmware) · hci0 `UP RUNNING` · bluetoothd (plugin a2dp) · bluealsa `--profile=a2dp-sink --codec=ldac` · Mac "Macbook Long" (BC:D0:74:63:7C:A6) `Connected: yes` qua A2DP.
Nhưng: (a) máy đang NAA (chiếm DAC); (b) `bluealsa-aplay` (/usr/bin, có sẵn) **không chạy** ⇒ không ai kéo PCM từ bluealsa ra DAC; (c) lần spawn đầu → `Couldn't open PCM: Device or resource busy` (transport kẹt) — **restart bluealsa sạch ngay**.

### 3.2 N118 v1 (SAI — đã rút)
Trigger theo **A2DP connection** → Mac để BT nối suốt ngày ⇒ không thể ở NAA idle. Đã rút.

### 3.3 N118 v2 (SAI — đã rút, gây incident NAA)
Trigger theo **STREAM event** ("Creating PCM worker"/"Starting PCM loop" trong /tmp/bap.log, byte-offset tailer). **Race với HQPlayer:** owner bấm play NAA → HQPlayer connect/initialize → nếu BT stream event fire trước khi session ESTABLISHED → watchdog **stop NAA giữa chừng** → HQPlayer treo. Owner: "NAA LỖI KẸT".

### 3.4 N118 v3 (HIỆN HÀNH — an toàn)
**KHÔNG có auto mode-switching.** Watchdog chỉ: (a) giữ `bluealsa-aplay -D plughw:<registry DAC> 00:00:00:00:00:00` chạy luôn (idle không mở DAC ⇒ không chồng lấn); (b) self-heal transport kẹt (aplay log "Couldn't open PCM" ×4 dòng cuối → restart bluealsa stack); (c) BT playback = **chọn mode BT trong Web UI** (worker stop các engine khác như mọi mode). Vị trí code: `src/scripts/fiio-wifi-watchdog.sh` block "6c-3. Bluetooth stack care (N118 v3...)".

## 4. EVIDENCE VERBATIM — NAA incident (29/11, device 192.168.1.32)

### 4.1 Trạng thái lúc kẹt (sau các fix BT)
```
mode: naa          DB WORK_MODE: 11
naa-sr11d PID: 15381 (alive)
shairport-sync: chạy (listener, by design)      mq_player: 1
bluealsa-aplay PID 2264 (listener idle)          BT pcm: (Mac đã ngắt)
naa-status.json: state CONFIGURED, client 192.168.1.31, rx_bytes 0
```

### 4.2 naa.log — session TRƯỚC restart backend (HQPlayer ĐÃ stream ~1MB rồi đóng)
```
[NAA-CTRL] netbuftime requested=1 -> flow-control target 300 ms (921600 bytes)
[NAA-CTRL] Stream socket closed by client 192.168.1.31:51891 (rx=983072 bytes)
Aborted by signal Terminated...                      ← backend restart của zcode giết giữa stream
[NAA-MAIN] Released audio ownership -> idle
[NAA-CTRL] Client 192.168.1.31:51891 disconnected
```
983,072 bytes ≈ 2.8s audio @44.1k/32/2ch ⇒ **pipeline từng render được** trước khi bị restart.

### 4.3 naa.log — session SAU restart (HQPlayer connect đầy đủ, NHƯNG KHÔNG CÓ `start`)
```
[NAA-CTRL] HQPlayer client connected from 192.168.1.31:51892
[NAA-CTRL] Audio socket receive buffer granted: 786432 bytes (256 ms @ 384k/32b)
[NAA-CTRL] Sent 16-byte challenge to 192.168.1.31:51892 (csum=0xed)
[NAA-CTRL] Handshake verified! Received 80-byte client token from 192.168.1.31:51892
[NAA-CTRL] Received (117 bytes): ...type="initialize" version_req="5"...
[NAA-CTRL] Sent initialize OK reply for device 'hw:CARD=DAC,DEV=0'
[NAA-CTRL] Received (98 bytes): ...type="getformats"...
[NAA-CTRL] Sent dynamic getformats reply for 'hw:CARD=DAC,DEV=0' (9 PCM rates, 0 DSD rates)
... (chỉ còn keepalive 25s/lần — KHÔNG BAO GIỜ có type="start")
```
Ghi chú connection sau này: `:52038` — connect + handshake + getdevices/initialize/getformats đầy đủ (log dòng 1158–1161+), worker `recv(fd=7)` block chờ — vẫn không có start.

### 4.4 Thread/fd forensics (PID 1693)
```
threads: 3  (main poll_schedule_timeout · discovery __skb_recv_datagram · worker sk_wait_data=recv fd7)
fd table: 0/1/2 → /dev/null + naa.log · fd3 socket:[331939] (LISTEN 43210) ·
          fd4/6 pipe:[331940] (stop-pipe N116) · fd5 socket:[331723] (51892 cũ) ·
          fd7 socket:[401349] (=52038, ESTABLISHED trong /proc/net/tcp)
syscall main: poll(pfds[2], -1) — bình thường
syscall worker 4266: recv(fd=7, len=0xfff) — chờ lệnh tiếp theo
```
⇒ Daemon accept+spawn worker+handshake 52038 đầy đủ; **HQPlayer không gửi start**.

### 4.5 DAC format evidence (USB DAC "HIFI Audio", idVendor 262a)
```
/proc/asound/cards: 0 [sr11] onboard · 1 [DAC] USB-Audio HIFI Audio
registry /run/fiio/dac.json: present:true, alsa_device hw:CARD=DAC,DEV=0
stream0 altsets: S16_LE · S24_3LE   (KHÔNG khai S32; 0× DSD)
aplay hw test: S16_LE  · S24_LE (convert warning) · **S32_LE raw  (không lỗi)**
getformats reply: 9 PCM rates × bits {16,24}; dsd="0"; initial_format volume="-13.000000" (hardcode từ trước)
```

## 5. DECISIVE TEST — simulated HQPlayer client từ Mac (script ở §8)

Chạy FULL protocol vào máy thật `192.168.1.32:43210`:
```
1. handshake OK
2. getdevices: True | DAC: True
3. initialize: True
4. getformats: True | bits24: True
5. start reply trong 0.08s: True (start PCM 44100/32/2 stream="pcm")
6. stream 1s OK, trigger 16B: True
7. stop: True
=== PIPELINE HOÀN CHỈNH CHẠY ĐƯỢC TRÊN DAC THẬT ===
```
⇒ **Daemon + DAC + registry + mọi fix (N35/N36/N98/N102/Z10) hoạt động end-to-end.** Thủ phạm không nằm ở máy.

## 6. ROOT CAUSE ASSESSMENT (cần Antigravity đối chiếu)

**Assessment của zcode:** HQPlayer Desktop (client 192.168.1.31) kẹt client-side — nhận mọi reply từ endpoint nhưng **không gửi `type="start"`** và **treo UI khi bấm play**. Nghi phạm chính (chưa verify được — nằm trong HQPlayer, không phải repo):
1. **Backend setting còn Direct SDM/DSD** (owner "không rõ") trong khi endpoint quảng cáo **0 DSD rates** (DAC PCM-only) ⇒ HQPlayer không build được playback chain ⇒ play = stall. *Cơ sở: chính code naa_control.c có comment 2026-11-12 ghi quirk HQPlayer 5.8 "stalls (no start)" với format list; HQPlayer này từng chạy DSD với Gustard.*
2. **Stuck client state** sau chuỗi lỗi (endpoint biến mất giữa stream khi zcode restart backend — §4.2) ⇒ quit HQPlayer hoàn toàn + mở lại có thể clear.
3. **License/trial HQPlayer** — chưa check.

## 7. NHỮNG GÌ ANTIGRAVITY NÊN AUDIT/CHALLENGE

1. **Verify HQPlayer-side** (ngoài repo): HQPlayer version? Settings → Backend? License? Log của HQPlayer (Help → Show Log) khi bấm play — có gửi start không / báo lỗi gì?
2. **Test lại simulated client** (§8) để tái hiện — nếu PASS như zcode ghi thì máy sạch; nếu FAIL thì zcode ghi sai — chỉ ra bước nào.
3. **Challenge N118 v3 UX**: BT chỉ phát khi chọn mode BT qua UI — chấp nhận được hay cần phiên bản auto-arbitration an toàn hơn (đề xuất: chỉ switch khi HQPlayer idle ≥30s + cooldown sau naa start)? v1/v2 đã chứng minh 2 kiểu failure — đánh giá xem có phương án trung gian nào không gây race không.
4. **Check residual N118**: bluealsa-aplay listener always-on (idle không mở DAC — đã verify bằng fd scan: 0× pcmC fd khi idle). Có kịch bản nào nó mở DAC ngoài stream không?
5. **initial_format volume="-13.000000" hardcode** (`naa_control.c` getformats) + `volume_range 0..0` + setvolume no-op — có làm HQPlayer 5.8 im lặng khi play với DAC không có mixer không? (audit 21/11 §9.1 đã note; incident này là cơ hội test lại).
6. **getformats 0 DSD section** — HQPlayer có cần dòng dsd="0" tường minh hay format thiếu section gây hang parser? (so với capture Gustard có DSD trong audit 21/11 §4.2 evidence).
7. **Z10/Z1 flow với DAC PCM-only**: start bits=32 được chấp nhận ( DAC hw nhận S32 dù stream0 không khai) — đánh giá xem có nên advertise bits=32 cho DAC này không (hiện max_bits=24 từ stream0) — trade-off giữa "không tự giới thiệu thứ không support" vs HQPlayer 5.8 stall quirk.

## 8. REPRODUCTION — simulated client (chạy từ bất kỳ máy nào cùng LAN)

```python
import socket, struct, time, math
HOST = "192.168.1.32"   # IP hiện tại của SR11
s = socket.socket(); s.settimeout(5); s.connect((HOST, 43210))
ch = s.recv(16); assert len(ch) == 16          # challenge
s.sendall(b'\x42' * 80)                        # client token (daemon không verify content)
def op(x): s.sendall(x.encode() + b'\x00')
op('<?xml version="1.0" encoding="utf-8"?><networkaudio><operation direction="output" type="getdevices"/></networkaudio>')
print(s.recv(4096))
op('<?xml version="1.0" encoding="utf-8"?><networkaudio><operation channel_offset="0" channels="2" device="hw:CARD=DAC,DEV=0" direction="output" low_delay="0" periodtime="0" type="initialize" version_req="5"/></networkaudio>')
print(s.recv(2048))
op('<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="getformats"/></networkaudio>')
print(s.recv(8192))
op('<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="32" channels="2" netbuftime="1" rate="44100" stream="pcm" type="start"/></networkaudio>')
print(s.recv(2048))                            # start-OK reply (đã đo: 0.08s)
pcm = b"".join(struct.pack("<ii", *(int(8000000*math.sin(2*math.pi*440*i/44100)),)*2) for i in range(44100))
s.sendall(struct.pack('<IIIIIIIf', 1, 44100, 0, 0, 0, 0, 0, 0.0)
          + b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation samples="44100" type="data"/></networkaudio>\n'
          + pcm)
print(s.recv(16))                              # 16-byte flow trigger
time.sleep(2)
op('<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="stop"/></networkaudio>')
print(s.recv(2048))
```
Kỳ vọng khi chạy: mọi bước in reply chứa `result="1"`; DAC phát beep 1s; `naa.log` ghi "Sent start OK reply (…stream=pcm…dev=hw:CARD=DAC,DEV=0)".

## 9. TRẠNG THÁI DEVICE HIỆN TẠI (29/11 tối)

- `naa-sr11d` = **0430dcef** (golden, md5-verified on-device) · `zs_tags` = **0a1c0453** (mới, 5 fix ASAN-verified) · watchdog + api.cgi = batch 2g/2h
- `audio_mode=naa` · DB=11 · HQPlayer connected (keepalive) · bluealsa-aplay listener idle · shairport listener · mq_player=1
- Port 23/21 OPEN (flag `/usr/data/fiio/enable_debug` CÓ trên máy — tắt = xóa flag)
- Suite host: **163 OK (1 skip)** · clean build SUCCESS · mọi commit đã push
- BT: N118 v3 — chỉ phát khi chọn mode BT trong UI (không auto-switch)

## 10. OPEN ITEMS (cho Antigravity cắt vào plan)

- **N115-ish residual trong zs_tags**: N8 (ID3 tag size malloc tới 268MB không cap), N9 (mp3_scan fseek/fread per-byte), N12 batch (T-09…T-19) — chưa fix
- N77 rest (deploy_client staging-model naa+per-file md5, deploy_live bundle hash), N76 HeadFI sync
- **N80** — auth policy: CHỜ QUYẾT CHỦ MÁY (3 lần hỏi chưa có đáp án)
- Z12 (paced-build segfault cross-gdb mipsel) → Z13 (buffer 100/500ms decision) → mới bật pacing
- Device tests còn thiếu: DSD wired (cần DAC hỗ trợ DSD — DAC hiện tại PCM-only), mode-sweep 5 lần, chất âm Step-0 (volume HQPlayer, hw_params lúc phát)
- HQPlayer-side: chờ owner apply §6 fix steps rồi xác nhận start có về hay không

## 11. GHI CHÚ TRUNG THỰC (audit-trail)

- Ngày 29/11 zcode đã deploy v1→v2 watchdog làm gián đoạn NAA của owner (race stop-NAA-mid-setup) — **đã rút về v3 an toàn trong ~1 giờ**; mọi phiên bản đều commit rõ ràng, không có chỉnh sửa ngoài git.
- Pin golden bị mash hash 1 lần do replace-chain sloppy — **preflight md5 gate tự bắt** (đúng mục đích thiết kế); đã sửa bằng exact-line edit.
- N6 fix batch 1 incomplete → N115; N36 fix batch 1 overclaim → N98 — cả hai đều do self-audit tự phát hiện và ghi công khai trong audit doc (PHẦN 8, PHẦN 10).
- Nhắc: owner đã xác nhận 29/11 **giữ nguyên mọi mode cũ** (Roon/AirPlay/Local/BT/DLNA) — NAA/LMS là phần thêm; không retire mode nào.
