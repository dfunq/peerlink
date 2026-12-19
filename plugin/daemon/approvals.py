"""Approvals: your answer to a request to start an agent or to a rule an agent proposed, the buttons that ask for it,
and the worker cap and night guard that hold a hire back.

Moved out of peerlinkd.py unchanged. Daemon state and helpers are reached as pl.<name> (pl is the peerlinkd module),
so a test that patches peerlinkd still reaches this code; peerlinkd imports every name defined here back.
"""

import re
import threading
import time

import peerlinkd as pl


def approval_question(verb, item, words=300):
    """The on-screen question for /peerlink approve|deny: the title, and the request's own words (the purpose and first
    prompt, the schedule's prompt, the rule itself), so you never approve on an agent's description of it."""
    head = f"{verb} {item['id']}? {item['title']}" + (f" (asked by {item['who']})" if item.get("who") else "")
    text = str(item.get("text") or "").strip()
    if len(text) > words:
        text = text[:words - 1].rstrip() + "…"
    return head[:300] + (f"\n\nThe request's own words:\n{text}" if text else "")


def decide_rule(rid, approve, via):
    with pl.lock:
        r = pl.rules.get(rid)
        if r is None:
            return 404, {"error": f"no rule {rid}"}
        if r["status"] != "pending":
            return 409, {"error": f"{rid} is already {r['status']}"}
        r["status"], r["updated"] = ("active" if approve else "denied"), time.time()
        pl.rule_told(r, f"Your user {'approved' if approve else 'denied'} rule {rid}" + (f": every agent in {r['space']} has it from its next prompt." if approve else "."))
        pl.save_rules()
    close_buttons(r)
    pl.log("rule", rid, r["status"], "via", via)
    return 200, {"rule": pl.rule_view(r)}


def worker_live(sp, now):
    """Whether a started worker takes a slot: its agent runs, or it started lately and hasn't registered yet."""
    aid = pl.spawn_agent(sp)
    if aid:
        return pl.agent_session(aid) is not None or bool(sp.get("agent_id") and pl.sessions.get(sp["agent_id"]) and pl.is_live(pl.sessions[sp["agent_id"]]))
    return now - sp["updated"] < 600


def live_workers(now=None):
    now = now or time.time()
    # An approved one is launching right now and takes its slot already.
    return [sp for sp in pl.spawns.values() if sp.get("worker") and sp["status"] in ("started", "approved") and worker_live(sp, now)]


def night_guard_on(now=None):
    """Whether the night guard's hours (night_guard, like "22-8") hold now, on this machine's clock."""
    m = re.fullmatch(r"\s*(\d{1,2})\s*-\s*(\d{1,2})\s*", str(pl.config.get("night_guard") or ""))
    if not m:
        return False
    start, end, hour = int(m.group(1)) % 24, int(m.group(2)) % 24, time.localtime(now or time.time()).tm_hour
    return start <= hour < end if start < end else hour >= start or hour < end


def start_queued():
    """Start queued workers, oldest first, while the cap has room."""
    cap = int(pl.config.get("max_live_spawns") or 0)
    while True:
        with pl.lock:
            queued = sorted((x for x in pl.spawns.values() if x["status"] == "queued"), key=lambda x: x["updated"])
            if not queued or (cap and len(live_workers()) >= cap):
                return
            sp = queued[0]
            sp["status"], sp["updated"] = "approved", time.time()
        pl.start_spawn(sp, "queue")
        pl.log("spawn", sp["id"], sp["status"], "from the queue", sp["note"])


def decide_spawn(sid, approve, via):
    """Your answer to a spawn request. Only the web UI (your browser), your own chat presses and /peerlink approve
    (confirmed on screen) call this."""
    with pl.lock:
        sp = pl.spawns.get(sid)
        if sp is None:
            return 404, {"error": f"no request {sid}"}
        # A queued worker was approved already and waits for a slot: Deny still takes it out of the queue.
        if sp["status"] != "pending" and not (sp["status"] == "queued" and not approve):
            return 409, {"error": f"{sid} is already {sp['status']}" + (": it starts when a worker slot frees" if sp["status"] == "queued" else "")}
        was = sp["status"]
        sp["status"], sp["updated"] = ("approved" if approve else "denied"), time.time()
        pl.save_spawns()
    if approve:
        pl.start_spawn(sp, via)
    else:
        with pl.lock:
            pl.spawn_told(sp, f"Your user denied {sid}, the agent you asked for in {sp['dir']}" + (", and took it out of the queue." if was == "queued" else "."))
    close_buttons(sp)
    pl.log("spawn", sid, sp["status"], "via", via, sp["note"])
    return 200, {"spawn": dict(sp)}


def requester_space(sp):
    """The space of the agent that asked for a spawn: as it was when it asked, else where its session is now, else the
    space the spawn was for. Called with the lock held."""
    req = sp.get("requester") or {}
    if req.get("space"):
        return req["space"]
    rec = pl.sessions.get(req.get("id") or "")
    return pl.space_of(rec)[0] if rec else sp.get("space") or ""


def may_cancel_spawn(by, sp):
    """Whether agent session `by` may withdraw spawn `sp`: it asked for it (in this session or an earlier one of the
    same agent), or it leads the asker's space or a space above it. Never another lead's start outside its own chain.
    Called with the lock held."""
    req = sp.get("requester") or {}
    if pl.asked_by(by["id"], sp):
        return True
    # By agent only while that agent is still known, as schedule_mine: an unknown or deleted agent id claims nothing.
    aid = by.get("agent")
    if aid and aid in pl.agents and (req.get("agent") or pl.agent_of.get(req.get("id") or "")) == aid:
        return True
    space = requester_space(sp)
    return bool(space) and ((bool(pl.leads(by)) and pl.space_of(by)[0] == space) or pl.leads_above(by, space))


def cancel_spawn(sid, by=None):
    """Withdraw a start that hasn't begun: pending (waiting for your yes) or queued (waiting for a worker slot). An
    agent withdraws its own, or one asked for in a space it leads or one below it; you (by None) withdraw any. Nothing
    is made for it, not its worktree either: that is made only when it starts."""
    with pl.lock:
        sp = pl.spawns.get(sid)
        if sp is None:
            return 404, {"error": f"no request {sid}"}
        if by is not None and not may_cancel_spawn(by, sp):
            return 403, {"error": f"{sid} isn't yours to cancel: only the agent that asked for it, or a lead of its space or one above it, may"}
        if sp["status"] not in ("pending", "queued"):
            hint = ": the agent it started ends with retire (or your user ends it)" if sp["status"] in ("approved", "started") else ""
            return 409, {"error": f"{sid} is already {sp['status']}{hint}"}
        was = sp["status"]
        sp["status"], sp["updated"] = "cancelled", time.time()
        who = "Your user" if by is None else pl.display_name(by)
        if by is None or by["id"] != sp["requester"].get("id"):
            pl.spawn_told(sp, f"{who} cancelled {sid}, the agent you asked for in {sp['dir']}"
                              + (", while it was queued." if was == "queued" else ", before it was approved."))
        pl.save_spawns()
    close_buttons(sp)
    pl.log("spawn", sid, "cancelled", "by", pl.display_name(by) if by else "you", "was", was)
    return 200, {"spawn": dict(sp)}


def close_buttons(item):
    """Clear the buttons on a Discord post once its question is settled elsewhere."""
    out = item.get("discord_out") or {}
    if not out.get("message_id"):
        return
    def edit():
        try:
            pl.chat_clear_buttons(out["channel_id"], out["message_id"])
        except pl.ChatError as err:
            pl.log("discord", "could not clear buttons:", err)
    threading.Thread(target=edit, daemon=True).start()


def decide_relayed(choice, via):
    """You chose "Approve c10" (or "Deny s3") on an agent's question about a pending schedule or
    start: the press is yours, so it decides them as peerlink's own prompt would. Only ids written on the button count: what
    the agent's question says never decides anything."""
    verb = re.match(r"\s*(approve|deny)\b", choice, re.I)
    if not verb:
        return []
    with pl.lock:
        approve = verb.group(1).lower() == "approve"
        # Deny also reaches a queued worker; Approve only what still waits for a yes.
        ok = ("pending",) if approve else ("pending", "queued")
        pending = lambda ids: [i for i in dict.fromkeys(ids) if (pl.schedules.get(i, {}).get("status") == "pending" if i[0] == "c"
                                                                 else pl.spawns.get(i, {}).get("status") in ok)]
        ids = pending(re.findall(r"\b([cs]\d+)\b", choice.lower()))
    done = []
    for i in ids:
        code, _ = (pl.decide_schedule if i[0] == "c" else decide_spawn)(i, approve, via)
        if code == 200:
            done.append(f"{'approved' if approve else 'denied'} {i}")
    return done


def on_spawn_press(press, decide=None, items=None):
    """Approve or Deny on Discord, for a request to start an agent or a schedule that may start one."""
    decide, items = decide or decide_spawn, pl.spawns if items is None else items
    _, sid, idx = (press["custom_id"].split(":") + ["", ""])[:3]
    sp = items.get(sid)
    deny_queued = idx != "0" and items is pl.spawns and sp and sp["status"] == "queued"
    if not sp or (sp["status"] != "pending" and not deny_queued):
        pl.chat_answer_press(press, f"{sid} is already {sp['status'] if sp else 'gone'}.")
        return
    pl.chat_answer_press(press)
    decide(sid, idx == "0", pl.chat_via(press["channel_id"], press["author"]))
