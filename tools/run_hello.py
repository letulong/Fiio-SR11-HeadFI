import subprocess
import remote_exec

c_src = """#include <stdio.h>
int main() {
    printf("HELLO FROM NATIVE INGENIC X2000 MIPS SR11!\\n");
    return 0;
}
"""
with open('tools/hello_sr11.c', 'w') as f:
    f.write(c_src)

print("Compiling hello_sr11.c for MIPS...")
subprocess.run([
    'tools/zig/zig-x86_64-windows-0.15.2/zig.exe', 'cc',
    '-target', 'mipsel-linux-musleabihf',
    '-static',
    '-o', 'tools/hello_sr11',
    'tools/hello_sr11.c'
], check=True)

print("Deploying to SR11 via curl...")
cmd = (
    'curl -s http://192.168.50.158:8000/tools/hello_sr11 -o /tmp/hello_sr11 && '
    'chmod +x /tmp/hello_sr11 && '
    '/tmp/hello_sr11'
)
res = remote_exec.run_remote_cmd('192.168.50.235', cmd)
print("Result from SR11:")
print(res)
