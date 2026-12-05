"""What waits on you (your open tasks, the questions agents wait on you to answer, approvals, feedback) is yours, in
the browser: GET /api/inbox serves the whole of it only to your browser's session. A caller with the key gets only
what its own session is waiting on you for, by ?session=<id> and with that session's secret when it has one."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-inbox-secret-test-"))

import peerlinkd  # noqa: E402
from rig import Rig  # noqa: E402


class InboxSecret(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.boss, self.x = self.rig.agent("boss"), self.rig.agent("x")
        self.assertTrue(self.boss.secret and self.x.secret)  # both run on a plugin that has secrets
        # With no chat channel in the rig, what waits on you here is approvals and feedback; questions and tasks
        # for you are sorted the same way, by who asked (the in-process test below).
        self.ask(self.boss, "/api/rules", {"text": "boss rule: always rebase"})
        self.ask(self.boss, "/api/spawns", {"dir": self.boss.cwd, "purpose": "boss start: fix the login", "first_prompt": "go"})
        self.ask(self.boss, "/api/schedules", {"prompt": "boss schedule: ship main", "at": "in 2h", "folder": self.boss.cwd})
        self.ask(self.x, "/api/rules", {"text": "x rule: never force push"})
        code, out = self.rig.call("POST", "/api/issues", {"from": self.x.sid, "secret": self.x.secret, "text": "x bug: the port is taken"})
        self.assertEqual(code, 200, out)

    def ask(self, agent, path, body):
        code, out = agent.call("POST", path, body)
        self.assertEqual(code, 200, out)

    BOSS = ["boss rule", "boss start", "boss schedule"]
    X = ["x rule", "x bug"]

    def inbox(self, sid=None, secret=None, how="header", cookie=False, extra=""):
        """GET /api/inbox with the key: the whole of it, or one session's with its secret in a header or the query."""
        headers = {"Cookie": self.rig.signed_in()} if cookie else {}
        path = "/api/inbox" + (f"?session={sid}{extra}" if sid is not None else extra)
        if secret is not None and how == "header":
            headers["X-Peerlink-Secret"] = str(secret)
        elif secret is not None:
            path += ("&" if "?" in path else "?") + f"secret={secret}"
        return self.rig.call("GET", path, headers=headers)

    def shown(self, out):
        """Which of the planted items an answer carries, by their first words."""
        text = json.dumps(out)
        return [w for w in self.BOSS + self.X if w in text]

    def test_the_whole_inbox_is_read_only_in_the_browser(self):
        for extra in ("", "?limit=1000", "?session=", "?all=1"):
            for cookie in (False, True):  # the key with a signed-in cookie beside it gets no more than the key
                with self.subTest(extra=extra, cookie=cookie):
                    code, out = self.inbox(extra=extra, cookie=cookie)
                    self.assertEqual(code, 403, out)
                    self.assertEqual(self.shown(out), [])
                    self.assertNotIn("items", out)
        # Control: your browser gets all of it, and the page it is built from carries it too.
        self.assertEqual(self.shown(self.rig.user("GET", "/api/inbox")), self.BOSS + self.X)
        self.assertEqual(self.shown(self.rig.user("GET", "/api/snapshot")["inbox"]), self.BOSS + self.X)

    def test_a_key_caller_gets_only_its_own_sessions_items_with_its_secret(self):
        for how in ("header", "query"):
            for forged in (None, "", "guess", 7, self.x.secret):
                with self.subTest(how=how, forged=forged):
                    code, out = self.inbox(self.boss.sid, forged, how)
                    self.assertEqual(code, 403, out)
                    self.assertEqual(self.shown(out), [])
        # Control: with its secret, its own items only, and your name (what an MCP client asks it for).
        for how in ("header", "query"):
            for cookie in (False, True):
                with self.subTest(how=how, cookie=cookie):
                    code, out = self.inbox(self.boss.sid, self.boss.secret, how, cookie=cookie)
                    self.assertEqual(code, 200, out)
                    self.assertEqual(self.shown(out), self.BOSS)
                    self.assertTrue(out.get("user"))
        self.assertEqual(self.shown(self.inbox(self.x.sid, self.x.secret)[1]), self.X)

    def test_a_session_without_a_secret_is_read_by_no_key_caller(self):
        # An older plugin's session: no secret to show, so the key alone (every agent's) reads none of it.
        code, out = self.rig.call("POST", "/api/sessions", {"id": "v-1", "name": "older", "cwd": self.rig.folder("older"), "plugin": "rig"})
        self.assertEqual(code, 200, out)
        self.assertNotIn("secret", out)
        # It can't ask for a rule by key either: with no secret to show, it proves nothing.
        code, out = self.rig.call("POST", "/api/rules", {"by": "v-1", "text": "v-1 rule: tests first"})
        self.assertEqual(code, 403, out)
        # You can ask for a start as it, in the browser: that is what waits in its share.
        code, out = self.rig.call("POST", "/api/spawns", {"by": "v-1", "dir": self.rig.folder("older"), "purpose": "v-1 start: tests first",
                                                          "first_prompt": "go"}, user=True)
        self.assertEqual(code, 200, out)
        self.assertEqual(self.inbox("v-1"), self.inbox("nobody-here"))
        self.assertEqual(self.inbox("v-1", "guess")[0], 403)
        # You, in the browser, still read its share.
        code, out = self.rig.call("GET", "/api/inbox?session=v-1", user=True)
        self.assertEqual(code, 200, out)
        self.assertEqual(len(out["items"]), 1, out)
        self.assertIn("v-1 start: tests first", out["items"][0]["text"])

    def test_no_party_that_is_not_a_session_here_is_read_by_key(self):
        # The user, peerlink, a space, a chat channel, a named agent's queue and ids nobody has get one answer.
        unknown = self.inbox("nobody-here")
        self.assertEqual(unknown[0], 403)
        for sid in ("user", "you", "peerlink", "space:acme", "space", "lead:acme", "discord:1", "agent:boss", "a@host", "nobody-here"):
            for secret in (None, "", "guess", self.boss.secret):
                with self.subTest(sid=sid, secret=secret):
                    self.assertEqual(self.inbox(sid, secret), unknown)
        # Control: a session here reads its own with its secret.
        self.assertEqual(self.inbox(self.boss.sid, self.boss.secret)[0], 200)

    def test_answering_from_the_inbox_is_still_the_browsers(self):
        rule = next(i for i in self.rig.user("GET", "/api/inbox")["items"] if "boss rule" in i["text"])
        body = {"kind": "approval", "id": rule["id"], "action": "deny"}
        code, out = self.rig.call("POST", "/api/inbox", body, headers={"X-Peerlink-Secret": self.boss.secret})
        self.assertEqual(code, 403, out)
        self.assertIn("boss rule", json.dumps(self.inbox(self.boss.sid, self.boss.secret)[1]))
        self.rig.user("POST", "/api/inbox", body)  # control
        self.assertNotIn("boss rule", json.dumps(self.inbox(self.boss.sid, self.boss.secret)[1]))


class SortedByWhoAsked(unittest.TestCase):
    """Questions and tasks for you need a chat channel to be sent, so they are planted here: a session's share of
    the inbox is what it asked of you, never what another session did."""

    def setUp(self):
        self.keep = (list(peerlinkd.messages), dict(peerlinkd.tasks))
        self.addCleanup(self.restore)
        now = time.time()
        peerlinkd.messages[:] = [
            {"id": "m1", "ts": now, "from": "s-boss", "from_name": "boss", "to": "user", "expects_reply": True, "text": "boss asks: ship it?"},
            {"id": "m2", "ts": now, "from": "s-x", "from_name": "x", "to": "discord:7", "expects_reply": True, "text": "x asks: which branch?"},
        ]
        peerlinkd.tasks.clear()
        for tid, sid, text in (("t1", "s-boss", "boss task: sign the form"), ("t2", "s-x", "x task: read the PR"),
                               ("t3", "", "a task from a chat")):
            peerlinkd.tasks[tid] = {"id": tid, "user": True, "status": "open", "created": now, "title": text, "text": text,
                                    "requester": {"id": sid, "name": sid}}

    def restore(self):
        peerlinkd.messages[:] = self.keep[0]
        peerlinkd.tasks.clear()
        peerlinkd.tasks.update(self.keep[1])

    def texts(self, sid=None):
        return sorted(i["text"] for i in peerlinkd.inbox_items(sid))

    def test_a_session_gets_its_own_questions_and_tasks(self):
        self.assertEqual(self.texts("s-boss"), ["boss asks: ship it?", "boss task: sign the form"])
        self.assertEqual(self.texts("s-x"), ["x asks: which branch?", "x task: read the PR"])
        self.assertEqual(self.texts("nobody"), [])
        self.assertEqual(self.texts(""), [])  # a task from a chat names no session: it is nobody's to read by key
        # Control: the browser's inbox has all of them.
        self.assertEqual(len(self.texts()), 5)


if __name__ == "__main__":
    unittest.main()
