import socket
import struct
import time

MCAST_GRP_1 = '224.0.0.199'
MCAST_GRP_2 = '239.192.0.199'
PORT = 43210

def start_discovery_listener():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    
    # Bind to PORT
    sock.bind(('', PORT))
    
    # Join 224.0.0.199
    try:
        mreq1 = struct.pack('4sl', socket.inet_aton(MCAST_GRP_1), socket.INADDR_ANY)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq1)
    except Exception as e:
        print(f"Error joining {MCAST_GRP_1}: {e}")
        
    try:
        mreq2 = struct.pack('4sl', socket.inet_aton(MCAST_GRP_2), socket.INADDR_ANY)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq2)
    except Exception as e:
        print(f"Error joining {MCAST_GRP_2}: {e}")

    sock.settimeout(10)
    print(f"[*] Discovery listener active on port {PORT} (Joined {MCAST_GRP_1} and {MCAST_GRP_2})")
    print("[*] Waiting for HQPlayer discovery multicast packet...")
    
    try:
        while True:
            data, addr = sock.recvfrom(2048)
            print(f"\n[+] RECEIVED {len(data)} bytes from {addr}:")
            print(f"    Raw bytes: {data}")
            try:
                print(f"    Text: {data.decode('utf-8', errors='replace')}")
            except Exception:
                pass
            
            # Formulate response
            resp = b'<?xml version="1.0" encoding="utf-8"?>\n<networkaudio>\n  <operation result="OK" type="discover">\n    <name>FiiO SR11</name>\n    <version>5.1.5</version>\n    <protocol>4</protocol>\n  </operation>\n</networkaudio>\n'
            sock.sendto(resp, addr)
            print(f"[+] Replied discovery announcement to {addr}")
    except socket.timeout:
        print("[!] Timeout waiting for packets.")
    finally:
        sock.close()

if __name__ == '__main__':
    start_discovery_listener()
