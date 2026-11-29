# COMPREHENSIVE OPERATING GUIDE (WALKTHROUGH)
## FiiO SR11 ZenStream Edition - Custom Firmware V700 (Nov 2026)

<p align="center">
  <a href="WALKTHROUGH.md"> Tiếng Việt</a> •
  <a href="WALKTHROUGH_EN.md"><b> English</b></a> •
  <a href="WALKTHROUGH_ZH.md"> 简体中文</a>
</p>


### V700 STATUS (Nov 2026) — QUICK REFERENCE

- **Build:** V700 (2026-11-29, `build_v700_ota.py`, stock v630 base, `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` MD5 `33aefc8cbe17c1a05d9176d72f84b45d`, SHA-256 `5ec4a2663970a2c7412a2533b2d457d080a1e2d54088286662822bdafc09d7b4`). Golden NAA daemon: `tools/naa-sr11d-golden`, md5 `2e964d649531adfef7541ef2c431c182`.
- **Digital Transport Architecture & Local USB Playback:** FiiO SR11 operates strictly as a **bit-perfect Digital Transport** to your external DAC (one active output: USB Audio / Coaxial / Optical). Fast Native USB Player (`fiio-local-player.sh` using `ffmpeg` + `aplay -B 80000` `pcm_s32le`, atomic `.cmd.lock` + generation guard preventing track-switch collisions, ~140ms ALSA DAC open, pause/resume/next/prev/seek, embedded `ffmpeg` artwork cached in `/tmp/covers`), symlink-safe `song.db` (prevents `FIIO` boot logo hang when USB storage is unplugged) + BusyBox `blkid` exFAT auto-mount retry, plus lazy-loaded Web UI tabs & POSIX `get_param()` CGI dispatch · NAA (HQPlayer) · Roon Ready (`FiiO SR11`) · AirPlay 2 (`shairport-sync 4.3.4`, single endpoint **"FIIO SR11 AirPlay"** on port `5050` via `libnoavahi.so` `NAN2008+FP64A`) · Bluetooth 5.0 Sink (stream arbitration) · Freeze-Free DLNA/UPnP (`libdlnafix.so` + `/usr/data/bin/dlna_proxy` blocking BubbleUPnP `SetNextAVTransportURI` / paused `SetAVTransportURI` deadlocks with auto-recovery) · Bundled Squeezelite (`2.0.0-1613` MIPS32r2 static).
- **Two-Way Parallel Mode Sync:** Physical rotary knob / IR remote switches sync seamlessly with the Web UI & engine daemons. See [HEADFI_V700_GUIDE.md](HEADFI_V700_GUIDE.md) for end-user custom upgrade instructions.
- **Native DSD:** HQPlayer Direct SDM plays via `DSD_U32_BE` (ALSA word rate = DSD rate / 32); DoP keeps the PCM path. Devices without DSD capability get a clear refusal instead of a lying start OK.
- **Security:** telnet/FTP OFF by default (enable via the `enable_debug` flag file). Web API remains no-auth by design on a trusted LAN.
- **Diagnostics:** after a mode switch the UI polls engine truth for up to 8s and reports a clear error if the engine failed; `naa-status.json` carries an `output_device` field showing the real ALSA route.

---

### PART 1: HARDWARE OVERVIEW & REAR PORTS

The **FiiO SR11** is equipped with high-grade audiophile connectivity:
1. **USB-A Port (USB Audio Out):** Dedicated for connecting external DACs over USB Audio Class 2.0. Supports up to PCM 384kHz/32-bit and DSD256 Native/DoP.
2. **Coaxial S/PDIF Port (Gold-plated RCA):** Direct digital audio out from the Ingenic I2S controller. Supports up to PCM 192kHz/24-bit and DSD64 DoP.
3. **Optical Toslink Port:** Digital optical output with complete galvanic isolation to prevent ground loop noise.
4. **USB-C Port (Power In):** 5V/2A power input (a low-noise 5V Linear Power Supply is recommended for maximum audio clarity).
5. **Gigabit Ethernet Port (RJ45):** Ultra-stable wired network connection with high RF interference immunity.
6. **Matrix LCD Display & Rotary Knob:** Real-time hardware telemetry display and digital volume / menu navigation.

---

### PART 2: V700 FIRMWARE UPGRADE PROCEDURE (USB 1-FILE ONLY — SAFEST METHOD)

> [!] **IMPORTANT:** Do **not** upgrade firmware through the Web UI. Always use the **1-file USB stick method** so FiiO's bootloader verifies every MD5 chunk automatically before flashing.

1. Download **`SR11_update_v700.zip`** (or rename `FiiO_SR11_ZenStream_V700_Custom_OTA.zip` to `SR11_update_v700.zip`).
2. Format a USB flash drive as **FAT32** or **exFAT** and copy the single `.zip` file (**do NOT unzip**) to the **root directory** of the USB stick.
3. With your FiiO SR11 powered on, plug the USB stick into the rear **USB-A** port.
4. When the front screen prompts for the `v700` firmware update, turn/press the rotary knob to confirm **Yes**.
5. Wait ~**2 minutes** while the device flashes and reboots automatically into ZenStream V700 *(never unplug power or USB mid-flash)*.
6. Unplug the USB stick and open **`http://sr11.local`** (or the IP displayed on the LCD).
   - **Rollback to stock:** Copy any official FiiO stock zip (`SR11_update_v630.zip` / `v640`) to a USB root and repeat the same steps.

---

### PART 3: AUDIO OUTPUT CONFIGURATION VIA WEB UI

Once the device reboots into ZenStream V700, access the Web UI:

#### 1. Using an External USB DAC (FiiO, iFi, Topping, Chord, SMSL, Denafrips, etc.)
1. Plug your DAC into the rear USB-A port.
2. In the Web UI, open **Audio Output Settings**:
   - Output Device: `USB Audio DAC`.
   - DSD Mode: Choose `DoP (DSD-over-PCM)` or `Native DSD`.
   - Volume Mode: Select `Bit-Perfect Passthrough (100% Unity Gain)`.
3. The front matrix LCD will immediately display:
   `[USB]  PCM 192k  BP` or `[USB]  DSD128  BP`.

#### 2. Using Coaxial (RCA) or Optical (Toslink) Outputs
1. Connect a 75-Ohm digital Coaxial RCA cable or Optical Toslink cable to your DAC / integrated amplifier.
2. In the Web UI, select:
   - `Coaxial RCA (S/PDIF)` or `Optical Toslink`.
3. The front matrix LCD immediately reflects:
   `[COAX]  PCM 192k  BP` or `[OPT]  PCM 96k  BP`.

---

### PART 4: STREAMING HUB & HARDWARE WORK MODES

FiiO SR11 ZenStream supports the complete streaming ecosystem:
1. **Apple AirPlay:** Stream from iOS or macOS directly to `FiiO SR11`. Uncompressed ALAC 44.1kHz/16-bit audio is processed bit-perfect with live vinyl turntable animation and analog VU meters.
2. **Spotify Connect:** Select `FiiO SR11` inside the Spotify app on any phone, tablet, or desktop.
3. **Roon Bridge:** FiiO SR11 appears seamlessly as a Roon Ready endpoint with zero jitter.
4. **Bluetooth 5.0 Hi-Res:** Connect wirelessly from your smartphone supporting AAC / SBC / aptX.
5. **Local USB Media Library & Playback:** Plug in any USB flash drive or external HDD containing audio files (`.flac`, `.wav`, `.mp3`, `.m4a`, `.ape`, `.dsf`, `.dff`). The embedded SQLite WAL engine indexes albums, artists, and folders, and `fiio-local-player.sh` (`ffmpeg` + `aplay` `pcm_s32le`) plays tracks/albums/folders directly with pause/resume/next/prev/seek and embedded cover art cached in `/tmp/covers`.

> [!TIP]
> **Intelligent Audio Arbiter:**
> You never need to manually pause playback when switching sources. If you are playing local tracks from USB and stream an AirPlay song from your iPhone, the system automatically pauses local playback, grants DAC access to AirPlay, and seamlessly restores local playback when the stream concludes!

---

### PART 5: ADVANCED AUDIOPHILE FEATURES (ROADMAP P1-P3)

#### 1. Pure Audio Blackout Mode (EMI/RFI Suppression)
- **Purpose:** Minimizes high-frequency electromagnetic interference emitted by the LCD display matrix and status RGB lighting, producing an ultra-black acoustic background.
- **Usage:** In the Web UI (or navigate to `http://sr11.local`), toggle the **Pure Audio Blackout** button in the main controls.
- **Behavior:** The device automatically turns off the RGB LED (`RGB_STATUS=0`) and lowers the front LCD backlight to level 1. Turning blackout off restores your previously configured brightness level.

#### 2. RAM Preload Playback & Disk Spin-Down Engine
- **Purpose:** Preloads the active Hi-Res audio track (FLAC, DSD) into kernel shared memory (`/dev/shm`) before playback starts, and optionally spins down mechanical USB HDDs.
- **Behavior:** Dynamically allocates memory based on the platform profile (`MAX_RAM_CACHE_MB=16` for FiiO SR11) with an 8MB reserve for OS operations, eliminating rotational vibration and USB power rail noise.

#### 3. Low-Jitter I/O Elevator & Read-Ahead Tuning
- **Behavior:** Whenever USB music storage is attached, `fiio-usb-mount.sh` tunes the block device scheduler to `deadline`/`noop` with `read_ahead_kb = 512`, preventing I/O queue stalls during high-bitrate streaming.

---

### PART 6: HQPLAYER NAA EXCLUSIVE STREAMING & GUSTARD X26 PRO

1. **Activating HQPlayer NAA Mode:**
   - On the Web UI (`http://sr11.local`), select **HQPlayer NAA (Signalyst)**.
   - The system launches native daemon `naa-sr11d` on UDP & TCP port 43210, applies 8MB audiophile baseline buffers, and grants exclusive ALSA ownership.
   - *Decoupled Display (WORK_MODE 11) & Audio Ownership*: The front LCD renders the source line via a per-character font in `mq_ui` (binary-proven: 'N'/'A' font cases at `0x419e58`/`0x41a2c8`); with `tools/lcd_naa_patch.py` applied, `WORK_MODE=11` displays **NAA** instead of MIX (live: `tools/lcd_naa_deploy.py`), while audio is strictly governed by `audio_mode=naa`. A transparent shim `/usr/data/bin/mq_player_shim` over `/usr/bin/mq_player` prevents the vendor player from contesting ALSA.
2. **Decoupled NAA Endpoint (Independent from DAC Presence):**
   - **Even when no USB DAC is connected**: HQPlayer discovers and connects to **FiiO SR11** over UDP and TCP 43210.
   - Commands `getdevices` and `getformats` return empty XML replies per Signalyst protocol; device telemetry states: `NAA Ready — No DAC`.
   - The system never falls back to Local USB simply because the DAC is unplugged.
3. **Dynamic DAC Capability Probing & Hotplug:**
   - When Gustard X26 Pro (or any USB Audio Class 2 DAC) is attached: `naa-sr11d` dynamically inspects `/proc/asound/cards` and `/proc/asound/cardX/stream0` without restarting the unit or daemon.
   - HQPlayer immediately discovers the output device: `hw:CARD=GUSTARD,DEV=0` with authentic PCM (44.1k..768kHz) and DSD (DSD64..DSD512) capability descriptors.
4. **Bit-Perfect Playback:**
   - Audio Pipeline: `Roon / Qobuz -> HQPlayer 5 -> FiiO SR11 (naa-sr11d) -> Gustard X26 Pro DAC`.
   - Supports Bit-Perfect PCM up to 384kHz/32-bit and DSD256/DSD512.
   - Operates with per-socket `SO_RCVBUF=1MB` and `TCP_QUICKACK`, guaranteeing zero dropped bytes and zero xruns.

---

### PART 7: ENABLING / DISABLING DEBUG SERVICES (TELNET & FTP)

For enhanced audiophile security and network hygiene, shell debugging services (`telnetd` on port 23 without password and `ftpd` on port 21) are **DISABLED BY DEFAULT** in official production releases:

1. **Enable Debug Mode:**
   - Create an empty flag file `/usr/data/fiio/enable_debug`:
     ```sh
     touch /usr/data/fiio/enable_debug
     ```
   - Reboot the unit: `reboot`. Both Telnet and FTP services will become available.
2. **Disable Debug Mode:**
   - Remove the flag file:
     ```sh
     rm -f /usr/data/fiio/enable_debug
     ```
   - Reboot the unit: `reboot`. Ports 21 and 23 will be completely closed.

---

### PART 8: TROUBLESHOOTING

1. **No sound from External USB DAC:**
   - Verify your DAC is powered on and set to USB input.
   - Inspect the **Signal Path Inspector** in the Web UI: verify if ALSA indicates `PURPLE STAR • LOSSLESS BIT-PERFECT VERIFIED`.
2. **Front LCD screen not updating:**
   - Trigger a resync from terminal: `fiio-sr11-display.sh sync`.
3. **HQPlayer Does Not Discover FiiO SR11:**
   - Ensure the PC running HQPlayer and the FiiO SR11 are on the **exact same subnet / local network**.
   - Confirm mode 8 is active via the Web UI (`http://sr11.local`).
4. **Emergency Auto-Hotspot Recovery (When changing Wi-Fi networks):**
   - If the SR11 cannot find its saved Wi-Fi network within 20 seconds, it automatically creates an emergency setup hotspot:
     - **SSID:** `FiiO-SR11-Setup`
     - **Display:** Shows `SETUP / 10.0.0.10`
     - Connect your phone/PC to `FiiO-SR11-Setup`, browse to `http://10.0.0.10`, select your home Wi-Fi network, and enter your password.
5. **Factory Reset Configuration:**
   - Open `/cgi-bin/api.cgi?action=restore_config` or click **Restore Default Settings** in the Settings tab.

---

### PART 9: DYNAMIC USB DAC DETECTION & CANONICAL REGISTRY (/run/fiio/dac.json)

The FiiO SR11 features a fully dynamic USB DAC detection layer, independent from numeric ALSA card indices (previously hardcoded `hw:1,0`). The system maintains a single canonical DAC registry shared across the Web UI, Signal Path Inspector, HQPlayer NAA daemon (`naa-sr11d`), front LCD scripts, and ALSA routing:

1. **Canonical Registry Location:**
   - `/run/fiio/dac.json` (falls back to `/dev/shm/fiio/dac.json` or `/tmp/fiio/dac.json` if `/run` is unavailable).
   - Atomic writes via temporary file rename performed by `fiio-dac-detect.sh`.

2. **Dynamic Discovery & Stable Identity:**
   - Dynamically inspects `/proc/asound/cards`, `/proc/asound/card*/id`, `/proc/asound/card*/stream0`, and sysfs `/sys/class/sound/card*/device/` for `idVendor`, `idProduct`, `manufacturer`, `product`, `serial`, `devpath`.
   - Stable identity resolution order: `VID:PID:serial` > `VID:PID:devpath` > `ALSA card ID` > `ALSA long name`.
   - Symbolic ALSA addressing: `hw:CARD=<ALSA_ID>,DEV=0` (e.g. `hw:CARD=GUSTARD,DEV=0`), decoupling the audio pipeline from unstable numeric indices (`0`, `1`...).
   - Clean, truthful display name normalization (e.g. `GUSTARD X26 Pro`, `Topping D90 III`, `XMOS USB Audio 2.0`), strictly avoiding duplicate naming (never "GUSTARD GUSTARD X26 Pro").
   - When no DAC is connected: Registry returns `present: false`, `display_name: "No USB DAC"`.

3. **Schema Reference:**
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

4. **Subsystem Integration:**
   - **HQPlayer NAA Daemon (`naa-sr11d`)**: Ingests canonical registry. When no DAC is attached, responds with empty XML responses without failing or dropping connection; when a DAC is plugged in, hotplugs truthful sample rates dynamically probed from `stream0`.
   - **Signal Path Inspector (`api.cgi?action=signal_path`)**: In standby/idle state, accurately reports `<DAC_NAME> — Standby` (e.g. `GUSTARD X26 Pro — Standby` or `No USB DAC — Standby`).
   - **Web API Endpoints**:
     - `GET /cgi-bin/api.cgi?action=get_dac` (or `action=dac_info`): Exposes normalized DAC registry.
     - `GET /cgi-bin/api.cgi?action=status`: Integrates `dac` and `active_dac` fields.
   - **Front LCD (`fiio-sr11-display.py`)**: Obtains `card_index` dynamically from the registry for bit-perfect `hw_params` monitoring.

---

### PART 10: DYNAMIC MULTI-CARD ALSA PROBING & HQPLAYER OUTPUT (ZERO HARDCODING)

To ensure the FiiO SR11 is always discoverable and selectable in HQPlayer 5 Desktop Output Device settings with zero hardcoding:
1. **Dynamic ALSA Hardware Probing via `SNDRV_PCM_IOCTL_HW_REFINE`:**
   - The native daemon `naa-sr11d` dynamically enumerates all sound cards in `/proc/asound/cards`.
   - When no external USB DAC is connected (or an external USB storage drive is connected), the onboard S/PDIF output (Card 0 `sr11`) is dynamically probed: the Linux kernel reports exact supported rates from 44.1kHz to 768kHz at 32-bit PCM.
   - Absolutely zero hardcoded names, rates, or fake DSD.
2. **Signalyst getdevices Multi-Tag Output:**
   - Emits both `<output id="..." description="..."/><device id="..." description="..."/>` tags for each enumerated sound card.
   - HQPlayer automatically populates the Output Device dropdown (`comboBoxDevice`) without leaving it empty.
3. **Hotplug Dynamic Rescan:**
   - When an external USB DAC (e.g. Gustard X26 Pro, Topping) is connected, device lists and capabilities are dynamically updated on subsequent `getdevices` calls without restarting the FiiO SR11.

