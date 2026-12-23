"""Limits: what one agent may do through peerlink, set where it is launched and enforced here.

A launcher sets PEERLINK_LIMITS to a JSON object, and the agent's plugin shows it when it registers:

    PEERLINK_LIMITS='{"peer": "a12", "summary": false}'

    peer     the one agent it may message, by agent id. Left out: none.
    summary  whether it may show peers a summary of its work. Left out: no.

They belong to the agent, not to one session: kept in its record, they hold through a /clear, a resume, a restart of
the daemon and any start the daemon makes of it. A launch can only tighten them; you loosen or remove them, in the web
UI. A limited agent may do what allowed() lists and nothing else, so a route added later is closed to it until it is
named there.

What this doesn't stop: a process that can read this machine's key file and call the daemon as someone else.

Called by router.route (gate, begin, settle, view), peerlinkd.send (answers) and the web UI's route (set_by_user).
"""

import json
import os
import re

import peerlinkd as pl

VERSION_LIKE = re.compile(r"[A-Za-z0-9._-]{1,24}")
TERMINAL_LIKE = re.compile(r"(?:hc|tmux|tty):[A-Za-z0-9_./:%@-]{1,120}")


def parse(value):
    """The limits in what a launcher set: {"peer", "summary"}, or None for none. ValueError on anything it doesn't
    know: a limit that was mistyped must not start an agent without it."""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError("PEERLINK_LIMITS isn't JSON") from None
    if not isinstance(value, dict):
        raise ValueError("PEERLINK_LIMITS is a JSON object, such as {\"peer\": \"a12\", \"summary\": false}")
    unknown = sorted(str(k)[:40] for k in value if k not in ("peer", "summary"))
    if unknown:
        raise ValueError(f"PEERLINK_LIMITS has no {', '.join(unknown)}: it takes peer and summary")
    peer, summary = value.get("peer", ""), value.get("summary", False)
    if not isinstance(peer, str) or (peer and not re.fullmatch(r"a[0-9]{1,12}", peer)):
        raise ValueError("PEERLINK_LIMITS: peer is an agent's id, such as a12")
    if not isinstance(summary, bool):
        raise ValueError("PEERLINK_LIMITS: summary is true or false")
    return {"peer": peer, "summary": summary}


def tighten(*limits):
    """The limits that keep to every one given (None: no limits); the first one's peer wins over another's."""
    limits = [x for x in limits if x]
    if not limits:
        return None
    return {"peer": "" if any(not x["peer"] for x in limits) else limits[0]["peer"], "summary": all(x["summary"] for x in limits)}


def of(sid):
    """A session's limits, or None. Called with the lock held."""
    return (pl.agents.get((pl.sessions.get(sid) or {}).get("agent") or pl.agent_of.get(sid) or "") or {}).get("limits")


def shown(lim):
    """Limits as the plugin and the web UI are told them, with the peer's name now. Called with the lock held."""
    return {**lim, "peer_name": (pl.agents.get(lim["peer"]) or {}).get("name", "")} if lim else None


# --- what a limited agent may call ---

def caller(h, method, q):
    """(session id, the ids that are it) when the caller is a limited agent, else ("", ()). Known by the secret it
    shows, on any route; else, for a key caller that shows none, by the session it says it is."""
    body = h.body() if method != "GET" else {}
    given = {str(s) for s in (h.headers.get("X-Peerlink-Secret"), q.get("secret", [""])[0], body.get("secret")) if s}
    hashes = {pl.secret_hash(s) for s in given}
    with pl.lock:
        mine = {sid for sid, s in pl.session_secrets.items() if s.get("hash") in hashes} if hashes else set()
        if not mine and h.key_ok():
            path = [p for p in h.path.split("?")[0].split("/") if p]
            named = [body.get("by"), body.get("from"), *(q.get(k, [""])[0] for k in ("by", "session", "exclude"))]
            # Any agent may mute another (sessions/<id>/config), so that names the other one, not the caller.
            named += [path[2]] if path[:2] == ["api", "sessions"] and len(path) > 2 and path[3:] != ["config"] else []
            mine = {s for s in named if isinstance(s, str) and s}
        hit = [sid for sid in mine if of(sid)]
        hit.sort(key=lambda s: s not in pl.sessions)
        return (hit[0], mine) if hit else ("", ())


def gate(h, rest, method, q):
    """(refusal, session id): the answer that refuses a limited agent's call, or None, and which session it is ('' for
    a caller with no limits). What its call may not carry is refused or taken out of the body here."""
    with pl.lock:
        any_limited = any(a.get("limits") for a in pl.agents.values())
    sid, mine = caller(h, method, q) if any_limited else ("", ())
    if not sid:
        return None, ""
    with pl.lock:
        lim = of(sid)
    body = h.body() if method != "GET" else {}
    why = allowed(rest or [], method, q, body, mine, lim)
    if why:
        pl.log("limits", sid, "refused:", method, "/".join(str(p) for p in (rest or [h.path]))[:80])
        return (403, {"error": why, "limited": True}), sid
    if method == "POST" and len(rest) == 3 and rest[2] == "heartbeat":
        h._body = upkeep(body, lim)
    elif rest == ["messages"]:
        h._body = {"from": body["from"], "secret": body.get("secret"), "to": lim["peer"], "text": body.get("text"),
                   "expects_reply": bool(body.get("expects_reply"))}
    elif method == "POST" and len(rest) == 3 and rest[2] == "retire":
        h._body = {"secret": body.get("secret")}
    return None, sid


NOT_ALLOWED = "this agent's launcher limited what it may do through peerlink, and this isn't part of it"


def allowed(rest, method, q, body, mine, lim):
    """Why a limited agent may not make this call; '' when it may. Everything it may do is listed here."""
    if rest == ["sessions"] and method == "POST":
        return ""  # registering: begin() and settle() keep its limits
    if rest == ["messages"] and method == "POST":
        return message_refused(body, mine, lim)
    if rest == ["peers"] and method == "GET":
        asker = q.get("exclude", [""])[0] or q.get("session", [""])[0]
        return "" if asker in mine else NOT_ALLOWED
    if rest[:1] == ["sessions"] and len(rest) in (2, 3) and rest[1] in mine:
        if len(rest) == 2 and method == "DELETE":
            return ""
        what = rest[2] if len(rest) == 3 and method == "POST" else ""
        if what in ("ack", "exiting"):
            return ""
        if what == "heartbeat":
            return "this agent may not set a summary" if not lim["summary"] and (body.get("summary") or body.get("headline")) else ""
        if what == "retire":
            return NOT_ALLOWED if body.get("agent") else ""
    return NOT_ALLOWED


def message_refused(body, mine, lim):
    """Why a limited agent may not send this; '' when it may: a plain message to its one peer, no more. What it may
    not add is refused, not dropped, so it never thinks it sent what it didn't."""
    if body.get("from") not in mine:
        return NOT_ALLOWED
    if not lim["peer"]:
        return "this agent may message no one"
    with pl.lock:
        name = (pl.agents.get(lim["peer"]) or {}).get("name", "")
    who = f"{name} ({lim['peer']})" if name else lim["peer"]
    extra = [k for k in body if k not in ("from", "from_name", "secret", "to", "text", "expects_reply")
             and body[k] not in (None, "", False, []) and not (k == "kind" and body[k] == "message")]
    if extra:
        return f"this agent sends plain messages to {who} only: to and text, with no {', '.join(str(k)[:40] for k in sorted(extra, key=str))}"
    to = body.get("to")
    if not isinstance(to, str) or to.strip().lower() not in {lim["peer"], name.lower()} - {""}:
        return f"this agent may message {who} only"
    return ""


def upkeep(b, lim):
    """What a limited agent's heartbeat may carry: what keeps the session alive and its messages arriving. Its branch,
    model and activity are text or signs others would see, so they are left out."""
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    kinds = {"secret": lambda v: isinstance(v, str), "marked": lambda v: isinstance(v, str), "busy": lambda v: isinstance(v, bool),
             "inbox": lambda v: isinstance(v, bool), "context": number, "wait": number, "reload_queued": number, "stuck": number,
             "ack": lambda v: isinstance(v, list), "holding": lambda v: isinstance(v, list),
             "messaging_socket": lambda v: isinstance(v, str), "messaging_token": lambda v: isinstance(v, str)}
    if lim["summary"]:
        kinds.update({k: lambda v: isinstance(v, str) for k in ("summary", "headline", "summary_kind")})
    return {k: b[k] for k, fits in kinds.items() if k in b and fits(b[k])}


PEER_FIELDS = ("id", "agent", "name", "host", "cwd", "repo", "branch", "summary", "headline", "summary_ts", "declared", "role",
               "space", "parent", "leads", "space_parent", "also", "busy", "busy_since", "stuck", "muted", "remote", "inside", "context")


def view(peer):
    """A peer as a limited agent sees it: who and where it is, without its messages and tasks."""
    return {k: peer[k] for k in PEER_FIELDS if k in peer}


def answers(sender, target):
    """Whether what `sender` says to `target` now answers something `target` asked it: a limited agent's answer names
    no message, and must still wake whoever waits for it. Called with the lock held."""
    is_of = lambda sid, rec: sid == rec["id"] or bool(rec.get("agent")) and pl.agent_of.get(sid) == rec["agent"]
    for m in reversed(pl.messages[-500:]):
        if is_of(m.get("from"), sender) and is_of(m.get("to"), target):
            return False
        if is_of(m.get("from"), target) and is_of(m.get("to"), sender) and m.get("expects_reply"):
            return True
    return False


# --- registering ---

def begin(sid, b):
    """What limits a registration comes with: those its launcher set and those already kept for the session, the one
    it continues or the one whose secret it shows. Takes out of `b` what a limited agent may not say of itself.
    Called with the lock held; ValueError when what the launcher set can't be read."""
    asked = parse(b.pop("limits", None))
    hashed = pl.secret_hash(b.get("secret"))
    same = [sid, b.get("succeeds"), *(s for s, v in pl.session_secrets.items() if hashed and v.get("hash") == hashed)]
    ids = [a for a in dict.fromkeys(pl.agent_of.get(s) for s in same if isinstance(s, str)) if a in pl.agents]
    kept = tighten(*(of(s) for s in same if isinstance(s, str)))
    was = next((pl.agents[a] for a in ids if pl.agents[a].get("limits")), None)
    if asked and any(lifted(pl.agents[a], asked, b.get("pid")) for a in ids):
        asked = None
    if asked or kept:
        plain(b, tighten(kept, asked), was)
    return {"asked": asked, "kept": kept}


def lifted(a, asked, pid):
    """Whether you changed what this same process was launched with: it says it again at every /clear, and that must
    not undo your change. A new launch sets its limits again."""
    was = a.get("limits_lifted") or {}
    return bool(pid) and was.get("pid") == pid and was.get("limits") == asked


def plain(b, lim, was):
    """Take out of a registration the text a limited agent could reach others with. Its name and folder are the
    launcher's: one that registers again keeps those it had, unless its process ended and this is a new launch."""
    for k in ("repo", "branch", "model", "headline", "had_name", *(() if lim["summary"] else ("summary",))):
        b.pop(k, None)
    for k, fits in (("plugin", VERSION_LIKE), ("terminal", TERMINAL_LIKE)):
        if not isinstance(b.get(k), str) or not fits.fullmatch(b[k]):
            b.pop(k, None)
    if isinstance(b.get("pid"), bool) or not isinstance(b.get("pid"), (int, type(None))):
        b.pop("pid")
    if was and (not b.get("pid") or b["pid"] == was.get("pid") or pl.pid_alive(was.get("pid"))):
        b.update(name=was.get("name"), had_name=was.get("name"), cwd=was.get("cwd", ""), agent=was.get("declared") or None)
    else:
        # The name is its folder's, as the plugin reads it, and the folder is one there is: nothing else.
        if not os.path.isdir(str(b.get("cwd") or "")):
            b.pop("cwd", None)
        b["name"] = os.path.basename(str(b.get("cwd") or "").replace("\\", "/").rstrip("/")) or "agent"


def of_names(*names):
    """The limits kept for agents a start is for, by name or id: a session started as one that runs elsewhere, or that
    gets a new id, is held to them too. Called with the lock held."""
    names = {str(n).strip().lower() for n in names if n}
    return tighten(*(a.get("limits") for a in pl.agents.values()
                     if a.get("limits") and names & {a["id"], str(a.get("name") or "").lower(), str(a.get("reg") or "").lower(), str(a.get("declared") or "").lower()}))


def take_on(rec, agent, old):
    """`agent` was started to take over from `old` (registry.note_ask): it is held to that one's limits, and its own.
    Called with the lock held; the caller saves the agents."""
    if old.get("limits"):
        agent["limits"] = tighten(old["limits"], agent.get("limits"))
        hide_summary(agent, rec)
        pl.log("limits", rec["id"], agent["id"], "takes on those of", old["id"])


def follow(old, before):
    """`old`'s limits were `before` until now: what got stricter holds at once for the agents started to take over from
    it, running or not. What you loosened on one of them stays loosened, and what is loosened on `old` is `old`'s alone.
    Called with the lock held; the caller saves the agents."""
    now = old.get("limits")
    if not now or now == before:
        return
    no_summary = not now["summary"] and (not before or before["summary"])
    no_peer = not now["peer"] and (not before or bool(before["peer"]))
    for a in [a for a in pl.agents.values() if (a.get("asked") or {}).get("of") == old["id"]]:
        was = a.get("limits")
        if not before or not was:
            lim = tighten(now, was) if not before or no_summary or no_peer else None
        else:
            # Another peer for `old` is another for the one that will be it, unless you gave that one its own.
            peer = now["peer"] if was["peer"] == before["peer"] and before["peer"] else was["peer"]
            lim = {"peer": "" if no_peer else peer, "summary": was["summary"] and not no_summary}
        if lim and lim != was:
            a["limits"] = lim
            hide_summary(a, *[r for r in pl.sessions.values() if r.get("agent") == a["id"]])
            pl.log("limits", a["id"], "follows those of", old["id"], json.dumps(lim))
            follow(a, was)


def hide_summary(agent, *recs):
    if not agent["limits"]["summary"]:
        for r in (agent, *recs):
            for k in ("summary", "headline", "summary_ts"):
                r.pop(k, None)


def settle(reg, rec, agent, started_as=None):
    """Keep a registering session's limits with the agent it turned out to be. Returns (limits, whether they come from
    before and not from this launch). Called with the lock held, before the agent's record is saved."""
    kept = tighten(agent.get("limits"), reg["kept"], started_as)
    asked = None if lifted(agent, reg["asked"], rec.get("pid")) else reg["asked"]
    lim = tighten(kept, asked)
    if not lim:
        return None, False
    if asked:
        agent["limits_launch"] = {"limits": asked, "pid": rec.get("pid")}
    before, agent["limits"] = agent.get("limits"), lim
    hide_summary(agent, rec)
    follow(agent, before)
    stored = bool(kept) and lim != asked
    pl.log("limits", rec["id"], agent["id"], "messages", lim["peer"] or "no one", "" if lim["summary"] else "and shows no summary",
           "(kept from before)" if stored else "(set at launch)")
    return lim, stored


# --- your change, in the web UI ---

def set_by_user(aid, body):
    """You loosen or remove a limited agent's limits. They hold until it is launched with limits again."""
    if "limits" not in body:
        return 400, {"error": "limits is required: null removes them"}
    try:
        lim = parse(body["limits"])
    except ValueError as err:
        return 400, {"error": str(err).replace("PEERLINK_LIMITS", "limits")}
    with pl.lock:
        a = pl.agents.get(aid)
        if not a:
            return 404, {"error": "no such agent"}
        if not a.get("limits"):
            return 409, {"error": "this agent has no limits: they are set where it is launched, with PEERLINK_LIMITS"}
        before = a.pop("limits")
        if a.get("limits_launch"):
            a["limits_lifted"] = a["limits_launch"]
        if lim:
            a["limits"] = lim
            follow(a, before)
        pl.save_agents()
        out = {"id": aid, "limits": shown(lim)}
    pl.log("limits", aid, "set in the web UI:", json.dumps(lim) if lim else "removed")
    return 200, out
