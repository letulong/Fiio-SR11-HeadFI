import socket
import struct
import threading
import time
import sys

def log(msg):
    print(msg, flush=True)
    with open("docs/naa_live.log", "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")

MCAST_GRP_1 = '224.0.0.199'
MCAST_GRP_2 = '239.192.0.199'
PORT = 43210

interfaces = ['192.168.50.158', '192.168.137.1', '127.0.0.1']

# 1. UDP Discovery Responder
def udp_discovery():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(('', PORT))
    
    for iface in interfaces:
        for grp in [MCAST_GRP_1, MCAST_GRP_2]:
            try:
                mreq = socket.inet_aton(grp) + socket.inet_aton(iface)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            except Exception:
                pass
                
    log("[UDP] Active. Listening for HQPlayer discovery on 43210...")
    while True:
        try:
            data, addr = sock.recvfrom(2048)
            log(f"[UDP-IN] Received {len(data)} bytes from {addr}: {data[:80]}")
            
            # Send discovery reply exactly as networkaudiod does: protocol="5" trigger="1"
            reply = (
                b'<?xml version="1.0" encoding="utf-8"?>\n'
                b'<networkaudio>\n'
                b'  <discover result="OK" name="FiiO SR11" version="5.1.5" protocol="5" trigger="1">network audio</discover>\n'
                b'</networkaudio>\x00'
            )
            sock.sendto(reply, addr)
            log(f"[UDP-OUT] Sent discovery response (protocol=5, trigger=1) to {addr}!")
        except Exception as e:
            log(f"[UDP] Error: {e}")
            break

# 2. TCP Handshake Server
def tcp_client(conn, addr):
    log(f"[TCP-CONN] HQPlayer connected from {addr}!")
    try:
        while True:
            data = conn.recv(4096)
            if not data:
                log(f"[TCP-DISC] Client {addr} disconnected.")
                break
            log(f"[TCP-IN] Received {len(data)} bytes:\n{data.decode('utf-8', errors='replace')}")
            
            text = data.decode('utf-8', errors='replace')
            if 'getdevices' in text:
                resp = (
                    b'<?xml version="1.0" encoding="utf-8"?>\n'
                    b'<networkaudio>\n'
                    b'  <operation result="1" type="getdevices">\n'
                    b'    <device id="hw:CARD=AurenderFLOW603,DEV=0" description="Aurender Flow, USB Audio"/>\n'
                    b'  </operation>\n'
                    b'</networkaudio>\x00'
                )
                conn.sendall(resp)
                log(f"[TCP-OUT] Sent getdevices reply ({len(resp)} bytes)")
            elif 'getformats' in text:
                resp = (
                    b'<?xml version="1.0" encoding="utf-8"?>\n'
                    b'<networkaudio>\n'
                    b'  <operation result="1" type="getformats">\n'
                    b'    <volume_range min="0.000000" max="0.000000"/>\n'
                    b'    <initial_format rate="44100" bits="32" channels="2" dsd="0"/>\n'
                    b'    <format rate="44100" bits="32" channels="2" dsd="0" pcm="1" sdm="0"/>\n'
                    b'    <format rate="48000" bits="32" channels="2" dsd="0" pcm="1" sdm="0"/>\n'
                    b'    <format rate="88200" bits="32" channels="2" dsd="0" pcm="1" sdm="0"/>\n'
                    b'    <format rate="96000" bits="32" channels="2" dsd="0" pcm="1" sdm="0"/>\n'
                    b'    <format rate="176400" bits="32" channels="2" dsd="0" pcm="1" sdm="0"/>\n'
                    b'    <format rate="192000" bits="32" channels="2" dsd="0" pcm="1" sdm="0"/>\n'
                    b'    <format rate="352800" bits="32" channels="2" dsd="0" pcm="1" sdm="0"/>\n'
                    b'    <format rate="384000" bits="32" channels="2" dsd="0" pcm="1" sdm="0"/>\n'
                    b'    <format rate="2822400" bits="1" channels="2" dsd="1" pcm="0" sdm="1"/>\n'
                    b'    <format rate="5644800" bits="1" channels="2" dsd="1" pcm="0" sdm="1"/>\n'
                    b'    <format rate="11289600" bits="1" channels="2" dsd="1" pcm="0" sdm="1"/>\n'
                    b'  </operation>\n'
                    b'</networkaudio>\x00'
                )
                conn.sendall(resp)
                log(f"[TCP-OUT] Sent getformats reply ({len(resp)} bytes)")
            elif 'initialize' in text:
                resp = (
                    b'<?xml version="1.0" encoding="utf-8"?>\n'
                    b'<networkaudio>\n'
                    b'  <operation result="1" type="initialize"/>\n'
                    b'</networkaudio>\x00'
                )
                conn.sendall(resp)
                log(f"[TCP-OUT] Sent initialize OK reply ({len(resp)} bytes)")
            else:
                resp = (
                    b'<?xml version="1.0" encoding="utf-8"?>\n'
                    b'<networkaudio>\n'
                    b'  <operation result="1"/>\n'
                    b'</networkaudio>\x00'
                )
                conn.sendall(resp)
                log(f"[TCP-OUT] Sent generic OK reply ({len(resp)} bytes)")
    except Exception as e:
        log(f"[TCP] Error: {e}")
    finally:
        conn.close()

def tcp_server():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(('', PORT))
    sock.listen(5)
    log(f"[TCP] Active. Listening on port {PORT}...")
    while True:
        conn, addr = sock.accept()
        threading.Thread(target=tcp_client, args=(conn, addr), daemon=True).start()

if __name__ == '__main__':
    t_udp = threading.Thread(target=udp_discovery, daemon=True)
    t_udp.start()
    
    t_tcp = threading.Thread(target=tcp_server, daemon=True)
    t_tcp.start()
    
    print("=== NAA PROTOCOL 5 RESPONDER RUNNING ===")
    while True:
        time.sleep(1)
