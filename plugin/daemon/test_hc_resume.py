"""The resume command a Claude Code session reports to Herdr Core (OSC 7577): its bytes, the flags it keeps, and that
nothing that looks like a secret goes in it. Run: python3 -m unittest discover -s plugin/daemon -k hc_resume"""
import base64
import hashlib
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401
import hc_resume as h  # noqa: E402

SID = "5ad5fb3d-280a-400d-a0c1-c2b75da4f509"
TOKEN = "dummy-token-replace-me"


def decode(report, token=TOKEN):
    """What Herdr Core does with a report: check the mac against its token, then split the pairs."""
    m = re.fullmatch(rb"\x1b\]7577;(.*):mac=([0-9a-f]{64})\x1b\\", report)
    assert m, report
    body, mac = m.group(1).decode(), m.group(2).decode()
    assert hashlib.sha256(f"{body}:{token}".encode()).hexdigest() == mac, "bad mac"
    pairs = dict(p.split("=", 1) for p in body.split(":"))
    if "argv" in pairs:
        pairs["argv"] = [base64.b64decode(x + "=" * (-len(x) % 4)).decode() for x in pairs["argv"].split(",")]
    if "cwd" in pairs:
        pairs["cwd"] = base64.b64decode(pairs["cwd"]).decode()
    return pairs


class Report(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "the resume report is only sent outside Windows, and these POSIX paths aren't absolute there")
    def test_matches_the_published_examples(self):
        # The protocol's own example: the same bytes its reference implementation authenticates.
        got = h.set_report(TOKEN, 74877, ["nvim", "-S", "/home/user/.local/state/nvim/sessions/8f2c1d.vim"], now=1795543200)
        self.assertEqual(got, b"\x1b]7577;pid=74877:time=1795543200:argv=bnZpbQ==,LVM=,L2hvbWUvdXNlci8ubG9jYWwvc3RhdGUvbnZpbS9zZXNzaW9ucy84ZjJjMWQudmlt:"
                         b"mac=9dbb99bfb856749a87563839d7ce9062818d78cf25909db93f309e0cd3b1909b\x1b\\")
        got = h.set_report(TOKEN, 74877, ["lazygit"], "/home/user/src/project", now=1795543200)
        self.assertIn(b":mac=35cb909805c380336efd3689a125acc774a9dec8422a1d21492ebec06ca758e1", got)
        self.assertEqual(h.clear_report(TOKEN, 74877, now=1795543200),
                         b"\x1b]7577;pid=74877:time=1795543200:clear=1:mac=c30603369f98fef581a4098be889175b0c74f0641e49f8b25f4326cb38f97c93\x1b\\")

    @unittest.skipIf(os.name == "nt", "the resume report is only sent outside Windows, and these POSIX paths aren't absolute there")
    def test_set_and_clear_round_trip(self):
        r = decode(h.set_report("tok", 5, ["claude", "--resume", SID], "/Users/x/web"), "tok")
        self.assertEqual((r["pid"], r["argv"], r["cwd"]), ("5", ["claude", "--resume", SID], "/Users/x/web"))
        self.assertEqual(decode(h.clear_report("tok", 5), "tok")["clear"], "1")

    def test_a_command_the_protocol_cant_carry_is_refused(self):
        for argv in ([], ["claude", "a\nb"], ["x"] * 65):
            with self.assertRaises(ValueError):
                h.set_report("t", 1, argv)
        with self.assertRaises(ValueError):
            h.set_report("t", 1, ["claude"], "relative/dir")


class Flags(unittest.TestCase):
    def test_keeps_the_session_flags_and_drops_the_rest(self):
        args = ["--model", "opus", "--effort", "medium", "--permission-mode", "bypassPermissions", "--agent", "web",
                "--dangerously-skip-permissions", "-c", "--resume", "old", "fix the bug"]
        self.assertEqual(h.resume_argv(SID, args), ["claude", "--resume", SID, "--model", "opus", "--effort", "medium",
                                                    "--permission-mode", "bypassPermissions", "--agent", "web", "--dangerously-skip-permissions"])

    def test_the_equals_form(self):
        self.assertEqual(h.clean_flags(["--model=opus", "--effort=high"]), ["--model", "opus", "--effort", "high"])

    def test_a_value_flag_without_a_value_is_dropped(self):
        self.assertEqual(h.clean_flags(["--model", "--effort", "low", "--agent"]), ["--effort", "low"])

    def test_no_secret_goes_into_the_command(self):
        secrets = ["sk-ant-api03-abcdefghijklmnop", "ghp_" + "a1" * 12, "xoxb-123-456", "AKIAABCDEFGHIJKLMNOP",
                   "eyJhbGciOiJIUzI1NiJ9.e30.x", "Bearer abc", "api_key=hunter2", "password: hunter2", "token=abc",
                   "https://user:pw@host/x", "https://host/x?token=abc", '{"env":{"K":"v"}}', "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6"]
        for flag in ("--model", "--settings", "--add-dir", "--agent", "--mcp-config", "--plugin-dir", "--allowedTools"):
            for secret in secrets:
                self.assertEqual(h.clean_flags([flag, secret]), [], (flag, secret))
                self.assertEqual(h.clean_flags([f"{flag}={secret}"]), [], (flag, secret))
        # Flags that carry a secret by their nature aren't on the list at all.
        self.assertEqual(h.clean_flags(["--api-key", "x", "--append-system-prompt", "be nice", "--token=abc"]), [])
        argv = h.resume_argv(SID, ["--model", "opus", "--add-dir", "/Users/x/web", "--settings", '{"apiKeyHelper":"x"}'])
        self.assertEqual(argv, ["claude", "--resume", SID, "--model", "opus", "--add-dir", "/Users/x/web"])

    def test_ordinary_values_stay(self):
        self.assertEqual(h.clean_flags(["--model", "claude-opus-5-5[1m]", "--plugin-dir", "/Users/x/Repos/peerlink/plugin"]),
                         ["--model", "claude-opus-5-5[1m]", "--plugin-dir", "/Users/x/Repos/peerlink/plugin"])


class Reporting(unittest.TestCase):
    def env(self, **kw):
        return {"OSC7577_TOKEN": TOKEN, "HC_TERMINAL_ID": "t7", **kw}

    def test_only_in_a_herdr_core_terminal(self):
        self.assertFalse(h.usable({"HC_TERMINAL_ID": "t7"}))
        self.assertFalse(h.usable({"OSC7577_TOKEN": "x"}))
        self.assertTrue(h.usable(self.env()))

    def test_set_writes_the_report_to_the_terminal_of_the_process(self):
        sent = []
        cwd = tempfile.mkdtemp()
        orig = h.write_tty
        h.write_tty = lambda pid, data: sent.append((pid, data)) or True
        self.addCleanup(setattr, h, "write_tty", orig)
        self.assertTrue(h.report_set(42, SID, cwd, self.env(), ["--model", "opus", "--api-key", "sk-abcdefghij1234"]))
        pid, data = sent[0]
        r = decode(data)
        self.assertEqual((pid, r["pid"], r["cwd"], r["argv"]), (42, "42", cwd, ["claude", "--resume", SID, "--model", "opus"]))
        self.assertNotIn(b"sk-abcdefghij1234", data)
        self.assertNotIn(base64.b64encode(b"sk-abcdefghij1234"), data)
        self.assertTrue(h.report_clear(42, self.env()))
        self.assertEqual(decode(sent[1][1])["clear"], "1")

    def test_nothing_is_written_outside_core_or_for_a_session_id_that_isnt_one(self):
        sent = []
        orig = h.write_tty
        h.write_tty = lambda pid, data: sent.append(data) or True
        self.addCleanup(setattr, h, "write_tty", orig)
        self.assertFalse(h.report_set(42, SID, "/x", {"HC_TERMINAL_ID": "t7"}, []))
        self.assertFalse(h.report_set(42, "x; rm -rf", "/x", self.env(), []))
        self.assertFalse(h.report_clear(42, {}))
        self.assertEqual(sent, [])

    def test_reads_the_arguments_of_a_running_process(self):
        import subprocess
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "a b", "--model", "x y"])
        self.addCleanup(lambda: (p.kill(), p.wait()))
        import time
        time.sleep(0.3)
        args = h.process_args(p.pid)
        if sys.platform.startswith(("linux", "darwin")):
            self.assertEqual(args, ["-c", "import time; time.sleep(30)", "a b", "--model", "x y"])


if __name__ == "__main__":
    unittest.main()
