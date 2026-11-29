# FiiO SR11 Physical Hardware Reconnaissance Report

**Target Device:** FiiO SR11 Audiophile Streamer (Physical Unit)  
**Host / IP:** `sr11.local` / `192.168.50.235` (Wi-Fi) / `192.168.137.x` (Ethernet)  
**Recon Timestamp:** 2026-10-24 08:40:00 (GMT+7)  
**Audit Source:** Live SSH/Telnet execution + Rootfs ELF deep inspection  

---

## 1. System, Kernel & Hardware Architecture

### 1.1 Kernel & OS
```
Linux sr11 4.4.94 #105 SMP PREEMPT Fri Jun 13 15:51:27 CST 2025 mips GNU/Linux
```
- **Kernel Version:** 4.4.94 (SMP PREEMPT enabled)
- **Architecture (`uname -m`):** `mips`
- **Init System:** Embedded BusyBox init (`/etc/init.d/rcS` invoking `/usr/project/fiio_init.sh`). No systemd.

### 1.2 CPU & Core Topology (`/proc/cpuinfo`)
- **System Type:** `xburst2-based`
- **Machine:** `ingenic,x2000_halley5_module_base`
- **Cores:** 2 Cores (processor 0, processor 1)
- **CPU Model:** Ingenic XBurst@II.V2 V0.0 FPU V0.0
- **BogoMIPS:** 2,393.70 per core (~1.2 GHz clock)
- **Instruction Set Architecture (ISA):** `mips1 mips2 mips32r2`
- **ASEs Implemented:** `msa` (MIPS SIMD Architecture / vector processing)
- **Hardware FPU:** `FPU V0.0` present in hardware

---

## 2. ABI Fingerprint & Toolchain Specifications

Analysis of native binaries (`/bin/busybox`, `/usr/data/mq_player`, `/usr/bin/mq_ui`):

| Property | Value | Architectural Significance |
| :--- | :--- | :--- |
| **Bitness** | 32-bit (`ELF32`) | Standard 32-bit user-space |
| **Endianness** | **Little-Endian (`mipsel`)** | Byte ordering: LSB first |
| **MIPS ISA** | **MIPS32r2** | Target arch: `-march=mips32r2` |
| **Float ABI** | **`FP64A` (Hard-Float, 64-bit FP in 32-bit mode)** | Compiler flags: `-mhard-float -mfp64 -mno-odd-spreg` |
| **ELF Flags** | `0x70001405` | `EF_MIPS_NOREORDER`, `EF_MIPS_CPIC`, `EF_MIPS_ABI_O32`, `EF_MIPS_FP64`, `EF_MIPS_ARCH_32R2` |
| **Dynamic Linker** | `/lib/ld-linux-mipsn8.so.1` (`ld-2.29.so`) | Target loader for dynamic binaries |
| **C Standard Library** | **glibc 2.29** (`libc-2.29.so`) | System libc version |
| **Static Build Target** | `mipsel-linux-musl` or `mipsel-linux-gnu-gcc -static` | Preferred for standalone `naa-sr11d` daemon |

---

## 3. Audio & ALSA Subsystem

### 3.1 Audio Hardware Cards (`/proc/asound/cards`)
```
 0 [sr11           ]: sr11 - sr11
                      sr11
```
- **Internal Card 0:** On-board Ingenic audio device with 10 DMA subdevices (`DMA0` to `DMA4` playback, `DMA5` to `DMA9` capture).
- **USB Audio Out (Card 1):** When external USB DAC (e.g. Gustard X26 Pro) is plugged in, it registers as `card1` (`hw:1,0`).

### 3.2 Native DSD Support in ALSA
Inspection of `/usr/lib/libasound.so.2.0.0` reveals full native DSD format symbol availability:
- `DSD_U8`
- `DSD_U16_LE`
- `DSD_U16_BE`
- `DSD_U32_LE`
- `DSD_U32_BE`
*Conclusion:* Native DSD256 (`DSD_U32_BE` or `DSD_U32_LE`) is supported directly by the device's ALSA stack. If a DAC does not advertise native DSD kernel quirks, fallback to DoP (DSD over PCM with 0x05/0xFA marker) is supported.

### 3.3 ALSA Idle / Lock Behavior
- When `mq_ui` is idle or killed, `/proc/asound/card0/pcm*p/sub0/status` reports `closed`.
- `mq_ui` does not lock ALSA PCM devices when not actively playing audio. ALSA is immediately released upon playback stop.

---

## 4. Socket Buffers & Memory Footprint

### 4.1 Memory Topology
- **Total System RAM:** 88,440 KB (~86 MB usable kernel/userspace split from 64MB DRAM).
- **Available RAM:** ~58,000 KB (~58 MB free in idle state).
- **Runtime IPC & Shared Memory:** `/dev/shm` is mounted with `mode=777` tmpfs. Verified reliable for atomic locks and status exchange.

### 4.2 Network Socket Tuning (`/proc/sys/net/...`)
```
/proc/sys/net/core/rmem_max: 8388608 (8MB)
/proc/sys/net/core/wmem_max: 8388608 (8MB)
/proc/sys/net/ipv4/tcp_rmem: 4096 87380 690880
```
- Note: BusyBox on SR11 does not have the `sysctl` command binary; socket parameters are read/written directly via `/proc/sys/`.
- Baseline audiophile socket buffers are initialized to 8MB by `fiio-system-tune.sh`.
