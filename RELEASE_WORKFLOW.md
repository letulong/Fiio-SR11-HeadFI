# QUY TRÌNH PHÁT HÀNH — 2 REPO (BẮT BUỘC MỖI LẦN RELEASE)

> Mọi lần xuất bản firmware phải cập nhật **CẢ HAI** repo dưới đây. Không được bỏ repo nào.

## Vai trò từng repo

| Repo | Vai trò | Được đẩy gì |
|---|---|---|
| `letulong/FiiO-SR11-ZenStream` | **REPO FULL** — nơi làm việc, mã nguồn, audit, tests | Mọi thứ: code, CHANGELOG, zip OTA, tag, release notes |
| `letulong/Fiio-SR11-HeadFI` | **REPO CỘNG ĐỒNG** — chỉ để tải firmware, không xem/sửa code | **CHỈ**: file zip trong Release (+ README hướng dẫn cài đặt, KHÔNG bao giờ push source) |

## Các bước chuẩn mỗi lần release

Thay `Vxxx` = tên bản thống nhất (hiện tại `V700`) trên CẢ HAI repo để tránh lẫn lộn version/Beta.

### 1. Build & verify (trên macOS — tools/mksquashfs + tools/unsquashfs arm64 có sẵn)
```bash
# Đóng gói V700 từ stock OTA base zip (SR11_update_*.zip, vd SR11_update_20250613_v630.zip)
python3 build_v700_ota.py --base-zip ../SR11_update_20250613_v630.zip --version 700
python3 tools/verify_ota_zip.py FiiO_SR11_ZenStream_V700_Custom_OTA.zip
# PHẢI ra: [SUCCESS] OTA Zip verified against external anchors (size/md5-chain/sha256 sidecar).
cp FiiO_SR11_ZenStream_V700_Custom_OTA.zip SR11_update_v700.zip  # tên chuẩn cho người dùng cắm USB
```

### 2. Kiểm chứng trên thiết bị thật trước khi phát hành
- Flash thực tế / verify các endpoint chính: `status` (JSON hợp lệ), `albums`, `browse`, `cover`, `get_work_mode`, USB DAC, Roon Ready, NAA, AirPlay 2 đơn tên, núm vặn ↔ Web UI sync.

### 3. Đẩy LÊN CẢ HAI repo (bắt buộc)
```bash
# Repo FULL
git push origin main
gh release upload V700 FiiO_SR11_ZenStream_V700_Custom_OTA.zip SR11_update_v700.zip \
  --clobber --repo letulong/FiiO-SR11-ZenStream

# Repo CỘNG ĐỒNG (chỉ 1 file USB ready `SR11_update_v700.zip` + README/About — KHÔNG push source)
gh release upload V700 SR11_update_v700.zip \
  --clobber --repo letulong/Fiio-SR11-HeadFI
```

### 4. Checklist notes (cả 2 repo giống nhau về nội dung kỹ thuật)
- [ ] Thống nhất nhãn `V700` xuyên suốt README / About / Releases (không để lẫn `V640` / `V678` / `Beta`)
- [ ] MD5 + SHA-256 mới của zip (cập nhật sau mỗi rebuild)
- [ ] Hướng dẫn cài đặt **CHỈ QUA USB 1 file (`SR11_update_v700.zip`)** — không hướng dẫn nạp qua Web hay LAN cho người dùng phổ thông
- [ ] Rollback bằng zip gốc FiiO (`SR11_update_v6xx.zip`) qua USB
- [ ] Giới hạn đã biết của bản

### 5. Ghi nhớ
- Repo cộng đồng **không bao giờ** chứa mã nguồn — chỉ README (4 ngôn ngữ VI/EN/ZH/RU
  + bảng so sánh firmware gốc) và Release.
- Zip trong repo full được commit vào nhánh để lưu hành; zip cộng đồng chỉ tồn tại
  trong Release.
- Sau mỗi lần `pack_ota` rebuild, hash thay đổi → luôn cập nhật hash trong notes
  CẢ HAI repo trước khi kết thúc.
