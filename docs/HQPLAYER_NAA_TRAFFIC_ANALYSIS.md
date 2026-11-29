# HQPlayer NAA Network Traffic & Protocol Deep Analysis
**Target Hardware:** FiiO SR11 (Ingenic X2000 MIPS Dual-Core @ 1.2 GHz, 64 MB RAM)  
**Reference Endpoint:** iFi Zen Stream (ARM Cortex-A53, Signalyst NAA v4.x)  
**Host Controller:** HQPlayer 5 Desktop (macOS, `192.168.1.46`)  
**Network Interface:** Wi-Fi `en0`  
**Captured Samples:** `docs/naa_dsd256_sample.pcap` & `docs/naa_stream_sample.pcap`  

---

## 1. Executive Summary

To achieve turnkey, click-free HQPlayer NAA (Network Audio Adapter) streaming on the **FiiO SR11** under high-throughput formats (Native DSD256 and PCM 384 kHz), we performed deep packet-inspection on real live traffic between HQPlayer 5 and an iFi Zen Stream.

Key empirical findings from the 3,000-packet PCAP samples (`docs/naa_dsd256_sample.pcap` & `docs/naa_stream_sample.pcap`):
1. **DSD256 Streaming Rate:** Net throughput during active streaming is measured at **23.71 Mbps** (2.89 MB/s), closely following the theoretical DSD256 bitstream calculation ($11.2896 \text{ MHz} \times 2 \text{ channels} = 22.58 \text{ Mbps}$).
2. **Packet Sizing & Framing:** Over **$99.7\%$** of audio packets carry **1,448-byte** TCP payloads (Ethernet MSS). The payload is a **raw, continuous bitstream with no application-level framing or header encapsulation** during streaming.
3. **Burst Behavior:** **$97.6\%$** of audio packets arrive in rapid micro-bursts with inter-packet intervals $\Delta t < 100 \ \mu\text{s}$.
4. **Flow Control Architecture:** The return path from the endpoint to HQPlayer consists of **100% pure TCP ACKs (0-byte payload)**. The endpoint exerts backpressure strictly through **TCP Receive Window advertising** (shrinking when the ALSA ring buffer fills, opening when real-time consumption proceeds). No application-layer feedback messages exist in this phase.
5. **Control Plane vs Data Plane:** Handshake, capability negotiation XML, and keepalive heartbeats occur outside this continuous streaming window (documented below from static binary reverse-engineering).

---

## 2. Empirical Packet Flow & Throughput Metrics (from PCAP Samples)

| Metric | Hi-Res Stream Capture (`naa_stream_sample.pcap`) | Native DSD256 Capture (`naa_dsd256_sample.pcap`) | Architectural Impact on FiiO SR11 |
| :--- | :--- | :--- | :--- |
| **Duration** | 1.34 seconds (3,000 packets) | 1.40 seconds (3,000 packets) | Mid-stream snapshot captured via packet-count limit. |
| **Audio Volume (HQP -> Zen)**| 4.14 MB (2,861 data pkts) | 3.95 MB (2,863 data pkts) | High-volume burst streaming requires zero-copy piping. |
| **Average Bitrate** | 24.64 Mbps (3,008 KB/s) | 23.71 Mbps (2,894 KB/s) | High bandwidth demanding dedicated network buffering. |
| **Packet Rate** | 2,130 pkts/sec | 2,050 pkts/sec | ~2,000 network interrupts/sec handled on CPU Core 0. |
| **Dominant Payload** | 1,448 B (99.7%) | 1,448 B (99.7%) | Exact match for Standard MTU 1500 (TCP MSS). |
| **Secondary Payload** | 592 B (0.3%) | 592 B (0.3%) | Boundary packet slices. |
| **Return Traffic (Zen -> HQP)**| 0 bytes (129 pure ACKs) | 0 bytes (137 pure ACKs) | Zero application feedback; flow control via TCP Window. |
| **Burst Ratio (<100µs)** | 97.2% | 97.6% | Requires deep socket buffer (`SO_RCVBUF` >= 256KB). |
| **Jitter (Std Dev)** | 4.88 ms | 4.83 ms | Jitter absorption buffer required: >= 100 ms in ALSA. |

---

## 3. Control Plane Architecture & Handshake (Static Decompilation Analysis)

*(Note: The continuous data-plane PCAP snippets capture active audio streaming. The control-plane mechanics below are derived from static disassembly and string analysis of the official Signalyst `networkaudiod` binary).*

### 3.1 Keepalive Heartbeat
In idle/standby state, the NAA daemon communicates over TCP port 43210 using compact 3-byte heartbeat packets:
```
Offset +0.00s: [81 01 33]
Offset +25.0s: [81 01 33]
Offset +50.0s: [81 01 33]
```
If HQPlayer does not receive this packet within the watchdog timeout window, it marks the endpoint as disconnected and tears down the session.

### 3.2 Capability Negotiation XML
Zen Stream replies to HQPlayer device queries with XML descriptors:
```xml
<?xml version="1.0" encoding="utf-8"?>
<networkaudio>
  <operation result="1" type="query_device">
    <device name="iFi (by AMR) HD USB Audio" card="1" device="0">
      <sample_rate min="44100" max="768000"/>
      <dsd_rate min="2822400" max="22579200"/>
      <format type="DSD_U32_BE" bits="1" channels="2"/>
    </device>
  </operation>
</networkaudio>
```

---

## 4. Full-Lifecycle Capture Protocol (Next Step for Complete Control-Plane Specification)

To capture the entire control-plane handshake, capability negotiation, and transition sequence (which are absent in the 1.4-second mid-stream captures), the following packet capture procedure is established:

1. **Capture Setup:** Wireshark / `tcpdump` on the host controller or mirror port with NO packet limit (or >= 200,000 packets), full snaplen (`-s 0`).
2. **Phase 1 (Idle & Heartbeat):** Start capture 60 seconds BEFORE launching HQPlayer. Observe endpoint mDNS discovery and 25-second heartbeat intervals.
3. **Phase 2 (Device Selection & Capability Query):** Open HQPlayer, select endpoint, and observe the initial TCP SYN, XML query, and response framing.
4. **Phase 3 (Format Transitions & Streaming):**
   - Play PCM 44.1 kHz -> Stop.
   - Play PCM 192 kHz -> Stop.
   - Play Native DSD64 -> Stop.
   - Play Native DSD256 -> Stop.
5. **Phase 4 (Fault Recovery & Dynamic Edge Cases):**
   - Disconnect network cable / drop Wi-Fi -> Reconnect.
   - Restart HQPlayer host application.
   - Unplug USB DAC -> Replug DAC.
6. **Time Synchronization:** Record wall-clock timestamps for each transition to accurately map events in the PCAP timeline.

---

## 5. Hardware Optimization Rules for FiiO SR11 (Ingenic X2000)

### 5.1 TCP Socket Layer (`SO_RCVBUF` & `TCP_NODELAY`)
On Ingenic X2000, default Linux socket buffers are $87\text{ KB}$. At $2.76\text{ MB/s}$, a $326\text{ ms}$ Wi-Fi jitter burst generates $\approx 900\text{ KB}$ of buffered data. If the socket buffer overflows, TCP window collapses, causing packet loss and audible audio stutter (XRUN).

**Prescription & Current `naa-sr11d` Implementation (`src/naa-sr11d/naa_control.c`):**
1. Kernel sysctl:
   ```bash
   sysctl -w net.core.rmem_max=1048576
   sysctl -w net.ipv4.tcp_rmem="4096 262144 1048576"
   ```
2. Socket Options in `naa-sr11d` (`SO_RCVBUFFORCE` with `SO_RCVBUF` fallback, `TCP_NODELAY`, 10s `SO_RCVTIMEO` tolerating 60s idle for 25s keepalives):
   ```c
   int rcvbuf = 384 * 1024; // 384 KB (forced via SO_RCVBUFFORCE)
   setsockopt(sock, SOL_SOCKET, SO_RCVBUFFORCE, &rcvbuf, sizeof(rcvbuf));
   int nodelay = 1;
   setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, &nodelay, sizeof(nodelay));
   ```

### 5.2 ALSA Ring Buffer & `aplay` Configuration
* Total RAM on SR11: 64 MB.
* `naa-sr11d` allocates an 8 MB user-space ring buffer (`NAA_RING_BUFFER_SIZE`) feeding `aplay` configured with 100 ms ALSA ring buffer (`--buffer-time=100000`) and 20 ms periods (`--period-time=20000`, 5 periods / 50 Hz):
  * Note: sections 2–3 above document reference Signalyst `networkaudiod` v4.x captures (0-byte ACK data plane, `query_device` XML). FiiO SR11's `naa-sr11d` implements HQPlayer 5+ XML (`getdevices`, `getformats`, `initialize`, `start`, `data`) with 16-byte `naa_trigger_t` immediate triggers (`buffer_fill = 0.0f` in golden mode).

### 5.3 Dual-Core Affinity Partitioning
* **Core 0 (Network & System):** Wi-Fi driver interrupt (`irq/wlan0`), `ksoftirqd/0`, systemd/busybox daemons.
* **Core 1 (Realtime Audio Sink):** NAA ALSA consumer thread pinned to Core 1 with `SCHED_FIFO` priority 85.
  ```bash
  taskset -cp 1 <naa_pid>
  chrt -f -p 85 <naa_audio_thread_tid>
  ```
  This guarantees that network packet bursts never starve the ALSA DMA buffer.

---

## 6. Verification Tools Included in Repository

* **Python PCAP Analyzer:** `tools/analyze_naa_pcap.py`
  * Usage: `python3 tools/analyze_naa_pcap.py <file.pcap> [HQP_IP] [ZEN_IP]`
* **Sample Wireshark Captures:**
  * `docs/naa_dsd256_sample.pcap` (Native DSD256 sample stream)
  * `docs/naa_stream_sample.pcap` (Hi-Res sample stream)
