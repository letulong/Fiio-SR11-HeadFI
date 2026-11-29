# RE-AUDIT — FiiO SR11 ZenStream v1.7.5-v640 (c5cab82)

> Ngày: 2025-10-25 · Phạm vi: commit `c5cab82` trên nền v1.7.4 · Kiểm chứng: build host, R1 stress test (9 thiết bị tên ~200 ký tự), TCP pipeline test, 127/127 test suite

## 1. KẾT LUẬN

**Vá đúng và đủ R1 + escape tên discovery (L-item cuối liên quan XML). Không có finding mới.** Toàn bộ mục P0-P2 + residual của các báo cáo trước hiện đã đóng, **trừ duy nhất C5 — xác thực** (không thay đổi, chờ chốt cơ chế) và các L-item vệ sinh còn lại không ảnh hưởng bảo mật trực tiếp.

## 2. XÁC MINH (thực nghiệm)

| Mục | Cách vá v1.7.5 | Kết quả |
|---|---|---|
| **R1** — guard margin nhỏ hơn worst-case entry → có thể mất thẻ đóng XML | Buffer 4096→8192 (getdevices + getformats) · guard vòng lặp `offset + 1600 < sizeof-64` (margin ≥ worst-case entry thực tế 1592 = template 60 + 2×esc_id 255 + 2×esc_desc 511) · thẻ đóng **luôn** ghi vào 64 byte đuôi dự trữ |  **Stress test: 9 thiết bị tên ~200 ký tự → reply 3320 byte, có `</networkaudio>`, XML parse well-formed** (thiết bị vượt sức chứa bị loại bỏ an toàn — đúng thiết kế "drop device, không cắt reply") |
| **L (discovery)** — `g_naa.name` chèn thẳng vào XML discovery | `xml_escape_attr()` qua `esc_name[384]`, export prototype sang `naa_protocol.h` |  (name[64] → escaped ≤383, buffer reply 1024 dư sức) |
| Test robustness | `_connect_naa()` retry-connect thay `sleep(0.4)` cố định; bỏ xóa binary sau teardown |  cải thiện (bớt flaky), không yếu hóa assertion nào |

**Thực nghiệm tổng:** build host 0 error · TCP pipeline (start → stream + keepalive → stop) PASS · **127/127 test PASS**.

## 3. DANH SÁCH CÒN LẠI (không đổi so với v1.7.4)

| # | Mức | Vấn đề |
|---|---|---|
| **C5** |  | **Không xác thực toàn hệ thống** — API/MPD/BT mở cho mọi người cùng mạng; hotspot mở. Đề xuất pairing token (LCD + núm xoay) hoặc API key + Basic Auth; password MPD; BT `KeyboardDisplayOnly` |
| L |  | `sendto` discovery dùng snprintf-return chưa clamp (hiện unreachable với name ≤64) · log raw buffer client · temp `$$` · nmcli SSID `-` · indexer double-spawn · `system.conf.d` placeholder rỗng |

## 4. TRẠNG THÁI TỔNG (v1.6.8 → v1.7.5)

```
v1.6.8  : 5 CRITICAL · 9 HIGH · 14 MEDIUM · 15 LOW   ← audit gốc
v1.7.0-2: 0 C · 1 H(XSS) · còn M/L + 7 bug mới N1-N9  ← vá C1-C4, H1-H9
v1.7.3  : XSS sạch, N1-N9 sạch
v1.7.4  : M2/M3/M7/M8/M9/M10 sạch (+1 residual R1 LOW)
v1.7.5  : R1 sạch                                       ← hiện tại: chỉ còn C5 + L-item
```

**Khuyến nghị duy nhất còn lại ở mức phải-làm: triển khai xác thực (C5).** Sau đó dự án có thể coi là an toàn theo tiêu chuẩn thiết bị LAN gia dụng (không tính mô hình threat "người trong mạng nhà hoàn toàn tin được" mà firmware stock vẫn dùng).
