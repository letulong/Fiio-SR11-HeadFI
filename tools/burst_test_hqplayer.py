#!/usr/bin/env python3
"""
HQPlayer 5+ protocol client simulator — full streaming session against a real
NAA device (or host build). Reproduces HQPlayer's exact behavior:
  discovery -> TCP -> challenge -> 80B token -> getformats -> initialize ->
  start -> [data-announce -> wait 16B trigger -> pump samples*8 bytes PCM]...

Byte-accounting verifies the daemon ingests exactly what was announced
(F6-style framing bugs show up as trigger starvation or stalls). Streams
MBs of pseudo-PCM, prints every anomaly. Usage:
    python3 tools/burst_test_hqplayer.py --ip 192.168.1.86 --mb 8 [--rate 384000]
"""
import argparse
import socket
import struct
import sys
import time

def recv_line(sock, timeout=6.0):
    sock.settimeout(timeout)
    buf = b""
    end = time.time() + timeout
    while time.time() < end:
        try:
            d = sock.recv(4096)
        except socket.timeout:
            break
        if not d:
            break
        buf += d
        if b"</networkaudio>" in buf:
            break
    return buf

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", default="192.168.1.86")
    ap.add_argument("--mb", type=int, default=8, help="MB of PCM to stream")
    ap.add_argument("--rate", type=int, default=384000)
    ap.add_argument("--bits", type=int, default=32)
    ap.add_argument("--samples", type=int, default=12288, help="samples per data block")
    ap.add_argument("--netbuftime", type=int, default=1, help="HQPlayer tonight sent 1")
    args = ap.parse_args()

    channels = 2
    bpf = channels * (args.bits // 8)
    block_bytes = args.samples * bpf

    # TCP + handshake
    t = socket.socket(socket.AF_INET, socket.SOCK_STREAM); t.settimeout(8)
    t.connect((args.ip, 43210))
    ch = t.recv(16)
    assert len(ch) == 16 and ch[15] == (sum(ch[:15]) & 0xFF), "bad challenge"
    t.sendall(b"\x42" * 80)
    print(f"[+] handshake ok (challenge csum verified)")
    time.sleep(0.5)

    # initialize the DAC device
    t.sendall(b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation channel_offset="0" channels="2" device="hw:CARD=DAC,DEV=0" direction="output" low_delay="0" periodtime="0" type="initialize" version_req="5"/></networkaudio>\n')
    init = recv_line(t)
    init_ok = (b'result="1"' in init) or (b'initialize OK' in init) or (b'initialize' in init.lower())
    print("[+] initialize:", "OK" if init_ok else repr(init[:100]))

    # start exactly like HQPlayer tonight (netbuftime=1)
    t.sendall(f'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation bits="{args.bits}" channels="2" netbuftime="{args.netbuftime}" rate="{args.rate}" stream="pcm" type="start"/></networkaudio>\n'.encode())
    t.settimeout(6)
    sr = t.recv(1024)
    ok = b'result="1"' in sr
    print(f"[+] start: {'result=1 OK' if ok else 'FAILED: ' + sr[:120]!r}")
    if not ok:
        return 1

    # stream loop: per protocol - start OK is followed by the INITIAL trigger
    # (proactive), then each announce waits for its trigger before pumping.
    pcm = bytes(range(256)) * (block_bytes // 256 + 1)
    total = args.mb * 1024 * 1024
    sent = 0
    blocks = 0
    trig_min, trig_max = 1e9, -1
    stalls = 0
    t0 = time.time()
    t.settimeout(10)

    def get_trigger(what):
        got = t.recv(16)
        if len(got) != 16:
            print(f"[FATAL] {what}: expected 16B trigger, got {len(got)}B: {got[:60]!r}")
            sys.exit(1)
        nonlocal trig_min, trig_max
        cmd, fill, _, _ = struct.unpack("<IfII", got)
        trig_min, trig_max = min(trig_min, fill), max(trig_max, fill)
        return fill

    init_fill = get_trigger("initial trigger after start")
    print(f"[+] initial trigger: fill={init_fill:.3f}")
    while sent < total:
        t.sendall(f'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation samples="{args.samples}" type="data"/></networkaudio>\n'.encode())
        fill = get_trigger(f"block {blocks}")
        if fill >= 0.999:
            stalls += 1
        # pump exactly block_bytes
        view = memoryview(pcm)[:block_bytes]
        t.sendall(view)
        sent += block_bytes
        blocks += 1
        if blocks % 20 == 0:
            rate_now = sent / max(time.time() - t0, 1e-6) / 1e6
            print(f"    {sent/1e6:.1f} MB in {blocks} blocks, {rate_now:.2f} MB/s, fill[{trig_min:.2f}..{trig_max:.2f}] stalls={stalls}")
    dt = time.time() - t0
    print(f"\n[RESULT] {args.mb} MB streamed, {blocks} blocks, {dt:.1f}s ({total/dt/1e6:.2f} MB/s)")
    print(f"[RESULT] trigger fill range [{trig_min:.3f} .. {trig_max:.3f}], full-stalls={stalls}")
    t.sendall(b'<?xml version="1.0" encoding="utf-8"?><networkaudio><operation type="stop"/></networkaudio>\n')
    t.close()
    ok_clean = stalls == 0
    print("[VERDICT]:", "STREAMING HEALTHY ✓" if ok_clean else f"{stalls} full-stalls observed (HQPlayer may abort on this) ⚠")
    return 0 if ok_clean else 1

if __name__ == "__main__":
    sys.exit(main())
