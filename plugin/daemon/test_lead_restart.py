"""A space's lead started again by request_spawn keeps its agent, and so its space keeps its lead (i94); a start that
can't, or a lead started again some other way, is offered to you to re-pin in one click. No agent makes itself a lead.
Run: python3 -m unittest discover -s plugin/daemon -k test_lead_restart"""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-lead-restart-test-"))

import peerlinkd as d  # noqa: E402
from daemon_patch import patched  # noqa: E402


class LeadRestart(unittest.TestCase):
    """chief leads top; ops sits inside top, and its lead, services (a-old), ran in /…/services and is gone."""

    def setUp(self):
        d.load_config()
        for value in ("agents", "spawns", "agent_of", "sessions", "inboxes", "handed", "repin_offers"):
            p = patched(value, {})
            p.start()
            self.addCleanup(p.stop)
        self.said, self.sent, self.posted, self.pinned = [], [], [], []
        for name, value in (("agent_seq", [0]), ("DAEMON_START", time.time() - 4 * 3600), ("save_config", lambda: None), ("save_spawns", lambda: None),
                            ("save_agents", lambda: None), ("split_warned", set()), ("record", self.recorded),
                            ("pid_alive", lambda pid: True), ("launch", lambda sp: ("in a test terminal", "")),
                            ("trust_folder", lambda path: None), ("chat_ready", lambda channel="": True),
                            ("approval_channel", lambda rec: "123"), ("post_repins", self.posted.extend),
                            ("task_message", lambda m, cwd, text, prefer=None: self.told(prefer, text))):
            p = patched(name, value)
            p.start()
            self.addCleanup(p.stop)
        kept = {k: d.config.get(k) for k in ("space_leads", "space_parents", "agent_spaces", "auto_approve_folders",
                                             "lead_only_spaces", "max_live_spawns", "night_guard", "peer_ttl_s")}
        self.addCleanup(d.config.update, kept)
        root = tempfile.mkdtemp(prefix="lead-restart-")
        self.chief_dir, self.ops_dir = os.path.join(root, "chief"), os.path.join(root, "services")
        for f in (self.chief_dir, self.ops_dir):
            os.makedirs(f)
        d.config.update({"space_parents": {"ops": "top"}, "agent_spaces": {"a-chief": "top", "a-old": "ops", "a-mate": "ops"},
                         "space_leads": {"top": {"cwd": self.chief_dir, "how": "set", "agent": "a-chief"},
                                         "ops": {"cwd": self.ops_dir, "how": "only", "agent": "a-old"}},
                         "auto_approve_folders": [self.chief_dir], "lead_only_spaces": "", "max_live_spawns": 0,
                         "night_guard": "", "peer_ttl_s": 60})
        self.session("s-chief", "chief", self.chief_dir, "a-chief")
        self.session("s-mate", "mate", os.path.join(root, "mate"), "a-mate")
        old = self.session("s-old", "services", self.ops_dir, "a-old")
        old["last_seen"] = d.agents["a-old"]["seen"] = time.time() - 3 * 3600  # gone, its process hung with its secret
        d.session_secrets["s-old"] = {"hash": "old"}
        self.addCleanup(d.session_secrets.pop, "s-old", None)

    def recorded(self, m):
        (self.said if m["to"] == "user" else self.sent).append(m)

    def told(self, rec, text):
        self.sent.append(((rec or {}).get("id"), text))

    def session(self, sid, name, cwd, agent, terminal=""):
        rec = {"id": sid, "name": name, "cwd": cwd, "last_seen": time.time(), "pid": 100 + len(d.sessions), "terminal": terminal or f"hc:t{sid}@1"}
        if agent:
            rec["agent"] = d.agent_of[sid] = agent
            d.agents[agent] = {"id": agent, "name": name, "cwd": cwd, "sid": sid, "seen": time.time(), "refs": []}
        d.sessions[sid] = rec
        return rec

    def restart(self, by="s-chief", **extra):
        return d.request_spawn({"by": by, "dir": self.ops_dir, "purpose": "Restart the ops lead", "first_prompt": "Carry on",
                                "name": "services", **extra})

    def comes_up(self, spawn_id, sid="s-new", terminal="hc:t9@2"):
        """The started agent registers in the pane its spawn opened, as the register route records it."""
        d.spawns[spawn_id]["agent_id"] = sid
        rec = self.session(sid, "services", self.ops_dir, None, terminal)
        return d.agent_for(rec)[0]

    def test_a_lead_above_starts_a_gone_lead_again_as_itself_and_the_space_keeps_its_lead(self):
        code, out = self.restart()
        self.assertEqual(code, 200, out)
        sp = d.spawns[out["id"]]
        self.assertEqual((sp["restarts"], sp["space"]), ("a-old", "ops"))
        self.assertIn("comes back as the services that leads the ops space", out["note"])
        agent = self.comes_up(out["id"])
        # The old session still held its secret: an id it once had is no proof, but the spawn its lead above asked for is.
        self.assertEqual(agent["id"], "a-old")
        self.assertEqual(d.sessions["s-new"]["agent"], "a-old")
        self.assertNotIn("s-old", d.sessions)  # let go: a beat from it registers anew, as another agent
        self.assertEqual(d.space_of(d.sessions["s-new"])[0], "ops")
        self.assertEqual(d.lead_rec("ops")["id"], "s-new")
        self.assertEqual(d.config["space_leads"]["ops"]["agent"], "a-old")
        self.assertEqual(self.said, [])

    def test_the_old_session_still_running_elsewhere_keeps_the_agent(self):
        code, out = self.restart()
        self.assertEqual(code, 200, out)
        d.sessions["s-old"]["last_seen"] = time.time()  # came back to life before the new one registered
        agent = self.comes_up(out["id"])
        self.assertNotEqual(agent["id"], "a-old")
        self.assertEqual(d.sessions["s-old"]["agent"], "a-old")
        self.assertEqual(len(self.said), 1)
        self.assertIn("Two Claude sessions tried to be services", self.said[0]["text"])

    def test_a_running_lead_is_never_started_twice_even_with_force(self):
        d.sessions["s-old"]["last_seen"] = time.time()
        for extra in ({}, {"force": True}):
            code, out = self.restart(**extra)
            self.assertEqual(code, 409, out)
            self.assertIn("services leads the ops space and is running", out["error"])
            self.assertIn("end it first", out["error"])
        self.assertEqual(d.spawns, {})

    def test_an_agent_that_doesnt_lead_above_gets_a_new_agent_not_the_lead(self):
        code, out = self.restart(by="s-mate")
        self.assertEqual(code, 200, out)
        sp = d.spawns[out["id"]]
        self.assertNotIn("restarts", sp)
        self.assertIn("starts as a new agent, not as the services that led its space", out["note"])
        d.spawns[out["id"]]["status"] = "started"
        agent = self.comes_up(out["id"])
        self.assertNotEqual(agent["id"], "a-old")
        self.assertEqual(d.config["space_leads"]["ops"]["agent"], "a-old")

    def register(self, sid, body):
        """A session registering through the real register route (router.py), as a key holder."""
        import json
        import router
        out = {}

        class Handler:
            path, headers, _body = "/api/sessions", {}, None
            is_local = key_ok = host_ok = same_origin = lambda self: True
            web_session = remote_ok = lambda self: None

            def body(self):
                return {"id": sid, **body}

            def reply(self, code, data, *a, **k):
                out.update(code=code, data=data if isinstance(data, dict) else json.loads(data or "{}"))
        with patched("chat_configured", lambda: False):
            router.route(Handler(), "POST")
        return out["code"], out["data"]

    def test_a_start_by_one_not_above_never_takes_the_gone_leads_agent_even_with_its_secret_gone(self):
        d.session_secrets.pop("s-old")  # the old session's secret is gone: nothing holds the lead's agent now
        code, out = self.restart(by="s-mate")
        self.assertEqual(code, 200, out)
        self.assertIn("starts as a new agent", out["note"])
        d.spawns[out["id"]].update(status="started", updated=time.time())
        code, reg = self.register("s-new", {"cwd": self.ops_dir, "pid": 4242, "name": "services", "terminal": "hc:t9@2"})
        self.assertEqual(code, 200, reg)
        new = d.sessions["s-new"]
        self.assertEqual(d.spawns[out["id"]]["agent_id"], "s-new")  # it is that spawn's agent
        self.assertNotEqual(new["agent"], "a-old")
        self.assertEqual(d.config["space_leads"]["ops"]["agent"], "a-old")
        # It only stands in while the pinned lead is away, as any agent of the space in its folder does: the lead
        # coming back leads again, and the new one doesn't.
        self.session("s-back", "services", self.ops_dir, "a-old")
        self.assertEqual(d.lead_rec("ops")["id"], "s-back")
        self.assertFalse(d.leads(new))

    def test_a_lead_of_a_sibling_or_the_same_space_doesnt_count_as_above(self):
        d.config["space_leads"]["ops"]["how"] = "set"
        d.config["agent_spaces"]["a-mate"] = "side"
        d.config["space_leads"]["side"] = {"cwd": d.sessions["s-mate"]["cwd"], "how": "set", "agent": "a-mate"}
        d.config["space_parents"]["side"] = "top"
        self.assertTrue(d.leads(d.sessions["s-mate"]))
        self.assertFalse(d.leads_above(d.sessions["s-mate"], "ops"))
        self.assertTrue(d.leads_above(d.sessions["s-chief"], "ops"))
        d.config["lead_only_spaces"] = "ops"  # about which hires skip approval: the lead above still restarts it
        self.assertTrue(d.leads_above(d.sessions["s-chief"], "ops"))

    def test_a_worker_cant_go_by_a_leads_name(self):
        code, out = self.restart(worker=True)
        self.assertEqual(code, 400, out)
        self.assertIn("a worker goes by its own", out["error"])

    def test_the_leads_own_gone_session_doesnt_need_force_but_another_agents_does(self):
        d.sessions["s-old"]["last_seen"] = time.time() - 600  # offline lately: a new start might resume it
        self.assertEqual(self.restart()[0], 200)
        d.spawns.clear()
        self.session("s-other", "helper", self.ops_dir, "a-helper")["last_seen"] = time.time() - 600
        code, out = self.restart()
        self.assertEqual(code, 409, out)
        self.assertIn("went offline", out["error"])

    def test_only_the_process_in_the_pane_the_spawn_opened_counts(self):
        sp = {"hc": "t9"}
        with patched("hc_pid", lambda address: 500), patched("descends_from", lambda pid, top: pid == 501):
            self.assertTrue(d.started_by_pane(sp, 501))
            self.assertFalse(d.started_by_pane(sp, 777))
        self.assertFalse(d.started_by_pane({}, 501))  # a Terminal window: no pane to prove it by

    def stand_in(self, name="services-2", space="top", worker=False):
        """The lead started again the old way: a new agent under its name, in its folder, in the asker's space."""
        rec = self.session("s-" + name, name, self.ops_dir, "a-" + name)
        d.config["agent_spaces"]["a-" + name] = space
        if worker:
            d.spawns["s9"] = {"id": "s9", "worker": True, "agent": "a-" + name, "agent_id": rec["id"], "status": "started", "dir": self.ops_dir}
        return rec

    def test_a_gone_lead_with_one_stand_in_is_offered_to_you_once(self):
        self.stand_in()
        d.offer_repins()
        d.offer_repins()
        self.assertEqual(len(self.said), 1)
        self.assertIn("The ops space's lead, services (a-old), has been gone", self.said[0]["text"])
        self.assertIn("Make services-2 the ops lead?", self.said[0]["text"])
        self.assertEqual(len(self.posted), 1)
        channel, (space, _), _ = self.posted[0]
        self.assertEqual((channel, space), ("123", "ops"))
        self.assertEqual(d.leads_view(repins=True)["ops"]["repin"], {"id": "s-services-2", "name": "services-2"})
        self.assertNotIn("repin", d.leads_view()["ops"])  # agents' view: no offer in it

    def test_no_offer_while_the_lead_was_seen_lately_or_two_could_stand_in_or_only_a_worker_does(self):
        self.stand_in()
        d.agents["a-old"]["seen"] = time.time() - 60
        self.assertIsNone(d.repin_candidate("ops"))
        d.agents["a-old"]["seen"] = time.time() - 3 * 3600
        self.assertEqual(d.repin_candidate("ops")["id"], "s-services-2")
        self.stand_in("services-3")
        self.assertIsNone(d.repin_candidate("ops"))
        d.sessions.pop("s-services-3")
        d.sessions.pop("s-services-2")
        self.stand_in("services-4", worker=True)
        self.assertIsNone(d.repin_candidate("ops"))
        d.sessions.pop("s-services-4")
        self.session("s-x", "billing", self.ops_dir, "a-x")  # another name in its folder isn't it
        self.assertIsNone(d.repin_candidate("ops"))

    def test_a_name_an_agent_gave_itself_is_never_offered(self):
        mate = self.session("s-m2", "helper", self.ops_dir, "a-m2")
        code, out = d.rename_self("s-m2", "services-2")
        self.assertEqual(code, 200, out)
        self.assertEqual(d.display_name(mate), "services-2")
        self.assertIsNone(d.repin_candidate("ops"))
        d.offer_repins()
        self.assertEqual(self.said, [])
        d.sessions.pop("s-m2")
        # Named after a folder you named otherwise: not the lead's name either.
        self.stand_in()
        with patched("config", {**d.config, "folder_names": {self.ops_dir: "billing"}}):
            self.assertIsNone(d.repin_candidate("ops"))
        # Named after its folder: offered, and the offer says so.
        d.offer_repins()
        self.assertIn("services-2 (a-services-2) runs in its folder under its name, named after its folder: likely", self.said[0]["text"])

    def test_the_offer_says_who_started_a_stand_in_under_the_lead_name(self):
        d.config["folder_names"] = {self.ops_dir: "billing"}
        self.addCleanup(d.config.pop, "folder_names", None)
        rec = self.stand_in()
        d.spawns["s5"] = {"id": "s5", "name": "services", "agent_id": rec["id"], "status": "started", "dir": self.ops_dir,
                          "requester": {"id": "s-mate", "name": "mate"}}
        d.offer_repins()
        self.assertIn("under its name, started by mate under that name: likely the same lead", self.said[0]["text"])

    def test_taking_the_offer_moves_it_into_the_space_and_pins_it(self):
        self.stand_in()
        d.offer_repins()
        code, out = d.repin_lead("ops", "s-services-2", "the web UI")
        self.assertEqual(code, 200, out)
        self.assertEqual(d.config["space_leads"]["ops"], {**d.config["space_leads"]["ops"], "agent": "a-services-2", "how": "only"})
        self.assertEqual(d.config["agent_spaces"]["a-services-2"], "ops")
        self.assertEqual(d.lead_rec("ops")["id"], "s-services-2")
        self.assertTrue(any(sid == "s-services-2" and "You lead the ops space again" in t for sid, t in self.sent if isinstance(t, str)))
        self.assertEqual(d.repin_offers, {})
        # Taken once: a second click, or a stale page, changes nothing.
        self.assertEqual(d.repin_lead("ops", "s-services-2", "the web UI")[0], 409)

    def test_an_offer_no_longer_true_is_withdrawn_and_cant_be_taken(self):
        self.stand_in()
        d.offer_repins()
        d.repin_offers["ops"]["message_id"] = "m1"
        d.sessions["s-old"]["last_seen"] = time.time()  # the lead itself came back
        d.agents["a-old"]["seen"] = time.time()
        d.offer_repins()
        self.assertEqual(d.repin_offers, {})
        self.assertEqual(self.posted[-1], ("123", None, "m1"))  # its buttons come off
        self.assertEqual(d.repin_lead("ops", "s-services-2", "the web UI")[0], 409)
        self.assertEqual(d.config["space_leads"]["ops"]["agent"], "a-old")

    def test_a_press_on_an_agents_channel_never_re_pins(self):
        self.stand_in()
        d.offer_repins()
        d.repin_offers["ops"]["channel_id"] = "agents:x"
        answered = []
        with patched("chat_answer_press", lambda press, text=None, clear=False: answered.append(text)):
            d.on_press({"custom_id": "pp:ops:0", "channel_id": "agents:x", "author": "bot", "message_id": "1"})
        self.assertEqual(answered, ["That offer isn't open anymore."])
        self.assertEqual(d.config["space_leads"]["ops"]["agent"], "a-old")


class RepinRoute(unittest.TestCase):
    def test_only_your_browser_re_pins_a_lead(self):
        from rig import Rig
        rig = Rig()
        rig.__enter__()
        self.addCleanup(rig.__exit__, None, None, None)
        x = rig.agent("x", space="ops")
        for body in ({"id": x.sid}, {"id": x.sid, "by": x.sid, "secret": x.secret}):
            code, out = x.call("POST", "/api/spaces/ops/repin", body)
            self.assertEqual((code, out.get("error")), (403, "a space's lead is set in the web UI"))
        code, out = rig.call("POST", "/api/spaces/ops/repin", {"id": x.sid}, user=True)
        self.assertEqual(code, 409, out)  # your browser may; there's no offer open
        self.assertIn("isn't open anymore", out["error"])


if __name__ == "__main__":
    unittest.main()
