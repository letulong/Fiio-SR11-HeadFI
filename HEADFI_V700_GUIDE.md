#  FiiO SR11 ZenStream V700 — Complete Head-Fi Community & 1-File USB Update Guide

> **Ultra-Simple Goal:** Download **1 single file** (`SR11_update_v700.zip`), copy it to a USB drive, plug it into your FiiO SR11, press Confirm — **Done in ~2 minutes!** No PC tools, no web flashing, no command line required.

 **Quick Jump:** [ English Complete Guide](#-english--complete-head-fi-guide) · [ Hướng dẫn Tiếng Việt (Chi tiết cho người mới)](#-tiếng-việt--hướng-dẫn-chi-tiết-cho-người-dùng) · [ Head-Fi Forum BBCode](#-head-fi-forum-post-template-bbcode)

---

##  ENGLISH — COMPLETE HEAD-FI GUIDE

### 1. About This Project

**FiiO SR11 ZenStream V700** is a community-engineered audiophile custom firmware for the **FiiO SR11** (Ingenic X2000 Dual-Core MIPS32r2 @ 1.2 GHz).  
Built directly on FiiO's official platform while keeping 100% compatibility with FiiO stock rollback, V700 unlocks true **HQPlayer 5 NAA (up to PCM 768kHz / Direct SDM DSD512)**, fixes **Roon Ready USB DAC routing**, upgrades **AirPlay 2 (`shairport-sync 4.3.4`)** with a **single clean AirPlay entry**, adds **Two-Way Knob ↔ Web UI Mode Sync**, **stream-triggered Bluetooth 5.0 Sink**, **auto-indexing USB Music Library**, and **RAM-only logging** to prevent flash wear — all packaged into a single safe **1-File USB Update**.

- **Official Community Download Page (Firmware Only — Safe & Clean):**  
   **[`letulong/Fiio-SR11-HeadFI` Releases (`V700`)](https://github.com/letulong/Fiio-SR11-HeadFI/releases)**

---

### 2. V700 Firmware File & Integrity Checksums

| Field | Value |
| :--- | :--- |
| **Firmware Version** | **`V700`** (Unified Release — `2026-11-29`) |
| **USB Installer Filename** | **`SR11_update_v700.zip`** *(ready for USB plug-and-update — do NOT unzip!)* |
| **Identical OTA Filename** | `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` *(exact same bytes & MD5)* |
| **File Size** | `74,987,970` bytes (`71.51 MB`) |
| **MD5** | `33aefc8cbe17c1a05d9176d72f84b45d` |
| **SHA-256** | `5ec4a2663970a2c7412a2533b2d457d080a1e2d54088286662822bdafc09d7b4` |
| **Supported Hardware** | All **FiiO SR11** units running Stock `V630` / `V640` or earlier Custom builds |

> **Why `SR11_update_v700.zip`?** FiiO SR11's built-in USB updater specifically scans for a zip ending in `v<version>.zip` (like `SR11_update_v700.zip`). Downloading **`SR11_update_v700.zip`** directly lets you copy-and-plug with zero renaming!

Optional checksum verification before copying to USB:
- **macOS:** `md5 SR11_update_v700.zip`
- **Windows:** `certutil -hashfile SR11_update_v700.zip MD5`
- **Linux:** `md5sum SR11_update_v700.zip`

---

### 3. Stock FiiO Firmware vs. ZenStream V700

| Feature | Stock FiiO Firmware | ZenStream V700 |
| :--- | :--- | :--- |
| **Installation Method** | USB 1-file update | [OK] **USB 1-file update ONLY** (`SR11_update_v700.zip`) — simple & safe |
| **HQPlayer 5 NAA** | [X] Not included | [OK] Native `naa-sr11d` (`UDP/TCP 43210`), PCM `44.1–768kHz / 32-bit`, DSD64–DSD512 Native (`DSD_U32_BE`) & DoP, auto-reconnect, works even when DAC is plugged in later |
| **Roon Ready (RAAT)** | [OK] `FiiO SR11` | [OK] Full RAAT preserved (`mq_player` + `libroon.so`), proper USB DAC `OUT_DEV` routing, clean RAAT shutdown when switching to NAA |
| **AirPlay 2** | [!] Legacy AirPlay 1 only (`FIIO SR11`, port 5000) | [OK] **`shairport-sync 4.3.4` + `nqptp 1.2.4`** (`FIIO SR11 AirPlay`, port `5050`) + `libnoavahi.so` (`NAN2008+FP64A`) silencing the legacy port-5000 ghost — **only 1 clean AirPlay device** |
| **Two-Way Knob ↔ Web UI Sync** | [X] Separate | [OK] **Parallel 2-way sync:** turning the front rotary knob / IR remote updates Web UI & audio engines; switching mode in Web UI updates front LCD (`NAA` / `ROON` / `AIRPLAY` / `BT` / `DLNA` / `LOCAL`) |
| **Bluetooth 5.0 Sink** | Basic | [OK] Stream-triggered A2DP Sink (`N118 v2`) — wakes automatically when BT plays, never interrupts active NAA/AirPlay, restores previous mode on disconnect |
| **USB Music Library** | Plain folder browse | [OK] Auto-indexes FLAC/DSD/MP3/WAV with real tags & cover art (`zs_tags`), Album/Artist/Hi-Res views, full library search |
| **Web Control Panel** | Minimal | [OK] Dark Gold Web UI (`http://sr11.local`), 4 languages (EN/VI/ZH/RU), 7 themes, output selector (`USB DAC` / `Coax` / `Opt`), real-time Bit-Perfect Signal Path inspector |
| **Wi-Fi Loss Protection** | Unreachable | [OK] Rescue Hotspot `FiiO-SR11-Setup` (`10.0.0.10`) with DHCP after 20s offline |
| **Flash Safety & Security** | Telnet/FTP open by default | [OK] Logs kept in RAM `tmpfs` (zero SPI NAND wear); Telnet/FTP **disabled by default**; optional Web Auth with LCD PIN |

---

### 4. Step-by-Step: How to Custom Update via USB (Only Supported End-User Method)

> [!] **IMPORTANT:** Firmware updates **must be done via USB** (do **not** try to upload firmware through the Web UI). This protects your SR11 using FiiO's native bootloader recovery check.

1. **Download 1 file:** Grab **`SR11_update_v700.zip`** from [`Fiio-SR11-HeadFI` Releases](https://github.com/letulong/Fiio-SR11-HeadFI/releases).
2. **Prepare a USB stick:**
   - Format a standard USB flash drive as **FAT32** or **exFAT** (8 GB – 64 GB works best; avoid macOS hidden folders blocking detection by simply copying cleanly).
   - Copy **`SR11_update_v700.zip`** straight to the **top-level (root) folder** of the USB stick. **Do NOT unzip it!**
3. **Plug into your FiiO SR11:**
   - Power on your SR11 normally and wait until it finishes booting (`LOCAL` / `ROON` / `NAA` etc.).
   - Plug the USB stick into the **USB-A** port on the back of the SR11.
4. **Confirm on the Front Screen:**
   - After a few seconds, the front display will detect `v700` and ask to update (**`Y / N`**).
   - Turn/press the front rotary knob (or press OK on the remote) to select **`Y` (Yes)**.
5. **Wait ~2 Minutes (Do NOT Touch Power or USB):**
   - The SR11 will automatically verify every MD5 chunk inside `SR11_update_v700.zip`, flash the firmware, and reboot.
   - Do **not** unplug the 5V power cable or pull the USB stick until the SR11 finishes rebooting!
6. **Ready to Play!**
   - Safely unplug the USB stick once the home screen appears.
   - Check the IP shown on the LCD screen, or open **`http://sr11.local`** on your phone/PC browser.

---

### 5. First-Time Setup After Updating to V700

1. **Choose Your Output (`http://sr11.local` → Output Selection):**
   - **External USB DAC:** Select **USB Audio DAC** (recommended for external DACs up to PCM 768kHz / DSD512).
   - **Coaxial / Optical:** Select **Coaxial RCA** or **Optical Toslink** (up to PCM 192kHz / DoP DSD64).
2. **Using Roon Ready:**
   - Switch SR11 to **Roon Ready** (via the front knob or Web UI).
   - In **Roon → Settings → Audio**, enable **`FiiO SR11`** under **Roon Ready** (bit-perfect RAAT).
   - *(Note: You may also see `FIIO SR11 AirPlay` under "Other network devices" because Roon scans AirPlay 2 on port 5050 — enable `FiiO SR11` Roon Ready for highest quality.)*
3. **Using HQPlayer 5 Desktop (NAA):**
   - Switch SR11 to **HQPlayer NAA** (LCD shows **`NAA`**).
   - In **HQPlayer → Settings → Outputs**: set Backend = **`NetworkAudioAdapter`**, select your DAC under Device (`hw:CARD=...,DEV=0`). Supports PCM & **Direct SDM** (`DSD_U32_BE`) / **DoP**.
4. **Using Apple AirPlay 2:**
   - On iPhone / iPad / Mac, select **`FIIO SR11 AirPlay`** in your AirPlay audio picker. Only **1 single clean AirPlay receiver** will appear.
5. **macOS Sequoia / Tahoe Users (Important Tip!):**
   - If Roon or HQPlayer shows *"No audio devices found"* or *"Failed to open Audio device"*, open **macOS System Settings → Privacy & Security → Local Network** and turn **ON** permission for **Roon**, **RoonAppliance**, and **HQPlayer Desktop**.

---

### 6. How to Roll Back to Official Stock FiiO Firmware

You can return to 100% stock FiiO firmware at any time:
1. Download FiiO's official stock zip (e.g., `SR11_update_20250613_v630.zip` or `SR11_update_v640.zip`).
2. Copy that 1 `.zip` file to a FAT32/exFAT USB stick root, plug into SR11, and confirm the prompt — just like Step 4 above.

---

### 7. Head-Fi Reviewer Q&A, Fixes Included & LMS Recovery Guide

- **All Reported Issues Resolved in Final `V700` (`33aefc8cbe17c1a05d9176d72f84b45d`):**
  1. **BubbleUPnP / DLNA Freeze:** Fixed via `libdlnafix.so` + `/usr/data/bin/dlna_proxy` preventing UPnP `SetNextAVTransportURI` / paused `SetAVTransportURI` thread deadlocks. *(Note: earlier V700 uploads pre-dated this fix; `.seed_id` auto-upgrade ensures updating over an older V700 replaces all binaries/scripts cleanly.)*
  2. **Squeezelite / Lyrion (LMS) Missing Player:** Static MIPS32r2 `squeezelite 2.0.0-1613` is now compiled & bundled natively with FLAC/PCM/DSD-DoP support.
  3. **HQPlayer NAA ("both options") & Network/USB DAC Drop on Mode Change:** Fixed mode-switch sequencing (`mq_player` recycles *before* `naa-sr11d` starts), fixed S/PDIF routing in `naa-sr11d` (`hw:0,4` `24-bit` max + `amixer` mux instead of `hw:0,0`/`S32_LE`), and added `ensure_eth_dhcp()` in `fiio-wifi-watchdog.sh` to auto-restore wired `eth1` DHCP whenever `mq_ui`/`mq_player` drops it on reboot or mode changes.
  4. **Coaxial / Optical S/PDIF Selector + Vietnamese Popups:** Mapped Coax/Opt to hardware `OUT_DEV=4` (`hw:0,4`, `24-bit`), active backend restart on output change, and English (`lang=en`) API messages.
  5. **Audio Tweaks & Mobile Web UI & Front LCD Sync:** Advanced Tweaks pills auto-save immediately, remove dead `cpufreq` controls absent from X2000, wire DSD/Volume/RAM Buffer/USB Power Lock to active engines, fire LCD updates immediately (`lcd_label`), and adapt `<760px` screens cleanly with a full-width view + compact bottom nav dock.
- **How to Recover if an Earlier Build Is "Stuck in LMS" & Unresponsive (No Warranty Needed!):**
  - *Why it happened:* Earlier builds wrote `WORK_MODE = 9` to `/usr/data/fiio/db/sysconfig.db`, which stock `mq_ui` doesn't support (causing `mq_ui` to loop while resetting `eth1`/`wlan0` and locking knob input). The rear pinhole only cuts power (does not erase `/usr/data`), and booting shows `LMS`. **The bootloader, kernel, and recovery OS remain 100% intact.** This new V700 build eliminates `WORK_MODE=9` in SQLite permanently (`HW_WM=11` + boot DB guard).
  - *Quick Rescue Steps:*
    1. **Web / Rescue Hotspot:** Unplug Ethernet cable, USB DAC, and USB stick, power cycle SR11, and wait **30-60 seconds**. Connect to open Wi-Fi hotspot **`FiiO-SR11-Setup`** -> open **`http://10.0.0.10`** -> tap **AirPlay** or **Roon** (or flash stock `SR11_update_*.zip` if preferred; this immediately unlocks `mq_ui` and the knob).
    2. **USB-C ADB Rescue (via PC):** Stock/V700 SR11 starts `/usr/bin/adbd` at boot. With USB-A unplugged, connect the SR11's **USB-C data port** (`USB`, not `POWER IN`) to a PC and run `adb shell`:
       `sqlite3 /usr/data/fiio/db/sysconfig.db "UPDATE SYSCONFIG SET WORK_MODE=5 WHERE ID=1;" && echo "airplay" > /usr/data/fiio/audio_mode && reboot`
- **Power safety:** Always use a reliable 5V/2A power supply during USB flashing. Installing custom firmware is at the user's own risk.

---
---

##  TIẾNG VIỆT — HƯỚNG DẪN CHI TIẾT CHO NGƯỜI DÙNG

### 1. Giới thiệu về Firmware FiiO SR11 ZenStream V700

**FiiO SR11 ZenStream V700** là bản Firmware Audiophile chuyên sâu dành riêng cho đầu phát **FiiO SR11** (Ingenic X2000 Dual-Core MIPS32r2).  
**Triết lý thiết kế:** **Người không rành công nghệ (Low-tech) chỉ cần tải đúng 1 file về chép vào USB → cắm vào máy SR11 → bấm xác nhận → dùng ngay**, đồng thời vẫn có thể quay về Firmware gốc của hãng bất cứ lúc nào cũng chỉ bằng 1 file USB.

* **Trang tải Firmware chính thức cho cộng đồng (chỉ file cài đặt gọn sạch, không rối code):**  
   **[`letulong/Fiio-SR11-HeadFI` Releases (`V700`)](https://github.com/letulong/Fiio-SR11-HeadFI/releases)**

---

### 2. Thông số tệp V700 & Mã kiểm tra toàn vẹn

| Thông tin | Chi tiết |
| :--- | :--- |
| **Phiên bản thống nhất** | **`V700`** (`2026-11-29`) |
| **Tên file chép thẳng vào USB** | **`SR11_update_v700.zip`** *(tải về chép thẳng — KHÔNG giải nén, KHÔNG cần đổi tên)* |
| **File gốc tương đương** | `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` *(cùng 1 nội dung & MD5)* |
| **Dung lượng** | `74,987,970` bytes (`71.51 MB`) |
| **MD5** | `33aefc8cbe17c1a05d9176d72f84b45d` |
| **SHA-256** | `5ec4a2663970a2c7412a2533b2d457d080a1e2d54088286662822bdafc09d7b4` |
| **Nền máy hỗ trợ** | Mọi máy **FiiO SR11** đang chạy FW gốc `V630` / `V640` hoặc bản Custom cũ hơn |

Kiểm tra nhanh mã MD5 (nếu muốn chắc chắn tải không bị lỗi):
* **macOS:** `md5 SR11_update_v700.zip`
* **Windows:** `certutil -hashfile SR11_update_v700.zip MD5`

---

### 3. V700 nâng cấp gì so với Firmware gốc FiiO?

| Hạng mục | Firmware gốc FiiO | ZenStream V700 |
| :--- | :--- | :--- |
| **Cách cài đặt** | Cắm USB 1 file | [OK] **Bắt buộc cài qua USB 1 file (`SR11_update_v700.zip`)** — an toàn tuyệt đối |
| **HQPlayer 5 NAA** | [X] Không có | [OK] Engine bản địa `naa-sr11d`: PCM `44.1–768kHz / 32-bit`, DSD64–DSD512 Native (`DSD_U32_BE`) & DoP, tự hồi phục, cắm DAC sau vẫn nhận |
| **Roon Ready (RAAT)** | [OK] Có sẵn | [OK] Giữ nguyên RAAT (`FiiO SR11`), chuẩn hóa ngõ xuất USB DAC (`OUT_DEV`), ngắt RAAT sạch khi chuyển sang NAA |
| **AirPlay 2** | [!] Chỉ có AirPlay 1 cũ (`FIIO SR11` cổng 5000) | [OK] Nâng cấp **`shairport-sync 4.3.4` + `nqptp 1.2.4`** (`FIIO SR11 AirPlay` cổng `5050`) + `libnoavahi.so` (`NAN2008+FP64A`) triệt tiêu bản cũ — **chỉ hiện 1 tên AirPlay chuẩn duy nhất** |
| **Đồng bộ 2 chiều Núm vặn ↔ Web** | [X] Lệch nhau | [OK] **Đồng bộ song song:** vặn núm/remote → Web UI & engine đổi theo; bấm trên Web UI → màn hình LCD cập nhật (`NAA` / `ROON` / `AIRPLAY` / `BT` / `DLNA` / `LOCAL`) |
| **Bluetooth 5.0 Sink** | Cơ bản | [OK] A2DP Sink tự kích hoạt khi có nhạc tới, không giật DAC khi đang nghe NAA/AirPlay, ngắt BT tự trả về mode cũ |
| **Thư viện nhạc USB** | Duyệt thư mục thô | [OK] Cắm USB nhạc là tự quét tag & ảnh bìa (`zs_tags` fix ID3v2.2/2.3/2.4 + FLAC), duyệt Album / Nghệ sĩ / Hi-Res, tìm kiếm tức thì |
| **Giao diện Web điều khiển** | Tối giản | [OK] Web UI **`http://sr11.local`** hỗ trợ 4 ngôn ngữ (VI/EN/ZH/RU), 7 giao diện, chọn ngõ USB/Coax/Opt, soi Signal Path bit-perfect |
| **Chống mất mạng & Bền Flash** | Mất Wi-Fi phải tìm IP | [OK] Mất mạng >20s tự phát Wi-Fi cứu hộ `FiiO-SR11-Setup` (`10.0.0.10`); log chạy trên RAM `tmpfs` không mòn flash; Telnet/FTP khóa mặc định |

---

### 4. Hướng dẫn chi tiết cách Update Firmware V700 qua USB (Dành cho mọi người dùng)

> [!] **LƯU Ý BẮT BUỘC:** **Không** nạp Firmware qua Web UI. Luôn dùng **USB** để máy kiểm tra toàn vẹn MD5 bằng bootloader chuẩn của FiiO, an toàn tuyệt đối.

1. **Tải đúng 1 file:** Tải **`SR11_update_v700.zip`** tại [`Fiio-SR11-HeadFI` Releases](https://github.com/letulong/Fiio-SR11-HeadFI/releases).
2. **Chép vào USB:**
   - Format chiếc USB bình thường theo định dạng **FAT32** hoặc **exFAT**.
   - Chép nguyên tệp **`SR11_update_v700.zip`** (tuyệt đối **không giải nén**) vào **thư mục ngoài cùng (root) của USB**.
3. **Cắm vào FiiO SR11:**
   - Cắm nguồn bật máy FiiO SR11 lên bình thường (chờ máy hiện màn hình chính).
   - Cắm chiếc USB vừa chép vào cổng **USB-A** ở mặt sau SR11.
4. **Xác nhận cập nhật:**
   - Sau vài giây, màn hình mặt trước sẽ tự động báo phát hiện bản nâng cấp `v700` và hỏi xác nhận (**`Y / N`**).
   - Xoay/nhấn núm vặn mặt trước (hoặc bấm OK trên remote) để chọn **`Y` (Đồng ý)**.
5. **Chờ khoảng 2 phút:**
   - Máy tự kiểm tra checksum từng khối dữ liệu bên trong file zip, tiến hành nạp và tự khởi động lại.
   - **Tuyệt đối không rút nguồn 5V hoặc rút USB** khi máy đang chạy thanh tiến trình cập nhật!
6. **Hoàn tất & Nghe nhạc:**
   - Khi máy vào lại màn hình chính, rút USB ra.
   - Mở trình duyệt trên điện thoại hoặc máy tính vào **`http://sr11.local`** (hoặc gõ IP hiện trên màn hình LCD SR11).

---

### 5. Thiết lập nhanh sau khi lên V700

* **Chọn ngõ ra cho DAC:** Vào **`http://sr11.local`** → mục **Output Selection** chọn **USB Audio DAC** (nếu cắm DAC qua USB) hoặc **Coaxial RCA** / **Optical Toslink**.
* **Chơi Roon Ready:** Chuyển SR11 sang **Roon Ready** → trong Roon (*Settings → Audio*) bật **`FiiO SR11`** ở mục **Roon Ready** (RAAT chuẩn bit-perfect). *(Không cần bật mục `FIIO SR11 AirPlay` ở dưới vì đó là cổng AirPlay 2 phụ).*
* **Chơi HQPlayer 5 NAA:** Chuyển sang **HQPlayer NAA** (LCD hiện chữ **`NAA`**) → trong HQPlayer (*Settings → Outputs*) chọn Backend **`NetworkAudioAdapter`** → chọn tên DAC của bạn.
* **Chơi AirPlay 2:** Trên iPhone/iPad/Mac chọn đúng tên **`FIIO SR11 AirPlay`**.
* **Lưu ý cho người dùng macOS Sequoia / Tahoe:** Nếu Roon hoặc HQPlayer báo *"Failed to open Audio device"* / không thấy thiết bị, hãy vào **System Settings → Privacy & Security → Local Network** trên Mac và bật ON quyền cho **Roon**, **RoonAppliance**, **HQPlayer Desktop**.
* **Quay về Firmware gốc FiiO bất kỳ lúc nào:** Tải file `SR11_update_v630.zip` / `v640` chính hãng của FiiO chép vào USB và cắm làm đúng y như Mục 4 ở trên.

---

##  Head-Fi Forum Post Template (BBCode)

```bbcode
[SIZE=5][B][RELEASE] FiiO SR11 ZenStream V700 Custom Firmware — 1-File USB Update (HQPlayer NAA PCM 768k/DSD512, Roon Ready, Clean AirPlay 2, Two-Way Knob Sync)[/B][/SIZE]

Hi Head-Fi community!

Here is the unified [B]V700 Custom Firmware[/B] for the [B]FiiO SR11[/B] (Ingenic X2000 Dual-Core MIPS32r2). It upgrades directly via a [B]single USB zip file[/B] ([ICODE]SR11_update_v700.zip[/ICODE]) — no PC tools, no web flashing, and 100% reversible back to official FiiO stock firmware via USB at any time.

[SIZE=4][B]Download & Checksum Verification (V700)[/B][/SIZE]
[LIST]
[*][B]Community Download Page (Firmware Only):[/B] [URL='https://github.com/letulong/Fiio-SR11-HeadFI/releases']letulong/Fiio-SR11-HeadFI Releases[/URL]
[*][B]Filename (Ready for USB):[/B] [ICODE]SR11_update_v700.zip[/ICODE] (71.51 MB / 74,987,970 bytes)
[*][B]MD5:[/B] [ICODE]33aefc8cbe17c1a05d9176d72f84b45d[/ICODE]
[*][B]SHA-256:[/B] [ICODE]5ec4a2663970a2c7412a2533b2d457d080a1e2d54088286662822bdafc09d7b4[/ICODE]
[/LIST]

[SIZE=4][B]What V700 Brings to FiiO SR11[/B][/SIZE]
[LIST]
[*][B]Native HQPlayer 5 NAA ([ICODE]naa-sr11d[/ICODE]):[/B] PCM 44.1k–768kHz / 32-bit + Direct SDM DSD64–DSD512 ([ICODE]DSD_U32_BE[/ICODE]) & DoP, Core 1 realtime scheduling ([ICODE]SCHED_RR[/ICODE]), dynamic USB DAC probing & auto-recovery even when hot-plugged later.
[*][B]Roon Ready ([ICODE]FiiO SR11[/ICODE] RAAT) + USB DAC Routing Fix:[/B] Stock RAAT preserved with proper USB [ICODE]OUT_DEV[/ICODE] sync and clean teardown when switching back to NAA.
[*][B]Single Clean AirPlay 2 Endpoint ([ICODE]FIIO SR11 AirPlay[/ICODE]):[/B] [ICODE]shairport-sync 4.3.4 + nqptp 1.2.4[/ICODE] on port 5050 + ABI-matched [ICODE]libnoavahi.so[/ICODE] ([ICODE]NAN2008 + FP64A[/ICODE]) silencing the broken legacy port-5000 entry — no more duplicate AirPlay names.
[*][B]Two-Way Parallel Mode Sync (Front Knob ↔ Web UI):[/B] Rotating the hardware knob updates the Web UI & swaps engines automatically; switching mode in the Web UI syncs [ICODE]mq_ui[/ICODE] and the front LCD ([ICODE]NAA[/ICODE] / [ICODE]ROON[/ICODE] / [ICODE]AIRPLAY[/ICODE] / [ICODE]BT[/ICODE] / [ICODE]DLNA[/ICODE] / [ICODE]LOCAL[/ICODE]).
[*][B]Bluetooth 5.0 Sink Stream Arbitration:[/B] Low-overhead A2DP listener wakes when audio streams, yields cleanly when NAA/AirPlay is active, and restores your previous mode on disconnect.
[*][B]USB Auto-Library + Rescue Hotspot + Security:[/B] Auto-indexes FLAC/DSD/MP3/WAV tags & cover art, spawns [ICODE]FiiO-SR11-Setup[/ICODE] ([ICODE]10.0.0.10[/ICODE]) AP if offline >20s, runs logs in RAM [ICODE]tmpfs[/ICODE], and keeps telnet/FTP disabled by default.
[/LIST]

[SIZE=4][B]How to Update (1-File USB Stick Only — Takes ~2 Minutes)[/B][/SIZE]
[I](Note: Firmware updates must be done via USB — do not flash through the Web UI.)[/I]
[LIST=1]
[*]Format a USB flash drive as [B]FAT32[/B] or [B]exFAT[/B] and download [ICODE]SR11_update_v700.zip[/ICODE].
[*]Copy [ICODE]SR11_update_v700.zip[/ICODE] directly to the [B]root folder[/B] of the USB drive (do NOT unzip).
[*]With your FiiO SR11 powered on, plug the USB drive into the rear USB-A port.
[*]Confirm the [ICODE]v700[/ICODE] update prompt on the front display ([B]Yes[/B]) and wait ~2 minutes without unplugging power or USB.
[*]Once rebooted, open [ICODE]http://sr11.local[/ICODE] (or check the LCD IP), pick your output ([B]USB Audio DAC[/B] / [B]Coaxial[/B] / [B]Optical[/ICODE]), and enjoy!
[/LIST]

[SIZE=4][B]Rollback to Stock FiiO Firmware[/B][/SIZE]
Copy any official FiiO stock OTA zip ([ICODE]SR11_update_v630.zip[/ICODE] / [ICODE]v640[/ICODE]) to a USB stick root and repeat the exact same USB update steps.

[I]Notes: macOS Sequoia/Tahoe users — remember to allow Local Network permission for Roon/HQPlayer in macOS Privacy & Security. Squeezelite 2.0.0-1613 (FLAC/PCM/DSD-DoP), S/PDIF hw:0,4, Ethernet DHCP self-heal, mobile responsive UI, and LMS freeze protection are built in. Keep stable 5V/2A power during flash; flash at your own risk.[/I]
[/bbcode]
