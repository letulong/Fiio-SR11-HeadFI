# AUDIT & VERIFICATION REPORT — ZenStream V700 Custom OTA

> Ngày: 2026-11-12 · Phiên bản: **V700** (`FiiO_SR11_ZenStream_V700_Custom_OTA.zip`) · Trạng thái: **SẴN SÀNG FLASH** · Kiểm chứng: Hash-chain 88/88, Static check 100%, Test suite 18/19 files PASS (1 Finding ngỏ đã khoanh vùng)
>
> **UPDATE 2026-11-15:** Finding F1 (mode persistence) đã fix sâu hơn mức khoanh vùng ban đầu — thật ra có 3 tầng lỗi (api.cgi persistence + watchdog blanket-NAA + get_work_mode airplay), đã flash vào thiết bị và verified live. Finding F2 (src/api.cgi trùng) đã xóa. Chi tiết: `SECURITY_AUDIT_V700_FLASH_TOOLS.md` §6. Zip hiện tại md5 `76847f05e49f1a7b451f85b83cf8710f` (rebuild); bản audit dưới đây mô tả zip cũ `21724d2a…` (archive `…_preF1fix_20261112.zip`).

---

## 1. KẾT LUẬN TỔNG QUAN

Bản firmware **ZenStream V700** đóng gói thành công quy trình build độc lập (macOS-native reproducible build), giải quyết triệt để vấn đề phụ thuộc môi trường Windows/gensquashfs.exe cũ. Toàn bộ các cải tiến vận hành quan trọng (HQPlayer NAA 384k/32 native, AirPlay 2 4.3.4 soft-float, cơ chế chống ARP-flux mạng, LCD daemon, watchdog self-heal) đã được tích hợp trực tiếp vào phân vùng SquashFS gốc và cơ chế idempotent seed `/usr/data`.

- **Toàn vẹn gói OTA:** Khớp 100% bit-level integrity (57 rootfs chunks, 88 MD5 entries, 89 SHA-256 entries).
- **10/10 Core Components:** Khớp mã băm golden checksum.
- **Static Analysis:** `sh -n` và `py_compile` PASS 100% trên toàn bộ dự án.
- **Phát hiện mới:** 1 lỗi logic định tuyến `case` trong `api.cgi` (Finding F1) và 1 tệp dư thừa gây nguy cơ lệch mã nguồn (Finding F2).

---

## 2. KIỂM ĐỊNH TOÀN VẸN GÓI FIRMWARE (OTA ARTIFACT)

### 2.1 Thông số gói phát hành

| Thông số | Giá trị xác minh |
|---|---|
| **Tệp tin** | `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` |
| **Kích thước** | 74,455,560 bytes (~71.0 MiB) |
| **MD5** | `21724d2a4628118356b1b33eaa3dba13` |
| **SHA-256** | `570566b284485c137633886f75167d55d8765d5337d5c88274e975cb54b6a1ec` |
| **Số lát SquashFS** | 57 lát (`rootfs.squashfs.0000.*` → `.0056.*`) |
| **Version Stamp** | `version.in` = `700`, `ota_info` = `ota_version=700` |
| **Hash-chain** | 88/88 MD5 khớp (`md5_file_info.txt`), 89/89 SHA-256 khớp |

### 2.2 Bảng đối chiếu Golden Checksum các thành phần nạp sẵn

| Thành phần | Đường dẫn nguồn | MD5 Golden | Trạng thái |
|---|---|---|---|
| **NAA Engine** | `src/naa-sr11d/naa-sr11d` | `3aab6b0aa6f70c07a8d16287f5a24806` | MATCH |
| **AirPlay 2 (Truncated)** | `seed/bin/shairport-sync` (ELF PT_LOAD) | `0e78510c379a2f275a5e3ecde30bb39c` | MATCH |
| **PTP Clock Sync** | `src/airplay/nqptp-1.2.4-mipsel-sf` | `9bd53c692a61a400ae649dfc723cd929` | MATCH |
| **ALSA Minimal Conf** | `src/airplay/alsa_min.conf` (rev4) | `72c1e5c4f3e5b87b7e829fc410532b2b` | MATCH |
| **Vendor Neutralizer** | `src/airplay/libnoavahi.so` | `c71920505dde99911db67c9ea2310363` | MATCH |
| **Player Wrapper** | `src/airplay/mq_player_wrap` | `280a6a0cd79e7080d6fa1de3968fa66a` | MATCH |
| **Watchdog Daemon** | `src/scripts/fiio-wifi-watchdog.sh` | `7dae8754de6e20f875873d78aa274651` | MATCH |
| **NAA Backend** | `src/scripts/fiio-naa-backend.sh` | `485bbb3abe688b43757bad54bcb684fc` | MATCH |
| **System Tune (Net fix)** | `src/scripts/fiio-system-tune.sh` | `b6438bc5f861c296fcbc08ece7a6ef7f` | MATCH |
| **LCD Daemon** | `tools/zs_displayd-mipsel` | `ec2286ce488ca1f6f795b17951a30013` | MATCH |
| **Multi-call Binary** | `busybox-mod` | `e3f48591199eaa0ef4b287c144de4c12` | MATCH |

---

## 3. PHÂN TÍCH AN TOÀN MẠNG & GIẢI PHÁP ARP-FLUX

### 3.1 Bản chất lỗi mạng (ARP-Flux)
- **Cấu hình phần cứng:** FiiO SR11 sở hữu 2 giao diện mạng đồng thời: `eth1` (Ethernet LAN, MAC `40:ed:98:13:20:54`) và `wlan0` (Wi-Fi, MAC `54:78:c9:63:e2:1c`). Khi cả hai cùng kết nối vào một dải mạng con (Subnet `192.168.1.0/24`), Linux kernel ở thiết lập mặc định (`arp_ignore=0`, `arp_announce=0`) sẽ trả lời bản tin ARP Request cho bất kỳ địa chỉ IP nào trên bất kỳ giao diện nào nhận được bản tin.
- **Hậu quả:** Router và máy tính (Mac) bị ô nhiễm bộ nhớ đệm ARP (ARP Cache Poisoning/Flux) — lưu trữ MAC Wi-Fi cho IP LAN hoặc ngược lại. Mặc dù mDNS (UDP multicast) và bản thân ARP vẫn hoạt động, toàn bộ kết nối TCP Unicast (Telnet cổng 23, Web cổng 80/8080, NAA cổng 43210, AirPlay cổng 5050) đều bị từ chối với lỗi `No route to host`.

### 3.2 Cơ chế bảo vệ đã tích hợp trong V700
Đã được đưa trực tiếp vào `src/scripts/fiio-system-tune.sh` (chạy tự động trong init script và chu kỳ watchdog):
```sh
if [ -d /sys/class/net/eth1 ] && [ -d /sys/class/net/wlan0 ]; then
    echo 1 > /proc/sys/net/ipv4/conf/all/arp_ignore 2>/dev/null || true
    echo 2 > /proc/sys/net/ipv4/conf/all/arp_announce 2>/dev/null || true
    if command -v ip >/dev/null 2>&1; then
        ip route replace 192.168.1.0/24 dev eth1 metric 10 2>/dev/null || true
        ip route replace 192.168.1.0/24 dev wlan0 metric 200 2>/dev/null || true
    fi
fi
```
- `arp_ignore=1`: Chỉ trả lời ARP nếu địa chỉ IP mục tiêu được gán chính xác trên giao diện nhận request.
- `arp_announce=2`: Luôn ưu tiên phát quảng bá địa chỉ IP nguồn khớp với dải đích.
- Metric phân cấp: `eth1 metric 10` (ưu tiên cao nhất cho đường dây có dây ổn định khi truyền audio và flash), `wlan0 metric 200` (dự phòng).

---

## 4. CÁC PHÁT HIỆN MỚI TRONG ĐỢT AUDIT (FINDINGS)

### Finding F1 (Medium — Functional Regression / Mode Persistence Drop)
- **Vị trí:** `src/www/cgi-bin/api.cgi`, dòng 3649 (và bản build squashfs rootfs).
- **Mô tả:** Commit `b61c434` chuyển khối xét duyệt từ `case "$TARGET_ID" in` sang `case "$MODE:$TARGET_ID" in`, bổ sung mẫu `airplay:*)` nhưng giữ nguyên các nhánh `8)`, `9)`, `5)`, `2)`, `4)`, `6)`, `1)`.
- **Hệ quả:** Khi chuyển sang NAA (`MODE=naa`, `TARGET_ID=8`), chuỗi đem so sánh là `"naa:8"`. Giá trị này không khớp với `8)`, dẫn đến việc rơi vào nhánh `*) rm -f /usr/data/fiio/audio_mode /tmp/audio_mode`.
  - Tệp `audio_mode` bị xóa ngoài ý muốn.
  - Khi thiết bị khởi động lại, script seed `/usr/project/zenstream-seed.sh` thấy thiếu `audio_mode` sẽ tự động ghi đè lại thành `naa`, làm mất lựa chọn mode trước đó của người dùng nếu họ đã chuyển sang mode khác (như Squeezelite/Local).
  - Khiến test case `test_audio_mode_persistence_and_cleanup` trong `tests/test_fiio_work_mode.py` bị FAIL.
- **Khuyến nghị khắc phục:**
  Sửa các nhánh so khớp hỗ trợ cả tiền tố mode lẫn target ID:
  ```sh
  case "$MODE:$TARGET_ID" in
      airplay:*|*:5) echo "airplay" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
      naa:*|*:8) echo "naa" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
      squeezelite:*|*:9) echo "squeezelite" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
      bt:*|*:2) echo "bt" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
      dlna:*|*:4) echo "dlna" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
      roon:*|*:6) echo "roon" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
      local:*|*:1) echo "local" > "$AUDIO_MODE_FILE" 2>/dev/null || true ;;
      *) rm -f /usr/data/fiio/audio_mode /tmp/audio_mode 2>/dev/null || true ;;
  esac
  ```

### Finding F2 (Low — Repository Hygiene / Duplicate File Desync)
- **Vị trí:** `src/api.cgi` (4,357 dòng).
- **Mô tả:** Tồn tại tệp trùng `src/api.cgi` nằm ngoài thư mục `src/www/cgi-bin/api.cgi`. Tệp này bị lệch 18 dòng so với tệp chính thức được deploy và đóng gói OTA.
- **Khuyến nghị khắc phục:** Xóa bỏ `src/api.cgi` hoặc tạo symlink trỏ về `src/www/cgi-bin/api.cgi` để tránh trường hợp lập trình viên sửa đổi nhầm tệp nguồn không có hiệu lực.

---

## 5. ĐÁNH GIÁ BẢO MẬT & KIỂM THỬ HỆ THỐNG

### 5.1 Rà soát các tiêu chuẩn an toàn
1. **Xác thực C5 & Pairing:** Đã kiểm thử với `test_auth_c5.py` (PASS 100%). Chính sách xác thực tiếp tục tuân thủ quyết định của chủ máy: mặc định tắt trên LAN nội bộ tin cậy, bật opt-in khi có cờ cấu hình `web_auth=true`.
2. **CORS & CSRF:** Cơ chế lọc Origin nghiêm ngặt trong `api.cgi` chặn hoàn toàn các truy vấn giả mạo cross-origin, không sử dụng `Access-Control-Allow-Origin: *`.
3. **Bộ nhớ & Soft-Float:** Tránh triệt để crash FPU trên kiến trúc MIPS X2000 nhờ cấm các định dạng float trong chuỗi format kernel và sử dụng bản build soft-float thuần túy (`shairport-sync-4.3.4-mipsel-sf`, `nqptp-1.2.4-mipsel-sf`).
4. **Quyền truy cập quản trị:** Telnet (port 23) và FTP (port 21) tiếp tục được duy trì mở cho tài khoản `root/root` qua `busybox-mod` để đảm bảo kênh cứu hộ và nạp firmware không bị phụ thuộc vào giao diện web.

### 5.2 Kết quả chạy kiểm thử tự động (Test Suite)
- **Tổng số test suite:** 19 tệp test riêng biệt trong thư mục `tests/`.
- **Kết quả:** 18/19 tệp PASS 100% (bao gồm API Security, Auth C5, Config Transactions, DAC Detect, Executables & Manifest, Streaming Detection, Wi-Fi Hotspot, USB Automount, v.v.).
- **Tệp fail:** `tests/test_fiio_work_mode.py` (1 test failure do Finding F1 đã nêu trên).

---

## 6. HƯỚNG DẪN TRIỂN KHAI VÀ FLASH V700

Người dùng có thể thực hiện flash theo các bước trong `TODO_FLASH_V700.md`:

1. **Khắc phục tạm thời ARP-flux để truy cập:**
   ```bash
   sudo arp -d 192.168.1.221 2>/dev/null || true
   sudo arp -s 192.168.1.221 40:ed:98:13:20:54
   ```
2. **Thực hiện Flash OTA:**
   - **Giao diện Web:** Truy cập `http://192.168.1.221` → *System Settings* → *Firmware Update* → *Local Update* → Chọn `FiiO_SR11_ZenStream_V700_Custom_OTA.zip`.
   - **Telnet CLI:** Mở HTTP server nội bộ trên máy tính và chạy script nâng cấp `/etc/ota_bin/local_ota_update.sh`.
3. **Xác thực sau khi Flash:**
   - Kiểm tra phiên bản: `cat /etc/product_version/version.in` hiển thị `700`.
   - Kiểm tra dịch vụ âm thanh: AirPlay 2 hiển thị `"FIIO SR11 AirPlay"`, HQPlayer kết nối NAA chuẩn 384k/32.
