import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import remote_exec

host = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('SR11_IP', 'sr11.local')
cmd = 'grep -n "mq_ui" /usr/project/fiio_init.sh /usr/data/fiio_init.sh 2>/dev/null'
out = remote_exec.run_remote_cmd(host, cmd)
print("=== MQ_UI IN INIT ===")
print(out)
