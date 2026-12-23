"""Schedules: a prompt the daemon sends a folder's agent at a time or on a cron.

Moved out of peerlinkd.py unchanged. Daemon state and helpers are reached as pl.<name> (pl is the peerlinkd module),
so a test that patches peerlinkd still reaches this code; peerlinkd imports every name defined here back.
"""

import os
import re
import time

from cronlib import cron_next
import peerlinkd as pl


# Schedules: a prompt the daemon sends a folder's agent at a time or on a cron, whether or not a terminal is open.
# When none is running there it starts one, as an approved spawn does; a schedule an agent asks for that may do
# that waits for your approval first. Times are this machine's local time.
# parse_cron and cron_next are in cronlib.py, beside this file.


def parse_at(text, now):
    """A one-off time: 'in 30m', 'in 2h', 'in 1d', or a local date and time like 2026-10-25 09:00."""
    import datetime as dt
    t = str(text or "").strip().lower()
    m = re.fullmatch(r"(?:in\s+)?(\d+)\s*(m|min|mins|minutes?|h|hrs?|hours?|d|days?)", t)
    if m:
        return now + int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)[0]]
    try:
        when = dt.datetime.fromisoformat(t.replace(" ", "T") if re.match(r"\d{4}-\d\d-\d\d \d", t) else t)
    except ValueError:
        raise ValueError(f"can't read {text!r}: give 'in 30m', 'in 2h', 'in 1d' or a local date and time like 2026-10-25 09:00")
    return when.timestamp()


def when_text(c):
    import datetime as dt
    if c.get("cron"):
        return f"cron {c['cron']}"
    try:
        at = dt.datetime.fromtimestamp(c.get("at") or 0)
    except (ValueError, OverflowError, OSError):  # one saved with a time no calendar holds must not blank every page that lists it
        return "once, at a time that can't be read"
    return f"once, {at:%a %b} {at.day} {at:%H:%M}"  # not %-d: Windows has no such format


def load_schedules():
    try:
        for x in pl.read_json(pl.SCHEDULES_PATH, []) or []:
            pl.schedules[x["id"]] = x
    except (KeyError, TypeError):
        pass


def save_schedules():
    pl.write_json(pl.SCHEDULES_PATH, list(pl.schedules.values()), indent=1)


def schedule_told(c, text):
    """Tell the agent that made a schedule what happened to it. Called with the lock held."""
    if c["requester"].get("cwd"):
        pl.task_message(None, c["requester"]["cwd"], text)


def schedule_target(body, by=None):
    """(folder, agent name) a schedule goes to, from `agent` (a running agent's name, or a folder: the web UI's one
    field takes either) or `folder`; an agent's own schedule is its own. Raises ValueError saying what's wrong."""
    name = str(body.get("agent") or "").strip().lstrip("@")
    target = pl.agent_named(name) if name else None
    folder = body.get("folder")
    if name and target is None:
        if folder or not os.path.isdir(os.path.expanduser(name)):
            raise ValueError(f"{name} isn't a folder on this machine" if "/" in name else f"no running agent is called {name}; give its folder instead")
        folder, name = name, ""
    if not name and not folder and by:
        target = by
    folder = os.path.abspath(os.path.expanduser(str(target.get("cwd") if target else folder or "")))
    if not os.path.isdir(folder):
        raise ValueError(f"{folder} isn't a folder on this machine")
    return folder, pl.display_name(target) if target else ""


def schedule_when(body, now):
    """(cron, at, next run) from `cron` (a repeat) or `at` (once). Raises ValueError saying what's wrong."""
    cron, at = str(body.get("cron") or "").strip(), body.get("at")
    if bool(cron) == bool(at):
        raise ValueError("give either cron (a repeat, like 0 9 * * 1-5) or at (once, like 'in 2h' or 2026-10-25 09:00)")
    next_run = cron_next(cron, now) if cron else parse_at(at, now)
    if not cron and next_run <= now:
        raise ValueError("that time has passed")
    if not cron and next_run > now + 5 * 366 * 86400:
        raise ValueError("that time is more than five years off")
    return cron, None if cron else next_run, next_run


def start_note(c):
    """What approving a schedule that may start an agent means, said plainly: most often the agent is already
    running and just gets the prompt."""
    who = c.get("agent") or pl.folder_name(c["folder"])
    with pl.lock:
        running = any(pl.is_live(r) and pl.display_name(r).lower() == who.lower() for r in pl.sessions.values()) or bool(pl.successor(c["folder"]))
    return f"it goes to {who}, and starts a new agent only if {who} isn't running ({'it is now' if running else 'it isn’t now'})"


PLAYBOOK_MAX = 16000


def playbook_path(raw, base):
    """A schedule's playbook file as an absolute path, from what was given (~ and paths relative to `base` work);
    '' when none was."""
    raw = str(raw or "").strip()
    if not raw:
        return ""
    path = os.path.expanduser(raw)
    if not os.path.isabs(path):
        if not base:
            raise ValueError(f"prompt_file {raw}: give the whole path")
        path = os.path.join(base, path)
    path = os.path.normpath(path)
    if not os.path.isfile(path):
        raise ValueError(f"prompt_file {raw}: no such file")
    return path


def read_playbook(path):
    """The playbook as it reads now, and why not ('') when it can't be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read(PLAYBOOK_MAX + 1)
    except OSError as err:
        return "", err.strerror or str(err)
    if len(text) > PLAYBOOK_MAX:
        text = text[:PLAYBOOK_MAX] + f"\n\n(cut at {PLAYBOOK_MAX} characters: read the rest in the file)"
    return text.strip(), ""


def schedule_shown(c):
    """A schedule's prompt as your approval post shows it, naming the playbook it reads."""
    pf = c.get("prompt_file")
    return c["prompt"][:600] + (f"\nIt reads the playbook `{pl.tilde_path(pf)}` fresh at each run." if pf else "")


def create_schedule(body, by=None):
    """A schedule from an agent (`by`) or from you (None). An agent's that may start one waits for your approval.
    It goes to an agent: that one wherever it runs, else a new one started in the folder it was last in."""
    now = time.time()
    if by:
        with pl.lock:
            if pl.worker_spawn(by):
                return 403, {"error": "a worker doesn't schedule: ask your lead, who hired you"}
    prompt = str(body.get("prompt") or "").strip()
    start = body.get("start") is not False
    try:
        folder, name = schedule_target(body, by)
        # A playbook is read at each run, so rules edited in it reach the next run, as CLAUDE.md's do.
        prompt_file = playbook_path(body.get("prompt_file"), (by or {}).get("cwd") or folder)
        if prompt_file and not prompt:
            prompt = f"Follow the playbook {pl.tilde_path(prompt_file)}."
        if not prompt:
            raise ValueError("prompt or prompt_file is required: what the agent should do when it runs")
        cron, at, next_run = schedule_when(body, now)
    except ValueError as err:
        return 400, {"error": str(err)}
    with pl.lock:
        n = max([int(i[1:]) for i in pl.schedules] or [0]) + 1
        c = {"id": f"c{n}", "folder": folder, "agent": name, "agent_id": schedule_agent_id(name), "prompt": prompt[:8000], "prompt_file": prompt_file, "cron": cron, "at": at,
             "start": start, "next_run": next_run, "last_run": None, "runs": 0, "note": "",
             "requester": {"id": by["id"], "agent": by.get("agent") or "", "name": pl.display_name(by), "cwd": by.get("cwd", "")} if by else {"name": pl.USER_NAME, "cwd": ""},
             "status": "pending" if by and start and not pl.auto_approved(by) else "active", "created": now, "updated": now}
        pl.schedules[c["id"]] = c
        save_schedules()
        channel = pl.approval_channel(by) if by else ""
    pl.log("schedule", c["id"], c["status"], c["agent"] or pl.tilde_path(folder), when_text(c))
    if by and start and c["status"] == "active" and channel and pl.chat_ready(channel):
        pl.post_async([(channel, f"**{c['requester']['name']}** scheduled {c['agent'] or pl.folder_name(folder)}, {when_text(c)}", None)])
    if c["status"] == "pending" and channel and pl.chat_ready(channel):
        try:
            sent = pl.chat_post(channel,
                             f"**{c['requester']['name']}** asks to schedule `{pl.tilde_path(folder)}` ({when_text(c)}): {start_note(c)}.\n{schedule_shown(c)}",
                             None, pl.choices(["Approve", "Deny"], f"pc:{c['id']}"))
            with pl.lock:
                c["discord_out"] = {"channel_id": channel, "message_id": sent}
                save_schedules()
        except pl.ChatError as err:
            pl.log("discord", "schedule post failed:", err)
    note = pl.terminal_approval_note(c["id"], channel).strip() if c["status"] == "pending" else ""
    return 200, {"schedule": {**c, "when_text": when_text(c)}, **({"note": note} if note else {})}


def decide_schedule(cid, approve, via):
    with pl.lock:
        c = pl.schedules.get(cid)
        if c is None:
            return 404, {"error": f"no schedule {cid}"}
        if c["status"] != "pending":
            return 409, {"error": f"{cid} is already {c['status']}"}
        c["status"], c["updated"] = ("active" if approve else "denied"), time.time()
        if approve and c["cron"]:
            c["next_run"] = cron_next(c["cron"], time.time())  # from now, not from when it was asked for
        schedule_told(c, f"Your user {'approved' if approve else 'denied'} schedule {cid} ({when_text(c)}).")
        save_schedules()
    pl.close_buttons(c)
    pl.log("schedule", cid, c["status"], "via", via)
    return 200, {"schedule": dict(c)}


def within(folder, parent):
    """Whether `folder` is `parent` or inside it."""
    folder, parent = os.path.normpath(folder or ""), os.path.normpath(parent or "")
    return bool(folder and parent) and (folder == parent or folder.startswith(parent.rstrip(os.sep) + os.sep))


def cancel_schedule(cid, by=None):
    """You cancel any schedule; an agent, one it made, or one for its folder or a folder inside it: a lead above a
    folder no agent runs in any more can still stop what's scheduled there."""
    with pl.lock:
        c = pl.schedules.get(cid)
        if c is None:
            return 404, {"error": f"no schedule {cid}"}
        if (by and not pl.schedule_mine(by, c) and by.get("cwd") != c["requester"].get("cwd")
                and not within(c["folder"], by.get("cwd"))):
            return 403, {"error": f"{cid} isn't yours, and {pl.tilde_path(c['folder'])} isn't your folder or inside it"}
        if c["status"] in ("cancelled", "done", "denied", "expired"):
            return 409, {"error": f"{cid} is already {c['status']}"}
        c["status"], c["updated"], c["next_run"] = "cancelled", time.time(), None
        if by is None:
            schedule_told(c, f"Your user cancelled schedule {cid} ({when_text(c)}).")
        save_schedules()
    pl.close_buttons(c)
    pl.log("schedule", cid, "cancelled", "by", pl.display_name(by) if by else "you")
    return 200, {"schedule": dict(c)}


def edit_schedule(cid, body):
    """You change a schedule: who gets it, when, what it says, whether it starts an agent. Only what's given changes;
    its state doesn't, so a pending one still waits for approval and an ended one for Enable again."""
    now = time.time()
    with pl.lock:
        c = pl.schedules.get(cid)
        if c is None:
            return 404, {"error": f"no schedule {cid}"}
        try:
            if "agent" in body and str(body["agent"]).strip().lstrip("@").lower() == (c.get("agent") or "").lower():
                own = schedule_agent(c)  # unchanged, whether or not it's running now; where it runs if it is
                folder, name = (own.get("cwd") or c["folder"]) if own else c["folder"], c["agent"]
            elif "agent" in body:
                folder, name = schedule_target({"agent": body["agent"], "folder": "-"})
            else:
                folder, name = c["folder"], c.get("agent", "")
            prompt = str(body["prompt"]).strip() if "prompt" in body else c["prompt"]
            prompt_file = (playbook_path(body["prompt_file"], c["requester"].get("cwd") or folder) if "prompt_file" in body
                           else c.get("prompt_file", ""))
            if prompt_file and not prompt:
                prompt = f"Follow the playbook {pl.tilde_path(prompt_file)}."
            if not prompt:
                raise ValueError("prompt or prompt_file is required: what the agent should do when it runs")
            cron, at, next_run = schedule_when(body, now) if "cron" in body or "at" in body else (c["cron"], c.get("at"), c.get("next_run"))
        except ValueError as err:
            return 400, {"error": str(err)}
        if name.lower() != (c.get("agent") or "").lower():
            c["agent_id"] = schedule_agent_id(name)
        c.update({"folder": folder, "agent": name, "prompt": prompt[:8000], "prompt_file": prompt_file, "cron": cron, "at": at,
                  "start": body["start"] is not False if "start" in body else c["start"], "updated": now})
        if c["status"] in ("active", "pending"):
            c["next_run"] = next_run
        schedule_told(c, f"Your user changed schedule {cid}: now {when_text(c)}, for {c['agent'] or pl.tilde_path(folder)}.")
        save_schedules()
    pl.log("schedule", cid, "edited:", c["agent"] or pl.tilde_path(folder), when_text(c))
    return 200, {"schedule": sched_view(c)}


def enable_schedule(cid):
    """You turn a cancelled, denied or expired schedule back on; it runs at its next time, needing no approval."""
    now = time.time()
    with pl.lock:
        c = pl.schedules.get(cid)
        if c is None:
            return 404, {"error": f"no schedule {cid}"}
        if c["status"] not in ("cancelled", "denied", "expired"):
            return 409, {"error": f"{cid} is {c['status']}"}
        next_run = cron_next(c["cron"], now) if c["cron"] else c.get("at")
        if not next_run or next_run <= now:
            return 409, {"error": f"{cid} was for {when_text(c)}, which has passed: add a new one"}
        c["status"], c["updated"], c["next_run"] = "active", now, next_run
        schedule_told(c, f"Your user turned schedule {cid} ({when_text(c)}) back on.")
        save_schedules()
    pl.log("schedule", cid, "enabled again")
    return 200, {"schedule": dict(c)}


starting = {}  # (folder, agent name) -> when the daemon last started it for a schedule
name_claims = {}  # lowercase name -> name: agents without a file being started for a schedule, which say so as they register


def schedule_agent(c):
    """The agent a schedule is for, wherever it runs and whatever it's called now; None when it isn't running. A
    schedule knows its agent by id: one renamed since (boss -> hq) is still the one it runs for, and a new agent
    that took the old name isn't. One from before schedules kept ids goes by name, then by the name an agent
    registered under or had before a rename, when only one running agent had it."""
    if not c.get("agent"):
        return None
    if pl.named_agent(c["agent"]):
        return pl.live_named(c["agent"])
    aid = c.get("agent_id")
    if aid and aid in pl.agents:
        # Its id isn't running: a fresh session started under its name (a stuck agent started again) is the one it's
        # for, when exactly one agent of that name is running, wherever it runs.
        return pl.agent_session(aid) or pl.same_name_agent(c["agent"])
    own = pl.agent_named(c["agent"])
    if own:
        return own
    want = c["agent"].lstrip("@").lower()
    had = [r for r in pl.live_agents()
           if want in {str(r.get("name") or "").lower(), str((pl.agents.get(r.get("agent")) or {}).get("reg") or "").lower()}]
    return had[0] if len(had) == 1 else None


def schedule_agent_id(name):
    """The id of the agent a schedule made for `name` runs for: the running one by that name, else the one last
    known by it; '' when there's none yet (it takes the id of the agent started for it). Called with the lock held."""
    want = str(name or "").lstrip("@").lower()
    if not want or pl.named_agent(want):
        return ""  # a named agent's schedule goes by its name
    rec = pl.agent_named(want)
    if rec and rec.get("agent") in pl.agents:
        return rec["agent"]
    known = [a for a in pl.agents.values() if a.get("name", "").lower() == want]
    return max(known, key=lambda a: a.get("seen", 0))["id"] if known else ""


def keep_agent(c, rec):
    """A schedule follows the agent it ran for: its id, and its name now (a rename since). Called with the lock held."""
    aid = (rec or {}).get("agent") or ""
    if rec and rec.get("declared"):
        c["agent"] = rec["declared"]
        c.pop("agent_id", None)
    elif aid in pl.agents:
        c["agent_id"] = aid  # also a fresh session that took the schedule over: the next run finds it by id
    if rec and c.get("agent") and pl.display_name(rec).lower() != c["agent"].lower():
        pl.log("schedule", c["id"], "follows", c["agent"], "renamed", pl.display_name(rec))
        c["agent"] = pl.display_name(rec)


def open_in_terminal(c):
    """Whether the agent a schedule is for still has Claude open in its herdr terminal though its session stopped
    reporting (asleep, a poller that died, a session not yet dropped): then a start would be a second copy of it."""
    with pl.lock:
        a = dict(pl.agents.get(c.get("agent_id") or "") or {})
    term = a.get("terminal") or ""
    addr, pid = pl.hc_address(term), pl.key_pid(term)
    if not term.startswith("hc:") or not addr or not pid:
        return ""
    info = pl.hc_terminal(addr)
    if info.get("state") != "live" or int(info.get("pid") or 0) != pid:
        return ""  # gone, or hc gave its address to another terminal
    return addr if runs_claude(info.get("foreground") or {}) else ""


def runs_claude(fg):
    """Whether a terminal's foreground process is Claude Code: its `claude` binary (on PATH, a native install's
    versions/<n>, or the SDK's bundled copy), or node/bun running its entrypoint. Another Node program isn't."""
    argv = [str(a) for a in (fg.get("argv") or [])] or [""]
    def is_claude(path):
        path = path.replace("\\", "/")
        base = os.path.basename(path).lower()
        return base in ("claude", "claude.exe") or bool(re.search(r"/claude/versions/[^/]+$|@anthropic-ai/claude-code/", path))
    if is_claude(argv[0]) or str(fg.get("name") or "").lower() in ("claude", "claude.exe"):
        return True
    runner = os.path.basename(argv[0].replace("\\", "/")).lower()
    script = next((a for a in argv[1:] if not a.startswith("-")), "")
    return bool(re.match(r"(node|bun|deno)(\.exe)?$", runner)) and is_claude(script)


def follow_agent(rec):
    """A schedule for this agent starts it, when it isn't running, in the folder it's in now, not the one it was in
    when the schedule was made. Called with the lock held."""
    name, cwd = pl.display_name(rec).lower(), rec.get("cwd") or ""
    def mine(c):
        aid = c.get("agent_id")
        return aid == rec.get("agent") if aid in pl.agents else (c.get("agent") or "").lower() == name
    moved = [c for c in pl.schedules.values() if cwd and c.get("agent") and not pl.named_agent(c["agent"]) and mine(c) and c["folder"] != cwd]
    for c in moved:
        pl.log("schedule", c["id"], "follows", c["agent"], "to", pl.tilde_path(cwd))
        c["folder"] = cwd
    if moved:
        save_schedules()


def sched_view(c):
    """A schedule as the web UI shows it, with who'd get it if it ran now."""
    with pl.lock:
        now = schedule_agent(c) or (None if c.get("agent") else pl.successor(c["folder"]))
    return {**c, "when_text": when_text(c), "goes_to": pl.display_name(now) if now else "", "running": bool(schedule_agent(c))}


def fire_schedule(c, now):
    """Send the prompt to the folder's agent, or hold it for one; the next run is set. Returns c when an agent
    has to be started for it. Called with the lock held."""
    # The run is spent, and saved, before anything is sent: a crash or a failed write from here on can lose this run
    # but never send it twice. Its next run counts from now, so a backlog of missed slots (the daemon asleep, the
    # machine shut) is one run, not one per slot.
    slot = c.get("next_run") or now
    c["last_run"], c["runs"], c["updated"] = now, c.get("runs", 0) + 1, now
    try:
        c["next_run"] = cron_next(c["cron"], now) if c["cron"] else None
    except ValueError:
        c["next_run"] = None
    if not c["cron"]:
        c["status"] = "done"
    save_schedules()
    # Which run this is, by the clock: an agent reads its turns with no times on them, so runs half an hour apart with
    # nothing between them look back to back.
    due = time.localtime(slot)
    due = time.strftime("%H:%M" if due[:3] == time.localtime(now)[:3] else "%Y-%m-%d %H:%M", due)
    text = f"Scheduled ({when_text(c)}, the {due} run; cancel with the schedule tool, id {c['id']}): {c['prompt']}"
    if c.get("prompt_file"):
        book, err = read_playbook(c["prompt_file"])
        text += (f"\n\nThe playbook {pl.tilde_path(c['prompt_file'])}, as it reads now:\n\n{book}" if book
                 else f"\n\nIts playbook {pl.tilde_path(c['prompt_file'])} couldn't be read ({err or 'it is empty'}): tell whoever keeps it.")
        # Said once: the same failure on every run is noise until it changes.
        if (err or not book) and c.get("book_err") != (err or "empty"):
            schedule_told(c, f"Schedule {c['id']} ran, but its playbook {pl.tilde_path(c['prompt_file'])} couldn't be read ({err or 'it is empty'}).")
        c["book_err"] = (err or "empty") if not book else ""
    msg = {"id": f"m{pl.next_msg[0]}", "ts": now, "from": "peerlink", "from_name": f"schedule {c['id']}", "from_host": pl.HOSTNAME,
           "from_cwd": "", "to_cwd": c["folder"], "from_space": "", "to_space": "",
           "text": text, "expects_reply": False, "reply_to": None, "hops": 0, "status": "queued", "v": 2, "schedule": c["id"]}
    pl.next_msg[0] += 1
    own = schedule_agent(c)
    if c.get("agent"):
        # No folder on it: a gone session's messages go to its folder's other agents, and this one is for this agent only.
        msg["to_cwd"] = ""
    if own:
        if own.get("agent") == c.get("agent_id") or not c.get("agent_id"):
            c["folder"] = own.get("cwd") or c["folder"]  # where to start it next time it isn't running
        keep_agent(c, own)
        msg["to"], msg["to_name"] = own["id"], pl.display_name(own)
        pl.deliver(own, msg)
        pl.record(msg)
    elif c.get("agent"):
        # Not running: it waits for that agent (an hour, as any queued message), never another in its folder, under
        # the name it goes by now.
        if pl.named_agent(c["agent"]):
            c.pop("agent_id", None)
        elif (pl.agents.get(c.get("agent_id") or "") or {}).get("name"):
            c["agent"] = pl.agents[c["agent_id"]]["name"]
        msg["to"], msg["to_name"] = f"agent:{c['agent'].lower()}", c["agent"]
        if c.get("agent_id"):
            msg["agent_id"] = c["agent_id"]
        pl.deliver(None, msg)
        pl.record(msg)
    agent = own or (None if c.get("agent") else pl.queue_for_folder(c["folder"], msg))
    c["note"] = f"sent to {pl.display_name(agent)}" if agent else f"{c['agent']} wasn't running" if c.get("agent") else "no agent was running there"
    save_schedules()
    pl.log("schedule", c["id"], "ran:", c["note"])
    # One start per agent at a time: a second run while it's still starting waits for it.
    if agent or not c["start"]:
        return None
    fresh = asked_for(c) if c.get("agent") else None
    if fresh:
        c["note"] = f"{c['agent']} wasn't running, and {pl.display_name(fresh)} was started to replace it: the prompt waits for either"
        save_schedules()
        pl.log("schedule", c["id"], c["note"])
        return None
    if not start_due(c, now):
        return None
    if c.get("agent"):
        name_claims[c["agent"].lower()] = c["agent"]
    return c


def asked_for(c):
    """The live session in a schedule's folder that was started to take over from its agent, not ended yet as far as
    anyone can tell (registry.note_ask): starting the agent would be one more copy of it. Called with the lock held."""
    for r in pl.sessions.values():
        asked = pl.is_live(r) and pl.asking(r)
        if not asked or not pl.same_folder(r.get("cwd") or "", c["folder"]):
            continue
        if asked["of"] != c.get("agent_id") and asked["name"].lower() != (c.get("agent") or "").lower():
            continue
        # One in another space never takes over: with the agent ended, nothing but a start brings it back.
        if not pl.has_ended(asked["of"]) or (pl.agents.get(asked["of"]) or {}).get("space") == pl.space_of(r)[0]:
            return r
    return None


def start_due(c, now):
    """Whether a schedule's agent may be started now, noting that it is. Called with the lock held."""
    key = (c["folder"], (c.get("agent") or "").lower())
    if now - starting.get(key, 0) < 120:
        return False
    starting[key] = now
    return True


def held_schedule_runs(sid, old, now):
    """A schedule's prompt held an hour for its agent, which never came back (open in a terminal but asleep, say):
    it's held one more hour while the agent is started again, and if it still can't be given, the schedule's owner
    is told the run was lost instead of it going quietly. Returns (messages kept, schedules to start). Called with
    the lock held."""
    kept, starts = [], []
    for m in old:
        cid = m.get("schedule") or (re.fullmatch(r"schedule (c\d+)", str(m.get("from_name") or "")) or [None, None])[1]
        c = pl.schedules.get(cid) if m.get("from") == "peerlink" and cid else None
        if not c:
            continue
        who = c.get("agent") or pl.tilde_path(c["folder"])
        if pl.usage_limit and m.get("retried"):
            m["ts"] = now  # nothing can take it until the limit lifts: its last hour starts then
            kept.append(m)
            continue
        if not m.get("retried") and c["status"] in ("active", "done") and c["start"] and sid.startswith("agent:") and not asked_for(c):
            kept.append(m)
            # While the account's limit holds nothing can take it, and while another start of its agent is under way
            # that one may: it waits, its retry unspent.
            if pl.usage_limit or not start_due(c, now):
                continue
            m["held_since"], m["ts"], m["retried"] = m["ts"], now, True
            c["note"] = f"{who} didn't take its prompt within an hour: starting it again"
            pl.log("schedule", c["id"], c["note"], m["id"])
            if c.get("agent"):
                name_claims[c["agent"].lower()] = c["agent"]
            starts.append(c)
        else:
            c["note"] = f"a run's prompt ({m['id']}) expired: {who} never took it"
            pl.log("schedule", c["id"], c["note"])
            schedule_told(c, f"Schedule {c['id']} ran at {time.strftime('%H:%M', time.localtime(m.get('held_since') or m['ts']))}, "
                             f"but its prompt never reached {who}{' after a second start' if m.get('retried') else ''}, "
                             f"so that run was lost. Check that {who} is running.")
        save_schedules()
    return kept, starts


def start_for_schedule(c):
    hc = open_in_terminal(c)
    if hc:
        with pl.lock:
            name_claims.pop((c.get("agent") or "").lower(), None)
            c["note"] = f"{c['agent']} is still open in the herdr app (hc attach {hc}): the prompt waits for it"
            save_schedules()
        pl.log("schedule", c["id"], c["note"])
        return
    own = pl.named_agent(c.get("agent"))
    how, err = pl.launch({"dir": (own or {}).get("cwd") or c["folder"], "id": c["id"], **({k: own[k] for k in ("model", "effort")} if own else {}),
                       "declares": own["name"] if own else c.get("agent") or ""})
    with pl.lock:
        who = c.get("agent") or "an agent"
        c["note"] = f"couldn't start {who}: {err}" if err else f"{who} is {how}" if how.startswith("still") else f"started {who} {how}"
        if err:
            name_claims.pop((c.get("agent") or "").lower(), None)
            # Said once: the same failure on every run is noise until it changes or a start goes through.
            if err != c.get("start_err"):
                schedule_told(c, f"Schedule {c['id']} ran, but no agent was running in {pl.tilde_path(c['folder'])} and one couldn't start: {err}. The prompt waits there for an hour.")
        c["start_err"] = err
        save_schedules()
    pl.log("schedule", c["id"], c["note"])
