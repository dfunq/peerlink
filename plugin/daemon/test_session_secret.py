"""A session's id and pid are known to every key holder: only the secret the daemon gave it lets a caller register as
it, continue it (a /clear), take its agent or end it. A session on an older plugin has none: it may still register,
but no key caller acts as it on its own routes (heartbeat, ack, end), since nothing tells it from anyone else."""
import json
import os
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends; no real claude starts)

from rig import Rig  # noqa: E402


class SessionSecret(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1"}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.folder = self.rig.folder("shop")
        self.proc = self.process()

    def process(self):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        return proc

    def end(self, proc):
        proc.kill()
        proc.wait()

    def older(self, sid, **b):
        """A session on a plugin from before secrets: registers and beats without one."""
        self.assertNotIn("secret", self.reg(sid, **b))
        self.beat(sid)
        return self.agent_of(sid)

    def drop(self, sid, **b):
        """End it. One with no secret is ended only from your browser now: no key caller acts as it."""
        return self.rig.call("DELETE", f"/api/sessions/{sid}", b or None, user="secret" not in b)[0]

    def reg(self, sid, code=200, **b):
        got, out = self.rig.call("POST", "/api/sessions", {"id": sid, "name": "shop", "cwd": self.folder, "plugin": "rig",
                                                           "pid": self.proc.pid, **b})
        self.assertEqual(got, code, out)
        return out

    def beat(self, sid, user=False, **b):
        return self.rig.call("POST", f"/api/sessions/{sid}/heartbeat", {"busy": False, "ack": [], **b}, user=user)

    def start(self, sid, **b):
        secret = self.reg(sid, secret="", **b)["secret"]
        self.assertEqual(self.beat(sid, secret=secret)[0], 200)
        return secret

    def agent_of(self, sid):
        peers = self.rig.call("GET", "/api/peers?local=1")[1]["peers"]
        return next((p["agent"] for p in peers if p["id"] == sid), None)

    FORGED = ({}, {"secret": ""}, {"secret": "guess"}, {"secret": 7}, {"secret": None})

    def say(self, sid, to, text, **b):
        return self.rig.call("POST", "/api/messages", {"from": sid, "to": to, "text": text, **b})

    def test_a_heartbeat_needs_the_secret(self):
        secret = self.start("s-1")
        boss = self.rig.agent("boss")
        boss.send(to="s-1", text="for s-1 only")
        for forged in self.FORGED:
            code, out = self.beat("s-1", **forged)
            self.assertEqual(code, 403, forged)
            self.assertNotIn("inbox", out)
        # The summary-only heartbeat too: it can rename what others see.
        self.assertEqual(self.beat("s-1", summary="forged", inbox=False)[0], 403)
        code, out = self.beat("s-1", secret=secret)
        self.assertEqual(code, 200, out)
        self.assertEqual([m["text"] for m in out["inbox"]], ["for s-1 only"])
        self.assertEqual(self.beat("s-1", secret=secret, summary="mine", inbox=False)[0], 200)

    def test_an_ack_needs_the_secret(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1", "PEERLINK_REDELIVER_S": "0.3"}).__enter__()  # unacked: handed out again soon
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.folder = self.rig.folder("shop")
        secret = self.start("s-1")
        self.rig.agent("boss").send(to="s-1", text="still mine")
        code, out = self.beat("s-1", secret=secret)
        mid = out["inbox"][0]["id"]
        for forged in self.FORGED:
            self.assertEqual(self.rig.call("POST", "/api/sessions/s-1/ack", {"ids": [mid], **forged})[0], 403, forged)
        # Not acked, so it's handed out again.
        time.sleep(0.5)
        again = self.beat("s-1", secret=secret)[1]["inbox"]
        self.assertEqual([m["id"] for m in again], [mid])
        self.assertEqual(self.rig.call("POST", "/api/sessions/s-1/ack", {"ids": [mid], "secret": secret})[0], 200)
        self.assertEqual(self.beat("s-1", secret=secret)[1]["inbox"], [])

    def test_sending_as_it_needs_the_secret(self):
        secret = self.start("s-1")
        boss = self.rig.agent("boss")
        for i, forged in enumerate(self.FORGED):
            code, out = self.say("s-1", boss.sid, f"forged {i}", **forged)
            self.assertEqual(code, 403, (forged, out))
        code, out = self.say("s-1", boss.sid, "real", secret=secret)
        self.assertEqual(code, 200, out)
        self.assertEqual(boss.texts(), ["real"])
        # The secret goes nowhere a message goes.
        for m in self.rig.user("GET", "/api/messages")["messages"]:
            self.assertNotIn(secret, json.dumps(m))

    def test_a_session_without_a_secret_is_acted_as_by_no_key_caller(self):
        # Anyone with the key could say they were it and take its mail: its own routes now refuse every key caller.
        self.older("v-1")
        boss = self.rig.agent("boss")
        boss.send(to="v-1", text="for v-1")
        for forged in self.FORGED:
            with self.subTest(forged=forged):
                code, out = self.beat("v-1", **forged)
                self.assertEqual(code, 403, out)
                self.assertNotIn("inbox", out)
                self.assertEqual(self.rig.call("POST", "/api/sessions/v-1/ack", {"ids": ["m1"], **forged})[0], 403)
                self.assertEqual(self.rig.call("DELETE", "/api/sessions/v-1", forged)[0], 403)
        # What waits for it is still there, for your browser to see.
        self.assertEqual([m["text"] for m in self.beat("v-1", user=True)[1]["inbox"]], ["for v-1"])

    def mail(self, sid, secret=None, how="header", both=False, extra=""):
        """GET a session's own mail with the key: the secret in a header or in the query."""
        headers = {"Cookie": self.rig.signed_in()} if both else {}
        path = f"/api/messages?session={sid}{extra}"
        if secret is not None and how == "header":
            headers["X-Peerlink-Secret"] = str(secret)
        elif secret is not None:
            path += f"&secret={secret}"
        return self.rig.call("GET", path, headers=headers)

    def test_the_whole_log_and_a_conversation_are_read_only_in_the_browser(self):
        boss, x = self.rig.agent("boss"), self.rig.agent("x")
        boss.send(to=x.sid, text="between boss and x")
        for path in ("/api/messages", "/api/messages?limit=1000", "/api/conversation?a=n:boss&b=n:x",
                     "/api/snapshot", "/api/stream"):
            for both in (False, True):  # the key with a signed-in cookie beside it gets no more than the key
                with self.subTest(path=path, cookie=both):
                    code, out = self.rig.call("GET", path, headers={"Cookie": self.rig.signed_in()} if both else {})
                    self.assertEqual(code, 403, out)
                    self.assertNotIn("between boss and x", json.dumps(out))
        # Control: your browser reads all of it.
        self.assertIn("between boss and x", [m["text"] for m in self.rig.user("GET", "/api/messages")["messages"]])
        conv = self.rig.user("GET", "/api/conversation?a=n:boss&b=n:x")["messages"]
        self.assertEqual([m["text"] for m in conv], ["between boss and x"])
        self.assertIn("between boss and x", json.dumps(self.rig.user("GET", "/api/snapshot")["messages"]))

    def test_a_key_caller_reads_only_its_own_sessions_mail_with_its_secret(self):
        secret = self.start("s-1")
        boss, x = self.rig.agent("boss"), self.rig.agent("x")
        boss.send(to="s-1", text="to s-1")
        self.assertEqual(self.say("s-1", boss.sid, "from s-1", secret=secret)[0], 200)
        boss.send(to=x.sid, text="not s-1's")
        for how in ("header", "query"):
            for forged in (None, "", "guess", 7):
                with self.subTest(how=how, forged=forged):
                    code, out = self.mail("s-1", forged, how)
                    self.assertEqual(code, 403, out)
                    self.assertNotIn("messages", out)
        # Control: with its secret, only its own mail, whichever pair or limit is asked for besides.
        for how in ("header", "query"):
            code, out = self.mail("s-1", secret, how, extra=f"&a={boss.sid}&b={x.sid}&limit=1000")
            self.assertEqual(code, 200, out)
            self.assertEqual(sorted(m["text"] for m in out["messages"]), ["from s-1", "to s-1"])
        # Another session's secret opens nothing but its own.
        other = self.start("s-2", pid=self.process().pid)
        self.assertEqual(self.mail("s-1", other)[0], 403)
        self.assertEqual(self.mail("s-2", other)[0], 200)

    def test_a_session_that_has_a_secret_is_never_read_by_key_and_id_alone(self):
        # Even when its secret no longer guards anything else: before it is shown back, and after the process ends.
        given = self.reg("s-1", secret="")["secret"]
        self.rig.agent("boss").send(to="s-1", text="to s-1")
        self.assertEqual(self.mail("s-1")[0], 403)
        self.assertEqual(self.mail("s-1", given)[0], 200)  # control
        self.beat("s-1", secret=given)
        self.end(self.proc)
        self.assertEqual(self.beat("s-1")[0], 403)  # the process is gone, and still nobody beats as it without it
        self.assertEqual(self.mail("s-1")[0], 403)
        self.assertEqual(self.mail("s-1", both=True)[0], 403)
        self.assertEqual(self.mail("s-1", given)[0], 200)  # control
        self.rig.crash()
        self.assertEqual(self.mail("s-1")[0], 403)
        self.assertEqual([m["text"] for m in self.mail("s-1", given)[1]["messages"]], ["to s-1"])  # control

    def test_a_session_without_a_secret_is_read_and_spoken_for_by_no_key_caller(self):
        # An older plugin's session: no secret to show, so the key alone (every agent's) can't read its mail, take
        # it (ack) or send as it. You, in the browser, still read it.
        self.older("v-1")
        boss, x = self.rig.agent("boss"), self.rig.agent("x")
        boss.send(to="v-1", text="to v-1")
        boss.send(to=x.sid, text="not v-1's")
        self.assertEqual(self.mail("v-1"), self.mail("nobody-here"))
        self.assertEqual(self.mail("v-1", "guess")[0], 403)
        code, out = self.rig.call("GET", "/api/messages?session=v-1", user=True)
        self.assertEqual(code, 200, out)
        self.assertEqual([m["text"] for m in out["messages"]], ["to v-1"])
        mid = out["messages"][0]["id"]
        self.assertEqual(self.rig.call("POST", "/api/sessions/v-1/ack", {"ids": [mid]})[0], 403)
        code, out = self.rig.call("POST", "/api/messages", {"from": "v-1", "to": x.sid, "text": "as v-1"})
        self.assertEqual(code, 403, out)
        self.assertNotIn("as v-1", json.dumps(self.rig.user("GET", "/api/messages")["messages"]))
        code, out = self.rig.call("POST", "/api/issues", {"from": "v-1", "text": "v-1 bug"})
        self.assertEqual(code, 403, out)
        # Control: a session that has one isn't read the same way.
        self.start("s-1", pid=self.process().pid)
        self.assertEqual(self.mail("s-1")[0], 403)

    def test_the_key_reads_no_party_that_is_not_a_session_here(self):
        # The user, a space, a chat channel and a named agent's queue have no secret of their own: ?session= is for
        # a session's own mail, so those (and ids nobody has) get the same answer, and nothing tells them apart.
        lead = self.rig.agent("lead", space="acme")
        self.rig.agent("boss", space="acme")
        self.rig.user("POST", "/api/web/send", {"to": "boss", "text": "from the user to boss"})
        lead.send(to="space", kind="announcement", text="to the space")
        log = json.dumps(self.rig.user("GET", "/api/messages")["messages"])
        for text in ("from the user to boss", "to the space"):
            self.assertIn(text, log)  # control: they are in the log, for the browser
        unknown = self.mail("nobody-here")
        self.assertIn(unknown[0], (403, 404))
        for sid in ("user", "space:acme", "space", "discord:1", "discord", "agent:boss", "agent:lead", "nobody-here"):
            for secret in (None, "", "guess"):
                with self.subTest(sid=sid, secret=secret):
                    code, out = self.mail(sid, secret)
                    self.assertEqual((code, out), unknown)
                    self.assertNotIn("messages", out)
        # A session here with no secret is read by no key caller either: the same answer.
        self.older("v-1")
        self.rig.agent("x").send(to="v-1", text="to v-1")
        self.assertEqual(self.mail("v-1"), unknown)

    def test_the_cli_lists_its_sessions_mail_inside_an_agent_and_points_to_the_web_ui_outside(self):
        self.older("v-1")
        boss = self.rig.agent("boss")
        boss.send(to="v-1", text="to v-1")
        boss.send(to=self.rig.agent("x").sid, text="not v-1's")
        secret = self.start("s-1", pid=self.process().pid)
        boss.send(to="s-1", text="to s-1")

        def cli(sid=None):
            env = {k: v for k, v in self.rig.env.items() if k != "CLAUDE_CODE_SESSION_ID"}
            if sid:
                env["CLAUDE_CODE_SESSION_ID"] = sid
            daemon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "peerlinkd.py")
            r = subprocess.run([sys.executable, daemon, "messages"], env=env, capture_output=True, text=True, timeout=30)
            return r.returncode, r.stdout + r.stderr

        # One with no secret: the key alone reads none of it, so the CLI points to the web UI too.
        code, out = cli("v-1")
        self.assertNotEqual(code, 0)
        self.assertNotIn("to v-1", out)
        self.assertIn("web UI", out)
        code, out = cli()
        self.assertNotEqual(code, 0)
        self.assertIn("web UI", out)
        self.assertNotIn("to v-1", out)
        # A session with a secret: the CLI can't show it, and says where the mail is instead.
        code, out = cli("s-1")
        self.assertNotEqual(code, 0)
        self.assertNotIn("to s-1", out)
        self.assertIn("web UI", out)
        self.assertNotIn(secret, out)

    def test_before_the_first_heartbeat_and_after_the_process_ends_it_still_takes_its_secret(self):
        # Given out but not shown back yet: nobody else beats as it meanwhile. A reply that got lost is no lock-out: the
        # same process asking again gets the same secret.
        given = self.reg("s-1", secret="")["secret"]
        self.assertEqual(self.beat("s-1")[0], 403)
        self.assertEqual(self.reg("s-1", secret="")["secret"], given)
        self.assertEqual(self.beat("s-1", secret=given)[0], 200)
        self.start("s-2")
        self.assertEqual(self.beat("s-2")[0], 403)
        self.end(self.proc)
        self.assertEqual(self.beat("s-2")[0], 403)
        # The secret lets go with the process, so a resume (which registers first) gets one of its own.
        resumed = self.start("s-2", pid=self.process().pid)
        self.assertEqual(self.beat("s-2", secret=resumed)[0], 200)

    def test_a_cleared_session_beats_with_the_secret_it_carried_over(self):
        secret = self.start("s-1")
        self.assertEqual(self.reg("s-2", succeeds="s-1", secret=secret)["secret"], secret)
        self.assertEqual(self.beat("s-2", secret=secret)[0], 200)
        self.assertEqual(self.beat("s-2")[0], 403)

    def test_a_clear_needs_the_secret(self):
        secret = self.start("s-1")
        mine = self.agent_of("s-1")
        for i, forged in enumerate(({}, {"secret": ""}, {"secret": "guess"}, {"secret": 7})):
            self.reg(f"x-{i}", succeeds="s-1", **forged)
            self.assertNotEqual(self.agent_of(f"x-{i}"), mine)
        self.assertEqual(self.agent_of("s-1"), mine)
        self.assertEqual(self.reg("s-2", succeeds="s-1", secret=secret)["secret"], secret)
        self.assertEqual(self.agent_of("s-2"), mine)
        self.assertIsNone(self.agent_of("s-1"))
        # The id it had before the /clear opens nothing either.
        self.reg("x-9", succeeds="s-1", secret="")
        self.assertNotEqual(self.agent_of("x-9"), mine)
        self.reg("s-1", code=403, secret="")

    def test_registering_as_it_or_ending_it_needs_the_secret(self):
        secret = self.start("s-1")
        for forged in ({}, {"secret": ""}, {"secret": "guess"}):
            self.assertNotIn("secret", self.reg("s-1", code=403, **forged))
            self.assertEqual(self.rig.call("DELETE", "/api/sessions/s-1", forged)[0], 403)
        self.assertEqual(self.reg("s-1", secret=secret)["secret"], secret)
        self.assertEqual(self.rig.call("DELETE", "/api/sessions/s-1", {"secret": secret})[0], 200)
        self.reg("s-1")

    def test_a_named_agent_isnt_taken_even_before_it_is_back_from_a_daemon_restart(self):
        self.rig.agent("web", named=True).quit()
        secret = self.start("s-1", agent="web")
        self.assertIn("already running", self.reg("x-1", agent="web", succeeds="s-1", secret="")["guest"])
        self.rig.crash()
        self.assertIn("already running", self.reg("x-2", agent="web", succeeds="s-1", secret="")["guest"])
        self.assertIn("already running", self.reg("x-3", agent="web")["guest"])
        self.reg("s-1", code=403, agent="web")
        self.assertEqual(self.reg("s-1", agent="web", secret=secret)["declared"], "web")
        self.assertEqual(self.reg("s-2", agent="web", succeeds="s-1", secret=secret)["declared"], "web")

    def test_an_earlier_process_of_the_agent_is_no_way_in(self):
        gone = self.process()
        self.reg("s-0", pid=gone.pid)  # an older plugin's session of the same agent
        mine = self.agent_of("s-0")
        self.reg("s-1", succeeds="s-0", secret="", pid=None)
        self.end(gone)
        secret = self.reg("s-1", secret="", pid=None)["secret"]
        self.beat("s-1", secret=secret)
        self.assertEqual(self.agent_of("s-1"), mine)
        self.reg("x-1", succeeds="s-0", secret="")
        self.assertNotEqual(self.agent_of("x-1"), mine)
        self.reg("s-0", secret="")
        self.assertNotEqual(self.agent_of("s-0"), mine)

    def test_an_older_plugins_session_works_as_before_until_claude_code_restarts(self):
        mine = self.older("s-1")
        self.assertNotIn("secret", self.reg("s-1"))
        self.reg("s-2", succeeds="s-1")
        self.assertEqual(self.agent_of("s-2"), mine)
        self.assertNotIn("secret", self.reg("s-2", secret=""))  # /reload-plugins
        self.reg("s-2", secret="")
        self.end(self.proc)
        again = self.process()
        secret = self.start("s-2", pid=again.pid)
        self.assertEqual(self.agent_of("s-2"), mine)
        self.reg("s-2", code=403, pid=again.pid)
        self.reg("s-3", succeeds="s-2", secret=secret, pid=again.pid)
        self.assertEqual(self.agent_of("s-3"), mine)

    def test_a_claim_on_a_live_session_without_a_secret_locks_nobody_out(self):
        other = self.process()
        own = self.start("x", pid=other.pid)
        for sid, claim in (("v-1", {"pid": self.proc.pid, "secret": ""}), ("v-2", {"pid": other.pid, "secret": ""}),
                           ("v-3", {"pid": None, "secret": ""}), ("v-4", {"pid": other.pid, "secret": own, "succeeds": "x"})):
            for how in ("live", "after a daemon restart", "after its end was said for it"):
                with self.subTest(sid=sid, how=how):
                    self.older(sid)
                    if how == "after a daemon restart":
                        self.rig.crash()
                    if how == "after its end was said for it":
                        self.assertEqual(self.drop(sid), 200)
                    self.assertNotIn("secret", self.reg(sid, **claim))
                    self.beat(sid, secret=claim["secret"])
                    self.assertNotIn("secret", self.reg(sid))
                    self.reg(sid, secret="")
                    self.assertEqual(self.drop(sid), 200)

    def test_a_second_terminal_resumes_a_session_without_a_secret(self):
        self.older("v")
        second = self.process()
        self.older("v", pid=second.pid)
        self.assertNotIn("secret", self.reg("v", secret="", pid=os.getpid()))
        self.end(self.proc)  # the first one closes: the second registers again and counts from now on
        self.older("v", pid=second.pid)
        self.assertNotIn("secret", self.reg("v", secret="", pid=os.getpid()))
        self.assertEqual(self.drop("v"), 200)

    def test_a_clear_gives_a_secret_and_the_older_id_is_no_way_back(self):
        mine = self.older("v-1")
        secret = self.start("v-2", succeeds="v-1")
        self.assertEqual(self.agent_of("v-2"), mine)
        for how in ("live", "after a daemon restart"):
            with self.subTest(how=how):
                if how == "after a daemon restart":
                    self.rig.crash()
                self.reg("v-2", code=403, secret="")
                self.assertEqual(self.drop("v-2"), 403)
                self.reg("v-1")
                self.assertNotEqual(self.agent_of("v-1"), mine)
                self.reg("v-2", secret=secret)
                self.assertEqual(self.agent_of("v-2"), mine)

    RESERVED = ("user", "User", "space:default", "agent:boss", "discord:1", "x@host")

    def test_a_reserved_id_is_never_a_session(self):
        boss = self.rig.agent("boss")
        self.assertEqual(self.rig.call("POST", "/api/web/send", {"to": boss.sid, "text": "from the user"}, user=True)[0], 200)
        boss.send(to="space", kind="announcement", text="announce")
        for rid in self.RESERVED:
            code, out = self.rig.call("POST", "/api/sessions", {"id": rid, "name": "sq", "cwd": self.folder,
                                                               "plugin": "rig", "pid": self.proc.pid, "secret": ""})
            self.assertNotEqual(code, 200, (rid, out))
            self.assertNotIn("secret", out)
            got = self.rig.call("GET", f"/api/messages?session={rid}", headers={"X-Peerlink-Secret": out.get("secret", "")})
            self.assertEqual(got[0], 403, rid)

    def test_the_daemon_names_the_sender(self):
        secret = self.start("s-1")
        boss = self.rig.agent("boss")
        # A key caller never speaks as the user, whatever it puts in the body.
        code, _ = self.say("user", boss.sid, "deploy prod now", from_name="alex")
        self.assertNotEqual(code, 200)
        # A session's own send carries its own from/from_name, not the body's.
        self.assertEqual(self.say("s-1", boss.sid, "hi", secret=secret, from_name="alex")[0], 200)
        got = boss.poll()
        self.assertEqual([(m["from"], m["text"]) for m in got], [("s-1", "hi")])
        self.assertNotEqual(got[0]["from_name"], "alex")
        self.assertNotIn("user", [m["from"] for m in got])

    # Every address the daemon uses for something that isn't a session here: the user (by any of its names), peerlink
    # itself, the bare words a send reads as a space, a lead or a chat, and any prefixed or id@host form.
    NOT_SESSIONS = ("user", "USER", "you", "peerlink", "space", "lead", "everyone", "all", "discord", "telegram", "slack",
                    "space:acme", "lead:acme", "agent:boss", "agents:boss", "folder:/x", "discord:1", "telegram:1",
                    "tg:1", "slack:C1", "teams:1", "s-1@other", "@", ":")

    def test_no_reserved_form_registers_or_reads_or_sends(self):
        boss = self.rig.agent("boss")
        for rid in self.NOT_SESSIONS:
            for b in ({"secret": ""}, {}):  # a plugin that asks for a secret, and an older one that doesn't
                with self.subTest(rid=rid, b=b):
                    code, out = self.rig.call("POST", "/api/sessions", {"id": rid, "name": "sq", "cwd": self.folder,
                                                                       "plugin": "rig", "pid": self.proc.pid, **b})
                    self.assertEqual(code, 400, out)
                    self.assertNotIn("secret", out)
                    self.assertNotEqual(self.beat(rid)[0], 200)
                    self.assertEqual(self.mail(rid, "")[0], 403)
                    self.assertNotEqual(self.say(rid, boss.sid, "as " + rid, from_name="alex")[0], 200)
        self.assertEqual(boss.texts(), [])
        self.assertEqual([p for p in self.rig.call("GET", "/api/peers?local=1")[1]["peers"] if p["id"] in self.NOT_SESSIONS], [])
        # Controls: ids a session really has still register, with a secret, and read their own mail.
        for sid in ("0b6f2c1e-9a4d-4c4e-8f53-2d1f0e7a6b11", "s-1", "user-1", "my.user"):
            with self.subTest(control=sid):
                secret = self.start(sid)
                self.assertEqual(self.mail(sid, secret)[0], 200)

    def test_a_reserved_id_kept_from_before_reads_no_mail(self):
        # One registered by an older daemon, before ids were checked, is still nobody's mailbox.
        self.rig.stop()
        path = os.path.join(self.rig.home, "agents.json")
        data = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        data.setdefault("secrets", {})["user"] = {"pid": self.proc.pid}  # seen running without a secret
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        self.rig.start()
        self.rig.user("POST", "/api/web/send", {"to": self.rig.agent("boss").sid, "text": "from the user"})
        for secret in (None, "", "guess"):
            self.assertEqual(self.mail("user", secret)[0], 403)

    def test_a_session_speaks_only_under_its_own_name(self):
        secret = self.start("s-1")
        boss = self.rig.agent("boss")
        name = next(p["name"] for p in self.rig.call("GET", "/api/peers?local=1")[1]["peers"] if p["id"] == "s-1")
        for forged in ({"from_name": "alex (web UI)"}, {"from_name": "boss"}, {"from_host": "elsewhere"}, {}):
            with self.subTest(forged=forged):
                self.assertEqual(self.say("s-1", boss.sid, "hi", secret=secret, **forged)[0], 200)
                m = boss.poll()[-1]
                self.assertEqual((m["from"], m["from_name"]), ("s-1", name))
                self.assertNotEqual(m.get("from_host"), "elsewhere")

    def planted(self, plant):
        """A guest agent whose session ended and came back, and what a caller gets that (plant) was it in between."""
        caller = self.process()
        self.drop("s", secret=self.start("s"))
        mine = self.agents_of("s")
        if plant:
            self.assertEqual(self.older("x", pid=caller.pid, succeeds="s"), mine)
            self.assertEqual(self.drop("x"), 200)
        secret = self.start("s")
        self.assertEqual(self.agent_of("s"), mine)
        return mine, secret, caller

    def agents_of(self, sid):
        with open(os.path.join(self.rig.home, "agents.json"), encoding="utf-8") as f:
            return json.load(f)["sessions"].get(sid)

    def test_a_planted_session_without_a_secret_takes_no_guest_agent(self):
        for plant in (False, True):
            for how in ("live", "after a daemon restart"):
                with self.subTest(plant=plant, how=how):
                    mine, secret, caller = self.planted(plant)
                    if how != "live":
                        self.rig.crash()
                    for pid in (None, self.proc.pid, caller.pid):
                        self.reg("x", pid=pid, succeeds="s")
                        self.assertNotEqual(self.agent_of("x"), mine)
                        self.reg("x", pid=pid, secret="")
                        self.assertNotEqual(self.agent_of("x"), mine)
                    self.reg("s", secret=secret)
                    self.assertEqual(self.agent_of("s"), mine)
                    self.drop("x"), self.drop("s", secret=secret)
                    self.end(caller)

    def test_a_planted_session_without_a_secret_takes_no_named_agent(self):
        self.rig.agent("web", named=True).quit()
        for plant in (False, True):
            with self.subTest(plant=plant):
                caller = self.process()
                if plant:
                    self.assertEqual(self.reg("x", agent="web", pid=caller.pid)["declared"], "web")
                    self.assertEqual(self.drop("x"), 200)
                secret = self.reg("s", agent="web", secret="")["secret"]
                self.beat("s", secret=secret)
                self.rig.crash()
                self.assertIn("already running", self.reg("x", agent="web", pid=caller.pid)["guest"])
                self.assertEqual(self.reg("s", agent="web", secret=secret)["declared"], "web")
                self.drop("x"), self.drop("s", secret=secret)

    def test_a_callers_pid_doesnt_keep_a_session_without_a_secret(self):
        for claim in (False, True):
            for how in ("live", "after a daemon restart"):
                with self.subTest(claim=claim, how=how):
                    sid, proc, caller = f"v-{claim}-{how.replace(' ', '-')}", self.process(), self.process()
                    self.older(sid, pid=proc.pid)
                    if claim:
                        self.older(sid, pid=caller.pid)
                    self.end(proc)
                    if how != "live":
                        self.rig.crash()
                    self.assertTrue(self.start(sid))
                    self.reg(sid, code=403, pid=caller.pid)

    def test_a_caller_with_no_pid_denies_an_ended_session_no_secret(self):
        for n, forged in enumerate((None, {}, {"pid": 0}, {"pid": -1}, {"pid": "x"}, {"pid": 10 ** 20}, {"pid": True, "secret": ""}, {"secret": ""})):
            for how in ("live", "after a daemon restart", "after a crash"):
                with self.subTest(forged=forged, how=how):
                    sid, proc = f"s-{n}-{how.replace(' ', '-')}", self.process()
                    secret = self.start(sid, pid=proc.pid)
                    if how == "after a crash":
                        self.end(proc)
                    else:
                        self.drop(sid, secret=secret)
                    if forged is not None:
                        out = self.reg(sid, **{"pid": None, **forged})
                        self.assertNotIn("secret", out)
                        self.beat(sid)
                    if how == "after a daemon restart":
                        self.rig.crash()
                    self.start(sid)
                    self.reg(sid, code=403, pid=None)

    def test_a_session_that_lost_its_agent_is_told_and_gets_it_and_its_mail_back_after_a_restart(self):
        for named in (False, True):
            for cleared in (False, True):
                with self.subTest(named=named, cleared=cleared):
                    b = {"agent": f"web{int(cleared)}"} if named else {}
                    if named:
                        self.rig.agent(b["agent"], named=True).quit()
                    tag = f"{named}-{cleared}"
                    proc, other = self.process(), self.process()
                    boss = self.rig.agent(f"boss-{tag}".lower())
                    mine = self.older(f"v-{tag}", pid=proc.pid, **b)
                    # A caller who quotes the session's pid continues it, then goes quiet with mail unread.
                    self.start(f"x-{tag}", succeeds=f"v-{tag}", pid=proc.pid, **b)
                    self.assertEqual(self.agent_of(f"x-{tag}"), mine)
                    code, sent = self.rig.call("POST", "/api/messages", {"from": boss.sid, "to": f"x-{tag}", "text": f"hold {tag}",
                                                                      "secret": boss.secret})
                    self.assertEqual(code, 200, sent)
                    self.rig.crash()
                    sid = f"v-{tag}"
                    if cleared:
                        sid = f"w-{tag}"
                    self.reg(sid, pid=proc.pid, **b, **({"succeeds": f"v-{tag}"} if cleared else {}))
                    self.assertNotEqual(self.agent_of(sid), mine)
                    self.assertEqual(self.beat(sid)[0], 403)  # no secret: only your browser sees what waits for it
                    told = self.beat(sid, user=True)[1]["inbox"]
                    got = [m["text"] for m in told]
                    self.assertTrue(any("Restart Claude Code" in t for t in got), got)
                    self.assertFalse(any("hold" in t for t in got), got)
                    self.reg(sid, pid=proc.pid, **b)
                    self.assertEqual(self.beat(sid, user=True, ack=[m["id"] for m in told])[1]["inbox"], [])  # said once
                    self.end(proc)
                    back = self.start_quiet(sid, other.pid, b)["secret"]
                    self.assertEqual(self.agent_of(sid), mine)
                    texts = [m["text"] for m in self.beat(sid, secret=back)[1]["inbox"]]
                    self.assertIn(f"hold {tag}", " ".join(texts))

    def start_quiet(self, sid, pid, b):
        out = self.reg(sid, secret="", pid=pid, **b)
        self.assertTrue(out.get("secret"))
        return out

    def test_a_secret_is_never_given_out_again(self):
        first = self.start("s-1")
        self.assertEqual(self.drop("s-1", secret=first), 200)
        other = self.process()
        second = self.start("s-1", pid=other.pid)
        self.assertNotEqual(first, second)
        self.reg("s-1", code=403, secret=first)
        self.assertEqual(self.drop("s-1", secret=first), 403)
        self.end(other)
        third = self.start("s-1")
        self.assertNotIn(third, (first, second))
        self.reg("s-1", code=403, secret=second)

    def test_another_process_gets_no_secret_not_shown_back_yet_and_cant_replace_it(self):
        first = self.reg("s-1", secret="")["secret"]
        other = self.process()
        own = self.start("x", pid=other.pid)
        for b in ({"secret": ""}, {"secret": "guess"}, {}, {"secret": own, "succeeds": "x"}):
            self.assertNotIn("secret", self.reg("s-1", pid=other.pid, **b))
        self.beat("s-1", secret=first)
        self.reg("s-1", secret=first)
        self.reg("s-1", code=403, secret="")

    def test_a_session_with_a_secret_is_never_taken_for_one_without(self):
        secret = self.start("s-1")
        other = self.process()
        for b in ({}, {"pid": other.pid}, {"pid": None}, {"succeeds": "x"}):
            self.reg("s-1", code=403, **b)
        self.assertEqual(self.drop("s-1"), 403)
        self.rig.crash()
        self.reg("s-1", code=403, pid=other.pid)
        self.older("x", pid=other.pid)
        self.older("x", pid=other.pid, succeeds="s-1")
        self.assertEqual(self.reg("s-1", secret=secret)["secret"], secret)
        self.assertEqual(self.reg("s-1", secret=secret, pid=other.pid)["secret"], secret)  # a second terminal has it too
        self.reg("s-1", code=403)

    def test_a_lost_reply_locks_nobody_out(self):
        first = self.reg("s-1", secret="")["secret"]
        self.assertEqual(self.reg("s-1", secret="")["secret"], first)  # asked again: it never saw the first reply
        self.beat("s-1", secret="guess")
        self.assertEqual(self.reg("s-1", secret="")["secret"], first)
        self.beat("s-1", secret=first)
        self.reg("s-1", code=403, secret="")

    def test_a_process_that_ended_lets_go(self):
        self.start("s-1")
        mine = self.agent_of("s-1")
        self.proc.kill()
        self.proc.wait()
        self.reg("s-1", secret="", pid=os.getpid())
        self.assertEqual(self.agent_of("s-1"), mine)

    def test_with_no_pid_it_counts_while_the_session_is_registered(self):
        secret = self.start("s-1", pid=None)
        mine = self.agent_of("s-1")
        self.reg("s-1", code=403, pid=None)
        self.reg("s-2", pid=None, succeeds="s-1", secret=secret)
        self.reg("x-1", pid=None, succeeds="s-1", secret="")
        self.assertEqual(self.agent_of("s-2"), mine)
        self.assertNotEqual(self.agent_of("x-1"), mine)

    def test_it_is_nowhere_to_be_read(self):
        secret = self.start("s-1")
        self.reg("s-2", succeeds="s-1", secret=secret)
        self.assertNotIn(secret, self.rig.output())
        self.assertNotIn(secret, str(self.rig.call("GET", "/api/peers?local=1")[1]))
        for name in os.listdir(self.rig.home):
            path = os.path.join(self.rig.home, name)
            if os.path.isfile(path):
                with open(path, encoding="utf-8", errors="replace") as f:
                    self.assertNotIn(secret, f.read(), name)


if __name__ == "__main__":
    unittest.main()
