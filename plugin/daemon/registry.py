"""Registry: the sessions and agents the daemon knows and what they're called. Names and the rules for them (a name that
poses as you, a chat, another agent's id, or hides a letter), display names and resolving an address, and an agent's
identity as its sessions register: the agents file, a named agent's holder, continuing an earlier session, and which
started spawn a new session is.

Moved out of peerlinkd.py unchanged. Daemon state and helpers are reached as pl.<name> (pl is the peerlinkd module),
so a test that patches peerlinkd still reaches this code; peerlinkd imports every name defined here back.
"""

import os
import re
import threading
import time
import unicodedata

import agentfiles
import chatlink
import reboot

import peerlinkd as pl


def display_name(rec):
    """What an agent is shown and addressed as. Never something shaped like an agent's id (id_shaped), wherever the
    name came from (a folder, a herdr tab, a named agent's file, a nickname saved before such names were refused): one
    is made plainly an agent's, so no name can pass for another agent's id."""
    if rec.get("declared"):
        name = rec["declared"]
    elif rec.get("herdr_name") and pl.config.get("herdr_first"):
        name = rec["herdr_name"]  # its herdr tab's or terminal's name (herdr_wiring.name_for)
    else:
        given = pl.session_cfg(rec["id"])["nickname"] or rec.get("name")
        if not given:
            return safe_name(rec["id"])  # its own id: the one id-shaped name that is its own
        name = safe_name(given)
    return f"{name}-agent" if id_shaped(name) else name


def unique_name(name, sid):
    name = safe_name(name)
    taken = {display_name(r).lower() for r in pl.sessions.values() if r["id"] != sid and pl.is_live(r)}
    taken |= set(agentfiles.names(pl.HOME))  # a named agent's name is its own, running or not
    candidate, n = name, 2
    while candidate.lower() in taken:
        candidate, n = f"{name}-{n}", n + 1
    return candidate


def runs_where(rec):
    """Where a live session runs, for an error that has to say: its folder, and its herdr tab or terminal."""
    spot, term = rec.get("herdr") or {}, str(rec.get("terminal") or "")
    if spot.get("terminal"):
        how = f"a herdr tab (hc attach {spot['terminal']})"
    elif term.startswith("hc:"):
        how = f"a herdr terminal (hc attach {term[3:].split('@')[0]})"
    elif term:
        how = f"the terminal {term}"
    else:
        how = f"process {rec.get('pid') or '?'}"
    return f"in {pl.tilde_path(rec['cwd'])}, {how}" if rec.get("cwd") else f"in {how}"


def name_holder(name, rec=None):
    """Who else has `name`, and where, so whatever would give it to another agent (a rename, a nickname, a herdr tab's
    name, a new named agent) can refuse and say: a named agent's, the rules lead's, one given up less than a day ago
    (name_holds) or a live agent's. rec: the agent taking it, None for a new one. '' when nobody else has it. Called
    with the lock held."""
    rec = rec or {}
    low = str(name or "").strip().lower()
    if not low:
        return ""
    me = rec.get("agent") or rec.get("id") or ""
    own = pl.named_agent(low)
    if own and rec.get("declared") != low:
        live = pl.live_named(low)
        return (f"'{name}' is a named agent's name ({pl.tilde_path(own.get('definition') or agentfiles.path(pl.HOME, low))}), "
                + (f"and it is running {runs_where(live)}" if live else "running or not"))
    lead, lead_agent = str(pl.config.get("rules_lead") or "").strip().lower(), pl.config.get("rules_lead_agent") or ""
    if lead == low and not (lead_agent and rec.get("agent") == lead_agent):
        live = agent_session(lead_agent)
        return f"'{name}' is the rules lead's name, set in Settings" + (f": it is running {runs_where(live)}" if live else "")
    held = (pl.config.get("name_holds") or {}).get(low) or {}
    if held.get("until", 0) > time.time() and held.get("agent") != me:
        live = agent_session(held.get("agent")) or pl.sessions.get(held.get("agent") or "")
        live = live if live and pl.is_live(live) else None
        return (f"'{name}' was given up less than a day ago and is kept for the agent that had it"
                + (f", now {display_name(live)} {runs_where(live)}" if live else "") + f", until {time.strftime('%H:%M', time.localtime(held['until']))}")
    for r in pl.sessions.values():
        if r["id"] != rec.get("id") and pl.is_live(r) and display_name(r).lower() == low:
            return f"'{name}' is the name of a live agent {runs_where(r)}"
    return ""


def running_as(name):
    """The live session going by `name` (a named agent's, a nickname, its folder's name), or None. With the lock held."""
    low = str(name or "").strip().lower()
    live = [r for r in pl.sessions.values() if low and pl.is_live(r) and (r.get("declared") == low or display_name(r).lower() == low)]
    return max(live, key=lambda r: r["last_seen"]) if live else None


def resolve(to, spaces=None, sender=None):
    """Find a live local agent by id, name or id prefix; only one that shares one of `spaces` when given, or that
    you linked with `sender`.

    A name is what the agent is shown as (its nickname once it has one), never the folder it was named after,
    so a renamed agent's old name can't land on someone else. A match outside `spaces` is an error, not a miss."""
    to = to.strip().lower()
    if not to:
        return None, None
    with pl.lock:
        live = [r for r in pl.sessions.values() if pl.is_live(r)]
        linked = pl.links_of(sender)
        # An exact id first, an agent's (a12) or a session's, then a name, then a session id's start. An agent id
        # is never taken as the start of a session's id: "a12" for an agent that isn't running is a miss (its mail
        # waits for it), not some session whose id happens to begin with a12.
        agent_id = AGENT_ID.fullmatch(to)
        for match in (
            # An agent id is compared with agents only: no session id has its shape (reserved_id), and one that got
            # in some other way must still not receive that agent's mail.
            lambda r: str(r.get("agent") or "").lower() == to or (not agent_id and r["id"].lower() == to),
            lambda r: display_name(r).lower() == to,
            lambda r: not agent_id and r["id"].lower().startswith(to),
        ):
            found = [r for r in live if match(r)]
            hits = [r for r in found if spaces is None or pl.reach(r) & spaces or r.get("agent") in linked]
            if len(hits) == 1:
                return hits[0], None
            if len(hits) > 1:
                return None, f"'{to}' matches {len(hits)} agents; use the id"
            if found:
                return None, f"{display_name(found[0])} is in the '{pl.space_of(found[0])[0]}' space, which you can't reach"
    return None, None


def reserved_id(sid):
    """Whether `sid` is an address the daemon uses for a party that isn't a session here, so no caller may register
    under it, read its mail by key or send as it: the user by any of its names, peerlink, the bare words above, and
    any form with ":", "@" or "#" (space:*, lead:*, agent:*, folder:*, discord:*, telegram:*, tg:*, slack:*, teams:*,
    id@host, discord#channel), and an agent's id (a12, read as it looks: "A12", a Cyrillic "а12" or a full-width
    "ａ１２"), which addresses that agent whatever session it runs in. Case is ignored. A session's own id (Claude
    Code's is a UUID) has none of these."""
    word = str(sid or "").strip().lower()
    return (not word or word in pl.USER_ALIASES or word in pl.NOT_SESSION_WORDS or any(c in word for c in ":@#")
            or bool(AGENT_ID.fullmatch(name_key(word))))


def invisible(c):
    """Whether `c` draws nothing: a format character (zero-width, bidi control, soft hyphen, BOM...), a filler or a
    variation selector."""
    return (unicodedata.category(c) == "Cf" or c in pl.INVISIBLE or "\ufe00" <= c <= "\ufe0f"
            or "\U000e0100" <= c <= "\U000e01ef")


def drop_invisible(name):
    """`name` without the characters that draw nothing: what a reader sees of it."""
    return "".join(c for c in str(name or "") if not invisible(c))


def name_key(name):
    """`name` as it reads, for comparing it with names it must not pass for: compatibility forms folded (NFKC, so a
    full-width "＠" is "@"), invisible characters dropped, lookalike letters read as Latin, case and runs of spaces
    ignored."""
    n = unicodedata.normalize("NFKC", drop_invisible(name))
    return " ".join(drop_invisible(n).casefold().translate(pl.LOOKALIKES).split())


def name_poses(name):
    """Why `name` would make an agent's messages read as someone else's: your user by any of its names, your words
    from the web UI ("(web UI)") or a chat ("alex on Telegram"), an address (":", "@", "#") or a line break that
    could start a fake header. '' when it doesn't. No agent ever goes by such a name, whoever sets it. The name is
    read as it looks (name_key): invisible characters, compatibility forms and lookalike letters don't hide it."""
    n = str(name or "")
    low = name_key(n)
    # Category Cc is C0, DEL and the C1 controls (NEL, CSI...): a line break or a terminal escape, never a letter.
    if any(unicodedata.category(c) == "Cc" or c in "\u2028\u2029" for c in n):
        return "a name is one line, with no control characters"
    shown = drop_invisible(n).strip()
    if low in pl.USER_ALIASES:
        return f"'{shown}' is your user's name"
    if "(webui)" in low.replace(" ", "") or pl.CHAT_SUFFIX.search(low):
        return f"'{shown}' reads as your user's words from the web UI or a chat"
    if any(c in low for c in ":@#"):
        return "a name has no ':', '@' or '#'"
    return ""


def remote_name(body):
    """The from-name of a message another machine forwards: its agent's name, made plainly an agent's if it poses
    (safe_name), then @ and the host. Never the user, a chat or a bare name that reads as a local agent's."""
    sent = str(body.get("from_name") or "")
    name, at, host = sent.rpartition("@")
    if not at:
        name, host = sent, ""
    host = re.sub(r"[^A-Za-z0-9_.-]", "", str(host or body.get("from_host") or ""))[:64] or "remote"
    return f"{safe_name(name.strip()) if name.strip() else 'agent'}@{host}"


AGENT_ID = re.compile(r"a[0-9]+")


def id_shaped(name):
    """Whether `name`, read as it looks (name_key, so "A12", a Cyrillic "а12" or a full-width "ａ１２" count), has the
    shape of an id: an agent's (a12) or a session's (hex and dashes, eight hex digits or more)."""
    low = name_key(name)
    return bool(AGENT_ID.fullmatch(low) or (re.fullmatch(r"[0-9a-f-]+", low) and len(low.replace("-", "")) >= 8))


def poses_as_id(name):
    """Why `name` would pass for an agent's id: it looks like one (id_shaped: a12, or hex and dashes with eight hex
    digits or more), or is the start of a known session id, 8 characters or more. A name that could be read as an id
    could take messages meant for the agent whose id it is."""
    low = str(name or "").strip().lower()
    if id_shaped(name):
        return f"'{drop_invisible(low)}' reads as an agent id"
    if len(low) >= 8 and any(str(sid).lower().startswith(low) for sid in list(pl.sessions)):
        return f"'{low}' is an agent's id"
    return ""


def name_refused(name):
    """Why an agent can't take `name` when one is chosen for it (a rename, a nickname, a spawn's name): name_poses, or
    a word peerlink routes by (peerlink, space, lead, everyone, a chat's name...). '' when it can."""
    low = name_key(name)
    if not low:
        return "a name can't be empty"
    if drop_invisible(name) != str(name):
        return "a name has no invisible characters (zero-width, bidi controls, fillers)"
    if name_poses(name):
        return name_poses(name)
    if poses_as_id(name):
        return poses_as_id(name)
    return f"'{low}' is a word peerlink routes by" if low in pl.NOT_SESSION_WORDS or low in agentfiles.RESERVED else ""


def safe_name(name):
    """`name` as an agent may go by it: one that would pass for someone else (name_poses) is made plainly an agent's.
    A folder's name is taken as given otherwise, even a word peerlink routes by: its header says it's an agent.
    Characters that draw nothing are dropped first, so no reader sees one name and gets another."""
    shown = drop_invisible(name)
    if str(name or "").strip() and not shown.strip():
        return "agent"  # nothing but invisible characters
    name = shown
    if not name_poses(name):
        return name
    plain = re.sub(r"[^A-Za-z0-9_.-]+", "-", " ".join(unicodedata.normalize("NFKC", name).split()))[:34].strip("-.")
    return f"{plain}-agent" if plain else "agent"


def known_pid(b):
    """The pid a registering session gives, or None when it's none a process can have."""
    try:
        pid = 0 if isinstance(b.get("pid"), bool) else int(b.get("pid") or 0)
    except (TypeError, ValueError, OverflowError):
        return None
    return pid if 0 < pid <= (0xFFFFFFFF if os.name == "nt" else 0x7FFFFFFF) else None


def agent_kept(aid, sid):
    """Whether the session an agent last ran in still runs and keeps it from session `sid`, which has another secret
    or none. Called with the lock held."""
    last = (pl.agents.get(aid or "") or {}).get("sid")
    if not last or last == sid or not pl.secret_held(last):
        return False
    return pl.session_secrets[last]["hash"] != (pl.session_secrets.get(sid) or {}).get("hash")


def restart_notice(aid, rec):
    """Tell a session without a secret that the agent it was runs in another session now, and how to get it back.
    Called with the lock held."""
    name = pl.agents[aid]["name"]
    pl.log("agent", rec["id"], "lost", name, "to another session: told to restart Claude Code")
    again = "start it again as that agent" if pl.agents[aid].get("declared") else "resume this conversation (claude --resume)"
    pl.task_message(None, rec.get("cwd", ""), f"This session is no longer {name}: another session runs as {name} now, with a secret this "
                 f"one doesn't have, because this Claude Code was already running when peerlink was updated. Tell your user: "
                 f"Restart Claude Code and {again} to be {name} again once that session has ended; a /clear isn't enough. "
                 f"What {name} hasn't read waits for it as mail for an agent that isn't running does.", prefer=rec)


def agent_number(aid):
    m = re.fullmatch(r"a(\d+)", str(aid or ""))
    return int(m.group(1)) if m else 0


def load_agents():
    try:
        data = pl.read_json(pl.AGENTS_PATH, {})
        for a in data.get("agents", []):
            a["refs"] = pl.clean_refs(a.get("refs"))  # agents saved before refs existed get none
            a["runtime"] = pl.clean_runtime(a.get("runtime"))  # and ran in Claude Code
            pl.agents[a["id"]] = a
        pl.agent_of.update({k: v for k, v in data.get("sessions", {}).items() if v in pl.agents})
        pl.agent_seq[0] = int(data.get("seq") or 0)
        if not reboot.rebooted(data.get("boot") or 0, reboot.boot_time()):  # after a reboot the pids are other processes'
            pl.session_secrets.update({k: v for k, v in (data.get("secrets") or {}).items() if isinstance(v, dict)})
    except (KeyError, TypeError, AttributeError, ValueError):
        pass
    # Ids handed out before the counter was kept can live on where their agent no longer does: in a spawn, or a
    # setting kept for the agent. None of them is handed out again.
    held = [agent_number(a) for a in pl.agents] + [agent_number(sp.get("agent")) for sp in pl.spawns.values()]
    held += [agent_number(k) for k in pl.config.get("agent_spaces") or {}] + [agent_number(k) for k in pl.config.get("agent_members") or {}]
    pl.agent_seq[0] = max([pl.agent_seq[0], *held])


def new_agent_id():
    """A fresh agent id, never one handed out before: a reused one would inherit what still names the old agent,
    such as the spawn that started it as a worker. Called with the lock held."""
    pl.agent_seq[0] = max([pl.agent_seq[0], *(agent_number(a) for a in pl.agents)]) + 1
    return f"a{pl.agent_seq[0]}"


def save_agents():
    for gone in list(pl.agent_of)[:-pl.AGENT_SESSIONS_KEPT]:
        if not (pl.agents.get(pl.agent_of[gone]) or {}).get("limits"):  # an old session of a limited agent stays limited
            pl.agent_of.pop(gone)
    for gone in [s for s in pl.session_secrets if s not in pl.sessions and not pl.secret_held(s) and not pl.unsecured(s)]:
        pl.session_secrets.pop(gone)
    kept = {s: v for s, v in pl.session_secrets.items() if not v.get("new")}
    try:
        pl.write_json(pl.AGENTS_PATH, {"agents": list(pl.agents.values()), "sessions": pl.agent_of, "seq": pl.agent_seq[0],
                                 "secrets": kept, "boot": pl.BOOT[0]})
    except OSError as err:
        pl.log("could not save agents:", err)


def running_elsewhere(other, rec):
    """Whether session `other` is still running somewhere `rec` isn't: live, its process alive, in another terminal
    (or, with no terminals to go by, another process). A restart in the same pane, or a /clear, is the same place."""
    if other["id"] == rec["id"] or not pl.is_live(other) or not pl.pid_alive(other.get("pid")):
        return False
    mine, theirs = rec.get("terminal") or "", other.get("terminal") or ""
    if mine or theirs:
        return mine != theirs
    return bool(rec.get("pid")) and bool(other.get("pid")) and str(rec["pid"]) != str(other["pid"])


def split_warning(aid, holder, rec):
    """Say once, in the message log and to the space's lead, that a session tried to be an agent another session runs as.
    Called with the lock held."""
    key = (aid, holder["id"], rec["id"])
    if key in pl.split_warned:
        return
    pl.split_warned.add(key)
    where = lambda r: r.get("terminal") or f"pid {r.get('pid') or '?'}"
    name = (pl.agents.get(aid) or {}).get("name") or display_name(holder)
    text = (f"Two Claude sessions tried to be {name}: it's running in {where(holder)}, and another session in "
            f"{where(rec)} ({pl.tilde_path(rec.get('cwd', ''))}) came up as it too, likely resuming the same conversation. "
            f"The one in {where(rec)} is a separate agent now. If one of them is a leftover, end it.")
    pl.log("agent split:", text)
    msg = {"id": f"m{pl.next_msg[0]}", "ts": time.time(), "from": "peerlink", "from_name": "peerlink", "from_host": pl.HOSTNAME,
           "to": "user", "to_name": pl.USER_NAME, "from_cwd": "", "to_cwd": "", "from_space": "", "to_space": "",
           "text": text, "expects_reply": False, "reply_to": None, "hops": 0, "status": "delivered", "v": 2}
    pl.next_msg[0] += 1
    pl.record(msg)
    channel = pl.approval_channel(holder)
    if channel and pl.chat_token(chatlink.platform(channel)):
        # Off the lock: a chat can be slow to answer, or still connecting just after the daemon starts.
        threading.Thread(target=post_split, args=(channel, aid, holder, rec, text), name="split-warning", daemon=True).start()
    else:
        tell_split(aid, holder, rec, text, posted=False)


def post_split(channel, aid, holder, rec, text, wait_s=90):
    """Post a split warning to your chat, then tell the agents. Called without the lock."""
    posted = False
    for _ in range(wait_s):
        if pl.chat_ready(channel):
            break
        time.sleep(1)
    try:
        if pl.chat_ready(channel):
            pl.chat_post(channel, f"⚠️ {text}")
            posted = True
        else:
            pl.log("agent split: the chat isn't connected, so nothing was posted")
    except Exception as err:  # whatever went wrong, the agents must still be told
        pl.log("agent split: post failed:", err)
    with pl.lock:
        tell_split(aid, holder, rec, text, posted)


def tell_split(aid, holder, rec, text, posted):
    """The agents' part of a split warning: the space's lead hears of it, unless it's one of the two. When no chat took
    it, that lead is to tell you in its terminal, else the session that just came up is. Called with the lock held."""
    # Each as it is now: one may have had a /clear while the chat was connecting. Until it has an agent of its own,
    # the session that came up may still carry the other one's.
    now = rec if rec.get("agent") == aid else agent_session(rec.get("agent")) or rec
    two = [r["id"] for r in (holder, rec, now, agent_session(aid)) if r]
    to = pl.lead_rec(pl.space_of(holder)[0])
    if not to or to.get("id") in two:
        to = None if posted else now
    if to:
        ask = "" if posted else "\n\nNo chat message of this reached your user: tell them in your reply here."
        pl.task_message(None, to.get("cwd", ""), text + ask, prefer=to)


def holds_name(r):
    """Whether a session that declared a name still runs as it: a process that ended has let go of it."""
    return pl.pid_alive(r["pid"]) if r.get("pid") else pl.is_live(r)


def declare(rec, b):
    """(name, why not): the named agent a registering session says it is. One session runs as it: while another that
    holds the name is still running, this one is a guest. Called with the lock held."""
    name = str(b.get("agent") or "").strip().lower()
    was = rec.pop("declared", "")
    if not name:
        return "", ""
    # What a named agent starts inherits its environment, name and all: once refused, that process stays a guest.
    mine = pl.agents.get(pl.agent_of.get(b.get("succeeds") or "") or pl.agent_of.get(rec["id"]) or "") or {}
    if b.get("pid") and mine.get("pid") == b["pid"] and mine.get("refused") == name:
        return "", f"{name} was already running when this session started: it stays a guest"
    if not pl.named_agent(name):
        return "", f"there is no agent called {name}: peerlink agent new {name} makes one"
    pid, old = b.get("pid"), b.get("succeeds")
    if agent_kept((known_record(name) or {}).get("id"), rec["id"]):
        return "", f"{name} is already running: this session is a guest"
    for r in pl.sessions.values():
        if r["id"] == rec["id"] or r.get("declared") != name:
            continue
        # The pid is the caller's word, so it never lets one session take a name another still runs as: only the
        # session this one continues (a /clear or resume in the same process) hands it on.
        same = r["id"] == old and pid and str(r.get("pid") or "") == str(pid)
        if holds_name(r) and not same:
            return "", f"{name} is already running (pid {r.get('pid') or '?'}): this session is a guest"
        r.pop("declared", None)  # it's gone, and this one is the agent now
    rec["declared"] = rec["name"] = name
    if was != name:
        rec.pop("agent", None)
    rec.pop("_space", None)
    return name, ""


def record_holder(a, name):
    """The running session that has a named agent's record without being that agent (it was, and its name was taken
    while it was quiet), or None: the agent can't start as a record in use. Called with the lock held."""
    return next((r for r in pl.sessions.values() if r.get("agent") == a["id"] and r.get("declared") != name
                 and pl.is_live(r) and pl.pid_alive(r.get("pid"))), None)


def known_record(name):
    """The record a named agent starts as, and mail for it is held for; None when the start makes one. Of several
    under its name: the one that started under it last, else the one seen last. Called with the lock held."""
    known = [a for a in pl.agents.values() if a.get("declared") == name and not record_holder(a, name)]
    return max(known, key=lambda a: (a.get("named") or 0, a.get("seen") or 0)) if known else None


def named_record(rec):
    """The agent record of the named agent a session is, made the first time it starts. Called with the lock held."""
    name = rec["declared"]
    a = known_record(name)
    if a is None:
        for other in [a for a in pl.agents.values() if a.get("declared") == name]:
            holder = record_holder(other, name)
            if holder:
                split_warning(other["id"], holder, rec)
        aid = new_agent_id()
        a = pl.agents[aid] = {"id": aid, "created": time.time(), "declared": name, "refs": [], "runtime": pl.clean_runtime(None)}
    a["named"] = time.time()
    return a


def agent_session(aid):
    """The live session an agent is running in now, or None."""
    live = [r for r in pl.sessions.values() if aid and r.get("agent") == aid and pl.is_live(r)]
    return max(live, key=lambda r: r["last_seen"]) if live else None


def same_name_agent(name):
    """The one live agent going by `name` (any case), or None when none or several do. What an agent's id can't find
    (it was started again as a fresh session, a new id) is looked for by this: the same name, and only when that is
    unambiguous. Only sessions registered with this daemon are looked at (remote peers aren't in pl.sessions). A name
    that belongs to a named agent is its own: only a session declaring it counts, never a guest whose herdr tab or
    nickname shows the same name."""
    want = str(name or "").lstrip("@").lower()
    if not want:
        return None
    named = bool(pl.named_agent(want))
    with pl.lock:
        found = [r for r in pl.sessions.values() if pl.is_live(r) and display_name(r).lower() == want
                 and (not named or str(r.get("declared") or "").lower() == want)]
    return found[0] if len(found) == 1 else None


def agent_for(rec, old=None):
    """Say which agent this session is, at registration: the named agent it declares, else the one it was already or
    the session it continues was, else the one the daemon started it to be, else a new guest: never one guessed from
    its folder, its terminal or a name it happens to have. Returns the agent
    and the session it last ran in (None when it's new or the same). Called with the lock held."""
    now = time.time()
    aid = rec.get("agent") or pl.agent_of.get(old or "") or pl.agent_of.get(rec["id"])
    open_id = pl.unsecured(rec["id"]) or bool(old and pl.unsecured(old))
    lost = ""
    claim = str(rec.pop("_claim", "") or "").lower()
    # A space's lead its lead above started again (spawns.request_spawn), in the pane the spawn opened: that agent, so
    # its space keeps its lead (i94). Its old session may still hold its secret, hung or ended without a word; one
    # that is still live keeps it (the holder check below), and the start is a new agent.
    restarts = next((sp["restarts"] for sp in pl.spawns.values() if sp.get("restarts") and sp.get("agent_id") == rec["id"]
                     and not sp.get("agent")), "") if not rec.get("declared") and not aid else ""
    if restarts in pl.agents:
        aid = restarts
    if rec.get("declared"):
        aid = named_record(rec)["id"]
    elif (pl.agents.get(aid) or {}).get("declared"):
        lost = aid if open_id and agent_kept(aid, rec["id"]) else ""
        aid = None  # the named agent it was runs elsewhere, or it declares no name now: a guest
    # An agent runs in one session. One still running in another terminal keeps it, and this session is another agent:
    # two sessions sharing one would take turns as it (its name, its lead badge) on every heartbeat.
    was = (pl.agents.get(aid) or {}).get("lost")  # the agent this one was before another session took it: back once let go
    if was in pl.agents and aid != restarts and not agent_kept(was, rec["id"]) and not any(r.get("agent") == was and r["id"] != rec["id"] and pl.is_live(r)
                                                                   and pl.pid_alive(r.get("pid")) for r in pl.sessions.values()):
        aid = was
    holder = next((r for r in pl.sessions.values() if aid and r.get("agent") == aid and running_elsewhere(r, rec)), None)
    if holder:
        split_warning(aid, holder, rec)
        aid = None
    elif agent_kept(aid, rec["id"]) and aid != restarts:  # an id it once had is no proof of being it
        pl.log("agent", rec["id"], "isn't", aid, "which still runs: it didn't show that session's secret")
        lost = aid if open_id else ""
        aid = None
    if aid not in pl.agents:
        known = [a for a in pl.agents.values() if claim and not a.get("declared") and claim in (a["name"].lower(), str(a.get("reg") or "").lower())
                 and not ((r := agent_session(a["id"])) and r["id"] != rec["id"]) and not agent_kept(a["id"], rec["id"])]
        # A worker a spawn just started is new each time: a hire under the name of one that just retired here is
        # another agent, and never takes that one's id, its identity or its unread mail.
        hire = any(sp.get("worker") and sp.get("agent_id") == rec["id"] and not sp.get("agent") for sp in pl.spawns.values())
        if known and not hire:
            aid = max(known, key=lambda a: a.get("seen", 0))["id"]
        else:
            aid = new_agent_id()
            pl.agents[aid] = {"id": aid, "created": now, "refs": [], "runtime": pl.clean_runtime(None)}
    a = pl.agents[aid]
    before = a.get("sid") if a.get("sid") != rec["id"] else None
    a.update(name=display_name(rec), reg=rec.get("name") or "", cwd=rec.get("cwd", ""), sid=rec["id"], seen=now, pid=rec.get("pid"))
    # A key another agent's running session holds (a second claude in the same shell, after ctrl-Z) isn't this one's
    # to keep: the pane is that agent's, and a restart there should come back as it.
    held = any(r["id"] != rec["id"] and r.get("agent") != aid and r.get("terminal") == rec.get("terminal")
               and pl.is_live(r) and pl.pid_alive(r.get("pid")) for r in pl.sessions.values())
    if rec.get("terminal") and not held:
        a["terminal"] = rec["terminal"]
    rec["agent"] = pl.agent_of[rec["id"]] = aid
    if aid == restarts:
        pl.log("agent", rec["id"], "is", a["name"], aid, "again: its lead above started it again")
        # Its old session, quiet now, is let go: should that process beat again it registers anew, and with this one
        # running as the agent, it is the new agent then. What it was handed and never acked waits for this one (adopt).
        for old_sid in [r["id"] for r in pl.sessions.values() if r.get("agent") == aid and r["id"] != rec["id"] and not pl.is_live(r)]:
            pl.session_gone(old_sid)
    if lost:
        if not pl.agents[lost].get("declared"):  # a named one is its again by starting as it
            a["lost"] = lost
        restart_notice(lost, rec)
    # The spawn that started it knows its agent for good: agent_of forgets old sessions.
    for sp in pl.spawns.values():
        if sp.get("agent_id") == rec["id"] and not sp.get("agent"):
            sp["agent"] = aid
            if sp.get("harness") == "cursor":
                pl.agents[aid]["runtime"] = pl.clean_runtime(sp.get("runtime") or {"harness": "cursor", "model": sp.get("model") or ""})
            pl.save_spawns()
    rec.pop("_space", None)  # worked out before it knew which agent it is; an agent's own space now counts
    return a, before


def same_folder(a, b):
    """Whether two spellings name one folder: through symlinks (/tmp and /private/tmp), a trailing slash, and Unicode
    normalization (a Google Drive path can come NFD from one source and NFC from another)."""
    spell = lambda p: unicodedata.normalize("NFC", os.path.realpath(os.path.expanduser(p)))
    return a == b or spell(a) == spell(b)


def agent_seen(rec):
    """Keep an agent's record current with its session: a new name, a summary. Called with the lock held."""
    a = pl.agents.get(rec.get("agent") or "")
    if a is None:
        return
    changed = a.get("name") != display_name(rec)
    a["name"], a["seen"] = display_name(rec), time.time()
    space = pl.space_of(rec)[0]
    if a.get("space") != space:  # known after it has ended too: only an agent of its space may take over from it
        a["space"], changed = space, True
    if rec.get("summary") and rec["summary"] != a.get("summary"):
        a.update(summary=rec["summary"], headline=rec.get("headline", ""), summary_ts=rec.get("summary_ts") or time.time())
        changed = True
    if changed:
        save_agents()


def continuation(sid, name="", cwd=""):
    """The live session a message for `sid` should reach now: sid itself, what it became after /clear (followed
    through succeeded_by), or else the live agent of that name in its folder. None when none of those is live."""
    seen = set()
    while sid and sid not in seen:
        seen.add(sid)
        rec = pl.sessions.get(sid)
        if rec and pl.is_live(rec):
            return rec
        sid = pl.succeeded_by.get(sid)
    # The agent that session was, in whatever session it runs now: after a restart of Claude Code, or of the daemon.
    for first in seen:
        rec = agent_session(pl.agent_of.get(first))
        if rec:
            return rec
    named = [r for r in pl.sessions.values() if pl.is_live(r) and r.get("cwd") == cwd and name and display_name(r) == name]
    return max(named, key=lambda r: r["last_seen"]) if named else None


def name_folder(rec, nickname):
    """Naming an agent in the web UI names its folder too, so the next agent there takes the name, unless other agents
    are live in that folder: then the folder keeps its name, and whatever is sent to the folder (a Discord channel
    mapped to it, say) still goes to the agent it went to, not to one renamed beside it."""
    cwd = rec.get("cwd")
    if not cwd or any(r["id"] != rec["id"] and r.get("cwd") == cwd and pl.is_live(r) for r in pl.sessions.values()):
        return False
    names = pl.config.setdefault("folder_names", {})
    if nickname:
        names[cwd] = nickname
    else:
        names.pop(cwd, None)
    return True


def successor(cwd):
    """The live agent in a folder: who gets what's sent to the folder rather than to one agent. Where agents share it,
    the one going by the folder's name (its lead, say, not the agents it started), else the most recently seen."""
    live = [r for r in pl.sessions.values() if cwd and r.get("cwd") == cwd and pl.is_live(r)]
    named = [r for r in live if display_name(r).lower() == pl.folder_name(cwd).lower()]
    return max(named or live, key=lambda r: r["last_seen"]) if live else None


def spawn_of(rec, fresh):
    """The started spawn this newly registering agent is the one for: the spawn whose tmux pane it runs under, else
    (no pane to go by) the oldest unclaimed one in its folder when rec is a new conversation. None for any other."""
    cands = [sp for sp in pl.spawns.values() if sp["status"] == "started" and not sp.get("agent_id") and sp["dir"] == rec.get("cwd")
             and time.time() - sp["updated"] < 86400]
    for sp in sorted(cands, key=lambda x: x["updated"]):
        pane = pl.tmux_pane_pid(sp["tmux"]) if sp.get("tmux") else pl.hc_pid(sp["hc"]) if sp.get("hc") else 0
        if (pl.descends_from(rec.get("pid"), pane) if pane else fresh):
            return sp
    return None


def other_agent_stays(aid, rec):
    """Whether agent `aid`'s queue is its own to come back for, not rec's to take over: both are agents of this folder
    in their own right, rec no newcomer taking the folder over from one that's gone for good."""
    mine = pl.agents.get(rec.get("agent") or "") or {}
    return bool(mine) and mine.get("created", 0) < pl.agents[aid].get("seen", 0) and mine.get("name", "").lower() != pl.agents[aid].get("name", "").lower()


def fresh_session_of(m, rec):
    """Whether rec is the fresh session of the agent a held message was for: its agent id isn't running, and rec is the
    one live agent going by that name."""
    one = None if pl.agent_session(m.get("agent_id")) else same_name_agent(display_name(rec))
    return bool(one) and one["id"] == rec["id"]


def move_mail(sid, box, rec):
    """Hand rec the messages in `box`, out of inbox `sid`. Each move is logged, so a daemon restart finds them at rec
    and nowhere else. Returns how many. Called with the lock held."""
    pl.inboxes[sid] = [m for m in pl.inboxes[sid] if m not in box]
    if not pl.inboxes[sid]:
        pl.inboxes.pop(sid)
    for m in box:
        m["to"], m["to_name"] = rec["id"], display_name(rec)
        pl.append_log({"id": m["id"], "to": rec["id"], "to_name": display_name(rec)})
    pl.inboxes.setdefault(rec["id"], []).extend(box)
    return len(box)


def take_named_mail(rec):
    """Hand rec, which has just got its name, what waits under that name for whoever goes by it in its folder (a chat
    message to an agent that wasn't running): new ones reach it now, so the held ones do too. Never a named agent's, nor
    mail for one agent in particular. Called with the lock held."""
    low = display_name(rec).lower()
    if pl.named_agent(low):
        return 0
    box = [m for m in pl.inboxes.get(f"agent:{low}", []) if m.get("agent_id") not in pl.agents
           and same_folder(m.get("to_cwd") or "", rec.get("cwd") or "")]
    return move_mail(f"agent:{low}", box, rec) if box else 0


def note_ask(rec, name):
    """A new session was started under `name` (its spawn's, or its herdr tab's when it came up), which another agent of
    its folder has or last had: keep that on its agent, so it can take over from that one once it has ended
    (take_over_names). The folder's name every session starts with is no such ask: agents side by side in a folder all
    have it. Never for a named agent, whose file says who it is, nor to or from a worker, new each time it's hired.
    Called with the lock held."""
    a, low = pl.agents.get(rec.get("agent") or "") or {}, str(name or "").strip().lower()
    if not a or not low or a.get("asked") or a.get("declared") or pl.named_agent(low) or pl.worker_spawn(rec):
        return
    had = [o for o in pl.agents.values() if o["id"] != a["id"] and not o.get("declared") and str(o.get("name") or "").lower() == low
           and same_folder(o.get("cwd") or "", rec.get("cwd") or "") and not pl.worker_spawn({"id": o.get("sid"), "agent": o["id"]})]
    if had:
        of = max(had, key=lambda o: (bool(agent_session(o["id"])), o.get("seen") or 0))
        a["asked"] = {"name": name, "of": of["id"], "as": display_name(rec)}
        pl.limits.take_on(rec, a, of)  # with that one's name and mail come its limits, from now on
        save_agents()
        pl.log("agent", rec["id"], "asked for the name", name, "of", of["id"], "and is", display_name(rec), "until that one has ended")


def asking(rec):
    """What note_ask kept for a session, {} once it goes by a name it was given since."""
    asked = (pl.agents.get(rec.get("agent") or "") or {}).get("asked") or {}
    return asked if asked and display_name(rec).lower() in (asked["name"].lower(), asked["as"].lower()) else {}


def askers(aid):
    """The agents started to take over from agent `aid` and still running. One whose process runs counts though it hasn't
    registered yet (the daemon just restarted): it's a rival still. Called with the lock held."""
    out = []
    for a in pl.agents.values():
        if (a.get("asked") or {}).get("of") == aid:
            rec = agent_session(a["id"])
            if asking(rec) if rec else a.get("pid") and pl.pid_alive(a["pid"]):
                out.append(a["id"])
    return out


def has_ended(aid):
    """Whether an agent has no live session and its process is known to be gone. A quiet one may only be stuck."""
    pid = (pl.agents.get(aid) or {}).get("pid")
    return bool(pid) and not pl.pid_alive(pid) and not agent_session(aid)


def must_wait(rec, name):
    """Whether a session may not have `name` yet, freed or not: it was started to take over from the agent that had it,
    which still runs (quiet, say), or another was too. Called with the lock held."""
    asked = asking(rec)
    old = pl.agents.get(asked.get("of") or "")
    if not old or asked["name"].lower() != str(name).lower() or display_name(rec).lower() == str(name).lower():
        return False
    return bool(agent_session(old["id"]) or (old.get("pid") and pl.pid_alive(old["pid"]))) or len(askers(old["id"])) > 1


def take_over_names():
    """Each session started under the name of an agent that has ended since takes over its name, schedules and unread
    mail, when it's the only one that asked. Called with the lock held, by the reaper."""
    for aid in {a["asked"]["of"] for a in pl.agents.values() if a.get("asked")}:
        if has_ended(aid):
            waiting = askers(aid)
            rec = agent_session(waiting[0]) if len(waiting) == 1 else None
            if rec:
                take_over(rec, pl.agents[aid])


def take_over(rec, old):
    """Give rec the name, schedules and unread mail of `old`, an agent that has ended, if it's of the same folder and
    space and nobody else has the name. Called with the lock held."""
    name = asking(rec)["name"]
    low, holds = name.lower(), pl.config.get("name_holds") or {}
    # Closing its herdr tab a moment before it ended took its name off it and kept that for it: it's gone now.
    kept = holds.get(low) or {}
    kept = kept if kept.get("closed") and kept.get("agent") == old["id"] else None
    if not kept and str(old.get("name") or "").lower() != low:
        return  # renamed since: the name asked for isn't its any more
    if not same_folder(old.get("cwd") or "", rec.get("cwd") or "") or (kept or old).get("space") != pl.space_of(rec)[0]:
        return
    if kept:
        holds.pop(low)
    was, rec["name"] = rec.get("name"), name
    if name_holder(name, rec) or display_name(rec).lower() != low:
        rec["name"] = was
        if kept:
            holds[low] = kept
        return
    # What it was handed and never acked goes back in its queue first.
    for sid in [r["id"] for r in pl.sessions.values() if r.get("agent") == old["id"]]:
        pl.session_gone(sid)
    moved = 0
    for sid in list(pl.inboxes):
        if sid == rec["id"]:
            continue
        mine = sid == old.get("sid") or pl.agent_of.get(sid) == old["id"]
        box = [m for m in pl.inboxes[sid] if mine or (sid.startswith("agent:") and m.get("agent_id") == old["id"])]
        if box:
            moved += move_mail(sid, box, rec)
    moved += take_named_mail(rec)
    taken = [c for c in pl.schedules.values() if c.get("agent") and not pl.named_agent(c["agent"])
             and (c["agent_id"] == old["id"] if c.get("agent_id") in pl.agents else c["agent"].lower() == low)]
    for c in taken:
        c["agent"], c["agent_id"] = name, rec["agent"]
    if taken:
        pl.save_schedules()
    a = pl.agents[rec["agent"]]
    a.pop("asked")
    a["reg"] = name
    agent_seen(rec)
    save_agents()
    if kept:
        pl.save_config()
    pl.log("agent", rec["id"], "took over", name, "from", old["id"], f"which has ended: {len(taken)} schedules, {moved} unread messages")


def adopt(rec, old=None, spawn=None):
    """Give rec the messages still queued for sessions that are gone: `old` (one it replaces), or any in its folder.
    `spawn`: the spawn rec is the agent for, whose first prompt waits for it alone."""
    moved = 0
    # A limited agent (limits.py) reads its own mail only, as a worker does.
    worker = (spawn or {}).get("worker") or pl.worker_spawn(rec) or pl.limits.of(rec["id"])
    for sid in list(pl.inboxes):
        if sid == rec["id"]:
            continue
        other = pl.sessions.get(sid)
        if sid != old and other and pl.is_live(other):
            continue
        if sid.startswith("agent:"):
            # Held for an agent by name (a schedule's run): only that agent takes it, never another in its folder.
            # It knows its agent by id, so one that took the old name doesn't get it and a renamed one does.
            named = sid == f"agent:{display_name(rec).lower()}" and (rec.get("declared") or not pl.named_agent(sid[6:]))
            box = list(pl.inboxes[sid]) if rec.get("declared") and named else [m for m in pl.inboxes[sid] if (m["agent_id"] == rec.get("agent") or (named and fresh_session_of(m, rec)) if m.get("agent_id") in pl.agents else named)]
        elif sid.startswith("spawn:"):
            # A first prompt for the agent a spawn started: that one takes it, found by its tmux pane, else the first
            # new one in that folder.
            box = list(pl.inboxes[sid]) if spawn and sid == f"spawn:{spawn['id']}" else []
        elif worker and sid != old and not (rec.get("agent") and pl.agent_of.get(sid) == rec["agent"]):
            # A worker is an agent of its own, hired for one piece of work: what's left queued for another agent in its
            # folder (one that just retired, say) isn't its to read, on its first registration or after a /clear or a
            # daemon restart (i78). Its own agent's queue is still its own.
            box = []
        elif sid != old and pl.agent_of.get(sid) in pl.agents and pl.agent_of[sid] != rec.get("agent") and other_agent_stays(pl.agent_of[sid], rec):
            # Queued for another agent that shares this folder: it waits for that agent, not for whoever starts first.
            box = []
        else:
            box = [m for m in pl.inboxes[sid] if sid == old or pl.agent_of.get(sid) == rec.get("agent")
                   or (sid.startswith("folder:") and m.get("to_cwd") == rec.get("cwd"))]
        if not box:
            continue
        moved += move_mail(sid, box, rec)
    # Handed to the session it replaces but never acked (it cleared or reloaded first): handed out again here.
    if old and old != rec["id"] and pl.handed.get(old):
        mine = pl.handed.setdefault(rec["id"], {})
        for mid, (m, _) in pl.handed.pop(old).items():
            mine[mid] = (m, 0)
    return moved
