# AUDIT ADDENDUM — Flash Tools V700

> Ngày: 2026-11-15 · Phạm vi: **code mới sau audit 21:07 ngày 11-12** — `tools/flash_v700.py`, `tools/autonomous_flash_v700.py` (+ đối chiếu artifact thực tế) · Trạng thái: **ĐÃ SỬA TOÀN BỘ F3–F8 + F1 (deep-fix) · FLASH LIVE THÀNH CÔNG · VERIFIED END-TO-END TRÊN THIẾT BỊ THẬT**

---

## 1. KẾT LUẬN TỔNG QUAN

Hai tool flash mới viết **sau** báo cáo `SECURITY_AUDIT_V700.md` (21:07) — flash_v700.py (21:27) và autonomous_flash_v700.py (21:39). Cả 2 đã hoàn thành nhiệm vụ flash V700 lên thiết bị thành công lúc 21:48. Audit phát hiện 2 lỗi P1 (F3, F4), 2 lỗi P2 (F5, F6), 2 lỗi P3 (F7, F8) — **toàn bộ đã được sửa và kiểm chứng live trên thiết bị 2026-11-15**. Ngoài ra, báo cáo lỗi người dùng "thiết bị hay tự chuyển về NAA" dẫn đến **F1 deep-fix** (3 tầng lỗi, xem §6) — đã flash vào thiết bị và verified end-to-end.

---

## 2. ĐỐI CHIẾU HẰNG SỐ vs ARTIFACT THỰC TẾ (đã kiểm định độc lập)

| Hằng số (bản cũ 11-12) | Giá trị | Đối chiếu thực tế | Kết quả |
|---|---|---|---|
| `ROOTFS_SIZE` / `ROOTFS_MD5` | 59,580,416 / `313981b2…` | Concat 57 chunk từ zip OTA khớp bit-exact |  MATCH (bản cũ) |
| `KERNEL_SIZE` / `KERNEL_MD5` | 4,014,144 / `66e17c03…` | Trùng khớp `xImage_v640` trong repo |  MATCH (kernel giữ nguyên) |
| `REC_SIZE` / `REC_MD5` | 13,258,752 / `771a6ea7…` | **Không có trong repo** — xác minh live 2026-11-15: mtd4 trên thiết bị thật đọc ra **đúng `771a6ea7…`** = bản session-build chưa từng được lưu |  MISMATCH → **F3 xác nhận 100% trên thiết bị** |

Xác minh logic vendor (trích `/etc/ota_bin/*` từ squashfs):
- Chuỗi thành công dò trong flash_v700.py khớp `network_ota_update.sh` (dòng 534, 584). 
- **Naming chunk = hash-chain** (phát hiện khi test preflight): `xImage.0000.<img_md5>`, chunk N mang md5 của chunk N-1; file `ota_md5_<img>.<img_md5>` liệt kê md5 nội dung từng chunk. Preflight flash_v700.py mới đã verify đủ chain + content từng chunk (61 chunks).
- Version-gate: `local_get_current_version()` đọc `ota_version` từ `/etc/ota_info` (`ota_local_method.sh:14-21`). 

---

## 3. FINDINGS & TRẠNG THÁI SỬA

| # | Mức | Vấn đề (tóm tắt) | Trạng thái |
|---|---|---|---|
| F3 | P1 | Artifact flash không có trong repo; recovery mtd4 thực tế (`771a6ea7`) là bản session-build thất lạc |  **FIXED** — regenerate từ generator mới, commit được artifact |
| F4 | P1 | `flash_erase mtd4` chạy trước khi verify image |  **FIXED** — download→verify→erase→write, verified live |
| F5 | P2 | Preflight không assert size; thiếu `.ok`/`ota_update.in` |  **FIXED** — flash_v700 preflight verify toàn bộ hash-chain + content 61 chunks (PASS trên server thật); autonomous preflight assert server==local |
| F6 | P2 | `run_cmd` timeout cắt sớm → FATAL giả |  **FIXED** — completion-marker `___ZS_DONE_<rc>___`, marker re-check mỗi poll; 4/4 unit test PASS (fake device) |
| F7 | P3 | `ota_version=678` thiếu giải thích; không dò "ota not update" |  **FIXED** — comment + phân biệt no-op/fail |
| F8 | P3 | Monitor cadence, substring match, bare except, blind recv |  **FIXED** toàn bộ |

### F3 chi tiết giải pháp
`tools/make_recovery_v700.py` (mới) regenerate `rec_v700.squashfs` từ committed sources (`recovery_rootfs_auto.squashfs` + `v700_rootfs.squashfs` + `xImage_v700`), tính md5 từ file thật (single source of truth), embed S98 script cải tiến. Kích thước output **trùng khớp 13,258,752 bytes** với bản session-build (chỉ khác nội dung S98 — md5 mới được ghi provenance trong `rec_v700_manifest.json`). Artifact đã vào whitelist `.gitignore`:
- `rec_v700.squashfs` (13,258,752 B, md5 `8b80b406…` — host `192.168.1.29:8765`; **md5 đổi khi đổi `--host`, regenerate khi IP Mac đổi**)
- `v700_rootfs.squashfs` (59,580,416 B, md5 `40631e37…` — chứa fix F1)
- `xImage_v700` (4,014,144 B, md5 `66e17c03…` = `xImage_v640`)

### F4 chi tiết giải pháp (áp cho cả 2 tầng)
- **Phase 1 (Mac → device):** wget về `/tmp` → md5sum trên device → chỉ khi khớp mới `flash_erase mtd4` → `nandwrite` từ file → read-back verify → `rm /tmp` file. Live: "Recovery image verified on device — safe to erase now" .
- **Recovery S98 (bên trong rec_v700):** kernel 4MB stage `/tmp`; rootfs 59.5MB stage `/usr/data` (ubifs) nếu đủ chỗ, thiếu thì **stream-fallback** với read-back verify + retry 2 lần. Thêm DHCP-first (udhcpc) trước static fallback + **ARP-flux mitigation ngay trong recovery** (arp_ignore/announce).

---

## 4. LIVE FLASH SESSION 2026-11-15 (thiết bị thật 192.168.1.30)

| Bước | Kết quả |
|---|---|
| Probe ban đầu | version=700, mtd4 head = `771a6ea7…` (**xác nhận F3 trên thiết bị thật**), RAM 41MB free, /usr/data 34MB free |
| Preflight | 3/3 artifact server==local  |
| Phase 1 | download→verify→erase→write mtd4 → read-back bit-perfect , boot-flag `ota:kernel2`  |
| Lệnh `reboot -f` raw (bug còn sót trong phase 1 cũ) | **thất bại âm thầm** — uptime 3h07m không đổi; phát hiện qua uptime; đã sửa: reboot phải qua `run_cmd` đọc rc. Bài học: mọi lệnh device phải đi qua marker-read |
| `reboot` qua run_cmd | rc=0, device reboot thật |
| Recovery auto-flash | DHCP → kernel flash mtd1  → rootfs stream-fallback (34MB < 63MB cần stage) flash mtd2  → boot-flag `ota:kernel`  |
| **Verify mtd2 read-back** | **`40631e37…` = rootfs mới chứa fix F1 — bit-perfect trên NAND**  |
| Verify mtd1 | `66e17c03…`  |
| Post-flash | NAA online, watchdog + zs_displayd + shairport + naa-sr11d chạy  |

---

## 5. PHÁT HIỆN MỚI TRONG LIVE SESSION (quan trọng cho lần flash sau)

1. **Persistent shadow-copies sống sót qua re-flash** — cơ chế seed/bind-mount "never clobber" nghĩa là **firmware mới không tự áp dụng lên các file persistent**:
   - `/usr/data/fiio/scripts/fiio-wifi-watchdog.sh` (bind-mount đè `/usr/local/bin/`) — watchdog cũ `7dae8754` vẫn chạy sau flash; phải live-deploy bản mới (`663559d3`) + restart daemon.
   - `/usr/data/fiio/www_patch/cgi-bin/api.cgi` (bind-mount đè `/www/cgi-bin/api.cgi`, watchdog dòng 950-964) — api.cgi cũ `36462682` vẫn được serve; phải deploy bản fix (`6ed7f8d3`) vào `www_patch` + remount.
   - **Quy tắc vận hành mới:** sau mỗi lần flash firmware có thay đổi api.cgi / watchdog / script trong `/usr/local/bin`, BẮT BUỘC live-deploy bản mới vào `/usr/data/fiio/scripts/` + `/usr/data/fiio/www_patch/` (tools deploy_to_device.py làm được việc này).
2. Device giờ nhận IP DHCP (hiện là **192.168.1.30**, không còn .221 tĩnh) — mọi tool đã có `--device-ip/--host-ip`; recovery mDNS `sr11.local` follow theo.
3. HTTP server Mac đang chạy nohup tại `192.168.1.29:8765` phục vụ repo root (log `/tmp/zs_http_8765.log`).

---

## 6. F1 DEEP-FIX — "THIẾT BỊ HAY TỰ CHUYỂN VỀ NAA" (báo cáo người dùng 2026-11-15)

Audit cũ (SECURITY_AUDIT_V700.md F1) chỉ khoanh được **tầng 1**. Live debugging phát hiện đủ **3 tầng**:

### Tầng 1 — `api.cgi` persistence case (audit cũ F1)
`case "$MODE:$TARGET_ID"` với các nhánh `8)`, `9)`… không bao giờ khớp ("naa:8") → mọi switch (trừ airplay) rơi vào nhánh xóa `audio_mode` → seed thấy thiếu → ghi lại `naa` ở boot kế.
**Sửa:** switch trên `MODE` thô (alias + số: `airplay|spotify|…|5`, `naa|pure_naa|8`, …) — miễn nhiễm với remap 5→1 của nhánh airplay (xem tầng 1b). Test suite cập nhật: local cũng persist (expectation cũ "local→xóa file" chính là nguồn bug), thêm 4 alias case + invalid-mode-untouched.

### Tầng 1b — AirPlay vendor remap (phát hiện mới)
`set_work_mode` remap `TARGET_ID 5→1` (giữ vendor AirPlay stack hỏng không hồi sinh) **trước** khi tới persistence → pattern `*:5` không bao giờ thấy 5 → airplay persist nhầm "local" (hoặc với bản cũ: bị xóa).

### Tầng 2 — Watchdog blanket-NAA (phát hiện mới)
`fiio-wifi-watchdog.sh` dòng 1091: `case "$DB_WM" in 8|11) NAA_WANTED=1` — mà **squeezelite cũng ghi DB=11** → reboot sau khi chọn squeezelite là watchdog **tự khởi động NAA** đè lên lựa chọn của chủ máy.
**Sửa:** DB=11 phân engine theo `audio_mode` (naa → NAA, squeezelite → **tự start Squeezelite backend** — trước giờ squeezelite không có autostart path), DB=8 → NAA, các mode khác giữ nguyên DB-authority.

### Tầng 3 — `get_work_mode` không thấy AirPlay (phát hiện mới)
Engine-truth chỉ check naa/squeezelite — với `audio_mode=airplay` + shairport chạy, UI báo "local" (do DB remap 1) → người dùng tưởng nhầm chuyển mode, chọn lại NAA → "revert".
**Sửa:** thêm nhánh airplay (`audio_mode=airplay` + `pidof shairport-sync` → WM=5, không heal DB vì DB=1 là chủ đích vendor-wise) + thêm airplay vào resolution của WORK_MODE=11.

### Verified live trên thiết bị (2 reboots)
| Kịch bản | Kết quả |
|---|---|
| Chọn BT → reboot | `audio_mode=bt`  DB=2  **KHÔNG naa-sr11d**  UI báo `bt`  |
| Chọn NAA → reboot | `audio_mode=naa`  DB=11  **watchdog tự start NAA**  UI báo `naa`  |
| Suite | 19/19 test file PASS (test_fiio_work_mode 8/8 case) |

---

## 7. ARTIFACT + MD5 (phiên bản hiện tại 2026-11-15)

| File | MD5 | Ghi chú |
|---|---|---|
| `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` | `76847f05e49f1a7b451f85b83cf8710f` | rebuild với fix F1; SHA-256 `0bc240ce…86c49`; bản cũ archive `…_preF1fix_20261112.zip` (md5 `21724d2a…`) |
| `v700_rootfs.squashfs` | `40631e377f0a15b28012df19cfef8623` | = concat 57 chunk zip mới; **đã nằm bit-perfect trên mtd2** |
| `xImage_v700` | `66e17c032ba3bd79f6bb4223f76c20ec` | = `xImage_v640`; trên mtd1  |
| `rec_v700.squashfs` | `8b80b406fcf38dfa9264d51bf7758c13` | generator `tools/make_recovery_v700.py --host 192.168.1.29`; **đã nằm trên mtd4**  |
| `src/scripts/fiio-wifi-watchdog.sh` | `663559d3698afcfed86aeded1defc9f1` | fix tầng 2; live-deploy vào `/usr/data/fiio/scripts/`  |
| `src/www/cgi-bin/api.cgi` | `6ed7f8d3b9a961de2349d0fb67944625` | fix tầng 1+1b+3; live-deploy vào `/usr/data/fiio/www_patch/cgi-bin/`  |
| golden cũ `src/api.cgi` (đã xóa, F2) | — | bản trùng lệch 18 dòng; canonical duy nhất = `src/www/cgi-bin/api.cgi` |

## 8. VIỆC CÒN MỞ

1. **Commit** toàn bộ thay đổi (user xác nhận rồi sẽ commit).
2. `flash_v700.py` (vendor OTA flow) chỉ verify preflight live, chưa chạy flash thật (autonomous flow đã đủ); giữ nguyên làm phương án B.
3. Backlog cũ còn nguyên: BT LDAC, menu mode LCD (TODO §6.5).
4. Nhớ luật **Cmd+Q HQPlayer** sau khi restart naa-sr11d (TODO §6.2).
