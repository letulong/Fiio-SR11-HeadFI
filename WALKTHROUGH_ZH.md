# 全方位操作与调优指南 (WALKTHROUGH)
## 飞傲 FiiO SR11 ZenStream 深度定制固件 V700 (2026年11月)

<p align="center">
  <a href="WALKTHROUGH.md"> Tiếng Việt</a> •
  <a href="WALKTHROUGH_EN.md"> English</a> •
  <a href="WALKTHROUGH_ZH.md"><b> 简体中文</b></a>
</p>


### V700 状态 (2026年11月) — 快速参考

- **构建:** V700 (2026-11-29, `build_v700_ota.py`, 基于官方 v630, `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` MD5 `33aefc8cbe17c1a05d9176d72f84b45d`, SHA-256 `5ec4a2663970a2c7412a2533b2d457d080a1e2d54088286662822bdafc09d7b4`)。NAA 黄金版本: `tools/naa-sr11d-golden`, md5 `2e964d649531adfef7541ef2c431c182`（8MB 环形缓冲, aplay 缓冲 100ms/20ms, pacing 默认关闭）。
- **纯数字转盘与流媒体 / 本地 U 盘直放 (旋钮 ↔ 网页双向同步):** FiiO SR11 纯粹作为源码直通数字转盘向外部 DAC 输出数字信号 (USB Audio / 同轴 / 光纤单路输出)。低延迟本地 U 盘播放器 (`fiio-local-player.sh`, 基于 `ffmpeg` + `aplay -B 80000` `pcm_s32le`, 原子锁与代数防冲突保护, 按需分页加载与 `ffmpeg` 封面缓存, 修复 `song.db` 悬空软链接导致开机卡 FIIO 图标问题与 exFAT 自动挂载重试) · NAA (HQPlayer) · Roon Ready (`FiiO SR11`) · AirPlay 2 (`shairport-sync 4.3.4`, 纯净单名称 **"FIIO SR11 AirPlay"** 端口 `5050`, 借助 `libnoavahi.so` `NAN2008+FP64A`) · 蓝牙 5.0 接收 · DLNA/UPnP 防卡死代理 (`libdlnafix.so` + `/usr/data/bin/dlna_proxy` 修复 BubbleUPnP 整张专辑连续切换/暂停切歌死锁) · 内置 `squeezelite 2.0.0-1613` 静态版 (LMS)。
- **原生 DSD:** HQPlayer Direct SDM 通过 `DSD_U32_BE` 播放 (ALSA 字率 = DSD 速率 / 32); DoP 保持 PCM 路径。设备不支持 DSD 时会明确拒绝, 不会虚假返回 start OK。
- **安全:** telnet/FTP 默认关闭 (通过 `enable_debug` 标志文件开启)。Web API 在可信局域网内保持无认证设计。
- **诊断:** 模式切换后 UI 轮询引擎真实状态最长 8 秒, 引擎启动失败会明确报错; `naa-status.json` 新增 `output_device` 字段显示真实 ALSA 路由。

---

### 第一部分：硬件接口与前面板概览

**飞傲 FiiO SR11** 配备了发烧级数字音频接口：
1. **USB-A 输出接口 (USB Audio Out)：** 专用音频输出接口，通过 USB Audio Class 2.0 外接高端解码器 (DAC)。最高支持 PCM 384kHz/32-bit 以及 DSD256 Native/DoP 源码输出。
2. **同轴数字接口 (Coaxial RCA)：** 镀金 RCA 插口，来自君正 I2S 控制器的原生 S/PDIF 信号。最高支持 PCM 192kHz/24-bit 及 DSD64 DoP。
3. **光纤接口 (Optical Toslink)：** 具备电气完全隔离 (Galvanic Isolation) 的数字光纤输出，彻底阻断地线干扰。
4. **USB-C 供电接口 (Power In)：** 标准 5V/2A 直流供电 (强烈推荐搭配 5V 线性稳压电源 LPS，以获得纯净漆黑的声底背景)。
5. **千兆以太网口 (RJ45)：** 高稳定性有线网络连接，抗射频与无线电磁干扰。
6. **点阵液晶显示屏与无极编码旋钮：** 实时显示采样率与工作模式，并提供菜单设置及精准音量调节。

---

### 第二部分：V700 定制固件升级步骤 (仅限 U 盘单文件升级 — 最安全方案)

> [!] **重要提示：** 请**勿**尝试通过网页 UI 升级固件。普通用户请**务必使用 U 盘单文件方式**，由飞傲原厂引导程序自动完成双重校验后刷写。

1. 下载单个安装包：**`SR11_update_v700.zip`**（或将 `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` 重命名为 `SR11_update_v700.zip`）。
2. 将 U 盘格式化为 **FAT32** 或 **exFAT**，把 `.zip` 压缩包直接复制到 **U 盘根目录**（**切勿解压**）。
3. 正常开机 FiiO SR11，将 U 盘插入机身背部 **USB-A** 接口。
4. 前面板屏幕出现 `v700` 更新提示后，旋转/按压旋钮确认 **Yes**。
5. 保持稳定供电，耐心等待约 **2 分钟**（切勿断电或拔出 U 盘），机器将自动重启进入 ZenStream V700。
6. 拔出 U 盘，浏览器访问 **`http://sr11.local`**（或屏幕显示的 IP 地址）即可使用。
   - **回滚官方固件：** 将飞傲官方固件 zip（如 `SR11_update_v630.zip` / `v640`）放入 U 盘根目录按同样方法刷入即可。

---

### 第三部分：Web 控制台音频输出设置

系统重启进入 ZenStream V700 后，通过浏览器访问控制台：

#### 1. 搭配外接 USB DAC (飞傲、iFi、拓品 Topping、Chord、双木三林 SMSL 等)
1. 将解码器接入机身背部 USB-A 接口。
2. 在 Web 控制台进入 **音频输出设置 (Audio Output Settings)**：
   - 输出设备：选择 `USB Audio DAC`。
   - DSD 模式：选择 `DoP (DSD-over-PCM)` 或 `Native DSD 源码直通`。
   - 音量模式：选择 `Bit-Perfect 源码直通 (100% Unity Gain)`。
3. 前面板点阵屏将即时显示：
   `[USB]  PCM 192k  BP` 或 `[USB]  DSD128  BP`。

#### 2. 使用同轴 (Coaxial RCA) 或光纤 (Optical Toslink) 输出
1. 将 75 欧姆同轴线或光纤线接入功放或解码器。
2. 在 Web 控制台选择：
   - `Coaxial RCA (S/PDIF)` 或 `Optical Toslink`。
3. 前面板点阵屏即刻同步为：
   `[COAX]  PCM 192k  BP` 或 `[OPT]  PCM 96k  BP`。

---

### 第四部分：流媒体生态与硬件工作模式

FiiO SR11 ZenStream 整合了全方位的无线与本地流媒体协议：
1. **Apple AirPlay：** 支持从 iPhone、iPad、Mac 直接隔空播放至 `FiiO SR11`。无损 ALAC 44.1kHz/16-bit 实时捕获，并在网页端呈现黑胶旋转动画及双模拟 VU 表动态摆动。
2. **Spotify Connect：** 打开手机或电脑上的 Spotify，在设备列表直接投播至 `FiiO SR11`。
3. **Roon Bridge：** 作为 Roon Ready 纯数字转盘接入 Roon 核心，零时基抖动输出。
4. **蓝牙 5.0 高保真：** 手机开启蓝牙搜索 `FiiO SR11 ZenStream`，支持 AAC / SBC / aptX。
5. **本地 USB 音乐库：** 插入包含无损音源 (`.flac`, `.wav`, `.dsf`, `.dff`, `.m4a`) 的 U 盘或移动硬盘，内置 SQLite WAL 引擎瞬间完成分级索引。

> [!TIP]
> **独创智能音频流仲裁器 (Intelligent Audio Arbiter)：**
> 切换音源时无需手动暂停。若正在播放本地 U 盘曲目，此时从 iPhone 发起 AirPlay 投播，系统将自动暂停本地播放并无缝让出 DAC 通道；一旦 AirPlay 播放结束，DAC 通道将自动交还本地播放器待命！

---

### 第五部分：发烧级专属调校特性 (ROADMAP P1-P3)

#### 1. 纯净音频黑障模式 (Pure Audio Blackout Mode)
- **核心目的：** 最大限度消除 LCD 点阵屏与状态指示灯产生的电磁脉冲干扰 (EMI/RFI)，让声音背景达到发烧级极致纯黑。
- **操作方式：** 在网页控制台（或直接访问 `http://sr11.local`）点击主面板上的 **Pure Audio Blackout** 按钮。
- **系统行为：** 自动熄灭 RGB 状态氛围灯 (`RGB_STATUS=0`) 并将屏幕背光降低至最低 1 级。退出黑障模式时，系统会自动恢复用户先前设置的背光亮度。

#### 2. RAM 内存预载与机械硬盘休眠引擎 (RAM Preload Engine)
- **核心目的：** 在播放前将高规格音频文件 (FLAC、DSD) 一次性预载入内存共享区 (`/dev/shm`)，并使机械移动硬盘进入休眠停转状态。
- **系统行为：** 严格遵循硬件配置文件 (`MAX_RAM_CACHE_MB=16` 适配 FiiO SR11)，预留至少 8MB 系统安全内存，彻底隔绝机械旋转震动与 USB 供电波动干扰。

#### 3. 超低抖动 I/O 队列调度策略 (Low-Jitter I/O Elevator)
- **系统行为：** 每次挂载 U 盘时，`fiio-usb-mount.sh` 自动切换块设备调度器为 `deadline` 或 `noop`，并将预读缓存设为 `read_ahead_kb = 512`，彻底告别高码率播放卡顿。

---

### 第六部分：常见问题排查与应急指引

1. **外接 USB DAC 无声音输出：**
   - 检查 DAC 电源是否开启并切换至 USB 输入模式。
   - 在 Web 界面打开 **信号路径检查器 (Signal Path Inspector)**：确认 ALSA 状态是否点亮紫色五角星 `PURPLE STAR • LOSSLESS BIT-PERFECT VERIFIED`。
2. **前面板 LCD 点阵屏未及时刷新：**
   - 终端执行同步命令：`fiio-sr11-display.sh sync`。
3. **应急热点自动救援模式 (更换网络环境或带出户外)：**
   - 若 SR11 开机后 20 秒内无法连接已保存的 Wi-Fi，系统将自动开启应急配置热点：
     - **热点名称 (SSID)：** `FiiO-SR11-Setup`
     - **屏幕显示：** `SETUP / 10.0.0.10`
     - 用手机连接此热点，浏览器访问 `http://10.0.0.10`，即可扫描并连入新的家庭 Wi-Fi。
4. **恢复出厂设置：**
   - 浏览器直接访问 `/cgi-bin/api.cgi?action=restore_config` 或在控制台“设置”选项卡点击 **恢复默认设置**。
