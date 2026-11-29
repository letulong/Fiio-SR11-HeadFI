# AUDIT & CLOSURE — ZenStream v1.7.7-v640 (C5 Authentication)

> Ngày: 2026-10-26 · Phạm vi: C5 (xác thực) + fallback rescue hotspot + LCD daemon · Kiểm chứng: 141/141 test suite, thiết bị thật `192.168.1.138` (deploy pipeline `tools/deploy_to_device.py` SUCCESS)

## 1. KẾT LUẬN

**C5 — finding duy nhất còn ngỏ từ chuỗi audit v1.6.8 → v1.7.6 — ĐÃ ĐÓNG.** Lộ trình bảo mật của dự án hoàn tất. Kèm vá triệt để lỗi hotspot cứu hộ không cấp được DHCP (3 lỗi gốc chồng nhau, xác minh trên hardware).

## 2. C5 — THIẾT KẾ & CHỨNG MINH

| Hạng mục | Triển khai |
|---|---|
| API key | 43 ký tự `/dev/urandom`, `/usr/data/fiio/api_key` (0600, sinh 1 lần) |
| Gate phạm vi | Chỉ khi CGI thật (`GATEWAY_INTERFACE`/`SERVER_SOFTWARE`) — nhất quán trust boundary `run_privileged()` M10; CLI/test cục bộ miễn trừ |
| Key transport | `X-Fiio-Key` header → `fiio_key` cookie (HttpOnly, 1 năm) → `key` query |
| Pairing | `pair_begin` → PIN 6 số TTL 300s **chỉ hiển thị trên LCD** (`zs_displayd` vẽ `P450285`, có kiểm tra hết hạn) → `pair&pin=` đổi lấy key; PIN không bao giờ qua HTTP |
| Chống dò | 5 lần sai PIN → vô hiệu; 20 thất bại/600s → `429` (mọi thất bại đều tính) |
| POST body | busybox httpd không gộp body vào QUERY_STRING — gộp 1 lần ở đầu `api.cgi`, `wifi_connect` tái dùng `$POST_BODY` |

**Thực nghiệm trên máy thật:** `reboot` không key → `401 auth_required` · `pair_begin` → PIN hiện LCD · pair đúng PIN → key `sD0R…X0` (Set-Cookie) · `clear_stream` kèm key → OK · sai PIN → `401 bad_pin`.

## 3. HOTSPOT RESCUE — ROOT CAUSE (hardware-verified)

1. `pkill`/`pgrep` vắng mặt trong PATH (busybox không symlink; busybox stock còn thiếu applet `pkill`) → 48 call-site chết RC 127. **Vá:** shim hàm shell qua `busybox-mod` trong `fiio-platform.sh` + 5 script; `pgrep -x` → `pidof`.
2. dnsmasq stock giữ `0.0.0.0:67` từ boot → DHCP rescue chết `Address already in use` (bị nuốt vào `/dev/null`). **Vá:** dừng stock trước khi start, khôi phục ở `hotspot_stop` (sleep nhả socket + WARN nếu fail); fallback 3 tầng dnsmasq → `busybox-mod udhcpd` → `busybox udhcpd`, mỗi tầng verify sống/chết.
3. Không verify daemon sau start + wpa_supplicant không nhường radio. **Vá:** `pgrep` xác minh từng bước; httpd 80/8080 tự dựng lại.

End-to-end: AP-ENABLED + DHCP `10.0.0.50-100` + IP `10.0.0.10` + alias `192.168.237.1`; rút test xong, watchdog tự tắt hotspot, trả cổng 53/67 cho dnsmasq stock.

## 4. PHỤ LỤC ĐÃ VÁ

- Mất chữ NAA trên LCD sau reboot: autostart + self-heal 5s cho `zs_displayd`/NAA engine trong watchdog; dọn 14 instance do `pgrep -x` không được hỗ trợ.
- `zs_displayd` build MIPS32r2 static (zig), thêm hiển thị PIN (host test `[P450285]`, device `[P246810]`).

## 5. TRẠNG THÁI TỔNG

```
v1.6.8 : 5 CRITICAL · 9 HIGH · 14 MEDIUM · 15 LOW
v1.7.7 : 0 finding ngỏ — C5 CLOSED · L-items CLOSED (v1.7.6) · pipeline bugs N1-N9/R1/EINTR/stack CLOSED
```

**Khuyến nghị còn lại:** rebuild artifact `FiiO_SR11_ZenStream_V640_Custom_OTA.zip` trên máy build Windows (cần `gensquashfs.exe` + base zip stock v630 — không có trên Mac); thiết bị hiện tại đã chạy trực tiếp code mới qua deploy pipeline.

---
*Audit & implementation bởi ZCode · Tests: 141 OK (1 skip env) · Device: 192.168.1.138 (SR11_IP mới sau DHCP renew, cũ .73)*

---

## 6. ADDENDUM — QUYẾT ĐỊNH CHỦ MÁY + AUDIT PASS CUỐI (2026-10-26, sau commit đầu của v1.7.7)

### 6.1 Auth mặc định TẮT (owner decision)
- Chủ máy quyết định: **không cần pass** trên LAN nhà. Gate C5 chuyển sang **opt-in**: chỉ hoạt động khi `fiio_config.json` có `"web_auth": true` (hoặc env `FIIO_WEB_AUTH=1` cho test). Mặc định: mọi lệnh chạy thẳng, endpoint `pair_begin/pair` trả `403 auth_disabled`, không sinh file key.
- Cơ chế (key + PIN LCD + rate-limit) giữ nguyên nguyên vẹn, 12 test phủ cả trạng thái bật lẫn tắt.

### 6.2 Residual risk (chấp nhận có văn bản)
| Rủi ro | Mức | Ghi chú |
|---|---|---|
| Ai trong LAN điều khiển full thiết bị (reboot, đổi mode, phát nhạc) | Trung bình | Chủ động chấp nhận — thiết bị 1 chủ, LAN nhà tin cậy |
| **Telnet (23) + FTP (21) mở với root/root** — tồn tại từ OTA gốc (S99zenstream) | Cao nếu LAN bị xâm nhập | Rủi ro lớn hơn cả web-auth. Muốn khóa: sửa `S99zenstream` bỏ dòng `telnetd`/`ftpd` rồi build OTA, hoặc kill 2 daemon đó (mất đường deploy) |
| OTA zip trong repo cũ hơn code | Thấp | Cần máy Windows (gensquashfs.exe + base v630); thiết bị đang chạy code mới qua deploy pipeline (checksum khớp) |

### 6.3 Audit pass cuối (sau khi đảo mặc định auth)
- **Static:** `sh -n` toàn bộ 21 script + api.cgi PASS · `py_compile` toàn bộ PASS · `pgrep -x` = 0 chỗ sót trong repo (5 callsite api.cgi cũ đã đổi `pidof` — `pgrep -x` của busybox-mod đã kiểm chứng không match tin cậy trên máy, từng gây 14 instance zs_displayd) · mọi script dùng pkill/pgrep đều có shim (platform-sourced hoặc inline).
- **Tests:** 142 OK (12 C5 gồm test mặc định-tắt) · 1 skip môi trường.
- **Device (192.168.1.138):** đúng 1 instance mỗi daemon (zs_displayd/naa/watchdog) · `/www` phục vụ bản mới (web_auth_enabled×3, pair_title×5, watchdog bind có pidof×2) · cổng 80/8080/43210/53/67 đúng vai trò · không file `.new` sót · hotspot flag sạch, wlan idle · LCD `NAA` (state NAA Ready) · RAM khả dụng 54MB · flash 16%.
- **Endpoints regression:** status/wifi_status/get_work_mode/signal_path/get_services/clear_stream(POST không key) → OK · pair_begin → `auth_disabled` đúng chính sách.
