"""A name another agent has stays its own: a nickname from the web UI or /peerlink-agent name, a herdr tab's name,
`peerlink agent new` and `peerlink start` all refuse it and say who has it and where. A second session in a folder
still becomes name-2 by itself (registry.unique_name): that isn't this."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)

from rig import DAEMON, Rig, free_port  # noqa: E402

HOLD = {"kept": {"agent": "a-gone", "until": time.time() + 3600}}


class NameTaken(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(config={"rules_lead": "chief", "name_holds": HOLD}).__enter__()
        self.addCleanup(self.rig.__exit__, None, None, None)
        self.shop = self.rig.agent("shop", process=True)
        self.web = self.rig.agent("web", process=True)

    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, "-X", "utf8", DAEMON, *args], env={**self.rig.env, **(env or {})},
                              capture_output=True, text=True, timeout=30)

    def nickname(self, agent, name, user=False):
        if user:
            return self.rig.call("POST", f"/api/sessions/{agent.sid}/config", {"nickname": name}, user=True)
        return agent.call("POST", f"/api/sessions/{agent.sid}/config", {"nickname": name})

    def test_a_nickname_refuses_a_live_agents_name_and_says_where_it_runs(self):
        for user in (False, True):  # /peerlink-agent name in the agent, and the Name field in the web UI
            with self.subTest(user=user):
                code, out = self.nickname(self.web, "shop", user)
                self.assertEqual(code, 409, out)
                self.assertIn("'shop' is the name of a live agent in", out["error"])
                self.assertIn(os.path.basename(self.shop.cwd), out["error"])
                # Nobody was pushed aside: shop is still shop, and web still web.
                self.shop.poll()
                self.web.poll()
                self.assertEqual((self.shop.name, self.web.name), ("shop", "web"))
        self.assertEqual(self.nickname(self.web, "storefront")[0], 200)
        self.web.poll()
        self.assertEqual(self.web.name, "storefront")

    def test_a_nickname_refuses_the_rules_leads_name_and_a_held_one(self):
        code, out = self.nickname(self.web, "chief", user=True)
        self.assertEqual(code, 409, out)
        self.assertIn("rules lead's name", out["error"])
        code, out = self.nickname(self.web, "kept")
        self.assertEqual(code, 409, out)
        self.assertIn("given up less than a day ago", out["error"])

    def test_a_nickname_it_already_has_saves_again(self):
        self.assertEqual(self.nickname(self.web, "storefront")[0], 200)
        self.assertEqual(self.nickname(self.web, "storefront")[0], 200)

    def test_a_rename_says_where_the_one_with_the_name_runs(self):
        code, out = self.rig.call("POST", f"/api/sessions/{self.web.sid}/rename", {"name": "shop", "secret": self.web.secret},
                                  headers={"X-Peerlink-Secret": self.web.secret})
        self.assertEqual(code, 409, out)
        self.assertIn(os.path.basename(self.shop.cwd), out["error"])

    def test_names_says_who_has_a_name_and_where_it_runs(self):
        _, out = self.rig.call("GET", "/api/names/shop")
        self.assertIn("a live agent in", out["held"])
        self.assertIn(os.path.basename(self.shop.cwd), out["running"])
        _, out = self.rig.call("GET", "/api/names/nobody")
        self.assertEqual((out["held"], out["running"]), ("", ""))

    def test_agent_new_refuses_a_name_that_is_taken(self):
        for name, why in (("shop", "a live agent in"), ("chief", "rules lead's name"), ("kept", "given up less than a day ago")):
            with self.subTest(name=name):
                r = self.cli("agent", "new", name)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(why, r.stderr)
                self.assertFalse(os.path.exists(os.path.join(self.rig.home, "agents", name)))
        r = self.cli("agent", "new", "billing", "--cwd", self.rig.work)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.cli("agent", "new", "billing")
        self.assertIn("named agent's name", r.stderr)

    def test_agent_new_with_the_daemon_down_still_refuses_what_the_files_say(self):
        home = tempfile.mkdtemp(prefix="peerlink-name-taken-")
        with open(os.path.join(home, "config.json"), "w") as f:
            json.dump({"rules_lead": "chief", "name_holds": HOLD}, f)
        env = {"PEERLINK_HOME": home, "PEERLINK_PORT": str(free_port())}
        for name, why in (("chief", "rules lead's name"), ("kept", "given up less than a day ago")):
            with self.subTest(name=name):
                r = self.cli("agent", "new", name, env=env)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(why, r.stderr)
        self.assertEqual(self.cli("agent", "new", "billing", env=env).returncode, 0)

    def test_start_refuses_an_agent_that_is_already_running(self):
        self.rig.agent("api", named=True, process=True)
        r = self.cli("start", "api")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("api is already running in", r.stderr)
        self.assertIn(os.path.join(self.rig.work, "api").replace(os.path.expanduser("~"), "~"), r.stderr)
        self.assertEqual(self.rig.real_claude_runs(), [])


class HerdrTabName(unittest.TestCase):
    """A herdr tab's name goes through the same check (herdr_wiring.why_not), and says where the other one runs."""

    def test_a_tab_name_a_live_agent_has_is_refused_with_where(self):
        os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-name-taken-"))
        import herdr_wiring
        import peerlinkd
        peerlinkd.load_config()
        now = time.time()
        shop = {"id": "s-shop", "name": "shop", "cwd": "/x/shop", "last_seen": now, "terminal": "tty:/dev/ttys004"}
        web = {"id": "s-web", "name": "web", "cwd": "/x/web", "last_seen": now, "herdr": {"terminal": "w1:t2"}}
        peerlinkd.sessions.update({"s-shop": shop, "s-web": web})
        self.addCleanup(lambda: [peerlinkd.sessions.pop(k, None) for k in ("s-shop", "s-web")])
        with peerlinkd.lock:
            self.assertEqual(herdr_wiring.why_not(web, "shop"), "'shop' is the name of a live agent in /x/shop, the terminal tty:/dev/ttys004")
            self.assertEqual(herdr_wiring.why_not(shop, "web"), "'web' is the name of a live agent in /x/web, a herdr tab (hc attach w1:t2)")
            self.assertEqual(herdr_wiring.why_not(web, "web"), "")
            self.assertEqual(herdr_wiring.why_not(web, "billing"), "")


if __name__ == "__main__":
    unittest.main()
