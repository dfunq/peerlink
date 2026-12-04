"""The daemon's side of herdr: asking hc about its terminals, following the adapter's spaces and agents (herdr_first),
and naming a hire's tab in the herdr app. herdr_adapter.py is the adapter itself and imports nothing of the daemon.

Moved out of peerlinkd.py unchanged. Daemon state and helpers are reached as pl.<name> (pl is the peerlinkd module),
so a test that patches peerlinkd still reaches this code; peerlinkd imports every name defined here back.
"""

import json
import os
import re
import shutil
import subprocess
import threading
import time

import herdr_adapter

import peerlinkd as pl


def hc_terminal(address):
    """What hc says about one of its terminals, {} when it's gone or hc can't say."""
    hc = pl.find_hc()
    if not hc or not address:
        return {}
    try:
        r = subprocess.run([hc, "get", address, "--json"], timeout=10, capture_output=True, text=True)
        return json.loads(r.stdout) if r.returncode == 0 else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def hc_pid(address):
    """The process an hc terminal runs, 0 when it's gone."""
    t = hc_terminal(address)
    if t.get("state") != "live":
        return 0
    return int((t.get("foreground") or {}).get("pid") or t.get("pid") or 0)


def hc_app_space(hc, cwd, pid=0):
    """The herdr app space (its herdr.space label) of the terminal an agent runs in, found by its folder and, when
    known, its process; '' when it isn't in one or hc can't say."""
    try:
        r = subprocess.run([hc, "ls", "--json"], timeout=10, capture_output=True, text=True)
        terms = json.loads(r.stdout).get("terminals") or [] if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return ""
    found = ""
    for t in terms:
        if t.get("cwd") != cwd or t.get("state") != "live":
            continue
        info = hc_terminal(t.get("address", ""))
        space = (info.get("labels") or {}).get("herdr.space") or ""
        if space and pid and (info.get("foreground") or {}).get("pid") == pid:
            return space
        found = found or space
    return found


def note_herdr_space(change, space):
    """Record a herdr space the adapter reported. Ignored while herdr_first is off."""
    if not pl.config.get("herdr_first"):
        return
    sid = str((space or {}).get("id") or "")
    if not sid:
        return
    with pl.lock:
        if change == "removed":
            pl.herdr_spaces.pop(sid, None)
        else:
            pl.herdr_spaces[sid] = dict(space)
    pl.log("herdr", "space", change, sid, (space or {}).get("name") or "")


def note_herdr_agent(change, agent):
    """Record an agent the adapter says is present or has left. Ignored while herdr_first is off."""
    if not pl.config.get("herdr_first"):
        return
    tid = str((agent or {}).get("id") or "")
    if not tid:
        return
    with pl.lock:
        if change == "left":
            pl.herdr_agents.pop(tid, None)
        else:
            pl.herdr_agents[tid] = dict(agent)
    pl.log("herdr", "agent", change, tid, (agent or {}).get("name") or "")


def start_herdr():
    """Follow hc's event stream for spaces and agent presence, when herdr_first is on. Once."""
    if pl.herdr_started[0] or not pl.config.get("herdr_first"):
        return
    hc = pl.find_hc()
    if not hc:
        if not pl.herdr_warned[0]:
            pl.herdr_warned[0] = True
            pl.log("herdr", "herdr_first is on and hc isn't installed")
        return
    pl.herdr_started[0] = True
    adapter = herdr_adapter.HerdrAdapter(
        herdr_adapter.HcConnect([hc, "connect"]), on_space=note_herdr_space, on_agent=note_herdr_agent)

    def run():
        try:
            adapter.run()
        except Exception as err:  # the stream ending, or hc failing, must not stop the daemon
            pl.log("herdr", "adapter stopped:", repr(err))
        finally:
            pl.herdr_started[0] = False  # the next start_herdr (a config save or restart) can try again

    threading.Thread(target=run, name="herdr", daemon=True).start()


def lead_terminal(terminal_key):
    """The hc address of the terminal a lead runs in, when its terminal key ('hc:t7@123') still names a live terminal
    running that shell; '' otherwise (hc hands an ended terminal's address to the next one)."""
    addr, pid = hc_address(terminal_key), key_pid(terminal_key)
    if not addr or not pid:
        return ""
    info = hc_terminal(addr)
    return addr if info.get("state") == "live" and int(info.get("pid") or 0) == pid else ""


def name_herdr_tab(tab, name):
    """Name a hire's tab in the herdr app, once the app has taken the terminal in. Best effort: without the app
    running the tab just keeps its number."""
    app = shutil.which("herdr-app") or next((p for p in (os.path.expanduser("~/.local/bin/herdr-app"), "/opt/homebrew/bin/herdr-app",
                                                          "/usr/local/bin/herdr-app") if os.access(p, os.X_OK)), "")
    if not app:
        return
    for _ in range(15):
        time.sleep(1)
        try:
            r = subprocess.run([app, "do", "tab.rename", "--id", tab, "--name", name], timeout=10, capture_output=True, text=True)
            if r.returncode == 0:
                return
        except (OSError, subprocess.SubprocessError):
            return


def herdr_app_home():
    return os.environ.get("HERDR_APP_HOME") or os.path.expanduser("~/.config/herdr-app")


def hc_address(terminal_key):
    """The hc terminal address in a terminal key ('hc:t7@123' -> 't7'), '' for tmux, tty or none."""
    m = re.match(r"hc:([^@\s]+)", terminal_key or "")
    return m.group(1) if m else ""


def key_pid(terminal_key):
    """The pid of the terminal's top shell in a terminal key ('hc:t7@123' -> 123), 0 when it has none."""
    m = re.search(r"@(\d+)$", terminal_key or "")
    return int(m.group(1)) if m else 0
