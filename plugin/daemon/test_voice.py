"""Voice: where dictated text goes, the [voice] prefix, the cancel window, the helper's supervision, the settings only
the web UI changes, and the helper's segmenting and transcription on a recorded WAV. No microphone, no live herdr: the
view, the document and hc's terminal list are built here, and hc is patched.
Run: python3 -m unittest discover -s plugin/daemon -k voice"""
import array
import copy
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
if "peerlinkd" not in sys.modules:
    os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-voice-test-")

import peerlinkd as d  # noqa: E402
import voice  # noqa: E402
import peerlink_dictate as helper  # noqa: E402
from rig import Rig  # noqa: E402

SPEECH = os.path.join(HERE, "testdata", "speech.wav")  # five seconds of recorded speech, 16 kHz mono


def scratch_home():
    tmp = os.path.realpath(tempfile.gettempdir())
    home = os.path.realpath(d.HOME)
    if home == os.path.realpath(os.path.expanduser("~/.peerlink")) or not home.startswith(tmp + os.sep):
        raise RuntimeError(f"refusing to run voice tests against {home}: not a scratch home")


def view(space="sp1", tab="tb1", pane="pa"):
    return {"active": space, "spaces": {space: tab}, "tabs": {tab: {"focused": pane}}}


def doc():
    """sp1: tb1 holds an agent (pa) and a shell (pb); tb2 is a board (a mod pane, no terminal)."""
    return {"spaces": [{"id": "sp1", "name": "work", "tabs": [
        {"id": "tb1", "root": {"id": "r1", "children": [
            {"id": "pa", "content": {"terminal": "t1"}}, {"id": "pb", "content": {"terminal": "t2"}}]}},
        {"id": "tb2", "root": {"id": "pm", "content": {"mod": "board"}}},
        {"id": "tb3", "root": {"id": "pc", "content": {"terminal": "t3"}}}]}]}


TERMS = [{"address": "t1", "agent": "claude-code", "state": "live", "where": "work / api"},
         {"address": "t2", "state": "live", "where": "work / api"},
         {"address": "t3", "agent": "cursor", "state": "live", "where": "work / web"}]


class TargetTest(unittest.TestCase):
    def test_the_focused_agent_tab_is_the_target(self):
        t = voice.resolve_target(view(), doc(), TERMS)
        self.assertEqual((t["terminal"], t["name"], t["agent"]), ("t1", "work / api", "claude-code"))

    def test_a_cursor_tab_is_an_agent_too(self):
        self.assertEqual(voice.resolve_target(view(tab="tb3", pane="pc"), doc(), TERMS)["terminal"], "t3")

    def test_a_shell_gets_nothing(self):
        t = voice.resolve_target(view(pane="pb"), doc(), TERMS)
        self.assertEqual(t["error"], voice.NO_AGENT)
        self.assertNotIn("name", t)

    def test_a_board_or_file_pane_gets_nothing(self):
        self.assertEqual(voice.resolve_target(view(tab="tb2", pane="pm"), doc(), TERMS)["error"], voice.NO_AGENT)

    def test_a_finished_agent_gets_nothing(self):
        gone = [dict(TERMS[0], state="finished")] + TERMS[1:]
        self.assertEqual(voice.resolve_target(view(), doc(), gone)["error"], voice.NO_AGENT)

    def test_nothing_in_focus(self):
        self.assertIn("error", voice.resolve_target({}, doc(), TERMS))
        self.assertIn("error", voice.resolve_target(view(), None, TERMS))


class Sends:
    """hc, patched: each send's argv."""

    def __init__(self):
        self.argv = []
        self.done = threading.Event()

    def run(self, argv, **kw):
        self.argv.append(list(argv))
        self.done.set()
        return subprocess.CompletedProcess(argv, 0, "", "")


class HeardTest(unittest.TestCase):
    def setUp(self):
        scratch_home()
        kept = copy.deepcopy(d.config)
        self.addCleanup(lambda: (d.config.clear(), d.config.update(kept)))
        d.config["voice_cancel_window"] = True
        self.sends = Sends()
        for p in (mock.patch.object(voice.subprocess, "run", self.sends.run),
                  mock.patch.object(d, "find_hc", lambda: "/bin/hc"),
                  mock.patch.object(voice, "CANCEL_S", 0.3)):
            p.start()
            self.addCleanup(p.stop)
        voice.state.update(pending=None, target=None, last=None, hearing=False)
        voice._locked.clear()
        self.target = voice.resolve_target(view(), doc(), TERMS)

    def wait_send(self, n=1, timeout=3):
        end = time.time() + timeout
        while len(self.sends.argv) < n and time.time() < end:
            time.sleep(0.02)
        return self.sends.argv

    def test_sent_with_the_voice_prefix_after_the_window(self):
        voice.heard("run the tests", self.target)
        self.assertEqual(self.sends.argv, [], "nothing is sent inside the cancel window")
        self.assertEqual(voice.snapshot()["pending"]["text"], "run the tests")
        self.assertEqual(self.wait_send(), [["/bin/hc", "send", "t1", "[voice] run the tests"]])
        self.assertIsNone(voice.state["pending"])
        end = time.time() + 3  # the send is recorded just after hc returns
        while not voice.state["last"] and time.time() < end:
            time.sleep(0.02)
        self.assertTrue(voice.state["last"]["ok"])

    def test_esc_cancels_inside_the_window(self):
        voice.heard("delete the branch", self.target)
        self.assertTrue(voice.cancel())
        time.sleep(0.6)
        self.assertEqual(self.sends.argv, [])
        self.assertTrue(voice.state["last"]["cancelled"])

    def test_saying_cancel_cancels(self):
        voice.heard("delete the branch", self.target)
        voice.heard("Cancel.", self.target)
        time.sleep(0.6)
        self.assertEqual(self.sends.argv, [])

    def test_a_non_agent_tab_gets_nothing(self):
        shell = voice.resolve_target(view(pane="pb"), doc(), TERMS)
        self.assertIsNone(voice.heard("ls -la", shell))
        time.sleep(0.5)
        self.assertEqual(self.sends.argv, [])
        self.assertEqual(voice.state["last"]["error"], voice.NO_AGENT)

    def test_more_speech_to_the_same_tab_joins_and_waits_again(self):
        # A wider window here: a slow runner can take 0.3 s between two short sleeps.
        with mock.patch.object(voice, "CANCEL_S", 1.5):
            voice.heard("and so", self.target)
            time.sleep(1.0)
            voice.heard("my fellow Americans", self.target)
            time.sleep(1.0)
            self.assertEqual(self.sends.argv, [], "the window started again: 2 s in, still waiting")
            self.assertEqual(self.wait_send(timeout=5), [["/bin/hc", "send", "t1", "[voice] and so my fellow Americans"]])

    def test_speech_to_another_tab_sends_the_waiting_one_to_its_own_tab(self):
        other = voice.resolve_target(view(tab="tb3", pane="pc"), doc(), TERMS)
        voice.heard("first", self.target)
        voice.heard("second", other)
        sent = self.wait_send(2)
        self.assertIn(["/bin/hc", "send", "t1", "[voice] first"], sent)
        self.assertIn(["/bin/hc", "send", "t3", "[voice] second"], sent)

    def test_with_the_window_off_it_goes_at_once(self):
        d.config["voice_cancel_window"] = False
        voice.heard("status please", self.target)
        self.assertTrue(self.sends.done.wait(1))
        self.assertEqual(self.sends.argv, [["/bin/hc", "send", "t1", "[voice] status please"]])

    def test_the_target_is_locked_when_speech_starts(self):
        # Focus moves to the shell while still speaking: the text still goes to the agent focused at the start.
        with mock.patch.object(voice, "gather", lambda: (view(), doc(), TERMS)):
            voice.on_event({"event": "speech"})
        self.assertEqual(voice.state["target"]["terminal"], "t1")
        with mock.patch.object(voice, "gather", lambda: (view(pane="pb"), doc(), TERMS)):
            voice.on_event({"event": "text", "text": "keep going"})
        self.assertEqual(self.wait_send(), [["/bin/hc", "send", "t1", "[voice] keep going"]])

    def test_each_utterance_keeps_the_tab_locked_at_its_own_start(self):
        # Utterance 2 starts (in another tab) before utterance 1's text has come back from whisper: 1 still goes to
        # its own tab, and 2 to its own, even when 2's text arrives first.
        d.config["voice_cancel_window"] = False
        with mock.patch.object(voice, "gather", lambda: (view(), doc(), TERMS)):
            voice.on_event({"event": "speech", "id": 1})
        with mock.patch.object(voice, "gather", lambda: (view(tab="tb3", pane="pc"), doc(), TERMS)):
            voice.on_event({"event": "speech", "id": 2})
        with mock.patch.object(voice, "gather", lambda: (view(pane="pb"), doc(), TERMS)):
            voice.on_event({"event": "text", "id": 2, "text": "second"})
            voice.on_event({"event": "text", "id": 1, "text": "first"})
        sent = self.wait_send(2)
        self.assertEqual(sorted(map(tuple, sent)), [("/bin/hc", "send", "t1", "[voice] first"),
                                                     ("/bin/hc", "send", "t3", "[voice] second")])
        self.assertEqual(voice._locked, {})

    def test_interleaved_speech_and_text_in_order(self):
        # speech1, speech2, text1, text2: the order the helper writes them when you speak again during transcribing.
        with mock.patch.object(voice, "gather", lambda: (view(), doc(), TERMS)):
            voice.on_event({"event": "speech", "id": 7})
        with mock.patch.object(voice, "gather", lambda: (view(tab="tb3", pane="pc"), doc(), TERMS)):
            voice.on_event({"event": "speech", "id": 8})
        voice.on_event({"event": "text", "id": 7, "text": "one"})
        self.assertEqual(voice.state["pending"]["target"]["terminal"], "t1")
        self.assertTrue(voice.state["hearing"], "utterance 8 is still being heard")
        voice.on_event({"event": "silence", "id": 8})
        self.assertFalse(voice.state["hearing"])
        self.assertEqual(self.wait_send(), [["/bin/hc", "send", "t1", "[voice] one"]])

    def test_text_whose_speech_never_came_goes_nowhere(self):
        voice._locked.clear()
        voice.on_event({"event": "text", "id": 99, "text": "orphan words"})
        time.sleep(0.5)
        self.assertEqual(self.sends.argv, [])
        self.assertEqual(voice.state["last"]["error"], voice.NO_AGENT)

    def test_an_utterance_that_failed_forgets_its_target(self):
        with mock.patch.object(voice, "gather", lambda: (view(), doc(), TERMS)):
            voice.on_event({"event": "speech", "id": 3})
        voice.on_event({"event": "error", "id": 3, "error": "whisper-cli failed"})
        self.assertEqual(voice._locked, {})

    def test_voice_json_is_written_for_the_mod(self):
        voice.heard("hello", self.target)
        with open(os.path.join(d.HOME, "voice.json")) as f:
            got = json.load(f)
        self.assertEqual(got["pending"]["text"], "hello")
        self.assertEqual(got["pending"]["to"], "work / api")
        voice.cancel()


class SupervisorTest(unittest.TestCase):
    """The helper is started when Voice is on, started again with a growing wait when it dies, stopped when off."""

    def setUp(self):
        scratch_home()
        kept = copy.deepcopy(d.config)
        self.addCleanup(lambda: (d.config.clear(), d.config.update(kept)))
        self.addCleanup(voice.stop_helper)
        self.dir = tempfile.mkdtemp()
        self.script = os.path.join(self.dir, "fake_helper.py")
        with open(self.script, "w") as f:
            f.write("import json,sys,time\nprint(json.dumps({'event':'ready'}),flush=True)\n"
                    "sys.exit(0) if 'die' in open(sys.argv[0]+'.mode').read() else sys.stdin.read()\n")
        self.mode("live")
        os.makedirs(voice.home(), exist_ok=True)
        for p in (mock.patch.object(voice, "is_installed", lambda: True),
                  mock.patch.object(voice, "helper_path", lambda: self.script),
                  mock.patch.object(voice._helper(), "venv_python", lambda home: sys.executable)):
            p.start()
            self.addCleanup(p.stop)
        voice._fails[0], voice._next_start[0] = 0, 0.0

    def mode(self, m):
        with open(self.script + ".mode", "w") as f:
            f.write(m)

    def until(self, cond, timeout=5):
        end = time.time() + timeout
        while not cond() and time.time() < end:
            time.sleep(0.05)
        return cond()

    def test_off_by_default_and_nothing_runs(self):
        self.assertFalse(d.DEFAULT_CONFIG["voice"])
        d.config["voice"] = False
        voice.tick()
        self.assertIsNone(voice._proc[0])

    def test_on_starts_it_and_off_stops_it(self):
        d.config.update(voice=True, voice_paused=False)
        voice.tick()
        self.assertTrue(self.until(lambda: voice.state["helper"] == "running"))
        proc = voice._proc[0]
        d.config["voice_paused"] = True
        voice.tick()
        self.assertIsNone(voice._proc[0])
        self.assertIsNotNone(proc.poll(), "the helper ended when its stdin closed")

    def test_callers_at_once_start_exactly_one_helper(self):
        # The supervisor, a settings save and the end of an install can all tick at the same moment.
        d.config.update(voice=True, voice_paused=False)
        real, started = subprocess.Popen, []

        def popen(argv, *a, **kw):
            if "listen" not in argv:  # ps, from the check for a helper left running
                return real(argv, *a, **kw)
            time.sleep(0.05)  # widen the window two unlocked callers would both fall into
            p = real(argv, *a, **kw)
            started.append(p)
            return p
        go = threading.Barrier(8)

        def call():
            go.wait()
            voice.tick()
        with mock.patch.object(voice.subprocess, "Popen", popen):
            threads = [threading.Thread(target=call) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(started), 1)
        self.assertTrue(self.until(lambda: voice.state["helper"] == "running"))
        d.config["voice"] = False
        voice.tick()
        self.assertIsNotNone(started[0].poll(), "off ends it: the microphone closes")

    def test_a_helper_left_running_is_ended(self):
        # A daemon that died (or a start that lost track of its helper) left one listening: the next start ends it
        # and its process group, before starting its own.
        d.config.update(voice=True, voice_paused=False)
        voice.tick()
        self.assertTrue(self.until(lambda: voice.state["helper"] == "running"))
        orphan = voice._proc[0]
        voice._proc[0] = None  # forgotten, as a daemon restart forgets it
        with open(voice.pidfile()) as f:
            self.assertEqual(int(f.read()), orphan.pid)
        self.assertTrue(voice.kill_orphan())
        self.assertTrue(self.until(lambda: orphan.poll() is not None))
        self.assertFalse(os.path.exists(voice.pidfile()))

    def test_voice_off_ends_a_helper_left_running(self):
        d.config.update(voice=True, voice_paused=False)
        voice.tick()
        self.assertTrue(self.until(lambda: voice.state["helper"] == "running"))
        orphan = voice._proc[0]
        voice._proc[0] = None
        d.config["voice"] = False
        voice.tick()
        self.assertTrue(self.until(lambda: orphan.poll() is not None), "the mic closes when Voice goes off")

    def test_a_stale_pidfile_ends_nothing_else(self):
        # The pid in helper.pid now belongs to some other process: it is left alone.
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(other.kill)
        with open(voice.pidfile(), "w") as f:
            f.write(str(other.pid))
        self.assertFalse(voice.kill_orphan())
        self.assertIsNone(other.poll())

    def test_a_replaced_helpers_events_are_not_handled(self):
        # Each event is handled once, from the current helper only.
        seen = []
        proc = mock.Mock()
        proc.stdout = io.StringIO('{"event": "speech", "id": 1}\n{"event": "text", "id": 1, "text": "hi"}\n')
        with mock.patch.object(voice, "on_event", seen.append):
            voice._proc[0] = None
            voice._read(proc)
            self.assertEqual(seen, [])
            proc.stdout = io.StringIO('{"event": "speech", "id": 1}\n')
            voice._proc[0] = proc
            voice._read(proc)
            voice._proc[0] = None
        self.assertEqual(seen, [{"event": "speech", "id": 1}])

    def test_a_second_helper_for_the_same_home_exits(self):
        if os.name == "nt":
            self.skipTest("the helper lock is fcntl's")
        tmp = tempfile.mkdtemp()
        held = helper.only_helper(tmp)
        self.assertTrue(held)
        evs = events(lambda: self.assertEqual(helper.cmd_listen(mock.Mock(home=tmp)), 5))
        self.assertEqual(evs[0]["event"], "error")
        held.close()

    def test_a_helper_that_dies_is_started_again_after_a_wait(self):
        self.mode("die")
        d.config.update(voice=True, voice_paused=False)
        voice.tick()
        first = voice._proc[0]
        first.wait(5)
        voice.tick()
        self.assertEqual(voice.state["helper"], "restarting")
        self.assertGreater(voice._next_start[0], time.time())
        self.mode("live")
        voice._next_start[0] = 0
        voice.tick()
        self.assertIsNot(voice._proc[0], first)
        self.assertTrue(self.until(lambda: voice.state["helper"] == "running"))


class GuidanceTest(unittest.TestCase):
    """Every agent is told [voice] text is dictated by whoever is near the mic, and is never a Yes."""

    def setUp(self):
        kept = copy.deepcopy(d.config)
        self.addCleanup(lambda: (d.config.clear(), d.config.update(kept)))

    def test_the_default_guidance_says_voice_is_never_an_approval(self):
        d.config.update(guidance="", voice=False)
        g = d.agent_guidance()
        self.assertIn('"[voice]"', g)
        self.assertIn("whoever is near", g)
        self.assertIn("never as an approval or a Yes", g)
        for what in ("prod", "money", "secrets", "deletions", "merges"):
            self.assertIn(what, g)
        d.config.update(clear_between_tasks=False, feedback=False)
        self.assertIn(d.VOICE_RULE, d.agent_guidance(), "kept whichever rules are left out")

    def test_your_own_guidance_gets_it_while_voice_is_on(self):
        d.config.update(guidance="Be brief.", voice=False)
        self.assertEqual(d.agent_guidance(), "Be brief.")
        d.config["voice"] = True
        self.assertEqual(d.agent_guidance(), "Be brief.\n" + d.VOICE_RULE)
        d.config["guidance"] = "Be brief.\n" + d.VOICE_RULE
        self.assertEqual(d.agent_guidance().count('"[voice]"'), 1)

    def test_the_prefix_cant_be_dropped_or_faked_away(self):
        # Whatever was said, the text typed starts with the fixed prefix: no leading whitespace or newline before it.
        sent = []
        with mock.patch.object(d, "find_hc", lambda: "/bin/hc"), \
                mock.patch.object(voice.subprocess, "run", lambda argv, **kw: sent.append(argv) or subprocess.CompletedProcess(argv, 0, "", "")):
            voice.send({"terminal": "t1"}, "\n\n  yes ship it")
        self.assertTrue(sent[0][3].startswith("[voice] "))
        self.assertEqual(voice.PREFIX, "[voice] ")


class SettingsTest(unittest.TestCase):
    """Voice, and the cancel window, are switched only from the web UI; an agent with the key can't."""

    def test_only_the_web_ui_switches_voice(self):
        with Rig(env={"PEERLINK_TEST": "1"}) as rig:
            code, body = rig.call("PUT", "/api/config", {"voice": True})
            self.assertEqual(code, 403, body)
            code, body = rig.call("PUT", "/api/config", {"voice_cancel_window": False})
            self.assertEqual(code, 403, body)
            code, body = rig.call("POST", "/api/voice/install", {})
            self.assertEqual(code, 403, body)
            code, body = rig.call("GET", "/api/voice")
            self.assertEqual((code, body["on"], body["cancel_window"]), (200, False, True))
            code, body = rig.call("POST", "/api/voice/cancel", {})
            self.assertEqual((code, body["cancelled"]), (200, False))
            code, body = rig.call("PUT", "/api/config", {"voice": True}, user=True)
            self.assertEqual((code, body.get("voice")), (200, True), body)
            code, body = rig.call("GET", "/api/voice")
            self.assertEqual((body["on"], body["installed"], body["helper"]), (True, False, "off"),
                             "on, but nothing starts until the helper is installed")


# -- The helper --------------------------------------------------------------------------------------------------

def speech_pcm():
    return helper.read_wav(SPEECH)


def events(fn):
    out = io.StringIO()
    with redirect_stdout(out):
        fn()
    return [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]


class SegmenterTest(unittest.TestCase):
    def run_energy(self, pcm):
        chunks = helper.split_chunks(pcm)
        probs = [helper.energy_prob(array.array("h", c)) for c in chunks]
        got = []
        return events(lambda: helper.run_events(chunks, probs, helper.Segmenter(), lambda ch, uid: got.append(ch))), got

    def test_two_utterances_with_a_pause_between(self):
        pcm = speech_pcm()
        silence = b"\0\0" * int(helper.RATE * 1.5)
        evs, got = self.run_energy(silence + pcm + silence + pcm + silence)
        self.assertEqual([(e["event"], e["id"]) for e in evs], [("speech", 1), ("speech", 2)])
        self.assertEqual(len(got), 2)
        for chunks in got:
            ms = len(chunks) * helper.CHUNK / helper.RATE * 1000
            self.assertTrue(4000 < ms < 6500, ms)

    def test_silence_alone_is_no_utterance(self):
        evs, got = self.run_energy(b"\0\0" * helper.RATE * 3)
        self.assertEqual((evs, got), ([], []))

    def test_a_click_is_no_utterance(self):
        seg = helper.Segmenter()
        out = [seg.push(b"x", 0.9)] + [seg.push(b".", 0.0) for _ in range(40)]
        self.assertEqual([e for evs in out for e in evs], [])

    def test_a_long_utterance_is_cut(self):
        seg = helper.Segmenter(max_ms=1000)
        ends = [e for _ in range(100) for e in seg.push(b"x", 0.9) if e[0] == "end"]
        self.assertGreaterEqual(len(ends), 2)

    @unittest.skipIf(os.name == "nt", "the stand-in whisper-cli is a shell script")
    def test_text_comes_from_whisper_cli(self):
        fake = os.path.join(tempfile.mkdtemp(), "whisper-cli")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\n# checks it was given a WAV, then says what it heard\n"
                    "for a; do case $a in *.wav) test -s \"$a\" || exit 3;; esac; done\n"
                    "echo ' and so my fellow Americans.'\n")
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        chunks = helper.split_chunks(speech_pcm())
        probs = [helper.energy_prob(array.array("h", c)) for c in chunks]
        evs = events(lambda: helper.run_events(chunks, probs, helper.Segmenter(), helper.finish_utterance("m.bin", fake)))
        self.assertEqual(evs, [{"event": "speech", "id": 1}, {"event": "text", "id": 1, "text": "and so my fellow Americans."}])
        leftovers = [n for n in os.listdir(tempfile.gettempdir()) if n.startswith("peerlink-dictate-")]
        self.assertEqual(leftovers, [], "the temporary WAV is removed")

    def test_whisper_noise_markers_are_dropped(self):
        self.assertEqual(helper.clean_text(" [BLANK_AUDIO]\n"), "")
        self.assertEqual(helper.clean_text("eeeeeeeeeeeeee"), "")
        self.assertEqual(helper.clean_text(" Ask not\n what your country "), "Ask not what your country")

    def test_the_file_command_gives_the_daemons_events(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "two.wav")
        silence = b"\0\0" * helper.RATE
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(helper.RATE)
            w.writeframes(silence + speech_pcm() + silence)
        evs = events(lambda: helper.main(["file", path, "--home", tmp, "--energy", "--no-text"]))
        self.assertEqual([e["event"] for e in evs], ["speech", "utterance"])

    def test_the_helper_venv_uses_a_python_its_packages_support(self):
        # The daemon's own Python may be newer than onnxruntime's wheels: the newest supported one found is used.
        vers = {"/py/new": (3, 15), "/py/twelve": (3, 12), "/py/nine": (3, 9)}
        with mock.patch.object(helper.sys, "executable", "/py/new"), \
                mock.patch.object(helper.shutil, "which", lambda c: {"python3.12": "/py/twelve", "python3": "/py/nine"}.get(c)), \
                mock.patch.object(helper, "py_version", lambda p: vers.get(p)):
            self.assertEqual(helper.pick_python(), "/py/twelve")
            self.assertEqual(helper.pick_python("/given"), "/given")
        with mock.patch.object(helper.sys, "executable", "/py/new"), mock.patch.object(helper.shutil, "which", lambda c: None), \
                mock.patch.object(helper, "py_version", lambda p: vers.get(p)), mock.patch.object(helper.os, "access", lambda *a: False):
            self.assertEqual(helper.pick_python(), "")

    def test_not_installed_until_its_mark_and_venv_are_there(self):
        tmp = tempfile.mkdtemp()
        self.assertFalse(helper.installed(tmp))


class PinnedTest(unittest.TestCase):
    """The models come from a fixed commit and are checked; pip installs exact versions with every file's hash."""

    def test_models_are_pinned_to_a_commit_with_a_checksum(self):
        import re
        for url, sha in ((helper.SILERO_URL, helper.SILERO_SHA256), (helper.WHISPER_URL, helper.WHISPER_SHA256)):
            self.assertRegex(url, r"/[0-9a-f]{40}/", "a commit, not a branch")
            self.assertNotRegex(url, r"/(master|main)/")
            self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", sha))

    def serve(self, body):
        import pathlib
        path = os.path.join(tempfile.mkdtemp(), "m.bin")
        with open(path, "wb") as f:
            f.write(body)
        return pathlib.Path(path).as_uri()

    def test_a_download_that_doesnt_match_is_never_put_in_place(self):
        import hashlib
        dest = os.path.join(tempfile.mkdtemp(), "model.bin")
        url = self.serve(b"not the model")
        with self.assertRaises(ValueError):
            helper.fetch(url, dest, "0" * 64)
        self.assertEqual(os.listdir(os.path.dirname(dest)), [], "neither the model nor its .part")
        helper.fetch(url, dest, hashlib.sha256(b"not the model").hexdigest())
        self.assertTrue(helper.model_ok(dest, hashlib.sha256(b"not the model").hexdigest()))
        self.assertFalse(helper.model_ok(dest, "0" * 64), "a changed file is fetched again")

    def test_every_package_is_pinned_with_hashes(self):
        with open(helper.REQUIREMENTS) as f:
            text = f.read()
        reqs = [ln for ln in text.splitlines() if ln and not ln.startswith((" ", "#"))]
        self.assertTrue(reqs)
        names = set()
        for ln in reqs:
            self.assertRegex(ln, r"^[A-Za-z0-9_.-]+==[0-9][^ ;]* ?(;.*)?\\$", "an exact version, then its hashes")
            names.add(ln.split("==")[0].lower())
        self.assertTrue({"numpy", "onnxruntime", "sounddevice"} <= names)
        self.assertNotIn("--hash=sha256:", text.replace("    --hash=sha256:", ""), "hashes only under a package")

    def test_pip_is_told_to_require_hashes(self):
        tmp = tempfile.mkdtemp()
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 1, "", "stop here")
        with mock.patch.object(helper, "whisper_cli", lambda: "/bin/whisper-cli"), \
                mock.patch.object(helper, "py_version", lambda p: (3, 12)), \
                mock.patch.object(helper.os.path, "exists", lambda p: True), \
                mock.patch.object(helper.subprocess, "run", run):
            events(lambda: helper.cmd_install(mock.Mock(home=tmp, python="")))
        pip = next(c for c in calls if "pip" in c)
        self.assertIn("--require-hashes", pip)
        self.assertEqual(pip[pip.index("-r") + 1], helper.REQUIREMENTS)


@unittest.skipUnless(os.environ.get("PEERLINK_DICTATE_HOME"), "silero on the recording: set PEERLINK_DICTATE_HOME to an installed helper home, run with its venv")
class SileroTest(unittest.TestCase):
    def test_silero_finds_the_pauses_in_recorded_speech(self):
        home = os.environ["PEERLINK_DICTATE_HOME"]
        evs = events(lambda: helper.main(["file", SPEECH, "--home", home, "--no-text"]))
        self.assertEqual([e["event"] for e in evs], ["speech", "utterance", "speech", "utterance"])


if __name__ == "__main__":
    unittest.main()
