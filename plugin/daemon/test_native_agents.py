"""herdr_first: named agents become Claude Code definitions, started with `claude --agent <name>`; the daemon's socket
deliveries carry a mark so a managed session can refuse anyone else's. Run: python3 -m unittest discover -s plugin/daemon"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
import agentfiles  # noqa: E402
import peerlinkd as d  # noqa: E402
from daemon_patch import patched  # noqa: E402


class Homes(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.claude = tempfile.mkdtemp()
        self.work = tempfile.mkdtemp()
        for p in (self.home, self.claude, self.work):
            self.addCleanup(__import__("shutil").rmtree, p, True)
        env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.claude})
        env.start()
        self.addCleanup(env.stop)
        agentfiles.cache.clear()

    def old(self, name="web", body="Owns the site: pages and docs.", **front):
        front = {"cwd": self.work, "space": "acme", "leads": "acme", "model": "opus", "effort": "high",
                 "description": "Web: the site", **front}
        self.assertTrue(agentfiles.write(self.home, name, front, body))

    def definition(self, name="web"):
        with open(os.path.join(self.claude, "agents", name + ".md")) as f:
            return f.read()


class MigrateTest(Homes):
    def test_an_agent_md_becomes_a_claude_code_definition_plus_peerlink_fields(self):
        self.old()
        self.assertEqual(agentfiles.migrate(self.home), ["web"])
        text = self.definition()
        self.assertTrue(text.startswith("---\nname: web\n"))
        self.assertIn('description: "Web: the site"\n', text)
        self.assertIn("model: opus\neffort: high\n---\nOwns the site: pages and docs.\n", text)
        self.assertNotIn("cwd", text)
        self.assertEqual(agentfiles.registry(self.home)["web"], {"cwd": self.work, "space": "acme", "leads": "acme", "memory": ""})
        a = agentfiles.read_claude(self.home, "web")
        self.assertEqual((a["description"], a["model"], a["effort"], a["cwd"], a["space"], a["leads"], a["role"]),
                         ("Web: the site", "opus", "high", self.work, "acme", "acme", "Owns the site: pages and docs."))
        self.assertEqual(a["definition"], os.path.join(self.claude, "agents", "web.md"))
        # The old file stays: the old path keeps working while herdr_first is off.
        self.assertIsNotNone(agentfiles.read(self.home, "web"))

    def test_it_moves_once_and_never_overwrites_a_definition(self):
        self.old()
        agentfiles.migrate(self.home)
        with open(os.path.join(self.claude, "agents", "web.md"), "a") as f:
            f.write("Edited after the move.\n")
        self.assertEqual(agentfiles.migrate(self.home), [])
        self.assertIn("Edited after the move.", self.definition())
        # Someone's own definition of that name wins; peerlink records only its own fields.
        os.makedirs(os.path.join(self.claude, "agents"), exist_ok=True)
        with open(os.path.join(self.claude, "agents", "api.md"), "w") as f:
            f.write("---\nname: api\ndescription: mine\n---\nMine.\n")
        self.old("api", "Theirs.")
        self.assertEqual(agentfiles.migrate(self.home), ["api"])
        self.assertIn("Mine.", self.definition("api"))
        self.assertEqual(agentfiles.read_claude(self.home, "api")["role"], "Mine.")

    def test_an_agent_without_a_description_gets_one(self):
        self.old(description="")
        agentfiles.migrate(self.home)
        self.assertIn("description: peerlink agent web\n", self.definition())

    def test_an_unmoved_or_deleted_definition_is_none(self):
        self.assertIsNone(agentfiles.read_claude(self.home, "web"))
        self.old()
        agentfiles.migrate(self.home)
        os.unlink(os.path.join(self.claude, "agents", "web.md"))
        self.assertIsNone(agentfiles.read_claude(self.home, "web"))


class DaemonTest(Homes):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(d, "HOME", self.home), mock.patch.dict(d.config, {"herdr_first": False}), mock.patch.object(d, "log")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_herdr_first_reads_the_definition_and_off_reads_agent_md(self):
        self.old()
        d.config["herdr_first"] = True
        self.assertEqual(d.migrate_named(), ["web"])
        self.assertIn("definition", d.named_agent("web"))
        d.config["herdr_first"] = False
        self.assertNotIn("definition", d.named_agent("web"))
        self.assertEqual(d.migrate_named(), [])  # off: nothing moves

    def test_a_moved_agent_starts_with_its_definition(self):
        self.old()
        d.config["herdr_first"] = True
        d.migrate_named()
        self.assertEqual(d.launch_args({"declares": "web", "model": "sonnet"})[:4], ["--agent", "web", "--model", "sonnet"])
        self.assertEqual(d.launch_args({"declares": "web", "resume": "abc"})[:4], ["--resume", "abc", "--agent", "web"])
        d.config["herdr_first"] = False
        self.assertNotIn("--agent", d.launch_args({"declares": "web"}))

    def start(self, folder):
        """`peerlink start web` with herdr_first on and hc installed: the hc run argv, and the folders marked trusted."""
        d.config["herdr_first"] = True
        d.migrate_named()
        trusted = []
        done = mock.Mock(returncode=0, stdout='{"address": "t4"}', stderr="")
        with patched("find_hc", return_value="/hc"), \
                patched("hc_app_space", return_value=""), \
                patched("trust_folder", side_effect=trusted.append), \
                patched("claude_trusts", return_value=False), \
                mock.patch.dict(os.environ, {"HC_TERMINAL_ID": ""}), \
                mock.patch.object(d, "IS_WINDOWS", False), \
                patched("claude_argv", lambda claude, extra=(): [claude, *extra]), \
                mock.patch.object(d.subprocess, "run", return_value=done) as run, \
                mock.patch("builtins.print"):
            self.assertEqual(d.run_defined(d.named_agent("web"), "claude", folder, ["--agent", "web"]), 0)
        return run.call_args[0][0], trusted

    def test_peerlink_start_runs_claude_agent_through_hc_with_the_marker(self):
        self.old()
        argv, trusted = self.start(self.work)
        labels = [argv[i + 1] for i, a in enumerate(argv) if a == "--label"]
        self.assertEqual(argv[:2], ["/hc", "run"])
        self.assertIn("peerlink=1", labels)
        self.assertIn("peerlink.agent=web", labels)
        self.assertEqual(argv[argv.index("--cwd") + 1], self.work)
        self.assertIn("PEERLINK_AGENT=web", argv)
        self.assertEqual(argv[-3:], ["claude", "--agent", "web"])
        # Trusted before the first message, as a spawn's folder is: it has no Claude Code settings of its own.
        self.assertEqual(trusted, [self.work])

    def test_a_folder_with_its_own_claude_settings_is_not_trusted_for_you(self):
        self.old()
        os.makedirs(os.path.join(self.work, ".claude"))
        argv, trusted = self.start(self.work)
        self.assertEqual(trusted, [])
        self.assertIn("--agent", argv)


class DeliveryMarkTest(unittest.TestCase):
    def test_the_mark_is_per_session_stable_and_on_the_first_line(self):
        with mock.patch.object(d, "key", ["k1"]):
            a, b = d.delivery_mark("s1"), d.delivery_mark("s2")
            self.assertTrue(a.startswith("pl-") and len(a) == 27)
            self.assertNotEqual(a, b)
            self.assertEqual(a, d.delivery_mark("s1"))
            self.assertEqual(d.marked({"id": "s1"}, {"text": "hi", "from_name": "x"})["text"], f"[{a}]\nhi")
        with mock.patch.object(d, "key", [""]):
            self.assertEqual(d.delivery_mark("s1"), "")

    def test_the_socket_gets_the_marked_text_and_the_inbox_the_plain_one(self):
        msg = {"id": "m1", "to": "s1", "text": "hi", "from_name": "x"}
        with mock.patch.object(d, "key", ["k1"]), mock.patch.dict(d.config, {"socket_delivery": True}), \
                mock.patch.dict(d.messaging_endpoints, {"s1": {"messaging_socket": "/x.sock", "messaging_token": "t"}}), \
                mock.patch.dict(d.mark_held, {"s1": True}), \
                mock.patch.object(d, "limit_for", return_value=None), \
                mock.patch.object(d._socket_delivery, "deliver", return_value=True) as sock:
            self.assertTrue(d.deliver({"id": "s1"}, msg))
            mark = d.delivery_mark("s1")
        self.assertEqual(sock.call_args[0][1]["text"], f"[{mark}]\nmessage id: m1\nhi")
        self.assertEqual(msg["text"], "hi")

    def test_two_senders_share_the_mark_but_not_the_id(self):
        # The mark is the recipient's, not the sender's, so the id line is what tells messages apart.
        with mock.patch.object(d, "key", ["k1"]):
            a = d.marked({"id": "s1"}, {"id": "m7", "text": "one", "from_name": "x"})["text"].split("\n")
            b = d.marked({"id": "s1"}, {"id": "m8", "text": "two", "from_name": "y"})["text"].split("\n")
        self.assertEqual(a[0], b[0])
        self.assertEqual((a[1], b[1]), ("message id: m7", "message id: m8"))

    def test_a_reply_to_the_mark_is_refused_with_the_way_out(self):
        code, out = d.send({"from": "s1", "to": "x", "text": "ok", "reply_to": "pl-e49d3622afade096635a626c"})
        self.assertEqual(code, 400)
        self.assertIn("message id: m", out["error"])

    def test_sessions_are_told_their_own_mark(self):
        from rig import Rig
        with Rig(env={"PEERLINK_TEST": "1"}) as rig:
            marks = []
            for sid in ("s1", "s2"):
                code, out = rig.call("POST", "/api/sessions", {"id": sid, "name": "tmp", "cwd": "/tmp", "plugin": "rig"})
                self.assertEqual(code, 200, out)
                marks.append(out["config"]["delivery_mark"])
        self.assertTrue(all(m.startswith("pl-") for m in marks))
        self.assertNotEqual(*marks)

    @unittest.skipUnless(hasattr(__import__("socket"), "AF_UNIX"), "unix sockets")
    def test_the_socket_waits_until_the_session_holds_its_mark(self):
        # A session's hook refuses a socket delivery without its mark, and it has no mark until its config loads. So a
        # message sent between register and then goes to the inbox, and the socket only once the session echoes it.
        import socket
        import threading
        from rig import Rig
        folder = tempfile.mkdtemp(prefix="pl-", dir="/tmp")
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        path = os.path.join(folder, "s")
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(path)
        srv.listen(4)
        self.addCleanup(srv.close)
        got = []

        def accept():
            while True:
                try:
                    conn, _ = srv.accept()
                except OSError:
                    return
                with conn:
                    got.append(conn.recv(65536).decode())

        threading.Thread(target=accept, daemon=True).start()
        with Rig(config={"socket_delivery": True}) as rig:
            to, sender = rig.agent("to"), rig.agent("sender")
            out = to.register(messaging_socket=path, messaging_token="tok")
            mark = out["config"]["delivery_mark"]
            sender.send(to=to.sid, text="early")
            self.assertIn("early", to.texts() + [m["text"] for m in to.poll()])
            self.assertEqual(got, [])
            rig.call("POST", f"/api/sessions/{to.sid}/heartbeat", {"busy": False, "marked": mark, "inbox": False, "secret": to.secret})
            sender.send(to=to.sid, text="late")
            rig.wait(lambda: any("late" in g for g in got), "the socket delivery")
            self.assertIn(f"[{mark}]", got[-1])

if __name__ == "__main__":
    unittest.main()
