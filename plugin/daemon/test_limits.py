"""Limits a launcher sets on one agent (limits.py), on the real daemon (rig.py)."""

import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)

from rig import HERE, Agent, Rig  # noqa: E402

LOUD = "HELLO-FROM-A-LIMITED-AGENT"


class LimitsTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()
        self.rig.__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.boss = self.rig.agent("boss", space="acme", process=True)
        self.other = self.rig.agent("other", space="acme", process=True)
        self.boss_id = self.aid(self.boss)

    def aid(self, agent):
        return self.rig.user("GET", "/api/snapshot") and next(
            p["agent"] for p in self.rig.user("GET", "/api/snapshot")["peers"]["peers"] if p["id"] == agent.sid)

    def limited(self, called="helper", process=True, summary=False, **kw):
        """An agent started with limits, registering as its plugin does each time: with what it was launched with."""
        rig, value = self.rig, json.dumps({"peer": self.boss_id, "summary": summary})
        made = Agent(rig, called, rig.folder(called, "acme"))
        made.process = process
        plain = made.register
        made.launched = value
        made.register = lambda succeeds=None, **extra: plain(succeeds, **{**({"limits": made.launched} if made.launched else {}), **extra})
        made.first = made.register(**kw)
        rig.agents.append(made)
        return made

    def seen_by_others(self):
        """Everything any other agent can read: both agents' peer lists and their mail."""
        for a in (self.boss, self.other):
            a.poll()
        return json.dumps([self.boss.peers(), self.other.peers(), self.boss.seen, self.other.seen])

    def stored(self, agent):
        with open(os.path.join(self.rig.home, "agents.json")) as f:
            data = json.load(f)
        return next(a for a in data["agents"] if a["id"] == data["sessions"][agent.sid]).get("limits")

    def refused(self, out, code=403):
        self.assertEqual(out[0], code, out)

    # --- registering ---

    def test_registration_answers_with_the_limits_and_unlimited_agents_with_none(self):
        a = self.limited()
        self.assertEqual(a.first["limits"], {"peer": self.boss_id, "summary": False, "peer_name": "boss"})
        self.assertFalse(a.first["limits_kept"])
        self.assertEqual(a.config["limits"]["peer"], self.boss_id)
        out = self.other.register()
        self.assertIn("limits", out)
        self.assertIsNone(out["limits"])
        self.assertIsNone(out["config"]["limits"])

    def test_limits_it_cannot_read_refuse_the_registration(self):
        for bad in ("{", "[]", "3", '"a1"', '{"peers": "a1"}', '{"peer": "boss"}', '{"peer": 1}', '{"peer": "a1", "summary": "no"}',
                    '{"peer": "a1", "summary": 0}', '{"peer": null}', "", False, 0, [], '{"peer": "a1\\n"}'):
            with self.subTest(bad=bad):
                code, out = self.rig.call("POST", "/api/sessions", {"id": "bad-one", "name": "x", "cwd": self.rig.work, "secret": "", "limits": bad})
                self.assertEqual(code, 400, out)
                self.assertIn("not registered", out["error"])
        self.assertNotIn("bad-one", json.dumps(self.rig.user("GET", "/api/snapshot")["peers"]))

    def test_a_second_launch_only_tightens(self):
        a = self.limited(summary=False)
        a.launched = json.dumps({"peer": self.aid(self.other), "summary": True})
        out = a.register()
        self.assertEqual((out["limits"]["peer"], out["limits"]["summary"], out["limits_kept"]), (self.boss_id, False, True))
        b = self.limited("loose", summary=True)
        b.launched = json.dumps({"peer": self.boss_id, "summary": False})
        self.assertFalse(b.register()["limits"]["summary"])

    def test_they_hold_without_the_variable_through_a_clear_restarts_and_a_crash(self):
        a = self.limited()
        a.launched = None
        a.clear()
        self.assertTrue(a.register()["limits_kept"])
        for again in (self.rig.restart, self.rig.crash):
            again()
            self.boss.poll(), self.other.poll(), a.poll()
            self.assertEqual(a.config["limits"]["peer"], self.boss_id)
            self.refused(a.send(ok=False, to="other", text="hi"))
        self.assertEqual(self.stored(a), {"peer": self.boss_id, "summary": False})

    def test_an_agent_that_gives_no_pid_keeps_them_too(self):
        a = self.limited(process=False)
        a.launched = None
        a.clear()
        self.assertEqual(a.config["limits"]["peer"], self.boss_id)
        a.quit()
        a.register()
        self.assertEqual(a.config["limits"]["peer"], self.boss_id)

    def test_a_resume_in_a_new_process_keeps_them(self):
        a = self.limited()
        a.launched = None
        a.quit()
        a.proc = None
        self.assertEqual(a.register()["limits"]["peer"], self.boss_id)

    def test_a_named_agent_started_again_and_a_second_session_as_it_keep_them(self):
        a = self.rig.agent("scout", space="acme", named=True, process=True)
        a.register(limits=json.dumps({"peer": self.boss_id}))
        code, guest = self.rig.call("POST", "/api/sessions", {"id": "guest-1", "name": "scout", "cwd": a.cwd, "agent": "scout", "secret": "", "pid": os.getpid()})
        self.assertEqual(code, 200)
        self.assertTrue(guest["guest"])
        self.assertEqual(guest["limits"]["peer"], self.boss_id)
        out = a.restart()  # as a schedule or a spawn starts it: by name, with no variable
        self.assertEqual((out["limits"]["peer"], out["limits_kept"]), (self.boss_id, True))
        self.refused(a.send(ok=False, to="other", text="hi"))

    def test_a_start_the_daemon_makes_by_its_name_keeps_them(self):
        a = self.limited("helper")
        a.quit()
        self.rig.user("PUT", "/api/config", {"auto_approve_all": True})
        code, asked = self.boss.call("POST", "/api/spawns", {"dir": a.cwd, "name": "helper", "purpose": "again", "first_prompt": "Hi.", "force": True})
        self.assertEqual(code, 200, asked)
        code, out = self.rig.call("POST", "/api/sessions", {"id": "spawned-1", "name": "helper", "cwd": a.cwd, "secret": "", "pid": self.rig.sleeper().pid})
        self.assertEqual((code, out["name"]), (200, "helper"), asked)
        self.assertEqual((out["limits"] or {}).get("peer"), self.boss_id, asked)
        self.assertTrue(out["limits_kept"])

    def beside(self, a, name="helper"):
        """A fresh session the daemon starts under `name` beside `a`, which still runs, once it has registered."""
        self.rig.user("PUT", "/api/config", {"auto_approve_all": True})
        code, asked = self.boss.call("POST", "/api/spawns", {"dir": a.cwd, "name": name, "purpose": "it is stuck", "first_prompt": "Go on.", "force": True})
        self.assertEqual(code, 200, asked)
        new = Agent(self.rig, name, a.cwd)
        new.process = True
        new.first = new.register()
        return new

    def takes_over(self, new):
        """Once the old one has ended, `new` gets its name and the message it never read."""
        def moved():
            for x in (new, self.boss):
                x.poll()
            return new.name == "helper" and any("UNREAD" in m["text"] for m in new.seen)
        self.rig.wait(moved, "the takeover", 30)

    def test_a_fresh_session_that_takes_over_its_name_and_mail_keeps_to_them(self):
        a = self.limited()
        new = self.beside(a)
        self.assertEqual((new.first["limits"] or {}).get("peer"), self.boss_id)
        self.boss.send(to="helper", text="UNREAD")
        a.quit()
        self.takes_over(new)
        self.assertEqual(new.config["limits"]["peer"], self.boss_id)
        self.refused(new.send(ok=False, to="other", text="hi"))

    def test_so_does_one_started_after_a_limited_space_lead_under_its_name(self):
        a = self.limited()
        self.rig.user("POST", "/api/spaces/acme/lead", {"cwd": a.cwd, "id": a.sid})
        with open(os.path.join(self.rig.home, "config.json")) as f:
            self.assertEqual(json.load(f)["space_leads"]["acme"]["agent"], self.aid(a))
        self.boss.send(to="helper", text="UNREAD")
        a.quit()
        new = self.beside(a)
        self.assertEqual((new.first["limits"] or {}).get("peer"), self.boss_id)
        self.takes_over(new)
        self.assertEqual(new.config["limits"]["peer"], self.boss_id)
        self.refused(new.send(ok=False, to="other", text="hi"))

    def set_limits(self, agent, limits):
        self.rig.user("POST", f"/api/agents/{self.aid(agent)}/limits", {"limits": limits})

    def test_one_that_waits_follows_limits_the_old_one_is_launched_with_later(self):
        a = self.rig.agent("helper", space="acme", process=True)
        new = self.beside(a)
        self.assertIsNone(new.first["limits"])
        new.summary(LOUD)
        self.assertIn(LOUD, self.seen_by_others())
        a.register(limits=json.dumps({"peer": self.boss_id}))
        self.assertEqual(self.stored(new), {"peer": self.boss_id, "summary": False})
        self.refused(new.send(ok=False, to="other", text="hi"))
        self.assertNotIn(LOUD, json.dumps([self.boss.peers(), self.other.peers()]))
        self.boss.send(to="helper", text="UNREAD")
        a.quit()
        self.takes_over(new)
        self.refused(new.send(ok=False, to="other", text="hi"))

    def test_one_that_waits_follows_what_you_change_on_the_old_one_but_not_what_you_loosen(self):
        a = self.limited(summary=True)
        new = self.beside(a)
        other = self.aid(self.other)
        for limits, follows in (
                ({"peer": self.boss_id, "summary": False}, {"peer": self.boss_id, "summary": False}),
                ({"peer": self.boss_id, "summary": True}, {"peer": self.boss_id, "summary": False}),
                ({"peer": other, "summary": True}, {"peer": other, "summary": False}),
                ({"peer": "", "summary": True}, {"peer": "", "summary": False}),
                ({"peer": other, "summary": True}, {"peer": "", "summary": False}),
                (None, {"peer": "", "summary": False})):
            with self.subTest(limits=limits):
                self.set_limits(a, limits)
                self.assertEqual(self.stored(new), follows)

    def test_what_you_loosen_on_one_that_waits_stands_after_it_takes_over(self):
        a = self.limited(summary=True)
        new = self.beside(a)
        self.set_limits(new, None)
        a.register()  # as at a /clear: nothing new
        self.set_limits(a, {"peer": self.aid(self.other), "summary": True})
        self.assertIsNone(self.stored(new))
        self.boss.send(to="helper", text="UNREAD")
        a.quit()
        self.takes_over(new)
        self.assertIsNone(new.register()["limits"])
        new.send(to="other", text="free to say")
        self.other.expect("free to say")

    def test_one_that_waits_follows_a_later_limit_though_it_has_quit(self):
        a = self.rig.agent("helper", space="acme", process=True)
        new = self.beside(a)
        new.quit()
        a.register(limits=json.dumps({"peer": self.boss_id}))
        new.proc = None
        self.assertEqual((new.register()["limits"] or {}).get("peer"), self.boss_id)

    # --- messages ---

    def test_a_plain_message_to_its_peer_arrives_by_id_or_name(self):
        a = self.limited()
        for to in (self.boss_id, "boss", " Boss "):
            a.send(to=to, text=f"to {to}.")
            self.boss.expect(f"to {to}.")
        a.send(to="boss", text="asking", expects_reply=True)
        self.assertTrue(self.boss.expect("asking")["expects_reply"])

    def test_no_message_goes_to_anyone_else(self):
        a = self.limited()
        for to in ("other", self.other.sid, self.aid(self.other), self.boss.sid, "user", "space", "space:acme", "lead", "discord", "discord#x",
                   "boss@elsewhere", f"{self.boss_id}@elsewhere", "", None, ["boss"], {"a": 1}):
            with self.subTest(to=to):
                self.refused(a.send(ok=False, to=to, text=LOUD))
        self.assertNotIn(LOUD, self.seen_by_others())

    def test_nothing_may_be_added_to_a_message(self):
        a = self.limited()
        self.boss.send(to="helper", text="question", expects_reply=True)
        mid = a.expect("question")["id"]
        for extra in ({"reply_to": mid}, {"kind": "task"}, {"kind": "announcement"}, {"files": ["/etc/hosts"]}, {"options": ["a"]},
                      {"task": "t1"}, {"parent_task": "t1"}, {"default": "x"}, {"wake": True}, {"origin_id": "x"}, {"space": "acme"},
                      {"spaces": ["acme"]}, {"hops": 1}, {"from_host": "x"}, {"whatever": "x"}):
            with self.subTest(extra=extra):
                self.refused(a.send(ok=False, to="boss", text=LOUD, **extra))
        self.assertNotIn(LOUD, self.seen_by_others())
        a.send(to="boss", text="plain", kind="message", reply_to=None, files=[])
        self.boss.expect("plain")

    def test_a_name_it_gives_itself_in_a_message_is_not_shown(self):
        a = self.limited()
        a.send(to="boss", text="hi", from_name=LOUD)
        self.boss.expect("hi")
        self.assertNotIn(LOUD, self.seen_by_others())

    def test_its_answer_to_a_question_wakes_whoever_asked(self):
        a = self.limited("answerer")
        a.send(to="boss", text="an fyi")
        self.assertFalse(self.boss.expect("an fyi").get("wake"))
        self.boss.send(to="answerer", text="how far?", expects_reply=True)
        self.assertTrue(a.expect("how far?")["expects_reply"])
        a.send(to="boss", text="halfway")
        self.assertTrue(self.boss.expect("halfway")["wake"])
        a.send(to="boss", text="another fyi")
        self.assertFalse(self.boss.expect("another fyi").get("wake"))

    def test_a_message_from_anyone_else_arrives_and_cannot_be_answered(self):
        a = self.limited()
        self.other.send(to="helper", text="from other", expects_reply=True)
        m = a.expect("from other")
        self.refused(a.send(ok=False, to="other", text=LOUD))
        self.refused(a.send(ok=False, to="", reply_to=m["id"], text=LOUD))
        self.refused(a.send(ok=False, to="boss", reply_to=m["id"], text=LOUD))
        self.assertNotIn(LOUD, self.seen_by_others())

    def test_an_absent_peer_means_no_one_and_a_gone_peer_is_never_sought_elsewhere(self):
        a = self.limited()
        self.boss.quit()
        self.rig.user("POST", "/api/config", {"remotes": [{"url": "http://127.0.0.1:9", "token": "x"}]})
        for to in (self.boss_id, "boss"):
            code, out = a.send(ok=False, to=to, text="hi")
            self.assertEqual(code, 404, out)
            self.assertIn("isn't running", out["error"])
        b = self.limited("mute")
        c = self.rig.agent("none", space="acme")
        c.register(limits="{}")
        self.refused(c.send(ok=False, to="other", text="hi"))
        self.assertTrue(b)

    # --- everything else ---

    def test_every_route_but_the_allowed_ones_is_refused(self):
        a = self.limited()
        with open(os.path.join(HERE, "router.py")) as f:
            source = f.read()
        words = sorted(set(re.findall(r'rest\[2\] == "([a-z-]+)"', source)))
        tops = sorted(set(re.findall(r'rest\[0\] == "([a-z-]+)"', source)) | set(re.findall(r'rest == \["([a-z-]+)"\]', source)))
        self.assertGreater(len(words), 12)
        self.assertGreater(len(tops), 12)
        fine = {("POST", "sessions"), ("GET", "peers"), ("POST", "messages"), ("GET", "health"), ("POST", "health")}
        own = {"heartbeat", "ack", "exiting", "retire"}
        paths = [(m, f"/api/{t}") for t in tops for m in ("GET", "POST", "PUT", "DELETE") if (m, t) not in fine and t != "health"]
        paths += [(m, f"/api/{t}/x1") for t in tops for m in ("GET", "POST", "DELETE") if t not in ("sessions", "health")]
        paths += [(m, f"/api/{t}/x1/{w}") for t in tops for w in words for m in ("GET", "POST") if t not in ("sessions", "health")]
        paths += [(m, f"/api/sessions/{a.sid}/{w}") for w in words for m in ("GET", "POST") if not (m == "POST" and w in own)]
        paths += [("POST", f"/api/sessions/{self.other.sid}/{w}") for w in words]
        paths += [("GET", "/"), ("POST", "/api/shutdown"), ("POST", "/api/restart"), ("POST", "/api/key/rotate"), ("POST", "/api/web/link"),
                  ("GET", f"/api/messages?session={a.sid}"), ("GET", f"/api/inbox?session={a.sid}"), ("GET", f"/api/tasks?by={a.sid}"),
                  ("GET", f"/api/sessions/{a.sid}/threads"), ("POST", f"/api/sessions/{a.sid}/threads/close"), ("DELETE", f"/api/sessions/{self.other.sid}"),
                  ("GET", f"/api/peers?exclude={self.other.sid}"), ("GET", "/api/peers?local=1"), ("POST", "/api/owner/pair")]
        for method, path in paths:
            code, out = a.call(method, path, {})
            self.assertEqual((code, out.get("limited")), (403, True), (method, path, out))

    def test_the_key_without_its_secret_is_refused_as_it_too(self):
        a = self.limited()
        for method, path, body in (("POST", "/api/issues", {"by": a.sid, "text": LOUD}), ("GET", f"/api/tasks?by={a.sid}", None),
                                   ("POST", "/api/messages", {"from": a.sid, "to": "other", "text": LOUD}),
                                   ("GET", f"/api/sessions/{a.sid}/threads", None)):
            self.refused(self.rig.call(method, path, body))
        # Another agent may still mute it, and end it no more than before.
        code, out = self.other.call("POST", f"/api/sessions/{a.sid}/config", {"muted": True})
        self.assertEqual(code, 200, out)

    def test_it_sees_peers_without_their_messages_and_tasks(self):
        a = self.limited()
        self.other.send(to="boss", text="PRIVATE-QUESTION", expects_reply=True)
        self.other.send(to="boss", text="PRIVATE-TASK", kind="task")
        mine, plain = a.peers(), self.other.peers()
        self.assertIn("PRIVATE", json.dumps(plain))
        self.assertNotIn("PRIVATE", json.dumps(mine))
        self.assertEqual({"boss", "other"}, set(mine))
        self.assertFalse({"threads", "open_tasks", "task_ids", "task_times", "sent_hour", "links"} & set(mine["boss"]))
        self.assertEqual(plain["helper"]["limits"]["peer"], self.boss_id)

    # --- no text by a side route ---

    def beat(self, a, **body):
        return self.rig.call("POST", f"/api/sessions/{a.sid}/heartbeat", {"busy": False, "secret": a.secret, **body})

    def test_no_text_through_a_heartbeat(self):
        a = self.limited()
        self.refused(self.beat(a, summary=LOUD))
        self.refused(self.beat(a, headline=LOUD))
        code, _ = self.beat(a, activity=LOUD, branch=LOUD, model=LOUD, effort=LOUD, stuck=LOUD, reload_queued=LOUD, context=LOUD, repo=LOUD, name=LOUD, cwd=LOUD)
        self.assertEqual(code, 200)
        self.assertNotIn(LOUD, self.seen_by_others())

    def test_no_text_through_registering_again(self):
        a = self.limited()
        for extra in ({"name": LOUD}, {"had_name": LOUD}, {"cwd": f"/tmp/{LOUD}"}, {"repo": LOUD}, {"branch": LOUD}, {"model": LOUD}, {"summary": LOUD},
                      {"headline": LOUD}, {"plugin": LOUD + " !"}, {"terminal": LOUD}, {"agent": LOUD}, {"role": LOUD}, {"space": LOUD}):
            with self.subTest(extra=extra):
                a.register(**extra)
                self.assertNotIn(LOUD, self.seen_by_others())
        old, a.sid = a.sid, "after-a-clear"
        a.register(succeeds=old, name=LOUD, had_name=LOUD, summary=LOUD, cwd=f"/tmp/{LOUD}")
        self.assertNotIn(LOUD, self.seen_by_others())
        self.assertIn("helper", self.boss.peers())

    def test_no_text_through_a_first_registration(self):
        a = self.limited("quiet", summary=False, branch=LOUD, model=LOUD, repo=LOUD, had_name=LOUD)
        self.assertEqual(a.name, "quiet")
        self.limited("nowhere", cwd=f"/nope/{LOUD}", name=LOUD)
        self.assertNotIn(LOUD, self.seen_by_others())

    def test_no_text_through_name_role_goal_link_or_its_settings(self):
        a = self.limited()
        for path, body in (("rename", {"name": LOUD}), ("role", {"role": LOUD}), ("goal", {"goal": LOUD}), ("link", {"to": "other", "note": LOUD}),
                           ("config", {"nickname": LOUD}), ("limit", {"text": LOUD}), ("threads/close", {"ids": [LOUD]})):
            with self.subTest(path=path):
                self.refused(a.call("POST", f"/api/sessions/{a.sid}/{path}", body))
        self.assertNotIn(LOUD, self.seen_by_others())

    def test_no_text_through_retiring_clearing_or_leaving(self):
        a = self.limited()
        self.refused(a.call("POST", f"/api/sessions/{a.sid}/retire", {"agent": "other", "note": LOUD}))
        a.call("POST", f"/api/sessions/{a.sid}/retire", {"note": LOUD, "reason": LOUD, "result": LOUD})
        self.assertNotIn(LOUD, self.seen_by_others())
        b = self.limited("leaver")
        self.refused(b.call("POST", f"/api/sessions/{b.sid}/clear", {"notes": LOUD}))
        b.call("POST", f"/api/sessions/{b.sid}/exiting", {"note": LOUD})
        code, _ = b.call("DELETE", f"/api/sessions/{b.sid}", {"reason": LOUD})
        self.assertEqual(code, 200)
        self.assertNotIn(LOUD, self.seen_by_others())

    def test_a_summary_is_shown_when_allowed_and_taken_away_when_not(self):
        a = self.limited(summary=True)
        a.summary("Sweeping the notes")
        self.assertEqual(self.boss.peers()["helper"]["summary"], "Sweeping the notes")
        a.launched = json.dumps({"peer": self.boss_id, "summary": False})
        a.register(summary="Sweeping the notes")
        self.assertEqual(self.boss.peers()["helper"]["summary"], "")
        a.clear()
        self.assertEqual(self.boss.peers()["helper"]["summary"], "")

    def test_it_takes_no_mail_left_for_others_in_its_folder(self):
        gone = self.rig.agent("gone", folder=self.rig.folder("helper", "acme"))
        self.boss.send(to="gone", text="for gone only")
        gone.quit()
        a = self.limited()
        self.assertNotIn("for gone only", a.texts())

    # --- your change in the web UI ---

    def test_only_you_in_the_browser_change_them(self):
        a = self.limited()
        aid = self.aid(a)
        for who in (a, self.boss):
            self.refused(who.call("POST", f"/api/agents/{aid}/limits", {"limits": None}))
        self.refused(self.rig.call("POST", f"/api/agents/{aid}/limits", {"limits": None}))
        self.refused(self.rig.call("POST", f"/api/agents/{aid}/limits", {"limits": None}, user=True, headers={"X-Peerlink-Key": self.rig.key}))
        self.assertEqual(self.stored(a)["peer"], self.boss_id)
        for body, code in (({}, 400), ({"limits": {"peer": "boss"}}, 400)):
            self.assertEqual(self.rig.call("POST", f"/api/agents/{aid}/limits", body, user=True)[0], code)
        self.assertEqual(self.rig.call("POST", f"/api/agents/{self.boss_id}/limits", {"limits": None}, user=True)[0], 409)

    def test_loosened_it_stays_so_while_it_runs_and_a_new_launch_limits_it_again(self):
        a = self.limited()
        aid = self.aid(a)
        self.rig.user("POST", f"/api/agents/{aid}/limits", {"limits": {"peer": self.boss_id, "summary": True}})
        a.summary("now shown")
        self.assertEqual(self.boss.peers()["helper"]["summary"], "now shown")
        a.clear()
        self.assertTrue(a.config["limits"]["summary"])
        self.rig.user("POST", f"/api/agents/{aid}/limits", {"limits": None})
        a.send(to="other", text="free now")
        self.other.expect("free now")
        a.clear()
        self.assertIsNone(a.config["limits"])
        self.rig.restart()
        self.boss.poll(), self.other.poll(), a.poll()
        self.assertIsNone(a.config["limits"])
        a.quit()
        a.proc = None  # launched again, with the variable
        self.assertEqual(a.register()["limits"]["peer"], self.boss_id)
        self.refused(a.send(ok=False, to="other", text="hi"))

    def test_unlimited_agents_are_as_they_were(self):
        self.limited()
        self.other.summary("busy with docs")
        self.assertEqual(self.boss.peers()["other"]["summary"], "busy with docs")
        out = self.boss.send(to="helper", text="start", kind="task")
        self.assertTrue(out["task"])
        self.assertEqual(self.boss.call("GET", f"/api/tasks?by={self.boss.sid}")[0], 200)
        self.other.send(to="boss", text="hello")
        self.boss.expect("hello")
        self.assertNotIn("limits", self.boss.peers()["other"])


if __name__ == "__main__":
    unittest.main()
