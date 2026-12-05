"""External refs on spaces and agents ({source, machine, id}, docs/protocol.md): kept, cleaned and migrated on load.
Run: python3 -m unittest discover -s plugin/daemon -k test_refs"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
# Never an inherited home: these tests write state files and delete a space. When another test module has
# already imported the daemon, its paths are what they are, and scratch_home() below refuses anything that
# isn't a fresh temporary folder.
if "peerlinkd" not in sys.modules:
    os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-refs-test-")

import peerlinkd as d  # noqa: E402


def scratch_home():
    """Stop before any write unless every state path the tests touch is in a temporary folder that isn't the
    real ~/.peerlink."""
    tmp = os.path.realpath(tempfile.gettempdir())
    home = os.path.realpath(d.HOME)
    real = os.path.realpath(os.path.expanduser("~/.peerlink"))
    paths = [os.path.realpath(p) for p in (d.CONFIG_PATH, d.AGENTS_PATH)]
    ok = home != real and home.startswith(tmp + os.sep) and all(os.path.dirname(p) == home for p in paths)
    if not ok:
        raise RuntimeError(f"refusing to run state tests against {home}: not a scratch home")


def setUpModule():
    scratch_home()

def read(path):
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return f.read()


HERDR = {"source": "herdr", "machine": "box", "id": "sp3"}


class CleanRefsTest(unittest.TestCase):
    def test_keeps_text_fields_only(self):
        got = d.clean_refs([{"source": "herdr", "machine": "box", "id": "t7", "extra": 1}])
        self.assertEqual(got, [{"source": "herdr", "machine": "box", "id": "t7"}])

    def test_source_and_id_required(self):
        self.assertEqual(d.clean_refs([{"source": "herdr"}, {"id": "t1"}, {"source": "", "id": "t1"}]), [])

    def test_machine_optional(self):
        self.assertEqual(d.clean_refs([{"source": "claude", "id": "s1"}]), [{"source": "claude", "machine": "", "id": "s1"}])

    def test_drops_junk_and_duplicates(self):
        self.assertEqual(d.clean_refs(None), [])
        self.assertEqual(d.clean_refs("herdr"), [])
        self.assertEqual(d.clean_refs([HERDR, dict(HERDR), "x", 3, None]), [HERDR])

    def test_numbers_become_text_and_lists_are_capped(self):
        self.assertEqual(d.clean_refs([{"source": "herdr", "machine": "box", "id": 7}]), [{"source": "herdr", "machine": "box", "id": "7"}])
        many = [{"source": "herdr", "id": str(i)} for i in range(d.REFS_MAX + 5)]
        self.assertEqual(len(d.clean_refs(many)), d.REFS_MAX)


class RuntimeTest(unittest.TestCase):
    """An agent's runtime: Claude Code unless it says otherwise, so a local model or an MCP client is a peer too."""

    def test_default_is_claude_code(self):
        for v in (None, {}, "x", [], {"harness": ""}):
            self.assertEqual(d.clean_runtime(v), {"harness": "claude-code", "model": "", "local": False})

    def test_other_harness_and_local_model(self):
        got = d.clean_runtime({"harness": "MCP", "model": "qwen3-coder", "local": True, "extra": 1})
        self.assertEqual(got, {"harness": "mcp", "model": "qwen3-coder", "local": True})

    def test_local_must_be_a_real_true(self):
        self.assertFalse(d.clean_runtime({"local": "yes"})["local"])
        self.assertFalse(d.clean_runtime({"local": 1})["local"])

    def test_harness_is_a_short_slug(self):
        self.assertEqual(d.clean_runtime({"harness": " Open Code!! "})["harness"], "open-code")
        self.assertLessEqual(len(d.clean_runtime({"harness": "x" * 100})["harness"]), 40)


class LoadMigrationTest(unittest.TestCase):
    """State written by a daemon from before refs loads with empty refs, and nothing else about it changes."""

    def setUp(self):
        scratch_home()
        self.kept = (copy.deepcopy(d.config), copy.deepcopy(d.agents), dict(d.agent_of), d.agent_seq[0])
        self.addCleanup(self.restore)
        self.saved = {p: read(p) for p in (d.CONFIG_PATH, d.AGENTS_PATH)}

    def restore(self):
        for p, text in self.saved.items():
            if text is None:
                if os.path.exists(p):
                    os.remove(p)
            else:
                with open(p, "w") as f:
                    f.write(text)
        conf, agents, agent_of, seq = self.kept
        d.config.clear()
        d.config.update(conf)
        d.agents.clear()
        d.agents.update(agents)
        d.agent_of.clear()
        d.agent_of.update(agent_of)
        d.agent_seq[0] = seq

    def test_old_agents_get_empty_refs(self):
        old = {"id": "a5", "name": "web", "cwd": "/x/web", "created": 1, "seen": 2}
        d.write_json(d.AGENTS_PATH, {"agents": [old], "sessions": {"s1": "a5"}, "seq": 5})
        d.agents.clear()
        d.load_agents()
        self.assertEqual(d.agents["a5"], {**old, "refs": [], "runtime": {"harness": "claude-code", "model": "", "local": False}})
        self.assertEqual(d.agent_of["s1"], "a5")

    def test_agent_refs_survive_a_save_and_load(self):
        d.agents.clear()
        d.agents["a9"] = {"id": "a9", "name": "api", "created": 1, "refs": []}
        d.set_agent_refs("a9", [HERDR, {"bad": 1}])
        d.save_agents()
        d.agents.clear()
        d.load_agents()
        self.assertEqual(d.agents["a9"]["refs"], [HERDR])

    def test_runtime_survives_and_bad_runtime_is_reset(self):
        local = {"harness": "mcp", "model": "llama", "local": True}
        d.write_json(d.AGENTS_PATH, {"agents": [{"id": "a1", "name": "x", "runtime": local}, {"id": "a2", "name": "y", "runtime": "nope"}]})
        d.agents.clear()
        d.load_agents()
        self.assertEqual(d.agents["a1"]["runtime"], local)
        self.assertEqual(d.agents["a2"]["runtime"]["harness"], "claude-code")

    def test_new_agents_start_with_refs_and_runtime(self):
        d.agents.clear()
        rec = {"id": "s-new", "name": "web", "cwd": "/x/web", "last_seen": 0}
        with d.lock:
            a, _ = d.agent_for(rec)
        self.assertEqual(a["refs"], [])
        self.assertEqual(a["runtime"]["harness"], "claude-code")

    def test_bad_agent_refs_are_cleaned_on_load(self):
        d.write_json(d.AGENTS_PATH, {"agents": [{"id": "a1", "name": "x", "refs": "nope"}, {"id": "a2", "name": "y", "refs": [HERDR, 4]}]})
        d.agents.clear()
        d.load_agents()
        self.assertEqual(d.agents["a1"]["refs"], [])
        self.assertEqual(d.agents["a2"]["refs"], [HERDR])

    def test_old_config_gets_empty_space_refs(self):
        d.write_json(d.CONFIG_PATH, {"folder_spaces": {"/x/a": "team"}, "space_leads": {"team": {"cwd": "/x/a", "how": "set"}}})
        d.load_config(save=False)
        self.assertEqual(d.config["space_refs"], {})
        self.assertEqual(d.config["folder_spaces"], {"/x/a": "team"})

    def test_space_refs_are_cleaned_on_load(self):
        d.write_json(d.CONFIG_PATH, {"space_refs": {"Team": [HERDR, {"id": ""}], "empty": [], "!!!": [HERDR], "odd": "x"}})
        d.load_config(save=False)
        self.assertEqual(d.config["space_refs"], {"team": [HERDR]})
        d.write_json(d.CONFIG_PATH, {"space_refs": ["not", "a", "dict"]})
        d.load_config(save=False)
        self.assertEqual(d.config["space_refs"], {})

    def test_space_refs_survive_a_save_and_load(self):
        d.load_config(save=False)
        d.set_space_refs("Team", [HERDR])
        d.save_config()
        d.load_config(save=False)
        self.assertEqual(d.space_refs("team"), [HERDR])
        with open(d.CONFIG_PATH) as f:
            self.assertEqual(json.load(f)["space_refs"], {"team": [HERDR]})

    def test_setting_no_refs_removes_the_entry(self):
        d.load_config(save=False)
        d.set_space_refs("team", [HERDR])
        d.set_space_refs("team", [])
        self.assertNotIn("team", d.config["space_refs"])
        self.assertEqual(d.space_refs("team"), [])

    def test_space_refs_cannot_be_set_through_the_config_route(self):
        self.assertNotIn("space_refs", d.DEFAULT_CONFIG)  # PUT /api/config only takes DEFAULT_CONFIG's keys


class DeleteAndCleanTest(unittest.TestCase):
    def setUp(self):
        scratch_home()
        d.load_config(save=False)
        self.kept = copy.deepcopy(d.config)
        self.addCleanup(lambda: (d.config.clear(), d.config.update(self.kept), d.save_config(), d.forget_spaces()))

    def test_deleting_a_space_drops_its_refs(self):
        d.config["folder_spaces"] = {"/x/a": "team"}
        d.set_space_refs("team", [HERDR])
        d.set_space_refs("other", [{"source": "herdr", "machine": "box", "id": "sp4"}])
        code, _ = d.delete_space("team")
        self.assertEqual(code, 200)
        self.assertEqual(d.space_refs("team"), [])
        self.assertEqual(len(d.space_refs("other")), 1)

    def test_starting_spaces_clean_drops_refs(self):
        self.assertIn("space_refs", d.SPACE_KEYS)


class InheritedHomeTest(unittest.TestCase):
    """A PEERLINK_HOME inherited from the environment is never written: the state tests run in a fresh one."""

    def test_inherited_home_is_untouched(self):
        if os.environ.get("PEERLINK_REFS_CHILD"):
            self.skipTest("inside the child run")
        home = tempfile.mkdtemp(prefix="peerlink-refs-inherited-")
        files = {
            "config.json": json.dumps({"folder_spaces": {"/x/a": "team"}, "space_refs": {"team": [HERDR]}}),
            "agents.json": json.dumps({"agents": [{"id": "a1", "name": "keep"}], "seq": 1}),
            "config.json.bak": "{}",
            "agents.json.bak": "{}",
        }
        for name, text in files.items():
            with open(os.path.join(home, name), "w") as f:
                f.write(text)
        before = {n: os.stat(os.path.join(home, n)).st_mtime_ns for n in files}
        env = {**os.environ, "PEERLINK_HOME": home, "PEERLINK_REFS_CHILD": "1"}
        r = subprocess.run([sys.executable, "-m", "unittest", "test_refs"], cwd=HERE, env=env,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(sorted(os.listdir(home)), sorted(files))
        for name, text in files.items():
            with open(os.path.join(home, name)) as f:
                self.assertEqual(f.read(), text, name)
            self.assertEqual(os.stat(os.path.join(home, name)).st_mtime_ns, before[name], name)


if __name__ == "__main__":
    unittest.main()
