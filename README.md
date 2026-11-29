# FiiO SR11 ZenStream Edition - Custom Firmware V700

<p align="center">
  <a href="README.md"><b>Tiếng Việt</b></a> •
  <a href="README_EN.md">English</a> •
  <a href="README_ZH.md">简体中文</a> •
  <a href="HEADFI_V700_GUIDE.md">Head-Fi Guide</a>
</p>

<p align="center">
  <a href="https://github.com/letulong/FiiO-SR11-ZenStream/actions/workflows/audit.yml"><img src="https://github.com/letulong/FiiO-SR11-ZenStream/actions/workflows/audit.yml/badge.svg" alt="CI Audit" /></a>
  <a href="https://github.com/letulong/FiiO-SR11-ZenStream/releases"><img src="https://img.shields.io/github/v/release/letulong/FiiO-SR11-ZenStream?color=blue" alt="Release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License: MIT" /></a>
  <img src="https://img.shields.io/badge/SoC-Ingenic%20X2000%20MIPS-orange.svg" alt="SoC Ingenic X2000" />
  <img src="https://img.shields.io/badge/Tests-198%20Pass%20(1%20Skip)-brightgreen.svg" alt="Tests 198 Passed" />
</p>

---

> **Bản nâng cấp Firmware Audiophile V700 chuyên sâu dành riêng cho FiiO SR11 (Ingenic X2000 MIPS).**  
> Phát triển trên nền tảng Firmware V630/V640 chính hãng, biến FiiO SR11 thành Network Audio Transport chuẩn phòng thu: Giao diện Luxury Dark Gold, Ghim lõi CPU thời gian thực, Bit-Perfect ALSA direct hardware, USB DAC (tối đa PCM 768k / DSD512) & Coaxial / Optical (PCM 192k / DoP DSD64), Native Signalyst HQPlayer 5 NAA (`naa-sr11d`), Roon Ready (`libroon.so`), AirPlay 2 đơn tên sạch (`shairport-sync 4.3.4`), Bluetooth 5.0 Sink tự phân xử luồng phát, Đồng bộ Mode 2 chiều Núm vặn ↔ Web UI, Canonical USB DAC Registry (`/run/fiio/dac.json`), và Đồng bộ màn hình LCD ma trận. Xem hướng dẫn cộng đồng đầy đủ tại [HEADFI_V700_GUIDE.md](HEADFI_V700_GUIDE.md).

---

## BẢNG THÔNG SỐ KIẾN TRÚC FIIO SR11 ZENSTREAM V700

| Hạng mục | Thông số kỹ thuật chuyên biệt |
| :--- | :--- |
| **Thiết bị phần cứng** | FiiO SR11 Hi-Res Network Audio Receiver / Streamer |
| **Vi xử lý (SoC)** | Ingenic X2000 (MIPS32r2 XBurst2 Dual-Core 1.2GHz) |
| **Bộ nhớ RAM vật lý** | 88MB - 128MB Low-Power Mobile DDR (Bộ đệm âm thanh tối ưu 4MB - 8MB) |
| **Lưu trữ Thư viện Nhạc** | Phân vùng USB riêng biệt (`.fiio/db/song.db`), quản lý theo UUID từng ổ đĩa, bảo toàn Favorites & Recent Play |
| **Bảo vệ Bộ nhớ Flash** | Phân vùng `/usr/data/fiio/log` mount trên RAM tmpfs, ngăn chặn mòn chip nhớ SPI NAND |
| **Firmware gốc hỗ trợ** | FiiO SR11 Official Firmware V630/V640 (có thể quay về FW gốc bất cứ lúc nào) |
| **Gói nâng cấp USB (1 file)** | `SR11_update_v700.zip` / `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` (MD5 `08ae0c071fb7edfedd1b490b8041d2c5`) |
| **Ngõ ra USB Audio** | USB Audio Class 2.0 Host (PCM 44.1k..768kHz / 32-bit, DSD64..DSD512 Native & DoP) |
| **Ngõ ra Coaxial & Optical** | Ingenic Hardware S/PDIF RCA mạ vàng + Cổng quang Toslink (PCM 44.1k..192kHz / 24-bit, DoP DSD64) |
| **HQPlayer 5 NAA Engine** | Native Daemon `naa-sr11d` (Ingenic X2000 MIPS32r2, POSIX TCP/UDP 43210, mDNS Avahi, Zero Hardcode) |
| **Squeezelite Engine** | Native Squeezelite daemon kết nối Logitech Media Server / Lyrion Music Server |
| **Tầng Nhận Diện DAC** | Canonical Registry (`/run/fiio/dac.json`), Symbolic ALSA (`hw:CARD=...,DEV=0`), Hotplug Dynamic Rescan |
| **Điều phối nhân CPU** | **Core 1** ghim ưu tiên cho tiến trình âm thanh `mq_player` / `naa-sr11d` / MPD (`SCHED_RR` Priority 50, `ionice` Best-Effort Class 2); **Core 0** cho Hệ thống, Mạng và Web UI |
| **Màn hình phía trước** | Đồng bộ trực tiếp LCD ma trận: Tần số lấy mẫu, Định dạng PCM/DSD, Ngõ xuất [USB]/[COAX]/[OPT], Biểu tượng MIX/NAA, Âm lượng BP |
| **Hệ thống Streaming Hub** | Signalyst HQPlayer 5 NAA, Squeezelite/LMS, Apple AirPlay 2, Spotify Connect, Roon Bridge, DLNA/UPnP, Bluetooth 5.0, Local MPD / USB Media |

---

## KIẾN TRÚC HỆ THỐNG (SYSTEM ARCHITECTURE)

```
+-----------------------------------------------------------------------------------+
|                        ZENSTREAM AUDIOPHILE WEB APP                               |
|        - Luxury Dark Gold, Titanium Grey & Deep Obsidian Interface                |
|        - Real-Time Vinyl Turntable Player Modal & 32-Band FFT Audio Visualizer    |
|        - Dynamic USB Library Browser & SQLite WAL Database (.fiio/db/song.db)     |
|        - Roon-Style 4-Stage Signal Path Inspector (Bit-Perfect Purple Star)        |
+-----------------------------------------------------------------------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------------+
|                  LIGHTTPD WEB SERVER & EMBEDDED CGI CONTROLLER                    |
|        - High-efficiency Single-Pass CGI Engine (/www/cgi-bin/api.cgi)             |
|        - Zero-eval Safe Parser & Dynamic Hardware State Inspection                |
|        - Atomic Status Reporting & Safe Transactions with auto-rollback           |
+-----------------------------------------------------------------------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------------+
|                     FIIO SR11 INGENIC X2000 HARDWARE TUNING                       |
|  - CPU Core 1 Affinity: mq_player audio thread pinning, SCHED_RR Priority 50      |
|  - CPU Core 0 Management: Network, Broadcom Wi-Fi, Ethernet, Web Server           |
|  - Low-RAM Memory Tuning: swappiness=60, USB read_ahead=512KB, zlog in tmpfs     |
|  - Front Display Daemon: fiio-sr11-display.sh real-time LCD matrix synchronization |
+-----------------------------------------------------------------------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------------+
|                    HARDWARE DIRECT BIT-PERFECT AUDIO OUTPUTS                      |
|    - [USB] External DAC: hw:CARD=...,DEV=0 (Up to PCM 384kHz/32b, DSD256 Native)  |
|    - [COAX] Gold-Plated RCA: Ingenic S/PDIF (Up to PCM 192kHz/24b, DoP DSD64)     |
|    - [OPT] Optical Toslink: Ingenic S/PDIF (Up to PCM 192kHz/24b, DoP DSD64)      |
+-----------------------------------------------------------------------------------+
```

---

## CÁC TÍNH NĂNG NỔI BẬT TRÊN BẢN ZENSTREAM V700

### 1. Đồng bộ Màn hình LCD Mặt trước & Núm xoay FiiO SR11
- Tích hợp daemon chuyên biệt `fiio-sr11-display.py` / `fiio-sr11-display.sh`.
- Bắt tín hiệu trực tiếp từ kernel ALSA `/proc/asound/...` và `mq_player` / MPD:
  - **Tần số lấy mẫu:** `44.1k`, `48k`, `88.2k`, `96k`, `176.4k`, `192k`, `352.8k`, `384k`.
  - **Chuẩn tín hiệu:** `PCM 16b`, `PCM 24b`, `DSD64`, `DSD128`, `DSD256`.
  - **Huy hiệu ngõ xuất:** `[USB]`, `[COAX]`, `[OPT]`, `[COAX+OPT]`.
  - **Nguồn phát:** `AIRPLAY`, `ROON`, `SPOTIFY`, `BLUETOOTH`, `LOCAL`, `IDLE`.
  - **Âm lượng:** `BP` (Bit-Perfect Bypass 100% Unity Gain) hoặc mức âm lượng `0 - 100`.

### 2. Định tuyến Âm thanh Đa Ngõ ra Kỹ thuật số (USB / Coaxial / Optical)
- Cho phép người dùng chuyển đổi linh hoạt trên Web UI hoặc qua API:
  - **Chế độ USB DAC:** Dành cho các bộ giải mã cao cấp qua cổng USB Audio Host.
  - **Chế độ Coaxial (RCA):** Dành cho DAC hoặc Amp tích hợp có cổng Coax kỹ thuật số (hỗ trợ bit-perfect đến 192kHz/24-bit và DSD64 DoP).
  - **Chế độ Optical (Toslink):** Cách ly hoàn toàn nhiễu điện (galvanic isolation) qua cáp quang.
  - **Chế độ Xuất đồng thời (Simultaneous):** Xuất tín hiệu song song cả Coax và Optical.

### 3. Tối ưu hóa Bộ nhớ Tuyệt đối cho Ingenic X2000 (88MB-128MB RAM)
- Kiểm soát dung lượng RAM chặt chẽ:
  - Kích thước bộ đệm MPD / ALSA được khóa an toàn ở mức **4096 KB - 8192 KB**.
  - ZRAM nén thuật toán siêu nhẹ `lzo-rle` với dung lượng tối đa 32MB.
  - SQLite WAL Engine hoạt động với `cache_size = -4000` (giới hạn 4MB RAM), quét trơn tru thư viện hơn 20.000 bài hát từ ổ cứng USB.
  - Bộ nhớ đệm đọc trước USB (`read_ahead_kb = 512`) và `swappiness = 60` giúp luồng dữ liệu liên tục mà không gây áp lực lên bộ nhớ vật lý.

### 4. Điều phối nhân CPU Ingenic XBurst2 (Core 1 Audio Affinity)
- Vi xử lý Ingenic X2000 gồm 2 nhân MIPS:
  - **Core 0:** Điều phối ngắt mạng LAN, Wi-Fi 2.4/5GHz, máy chủ Web và các tiến trình nền.
  - **Core 1:** Ưu tiên luồng âm thanh `mq_player` và MPD với `SCHED_RR` Priority 50, `ionice` Class 2 (Best-Effort) Priority 0.
  - Giảm thiểu tối đa hiện tượng jitter và drop sample khi phát các định dạng Hi-Res 192k hoặc DSD.

### 5. Bộ phân xử Âm thanh Độc quyền (Intelligent Audio Arbiter)
- Tự động giải phóng cổng DAC giữa MPD phát từ ổ cứng và các luồng phát không dây:
  - Khi iPhone/Mac phát nhạc qua **AirPlay 2** hoặc máy tính phát qua **Spotify Connect / Roon Bridge**, hệ thống lập tức tạm dừng MPD nội bộ và cấp quyền DAC cho luồng stream mới.
  - Ngay khi luồng stream kết thúc, DAC tự động được trả về cho MPD để sẵn sàng phát tiếp.

### 6. Native Signalyst HQPlayer 5 Network Audio Adapter (`naa-sr11d`)
- Tích hợp Native Daemon `naa-sr11d` độc quyền được biên dịch tĩnh tối ưu hóa riêng cho Ingenic X2000 MIPS:
  - Giao thức chuẩn Signalyst HQPlayer 5 qua UDP & TCP cổng **43210**, tích hợp mDNS Avahi Service (`networkaudio.service`).
  - Hỗ trợ đầy đủ Handshake (16-byte challenge + 80-byte verification token), flow control qua TCP receive buffer cục bộ (1MB `SO_RCVBUF`, không can thiệp sysctl toàn cục).
  - Tách biệt hoàn toàn danh tính NAA endpoint khỏi sự hiện diện của DAC: HQPlayer luôn phát hiện được endpoint FiiO SR11 ngay cả khi DAC chưa cắm.
  - Tách bạch giữa hiển thị phần cứng (`WORK_MODE=11` kích hoạt icon MIX trên LCD) và quyền sở hữu âm thanh (`audio_mode=naa`), ngăn chặn vendor supervisor tranh chấp ALSA card.

### 7. Tầng Nhận Diện DAC Động & Canonical Registry (`/run/fiio/dac.json`)
- Hệ thống duy trì nguồn chân lý duy nhất (Single Source of Truth) tại `/run/fiio/dac.json` (fallback `/dev/shm/fiio/dac.json`):
  - Tự động quét sysfs USB và ALSA để trích xuất `idVendor`, `idProduct`, `manufacturer`, `product`, `serial`, `devpath`.
  - Thứ tự định danh bền vững: `VID:PID:serial` > `VID:PID:devpath` > `ALSA card ID` > `ALSA long name`.
  - Cú pháp ALSA tượng trưng: `hw:CARD=<ALSA_ID>,DEV=0` (e.g. `hw:CARD=GUSTARD,DEV=0`), loại bỏ hoàn toàn rủi ro đảo số index card sau reboot.
  - Tích hợp toàn diện vào Web UI (`GET /cgi-bin/api.cgi?action=get_dac`), SignalPath Inspector (`<DAC_NAME> — Standby`), và LCD Front Display.

### 8. Thăm dò ALSA Đa Card Động Tuyệt Đối (Zero Hardcoding)
- Triệt tiêu 100% các giá trị hardcode chuỗi và tần số tĩnh:
  - Thăm dò phần cứng thời gian thực qua `SNDRV_PCM_IOCTL_HW_REFINE` trên kernel ALSA `/dev/snd/pcmC*D0p`.
  - Khi chưa cắm USB DAC: Tự động cung cấp ngõ ra số onboard S/PDIF (Optical / Coaxial, Card 0 `sr11`) với đúng tần số thực tế (44.1k..768kHz PCM 32-bit, không giả định DSD ảo), đảm bảo dropdown Output Device của HQPlayer luôn có thiết bị để chọn.
  - Khi cắm USB DAC: Tự động phát hiện cắm nóng (Hotplug Dynamic Rescan), nạp đúng danh sách rate và DSD (lên đến DSD512) từ `stream0` của DAC.

---

## CÀI ĐẶT & TRIỂN KHAI CHO FIIO SR11

## CÀI ĐẶT FIRMWARE V700 CHO FIIO SR11 (CHỈ DÙNG USB — AN TOÀN TUYỆT ĐỐI)

> **Lưu ý:** Không nạp firmware qua Web UI hay LAN thủ công. Người dùng **bắt buộc dùng USB 1 file** để máy kiểm tra toàn vẹn checksum trước khi ghi.

1. Tải đúng 1 file **`SR11_update_v700.zip`** (MD5 `08ae0c071fb7edfedd1b490b8041d2c5`) tại [Releases cộng đồng Head-Fi](https://github.com/letulong/Fiio-SR11-HeadFI/releases).
2. Format USB theo chuẩn **FAT32** hoặc **exFAT**, chép nguyên file `.zip` (không giải nén) vào **thư mục gốc của USB**.
3. Bật SR11 bình thường -> cắm USB vào cổng **USB-A** mặt sau -> xác nhận **Yes** trên màn hình máy -> chờ ~2 phút máy tự reboot lên **V700**.
4. Mở trình duyệt vào **`http://sr11.local`** (hoặc IP hiển thị trên LCD). Xem hướng dẫn đầy đủ cho Head-Fi tại [HEADFI_V700_GUIDE.md](HEADFI_V700_GUIDE.md).

---

## ĐÓNG GÓI FIRMWARE TỪ BẢN GỐC
Để tự tạo và kiểm chứng bản OTA V700 từ firmware gốc FiiO (`SR11_update_*.zip` cạnh thư mục repo):
```bash
python3 build_v700_ota.py --base-zip ../SR11_update_20250613_v630.zip --version 700
python3 tools/verify_ota_zip.py FiiO_SR11_ZenStream_V700_Custom_OTA.zip
```

---

## CONTRIBUTORS & CREDITS — VIBE CODE WITH LOVE

> **Tuyên ngôn dự án:** Toàn bộ dự án này được rèn giũa bằng **Vibe Code With Love** — nơi đôi tai Audiophile của con người kết hợp cùng sức mạnh điều phối và mổ xẻ hệ thống nhúng của trí tuệ nhân tạo (AI). Khi niềm đam mê âm thanh gặp hai trợ lý AI thức trắng đêm viết code, kết quả là một chiếc FiiO SR11 mạnh mẽ vượt xa thiết kế gốc, được **chia sẻ mở hoàn toàn cho cộng đồng cùng nghiên cứu chung**.

- **Le Tu Long** (<longmkt1988@gmail.com>) — Người khởi xướng, Kiến trúc sư trưởng, nghe thẩm âm trực tiếp trên DAC thật và đạo diễn những pha test mạch nghẹt thở.
- **Antigravity (Google DeepMind Agent)** — AI Co-Engineer: trực tiếp điều tra hệ thống nhúng MIPS, giải phẫu bootloader/binary, rà soát đồng bộ hai chiều, đóng gói firmware và viết tài liệu cộng đồng.
- **zCode (AI Engineering Assistant)** — AI Co-Developer: đồng hành tinh chỉnh mã nguồn, tối ưu daemon C (`naa-sr11d`, `zs_tags`), script hệ thống và mở rộng bộ kiểm thử tự động.

Mã nguồn mở theo giấy phép [MIT License](LICENSE).
