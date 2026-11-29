import socket
import sys

def run_remote_cmd(host, cmd, timeout=10):
    s = socket.socket()
    s.settimeout(timeout)
    s.connect((host, 23))
    
    # Send newline and wait for initial prompt '#' or login prompt
    s.sendall(b'\n')
    init = b''
    while b'#' not in init and b'$' not in init:
        try:
            chunk = s.recv(1024)
            if not chunk:
                break
            init += chunk
            if b'login:' in init or b'Login:' in init:
                s.sendall(b'root\n')
                init = b''
            elif b'Password:' in init or b'password:' in init:
                s.sendall(b'root\n')
                init = b''
        except socket.timeout:
            break
            
    # Send command
    cmd_bytes = cmd.strip().encode('utf-8') + b'\n'
    s.sendall(cmd_bytes)
    
    # Read until the next prompt '#'
    out = b''
    while True:
        try:
            chunk = s.recv(1024)
            if not chunk:
                break
            out += chunk
            if b'# ' in out[len(cmd_bytes):]:
                break
        except socket.timeout:
            break
    s.close()
    
    text = out.decode('utf-8', errors='replace')
    # Strip the echo of command and trailing prompt
    lines = text.splitlines()
    if lines and cmd.strip() in lines[0]:
        lines = lines[1:]
    if lines and lines[-1].strip() == '#':
        lines = lines[:-1]
    return '\n'.join(lines)

if __name__ == '__main__':
    host = sys.argv[1] if len(sys.argv) > 1 else '192.168.50.235'
    cmd = sys.argv[2] if len(sys.argv) > 2 else 'uptime'
    print(run_remote_cmd(host, cmd))
