#!/usr/bin/env python3
import unittest, socket, threading, time, sys, os

# Ensure repo root and tools directory are in sys.path
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))
from deploy_client import PureTelnet
import sr11_exec

class MockTelnetServer:
    def __init__(self, require_login=False):
        self.require_login = require_login
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(('127.0.0.1', 0))
        self.server.listen(5)
        self.port = self.server.getsockname()[1]
        self.running = True
        self.thread = threading.Thread(target=self._run)
        self.thread.daemon = True
        self.thread.start()

    def _handle_client(self, conn):
        try:
            if self.require_login:
                conn.sendall(b"sr11 login: ")
                u = conn.recv(1024)
                if b"root" not in u:
                    return
                conn.sendall(b"Password: ")
                p = conn.recv(1024)
                if b"root" not in p:
                    return
                conn.sendall(b"\r\n# ")
            else:
                conn.sendall(b"Linux fiio-sr11\r\n# ")
            while self.running:
                data = conn.recv(1024)
                if not data:
                    break
                cmd_str = data.decode('latin1', 'ignore')
                if not cmd_str.strip():
                    continue
                if "sleep_timeout" in cmd_str:
                    time.sleep(2)
                elif "hash_in_output" in cmd_str:
                    conn.sendall(b"line1 # still running\r\n___RC:0___\r\n# ")
                elif "exit 7" in cmd_str:
                    conn.sendall(b"\r\n___EXIT_VAL:7___\r\n# ")
                elif "false" in cmd_str:
                    conn.sendall(b"\r\n___EXIT_VAL:1___\r\n# ")
                elif "true" in cmd_str:
                    conn.sendall(b"\r\n___EXIT_VAL:0___\r\n# ")
                else:
                    conn.sendall(b"\r\n___EXIT_VAL:0___\r\n# ")
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _run(self):
        self.server.settimeout(0.2)
        while self.running:
            try:
                conn, _ = self.server.accept()
                t = threading.Thread(target=self._handle_client, args=(conn,))
                t.daemon = True
                t.start()
            except socket.timeout:
                continue
            except Exception:
                break

    def stop(self):
        self.running = False
        try:
            self.server.close()
        except Exception:
            pass


class TestPureTelnetRunner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mock_server = MockTelnetServer()
        time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.mock_server.stop()

    def setUp(self):
        self.tn = PureTelnet('127.0.0.1', self.mock_server.port, timeout=2)
        # Consume initial prompt
        self.tn.read_until(["#"], timeout=2)

    def tearDown(self):
        self.tn.close()

    def test_command_true_returns_true(self):
        success, code, output = self.tn.run_cmd_status("true", timeout=2)
        self.assertTrue(success)
        self.assertEqual(code, 0)
        self.assertTrue(self.tn.run_cmd("true", timeout=2))

    def test_command_false_returns_false(self):
        success, code, output = self.tn.run_cmd_status("false", timeout=2)
        self.assertFalse(success)
        self.assertEqual(code, 1)
        self.assertFalse(self.tn.run_cmd("false", timeout=2))

    def test_command_exit_7_returns_code_7(self):
        success, code, output = self.tn.run_cmd_status("sh -c 'exit 7'", timeout=2)
        self.assertFalse(success)
        self.assertEqual(code, 7)

    def test_command_timeout_fails(self):
        success, code, output = self.tn.run_cmd_status("sleep_timeout", timeout=0.3)
        self.assertFalse(success)
        self.assertEqual(code, -2)
        self.assertIn("timed out", output)


class TestSr11ExecRunner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.login_server = MockTelnetServer(require_login=True)
        time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.login_server.stop()

    def test_exec_cmd_verified_login_and_hash_in_output(self):
        ok, rc, out = sr11_exec.exec_cmd_verified(
            "hash_in_output", timeout=3.0, host="127.0.0.1", port=self.login_server.port
        )
        self.assertTrue(ok, f"Expected ok=True with login prompt and '# ' in output, got: {out!r}")
        self.assertEqual(rc, 0)
        self.assertIn("line1 # still running", out)


if __name__ == "__main__":
    unittest.main()
