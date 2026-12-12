"""After a reboot: the list of running agents, the one question to you, resuming only on your yes, and the opt-in
start at login. Run: python3 -m unittest discover -s plugin/daemon -k reboot"""
import json
import os
import sys
import tempfile
import time
import unittest
import uuid
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-reboot-test-"))

import peerlinkd as d  # noqa: E402
import reboot  # noqa: E402
from rig import Agent, Rig  # noqa: E402


SID = "5ad5fb3d-280a-400d-a0c1-c2b75da4f509"


def read(path):
    with open(path) as f:
        return f.read()


class RunningList(unittest.TestCase):
    NOW = 10_000.0

    def rec(self, sid, agent, seen_ago=1, **kw):
        return {"id": sid, "agent": agent, "name": agent, "cwd": f"/x/{agent}", "last_seen": self.NOW - seen_ago, **kw}

    def test_lists_live_agents_and_those_a_shutdown_may_have_ended(self):
        sessions = {"s1": self.rec("s1", "web"), "s2": self.rec("s2", "api", seen_ago=reboot.GRACE_S + 5)}
        left = {"s3": {**self.rec("s3", "ops"), "left": self.NOW - 20}, "s4": {**self.rec("s4", "old"), "left": self.NOW - reboot.GRACE_S - 1}}
        self.assertEqual([a["name"] for a in reboot.running(sessions, left, self.NOW)], ["ops", "web"])

    def test_leaves_out_terminated_agents_and_mcp_clients(self):
        sessions = {"s1": self.rec("s1", "web", terminate={"by": "you"}), "s2": self.rec("s2", "desk", plugin="peerlink-mcp 1.0"),
                    "s3": self.rec("s3", "api")}
        listed = reboot.running(sessions, {}, self.NOW, client=d.is_client)
        self.assertEqual([a["name"] for a in listed], ["api"])

    def test_one_entry_per_agent_its_newest_session(self):
        sessions = {"old": self.rec("old", "web", seen_ago=60), "new": self.rec("new", "web", seen_ago=2)}
        self.assertEqual([a["sid"] for a in reboot.running(sessions, {}, self.NOW)], ["new"])

    def test_asks_only_after_a_reboot_and_not_about_a_stale_list(self):
        snap = {"boot": 1000, "ts": self.NOW - 60, "agents": [{"sid": "s1", "cwd": "/x/web", "name": "web"}]}
        self.assertEqual(reboot.to_ask(snap, 1000 + reboot.SAME_BOOT_S - 1, self.NOW), [])  # the same boot: a daemon restart
        self.assertEqual([a["sid"] for a in reboot.to_ask(snap, 9000, self.NOW)], ["s1"])
        self.assertEqual(reboot.to_ask({**snap, "ts": self.NOW - reboot.SNAPSHOT_MAX_AGE_S - 1}, 9000, self.NOW), [])
        self.assertEqual(reboot.to_ask(None, 9000, self.NOW), [])


class StartAtLogin(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="peerlink-login-")
        os.environ["PEERLINK_TEST_AUTOSTART_HOME"] = self.home
        self.addCleanup(os.environ.pop, "PEERLINK_TEST_AUTOSTART_HOME", None)
        self.kept = d.config.get("start_at_login")
        self.addCleanup(d.config.__setitem__, "start_at_login", self.kept)

    def test_off_by_default(self):
        self.assertIs(d.DEFAULT_CONFIG["start_at_login"], False)
        self.assertIn("start_at_login", d.BROWSER_ONLY_SETTINGS)
        self.assertIn("resume_after_reboot", d.BROWSER_ONLY_SETTINGS)

    def test_turning_it_on_adds_the_entry_and_off_removes_it(self):
        for platform in ("darwin", "linux"):
            argv = ["/usr/bin/python3", "/opt/peerlink/peerlinkd.py", "start"]
            self.assertEqual(reboot.autostart_install(argv, self.home, platform), "")
            self.assertTrue(reboot.autostart_installed(self.home, platform))
            path = reboot._plist_path(self.home) if platform == "darwin" else reboot._desktop_path(self.home)
            text = read(path)
            self.assertIn("/opt/peerlink/peerlinkd.py", text)
            self.assertEqual(reboot.autostart_remove(self.home, platform), "")
            self.assertFalse(reboot.autostart_installed(self.home, platform))
            self.assertEqual(reboot.autostart_remove(self.home, platform), "")  # gone already: still fine

    def test_a_linux_exec_line_quotes_as_the_desktop_spec_says(self):
        self.assertEqual(reboot._desktop_quote('/opt/my apps/$x"q'), '"/opt/my apps/\\\\$x\\\\"q"')

    @unittest.skipUnless(sys.platform in ("darwin", "linux"), "the LaunchAgent and the autostart file")
    def test_the_setting_drives_the_entry(self):
        d.config["start_at_login"] = True
        self.assertEqual(d.sync_autostart(), "")
        self.assertTrue(reboot.autostart_installed(self.home))
        self.assertIn(os.path.abspath(d.__file__), read(reboot._plist_path(self.home) if sys.platform == "darwin" else reboot._desktop_path(self.home)))
        d.config["start_at_login"] = False
        self.assertEqual(d.sync_autostart(), "")
        self.assertFalse(reboot.autostart_installed(self.home))


class TheQuestion(unittest.TestCase):
    def setUp(self):
        self.addCleanup(d.resume_ask.clear)
        d.resume_ask.clear()

    def test_a_resume_starts_claude_with_resume_and_its_id_only(self):
        self.assertEqual(d.launch_args({"resume": "5ad5fb3d-280a", "model": "opus", "effort": "max"}), ["--resume", "5ad5fb3d-280a"])

    def test_the_question_names_each_agent_folder_and_session(self):
        ask = {"agents": [{"sid": "5ad5fb3d-1111", "cwd": "/x/web", "name": "web"}, {"sid": "77adf96c-2222", "cwd": "/x/api", "name": ""}]}
        text = d.ask_view(ask)
        for part in ("web in /x/web (session 5ad5fb3d-1111)", "api in /x/api (session 77adf96c-2222)", "2 agents"):
            self.assertIn(part, text)

    def test_a_damaged_saved_question_is_asked_afresh(self):
        saved = {"boot": 1, "ts": time.time(), "agents": [{"sid": SID, "cwd": "/x/web", "name": "web"}], "ask": {"id": "bogus", "status": "denied"}}
        kept = d.BOOT[0]
        self.addCleanup(d.BOOT.__setitem__, 0, kept)
        d.BOOT[0] = 10_000_000
        d.ask_after_reboot(saved)
        self.assertEqual(d.resume_ask["id"], "b1")

    def test_a_session_id_that_isnt_one_is_never_typed_or_started(self):
        bad = ["s1; rm -rf ~", "$(touch x)", "5ad5fb3d-280a-400d-a0c1-c2b75da4f509 --dangerously-skip-permissions", "ZZZZZZZZ-280a-400d-a0c1-c2b75da4f509"]
        saved = {"boot": 1, "ts": time.time(), "agents": [{"sid": SID, "cwd": "/x/web", "name": "web"}]
                 + [{"sid": b, "cwd": f"/x/bad{n}", "name": f"bad{n}"} for n, b in enumerate(bad)]}
        kept = d.BOOT[0]
        self.addCleanup(d.BOOT.__setitem__, 0, kept)
        d.BOOT[0] = 10_000_000
        d.ask_after_reboot(saved)
        self.assertEqual([a["sid"] for a in d.resume_ask["agents"]], [SID])
        self.assertEqual([a["name"] for a in d.resume_ask["skipped"]], [f"bad{n}" for n in range(len(bad))])
        text = d.ask_view(d.resume_ask)
        self.assertIn("Not resumed, because the saved session id isn't a valid one", text)
        self.assertIn("bad0 in /x/bad0", text)
        self.assertNotIn("rm -rf", text)
        for b in bad + [""]:  # and resume_one refuses it outright, before any terminal or launch
            self.assertEqual(d.resume_one({"sid": b, "cwd": HERE})[0], "")

    def test_no_answer_within_a_day_is_a_no(self):
        d.resume_ask.update({"id": "b1", "created": time.time() - d.SPAWN_TTL_S - 1, "status": "pending", "agents": [{"sid": "s", "cwd": "/x"}]})
        self.assertTrue(d.expire_resume_ask(time.time()))
        self.assertEqual(d.resume_ask["status"], "expired")
        self.assertEqual(d.decide_resume("b1", True, "late")[0], 409)


class AlreadyRunning(unittest.TestCase):
    """Approving the question can come minutes after it: an agent that is running by then isn't started twice."""

    def setUp(self):
        self.cwd = tempfile.mkdtemp(prefix="peerlink-shared-")
        self.started, self.notes = [], []
        for name, value in (("sessions", {}), ("resume_ask", {}), ("resume_one", self.start), ("save_running", lambda: None),
                            ("config", dict(d.DEFAULT_CONFIG)),
                            ("log", lambda *a: self.notes.append(" ".join(map(str, a))))):
            p = mock.patch.object(d, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.then = None

    def start(self, a):
        self.started.append(a["name"])
        if self.then:
            self.then()
        return "in a test terminal", ""

    def saved(self, name, agent, sid, **kw):
        return {"agent": agent, "sid": sid, "name": name, "cwd": self.cwd, "terminal": "", "space": d.DEFAULT_SPACE, **kw}

    def live(self, name, agent, sid, **kw):
        d.sessions[sid] = {"id": sid, "agent": agent, "name": name, "cwd": self.cwd, "last_seen": time.time(), **kw}

    def resume(self, *saved):
        ask = {"id": "b1", "agents": list(saved)}
        d.resume_ask.update(ask)
        d.resume_all(ask, gap_s=0)
        return self.started

    def test_live_under_its_saved_session(self):
        self.live("web", "a1", "s1")
        self.assertEqual(self.resume(self.saved("web", "a1", "s1"), self.saved("api", "a2", "s2")), ["api"])
        self.assertEqual(d.resume_ask["note"], "resumed 1; already running 1: web")
        self.assertTrue(any("not resuming web s1 : already running as web (s1)" in n for n in self.notes), self.notes)

    def test_the_same_agent_under_a_new_session(self):
        self.live("renamed", "a1", "s9")
        self.assertEqual(self.resume(self.saved("web", "a1", "s1")), [])

    def test_its_name_space_and_folder_under_another_agent_id(self):
        self.live("Web", "a9", "s9")
        self.assertEqual(self.resume(self.saved("web", "a1", "s1")), [])

    def test_another_agent_in_the_folder_doesnt_count(self):
        self.live("ops", "a9", "s9")
        self.assertEqual(self.resume(self.saved("web", "a1", "s1")), ["web"])

    def test_the_name_in_another_space_or_folder_or_gone_or_outside_claude_code_doesnt_count(self):
        self.live("web", "a9", "s9", cwd=tempfile.mkdtemp())
        self.live("web", "a8", "s8", last_seen=1)
        self.live("web", "a7", "s7", plugin="peerlink-mcp 1.0")
        self.assertEqual(self.resume(self.saved("web", "a1", "s1")), ["web"])
        self.started.clear()
        self.live("web", "a6", "s6")
        self.assertEqual(self.resume(self.saved("web", "a1", "s1", space="elsewhere")), ["web"])

    def test_a_name_the_folder_gave_doesnt_count(self):
        base = d.folder_name(self.cwd)
        self.live(base, "a9", "s9")
        self.live(base + "-2", "a8", "s8")
        self.assertEqual(self.resume(self.saved(base, "a1", "s1"), self.saved(base + "-2", "a2", "s2")), [base, base + "-2"])

    def test_another_agent_on_the_list_doesnt_count_by_name(self):
        self.live("web", "a2", "s2")  # took the name while web wasn't running
        self.assertEqual(self.resume(self.saved("web", "a1", "s1"), self.saved("web-b", "a2", "s2")), ["web"])

    def test_checked_before_each_start(self):
        self.then = lambda: self.live("api", "a2", "s9")  # opened by hand while the first one starts
        self.assertEqual(self.resume(self.saved("web", "a1", "s1"), self.saved("api", "a2", "s2")), ["web"])

    def core_terminal(self, **info):
        """Herdr Core's terminal t7 as hc gets it, with the herdr launcher found and on."""
        for name, value in (("hc_address", lambda key: "t7" if key == "hc:t7@1" else ""), ("find_hc", lambda: "/x/hc"),
                            ("hc_terminal", lambda addr: info)):
            p = mock.patch.object(d, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_herdr_core_already_brought_it_back_in_its_terminal(self):
        self.core_terminal(state="live", pid=10, foreground={"pid": 11, "argv": ["claude", "--resume", "s1", "--model", "opus"]})
        self.assertEqual(self.resume(self.saved("web", "a1", "s1", terminal="hc:t7@1"), self.saved("api", "a2", "s2")), ["api"])
        self.assertEqual(d.resume_ask["note"], "resumed 1; already running 1: web")
        self.assertTrue(any("herdr core already brought it back in t7" in n for n in self.notes), self.notes)

    def test_a_terminal_core_brought_back_as_a_plain_shell_still_resumes(self):
        self.core_terminal(state="live", pid=10, foreground={"pid": 10, "argv": ["/bin/zsh", "-l"]})
        self.assertEqual(self.resume(self.saved("web", "a1", "s1", terminal="hc:t7@1")), ["web"])

    def test_core_terminal_that_is_gone_or_runs_something_else_still_resumes(self):
        self.core_terminal(state="finished", pid=10, foreground={"argv": ["claude"]})
        self.assertEqual(self.resume(self.saved("web", "a1", "s1", terminal="hc:t7@1")), ["web"])
        self.started.clear()
        self.core_terminal(state="live", pid=10, foreground={"pid": 11, "argv": ["vim", "claude"]})
        self.assertEqual(self.resume(self.saved("web", "a1", "s1", terminal="hc:t7@1")), ["web"])

    def named(self, *names):
        p = mock.patch.object(d, "named_agent", lambda n: {"name": n} if n in names else None)
        p.start()
        self.addCleanup(p.stop)

    def test_a_named_agent_live_under_its_declared_name(self):
        self.named("web")
        # Anywhere: another folder, space, session and agent id than the saved ones.
        self.live("web", "a9", "s9", declared="web", cwd=tempfile.mkdtemp())
        self.assertEqual(self.resume(self.saved("web", "a1", "s1", declared="web", space="elsewhere")), [])
        self.assertEqual(d.resume_ask["note"], "resumed 0; already running 1: web")

    def test_a_named_agent_whose_process_runs_but_is_quiet_still_holds_its_name(self):
        self.named("web")
        self.live("web", "a9", "s9", declared="web", last_seen=1, pid=os.getpid())
        self.assertEqual(self.resume(self.saved("web", "a1", "s1", declared="web")), [])

    def test_a_named_agent_isnt_taken_for_another_session(self):
        self.named("web", "api")
        self.live("api", "a9", "s9", declared="api")
        self.live("web-2", "a8", "s8")  # a guest in its folder
        with mock.patch.object(d, "pid_alive", lambda pid: False):  # its own last process ended
            self.live("web", "a7", "s7", declared="web", pid=4242)
            self.assertEqual(self.resume(self.saved("web", "a1", "s1", declared="web")), ["web"])


class AfterARestart(unittest.TestCase):
    """The real daemon on the rig: agents run, the machine restarts (a new boot time and kill -9), you're asked."""

    def rig(self, boot="1000000"):
        self.sink = os.path.join(tempfile.mkdtemp(prefix="peerlink-launch-"), "launched.jsonl")
        rig = Rig(env={"PEERLINK_TEST_BOOT": boot, "PEERLINK_TEST_LAUNCH": self.sink})
        rig.__enter__()
        self.addCleanup(rig.__exit__, None, None, None)
        return rig

    def launched(self):
        try:
            with open(self.sink) as f:
                return [json.loads(line) for line in f]
        except OSError:
            return []

    def reboot(self, rig, boot="2000000"):
        rig.env["PEERLINK_TEST_BOOT"] = boot
        rig.crash()

    def team(self, rig):
        out = {}
        for name in ("web", "api", "done", "shut"):
            a = Agent(rig, name, rig.folder(name))
            a.register()
            out[name] = a
        rig.call("DELETE", f"/api/sessions/{out['done'].sid}?reason=prompt_input_exit", {"secret": out['done'].secret})  # /exit: on purpose
        rig.call("DELETE", f"/api/sessions/{out['shut'].sid}?reason=other", {"secret": out['shut'].secret})  # a signal, as a shutdown sends
        return out

    def question(self, rig):
        return next((i for i in rig.user("GET", "/api/inbox")["items"] if i["id"].startswith("b")), None)

    def test_you_are_asked_once_and_yes_resumes_each_agent(self):
        rig = self.rig()
        team = self.team(rig)
        self.reboot(rig)
        q = self.question(rig)
        self.assertIsNotNone(q, "no question after the reboot")
        for name in ("web", "api", "shut"):
            self.assertIn(f"{name} in {d.tilde_path(team[name].cwd)} (session {team[name].sid})", q["text"])
        self.assertNotIn(team["done"].sid, q["text"])
        self.assertEqual(self.launched(), [], "nothing starts before you answer")
        rig.user("POST", "/api/inbox", {"kind": "approval", "id": q["id"], "action": "approve"})
        rig.wait(lambda: len(self.launched()) == 3, "three agents to start", timeout=15)
        got = sorted((x["dir"], tuple(x["args"])) for x in self.launched())
        self.assertEqual(got, sorted((team[n].cwd, ("--resume", team[n].sid)) for n in ("web", "api", "shut")))
        self.assertIsNone(self.question(rig))
        rig.crash()  # the same boot: a daemon restart doesn't ask again
        self.assertIsNone(self.question(rig))

    def test_one_opened_since_the_question_isnt_started_again(self):
        rig = self.rig()
        team = self.team(rig)
        self.reboot(rig)
        q = self.question(rig)
        team["web"].register()
        rig.user("POST", "/api/inbox", {"kind": "approval", "id": q["id"], "action": "approve"})
        rig.wait(lambda: len(self.launched()) == 2, "the other two to start", timeout=15)
        rig.wait(lambda: "already running as web" in rig.output(), "the log to say so", timeout=15)
        self.assertEqual({x["dir"] for x in self.launched()}, {team["api"].cwd, team["shut"].cwd})

    def test_a_named_agent_comes_back_as_itself_unless_its_name_is_running(self):
        rig = self.rig()
        web, api = (rig.agent(n, named=True) for n in ("web", "api"))
        self.reboot(rig)
        q = self.question(rig)
        web.sid = str(uuid.uuid4())  # started by hand since: a fresh session that declares its name, in another folder
        web.cwd = rig.folder("elsewhere")
        self.assertEqual(web.register()["declared"], "web")
        rig.user("POST", "/api/inbox", {"kind": "approval", "id": q["id"], "action": "approve"})
        rig.wait(lambda: "already running as web" in rig.output(), "the log to say so", timeout=15)
        rig.wait(lambda: len(self.launched()) == 1, "the other one to start", timeout=15)
        got = self.launched()[0]
        self.assertEqual((got["dir"], got["args"][:2], got["agent"]), (api.cwd, ["--resume", api.sid], "api"))

    def test_only_you_answer_and_no_means_nothing_starts(self):
        rig = self.rig()
        self.team(rig)
        self.reboot(rig)
        q = self.question(rig)
        code, _ = rig.call("POST", "/api/inbox", {"kind": "approval", "id": q["id"], "action": "approve"})  # an agent, with the key
        self.assertEqual(code, 403)
        for setting in ("start_at_login", "resume_after_reboot"):
            self.assertEqual(rig.call("PUT", "/api/config", {setting: True if setting == "start_at_login" else False})[0], 403)
        rig.user("POST", "/api/inbox", {"kind": "approval", "id": q["id"], "action": "deny"})
        time.sleep(1)
        self.assertEqual(self.launched(), [])

    def test_a_daemon_restart_without_a_reboot_asks_nothing(self):
        rig = self.rig()
        self.team(rig)
        rig.crash()
        self.assertIsNone(self.question(rig))


if __name__ == "__main__":
    unittest.main()
