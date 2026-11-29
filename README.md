# 🎧 FiiO SR11 ZenStream V700 — Head-Fi Community Firmware

<p align="center">
  <a href="https://github.com/letulong/Fiio-SR11-HeadFI/releases"><img src="https://img.shields.io/badge/Firmware-V700%20(Nov%202026)-blue.svg" alt="Firmware V700" /></a>
  <a href="https://github.com/letulong/Fiio-SR11-HeadFI/releases"><img src="https://img.shields.io/badge/Install-1--File%20USB%20Only-brightgreen.svg" alt="1-File USB Only" /></a>
  <img src="https://img.shields.io/badge/Hardware-FiiO%20SR11%20(Ingenic%20X2000)-orange.svg" alt="FiiO SR11" />
  <img src="https://img.shields.io/badge/Audio-HQPlayer%20NAA%20%7C%20Roon%20%7C%20AirPlay%202-gold.svg" alt="Audio Protocols" />
</p>

> **Unified V700 Community Release — 1-File USB Update (`SR11_update_v700.zip`).**  
> **Mục tiêu:** Ai cũng cài được trong ~2 phút — chỉ tải **1 file duy nhất**, chép vào **USB**, cắm vào FiiO SR11 và bấm **Đồng ý**. Không cần máy tính, không cài tool, không cần biết dòng lệnh!  
> Kho công khai này **chỉ phân phối file firmware đóng gói & hướng dẫn sử dụng** (không kèm mã nguồn). Tải file trực tiếp trong mục **[Releases (`V700`)](../../releases)**.

🌐 **Languages:** [🇻🇳 Tiếng Việt](#-tiếng-việt) · [🇬🇧 English](#-english) · [🇨🇳 中文](#-中文) · [🇷🇺 Русский](#-русский)

---

## 📦 Tải về & Kiểm tra File / Download & Checksums (`V700 — 2026-11-29`)

| Mục / Item | Giá trị / Value |
| :--- | :--- |
| **Phiên bản / Version** | **`V700`** |
| **Tên file tải (chép thẳng vào USB)** | **`SR11_update_v700.zip`** *(tải về chép thẳng vào gốc USB — KHÔNG giải nén)* |
| **Dung lượng / Size** | `74,490,831` bytes (`71.04 MB`) |
| **MD5** | `1118a1c9b2107c7b1120ab1c10ad24a1` |
| **SHA-256** | `8b87f2e9a4b4b9faddd56f89bc81f9781c7d63620dd35590b5647d9b66d89a2b` |
| **Link tải / Download** | 👉 **[Releases (`V700`)](https://github.com/letulong/Fiio-SR11-HeadFI/releases/tag/V700)** |

---

## 🇻🇳 Tiếng Việt

### ℹ️ Giới thiệu (About)
**FiiO SR11 ZenStream V700** là bản firmware Audiophile tùy biến toàn diện cho đầu phát **FiiO SR11** (CPU lõi kép Ingenic X2000 MIPS32r2), biến SR11 thành một chiếc Network Transport chuẩn hi-end với đầy đủ **HQPlayer 5 NAA (tới PCM 768kHz / Direct SDM DSD512)**, **Roon Ready (RAAT)**, **AirPlay 2 đơn tên chuẩn xác**, **Bluetooth 5.0 Sink**, **thư viện nhạc USB tự động lập chỉ mục**, và **đồng bộ 2 chiều giữa núm vặn trên máy với Web UI** (`http://sr11.local`).

Toàn bộ quá trình nâng cấp **chỉ dùng 1 file cắm USB** — tuyệt đối an toàn vì đi qua bộ kiểm tra checksum chuẩn của FiiO SR11, và có thể **quay về firmware gốc của hãng bất cứ lúc nào** cũng chỉ bằng 1 file USB.

### ✨ Tính năng V700 so với Firmware gốc FiiO

| Hạng mục | Firmware gốc FiiO | ZenStream V700 |
|---|---|---|
| **Cách nâng cấp** | USB 1 file | ✅ **CHỈ nâng cấp qua USB 1 file (`SR11_update_v700.zip`)** — không nạp qua Web, an toàn tuyệt đối |
| **HQPlayer 5 NAA** | ❌ Không có | ✅ Engine bản địa `naa-sr11d`: PCM `44.1–768kHz / 32-bit` · DSD64–DSD512 Native (`DSD_U32_BE`) & DoP, tự hồi phục, ghim riêng lõi CPU Core 1 (`SCHED_RR`) |
| **Roon Ready (RAAT)** | ✅ Gốc (`FiiO SR11`) | ✅ Giữ nguyên RAAT gốc, chuẩn hóa ngõ xuất USB DAC (`OUT_DEV`), tự ngắt RAAT sạch khi chuyển sang NAA |
| **AirPlay 2** | ⚠️ AirPlay 1 cũ (`FIIO SR11`, cổng 5000) | ✅ **`shairport-sync 4.3.4` + `nqptp 1.2.4`** (`FIIO SR11 AirPlay`, cổng `5050`) + `libnoavahi.so` (`NAN2008+FP64A`) triệt tiêu hoàn toàn tên ma cổng 5000 — **chỉ hiện 1 AirPlay duy nhất** |
| **Đồng bộ Núm vặn ↔ Web** | ❌ Lệch trạng thái | ✅ **Đồng bộ 2 chiều song song:** vặn núm trên máy → Web UI & engine đổi theo; bấm Web UI → màn hình LCD cập nhật (`NAA`/`ROON`/`AIRPLAY`/`BT`/`DLNA`/`LOCAL`) |
| **Bluetooth 5.0 Sink** | Cơ bản | ✅ A2DP Sink tự kích hoạt khi có luồng âm thanh tới (`N118 v2`), không giật DAC của NAA/AirPlay, ngắt BT tự trả về mode cũ |
| **Thư viện nhạc USB** | Duyệt file thô | ✅ Cắm USB nhạc là tự quét tag & ảnh bìa (`zs_tags` fix ID3v2.2/2.3/2.4 + FLAC): duyệt Album / Nghệ sĩ / Hi-Res, tìm kiếm |
| **Web UI & Ngõ xuất** | Giao diện cơ bản | ✅ Web UI (`http://sr11.local`) 4 ngôn ngữ (VI/EN/ZH/RU), 7 theme, chuyển USB DAC / Coax / Opt / Coax+Opt, soi Signal Path |
| **Chống mất mạng & Bền máy** | Mất Wi-Fi là mù | ✅ Mất mạng >20s tự phát Wi-Fi cứu hộ `FiiO-SR11-Setup` (`10.0.0.10`, DHCP đầy đủ); log chạy trên RAM `tmpfs` không mòn flash; khóa telnet/FTP mặc định |

### 📦 Hướng dẫn tự Update cho người mới (Chỉ cắm USB — ~2 phút)

> ⚠️ **Lưu ý quan trọng:** Tuyệt đối **không** nạp firmware qua Web UI. Luôn dùng **USB** theo đúng 6 bước dưới đây:

1. **Tải đúng 1 file:** Bấm vào **[Releases (`V700`)](../../releases)** tải tệp **`SR11_update_v700.zip`** (`71.04 MB`).
2. **Chuẩn bị USB:** Cắm USB vào máy tính, format chuẩn **FAT32** hoặc **exFAT**.
3. **Chép file vào USB:** Chép nguyên tệp **`SR11_update_v700.zip`** vào **thư mục ngoài cùng (gốc) của USB** *(tuyệt đối KHÔNG giải nén)*.
4. **Cắm vào FiiO SR11:**
   - Bật nguồn FiiO SR11 bình thường (đợi màn hình chính hiện lên).
   - Cắm chiếc USB vừa chép vào cổng **USB-A** phía sau lưng SR11.
5. **Bấm xác nhận:**
   - Sau vài giây, màn hình SR11 sẽ hiện thông báo phát hiện bản **`v700`** và hỏi cập nhật (`Y / N`).
   - Xoay/nhấn núm vặn mặt trước (hoặc bấm OK trên remote) để chọn **`Y` (Yes)**.
6. **Chờ 2 phút là xong:**
   - Máy tự kiểm tra checksum, nạp hệ thống và tự khởi động lại. **Không rút điện hoặc rút USB khi máy đang chạy!**
   - Khởi động xong → rút USB → mở trình duyệt trên điện thoại/máy tính vào **`http://sr11.local`** (hoặc gõ IP hiện trên màn hình SR11).

### ⚙️ Thiết lập nhanh & Lưu ý sau khi lên V700
- **Chọn ngõ ra DAC:** Vào `http://sr11.local` → **Output Selection** chọn **USB Audio DAC** (hoặc **Coaxial** / **Optical**).
- **Chơi Roon Ready:** Chuyển SR11 sang **Roon Ready** → trong Roon (*Settings → Audio*) bật **`FiiO SR11`** ở nhóm **Roon Ready** (RAAT).
- **Chơi HQPlayer 5 NAA:** Chuyển SR11 sang **HQPlayer NAA** (màn hình hiện `NAA`) → trong HQPlayer (*Settings → Outputs*) chọn Backend **`NetworkAudioAdapter`**.
- **Người dùng macOS Sequoia / Tahoe:** Nếu Roon hoặc HQPlayer không thấy SR11 / báo lỗi mở thiết bị âm thanh, vào *System Settings → Privacy & Security → Local Network* và bật **ON** quyền mạng nội bộ cho **Roon**, **RoonAppliance**, **HQPlayer Desktop**.
- **Quay về Firmware gốc FiiO:** Tải zip gốc FiiO (`SR11_update_v630.zip` / `v640`) chép vào gốc USB và cắm làm lại đúng 6 bước trên bất cứ lúc nào.

### 🔐 Kiểm tra mã toàn vẹn (khuyến nghị)
- **macOS:** `md5 SR11_update_v700.zip`
- **Windows:** `certutil -hashfile SR11_update_v700.zip MD5`

### ⚠️ Giới hạn hiện tại
- Chế độ **Squeezelite/LMS:** đã tích hợp script điều phối nhưng chưa đóng gói sẵn file binary `squeezelite` — chọn chế độ này sẽ báo thiếu binary.
- Hỗ trợ mọi SR11 đang chạy FW gốc V630/V640 hoặc Custom V640/V678/V700. Giữ nguồn 5V/2A ổn định khi cập nhật; người dùng tự chịu rủi ro khi nạp custom firmware.

---

## 🇬🇧 English

### ℹ️ About
**FiiO SR11 ZenStream V700** is a unified audiophile custom firmware for the **FiiO SR11** (Ingenic X2000 Dual-Core MIPS32r2 @ 1.2 GHz).  
**Design Goal:** Simple enough for non-technical users — download **1 single file (`SR11_update_v700.zip`)**, copy it onto a USB stick, plug it into your SR11, press **Yes**, and wait ~2 minutes. No PC tools, no web flashing, no terminal commands, and 100% reversible back to stock FiiO firmware via USB at any time.

### ✨ What's New vs. Stock FiiO Firmware (V700)

| Feature | Stock FiiO Firmware | ZenStream V700 |
|---|---|---|
| **Update Method** | 1-File USB Update | ✅ **USB 1-File Update ONLY (`SR11_update_v700.zip`)** — safe bootloader verification |
| **HQPlayer 5 NAA** | ❌ Not included | ✅ Native `naa-sr11d` (`UDP/TCP 43210`): PCM `44.1–768kHz / 32-bit` · DSD64–DSD512 Native (`DSD_U32_BE`) & DoP, auto-recovery, Core 1 `SCHED_RR` pinning |
| **Roon Ready (RAAT)** | ✅ Stock `FiiO SR11` | ✅ Stock RAAT preserved, proper USB DAC `OUT_DEV` routing, clean teardown when switching to NAA |
| **AirPlay 2** | ⚠️ Legacy AirPlay 1 (`FIIO SR11`, port 5000) | ✅ **`shairport-sync 4.3.4` + `nqptp 1.2.4`** (`FIIO SR11 AirPlay`, port `5050`) + ABI-matched `libnoavahi.so` (`NAN2008+FP64A`) silencing the legacy port-5000 entry — **single clean AirPlay target** |
| **Two-Way Knob ↔ Web Sync** | ❌ Separate | ✅ **Parallel 2-way sync:** front knob/remote updates Web UI & engines; Web UI updates front LCD (`NAA`/`ROON`/`AIRPLAY`/`BT`/`DLNA`/`LOCAL`) |
| **Bluetooth 5.0 Sink** | Basic | ✅ Stream-triggered A2DP Sink (`N118 v2`) — wakes on audio playback, yields to active NAA/AirPlay, restores previous mode on disconnect |
| **USB Music Library** | Plain folder browse | ✅ Auto-indexes FLAC/DSD/MP3/WAV tags & cover art (`zs_tags` ID3v2.2/2.3/2.4 + FLAC fixes): Album/Artist/Hi-Res browse & search |
| **Web UI & Outputs** | Minimal | ✅ Responsive Dark Gold Web UI (`http://sr11.local`), 4 languages (EN/VI/ZH/RU), 7 themes, USB DAC / Coax / Opt / Coax+Opt switching, Signal Path inspector |
| **Rescue & Flash Safety** | Unreachable on drop | ✅ Rescue Hotspot `FiiO-SR11-Setup` (`10.0.0.10`, DHCP) after 20s offline; RAM `tmpfs` logs (zero NAND wear); telnet/FTP closed by default |

### 📦 Step-by-Step USB Install (No PC Tools Required — ~2 Minutes)

> ⚠️ **Important:** Do **not** try to flash firmware via the Web UI. Always use the **1-file USB stick method**:

1. Download **`SR11_update_v700.zip`** (`71.04 MB`) from **[Releases (`V700`)](../../releases)**.
2. Format a USB flash drive as **FAT32** or **exFAT**.
3. Copy **`SR11_update_v700.zip`** directly to the **root folder** of the USB stick (**do NOT extract/unzip it**).
4. With your FiiO SR11 powered ON normally, plug the USB drive into the rear **USB-A** port.
5. When the front screen detects **`v700`** and asks to update, use the front knob / remote to confirm **Yes**.
6. Wait ~**2 minutes** without touching power or USB while it verifies & reboots. Then unplug USB and open **`http://sr11.local`** (or the IP shown on the LCD).

### ⚙️ Post-Update Quick Tips & Stock Rollback
- **Output Setup:** Open `http://sr11.local` → **Output Selection** → pick **USB Audio DAC** (or Coaxial / Optical).
- **Roon / HQPlayer on macOS Sequoia / Tahoe:** If SR11 is invisible or fails to open, allow **Local Network** access for **Roon**, **RoonAppliance**, and **HQPlayer Desktop** in *macOS System Settings → Privacy & Security → Local Network*.
- **Rollback to Stock:** Download any official FiiO zip (`SR11_update_v630.zip` / `v640`), copy it to the USB root, and run the same USB update steps anytime.

### ⚠️ Known Limits
- **Squeezelite/LMS:** orchestration wrapper is included, `squeezelite` binary is not bundled yet (reports a clear error if selected).
- Verified on stock V630/V640 bases & live SR11 hardware. Keep 5V/2A power stable during flash; install at your own risk.

---

## 🇨🇳 中文

### ℹ️ 固件简介 (About)
**FiiO SR11 ZenStream V700** 是专为 **飞傲 FiiO SR11**（君正 Ingenic X2000 双核 MIPS32r2）打造的统一发烧定制固件。无需任何刷机工具——**仅需下载 1 个文件 (`SR11_update_v700.zip`)，拷入 U 盘根目录，插上 SR11 确认升级，2 分钟即可完成**，并支持随时用官方 U 盘包刷回原厂系统。

### ✨ 相比官方固件的核心升级 (V700)

| 项目 | 飞傲官方固件 | ZenStream V700 |
|---|---|---|
| **升级方式** | U 盘单文件升级 | ✅ **仅限 U 盘单文件升级 (`SR11_update_v700.zip`)** — 禁止网页刷机，安全可靠 |
| **HQPlayer NAA** | ❌ 无 | ✅ 原生 `naa-sr11d`：PCM `44.1–768kHz / 32-bit` · DSD64–DSD512 原生 (`DSD_U32_BE`) & DoP，Core 1 实时调度，断线自愈 |
| **Roon Ready** | ✅ 原生 RAAT | ✅ 完整保留 (`FiiO SR11`)，规范 USB DAC `OUT_DEV` 路由，切回 NAA 时干净释放 |
| **AirPlay 2** | ⚠️ 旧版 v1 (5000 端口) | ✅ **`shairport-sync 4.3.4` + `nqptp 1.2.4`** (`FIIO SR11 AirPlay` 5050 端口) + `libnoavahi.so` (`NAN2008+FP64A`) 彻底消除 5000 端口重名设备 |
| **旋钮 ↔ 网页双向同步** | ❌ 独立运行 | ✅ 前面板旋钮/遥控器与网页后台实时双向同步，屏幕清晰指示 `NAA`/`ROON`/`AIRPLAY`/`BT`/`DLNA`/`LOCAL` |
| **蓝牙 5.0 接收** | 基础 | ✅ 基于音频流唤醒的 A2DP Sink (`N118 v2`)，绝不抢占正在播放的 NAA/AirPlay，断开后自动恢复原模式 |
| **U 盘音乐库** | 仅文件目录 | ✅ 插盘自动扫库与封面读取 (`zs_tags` 修复 ID3v2.2/2.3/2.4 与 FLAC)：专辑/艺术家/Hi-Res 分类与搜索 |
| **救援热点与保护** | 断网失联 | ✅ 断网 20 秒开启救援热点 `FiiO-SR11-Setup` (`10.0.0.10`)；日志全内存 `tmpfs` 保护闪存；默认关闭 telnet/FTP |

### 📦 U 盘单文件升级步骤 (约 2 分钟)

1. 前往 **[Releases (`V700`)](../../releases)** 下载 **`SR11_update_v700.zip`**（MD5：`1118a1c9b2107c7b1120ab1c10ad24a1`）。
2. 将 U 盘格式化为 **FAT32** 或 **exFAT**，把 `.zip` 直接复制到 **U 盘根目录**（切勿解压）。
3. SR11 正常开机，插入背部 **USB-A** 口，屏幕弹出 **`v700`** 提示后确认 **Yes**。
4. 保持稳定 5V/2A 供电等待约 2 分钟自动重启，拔下 U 盘后打开 **`http://sr11.local`** 选择 **USB Audio DAC** / 同轴 / 光纤即可。
- **随时刷回原厂：** 按同样方式用 U 盘刷入飞傲官方 `SR11_update_v6xx.zip` 即可。
- **已知说明：** Squeezelite/LMS 暂未内置二进制（选择时明确提示）。

---

## 🇷🇺 Русский

### ℹ️ О прошивке (About)
**FiiO SR11 ZenStream V700** — единая аудиофильская кастомная прошивка для **FiiO SR11** (Ingenic X2000 Dual-Core MIPS32r2). Создана максимально просто: скачайте **1 файл (`SR11_update_v700.zip`)**, скопируйте в корень USB-флешки, вставьте в SR11 и подтвердите — через ~2 минуты всё готово. Откат на сток возможен в любой момент через USB.

### ✨ Что нового по сравнению со стоком (V700)

| Раздел | Сток FiiO | ZenStream V700 |
|---|---|---|
| **Установка** | USB 1 файл | ✅ **ТОЛЬКО через USB одним файлом (`SR11_update_v700.zip`)** — безопасно через загрузчик |
| **HQPlayer NAA** | ❌ Нет | ✅ Нативный `naa-sr11d`: PCM `44,1–768 кГц` · DSD64–DSD512 Native (`DSD_U32_BE`) и DoP, Core 1 `SCHED_RR`, автовосстановление |
| **Roon Ready** | ✅ Сток RAAT | ✅ Полностью сохранён (`FiiO SR11`), исправлен `OUT_DEV` USB DAC и корректное освобождение при переходе на NAA |
| **AirPlay 2** | ⚠️ Старый v1 (порт 5000) | ✅ **`shairport-sync 4.3.4` + `nqptp 1.2.4`** (`FIIO SR11 AirPlay`, порт `5050`) + `libnoavahi.so` (`NAN2008+FP64A`) — без дублей на порту 5000 |
| **Двусторонняя синхронизация** | ❌ Раздельно | ✅ Энкодер/пульт ↔ Web UI синхронизированы в реальном времени (`NAA`/`ROON`/`AIRPLAY`/`BT`/`DLNA`/`LOCAL`) |
| **Bluetooth 5.0 Sink** | Базовый | ✅ A2DP Sink по потоку (`N118 v2`), не прерывает NAA/AirPlay, возвращает прежний режим после отключения |
| **USB-библиотека** | Обзор папок | ✅ Автоскан тегов (`zs_tags` ID3v2.2/2.3/2.4 и FLAC) и обложек: Album / Artist / Hi-Res, поиск |
| **Защита и сеть** | Потеря доступа | ✅ Точка спасения `FiiO-SR11-Setup` (`10.0.0.10`) через 20 с без сети; логи в RAM `tmpfs`; telnet/FTP закрыты по умолчанию |

### 📦 Установка через USB за 2 минуты

1. Скачайте **`SR11_update_v700.zip`** в **[Releases (`V700`)](../../releases)** (MD5 `1118a1c9b2107c7b1120ab1c10ad24a1`).
2. Отформатируйте USB-флешку в **FAT32** или **exFAT** и скопируйте `.zip` (не распаковывая) в **корень флешки**.
3. Вставьте флешку во включённый SR11 (задний порт USB-A), подтвердите **Yes** на экране.
4. Не отключайте питание ~2 минуты до перезагрузки, затем откройте **`http://sr11.local`** и выберите **USB Audio DAC** / Coax / Opt.
- **Откат:** прошейте стоковый zip FiiO тем же способом через USB в любой момент.
- **Примечание:** бинарник Squeezelite/LMS пока не включён. Стабильное питание 5В/2А обязательно; прошивка на свой риск.

---

*FiiO SR11 HeadFi Edition · Unified V700 Release · Package-only community repository*
