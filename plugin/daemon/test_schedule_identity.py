"""A schedule runs for the agent it was made for, by id: renamed since, that agent still gets it and no second copy is
started under its old name; and one still open in its herdr terminal, its session quiet, isn't started again."""
import os
import sys
import tempfile
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-schedule-identity-test-")

import peerlinkd as d  # noqa: E402
import schedules  # noqa: E402
from daemon_patch import patched  # noqa: E402


class ScheduleIdentity(unittest.TestCase):
    def setUp(self):
        d.load_config()
        for value in ("agents", "agent_of", "sessions", "schedules", "inboxes", "starting", "name_claims"):
            p = patched(value, {})
            p.start()
            self.addCleanup(p.stop)
        for fn in ("save_config", "save_schedules", "save_agents"):
            p = patched(fn, lambda: None)
            p.start()
            self.addCleanup(p.stop)
        self.launched = []
        p = patched("launch", lambda sp: (self.launched.append(sp) or ("in tmux (tmux attach -t x)", "")))
        p.start()
        self.addCleanup(p.stop)
        self.folder = tempfile.mkdtemp(prefix="hq-")

    def agent(self, aid, sid, name, nickname="", live=True, terminal=""):
        """An agent and its session, as the daemon keeps them: `nickname` is a rename since it registered as `name`."""
        d.agents[aid] = {"id": aid, "name": nickname or name, "reg": name, "cwd": self.folder, "sid": sid,
                         "seen": time.time(), "terminal": terminal}
        d.sessions[sid] = {"id": sid, "name": name, "agent": aid, "cwd": self.folder, "terminal": terminal,
                           "last_seen": time.time() - (0 if live else 3600), "started": time.time()}
        d.agent_of[sid] = aid
        if nickname:
            d.config["sessions"].setdefault(sid, {})["nickname"] = nickname
            self.addCleanup(lambda: d.config["sessions"].pop(sid, None))

    def schedule(self, agent, **extra):
        c = {"id": "c1", "folder": self.folder, "agent": agent, "prompt": "weekly numbers", "prompt_file": "",
             "cron": "0 9 * * 1", "at": None, "start": True, "next_run": time.time(), "last_run": None, "runs": 0,
             "note": "", "requester": {"name": "you", "cwd": ""}, "status": "active", "created": 0, "updated": 0, **extra}
        d.schedules[c["id"]] = c
        return c

    def run_schedule(self, c):
        with d.lock:
            start = d.fire_schedule(c, time.time())
        if start:
            d.start_for_schedule(start)
        return [m for box in d.inboxes.items() for m in box[1] if m.get("from_name") == "schedule c1"]

    def test_a_schedule_made_before_a_rename_goes_to_the_renamed_agent(self):
        # The 09:00 run that started a second copy: made for boss, which was renamed hq and kept running.
        self.agent("a24", "s-hq", "boss", nickname="hq")
        c = self.schedule("boss")
        sent = self.run_schedule(c)
        self.assertEqual(self.launched, [])
        self.assertEqual([m["to"] for m in sent], ["s-hq"])
        self.assertEqual((c["agent"], c["agent_id"]), ("hq", "a24"))  # it follows the agent from now on

    def test_a_new_agent_made_for_a_schedule_knows_it_by_id(self):
        self.agent("a24", "s-hq", "boss")
        status, out = d.create_schedule({"agent": "boss", "prompt": "weekly numbers", "cron": "0 9 * * 1"})
        self.assertEqual(status, 200, out)
        self.assertEqual(d.schedules[out["schedule"]["id"]]["agent_id"], "a24")

    def test_the_agent_it_was_made_for_gets_it_not_another_that_took_its_old_name(self):
        self.agent("a24", "s-hq", "boss", nickname="hq")
        self.agent("a38", "s-new", "boss")
        c = self.schedule("boss", agent_id="a24")
        sent = self.run_schedule(c)
        self.assertEqual([m["to"] for m in sent], ["s-hq"])
        self.assertEqual(self.launched, [])

    def test_an_agent_that_isnt_running_is_started_under_the_name_it_has_now(self):
        self.agent("a24", "s-hq", "boss", nickname="hq", live=False)
        c = self.schedule("boss", agent_id="a24")
        sent = self.run_schedule(c)
        self.assertEqual([m["to"] for m in sent], ["agent:hq"])  # adopt() hands it to hq when it registers
        self.assertEqual(len(self.launched), 1)
        self.assertEqual(d.name_claims["hq"], "hq")

    def test_an_agent_still_open_in_its_terminal_is_not_started_again(self):
        # Its session stopped reporting (asleep, a poller that died), but Claude is still open in its herdr pane.
        self.agent("a1", "s-notes", "notes", live=False, terminal="hc:t15@811")
        c = self.schedule("notes", agent_id="a1")
        pane = {"state": "live", "pid": 811, "foreground": {"pid": 811, "argv": ["claude", "--model", "opus"]}}
        with patched("hc_terminal", lambda addr: pane if addr == "t15" else {}):
            sent = self.run_schedule(c)
        self.assertEqual(self.launched, [])
        self.assertEqual([m["to"] for m in sent], ["agent:notes"])
        self.assertIn("still open", c["note"])
        self.assertNotIn("hq", d.name_claims)

    def test_a_terminal_back_at_its_shell_or_reused_is_started_again(self):
        self.agent("a1", "s-notes", "notes", live=False, terminal="hc:t15@811")
        for pane in ({"state": "live", "pid": 811, "foreground": {"pid": 9, "argv": ["-zsh"]}},  # Claude exited
                     {"state": "live", "pid": 5, "foreground": {"pid": 6, "argv": ["claude"]}},  # address handed on
                     {}):  # gone
            self.launched.clear()
            d.starting.clear()
            c = self.schedule("notes", agent_id="a1")
            with patched("hc_terminal", lambda addr: pane):
                self.run_schedule(c)
            self.assertEqual(len(self.launched), 1, pane)

    def test_only_claude_code_counts_as_claude_open(self):
        claude = (["claude", "--model", "opus"], ["/Users/x/.local/bin/claude"], ["/Users/x/.local/share/claude/versions/2.1.3"],
                  ["node", "/opt/homebrew/lib/node_modules/@anthropic-ai/claude-code/cli.js", "--resume", "s1"],
                  ["node", "--no-warnings", "/opt/homebrew/bin/claude"], ["C:\\Users\\x\\.local\\bin\\claude.exe"])
        other = (["node", "server.js"], ["node"], ["npm", "run", "dev"], ["/Users/x/claude-tools/.venv/bin/python", "app.py"],
                 ["node", "/Users/x/Repos/claude-notes/index.js"], ["-zsh"], [])
        for argv in claude:
            self.assertTrue(d.runs_claude({"argv": argv}), argv)
        for argv in other:
            self.assertFalse(d.runs_claude({"argv": argv}), argv)
        self.assertTrue(d.runs_claude({"argv": ["2.1.3"], "name": "claude"}))

    def test_another_node_program_in_the_terminal_does_not_block_a_start(self):
        self.agent("a1", "s-notes", "notes", live=False, terminal="hc:t15@811")
        c = self.schedule("notes", agent_id="a1")
        pane = {"state": "live", "pid": 811, "foreground": {"pid": 812, "argv": ["node", "server.js"]}}
        with patched("hc_terminal", lambda addr: pane):
            self.run_schedule(c)
        self.assertEqual(len(self.launched), 1)

    def reap(self, at):
        """One pass of the daemon's sweep, `at` seconds from now, without the parts these tests don't set up."""
        told = []
        stubs = {"time": unittest.mock.Mock(time=lambda: at, strftime=time.strftime, localtime=time.localtime),
                 "schedule_told": lambda c, text: told.append(text), "save_running": lambda now: None,
                 "spawns": {}, "rules": {}, "append_log": lambda rec: None}
        moved = {k: v for k, v in stubs.items() if hasattr(schedules, k)}
        with unittest.mock.patch.multiple(d, **stubs), unittest.mock.patch.multiple(schedules, **moved), \
                patched("last_tidy", [at]):
            d.reap()
        return told

    def test_a_prompt_held_for_an_agent_open_but_asleep_is_retried_then_its_owner_told(self):
        self.agent("a1", "s-notes", "notes", live=False, terminal="hc:t15@811")
        d.sessions.clear()  # the session was dropped; Claude is still open in its pane
        c = self.schedule("notes", agent_id="a1", cron="")
        pane = {"state": "live", "pid": 811, "foreground": {"pid": 811, "argv": ["claude"]}}
        with patched("hc_terminal", lambda addr: pane):
            [held] = self.run_schedule(c)
        self.assertEqual(self.launched, [])
        t0 = held["ts"]
        # An hour on it's still not taken, and Claude has exited there: held again, and the agent started.
        shell = {"state": "live", "pid": 811, "foreground": {"pid": 811, "argv": ["zsh"]}}
        with patched("hc_terminal", lambda addr: shell):
            told = self.reap(t0 + 3601)
        self.assertEqual(told, [])
        self.assertEqual(d.inboxes["agent:notes"], [held])
        self.assertEqual(held["status"], "queued")
        self.assertEqual(len(self.launched), 1)
        self.assertIn("started notes", c["note"])
        # Another hour and still nobody took it: the run is lost, and whoever made the schedule hears so.
        with patched("hc_terminal", lambda addr: shell):
            told = self.reap(t0 + 2 * 3601)
        self.assertNotIn("agent:notes", d.inboxes)
        self.assertEqual(held["status"], "expired")
        self.assertEqual(len(told), 1)
        self.assertIn("never reached notes after a second start", told[0])
        self.assertIn(time.strftime("%H:%M", time.localtime(t0)), told[0])
        self.assertEqual(len(self.launched), 1)

    def test_a_held_prompt_for_a_schedule_that_never_starts_agents_is_not_retried(self):
        self.agent("a1", "s-notes", "notes", live=False)
        d.sessions.clear()
        c = self.schedule("notes", agent_id="a1", start=False)
        [held] = self.run_schedule(c)
        told = self.reap(held["ts"] + 3601)
        self.assertEqual(held["status"], "expired")
        self.assertEqual(len(told), 1)
        self.assertNotIn("second start", told[0])
        self.assertEqual(self.launched, [])

    def other_folder_agent(self, aid, sid, name, folder, live=True):
        self.agent(aid, sid, name, live=live)
        d.agents[aid]["cwd"] = d.sessions[sid]["cwd"] = folder

    def test_a_fresh_session_of_the_same_name_gets_the_schedule_and_no_second_copy_starts(self):
        # c33: made for vault (a434), started again by hand as Vault (a963): the schedule follows the name.
        self.agent("a434", "s-old", "vault", live=False)
        self.agent("a963", "s-new", "Vault")
        c = self.schedule("vault", agent_id="a434")
        sent = self.run_schedule(c)
        self.assertEqual([m["to"] for m in sent], ["s-new"])
        self.assertEqual(self.launched, [])
        self.assertEqual(c["agent_id"], "a963")  # the next run finds it by id

    def test_two_live_agents_of_the_name_in_the_folder_get_no_fallback(self):
        self.agent("a434", "s-old", "vault", live=False)
        self.agent("a963", "s-new", "Vault")
        self.agent("a970", "s-two", "VAULT")
        c = self.schedule("vault", agent_id="a434")
        sent = self.run_schedule(c)
        self.assertEqual([m["to"] for m in sent], ["agent:vault"])
        self.assertNotEqual(c.get("agent_id"), "a963")

    def test_the_same_name_in_another_folder_still_gets_it_and_the_schedules_folder_stays(self):
        self.agent("a434", "s-old", "vault", live=False)
        elsewhere = tempfile.mkdtemp(prefix="elsewhere-")
        self.other_folder_agent("a963", "s-new", "Vault", elsewhere)
        c = self.schedule("vault", agent_id="a434")
        sent = self.run_schedule(c)
        self.assertEqual([m["to"] for m in sent], ["s-new"])
        self.assertEqual(self.launched, [])
        self.assertEqual((c["agent_id"], c["folder"]), ("a963", self.folder))

    def test_mail_held_for_a_dead_agent_id_reaches_the_one_same_name_agent(self):
        self.agent("a434", "s-old", "vault", live=False)
        c = self.schedule("vault", agent_id="a434")
        [held] = self.run_schedule(c)
        self.assertEqual(held["to"], "agent:vault")
        self.agent("a963", "s-new", "Vault")
        d.adopt(d.sessions["s-new"])
        self.assertEqual(d.inboxes.get("s-new"), [held])
        self.assertNotIn("agent:vault", d.inboxes)

    def test_mail_held_for_a_dead_agent_id_waits_when_two_agents_share_the_name(self):
        self.agent("a434", "s-old", "vault", live=False)
        c = self.schedule("vault", agent_id="a434")
        [held] = self.run_schedule(c)
        self.agent("a963", "s-new", "Vault")
        self.agent("a970", "s-two", "vault")
        d.adopt(d.sessions["s-new"])
        self.assertEqual(d.inboxes.get("agent:vault"), [held])

    def test_a_guest_showing_a_named_agents_name_gets_neither_its_schedule_nor_its_held_mail(self):
        self.agent("a434", "s-old", "vault", live=False)
        c = self.schedule("vault", agent_id="a434")
        self.agent("a963", "s-guest", "scratch", nickname="Vault")  # a guest whose saved nickname reads "vault"
        d.sessions["s-guest"]["herdr_name"] = "vault"
        with patched("named_agent", lambda name: {"name": "vault", "model": "", "effort": ""} if str(name).lstrip("@").lower() == "vault" else None):
            self.assertIsNone(d.same_name_agent("vault"))
            d.sessions["s-guest"]["declared"] = "vault"  # the agent itself, declaring the name, still is found
            self.assertIs(d.same_name_agent("vault"), d.sessions["s-guest"])
            d.sessions["s-guest"].pop("declared")
            [held] = [m for m in self.run_schedule(c) if m["to"] == "agent:vault"]
            d.adopt(d.sessions["s-guest"])
        self.assertEqual(d.inboxes.get("s-guest"), None)
        self.assertEqual(d.inboxes.get("agent:vault"), [held])
        self.assertNotEqual(c.get("agent_id"), "a963")


if __name__ == "__main__":
    unittest.main()
