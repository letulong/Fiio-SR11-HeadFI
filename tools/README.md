# FiiO SR11 Tooling & Firmware Packaging Utilities / Bộ Công Cụ & Đóng Gói Firmware / 固件工具与打包套件

<p align="center">
  <a href="#english">English</a> |
  <a href="#tiếng-việt">Tieng Viet</a> |
  <a href="#简体中文">简体中文</a>
</p>

---

<a name="english"></a>
## English

### SquashFS Tools Architecture & Compatibility
- **macOS (Apple Silicon arm64):**
  - `tools/mksquashfs` and `tools/unsquashfs` are precompiled Mach-O 64-bit arm64 binaries.
- **Windows (x86_64):**
  - Uses precompiled MinGW64 binaries in `tools/win64/squashfs-tools-ng-1.3.2-mingw64/bin/` (`gensquashfs.exe`, `sqfs2tar.exe`, `tar2sqfs.exe`).
- **Linux:**
  - Install native distribution packages: `sudo apt-get install squashfs-tools squashfs-tools-ng`.

### Verification & Flashing Utilities
- `tools/verify_manifest.py`: Cryptographically verifies rootfs and recovery binaries against `firmware_manifest.json` (size, MD5, SHA-256).
- `tools/verify_ota_zip.py`: Verifies any ZenStream OTA zip (`V640`/`V678`/`V700`) against external anchors (`ota_config.in`, `ota_update.in`, per-chunk MD5 hash-chain, `ota_md5_*`/`ota_sha256_*` sidecars, and `md5_file_info.txt`/`sha256_file_info.txt`), and rejects stray `._*`/`.DS_Store` metadata files.

---

<a name="tiếng-việt"></a>
## Tieng Viet

### Kiến Trúc & Tính Tương Thích Của Công Cụ SquashFS
- **macOS (Apple Silicon arm64):**
  - Sử dụng binary Mach-O 64-bit arm64 có sẵn tại `tools/mksquashfs` và `tools/unsquashfs`.
- **Windows (x86_64):**
  - Sử dụng bộ công cụ MinGW64 tích hợp tại `tools/win64/squashfs-tools-ng-1.3.2-mingw64/bin/` (`gensquashfs.exe`, `sqfs2tar.exe`, `tar2sqfs.exe`).
- **Linux:**
  - Cài đặt gói phân phối chuẩn: `sudo apt-get install squashfs-tools squashfs-tools-ng`.

### Công Cụ Kiểm Toán & Nạp Firmware
- `tools/verify_manifest.py`: Kiểm tra tính toàn vẹn từng byte của rootfs và recovery theo `firmware_manifest.json` (kích thước, MD5, SHA-256).
- `tools/verify_ota_zip.py`: Kiểm tra gói OTA (`V640`/`V678`/`V700`) theo các neo độc lập (`ota_config.in`, `ota_update.in`, chuỗi hash MD5 từng chunk, sidecar `ota_md5_*`/`ota_sha256_*`, `md5_file_info.txt`/`sha256_file_info.txt`) và từ chối file rác `._*`/`.DS_Store`.

---

<a name="简体中文"></a>
## 简体中文

### SquashFS 打包工具架构与跨平台兼容性
- **macOS (Apple Silicon arm64 架构):**
  - 内置预编译 Mach-O 64 位 arm64 架构可执行文件：`tools/mksquashfs` 与 `tools/unsquashfs`。
- **Windows (x86_64 架构):**
  - 使用内置 MinGW64 专用二进制套件：`tools/win64/squashfs-tools-ng-1.3.2-mingw64/bin/` (`gensquashfs.exe`、`sqfs2tar.exe`、`tar2sqfs.exe`)。
- **Linux (各主流发行版):**
  - 执行标准系统包管理器安装：`sudo apt-get install squashfs-tools squashfs-tools-ng`。

### 固件校验与自动化刷机工具
- `tools/verify_manifest.py`：对标 `firmware_manifest.json`，严格校验 rootfs 与 recovery 镜像的字节尺寸、MD5 与 SHA-256 哈希值。
- `tools/verify_ota_zip.py`：基于外部锚点（`ota_config.in`、`ota_update.in`、分块 MD5 哈希链、`ota_md5_*`/`ota_sha256_*` 校验文件及 `md5_file_info.txt`/`sha256_file_info.txt`）严格校验任意 ZenStream OTA 包（`V640`/`V678`/`V700`），并拦截残留的 `._*`/`.DS_Store` 元数据文件。
