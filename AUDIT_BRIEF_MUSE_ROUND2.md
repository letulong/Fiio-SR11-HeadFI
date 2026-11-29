# SUBMISSION BRIEF — MUSE AUDIT ROUND 2 — delta `5d08aaa6 → HEAD (accfd7e+PHẦN 8–10)` (22/11/2026)

**Dành cho:** MUSE independent re-audit. Điểm vào: diff `5d08aaa6…HEAD` (6 commit: batch 1 → 2e) + `AUDIT_2026-11-22.md` (self-audit 3 vòng + device evidence, PHẦN 1–8).
**Quy tắc đứng:** SR11 CHỈ LÀ TRANSPORTER — DAC/AMP ngoài phạm vi.
**Verify:** suite **163 OK (1 skip)** · paced build 4/4 · clean-checkout build SUCCESS · **LIVE DEPLOY verified trên máy thật 192.168.1.84** (MAC `40ED98132054`).

---

## 1. 6 COMMIT CẦN AUDIT

| Commit | Nội dung |
|---|---|
| `0e68958` | Batch 1 P0: N79/N81/N35/Z3/Z2/N4/N6 — ** N36 overclaim (chỉ có biến chết) — đã fix thật ở batch 2b, xem N98** |
| `1ceafcb` | Batch 2: Z1 DSD native (DSD_U32_BE word-rate) · Z4 telnet gate · Z5 AirPlay merge · Z6 pacing 1-trigger + fill assert · Z7 builder golden pin · Z9 UI truth (B) · Z10 registry stale · Z11 xóa watchdog trùng · Z8 docs |
| `72c3fe1` | Brief round 1 |
| `cc835ad` | Self-audit vòng 1: **N98 (P0) — N36 của batch 1 là overclaim** + N99–N107 |
| `85c0106` | Self-audit vòng 2: verify 9/11 claim MUSE N18–N45 confirmed-open + N108–N110 |
| `3f942cd` | Self-audit vòng 3: N69–N88 verify — **N72 nặng hơn (deploy tool hỏng-at-HEAD)**, **N69 false-positive (fetch >1MB)** |
| `7164e02` | **Batch 2b**: N98 takeover thật (+test 2 connection) · N99 checkpoint stop→start · N19 MODE_SEQ atomic (mkdir-lock) · N20 stop-verify · N39 bounded kill · N40 CLOEXEC · N72 deploy fix · N82/N85/N86/N87 · N102/N103/N108/N109/N110 · golden xoay `7297d475` |
| `2fae29a` | **Batch 2c**: N21/N22 lifecycle · N74 verifier external anchor (+3 negative) · N75 manifest verifier + fixture tests · N76 CI |
| `3800d75` | **Batch 2d**: LIVE DEPLOY trên máy (bằng chứng PHẦN 6) · N70/N71 **XÓA đường flash V640 erase-first** (quyết của chủ máy) · N72 hoàn thiện (remote md5 23/23) · N111/N112 |
| `e2b7f81` | **Batch 2e**: N78 rec md5 hard-fail + pre-erase content verify · N77 daemon-liveness assert + reboot run_cmd + version assert · N76 hermetic round-trip test (5 test) + mutagen pin |
| *(PHẦN 8 commit)* | Deep audit đợt 2: N113 stale-lock self-heal · deploy setsid · residual notes |

## 2. ĐÁM BÁO TRUNG THỰC (kiểm chứng trước)

1. **Golden xoay 2 lần**: `a3a54d8e` (pre-batch-1, Part A pin) → `ee9ce9f2` (batch-1 rebuild N35/N36) → **`7297d475`** (batch-2b rebuild N98/N39/N40/N102). Provenance: merged source, pacing OUT, buffer 100ms/20ms. Pin md5 trong builder; deploy script check built==pin trước khi upload.
2. **N36 đã được fix thật ở batch 2b** (N98) — tick §7b re-tick kèm note; đừng_audit theo tick cũ của batch 1.
3. **DSD word rate** = dsd_rate/32 (DSD64→88200…DSD512→705600) — cơ sở: traffic-analysis doc + host test assert argv; **chưa có bằng chứng on-device** (DAC đang rút trên máy — device test pending).
4. **Z9 chọn phương án B**; N22 spawn shairport trong worker + verify bounded 6s (đồng bộ với N104).
5. **N69 false-positive**: binaries "vắng" của MUSE đều tồn tại (fetch API bỏ qua >1MB — MUSE tự khai báo giới hạn). Preflight part: FIXED (Z7).
6. **N71**: đường flash V640 erase-first đã **XÓA** theo quyết định chủ máy — docs/tests đã cập nhật; v640 builder giữ lại (chỉ build, không flash) với N70 fail-fast.
7. **Ports 23/21 trên máy đang OPEN** vì flag `/usr/data/fiio/enable_debug` CÓ trên device — đúng thiết kế gate; đóng = xóa flag.

## 3. DEVICE EVIDENCE (live 22/11, PHẦN 6 + PHẦN 8 §18)

- Pre-deploy naa md5 = a3a54d8e → post-deploy **7297d475**; 23/23 targets md5-verified on device
- **N98 takeover test ON DEVICE: PASS** (2 connection — old socket EOF)
- dns-sd: `_airplay._tcp` + `_raop._tcp` = **"FIIO SR11 AirPlay"** deviceid 12-hex khớp (Z5 live)
- Engine truth HTTP: naa · mq_player=1 · persistence naa/11 · `naa-status.json` có `output_device`
- Chưa test được (DAC rút): DSD wired, mode-sweep, chất âm Step-0 — PHẦN 6 §15

## 4. MỞ CHO MUSE (thứ tự đề xuất)

- **N73** builder chunk-concat verify + `--skip-extract` stamp
- **N76 rest**: HeadFI sync step, pack_ota round-trip mksquashfs thật
- **N77 rest**: deploy_client (confirmed-open vòng 3: py_compile vacuous `:254`, icons no-hash `:260`, thiếu naa/md5) + deploy_live bundle hash
- **N80** — auth policy: CHỜ QUYẾT CHỦ MÁY (không implement mù)
- **N114 (P3, mới)**: validator str không cap độ dài
- **Z12** (segfault paced build — cần cross-gdb mipsel) → **Z13** (buffer 100/500ms) → mới bật pacing
- **N43/N44/N45** — cần line-ref từ MUSE (self-audit không tái hiện được từ mô tả chung)
- Device tests: PHẦN 6 §15 checklist

## 5. Số liệu verify tổng (22/11)

- Suite: **162 OK (1 skip)** — +9 test mới trong ngày (takeover, fallback, registry stale, DSD argv, verifier round-trip ×5)
- Paced build 4/4 · clean-checkout build SUCCESS ×4 lần · verifier round-trip trên zip thật (57 chunks = anchor)
- Deploy live: SUCCESS, 23/23 md5 on-device, takeover on-device PASS


## 6. BỔ SUNG (deep audit round 3 — PHẦN 9–10)

- Batch 2f: N73 base-zip anchors + skip-extract stamp (45 chunks stock = anchor) · round-trip test mksquashfs thật · N114 str cap 256.
- **Golden xoay lần nữa: `7297d475 → 0430dcef`** (N116 graceful-signal: handler _exit → flag+self-pipe+poll; **macOS accept() không honor SO_RCVTIMEO** — bug chỉ tái hiện trên macOS, CI Linux pass — bài học portability ghi trong code). N117 name-NUL. Double-signal force-exit. Redeploy device: 23/23 md5, golden máy = 0430dcef.
- Claims CONFIRMED thêm: N88–N93 (web/MPD) · N48b (unknown-key drop) · N49/N51/N52/N62/N63 (scripts) · zs_tags N5/N7/N11.
- **N115 (P1 MỚI): N6 fix batch 1 chưa đủ** — vòng skip space/zero trong TRCK vẫn unbound (`zs_tags.c:99`). Batch-1 overclaim lần 2 (sau N36).
- Mở thêm: N116-residual (discovery thread không có self-pipe — chỉ detach; process-exit vẫn dọn), N114-done, N113-done.
