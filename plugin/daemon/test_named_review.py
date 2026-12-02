"""Named agents, from the review of 0.10.0: starting and resuming them, mail held for them, their leads, and their names.
Run: python3 -m unittest discover -s plugin/daemon"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-named-review-"))

import agentfiles  # noqa: E402
import peerlinkd as d  # noqa: E402
import reboot  # noqa: E402
from rig import Rig  # noqa: E402


class InProcess(unittest.TestCase):
    def setUp(self):
        d.load_config(save=False)
        for store in ("agents", "agent_of", "sessions", "inboxes", "handed", "config", "discord"):
            p = unittest.mock.patch.dict(getattr(d, store), dict(getattr(d, store)), clear=True)
            p.start()
            self.addCleanup(p.stop)
        for fn in ("save_agents", "append_log", "save_config"):
            p = unittest.mock.patch.object(d, fn)
            p.start()
            self.addCleanup(p.stop)
        self.made = []
        self.addCleanup(lambda: [shutil.rmtree(os.path.dirname(agentfiles.path(d.HOME, n)), ignore_errors=True) for n in self.made])

    def named(self, name, **front):
        os.makedirs(os.path.dirname(agentfiles.path(d.HOME, name)), exist_ok=True)
        agentfiles.write(d.HOME, name, {"cwd": "/x/" + name, **front})
        self.made.append(name)

    def live(self, sid, name, aid, cwd=None):
        d.agents[aid] = {"id": aid, "declared": name, "name": name}
        rec = {"id": sid, "name": name, "declared": name, "agent": aid, "cwd": cwd or "/x/" + name, "last_seen": time.time()}
        d.sessions[sid], d.agent_of[sid] = rec, aid
        return rec


class StartTest(InProcess):
    def terminal_script(self, inner, declares=""):
        """The AppleScript a start on macOS with neither herdr nor tmux runs."""
        ran = []
        with unittest.mock.patch.object(d.sys, "platform", "darwin"), \
                unittest.mock.patch.object(d, "IS_WINDOWS", False), \
                unittest.mock.patch.dict(os.environ, {"PEERLINK_TEST": ""}), \
                unittest.mock.patch.object(d, "find_claude", return_value="/bin/claude"), \
                unittest.mock.patch.object(d, "find_hc", return_value=""), \
                unittest.mock.patch.object(d.shutil, "which", return_value=None), \
                unittest.mock.patch.object(d.os, "access", return_value=False), \
                unittest.mock.patch.object(d, "claude_argv", return_value=inner), \
                unittest.mock.patch.object(d.subprocess, "run", side_effect=lambda argv, **k: ran.append(argv)):
            how, err = d.launch({"id": "s1", "dir": "/x/web", "model": "opus", "declares": declares})
        self.assertEqual((how, err), ("in a new Terminal window", ""))
        return ran[-1][-1]

    def test_terminal_runs_the_whole_command_not_its_last_word(self):
        script = self.terminal_script(["/bin/claude", "--model", "opus"])
        for word in ("/usr/bin/env", "PEERLINK_AGENT=", "/bin/claude", "--model", "opus"):
            self.assertIn(f'quoted form of "{word}"', script)

    def test_through_your_alias_it_still_says_which_agent(self):
        script = self.terminal_script(["/bin/zsh", "-lic", "claude --model opus"], declares="web")
        self.assertIn('"export PEERLINK_AGENT=web && claude --model opus"', script)

    def test_a_named_agent_gets_its_memory_however_it_starts(self):
        self.named("web", memory="/x/mem")
        want = ["--settings", json.dumps({"autoMemoryDirectory": os.path.abspath("/x/mem")})]
        self.assertEqual(d.launch_args({"declares": "web", "model": "opus"}), ["--model", "opus", *want])
        self.assertEqual(d.launch_args({"declares": "web", "resume": "abc"}), ["--resume", "abc", *want])
        self.assertEqual(d.launch_args({"declares": "", "model": "opus"}), ["--model", "opus"])
        # A schedule's start goes through launch() with the agent's name.
        with unittest.mock.patch.object(d, "open_in_terminal", return_value=""), \
                unittest.mock.patch.object(d, "save_schedules"), \
                unittest.mock.patch.object(d, "launch", return_value=("in tmux", "")) as launch:
            d.start_for_schedule({"id": "c1", "agent": "web", "folder": "/x/web"})
        self.assertIn("--settings", d.launch_args(launch.call_args[0][0]))


class ResumeTest(InProcess):
    def test_a_named_agent_comes_back_as_itself(self):
        self.named("web")
        rec = self.live("11111111-2222-3333-4444-555555555555", "web", "a1")
        listed = reboot.running({rec["id"]: d.running_view(rec)}, {}, time.time())
        self.assertEqual(listed[0]["declared"], "web")
        a = {**listed[0], "cwd": HERE}
        with unittest.mock.patch.object(d, "resume_in_terminal", return_value=("", "no herdr terminal")), \
                unittest.mock.patch.object(d, "launch", return_value=("in tmux", "")) as launch:
            d.resume_one(a)
        self.assertEqual(launch.call_args[0][0]["declares"], "web")
        # In its own herdr terminal, the line typed there names it too.
        sent = []
        info = {"state": "live", "cwd": HERE, "pid": 5, "foreground": {"pid": 5}}
        with unittest.mock.patch.object(d, "IS_WINDOWS", False), \
                unittest.mock.patch.object(d, "hc_address", return_value="t1"), \
                unittest.mock.patch.object(d, "find_hc", return_value="/bin/hc"), \
                unittest.mock.patch.object(d, "hc_terminal", return_value=info), \
                unittest.mock.patch.object(d.subprocess, "run", side_effect=lambda argv, **k: sent.append(argv) or subprocess.CompletedProcess(argv, 0, "", "")):
            self.assertTrue(d.resume_in_terminal({**a, "terminal": "x"})[0])
        self.assertEqual(sent[-1][-1], f"export PEERLINK_AGENT=web && claude --resume {a['sid']}")


class HeldMailTest(InProcess):
    def test_mail_it_never_read_waits_under_its_name_past_the_hour(self):
        self.named("web")
        self.live("s-web", "web", "a1")
        m = {"id": "m1", "ts": time.time() - 7200, "from": "s-boss", "to": "s-web", "status": "queued", "v": 2, "text": "hi"}
        d.inboxes["s-web"] = [m]
        d.session_gone("s-web")
        self.assertNotIn("s-web", d.inboxes)
        self.assertEqual(d.inboxes["agent:web"], [m])
        self.assertTrue(d.waits_for_named(m))

    def test_a_running_named_lead_gets_space_mail_from_whichever_space_it_sits_in(self):
        self.named("boss", space="home", leads="acme")
        boss = self.live("s-boss", "boss", "a1")
        d.config["space_leads"] = {"acme": {"agent": "a1", "how": "set", "cwd": boss["cwd"]}}
        self.assertEqual(d.space_of(boss)[0], "home")
        self.assertIs(d.lead_target(None, "space:acme", None)[0], boss)

    def test_a_named_leads_channel_gets_its_spaces_approvals(self):
        self.named("boss", space="acme", leads="acme")
        self.named("web", space="acme")
        boss = self.live("s-boss", "boss", "a1")
        web = self.live("s-web", "web", "a2")
        d.config["space_leads"] = {"acme": {"agent": "a1", "how": "set", "cwd": boss["cwd"]}}
        d.discord["routes"] = [{"channel_id": "123", "agents": [{"cwd": "/elsewhere", "name": "boss", "receives": True, "sends": True}]}]
        with unittest.mock.patch.object(d, "external", return_value=False), \
                unittest.mock.patch.object(d, "discord_channel_label", return_value="#ops"):
            self.assertEqual(d.approval_channel(web), "123")


class HeldForTest(InProcess):
    def setUp(self):
        super().setUp()
        self.named("web", space="home")
        d.agents["a1"] = {"id": "a1", "declared": "web", "name": "web", "seen": 100}
        d.agents["a2"] = {"id": "a2", "declared": "web", "name": "web", "seen": 200}
        d.config["agent_spaces"] = {"a1": "secret", "a2": "acme"}

    def test_of_two_records_under_its_name_the_one_seen_last_counts(self):
        held = d.held_for("web")
        self.assertEqual((held["agent"], d.space_of(held)[0]), ("a2", "acme"))
        d.agents["a1"]["seen"] = 300
        self.assertEqual(d.space_of(d.held_for("web"))[0], "secret")

    def test_the_agent_its_session_has_counts_before_any_other_record(self):
        # A session split off from its record in another terminal, now quiet past its ttl.
        d.agents["a3"] = {"id": "a3", "name": "web", "seen": 50}
        d.sessions["s-web"] = {"id": "s-web", "name": "web", "declared": "web", "agent": "a3", "cwd": "/x/web", "last_seen": 50}
        d.config["agent_spaces"]["a3"] = "ops"
        self.assertIsNone(d.live_named("web"))
        self.assertEqual(d.space_of(d.held_for("web"))[0], "ops")
        d.agents.pop("a3")  # deleted in the web UI: its id counts for nothing
        self.assertEqual(d.held_for("web")["agent"], "a2")

    def test_one_that_never_ran_sits_where_its_file_says(self):
        d.agents.clear()
        held = d.held_for("web")
        self.assertNotIn("agent", held)
        self.assertEqual(d.space_of(held)[0], "home")


class SpaceYouSetTest(unittest.TestCase):
    def test_a_stopped_one_is_reached_in_the_space_you_moved_it_to(self):
        with Rig(env={"PEERLINK_TEST": "1"}) as rig:
            web = rig.agent("web", "secret", named=True)
            rig.user("POST", "/api/folders/space", {"cwd": web.cwd, "id": web.sid, "space": "acme"})
            web.quit()
            boss, spy = rig.agent("boss", "acme"), rig.agent("spy", "secret")
            out = boss.send(to="web", text="hi")
            with open(os.path.join(rig.home, "messages.jsonl")) as f:
                sent = next(m for m in map(json.loads, f) if m.get("id") == out["id"] and "text" in m)
            self.assertEqual(sent["to_space"], "acme")
            self.assertEqual(spy.send(ok=False, to="web", text="hi")[0], 409)


class NameTakeoverTest(unittest.TestCase):
    def test_saying_its_pid_doesnt_take_a_running_agents_name(self):
        with Rig(env={"PEERLINK_TEST": "1"}) as rig:
            rig.agent("web", named=True).quit()
            live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            self.addCleanup(lambda: (live.kill(), live.wait()))
            reg = lambda sid, **b: rig.call("POST", "/api/sessions", {"id": sid, "name": "x", "cwd": "/tmp", "plugin": "rig", "agent": "web", **b})[1]
            self.assertEqual(reg("s-1", pid=live.pid)["declared"], "web")
            forged = reg("s-2", pid=live.pid)
            self.assertIn("already running", forged["guest"])
            self.assertIn("already running", reg("s-3", pid=os.getpid(), succeeds="s-1")["guest"])  # not its process
            self.assertEqual(reg("s-4", pid=live.pid, succeeds="s-1")["declared"], "web")  # a /clear in that process


if __name__ == "__main__":
    unittest.main()
