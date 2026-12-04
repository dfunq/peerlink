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
        if sp["status"] != "pending":
            return 409, {"error": f"{sid} is already {sp['status']}"}
        sp["status"], sp["updated"] = ("approved" if approve else "denied"), time.time()
        pl.save_spawns()
    if approve:
        pl.start_spawn(sp, via)
    else:
        with pl.lock:
            pl.spawn_told(sp, f"Your user denied {sid}, the agent you asked for in {sp['dir']}.")
    close_buttons(sp)
    pl.log("spawn", sid, sp["status"], "via", via, sp["note"])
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
        pending = lambda ids: [i for i in dict.fromkeys(ids) if (pl.schedules if i[0] == "c" else pl.spawns).get(i, {}).get("status") == "pending"]
        ids = pending(re.findall(r"\b([cs]\d+)\b", choice.lower()))
    approve, done = verb.group(1).lower() == "approve", []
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
    if not sp or sp["status"] != "pending":
        pl.chat_answer_press(press, f"{sid} is already {sp['status'] if sp else 'gone'}.")
        return
    pl.chat_answer_press(press)
    decide(sid, idx == "0", pl.chat_via(press["channel_id"], press["author"]))
