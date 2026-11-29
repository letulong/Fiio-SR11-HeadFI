"""Probe a small set of hosts for common device ports (23/80/8080/22).

Usage: python3 port_scan.py <ip> [ip ...]
Targets come from argv or the SCAN_HOSTS environment variable
(comma-separated). No host list is hardcoded.
"""
import os
import socket
import sys

targets = sys.argv[1:]
if not targets:
    targets = [h.strip() for h in os.environ.get("SCAN_HOSTS", "").split(",") if h.strip()]
if not targets:
    print(__doc__)
    raise SystemExit(2)

for ip in targets:
    for port in [23, 80, 8080, 22]:
        s = socket.socket()
        s.settimeout(0.3)
        try:
            s.connect((ip, port))
            print(f"OPEN: {ip}:{port}")
            s.close()
        except Exception:
            pass
