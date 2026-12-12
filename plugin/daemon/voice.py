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
- It is sent as `hc send --if idle <terminal> "[voice] <text>"` (paste and Enter; hc holds it while you're typing a
  draft). An agent mid-turn ("working") gets it at once too, as `hc send --if working`: Claude Code queues what is
  typed mid-turn by itself and shows it as a queued message, so the turn isn't interrupted. hc refuses either send if
  the status changed between the look and the send (a dialog opened, say), and nothing is typed. hc can't guard a
  send to a done agent (--if done is asked for upstream, herdr-core#154), so for done hc ls is read again right
  before the send, and the text goes only if the agent is still done and the same program runs there; otherwise it
  is queued. That narrows the race with an agent exiting in between, but doesn't close it.
- An agent waiting on a dialog or permission prompt (blocked), or one whose status hc can't give, is never typed
  into: typed text or Enter could answer the dialog. The text waits, "queued for" it, up to an hour, and goes once
  the agent is idle, working or done.
- It waits voice_send_delay seconds first (2 by default; 0 sends at once): saying "cancel", clicking the chip or the
  line in the herdr app, or its cancel key (`peerlink voice cancel`), drops it. More speech to the same tab in that
  time joins it and restarts the wait, and so does an utterance to that tab that has started but isn't text yet.
- The helper listens to the input chosen in the web UI (the system default unless one is picked; it follows a new
  default), warns when that input sends only silence, and opens it again; voice_pause is the quiet that ends a sentence.
- voice_model is the speech model (base.en, small.en, large-v3-turbo). Choosing another in the web UI fetches it in the
  background with progress, checks its sha256, and only then switches to it: the helper keeps the old one until then.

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
CANCEL_S = 2.0  # the default wait before sending (voice_send_delay)
# Only these are typed into; anything else (busy, a status hc couldn't give: "unknown") waits. idle goes through
# `hc send --if idle`, so a turn that starts between the look and the send is refused, not typed into. hc's --if
# can't name done (a finished turn not yet looked at), so done is sent plainly, after hc ls is read once more
# (_still_done): that narrows the race with an agent exiting in between, pending herdr-core#154 (send --if done).
FREE = ("idle", "done", "working")  # typed at once; a working agent's Claude Code queues it itself
GUARD = {"idle": "idle", "working": "working"}  # hc send --if <this>; hc's --if can't name done
QUEUE_POLL_S = 1.0
QUEUE_MAX_S = 3600.0  # a text that waited this long (a dialog open, or no status) is dropped, and says so
REFUSED = "refused"  # send()'s answer when hc's --if idle found the agent no longer idle: nothing was typed
AGENT_PROGRAMS = ("claude-code", "claude", "cursor", "cursor-agent")  # hc's `agent` for a terminal that takes text
NO_AGENT = "no agent here"
CANCEL_WORDS = ("cancel", "cancel that", "cancel it", "cancel this", "never mind", "nevermind", "scratch that")
RESTART_MAX_S = 60
MAX_LOCKED = 16  # utterances whose text hasn't come yet; more than this and the oldest are forgotten

state = {"helper": "off", "hearing": False, "target": None, "pending": None, "last": None, "error": "", "install": "",
         "device": "", "warning": "", "devices": [], "default_device": "", "queued": {}, "fetch": None,
         "whisper_cli": "", "backend": "", "backend_why": ""}
_lock = threading.RLock()
_life = threading.RLock()  # the helper's start, stop and supervision: one at a time
_locked = {}  # utterance id -> the target locked at its speech event, oldest first
_proc = [None]
_installing = [False]
_fails = [0]
_next_start = [0.0]
_seq = [0]
_started = [False]
_device = [None]  # (input, pause, model) the running helper was started with; input "" is the system default
_fetching = [None]  # the model being fetched for a switch, or None
_machine = []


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
    spec = importlib.util.spec_from_file_location("peerlink_dictate", os.path.join(pl._here, "peerlink_dictate.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _mod.append(mod)
    return mod


def model_names():
    return tuple(_helper().MODELS)


def wanted_model():
    """The speech model chosen in the web UI (base.en unless another was fetched and switched to)."""
    name = str(pl.config.get("voice_model") or "")
    return name if name in _helper().MODELS else _helper().DEFAULT_MODEL


def machine():
    if not _machine:
        try:
            _machine.append(_helper().machine())
        except OSError:
            _machine.append("cpu")
    return _machine[0]


def gpu_build():
    """On an NVIDIA machine with a CUDA build pinned for it: "here" or "missing" (install again to fetch it).
    "" elsewhere."""
    h = _helper()
    if machine() != "gpu" or not h.cuda_builds():
        return ""
    return "here" if h.gpu_server(home(), deep=False)[0] else "missing"


def is_installed():
    return _helper().installed(home(), wanted_model())


def wanted_input():
    """The input the helper should listen to: its name, or "" for the system default."""
    return str(pl.config.get("voice_input") or "").strip()


def send_delay():
    """Seconds to wait before sending (0: at once)."""
    try:
        return max(0.0, min(10.0, float(pl.config.get("voice_send_delay", CANCEL_S))))
    except (TypeError, ValueError):
        return CANCEL_S


def pause_s():
    """Seconds of quiet that end a sentence."""
    try:
        return max(0.6, min(3.0, float(pl.config.get("voice_pause", 1.2))))
    except (TypeError, ValueError):
        return 1.2


def helper_args():
    return wanted_input(), pause_s(), wanted_model()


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
            "on": bool(c.get("voice")), "paused": bool(c.get("voice_paused")), "cancel_window": send_delay() > 0,
            "send_delay": send_delay(), "pause": pause_s(),
            "installed": is_installed(), "helper": state["helper"], "hearing": state["hearing"],
            "target": state["target"], "error": state["error"], "install": state["install"],
            "pending": ({"id": pend["id"], "text": pend["text"], "to": pend["target"].get("name") or pend["target"]["terminal"],
                         "terminal": pend["target"]["terminal"], "until": pend["until"]} if pend else None),
            "last": state["last"], "at": time.time(),
            "device": state["device"], "warning": state["warning"], "input": str(c.get("voice_input") or ""),
            "queued": [{"to": q["target"].get("name") or t, "terminal": t, "text": q["text"], "since": q["since"]}
                       for t, q in state["queued"].items()],
            "model": wanted_model(), "models": _helper().model_choices(home(), machine()), "machine": machine(),
            "fetch": dict(state["fetch"]) if state["fetch"] else None,
            "whisper_cli": state["whisper_cli"], "backend": state["backend"], "backend_why": state["backend_why"],
            "gpu_build": gpu_build(),
        }


_pub_seq = [0]  # the number of the newest snapshot taken
_written = [0]  # the number of the newest snapshot written
_write_lock = threading.Lock()


def publish():
    """voice.json for the herdr-app mod. A failed write is logged, never raised: the state is still served.

    Several threads publish at once (timers, deliveries, the helper's reader). Each snapshot is numbered when it's
    taken, and a write that finds a newer one already written is dropped: the file never goes back to older state."""
    with _lock:
        snap = snapshot()
        _pub_seq[0] += 1
        n = _pub_seq[0]
    with _write_lock:
        if n < _written[0]:
            return
        _written[0] = n
        try:
            pl.write_json(os.path.join(pl.HOME, "voice.json"), snap, backup=False)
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
    delay = send_delay()
    if delay <= 0:
        in_background(deliver, target, text)
        return None
    flush = None
    with _lock:
        pend = state["pending"]
        if pend and pend["target"]["terminal"] == target["terminal"]:
            pend["text"] = f"{pend['text']} {text}"
            pend["until"] = time.time() + delay
        else:
            flush = pend  # a different tab: what was waiting goes now, to its own tab
            _seq[0] += 1
            pend = state["pending"] = {"id": _seq[0], "text": text, "target": target, "until": time.time() + delay}
        pid = pend["id"]
    if flush:
        in_background(deliver, flush["target"], flush["text"])
    publish()
    _arm(pid, delay)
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
        elif speaking_to(pend["target"]["terminal"]):
            more = 0.25  # you're still talking to this tab, and that piece isn't text yet: it joins this one
        else:
            state["pending"] = None
            more = None
    if more is not None:
        _arm(pid, more)  # more speech joined it: wait out the new window
        return
    deliver(pend["target"], pend["text"])


def speaking_to(terminal):
    """An utterance to this terminal has started and its text hasn't come yet."""
    with _lock:
        return any((t or {}).get("terminal") == terminal for t in _locked.values())


def _terminal_record(terminal):
    """hc ls's record for the terminal: None when it's gone (or not live) or hc isn't there; {} when hc couldn't say."""
    hc = pl.find_hc()
    if not hc:
        return None
    try:
        out = subprocess.run([hc, "ls", "--json"], capture_output=True, text=True, timeout=10, env=hc_env()).stdout
        data = json.loads(out or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    terms = data if isinstance(data, list) else (data.get("terminals") if isinstance(data, dict) else []) or []
    rec = next((r for r in terms if isinstance(r, dict) and r.get("address") == terminal), None)
    if not rec or str(rec.get("state") or "live") != "live":
        return None
    return rec


def terminal_status(terminal):
    """hc's status for the terminal (idle, working, blocked, done ...); None when it's gone or hc isn't there;
    "unknown" when hc couldn't say (an error, bad JSON, no status), which counts as busy."""
    rec = _terminal_record(terminal)
    if rec is None:
        return None
    return str(rec.get("status") or "unknown")


def _still_done(target):
    """Read hc ls again right before a plain send to a done agent: True only if it is still done and the same agent
    program (one in AGENT_PROGRAMS) still runs there. A send to done can't be guarded by hc (its --if can't name
    done; asked for upstream, herdr-core#154), so in the time between the first look and the send the agent could
    exit and leave a shell that the text would be typed into. This second look narrows that window; it can't close it
    until hc can send --if done."""
    rec = _terminal_record(target["terminal"])
    if not rec or str(rec.get("status") or "") != "done":
        return False
    agent = str(rec.get("agent") or "")
    return agent in AGENT_PROGRAMS and agent == str(target.get("agent") or agent)


def _held(target):
    pl.log("voice", "held back from", target["terminal"], "(no longer done, or another program runs there): queued")


def _send_free(target, text, status):
    """Send to an agent whose status is in FREE: idle and working through hc's --if guard, done after _still_done.
    REFUSED when the status changed in between; nothing was typed."""
    if status == "done" and not _still_done(target):
        _held(target)
        return REFUSED
    return send(target, text, only_if=GUARD.get(status))


def deliver(target, text):
    """Send it now if the agent is idle, done or mid-turn (Claude Code queues text typed mid-turn); while it waits
    on a dialog, or hc can't say, the text waits, so it never lands in a dialog. More for a waiting tab joins it."""
    terminal = target["terminal"]
    with _lock:
        q = state["queued"].get(terminal)
        if q:
            q["text"] = f"{q['text']} {text}"
            publish()
            return None
    status = terminal_status(terminal)
    if status is None:
        return send(target, text)  # hc says why: no hc, or no such tab
    if status in FREE:
        sent = _send_free(target, text, status)
        if sent is not REFUSED:
            return sent
        status = "changed before the send"
    with _lock:
        q = state["queued"].get(terminal)
        if q:  # another piece got here first
            q["text"] = f"{q['text']} {text}"
            publish()
            return None
        state["queued"][terminal] = {"target": target, "text": text, "since": time.time()}
    pl.log("voice", "queued for", terminal, f"({status}): sent once it can be typed into")
    publish()
    _wait_and_send(terminal)
    return None


def _drop(terminal, q, why):
    pl.log("voice", "not sent:", terminal, why)
    _set(last={"text": q["text"], "to": q["target"].get("name") or terminal, "ok": False, "error": why,
               "at": time.time()})
    return False


def _wait_and_send(terminal, poll=None, max_s=None):
    """Hold a queued text until its agent can be typed into (idle, done or working), then send it. A tab that closed meanwhile gets nothing, and an
    agent still blocked after QUEUE_MAX_S gets nothing; both say so (it is never dropped without a word). A send hc
    refuses because the status changed in between goes back in the queue. The second look at a done agent is made
    with the text still queued, so a cancel during it finds the text."""
    poll = QUEUE_POLL_S if poll is None else poll
    deadline = time.monotonic() + (QUEUE_MAX_S if max_s is None else max_s)
    held = False
    while True:
        status = terminal_status(terminal)
        with _lock:
            waiting = state["queued"].get(terminal)
        if not waiting:
            publish()
            return None  # cancelled meanwhile
        if status == "done" and not _still_done(waiting["target"]):
            if not held:  # once, not at every poll
                _held(waiting["target"])
            held = True
        elif status is None or status in FREE:
            with _lock:
                q = state["queued"].pop(terminal, None) if state["queued"].get(terminal) is waiting else None
            if not q:
                publish()
                return None  # cancelled during the second look; anything queued since has its own waiter
            if status is None:
                return _drop(terminal, q, "the agent's tab closed")
            sent = send(q["target"], q["text"], only_if=GUARD.get(status))
            if sent is not REFUSED:
                return sent
            with _lock:  # the status changed between the look and the send: wait again, ahead of anything newer
                newer = state["queued"].get(terminal)
                if newer:
                    newer["text"] = f"{q['text']} {newer['text']}"
                    newer["since"] = min(newer["since"], q["since"])
                    return None  # the thread that queued it waits for both
                state["queued"][terminal] = q
            pl.log("voice", "requeued for", terminal, "(its status changed before the send)")
            publish()
        if time.monotonic() >= deadline:
            with _lock:
                q = state["queued"].pop(terminal, None)
            if not q:
                publish()
                return None
            mins = round((QUEUE_MAX_S if max_s is None else max_s) / 60)
            return _drop(terminal, q, f"the agent was still waiting on a dialog (or hc couldn't say) after {mins} min; dropped")
        time.sleep(poll)


def cancel(how="click"):
    """Drop what's waiting to be sent. True when something was."""
    with _lock:
        pend, state["pending"] = state["pending"], None
        if not pend and state["queued"]:  # nothing in the window: drop the newest text waiting for a busy agent
            terminal = max(state["queued"], key=lambda t: state["queued"][t]["since"])
            q = state["queued"].pop(terminal)
            pend = {"text": q["text"], "target": q["target"]}
    if pend:
        pl.log("voice", "cancelled", f"({how})", "for", pend["target"]["terminal"])
        _set(last={"text": pend["text"], "cancelled": True, "to": pend["target"].get("name"), "at": time.time()})
    return bool(pend)


def send(target, text, only_if=None):
    """hc send it, with the [voice] prefix. hc pastes and presses Enter, and waits while you type a draft there.
    With only_if (idle or working), hc types only if that is the agent's status at that moment; REFUSED when it
    wasn't (nothing typed)."""
    hc = pl.find_hc()
    ok, why = False, ""
    if not hc:
        why = "herdr (hc) isn't installed"
    else:
        try:
            argv = [hc, "send"] + (["--if", only_if, "--json"] if only_if else []) + [target["terminal"], PREFIX + text]
            run = subprocess.run(argv, capture_output=True, text=True, timeout=90, env=hc_env())
            ok = run.returncode == 0
            if not ok and only_if and _status_mismatch(run):
                pl.log("voice", "hc held it back from", target["terminal"], f"(no longer {only_if}): queued")
                return REFUSED
            why = "" if ok else (run.stderr or run.stdout).strip()[-200:]
        except (OSError, subprocess.SubprocessError) as err:
            why = str(err)[:200]
    pl.log("voice", "sent to" if ok else "couldn't send to", target["terminal"], f"({len(text)} chars)", why)
    _set(last={"text": text, "to": target.get("name") or target["terminal"], "ok": ok, "error": why, "at": time.time()})
    return ok


def _status_mismatch(run):
    """hc refused an --if send because the status had changed (exit 10, error kind status_mismatch)."""
    if run.returncode == 10:
        return True
    try:
        return (json.loads(run.stdout or run.stderr or "{}").get("error") or {}).get("kind") == "status_mismatch"
    except (ValueError, AttributeError):
        return False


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
        device = str(ev.get("device") or "")[:200]
        pl.log("voice", "listening on", device or "the default input")
        _set(helper="running", error="", warning="", device=device)
    elif kind == "warning":
        device = str(ev.get("device") or "")[:200]
        warning = str(ev.get("warning") or "")[:300]
        pl.log("voice", "warning:", warning)
        _set(warning=warning, device=device or state["device"])
    elif kind == "engine":
        cli = str(ev.get("whisper_cli") or "")[:500]
        backend = str(ev.get("backend") or "")[:20]
        why = str(ev.get("why") or "")[:300]
        if cli:
            pl.log("voice", "pywhispercpp didn't load: transcribing with", cli)
        if backend:
            pl.log("voice", "transcribing on", backend + (f" ({why})" if why else ""))
        _set(whisper_cli=cli, backend=backend, backend_why=why)
    elif kind == "devices":
        names = [str(n)[:200] for n in (ev.get("devices") or []) if isinstance(n, str)][:64]
        _set(devices=names, default_device=str(ev.get("default") or "")[:200])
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
        device, pause, model = helper_args()
        argv = ([py, "-I", helper_path(), "listen", "--home", home(), "--pause", f"{pause:g}", "--model", model]
                + (["--device", device] if device else []))
        log = open(os.path.join(home(), "helper.log"), "ab")
        try:
            # Its own process group, so stopping it ends whisper-cli too.
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1, cwd=home(),
                                    start_new_session=os.name != "nt")
        finally:
            log.close()
        _proc[0] = proc
        _device[0] = (device, pause, model)
        try:
            with open(pidfile(), "w") as f:
                f.write(str(proc.pid))
        except OSError as err:
            pl.log("voice", "couldn't write helper.pid:", err)
        pl.log("voice", "helper started, pid", proc.pid, "for", device or "the default input", "with", model)
        _set(helper="starting", whisper_cli="", backend="", backend_why="")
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
        _set(helper="off", hearing=False, warning="", device="")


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
        if _device[0] == helper_args():
            return
        pl.log("voice", "the input, pause or model changed to", wanted_input() or "the default input", f"{pause_s():g}s",
               wanted_model(), "- starting the helper again")
        stop_helper()
        _fails[0], _next_start[0] = 0, 0.0
        proc = None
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


INSTALL_STALL_S = 180  # this long with no word from the installer (it says it is still busy every few seconds): stuck


def helper_python(exe=None, windows=None):
    """The Python that runs the helper's installer: the daemon's own, but on Windows its python.exe rather than the
    pythonw.exe a login starts the daemon with, whose standard streams aren't a console program's."""
    exe = exe or sys.executable or "python3"
    windows = os.name == "nt" if windows is None else windows
    if windows and os.path.basename(exe).lower() == "pythonw.exe":
        console = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(console):
            return console
    return exe


def install_log():
    return os.path.join(home(), "install.log")


def install():
    """Make the helper's venv and fetch its models, in the background. (code, body) for the route. The status names
    the step from the start; an installer that goes quiet for INSTALL_STALL_S is ended, and the error names the step
    it stalled at. Everything it printed goes to dictate/install.log."""
    with _lock:
        if _installing[0]:
            return 200, {"ok": True, "installing": True}
        _installing[0] = True
    try:
        os.makedirs(home(), exist_ok=True)
        python = helper_python()
        argv = [python, "-I", "-X", "utf8", helper_path(), "install", "--home", home(), "--model", wanted_model()]
        first = f"starting the installer ({python})"
        _set(helper="installing", install=first, error="")
        pl.log("voice", "installing the helper:", " ".join(argv))
    except Exception as e:  # a later click must not find it "installing" forever
        _installing[0] = False
        with _lock:
            state.update(helper="off", install="", error=f"the install couldn't start: {e!r}"[:300])
        return 500, {"error": state["error"]}

    def run():
        step, err, tail = [first], [""], []
        heard = [time.time()]
        stalled = [""]
        proc = None
        log = None
        try:
            log = open(install_log(), "w", encoding="utf-8", errors="replace")
            log.write(" ".join(argv) + "\n")
            log.flush()
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    cwd=home(), env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"},
                                    **({} if os.name == "nt" else {"start_new_session": True}))

            def watch():  # ends an installer that has gone quiet
                while proc.poll() is None:
                    if time.time() - heard[0] > INSTALL_STALL_S:
                        stalled[0] = step[0]
                        pl.log("voice", f"the install stalled at {step[0]!r}: ending it")
                        _kill_group(proc.pid, proc)
                        return
                    time.sleep(min(1.0, INSTALL_STALL_S / 4))

            threading.Thread(target=watch, name="voice-install-watch", daemon=True).start()
            for raw in proc.stdout:
                heard[0] = time.time()
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                log.write(line + "\n")
                log.flush()
                try:
                    ev = json.loads(line)
                except ValueError:
                    ev = None
                if not isinstance(ev, dict):
                    if line.strip():
                        tail[:] = (tail + [line.strip()])[-5:]  # not an event: a traceback or a warning
                    continue
                if ev.get("event") == "install" and ev.get("step"):
                    step[0] = str(ev["step"])
                    _set(install=step[0])
                elif ev.get("event") == "error":
                    err[0] = str(ev.get("error") or "")
            proc.wait()
            ok = proc.returncode == 0 and not stalled[0] and is_installed()
            if stalled[0]:
                why = (f"the install stalled at \"{stalled[0]}\": nothing from it for {INSTALL_STALL_S}s, so it was "
                       f"ended. Try again; what it printed is in {install_log()}")
            else:
                why = err[0] or (f"the installer exited ({proc.returncode})" + (": " + " | ".join(tail[-3:]) if tail else ""))
            pl.log("voice", "helper installed" if ok else f"helper install failed: {why}")
            _set(helper="off", install="done" if ok else "", error="" if ok else why[:400])
        except Exception as e:  # anything at all: never leave the status at a step that isn't running
            pl.log("voice", "the install failed:", repr(e))
            if proc is not None and proc.poll() is None:
                _kill_group(proc.pid, proc)
            _set(helper="off", install="", error=f"the install failed at \"{step[0]}\": {e}"[:400])
        finally:
            if log is not None:
                log.close()
            _installing[0] = False
            applied()

    try:
        threading.Thread(target=run, name="voice-install", daemon=True).start()
    except Exception as e:
        _installing[0] = False
        _set(helper="off", install="", error=f"the install couldn't start: {e!r}"[:300])
        return 500, {"error": state["error"]}
    return 200, {"ok": True, "installing": True}


def _save_model(name):
    with pl.lock:
        pl.config["voice_model"] = name
        pl.save_config()


def _model_here(name):
    """name's file is here at its pinned size (its sha256 is the helper's to check)."""
    try:
        return os.path.getsize(_helper().model_path(home(), name)) == _helper().MODELS[name]["bytes"]
    except OSError:
        return False


def choose_model(name):
    """Switch the speech model (the web UI's choice). (code, body) for the route. With the helper not installed yet,
    the choice is only saved: installing fetches it. Otherwise it is fetched (or the file already here is checked) in the
    background, by the daemon's own Python, and only a model whose sha256 matches is switched to; until then the
    helper goes on with the one it has."""
    if name not in model_names():
        return 400, {"error": "voice_model is one of " + ", ".join(model_names())}
    with _lock:
        if _fetching[0]:
            if _fetching[0] == name:
                return 200, {"ok": True, "fetching": name}
            return 409, {"error": f"still fetching {_fetching[0]}: wait for it, then choose again"}
        if name == wanted_model() and is_installed():
            return 200, {"ok": True, "model": name}
        fetch = _helper().installed(home())  # not installed yet: nothing to fetch for, the install fetches the choice
        if fetch:
            _fetching[0] = name
    if not fetch:
        _save_model(name)
        pl.log("voice", "speech model set to", name, "(fetched when the helper is installed)")
        publish()
        return 200, {"ok": True, "model": name}
    os.makedirs(home(), exist_ok=True)
    total = _helper().MODELS[name]["bytes"]
    try:
        # The helper checks again; this answers the web UI at once. A file already here at its pinned size needs no
        # room: the helper checks its sha256 and fetches (checking the space then) only if it doesn't match.
        if not _model_here(name):
            _helper().check_space(home(), total, name)
    except OSError as err:
        with _lock:
            _fetching[0] = None
        pl.log("voice", "not fetching", name + ":", err)
        return 507, {"error": str(err)}
    _set(fetch={"model": name, "done": 0, "total": total}, error="")

    def run():
        err, ok = "", False
        try:
            proc = subprocess.Popen([sys.executable, "-I", helper_path(), "model", "--home", home(), "--model", name],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=home(),
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if ev.get("event") == "progress":
                    _set(fetch={"model": name, "done": int(ev.get("done") or 0), "total": int(ev.get("total") or total)})
                elif ev.get("event") == "model" and ev.get("model") == name:
                    ok = True
                elif ev.get("event") == "error":
                    err = str(ev.get("error") or "")
            proc.wait()
            ok = ok and proc.returncode == 0 and os.path.exists(_helper().model_path(home(), name))
        except (OSError, subprocess.SubprocessError) as e:
            err = str(e)
        finally:
            with _lock:
                _fetching[0] = None
        if ok:
            _save_model(name)
            pl.log("voice", "speech model switched to", name)
            _set(fetch=None, error="")
        else:
            pl.log("voice", "fetching the speech model", name, "failed:", err)
            _set(fetch=None, error=f"couldn't fetch {name}, still using {wanted_model()}: {err or 'the download failed'}"[:300])
        applied()

    threading.Thread(target=run, name="voice-model", daemon=True).start()
    return 200, {"ok": True, "fetching": name}


def devices():
    """The inputs to choose from: what the running helper listed, else a fresh list from the helper's venv (it opens
    no stream). {devices, default, input}."""
    if _proc[0] is None and is_installed():
        try:
            run = subprocess.run([_helper().venv_python(home()), "-I", helper_path(), "devices", "--home", home()],
                                 capture_output=True, text=True, timeout=30, cwd=home(),
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for line in run.stdout.splitlines():
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict) and ev.get("event") == "devices":
                    on_event(ev)
        except (OSError, subprocess.SubprocessError) as err:
            pl.log("voice", "couldn't list the inputs:", err)
    with _lock:
        return {"devices": list(state["devices"]), "default": state["default_device"],
                "input": wanted_input(), "device": state["device"]}


def route(rest, method, body, browser):
    """/api/voice routes: (code, body). Installing fetches code and models, so only your browser starts it."""
    if rest == [] and method == "GET":
        return 200, snapshot()
    if rest == ["cancel"] and method == "POST":
        return 200, {"ok": True, "cancelled": cancel(str(body.get("how") or "click")[:20])}
    if rest == ["pause"] and method == "POST":
        paused = bool(body.get("paused", True))
        with pl.lock:
            pl.config["voice_paused"] = paused
            pl.save_config()
        applied()
        return 200, snapshot()
    if rest == ["devices"] and method == "GET":
        return 200, devices()
    if rest == ["install"] and method == "POST":
        if not browser:
            return 403, {"error": "the voice helper is installed only from the web UI, in your browser"}
        return install()
    if rest == ["model"] and method == "POST":
        if not browser:
            return 403, {"error": "the speech model is chosen only from the web UI, in your browser"}
        return choose_model(str(body.get("model") or ""))
    return 404, {"error": "not found"}
