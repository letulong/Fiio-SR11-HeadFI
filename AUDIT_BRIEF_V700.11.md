# SUBMISSION BRIEF — V700.11 tại HEAD `1ceafcb` (22/11/2026) — MUSE RE-AUDIT READY

**Dành cho:** audit độc lập tiếp theo (MUSE). Điểm vào: diff `5d08aaa6 → 1ceafcb` (2 commit).
**Quy tắc đứng giữ nguyên:** SR11 CHỈ LÀ TRANSPORTER — mọi chẩn đoán/fix chỉ xét đường transport (ALSA format, device routing, buffer, mode lifecycle, discovery). DAC/AMP ngoài phạm vi.
**Trạng thái verify:** suite host **156 tests OK (1 skip)** · protocol test chạy cả 2 cấu hình build (golden + `NAA_PACED_BUILD=1`) 4/4 PASS · clean-checkout `build_v700_ota.py` SUCCESS · image build verify từng mục (mục lục dưới).

---

## 1. HAI COMMIT CẦN AUDIT

| Commit | Nội dung |
|---|---|
| `0e68958` | **Batch 1 (P0 security+engine):** N79 stream allowlist + realpath fail-closed · N81 fail-closed urandom · N35 start-OK sau pipeline · N36 single-stream takeover · Z3 spawn kép → 1 worker + checkpoint · Z2 dead-daemon doc/IGMP · N4/N6 zs_tags double-fclose + TRCK bound |
| `1ceafcb` | **Batch 2 (Part B còn lại):** Z1+Z14 DSD native · Z10 registry stale + loud fallback · Z6 pacing double-trigger + fill assert · Z4 telnet/ftp gate · Z7 builder provenance · Z5 AirPlay merge · Z9 UI engine-truth (phương án B) · Z11 xóa watchdog trùng · Z8 docs/manifest |

Checklist §7/§7b trong `AUDIT_2026-11-21.md` đã tick kèm **mức verify** (host vs máy thật). C4 corrections đã áp vào §3j (size/SHA1 thật của file watchdog đã xóa).

## 2. ĐÁM BÁO TRUNG THỰC (điểm MUSE cần kiểm chứng trước)

1. **Pin md5 golden đổi so với Part A:** `tools/naa-sr11d-golden` nay là **`ee9ce9f2fd5ef3cc70d328444640ce94`** (pin trong `build_v700_ota.py`). Lý do: golden được **REBUILD trong commit `0e68958`** sau khi fix N35/N36 trong `naa_control.c` (stat: `Bin 120812 -> 120812`). Pin `a3a54d8e` của Part A là md5 **trước batch** — không phải file lạ. Strings-verified trên ee9ce9f2: `--buffer-time=100000 --period-time=20000`, KHÔNG có chuỗi `DEFERRED` (pacing out), CÓ `[NAA-CTRL] Sent start OK reply…`.
2. **DSD word rate:** chấp nhận công thức `aplay rate = dsd_rate / 32` cho `DSD_U32_BE` (DSD64 2822400→88200…DSD512 22579200→705600). Cơ sở trong repo: `docs/HQPLAYER_NAA_TRAFFIC_ANALYSIS.md` (dsd_rate là BIT rate 2822400–22579200, format `DSD_U32_BE`) + mock hw_params trong `tests/test_fiio_naa_backend.py` (705600/352800 khớp word rate). **Chưa có bằng chứng on-device** — xem §4.
3. **Host exec path thay đổi:** fork-child của start handler giờ chạy CÙNG đường execlp trên host (không còn nhánh `#else` drain-only) — host test assert aplay argv thật qua stub (`NAA_APLAY_LOG`). Khi PATH không có stub aplay, start sẽ fail loud (đúng thiết kế).
4. **Z9 chọn phương án B** (ghi rõ per spec): CGI giữ "ok" nhanh; UI (`index.html` / `index2.html` / `index_v1.html`) poll `get_work_mode` pidof-verified tối đa 8s rồi mới /. Phương án A (result-file) không dùng.
5. **`firmware_manifest.json` giữ pin V640** + `_note` document lý do (mô tả artifact V640 / pack base; V700 pin ở `rec_v700_manifest.json`) — đúng nhánh "HOẶC ghi rõ" của spec Z8.

## 3. BẢN ĐỒ FILE (diff `5d08aaa6 → 1ceafcb`, cho fetch delta)

- `src/naa-sr11d/naa_control.c` — Z1/Z6/Z10/Z14 (start handler classify + DSD gate + registry stale + `#ifdef/#else` data-announce + `g_output_device` field)
- `src/naa-sr11d/Makefile` — `PACING=1` variant (`naa-sr11d-host-paced`), mặc định không pacing
- `build_v700_ota.py` — Z4 gate telnet/ftp · Z5 conf name · Z7 NAA_BIN pin + preflight + md5 verify kép
- `src/scripts/fiio-wifi-watchdog.sh` + `src/scripts/airplay-detect-dac.sh` — Z5 deviceid strip + tên "FIIO SR11 AirPlay"
- `src/www/index.html` / `index2.html` / `index_v1.html` — Z9 confirmEngineMode
- `src/fiio-wifi-watchdog.sh` — **XÓA** (Z11)
- `tests/test_naa_sr11d_protocol.py` — fill asserts (Z6.3/N32) + 2 test mới (DSD argv + registry stale) + paced variant
- `CHANGELOG.md` (V700.11 + catch-up V700.4–V700.10) · `WALKTHROUGH.md/_EN/_ZH` (V700 status + mode table + DSD) · `firmware_manifest.json` (_note) · `AUDIT_2026-11-21.md` (tick + C4) · `.gitignore` (`._*`, host-paced) · zip V700 build lại

## 4. CÒN MỞ (thứ tự đề xuất giữ nguyên §6)

- **Z12** segfault paced build — cần cross-gdb mipsel (task, không phải code change); sau đó **Z13** buffer decision → mới bật pacing ở Makefile. Defect double-trigger của pacing đã sửa sẵn (Z6).
- **Z15** giảm nguồn spawn mq_player (dedup guard chỉ là lưới).
- **N80** auth ON mặc định hay auto-enable khi hotspot up — **chờ quyết định chủ máy**.
- **N69–N72** build/deploy P0 (clean-checkout ĐÃ verify cho V700 builder; còn v640 builder/flash paths).
- **P1/P2 còn lại** theo §7b: N18–N22 mode lifecycle, N37–N45 daemon, N47–N67 scripts/network, N82–N93 web/MPD, N5–N14 tags/display, N27/N28 provenance, N31 hermeticity.

## 5. DEVICE TESTS ĐANG CHỜ MÁY THẬT (không verify được từ repo)

1. `md5sum /usr/data/bin/naa-sr11d` — máy đang chạy golden nào (kỳ vọng `ee9ce9f2…` sau khi live-deploy)?
2. DSD64→DSD512 Direct SDM có dây: `naa.log` start OK + `hw_params` `DSD_U32_BE` + rate đúng; DoP không regress.
3. `dns-sd -B _airplay._tcp` + `_raop._tcp`: 1 entry "FIIO SR11 AirPlay", deviceid 12-hex khớp nhau.
4. Port scan 23/21 sau flash V700.11 (mặc định đóng).
5. Kill-daemon self-heal ≤90s; 5 lần chuyển mode → `pidof mq_player | wc -w` = 1 suốt quá trình.
6. Bảng xrun 100ms vs 500ms cho Z13 (kèm quyết định buffer golden).
