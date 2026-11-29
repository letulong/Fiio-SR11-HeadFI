# 🎧 FiiO SR11 HeadFi Edition — Custom Firmware V700

**Custom audiophile firmware for the FiiO SR11 Hi-Res Network Streamer** (Ingenic X2000 Dual-Core MIPS32r2).  
Kho này **chỉ phân phối firmware đóng gói** (không kèm mã nguồn). Tải file trong mục **[Releases](../../releases)**.

🌐 **Languages:** [🇻🇳 Tiếng Việt](#-tiếng-việt) · [🇬🇧 English](#-english) · [🇨🇳 中文](#-中文) · [🇷🇺 Русский](#-русский)

---

## 📦 Thông tin bản mới nhất / Latest Release (V700 — 2026-11-29)

- **File:** `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` (`71.04 MB` / `74,490,831` bytes)
- **MD5:** `1118a1c9b2107c7b1120ab1c10ad24a1`
- **SHA-256:** `8b87f2e9a4b4b9faddd56f89bc81f9781c7d63620dd35590b5647d9b66d89a2b`

---

## 🇻🇳 Tiếng Việt

Firmware tùy biến **V700** cho **FiiO SR11** (Ingenic X2000, MIPS32r2) — nâng cấp trực tiếp từ firmware gốc V630/V640 hoặc ZenStream cũ **qua USB chỉ với 1 file zip**, hoặc qua Web UI nếu đang chạy ZenStream. Không cần máy tính hay công cụ sau khi tải file.

### ✨ Tính năng mới so với firmware gốc (bản V700)

| Nhóm | Firmware gốc FiiO | HeadFi Edition (V700) |
|---|---|---|
| **HQPlayer NAA** | ❌ Không có | ✅ Engine bản địa `naa-sr11d`: PCM 44.1k–768kHz · DSD64–DSD512 Native (`DSD_U32_BE`) & DoP, bit-perfect, tự hồi phục khi treo, ghim nhân Core 1 (`SCHED_RR`) |
| **Roon Ready** | ✅ Gốc | ✅ Giữ nguyên RAAT (`FiiO SR11`), chuẩn hóa ngõ xuất USB DAC (`OUT_DEV=3`), tự ngắt sạch khi chuyển sang NAA |
| **AirPlay 2** | ⚠️ Shairport 1.1.2 cũ (`port 5000`) | ✅ Nâng cấp **`shairport-sync 4.3.4` + `nqptp 1.2.4`** (`FIIO SR11 AirPlay` cổng `5050`) + `libnoavahi.so` (`NAN2008+FP64A`) khử hoàn toàn tên ma `FIIO SR11` cũ — chỉ hiện **1 thiết bị AirPlay chuẩn** |
| **Núm xoay ↔ Web UI** | ❌ Tách rời, dễ lệch | ✅ **Đồng bộ 2 chiều song song:** vặn núm/remote cập nhật Web UI & đổi engine; đổi trên Web UI đồng bộ ngay lên màn hình LCD (`NAA`/`ROON`/`AIRPLAY`/`BT`/`DLNA`/`LOCAL`) |
| **Bluetooth 5.0 Sink** | Cơ bản | ✅ A2DP Sink kích hoạt theo luồng phát (`N118 v2`), không cướp DAC khi NAA/AirPlay đang phát, ngắt BT tự trả về mode cũ |
| **Thư viện USB** | Duyệt file đơn thuần | ✅ Cắm ổ là **tự quét tag & ảnh bìa** (`zs_tags` fix ID3v2.2/2.3/2.4 + FLAC): duyệt Album / Nghệ sĩ / Bài hát / Hi-Res, tìm kiếm nhanh |
| **Mất mạng & An toàn** | Dễ mất kết nối | ✅ **Rescue Hotspot** `FiiO-SR11-Setup` (`10.0.0.10`, DHCP đầy đủ) sau 20s mất mạng; log chạy RAM `tmpfs` bảo vệ flash NAND; khóa telnet/FTP mặc định |

### 📦 Hướng dẫn tự Update Firmware V700 (chi tiết từng bước)

#### Cách 1: Cắm USB 1 file (Áp dụng cho cả máy FW gốc V630/V640 lẫn ZenStream cũ)
1. Chuẩn bị USB format **FAT32** hoặc **exFAT**.
2. Tải **`FiiO_SR11_ZenStream_V700_Custom_OTA.zip`** trong [Releases](../../releases) và kiểm tra khớp mã MD5/SHA-256.
3. Chép nguyên file `.zip` (không giải nén) vào **thư mục gốc USB**.
   - *Nếu SR11 không hiện bảng hỏi cập nhật:* đổi tên file trong USB thành `SR11_update_v700.zip` rồi cắm lại.
4. Cắm USB vào cổng **USB-A** mặt sau SR11 → xoay/nhấn núm xác nhận nâng cấp trên màn hình.
5. Chờ ~2 phút (tuyệt đối không tắt nguồn hoặc rút USB giữa chừng). Máy tự reboot lên V700.
6. Mở **`http://sr11.local`** (hoặc địa chỉ IP hiện trên LCD) trên trình duyệt.

#### Cách 2: Nâng cấp qua Web UI (Nếu đang dùng ZenStream V640/V678)
Mở `http://sr11.local` → **System Settings → Firmware Update → Local Upgrade** → chọn `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` → **Start Upgrade** (giữ nguyên cấu hình và DB thư viện USB).

#### Cách 3: Thiết lập nhanh sau khi Update
1. Vào Web UI → **Output Selection** chọn **USB Audio DAC** (hoặc Coaxial / Optical).
2. Nếu dùng **Roon**: vào *Settings → Audio*, chọn **`FiiO SR11`** (nhóm **Roon Ready**).
3. Nếu dùng **HQPlayer Desktop**: vào *Settings → Outputs*, chọn Backend **`NetworkAudioAdapter`**.
4. Nếu dùng **macOS Sequoia/Tahoe** mà Roon/HQPlayer không thấy SR11: mở *System Settings → Privacy & Security → Local Network* và bật quyền cho **Roon** / **RoonAppliance** / **HQPlayer Desktop**.
5. **Quay về Firmware gốc:** Tải zip gốc FiiO (`SR11_update_v630.zip` / `v640`) và nạp bằng Cách 1 bất cứ lúc nào.

### 🔐 Kiểm tra file trước khi cài (khuyến nghị)
- macOS: `md5 FiiO_SR11_ZenStream_V700_Custom_OTA.zip` · `shasum -a 256 FiiO_SR11_ZenStream_V700_Custom_OTA.zip`
- Windows: `certutil -hashfile FiiO_SR11_ZenStream_V700_Custom_OTA.zip MD5`

### ⚠️ Giới hạn Beta V700
- Chế độ **Squeezelite/LMS**: đã có script điều phối nhưng chưa kèm binary `squeezelite` — chọn mode này sẽ báo lỗi thiếu binary nếu chưa tự bổ sung.
- Đã kiểm chứng trên SR11 gốc V630/V640 & máy thật V700. Giữ nguồn điện 5V/2A ổn định khi flash; người dùng tự chịu rủi ro khi nạp firmware tùy biến.

---

## 🇬🇧 English

Custom audiophile firmware **V700** for the **FiiO SR11** (Ingenic X2000 MIPS32r2) — upgrades directly from stock V630/V640 or earlier ZenStream builds **via USB with a single zip file**, or via Web UI Local Upgrade. No extra tools needed after downloading.

### ✨ What's new vs. stock firmware (V700)

| Area | Stock FiiO | HeadFi Edition (V700) |
|---|---|---|
| **HQPlayer NAA** | ❌ | ✅ Native `naa-sr11d` engine: PCM 44.1–768 kHz · DSD64–DSD512 Native (`DSD_U32_BE`) & DoP, bit-perfect, Core 1 `SCHED_RR` pinning, self-recovering, decoupled discovery |
| **Roon Ready** | ✅ Stock | ✅ Preserved RAAT (`FiiO SR11`), proper USB DAC `OUT_DEV` sync, clean RAAT shutdown when switching to NAA |
| **AirPlay 2** | ⚠️ Legacy v1 (`port 5000`) | ✅ Upgraded **`shairport-sync 4.3.4` + `nqptp 1.2.4`** (`FIIO SR11 AirPlay`, port `5050`) + `libnoavahi.so` (`NAN2008+FP64A`) silencing the legacy ghost entry — **single clean AirPlay target** |
| **Knob ↔ Web Sync** | ❌ Independent | ✅ **Two-way parallel mode sync:** turning the front knob/remote updates Web UI & engines; changing mode in Web UI updates the front LCD (`NAA`/`ROON`/`AIRPLAY`/`BT`/`DLNA`/`LOCAL`) |
| **Bluetooth 5.0 Sink** | Basic | ✅ Stream-triggered A2DP Sink (`N118 v2`) — yields to active NAA/AirPlay streams and restores the previous mode on disconnect |
| **USB Library** | Plain file browse | ✅ Auto-scan tags & cover art (`zs_tags` ID3v2.2/2.3/2.4 & FLAC fixes): browse Album / Artist / Track / Hi-Res, search |
| **Rescue & Safety** | Unreachable on drop | ✅ `FiiO-SR11-Setup` (`10.0.0.10`) DHCP hotspot after 20s offline; `tmpfs` RAM logs to protect NAND; telnet/FTP disabled by default |

### 📦 Step-by-Step Installation Guide

#### Method 1: 1-File USB Update (Works from Stock V630/V640 or older ZenStream)
1. Format a USB flash drive as **FAT32** or **exFAT**.
2. Download **`FiiO_SR11_ZenStream_V700_Custom_OTA.zip`** from [Releases](../../releases) and verify its MD5/SHA-256 hash.
3. Copy the `.zip` file (do **not** extract) to the **root directory** of the USB stick.
   - *Not detected?* Rename it to `SR11_update_v700.zip` and replug.
4. Plug into the SR11 rear USB-A port and confirm the update prompt on the front display.
5. Wait ~2 minutes with stable 5V/2A power until reboot completes, then open **`http://sr11.local`** (or the IP on the LCD).

#### Method 2: Web UI Local Upgrade (From Existing ZenStream)
Open `http://sr11.local` → **System Settings → Firmware Update → Local Upgrade** → upload `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` (preserves your settings & USB library DB).

#### Quick Post-Flash Tips & Rollback
- Select **USB Audio DAC** (or Coaxial/Optical) under **Output Selection** in the Web UI.
- For **Roon**, enable **`FiiO SR11`** (under *Roon Ready*). On **macOS Sequoia/Tahoe**, enable *System Settings → Privacy & Security → Local Network* for Roon / RoonAppliance / HQPlayer Desktop.
- **Rollback to stock anytime:** flash any official FiiO stock OTA zip (`SR11_update_v6xx.zip`) via Method 1.

### 🔐 Checksum Verification (recommended)
- macOS: `md5 FiiO_SR11_ZenStream_V700_Custom_OTA.zip` · `shasum -a 256 FiiO_SR11_ZenStream_V700_Custom_OTA.zip`
- Windows: `certutil -hashfile FiiO_SR11_ZenStream_V700_Custom_OTA.zip MD5`

### ⚠️ Notes & Known Limits
- **Squeezelite/LMS mode:** orchestration script included, binary not bundled yet — selecting it reports a clear missing-binary error.
- Verified on stock V630/V640 bases & live SR11 hardware. Maintain stable power during flash; install at your own risk.

---

## 🇨🇳 中文

**FiiO SR11**（Ingenic X2000 MIPS32r2）专用定制发烧固件 **V700** — 从官方 V630/V640 固件或旧版 ZenStream **通过 U 盘单个 zip 文件**直接升级，下载后无需额外工具。

### ✨ 相比官方固件的改进 (V700)

| 项目 | 官方固件 | HeadFi 版 (V700) |
|---|---|---|
| **HQPlayer NAA** | ❌ | ✅ 原生 `naa-sr11d` 引擎：PCM 44.1–768kHz · DSD64–DSD512（原生 `DSD_U32_BE` & DoP），位完美，音频核心 Core 1 实时调度，断线自愈 |
| **Roon Ready** | ✅ 官方支持 | ✅ 完整保留 RAAT（`FiiO SR11`），修复 USB DAC `OUT_DEV` 路由与切换回 NAA 时的释放 |
| **AirPlay 2** | ⚠️ 旧版 v1（5000 端口） | ✅ 升级 **`shairport-sync 4.3.4` + `nqptp 1.2.4`**（`FIIO SR11 AirPlay` 5050 端口）+ `libnoavahi.so`（`NAN2008+FP64A`）彻底消除重复的 5000 端口幽灵设备 |
| **旋钮 ↔ 网页双向同步** | ❌ 互相独立 | ✅ **双向同步：** 旋转前面板旋钮/遥控器自动同步网页与音频引擎；网页切换模式同步刷新屏幕（`NAA`/`ROON`/`AIRPLAY`/`BT`/`DLNA`/`LOCAL`） |
| **蓝牙 5.0 接收** | 基础 | ✅ 基于音频流的 A2DP Sink 仲裁（`N118 v2`），不抢占正在播放的 NAA/AirPlay，断开后自动恢复原模式 |
| **U 盘音乐库** | 普通目录浏览 | ✅ 插盘自动扫库与封面提取（`zs_tags` 修复 ID3v2.2/2.3/2.4 与 FLAC 标签）：按专辑/艺术家/Hi-Res 浏览与搜索 |
| **断网救援与安全** | 失联 | ✅ 断网 20 秒开启救援热点 `FiiO-SR11-Setup`（10.0.0.10，含 DHCP）；日志挂载内存 `tmpfs` 保护闪存；默认关闭 telnet/FTP |

### 📦 安装步骤（1 个文件，约 2 分钟）

1. 在 [Releases](../../releases) 下载 **`FiiO_SR11_ZenStream_V700_Custom_OTA.zip`** 并核对 MD5（`1118a1c9b2107c7b1120ab1c10ad24a1`）或 SHA-256。
2. 复制完整 `.zip` 文件（勿解压）到 **U 盘根目录**（FAT32/exFAT）→ 插入 SR11 后方 USB-A 口 → 在屏幕确认升级。
   - *若未弹出提示：* 将 U 盘中的文件重命名为 `SR11_update_v700.zip` 后重新插拔。
3. 保持供电稳定等待约 2 分钟，重启后访问 `http://sr11.local`（或屏幕显示的 IP）选择 **USB Audio DAC** / Coaxial / Optical 即可。
- **已是 ZenStream 用户：** 也可在网页 **System Settings → Firmware Update → Local Upgrade** 原地升级。
- **随时回滚官方：** 用同样方法刷入官方 `SR11_update_v6xx.zip` 即可。

### ⚠️ 说明
- Squeezelite/LMS 模式暂未内置二进制（选择时会明确报错）。
- 刷机期间保持供电稳定，切勿拔除电源或 U 盘，风险自负。

---

## 🇷🇺 Русский

Кастомная прошивка **V700** для **FiiO SR11** (Ingenic X2000 MIPS32r2) — обновление со стоковой V630/V640 или предыдущей ZenStream **через USB одним zip-файлом** или через Web UI.

### ✨ Новое по сравнению со стоком (V700)

| Раздел | Сток FiiO | HeadFi Edition (V700) |
|---|---|---|
| **HQPlayer NAA** | ❌ | ✅ Нативный `naa-sr11d`: PCM 44,1–768 кГц · DSD64–DSD512 Native (`DSD_U32_BE`) и DoP, bit-perfect, Core 1 `SCHED_RR`, автовосстановление |
| **Roon Ready** | ✅ Сток | ✅ Полностью сохранён RAAT (`FiiO SR11`), исправлен `OUT_DEV` USB DAC и корректное освобождение при переходе на NAA |
| **AirPlay 2** | ⚠️ Старый v1 (порт 5000) | ✅ **`shairport-sync 4.3.4` + `nqptp 1.2.4`** (`FIIO SR11 AirPlay`, порт `5050`) + `libnoavahi.so` (`NAN2008+FP64A`) — устранено дублирование призрачного AirPlay 1 (порт 5000) |
| **Двусторонняя синхронизация** | ❌ Раздельно | ✅ **Ручка/пульт ↔ Web UI:** поворот энкодера синхронизирует Web UI и движки; выбор в Web UI обновляет LCD (`NAA`/`ROON`/`AIRPLAY`/`BT`/`DLNA`/`LOCAL`) |
| **Bluetooth 5.0 Sink** | Базовый | ✅ Арбитраж A2DP по аудиопотоку (`N118 v2`), не прерывает активный NAA/AirPlay, возвращает прежний режим после отключения |
| **USB-библиотека** | Обзор файлов | ✅ Автоскан тегов (`zs_tags` ID3v2.2/2.3/2.4 и FLAC) и обложек: Album / Artist / Hi-Res, поиск |
| **Сеть и безопасность** | Без защиты | ✅ Спасательная точка `FiiO-SR11-Setup` (`10.0.0.10`) через 20 с без сети; логи в RAM `tmpfs`; telnet/FTP по умолчанию выключены |

### 📦 Установка (1 файл, ~2 мин)

1. Скачайте **`FiiO_SR11_ZenStream_V700_Custom_OTA.zip`** в [Releases](../../releases) и проверьте MD5 (`1118a1c9b2107c7b1120ab1c10ad24a1`).
2. Скопируйте файл (не распаковывая) в **корень USB-накопителя** (FAT32/exFAT) → вставьте в SR11 → подтвердите обновление на экране.
   - *Не определяется?* Переименуйте в `SR11_update_v700.zip` и вставьте снова.
3. Подождите ~2 мин до перезагрузки и откройте `http://sr11.local` (или IP на экране).
- **Откат:** прошейте стоковый zip FiiO тем же способом в любой момент.
- **Замечание:** бинарник Squeezelite/LMS пока не включён; не отключайте питание во время прошивки (прошивка на свой риск).

---

*FiiO SR11 HeadFi Edition · V700 Community Release · Only OTA zip & README published here*
