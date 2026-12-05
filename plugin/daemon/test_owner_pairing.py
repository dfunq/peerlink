"""Owner pairing: a client acts as you only after you approve it where no agent answers, with the code it shows.

Unit tests drive owner_pairing.Pairings with a fake clock and a fake prompt. Scenario tests run a rig daemon, whose
prompt answers from PEERLINK_TEST_OWNER (it never asks a real screen)."""
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-owner-pairing-test-"))

import owner_pairing as op  # noqa: E402
from rig import Rig  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Prompt:
    """Records each question; the test answers it."""

    def __init__(self):
        self.asked = []

    def __call__(self, reason, code, done):
        self.asked.append({"reason": reason, "code": code, "done": done})

    def answer(self, yes, via="test"):
        self.asked[-1]["done"](yes, via)


def owner(token):
    return {"Authorization": f"Owner {token}"}


class PairingUnit(unittest.TestCase):
    def setUp(self):
        self.clock, self.prompt = Clock(), Prompt()
        self.p = op.Pairings(ask=self.prompt, clock=self.clock)

    def pair(self, device="herdr", yes=True):
        code, out = self.p.start(device)
        self.assertEqual(code, 200, out)
        self.prompt.answer(yes)
        return out, self.p.poll(out["pair"], out["poll"])

    def test_the_prompt_carries_the_code_the_client_shows(self):
        code, out = self.p.start("herdr")
        self.assertEqual(code, 200)
        self.assertRegex(out["code"], r"^\d{3} \d{3}$")
        self.assertIn(out["code"], self.prompt.asked[0]["reason"])
        self.assertEqual(self.prompt.asked[0]["code"], out["code"])
        self.assertEqual(self.p.poll(out["pair"], out["poll"]), (200, {"status": "pending"}))

    def test_the_token_goes_once_and_only_to_the_poll_secret(self):
        out, (code, got) = self.pair()
        self.assertEqual(code, 200)
        self.assertEqual(got["status"], "paired")
        token = got["token"]
        self.assertEqual(self.p.check(owner(token))["device"], "herdr")
        # Again: paired, no token. Another poller, without the secret, gets nothing at all.
        self.assertEqual(self.p.poll(out["pair"], out["poll"]), (200, {"status": "paired"}))
        self.assertEqual(self.p.poll(out["pair"], "guess")[0], 404)
        self.assertEqual(self.p.poll(out["pair"], "")[0], 404)

    def test_a_token_is_never_kept_in_the_clear(self):
        _, (_, got) = self.pair()
        self.assertNotIn(got["token"], json.dumps(self.p.pairs, default=str))

    def test_no_means_no_token_and_a_pause_before_the_next(self):
        out, (code, got) = self.pair(yes=False)
        self.assertEqual(got, {"status": "denied"})
        self.assertEqual(self.p.start("herdr")[0], 429)
        self.clock.t += op.COOLDOWN_S + 1
        self.assertEqual(self.p.start("herdr")[0], 200)

    def test_one_pairing_waits_at_a_time(self):
        self.assertEqual(self.p.start("herdr")[0], 200)
        self.assertEqual(self.p.start("agent")[0], 409)

    def test_an_unanswered_pairing_expires_and_a_late_yes_does_nothing(self):
        code, out = self.p.start("herdr")
        self.clock.t += op.PAIR_TTL_S + 1
        self.prompt.answer(True)
        self.assertEqual(self.p.poll(out["pair"], out["poll"]), (200, {"status": "expired"}))
        self.assertEqual(self.p.start("herdr")[0], 200)

    def test_a_token_dies_after_twelve_idle_hours_but_use_keeps_it(self):
        _, (_, got) = self.pair()
        h = owner(got["token"])
        self.clock.t += op.IDLE_TTL_S - 60
        self.assertIsNotNone(self.p.check(h))
        self.clock.t += op.IDLE_TTL_S - 60
        self.assertIsNotNone(self.p.check(h))
        self.clock.t += op.IDLE_TTL_S + 1
        self.assertIsNone(self.p.check(h))

    def test_a_restart_forgets_every_pairing(self):
        _, (_, got) = self.pair()
        fresh = op.Pairings(ask=self.prompt, clock=self.clock)
        self.assertIsNone(fresh.check(owner(got["token"])))

    def test_pairing_the_same_device_again_replaces_its_token(self):
        _, (_, first) = self.pair()
        _, (_, second) = self.pair()
        self.assertIsNone(self.p.check(owner(first["token"])))
        self.assertIsNotNone(self.p.check(owner(second["token"])))

    def test_revoke(self):
        out, (_, got) = self.pair()
        self.assertEqual(self.p.revoke(out["pair"], "test")[0], 200)
        self.assertIsNone(self.p.check(owner(got["token"])))
        self.assertEqual(self.p.revoke(out["pair"], "test")[0], 404)

    def test_only_the_owner_scheme_counts(self):
        _, (_, got) = self.pair()
        for h in ({"Authorization": f"Bearer {got['token']}"}, {"Authorization": got["token"]}, {}, {"Authorization": "Owner "}):
            self.assertIsNone(self.p.check(h), h)

    def test_a_step_up_yes_covers_one_action_for_a_minute(self):
        _, (_, got) = self.pair()
        me = self.p.check(owner(got["token"]))
        a = "change auto_approve_all"
        self.assertFalse(self.p.fresh(me, a))
        self.assertEqual(self.p.step_up(me)[0], 400)  # nothing refused yet, nothing to confirm
        self.p.want(me, a)
        code, out = self.p.step_up(me)
        self.assertEqual(code, 202)
        self.assertIn("auto_approve_all", self.prompt.asked[-1]["reason"])
        self.assertEqual(self.p.step_status(me, out["step_up"]), (200, {"status": "pending"}))
        self.prompt.answer(True)
        self.assertEqual(self.p.step_status(me, out["step_up"]), (200, {"status": "yes"}))
        self.assertFalse(self.p.fresh(me, "change worker_cap"))  # another action: not covered
        self.assertTrue(self.p.fresh(me, a))
        self.assertFalse(self.p.fresh(me, a))  # spent
        self.p.want(me, a)
        self.p.step_up(me)
        self.prompt.answer(True)
        self.clock.t += op.STEP_UP_TTL_S + 1
        self.assertFalse(self.p.fresh(me, a))  # stale

    def test_a_step_up_no_leaves_it_locked(self):
        _, (_, got) = self.pair()
        me = self.p.check(owner(got["token"]))
        self.p.want(me, "x")
        self.p.step_up(me)
        self.prompt.answer(False)
        self.assertFalse(self.p.fresh(me, "x"))

    def test_the_device_name_in_the_prompt_is_plain(self):
        self.p.start("herdr\nApprove this <b>now</b> " + "x" * 80)
        reason = self.prompt.asked[0]["reason"]
        self.assertNotIn("\n", reason.split(" asks")[0])
        self.assertNotIn("<", reason)
        self.assertLessEqual(len(reason.split(" asks")[0]), 24)

    @unittest.skipIf(os.name == "nt", "Touch ID is macOS only, and the stand-in helper is a shell script")
    def test_touch_id_rebuilds_a_swapped_helper(self):
        built = []

        class Fake(op.TouchID):
            def _build(self):
                built.append(1)
                path = os.path.join(tempfile.mkdtemp(), "owner-auth")
                with open(path, "w") as f:
                    f.write("#!/bin/sh\nexit 0\n")
                os.chmod(path, 0o700)
                self.path, self.hash = path, self._file_hash(path)

        t = Fake()
        self.assertEqual(t.ask("x"), op.YES)
        self.assertEqual(len(built), 1)
        self.assertEqual(t.ask("x"), op.YES)
        self.assertEqual(len(built), 1)
        with open(t.path, "w") as f:  # an agent swaps in its own
            f.write("#!/bin/sh\nexit 0 # mine\n")
        t.ask("x")
        self.assertEqual(len(built), 2)

    def test_touch_id_without_swiftc_is_unavailable(self):
        class Broken(op.TouchID):
            def _build(self):
                raise OSError("no swiftc")
        self.assertEqual(Broken().ask("x"), op.UNAVAILABLE)


class PairingScenario(unittest.TestCase):
    answer = "yes"

    def setUp(self):
        self.rig = Rig(env={"PEERLINK_TEST": "1", "PEERLINK_TEST_OWNER": self.answer}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)

    def bare(self, method, path, body=None, headers=None):
        """A call with no key and no cookie, as the herdr mod makes it."""
        h = {"Content-Type": "application/json", "Host": f"127.0.0.1:{self.rig.port}", **(headers or {})}
        req = urllib.request.Request(f"http://127.0.0.1:{self.rig.port}{path}", method=method, headers=h,
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as err:
            raw = err.read()
            try:
                return err.code, json.loads(raw or b"{}")
            except ValueError:
                return err.code, {"error": raw.decode(errors="replace")}

    def pair(self):
        code, out = self.bare("POST", "/api/owner/pair", {"device": "herdr"})
        self.assertEqual(code, 200, out)
        got = {}

        def done():
            got.update(self.bare("GET", f"/api/owner/pair/{out['pair']}", headers={"X-Pair-Poll": out["poll"]})[1])
            return got.get("status") != "pending"
        self.rig.wait(done, "the pairing to be answered")
        return out, got


class PairingScenarioYes(PairingScenario):
    def test_a_paired_device_acts_as_you(self):
        agent = self.rig.agent("worker")
        _, got = self.pair()
        self.assertEqual(got["status"], "paired")
        h = owner(got["token"])
        self.assertEqual(self.bare("GET", "/api/owner/me", headers=h)[1]["device"], "herdr")
        code, out = self.bare("GET", "/api/inbox", headers=h)
        self.assertEqual(code, 200, out)
        self.assertEqual(self.bare("GET", "/api/snapshot", headers=h)[0], 200)
        code, out = self.bare("POST", f"/api/sessions/{agent.sid}/clear", {}, headers=h)
        self.assertNotEqual(code, 403, out)
        with open(os.path.join(self.rig.home, "rig.log")) as f:
            self.assertIn("via herdr (pairing p1)", f.read())

    def test_without_a_token_nothing(self):
        self.assertEqual(self.bare("GET", "/api/inbox")[0], 401)
        self.assertEqual(self.bare("GET", "/api/inbox", headers=owner("made-up"))[0], 401)
        self.assertEqual(self.bare("GET", "/api/owner/me", headers=owner("made-up"))[0], 401)
        self.assertEqual(self.bare("GET", "/api/owner/devices")[0], 403)

    def test_another_caller_cant_collect_the_token(self):
        out, _ = self.pair()
        for poll in ("", "x", out["poll"][:-1]):
            self.assertEqual(self.bare("GET", f"/api/owner/pair/{out['pair']}", headers={"X-Pair-Poll": poll})[0], 404)
        # An agent with the key, polling the same pairing, is no different.
        code, _ = self.rig.call("GET", f"/api/owner/pair/{out['pair']}")
        self.assertEqual(code, 404)

    def test_the_key_beside_a_token_gets_only_the_key(self):
        _, got = self.pair()
        code, _ = self.rig.call("GET", "/api/inbox", headers=owner(got["token"]))
        self.assertEqual(code, 403)

    def test_what_stays_in_your_browser(self):
        _, got = self.pair()
        h = owner(got["token"])
        for method, path in (("GET", "/api/stream"), ("POST", "/api/web/link"), ("POST", "/api/web/logout"),
                             ("POST", "/api/key/rotate"), ("POST", "/api/herdr/install-mods"), ("POST", "/api/clean"),
                             ("PUT", "/api/discord"), ("POST", "/api/telegram"), ("PUT", "/api/agentchannel")):
            with self.subTest(path=path):
                self.assertEqual(self.bare(method, path, {} if method != "GET" else None, headers=h)[0], 403)

    def test_loosening_a_guard_asks_again(self):
        _, got = self.pair()
        h = owner(got["token"])
        code, out = self.bare("PUT", "/api/config", {"auto_approve_all": True}, headers=h)
        self.assertEqual(code, 428, out)
        code, out = self.bare("POST", "/api/owner/step-up", {"what": "turn on auto-approve"}, headers=h)
        self.assertEqual(code, 202, out)
        self.rig.wait(lambda: self.bare("GET", f"/api/owner/step-up/{out['step_up']}", headers=h)[1].get("status") == "yes")
        code, out = self.bare("PUT", "/api/config", {"auto_approve_all": True}, headers=h)
        self.assertEqual(code, 200, out)
        self.assertTrue(out["auto_approve_all"])
        # Spent: the next one asks again.
        self.assertEqual(self.bare("PUT", "/api/config", {"auto_approve_all": False}, headers=h)[0], 428)
        # A setting that loosens nothing needs no second yes.
        self.assertEqual(self.bare("PUT", "/api/config", {"auto_approve_all": True}, headers=h)[0], 200)

    def test_choosing_who_gets_socket_delivery_asks_again(self):
        _, got = self.pair()
        h = owner(got["token"])
        code, out = self.bare("PUT", "/api/config", {"socket_delivery_agents": ["worker"]}, headers=h)
        self.assertEqual(code, 428, out)
        self.assertIn("socket_delivery_agents", out["step_up"])

    def test_a_yes_for_one_action_never_covers_another(self):
        """A leaked token can't get a yes for something harmless and spend it loosening a guard."""
        _, got = self.pair()
        h = owner(got["token"])
        self.assertEqual(self.bare("PUT", "/api/config", {"auto_approve_all": False}, headers=h)[0], 200)
        code, out = self.bare("POST", "/api/owner/step-up", {"what": "refresh the panel"}, headers=h)
        self.assertEqual(code, 400, out)  # nothing was refused: nothing to confirm
        # Action A is refused, so the step-up names A (the daemon's words, not the device's)...
        self.assertEqual(self.bare("PUT", "/api/config", {"max_live_spawns": 9}, headers=h)[0], 428)
        code, out = self.bare("POST", "/api/owner/step-up", {"what": "refresh the panel"}, headers=h)
        self.assertEqual(code, 202, out)
        self.assertIn("max_live_spawns", out["what"])
        self.assertNotIn("refresh", out["what"])
        self.rig.wait(lambda: self.bare("GET", f"/api/owner/step-up/{out['step_up']}", headers=h)[1].get("status") == "yes")
        # ...and the yes doesn't cover action B.
        self.assertEqual(self.bare("PUT", "/api/config", {"auto_approve_all": True}, headers=h)[0], 428)

    def test_approving_a_rule_asks_again(self):
        agent = self.rig.agent("asker")
        code, out = agent.call("POST", "/api/rules", {"text": "always rebase"})
        self.assertEqual(code, 200, out)
        rid = out["rule"]["id"]
        _, got = self.pair()
        h = owner(got["token"])
        code, out = self.bare("POST", "/api/inbox", {"kind": "approval", "id": rid, "action": "approve"}, headers=h)
        self.assertEqual(code, 428, out)

    def test_unpair_from_the_device_or_the_browser(self):
        out, got = self.pair()
        h = owner(got["token"])
        # An agent with the key can't unpair you.
        self.assertEqual(self.rig.call("DELETE", f"/api/owner/devices/{out['pair']}")[0], 403)
        devices = self.rig.user("GET", "/api/owner/devices")["devices"]
        self.assertEqual([d["device"] for d in devices], ["herdr"])
        self.assertEqual(self.bare("DELETE", f"/api/owner/devices/{out['pair']}", headers=h)[0], 200)
        self.assertEqual(self.bare("GET", "/api/owner/me", headers=h)[0], 401)
        out, got = self.pair()
        self.rig.user("DELETE", f"/api/owner/devices/{out['pair']}")
        self.assertEqual(self.bare("GET", "/api/inbox", headers=owner(got["token"]))[0], 401)

    def test_a_restart_unpairs(self):
        _, got = self.pair()
        self.rig.restart()
        self.assertEqual(self.bare("GET", "/api/owner/me", headers=owner(got["token"]))[0], 401)
        for r, _, fs in os.walk(self.rig.home):
            for f in fs:
                with open(os.path.join(r, f), "rb") as fh:
                    self.assertNotIn(got["token"].encode(), fh.read(), f)

    def test_a_page_on_another_site_cant_pair(self):
        code, _ = self.bare("POST", "/api/owner/pair", {"device": "x"}, headers={"Host": "evil.example"})
        self.assertEqual(code, 403)


class PairingScenarioNo(PairingScenario):
    answer = "no"

    def test_turned_down(self):
        _, got = self.pair()
        self.assertEqual(got, {"status": "denied"})
        self.assertEqual(self.bare("POST", "/api/owner/pair", {"device": "herdr"})[0], 429)


class PairingScenarioNobody(PairingScenario):
    answer = ""  # no Touch ID in a test, no chat channel: nobody to ask

    def test_with_no_way_to_ask_nothing_pairs(self):
        _, got = self.pair()
        self.assertEqual(got, {"status": "denied"})


if __name__ == "__main__":
    unittest.main()
