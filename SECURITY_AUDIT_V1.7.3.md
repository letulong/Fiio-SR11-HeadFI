# RE-AUDIT — FiiO SR11 ZenStream v1.7.3-v640 (b635507)

> Ngày: 2025-10-25 · Phạm vi: commit `b635507` trên nền v1.7.2 đã audit · Kiểm chứng: build host + test TCP tự viết + 127 test + grep verify

## 1. KẾT LUẬN

**Commit này vá đúng và đủ 7/7 bug pipeline audio (N1-N9) + XSS frontend + hardening Makefile host + 1 cải thiện arbiter thật sự.** Chất lượng vá cao — snapshot struct theo giá trị, refcount client, memmem có biên, comment rõ ràng "DO NOT skip \0". **Không phát hiện bug mới nào trong code mới của commit này.**

Rủi ro còn lại không đổi so với v1.7.2: **XÁC THỰC vẫn = 0** (nay là finding số 1 tuyệt đối) + các M-item cũ (M3, M7, M8, MPD/BT).

## 2. XÁC MINH TỪNG VÁ (thực nghiệm)

| ID | Vấn đề (từ SECURITY_AUDIT_V1.7.2.md) | Cách vá trong v1.7.3 | Kết quả |
|---|---|---|---|
| N1  | `strstr` trên buffer không NUL-terminate | `memmem(xml_ptr, xml_avail, ...)` giới hạn trong `total_avail` |  code đúng |
| N9  | Ăn byte `\0` = mẫu âm silence → lệch frame | Chỉ skip `\n`/`\r`, comment tường minh |  code đúng |
| N2  | recv size 0 → false disconnect | Check `space_left < 2048` → flush aligned audio trước recv; fallback reset |  |
| N3  | Đọc `devices[]` ngoài mutex; ownership/race multi-client | Mutex toàn bộ đoạn đọc + **snapshot struct theo giá trị**; `client_connected` chuyển thành counter có mutex; release ownership chỉ khi client cuối cùng thoát |  vá đúng mức "đẹp" |
| N4  | aplay fail → stream im lặng | Sau fork: `usleep(15ms)` + `waitpid(WNOHANG)` → trả `result="0" error="Device busy"` + release ownership |  + thêm drain-fallback cho macOS host (tốt cho dev/test) |
| N6  | Mọi worker SCHED_FIFO 85 ghim core 1 | Chỉ nâng priority + ghim core khi đang stream; restore `SCHED_OTHER` khi hết |  |
| N8  | cmd_buf 512 cắt XML in-band | Nới lên 1024 |  |
| H5  | XSS 5 sink `${s.title}/${net.ssid}/...` | Helper `escapeHtml()` + áp dụng hết; onclick SSID dùng `encodeURIComponent` |  **grep xác nhận 0 sink chưa escape còn sót** (12 chỗ dùng escapeHtml) |
| M5 (phần host) | Target `host:` thiếu hardening flags | Đã thêm `-fstack-protector-strong -D_FORTIFY_SOURCE=2 -Wformat-security` |  build xác nhận flags hoạt động |
| — | Arbiter naa `active:true` cả khi chỉ kết nối (idle) | `fiio-naa-backend.sh`: edge-trigger theo trạng thái ALSA thật (`IS_STREAMING`), gọi `naa_start/naa_stop` đúng lúc + sync LCD |  logic đúng (Roon/MPD coexistence) |

**Thực nghiệm:** build host OK với flags mới · test TCP tự viết (handshake → getdevices → initialize → start → stream PCM + keepalive in-band → stop) **PASS** · 127/127 test PASS, 0 fail.

## 3. VẪN CHƯA VÁ (danh sách hiện hành)

| # | Mức | Vấn đề | Vị trí |
|---|---|---|---|
| **C5** |  | **Không xác thực toàn hệ thống** — API/reboot/wifi_connect/restore ai cũng gọi được; hotspot mở; MPD `0.0.0.0:6600` không mật khẩu; BT auto-pair | `api.cgi` (0 cơ chế auth), `fiio-apply-config.sh:264`, `fiio-bluetooth-init.sh:21` |
| M3 |  | Daemon không escape XML attribute (tên USB device độc → XML vỡ) | `naa_control.c` (0 xml_escape) |
| M7 |  | tmpfs `/etc/avahi/services` không tự khôi phục trên OTA sạch → mất mDNS | `fiio-apply-config.sh:755` |
| M8 |  | Hotplug DAC flap → storm restart MPD + ghi NAND | `99-fiio-usb-audio.rules` |
| M2 |  | snprintf offset không check truncation (latent, hiện an toàn) | `naa_control.c` getformats |
| M9/M10 |  | CSRF chấp nhận Origin localhost/127.0.0.1; `run_privileged` fail-open | `api.cgi:52,129` |
| L |  | Log raw buffer, PSK mirror mode, `$$` temp, nmcli `-`, indexer double-spawn, F_SETPIPE_SZ không kiểm... | như báo cáo cũ |

## 4. ĐỀ XUẤT TIẾP THEO

1. **C5 — duy nhất còn lại mức "phải làm"**: pairing token (mã 6 số hiển thị trên LCD, duyệt bằng núm xoay) hoặc tối thiểu API key sinh lúc setup in ra một lần + basic auth cho CGI; mật khẩu MPD; đổi BT agent sang `KeyboardDisplayOnly`.
2. M3: thêm `xml_escape()` 10 dòng cho 2 chuỗi device/description.
3. M7: stage file avahi từ package trước khi mount tmpfs.
4. M8: `StartLimitIntervalSec/StartLimitBurst` cho `fiio-audio-reconfigure.service` + `cmp -s` trước khi ghi `/usr/data`.

---
*Re-audit bởi ZCode · Test: `/tmp/run_tests.py` (127/127 PASS), `/tmp/naa_tcp_test.py` (pipeline PASS)*
