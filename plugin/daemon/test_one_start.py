"""One daemon, however many agents ask for it at once, and none beside one that is only busy."""
import contextlib
import errno
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest import mock

import testdirs  # noqa: F401  (the launch guard)
import agentslink
import peerlinkd
from rig import DAEMON, Rig


class StartTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()
        self.addCleanup(self.rig._cleanup)
        os.makedirs(self.rig.home, exist_ok=True)
        with open(os.path.join(self.rig.home, "config.json"), "w") as f:
            json.dump(self.rig.config, f)
        self.cmd = [sys.executable, "-X", "utf8", DAEMON, "start"]

    def log(self):
        try:
            with open(os.path.join(self.rig.home, "daemon.log"), encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def pid(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.rig.port}/api/health", timeout=5) as r:
            return json.loads(r.read())["pid"]

    def stop(self):
        with contextlib.suppress(OSError, ValueError):
            os.kill(self.pid(), 15)
            time.sleep(0.5)

    def test_many_at_once_start_one(self):
        self.addCleanup(self.stop)
        procs = [subprocess.Popen(self.cmd, env=self.rig.env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) for _ in range(12)]
        said = [json.loads(p.communicate(timeout=60)[0]) for p in procs]
        self.assertEqual(sum(s["started"] for s in said), 1, said)
        self.assertTrue(self.pid())
        self.assertNotIn("another daemon holds port", self.log())

    def test_none_beside_one_that_does_not_answer(self):
        with socket.socket() as busy:  # holds the port and never answers, as a daemon out of file handles does
            if os.name != "nt":
                busy.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            busy.bind((self.rig.config.get("listen_host", "127.0.0.1"), self.rig.port))
            busy.listen(1)
            run = subprocess.run(self.cmd, env=self.rig.env, stdout=subprocess.PIPE, timeout=60)
        self.assertEqual(json.loads(run.stdout), {"running": False, "started": False, "busy": True})
        self.assertNotIn("another daemon holds port", self.log())

    def test_waits_for_one_on_its_way_out(self):
        held = iter([True, True, False])
        up = iter([None, None, None, {"ok": True}])
        with mock.patch.object(peerlinkd, "health", lambda: next(up)), mock.patch.object(peerlinkd, "port_held", lambda: next(held)), \
                mock.patch.object(peerlinkd, "HOME", tempfile.mkdtemp(dir=self.rig.home)), \
                mock.patch.object(peerlinkd, "spawn_daemon") as spawn, contextlib.redirect_stdout(io.StringIO()) as out:
            peerlinkd.detach()
        spawn.assert_called_once_with()
        self.assertEqual(json.loads(out.getvalue()), {"running": True, "started": True})


class OpenFilesTest(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "Windows has no such limit")
    def test_a_low_limit_is_raised(self):
        code = ("import resource as r; h = r.getrlimit(r.RLIMIT_NOFILE)[1]; r.setrlimit(r.RLIMIT_NOFILE, (200, h)); "
                "import peerlinkd; peerlinkd.raise_open_files(); print(r.getrlimit(r.RLIMIT_NOFILE)[0])")
        out = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(DAEMON), env=Rig().env, stdout=subprocess.PIPE, timeout=60).stdout
        self.assertGreater(int(out), 200)

    def test_a_silent_connection_is_let_go(self):
        self.assertLessEqual(peerlinkd.Handler.timeout, 60)
        server = agentslink.Server(("127.0.0.1", 0), type("Quick", (peerlinkd.Handler,), {"timeout": 0.2}))
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with socket.create_connection(server.server_address, timeout=10) as c:
            self.assertEqual(c.recv(1), b"")

    def test_out_of_handles_pauses_the_accept_loop(self):
        server = agentslink.Server(("127.0.0.1", 0), None)
        self.addCleanup(server.server_close)
        full = OSError(errno.EMFILE, "Too many open files")
        with mock.patch.object(server, "socket", mock.Mock(accept=mock.Mock(side_effect=full))), \
                mock.patch.object(agentslink.time, "sleep") as sleep, mock.patch.object(server, "log", create=True) as log:
            for _ in range(3):
                self.assertRaises(OSError, server.get_request)
        self.assertEqual(sleep.call_count, 3)
        self.assertEqual(log.call_count, 1)  # said once, not at every try


if __name__ == "__main__":
    unittest.main()
