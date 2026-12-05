"""A message's attachments are whole paths on every way out: the daemon runs from the peerlink home, so a relative
config.json would be peerlink's own file. Run: python3 -m unittest discover -s plugin/daemon -k test_attachments"""
import ntpath
import os
import posixpath
import shutil
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-attachments-test-"))

import peerlinkd  # noqa: E402
from daemon_patch import patched  # noqa: E402
import peerlink_mcp  # noqa: E402
from rig import Rig, free_port  # noqa: E402

RELATIVE = ["config.json", "./config.json", "../x/config.json", "", " /x", "~no-such-user-here/config.json"]
WINDOWS_RELATIVE = ["C:config.json", "C:", "\\config.json", "/config.json", "..\\config.json", "\\\\config.json", "c:..\\key"]


class WholePath(unittest.TestCase):
    def test_posix(self):
        for p in RELATIVE + ["C:\\x", "~/x", "~"]:
            self.assertFalse(peerlinkd.whole_path(p, posixpath), p)
        self.assertTrue(peerlinkd.whole_path("/x/report.md", posixpath))

    def test_windows(self):
        for p in RELATIVE[:4] + WINDOWS_RELATIVE:
            self.assertFalse(peerlinkd.whole_path(p, ntpath), p)
        for p in ("C:\\x\\report.md", "c:/x/report.md", "\\\\server\\share\\report.md", "//server/share/report.md"):
            self.assertTrue(peerlinkd.whole_path(p, ntpath), p)

    def test_this_system(self):
        # Windows expands ~user to a folder beside your home whether or not that user exists: a whole path there.
        here = [p for p in RELATIVE if not (os.name == "nt" and p.startswith("~"))]
        for p in here + (WINDOWS_RELATIVE if os.name == "nt" else []):
            self.assertIn("absolute", peerlinkd.attachments([p])[1] or "", p)
        self.assertEqual(peerlinkd.attachments([os.path.abspath(__file__)]), ([os.path.abspath(__file__)], None))

    def test_home_is_expanded_first(self):
        with tempfile.TemporaryDirectory() as home, unittest.mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            self.assertEqual(peerlinkd.attachments(["~/report.md"]), ([home + "/report.md"], None))
        with unittest.mock.patch.dict(os.environ, {"HOME": "rel", "USERPROFILE": "rel"}):
            self.assertIn("absolute", peerlinkd.attachments(["~/report.md"])[1])

    def test_not_a_list(self):
        for bad in ("/x/report.md", {"a": 1}, 3):
            self.assertIn("list", peerlinkd.attachments(bad)[1])
        for none in (None, [], ""):
            self.assertEqual(peerlinkd.attachments(none), ([], None))

    def test_one_bad_path_among_good_or_past_the_tenth_refuses_them_all(self):
        good = os.path.abspath(__file__)
        self.assertIsNotNone(peerlinkd.attachments([good, "config.json"])[1])
        self.assertIsNotNone(peerlinkd.attachments([good] * 10 + ["config.json"])[1])

    def test_from_another_machine_either_systems_whole_path_is_kept(self):
        good = ["/x/report.md", "C:\\x\\report.md"]
        self.assertEqual(peerlinkd.attachments(good, remote=True), (good, None))
        for p in ("config.json", "C:config.json", "\\config.json", "~/report.md"):
            self.assertIsNotNone(peerlinkd.attachments([p], remote=True)[1], p)

    def test_reading_a_file_checks_again(self):
        self.assertIn("absolute", peerlinkd.read_files(["config.json"])[1])


class ToAChat(unittest.TestCase):
    """Every platform and every way to it, run from the peerlink home with the named file in it, as the daemon is."""
    CHANNELS = {"discord": "77", "telegram": "tg:77", "slack": "slack:C77", "teams": "teams:77", "agents": "agents:bot"}

    def setUp(self):
        peerlinkd.load_config(save=False)
        peerlinkd.load_discord()
        self.addCleanup(peerlinkd.load_config, save=False)
        self.was = os.getcwd()
        self.home = tempfile.mkdtemp(prefix="peerlink-attachments-home-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.addCleanup(os.chdir, self.was)  # first: Windows doesn't delete the current folder
        os.chdir(self.home)
        self.file = os.path.join(self.home, "config.json")
        with open(self.file, "w") as f:
            f.write("secret")
        self.posts = []
        peerlinkd.sessions["s-web"] = {"id": "s-web", "name": "web", "cwd": self.home, "last_seen": peerlinkd.time.time()}
        self.addCleanup(peerlinkd.sessions.pop, "s-web", None)
        self.addCleanup(peerlinkd.messages.__setitem__, slice(None), list(peerlinkd.messages))
        tasks = dict(peerlinkd.tasks)
        self.addCleanup(lambda: (peerlinkd.tasks.clear(), peerlinkd.tasks.update(tasks)))
        for name, new in (("chat_ready", lambda: True), ("set_reaction", lambda *a: None), ("append_log", lambda *a: None),
                          ("chat_post", lambda *a, **k: self.posts.append(a) or "1")):
            p = patched(name, new)
            p.start()
            self.addCleanup(p.stop)
        routes = unittest.mock.patch.dict(peerlinkd.discord, {"routes": [
            peerlinkd.clean_route({"channel_id": c, "agents": [{"cwd": self.home, "receives": True, "sends": True}]}) for c in self.CHANNELS.values()]})
        routes.start()
        self.addCleanup(routes.stop)
        peerlinkd.config["rate_limit_per_min"] = 1000

    def check(self, uploads=True, **body):
        n = len(peerlinkd.messages)
        code, out = peerlinkd.send({"from": "s-web", "text": "see this", "files": ["config.json"], **body})
        self.assertEqual(code, 400, out)
        self.assertIn("'config.json'", out["error"])
        self.assertIn("absolute", out["error"])
        self.assertEqual((self.posts, len(peerlinkd.messages)), ([], n))
        code, out = peerlinkd.send({"from": "s-web", "text": "see this", "files": [self.file], **body})
        self.assertEqual(code, 200, out)
        sent = self.posts.pop()
        self.assertEqual(sent[4] if uploads else self.file in sent[1], [("config.json", b"secret")] if uploads else True)

    def test_each_platform(self):
        for word, channel in self.CHANNELS.items():
            with self.subTest(word):
                with unittest.mock.patch.dict(peerlinkd.discord, {"routes": [r for r in peerlinkd.discord["routes"] if r["channel_id"] == channel]}):
                    self.check(to=word)

    def test_a_reply_on_each_platform(self):
        for i, (word, channel) in enumerate(self.CHANNELS.items()):
            with self.subTest(word):
                peerlinkd.messages.append({"id": f"mc{i}", "ts": 1, "from": f"discord:{channel}", "to": "s-web", "to_cwd": self.home, "hops": 0,
                                           "text": "send it", "discord": {"channel_id": channel, "message_id": "5"}})
                self.check(to="", reply_to=f"mc{i}")

    def test_the_user(self):
        self.check(to="user")

    def test_a_task_for_the_user(self):
        self.check(to="user", kind="task", uploads=False)


class BetweenAgents(unittest.TestCase):
    """Over HTTP, on a real daemon in its home, which holds a config.json."""
    def rig(self):
        rig = Rig()
        rig.__enter__()
        self.addCleanup(rig.__exit__, None, None, None)
        return rig

    def check(self, rig, agent, **body):
        self.assertTrue(os.path.exists(os.path.join(rig.home, "config.json")))
        before = len(rig.user("GET", "/api/messages")["messages"])
        for bad in (["config.json"], ["./key"], "config.json"):
            code, out = agent.send(ok=False, text="see this", files=bad, **body)
            self.assertEqual(code, 400, out)
            self.assertIn("path", out["error"])
        self.assertEqual(len(rig.user("GET", "/api/messages")["messages"]), before)

    def test_peer_reply_task_space_lead_announcement_and_user(self):
        rig = self.rig()
        lead, worker = rig.agent("lead", space="acme"), rig.agent("worker", space="acme")
        whole = os.path.join(lead.cwd, "report.md")
        self.check(rig, lead, to="worker")
        self.check(rig, lead, to="worker", kind="task")
        self.check(rig, lead, to="space", kind="announcement")
        self.check(rig, lead, to="user")
        self.check(rig, lead, to="discord")
        self.check(rig, worker, to="space")
        self.check(rig, worker, to="space:acme", kind="task")
        lead.send(to="worker", text="read this", files=[whole], expects_reply=True)
        got = worker.expect("read this")
        self.assertIn(f"- {whole}", got["text"])
        self.check(rig, worker, reply_to=got["id"])
        lead.send(to="worker", text="and this", files=["~/report.md"])
        self.assertIn(f"- {os.path.expanduser('~/report.md')}", worker.expect("and this")["text"])

    def test_another_machine(self):
        ports = [free_port() for _ in range(2)]
        a, b = (Rig(config={"token": "t0k", "remotes": [f"http://127.0.0.1:{ports[1 - i]}"]}, env={"PEERLINK_HOSTNAME": f"host{'ab'[i]}"}) for i in range(2))
        for rig, port in zip((a, b), ports):
            rig.port, rig.env["PEERLINK_PORT"] = port, str(port)
            rig.__enter__()
            self.addCleanup(rig.__exit__, None, None, None)
        alice, bob = a.agent("alice"), b.agent("bob")
        self.check(a, alice, to="bob@hostb")
        whole = os.path.join(alice.cwd, "report.md")
        alice.send(to="bob@hostb", text="read this", files=[whole, "~/notes.md"])
        text = bob.expect("read this")["text"]
        self.assertIn(f"- {whole}\n- {os.path.expanduser('~/notes.md')}", text)
        # What an older daemon forwards unchecked is refused where it lands.
        fwd = {"from": "x@hosta", "from_name": "x@hosta", "from_host": "hosta", "to": bob.sid, "text": "from an older daemon"}
        self.assertEqual(b.call("POST", "/api/messages", {**fwd, "files": ["config.json"]}, token="t0k")[0], 400)
        self.assertEqual(b.call("POST", "/api/messages", {**fwd, "files": ["C:\\x\\report.md"]}, token="t0k")[0], 200)
        self.assertIn("- C:\\x\\report.md", bob.expect("from an older daemon")["text"])


class TheMcpEndpoint(unittest.TestCase):
    def test_it_attaches_nothing(self):
        ep = object.__new__(peerlink_mcp.Daemon)
        ep.user_names, ep.limit, ep.call = set(), 0, unittest.mock.Mock(side_effect=AssertionError("sent"))
        for f in (["config.json"], ["/x/report.md"]):
            with self.assertRaisesRegex(peerlink_mcp.Refused, "can't attach"):
                ep.send_message({"to": "web", "text": "see this", "files": f})


if __name__ == "__main__":
    unittest.main()
