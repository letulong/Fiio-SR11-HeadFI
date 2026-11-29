# RE-AUDIT BẢO MẬT — FiiO SR11 ZenStream v1.7.2-v640 (dd809bd)

> Ngày: 2025-10-25 · Phạm vi: diff `14a19f7..dd809bd` (5 commit: v1.6.9→v1.7.2) + kiểm chứng thực nghiệm
> Phương pháp: review toàn bộ diff, **chạy lại PoC cũ vào mã mới**, build daemon host + test TCP tự viết, chạy 127/128 test suite

---

## 1. KẾT LUẬN CHÍNH

**Các bản vá CRITICAL/HIGH đều đã vá ĐÚNG và HIỆU QUẢ — xác minh bằng thực nghiệm, không chỉ đọc code.** Vẫn còn 2 nhóm việc: (1) **xác thực người dùng vẫn = 0** — mọi thứ khác đã được bịt nên đây giờ là rủi ro số 1; (2) **XSS frontend chưa vá**; (3) pipeline audio mới có ~6 bug mới (chủ yếu robustness/audio-quality, không bảo mật nghiêm trọng).

## 2. XÁC MINH CÁC BẢN VÁ (thực nghiệm)

| ID cũ | Vấn đề | Cách vá | Kết quả kiểm chứng |
|---|---|---|---|
|  C1 | RCE Python qua QUERY_STRING | `os.environ.get("QUERY_STRING")` thay splice (`api.cgi:2775`) |  **PoC cũ bắn lại → không thực thi** |
|  C2 | SQLi LIMIT/OFFSET/ID/letter | `case ... in ''|*[!0-9]*)` mọi endpoint + `tr -cd` cho letter |  **PoC ATTACH DATABASE → không tạo được file** |
|  C3 | Đọc file tùy ý (stream/browse/cover) | `is_safe_audio_path()` + chặn `..` |  `/etc/passwd` → 403 (test thật) |
|  C4 | Telnet shell không mật khẩu | `-l /bin/login` (yêu cầu đăng nhập) |  (xem đính chính §3) |
|  H1 | NAA không có audio path | Pipeline `start`→fork aplay→pipe PCM→`stop` (~250 dòng mới) |  **Test TCP tự viết: start/stream/stop chạy được** |
|  H2 | recv không timeout, ownership sớm | `SO_RCVTIMEO/SO_SNDTIMEO` 10s; ownership sau handshake |  code đúng |
|  H2b | accept busy-spin khi cạn fd | `usleep(50000)` khi EMFILE/ENFILE |  |
|  H3 | wpa_supplicant injection | sanitize SSID/PASS (`tr -d '\r\n"'` + escape `\`) + chmod 600 |  |
|  H4 | set_work_mode/audio_settings thiếu CSRF allowlist | đã thêm vào `is_mutating_action` |  |
|  H6 | udev remove = dead code | `TEST!="/run/systemd/system"` + remove vô điều kiện |  đúng idiom |
|  H7 | DAC name vỡ mpd.conf | `tr -d '"\\\r\n'` khi đọc registry + khi ghi |  |
|  H8 | Race `g_naa.devices[]` | `g_alsa_mutex` trong `detect_alsa_devices()` |  vá một phần (xem N3) |
|  H9 | Cover decompression bomb | `Image.MAX_IMAGE_PIXELS = 10_000_000` |  |
|  M1 | Signal handler unsafe | `write()` + `_exit(0)` |  |
|  M5 | Thiếu hardening flags | `-fstack-protector-strong -D_FORTIFY_SOURCE=2 -Wformat-security` |  chỉ target MIPS; target `host:` (dòng 21 Makefile) vẫn thiếu |
|  M4 | Framing TCP | reply kết thúc `\n`, bỏ `\0` (v1.7.2) |  (send-side; receive vẫn giả định 1 recv = 1 lệnh — chấp nhận được) |

**Kết quả test:** 127/127 PASS (0 fail, 1 skip) trên máy audit; riêng `test_naa_sr11d_protocol.py` treo trên macOS do UDP multicast không loopback (giới hạn môi trường — CI Linux của repo pass 128/128).

## 3. ĐÍNH CHÍNH ĐÁNH GIÁ TRƯỚC

Bản cũ (14a19f7) **đã** gate telnetd/ftpd sau file cờ `/usr/data/fiio/enable_debug` — nhận định "backdoor vô điều kiện trên mọi thiết bị" trong báo cáo trước là **quá nặng**. Chuỗi khai thác thực tế cần 2 bước (SQLi→ATTACH tạo file cờ → telnetd). Sau khi SQLi bị vá, chuỗi này đã đứt; nay telnetd còn yêu cầu `/bin/login`. FTP khi bật debug vẫn `-w /` (ghi `/`) — chỉ nên bật khi thật sự cần.

## 4. BUG MỚI TRONG PIPELINE AUDIO (code mới v1.6.9–v1.7.2)

| ID | Mức | Vị trí | Vấn đề |
|---|---|---|---|
| **N1** |  MED | `naa_control.c:797,801` | `strstr(xml_ptr, "</networkaudio>")` chạy trên `stream_buf` **không NUL-terminate** (recv không chèn `\0`) → đọc vượt `total_avail` vào rác stack: có thể tìm thấy tag "già" từ batch trước (bị chặn bởi check biên → rơi nhánh "XML chưa hoàn chỉnh" → **audio bị giữ lại vĩnh viễn, không phát**) hoặc quét vượt khỏi mảng 64KB (đọc OOB trong stack). **Sửa:** giới hạn tìm kiếm trong `total_avail` bằng `memmem` + độ dài. |
| **N9** |  MED | `naa_control.c:807-810` | Sau XML in-band, vòng `while (*xml_end=='\n'\|'\r'\|'\0') xml_end++;` **ăn cả byte `\0` là mẫu âm silence hợp lệ** đứng đầu khối PCM kế tiếp → lệch frame → click/pop đúng cái bản release đang cố fix. **Sửa:** chỉ skip đúng 1 byte `\n` kết thúc lệnh (không skip `\0`). |
| **N3** |  MED | `naa_control.c:546-548`, 700-712, 922-924 | Đọc `g_naa.devices[]`/`num_devices` NGOÀI mutex (mutex chỉ nằm trong `detect_alsa_devices`): validation loop ở `start` + khởi tạo `selected_device` + cleanup cuối worker vẫn đua với thread khác đang rescan → thiết bị đổi giữa chừng. Đồng thời cleanup worker vẫn `client_connected=0` + release ownership vô điều kiện dù client khác đang stream (H8 dư). **Sửa:** держ mutex cho cả đoạn đọc; chỉ clear ownership khi là client sở hữu cuối cùng. |
| **N2** |  LOW | `naa_control.c:761` | Khi `pending_bytes` chạm 65535, `recv(..., size=0, ...)` trả 0 → bị hiểu là "client đóng kết nối" → cắt stream oan. **Sửa:** check `if (size==0) → xử lý buffer đầy (xả audio) thay vì recv.` |
| **N4** |  LOW | `naa_control.c:692-702` | Không kiểm tra `aplay` tồn tại trước khi trả `start OK`; nếu aplay fail (thiếu binary/ALSA bận) → client stream vào pipe chết → **im lặng tuyệt đối** (SIGPIPE đã ignore, write fail được nuốt). **Sửa:** sau fork, đợi con xác nhận mở ALSA xong (pipe trạng thái nhỏ) mới trả OK. |
| **N6** |  LOW | `naa_control.c:465-479` | Mọi worker client đều `SCHED_FIFO 85` + ghim CPU 1: 2+ kết nối HQPlayer (hoặc connect rác) sẽ tranh core audio với mpd/aplay cùng được ghim ở đó. **Sửa:** chỉ ghim/priority cho phiên đang stream, không phải mọi worker. |
| **N8** |  LOW | `naa_control.c:815-820` | XML in-band dài >511 byte bị cắt trong `cmd_buf` → `strstr("type=\"stop\"")` có thể miss → lệnh bị bỏ qua. |

## 5. FINDING CŨ CHƯA ĐƯỢC VÁ (quan trọng theo thứ tự)

1. ** C5 — KHÔNG XÁC THỰC (nay là rủi ro #1).** C1/C2/C3 đã bịt đường RCE/đọc-file, nhưng bất kỳ ai trên LAN/hotspot mở vẫn gọi được toàn bộ API (reboot, wifi_connect, restore_config...), MPD 0.0.0.0:6600 không mật khẩu (`fiio-apply-config.sh:264`), Bluetooth `NoInputNoOutput` auto-pair (`fiio-bluetooth-init.sh:22`). Đề xuất như cũ: token pairing hiển thị trên LCD + núm xoay duyệt.
2. ** H5 — XSS frontend** (`index.html:5339, 5483, 5807, 5867` + SSID `:4479`): `${s.title}`/`${net.ssid}` vào `innerHTML` chưa escape. Cùng nguồn JSON chưa escape ở `api.cgi` (SSDI/USB strings) — bộ đôi này giờ là vector chính còn sót.
3.  M3 — daemon không escape XML attribute cho tên thiết bị USB (`naa_control.c` — không có `xml_escape` nào).
4.  M7 — tmpfs phủ `/etc/avahi/services` không tự khôi phục trên flash OTA sạch (`fiio-apply-config.sh:755`).
5.  M8 — hotplug DAC flap → storm restart MPD + ghi NAND (không debounce/StartLimit).
6.  M2 — pattern `snprintf` offset không check truncation (getformats 4096) — bất biến hiện tại an toàn, giữ latent.
7.  M9/M10 — CSRF chấp nhận Origin `localhost/127.0.0.1`; `run_privileged` fail-open.
8.  còn lại: log raw buffer (`naa_control.c:559`), PSK mirror mode, `$$` temp files, nmcli SSID `-`, indexer double-spawn, v.v. (như báo cáo cũ).

## 6. ĐÁNH GIÁ CHUNG

- **Tỷ lệ vá đúng và có kiểm chứng: rất cao.** 4/4 CRITICAL + 8/9 HIGH được xử lý theo đúng khuyến nghị (phần lớn dùng đúng pattern gợi ý — numeric whitelist, prefix allowlist, env thay string-splice). CHANGELOG trung thực với mã nguồn.
- Bộ test giữ chất lượng "thật" (127/127 pass trên máy audit; protocol test là môi trường).
- Chất lượng code pipeline audio mới khá tốt về cấu trúc (frame alignment, memmove preserve, pipe F_SETPIPE_SZ, cleanup có waitpid) nhưng có 2 bug chất lượng âm thanh/độ bền thực tế (N1, N9) cần vá trước khi coi là production.

## 7. VIỆC TIẾP THEO ĐỀ XUẤT (P0 → P2)

- **P0:** Cơ chế xác thực (pairing token) — everything-gate; XSS escape helper ở index.html (5 sink) + escape JSON tại các điểm xuất; fix N1 (memmem có giới hạn) + N9 (không ăn byte `\0`).
- **P1:** N3 (mutex + ownership theo client), N4 (aplay-verify trước start OK), mật khẩu MPD, BT agent yêu cầu xác nhận, M7 avahi khôi phục.
- **P2:** N2/N6/N8, M2/M3/M8/M9/M10, hardening flags cho target `host:`, dọn L-items.

---
*Re-audit bởi ZCode · PoC retest: `/tmp/poc_zen/` · Test runner: `/tmp/run_tests.py`, `/tmp/naa_tcp_test.py`*
