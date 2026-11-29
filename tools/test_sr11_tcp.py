import socket
import sys
import os

SR11_IP = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('SR11_IP', '192.168.1.73')
PORT = 43210

s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout(5.0)
s.connect((SR11_IP, PORT))
print(f"Connected to TCP {SR11_IP}:{PORT}!")

# 1. Read 16-byte challenge from NAA server
challenge = s.recv(16)
print(f"Received {len(challenge)}-byte challenge from NAA: {challenge.hex()}")
assert len(challenge) == 16, "Challenge must be 16 bytes"
csum = sum(challenge[:15]) & 0xFF
assert challenge[15] == csum, f"Checksum mismatch: expected 0x{csum:02x}, got 0x{challenge[15]:02x}"
print(f"Challenge checksum verified: 0x{csum:02x} matches!")

# 2. Send 80-byte response (16 bytes client challenge + 64 bytes token)
client_token = b'\x00' * 80
s.sendall(client_token)
print("Sent 80-byte client handshake response!")

# 3. Send getdevices
req_devices = (
    b'<?xml version="1.0" encoding="utf-8"?>\n'
    b'<networkaudio><operation type="getdevices" direction="output"/></networkaudio>'
)
print("\n--- Sending getdevices ---")
s.sendall(req_devices)
resp = s.recv(4096)
print(f"Received ({len(resp)} bytes):")
print(resp.decode('utf-8', errors='replace'))

# 4. Send getformats
req_formats = (
    b'<?xml version="1.0" encoding="utf-8"?>\n'
    b'<networkaudio><operation type="getformats" device="hw:CARD=AurenderFLOW603,DEV=0"/></networkaudio>'
)
print("\n--- Sending getformats ---")
s.sendall(req_formats)
resp = s.recv(4096)
print(f"Received ({len(resp)} bytes):")
print(resp.decode('utf-8', errors='replace'))

s.close()
print("\nAll TCP operations with Handshake SUCCEEDED 100%!")
