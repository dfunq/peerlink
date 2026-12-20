"""Webhooks: the web addresses peerlink calls when something starts or stops waiting on you, or an agent comes or goes.
Only counts and names go out, only the owner sets the addresses, and every one starts empty."""
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-webhooks-test-")

import peerlinkd as d  # noqa: E402
import webhooks  # noqa: E402
from daemon_patch import patched  # noqa: E402
from rig import Rig  # noqa: E402


class FakeSender:
    def __init__(self):
        self.calls = []

    def put(self, method, url, body):
        self.calls.append((method, url, body))


class Targets(unittest.TestCase):
    def test_every_address_starts_empty(self):
        for name in webhooks.SETTINGS:
            self.assertEqual(d.DEFAULT_CONFIG[name], "")

    def test_only_the_owner_sets_them(self):
        for name in webhooks.SETTINGS:
            self.assertIn(name, d.BROWSER_ONLY_SETTINGS)

    def test_post_is_the_default_and_get_is_named(self):
        self.assertEqual(webhooks.parse_target("http://light.local:8088/on"), ("POST", "http://light.local:8088/on"))
        self.assertEqual(webhooks.parse_target("get https://plug.local/relay?turn=on"), ("GET", "https://plug.local/relay?turn=on"))
        self.assertIsNone(webhooks.parse_target("   "))

    def test_a_bad_address_is_refused(self):
        for bad in ("ftp://x", "light.local/on", "http://a b", "PUT http://x", 7):
            value, why = d.config_value("webhook_waiting_on", bad)
            self.assertIsNone(value)
            self.assertIn("webhook_waiting_on", why)
        self.assertEqual(d.config_value("webhook_waiting_on", " GET http://x/on "), ("GET http://x/on", None))


class Watching(unittest.TestCase):
    def setUp(self):
        d.load_config(save=False)
        p = patched("save_config", lambda: None)
        p.start()
        self.addCleanup(p.stop)
        self.items, self.live = [], []
        for name, fn in (("inbox_items", lambda sid=None: list(self.items)), ("live_agents", lambda: list(self.live))):
            p = patched(name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.now = [1000.0]
        self.sender = FakeSender()
        self.w = webhooks.Watcher(self.sender, clock=lambda: self.now[0])
        for name in webhooks.SETTINGS:
            d.config[name] = "http://hook.local/" + webhooks.EVENTS[name]
        self.addCleanup(lambda: [d.config.__setitem__(n, "") for n in webhooks.SETTINGS])

    def events(self):
        out = [b["event"] for _, _, b in self.sender.calls]
        self.sender.calls.clear()
        return out

    def ask(self, kind="question", text="secret plans"):
        self.items.append({"kind": kind, "id": f"x{len(self.items)}", "who": "alex", "title": text, "text": text})

    def test_nothing_set_calls_nothing(self):
        for name in webhooks.SETTINGS:
            d.config[name] = ""
        self.ask()
        self.w.tick()
        self.assertEqual(self.sender.calls, [])

    def test_the_first_look_sends_the_current_state(self):
        self.w.tick()
        self.assertEqual(self.events(), ["waiting.changed", "waiting.off"])

    def test_on_then_off(self):
        self.w.tick()
        self.events()
        self.ask()
        self.w.tick()
        self.assertEqual(self.events(), ["waiting.changed", "waiting.on"])
        self.ask("approval")
        self.w.tick()
        self.assertEqual(self.events(), ["waiting.changed"])  # still on: only the counts changed
        self.items.clear()
        self.w.tick()
        self.assertEqual(self.events(), ["waiting.changed", "waiting.off"])

    def test_feedback_is_counted_apart_and_does_not_turn_it_on(self):
        self.w.tick()
        self.events()
        self.ask("feedback")
        self.w.tick()
        self.assertEqual(self.events(), ["waiting.changed"])

    def test_only_counts_and_names_leave(self):
        self.w.tick()
        self.ask(text="the launch code is 1234")
        self.w.tick()
        body = self.sender.calls[-1][2]
        self.assertEqual(body["waiting"], 1)
        self.assertEqual(body["counts"], {"question": 1, "approval": 0, "task": 0, "feedback": 0})
        self.assertNotIn("1234", json.dumps(self.sender.calls))
        self.assertNotIn("alex", json.dumps(self.sender.calls))

    def test_the_state_is_sent_again_for_a_device_that_restarted(self):
        self.ask()
        self.w.tick()
        self.events()
        self.now[0] += webhooks.RESEND_S - 1
        self.w.tick()
        self.assertEqual(self.events(), [])
        self.now[0] += 1
        self.w.tick()
        self.assertEqual(self.events(), ["waiting.on"])

    def test_agents_coming_and_going(self):
        self.live = [{"id": "s1", "name": "alex"}]
        self.w.tick()
        self.events()  # the first look learns who's there and says nothing about them
        self.live = [{"id": "s1", "name": "alex"}, {"id": "s2", "name": "bo"}]
        self.w.tick()
        self.assertEqual([(b["event"], b["agent"]) for _, _, b in self.sender.calls], [("agent.online", "bo")])
        self.sender.calls.clear()
        self.live = [{"id": "s2", "name": "bo"}]
        self.w.tick()
        self.assertEqual([(b["event"], b["agent"]) for _, _, b in self.sender.calls], [("agent.offline", "alex")])

    def test_each_event_goes_to_its_own_address(self):
        d.config["webhook_waiting_on"] = "GET http://plug.local/on"
        self.w.tick()
        self.sender.calls.clear()
        self.ask()
        self.w.tick()
        self.assertIn(("GET", "http://plug.local/on"), [(m, u) for m, u, _ in self.sender.calls])


class Sending(unittest.TestCase):
    """The real Sender against a listener on this machine: POST carries the JSON, GET carries nothing."""

    def setUp(self):
        got = self.got = []

        class Hook(http.server.BaseHTTPRequestHandler):
            def handle_one(self, method):
                n = int(self.headers.get("Content-Length") or 0)
                got.append((method, self.path, self.rfile.read(n) if n else b""))
                self.send_response(204)
                self.end_headers()

            def do_POST(self):
                self.handle_one("POST")

            def do_GET(self):
                self.handle_one("GET")

            def log_message(self, *a):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Hook)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def test_post_and_get(self):
        s = webhooks.Sender()
        body = webhooks.payload("waiting.on", {"question": 1, "approval": 0, "task": 0, "feedback": 0})
        self.assertTrue(s.send("POST", self.base + "/on", body))
        self.assertTrue(s.send("GET", self.base + "/off", body))
        self.assertEqual(self.got[0][:2], ("POST", "/on"))
        self.assertEqual(json.loads(self.got[0][2])["event"], "waiting.on")
        self.assertEqual(self.got[1], ("GET", "/off", b""))

    def test_a_device_that_is_off_is_logged_once(self):
        s = webhooks.Sender()
        lines = []
        with unittest.mock.patch.object(d, "log", lambda *a: lines.append(a)):
            body = webhooks.payload("waiting.off", {"question": 0, "approval": 0, "task": 0, "feedback": 0})
            self.assertFalse(s.send("POST", "http://127.0.0.1:1/x", body))
            self.assertFalse(s.send("POST", "http://127.0.0.1:1/x", body))
        self.assertEqual(len(lines), 1)



class Daemon(unittest.TestCase):
    """The real daemon: an agent's request to start an agent turns the hook on, denying it turns it off, and no agent can
    point the hook somewhere else."""

    def test_on_and_off_end_to_end(self):
        got = []

        class Hook(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.append(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Hook)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        rig = Rig()
        rig.__enter__()
        self.addCleanup(rig.__exit__, None, None, None)
        alex = rig.agent("alex")
        code, _ = rig.call("POST", "/api/config", {"webhook_waiting_on": base + "/evil"})  # an agent, with the key
        self.assertEqual(code, 403)
        rig.user("POST", "/api/config", {"webhook_waiting_on": base + "/on", "webhook_waiting_off": base + "/off"})
        rig.wait(lambda: any(b["event"] == "waiting.off" for b in got), "the first waiting.off", timeout=15)
        code, out = alex.call("POST", "/api/spawns", {"dir": rig.folder("web"), "purpose": "the private thing",
                                                      "first_prompt": "Hi.", "name": "web"})
        self.assertEqual(out.get("status"), "pending", out)
        on = rig.wait(lambda: next((b for b in got if b["event"] == "waiting.on"), None), "waiting.on", timeout=15)
        self.assertEqual((on["waiting"], on["counts"]["approval"]), (1, 1))
        self.assertNotIn("private", json.dumps(got))
        rig.user("POST", "/api/inbox", {"kind": "approval", "id": out["id"], "action": "deny"})
        rig.wait(lambda: sum(b["event"] == "waiting.off" for b in got) >= 2, "the second waiting.off", timeout=15)


if __name__ == "__main__":
    unittest.main()
