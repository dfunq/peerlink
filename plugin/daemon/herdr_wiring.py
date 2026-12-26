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
    """The herdr app space (its herdr.space label) of the terminal an agent runs in, '' when it isn't in one or hc
    can't say. With its process known, only the terminal running that process counts: never another one in the same
    folder. Without it, the first live terminal in `cwd`."""
    try:
        r = subprocess.run([hc, "ls", "--json"], timeout=10, capture_output=True, text=True)
        terms = json.loads(r.stdout).get("terminals") or [] if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return ""
    for t in terms:
        if t.get("state") != "live" or (not pid and t.get("cwd") != cwd):
            continue
        info = hc_terminal(t.get("address", ""))
        space = (info.get("labels") or {}).get("herdr.space") or ""
        if not space:
            continue
        if not pid:
            return space
        top = int(info.get("pid") or 0)
        if (info.get("foreground") or {}).get("pid") == pid or (top and pl.descends_from(pid, top)):
            return space
    return ""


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


# -- herdr_first: herdr spaces become peerlink spaces, a Claude in a herdr tab joins and is named by it -----------------
#
# The herdr-app document (doc.get, read again on every doc event) holds each space, its tabs and the terminals in each
# tab's panes. From it, on every change and when a session registers:
#   - each herdr space is a peerlink space, linked by its space_refs {source: herdr, machine, id}: made (or an unlinked
#     one of the same name taken over), renamed when herdr's name changes, archived when the herdr space closes; a herdr
#     space that holds a space's live lead follows that space instead (lead_spaces), whatever either is called;
#   - each live session whose terminal is in a tab is in that tab's space (space_of), found by its terminal key
#     (HC_TERMINAL_ID) when hc says that terminal runs its process (runs_in), or else by its process, never by its folder;
#   - its name is its terminal's own name (a pane name, or the name it was started with, hc run --name), else the
#     tab's name for the tab's first unnamed Claude terminal, then tab-2, tab-3... fixed per terminal. A name the
#     rules refuse, or another live agent's, isn't taken: the agent keeps its name and herdr shows why.

HERDR = "herdr"
TERM_TTL_S = 60  # how long what hc said about a terminal (its name, labels) is used before asking again
PROBE_S = 60  # how often a session not found in any terminal is looked for again by its process
_sync_lock = threading.Lock()  # one sync at a time: the adapter's thread and registrations both run it
_terms = {}  # hc address -> (when, hc get answer)
_told = set()  # (terminal, name, why) already shown in herdr


def herdr_ref(hspace):
    return {"source": HERDR, "machine": str(hspace.get("machine") or "") or pl.HOSTNAME, "id": str(hspace["id"])}


def linked_space(ref):
    """The peerlink space linked to this herdr space, '' when none is."""
    for space, refs in (pl.config.get("space_refs") or {}).items():
        if ref in refs:
            return space
    return ""


def known_spaces():
    """Every space a setting, a rule or a live agent names."""
    c = pl.config
    names = set(c.get("space_leads") or {}) | set(c.get("space_parents") or {}) | set((c.get("space_parents") or {}).values())
    names |= set(c.get("space_refs") or {}) | set((c.get("folder_spaces") or {}).values()) | set((c.get("agent_spaces") or {}).values())
    for k in ("space_members", "agent_members"):
        for v in (c.get(k) or {}).values():
            names |= set(v)
    names |= {r.get("space") for r in pl.rules.values()} - {"*"}
    names |= {pl.space_of(r)[0] for r in pl.sessions.values() if pl.is_live(r)}
    return {n for n in names if n} | {pl.DEFAULT_SPACE}


def herdr_linked(space):
    return any(r.get("source") == HERDR for r in pl.space_refs(space))


def space_name(hspace):
    """The peerlink name for a herdr space: its name, else (nobody named it) its folder's last part."""
    return (pl.clean_space(hspace.get("name")) or pl.clean_space(os.path.basename(str(hspace.get("folder") or "").rstrip("/")))
            or "herdr")


def has_lead(space):
    """A lead peerlink knows for this space, set or named: such a space is never taken over or archived from herdr."""
    return bool(pl.named_lead(space) or (pl.config.get("space_leads") or {}).get(space))


def guarded(space):
    """A space herdr never renames, takes over or archives: it has a lead (set, only or named), or it has followed a
    herdr space its lead ran in. herdr can't say who renamed or closed a herdr space."""
    return has_lead(space) or bool((pl.config.get("herdr_lead_linked") or {}).get(space))


def free_name(want, mine="", take_unlinked=False):
    """want, else want-2, want-3...: the first that is mine already, or no space's (or, with take_unlinked, a space
    no herdr space is linked to, which is then taken over)."""
    known = known_spaces()
    for n in range(1, 1000):
        cand = want if n == 1 else f"{want[:36]}-{n}"
        if cand == mine or cand not in known or (take_unlinked and cand != pl.DEFAULT_SPACE and not herdr_linked(cand)
                                                               and not guarded(cand)):
            return cand
    return ""


def peerlink_leads(spaces):
    """{space: its live lead} as peerlink alone places agents (set, its file, its folder), without herdr: herdr's
    placement is set aside for every session while the leads are picked, as locked() does for one. So a lead herdr
    put in its space never counts, and one whose herdr space follows its own space (its placement then reads herdr)
    always does. Called with the lock held."""
    saved = {sid: r.pop("herdr") for sid, r in pl.sessions.items() if "herdr" in r}
    for r in pl.sessions.values():
        r.pop("_space", None)
    try:
        return {space: rec for space in spaces for rec in [pl.lead_rec(space)] if rec and pl.is_live(rec)}
    finally:
        for sid, spot in saved.items():
            if sid in pl.sessions:
                pl.sessions[sid]["herdr"] = spot
        for r in pl.sessions.values():
            r.pop("_space", None)


def lead_spaces(doc, keyed=None):
    """herdr space id -> {peerlink space: its lead's terminal} for each live lead running in a tab there: by the lead's
    terminal key once hc confirmed it runs the lead's process (`keyed`, from confirmed_keys), else the terminal place()
    found it in, confirmed the same way (find_terminal). Never by a key alone: anyone can send any key, and a forged
    one would fold a leadless herdr space into the lead's space. Only herdr's own document says which tab holds a
    terminal, so a herdr space gets here only by holding the lead's terminal (lead_link then asks for its name too).
    Every lead peerlink knows counts (peerlink_leads), so a herdr space holding two links to neither. Called with the
    lock held."""
    where = {pane["terminal"]: tab["space"] for tab in herdr_adapter.tabs_of(doc) for pane in tab["panes"]}
    archived = pl.config.get("archived_spaces") or {}
    spaces = [s for s in sorted(set(pl.config.get("space_leads") or {}))
              if s != pl.DEFAULT_SPACE and s not in archived and has_lead(s)]
    out = {}
    for space, rec in peerlink_leads(spaces).items():
        addr = (keyed or {}).get(rec["id"]) or (rec.get("herdr") or {}).get("terminal") or ""
        if addr in where:
            out.setdefault(where[addr], {})[space] = addr
    return out


def linked_once(space, machine):
    """Whether this lead space has followed a herdr space on this machine before. Kept in the config, so neither a
    restart nor closing that herdr space forgets it. Called with the lock held."""
    return machine in ((pl.config.get("herdr_lead_linked") or {}).get(space) or {})


def mark_linked(space, machine, now):
    pl.config.setdefault("herdr_lead_linked", {}).setdefault(space, {}).setdefault(machine, now)


def lead_link(ref, want, leads, cause):
    """The lead space this herdr space links to, '' for none: the one space whose live lead runs in it and whose name
    is the herdr space's own peerlink name (`want`), unless that space already follows another herdr space on this
    machine (a later move of the lead's tab adds no second one). Both are needed: the name alone could be anyone's
    herdr space, and the lead alone would fold a herdr space named for something else (apps holding the hq lead)
    into the lead's space. Leads of two spaces in one herdr space link it to neither. Called with the lock held."""
    held = sorted(leads.get(ref["id"]) or {})
    if len(held) > 1:
        if (ref["id"], "two leads") not in _told:
            _told.add((ref["id"], "two leads"))
            pl.log("herdr", "space", ref["id"], "holds the leads of", ", ".join(held), "- linked to neither - herdr event:", cause)
        return ""
    if not held:
        return ""
    space = held[0]
    if pl.clean_space(space) != want:
        return ""
    if any(r.get("source") == HERDR and r.get("machine") == ref["machine"] and r != ref for r in pl.space_refs(space)):
        return ""
    return space


def sync_spaces(doc, cause="", keyed=None):
    """Make, rename and archive peerlink spaces to match the herdr spaces in doc. A space with a lead, or one that
    followed its lead's herdr space, is never renamed or archived from herdr (guarded): herdr can't say who renamed
    or closed it. Called with the lock held."""
    now, seen, changed = time.time(), set(), False
    made = pl.config.setdefault("herdr_made", {})
    archived = pl.config.setdefault("archived_spaces", {})
    leads = lead_spaces(doc, keyed)
    for raw in (doc or {}).get("spaces") or []:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        ref = herdr_ref(raw)
        seen.add((ref["machine"], ref["id"]))
        have = linked_space(ref)
        want = space_name(raw)
        lead = lead_link(ref, want, leads, cause)
        if lead and lead != have and linked_once(lead, ref["machine"]):
            # A relink (after the first herdr space closed, say) never moves an agent: it takes only a herdr space
            # that has no peerlink space yet and holds nothing but the lead's own terminal. Otherwise anyone who can
            # close a herdr space could fold another one, agents and all, into a lead's space.
            panes = {p["terminal"] for t in herdr_adapter.tabs_of({"spaces": [raw]}) for p in t["panes"]}
            if have or panes - {leads[ref["id"]][lead]}:
                if (ref["id"], "relink", lead) not in _told:
                    _told.add((ref["id"], "relink", lead))
                    pl.log("herdr", "space", ref["id"], "holds the lead of", lead, "- not linked: a relink takes only a"
                           " herdr space with no other agents or terminals - herdr event:", cause)
                lead = ""
        if lead and lead != have and (not have or (have in made and not guarded(have))):
            # The lead of `lead` runs in this herdr space, which bears its name: it follows that space, which keeps
            # its peerlink name. On its first link only, a duplicate herdr made for it before (tools-2, leadless) gives up its link and is
            # archived; its messages, tasks and rules stay, and its agents are placed in `lead` below.
            mark_linked(lead, ref["machine"], now)
            if have:
                pl.set_space_refs(have, [r for r in pl.space_refs(have) if r != ref])
                archived[have] = now
                pl.log("herdr", "space", have, "archived: its herdr space", ref["id"], "holds the lead of", lead,
                       "- herdr event:", cause)
            pl.set_space_refs(lead, pl.space_refs(lead) + [ref])
            archived.pop(lead, None)
            pl.log("herdr", "space", lead, "follows herdr space", ref["id"], "- its lead runs there - herdr event:", cause)
            changed = True
            continue
        if have and have == lead:
            continue  # a lead's space keeps its peerlink name
        if not have:
            name = free_name(want, take_unlinked=True)
            if not name:
                continue
            if name not in known_spaces():
                made[name] = now  # made by herdr: no lead until you pick one
            pl.set_space_refs(name, pl.space_refs(name) + [ref])
            archived.pop(name, None)
            pl.log("herdr", "space", name, "follows herdr space", ref["id"], "- herdr event:", cause)
            changed = True
        elif have != want:
            if guarded(have):
                # Any lead (set, only or named) or a past lead link: a lead's herdr space can read as leadless for a
                # pass (the lead just registered, before place() finds its terminal), and must not be renamed then.
                tell_once(ref["id"], want, "lead", f"peerlink kept the space name {have}",
                          f"Not {want}: the {have} space has a lead, so only the peerlink web UI renames it.")
                continue
            name = free_name(want, mine=have)
            if name and name != have:
                pl.rename_space(have, name)
                pl.log("herdr", "space", have, "renamed", name, "- herdr event:", cause)
                changed = True
    for space, refs in list((pl.config.get("space_refs") or {}).items()):
        gone = [r for r in refs if r.get("source") == HERDR and r.get("machine") == pl.HOSTNAME and (r["machine"], r["id"]) not in seen]
        if gone:
            pl.set_space_refs(space, [r for r in refs if r not in gone])
            if has_lead(space):
                mark_linked(space, pl.HOSTNAME, now)  # its next link is a relink: it moves no agents
            if guarded(space) or space not in (pl.config.get("herdr_made") or {}):
                # Closing a herdr space archives only a space herdr made, with no lead: anyone can close a herdr space,
                # so one peerlink had before, or one with a lead, is only unlinked.
                pl.log("herdr", "space", space, "unlinked, kept (herdr didn't make it, or it has a lead): its herdr space"
                       " closed - herdr event:", cause)
            else:
                archived[space] = now  # its messages, tasks and rules stay
                pl.log("herdr", "space", space, "archived: its herdr space closed - herdr event:", cause)
            changed = True
    if changed:
        pl.save_config()
        for rec in pl.sessions.values():
            rec.pop("_space", None)


def terminal_info(addr):
    """What hc says about a terminal, asked at most every TERM_TTL_S. Called without the lock."""
    when, info = _terms.get(addr, (0, None))
    if info is None or time.time() - when > TERM_TTL_S:
        info = hc_terminal(addr)
        _terms[addr] = (time.time(), info)
    return info


def runs_in(rec, addr):
    """Whether hc says the session's process runs in terminal `addr`: the terminal's foreground process, or one
    under its shell. A session's terminal key is its own say-so: anyone can send any key. Called without the lock."""
    pid = int(rec.get("pid") or 0)
    if not pid or not addr:
        return False
    info = terminal_info(addr)
    top = int(info.get("pid") or 0)
    return int((info.get("foreground") or {}).get("pid") or 0) == pid or bool(top and pl.descends_from(pid, top))


def find_terminal(rec, where):
    """The herdr terminal a session runs in, among those in herdr tabs (`where`: address -> its tab): by its terminal
    key when hc confirms the session's process runs there (runs_in), else by its process under a terminal's. '' when
    it's in none. Called without the lock."""
    addr = hc_address(rec.get("terminal") or "")
    if addr in where and runs_in(rec, addr):
        return addr
    pid = int(rec.get("pid") or 0)
    if not pid or time.time() - rec.get("_herdr_probe", 0) < PROBE_S:
        return ""
    rec["_herdr_probe"] = time.time()
    for cand in where:
        top = int(terminal_info(cand).get("pid") or 0)
        if top and pl.descends_from(pid, top):
            return cand
    return ""


def own_name(pane, info):
    """A terminal's own name: its pane's, else the one it was started with. A name peerlink gave a terminal it
    started (name-s12) is a handle, not a name, so a hire's comes from its tab."""
    if pane.get("name"):
        return pane["name"]
    labels = info.get("labels") or {}
    if labels.get("peerlink.spawn") or labels.get("peerlink.agent") or labels.get("peerlink"):
        return ""
    return str(info.get("name") or "").strip()


def herdr_notify(title, body):
    """Show a notice in the herdr app: written to ~/.peerlink/herdr-notice.json, which a herdr mod shows with notify().
    Best effort."""
    path = os.path.join(pl.HOME, "herdr-notice.json")
    try:
        with open(path) as f:
            seq = int((json.load(f) or {}).get("seq") or 0)
    except (OSError, ValueError, AttributeError, TypeError):
        seq = 0
    note = {"seq": seq + 1, "ts": time.time(), "title": title, "body": body, "level": "warning"}
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(note, f)
        os.replace(tmp, path)
    except OSError:
        pass
    pl.log("herdr", "notice:", title, "-", body)


def identity(rec):
    """Who a session is across restarts: its agent's id, else its own."""
    return rec.get("agent") or rec["id"]


def why_not(rec, name):
    """Why this agent can't go by `name`, '' when it can. Called with the lock held."""
    why = pl.name_refused(name)
    if why:
        return why
    return pl.name_holder(name, rec)


FIRST_THERE = "another agent registered in this terminal first"
OWNER_WAIT_S = 60  # an agent that ended this recently may only be restarting


def owner_gone(owner):
    """Whether the agent that registered first in a terminal is gone for good, so the next one there may have its place:
    no session of it is live, every process known for it has ended, and that's a while ago (OWNER_WAIT_S). Quiet, just
    ended, on the list to resume after a reboot, or with no process known, it may still be there or come back: not
    gone. One peerlink keeps no record of any more is.
    Called with the lock held."""
    recs = [r for r in pl.sessions.values() if identity(r) == owner]
    if any(pl.is_live(r) for r in recs):
        return False
    ask = pl.resume_ask
    if (ask.get("status") == "pending" or ask.get("status") == "approved" and time.time() - (ask.get("updated") or 0) < RESUMING_S) \
            and any(a.get("agent") == owner for a in ask.get("agents") or []):
        return False
    known = recs + [a for a in [pl.agents.get(owner)] if a]
    if any(time.time() - (k.get("last_seen") or k.get("seen") or 0) < OWNER_WAIT_S for k in known):
        return False
    return all(k.get("pid") and not pl.pid_alive(k["pid"]) for k in known)


def retry_owners():
    """A session refused its tab's name for the agent that was in its terminal first is placed again once that one is
    gone: a killed agent looks live for a while, and nothing in herdr changes when that ends. Called by the reaper."""
    with pl.lock:
        owners = pl.config.get("herdr_owners") or {}
        spots = [r["herdr"] for r in pl.sessions.values() if pl.is_live(r) and (r.get("herdr") or {}).get("locked") == FIRST_THERE]
        due = any(s["terminal"] in owners and owner_gone(owners[s["terminal"]]) for s in spots)
    if due:
        sync_soon("the agent first in its terminal is gone")


def locked(rec, owner):
    """Why herdr may not name or move this session, '' when it may. herdr can't say who renamed a tab or moved it, so
    only an ordinary agent in a terminal it was the first to register in follows its tab: never a named agent, a lead,
    one whose space peerlink sets (the web UI, its spawn, a .peerlink), or a later session in someone's terminal, until
    that one is gone for good (owner_gone). A
    space the agent gave itself with /peerlink-spaces doesn't hold it: the tab outranks that.
    Called with the lock held."""
    if rec.get("declared"):
        return "it is a named agent"
    if owner != identity(rec):
        return FIRST_THERE
    if any(e.get("how") == "set" and e.get("agent") and e.get("agent") == rec.get("agent")
           for e in (pl.config.get("space_leads") or {}).values()):
        return "it leads a space"
    saved = rec.pop("herdr", None)  # where peerlink alone would put it
    rec.pop("_space", None)
    try:
        space, how, _ = pl.space_of(rec)
        lead = pl.leads(rec)
    finally:
        if saved is not None:
            rec["herdr"] = saved
        rec.pop("_space", None)
    if lead:
        return "it leads a space"
    if how == "agent" and pl.agent_placed_by(rec.get("agent")) == "self" and not pl.agent_file(rec):
        return ""  # it moved itself (/peerlink-spaces): its herdr tab outranks that
    if how != "default":
        return f"its space, {space}, is set in peerlink"
    return ""


def tell_once(addr, want, why, title, body):
    if (addr, want, why) not in _told:
        _told.add((addr, want, why))
        herdr_notify(title, body)


def apply_name(rec, addr, want, cause):
    """Name rec as herdr says, or keep its name and say why not. want '' gives it back its own name. The herdr name it
    gives up stays its own for NAME_HOLD_S. Called with the lock held."""
    have = rec.get("herdr_name") or ""
    if want == have:
        return
    why = why_not(rec, want) if want else ""
    if why:
        tell_once(addr, want, why, f"peerlink kept the name {pl.display_name(rec)}", f"Not {want}: {why}.")
        pl.log("herdr", "agent", rec["id"], "not named", want, "-", why, "- herdr event:", cause)
        return
    was = pl.display_name(rec)
    if have and have.lower() != want.lower():
        holds = pl.config.setdefault("name_holds", {})
        # closed: its tab went, nobody renamed it (take_over). It was in that tab's space until then.
        closed = {} if want else {"closed": True, "space": (pl.agents.get(rec.get("agent") or "") or {}).get("space")}
        holds[have.lower()] = {"agent": identity(rec), "until": time.time() + pl.NAME_HOLD_S, **closed}
    if want:
        rec["herdr_name"] = want
    else:
        rec.pop("herdr_name", None)
    if want:
        pl.take_named_mail(rec)
    pl.log("herdr", "agent", rec["id"], "named", pl.display_name(rec), "was", was, "- herdr event:", cause)
    pl.agent_seen(rec)


RESUMING_S = 600  # how long after your Yes the agents resumed after a reboot may still be starting
CAME_UP_S = 120  # how long after an agent was made its first herdr tab still says what it was started as


def place(doc, cause=""):
    """Put every live session that runs in a herdr tab in that tab's space and give it the tab's name (see above),
    unless it's locked: then it keeps peerlink's values and herdr gets a notice. A session's herdr space is the one
    its tab was in when it was first placed: a later move of the tab, which anyone with hc can make, moves no one."""
    tabs = herdr_adapter.tabs_of(doc)
    spaces = {str(raw.get("id")): raw for raw in (doc or {}).get("spaces") or [] if isinstance(raw, dict)}
    where = {}  # address -> (tab, pane)
    for tab in tabs:
        for pane in tab["panes"]:
            where.setdefault(pane["terminal"], (tab, pane))
    with pl.lock:
        live = [r for r in pl.sessions.values() if pl.is_live(r)]
    found = {}
    for rec in live:
        addr = find_terminal(rec, where)
        if addr:
            found[rec["id"]] = (addr, terminal_info(addr))
    with pl.lock:
        slots = pl.config.setdefault("herdr_slots", {})
        owners = pl.config.setdefault("herdr_owners", {})  # address -> the identity of the first session in it
        before = json.dumps([slots, owners], sort_keys=True)
        for gone in [a for a in slots if a not in where]:
            slots.pop(gone)
        for gone in [a for a in owners if a not in where]:
            owners.pop(gone)
        by_tab, wants, came_up, before_it = {}, [], set(), {}
        for rec in live:
            if rec["id"] not in pl.sessions:
                continue
            addr, info = found.get(rec["id"], ("", {}))
            if not addr:
                old = rec.pop("herdr", None)
                if old is not None:
                    rec.pop("_space", None)
                    if old.get("space"):
                        pl.log("herdr", "agent", rec["id"], "left herdr space", old["space"], "- herdr event:", cause)
                    if not old.get("locked"):
                        apply_name(rec, "", "", cause)
                continue
            tab, pane = where[addr]
            owner = owners.setdefault(addr, identity(rec))
            old = rec.get("herdr") or {}
            if owner != identity(rec) and owner_gone(owner):
                before_it[rec["id"]] = str((pl.agents.get(owner) or {}).get("name") or "").lower()
                pl.log("herdr", "agent", rec["id"], "is the first in terminal", addr, "now:", owner, "is gone - herdr event:", cause)
                owner = owners[addr] = identity(rec)
                if old.get("locked") == FIRST_THERE:
                    old = {}  # placed as if first seen now
            why = locked(rec, owner)
            # A new agent's first sight in a terminal of its own: the name there now is the one it was started under.
            # One placed again after a daemon restart isn't new, and its tab may have been renamed since.
            if not old and owner == identity(rec) and time.time() - (pl.agents.get(rec.get("agent") or "") or {}).get("created", 0) < CAME_UP_S:
                came_up.add(rec["id"])
            home = old.get("home", "" if why else tab["space"])
            if home and home != tab["space"] and old.get("tab_space") != tab["space"]:
                tell_once(addr, tab["space"], "moved", f"peerlink kept {pl.display_name(rec)} in its space",
                          "Moving a tab doesn't move its agent: change its space in the peerlink web UI.")
                pl.log("herdr", "agent", rec["id"], "stays in its space: its tab moved to herdr space", tab["space"],
                       "- herdr event:", cause)
            space = linked_space(herdr_ref(spaces.get(home) or {"id": home})) if home else ""
            spot = {"terminal": addr, "tab": tab["tab"], "tab_space": tab["space"], "home": home, "space": space,
                    **({"locked": why} if why else {})}
            if old.get("space", "") != space:
                pl.log("herdr", "agent", rec["id"], "space", space or "(peerlink's)", "was", old.get("space") or "(peerlink's)",
                       "- herdr event:", cause)
            if old != spot:
                rec["herdr"] = spot
                rec.pop("_space", None)
            own = own_name(pane, info)
            if own:
                wants.append((rec, addr, own, why))
            else:
                by_tab.setdefault(tab["tab"], []).append((rec, addr, tab, info, why))
        for tab_id, members in by_tab.items():
            # The first unnamed Claude terminal in a tab goes by the tab's name, the next by name-2 and so on. A number
            # stays with its terminal: closing one renumbers none of the others.
            mine = {a: s["n"] for a, s in slots.items() if s.get("tab") == tab_id}
            order = [p["terminal"] for p in members[0][2]["panes"]]
            members = sorted(members, key=lambda m: order.index(m[1]))
            # A tab name the agents in it can't take refuses tab-2, tab-3 too: naming a tab `tools` must not make a
            # `tools-2` beside the live tools. One of them going by it already is fine.
            base = members[0][2]["name"]
            ours = base and any(pl.display_name(m[0]).lower() == base.lower() for m in members)
            base_why = "" if not base or ours else why_not(members[0][0], base)
            for rec, addr, tab, info, why in members:
                if addr not in mine:
                    n = next(i for i in range(1, 1000) if i not in mine.values())
                    mine[addr] = n
                    slots[addr] = {"tab": tab_id, "n": n}
                n = mine[addr]
                label = str((info.get("labels") or {}).get("peerlink.agent") or "")
                if n > 1 and base_why and not why:
                    why = f"the tab's name: {base_why}"
                wants.append((rec, addr, (tab["name"] if n == 1 else f"{tab['name']}-{n}") if tab["name"] else label, why))
        for rec, addr, want, why in wants:
            # Started again in its terminal, it asks for the name of the one before it however late that one is gone.
            if want and (rec["id"] in came_up or before_it.get(rec["id"]) == want.lower()):
                pl.note_ask(rec, want)
            if not why and want and pl.must_wait(rec, want):
                continue  # take_over_names gives it the name once the agent that has it has ended
            if not why:
                apply_name(rec, addr, want, cause)
            elif want and want != (rec.get("herdr_name") or "") and want.lower() != pl.display_name(rec).lower():
                tell_once(addr, want, why, f"peerlink kept the name {pl.display_name(rec)}", f"Not {want}: {why}.")
                if (addr, want, "logged") not in _told:
                    _told.add((addr, want, "logged"))
                    pl.log("herdr", "agent", rec["id"], "keeps its name, not", want, "-", why, "- herdr event:", cause)
        if json.dumps([slots, owners], sort_keys=True) != before:
            pl.save_config()
        pl.note_lone_leads()


def sync_doc(doc, cause=""):
    """The herdr-app document changed (or a session registered): bring spaces, placements and names in line."""
    if not pl.config.get("herdr_first") or doc is None:
        return
    with _sync_lock:
        pl.herdr_doc[0] = doc
        keyed = confirmed_keys(doc)
        with pl.lock:
            sync_spaces(doc, cause, keyed)
        place(doc, cause)


def confirmed_keys(doc):
    """{session id: hc address} for each live session whose terminal key names a terminal in a herdr tab that hc says
    runs its process (runs_in): asked before the spaces sync, without the lock, so a lead's herdr space links on the
    sync that first sees it. hc's answers are cached (terminal_info), and place() asks the same."""
    where = {pane["terminal"] for tab in herdr_adapter.tabs_of(doc) for pane in tab["panes"]}
    with pl.lock:
        live = [(r["id"], dict(r)) for r in pl.sessions.values() if pl.is_live(r) and r.get("terminal")]
    out = {}
    for sid, rec in live:
        addr = hc_address(rec.get("terminal") or "")
        if addr in where and runs_in(rec, addr):
            out[sid] = addr
    return out


def doc_changed(doc, cause=""):
    """The adapter read the document: sync, without letting a failure end the adapter's stream."""
    try:
        sync_doc(doc, cause)
    except Exception as err:
        pl.log("herdr", "sync failed:", repr(err))


def sync_soon(why="a session registered"):
    """A session registered: place it from the last document, in the background (it may ask hc and ps)."""
    if not pl.config.get("herdr_first") or pl.herdr_doc[0] is None:
        return

    def run():
        try:
            sync_doc(pl.herdr_doc[0], why)
        except Exception as err:  # a sync must never take the daemon down
            pl.log("herdr", "sync failed:", repr(err))

    threading.Thread(target=run, name="herdr-sync", daemon=True).start()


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
    with _herdr_start:  # the reaper and a config save can both get here
        if pl.herdr_started[0]:
            return
        pl.herdr_started[0] = True
    _herdr_tried[0] = time.time()
    stream, reader = herdr_adapter.HcConnect([hc, "connect"]), herdr_adapter.HcConnect([hc, "connect"])
    adapter = herdr_adapter.HerdrAdapter(stream, on_space=note_herdr_space, on_agent=note_herdr_agent, on_doc=doc_changed,
                                         reader=reader)

    def run():
        try:
            adapter.run()
        except Exception as err:  # the stream ending, or hc failing, must not stop the daemon
            pl.log("herdr", "adapter stopped:", repr(err))
        finally:
            stream.close()
            reader.close()
            pl.herdr_started[0] = False  # the reaper (herdr_retry), a config save or a restart tries again

    threading.Thread(target=run, name="herdr", daemon=True).start()
    if not _ticking[0]:
        _ticking[0] = True
        threading.Thread(target=tick_tree, name="herdr-tree", daemon=True).start()


TREE_TICK_S = 2
_ticking = [False]


def tick_tree():
    """While herdr_first is on, read nesting asked for in herdr and write the tree file every few seconds, so a
    nesting made either side shows on the other within seconds rather than at the next reap. Cheap when nothing
    changed: a stat of shared.json and a compare of the tree's text."""
    while True:
        time.sleep(TREE_TICK_S)
        if not pl.config.get("herdr_first"):
            continue
        try:
            write_herdr_tree()
        except Exception as err:  # never let the tick die
            pl.log("herdr", "tree tick failed:", repr(err))


HERDR_RETRY_S = 60
_herdr_tried = [0.0]
_herdr_start = threading.Lock()


def herdr_retry(now):
    """Start the adapter again when herdr_first is on and it has stopped (hc restarted or wasn't up yet), once a
    minute at most."""
    if pl.config.get("herdr_first") and not pl.herdr_started[0] and now - _herdr_tried[0] >= HERDR_RETRY_S:
        start_herdr()


def lead_terminal(terminal_key):
    """The hc address of the terminal a lead runs in, when its terminal key ('hc:t7@123') still names a live terminal
    running that shell; '' otherwise (hc hands an ended terminal's address to the next one)."""
    addr, pid = hc_address(terminal_key), key_pid(terminal_key)
    if not addr or not pid:
        return ""
    info = hc_terminal(addr)
    return addr if info.get("state") == "live" and int(info.get("pid") or 0) == pid else ""


# A hire's herdr terminal once its agent is gone. hc removes it when its program exits (hc run --rm), but the herdr
# app marks the terminals it shows `keep`, so after hc restarts one whose agent had exited comes back as a bare shell
# under the hire's name, and nothing ever ends it. close_spent_hires ends those, and only those: peerlink started it
# (its peerlink.spawn label), no agent from that spawn is live, the spawn is older than SPENT_IDLE_S, the program in
# front is a shell (never claude, never something the person runs in it), and it looked the same SPENT_IDLE_S ago.
SPENT_EVERY_S = 300
SPENT_IDLE_S = 600
SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ksh", "tcsh", "csh", "nu", "pwsh", "powershell", "cmd"}
_spent = {}  # hc address -> (first seen spent, its fingerprint then)
_spent_last = [0.0]


def _prog(path):
    """A program's bare name, any OS: 'C:\\x\\pwsh.exe' -> 'pwsh', '-zsh' -> 'zsh', 'run-claude.cmd' -> 'run-claude'."""
    prog = re.split(r"[\\/]", str(path or ""))[-1].lstrip("-").lower()
    return re.sub(r"\.(exe|cmd|bat|ps1)$", "", prog)


def _launched(argv):
    """The program an argv runs, past an `env [-opts] NAME=value ...` in front of it (declared_argv adds one)."""
    argv = [str(a) for a in argv or []]
    if argv and _prog(argv[0]) == "env":
        argv = argv[1:]
        while argv and (argv[0].startswith("-") or re.match(r"[A-Za-z_][A-Za-z0-9_]*=", argv[0])):
            argv = argv[2:] if argv[0] in ("-u", "--unset", "-C", "--chdir") else argv[1:]
    return argv[0] if argv else ""


def _wrapper():
    """The bare name of the PEERLINK_CLAUDE wrapper, '' when none is set or it is claude itself."""
    name = _prog(os.environ.get("PEERLINK_CLAUDE") or "")
    return "" if name in ("claude", "node") else name


def _shell_in_front(t):
    """Nothing but a shell is left in front: a shell, the PEERLINK_CLAUDE wrapper that started claude through one
    (Windows: pwsh -NoExit), or a foreground hc can't name (Windows hc often reports none). Never claude, never
    another program someone runs there."""
    fg = t.get("foreground") or {}
    argv = fg.get("argv") or []
    if not argv:
        return True
    prog = _prog(_launched(argv))
    return prog in SHELLS or bool(_wrapper()) and prog == _wrapper()


def spent_hires(now):
    """The addresses of hire terminals to close now (see close_spent_hires); remembers the ones seen spent once."""
    hc = pl.find_hc()
    if not hc:
        return []
    try:
        r = subprocess.run([hc, "ls", "--json"], timeout=10, capture_output=True, text=True)
        terms = (json.loads(r.stdout).get("terminals") or []) if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return []
    seen, close = set(), []
    for item in terms:
        address = item.get("address") or ""
        if not address or item.get("state") != "live":
            continue
        t = pl.hc_terminal(address)
        sid = (t.get("labels") or {}).get("peerlink.spawn") or ""
        if not sid or t.get("state") != "live" or not _shell_in_front(t):
            continue
        with pl.lock:
            sp = pl.spawns.get(sid) or {}
            # Only this daemon's own hire, in the very terminal it was started in: hc also lists terminals of other
            # machines, whose spawn ids are their daemon's, not ours.
            if not sp or sp.get("hc") != address:
                continue
            if pl.agent_session(pl.spawn_agent(sp)) or now - (sp.get("updated") or 0) < SPENT_IDLE_S:
                continue
            if agent_in(t, now):
                continue  # an agent still reports from it, whatever runs in front
        mark = (t.get("pid"), (t.get("foreground") or {}).get("pid"), t.get("turn"), t.get("status_ms"))
        seen.add(address)
        first = _spent.get(address)
        if not first or first[1] != mark:
            _spent[address] = (now, mark)
        elif now - first[0] >= SPENT_IDLE_S:
            close.append((address, sid, t.get("name") or ""))
    for address in [a for a in _spent if a not in seen]:
        _spent.pop(address)
    return close


def close_spent_hires(now):
    """End and remove hire terminals left as bare shells; the herdr app drops their tabs with them. Every SPENT_EVERY_S,
    outside the daemon lock (it asks hc, which can be slow)."""
    if now - _spent_last[0] < SPENT_EVERY_S:
        return
    _spent_last[0] = now
    hc = pl.find_hc()
    for address, sid, name in spent_hires(now):
        try:
            subprocess.run([hc, "kill", address], timeout=10, capture_output=True, text=True)
            subprocess.run([hc, "rm", address], timeout=10, capture_output=True, text=True)
        except (OSError, subprocess.SubprocessError):
            continue
        _spent.pop(address, None)
        pl.log("herdr", "closed", address, name, "of spawn", sid + ": its agent is gone and only a shell was left")


def agent_in(t, now=None):
    """Whether a live agent runs in this hc terminal: its terminal key names it, or its process is the terminal's.
    Called with the lock held."""
    address = t.get("address") or ""
    pids = {int(p) for p in (t.get("pid"), (t.get("foreground") or {}).get("pid")) if p}
    return any((address and hc_address(r.get("terminal")) == address) or (r.get("pid") and int(r["pid"]) in pids)
               for r in pl.sessions.values() if pl.is_live(r, now))


# A worker's own terminal once its retire is complete. hc run --rm removes it when claude exits, unless the launch
# keeps a shell open after it (Windows: PEERLINK_CLAUDE as a pwsh -NoExit wrapper), and then nothing would. So once a
# retired worker's session is gone, its terminal is ended and removed: only the address its spawn was started in, only
# while hc still labels it with that spawn, and never while any agent is live in it or from the spawn.
RETIRE_CLOSE_WAIT_S = 5  # claude ends on its own first; hc --rm then takes the terminal itself where it can


def retired_hires(rec):
    """The retired worker spawns whose terminal may be closed now that this session is gone. Called with the lock held."""
    sid, aid = rec.get("id") or "", rec.get("agent") or ""
    return [sp["id"] for sp in pl.spawns.values()
            if sp.get("worker") and sp.get("status") == "retired" and sp.get("hc") and not sp.get("hc_closed")
            and ((sid and sp.get("agent_id") == sid) or (aid and pl.spawn_agent(sp) == aid))]


def _retired_still(spawn_id, now=None):
    """The spawn, while its terminal may still be closed: a retired worker with no agent live. Lock held."""
    sp = pl.spawns.get(spawn_id) or {}
    if not sp.get("worker") or sp.get("status") != "retired" or not sp.get("hc") or sp.get("hc_closed"):
        return None
    aid = pl.spawn_agent(sp)
    if (aid and pl.agent_session(aid)) or any(r.get("id") == sp.get("agent_id") and pl.is_live(r, now) for r in pl.sessions.values()):
        return None
    return sp


def close_retired_hire(spawn_id, wait=time.sleep):
    """End and remove a retired worker's terminal, whatever runs in it, once its session is gone (see above). Run in a
    thread: it waits RETIRE_CLOSE_WAIT_S and asks hc, outside the daemon lock."""
    wait(RETIRE_CLOSE_WAIT_S)
    hc = pl.find_hc()
    with pl.lock:
        sp = _retired_still(spawn_id)
        address = sp.get("hc") if sp else ""
    if not hc or not address:
        return
    t = pl.hc_terminal(address)
    if not t or t.get("address") != address or (t.get("labels") or {}).get("peerlink.spawn") != spawn_id:
        return  # already gone (hc --rm took it), or the address is another terminal's now
    with pl.lock:
        # Looked at again: the lock was let go while hc answered.
        if not _retired_still(spawn_id) or agent_in(t):
            return
    try:
        subprocess.run([hc, "kill", address], timeout=10, capture_output=True, text=True)
        subprocess.run([hc, "rm", address], timeout=10, capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError) as err:
        pl.log("herdr", "couldn't close", address, "of retired spawn", spawn_id + ":", repr(err))
        return
    with pl.lock:
        sp = pl.spawns.get(spawn_id)
        if sp:
            sp["hc_closed"] = time.time()
            pl.save_spawns()
    pl.log("herdr", "closed", address, t.get("name") or "", "of spawn", spawn_id + ": its worker retired")


def name_herdr_tab(tab, name):
    """Name a hire's tab in the herdr app, once the app has taken the terminal in. Best effort: without the app
    running the tab just keeps its number. With herdr_first on too: the tab then names the agent by the same name,
    and place() takes a tab name an agent already goes by without a notice."""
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


# ~/.peerlink/herdr-tree.json: what the herdr app's agent list shows beside each terminal (the peerlink-agents mod
# reads it): models {terminal address: [model, effort]}, e.g. ["Opus 5.5", "med"], and names {address: peerlink name}.
# Written only while hc is installed, and only when it changes.
EFFORT_TAGS = {"low": "low", "medium": "med", "high": "high", "xhigh": "xhigh", "max": "max"}
_tree_text = [""]


def model_tag(model, effort=None):
    """[model, effort] as an agent's row shows them: "Sonnet 5.5", "med". A model peerlink can't name, or none,
    gives None; an effort it doesn't know is left off."""
    m = re.search(r"(opus|sonnet|haiku|fable)(?:[-_ ]?(\d+)(?:[-.](\d+))?)?", str(model or "").lower())
    if not m:
        return None
    label = m.group(1).capitalize() + (" " + m.group(2) + ("." + m.group(3) if m.group(3) else "") if m.group(2) else "")
    return [label, EFFORT_TAGS.get(str(effort or "").lower(), "")]


def herdr_tree():
    """The tree file's content from the live sessions in hc terminals. Called with the lock held."""
    models, names = {}, {}
    for r in pl.sessions.values():
        addr = hc_address(r.get("terminal") or "")
        if not addr or not pl.is_live(r):
            continue
        names[addr] = pl.display_name(r)
        tag = model_tag(r.get("model"), r.get("effort"))
        if tag:
            models[addr] = tag
    refused = {hid: r for hid, r in _nest_refused.items() if herdr_space_ref(hid)[1] is not None}
    return {"models": dict(sorted(models.items())), "names": dict(sorted(names.items())), "parents": herdr_parents(),
            **({"refused": dict(sorted(refused.items()))} if refused else {})}


def herdr_parents():
    """herdr space id -> its parent's herdr space id, for each herdr-linked space whose parent (as peerlink shows it)
    is linked on the same machine too. The herdr app's spaces list nests by it. Called with the lock held."""
    out = {}
    for space, refs in (pl.config.get("space_refs") or {}).items():
        parent = pl.space_parent(space)
        if not parent or parent == space:
            continue
        theirs = {r.get("machine"): r["id"] for r in pl.space_refs(parent) if r.get("source") == HERDR}
        for r in refs:
            if r.get("source") == HERDR and theirs.get(r.get("machine")):
                out[r["id"]] = theirs[r["machine"]]
    return dict(sorted(out.items()))


# -- Nesting asked for in the herdr app ----------------------------------------------------------------------------
#
# The herdr app has no nesting of its own. Its spaces list (herdr-mods, peerlink-spaces) asks for one by setting
# the shared key peerlink.nest: {herdr space id: {"parent": herdr space id or null for the top level, "at": ms}}.
# herdr-app saves shared state to shared.json; the reaper reads it when it changes, applies each request newer than
# the last one applied (herdr_nest_at) to space_parents, and the tree file carries the result back. peerlink stays
# the source of truth: a request it refuses changes nothing and the list keeps showing peerlink's nesting.

NEST_KEY = "peerlink.nest"
NEST_MAX_AGE_S = 600  # an older request (a shared.json left from long ago) is never replayed
NEST_SKEW_S = 60  # a request stamped further ahead is dropped: it would raise herdr_nest_at and block every later one
_nest_seen = [None]  # (mtime, size) of shared.json last read
# Nests refused lately, for the spaces list to show why the space stayed put: {herdr space id: {"why", "parent", "at"}},
# "at" being the request's own stamp (ms) so the list matches it to its drop. Kept until that space's next nest from
# herdr applies (in memory: a daemon restart forgets it).
_nest_refused = {}


def herdr_space_ref(hid):
    """(space, ref) for the herdr space id hid, from the spaces linked to herdr; ('', None) when none is."""
    for space, refs in (pl.config.get("space_refs") or {}).items():
        for r in refs:
            if r.get("source") == HERDR and r.get("id") == hid:
                return space, r
    return "", None


def walled_at(space):
    """The lead_only_spaces space that `space` is, or sits inside (by space_parents), else ''. Called with the lock held."""
    walled = {pl.clean_space(x) for x in str(pl.config.get("lead_only_spaces") or "").split(",")} - {""}
    seen = set()
    while space and space not in seen:
        if space in walled:
            return space
        seen.add(space)
        space = pl.space_parent(space)
    return ""


def nest_refusal(space, ref, parent, pref):
    """Why herdr may not put `space` inside `parent` ('' for the top level), '' when it may. Called with the lock held.
    A nest asked in herdr counts as one set in the web UI, for any space linked on this machine (herdr-first): only
    another machine's space, a loop, or a move into or out of a lead_only_spaces space is refused. Those spaces keep
    their own lead's say over hires, so only the web UI moves them."""
    if not space or ref is None:
        return "that herdr space isn't linked to a peerlink space"
    if ref.get("machine") != pl.HOSTNAME:
        return f"the {space} space is on {ref.get('machine')}: its own machine nests it"
    wall = walled_at(space)
    if wall:
        return (f"{space} is a lead-only space" if wall == space else f"{space} sits inside {wall}, a lead-only space") + \
            ", so only the peerlink web UI moves it"
    if parent:
        if pref is None:
            return "the space to nest it under isn't linked to a peerlink space"
        if pref.get("machine") != ref.get("machine"):
            return "spaces on different machines can't be nested"
        wall = walled_at(parent)
        if wall:
            return (f"{parent} is a lead-only space" if wall == parent else f"{parent} sits inside {wall}, a lead-only space") + \
                ", so only the peerlink web UI nests spaces in it"
        seen, p = {space}, parent
        while p:
            if p in seen:
                return f"{parent} sits inside {space} already" if p == space else f"{parent} is in a loop of spaces"
            seen.add(p)
            p = pl.space_parent(p)
    return ""


def nest_from_herdr(hid, parent_hid, at=None):
    """Apply one nesting asked for in herdr: herdr space hid inside parent_hid (None: the top level). Logged either
    way; a refusal is shown in herdr each time, with why, since each request is one drop and is read once. True when
    space_parents changed. Called with the lock held."""
    space, ref = herdr_space_ref(hid)
    parent, pref = herdr_space_ref(parent_hid) if parent_hid else ("", None)
    if parent_hid and parent == space:
        why = "a space can't sit inside itself"
    else:
        why = nest_refusal(space, ref, parent, pref)
    if why:
        pl.log("herdr", "nest refused:", space or hid, "->", parent or parent_hid or "(top)", "-", why)
        herdr_notify(f"peerlink kept {space or 'the space'} where it was", f"Not nested: {why}.")
        _nest_refused[hid] = {"why": why, "parent": parent_hid or None, "at": at if at is not None else time.time() * 1000}
        return False
    _nest_refused.pop(hid, None)
    parents = pl.config.setdefault("space_parents", {})
    if space in parents and parents[space] == parent:
        _nest_asking.pop(hid, None)
        return False
    if occupied(space):
        ask_nest(hid, parent_hid, space, parent, at)
        return False
    _nest_asking.pop(hid, None)
    parents[space] = parent
    pl.log("herdr", "parent", space, "->", parent or "(top)", "- asked in herdr")
    return True


# Nests from herdr waiting on your answer on screen: {herdr space id: the request's stamp}. A later request for the
# same space replaces it, and the earlier answer then applies nothing.
_nest_asking = {}


def occupied(space):
    """Whether `space`, or a space inside it, has a lead or a live agent. space_parents decides which lead's hires
    skip your approval (nested_in), and any process of yours can write herdr's shared.json, so moving such a space
    from herdr is asked on screen. An empty leadless one moves at once. Called with the lock held."""
    def inside(s):
        seen = set()
        while s and s not in seen:
            if s == space:
                return True
            seen.add(s)
            s = pl.space_parent(s)
        return False
    led = {s for s in (pl.config.get("space_leads") or {}) if pl.space_lead(s)[0]}
    live = {pl.space_of(r)[0] for r in pl.sessions.values() if pl.is_live(r)}
    return any(inside(s) for s in led | live)


def lead_above(space):
    """(space, lead name) of the nearest space at or above `space` that has a lead, stopping at a lead_only_spaces
    wall (nested_in stops there too); ('', '') when none. Called with the lock held."""
    seen = set()
    while space and space not in seen:
        folder = pl.space_lead(space)[0]
        if folder:
            rec = pl.lead_rec(space)
            return space, (pl.display_name(rec) if rec else pl.folder_name(folder))
        if walled_at(space) == space:
            break
        seen.add(space)
        space = pl.space_parent(space)
    return "", ""


def nest_question(space, parent):
    """What the screen asks before a herdr nest moves an occupied space. Called with the lock held."""
    if not parent:
        return (f"herdr asks to move the {space} space to the top level, out of {pl.space_parent(space) or 'its parent'}. "
                f"Leads above it then no longer start agents in {space} without asking you.")
    above, lead = lead_above(parent)
    gives = (f"{lead}, the lead of {above}, can then start agents in {space} without asking you, and sees it."
             if lead else f"No lead above {parent} gains a say over {space} now; a lead set there later would.")
    return f"herdr asks to nest the {space} space inside {parent}. {gives}"


def ask_nest(hid, parent_hid, space, parent, at):
    """Ask on screen, in the background (the lock is held), before an occupied space moves; apply it on yes, checked
    again then. Called with the lock held."""
    at = at if at is not None else time.time() * 1000
    if _nest_asking.get(hid) == at:
        return
    _nest_asking[hid] = at
    question = nest_question(space, parent)
    pl.log("herdr", "nest asked on screen:", space, "->", parent or "(top)")
    start_thread(answer_nest, hid, parent_hid, at, question)


def start_thread(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def answer_nest(hid, parent_hid, at, question):
    yes, why = pl.confirm_on_screen(question, "Nest it")
    with pl.lock:
        if _nest_asking.get(hid) != at:
            return  # a later drop for this space replaced it
        _nest_asking.pop(hid, None)
        space, ref = herdr_space_ref(hid)
        parent, pref = herdr_space_ref(parent_hid) if parent_hid else ("", None)
        if yes:
            why = "a space can't sit inside itself" if parent_hid and parent == space else nest_refusal(space, ref, parent, pref)
        else:
            why = f"not confirmed on screen ({why})"
        if why:
            pl.log("herdr", "nest refused:", space or hid, "->", parent or parent_hid or "(top)", "-", why)
            herdr_notify(f"peerlink kept {space or 'the space'} where it was", f"Not nested: {why}.")
            _nest_refused[hid] = {"why": why, "parent": parent_hid or None, "at": at}
            return
        _nest_refused.pop(hid, None)
        pl.config.setdefault("space_parents", {})[space] = parent
        pl.log("herdr", "parent", space, "->", parent or "(top)", "- asked in herdr, confirmed on screen")
        pl.save_config()
    pl.forget_spaces()


def read_nest_requests(now=None):
    """Apply the nesting requests in herdr-app's shared state that are new since the last read. Nothing while
    herdr_first is off."""
    if not pl.config.get("herdr_first"):
        return
    path = os.path.join(herdr_app_home(), "shared.json")
    try:
        st = os.stat(path)
    except OSError:
        return
    if _nest_seen[0] == (st.st_mtime, st.st_size):
        return
    _nest_seen[0] = (st.st_mtime, st.st_size)
    try:
        with open(path) as f:
            asked = (json.load(f) or {}).get(NEST_KEY) or {}
    except (OSError, ValueError, AttributeError):
        return
    if not isinstance(asked, dict):
        return
    now = time.time() if now is None else now
    with pl.lock:
        done = float(pl.config.get("herdr_nest_at") or 0)
        todo = []
        for hid, req in asked.items():
            if not isinstance(req, dict) or not isinstance(req.get("at"), (int, float)):
                continue
            at, parent = float(req["at"]), req.get("parent")
            if at > done and now - NEST_MAX_AGE_S < at / 1000 < now + NEST_SKEW_S and (parent is None or isinstance(parent, str)):
                todo.append((at, str(hid), parent or None))
        if not todo:
            return
        for at, hid, parent in sorted(todo):
            nest_from_herdr(hid, parent, at)
        pl.config["herdr_nest_at"] = max(at for at, _, _ in todo)
        pl.save_config()


def write_herdr_tree():
    if not pl.find_hc():
        return
    try:
        read_nest_requests()
    except Exception as err:  # a bad request must never stop the tree being written
        pl.log("herdr", "nest requests failed:", repr(err))
    with pl.lock:
        text = json.dumps(herdr_tree(), sort_keys=True, indent=1) + "\n"
    if text == _tree_text[0]:
        return
    path = os.path.join(pl.HOME, "herdr-tree.json")
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, path)
        _tree_text[0] = text
    except OSError:
        pass
