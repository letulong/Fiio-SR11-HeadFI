import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import remote_exec

host = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('SR11_IP', 'sr11.local')
cmd = (
    '/usr/data/bin/sqlite3 /usr/data/fiio/db/sysconfig.db '
    '"UPDATE SYSCONFIG SET WORK_MODE = 8 WHERE ID = 1; '
    'SELECT WORK_MODE FROM SYSCONFIG WHERE ID = 1;"'
)
out = remote_exec.run_remote_cmd(host, cmd)
print("=== SYSCONFIG WORK_MODE ===")
print(out)
