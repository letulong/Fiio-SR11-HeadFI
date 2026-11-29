import sys
import socket
import time
import base64
import os
import re

def _load_env_ip():
    env_ip = os.environ.get("SR11_IP")
    if env_ip:
        return env_ip
    for env_file in ['.env', '.env.local']:
        if os.path.exists(env_file):
            try:
                with open(env_file, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("SR11_IP="):
                            val = line.split("=", 1)[1].strip().strip('"').strip("'")
                            if val:
                                return val
            except Exception:
                pass
    return None

CUSTOM_IP = _load_env_ip()
TARGET_IPS = ([CUSTOM_IP] if CUSTOM_IP else []) + [
    'sr11.local',
    '192.168.1.100',
    '192.168.137.100',
    '192.168.137.2',
]

def get_live_ip():
    for ip in TARGET_IPS:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.5)
            s.connect((ip, 23))
            s.close()
            return ip
        except:
            pass
    return CUSTOM_IP or 'sr11.local'

def _acquire_shell(s):
    """Consume Telnet banner and perform root/root login if prompted."""
    buf = b""
    sent_wake = False
    deadline = time.time() + 6.0
    s.settimeout(0.4)
    while time.time() < deadline:
        try:
            chunk = s.recv(1024)
            if not chunk:
                break
            buf += chunk
            lower = buf.lower()
            if b"login:" in lower:
                s.sendall(b"root\n")
                buf = b""
            elif b"password:" in lower:
                s.sendall(b"root\n")
                buf = b""
            elif b"# " in buf or b"$ " in buf or buf.rstrip().endswith((b"#", b"$")):
                break
        except socket.timeout:
            if b"# " in buf or b"$ " in buf or buf.rstrip().endswith((b"#", b"$")):
                break
            if not buf and not sent_wake:
                s.sendall(b"\n")
                sent_wake = True


def exec_cmd(cmd, timeout=5.0, host=None, port=23, stop_regex=None):
    if host is None:
        host = get_live_ip()
    last_err = None
    for attempt in range(3):
        s = None
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(5.0)
            s.connect((host, port))
            _acquire_shell(s)

            # Send command
            s.sendall((cmd + '\n').encode('utf-8'))

            out = b''
            start = time.time()
            s.settimeout(0.5)
            while time.time() - start < timeout:
                try:
                    chunk = s.recv(4096)
                    if not chunk:
                        break
                    out += chunk
                    text = out.decode('utf-8', errors='ignore')
                    if stop_regex is not None:
                        if re.search(stop_regex, text):
                            break
                    else:
                        lines = text.replace('\r', '').split('\n')
                        if len(lines) >= 2 and lines[-1].strip() in ('#', '$'):
                            break
                except socket.timeout:
                    pass
            return out.decode('utf-8', errors='ignore')
        except Exception as e:
            last_err = e
            time.sleep(0.5)
        finally:
            if s is not None:
                try:
                    s.close()
                except Exception:
                    pass
    raise last_err


def exec_cmd_verified(cmd, timeout=10.0, host=None, port=23):
    """
    Executes command on device and accurately captures remote shell exit code.
    Returns: (success: bool, exit_code: int, output: str)
    """
    marker = "___RC:"
    wrapped_cmd = f"({cmd}); __rc=$?; echo \"{marker}${{__rc}}___\"; unset __rc"
    out = exec_cmd(
        wrapped_cmd,
        timeout=timeout,
        host=host,
        port=port,
        stop_regex=r"___RC:(\d+)___",
    )
    m = re.search(r"___RC:(\d+)___", out)
    if m:
        return (int(m.group(1)) == 0, int(m.group(1)), out)
    if marker in out:
        try:
            rc_str = out.split(marker)[-1].split("___")[0].strip()
            rc = int(rc_str)
            return (rc == 0, rc, out)
        except Exception as e:
            return (False, -1, f"Failed to parse RC: {e}\n{out}")
    return (False, -2, f"Exit marker timed out\n{out}")

def upload_file(local_path, remote_path, host=None, port=23):
    if host is None:
        host = get_live_ip()
    with open(local_path, 'rb') as f:
        data = f.read()
    b64 = base64.b64encode(data).decode('ascii')
    
    chunk_size = 1000
    tmp_b64_file = f"/tmp/{os.path.basename(remote_path)}.b64"
    
    exec_cmd(f"rm -f {tmp_b64_file} {remote_path}", host=host, port=port)
    
    for i in range(0, len(b64), chunk_size):
        chunk = b64[i:i+chunk_size]
        exec_cmd(f"printf '{chunk}' >> {tmp_b64_file}", host=host, port=port)
    
    exec_cmd(f"mkdir -p $(dirname {remote_path})", host=host, port=port)
    exec_cmd(f"base64 -d {tmp_b64_file} > {remote_path}", host=host, port=port)
    exec_cmd(f"rm -f {tmp_b64_file}", host=host, port=port)
    
    ok, _rc, size_out = exec_cmd_verified(f"wc -c < {remote_path} 2>/dev/null", host=host, port=port)
    if not ok:
        return False
    nums = re.findall(r"(?m)^\s*(\d+)\s*$", size_out.replace('\r', ''))
    return bool(nums) and int(nums[-1]) == len(data)

if __name__ == '__main__':
    cmd = ' '.join(sys.argv[1:]) if len(sys.argv) > 1 else 'id'
    print(exec_cmd(cmd, timeout=6.0))
