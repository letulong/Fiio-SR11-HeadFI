# BÁO CÁO AUDIT BẢO MẬT & CHẤT LƯỢNG — FiiO SR11 ZenStream V640

> Ngày audit: 2025-10-25 · Phạm vi: toàn bộ source `src/`, `tools/`, `tests/`, build/deploy scripts (~17.400 dòng + daemon C 924 dòng)
> Phương pháp: đọc toàn bộ mã nguồn + PoC chứng thực lỗ hổng nghiêm trọng (chạy local, không cần thiết bị)

---

## TÓM TẮT ĐIỀU HÀNH

| Mức độ | Số lượng | Đặc điểm chung |
|---|---|---|
|  CRITICAL | 5 | RCE từ xa, SQLi ghi file với quyền root, đọc file tùy ý, backdoor Telnet/FTP trong bản OTA |
|  HIGH | 9 | DoS daemon NAA, NAA không có đường âm thanh (không phát được tiếng), injection wpa_supplicant, XSS lưu trữ, mất dữ liệu khi rút USB |
|  MEDIUM | 14 | Race condition, hỏng mpd.conf qua tên DAC độc, mất mDNS, BT auto-pair, MPD mở không mật khẩu |
|  LOW | 15+ | JSON breakage, log, hygiene |

**Kết luận chính:** Thiết kế giao dịch cấu hình (validator → apply → rollback) và bộ test là *thật* và tốt. Nhưng **lớp API web (api.cgi) chạy với quyền root và hoàn toàn không xác thực**, với 3 lỗ hổng thực thi mã / ghi file đã được chứng minh bằng PoC. Kết hợp với hotspot WiFi **mở không mật khẩu** và bản OTA tự bật **Telnet shell không cần mật khẩu + FTP ghi toàn bộ filesystem**, bất kỳ ai trong tầm WiFi/LAN của thiết bị đều có quyền root đầy đủ.

---

## PHẦN 1 — CRITICAL (đã chứng minh bằng PoC)

### C1. RCE — Python code injection trong `wifi_connect`
**Vị trí:** `src/www/cgi-bin/api.cgi:2747`
```python
qs = "'"$QS"'"        # QUERY_STRING được splice thẳng vào mã nguồn Python
```
`QUERY_STRING` (kẻ tấn công kiểm soát qua URL) được nối trực tiếp vào chuỗi mã Python truyền cho `python3 -c`. Chỉ cần một dấu `"` trong query string là thoát ra khỏi chuỗi Python và thực thi mã tùy ý.

**PoC đã chạy thành công** (mô phỏng chính xác đoạn mã, QUERY_STRING chứa `"` + `__import__("os").popen("id > ...")`): file chứng thực được tạo, chứa output lệnh `id`.

**Điều kiện khai thác:** POST đến `action=wifi_connect` với body rỗng + header `X-Requested-With: ZenStream` (CSRF check vô nghĩa với kẻ tấn công chủ động vì họ tự đặt header được). CGI chạy với quyền root (busybox httpd) → **root từ xa cho mọi người cùng mạng LAN / hotspot mở**.

**Sửa:** Truyền QUERY_STRING qua biến môi trường (`os.environ`) hoặc stdin, tuyệt đối không nối vào mã nguồn.

### C2. SQL injection → ghi file tùy ý với quyền root
**Vị trí (12+ chỗ):** `api.cgi:1034, 1089, 1180, 1417, 1459-1470, 1551, 1580` (LIMIT/OFFSET); `:1062, 1157` (letter — không escape quote); `:1262, 2285` (TRACK_ID).
```sh
LIMIT=$(get_param "limit")           # không validate
... LIMIT $LIMIT OFFSET $OFFSET"     # nối thẳng vào lệnh sqlite3
```
sqlite3 CLI **thực thi nhiều statement cách nhau bằng `;`**.

**PoC đã chạy thành công:** `limit=2); ATTACH DATABASE '/tmp/pwn.txt' AS pwn; CREATE TABLE pwn.t(...); ...; --` → tạo được file tùy ý tại đường dẫn tùy ý. Vì CGI ghi được vào `/var/www/html/covers` (action `cover`, api.cgi:748), có thể biến thành webshell → RCE thứ hai.

**Sửa:** Whitelist số nguyên cho LIMIT/OFFSET/ID (copy pattern đã đúng tại `api.cgi:1493` — `favorite_toggle` là endpoint duy nhất validate): `case "$LIMIT" in ''|*[!0-9]*) LIMIT=200;; esac`.

### C3. Đọc file tùy ý với quyền root — action `stream`
**Vị trí:** `api.cgi:2580-2599`
```sh
FILE_PARAM=$(get_param "file")
[ -f "$FILE_PARAM" ] && ... cat "$FILE_PARAM"    # không giới hạn đường dẫn
```
GET, không CSRF, không giới hạn path. Ai cũng tải được: `/etc/wpa_supplicant.conf` (mật khẩu WiFi), `/usr/data/fiio/db/sysconfig.db`, `/etc/shadow`... Endpoint `browse_folder` (`api.cgi:2204`) còn liệt kê thư mục tùy ý → cộng vào thành bộ đôi "enumerate + exfiltrate" toàn filesystem.

**Sửa:** resolve real-path rồi ép trong `/media/MUSIK|/tmp/udisk[01]|/var/lib/mpd/music` (prefix list đã có sẵn tại api.cgi:759).

### C4. Backdoor trong bản OTA: Telnet shell không mật khẩu + FTP ghi `/`
**Vị trí:** `build_custom_v640_ota.py:116-117`
```sh
/bin/busybox-mod telnetd -p 23 -l /bin/sh &                              # shell KHÔNG cần đăng nhập
/bin/busybox-mod tcpsvd -vE 0.0.0.0 21 /bin/busybox-mod ftpd -w / &      # FTP ghi toàn bộ /
```
Mọi thiết bị flashed bản custom đều mở cổng 23 (sh trực tiếp) và 21. Deploy tools còn dùng credential `root/root` (`tools/deploy_to_device.py:31`, `tools/deploy_client.py:148-158`).

**Sửa:** Gỡ khỏi bản phát hành; nếu cần debug thì bind 127.0.0.1 hoặc tắt sau lần setup đầu.

### C5. Toàn hệ thống không có xác thực + hotspot WiFi mở
API (reboot/poweroff/wifi_connect/save_settings/restore_config...), MPD (port 6600, `0.0.0.0`, không password — `fiio-apply-config.sh:264`), Bluetooth pairing auto-accept (`fiio-bluetooth-init.sh:21-23`, `NoInputNoOutput`) — tất cả đều "ai chạm được mạng là admin". Hotspot cứu hộ `FiiO-SR11-Setup` là **mạng mở**, nghĩa là bán kính WiFi = bán kính root (qua C1).

**Sửa:** Cơ chế pairing/token (mã hiển thị trên LCD, nhấn núm xoay để duyệt), mật khẩu MPD, agent BT yêu cầu xác nhận.

---

## PHẦN 2 — HIGH

### H1. `naa-sr11d` KHÔNG có đường truyền âm thanh — HQPlayer không phát được tiếng
`naa_control.c:617-621`: mọi lệnh không nhận diện (kể cả `start` — lệnh bắt đầu stream audio) đều được trả `<operation result="1"/>` (OK chung). Toàn daemon không có ALSA playback, không nhận PCM, `"ring_fill": 0` là hằng số cứng (`:43`). HQPlayer sẽ discover/handshake/initialize thành công rồi **không bao giờ có tiếng**. README quảng cáo "Native HQPlayer 5 NAA" — cần xác nhận lại hành vi thật trên thiết bị; nếu đúng như mã nguồn thì đây là tính năng chưa hoàn thiện bị quảng cáo là xong.

### H2. DoS daemon NAA từ xa — treo vĩnh viễn thread/socket/ownership
`naa_control.c:453-454, 499-510, 520`: `naa_acquire_audio_ownership()` chạy **trước** cả handshake; mọi `recv()` đều blocking **không SO_RCVTIMEO**. Mở N kết nối TCP đến :43210 rồi im lặng = N thread + N fd + marker chiếm quyền audio treo vĩnh viễn → khóa toàn bộ dịch vụ âm thanh khác. Khi cạn fd, `accept()` fail → vòng `continue` không ngủ → **busy-spin 100% CPU** (`:676-680`).

### H3. Injection `wpa_supplicant.conf` qua SSID/PSK
`fiio-wifi-watchdog.sh:316-335`: SSID/PASS từ CGI ghi vào config root qua heredoc không escape `"`/`\`. SSID `x" key_mgmt=NONE } network={ ssid="evil"` → chèn network block độc, ghi đè credential, phá kết nối. (Agent đã verify cú pháp wpa_supplicant chấp nhận.)

### H4. `set_work_mode` & `audio_settings` thiếu trong allowlist POST+CSRF
`api.cgi:97` không liệt kê 2 action này dù chúng giết `mq_player`, đổi WORK_MODE DB, chạy sysctl, ghi file → gọi bằng GET thường (kể cả từ tab trình duyệt độc hại qua CSRF/img tag) là chạy.

### H5. XSS lưu trữ qua filename USB + SSID
`index.html:5339` (`${s.title}`, `${s.artist}` vào innerHTML), `:4479` (`${net.ssid}` vào innerHTML + onclick). Tên file `<img src=x onerror=...>.flac` trên USB hoặc AP giả SSID độc → XSS trong UI quản trị. Chuỗi JSON backend cũng không escape ở nhiều chỗ (`api.cgi:996, 1365, 1325, 2266, 2298, 2814`) khiến JSON vỡ thêm một lớp.

### H6. Rút USB không eject → DB hỏng (udev cleanup là dead code)
`99-fiio-usb-storage.rules:8-9`: điều kiện `ENV{SYSTEMD_WANTS}!="*"` **không bao giờ true** (đã verify semantics của systemd udev: property thiếu được chuẩn hóa thành chuỗi rỗng, glob `*` vẫn match). Hậu quả: nhánh `remove` (kill indexer, WAL checkpoint, sync, unmount — `fiio-usb-mount.sh:185-208`) không chạy trên bất kỳ hệ thống nào → rút ổ không eject dễ hỏng `song.db` trên chính ổ USB của người dùng.

### H7. DAC USB độc làm hỏng `mpd.conf` (DoS cấu hình)
`fiio-apply-config.sh:295,330` + `fiio-dac-detect.sh:267-269`: `display_name` (chuỗi USB descriptor — kẻ tấn công với thiết bị USB giả kiểm soát) có `"` sẽ bị cắt lỗi thành `X\` → `mpd.conf` bị vỡ quote mỗi lần save settings/hotplug → không áp dụng được cấu hình (rollback cứu được nhưng = DoS).

### H8. Cạnh tranh thread trong naa-sr11d
`naa_control.c:529, 549, 625-627`: `detect_alsa_devices()` ghi lại mảng `g_naa.devices[]` không khóa trong khi thread khác đang build XML từ nó; client ngắt đầu xóa `client_connected`/ownership dù client thứ hai còn kết nối → danh sách device xé, mất quyền sở hữu.

### H9. Cover-art "decompression bomb" → OOM trên máy 88MB
`fiio-cover-extract.py:24-41`: Pillow `Image.open` không giới hạn `MAX_IMAGE_PIXELS`; một `cover.jpg` ~200MP trên USB phân tích hàng trăm MB trong tiến trình root → OOM kill.

---

## PHẦN 3 — MEDIUM (chọn lọc)

| # | Vấn đề | Vị trí |
|---|---|---|
| M1 | Signal handler gọi printf/fopen (async-signal-unsafe) → daemon treo khi SIGTERM | `main.c:46-53` |
| M2 | Pattern `snprintf` offset không kiểm truncation — латent stack smash (chỉ an toàn nhờ giới hạn hiện tại) | `naa_control.c:536-544, 584-600` |
| M3 | Không escape XML attribute cho chuỗi từ USB descriptor | `naa_control.c:540-542`, `naa_discovery.c:114-116` |
| M4 | TCP command framing: 1 recv = 1 message; reply thiếu NUL terminator (khác reference `tools/naa_live_responder.py`) | `naa_control.c:519-528, 434-440` |
| M5 | Makefile thiếu `-fstack-protector-strong -D_FORTIFY_SOURCE=2` | `Makefile:9` |
| M6 | Multicast reply không theo interface vào (máy 2 NIC — eth+wlan) | `naa_discovery.c:95-120` |
| M7 | tmpfs phủ `/etc/avahi/services` nhưng chỉ khôi phục từ `/usr/data` — flash OTA sạch là mất mDNS (`sr11.local`) | `fiio-apply-config.sh:752-760` |
| M8 | Hotplug DAC flap → storm restart MPD + ghi NAND liên tục, không debounce/StartLimit | `99-fiio-usb-audio.rules:7`, `fiio-apply-config.sh:466-503` |
| M9 | CSRF Origin check chấp nhận `localhost`/`127.0.0.1`/SERVER_ADDR | `api.cgi:52, 129, 135` |
| M10 | `run_privileged` fail-open (sudo fail → chạy thường, che lỗi permission) | `api.cgi:82-90` |
| M11 | PSK WiFi có thể thành 0644 (cp giữ mode cũ của đích) | `fiio-wifi-watchdog.sh:336-339` |
| M12 | Temp file dự đoán được (`$$`) — symlink clobber nếu có user local | `fiio-apply-config.sh:253`, `api.cgi:715` |
| M13 | 2 indexer chạy chồng khi replug (không lock) | `fiio-usb-mount.sh:171-179` |
| M14 | wifi-scan.py split `:` cắt SSID chứa dấu hai chấm; JSON không escape control char | `wifi-scan.py:27-29`, `wifi-scan.sh:19-47` |

## PHẦN 4 — LOW (tóm tắt)
Mock var `MOCK_WORK_MODE` không unset trong CGI (`api.cgi:69-71` chỉ unset 2 var khác) · đường dẫn Windows dev (`/c/Program Files/Python315/...`, `api.cgi:2067`) · log raw buffer client vào flash (`naa_control.c:526`) · handshake không thật verify nhưng log "verified!" · `rand()` không srand · dead macros `NAA_XML_*` chứa `\0` · banner mất khi daemonize · accumulator lỗi indexer không bounded (`fiio-music-indexer.py:155`) · `chmod 777` trên SHM cache · nmcli arg-injection với SSID bắt đầu `-` · password chứa newline bị cắt · thiếu default `hotspot_auto` trong fallback awk path · `10-audiophile-isolation.conf` chỉ có comment (placeholder rỗng) · cover-precache chạy trên core audio (Nice=19 giảm nhẹ).

---

## PHẦN 5 — ĐIỂM TỐT (xứng đáng giữ)

- **Validator cấu hình là allowlist thật**: 24 key, enum/bool/int-range, `--strict` chặn unknown key; `fiio-apply-config.sh:118-127` còn whitelist lại + `tr -cd 'a-zA-Z0-9_'` — không giá trị nào từ người dùng chạm đến `chrt/taskset/sysctl` mà không qua lọc. **Không có `eval` hay `shell=True` ở bất kỳ đâu** (đã grep toàn bộ).
- **Giao dịch cấu hình chuẩn**: candidate → validate → apply → verify → rollback snapshot → last-good promotion.
- **Atomic writes nhất quán** (`tmp + mv` / `os.replace`) cho DB, status, registry.
- **Indexer an toàn**: từ chối quét khi chưa mount thật (bảo vệ NAND), guard thư viện sụp đổ, integrity_check, WAL checkpoint, SQL tham số hóa hoàn toàn.
- **Bộ test là THẬT**: 128 test chạy chính `api.cgi` bằng bash + env (test_api_security.py), compile và chạy daemon C thật qua UDP/TCP (test_naa_sr11d_protocol.py) — không phải test tự thưởng.
- **Chống discovery storm** của NAA đã fix đúng + có regression test; SIGPIPE được ignore; `daemon()` trước khi tạo thread.
- CSRF discipline cho phần lớn mutating actions; CORS không wildcard.

## PHẦN 6 — LỘ TRÌNH SỬA ĐỀ XUẤT

**P0 — làm ngay trước khi phát hành bất kỳ ai khác dùng:**
1. Gỡ `telnetd`/`ftpd` khỏi OTA (`build_custom_v640_ota.py:116-117`).
2. Fix RCE C1: truyền QS qua env/stdin thay vì splice vào Python.
3. Validate số LIMIT/OFFSET/ID/letter (pattern có sẵn tại api.cgi:1493).
4. Confinement path cho `stream`/`browse_folder`/`cover`.

**P1 — trong tuần:**
5. Cơ chế xác thực tối thiểu (token pairing hiển thị trên LCD/núm xoay).
6. Thêm `set_work_mode`, `audio_settings` vào allowlist POST+CSRF.
7. `wpa_passphrase` thay heredoc trong watchdog; chmod 600 sau copy.
8. Sửa udev rules (điều kiện `TEST!="/run/systemd/system"`, chạy `remove` vô điều kiện).
9. Escape HTML trong index.html (helper `esc()` dùng cho title/artist/ssid); escape JSON ở các điểm liệt kê.
10. `SO_RCVTIMEO` + di chuyển ownership sau handshake + cap kết nối trong naa-sr11d.

**P2 — kế hoạch:**
11. Quyết định NAA: implement audio path (`start` + ALSA write loop) hoặc reject `start` rõ ràng + sửa README.
12. Mutex cho `g_naa`; sửa signal handler; snprintf truncation check; hardening flags Makefile.
13. Khôi phục avahi services từ package; debounce hotplug; `cmp -s` trước khi ghi NAND.
14. `Image.MAX_IMAGE_PIXELS`; BT agent yêu cầu xác nhận; mật khẩu MPD.

---
*Audit thực hiện bởi ZCode — clone tại `/Users/letulong/Desktop/ZCODE-FIIO SR11/FiiO-SR11-ZenStream`. PoC trong `/tmp/poc_zen/` (đã có thể xóa).*
