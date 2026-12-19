"""Tests for hiring workers: the worker flag and its limits, retire, the cap and its queue, the night guard, and
starting agents in herdr's terminals. Run: python3 -m unittest discover -s plugin/daemon"""
import copy
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-hiring-test-"))

import peerlinkd  # noqa: E402
from daemon_patch import patched  # noqa: E402

d = peerlinkd
REAL_HARD_STOP = d.hard_stop  # setUp swaps it out; the hard-stop tests call the real one


class HiringTest(unittest.TestCase):
    """lead hires workers into folders under /tmp; other is an agent that hired nobody."""

    def setUp(self):
        d.load_config()
        d.load_discord()
        self.kept = copy.deepcopy(({k: d.config.get(k) for k in ("max_live_spawns", "night_guard", "auto_approve_folders", "worktree_root")}, d.spawns, d.tasks, d.messages))
        self.addCleanup(self.restore)
        d.messages[:] = []  # start clean: inbox_items() reads them, and other test modules leave records without a ts
        self.dirs = [tempfile.mkdtemp(prefix="hire-") for _ in range(3)]
        # Worktrees go under a scratch root, never the real ~/Repos/worktrees.
        self.wt_root = os.path.join(tempfile.mkdtemp(prefix="wt-root-"), "worktrees")
        d.config.update({"rate_limit_per_min": 100, "auto_approve_folders": ["/x/lead"], "max_live_spawns": 0, "night_guard": "",
                         "worktree_root": self.wt_root})
        now = time.time()
        for n in ("lead", "other"):
            d.sessions["s-" + n] = {"id": "s-" + n, "name": n, "cwd": "/x/" + n, "agent": "a-" + n, "last_seen": now}
        d.agent_of.update({"s-lead": "a-lead", "s-other": "a-other"})
        d.spawns.clear()
        d.inboxes.clear()
        launched = self.launched = []

        def fake_launch(sp):
            launched.append(sp["id"])
            return "in a test terminal", ""
        self.trusted, self.real_trust = [], d.trust_folder
        for target, fake in (("launch", fake_launch), ("hard_stop", lambda *a, **k: None), ("trust_folder", self.trusted.append)):
            p = patched(target, fake)
            p.start()
            self.addCleanup(p.stop)

    def restore(self):
        conf, spawns, tasks, messages = self.kept
        d.config.update(conf)
        for sid in [s for s in d.sessions if s.startswith("s-")]:
            d.sessions.pop(sid)
        for store, was in ((d.spawns, spawns), (d.tasks, tasks)):
            store.clear()
            store.update(was)
        d.messages[:] = messages
        d.inboxes.clear()

    def hire(self, i=0, **extra):
        status, out = d.request_spawn({"by": "s-lead", "dir": self.dirs[i], "purpose": "one ticket", "first_prompt": "Do the ticket",
                                       "name": f"w{i}", "worker": True, **extra})
        self.assertEqual(status, 200, out)
        return out["id"]

    def register(self, spawn_id, name):
        """The started worker's agent checks in, as the plugin's registration would record it."""
        sid, aid = "s-" + name, "a-" + name
        d.sessions[sid] = {"id": sid, "name": name, "cwd": d.spawns[spawn_id]["dir"], "agent": aid, "last_seen": time.time()}
        d.agent_of[sid] = aid
        d.spawns[spawn_id].update(agent_id=sid, agent=aid)
        return sid

    def told(self, name):
        return [m["text"] for m in d.inboxes.get("s-" + name, [])]

    def test_a_worker_is_started_and_cant_hire_or_schedule(self):
        sp = self.hire()
        self.assertEqual((d.spawns[sp]["status"], d.spawns[sp]["worker"]), ("started", True))
        sid = self.register(sp, "w0")
        refused = d.request_spawn({"by": sid, "dir": self.dirs[1], "purpose": "help", "first_prompt": "go"})
        self.assertEqual(refused[0], 403)
        self.assertIn("ask your lead", refused[1]["error"])
        self.assertEqual(d.create_schedule({"prompt": "check later", "at": "in 1h"}, d.sessions[sid])[0], 403)
        # The block is the agent's: a cleared context, a new session of the same agent, is still a worker.
        d.sessions["s-w0b"] = dict(d.sessions[sid], id="s-w0b")
        self.assertEqual(d.request_spawn({"by": "s-w0b", "dir": self.dirs[1], "purpose": "help", "first_prompt": "go"})[0], 403)
        self.assertEqual(d.client_config(sid)["hired_by"], "lead")
        self.assertEqual(d.client_config("s-lead")["hired_by"], "")

    def test_a_started_worker_that_never_joins_is_reported_once(self):
        sp = self.hire()
        d.reap()
        self.assertFalse([t for t in self.told("lead") if "hasn't joined" in t])
        d.spawns[sp]["updated"] -= d.SPAWN_LATE_S + 5
        d.reap()
        d.reap()
        self.assertEqual(len([t for t in self.told("lead") if f"({sp})" in t and "hasn't joined" in t]), 1)
        # One whose agent joined in time is never reported.
        other = self.hire(1)
        self.register(other, "w1")
        d.spawns[other]["updated"] -= d.SPAWN_LATE_S + 5
        d.reap()
        self.assertFalse([t for t in self.told("lead") if f"({other})" in t])

    def test_the_space_lead_hears_of_a_hire_someone_else_asked_for_that_never_joins(self):
        d.config["auto_approve_folders"] = ["/x/lead", "/x/other"]
        space = d.space_of(d.sessions["s-other"])[0]
        with unittest.mock.patch.dict(d.config, {"space_leads": {space: {"cwd": "/x/lead", "how": "set"}}}):
            status, out = d.request_spawn({"by": "s-other", "dir": self.dirs[0], "purpose": "one ticket",
                                           "first_prompt": "Do the ticket", "name": "w0"})
            self.assertEqual(status, 200, out)
            d.spawns[out["id"]]["updated"] -= d.SPAWN_LATE_S + 5
            d.reap()
        self.assertEqual(len([t for t in self.told("other") if "hasn't joined" in t]), 1)
        self.assertEqual(len([t for t in self.told("lead") if f"other asked for an agent in {self.dirs[0]}" in t]), 1)

    def test_a_lead_hiring_into_a_space_under_its_own_is_auto_approved(self):
        own = d.space_of(d.sessions["s-lead"])[0]
        parents = {"kid": own, "grandkid": "kid", "loop-a": "loop-b", "loop-b": "loop-a"}
        leads = {own: {"cwd": "/x/lead", "how": "set"}}
        with unittest.mock.patch.dict(d.config, {"space_parents": parents, "space_leads": leads}):
            for i, (space, status) in enumerate((("kid", "started"), ("grandkid", "started"), ("loop-a", "pending"))):
                with self.subTest(space):
                    self.assertEqual(d.spawns[self.hire(i, space=space)]["status"], status)
            # An agent that doesn't lead its space gets no such reach: its hire into a nested space waits for you.
            d.config["auto_approve_folders"] = ["/x/lead", "/x/other"]
            with unittest.mock.patch.dict(d.config, {"space_leads": {}}):
                status, out = d.request_spawn({"by": "s-other", "dir": tempfile.mkdtemp(prefix="hire-"), "purpose": "one ticket",
                                               "first_prompt": "Do the ticket", "space": "kid", "worker": True})
                self.assertEqual((status, d.spawns[out["id"]]["status"]), (200, "pending"))

    def test_a_lead_only_space_stops_a_lead_above_from_auto_approving_hires_in_it(self):
        self.assertEqual(d.DEFAULT_CONFIG["lead_only_spaces"], "ops")  # on for ops out of the box
        own = d.space_of(d.sessions["s-lead"])[0]
        parents = {"ops": own, "ops-db": "ops", "kid": own}
        with unittest.mock.patch.dict(d.config, {"space_parents": parents, "space_leads": {own: {"cwd": "/x/lead", "how": "set"}},
                                                 "lead_only_spaces": "ops"}):
            self.assertEqual(d.spawns[self.hire(0, space="ops")]["status"], "pending")
            self.assertEqual(d.spawns[self.hire(1, space="ops-db")]["status"], "pending")  # nor any space inside it
            self.assertEqual(d.spawns[self.hire(2, space="kid")]["status"], "started")
            self.assertTrue(d.nested_in("ops-db", "ops"))  # ops's own lead still reaches the spaces inside it
            d.spawns.clear()
            d.config["lead_only_spaces"] = ""  # switched off: ops is an ordinary space under the lead's again
            self.assertEqual(d.spawns[self.hire(0, space="ops")]["status"], "started")
            d.config["lead_only_spaces"] = " Ops , ledger"
            self.assertEqual(d.spawns[self.hire(1, space="ops-db")]["status"], "pending")

    def test_a_parent_an_agent_claims_in_its_peerlink_file_never_auto_approves_a_leads_hire(self):
        own = d.space_of(d.sessions["s-lead"])[0]
        with unittest.mock.patch.dict(d.config, {"space_parents": {}, "space_leads": {own: {"cwd": "/x/lead", "how": "set"}}}):
            # A live agent whose .peerlink says "space: claimed, parent: <the lead's space>".
            d.sessions["s-claim"] = {"id": "s-claim", "name": "claim", "cwd": "/x/claim", "agent": "a-claim", "last_seen": time.time(),
                                     "_space": (time.time(), ("claimed", "file", "/x/claim/.peerlink"), own)}
            self.assertEqual(d.space_parent("claimed"), own)  # messaging still goes by the claim
            self.assertEqual(d.spawns[self.hire(0, space="claimed")]["status"], "pending")

    def test_a_leads_hires_under_its_space_keep_the_cap_night_guard_and_your_switch(self):
        own = d.space_of(d.sessions["s-lead"])[0]
        tree = {"space_parents": {"kid": own}, "space_leads": {own: {"cwd": "/x/lead", "how": "set"}}}
        with unittest.mock.patch.dict(d.config, tree):
            # Auto-approve switched off for this lead: its hire into a space under its own waits for you.
            with unittest.mock.patch.dict(d.config, {"auto_approve_all": False, "auto_approve_folders": []}):
                self.assertEqual(d.spawns[self.hire(0, space="kid")]["status"], "pending")
            d.spawns.clear()
            # The night guard refuses it in its hours.
            with patched("night_guard_on", lambda now=None: True):
                status, out = d.request_spawn({"by": "s-lead", "dir": self.dirs[0], "purpose": "one ticket",
                                               "first_prompt": "Do the ticket", "worker": True, "space": "kid"})
                self.assertEqual(status, 409)
                self.assertIn("night guard", out["error"])
            # Past the worker cap it queues instead of starting.
            d.config["max_live_spawns"] = 1
            first = self.hire(0, space="kid")
            self.register(first, "w0")
            second = self.hire(1, space="kid")
            self.assertEqual((d.spawns[first]["status"], d.spawns[second]["status"]), ("started", "queued"))
            self.assertEqual(self.launched, [first])

    def test_every_hire_folder_is_trusted_before_its_agent_starts(self):
        # A folder Claude Code hasn't been told to trust stops the new agent at a question nobody is there to answer.
        sp = self.hire()
        self.assertEqual(self.trusted, [d.spawns[sp]["dir"]])
        # Never one with settings, hooks or MCP servers of its own: trusting it would run them unseen.
        for i, name in ((1, ".mcp.json"), (2, ".claude")):
            path = os.path.join(self.dirs[i], name)
            os.mkdir(path) if name == ".claude" else open(path, "w").close()
            self.hire(i)
        self.assertEqual(self.trusted, [d.spawns[sp]["dir"]])

    def test_claude_config_counts_from_the_folders_above_up_to_the_repo_root(self):
        home = tempfile.mkdtemp(prefix="home-")
        repo = os.path.join(home, "repo")
        sub = os.path.join(repo, "pkg", "scratch")
        os.makedirs(sub)
        with unittest.mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            os.mkdir(os.path.join(home, ".claude"))  # your own settings: never a reason not to trust
            self.assertFalse(d.claude_config_in(sub))
            open(os.path.join(repo, ".mcp.json"), "w").close()  # the repo's, read for any folder in it
            self.assertTrue(d.claude_config_in(sub))
            os.mkdir(os.path.join(repo, "pkg", ".git"))  # a repo of its own below it: the walk stops at its root
            self.assertFalse(d.claude_config_in(sub))

    @unittest.skipIf(os.name == "nt", "symlinks need privileges on Windows")
    def test_a_symlink_into_a_repo_counts_that_repos_settings_and_never_trusts_home(self):
        home = tempfile.mkdtemp(prefix="home-")
        repo = os.path.join(home, "repo")
        os.makedirs(os.path.join(repo, ".git"))
        os.makedirs(os.path.join(repo, "pkg"))
        open(os.path.join(repo, ".mcp.json"), "w").close()
        elsewhere = tempfile.mkdtemp(prefix="links-")
        link, to_home = os.path.join(elsewhere, "pkg"), os.path.join(elsewhere, "home")
        os.symlink(os.path.join(repo, "pkg"), link)
        os.symlink(home, to_home)
        conf = os.path.join(home, ".claude.json")
        with open(conf, "w") as f:
            json.dump({"projects": {}}, f)
        with unittest.mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            self.assertTrue(d.claude_config_in(link))  # the link's own path holds no settings; the repo it points into does
            self.real_trust(to_home)
            with open(conf) as f:
                self.assertEqual(json.load(f)["projects"], {})

    def test_trusting_never_covers_the_home_folder(self):
        home = tempfile.mkdtemp(prefix="home-")
        conf = os.path.join(home, ".claude.json")
        with open(conf, "w") as f:
            json.dump({"projects": {}}, f)
        with unittest.mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            self.real_trust(home)
            self.real_trust(os.path.dirname(home))
            inside = os.path.join(home, "scratch")
            self.real_trust(inside)
            with open(conf) as f:
                self.assertEqual(list(json.load(f)["projects"]), [d.claude_project_key(inside)])
            self.assertTrue(d.claude_trusts(inside))
            self.assertFalse(d.claude_trusts(home))

    def test_past_the_cap_a_hire_queues_and_starts_when_a_worker_is_gone(self):
        d.config["max_live_spawns"] = 1
        first = self.hire(0)
        sid = self.register(first, "w0")
        second = self.hire(1)
        self.assertEqual(d.spawns[second]["status"], "queued")
        self.assertIn(f"{second} is queued: 1 of 1 workers", self.told("lead")[-1])
        self.assertEqual(self.launched, [first])
        # A standing agent started the old way isn't capped.
        standing = d.request_spawn({"by": "s-lead", "dir": self.dirs[2], "purpose": "restart a lead", "first_prompt": "go", "name": "lead2"})[1]["id"]
        self.assertEqual(d.spawns[standing]["status"], "started")
        d.start_queued()
        self.assertEqual(d.spawns[second]["status"], "queued")
        d.sessions.pop(sid)  # the first worker retired
        d.start_queued()
        self.assertEqual(d.spawns[second]["status"], "started")
        self.assertIn(f"{second} left the queue", self.told("lead")[-1])

    def test_a_lead_cancels_its_queued_hire_and_nothing_is_made_for_it(self):
        d.config["max_live_spawns"] = 1
        first = self.hire(0)
        sid = self.register(first, "w0")
        repo = self.repo()
        second = self.hire(1, dir="", worktree={"repo": repo, "branch": "fix/not-needed"})
        self.assertEqual(d.spawns[second]["status"], "queued")
        path = d.spawns[second]["worktree"]["path"]
        with patched("close_buttons") as cleared:
            code, out = d.cancel_spawn(second, d.sessions["s-lead"])
        self.assertEqual((code, out["spawn"]["status"]), (200, "cancelled"), out)
        cleared.assert_called_once_with(d.spawns[second])
        # The slot frees: the cancelled hire never starts, and its worktree is never made.
        d.sessions.pop(sid)
        d.start_queued()
        self.assertEqual((d.spawns[second]["status"], self.launched), ("cancelled", [first]))
        self.assertFalse(os.path.exists(path))
        # Again, and once it started: refused, pointing at retire.
        self.assertEqual(d.cancel_spawn(second, d.sessions["s-lead"])[0], 409)
        code, out = d.cancel_spawn(first, d.sessions["s-lead"])
        self.assertEqual(code, 409)
        self.assertIn("retire", out["error"])

    def test_an_agent_cancels_its_pending_start_and_its_discord_buttons_go(self):
        d.config["auto_approve_folders"] = []
        sp = self.hire(0)
        self.assertEqual(d.spawns[sp]["status"], "pending")
        d.spawns[sp]["discord_out"] = {"channel_id": "c1", "message_id": "42"}
        with patched("chat_clear_buttons") as cleared:
            self.assertEqual(d.cancel_spawn(sp, d.sessions["s-lead"])[0], 200)
            for _ in range(50):
                if cleared.called:
                    break
                time.sleep(0.02)
        cleared.assert_called_once_with("c1", "42")
        self.assertEqual(self.launched, [])
        self.assertNotIn(sp, [i["id"] for i in d.inbox_items()])  # no longer waits for you

    def test_another_session_of_the_asker_cancels_only_while_its_agent_is_known(self):
        d.config["auto_approve_folders"] = []
        sp = self.hire(0)
        # A later session of the same agent (after a restart), with an agent id the daemon doesn't know (or has deleted).
        d.sessions["s-lead2"] = {"id": "s-lead2", "name": "lead", "cwd": "/x/lead", "agent": "a-lead", "last_seen": time.time()}
        with unittest.mock.patch.dict(d.agents, clear=False):
            d.agents.pop("a-lead", None)
            code, out = d.cancel_spawn(sp, d.sessions["s-lead2"])
            self.assertEqual(code, 403, out)
            self.assertEqual(d.spawns[sp]["status"], "pending")
            d.agents["a-lead"] = {"id": "a-lead", "name": "lead"}
            self.assertEqual(d.cancel_spawn(sp, d.sessions["s-lead2"])[0], 200)

    def test_cancelling_reaches_the_askers_chain_and_no_other_lead(self):
        d.config["auto_approve_folders"] = []
        now = time.time()
        for n in ("boss", "peer"):
            d.sessions["s-" + n] = {"id": "s-" + n, "name": n, "cwd": "/x/" + n, "agent": "a-" + n, "last_seen": now}
            d.agent_of["s-" + n] = "a-" + n
        spaces = {"a-lead": "eng", "a-peer": "eng", "a-boss": "org", "a-other": "ops"}
        leads = {"eng": {"cwd": "/x/lead", "how": "set"}, "org": {"cwd": "/x/boss", "how": "set"}, "ops": {"cwd": "/x/other", "how": "set"}}
        with unittest.mock.patch.dict(d.config, {"agent_spaces": spaces, "space_leads": leads, "space_parents": {"eng": "org", "ops": "org"}}):
            for rec in d.sessions.values():
                rec.pop("_space", None)
            by_lead = self.hire(0)
            status, out = d.request_spawn({"by": "s-peer", "dir": self.dirs[1], "purpose": "help", "first_prompt": "go", "worker": True})
            self.assertEqual(status, 200, out)
            by_peer = out["id"]
            self.assertEqual(d.spawns[by_peer]["requester"]["space"], "eng")
            # A member of the space that isn't its lead, and the lead of a sibling space: neither may.
            self.assertEqual(d.cancel_spawn(by_lead, d.sessions["s-peer"])[0], 403)
            self.assertEqual(d.cancel_spawn(by_lead, d.sessions["s-other"])[0], 403)
            self.assertEqual(d.spawns[by_lead]["status"], "pending")
            # The lead of the asker's space, and the lead of a space above it, may; the asker is told who did it.
            self.assertEqual(d.cancel_spawn(by_peer, d.sessions["s-lead"])[0], 200)
            self.assertIn(f"lead cancelled {by_peer}", self.told("peer")[-1])
            self.assertEqual(d.cancel_spawn(by_lead, d.sessions["s-boss"])[0], 200)
            self.assertIn(f"boss cancelled {by_lead}", self.told("lead")[-1])
            self.assertEqual(d.cancel_spawn("s999", d.sessions["s-boss"])[0], 404)

    def test_your_deny_takes_a_queued_worker_out_of_the_queue(self):
        d.config["max_live_spawns"] = 1
        first = self.hire(0)
        self.register(first, "w0")
        queued = [self.hire(1), self.hire(2)]
        items = {i["id"]: i for i in d.inbox_items()}
        self.assertTrue(items[queued[0]]["queued"])
        self.assertIn("Queued", items[queued[0]]["title"])
        # Approve isn't for it: it was approved already and waits for a slot.
        code, out = d.decide_spawn(queued[0], True, "the web UI")
        self.assertEqual((code, d.spawns[queued[0]]["status"]), (409, "queued"))
        self.assertIn("worker slot", out["error"])
        code, out = d.inbox_act({"kind": "approval", "id": queued[0], "action": "deny"}, via="the web UI")
        self.assertEqual((code, d.spawns[queued[0]]["status"]), (200, "denied"), out)
        self.assertIn("took it out of the queue", self.told("lead")[-1])
        # Deny on its Discord post, and a relayed "Deny s.." button, reach a queued one too; Approve never does.
        with patched("chat_answer_press"):
            d.on_spawn_press({"custom_id": f"ps:{queued[1]}:0", "channel_id": "c1", "author": "you"})
            self.assertEqual(d.spawns[queued[1]]["status"], "queued")
        self.assertEqual(d.decide_relayed(f"Approve {queued[1]}", "chat"), [])
        self.assertEqual(d.decide_relayed(f"Deny {queued[1]}", "chat"), [f"denied {queued[1]}"])
        self.assertEqual(self.launched, [first])

    def test_discord_deny_on_a_queued_worker(self):
        d.config["max_live_spawns"] = 1
        self.register(self.hire(0), "w0")
        queued = self.hire(1)
        with patched("chat_answer_press"), patched("chat_via", lambda *a: "Discord"):
            d.on_spawn_press({"custom_id": f"ps:{queued}:1", "channel_id": "c1", "author": "you"})
        self.assertEqual(d.spawns[queued]["status"], "denied")

    def test_workers_that_waited_long_in_the_queue_still_start_one_slot_at_a_time(self):
        d.config["max_live_spawns"] = 1
        first = self.hire(0)
        sid = self.register(first, "w0")
        waiting = [self.hire(i) for i in (1, 2, 1)]
        for sp in waiting:
            d.spawns[sp]["updated"] -= 3600  # queued an hour ago, far past the grace for an unregistered worker
        d.sessions.pop(sid)  # one slot frees
        d.start_queued()
        self.assertEqual([d.spawns[sp]["status"] for sp in waiting], ["started", "queued", "queued"])
        self.assertEqual(len(d.live_workers()), 1)

    def test_a_worker_retires_once_its_tasks_are_closed_and_its_lead_hears_how_they_ended(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        status, out = d.send({"from": "s-lead", "to": "w0", "kind": "task", "text": "Fix the login copy"})
        self.assertEqual(status, 200, out)
        tid = out["task"]
        status, out = d.retire(sid, {})
        self.assertEqual(status, 409)
        self.assertIn(f"you still own {tid}", out["error"])
        self.assertEqual(d.update_task(tid, {"by": sid, "status": "done", "note": "Fixed."})[0], 200)
        with unittest.mock.patch.object(d, "terminate", wraps=d.terminate) as ended:
            self.assertEqual(d.retire(sid, {})[0], 200)
            ended.assert_called_once()
        self.assertEqual(d.spawns[sp]["status"], "retired")
        self.assertIn(f"w0 retired, {tid} done.", self.told("lead"))

    def test_a_retire_repeated_after_a_clear_tells_the_lead_only_once(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        self.assertEqual(d.retire(sid, {})[0], 200)
        told = d.spawns[sp]["updated"]
        with unittest.mock.patch.object(d, "tell_hirer") as tell:
            status, out = d.retire(sid, {})
        self.assertEqual(status, 200, out)
        tell.assert_not_called()
        self.assertEqual(d.spawns[sp]["updated"], told)

    def closes_on_exit(self, sid, terms):
        """The session ends as its plugin says it did after /exit; returns the hc commands peerlink ran then."""
        ran, started = [], []
        with patched("hc_terminal", side_effect=lambda a: terms.get(a, {})), patched("find_hc", return_value="/bin/hc"), \
                unittest.mock.patch.object(d.threading, "Thread", side_effect=lambda target, args, daemon: unittest.mock.Mock(start=lambda: started.append((target, args)))):
            d.session_gone(sid)
            with unittest.mock.patch("subprocess.run", side_effect=lambda argv, **_: ran.append(argv[1:]) or unittest.mock.Mock(returncode=0)):
                for target, args in started:
                    target(*args, wait=lambda s: None)
        return ran

    def test_retire_closes_the_worker_s_terminal_even_when_its_wrapper_keeps_a_shell_open(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        d.spawns[sp]["hc"] = "t5"
        d.sessions[sid]["terminal"] = "hc:t5@40"
        # Windows: PEERLINK_CLAUDE started claude through pwsh -NoExit, so the shell stays once claude exits.
        terms = {"t5": {"address": "t5", "state": "live", "pid": 40, "argv": ["pwsh.exe", "-NoExit", "-File", "C:\\x\\run-claude.ps1"],
                        "foreground": {}, "labels": {"peerlink.spawn": sp}}}
        self.assertEqual(d.retire(sid, {})[0], 200)
        self.assertEqual(self.closes_on_exit(sid, terms), [["kill", "t5"], ["rm", "t5"]])

    def test_a_standing_agent_s_terminal_stays_when_its_session_ends(self):
        status, out = d.request_spawn({"by": "s-lead", "dir": self.dirs[1], "purpose": "standing", "first_prompt": "go", "name": "notes"})
        self.assertEqual(status, 200, out)
        sid = self.register(out["id"], "notes")
        d.spawns[out["id"]]["hc"] = "t6"
        terms = {"t6": {"address": "t6", "state": "live", "pid": 41, "foreground": {}, "labels": {"peerlink.spawn": out["id"]}}}
        self.assertEqual(self.closes_on_exit(sid, terms), [])

    def test_a_worker_whose_session_ends_without_a_retire_keeps_its_terminal(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        d.spawns[sp]["hc"] = "t5"
        terms = {"t5": {"address": "t5", "state": "live", "pid": 40, "foreground": {}, "labels": {"peerlink.spawn": sp}}}
        self.assertEqual(self.closes_on_exit(sid, terms), [])

    def test_a_retired_worker_s_terminal_stays_while_it_is_live_in_a_new_session(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        d.spawns[sp]["hc"] = "t5"
        self.assertEqual(d.retire(sid, {})[0], 200)
        d.sessions["s-w0b"] = dict(d.sessions[sid], id="s-w0b", terminal="hc:t5@40")
        terms = {"t5": {"address": "t5", "state": "live", "pid": 40, "foreground": {}, "labels": {"peerlink.spawn": sp}}}
        self.assertEqual(self.closes_on_exit(sid, terms), [])

    def gone_agents_mail(self, i=0):
        """An agent that worked in folder i retired, and a message to it came in after."""
        d.agent_of["s-gone"] = "a-gone"
        d.inboxes["s-gone"] = [{"id": "m-old", "to": "s-gone", "to_name": "gone", "to_cwd": self.dirs[i], "text": "for gone"}]
        self.addCleanup(d.agent_of.pop, "s-gone", None)

    def ids(self, sid):
        return [m["id"] for m in d.inboxes.get(sid, [])]

    def test_a_hire_takes_its_first_prompt_but_not_mail_left_for_a_gone_agent_in_its_folder(self):
        sp = self.hire()
        self.gone_agents_mail()
        d.inboxes[f"spawn:{sp}"] = [{"id": "m-first", "to": f"spawn:{sp}", "to_cwd": self.dirs[0], "text": "Do the ticket"}]
        sid = self.register(sp, "w0")
        d.adopt(d.sessions[sid], spawn=d.spawns[sp])
        self.assertEqual(self.ids(sid), ["m-first"])
        self.assertEqual(self.ids("s-gone"), ["m-old"])

    def test_after_a_clear_a_hire_keeps_its_own_mail_and_still_takes_no_gone_agents(self):
        sid = self.register(self.hire(), "w0")
        d.sessions.pop(sid)
        d.inboxes[sid] = [{"id": "m-mine", "to": sid, "to_cwd": self.dirs[0], "text": "for w0"}]
        self.gone_agents_mail()
        # The same agent in a new session, succeeding the old one, as a /clear registers it: no spawn this time.
        new = {"id": "s-w0b", "name": "w0", "cwd": self.dirs[0], "agent": "a-w0", "last_seen": time.time()}
        d.sessions["s-w0b"], d.agent_of["s-w0b"] = new, "a-w0"
        self.addCleanup(d.agent_of.pop, "s-w0b", None)
        d.adopt(new, old=sid)
        self.assertEqual(self.ids("s-w0b"), ["m-mine"])
        self.assertEqual(self.ids("s-gone"), ["m-old"])

    def test_after_a_daemon_restart_a_hire_registering_again_takes_no_gone_agents_mail(self):
        sid = self.register(self.hire(), "w0")
        self.gone_agents_mail()
        # Back under its own session id, with no spawn and nothing it succeeds.
        d.adopt(d.sessions[sid])
        self.assertEqual(self.ids(sid), [])
        self.assertEqual(self.ids("s-gone"), ["m-old"])

    def test_a_standing_agent_a_spawn_restarts_keeps_the_mail_queued_for_it(self):
        status, out = d.request_spawn({"by": "s-lead", "dir": self.dirs[1], "purpose": "restart", "first_prompt": "Carry on", "name": "notes"})
        self.assertEqual(status, 200, out)
        sp = out["id"]
        # Its last session ended with a message still queued for it.
        d.agent_of["s-notes-old"] = "a-notes"
        self.addCleanup(d.agent_of.pop, "s-notes-old", None)
        d.inboxes["s-notes-old"] = [{"id": "m-own", "to": "s-notes-old", "to_cwd": self.dirs[1], "text": "for notes"}]
        sid = self.register(sp, "notes")
        d.adopt(d.sessions[sid], spawn=d.spawns[sp])
        # Its own mail, beside the first prompt the spawn queued for it.
        self.assertIn("m-own", self.ids(sid))
        self.assertNotIn("s-notes-old", d.inboxes)

    def test_only_the_lead_that_hired_a_worker_retires_it_and_a_standing_agent_never_is(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        self.assertEqual(d.retire("s-other", {"agent": "w0"})[0], 403)
        status, out = d.retire("s-lead", {})
        self.assertEqual(status, 403)
        self.assertIn("you stay running", out["error"])
        status, out = d.retire("s-lead", {"agent": "w0"})
        self.assertEqual(status, 200, out)
        self.assertTrue(d.sessions[sid].get("terminate"))

    def idle_for(self, sid, s):
        """The worker's last turn ended, and the last message came to it, s seconds ago."""
        d.sessions[sid].update(busy=False, busy_since=time.time() - s, last_msg_in=time.time() - s)

    def nudges(self):
        return [t for t in self.told("lead") if "has been idle 15m: retire it, give it work, or message it if it's waiting." in t]

    def test_an_idle_worker_s_lead_is_nudged_once_at_15m(self):
        sid = self.register(self.hire(), "w0")
        self.idle_for(sid, d.IDLE_NUDGE_S - 30)
        d.reap()
        self.assertEqual(self.nudges(), [])
        self.idle_for(sid, d.IDLE_NUDGE_S + 5)
        d.reap()
        d.reap()
        self.assertEqual(self.nudges(), ["w0 has been idle 15m: retire it, give it work, or message it if it's waiting."])
        self.assertTrue(d.inboxes["s-lead"][-1].get("wake"))
        self.assertFalse(d.sessions[sid].get("terminate"))

    def hired_by_other(self):
        """A worker `other` hired, in a space whose lead is `lead`; returns its session id."""
        d.config["auto_approve_folders"] = ["/x/lead", "/x/other"]
        status, out = d.request_spawn({"by": "s-other", "dir": self.dirs[0], "purpose": "one ticket", "first_prompt": "Do the ticket",
                                       "name": "w0", "worker": True})
        self.assertEqual(status, 200, out)
        return self.register(out["id"], "w0")

    def test_an_idle_notice_goes_to_the_hiring_agent_alone_while_it_is_live(self):
        space = d.space_of(d.sessions["s-other"])[0]
        with unittest.mock.patch.dict(d.config, {"space_leads": {space: {"cwd": "/x/lead", "how": "set"}}}):
            sid = self.hired_by_other()
            self.idle_for(sid, d.IDLE_NUDGE_S + 5)
            d.reap()
        self.assertEqual(len([t for t in self.told("other") if "has been idle 15m" in t]), 1)
        self.assertEqual([t for t in self.told("lead") if "has been idle" in t], [])
        # The retire notice too.
        self.idle_for(sid, d.IDLE_RETIRE_S + 5)
        with unittest.mock.patch.dict(d.config, {"space_leads": {space: {"cwd": "/x/lead", "how": "set"}}}):
            d.reap()
        self.assertEqual(len([t for t in self.told("other") if "so peerlink retired it" in t]), 1)
        self.assertEqual([t for t in self.told("lead") if "retired" in t], [])

    def test_an_idle_notice_goes_to_the_space_lead_once_the_hiring_agent_is_gone(self):
        space = d.space_of(d.sessions["s-other"])[0]
        with unittest.mock.patch.dict(d.config, {"space_leads": {space: {"cwd": "/x/lead", "how": "set"}}}):
            sid = self.hired_by_other()
            d.sessions["s-other"]["last_seen"] = time.time() - 86400
            self.assertFalse(d.is_live(d.sessions["s-other"]))
            self.idle_for(sid, d.IDLE_NUDGE_S + 5)
            d.reap()
            self.assertEqual(len([t for t in self.told("lead") if "has been idle 15m" in t]), 1)
            self.idle_for(sid, d.IDLE_RETIRE_S + 5)
            d.reap()
        self.assertEqual(len([t for t in self.told("lead") if "so peerlink retired it" in t]), 1)
        self.assertEqual([t for t in self.told("other") if "idle" in t or "retired" in t], [])

    def test_an_idle_notice_follows_the_hiring_agent_into_a_new_session(self):
        # The hirer's session ended and the same agent is live again under a new session id, as after /clear.
        space = d.space_of(d.sessions["s-other"])[0]
        with unittest.mock.patch.dict(d.config, {"space_leads": {space: {"cwd": "/x/lead", "how": "set"}}}):
            sid = self.hired_by_other()
            d.sessions["s-other"]["last_seen"] = time.time() - 86400
            d.sessions["s-other2"] = {"id": "s-other2", "name": "other", "cwd": "/x/other", "agent": "a-other", "last_seen": time.time()}
            d.agent_of["s-other2"] = "a-other"
            self.addCleanup(d.agent_of.pop, "s-other2", None)
            self.addCleanup(d.sessions.pop, "s-other2", None)
            self.idle_for(sid, d.IDLE_NUDGE_S + 5)
            d.reap()
            self.assertEqual(len([t for t in self.told("other2") if "has been idle 15m" in t]), 1)
            self.idle_for(sid, d.IDLE_RETIRE_S + 5)
            d.reap()
        self.assertEqual(len([t for t in self.told("other2") if "so peerlink retired it" in t]), 1)
        self.assertEqual([t for t in self.told("other") + self.told("lead") if "idle" in t or "retired" in t], [])

    def test_an_idle_notice_for_a_pruned_hirer_goes_to_its_folder_s_space_lead(self):
        # No session and no agent_of entry is left for the hirer: only its cwd is known.
        space = d.space_of(d.sessions["s-other"])[0]
        with unittest.mock.patch.dict(d.config, {"space_leads": {space: {"cwd": "/x/lead", "how": "set"}}}):
            sid = self.hired_by_other()
            d.sessions.pop("s-other")
            d.agent_of.pop("s-other", None)
            self.idle_for(sid, d.IDLE_NUDGE_S + 5)
            d.reap()
            self.assertEqual(len([t for t in self.told("lead") if "has been idle 15m" in t]), 1)
            self.idle_for(sid, d.IDLE_RETIRE_S + 5)
            d.reap()
        self.assertEqual(len([t for t in self.told("lead") if "so peerlink retired it" in t]), 1)

    def test_an_idle_notice_for_a_pruned_hirer_with_no_lead_goes_to_whoever_runs_in_its_folder(self):
        sid = self.hired_by_other()
        d.sessions.pop("s-other")
        d.agent_of.pop("s-other", None)
        d.sessions["s-other3"] = {"id": "s-other3", "name": "other3", "cwd": "/x/other", "agent": "a-other3", "last_seen": time.time()}
        self.addCleanup(d.sessions.pop, "s-other3", None)
        self.idle_for(sid, d.IDLE_NUDGE_S + 5)
        d.reap()
        self.assertEqual(len([t for t in self.told("other3") if "has been idle 15m" in t]), 1)
        self.assertEqual([t for t in self.told("lead") if "idle" in t], [])

    def test_a_worker_idle_30m_is_retired_with_its_summary_left_on_its_task(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        status, out = d.send({"from": "s-lead", "to": "w0", "kind": "task", "text": "Fix the login copy"})
        self.assertEqual(status, 200, out)
        d.take_inbox(sid)
        d.sessions[sid]["summary"] = "Login copy fixed on branch login-copy; PR not opened yet"
        self.idle_for(sid, d.IDLE_RETIRE_S + 5)
        with unittest.mock.patch.object(d, "terminate", wraps=d.terminate) as ended:
            d.reap()
            ended.assert_called_once()
        self.assertEqual(d.spawns[sp]["status"], "retired")
        self.assertTrue(d.sessions[sid].get("terminate"))
        note = d.tasks[out["task"]]["log"][-1]
        self.assertEqual((note["by"], note["kind"]), ("w0", "note"))
        self.assertIn("Handoff from w0, retired after 30m idle: Login copy fixed on branch login-copy", note["text"])
        self.assertIn(f"w0 was idle 30m, so peerlink retired it; it still owns {out['task']}: reassign or cancel them.", self.told("lead"))
        d.reap()  # retired once, never again
        self.assertEqual(len([t for t in self.told("lead") if "so peerlink retired it" in t]), 1)

    def test_a_turn_or_a_message_resets_the_idle_clock_and_arms_the_nudge_again(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        self.idle_for(sid, d.IDLE_NUDGE_S + 5)
        d.reap()
        self.assertEqual(len(self.nudges()), 1)
        # A turn: busy, then idle again just now.
        d.set_busy(d.sessions[sid], True)
        d.reap()
        d.set_busy(d.sessions[sid], False)
        d.reap()
        self.assertEqual(len(self.nudges()), 1)
        self.idle_for(sid, d.IDLE_NUDGE_S + 5)
        d.reap()
        self.assertEqual(len(self.nudges()), 2)
        # A message to it, read without a turn: the clock starts again from it.
        self.idle_for(sid, d.IDLE_RETIRE_S + 5)
        self.assertEqual(d.send({"from": "s-lead", "to": "w0", "text": "Still there?"})[0], 200)
        d.reap()
        d.take_inbox(sid)
        d.reap()
        self.assertEqual(d.spawns[sp]["status"], "started")
        self.assertFalse(d.sessions[sid].get("terminate"))
        self.assertEqual(len(self.nudges()), 2)

    def retire_w0_for_idling(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        self.idle_for(sid, d.IDLE_RETIRE_S + 5)
        d.reap()
        self.assertEqual(d.spawns[sp]["status"], "retired")
        self.assertTrue(d.sessions[sid]["terminate"].get("idle"))
        return sp, sid

    def called_off(self):
        return [t for t in self.told("lead") if "idle retire is called off" in t]

    def test_a_message_that_lands_after_an_idle_retire_began_calls_it_off(self):
        sp, sid = self.retire_w0_for_idling()
        status, out = d.send({"from": "s-lead", "to": "w0", "text": "Do not exit: the E2E is still running."})
        self.assertEqual(status, 200, out)
        self.assertFalse(d.sessions[sid].get("terminate"))
        self.assertEqual(d.spawns[sp]["status"], "started")
        self.assertEqual(len(self.called_off()), 1)
        self.assertIn(f"w0 got {out['id']} from lead before it ended", self.called_off()[0])
        # Its idle clock starts again from that message: nothing retires it on the next sweep.
        d.take_inbox(sid)
        d.reap()
        self.assertFalse(d.sessions[sid].get("terminate"))
        self.assertEqual(d.spawns[sp]["status"], "started")

    def test_a_turn_that_starts_after_an_idle_retire_began_calls_it_off(self):
        sp, sid = self.retire_w0_for_idling()
        d.set_busy(d.sessions[sid], True)
        self.assertFalse(d.sessions[sid].get("terminate"))
        self.assertEqual(d.spawns[sp]["status"], "started")
        self.assertIn("w0 started a turn before it ended", self.called_off()[0])

    def test_peerlink_s_own_notes_and_a_retire_the_lead_asked_for_are_not_called_off(self):
        sp, sid = self.retire_w0_for_idling()
        with d.lock:
            d.task_message(None, d.sessions[sid]["cwd"], "a note from peerlink", prefer=d.sessions[sid])
        self.assertTrue(d.sessions[sid].get("terminate"))
        # The lead retires its other worker itself: a message after that doesn't keep it.
        sp1 = self.hire(1)
        sid1 = self.register(sp1, "w1")
        self.assertEqual(d.retire("s-lead", {"agent": "w1"})[0], 200)
        self.assertEqual(d.send({"from": "s-other", "to": "w1", "text": "wait"})[0], 200)
        d.set_busy(d.sessions[sid1], True)
        self.assertTrue(d.sessions[sid1].get("terminate"))
        self.assertEqual(d.spawns[sp1]["status"], "retired")

    def test_a_retire_the_lead_asks_for_during_an_idle_retire_is_not_called_off(self):
        sp, sid = self.retire_w0_for_idling()
        idle_ask = d.sessions[sid]["terminate"]
        told = len(self.told("lead"))
        status, out = d.retire("s-lead", {"agent": "w0"})
        self.assertEqual(status, 200, out)
        self.assertEqual(out["note"], "You retired w0")
        self.assertEqual(len(self.told("lead")), told, "the lead heard of the retire twice")
        asked = d.sessions[sid]["terminate"]
        self.assertIsNot(asked, idle_ask)
        self.assertFalse(asked.get("idle"))
        self.assertEqual(d.send({"from": "s-other", "to": "w0", "text": "wait"})[0], 200)
        d.set_busy(d.sessions[sid], True)
        self.assertIs(d.sessions[sid]["terminate"], asked)
        self.assertEqual(d.spawns[sp]["status"], "retired")
        self.assertEqual(self.called_off(), [])
        # The idle ask's hard_stop sees it replaced and leaves the end to the lead's.
        killed, steps, wait = self.hard_stop_rig(sid)
        REAL_HARD_STOP(sid, grace=60, asked=idle_ask, wait=wait)
        self.assertEqual(killed, [])
        self.assertIn(sid, d.sessions)

    def test_a_web_ui_terminate_during_an_idle_retire_is_not_called_off(self):
        sp, sid = self.retire_w0_for_idling()
        self.assertEqual(d.terminate(sid, "the web UI"), (200, {"ok": True}))
        self.assertEqual(d.sessions[sid]["terminate"]["by"], "the web UI")
        self.assertEqual(d.send({"from": "s-lead", "to": "w0", "text": "wait"})[0], 200)
        d.set_busy(d.sessions[sid], True)
        self.assertEqual(d.sessions[sid]["terminate"]["by"], "the web UI")
        self.assertEqual(d.spawns[sp]["status"], "retired")
        self.assertEqual(self.called_off(), [])
        # A second idle ask never replaces one you made.
        self.assertTrue(d.terminate(sid, "peerlink", idle=True)[1].get("already"))
        self.assertFalse(d.sessions[sid]["terminate"].get("idle"))

    def test_once_its_plugin_says_it_is_exiting_an_idle_retire_is_not_called_off(self):
        sp, sid = self.retire_w0_for_idling()
        with d.lock:
            self.assertTrue(d.exiting(d.sessions[sid]))
        self.assertEqual(d.send({"from": "s-lead", "to": "w0", "text": "wait"})[0], 200)
        d.set_busy(d.sessions[sid], True)
        self.assertTrue(d.sessions[sid].get("terminate"))
        self.assertEqual(d.spawns[sp]["status"], "retired")
        self.assertEqual(self.called_off(), [])

    def test_a_plugin_whose_idle_retire_was_called_off_is_told_to_stay(self):
        sp, sid = self.retire_w0_for_idling()
        d.send({"from": "s-lead", "to": "w0", "text": "wait"})  # lands after the heartbeat that carried the retire
        with d.lock:
            self.assertFalse(d.exiting(d.sessions[sid]))
        self.assertEqual(d.spawns[sp]["status"], "started")

    def test_the_sweep_looks_again_before_retiring_a_worker_a_message_just_reached(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        self.idle_for(sid, d.IDLE_RETIRE_S + 5)
        with d.lock:
            found = d.sweep_idle_workers(time.time())
        self.assertEqual([r["id"] for r, _ in found], [sid])
        d.sessions[sid]["last_msg_in"] = time.time()  # a message came between the sweep and the retire
        d.retire_idle(*found[0])
        self.assertFalse(d.sessions[sid].get("terminate"))
        self.assertEqual(d.spawns[sp]["status"], "started")

    def hard_stop_rig(self, sid):
        """Runs the real hard_stop for sid with a claude process that never ends by itself; returns what it killed
        and a wait() that runs `step` each time it would sleep."""
        d.sessions[sid]["pid"] = 4242
        killed, steps = [], []
        ps = unittest.mock.Mock(stdout="claude\n")
        p1 = unittest.mock.patch.object(d.subprocess, "run", lambda *a, **k: ps)
        p2 = unittest.mock.patch.object(d.os, "kill", lambda pid, sig: killed.append(sig))
        p3 = unittest.mock.patch.object(d, "session_gone", lambda s: d.sessions.pop(s, None))
        for p in (p1, p2, p3):
            p.start()
            self.addCleanup(p.stop)

        def wait(s):
            steps.append(s)
            if self.step:
                self.step(len(steps))
            if sid in d.sessions:
                d.sessions[sid]["last_seen"] = d.time.time()  # it still checks in
        self.step = None
        return killed, steps, wait

    def hard_stop_through_a_turn(self, os_name):
        """hard_stop on a worker the lead retired, in a turn for three looks, with os.name set to os_name."""
        sid = self.register(self.hire(), "w0")
        self.assertEqual(d.retire("s-lead", {"agent": "w0"})[0], 200)  # the lead's own retire: a turn doesn't call it off
        asked = d.sessions[sid]["terminate"]
        killed, steps, wait = self.hard_stop_rig(sid)
        d.set_busy(d.sessions[sid], True)  # in a turn when the grace minute is up

        def step(n):
            if n <= 4:
                self.assertEqual(killed, [], "ended mid-turn")
            if n == 4:
                d.set_busy(d.sessions[sid], False)
        self.step = step
        with unittest.mock.patch.object(d.os, "name", os_name):
            REAL_HARD_STOP(sid, grace=60, asked=asked, wait=wait)
        self.assertNotIn(sid, d.sessions)
        return killed, steps

    @unittest.skipUnless(hasattr(signal, "SIGKILL"), "no SIGKILL on this OS")
    def test_hard_stop_waits_out_a_turn_before_ending_the_process(self):
        killed, steps = self.hard_stop_through_a_turn("posix")
        # The grace minute, three looks while the turn runs, then SIGTERM and 5 s before SIGKILL.
        self.assertEqual(steps, [60, d.HARD_STOP_POLL_S, d.HARD_STOP_POLL_S, d.HARD_STOP_POLL_S, 5])
        self.assertEqual(killed, [signal.SIGTERM, 0, signal.SIGKILL])

    def test_hard_stop_on_windows_waits_out_a_turn_then_ends_the_process_outright(self):
        killed, steps = self.hard_stop_through_a_turn("nt")
        # The same wait for the turn, but on Windows SIGTERM ends it outright: no 5 s, no SIGKILL.
        self.assertEqual(steps, [60, d.HARD_STOP_POLL_S, d.HARD_STOP_POLL_S, d.HARD_STOP_POLL_S])
        self.assertEqual(killed, [signal.SIGTERM])

    def test_hard_stop_leaves_a_worker_whose_idle_retire_was_called_off(self):
        sp, sid = self.retire_w0_for_idling()
        asked = d.sessions[sid]["terminate"]
        killed, steps, wait = self.hard_stop_rig(sid)
        self.step = lambda n: self.assertEqual(d.send({"from": "s-lead", "to": "w0", "text": "Stay"})[0], 200) if n == 1 else None
        REAL_HARD_STOP(sid, grace=60, asked=asked, wait=wait)
        self.assertEqual(killed, [])
        self.assertIn(sid, d.sessions)

    def test_hard_stop_ends_a_turn_that_runs_past_its_cap(self):
        sp, sid = self.retire_w0_for_idling()
        killed, steps, wait = self.hard_stop_rig(sid)
        d.sessions[sid]["busy"] = True
        clock = [time.time()]
        self.step = lambda n: clock.__setitem__(0, clock[0] + d.HARD_STOP_BUSY_CAP_S / 3)
        with unittest.mock.patch.object(d.time, "time", lambda: clock[0]):
            # A retire the lead asked for: a turn doesn't call it off, and busy stays set from here on.
            asked = d.sessions[sid]["terminate"] = {"by": "lead", "ts": clock[0]}
            REAL_HARD_STOP(sid, grace=60, asked=asked, wait=wait)
        self.assertTrue(killed)
        self.assertLessEqual(len(steps), 5)

    def test_a_standing_agent_is_never_nudged_or_retired_however_long_it_idles(self):
        standing = d.request_spawn({"by": "s-lead", "dir": self.dirs[0], "purpose": "a lead", "first_prompt": "go", "name": "w0"})[1]["id"]
        sid = self.register(standing, "w0")
        for s in (sid, "s-other"):
            self.idle_for(s, 10 * d.IDLE_RETIRE_S)
        d.reap()
        self.assertEqual(self.nudges(), [])
        self.assertEqual(d.spawns[standing]["status"], "started")
        self.assertFalse(d.sessions[sid].get("terminate") or d.sessions["s-other"].get("terminate"))

    def test_a_queued_hire_starts_once_an_idle_worker_is_retired(self):
        d.config["max_live_spawns"] = 1
        first = self.hire(0)
        sid = self.register(first, "w0")
        second = self.hire(1)
        self.assertEqual(d.spawns[second]["status"], "queued")
        self.idle_for(sid, d.IDLE_RETIRE_S + 5)
        d.reap()
        self.assertEqual(d.spawns[first]["status"], "retired")
        self.assertEqual(d.spawns[second]["status"], "started")
        self.assertEqual(self.launched, [first, second])

    def hold_limit(self):
        """The account's usage limit holds from now, as an agent's turn that died on it reports."""
        for store in (d.usage_limit, d.lifting, d.limit_lifted):
            self.addCleanup(store.update, dict(store))
            self.addCleanup(store.clear)
        d.usage_limit.update({"since": time.time(), "resets_at": None, "kind": "", "by": "w0"})

    def test_a_worker_idle_past_the_retire_time_while_the_limit_holds_is_kept_and_its_lead_not_nudged(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        self.hold_limit()
        self.idle_for(sid, d.IDLE_RETIRE_S + 5)
        d.reap()
        d.reap()
        self.assertEqual(d.spawns[sp]["status"], "started")
        self.assertFalse(d.sessions[sid].get("terminate"))
        self.assertEqual(self.nudges(), [])

    def test_once_the_limit_lifts_a_worker_is_nudged_and_retired_only_counting_from_the_lift(self):
        sp = self.hire()
        sid = self.register(sp, "w0")
        self.hold_limit()
        self.idle_for(sid, 3 * d.IDLE_RETIRE_S)
        d.reap()
        clock = [time.time()]

        def wait(s):
            """s seconds pass, with every agent still connected, then the sweep runs."""
            clock[0] += s
            for x in ("s-lead", "s-other", sid):
                d.sessions[x]["last_seen"] = clock[0]
            d.reap()
        with unittest.mock.patch.object(d.time, "time", lambda: clock[0]):
            d.lift_limit("a test")
            wait(0)
            # Idle for an hour and a half, but only just now could it do anything.
            self.assertEqual(d.spawns[sp]["status"], "started")
            self.assertEqual(self.nudges(), [])
            wait(d.IDLE_NUDGE_S + 5)
            self.assertEqual(len(self.nudges()), 1)
            wait(d.IDLE_RETIRE_S - d.IDLE_NUDGE_S - 30)
            self.assertEqual(d.spawns[sp]["status"], "started")
            self.assertFalse(d.sessions[sid].get("terminate"))
            wait(60)
        self.assertEqual(d.spawns[sp]["status"], "retired")
        self.assertTrue(d.sessions[sid]["terminate"].get("idle"))

    def repo(self):
        root = tempfile.mkdtemp(prefix="wt-")
        repo = os.path.join(root, "app")
        os.mkdir(repo)
        for args in (["init", "-q", "-b", "main"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "start"]):
            d.subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)
        return repo

    def test_a_worker_starts_in_a_new_worktree_made_when_it_starts_and_kept_when_it_retires(self):
        repo = self.repo()
        sp = self.hire(dir="", worktree={"repo": repo, "branch": "fix/login-copy", "base": "main"})
        path = os.path.join(self.wt_root, "app", "fix-login-copy")  # the slash made safe, and the folders above it made
        self.assertEqual(os.path.normcase(os.path.realpath(d.spawns[sp]["dir"])), os.path.normcase(os.path.realpath(path)))
        wt = d.spawns[sp]["worktree"]
        self.assertTrue(wt["created"] and os.path.isdir(wt["path"]))
        self.assertEqual(d.git(wt["path"], "rev-parse", "--abbrev-ref", "HEAD"), (0, "fix/login-copy"))
        self.assertEqual(self.trusted, [wt["path"]])
        # A lead-made link with another agent ends when it retires; its worktree stays, and the lead is told how to remove it.
        sid = self.register(sp, "w0")
        d.config.setdefault("agent_links", []).append(["a-other", "a-w0"])
        d.config.setdefault("link_info", {})["a-other|a-w0"] = {"by": ["lead"], "why": "", "task": "", "ts": 0}
        self.assertEqual(d.retire(sid, {})[0], 200)
        self.assertNotIn(["a-other", "a-w0"], d.config["agent_links"])
        self.assertTrue(os.path.isdir(wt["path"]))
        self.assertIn("worktree remove", self.told("lead")[-1])
        # An existing branch is checked out rather than made again; a folder in the way, or no repo, is refused up front.
        d.git(repo, "branch", "fix/other")
        other = self.hire(1, dir="", worktree={"repo": repo, "branch": "fix/other"})
        self.assertEqual(d.git(d.spawns[other]["dir"], "rev-parse", "--abbrev-ref", "HEAD"), (0, "fix/other"))
        busy = tempfile.mkdtemp()
        status, out = d.request_spawn({"by": "s-lead", "dir": busy, "purpose": "p", "first_prompt": "f", "worktree": {"repo": repo, "branch": "x"}})
        self.assertEqual(status, 400)
        self.assertIn("isn't a worktree on x", out["error"])
        self.assertEqual(d.request_spawn({"by": "s-lead", "purpose": "p", "first_prompt": "f", "worktree": {"repo": busy, "branch": "x"}})[0], 400)

    def test_dir_naming_the_repo_puts_the_worktree_in_the_default_folder(self):
        repo = self.repo()
        sp = self.hire(dir=repo, worktree={"repo": repo, "branch": "fix-relay"})
        self.assertEqual(d.spawns[sp]["dir"], os.path.join(self.wt_root, "app", "fix-relay"))
        # The repo can come from dir alone.
        other = self.hire(1, dir=repo, worktree={"branch": "fix-copy"})
        self.assertEqual(d.git(d.spawns[other]["dir"], "rev-parse", "--abbrev-ref", "HEAD"), (0, "fix-copy"))

    def test_the_worktree_root_defaults_to_repos_worktrees_and_can_be_set(self):
        repo = self.repo()
        home = tempfile.mkdtemp()
        with unittest.mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            for unset in (None, "", "  "):  # never set, or emptied in Settings: the default
                if unset is None:
                    d.config.pop("worktree_root", None)
                else:
                    d.config["worktree_root"] = unset
                wt, why = d.plan_worktree({"repo": repo, "branch": "feature/new-login"}, "")
                self.assertEqual(why, "")
                self.assertEqual(wt["path"], os.path.join(home, "Repos", "worktrees", "app", "feature-new-login"))
            self.assertFalse(os.path.exists(os.path.join(home, "Repos")))  # nothing is made until it starts
            d.config["worktree_root"] = "~/src/trees"
            wt, _ = d.plan_worktree({"repo": repo, "branch": "fix"}, "")
            self.assertEqual(wt["path"], os.path.join(home, "src", "trees", "app", "fix"))
        # An explicit dir still wins over the root.
        d.config["worktree_root"] = self.wt_root
        mine = os.path.join(tempfile.mkdtemp(), "my-tree")
        sp = self.hire(dir=mine, worktree={"repo": repo, "branch": "fix/explicit"})
        self.assertEqual(d.spawns[sp]["dir"], mine)
        self.assertEqual(d.git(mine, "rev-parse", "--abbrev-ref", "HEAD"), (0, "fix/explicit"))
        self.assertFalse(os.path.exists(self.wt_root))

    def test_two_repos_with_the_same_name_never_share_a_worktree(self):
        first, second = self.repo(), self.repo()  # both named app, in different folders
        sp = self.hire(dir="", worktree={"repo": first, "branch": "fix"})
        path = os.path.join(self.wt_root, "app", "fix")
        self.assertEqual(d.spawns[sp]["dir"], path)
        # The other app's fix lands on the same folder: refused up front, and again at start if it got that far.
        status, out = d.request_spawn({"by": "s-lead", "purpose": "p", "first_prompt": "f", "worktree": {"repo": second, "branch": "fix"}})
        self.assertEqual(status, 400)
        self.assertIn("already exists for another repo", out["error"])
        top = d.git(second, "rev-parse", "--show-toplevel")[1]
        self.assertIn("another repo", d.make_worktree({"id": "s-x", "worktree": {"path": path, "repo": top, "branch": "fix", "base": "HEAD"}}))
        # The same repo's own worktree on that branch is still taken as it is.
        wt, why = d.plan_worktree({"repo": first, "branch": "fix"}, "")
        self.assertEqual((why, wt["path"]), ("", path))

    def test_a_session_reloaded_onto_newer_tools_is_told_what_they_take_once(self):
        rec = d.sessions["s-lead"]
        rec["plugin"] = "0.9.65"
        with d.lock:
            d.tool_changes_notice(rec, "0.9.65", "0.9.67")
            d.tool_changes_notice(rec, "0.9.66", "0.9.67")
            d.tool_changes_notice(rec, "", "0.9.67")
        told = [m for m in d.inboxes.get("s-lead", []) if m["from"] == "peerlink"]
        self.assertEqual(len(told), 1)
        self.assertEqual(told[0]["kind"], "announcement")  # read at its next turn, never starts one
        self.assertIn("worktree", told[0]["text"])

    def test_a_worktree_sits_in_its_repos_space(self):
        repo = self.repo()
        for folder, text in ((os.path.dirname(repo), "space: hq\n"), (repo, "space: shopfront\nparent: hq\nrole: the lead\n")):
            with open(os.path.join(folder, ".peerlink"), "w") as f:
                f.write(text)
        wt = os.path.join(self.wt_root, "app", "fix")
        d.git(repo, "worktree", "add", "-q", "-b", "fix", wt)
        self.assertEqual(os.path.realpath(d.find_space_file(wt)), os.path.realpath(os.path.join(repo, ".peerlink")))
        rec = {"id": "s-x", "cwd": wt}
        self.assertEqual(d.space_of(rec)[:2], ("shopfront", "file"))
        self.assertEqual(d.folder_role(rec), "")  # the lead's role stays the lead's
        # A plain folder beside the repo still finds the one above it.
        plain = repo + "-notes"
        os.mkdir(plain)
        self.assertEqual(d.find_space_file(plain), os.path.join(os.path.dirname(repo), ".peerlink"))

    def test_a_hire_says_its_model_and_effort_and_gets_them(self):
        status, out = d.request_spawn({"by": "s-lead", "dir": self.dirs[0], "purpose": "p", "first_prompt": "f",
                                        "model": "opus", "effort": "high", "worker": True})
        self.assertEqual((status, out["model"], out["effort"]), (200, "opus", "high"))
        self.assertIn("--model opus --effort high", out["note"])
        self.assertEqual(d.launch_args(d.spawns[out["id"]]), ["--model", "opus", "--effort", "high"])
        for bad in ({"effort": "huge"}, {"model": "opus; rm -rf ~"}):
            status, out = d.request_spawn({"by": "s-lead", "dir": self.dirs[1], "purpose": "p", "first_prompt": "f", **bad})
            self.assertEqual(status, 400, bad)

    def test_a_folder_is_marked_trusted_only_when_nothing_above_it_is(self):
        home = tempfile.mkdtemp()
        conf = os.path.join(home, ".claude.json")
        with open(conf, "w") as f:
            json.dump({"projects": {os.path.join(home, "Repos"): {"hasTrustDialogAccepted": True}}, "other": 1}, f)
        with unittest.mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            self.real_trust(os.path.join(home, "Repos", "app-wt-x"))
            with open(conf) as f:
                self.assertEqual(len(json.load(f)["projects"]), 1)  # under a trusted folder already
            self.real_trust(os.path.join(home, "work", "app-wt-y"))
            with open(conf) as f:
                data = json.load(f)
        self.assertTrue(data["projects"][d.claude_project_key(os.path.join(home, "work", "app-wt-y"))]["hasTrustDialogAccepted"])
        self.assertEqual(data["other"], 1)

    def test_the_night_guard_holds_its_hours_and_refuses_hires_in_them(self):
        at = lambda h: time.mktime((2026, 11, 21, h, 30, 0, 0, 0, -1))
        d.config["night_guard"] = "22-8"
        self.assertEqual([d.night_guard_on(at(h)) for h in (21, 22, 3, 8)], [False, True, True, False])
        d.config["night_guard"] = "1-5"
        self.assertEqual([d.night_guard_on(at(h)) for h in (0, 1, 4, 5)], [False, True, True, False])
        with patched("night_guard_on", lambda now=None: True):
            status, out = d.request_spawn({"by": "s-lead", "dir": self.dirs[0], "purpose": "p", "first_prompt": "f", "worker": True})
        self.assertEqual(status, 409)
        self.assertIn("night guard", out["error"])
        self.assertEqual(d.config_value("night_guard", "25-3")[0], None)
        self.assertEqual(d.config_value("night_guard", " 22-8 "), ("22-8", None))
        self.assertIn("max_live_spawns", d.BROWSER_ONLY_SETTINGS)


class WorktreeRootOnlyFromYourBrowser(unittest.TestCase):
    def test_an_agent_cannot_move_where_worktrees_go(self):
        from rig import Rig
        self.assertIn("worktree_root", d.BROWSER_ONLY_SETTINGS)
        with Rig(env={"PEERLINK_TEST": "1"}) as rig:
            code, out = rig.call("PUT", "/api/config", {"worktree_root": "/tmp/elsewhere"})
            self.assertEqual(code, 403)
            self.assertIn("worktree_root", out["error"])
            self.assertEqual(rig.user("GET", "/api/config")["worktree_root"], "~/Repos/worktrees")
            self.assertEqual(rig.user("PUT", "/api/config", {"worktree_root": "/tmp/trees"})["worktree_root"], "/tmp/trees")


class HerdrLaunchTest(unittest.TestCase):
    def setUp(self):
        # These tests drive launch() itself, with every launcher stubbed: turn off the test run's no-launch default
        # (launchguard still refuses any real claude, hc or tmux).
        p = unittest.mock.patch.dict(os.environ, {"PEERLINK_NO_LAUNCH": ""})
        p.start()
        self.addCleanup(p.stop)
        # No login shell to ask about an alias, unless a test says otherwise; no herdr app to name tabs.
        # Not on Windows either, whatever this runs on: that path has its own test.
        for target, fake in (("user_shell", lambda: ""), ("name_herdr_tab", lambda *a: None), ("IS_WINDOWS", False)):
            p = patched(target, fake)
            p.start()
            self.addCleanup(p.stop)

    def test_claude_starts_through_your_shell_when_you_have_an_alias_for_it(self):
        def run_with(out):
            return lambda argv, **kw: unittest.mock.Mock(returncode=0, stdout=out, stderr="")
        with patched("user_shell", lambda: "/bin/zsh"), unittest.mock.patch.dict(os.environ, {"PEERLINK_CLAUDE": ""}):
            with unittest.mock.patch.object(d.subprocess, "run", run_with("claude: alias\n")):
                self.assertEqual(d.claude_argv("/bin/claude"), ["/bin/zsh", "-lic", "claude"])
                self.assertEqual(d.claude_argv("/bin/claude", ["--model", "opus"]), ["/bin/zsh", "-lic", "claude --model opus"])
            with unittest.mock.patch.object(d.subprocess, "run", run_with("claude: command\n")):
                self.assertEqual(d.claude_argv("/bin/claude"), ["/bin/claude"])
                self.assertEqual(d.claude_argv("/bin/claude", ["--effort", "low"]), ["/bin/claude", "--effort", "low"])

    def test_on_windows_claude_starts_through_powershell_when_your_profile_defines_it(self):
        def run_with(outs):
            return lambda argv, **kw: unittest.mock.Mock(returncode=0, stdout=outs[os.path.basename(argv[0])], stderr="")
        which = {"pwsh": "C:/ps7/pwsh.exe", "powershell": "C:/ps5/powershell.exe"}
        with unittest.mock.patch.object(d, "IS_WINDOWS", True), unittest.mock.patch.dict(os.environ, {"PEERLINK_CLAUDE": ""}), \
                unittest.mock.patch.object(d.shutil, "which", lambda n: which.get(n)):
            # Only Windows PowerShell's profile has it: that one starts it, with the spawn's flags quoted.
            with unittest.mock.patch.object(d.subprocess, "run", run_with({"pwsh.exe": "Application\n", "powershell.exe": "Function\r\n"})):
                self.assertEqual(d.claude_argv("C:/bin/claude.exe", ["--model", "opus[1m]"]),
                                 ["C:/ps5/powershell.exe", "-NoLogo", "-Command", "claude '--model' 'opus[1m]'"])
            with unittest.mock.patch.object(d.subprocess, "run", run_with({"pwsh.exe": "profile says hi\nAlias\n", "powershell.exe": ""})):
                self.assertEqual(d.claude_argv("C:/bin/claude.exe"), ["C:/ps7/pwsh.exe", "-NoLogo", "-Command", "claude"])
            with unittest.mock.patch.object(d.subprocess, "run", run_with({"pwsh.exe": "Application\n", "powershell.exe": "Application\n"})):
                self.assertEqual(d.claude_argv("C:/bin/claude.exe", ["--effort", "low"]), ["C:/bin/claude.exe", "--effort", "low"])
        self.assertEqual(d.ps_quote("it's"), "'it''s'")

    PS5, PS7 = "C:\\ps5\\powershell.exe", "C:\\ps7\\pwsh.exe"
    SETTINGS = json.dumps({"autoMemoryDirectory": "D:\\it's\\my mem"})

    @staticmethod
    def native_args(command, ps5):
        """The arguments a program gets from a command of single-quoted words: what PowerShell puts on its command
        line (5.1 wraps a word with whitespace in quotes and escapes nothing), read back by Windows' own rules."""
        words = [w.replace("''", "'") for w in re.findall(r"'((?:[^']|'')*)'", command)]
        if not ps5:
            return words
        wrapped = [any(c.isspace() and w[:i].count('"') % 2 == 0 for i, c in enumerate(w)) for w in words]
        line = " ".join(f'"{w}"' if wrap else w for w, wrap in zip(words, wrapped))
        args, cur, quoted, i = [], "", False, 0
        while i < len(line):
            run = re.match(r'(\\*)("?)', line[i:])
            if run.group(0):
                n = len(run.group(1))
                i += len(run.group(0))
                if not run.group(2):
                    cur += "\\" * n
                    continue
                cur += "\\" * (n // 2)
                if n % 2:
                    cur += '"'
                else:
                    quoted = not quoted
                continue
            if line[i] == " " and not quoted:
                args, cur = [*args, cur], ""
            else:
                cur += line[i]
            i += 1
        return [*args, cur]

    def windows(self, ps):
        for p in (unittest.mock.patch.object(d, "IS_WINDOWS", True), patched("windows_shell", lambda: ps),
                  unittest.mock.patch.dict(os.environ, {"PEERLINK_CLAUDE": ""})):
            p.start()
            self.addCleanup(p.stop)

    def test_windows_powershell_gets_its_double_quotes_escaped(self):
        self.windows(self.PS5)
        self.assertEqual(d.claude_argv("claude.exe", ["--settings", self.SETTINGS])[-1],
                         r"""claude '--settings' '{\"autoMemoryDirectory\": \"D:\\it''s\\my mem\"}'""")
        # A backslash right before a quote is doubled, so it doesn't escape the quote; the name alone is enough.
        self.assertEqual(d.ps_arg("powershell", json.dumps({"d": "D:\\"})), r"""'{\"d\": \"D:\\\\\"}'""")
        self.assertEqual(d.ps_arg("C:/ps5/PowerShell.EXE", "opus[1m]"), "'opus[1m]'")

    def test_pwsh_gets_its_double_quotes_as_they_are(self):
        self.windows(self.PS7)
        self.assertEqual(d.claude_argv("claude.exe", ["--settings", self.SETTINGS])[-1],
                         r"""claude '--settings' '{"autoMemoryDirectory": "D:\\it''s\\my mem"}'""")

    def test_settings_arrive_as_json_through_either_powershell(self):
        for ps in (self.PS5, self.PS7):
            for folder in ("D:\\it's\\my mem", "D:\\mem", "D:\\", "D:\\my mem\\"):
                with self.subTest(ps=ps, folder=folder):
                    self.windows(ps)
                    extra = ["--settings", json.dumps({"autoMemoryDirectory": folder}), "--add-dir", folder]
                    inner = d.claude_argv("claude.exe", extra)
                    self.assertEqual(self.native_args(inner[-1], ps == self.PS5), extra)
                    # With the agent's name, one PowerShell starts another, then Claude Code: both hops keep it.
                    outer = d.declared_argv({"declares": "web"}, inner)[-1]
                    start, command = outer.split("& ", 1)
                    self.assertEqual(start, "$env:PEERLINK_AGENT='web'; ")
                    self.assertEqual(self.native_args(command, ps == self.PS5), inner)
                    # And when the program itself is started by that first PowerShell.
                    direct = d.declared_argv({"declares": "web"}, ["claude.exe", *extra])[-1].split("& ", 1)[1]
                    self.assertEqual(self.native_args(direct, ps == self.PS5), ["claude.exe", *extra])

    def real_ps5(self):
        """Windows PowerShell, checked to be 5.1, and a program that prints the arguments and agent name it was given."""
        ps = shutil.which("powershell")
        self.assertTrue(ps, "Windows has no powershell.exe")
        version = subprocess.run([ps, "-NoProfile", "-Command", "\"$($PSVersionTable.PSVersion)\""],
                                 timeout=60, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()
        self.assertTrue(version.startswith("5.1"), version)
        folder = os.path.join(tempfile.mkdtemp(prefix="ps5-"), "it's a dir")
        os.mkdir(folder)
        show = os.path.join(folder, "show.py")
        with open(show, "w") as f:
            f.write("import json, os, sys\nprint(json.dumps([os.environ.get('PEERLINK_AGENT'), sys.argv[1:]]))\n")
        return ps, show

    def received(self, argv):
        r = subprocess.run(argv, timeout=60, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        try:
            return json.loads(r.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            self.fail(f"{argv} printed {r.stdout!r} {r.stderr!r}")

    @unittest.skipUnless(os.name == "nt", "runs the real Windows PowerShell")
    def test_settings_arrive_through_the_real_windows_powershell(self):
        ps, show = self.real_ps5()
        self.windows(ps)
        # `claude` as a profile would define it: a function that passes its arguments to the program.
        function = f"function claude {{ & {d.ps_quote(sys.executable)} {d.ps_quote(show)} @args }}; "
        for folder in ("D:\\mem", "D:\\my mem", "D:\\it's", "D:\\mem\\", "D:\\", "D:\\it's\\my mem\\"):
            extra = ["--model", "opus[1m]", "--settings", json.dumps({"autoMemoryDirectory": folder}), "--add-dir", folder]
            inner = d.claude_argv("claude.exe", extra)
            inner[-1] = function + inner[-1]
            with self.subTest(folder=folder, hops="one, claude a function"):
                self.assertEqual(self.received(inner)[1], extra)
            with self.subTest(folder=folder, hops="one, the program"):
                self.assertEqual(self.received(d.declared_argv({"declares": "web"}, [sys.executable, show, *extra])), ["web", extra])
            with self.subTest(folder=folder, hops="two"):
                self.assertEqual(self.received(d.declared_argv({"declares": "web"}, inner)), ["web", extra])

    @unittest.skipUnless(os.name == "nt", "runs the real Windows PowerShell")
    def test_the_model_matches_windows_powershell(self):
        ps, show = self.real_ps5()
        words = ["plain", "two words", "it's", "D:\\mem\\", "D:\\my mem\\", self.SETTINGS, '{"d":"my mem"}', '"a b" c', '{"d": "D:\\\\"}']
        for word in words:
            for quote in (d.ps_quote, lambda w: d.ps_arg(ps, w)):
                with self.subTest(word=quote(word)):
                    command = f"{quote(word)} 'end'"
                    real = self.received([ps, "-NoProfile", "-Command", f"& {d.ps_quote(sys.executable)} {d.ps_quote(show)} {command}"])[1]
                    self.assertEqual(real, self.native_args(command, True))

    def test_a_test_daemon_finds_no_real_claude_or_hc_and_starts_nothing(self):
        """With PEERLINK_NO_LAUNCH (the rig sets it), claude and hc on PATH are never found, launch() runs no program,
        and a reboot's resume types nothing into a herdr terminal: only the stubs the environment names are found."""
        bin_dir = tempfile.mkdtemp(prefix="peerlink-path-")
        self.addCleanup(shutil.rmtree, bin_dir, True)
        for name in ("claude", "hc", "tmux"):
            with open(os.path.join(bin_dir, name), "w") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(bin_dir, name), 0o755)
        stub = os.path.join(bin_dir, "claude")
        ran = []
        env = {"PEERLINK_NO_LAUNCH": "1", "PATH": bin_dir + os.pathsep + os.environ.get("PATH", ""), "PEERLINK_TEST_LAUNCH": ""}
        with unittest.mock.patch.dict(os.environ, env), unittest.mock.patch.dict(d.config, {"use_herdr": True}), \
                unittest.mock.patch.object(d.subprocess, "run", lambda argv, **kw: ran.append(argv)), \
                unittest.mock.patch.object(d.subprocess, "Popen", lambda argv, **kw: ran.append(argv)):
            os.environ.pop("PEERLINK_CLAUDE", None)
            os.environ.pop("PEERLINK_HC", None)
            self.assertEqual((d.find_claude(), d.find_hc()), ("", ""))
            how, err = d.launch({"id": "s9", "dir": bin_dir, "name": "web"})
            self.assertEqual(how, "")
            self.assertIn("starts no real agents", err)
            self.assertEqual(d.resume_in_terminal({"terminal": "hc:t1@1", "cwd": bin_dir, "sid": "abc"})[0], "")
            os.environ["PEERLINK_CLAUDE"] = stub
            self.assertEqual(d.find_claude(), stub)
        self.assertEqual(ran, [])

    def test_an_agent_starts_in_a_herdr_terminal_that_outlives_the_daemons(self):
        sp = {"id": "s9", "dir": "/x/api", "name": "shop-client", "space": "shopfront"}
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            out = {"address": "t42"} if argv[1] == "run" else {"state": "live", "pid": 10, "foreground": {"pid": 11}}
            return unittest.mock.Mock(returncode=0, stdout=json.dumps(out), stderr="")
        with patched("find_claude", lambda: "/bin/claude"), patched("find_hc", lambda: "/bin/hc"), \
                unittest.mock.patch.object(d.subprocess, "run", run):
            how, err = d.launch(sp)
            self.assertEqual((how, err, sp["hc"]), ("in the herdr app (hc attach t42)", "", "t42"))
            self.assertEqual(d.hc_pid("t42"), 11)
        argv = calls[0]
        for flag in ("--bg", "--no-parent", "--outlive-parent", "--rm"):
            self.assertIn(flag, argv)
        self.assertNotIn("--keep", argv)
        self.assertIn("peerlink.spawn=s9", argv)
        self.assertEqual(argv[argv.index("--cwd") + 1], "/x/api")
        self.assertEqual(argv[-1], "/bin/claude")

    def test_a_hire_opens_in_its_leads_herdr_app_space(self):
        d.sessions["s-lead9"] = {"id": "s-lead9", "name": "lead9", "cwd": "/x/lead9", "pid": 77, "last_seen": time.time()}
        self.addCleanup(d.sessions.pop, "s-lead9", None)
        sp = {"id": "s9", "dir": "/x/api", "name": "shop-client", "space": "shopfront", "requester": {"id": "s-lead9", "cwd": "/x/lead9"}}
        terms = {"t1": {"cwd": "/x/lead9", "labels": {"herdr.space": "sp-other"}, "foreground": {"pid": 5}},
                 "t2": {"cwd": "/x/lead9", "labels": {"herdr.space": "sp-lead"}, "foreground": {"pid": 77}}}
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            if argv[1] == "ls":
                out = {"terminals": [{"address": a, "cwd": t["cwd"], "state": "live"} for a, t in terms.items()]}
            elif argv[1] == "get":
                out = {"state": "live", **terms.get(argv[2], {})}
            else:
                out = {"address": "t42"}
            return unittest.mock.Mock(returncode=0, stdout=json.dumps(out), stderr="")
        with patched("find_claude", lambda: "/bin/claude"), patched("find_hc", lambda: "/bin/hc"), \
                unittest.mock.patch.object(d.subprocess, "run", run):
            self.assertEqual(d.launch(sp)[1], "")
        argv = next(a for a in calls if a[1] == "run")
        self.assertIn("herdr.space=sp-lead", argv)
        self.assertTrue(any(a.startswith("herdr.tab=tb") for a in argv))  # its own tab, named after it
        self.assertEqual(argv[-1], "/bin/claude")

    def test_a_worker_nests_under_its_leads_terminal(self):
        d.sessions["s-lead9"] = {"id": "s-lead9", "name": "lead9", "cwd": "/x/lead9", "pid": 77, "terminal": "hc:t2@50",
                                 "last_seen": time.time()}
        self.addCleanup(d.sessions.pop, "s-lead9", None)
        for worker, lead_pid, parented in ((True, 50, True), (True, 51, False), (False, 50, False)):
            with self.subTest(worker=worker, lead_pid=lead_pid):
                sp = {"id": "s9", "dir": "/x/api", "name": "shop-client", "space": "shopfront", "worker": worker,
                      "requester": {"id": "s-lead9", "cwd": "/x/lead9"}}
                calls = []

                def run(argv, **kw):
                    calls.append(argv)
                    out = {"terminals": []} if argv[1] == "ls" else {"state": "live", "pid": lead_pid} if argv[1] == "get" else {"address": "t42"}
                    return unittest.mock.Mock(returncode=0, stdout=json.dumps(out), stderr="")
                with patched("find_claude", lambda: "/bin/claude"), patched("find_hc", lambda: "/bin/hc"), \
                        unittest.mock.patch.object(d.subprocess, "run", run):
                    self.assertEqual(d.launch(sp)[1], "")
                argv = next(a for a in calls if a[1] == "run")
                self.assertIn("--outlive-parent", argv)
                if parented:  # its lead's terminal still runs the lead's shell: nested under it, quietly
                    self.assertEqual(argv[argv.index("--parent") + 1], "t2")
                    self.assertIn("--no-notify", argv)
                    self.assertNotIn("--no-parent", argv)
                else:  # not a worker, or the address now belongs to another shell
                    self.assertIn("--no-parent", argv)
                    self.assertNotIn("--parent", argv)

    def test_any_agent_but_the_lead_nests_under_its_spaces_lead(self):
        d.sessions["s-lead9"] = {"id": "s-lead9", "name": "lead9", "cwd": "/x/lead9", "pid": 77, "terminal": "hc:t2@50", "last_seen": time.time()}
        d.sessions["s-boss"] = {"id": "s-boss", "name": "boss", "cwd": "/x/boss", "pid": 78, "terminal": "hc:t5@55", "last_seen": time.time()}
        for sid in ("s-lead9", "s-boss"):
            self.addCleanup(d.sessions.pop, sid, None)
        leads = {"shopfront": {"cwd": "/x/lead9", "how": "set"}}
        pids = {"t2": 50, "t5": 55}
        cases = (("a standing agent in the space", {"dir": "/x/api", "space": "shopfront", "requester": {"id": "s-boss"}}, "t2"),
                 ("the lead restarting", {"dir": "/x/lead9", "space": "shopfront", "requester": {"id": "s-boss"}}, ""),
                 ("a worker in a space with no lead running", {"dir": "/x/api", "space": "games", "worker": True, "requester": {"id": "s-boss"}}, "t5"),
                 ("an agent in no space", {"dir": "/x/api", "space": "", "requester": {}}, ""))
        for why, extra, parent in cases:
            with self.subTest(why), unittest.mock.patch.dict(d.config, {"space_leads": leads}):
                sp = {"id": "s9", "name": "shop-client", **extra}
                calls = []

                def run(argv, **kw):
                    calls.append(argv)
                    out = {"terminals": []} if argv[1] == "ls" else {"state": "live", "pid": pids.get(argv[2], 0)} if argv[1] == "get" else {"address": "t42"}
                    return unittest.mock.Mock(returncode=0, stdout=json.dumps(out), stderr="")
                with patched("find_claude", lambda: "/bin/claude"), patched("find_hc", lambda: "/bin/hc"), \
                        unittest.mock.patch.object(d.subprocess, "run", run), unittest.mock.patch.object(d, "space_of", lambda r: ("hq", "", "")), \
                        unittest.mock.patch.object(d, "lead_rec", lambda space: d.sessions["s-lead9"] if space == "shopfront" else None):
                    self.assertEqual(d.launch(sp)[1], "")
                argv = next(a for a in calls if a[1] == "run")
                self.assertEqual(argv[argv.index("--parent") + 1] if "--parent" in argv else "", parent)

    def test_when_hc_fails_it_falls_back_to_tmux(self):
        sp = {"id": "s9", "dir": "/x/api", "name": "", "space": ""}
        seen = []

        def run(argv, **kw):
            seen.append(os.path.basename(argv[0]))
            if argv[0] == "/bin/hc":
                return unittest.mock.Mock(returncode=1, stdout="", stderr="no server")
            return unittest.mock.Mock(returncode=1 if "has-session" in argv else 0, stdout="", stderr="")
        with patched("find_claude", lambda: "/bin/claude"), patched("find_hc", lambda: "/bin/hc"), \
                unittest.mock.patch.object(d.shutil, "which", lambda n: "/bin/tmux" if n == "tmux" else None), \
                unittest.mock.patch.object(d.subprocess, "run", run):
            how, err = d.launch(sp)
        self.assertEqual(err, "")
        self.assertTrue(how.startswith("in tmux"), how)
        self.assertEqual(seen[0], "hc")

    def test_with_herdr_turned_off_hc_is_never_tried(self):
        sp = {"id": "s9", "dir": "/x/api", "name": "", "space": ""}
        seen = []

        def run(argv, **kw):
            seen.append(os.path.basename(argv[0]))
            return unittest.mock.Mock(returncode=1 if "has-session" in argv else 0, stdout="", stderr="")
        with unittest.mock.patch.dict(d.config, {"use_herdr": False}), patched("find_claude", lambda: "/bin/claude"), \
                patched("find_hc", lambda: "/bin/hc"), \
                unittest.mock.patch.object(d.shutil, "which", lambda n: "/bin/tmux" if n == "tmux" else None), \
                unittest.mock.patch.object(d.subprocess, "run", run):
            how, err = d.launch(sp)
        self.assertTrue(how.startswith("in tmux"), how)
        self.assertNotIn("hc", seen)


if __name__ == "__main__":
    unittest.main()
