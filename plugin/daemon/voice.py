"""Voice: hands-free dictation into the focused herdr agent tab. One way: what you say is typed in; replies stay text.

The Voice setting (off by default, set only from the web UI) starts peerlink_dictate.py, a helper in its own venv
under ~/.peerlink/dictate (made on first use from the web UI, never a dependency of the daemon). The daemon restarts
the helper if it dies and stops it when Voice is switched off or paused. The helper hears where an utterance starts
and ends and turns it into text; the daemon decides where it goes and sends it:

- The target is the herdr tab in focus when the utterance starts, locked for that utterance by its id (the helper
  numbers them; the next one may start before this one's text arrives): herdr-app's view.json
  names the shown space, its tab and the focused pane; the herdr-app document maps the pane to its terminal; hc says
  whether that terminal runs an agent. Only an agent's terminal (Claude Code or Cursor) gets text. A shell, a file or
  a board gets nothing, and the status says "no agent here": text is never typed into a shell.
- It is sent as `hc send <terminal> "[voice] <text>"` (paste and Enter; hc holds it while you're typing a draft).
- With the cancel window on (the default), it waits 2 s first: Esc in the herdr app (`peerlink voice cancel`), or
  saying "cancel", drops it. More speech to the same tab in that time joins it and restarts the wait.

~/.peerlink/voice.json carries the state for the herdr-app mod (the mic chip and the "heard: ..." line).
`[voice]` text is only typed into a terminal: it is never a message, so it is never your verified Yes to anything,
and every agent's guidance says so (VOICE_RULE in peerlinkd).

There is only ever one helper: tick(), start and stop run one at a time under _life, the helper runs in its own
process group with its pid in dictate/helper.pid, and one left over from an earlier daemon is ended (with its
whisper-cli) before another starts. Only the current helper's events are handled, each once.
"""
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time

import peerlinkd as pl

PREFIX = "[voice] "
CANCEL_S = 2.0
AGENT_PROGRAMS = ("claude-code", "claude", "cursor", "cursor-agent")  # hc's `agent` for a terminal that takes text
NO_AGENT = "no agent here"
CANCEL_WORDS = ("cancel", "cancel that", "cancel it", "cancel this", "never mind", "nevermind", "scratch that")
RESTART_MAX_S = 60
MAX_LOCKED = 16  # utterances whose text hasn't come yet; more than this and the oldest are forgotten

state = {"helper": "off", "hearing": False, "target": None, "pending": None, "last": None, "error": "", "install": ""}
_lock = threading.RLock()
_life = threading.RLock()  # the helper's start, stop and supervision: one at a time
_locked = {}  # utterance id -> the target locked at its speech event, oldest first
_proc = [None]
_installing = [False]
_fails = [0]
_next_start = [0.0]
_seq = [0]
_started = [False]


def home():
    return os.path.join(pl.HOME, "dictate")


def helper_path():
    return os.path.join(pl._here, "peerlink_dictate.py")


_mod = []


def _helper():
    """The helper's file, loaded for its install check and paths only: it never listens in the daemon."""
    if _mod:
        return _mod[0]
    import importlib.util
    spec = importlib.util.spec_from_file_location("peerlink_dictate", helper_path())
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _mod.append(mod)
    return mod


def is_installed():
    return _helper().installed(home())


def wanted():
    """Whether the helper should be running now."""
    c = pl.config
    return bool(c.get("voice")) and not c.get("voice_paused") and is_installed()


# -- The state the mod reads ---------------------------------------------------------------------------------------

def snapshot():
    with _lock:
        c = pl.config
        pend = state["pending"]
        return {
            "on": bool(c.get("voice")), "paused": bool(c.get("voice_paused")), "cancel_window": bool(c.get("voice_cancel_window", True)),
            "installed": is_installed(), "helper": state["helper"], "hearing": state["hearing"],
            "target": state["target"], "error": state["error"], "install": state["install"],
            "pending": ({"id": pend["id"], "text": pend["text"], "to": pend["target"].get("name") or pend["target"]["terminal"],
                         "terminal": pend["target"]["terminal"], "until": pend["until"]} if pend else None),
            "last": state["last"], "at": time.time(),
        }


def publish():
    """voice.json for the herdr-app mod. A failed write is logged, never raised: the state is still served."""
    try:
        pl.write_json(os.path.join(pl.HOME, "voice.json"), snapshot(), backup=False)
    except OSError as err:
        pl.log("voice", "couldn't write voice.json:", err)


def _set(**kw):
    with _lock:
        state.update(kw)
    publish()


# -- Where text goes -------------------------------------------------------------------------------------------------

def resolve_target(view, doc, terminals):
    """The focused herdr tab's terminal, if it runs an agent: {terminal, name, space, tab, agent}, or {error, ...}.

    view is herdr-app's view.json, doc the herdr-app document (doc.get), terminals hc's list (address, agent, where).
    Pure, for the tests: gather() reads the three."""
    view = view if isinstance(view, dict) else {}
    space = str(view.get("active") or "")
    tab = str((view.get("spaces") or {}).get(space) or "")
    pane = str(((view.get("tabs") or {}).get(tab) or {}).get("focused") or "")
    if not (space and tab and pane):
        return {"error": "no herdr tab in focus"}
    import herdr_adapter
    terminal = ""
    for t in herdr_adapter.tabs_of(doc):
        if t["tab"] == tab:
            terminal = next((p["terminal"] for p in t["panes"] if p["pane"] == pane), "")
            break
    if not terminal:
        return {"error": NO_AGENT, "space": space, "tab": tab}  # a mod pane (files, a board) or a tab herdr hasn't saved
    rec = next((r for r in terminals or [] if isinstance(r, dict) and r.get("address") == terminal), None)
    agent = str((rec or {}).get("agent") or "")
    if not rec or agent not in AGENT_PROGRAMS or str(rec.get("state") or "live") != "live":
        return {"error": NO_AGENT, "space": space, "tab": tab, "terminal": terminal}
    return {"terminal": terminal, "name": str(rec.get("where") or rec.get("name") or terminal), "space": space,
            "tab": tab, "agent": agent}


def hc_env():
    return {k: v for k, v in os.environ.items() if k not in ("HC_TERMINAL_ID", "HC_SCOPE")}


def gather():
    """(view, doc, terminals) from herdr-app and hc, now."""
    view = pl.read_json(os.path.join(pl.herdr_app_home(), "view.json"), {})
    doc = pl.herdr_doc[0]
    hc = pl.find_hc()
    if not hc:
        return view, doc, []
    if doc is None:
        import herdr_adapter
        conn = herdr_adapter.HcConnect([hc, "connect"])
        try:
            doc = herdr_adapter.document_of(conn.call("doc.get", {"name": herdr_adapter.DOC}))
        except (OSError, RuntimeError, TimeoutError):
            doc = None
        finally:
            conn.close()
    try:
        out = subprocess.run([hc, "ls", "--json"], capture_output=True, text=True, timeout=10, env=hc_env()).stdout
        data = json.loads(out or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        data = []
    terms = data if isinstance(data, list) else (data.get("terminals") if isinstance(data, dict) else []) or []
    return view, doc, terms


def lock_target(uid=None):
    """Utterance uid started: where it goes is decided now, and stays with that utterance."""
    try:
        target = resolve_target(*gather())
    except Exception as err:  # never let a bad file take the helper's reader down
        pl.log("voice", "couldn't resolve the target:", repr(err))
        target = {"error": NO_AGENT}
    with _lock:
        _locked.pop(uid, None)
        _locked[uid] = target
        while len(_locked) > MAX_LOCKED:
            _locked.pop(next(iter(_locked)))
    _set(hearing=True, target=target)
    return target


def take_target(uid=None):
    """The target locked for utterance uid, now that it has ended; with no id (an older helper), the oldest locked.
    None when its speech event never came: then it goes nowhere."""
    with _lock:
        if uid is None:
            if not _locked:
                return None
            uid = next(iter(_locked))
        target = _locked.pop(uid, None)
        state["hearing"] = bool(_locked)
        return target


def is_cancel(text):
    words = re.sub(r"[^a-z' ]+", " ", (text or "").lower()).split()
    return " ".join(words) in CANCEL_WORDS


def heard(text, target):
    """What the helper heard, for the target locked when that utterance started."""
    text = " ".join((text or "").split())
    if not text:
        publish()
        return None
    if is_cancel(text):
        cancel("said")
        return None
    if not target or target.get("error") or not target.get("terminal"):
        why = (target or {}).get("error") or NO_AGENT
        pl.log("voice", "dropped an utterance:", why)
        _set(last={"text": text, "error": why, "at": time.time()})
        return None
    if not pl.config.get("voice_cancel_window", True):
        in_background(send, target, text)
        return None
    flush = None
    with _lock:
        pend = state["pending"]
        if pend and pend["target"]["terminal"] == target["terminal"]:
            pend["text"] = f"{pend['text']} {text}"
            pend["until"] = time.time() + CANCEL_S
        else:
            flush = pend  # a different tab: what was waiting goes now, to its own tab
            _seq[0] += 1
            pend = state["pending"] = {"id": _seq[0], "text": text, "target": target, "until": time.time() + CANCEL_S}
        pid = pend["id"]
    if flush:
        in_background(send, flush["target"], flush["text"])
    publish()
    _arm(pid, CANCEL_S)
    return pid


def _arm(pid, delay):
    t = threading.Timer(max(0.05, delay), _due, args=(pid,))
    t.daemon = True
    t.start()


def _due(pid):
    with _lock:
        pend = state["pending"]
        if not pend or pend["id"] != pid:
            return  # cancelled, or already sent
        left = pend["until"] - time.time()
        if left > 0.02:
            more = left
        else:
            state["pending"] = None
            more = None
    if more is not None:
        _arm(pid, more)  # more speech joined it: wait out the new window
        return
    send(pend["target"], pend["text"])


def cancel(how="esc"):
    """Drop what's waiting to be sent. True when something was."""
    with _lock:
        pend, state["pending"] = state["pending"], None
    if pend:
        pl.log("voice", "cancelled", f"({how})", "for", pend["target"]["terminal"])
        _set(last={"text": pend["text"], "cancelled": True, "to": pend["target"].get("name"), "at": time.time()})
    return bool(pend)


def send(target, text):
    """hc send it, with the [voice] prefix. hc pastes and presses Enter, and waits while you type a draft there."""
    hc = pl.find_hc()
    ok, why = False, ""
    if not hc:
        why = "herdr (hc) isn't installed"
    else:
        try:
            run = subprocess.run([hc, "send", target["terminal"], PREFIX + text], capture_output=True, text=True,
                                 timeout=90, env=hc_env())
            ok = run.returncode == 0
            why = "" if ok else (run.stderr or run.stdout).strip()[-200:]
        except (OSError, subprocess.SubprocessError) as err:
            why = str(err)[:200]
    pl.log("voice", "sent to" if ok else "couldn't send to", target["terminal"], f"({len(text)} chars)", why)
    _set(last={"text": text, "to": target.get("name") or target["terminal"], "ok": ok, "error": why, "at": time.time()})
    return ok


def in_background(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


# -- The helper ------------------------------------------------------------------------------------------------------

def _uid(ev):
    uid = ev.get("id")
    return uid if isinstance(uid, int) and not isinstance(uid, bool) else None


def on_event(ev):
    """One line from the helper."""
    kind = ev.get("event")
    if kind == "ready":
        _fails[0] = 0
        _set(helper="running", error="")
    elif kind == "speech":
        lock_target(_uid(ev))
    elif kind == "text":
        heard(str(ev.get("text") or ""), take_target(_uid(ev)))
    elif kind == "silence":
        take_target(_uid(ev))
        publish()
    elif kind == "error":
        pl.log("voice", "helper:", ev.get("error"))
        if _uid(ev) is not None:
            take_target(_uid(ev))
        _set(error=str(ev.get("error") or "")[:300])


def _read(proc):
    """The helper's events, for as long as it is the current one: a helper that was replaced is heard no more."""
    try:
        with proc.stdout:
            for line in proc.stdout:
                if _proc[0] is not proc:
                    break
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    try:
                        on_event(ev)
                    except Exception as err:  # one bad event never ends the reader
                        pl.log("voice", "event failed:", repr(err))
    except (OSError, ValueError):
        pass


def pidfile():
    return os.path.join(home(), "helper.pid")


def _command_line(pid):
    """pid's command line, '' when it isn't running (or can't be read)."""
    if os.name == "nt":
        argv = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"]
    else:
        argv = ["ps", "-o", "command=", "-p", str(int(pid))]
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _is_our_helper(pid):
    """pid is still a voice helper for this home (not a process that got its number since)."""
    cmd = _command_line(pid)
    return os.path.basename(helper_path()) in cmd and " listen " in cmd and home() in cmd


def _kill_group(pid, proc=None):
    """End pid's process group (the helper and any whisper-cli it started): TERM, then KILL. proc, when it is ours,
    is reaped as it ends, so its group can empty."""
    if not hasattr(os, "killpg"):  # Windows: the process and its children
        try:
            subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            pass
        if proc is not None:
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                pass
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, sig)
        except OSError:
            return  # gone
        end = time.time() + 2
        while time.time() < end:
            if proc is not None:
                proc.poll()
            try:
                os.killpg(pid, 0)
            except OSError:
                return
            time.sleep(0.05)


def kill_orphan():
    """A helper an earlier daemon (or a lost start) left running: end it, so its microphone closes."""
    with _life:
        try:
            with open(pidfile()) as f:
                pid = int(f.read().split()[0])
        except (OSError, ValueError, IndexError):
            return False
        cur = _proc[0]
        if cur is not None and cur.pid == pid:
            return False
        found = _is_our_helper(pid)
        if found:
            pl.log("voice", "ending a voice helper left running, pid", pid)
            _kill_group(pid)
        try:
            os.remove(pidfile())
        except OSError:
            pass
        return found


def start_helper():
    with _life:
        if _proc[0] is not None and _proc[0].poll() is None:
            return  # one is running: never a second
        kill_orphan()
        py = _helper().venv_python(home())
        log = open(os.path.join(home(), "helper.log"), "ab")
        try:
            # Its own process group, so stopping it ends whisper-cli too.
            proc = subprocess.Popen([py, "-I", helper_path(), "listen", "--home", home()], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1, cwd=home(),
                                    start_new_session=os.name != "nt")
        finally:
            log.close()
        _proc[0] = proc
        try:
            with open(pidfile(), "w") as f:
                f.write(str(proc.pid))
        except OSError as err:
            pl.log("voice", "couldn't write helper.pid:", err)
        pl.log("voice", "helper started, pid", proc.pid)
        _set(helper="starting")
        threading.Thread(target=_read, args=(proc,), name="voice-helper", daemon=True).start()


def stop_helper():
    with _life:
        proc, _proc[0] = _proc[0], None
        if proc is None:
            kill_orphan()
            return
        try:
            proc.stdin.close()  # the helper ends when its stdin closes
        except OSError:
            pass
        try:
            proc.wait(3)
        except subprocess.TimeoutExpired:
            pass
        if os.name != "nt" or proc.poll() is None:
            _kill_group(proc.pid, proc)  # it didn't end, or left a whisper-cli behind
        try:
            proc.wait(3)
        except subprocess.TimeoutExpired:
            pl.log("voice", "the helper hasn't ended yet, pid", proc.pid)
        try:
            os.remove(pidfile())
        except OSError:
            pass
        with _lock:
            _locked.clear()
        pl.log("voice", "helper stopped")
        _set(helper="off", hearing=False)


def tick():
    """Start, restart (with a growing wait) or stop the helper to match the settings. One caller at a time: the
    supervisor, a settings change and the end of an install may all call it at once."""
    with _life:
        _tick()


def _tick():
    proc = _proc[0]
    if not wanted():
        if proc is not None:
            stop_helper()
        elif os.path.exists(pidfile()):
            kill_orphan()
        elif state["helper"] not in ("off",) and not _installing[0]:
            _set(helper="off", hearing=False)
        return
    if proc is not None and proc.poll() is None:
        return
    if proc is not None:
        _proc[0] = None
        try:
            proc.stdin.close()
        except OSError:
            pass
        if os.name != "nt":
            _kill_group(proc.pid, proc)  # anything it left in its group (a whisper-cli)
        with _lock:
            _locked.clear()
        _fails[0] += 1
        wait = min(RESTART_MAX_S, 2 ** min(_fails[0], 6))
        _next_start[0] = time.time() + wait
        pl.log("voice", f"helper exited ({proc.returncode}); starting it again in {wait}s")
        _set(helper="restarting", hearing=False)
        return
    if time.time() >= _next_start[0]:
        try:
            start_helper()
        except OSError as err:
            _fails[0] += 1
            _next_start[0] = time.time() + min(RESTART_MAX_S, 2 ** min(_fails[0], 6))
            _set(helper="error", error=f"couldn't start the voice helper: {err}"[:300])


def supervise():
    while True:
        try:
            tick()
        except Exception as err:  # the supervisor never dies
            pl.log("voice", "supervisor:", repr(err))
        time.sleep(1)


def start():
    """At daemon start: one supervisor thread, and voice.json as it is now."""
    if _started[0]:
        return
    _started[0] = True
    os.makedirs(home(), exist_ok=True)
    try:
        kill_orphan()  # one an earlier daemon left listening
    except Exception as err:
        pl.log("voice", "couldn't check for a helper left running:", repr(err))
    publish()
    threading.Thread(target=supervise, name="voice", daemon=True).start()


def applied():
    """The settings changed (web UI): act on them now rather than at the next tick."""
    try:
        tick()
    except Exception as err:
        pl.log("voice", "apply failed:", repr(err))
    publish()


def install():
    """Make the helper's venv and fetch its models, in the background. (code, body) for the route."""
    with _lock:
        if _installing[0]:
            return 200, {"ok": True, "installing": True}
        _installing[0] = True
    os.makedirs(home(), exist_ok=True)
    _set(helper="installing", install="starting", error="")

    def run():
        try:
            proc = subprocess.Popen([sys.executable, "-I", helper_path(), "install", "--home", home()],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=home())
            err = ""
            for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("event") == "install":
                    _set(install=str(ev.get("step") or ""))
                elif ev.get("event") == "error":
                    err = str(ev.get("error") or "")
            proc.wait()
            ok = proc.returncode == 0 and is_installed()
            pl.log("voice", "helper installed" if ok else f"helper install failed: {err}")
            _set(helper="off", install="done" if ok else "", error="" if ok else (err or "the install failed")[:300])
        except (OSError, subprocess.SubprocessError) as e:
            _set(helper="off", install="", error=f"the install failed: {e}"[:300])
        finally:
            _installing[0] = False
            applied()

    threading.Thread(target=run, name="voice-install", daemon=True).start()
    return 200, {"ok": True, "installing": True}


def route(rest, method, body, browser):
    """/api/voice routes: (code, body). Installing fetches code and models, so only your browser starts it."""
    if rest == [] and method == "GET":
        return 200, snapshot()
    if rest == ["cancel"] and method == "POST":
        return 200, {"ok": True, "cancelled": cancel(str(body.get("how") or "esc")[:20])}
    if rest == ["pause"] and method == "POST":
        paused = bool(body.get("paused", True))
        with pl.lock:
            pl.config["voice_paused"] = paused
            pl.save_config()
        applied()
        return 200, snapshot()
    if rest == ["install"] and method == "POST":
        if not browser:
            return 403, {"error": "the voice helper is installed only from the web UI, in your browser"}
        return install()
    return 404, {"error": "not found"}
