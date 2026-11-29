import socket
import struct
import threading
import time

MCAST_GRP_1 = '224.0.0.199'
MCAST_GRP_2 = '239.192.0.199'
NAA_PORT = 43210

# 1. UDP Discovery Server
def udp_discovery_worker():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(('', NAA_PORT))
    except Exception as e:
        print(f"[UDP] Bind error: {e}")
        return

    for grp in [MCAST_GRP_1, MCAST_GRP_2]:
        try:
            mreq = struct.pack('4sl', socket.inet_aton(grp), socket.INADDR_ANY)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            print(f"[UDP] Joined multicast group {grp}")
        except Exception as e:
            print(f"[UDP] Failed to join {grp}: {e}")

    print(f"[UDP] Listening on 0.0.0.0:{NAA_PORT}...")
    while True:
        try:
            data, addr = s.recvfrom(4096)
            print(f"\n[UDP-IN] Received {len(data)} bytes from {addr}:")
            print(f"         Payload: {data}")
            
            # Formulate NAA discover reply
            # Signalyst XML format
            resp = (
                b'<?xml version="1.0" encoding="utf-8"?>\n'
                b'<networkaudio>\n'
                b'  <operation result="OK" type="discover">\n'
                b'    <name>FiiO SR11 (Aurender Flow)</name>\n'
                b'    <version>5.1.5</version>\n'
                b'    <protocol>4</protocol>\n'
                b'  </operation>\n'
                b'</networkaudio>\n'
            )
            s.sendto(resp, addr)
            print(f"[UDP-OUT] Sent discovery response to {addr}")
        except Exception as e:
            print(f"[UDP] Error: {e}")
            break

# 2. TCP Control Server
def tcp_client_handler(conn, addr):
    print(f"\n[TCP-CONN] Accepted connection from {addr}")
    try:
        while True:
            data = conn.recv(4096)
            if not data:
                print(f"[TCP-DISC] Client {addr} disconnected.")
                break
            print(f"[TCP-IN] Received {len(data)} bytes from {addr}:")
            print(f"        {data.decode('utf-8', errors='replace')}")
            
            # Handle queries
            text = data.decode('utf-8', errors='replace')
            if 'type="getdevices"' in text:
                resp = (
                    b'<?xml version="1.0" encoding="utf-8"?>\n'
                    b'<networkaudio>\n'
                    b'  <operation result="OK" type="getdevices">\n'
                    b'    <device name="Aurender Flow (USB Audio)" card="1" device="0">\n'
                    b'      <sample_rate min="44100" max="384000"/>\n'
                    b'      <dsd_rate min="2822400" max="11289600"/>\n'
                    b'      <format type="PCM" bits="32" channels="2"/>\n'
                    b'      <format type="DSD_U32_BE" bits="1" channels="2"/>\n'
                    b'      <format type="DoP" bits="32" channels="2"/>\n'
                    b'    </device>\n'
                    b'  </operation>\n'
                    b'</networkaudio>\n'
                )
                conn.sendall(resp)
                print(f"[TCP-OUT] Sent getdevices reply ({len(resp)} bytes)")
            elif 'type="getformats"' in text:
                resp = (
                    b'<?xml version="1.0" encoding="utf-8"?>\n'
                    b'<networkaudio>\n'
                    b'  <operation result="OK" type="getformats">\n'
                    b'    <device card="1" device="0">\n'
                    b'      <format type="PCM" sample_rate="44100,48000,88200,96000,176400,192000,352800,384000"/>\n'
                    b'      <format type="DSD" dsd_rate="2822400,5644800,11289600"/>\n'
                    b'    </device>\n'
                    b'  </operation>\n'
                    b'</networkaudio>\n'
                )
                conn.sendall(resp)
                print(f"[TCP-OUT] Sent getformats reply ({len(resp)} bytes)")
            elif 'type="initialize"' in text:
                resp = (
                    b'<?xml version="1.0" encoding="utf-8"?>\n'
                    b'<networkaudio>\n'
                    b'  <operation result="OK" type="initialize"/>\n'
                    b'</networkaudio>\n'
                )
                conn.sendall(resp)
                print(f"[TCP-OUT] Sent initialize OK reply ({len(resp)} bytes)")
            else:
                # Generic OK response
                resp = b'<?xml version="1.0" encoding="utf-8"?>\n<networkaudio><operation result="OK"/></networkaudio>\n'
                conn.sendall(resp)
    except Exception as e:
        print(f"[TCP] Error with client {addr}: {e}")
    finally:
        conn.close()

def tcp_server_worker():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(('', NAA_PORT))
        s.listen(5)
        print(f"[TCP] Listening on 0.0.0.0:{NAA_PORT}...")
        while True:
            conn, addr = s.accept()
            t = threading.Thread(target=tcp_client_handler, args=(conn, addr), daemon=True)
            t.start()
    except Exception as e:
        print(f"[TCP] Server error: {e}")

if __name__ == '__main__':
    t_udp = threading.Thread(target=udp_discovery_worker, daemon=True)
    t_udp.start()
    
    t_tcp = threading.Thread(target=tcp_server_worker, daemon=True)
    t_tcp.start()
    
    print("=== NAA PROTOCOL PROBE RUNNING ===")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Stopping...")
