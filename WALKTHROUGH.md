# HƯỚNG DẪN VẬN HÀNH TOÀN DIỆN (WALKTHROUGH GUIDE)
## FiiO SR11 ZenStream Edition - Custom Firmware V700 (11/2026)

<p align="center">
  <a href="WALKTHROUGH.md"><b> Tiếng Việt</b></a> •
  <a href="WALKTHROUGH_EN.md"> English</a> •
  <a href="WALKTHROUGH_ZH.md"> 简体中文</a>
</p>

---

### TRẠNG THÁI V700 (11/2026) — THAM CHIẾU NHANH

- **Bản build:** V700 (29/11/2026, `build_v700_ota.py`, base stock v630, `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` MD5 `33aefc8cbe17c1a05d9176d72f84b45d`, SHA-256 `5ec4a2663970a2c7412a2533b2d457d080a1e2d54088286662822bdafc09d7b4`). Golden NAA daemon: `tools/naa-sr11d-golden` md5 `2e964d649531adfef7541ef2c431c182`.
- **Nguyên tắc Digital Transport & Streaming / Local USB Playback (đồng bộ 2 chiều Núm vặn ↔ Web UI):** FiiO SR11 hoạt động thuần túy như **Digital Transport** truyền bit-perfect sang DAC rời (USB Audio / Coaxial / Optical — 1 ngõ ra số tại một thời điểm). Local USB Player (`fiio-local-player.sh` via `ffmpeg` + `aplay -B 80000` `pcm_s32le`, khóa generation `.cmd.lock` + mở DAC nhanh `~140ms`, không tạo symlink `song.db` gây treo logo `FIIO` khi rút ổ USB lúc khởi động, BusyBox `blkid` + auto-retry mount exFAT/NTFS) hỗ trợ phát tức thì từ Albums / Artists / Songs / DSD & Hi-Res / USB Folder, pause/resume/next/prev/seek + cover art `ffmpeg` cache `/tmp/covers`; Web UI tải lười theo tab giảm nghẽn CPU Dual-Core MIPS · NAA (HQPlayer) · Roon Ready (`FiiO SR11`) · AirPlay 2 (`shairport-sync 4.3.4`, đơn tên **"FIIO SR11 AirPlay"** cổng `5050` nhờ `libnoavahi.so` `NAN2008+FP64A`) · Bluetooth 5.0 Sink · DLNA/UPnP chống treo BubbleUPnP (`libdlnafix.so` + `/usr/data/bin/dlna_proxy` lọc `SetNextAVTransportURI`, gửi `Stop` trước `SetAVTransportURI`, tự phục hồi nếu `mq_player` kẹt) · LMS/Squeezelite (`squeezelite 2.0.0-1613` MIPS32r2 static tích hợp sẵn). Xem hướng dẫn cộng đồng chi tiết tại [HEADFI_V700_GUIDE.md](HEADFI_V700_GUIDE.md).
- **DSD native:** HQPlayer Direct SDM phát qua `DSD_U32_BE` (word rate = DSD rate / 32); DoP giữ nguyên đường PCM. Thiết bị không có DSD thì daemon từ chối rõ ràng, không "start OK" nói dối.
- **Bảo mật:** telnet/FTP mặc định TẮT (bật qua flag `enable_debug` — xem Phần 7). Web API vẫn no-auth theo thiết kế cho LAN tin cậy.
- **Chẩn đoán mode switch:** UI poll engine-truth tối đa 8s sau khi chuyển mode; engine không lên → báo lỗi + xem `/usr/data/fiio/log` / `naa.log`. `naa-status.json` có field `output_device` cho biết đang phát qua device nào.
- **Audit:** [`docs/audits/AUDIT_2026-11-21.md`](docs/audits/AUDIT_2026-11-21.md) (Parts A–D) + checklist; clean-checkout build tái lập được.

---

### PHẦN 1: TỔNG QUAN THIẾT BỊ & CỔNG KẾT NỐI

Thiết bị **FiiO SR11** được trang bị các giao tiếp phần cứng cao cấp:
1. **Cổng USB-A (USB Audio Out):** Dành riêng để cắm sang DAC giải mã ngoài qua cáp USB Audio Class 2.0. Hỗ trợ tối đa PCM 384kHz/32-bit và DSD256 Native/DoP.
2. **Cổng Coaxial (RCA mạ vàng):** Xuất tín hiệu số S/PDIF trực tiếp từ bộ điều khiển I2S Ingenic. Hỗ trợ tối đa PCM 192kHz/24-bit và DSD64 DoP.
3. **Cổng Optical (Toslink):** Xuất tín hiệu quang học số có cách ly điện thế chống nhiễu ground loop.
4. **Cổng USB-C (Power):** Cấp nguồn chuẩn 5V/2A (khuyến nghị dùng nguồn tuyến tính Linear Power Supply 5V để âm thanh tĩnh và sạch nhất).
5. **Cổng Gigabit Ethernet (RJ45):** Kết nối mạng dây ổn định, chống nhiễu RF.
6. **Màn hình LCD Ma trận & Núm xoay vô cực:** Hiển thị thông số thời gian thực và điều khiển âm lượng / menu.

---

### PHẦN 2: HƯỚNG DẪN NẠP FIRMWARE V700 (CHỈ QUA USB — AN TOÀN TUYỆT ĐỐI)

> [!] **LƯU Ý QUAN TRỌNG:** Không nạp firmware qua giao diện Web UI hay LAN thủ công. Người dùng **bắt buộc dùng USB 1 file** để bootloader FiiO kiểm tra toàn vẹn MD5 tự động trước khi ghi flash.

1. Tải đúng 1 tập tin **`SR11_update_v700.zip`** (hoặc `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` đổi tên thành `SR11_update_v700.zip`).
2. Format USB theo chuẩn **FAT32** hoặc **exFAT**, rồi chép nguyên file `.zip` (**không giải nén**) vào **thư mục gốc (ngoài cùng) của USB**.
3. Bật nguồn FiiO SR11 lên bình thường, cắm USB vào cổng **USB-A** mặt sau.
4. Màn hình mặt trước sẽ tự hiện thông báo phát hiện bản cập nhật `v700` → xoay/nhấn núm vặn chọn **Yes (Đồng ý)**.
5. Chờ khoảng **2 phút** để máy nạp và tự khởi động lại vào ZenStream V700 *(tuyệt đối không rút điện hoặc rút USB giữa chừng)*.
6. Rút USB, truy cập **`http://sr11.local`** hoặc địa chỉ IP hiển thị trên LCD.
   - **Quay về Firmware gốc:** Chép zip gốc FiiO (`SR11_update_v630.zip` / `v640`) vào gốc USB và làm y hệt các bước trên.

---

### PHẦN 3: CẤU HÌNH NGÕ RA ÂM THANH TRÊN WEB UI

Sau khi máy khởi động lại vào ZenStream V700, truy cập vào giao diện Web UI:

#### 1. Sử dụng với USB DAC ngoài (FiiO, iFi, Topping, Chord, SMSL, Denafrips...)
1. Cắm DAC vào cổng USB-A phía sau của FiiO SR11.
2. Trên Web UI, vào mục **Cấu hình Ngõ Ra (Output Selection)**:
   - Chọn: `USB Audio DAC`.
   - Chế độ DSD: Chọn `DoP (DSD-over-PCM)` hoặc `Native DSD`.
   - Volume: Chọn `Bit-Perfect Passthrough (100% Unity Gain)`.
3. Màn hình LCD trước của FiiO SR11 sẽ lập tức hiển thị biểu tượng:
   `[USB]  PCM 192k  BP` hoặc `[USB]  DSD128  BP`.

#### 2. Sử dụng với Ngõ Ra Kỹ Thuật Số Coaxial (RCA) hoặc Optical (Toslink)
1. Cắm dây Coaxial RCA 75-Ohm hoặc dây quang Toslink vào DAC / Amply.
2. Trên Web UI, chọn:
   - `Coaxial RCA (S/PDIF)` hoặc `Optical Toslink`.
3. Màn hình LCD trước của FiiO SR11 lập tức chuyển sang:
   `[COAX]  PCM 192k  BP` hoặc `[OPT]  PCM 96k  BP`.

---

### PHẦN 4: SỬ DỤNG STREAMING HUB & PHÂN XỬ ÂM THANH

Hệ sinh thái ZenStream trên FiiO SR11 tích hợp đầy đủ các dịch vụ âm thanh mạng (bảng mode V700):

| Mode (Web UI) | Engine | Ghi chú |
|---|---|---|
| `airplay` | shairport-sync 4.3.4 (AirPlay 2) | Tên receiver **"FIIO SR11 AirPlay"** — 1 entry duy nhất trên picker macOS |
| `naa` | naa-sr11d (golden `2e964d64…`) | HQPlayer NAA Exclusive, port 43210 |
| `squeezelite` | squeezelite 2.0.0-1613 (LMS) | DB WORK_MODE 11 (`audio_mode=squeezelite`), tích hợp sẵn |
| `local` | `fiio-local-player.sh` (`ffmpeg` + `aplay`) | Phát trực tiếp từ USB Library / Albums / Artists / USB Folder (`pcm_s32le`) |
| `bt` / `dlna` / `roon` | vendor stack | BlueTooth / DLNA / Roon Ready (`FiiO SR11`) |

1. **Apple AirPlay 2:** Chọn phát từ iPhone, iPad, Mac đến receiver **"FIIO SR11 AirPlay"**. Luồng ALAC Lossless 44.1kHz giải mã trực tiếp.
2. **HQPlayer NAA (Signalyst):** xem Phần 6 — DSD native `DSD_U32_BE`, PCM tới 384kHz/32-bit bit-perfect.
3. **LMS / Squeezelite:** trỏ LMS server trong LAN tới endpoint SR11; watchdog tự heal + dedup mq_player.
4. **Spotify Connect / Roon Bridge / Bluetooth:** qua vendor stack cùng Bluetooth 5.0 stream arbitration (`N118 v2`).
5. **Local USB Library & Playback:** Cắm USB/HDD chứa nhạc, tự quét tag + ảnh bìa (`zs_tags` + `ffmpeg` cover `/tmp/covers`), duyệt theo **Albums / Artists / Songs / DSD & Hi-Res / USB Folder**, và bấm phát trực tiếp qua `fiio-local-player.sh` (`ffmpeg` + `aplay` `pcm_s32le` bit-perfect, hỗ trợ pause/resume `-ss`, next/prev/seek).

> [!TIP]
> **Cơ chế Phân Xử Độc Quyền (Audio Arbitration):**
> Anh không cần phải bấm dừng thủ công khi đổi nguồn phát. Nếu đang nghe nhạc từ ổ cứng USB mà có cuộc gọi hoặc luồng AirPlay từ iPhone phát tới, FiiO SR11 sẽ tự động tạm dừng MPD, cấp đường truyền DAC cho AirPlay và tự động tiếp tục phát nhạc khi AirPlay kết thúc!

---

### PHẦN 5: TÍNH NĂNG AUDIOPHILE CHUYÊN SÂU (ROADMAP P1-P3)

#### 1. Chế độ Nghe Nhạc Ban Đêm Triệt Tiêu Nhiễu (Pure Audio Blackout Mode)
- **Mục đích:** Giảm thiểu tối đa xung nhiễu điện từ (EMI/RFI) phát xạ từ mạch hiển thị và đèn trạng thái, giúp nền âm đạt độ tĩnh tuyệt đối.
- **Cách dùng:** Trên Web UI (hoặc truy cập `http://sr11.local`), bấm vào nút **Pure Audio Blackout** ở thẻ điều khiển chính.
- **Cơ chế:** Thiết bị tự động tắt dải LED trạng thái RGB (`RGB_STATUS=0`) và hạ độ sáng màn hình LCD ma trận về mức 1. Khi tắt chế độ này, hệ thống tự động khôi phục lại chính xác mức độ sáng ban đầu do người dùng thiết lập.

#### 2. Bộ Đệm Bộ Nhớ RAM & Ngắt Quay Ổ Cứng Cơ (RAM Preload Engine)
- **Mục đích:** Tải toàn bộ track nhạc Hi-Res (FLAC, DSD) vào vùng nhớ RAM chia sẻ (`/dev/shm`) trước khi phát, sau đó ra lệnh cho ổ cứng cơ (USB HDD) chuyển sang trạng thái nghỉ (*spin-down*).
- **Cơ chế:** Đọc dung lượng `MAX_RAM_CACHE_MB` theo profile phần cứng (16MB cho FiiO SR11) và bảo lưu tối thiểu 8MB cho nhân hệ điều hành. Triệt tiêu hoàn toàn rung chấn cơ học và xung nhiễu dòng điện từ mô-tơ ổ cứng USB.

#### 3. Bộ Điều Phối Lưu Trữ Độ Trễ Siêu Thấp (Low-Jitter I/O Elevator)
- **Cơ chế:** Mỗi khi cắm USB lưu trữ nhạc, `fiio-usb-mount.sh` tự động cấu hình bộ điều phối I/O kernel sang `deadline` (hoặc `noop`) và thiết lập kích thước đọc trước `read_ahead_kb = 512`, chống tình trạng giật khựng âm thanh khi đọc dữ liệu dung lượng lớn.

---

### PHẦN 6: VẬN HÀNH HQPLAYER NAA & GUSTARD X26 PRO

1. **Kích hoạt HQPlayer NAA Exclusive Mode:**
   - Trên Web UI (`http://sr11.local`), chọn chế độ **HQPlayer NAA (Signalyst)**.
   - API khởi chạy native daemon `naa-sr11d` trên cổng 43210 (UDP/TCP), áp dụng buffer mạng chuẩn audiophile 8MB và kích hoạt quyền chiếm ALSA độc quyền.
   - *Tách bạch LCD (WORK_MODE 11) & Quyền Âm Thanh*: LCD mặt trước render từng ký tự qua font trong `mq_ui` (chứng minh nhị phân: font 'N'/'A' tại `0x419e58`/`0x41a2c8`); với `tools/lcd_naa_patch.py`, `WORK_MODE=11` hiển thị **NAA** thay vì MIX (triển khai live: `tools/lcd_naa_deploy.py`), trong khi luồng âm thanh do `audio_mode=naa` sở hữu. Cơ chế shim trong suốt `/usr/data/bin/mq_player_shim` ngăn vendor player tranh chấp card ALSA.
2. **Danh Tính NAA Độc Lập Khỏi DAC (Decoupled Endpoint & No-DAC Ready):**
   - **Kể cả khi chưa cắm USB DAC**: HQPlayer vẫn tìm thấy và kết nối được với **FiiO SR11** qua UDP và TCP 43210.
   - Lệnh `getdevices` và `getformats` phản hồi rỗng theo đúng chuẩn Signalyst; trạng thái thiết bị hiển thị rõ ràng: `NAA Ready — No DAC`.
   - Hệ thống tuyệt đối không tự ý fallback về Local USB chỉ vì chưa cắm DAC.
3. **Cắm Nóng DAC & Thăm Dò Năng Lực Động (Dynamic Probing & Hotplug):**
   - Khi cắm Gustard X26 Pro (hoặc bất kỳ USB DAC nào): Daemon `naa-sr11d` tự động quét `/proc/asound/cards` và `/proc/asound/cardX/stream0` mà không cần khởi động lại thiết bị.
   - HQPlayer lập tức nhận diện thiết bị đầu ra: `hw:CARD=GUSTARD,DEV=0` với đầy đủ tần số PCM (44.1k..768kHz) và DSD (DSD64..DSD512).
4. **Phát nhạc PCM & DSD (V700.11 — DSD native đã bật):**
   - Chuỗi tín hiệu: `Roon / Qobuz -> HQPlayer 5 -> FiiO SR11 (naa-sr11d) -> Gustard X26 Pro DAC`.
   - PCM bit-perfect tới 384kHz/32-bit; **DSD native (HQPlayer Direct SDM) phát qua `DSD_U32_BE`** — ALSA word rate = DSD rate / 32 (DSD64=2822400→88200, DSD128→176400, DSD256→352800, DSD512→705600); DoP vẫn là đường PCM (S24_LE) như cũ.
   - DAC đang chọn không có DSD (ví dụ onboard S/PDIF) → HQPlayer nhận lỗi rõ ràng thay vì aplay chết configure.
   - Luồng streaming vận hành với `SO_RCVBUF=1MB` và `TCP_QUICKACK` trực tiếp, đảm bảo 0 byte rớt, 0 xrun.

---

### PHẦN 7: BẬT / TẮT DỊCH VỤ DEBUG (TELNET & FTP)

Nhằm đảm bảo an toàn vận hành trong môi trường audiophile và mạng gia đình, các dịch vụ gỡ lỗi dòng lệnh (`telnetd` cổng 23 không mật khẩu và `ftpd` cổng 21) mặc định **ĐƯỢC TẮT** ở bản phát hành chính thức:

1. **Bật chế độ Debug:**
   - Tạo tệp cờ rỗng `/usr/data/fiio/enable_debug`:
     ```sh
     touch /usr/data/fiio/enable_debug
     ```
   - Khởi động lại thiết bị: `reboot`. Cả Telnet và FTP sẽ được kích hoạt để kỹ thuật viên kiểm tra.
2. **Tắt chế độ Debug:**
   - Xóa tệp cờ:
     ```sh
     rm -f /usr/data/fiio/enable_debug
     ```
   - Khởi động lại thiết bị: `reboot`. Hệ thống sẽ tắt hoàn toàn cổng 21 và 23.

---

### PHẦN 8: XỬ LÝ SỰ CỐ THƯỜNG GẶP (TROUBLESHOOTING)

1. **DAC ngoài không phát ra tiếng:**
   - Kiểm tra xem DAC đã bật nguồn và chuyển đúng input USB chưa.
   - Trên Web UI, vào thẻ **Signal Path Inspector** để xem ALSA kernel stream có hiển thị ngôi sao tím `PURPLE STAR • LOSSLESS BIT-PERFECT VERIFIED` không.
2. **Màn hình LCD phía trước không sáng hoặc hiển thị chậm:**
   - Chạy lệnh đồng bộ: `fiio-sr11-display.sh sync`.
3. **HQPlayer không thấy FiiO SR11:**
   - Đảm bảo máy tính chạy HQPlayer và FiiO SR11 đang ở **cùng một lớp mạng / subnet**.
   - Kiểm tra xem chế độ trên Web UI đã chuyển sang `HQPlayer NAA` chưa.
4. **Khôi phục cấu hình mặc định:**
   - Truy cập vào `/cgi-bin/api.cgi?action=restore_config` hoặc bấm nút **Khôi phục Cấu hình Gốc** trong thẻ Cài Đặt.

---

### PHẦN 9: HỆ THỐNG NHẬN DIỆN USB DAC ĐỘNG & REGISTRY CHUẨN (/run/fiio/dac.json)

FiiO SR11 sở hữu hệ thống nhận diện USB DAC hoàn toàn động, độc lập với chỉ số thẻ ALSA (`hw:1,0` trước đây). Hệ thống duy trì một nguồn chân lý duy nhất (Canonical DAC Registry) được chia sẻ đồng bộ giữa Web UI, Signal Path Inspector, HQPlayer NAA daemon (`naa-sr11d`), kịch bản màn hình LCD và bộ định tuyến ALSA:

1. **Vị Trí Registry Chuẩn:**
   - `/run/fiio/dac.json` (dự phòng `/dev/shm/fiio/dac.json` hoặc `/tmp/fiio/dac.json` nếu `/run` chưa sẵn sàng).
   - Tệp được cập nhật nguyên tử (atomic write qua tmp file rename) bởi `fiio-dac-detect.sh`.

2. **Cơ Chế Khám Phá & Định Danh Ổn Định:**
   - Quét động qua `/proc/asound/cards`, `/proc/asound/card*/id`, `/proc/asound/card*/stream0` và cây sysfs `/sys/class/sound/card*/device/` để lấy `idVendor`, `idProduct`, `manufacturer`, `product`, `serial`, `devpath`.
   - Thứ tự ưu tiên định danh: `VID:PID:serial` > `VID:PID:devpath` > `ALSA card ID` > `ALSA long name`.
   - Định danh thiết bị ALSA theo cú pháp tượng trưng chuẩn: `hw:CARD=<ALSA_ID>,DEV=0` (ví dụ: `hw:CARD=GUSTARD,DEV=0`), không phụ thuộc vào số index card (`0`, `1`...) có thể thay đổi sau khởi động lại.
   - Chuẩn hóa tên hiển thị trung thực: ví dụ `GUSTARD X26 Pro`, `Topping D90 III`, `XMOS USB Audio 2.0`, tự động loại bỏ chuỗi trùng lặp (không bao giờ hiển thị "GUSTARD GUSTARD X26 Pro").
   - Khi không cắm DAC: Registry trả về `present: false`, `display_name: "No USB DAC"`.

3. **Cấu Trúc Schema Mẫu:**
   ```json
   {
     "present": true,
     "card_index": 1,
     "alsa_id": "GUSTARD",
     "alsa_device": "hw:CARD=GUSTARD,DEV=0",
     "manufacturer": "GUSTARD",
     "product": "X26 Pro",
     "display_name": "GUSTARD X26 Pro",
     "vid": "abcd",
     "pid": "1234",
     "serial": "12345678",
     "usb_path": "1-1.2",
     "stable_id": "abcd:1234:12345678",
     "stream0_rates": [44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000],
     "stream0_dsd": true,
     "timestamp": 1729780000
   }
   ```

4. **Tích Hợp Đồng Bộ Trên Toàn Bộ Hệ Thống:**
   - **HQPlayer NAA Daemon (`naa-sr11d`)**: Tự động nạp registry chuẩn. Khi không có DAC, trả về phản hồi rỗng mà không báo lỗi hay ngắt kết nối HQPlayer; khi cắm DAC, trả về tên và tần số lấy mẫu thật trích xuất từ `stream0`.
   - **Signal Path Inspector (`api.cgi?action=signal_path`)**: Khi ở chế độ chờ (idle), hiển thị chính xác trạng thái `<TÊN_DAC> — Standby` (ví dụ `GUSTARD X26 Pro — Standby` hoặc `No USB DAC — Standby`).
   - **Web API Endpoint Mới**:
     - `GET /cgi-bin/api.cgi?action=get_dac` (hoặc `action=dac_info`): Trả về thông tin chi tiết DAC chuẩn hóa.
     - `GET /cgi-bin/api.cgi?action=status`: Tích hợp trường `dac` và `active_dac`.
   - **Front LCD (`fiio-sr11-display.py`)**: Lấy `card_index` trực tiếp từ registry để giám sát `hw_params` bit-perfect.

---

### PHẦN 10: THĂM DÒ ĐA CARD ALSA ĐỘNG & NGÕ RA HQPLAYER (KHÔNG HARDCODE)

Nhằm đảm bảo FiiO SR11 luôn hiện diện trong danh sách ngõ ra (Output Device) của HQPlayer 5 Desktop mà không hardcode bất kỳ tham số nào:
1. **Dò quét ALSA phần cứng qua `SNDRV_PCM_IOCTL_HW_REFINE`:**
   - Daemon `naa-sr11d` tự động duyệt toàn bộ các card âm thanh trong `/proc/asound/cards`.
   - Khi chưa cắm USB DAC ngoài (hoặc chỉ cắm ổ cứng USB), card onboard S/PDIF (Card 0 `sr11`) được dò quét động: kernel báo chính xác các tần số hỗ trợ từ 44.1kHz đến 768kHz ở độ sâu 32-bit PCM.
   - Tuyệt đối không hardcode chuỗi tên cố định hay tần số tĩnh.
2. **Phản hồi `getdevices` đầy đủ định dạng Signalyst:**
   - Phản hồi đồng thời `<output id="..." description="..."/><device id="..." description="..."/>` cho mỗi card âm thanh được phát hiện.
   - HQPlayer tự động chèn vào menu chọn ngõ ra mà không bao giờ bị rơi vào tình trạng rỗng (empty dropdown).
3. **Cắm nóng (Hotplug Dynamic Rescan):**
   - Khi cắm USB DAC (như Gustard X26 Pro, Topping, etc.), danh sách thiết bị được cập nhật tức thì trong các lệnh truy vấn `getdevices` tiếp theo mà không cần khởi động lại FiiO SR11.


---

### BÁO CÁO AUDIT (AUDIT REPORTS)

- [`docs/audits/AUDIT_2026-11-21.md`](docs/audits/AUDIT_2026-11-21.md) — báo cáo audit độc lập tại HEAD `5d08aaa6` (21/11/2026): Part A kết luận audit, Part B fix spec cho zcode (Z1–Z15), Part C deep audit, Part D full-tree audit. 94 findings mới (N4–N97), 10 P0 mới.
- [`docs/audits/AUDIT_FULL_V700.10.md`](docs/audits/AUDIT_FULL_V700.10.md) — báo cáo audit V700.10 (21/11/2026).
- Quy tắc đứng: mọi submission GitHub đều cập nhật CHANGELOG và WALKTHROUGH trong cùng submission.
