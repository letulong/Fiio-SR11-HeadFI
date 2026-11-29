# FiiO SR11 ZenStream Edition - Custom Firmware V700

<p align="center">
  <a href="README.md"> Tiếng Việt</a> •
  <a href="README_EN.md"><b> English</b></a> •
  <a href="README_ZH.md"> 简体中文</a> •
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

> **High-Performance Audiophile Custom Firmware (V700) for the FiiO SR11 Hi-Res Network Audio Streamer (Ingenic X2000 MIPS).**  
> Engineered upon FiiO's official V630/V640 platform, transforming the SR11 into a studio-grade, bit-perfect Network Audio Transport: Luxury Dark Gold responsive Web UI, real-time CPU core pinning (SCHED_RR audio priority), direct ALSA bit-perfect output, USB DAC (up to PCM 768kHz / DSD512 Native) and Coaxial / Optical S/PDIF (up to PCM 192kHz / DoP DSD64), Native Signalyst HQPlayer 5 Network Audio Adapter (`naa-sr11d`), preserved Roon Ready (`libroon.so`), single clean AirPlay 2 (`shairport-sync 4.3.4`), Bluetooth 5.0 Sink stream arbitration, Two-Way Knob ↔ Web UI Sync, Canonical USB DAC Registry (`/run/fiio/dac.json`), Zero-Hardcoding dynamic ALSA probing, and front matrix LCD synchronization. See [HEADFI_V700_GUIDE.md](HEADFI_V700_GUIDE.md) for the complete community installation & setup guide.

---

## HARDWARE & ARCHITECTURE SPECIFICATIONS

| Specification | Technical Details |
| :--- | :--- |
| **Hardware Platform** | FiiO SR11 Hi-Res Network Audio Receiver / Streamer |
| **SoC Processor** | Ingenic X2000 (MIPS32r2 XBurst2 Dual-Core @ 1.2GHz) |
| **Physical RAM** | 88MB - 128MB Low-Power Mobile DDR (Optimized 4MB - 8MB audio stream buffers) |
| **Storage Architecture** | Dedicated per-drive USB partition (`.fiio/db/song.db`), drive-UUID persistence, atomic SQLite WAL |
| **Flash Protection** | `/usr/data/fiio/log` mounted on RAM `tmpfs` to eliminate SPI NAND flash wear |
| **Base Platform** | FiiO SR11 Official V630/V640 (Stock rollback supported anytime) |
| **USB Installer (1 File)** | `SR11_update_v700.zip` / `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` (MD5 `2bf98712e99ae2613583a0ce470d8417`) |
| **USB Audio Output** | USB Audio Class 2.0 Host (PCM 44.1k..768kHz / 32-bit, DSD64..DSD512 Native & DoP) |
| **Coaxial & Optical** | Ingenic Hardware S/PDIF Gold-Plated RCA + Toslink Optical (PCM 44.1k..192kHz / 24-bit, DoP DSD64) |
| **HQPlayer 5 NAA Engine** | Native Daemon `naa-sr11d` (Ingenic X2000 MIPS32r2, POSIX TCP/UDP 43210, mDNS Avahi, Zero Hardcode) |
| **Squeezelite Engine** | Native Squeezelite daemon supporting Logitech Media Server / Lyrion Music Server |
| **DAC Detection Layer** | Canonical Registry (`/run/fiio/dac.json`), Symbolic ALSA (`hw:CARD=...,DEV=0`), Hotplug Dynamic Rescan |
| **CPU Scheduling** | **Core 1** dedicated to `mq_player` / `naa-sr11d` / MPD audio threads (`SCHED_RR` Priority 50, `ionice` Class 2); **Core 0** handles Linux OS, Wi-Fi, Ethernet, and Web UI |
| **Front Matrix Display** | Hardware-synchronized LCD: Sample rate, PCM/DSD badges, active output `[USB]`/`[COAX]`/`[OPT]`, MIX/NAA icon, volume `BP` |
| **Streaming Ecosystem** | Signalyst HQPlayer 5 NAA, Squeezelite/LMS, Apple AirPlay 2, Spotify Connect, Roon Bridge, DLNA / UPnP, Bluetooth 5.0, Local MPD Audio Engine |

---

## SYSTEM ARCHITECTURE

```
+-----------------------------------------------------------------------------------+
|                        ZENSTREAM AUDIOPHILE WEB APP                               |
|        - Luxury Dark Gold, Titanium Grey & Deep Obsidian Responsive Interface     |
|        - Real-Time Vinyl Turntable Player Modal & 32-Band FFT Audio Visualizer    |
|        - Dynamic USB Library Browser & SQLite WAL Database (.fiio/db/song.db)     |
|        - Roon-Style 4-Stage Signal Path Inspector (Bit-Perfect Purple Star)        |
+-----------------------------------------------------------------------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------------+
|                  BUSYBOX HTTPD & EMBEDDED CGI CONTROLLER                          |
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

## KEY FEATURES IN ZENSTREAM V700

### 1. Real-Time Front LCD & Rotary Knob Synchronization
- Specialized daemon `fiio-sr11-display.sh` hooks into ALSA kernel metrics and player state:
  - **Sample Rate:** `44.1k`, `48k`, `88.2k`, `96k`, `176.4k`, `192k`, `352.8k`, `384k`.
  - **Codec Standards:** `PCM 16b`, `PCM 24b`, `DSD64`, `DSD128`, `DSD256`.
  - **Active Output Badges:** `[USB]`, `[COAX]`, `[OPT]`, `[COAX+OPT]`.
  - **Stream Sources:** `AIRPLAY`, `ROON`, `SPOTIFY`, `BLUETOOTH`, `LOCAL`, `IDLE`.
  - **Volume Badge:** `BP` (Bit-Perfect Bypass 100% Unity Gain) or discrete `0 - 100`.

### 2. Multi-Output Digital Audio Routing (USB / Coaxial / Optical)
- Seamless switching via the Web UI or REST API:
  - **USB DAC Mode:** Dedicated to high-end external DACs via USB Audio Class 2.0 Host.
  - **Coaxial RCA Mode:** Direct Ingenic S/PDIF out (supports bit-perfect PCM up to 192kHz/24-bit and DSD64 DoP).
  - **Optical Toslink Mode:** Complete electrical/galvanic isolation via optical fiber.
  - **Dual Concurrent Mode:** Simultaneous S/PDIF output across both Coaxial and Optical ports.

### 3. Tailored Low-RAM Memory Engineering (88MB - 128MB RAM)
- Strict memory envelope enforcement for Ingenic X2000 embedded architecture:
  - ALSA/MPD audio buffer locked safely at **4096 KB - 8192 KB**.
  - ZRAM compressed with ultra-lightweight `lzo-rle` capped at 32MB.
  - SQLite WAL Engine operates with `cache_size = -4000` (4MB memory budget), allowing smooth indexing of libraries exceeding 20,000 tracks.
  - USB read-ahead cache (`read_ahead_kb = 512`) and `swappiness = 60` guarantee jitter-free audio streaming without memory fragmentation.

### 4. Ingenic XBurst2 CPU Core Affinity (Core 1 Audio Pinning)
- Dedicated 2-Core MIPS workload distribution:
  - **Core 0:** Handles Ethernet, Wi-Fi 2.4/5GHz, HTTP server, and background management tasks.
  - **Core 1:** Exclusively prioritized for `mq_player` and MPD with `SCHED_RR` Priority 50 and `ionice` Class 2 (Best-Effort).
  - Eliminates audio sample dropouts and micro-jitter during 192kHz Hi-Res and DSD playback.

### 5. Intelligent Audio Arbiter
- Dynamic, conflict-free DAC handoff between local storage playback and wireless streams:
  - When an incoming stream arrives (**Apple AirPlay**, **Spotify Connect**, or **Roon Bridge**), the arbiter automatically pauses local playback and releases the DAC to the incoming stream.
  - As soon as the wireless stream ends, the DAC is cleanly handed back to local playback.

### 6. Native Signalyst HQPlayer 5 Network Audio Adapter (`naa-sr11d`)
- High-efficiency native daemon statically compiled for Ingenic X2000 MIPS:
  - Standard Signalyst HQPlayer 5 protocol over UDP & TCP port **43210** with Avahi mDNS (`networkaudio.service`).
  - Full handshake support (16-byte challenge + 80-byte verification token), flow control via local per-socket 1MB `SO_RCVBUF` without global sysctl mutations.
  - Decoupled endpoint identity: FiiO SR11 endpoint remains discoverable and connectable in HQPlayer even when a USB DAC is not plugged in.
  - Orthogonal separation between hardware display mode (`WORK_MODE=11` driving LCD MIX icon) and audio ownership (`audio_mode=naa`), preventing vendor player ALSA contention.

### 7. Dynamic USB DAC Detection Layer & Canonical Registry (`/run/fiio/dac.json`)
- Single Source of Truth at `/run/fiio/dac.json` (fallback `/dev/shm/fiio/dac.json`):
  - Dynamic inspection of USB sysfs and ALSA for `idVendor`, `idProduct`, `manufacturer`, `product`, `serial`, `devpath`.
  - Stable identity resolution: `VID:PID:serial` > `VID:PID:devpath` > `ALSA card ID` > `ALSA long name`.
  - Symbolic ALSA addressing: `hw:CARD=<ALSA_ID>,DEV=0` (e.g. `hw:CARD=GUSTARD,DEV=0`), eliminating card index instability across reboots.
  - Unified integration across Web UI (`GET /cgi-bin/api.cgi?action=get_dac`), Signal Path Inspector (`<DAC_NAME> — Standby`), and front LCD display.

### 8. Dynamic Multi-Card ALSA Probing (Zero Hardcoding)
- Zero hardcoded card strings, rates, or fake DSD:
  - Real-time kernel probing via `SNDRV_PCM_IOCTL_HW_REFINE` on `/dev/snd/pcmC*D0p`.
  - When no USB DAC is connected: Truthfully advertises the built-in S/PDIF output (Optical/Coaxial, Card 0 `sr11`) with real hardware rates (44.1k..768kHz 32-bit PCM, no fake DSD), ensuring HQPlayer's Output Device dropdown is always populated.
  - When a USB DAC is connected: Hotplug dynamic rescan parses actual rates and DSD formats (up to DSD512) directly from `stream0`.

---

## INSTALLATION & DEPLOYMENT (USB 1-FILE ONLY FOR END-USERS)

> **Important:** Do **not** upgrade firmware via Web UI. End-users must update via a **single USB stick** (`SR11_update_v700.zip`) for safe bootloader checksum validation.

1. Download **`SR11_update_v700.zip`** (MD5 `2bf98712e99ae2613583a0ce470d8417`) from [`Fiio-SR11-HeadFI` Releases](https://github.com/letulong/Fiio-SR11-HeadFI/releases).
2. Format a USB stick as **FAT32** or **exFAT** and copy **`SR11_update_v700.zip`** directly to the **root directory** (do **not** unzip).
3. With SR11 powered on, plug the USB stick into the rear **USB-A** port, confirm **Yes** on the front screen, and wait ~2 minutes for reboot into **V700**.
4. Open **`http://sr11.local`** (or the IP shown on the LCD). Full Head-Fi guide & troubleshooting: [HEADFI_V700_GUIDE.md](HEADFI_V700_GUIDE.md).

---

## REBUILDING FROM SOURCE

To rebuild the V700 OTA package and verify external anchors from source (requires stock `SR11_update_*.zip` next to the repo):
```bash
python3 build_v700_ota.py --base-zip ../SR11_update_20250613_v630.zip --version 700
python3 tools/verify_ota_zip.py FiiO_SR11_ZenStream_V700_Custom_OTA.zip
```

To run the automated verification test suite:
```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
```

---

## LICENSE & CONTRIBUTORS — VIBE CODE WITH LOVE

> **Built with Vibe Code With Love:** Where human audiophile obsession meets tireless AI systems engineering. One pair of golden ears + two AI engineers pulling all-nighters inside a MIPS Linux box = turning a budget streamer into a studio-grade transport, **shared openly with the community for joint research and learning**.

- **Le Tu Long** (<longmkt1988@gmail.com>) — Creator, Chief Architect, real-hardware listener, and chief instigator of midnight DAC stress tests.
- **Antigravity (Google DeepMind Agent)** — AI Co-Engineer: MIPS embedded forensics, ELF/bootloader reverse engineering, two-way mode-sync debugging, OTA packaging, and community guides.
- **zCode (AI Engineering Assistant)** — AI Co-Developer: native C daemon optimization (`naa-sr11d`, `zs_tags`), system scripting, and automated verification test suites.
- Open source under the [MIT License](LICENSE).
