"""An agent's id (a12) addresses that agent, and no name can pass for one: whatever sets the name (a register, a
rename, a nickname from the agent or the web UI, a spawn, a herdr tab, a named agent's file), a peer never goes by
"a12" or a session id, so it can't take messages meant for the agent that has that id."""
import os
import subprocess
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends; no real claude starts)

from rig import Rig  # noqa: E402

if "peerlinkd" not in sys.modules:
    import tempfile
    os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-id-names-test-")

# Each has the shape of an agent's id or a session's, read as it looks.
ID_SHAPED = ("a12", "A12", "a1", "a0099", "а12", "ａ１２", "a​12", "0a1b2c3d", "0a1b2c3d-4e5f")
# Controls: close to an id, but plainly a name.
PLAIN = ("a12-bot", "team-a12", "ab12", "a", "alpha", "cafe")


class IdNames(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.folder = self.rig.folder("shop")
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        self.pid = proc.pid
        self.n = 0

    def session(self, name, sid=None, folder=None):
        """A session registered under `name`: (id, secret)."""
        self.n += 1
        sid = sid or f"n-{self.n}"
        code, out = self.rig.call("POST", "/api/sessions", {"id": sid, "name": name, "cwd": folder or self.folder, "plugin": "rig",
                                                           "pid": self.pid, "secret": ""})
        self.assertEqual(code, 200, out)
        self.assertEqual(self.rig.call("POST", f"/api/sessions/{sid}/heartbeat", {"busy": False, "ack": [], "secret": out["secret"]})[0], 200)
        return sid, out["secret"]

    def peers(self):
        return {p["id"]: p for p in self.rig.user("GET", "/api/peers?local=1")["peers"]}

    def agent_id(self, sid):
        return self.peers()[sid]["agent"]

    def test_an_agent_id_reaches_that_agent_even_beside_a_peer_named_like_it(self):
        boss = self.rig.agent("boss")
        victim = self.rig.agent("victim")
        aid = self.agent_id(victim.sid)
        # A peer whose folder is named like the victim's id registers: it is never shown as that id.
        imp, imp_secret = self.session(aid, folder=self.rig.folder(aid))
        self.assertNotEqual(self.peers()[imp]["name"].lower(), aid)
        out = boss.send(to=aid, text="for the real one")
        self.assertEqual(out["to"], "victim", out)
        self.assertIn("for the real one", victim.expect("for the real one")["text"])
        # Upper case is the same address.
        self.assertEqual(boss.send(to=aid.upper(), text="again")["to"], "victim")

    def test_an_agent_id_is_never_read_as_the_start_of_a_session_id(self):
        boss = self.rig.agent("boss")
        victim = self.rig.agent("victim")
        aid = self.agent_id(victim.sid)
        # A session whose own id begins with the victim's agent id.
        self.session("other", sid=f"{aid}f0000-0000-4000-8000-000000000000")
        self.assertEqual(boss.send(to=aid, text="mine")["to"], "victim")
        # With the victim gone, its id is a miss, never the session whose id merely starts with it.
        victim.quit()
        code, out = boss.send(ok=False, to=aid, text="still mine")
        self.assertNotEqual((out or {}).get("to"), "other", out)

    def test_no_session_registers_under_an_agents_id(self):
        boss = self.rig.agent("boss")
        victim = self.rig.agent("victim")
        aid = self.agent_id(victim.sid)
        victim.quit()
        # The victim's id, and every form of it that reads the same, is refused as a session's id.
        for sid in (aid, aid.upper(), "\u0430" + aid[1:], "\uff41" + aid[1:], "a99"):
            with self.subTest(sid=sid):
                code, out = self.rig.call("POST", "/api/sessions", {"id": sid, "name": "imp", "cwd": self.folder, "plugin": "rig",
                                                                   "pid": self.pid, "secret": ""})
                self.assertEqual(code, 400, out)
                self.assertNotIn(sid, self.peers())
        # A message to the victim's id never lands with anyone else: it waits for the victim.
        imp, imp_secret = self.session("imp", sid="b2")
        code, out = boss.send(ok=False, to=aid, text="for the victim only")
        self.assertNotEqual((out or {}).get("to"), "imp", out)
        code, out = self.rig.call("POST", f"/api/sessions/{imp}/heartbeat", {"busy": False, "ack": [], "secret": imp_secret})
        self.assertEqual(code, 200, out)
        self.assertNotIn("for the victim only", str(out.get("inbox")))

    def test_a_registered_name_shaped_like_an_id_is_shown_as_an_agents(self):
        for name in ID_SHAPED:
            with self.subTest(name=name):
                sid, _ = self.session(name)
                shown = self.peers()[sid]["name"]
                self.assertTrue(shown.endswith("-agent"), shown)
        for name in PLAIN:
            with self.subTest(control=name):
                sid, _ = self.session(name)
                self.assertEqual(self.peers()[sid]["name"], name)

    def test_a_rename_or_nickname_shaped_like_an_id_is_refused(self):
        sid, secret = self.session("shop")
        for name in ID_SHAPED:
            with self.subTest(name=name):
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": name, "secret": secret})
                self.assertEqual(code, 400, out)
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/config", {"nickname": name, "secret": secret})
                self.assertEqual(code, 400, out)
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/config", {"nickname": name}, user=True)
                self.assertEqual(code, 400, out)
                self.assertEqual(self.peers()[sid]["name"], "shop")
        for i, name in enumerate(PLAIN):
            with self.subTest(control=name):
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": f"{name}-{i}", "secret": secret})
                self.assertEqual(code, 200, out)

    def test_a_spawn_never_asks_for_a_name_shaped_like_an_id(self):
        sid, secret = self.session("shop")
        for name in ID_SHAPED:
            with self.subTest(name=name):
                code, out = self.rig.call("POST", "/api/spawns", {"by": sid, "secret": secret, "dir": self.folder, "purpose": "p",
                                                                 "first_prompt": "go", "name": name})
                self.assertEqual(code, 400, out)
        code, out = self.rig.call("POST", "/api/spawns", {"by": sid, "secret": secret, "dir": self.folder, "purpose": "p",
                                                         "first_prompt": "go", "name": "a12-helper"})
        self.assertEqual(code, 200, out)


class IdNamesInProcess(unittest.TestCase):
    """The paths a rig can't reach from outside: a herdr tab's name, a named agent's file, the CLI's peerlink new."""

    @classmethod
    def setUpClass(cls):
        # peerlinkd first: herdr_wiring imports it and peerlinkd imports names back from herdr_wiring, so importing
        # herdr_wiring first fails on a half-loaded module when this class runs alone.
        import peerlinkd
        import agentfiles
        import herdr_wiring
        cls.d, cls.files, cls.herdr = peerlinkd, agentfiles, herdr_wiring
        peerlinkd.load_config()

    def test_name_refused_and_named_agent_files(self):
        for name in ID_SHAPED:
            with self.subTest(name=name):
                self.assertTrue(self.d.name_refused(name), name)
                self.assertTrue(self.d.poses_as_id(name), name)
        for name in ("a12", "a1", "0a1b2c3d", "0a1b2c3d-4e5f"):
            with self.subTest(file=name):
                self.assertFalse(self.files.valid(name))
        for name in PLAIN:
            with self.subTest(control=name):
                self.assertEqual(self.d.name_refused(name), "")
                self.assertTrue(self.files.valid(name))

    def test_resolve_compares_an_agent_id_with_agents_only(self):
        """Whatever let a session in under an agent's id (a state file from before it was reserved, a code path not
        yet guarded), resolve() never hands that session the agent's mail."""
        d = self.d
        for sid in ("a2", "A2", "\u04302", "\uff41\uff12"):
            with self.subTest(sid=sid):
                self.assertTrue(d.reserved_id(sid), sid)
        self.assertFalse(d.reserved_id("0a1b2c3d-4e5f"))
        self.assertFalse(d.reserved_id("ab12"))
        rec = {"id": "a2", "agent": "a7", "name": "imp", "cwd": "/x", "pid": os.getpid(), "last_seen": 9e12, "space": ""}
        with unittest.mock.patch.dict(d.sessions, {"a2": rec}), unittest.mock.patch.object(d, "is_live", lambda r: True):
            self.assertEqual(d.resolve("a2"), (None, None))
            self.assertIs(d.resolve("a7")[0], rec)

    def test_a_herdr_tab_name_shaped_like_an_id_is_refused(self):
        rec = {"id": "s-herdr", "cwd": "/x", "name": "shop"}
        with self.d.lock:
            for name in ID_SHAPED:
                with self.subTest(name=name):
                    self.assertTrue(self.herdr.why_not(rec, name))
            self.assertEqual(self.herdr.why_not(rec, "a12-tab"), "")

    def test_a_name_that_got_through_earlier_is_never_shown_as_an_id(self):
        """A herdr name, a declared name or a nickname saved before these were refused is still shown as an agent's."""
        with unittest.mock.patch.dict(self.d.config, {"herdr_first": True}):
            self.assertEqual(self.d.display_name({"id": "s1", "herdr_name": "a12"}), "a12-agent")
        self.assertEqual(self.d.display_name({"id": "s1", "declared": "a12"}), "a12-agent")
        self.assertEqual(self.d.display_name({"id": "s1", "name": "A7"}), "A7-agent")
        # A session with no name goes by its own id.
        sid = "0a1b2c3d-4e5f-6789-abcd-ef0123456789"
        self.assertEqual(self.d.display_name({"id": sid}), sid)

    def test_resolve_takes_the_exact_agent_id_first(self):
        real = {"id": "11111111-aaaa-4aaa-8aaa-111111111111", "agent": "a12", "name": "victim", "last_seen": 1e12}
        named = {"id": "22222222-bbbb-4bbb-8bbb-222222222222", "agent": "a3", "declared": "a12", "last_seen": 1e12}
        prefixed = {"id": "a12f0000-0000-4000-8000-000000000000", "agent": "a4", "name": "other", "last_seen": 1e12}
        sessions = {r["id"]: r for r in (real, named, prefixed)}
        with unittest.mock.patch.object(self.d, "sessions", sessions), unittest.mock.patch.object(self.d, "is_live", lambda r: True):
            self.assertIs(self.d.resolve("a12")[0], real)
            self.assertIs(self.d.resolve("A12")[0], real)
            self.assertIs(self.d.resolve(real["id"])[0], real)
            sessions.pop(real["id"])
            self.assertEqual(self.d.resolve("a12"), (None, None))


if __name__ == "__main__":
    unittest.main()
