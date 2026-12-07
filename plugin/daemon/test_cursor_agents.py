"""Cursor agents: argv, the CLI path, forbidden flags, runtime and inbox delivery. subprocess is mocked, so this
starts no Cursor, herdr or agent process.
Run: python3 -m unittest discover -s plugin/daemon -k test_cursor_agents"""
import copy
import os
import sys
import tempfile
import unittest
import unittest.mock
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
if "peerlinkd" not in sys.modules:
    os.environ.setdefault("PEERLINK_HOME", tempfile.mkdtemp(prefix="peerlink-cursor-test-"))

import cursor_agents  # noqa: E402
import peerlinkd as d  # noqa: E402
from daemon_patch import patched  # noqa: E402


def exe(home, version):
    path = os.path.join(home, ".local", "share", "cursor-agent", "versions", version, "cursor-agent")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(path, 0o755)
    return path


CLI = "/ver/2026.11.13/cursor-agent"


class ArgvTest(unittest.TestCase):
    def test_argv_shape(self):
        self.assertEqual(cursor_agents.cursor_argv(CLI, "ship it"),
                         [CLI, "--trust", "--approve-mcps", "ship it"])
        resume = "11111111-1111-1111-1111-111111111111"
        self.assertEqual(
            cursor_agents.cursor_argv(CLI, "ship it", model="grok", resume=resume),
            [CLI, "--trust", "--approve-mcps", "--model", "grok", "--resume", resume, "ship it"])
        cmd = cursor_agents.command_argv(CLI, "ada", "crew", "/work/app", "ship it", model="grok")
        self.assertEqual(cmd[:4], ["/usr/bin/env", "PEERLINK_MCP_NAME=ada", "PEERLINK_MCP_SPACE=crew",
                                   "PEERLINK_MCP_CWD=/work/app"])
        self.assertEqual(cmd[4:], cursor_agents.cursor_argv(CLI, "ship it", model="grok"))
        hc = cursor_agents.hc_run_argv(
            "/hc", {"id": "s9", "dir": "/work/app", "name": "ada", "space": "crew", "hc_name": "ada-s9"},
            cmd, space="hs1", tab="tb1")
        self.assertEqual(hc[:2], ["/hc", "run"])
        self.assertEqual(hc[:4], ["/hc", "run", "--bg", "--json"])  # hc's detach flag, not a background agent
        self.assertNotIn("--bg", hc[hc.index(CLI):])
        self.assertIn("--no-parent", hc)
        self.assertIn("peerlink=1", hc)
        self.assertIn("peerlink.agent=ada", hc)
        self.assertIn("herdr.space=hs1", hc)
        self.assertIn("herdr.tab=tb1", hc)
        self.assertEqual(hc[-1], "ship it")
        for flag in ("--force", "--yolo", "-f", "--sandbox"):
            self.assertNotIn(flag, hc)

    def test_cli_is_the_newest_version_and_not_path(self):
        with tempfile.TemporaryDirectory() as home:
            old = exe(home, "2026.01.01-old")
            new = exe(home, "2026.11.13-new")
            if os.name != "nt":  # Windows has no exec bit: os.access(X_OK) is true for any file
                skipped = os.path.join(home, ".local", "share", "cursor-agent", "versions", "2026.12.01-skip", "cursor-agent")
                os.makedirs(os.path.dirname(skipped))
                with open(skipped, "w") as f:
                    f.write("nope")
                os.chmod(skipped, 0o644)
            decoy = os.path.join(home, "cursor-agent")
            with open(decoy, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(decoy, 0o755)
            with mock.patch.dict(os.environ, {"PATH": home}):
                self.assertEqual(cursor_agents.find_cli(home), new)
            self.assertNotEqual(new, old)
            self.assertNotEqual(cursor_agents.find_cli(home), decoy)
            self.assertEqual(cursor_agents.find_cli(os.path.join(home, "empty")), "")

    def test_a_prompt_that_reads_as_a_flag_is_refused(self):
        for prompt in ("--force=true", "--yolo=1", "-fp", "-p", " --model x", "--help"):
            with self.subTest(prompt=prompt):
                with self.assertRaises(cursor_agents.CursorRefused):
                    cursor_agents.cursor_argv(CLI, prompt)
        self.assertEqual(cursor_agents.cursor_argv(CLI, "fix the -f flag")[-1], "fix the -f flag")

    def test_every_forbidden_flag_is_refused(self):
        samples = (
            ["--force"],
            ["--yolo"],
            ["-f"],
            ["--sandbox", "enabled"],
            ["--sandbox=enabled"],
            ["--sandbox enabled"],
            ["--force=true"],
            ["--yolo=1"],
            ["-fp"],
            ["-pf"],
        )
        for extra in samples:
            with self.subTest(extra=extra):
                with self.assertRaises(cursor_agents.CursorRefused) as caught:
                    cursor_agents.cursor_argv(CLI, "hello", extra=extra)
                self.assertIn("allowlist", str(caught.exception))
                sp = {"id": "s1", "dir": "/work", "name": "ada", "prompt": "hello", "harness": "cursor",
                      "cursor_flags": list(extra)}
                with mock.patch.dict(d.config, {"cursor_agents": True}), \
                        mock.patch.object(cursor_agents, "find_cli", return_value=CLI), \
                        patched("find_hc", return_value="/hc"), \
                        mock.patch.object(d.subprocess, "run", side_effect=AssertionError("launched")):
                    how, err = d.launch_cursor(sp)
                self.assertEqual(how, "")
                self.assertIn("allowlist", err)
        for kwargs in ({"model": "--force"}, {"resume": "--yolo"}):
            with self.subTest(**kwargs):
                with self.assertRaises(cursor_agents.CursorRefused):
                    cursor_agents.cursor_argv(CLI, "hello", **kwargs)
        with self.assertRaises(cursor_agents.CursorRefused):
            cursor_agents.cursor_argv(CLI, "-f")
        with mock.patch.dict(d.config, {"cursor_agents": True, "cursor_flags": "--yolo"}), \
                mock.patch.object(cursor_agents, "find_cli", return_value=CLI), \
                patched("find_hc", return_value="/hc"), \
                mock.patch.object(d.subprocess, "run", side_effect=AssertionError("launched")):
            how, err = d.launch_cursor({"id": "s2", "dir": "/work", "name": "ada", "prompt": "hi", "harness": "cursor"})
        self.assertEqual(how, "")
        self.assertIn("--yolo", err)

    def test_launch_is_a_visible_tab_with_the_marker(self):
        sp = {"id": "s9", "dir": "/work/app", "name": "ada", "space": "crew", "prompt": "ship it",
              "harness": "cursor", "model": "grok", "requester": {"id": "", "cwd": "/work/app"}}
        done = mock.Mock(returncode=0, stdout='{"address": "t4"}', stderr="")
        with mock.patch.dict(d.config, {"cursor_agents": True}), \
                mock.patch.object(cursor_agents, "find_cli", return_value=CLI), \
                patched("find_hc", return_value="/hc"), \
                patched("hc_app_space", return_value="hs1"), \
                mock.patch.object(d.subprocess, "run", return_value=done) as run:
            how, err = d.launch_cursor(sp)
        self.assertEqual(err, "")
        self.assertIn("t4", how)
        argv = run.call_args[0][0]
        self.assertEqual(argv[0], "/hc")
        self.assertNotIn("--bg", argv[argv.index(CLI):])
        self.assertIn("peerlink=1", argv)
        self.assertIn(CLI, argv)
        self.assertIn("--trust", argv)
        self.assertIn("--approve-mcps", argv)
        self.assertIn("--model", argv)
        self.assertIn("PEERLINK_MCP_NAME=ada", argv)
        self.assertIn("PEERLINK_MCP_SPACE=crew", argv)
        self.assertIn("PEERLINK_MCP_CWD=/work/app", argv)
        self.assertIn("herdr.space=hs1", argv)
        self.assertEqual(argv[-1], "ship it")
        self.assertEqual(sp["hc"], "t4")
        self.assertEqual(sp["runtime"]["harness"], "cursor")


class RuntimeTest(unittest.TestCase):
    def setUp(self):
        # These tests drive launch() itself, with every launcher stubbed: turn off the test run's no-launch default
        # (launchguard still refuses any real claude, hc or tmux).
        p = unittest.mock.patch.dict(os.environ, {"PEERLINK_NO_LAUNCH": ""})
        p.start()
        self.addCleanup(p.stop)

    def test_runtime_defaults_to_claude(self):
        self.assertEqual(d.clean_runtime(None), {"harness": "claude-code", "model": "", "local": False})
        self.assertEqual(d.clean_runtime({})["harness"], "claude-code")
        self.assertEqual(d.clean_runtime({"harness": "claude"})["harness"], "claude-code")
        self.assertEqual(d.clean_runtime({"harness": "cursor", "model": "grok"}),
                         {"harness": "cursor", "model": "grok", "local": False})
        self.assertFalse(cursor_agents.is_cursor(None))
        self.assertFalse(cursor_agents.is_cursor({"harness": "claude-code"}))
        self.assertTrue(cursor_agents.is_cursor({"harness": "cursor"}))

    def test_setting_is_off_by_default_and_launch_stays_on_claude(self):
        self.assertIs(d.DEFAULT_CONFIG["cursor_agents"], False)
        keys = list(d.DEFAULT_CONFIG)
        self.assertEqual(keys[keys.index("herdr_first") + 1], "cursor_agents")
        sp = {"id": "s1", "dir": "/work", "name": "ada", "prompt": "hi", "harness": "cursor",
              "runtime": {"harness": "cursor", "model": "", "local": False}}
        with mock.patch.dict(os.environ, {"PEERLINK_TEST_LAUNCH": ""}), \
                mock.patch.object(d, "TEST_MODE", False), \
                mock.patch.dict(d.config, {"cursor_agents": False}), \
                patched("find_claude", return_value=""), \
                mock.patch.object(cursor_agents, "find_cli") as find, \
                mock.patch.object(d.subprocess, "run", side_effect=AssertionError("launched")):
            how, err = d.launch(sp)
        self.assertEqual(how, "")
        self.assertIn("Claude Code", err)
        find.assert_not_called()

    def test_setting_on_delegates_a_cursor_spawn(self):
        sp = {"id": "s1", "dir": "/work", "name": "ada", "prompt": "hi", "harness": "cursor"}
        with mock.patch.dict(os.environ, {"PEERLINK_TEST_LAUNCH": ""}), \
                mock.patch.object(d, "TEST_MODE", False), \
                mock.patch.dict(d.config, {"cursor_agents": True}), \
                patched("launch_cursor", return_value=("in the herdr app", "")) as launch:
            self.assertEqual(d.launch(sp), ("in the herdr app", ""))
        launch.assert_called_once_with(sp)


class DeliverTest(unittest.TestCase):
    def setUp(self):
        self.kept_in = copy.deepcopy(dict(d.inboxes))
        self.kept_ag = copy.deepcopy(d.agents)

    def tearDown(self):
        d.inboxes.clear()
        d.inboxes.update(self.kept_in)
        d.agents.clear()
        d.agents.update(self.kept_ag)

    def rec(self):
        d.agents["a1"] = {"id": "a1", "name": "ada", "runtime": {"harness": "cursor", "model": "grok", "local": False}}
        return {"id": "mcp-ada", "agent": "a1", "terminal": "hc:t7@42", "cwd": "/work"}

    def test_inbox_and_nudge(self):
        rec = self.rec()
        msg = {"id": "m9", "text": "secret sk-live and also --force"}
        with mock.patch.dict(d.config, {"cursor_agents": True}), \
                patched("find_hc", return_value="/hc"), \
                mock.patch.object(d, "in_background", side_effect=lambda fn, *a: fn(*a)), \
                mock.patch.object(d.subprocess, "run") as run:
            d.queue_inbox(rec, msg)
        self.assertEqual(d.inboxes["mcp-ada"], [msg])
        argv = run.call_args[0][0]
        self.assertEqual(argv, ["/hc", "send", "t7", cursor_agents.NUDGE])
        self.assertNotIn("secret", " ".join(argv))
        self.assertNotIn(msg["text"], argv)
        self.assertNotIn("--force", argv)

    def test_the_nudge_never_runs_under_the_lock(self):
        rec = self.rec()
        with mock.patch.dict(d.config, {"cursor_agents": True}), \
                patched("find_hc", return_value="/hc"), \
                mock.patch.object(d, "in_background") as bg, \
                mock.patch.object(d.subprocess, "run", side_effect=AssertionError("ran inline")):
            d.queue_inbox(rec, {"id": "m3", "text": "hi"})
        bg.assert_called_once_with(d.send_nudge, "/hc", "t7")

    def test_off_queues_and_does_not_nudge(self):
        rec = self.rec()
        msg = {"id": "m1", "text": "hello"}
        with mock.patch.dict(d.config, {"cursor_agents": False}), \
                mock.patch.object(d.subprocess, "run", side_effect=AssertionError("nudged")) as run:
            d.queue_inbox(rec, msg)
        run.assert_not_called()
        self.assertEqual(d.inboxes["mcp-ada"], [msg])

    def test_a_claude_agent_is_not_nudged(self):
        rec = self.rec()
        d.agents["a1"]["runtime"] = d.clean_runtime(None)
        msg = {"id": "m2", "text": "hello"}
        with mock.patch.dict(d.config, {"cursor_agents": True}), \
                mock.patch.object(d.subprocess, "run") as run:
            d.queue_inbox(rec, msg)
        run.assert_not_called()
        self.assertEqual(d.inboxes["mcp-ada"], [msg])


if __name__ == "__main__":
    unittest.main()