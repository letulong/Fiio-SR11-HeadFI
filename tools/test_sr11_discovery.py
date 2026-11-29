import socket
import sys
import os

PORT = 43210
SR11_IP = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('SR11_IP', '192.168.1.73')
MCAST_GRP = '224.0.0.199'

query = b'<?xml version="1.0" encoding="utf-8"?><networkaudio><discover version="Signalyst HQPlayer Desktop 5">network audio</discover></networkaudio>\x00'

# Test 1: Direct Unicast to SR11
print(f"=== TEST 1: Unicast UDP to SR11 ({SR11_IP}:{PORT}) ===")
sock1 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock1.settimeout(2.0)
sock1.sendto(query, (SR11_IP, PORT))
try:
    data, addr = sock1.recvfrom(2048)
    has_null = data.endswith(b'\x00')
    print(f"SUCCESS (Unicast)! Received {len(data)} bytes from {addr} (Ends with NUL: {has_null}):")
    print(data.decode('utf-8', errors='replace'))
except Exception as e:
    print("Unicast failed:", e)
finally:
    sock1.close()

# Test 2: Multicast UDP to 224.0.0.199
print(f"\n=== TEST 2: Multicast UDP to {MCAST_GRP}:{PORT} ===")
sock2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
sock2.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
sock2.settimeout(2.0)
try:
    sock2.sendto(query, (MCAST_GRP, PORT))
    data, addr = sock2.recvfrom(2048)
    has_null = data.endswith(b'\x00')
    print(f"SUCCESS (Multicast)! Received {len(data)} bytes from {addr} (Ends with NUL: {has_null}):")
    print(data.decode('utf-8', errors='replace'))
except Exception as e:
    print("Multicast info:", e)
finally:
    sock2.close()
