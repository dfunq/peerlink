"""Every /api/sessions/<id>/* route acts as that one session, so it takes that session's secret, not just the daemon's
key: any agent holds the key, and with it alone could move another agent to a new space, rename, retire or steer
it, or read back its settings (its delivery mark among them). You, in the browser, may act on any agent."""
import json
import os
import sys
import unittest
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends; no real claude starts)

from rig import Rig  # noqa: E402
import peerlink_mcp  # noqa: E402


class SessionRoutes(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.a, self.b = self.rig.agent("alpha"), self.rig.agent("beta")
        self.a.poll(), self.b.poll()
        self.assertTrue(self.a.secret and self.b.secret)

    def space_of(self, agent):
        return next(p for p in self.rig.call("GET", "/api/peers?local=1")[1]["peers"] if p["id"] == agent.sid).get("space")

    def test_another_agent_cant_move_a_session_or_read_its_config(self):
        before = self.space_of(self.b)
        for route, body in (("space", {"space": "stolen"}), ("space-file", {"space": "stolen"}), ("space", {"parent": "x"})):
            with self.subTest(route=route, body=body):
                code, out = self.a.call("POST", f"/api/sessions/{self.b.sid}/{route}", body)
                self.assertEqual(code, 403, out)
                self.assertNotIn("config", out)
        # The key alone, with no secret or a wrong one, is no better.
        for forged in ({}, {"secret": ""}, {"secret": "guess"}, {"secret": self.a.secret}):
            with self.subTest(forged=forged):
                code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "stolen", **forged})
                self.assertEqual(code, 403, out)
        self.assertEqual(self.space_of(self.b), before)
        # Its settings: not read back, not changed.
        self.assertNotIn("config", self.a.call("POST", f"/api/sessions/{self.b.sid}/config", {})[1])
        for patch in ({"nickname": "renamed"}, {"auto_wake": False}, {"role": "x"}):
            with self.subTest(patch=patch):
                code, out = self.a.call("POST", f"/api/sessions/{self.b.sid}/config", patch)
                self.assertEqual(code, 403, out)
                self.assertNotIn("config", out)
        self.b.poll()
        self.assertEqual(self.b.name, "beta")

    def test_the_session_itself_moves_itself(self):
        code, out = self.b.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "mine"})
        self.assertEqual(code, 200, out)
        self.assertIn("delivery_mark", out["config"])
        self.assertEqual(self.space_of(self.b), "mine")
        # The secret in the body works as well as in the header.
        code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "again", "secret": self.b.secret})
        self.assertEqual(code, 200, out)
        self.assertEqual(self.space_of(self.b), "again")

    def test_the_command_moves_only_its_own_agent_not_the_folder(self):
        """/peerlink-spaces <name> in one of two agents sharing a folder moves that one; clear drops only its entry."""
        c = self.rig.agent("gamma", folder=self.b.cwd)
        c.poll()
        before = self.space_of(c)
        code, out = self.b.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "solo"})
        self.assertEqual(code, 200, out)
        self.assertEqual((self.space_of(self.b), self.space_of(c)), ("solo", before))
        self.assertNotIn(self.b.cwd, self.config().get("folder_spaces") or {})
        # The other one moves on its own; the old space-file route does the same.
        code, out = c.call("POST", f"/api/sessions/{c.sid}/space-file", {"space": "duo"})
        self.assertEqual(code, 200, out)
        self.assertEqual((self.space_of(self.b), self.space_of(c)), ("solo", "duo"))
        kept = self.config()["agent_spaces"]
        self.assertEqual(len(kept), 2)
        # clear: only b's entry goes, and b falls back to its folder's space.
        code, out = self.b.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": ""})
        self.assertEqual(code, 200, out)
        self.assertEqual(list(self.config()["agent_spaces"].values()), ["duo"])
        self.assertEqual((self.space_of(self.b), self.space_of(c)), (before, "duo"))

    def test_a_self_move_is_told_and_kept_as_the_agents_own(self):
        """The agent moving itself is told it moved itself, not that you moved it, and the entry is marked as its own."""
        self.b.poll()
        code, out = self.b.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "solo"})
        self.assertEqual(code, 200, out)
        said = " ".join(m.get("text", "") for m in self.b.poll())
        self.assertIn("You moved yourself to the solo space", said)
        self.assertNotIn("Your user", said)
        agent = next(iter(self.config()["agent_spaces"]))
        self.assertEqual(self.config()["agent_space_by"], {agent: "self"})
        with open(os.path.join(self.rig.home, "rig.log")) as f:
            self.assertIn("moved itself -> solo", f.read())
        # Clearing it drops the mark too.
        self.assertEqual(self.b.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": ""})[0], 200)
        self.assertEqual(self.config().get("agent_space_by"), {})

    def test_you_move_any_agent_and_a_key_beside_a_cookie_is_no_owner(self):
        """In the browser you move any agent, told as yours. A key caller is never you, even with your cookie beside
        the key: without the session's secret it is refused; with it, it's the agent's own move."""
        self.b.poll()
        code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "yours"}, user=True)
        self.assertEqual(code, 200, out)
        self.assertIn("Your user moved you to the yours space", " ".join(m.get("text", "") for m in self.b.poll()))
        self.assertEqual(self.config().get("agent_space_by"), {})
        both = {"Cookie": self.rig.signed_in(), "Origin": f"http://127.0.0.1:{self.rig.port}"}
        for parent in (False, True):
            with self.subTest(parent=parent):
                body = {"parent": "stolen"} if parent else {"space": "stolen"}
                code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/space", body, headers=both)
                self.assertEqual(code, 403, out)
        self.assertEqual(self.space_of(self.b), "yours")
        # Its own secret with that cookie beside the key: the agent's own move, which your placement outranks.
        code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "escape"},
                                  headers={**both, "X-Peerlink-Secret": self.b.secret})
        self.assertEqual(self.space_of(self.b), "yours", out)

    def test_your_placement_outranks_a_self_move(self):
        """Once you put an agent in a space in the web UI, it can't move itself out of it, or clear it; you still can."""
        code, out = self.b.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "solo"})
        self.assertEqual(code, 200, out)
        self.b.poll()
        code, out = self.rig.call("POST", "/api/folders/space", {"id": self.b.sid, "space": "yours"}, user=True)
        self.assertEqual(code, 200, out)
        said = " ".join(m.get("text", "") for m in self.b.poll())
        self.assertIn("Your user moved you to the yours space", said)
        self.assertEqual(self.config().get("agent_space_by"), {})  # yours now, not its own
        for body in ({"space": "escape"}, {"space": ""}):
            with self.subTest(body=body):
                code, out = self.b.call("POST", f"/api/sessions/{self.b.sid}/space", body)
                self.assertEqual(code, 409, out)
                self.assertIn("only they can move you", out["error"])
        self.assertEqual(self.space_of(self.b), "yours")
        code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "again"}, user=True)
        self.assertEqual(code, 200, out)
        self.assertEqual(self.space_of(self.b), "again")

    def config(self):
        with open(os.path.join(self.rig.home, "config.json")) as f:
            return json.load(f)

    def test_the_browser_moves_any_agent(self):
        code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/space", {"space": "yours"}, user=True)
        self.assertEqual(code, 200, out)
        self.assertEqual(self.space_of(self.b), "yours")
        code, out = self.rig.call("POST", f"/api/sessions/{self.b.sid}/config", {"nickname": "bee"}, user=True)
        self.assertEqual(code, 200, out)

    def test_muting_another_agent_still_works_but_reads_nothing_back(self):
        """/peerlink mute <agent> and peerlink mute <agent> mute another agent: that alone is allowed by key."""
        code, out = self.a.call("POST", f"/api/sessions/{self.b.sid}/config", {"muted": True})
        self.assertEqual(code, 200, out)
        self.assertEqual(out, {"ok": True})
        self.assertTrue(self.b.poll() == [] and self.b.config.get("muted"))
        self.assertEqual(self.rig.call("POST", f"/api/sessions/{self.b.sid}/config", {"muted": False})[0], 200)

    def test_no_route_acts_as_another_session(self):
        for method, route, body in (("POST", "rename", {"name": "taken"}), ("POST", "role", {"agent": "beta", "role": "r"}),
                                    ("POST", "retire", {}), ("POST", "goal", {"goal": "do x"}),
                                    ("POST", "link", {"mine": "beta", "theirs": "alpha"}), ("POST", "threads/close", {"ids": ["m1"]}),
                                    ("GET", "threads", None), ("POST", "limit", {"lifted": True}), ("POST", "exiting", {}),
                                    ("POST", "heartbeat", {"busy": False}), ("POST", "ack", {"ids": []}), ("DELETE", "", {})):
            with self.subTest(route=route):
                path = f"/api/sessions/{self.b.sid}" + (f"/{route}" if route else "")
                code, out = self.a.call(method, path, body)
                self.assertEqual(code, 403, out)
        self.assertEqual(self.b.name, "beta")
        self.b.poll()  # still here
        # Control: its own rename goes through.
        self.assertEqual(self.b.call("POST", f"/api/sessions/{self.b.sid}/rename", {"name": "beta2"})[0], 200)

    def test_a_session_with_no_secret_is_acted_as_by_nobody_s_key(self):
        """An older client registers without asking for a secret. The key alone then moved or renamed it: now no key
        caller acts as it, whatever it shows. Only you, in the browser, still do."""
        sid = str(uuid.uuid4())
        code, out = self.rig.call("POST", "/api/sessions", {"id": sid, "name": "legacy", "cwd": self.rig.work, "plugin": "old",
                                                           "pid": os.getpid()})
        self.assertEqual(code, 200, out)
        self.assertNotIn("secret", out)
        for forged in ({}, {"secret": ""}, {"secret": "guess"}):
            for route, body in (("space", {"space": "stolen"}), ("rename", {"name": "taken"}), ("heartbeat", {"busy": False})):
                with self.subTest(forged=forged, route=route):
                    code, out = self.rig.call("POST", f"/api/sessions/{sid}/{route}", {**body, **forged})
                    self.assertEqual(code, 403, out)
            code, out = self.rig.call("POST", f"/api/sessions/{sid}/config", {"nickname": "x", **forged})
            self.assertEqual(code, 403, out)
        self.assertEqual(self.rig.call("POST", f"/api/sessions/{sid}/space", {"space": "yours"}, user=True)[0], 200)

    def test_a_secret_counts_before_it_is_first_shown_back(self):
        """Between registering and its first heartbeat a session's secret is given but not yet shown: nobody else's
        key acts as it in that window either."""
        sid = str(uuid.uuid4())
        code, out = self.rig.call("POST", "/api/sessions", {"id": sid, "name": "fresh", "cwd": self.rig.work, "plugin": "rig",
                                                           "pid": os.getpid(), "secret": ""})
        self.assertTrue(out.get("secret"), out)
        self.assertEqual(self.a.call("POST", f"/api/sessions/{sid}/space", {"space": "stolen"})[0], 403)
        self.assertEqual(self.rig.call("POST", f"/api/sessions/{sid}/heartbeat", {"busy": False, "secret": out["secret"]})[0], 200)


class McpSessions(unittest.TestCase):
    """A client outside Claude Code (an MCP endpoint: a voice bot, Cursor, a local model) registers through
    peerlink_mcp.py. It gets its own secret, kept in that process's memory, and shows it on every call."""

    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.other = self.rig.agent("other")
        self.other.poll()
        self.mcp = peerlink_mcp.Daemon("voice", self.rig.work, "", self.rig.port, self.rig.home)
        self.mcp.register()

    def test_it_registers_with_a_secret_and_keeps_working(self):
        self.assertTrue(self.mcp.secret)
        self.mcp.heartbeat()
        code, out = self.mcp.call("POST", f"/api/sessions/{self.mcp.id}/heartbeat", {"busy": False, "secret": self.mcp.secret})
        self.assertEqual(code, 200, out)
        self.assertEqual(self.mcp.list_peers({})["peers"][0]["name"], "other")
        self.assertTrue(self.mcp.send_message({"to": "other", "text": "hi"}).get("id"))
        # Nothing of it on disk: the daemon keeps only a hash.
        for root, _, files in os.walk(self.rig.home):
            for f in files:
                with open(os.path.join(root, f), errors="replace") as fh:
                    self.assertNotIn(self.mcp.secret, fh.read(), f)

    def test_another_key_holder_cant_move_rename_or_steer_it(self):
        self.mcp.heartbeat()
        before = next(p for p in self.rig.call("GET", "/api/peers?local=1")[1]["peers"] if p["id"] == self.mcp.id)
        for caller in (self.other.call, self.rig.call):
            for method, route, body in (("POST", "space", {"space": "stolen"}), ("POST", "space-file", {"space": "stolen"}),
                                        ("POST", "rename", {"name": "taken"}), ("POST", "heartbeat", {"busy": True}),
                                        ("POST", "config", {"nickname": "taken"}), ("POST", "retire", {}),
                                        ("DELETE", "", {})):
                with self.subTest(caller=caller, route=route):
                    path = f"/api/sessions/{self.mcp.id}" + (f"/{route}" if route else "")
                    code, out = caller(method, path, body)
                    self.assertEqual(code, 403, out)
        after = next(p for p in self.rig.call("GET", "/api/peers?local=1")[1]["peers"] if p["id"] == self.mcp.id)
        self.assertEqual((after["name"], after.get("space")), (before["name"], before.get("space")))
        # Its own call, with its secret, goes through.
        code, out = self.mcp.call("POST", f"/api/sessions/{self.mcp.id}/rename", {"name": "voice2"})
        self.assertEqual(code, 200, out)


class PseudoIdSettings(unittest.TestCase):
    """Settings are kept only for agents. A mute set by key on "user", a space, a chat or "folder:*" (where a reply
    waits for a folder's next agent) would have held back what goes there."""

    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}, config={"sessions": {"folder:/x": {"muted": True}, "user": {"muted": True}}}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.a, self.b = self.rig.agent("alpha"), self.rig.agent("beta")
        self.a.poll(), self.b.poll()

    def test_reserved_and_unknown_ids_are_refused(self):
        for sid in ("user", "you", "peerlink", "space:acme", "lead:acme", "discord:123", "folder:%2Ftmp%2Fx", "agent:a1", "x@host"):
            for user in (False, True):
                with self.subTest(sid=sid, user=user):
                    code, out = self.rig.call("POST", f"/api/sessions/{sid}/config", {"muted": True}, user=user)
                    self.assertEqual(code, 400, out)
        code, out = self.a.call("POST", "/api/sessions/no-such-session/config", {"muted": True})
        self.assertEqual(code, 404, out)
        # One that ended is no agent's now either: a mute on it would hold back the replies that wait for it.
        gone = self.b.sid
        self.b.quit()
        self.assertEqual(self.a.call("POST", f"/api/sessions/{gone}/config", {"muted": True})[0], 404)
        with open(os.path.join(self.rig.home, "config.json")) as f:
            self.assertNotIn(gone, json.load(f)["sessions"])

    def test_settings_saved_for_reserved_ids_are_dropped_at_start(self):
        with open(os.path.join(self.rig.home, "config.json")) as f:
            kept = json.load(f)["sessions"]
        self.assertFalse({"user", "folder:/x"} & set(kept), kept)
        # A live agent's own mute still works.
        self.assertEqual(self.a.call("POST", f"/api/sessions/{self.b.sid}/config", {"muted": True})[0], 200)


if __name__ == "__main__":
    unittest.main()
