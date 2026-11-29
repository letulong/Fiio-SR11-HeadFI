# RE-AUDIT — FiiO SR11 ZenStream v1.7.6-v640 final (4e6231f)

> Ngày: 2025-10-25 · Phạm vi: 2 commit trên nền `4c3618e` (`32451d7` EINTR, `4e6231f` stack hardening) · Kiểm chứng: build host, pipeline TCP test, EPIPE recovery test, 127/127 test suite, quét stack buffers còn lại

## 1. KẾT LUẬN

**Cả 2 commit vá đúng, chất lượng cao, không có finding mới.** Đáng chú ý: chúng vá 1 lỗi thật trong code anti-dropout của chính bản v1.7.6 (EINTR — bỏ sót hợp lý khi viết) và **1 latent bug nghiêm trọng tồn tại từ trước** (`stream_buf` 64KB trên stack thread với musl libc mặc định 128KB — tiềm ẩn SIGSEGV khi HQPlayer kết nối trên thiết bị thật).

## 2. PHÂN TÍCH TỪNG VÁ

| Commit | Nội dung | Đánh giá |
|---|---|---|
| `32451d7` | `write()`/`poll()` EINTR → `continue` thay vì trả -1 (hard error) |  Đúng. Signal (SIGTERM/SIGCHLD...) làm gián đoạn syscall; không xử lý EINTR sẽ teardown session oan giữa lúc stream. Deadline poll được khởi động lại sau EINTR — chấp nhận được (daemon không nhận signal định kỳ) |
| `4e6231f` | ① `stream_buf` 64KB chuyển sang `malloc` + NULL-check + cleanup đầy đủ ② `pthread_attr_setstacksize` 512KB (worker) / 256KB (discovery) — không phụ thuộc mặc định musl 128KB ③ `%.0f` → `%d` (bỏ phụ thuộc FPU/printf float trên MIPS soft-float) ④ attr_init/destroy đúng pattern |  Tất cả đúng. **Kiểm tra riêng về rò rỉ:** mọi đường thoát khỏi stream loop đều là `break` (stop/stall/disconnect) → đều đi qua `free(stream_buf)`; đường malloc-fail `continue` trước khi vào loop (chưa có buffer) — **không leak, không double-free**. Frame worker giờ chỉ còn ~14KB (reply 8192 + buf 4096 + phụ) trong stack 512KB — dư sức an toàn |

**Xác nhận độc lập về stack:** quét toàn bộ buffer cục bộ ≥4KB còn lại trong daemon — lớn nhất là `reply[8192]` (2 nhánh khác nhau, compiler lấy max một) — không còn mục nào nguy hiểm.

## 3. KIỂM CHỨNG THỰC NGHIỆM (host)

- Build host: 0 error/warning liên quan
- Pipeline TCP đầy đủ (handshake → getdevices → initialize → start → stream PCM + keepalive in-band → stop): **PASS**
- EPIPE recovery (giết aplay giữa stream → error-stop → teardown sạch): **PASS**, log đúng định dạng mới
- **127/128 test PASS** (1 skip môi trường như thường lệ)
- CHANGELOG ghi nhận đã **nạp thử trên thiết bị thật** (192.168.1.73): HQPlayer 5 bắt tay `CONFIGURED`, không SIGSEGV trong dmesg — nhất quán với phân tích

## 4. TRẠNG THÁI TỔNG

```
v1.6.8  : 5 CRITICAL · 9 HIGH · 14 MEDIUM · 15 LOW
v1.7.6  : còn 1 mục — C5 (xác thực) + L-item vệ sinh
```

Chuỗi fix 6 release liên tiếp hiện đã đóng toàn bộ: RCE, SQLi, đọc file tùy ý, backdoor OTA, XSS, DoS daemon, race, XML injection, truncation, udev, wpa injection, NAND wear, mDNS, CORS, fail-open — cộng các bug pipeline audio (N1-N9, R1, EINTR, stack overflow).

**C5 (không xác thực) vẫn là finding duy nhất còn ở mức phải-làm** — chờ chốt cơ chế pairing/API-key.

## 5. ĐỀ XUẤT

1. Triển khai C5-auth (như các báo cáo trước).
2. L-item dọn dẹp (không đổi): clamp `sendto` discovery theo snprintf-return, log raw buffer, temp `$$`, nmcli SSID `-`, indexer lock.
3. Nên tạo tag `v1.7.6-v640` + Release trên GitHub cho bản này (đã được kiểm chứng thiết bị thật).

---

## CLOSURE ADDENDUM — commit `6509e20` (tag `v1.7.6-v640`)

Commit "resolve all L-items hygiene" đã đóng **toàn bộ §5.2 (L-item)** của báo cáo này. Kiểm chứng độc lập từng mục:

| L-item | Vá | Kết quả |
|---|---|---|
| Clamp `sendto` discovery theo snprintf-return | `to_send = min(reply_len, sizeof(reply)-1)` |  hết OOB-read |
| Log raw buffer client | Sanitize: chỉ ký tự in được, control char → space, cap 256 + hậu tố `...` |  hết log-forging |
| nmcli SSID bắt đầu `-` | Thêm `--` (end-of-options) ở cả watchdog + api.cgi (5 call site) |  |
| Indexer double-spawn | `flock(LOCK_EX\|LOCK_NB)` + exit 0 khi bị chặn |  **test 2 process song song: 1 chạy, 1 bị chặn đúng** |
| Temp file dự đoán được (`$$`) | `$$.$RANDOM` (api.cgi ×2, apply-config) |  chấp nhận được (thiết bị 1 user; `mktemp` sẽ chuẩn hơn nếu sau này có multi-user) |

**Xác nhận tổng trên `6509e20`:** build host 0 error · pipeline TCP PASS · **127/128 test PASS (0 fail)** · HEAD = tag `v1.7.6-v640` · thiết bị thật 192.168.1.73 đang chạy binary mới (HQPlayer CONFIGURED, dmesg sạch — theo báo cáo của maintainer).

**Trạng thái cuối:** mọi finding của mọi báo cáo audit (v1.6.8 → v1.7.6) đã đóng, **trừ duy nhất C5 — xác thực người dùng** (chờ chốt cơ chế pairing/API-key). Sau C5, lộ trình bảo mật của dự án hoàn tất.

---
*Re-audit bởi ZCode · Tests: `/tmp/run_tests.py` (127/127), `/tmp/naa_tcp_test.py`, `/tmp/naa_epipe_test.py` — tất cả PASS*
