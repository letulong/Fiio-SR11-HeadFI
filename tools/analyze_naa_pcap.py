#!/usr/bin/env python3
"""
tools/analyze_naa_pcap.py
Comprehensive Signalyst NAA (Network Audio Adapter) Protocol & Traffic Analyzer.
Optimized streaming parser for large captures (hundreds of MBs).
"""

import sys
import os
import struct
import math
from collections import Counter

def printable_preview(data, max_len=80):
    """Return printable string representation of binary data."""
    text = "".join(chr(b) if 32 <= b < 127 else "." for b in data[:max_len])
    hex_str = " ".join(f"{b:02x}" for b in data[:min(16, len(data))])
    return f"HEX: [{hex_str}] | ASCII: [{text}]"

def analyze_naa_pcap(filepath, hqp_ip=None, zen_ip=None):
    print(f"\n========================================================")
    print(f"   SIGNALSYST NAA TRAFFIC & PROTOCOL DEEP ANALYZER      ")
    print(f"========================================================")
    print(f"Source PCAP: {filepath}")

    if not os.path.exists(filepath):
        print(f"[ERROR] File does not exist: {filepath}")
        return

    file_size_mb = os.path.getsize(filepath) / (1024 * 1024)
    print(f"File Size  : {file_size_mb:.2f} MB")

    with open(filepath, "rb") as f:
        global_header = f.read(24)
        if len(global_header) < 24:
            raise ValueError("File too short to be a valid pcap")

        magic = struct.unpack("<I", global_header[:4])[0]
        if magic == 0xa1b2c3d4:
            endian = "<"
            nanosec = False
        elif magic == 0xd4c3b2a1:
            endian = ">"
            nanosec = False
        elif magic == 0xa1b23c4d:
            endian = "<"
            nanosec = True
        elif magic == 0x4d3cb2a1:
            endian = ">"
            nanosec = True
        else:
            raise ValueError(f"Unknown pcap magic number: {hex(magic)}")

        link_type = struct.unpack(endian + "I", global_header[20:24])[0]

        total_tcp_pkts = 0
        first_ts = None
        last_ts = None

        # Traffic aggregates
        fwd_pkts = 0
        fwd_payload_pkts = 0
        fwd_bytes = 0
        fwd_sizes = Counter()

        rev_pkts = 0
        rev_payload_pkts = 0
        rev_bytes = 0
        rev_sizes = Counter()

        first_fwd_samples = []
        first_rev_samples = []
        magic_prefixes = Counter()

        # Delta time tracking for audio stream (HQPlayer -> NAA)
        last_fwd_payload_ts = None
        delta_times = []
        dt_count = 0
        dt_sum = 0.0
        dt_sq_sum = 0.0
        dt_min = float("inf")
        dt_max = 0.0
        burst_pkts = 0

        # TCP Flag counters
        flags_counter = Counter()

        # Detect IP auto if not provided
        detected_zen = zen_ip
        detected_hqp = hqp_ip

        while True:
            pkt_hdr = f.read(16)
            if len(pkt_hdr) < 16:
                break

            ts_sec, ts_frac, cap_len, orig_len = struct.unpack(endian + "IIII", pkt_hdr)
            pkt_data = f.read(cap_len)
            if len(pkt_data) < cap_len:
                break

            ts = ts_sec + (ts_frac / 1e9 if nanosec else ts_frac / 1e6)
            if first_ts is None:
                first_ts = ts
            last_ts = ts

            offset = 0
            if link_type == 1: # Ethernet
                offset = 14
                if len(pkt_data) < offset:
                    continue
                eth_type = struct.unpack("!H", pkt_data[12:14])[0]
                if eth_type == 0x8100:
                    offset += 4
                    eth_type = struct.unpack("!H", pkt_data[16:18])[0]
                if eth_type != 0x0800:
                    continue
            elif link_type == 113: # Linux cooked
                offset = 16
                eth_type = struct.unpack("!H", pkt_data[14:16])[0]
                if eth_type != 0x0800:
                    continue
            elif link_type == 12: # Raw IPv4
                offset = 0
            else:
                continue

            if len(pkt_data) < offset + 20:
                continue

            ver_ihl = pkt_data[offset]
            ihl = (ver_ihl & 0x0F) * 4
            protocol = pkt_data[offset + 9]
            if protocol != 6: # TCP
                continue

            src_ip = ".".join(str(b) for b in pkt_data[offset + 12:offset + 16])
            dst_ip = ".".join(str(b) for b in pkt_data[offset + 16:offset + 20])

            tcp_offset = offset + ihl
            if len(pkt_data) < tcp_offset + 20:
                continue

            src_port, dst_port, seq, ack, offset_res, flags, window = struct.unpack(
                "!HHIIBBH", pkt_data[tcp_offset:tcp_offset + 16]
            )
            data_offset = (offset_res >> 4) * 4
            payload_len = len(pkt_data) - (tcp_offset + data_offset)

            # Detect endpoints
            if not detected_zen and (src_port == 43210 or dst_port == 43210):
                if src_port == 43210:
                    detected_zen = src_ip
                    detected_hqp = dst_ip
                else:
                    detected_zen = dst_ip
                    detected_hqp = src_ip

            total_tcp_pkts += 1
            flags_counter[flags] += 1

            is_fwd = (src_ip == detected_hqp) if detected_hqp else (dst_port == 43210)
            is_rev = (src_ip == detected_zen) if detected_zen else (src_port == 43210)

            if is_fwd:
                fwd_pkts += 1
                if payload_len > 0:
                    fwd_payload_pkts += 1
                    fwd_bytes += payload_len
                    fwd_sizes[payload_len] += 1

                    payload_sample = pkt_data[tcp_offset + data_offset : tcp_offset + data_offset + min(payload_len, 256)]
                    if len(first_fwd_samples) < 15:
                        first_fwd_samples.append((ts, payload_len, payload_sample))

                    if payload_len >= 4:
                        magic_prefixes[payload_sample[:4]] += 1

                    if last_fwd_payload_ts is not None:
                        dt = (ts - last_fwd_payload_ts) * 1000.0 # ms
                        dt_count += 1
                        dt_sum += dt
                        dt_sq_sum += dt * dt
                        if dt < dt_min: dt_min = dt
                        if dt > dt_max: dt_max = dt
                        if dt < 0.1: # burst within 100us
                            burst_pkts += 1
                        if len(delta_times) < 20000:
                            delta_times.append(dt)
                    last_fwd_payload_ts = ts
            elif is_rev:
                rev_pkts += 1
                if payload_len > 0:
                    rev_payload_pkts += 1
                    rev_bytes += payload_len
                    rev_sizes[payload_len] += 1

                    payload_sample = pkt_data[tcp_offset + data_offset : tcp_offset + data_offset + min(payload_len, 256)]
                    if len(first_rev_samples) < 15:
                        first_rev_samples.append((ts, payload_len, payload_sample))

    duration = (last_ts - first_ts) if (last_ts and first_ts) else 0

    print(f"Total TCP Packets   : {total_tcp_pkts:,}")
    print(f"Active Duration     : {duration:.2f} seconds ({duration/60.0:.1f} minutes)")
    print(f"\n--- ENDPOINTS ---")
    print(f"  HQPlayer (Source) : {detected_hqp}")
    print(f"  NAA DAC (ZenStream): {detected_zen} (Port 43210)")

    print(f"\n--- BANDWIDTH & BITRATE ---")
    fwd_mb = fwd_bytes / (1024 * 1024)
    fwd_rate_mbps = (fwd_bytes * 8) / (duration * 1e6) if duration > 0 else 0
    fwd_rate_kbps = (fwd_bytes / 1024) / duration if duration > 0 else 0
    print(f"  Audio Stream (HQP -> ZenStream):")
    print(f"    - Total Volume    : {fwd_mb:.2f} MB ({fwd_bytes:,} bytes)")
    print(f"    - Packet Count    : {fwd_pkts:,} packets ({fwd_payload_pkts:,} data packets)")
    print(f"    - Stream Bitrate  : {fwd_rate_mbps:.3f} Mbps ({fwd_rate_kbps:.1f} KB/s)")

    # Deduce Audio Format from Bitrate
    print(f"\n--- DEDUCED AUDIO FORMAT & SPEED ---")
    # Standard Bitrates for 2-channel stereo:
    # 44.1k 16b  = 1.41 Mbps
    # 96k 24b    = 4.6 Mbps
    # 192k 24b   = 9.2 Mbps
    # 384k 32b   = 24.5 Mbps
    # 768k 32b   = 49.1 Mbps
    # DSD64      = 5.64 Mbps
    # DSD128     = 11.28 Mbps
    # DSD256     = 22.58 Mbps
    # DSD512     = 45.16 Mbps
    print(f"  Measured Net Throughput: {fwd_rate_mbps:.2f} Mbps")
    if 21.0 <= fwd_rate_mbps <= 26.5:
        print(f"  >> DETECTED FORMAT: DSD256 (11.2896 MHz) OR PCM 384kHz/32-bit <<")
        print(f"     (Raw bitstream rate: ~22.6 - 24.5 Mbps)")
    elif 10.0 <= fwd_rate_mbps <= 13.0:
        print(f"  >> DETECTED FORMAT: DSD128 (5.6448 MHz) OR PCM 192kHz/24-bit <<")
    elif 40.0 <= fwd_rate_mbps <= 52.0:
        print(f"  >> DETECTED FORMAT: DSD512 (22.5792 MHz) OR PCM 768kHz/32-bit <<")
    elif 4.0 <= fwd_rate_mbps <= 6.5:
        print(f"  >> DETECTED FORMAT: DSD64 OR PCM 96kHz/24-bit <<")
    elif 1.2 <= fwd_rate_mbps <= 2.0:
        print(f"  >> DETECTED FORMAT: Redbook PCM 44.1kHz / 16-bit <<")
    else:
        print(f"  >> DETECTED FORMAT: Custom / Resampled stream at {fwd_rate_mbps:.2f} Mbps <<")

    print(f"\n--- PACKET SIZING & CHUNK DISTRIBUTION (HQP -> ZenStream) ---")
    for sz, cnt in fwd_sizes.most_common(6):
        pct = (cnt / fwd_payload_pkts) * 100 if fwd_payload_pkts else 0
        print(f"  - Payload: {sz:5d} bytes | Count: {cnt:7,d} ({pct:5.1f}%)")

    print(f"\n--- RETURN CHANNEL (ZenStream -> HQP) ---")
    rev_kb = rev_bytes / 1024
    print(f"  - Total Volume    : {rev_kb:.2f} KB ({rev_bytes:,} bytes in {rev_pkts:,} packets)")
    for sz, cnt in rev_sizes.most_common(5):
        print(f"  - Return Payload  : {sz:5d} bytes | Count: {cnt:6,d}")

    print(f"\n--- TIMING, JITTER & BURST DYNAMICS ---")
    if dt_count > 0:
        avg_dt = dt_sum / dt_count
        variance = (dt_sq_sum / dt_count) - (avg_dt * avg_dt)
        std_dev = math.sqrt(max(0, variance))
        burst_pct = (burst_pkts / dt_count) * 100
        print(f"  - Mean Packet Interval : {avg_dt:.4f} ms")
        print(f"  - Min / Max Interval   : {dt_min:.4f} ms / {dt_max:.4f} ms")
        print(f"  - Jitter (Std Dev)     : {std_dev:.4f} ms")
        print(f"  - Burst Packets (<100us): {burst_pkts:,} ({burst_pct:.1f}% of all audio packets)")
        print(f"  - Packets per second   : {fwd_payload_pkts / duration:.1f} pkts/sec")

    print(f"\n--- PROTOCOL FRAMING & HANDSHAKE INSPECTION ---")
    print("Initial Messages (HQP -> ZenStream):")
    for idx, (ts, plen, sdata) in enumerate(first_fwd_samples):
        print(f"  [{idx+1:02d}] +{ts-first_ts:7.4f}s | {plen:4d}B | {printable_preview(sdata)}")

    print("\nInitial Responses (ZenStream -> HQP):")
    for idx, (ts, plen, sdata) in enumerate(first_rev_samples):
        print(f"  [{idx+1:02d}] +{ts-first_ts:7.4f}s | {plen:4d}B | {printable_preview(sdata)}")

    print(f"\n--- TOP 4-BYTE FRAMING PREFIXES (HQP -> ZenStream) ---")
    for pfx, cnt in magic_prefixes.most_common(5):
        hex_p = " ".join(f"{b:02x}" for b in pfx)
        ascii_p = "".join(chr(b) if 32 <= b < 127 else "." for b in pfx)
        print(f"  Prefix: [{hex_p}] ('{ascii_p}') -> Occurred {cnt:,} times")

    print(f"\n========================================================")
    print(f"   ARCHITECTURAL TUNING SPECIFICATION FOR FIIO SR11     ")
    print(f"========================================================")
    most_common_size = fwd_sizes.most_common(1)[0][0] if fwd_sizes else 1448
    print(f"1. NETWORK SOCKET LAYER:")
    print(f"   - Standard TCP Segment Payload: {most_common_size} bytes (Ethernet MTU 1500).")
    print(f"   - With {burst_pct:.1f}% burst traffic, FiiO SR11 MUST set:")
    print(f"       int rcvbuf = 256 * 1024; // 256KB SO_RCVBUF to absorb Wi-Fi burst buffers")
    print(f"       setsockopt(sock, SOL_SOCKET, SO_RCVBUF, &rcvbuf, sizeof(rcvbuf));")
    print(f"       int nodelay = 1;")
    print(f"       setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, &nodelay, sizeof(nodelay));")
    print(f"2. ALSA BUFFER & PERIOD SIZING ON INGENIC X2000:")
    print(f"   - High-throughput stream bitrate: {fwd_rate_mbps:.2f} Mbps ({fwd_rate_kbps/1024:.2f} MB/s).")
    print(f"   - On SR11 (64MB total system RAM), allocating giant ring-buffers wastes memory.")
    print(f"   - Recommended ALSA Ring-Buffer Configuration:")
    print(f"       buffer_time = 100000; // 100ms ring buffer (~300KB at {fwd_rate_mbps:.1f} Mbps)")
    print(f"       period_time = 25000;  // 25ms period (4 periods total)")
    print(f"     This gives rock-solid stability against Wi-Fi frame drops while keeping")
    print(f"     RAM footprint strictly under 512KB for audio ring-buffers.")
    print(f"3. THREAD AFFINITY & REALTIME SCHEDULER:")
    print(f"   - NAA Network Audio Thread: PIN TO CPU 1 (audio core) with SCHED_FIFO priority 85.")
    print(f"   - Wi-Fi Driver & SoftIRQ: KEEP ON CPU 0 to decouple network interrupts from DAC clock.")
    print(f"========================================================\n")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 tools/analyze_naa_pcap.py <capture.pcap> [HQP_IP] [ZEN_IP]")
        sys.exit(1)
    pcap = sys.argv[1]
    hqp = sys.argv[2] if len(sys.argv) > 2 else None
    zen = sys.argv[3] if len(sys.argv) > 3 else None
    analyze_naa_pcap(pcap, hqp, zen)
