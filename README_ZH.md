# 飞傲 FiiO SR11 ZenStream 深度定制固件 V700

<p align="center">
  <a href="README.md"> Tiếng Việt</a> •
  <a href="README_EN.md"> English</a> •
  <a href="README_ZH.md"><b> 简体中文</b></a> •
  <a href="HEADFI_V700_GUIDE.md"> Head-Fi Guide</a>
</p>

<p align="center">
  <a href="https://github.com/letulong/FiiO-SR11-ZenStream/actions/workflows/audit.yml"><img src="https://github.com/letulong/FiiO-SR11-ZenStream/actions/workflows/audit.yml/badge.svg" alt="CI Audit" /></a>
  <a href="https://github.com/letulong/FiiO-SR11-ZenStream/releases"><img src="https://img.shields.io/github/v/release/letulong/FiiO-SR11-ZenStream?color=blue" alt="Release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License: MIT" /></a>
  <img src="https://img.shields.io/badge/SoC-Ingenic%20X2000%20MIPS-orange.svg" alt="SoC Ingenic X2000" />
  <img src="https://img.shields.io/badge/Tests-192%20Pass%20(1%20Skip)-brightgreen.svg" alt="Tests 192 Passed" />
</p>

---

> **专为飞傲 FiiO SR11 高解析度纯音数播 / 数字转盘 (北京君正 Ingenic X2000 MIPS) 打造的发烧级深度定制固件 V700。**  
> 基于飞傲官方 V630/V640 平台深度优化开发，将 FiiO SR11 打造为录音室级别的无损数字音频网桥：黑金奢华响应式 Web 界面、双核 CPU 实时亲和性调度 (Core 1 专用实时音频线程)、ALSA 硬件源码直通 (Bit-Perfect)、支持 USB DAC (最高 PCM 768kHz / DSD512 Native) 与同轴/光纤数字输出 (最高 PCM 192kHz / DoP DSD64)、内置原生 Signalyst HQPlayer 5 网络音频适配器 (`naa-sr11d`)、完整保留 Roon Ready (`libroon.so`)、纯净单设备 AirPlay 2 (`shairport-sync 4.3.4`)、蓝牙 5.0 流媒体仲裁、旋钮 ↔ 网页双向模式同步、规范化动态 USB DAC 识别层 (`/run/fiio/dac.json`) 以及前面板点阵屏同步。请参阅 [HEADFI_V700_GUIDE.md](HEADFI_V700_GUIDE.md) 获取完整安装指南。

---

## 硬件与系统架构技术参数

| 配置项目 | 深度定制技术规格 |
| :--- | :--- |
| **适配硬件** | 飞傲 FiiO SR11 高解析度音频流媒体接收器 / 纯音数播 |
| **主控芯片 (SoC)** | 北京君正 Ingenic X2000 (MIPS32r2 XBurst2 双核 @ 1.2GHz) |
| **物理运行内存 (RAM)** | 88MB - 128MB 低功耗移动 DDR (音频流缓冲锁定 4MB - 8MB) |
| **音乐曲库管理** | 独立外接存储分区 (`.fiio/db/song.db`)，基于磁盘 UUID 自动识别，完整保护收藏与播放记录 |
| **闪存芯片保护** | `/usr/data/fiio/log` 挂载于内存 `tmpfs`，彻底杜绝 SPI NAND 闪存磨损与写死 |
| **官方支持底座** | 飞傲 FiiO SR11 官方固件 V630/V640 (可随时刷回官方固件) |
| **USB 单文件升级包** | `SR11_update_v700.zip` / `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` (MD5 `2bf98712e99ae2613583a0ce470d8417`) |
| **USB 音频输出** | USB Audio Class 2.0 Host 接口 (支持 PCM 44.1k..768kHz / 32-bit，DSD64..DSD512 源码直通与 DoP) |
| **同轴与光纤输出** | 君正硬件级 S/PDIF 镀金同轴 RCA + Toslink 光纤 (PCM 44.1k..192kHz / 24-bit，DoP DSD64) |
| **HQPlayer 5 NAA 引擎** | 原生守护进程 `naa-sr11d` (Ingenic X2000 MIPS32r2, POSIX TCP/UDP 43210, mDNS Avahi, 零硬编码) |
| **Squeezelite 引擎** | 原生 Squeezelite 客户端连接 Logitech Media Server / Lyrion Music Server |
| **DAC 动态识别层** | 规范化注册表 (`/run/fiio/dac.json`), 符号化 ALSA (`hw:CARD=...,DEV=0`), 热插拔动态重扫 |
| **CPU 核心亲和性调度** | **Core 1** 独占分配给 `mq_player` / `naa-sr11d` / MPD 音频解码线程 (`SCHED_RR` 实时优先级 50，`ionice` Class 2)；**Core 0** 负责操作系统、网络流及 Web UI |
| **前面板点阵屏同步** | 硬件级双向同步：实时采样率、PCM/DSD 标志、输出通道 `[USB]`/`[COAX]`/`[OPT]`、MIX/NAA 图标、音量 `BP` 源码直通 |
| **流媒体生态支持** | Signalyst HQPlayer 5 NAA、Squeezelite/LMS、Apple AirPlay 2、Spotify Connect、Roon Bridge、DLNA / UPnP、蓝牙 5.0、本地 MPD 播放引擎 |

---

## 系统拓扑架构 (SYSTEM ARCHITECTURE)

```
+-----------------------------------------------------------------------------------+
|                        ZENSTREAM AUDIOPHILE WEB APP                               |
|        - 黑金奢华钛灰高保真响应式界面 (Luxury Dark Gold / Titanium Grey)           |
|        - 实时黑胶唱片旋转动画播放器 & 32段 FFT 实时动态音频频谱可视化              |
|        - 动态 USB 音乐库浏览器 & SQLite WAL 数据库架构 (.fiio/db/song.db)          |
|        - Roon 风格四段式信号链路探测器 (源码直通紫色五角星 BIT-PERFECT VERIFIED)   |
+-----------------------------------------------------------------------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------------+
|                  BUSYBOX HTTPD & 嵌入式 CGI 控制中心                              |
|        - 高性能 Single-Pass CGI 引擎 (/www/cgi-bin/api.cgi)                       |
|        - Zero-eval 安全解析器 & 实时底层硬件状态侦测                              |
|        - 原子化状态汇报 & 事务型配置校验 (失败自动回滚机制)                       |
+-----------------------------------------------------------------------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------------+
|                     FIIO SR11 君正 X2000 底层硬件发烧级调优                       |
|  - CPU Core 1 核心绑定: mq_player 专用实时音频调度，SCHED_RR 优先级 50            |
|  - CPU Core 0 核心管理: 操作系统基础服务、博通 Wi-Fi 驱动、以太网、Web 服务器     |
|  - 超轻量内存调优: swappiness=60，USB 预读缓存 512KB，日志内存化 (zlog in tmpfs)  |
|  - 前面板驱动守护进程: fiio-sr11-display.sh 毫秒级点阵 LCD 硬件状态同步           |
+-----------------------------------------------------------------------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------------+
|                    硬件级 DIRECT BIT-PERFECT 源码直通音频输出                     |
|    - [USB] 外接 DAC: hw:CARD=...,DEV=0 (最高 PCM 384kHz/32b, DSD256 Native)       |
|    - [COAX] 镀金同轴 RCA: 君正原生 S/PDIF (最高 PCM 192kHz/24b, DoP DSD64)        |
|    - [OPT] 标配光纤 Toslink: 原生 S/PDIF (最高 PCM 192kHz/24b, DoP DSD64)         |
+-----------------------------------------------------------------------------------+
```

---

## V700 定制固件核心亮点

### 1. 前面板 LCD 点阵屏与旋钮硬件级实时同步
- 内置专用屏幕同步守护进程 `fiio-sr11-display.sh`，直接监听 ALSA 内核参数及播放引擎状态：
  - **采样率显示：** `44.1k`、`48k`、`88.2k`、`96k`、`176.4k`、`192k`、`352.8k`、`384k`。
  - **音频格式标志：** `PCM 16b`、`PCM 24b`、`DSD64`、`DSD128`、`DSD256`。
  - **输出通道提示：** `[USB]`、`[COAX]`、`[OPT]`、`[COAX+OPT]`。
  - **当前流媒体源：** `AIRPLAY`、`ROON`、`SPOTIFY`、`BLUETOOTH`、`LOCAL`、`IDLE`。
  - **音量状态指示：** `BP` (源码直通 100% 增益) 或 `0 - 100` 精确分度。

### 2. 多路数字音频输出无缝切换 (USB / 同轴 / 光纤)
- 通过 Web 控制台或 REST API 即可实现毫秒级硬件路由切换：
  - **USB DAC 模式：** 专为高阶外接解码器设计，通过 USB Audio Class 2.0 Host 源码输出。
  - **同轴输出模式 (Coaxial RCA)：** 君正硬件级 S/PDIF，纯净低时基抖动输出 (最高 PCM 192k / DSD64 DoP)。
  - **光纤输出模式 (Optical Toslink)：** 彻底阻断地环路电气干扰 (Galvanic Isolation)。
  - **同轴+光纤双路并发模式：** 两路 S/PDIF 同时输出音频信号。

### 3. 君正 X2000 低内存专属深度调优 (88MB - 128MB RAM)
- 严密控制内存占用，告别 OOM 崩溃与卡顿：
  - MPD / ALSA 播放缓冲区精准锁定于 **4096 KB - 8192 KB**。
  - 启用超轻量 `lzo-rle` 压缩算法的 ZRAM 内存换页，上限 32MB。
  - SQLite WAL 曲库引擎分配 `cache_size = -4000` (仅占用 4MB RAM)，实测流畅索引超过 20,000 首高解析度母带。
  - USB 智能预读缓存 (`read_ahead_kb = 512`) 搭配 `swappiness = 60`，确保母带串流零掉帧。

### 4. 君正 XBurst2 双核 CPU 亲和性绑定 (Core 1 音频独占)
- 充分发挥双核心特性，物理隔离系统与音频：
  - **Core 0：** 专职处理百兆/千兆有线网卡、2.4G/5G 双频 Wi-Fi 芯片、Web 进程与后台脚本。
  - **Core 1：** 独占分配给音频引擎 `mq_player` 与 MPD，开启 `SCHED_RR` 实时轮转调度 (优先级 50)。
  - 在播放 192k/24b 或 DSD 母带时，彻底杜绝系统杂音与音频抖动 (Micro-Jitter)。

### 5. 智能音频流仲裁器 (Intelligent Audio Arbiter)
- 本地曲库播放与无线串流之间的自动接管与无缝交接：
  - 当通过 iPhone/Mac 发起 **Apple AirPlay**，或通过 **Spotify Connect / Roon Bridge** 投播时，系统自动暂停本地播放并释放 DAC 解码通道。
  - 当无线投播结束后，DAC 通道自动交还给本地播放器待命。

### 6. 原生 Signalyst HQPlayer 5 网络音频适配器 (`naa-sr11d`)
- 专为君正 Ingenic X2000 MIPS 定制静态编译的高性能原生守护进程：
  - 遵循标准 Signalyst HQPlayer 5 协议 (UDP & TCP 端口 **43210**)，集成 Avahi mDNS 广播服务 (`networkaudio.service`)。
  - 完整握手认证 (16 字节挑战 + 80 字节校验 Token)，通过套接字局部 1MB `SO_RCVBUF` 接收缓冲区进行流量控制，绝不污染全局 sysctl。
  - 端点身份解耦：即使未插拔 USB DAC，FiiO SR11 端点仍始终可被 HQPlayer 实时发现并连接。
  - 屏幕硬件显示模式 (`WORK_MODE=11` 点亮 LCD MIX 图标) 与音频独占权 (`audio_mode=naa`) 正交解耦，彻底避免厂商后台争抢 ALSA 声卡。

### 7. 动态 USB DAC 识别层与规范化注册表 (`/run/fiio/dac.json`)
- 唯一的系统真实数据源 (Single Source of Truth) `/run/fiio/dac.json` (备用 `/dev/shm/fiio/dac.json`)：
  - 动态扫描 USB sysfs 与 ALSA，自动提取 `idVendor`、`idProduct`、`manufacturer`、`product`、`serial`、`devpath`。
  - 稳定身份解析优先级：`VID:PID:serial` > `VID:PID:devpath` > `ALSA card ID` > `ALSA long name`。
  - 符号化 ALSA 地址：`hw:CARD=<ALSA_ID>,DEV=0` (如 `hw:CARD=GUSTARD,DEV=0`)，彻底杜绝重启后声卡序号漂移。
  - 深度集成于 Web API (`GET /cgi-bin/api.cgi?action=get_dac`)、Signal Path Inspector 信号路径探测器 (`<DAC_NAME> — Standby`) 及前面板点阵液晶屏。

### 8. 零硬编码多声卡 ALSA 动态探测 (Zero Hardcoding)
- 100% 消除硬编码设备字符串、采样率与伪造格式：
  - 通过 Linux ALSA 内核 `SNDRV_PCM_IOCTL_HW_REFINE` 对 `/dev/snd/pcmC*D0p` 实施实时硬件级能力探测。
  - 未插拔 USB DAC 时：自动真实暴露机载 S/PDIF 硬件数字输出 (光纤 / 同轴，Card 0 `sr11`) 及内核支持的真实采样率 (44.1k..768kHz 32-bit PCM，无虚拟假 DSD)，确保 HQPlayer 输出设备下拉菜单随时可选。
  - 插入 USB DAC 时：动态热插拔重扫 (Hotplug Dynamic Rescan)，直接从 DAC 的 `stream0` 实时提取支持的采样率与 DSD 规格 (最高 DSD512)。

---

## 固件安装与升级指引 (仅限 U 盘单文件升级 — 最安全方案)

> **重要提示：** 请**勿**使用网页 UI 刷机。普通用户请**务必使用 U 盘单文件 (`SR11_update_v700.zip`)** 通过原厂引导程序校验升级。

1. 从 [Head-Fi 社区 Releases](https://github.com/letulong/Fiio-SR11-HeadFI/releases) 下载单文件安装包 **`SR11_update_v700.zip`**（MD5 `2bf98712e99ae2613583a0ce470d8417`）。
2. 将 U 盘格式化为 **FAT32** 或 **exFAT**，把 `.zip` 文件直接放入 **U 盘根目录**（切勿解压）。
3. 正常开机 SR11 → 插入机身背部 **USB-A** 口 → 在前面板确认 **Yes** → 保持供电等待约 2 分钟重启进入 **V700**。
4. 浏览器打开 **`http://sr11.local`**（或屏幕显示的 IP）。完整教程详见 [HEADFI_V700_GUIDE.md](HEADFI_V700_GUIDE.md)。

---

## 从源码构建与验证

重新构建 V700 OTA 升级包并核验外部锚点（需将官方 `SR11_update_*.zip` 置于仓库上层目录）：
```bash
python3 build_v700_ota.py --base-zip ../SR11_update_20250613_v630.zip --version 700
python3 tools/verify_ota_zip.py FiiO_SR11_ZenStream_V700_Custom_OTA.zip
```

运行自动化完整测试套件：
```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
```

---

## 开源许可与贡献者 — VIBE CODE WITH LOVE

> **Vibe Code With Love 项目宣言：** 当发烧友的金耳朵遇上不眠不休的 AI 嵌入式工程师，一人两 AI 联手攻克 MIPS 底层架构，**全面开源并与社区共享研究成果**。

- **Le Tu Long (黎子龙)** (<longmkt1988@gmail.com>) — 项目发起人、总架构师、真机实测与金耳朵听音裁判。
- **Antigravity (Google DeepMind Agent)** — AI 协同工程师：MIPS 逆向工程、双向模式同步调优、OTA 打包与多语言社区文档。
- **zCode (AI Engineering Assistant)** — AI 协同开发者：原生 C 守护进程优化（`naa-sr11d`、`zs_tags`）、系统脚本与自动化测试体系。
- 遵循开源 [MIT License](LICENSE) 许可协议。
