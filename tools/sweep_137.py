"""Ping-sweep a subnet and print alive hosts (fast variant).

Usage: python3 sweep_137.py [subnet_prefix]
The subnet prefix (e.g. "192.168.1") comes from argv[1] or the
SCAN_SUBNET environment variable. No network is hardcoded.
(The historical filename refers to the /24 it was first used on.)
"""
import os
import platform
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

SUBNET = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SCAN_SUBNET", "192.168.1")
IS_WIN = platform.system() == "Windows"


def ping(ip):
    cmd = ["ping", "-n", "1", "-w", "300", ip] if IS_WIN else ["ping", "-c", "1", "-W", "1", ip]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if res.returncode == 0:
        return ip
    return None


ips = [f"{SUBNET}.{i}" for i in range(1, 255)]
with ThreadPoolExecutor(max_workers=50) as ex:
    results = ex.map(ping, ips)
    alive = [ip for ip in results if ip]

print(f"Alive IPs on {SUBNET}.x:", alive)
