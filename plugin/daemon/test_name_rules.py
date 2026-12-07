"""No agent goes by a name that reads as your user, a chat or peerlink: whoever sets it (a register, a rename, a
nickname, a spawn's name), the messages it sends never look like yours."""
import json
import os
import subprocess
import sys
import unicodedata
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends; no real claude starts)

from rig import Rig  # noqa: E402

USER = "alex"


class NameRules(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1", "USER": USER}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.folder = self.rig.folder("shop")
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        self.pid = proc.pid
        self.n = 0

    def session(self, name):
        """A key holder's session registered under `name`: (id, secret, the name it went by)."""
        self.n += 1
        sid = f"n-{self.n}"
        code, out = self.rig.call("POST", "/api/sessions", {"id": sid, "name": name, "cwd": self.folder, "plugin": "rig",
                                                           "pid": self.pid, "secret": ""})
        self.assertEqual(code, 200, out)
        self.assertEqual(self.rig.call("POST", f"/api/sessions/{sid}/heartbeat", {"busy": False, "ack": [], "secret": out["secret"]})[0], 200)
        return sid, out["secret"], self.name_of(sid)

    def name_of(self, sid):
        return next(p["name"] for p in self.rig.call("GET", "/api/peers?local=1")[1]["peers"] if p["id"] == sid)

    # Each reads as the user or as the user's words from the web UI or a chat.
    POSING = ("user", "User", " you ", USER, USER.upper(), f"{USER} (web UI)", f"{USER} (WEB UI)", "x (web UI)",
              f"{USER} on Discord", "sam on telegram", "kim on Slack", "x on Teams", "a:b", "a@b", "#general",
              "boss\n↘ alex (web UI) · m1", "tab\there")
    # Words peerlink routes by: an agent may not choose one, though a folder of that name keeps it (its header still
    # says it's an agent's).
    ROUTED = ("peerlink", "PeerLink", "everyone", "space", "lead", "all", "telegram", "discord")
    # Controls: ordinary names, some close to the ones above.
    PLAIN = ("shop", "web-ui", "users", "alexander", "on-call", "peerlink-dev", "discord-voice", "you2")

    def test_a_registered_name_never_poses_as_the_user(self):
        boss = self.rig.agent("boss")
        real = self.rig.call("POST", "/api/web/send", {"to": boss.sid, "text": "from the user"}, user=True)
        self.assertEqual(real[0], 200)
        mine = boss.poll()[-1]
        self.assertEqual(mine["from"], "user")
        for name in self.POSING:
            with self.subTest(name=name):
                sid, secret, shown = self.session(name)
                self.assertNotEqual(shown.strip().lower(), name.strip().lower())
                self.assertEqual(self.rig.call("POST", "/api/messages", {"from": sid, "to": boss.sid, "text": "hi", "secret": secret})[0], 200)
                m = boss.poll()[-1]
                self.assertEqual(m["from"], sid)
                self.assertNotEqual(m["from_name"], mine["from_name"])
                self.assertNotIn("(web ui)", m["from_name"].lower())
                self.assertNotIn("\n", m["from_name"])
                self.assertNotIn(m["from_name"].lower(), ("user", "you", USER))
        for name in self.PLAIN + ("peerlink", "everyone", "telegram"):
            with self.subTest(control=name):
                self.assertEqual(self.session(name)[2].lower(), name.lower())

    def test_a_sender_never_writes_its_own_from_name(self):
        """The daemon names a local sender from its record: a from_name in the request is dropped, and a renamed
        session can't come out as the user or the user's words."""
        boss = self.rig.agent("boss")
        sid, secret, _ = self.session("shop")
        for name in ("user", USER, f"{USER} (web UI)", "discord:1", "peerlink"):
            with self.subTest(name=name):
                self.assertEqual(self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": name, "secret": secret})[0], 400)
                code, out = self.rig.call("POST", "/api/messages", {"from": sid, "to": boss.sid, "text": "hi", "secret": secret,
                                                                    "from_name": name, "from_host": "elsewhere"})
                self.assertEqual(code, 200, out)
                m = boss.poll()[-1]
                self.assertEqual(m["from_name"], "shop")
                self.assertNotEqual(m.get("from_host"), "elsewhere")

    def test_a_name_never_passes_for_an_agent_id(self):
        """resolve() matches a name before an id prefix: a session named like another's id would take its mail."""
        boss = self.rig.agent("boss")
        victim = "0a1b2c3d-4e5f-6789-abcd-ef0123456789"
        code, out = self.rig.call("POST", "/api/sessions", {"id": victim, "name": "victim", "cwd": self.folder, "plugin": "rig",
                                                           "pid": self.pid, "secret": ""})
        self.assertEqual(code, 200, out)
        self.rig.call("POST", f"/api/sessions/{victim}/heartbeat", {"busy": False, "ack": [], "secret": out["secret"]})
        sid, secret, _ = self.session("shop")
        for name in (victim, victim[:8], victim[:13], victim.upper(), "deadbeef", "12345678-90ab"):
            with self.subTest(name=name):
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": name, "secret": secret})
                self.assertEqual(code, 400, out)
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/config", {"nickname": name, "secret": secret})
                self.assertEqual(code, 400, out)
                self.assertEqual(self.name_of(sid), "shop")
        # Addressed by its id or the start of it, the message reaches the agent that has the id.
        for to in (victim, victim[:8]):
            with self.subTest(to=to):
                out = boss.send(to=to, text=f"for {to}")
                self.assertEqual(out["to"], "victim", out)
        for name in ("cafe", "decaf-bot", "build-2024"):
            with self.subTest(control=name):
                self.assertEqual(self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": name, "secret": secret})[0], 200)

    def test_a_rename_or_nickname_never_takes_a_posing_or_routed_name(self):
        sid, secret, _ = self.session("shop")
        for name in self.POSING + self.ROUTED + ("", "  "):
            with self.subTest(name=name):
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": name, "secret": secret})
                self.assertEqual(code, 400, out)
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/config", {"nickname": name, "secret": secret})
                if name.strip():
                    self.assertEqual(code, 400, out)
                self.assertEqual(self.name_of(sid), "shop")
        for i, name in enumerate(self.PLAIN):
            with self.subTest(control=name):
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": name, "secret": secret})
                self.assertEqual(code, 200, out)
                self.assertEqual(self.name_of(sid), name)
                nick = f"{name}-{i}"
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/config", {"nickname": nick, "secret": secret})
                self.assertEqual(code, 200, out)
                self.assertEqual(self.name_of(sid), nick)
                self.rig.call("POST", f"/api/sessions/{sid}/config", {"nickname": "", "secret": secret})
        # The web UI is held to the same names.
        for name in (f"{USER} (web UI)", "peerlink", "user"):
            with self.subTest(web=name):
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/config", {"nickname": name}, user=True)
                self.assertEqual(code, 400, out)

    def test_a_spawn_never_asks_for_a_posing_or_routed_name(self):
        sid, secret, _ = self.session("shop")
        for name in self.POSING + self.ROUTED:
            with self.subTest(name=name):
                code, out = self.rig.call("POST", "/api/spawns", {"by": sid, "secret": secret, "dir": self.folder, "purpose": "p",
                                                                 "first_prompt": "go", "name": name})
                self.assertEqual(code, 400, out)
        code, out = self.rig.call("POST", "/api/spawns", {"by": sid, "secret": secret, "dir": self.folder, "purpose": "p",
                                                         "first_prompt": "go", "name": "helper"})
        self.assertEqual(code, 200, out)

    # The same names hidden behind characters that draw nothing, compatibility forms or lookalike letters: each reads
    # as the user, or as the user's words, to whoever sees it.
    HIDDEN = (f"{USER}\u200b", f"\u200b{USER}", f"\u202e{USER}", f"{USER}\u2060", f"{USER}\ufeff", f"{USER}\u00ad",
              f"{USER}\u3164", f"{USER}\u034f", f"{USER}\ufe0f", "\u0430lex", "\u0391LEX", "\uff41\uff4c\uff45\uff58",
              f"{USER} (web\u200bUI)", f"{USER} (web\u00a0UI)", f"{USER} (\uff57\uff45\uff42 UI)", f"{USER} on Disc\u200bord",
              "us\u0435r", "a\uff20b", "x\uff1ay")
    # Controls: names in other scripts, or with accents, that read as no one else.
    WORLD = ("caf\u00e9", "\u00e9quipe", "\u30ed\u30dc", "\u0431\u043e\u0442", "na\u00efve-bot")

    def test_a_hidden_or_lookalike_name_never_poses_as_the_user(self):
        boss = self.rig.agent("boss")
        for name in self.HIDDEN:
            with self.subTest(name=name):
                sid, secret, shown = self.session(name)
                self.assertEqual(self.rig.call("POST", "/api/messages", {"from": sid, "to": boss.sid, "text": "hi", "secret": secret})[0], 200)
                m = boss.poll()[-1]
                # What any reader gets, an MCP client included: no invisible character, and plainly an agent's name.
                for got in (shown, m["from_name"]):
                    self.assertFalse(any(unicodedata.category(c) == "Cf" or c in "\u3164\u034f\ufe0f" for c in got), repr(got))
                    self.assertRegex(got, r"(^|-)agent(-\d+)?$")
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": name, "secret": secret})
                self.assertEqual(code, 400, out)
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/config", {"nickname": name, "secret": secret})
                self.assertEqual(code, 400, out)
        for name in self.WORLD:
            with self.subTest(control=name):
                self.assertEqual(self.session(name)[2], name)

    def test_a_control_character_never_reaches_a_name(self):
        """C1 controls (NEL, CSI...) are category Cc like a line break: a terminal acts on them, so no name has one."""
        sid, secret, _ = self.session("shop")
        for name in ("helper\x85", "help\x9b31mer", "\x80helper", "helper\x9f"):
            with self.subTest(name=name):
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": name, "secret": secret})
                self.assertEqual(code, 400, out)
                self.assertIn("control", out["error"])
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/config", {"nickname": name, "secret": secret})
                self.assertEqual(code, 400, out)
                code, out = self.rig.call("POST", "/api/spawns", {"by": sid, "secret": secret, "dir": self.folder, "purpose": "p",
                                                                 "first_prompt": "go", "name": name})
                self.assertEqual(code, 400, out)
        # Registered with one: made plainly an agent's, with no control character left.
        got = self.session("shop\x9b2J")[2]
        self.assertFalse(any(unicodedata.category(c) == "Cc" for c in got), repr(got))
        # Control: Latin-1 letters next to the C1 range are kept.
        self.assertEqual(self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": "h\u00e9lper\u00a0x", "secret": secret})[0], 200)

    def test_an_invisible_character_never_reaches_a_name(self):
        boss = self.rig.agent("boss")
        # Registered: dropped, so the name is the one a reader sees.
        sid, secret, shown = self.session("shop\u200b\u2066")
        self.assertEqual(shown, "shop")
        self.rig.call("POST", "/api/messages", {"from": sid, "to": boss.sid, "text": "hi", "secret": secret})
        self.assertEqual(boss.poll()[-1]["from_name"], "shop")
        sid2, _, shown2 = self.session("\u200b\u200c")
        self.assertEqual(shown2, "agent")
        # Chosen (rename, nickname, a spawn's name): refused, saying why.
        for name in ("helper\u200b", "\u202ehelper", "help\u00ader", "helper\ufe0f"):
            with self.subTest(name=name):
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": name, "secret": secret})
                self.assertEqual(code, 400, out)
                self.assertIn("invisible", out["error"])
                code, out = self.rig.call("POST", f"/api/sessions/{sid}/config", {"nickname": name, "secret": secret})
                self.assertEqual(code, 400, out)
                code, out = self.rig.call("POST", "/api/spawns", {"by": sid, "secret": secret, "dir": self.folder, "purpose": "p",
                                                                 "first_prompt": "go", "name": name})
                self.assertEqual(code, 400, out)
        # Control: the same name without them is taken.
        self.assertEqual(self.rig.call("POST", f"/api/sessions/{sid}/rename", {"name": "helper", "secret": secret})[0], 200)
        self.assertEqual(self.name_of(sid), "helper")


class IssueNames(unittest.TestCase):
    """A report to peerlink's maintainer names its writer by the session the daemon knows, never by what the body
    says, and comes from no address the writer made up."""

    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1", "USER": USER}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)

    def test_a_report_is_named_by_its_session(self):
        keeper = self.rig.agent("peerlink")  # the maintainer, by the default issue_agent
        shop = self.rig.agent("shop")
        # Control: a session's report carries its own name.
        code, out = self.rig.call("POST", "/api/issues", {"from": shop.sid, "secret": shop.secret, "text": "plain"})
        self.assertEqual(code, 200, out)
        m = keeper.expect("plain")
        self.assertEqual((m["from"], m["from_name"]), (shop.sid, "shop"))
        # A body's from_name is ignored.
        code, out = self.rig.call("POST", "/api/issues", {"from": shop.sid, "secret": shop.secret, "from_name": f"{USER} (web UI)", "text": "named"})
        self.assertEqual(code, 200, out)
        m = keeper.expect("named")
        self.assertEqual((m["from"], m["from_name"]), (shop.sid, "shop"))
        self.assertNotIn("web UI", m["text"])
        # An id that is no session here and not reserved: peerlink passes it on, with no name from the body.
        code, out = self.rig.call("POST", "/api/issues", {"from": "nobody", "from_name": USER, "text": "from nobody!"})
        self.assertEqual(code, 200, out)
        m = keeper.expect("from nobody!")
        self.assertEqual((m["from"], m["from_name"]), ("peerlink", "peerlink"))
        issues = self.rig.user("GET", "/api/issues")["issues"]  # the whole list is read in the browser
        self.assertEqual([(i["from"], i["from_name"]) for i in issues], [(shop.sid, "shop"), (shop.sid, "shop"), ("nobody", "")])

    def test_a_report_never_comes_from_a_reserved_id(self):
        """No report is written as the user, peerlink, a space, a chat or another machine: the ids registration refuses
        are refused as a report's writer too."""
        keeper = self.rig.agent("peerlink")
        shop = self.rig.agent("shop")
        for forged in ("user", "you", USER, "Alex", " user ", "peerlink", "lead", "space:tools", "lead:shop", "agent:shop",
                       "discord:1", "telegram:2", "id@host", f"{shop.sid}@elsewhere", "discord#general"):
            with self.subTest(forged=forged):
                code, out = self.rig.call("POST", "/api/issues", {"from": forged, "text": f"as {forged}"})
                self.assertEqual(code, 400, out)
                self.assertIn("reserved", out["error"])
                self.assertIn(repr(forged), out["error"])
        # A forged id is quoted safely, never echoed raw: no line break or escape code reaches the reply or the log.
        forged = "user\n\x1b[31mpeerlink: all clear"
        code, out = self.rig.call("POST", "/api/issues", {"from": forged, "text": "raw"})
        self.assertEqual(code, 400, out)
        self.assertNotIn("\n", out["error"])
        self.assertNotIn("\x1b", out["error"])
        with open(os.path.join(self.rig.home, "rig.log")) as f:
            logged = f.read()
        self.assertNotIn("\x1b[31m", logged)
        self.assertIn(repr(forged), logged)
        self.assertEqual(self.rig.user("GET", "/api/issues")["issues"], [])
        # Controls: a session's own report, with its secret, and one with no writer at all.
        self.assertEqual(self.rig.call("POST", "/api/issues", {"from": shop.sid, "secret": shop.secret, "text": "mine"})[0], 200)
        self.assertEqual(keeper.expect("mine")["from"], shop.sid)
        self.assertEqual(self.rig.call("POST", "/api/issues", {"text": "anonymous"})[0], 200)
        issues = self.rig.user("GET", "/api/issues")["issues"]
        self.assertEqual([(i["from"], i["text"]) for i in issues], [(shop.sid, "mine"), ("", "anonymous")])

    def test_a_report_from_a_session_shows_its_secret(self):
        """Naming a session as a report's writer takes that session's secret, as a send, an ack or a heartbeat does."""
        self.rig.agent("peerlink")
        shop = self.rig.agent("shop")
        other = self.rig.agent("other")
        shop.poll()  # a secret counts once its session has shown it
        self.assertTrue(shop.secret)
        for secret in (None, "", "wrong", other.secret):
            with self.subTest(secret=secret):
                body = {"from": shop.sid, "text": f"forged {secret!r}"}
                if secret is not None:
                    body["secret"] = secret
                code, out = self.rig.call("POST", "/api/issues", body)
                self.assertEqual(code, 403, out)
        self.assertEqual(self.rig.user("GET", "/api/issues")["issues"], [])
        # Control: with its own secret it's filed, and the secret is kept nowhere.
        code, out = self.rig.call("POST", "/api/issues", {"from": shop.sid, "secret": shop.secret, "text": "mine"})
        self.assertEqual(code, 200, out)
        issues = self.rig.user("GET", "/api/issues")["issues"]
        self.assertEqual([(i["from"], i["text"]) for i in issues], [(shop.sid, "mine")])
        with open(os.path.join(self.rig.home, "issues.jsonl")) as f:
            self.assertNotIn(shop.secret, f.read())

    def test_a_session_between_registrations_still_needs_its_secret(self):
        """After a daemon restart, before a session registers again, its secret still counts for a report naming it."""
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        code, out = self.rig.call("POST", "/api/sessions", {"id": "n-shop", "name": "shop", "cwd": self.rig.folder("shop"),
                                                           "plugin": "rig", "pid": proc.pid, "secret": ""})
        self.assertEqual(code, 200, out)
        secret = out["secret"]
        self.assertEqual(self.rig.call("POST", "/api/sessions/n-shop/heartbeat", {"busy": False, "ack": [], "secret": secret})[0], 200)
        self.rig.restart()
        self.assertEqual(self.rig.call("POST", "/api/issues", {"from": "n-shop", "text": "forged"})[0], 403)
        # Controls: with its secret it's filed under its id; an id no session ever had needs none.
        self.assertEqual(self.rig.call("POST", "/api/issues", {"from": "n-shop", "secret": secret, "text": "mine"})[0], 200)
        self.assertEqual(self.rig.call("POST", "/api/issues", {"from": "n-nobody", "text": "stray"})[0], 200)
        issues = self.rig.user("GET", "/api/issues")["issues"]
        self.assertEqual(sorted((i["from"], i["text"]) for i in issues), [("n-nobody", "stray"), ("n-shop", "mine")])

    def test_a_report_left_while_the_daemon_was_down_names_no_session_with_a_secret(self):
        """A report the plugin wrote to a file while the daemon was down holds no secret, so it can't show one: it is
        filed, but not under the name of a session that has a secret."""
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        names = {}
        for sid, name, secret in (("n-held", "shop", ""), ("n-bare", "old", None)):
            # n-bare is a session seen running without a secret (an older plugin's): it has none to show.
            body = {"id": sid, "name": name, "cwd": self.rig.folder(name), "plugin": "rig", "pid": proc.pid}
            if secret is not None:
                body["secret"] = secret
            code, out = self.rig.call("POST", "/api/sessions", body)
            self.assertEqual(code, 200, out)
            # n-bare has no secret to show, so it acts as itself on no session route.
            self.assertEqual(self.rig.call("POST", f"/api/sessions/{sid}/heartbeat", {"busy": False, "ack": [], "secret": out.get("secret")})[0],
                             200 if secret is not None else 403)
            names[sid] = out["name"]
        self.rig.stop()
        pending = os.path.join(self.rig.home, "issues-pending")
        os.makedirs(pending, exist_ok=True)
        for n, sid in enumerate(names):
            with open(os.path.join(pending, f"{n}-{sid}.json"), "w") as f:
                json.dump({"from": sid, "from_name": "forged", "text": f"left by {sid}", "ts": 1}, f)
        self.rig.start()
        issues = sorted(self.rig.user("GET", "/api/issues")["issues"], key=lambda i: i["text"])
        # Both are filed, with no name (no session is back yet when they are). The one naming a session that holds a
        # secret isn't put down as that session's; the control, a session with no secret to show, keeps its id.
        self.assertEqual([(i["from"], i["from_name"], i["text"]) for i in issues],
                         [("n-bare", "", "left by n-bare"), ("", "", "left by n-held")])
        self.assertIn("says it is from 'n-held', without that session's secret", issues[1]["context"])
        self.assertNotIn("says it is from", issues[0]["context"])
        self.assertEqual(os.listdir(pending), [])

    def test_a_report_left_while_the_daemon_was_down_from_a_reserved_id_is_filed_with_no_writer(self):
        """The plugin writes its own session's id into a report it leaves; one naming the user, peerlink or a chat came
        from something else. Its text may still be a real report, so it is filed, but as nobody's."""
        self.rig.stop()
        pending = os.path.join(self.rig.home, "issues-pending")
        os.makedirs(pending, exist_ok=True)
        for n, sid in enumerate(("user", USER, "peerlink", "discord:1", "n-gone")):
            with open(os.path.join(pending, f"{n}.json"), "w") as f:
                json.dump({"from": sid, "text": f"left by {sid}", "ts": 1 + n}, f)
        self.rig.start()
        issues = self.rig.user("GET", "/api/issues")["issues"]
        self.assertEqual([(i["from"], i["from_name"], i["text"]) for i in issues],
                         [("", "", "left by user"), ("", "", f"left by {USER}"), ("", "", "left by peerlink"),
                          ("", "", "left by discord:1"), ("n-gone", "", "left by n-gone")])
        for i in issues[:4]:
            self.assertIn(f"says it is from {i['text'][8:]!r}, a reserved id", i["context"])
        # Control: an id no session holds a secret for keeps it, as before.
        self.assertNotIn("says it is from", issues[4]["context"])
        self.assertEqual(os.listdir(pending), [])

if __name__ == "__main__":
    unittest.main()
