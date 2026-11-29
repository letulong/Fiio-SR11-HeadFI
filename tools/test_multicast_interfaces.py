import socket
import struct
import time

MCAST_GRP_1 = '224.0.0.199'
MCAST_GRP_2 = '239.192.0.199'
PORT = 43210

interfaces = ['192.168.50.158', '192.168.137.1', '127.0.0.1']

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    sock.bind(('', PORT))
except Exception as e:
    print(f"Bind error: {e}")

# Join multicast on each local IP explicitly
for iface in interfaces:
    for grp in [MCAST_GRP_1, MCAST_GRP_2]:
        try:
            mreq = socket.inet_aton(grp) + socket.inet_aton(iface)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            print(f"[OK] Joined {grp} on interface {iface}")
        except Exception as e:
            print(f"[FAIL] Failed {grp} on {iface}: {e}")

sock.settimeout(5)
print(f"Listening on port {PORT} for 5 seconds...")
try:
    data, addr = sock.recvfrom(2048)
    print(f"Received from {addr}: {data}")
except socket.timeout:
    print("Timeout, no packet received.")
finally:
    sock.close()
