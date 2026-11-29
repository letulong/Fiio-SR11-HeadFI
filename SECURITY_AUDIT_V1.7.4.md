# RE-AUDIT — FiiO SR11 ZenStream v1.7.4-v640 (00bc60c)

> Ngày: 2025-10-25 · Phạm vi: commit `00bc60c` trên nền v1.7.3 · Kiểm chứng: build host, test TCP pipeline, test Origin 4 trường hợp, 127/127 test suite

## 1. KẾT LUẬN

**Vá đúng 5/5 mục đề xuất còn lại từ v1.7.3 (M2, M3, M7, M8, M9, M10), không có bug bảo mật mới.** Chỉ còn đúng **1 finding lớn: C5 — xác thực** (không thay đổi) + 1 residual nhỏ mới phát hiện trong chính code vá M2 (R1, mức LOW) + các L-item cũ.

Đến đây, trừ C5, **toàn bộ CRITICAL/HIGH/MEDIUM của audit gốc đã được xử lý** — hành trình v1.6.8 → v1.7.4: 5C+9H+14M → còn 1C.

## 2. XÁC MINH TỪNG VÁ (thực nghiệm)

| ID | Vấn đề | Cách vá v1.7.4 | Kết quả |
|---|---|---|---|
| M3  | Daemon không escape XML attribute (tên USB device độc vỡ XML) | `xml_escape_attr()` (escape `& < > " '`, bounded) áp cho `device_id` + `description` trong getdevices |  |
| M2  | snprintf offset không check truncation (latent stack-smash) | Guard `if (offset + N < sizeof(reply))` trước mỗi lần append ở getdevices + getformats |  (xem residual R1) |
| M7  | tmpfs `/etc/avahi/services` → mất mDNS trên OTA sạch | Stage `.service` từ rootfs sang `/usr/data/fiio/avahi_services` bằng `cp -n` **trước** khi mount tmpfs |  |
| M8  | Hotplug DAC flap → storm restart + mòn NAND | `StartLimitIntervalSec=10 / StartLimitBurst=3` cho `fiio-audio-reconfigure.service` + `cmp -s` trước khi cp 3 file config xuống flash |  cả 2 chân (rate-limit + bỏ ghi không đổi) |
| M9  | CSRF/CORS chấp nhận Origin localhost/127.0.0.1 tuỳ tiện | Chỉ chấp nhận: cùng Host, hoặc `SERVER_ADDR`, hoặc localhost↔localhost |  **test 4/4: `localhost`+Host khác → 0 header; same-host → 1; IP server → 1; evil.com → 0** |
| M10  | `run_privileged` fail-open | CGI: root hoặc `sudo -n` (không fallback chạy thường); ngoài CGI (test harness, `GATEWAY_INTERFACE` rỗng): chạy trực tiếp |  fail-closed đúng, carve-out hợp lý |

**Thực nghiệm tổng:** build host 0 error · TCP pipeline (start → stream + keepalive → stop) PASS · **127/127 test PASS** — carve-out của M10 không làm vỡ test harness.

## 3. PHÁT HIỆN MỚI (1, mức LOW)

**R1 — Guard margin M2 nhỏ hơn worst-case entry → có thể gửi XML thiếu thẻ đóng.**
`naa_control.c` (getdevices): guard `offset + 512 < 4096`, nhưng 1 entry sau escape có thể tới ~1.2KB (`esc_id` ≤255 ×2 + `esc_desc` ≤511 ×2 + template). Với ≥8 thiết bị USB giả có tên ~255 ký tự (hub độc), `offset` vượt 4096 giữa chừng → guard chặn luôn **cả thẻ đóng `</networkaudio>`** → HQPlayer nhận XML cụt giữa attribute. Impact = DoS enumeration (giống M3 gốc, hiếm xảy ra). **Sửa:** sau vòng lặp luôn append thẻ đóng vào vùng đuôi an toàn (để dư 64 byte từ đầu bằng cách hạ guard vòng lặp xuống `offset + 1245`), hoặc dùng buffer động.

## 4. DANH SÁCH CÒN LẠI (toàn bộ)

| # | Mức | Vấn đề | Ghi chú |
|---|---|---|---|
| **C5** |  | **Không xác thực toàn hệ thống** — API đầy đủ quyền cho mọi người cùng mạng; hotspot mở; MPD `0.0.0.0:6600` không mật khẩu; BT auto-pair `NoInputNoOutput` | **Finding duy nhất còn lại mức phải-làm.** Đề xuất: pairing token (mã LCD + núm xoay) hoặc API key sinh lúc setup; password MPD; BT `KeyboardDisplayOnly` |
| R1 |  | Guard M2 margin (xem §3) | 1 dòng guard chỉnh lại |
| L |  | Discovery XML vẫn chèn `g_naa.name` chưa escape (name do operator đặt qua `--name` — rủi ro gần bằng 0) · log raw buffer client (`naa_control.c`) · temp `$$` · nmcli SSID `-` · indexer double-spawn · `system.conf.d` placeholder rỗng | dọn dẹp tích luỹ |

## 5. NHẬN XÉT CHUNG

- Vòng lặp fix của dự án sau 3 release liên tiếp (v1.7.2→v1.7.4) là **nhanh, đúng trọng tâm, và trung thực** — CHANGELOG khớp mã nguồn, báo cáo audit được đưa thẳng vào repo làm checklist, mọi mục P0-P2 của lộ trình đều có commit tương ứng.
- Chất lượng mã nhóm v1.7.4 tốt: `cp -n` để không đè file người dùng, guard có comment tham chiếu finding, carve-out test tách bạch production/harness.
- **Bước tiếp theo quyết định:** C5-auth. Đây là thay đổi kiến trúc (cần chạm LCD/núm xoay phía firmware vendor + UI), nên cần chốt cơ chế trước khi code — mình sẵn sàng implement khi anh quyết.
