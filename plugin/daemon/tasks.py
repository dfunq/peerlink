"""Tasks: work handed to an agent, tracked until its owner says done or failed.

Moved out of peerlinkd.py unchanged. Daemon state and helpers are reached as pl.<name> (pl is the peerlinkd module),
so a test that patches peerlinkd still reaches this code; peerlinkd imports every name defined here back.
"""

import re
import threading
import time

import peerlinkd as pl


# Tasks: work handed to an agent, tracked until its owner says done or failed. A task belongs to its owner's
# folder, so it outlives a /clear, a restart or a new session there, and whoever asked hears how it ended.
TASK_OPEN = ("open", "in_progress")
TASK_CLOSED = ("done", "failed", "cancelled")


def load_tasks():
    pl.next_task[0] = max(pl.next_task[0], pl.kept_counter("task"))
    for t in pl.read_json(pl.TASKS_PATH, []) or []:
        try:  # one damaged record is skipped, not the reason the daemon can't start
            pl.next_task[0] = max(pl.next_task[0], int(t["id"][1:]) + 1)
            pl.tasks[t["id"]] = t
        except (KeyError, TypeError, ValueError):
            pl.log("tasks: skipped a record with no usable id")


def save_tasks():
    pl.write_json(pl.TASKS_PATH, list(pl.tasks.values()), indent=1)


def new_task(msg, requester, parent_task=""):
    """Open the task a kind=task message carries, before the message is recorded. Called with the lock held."""
    now = time.time()
    title = next((line.strip() for line in msg["text"].splitlines() if line.strip()), "")
    t = {"id": f"t{pl.next_task[0]}", "title": re.sub(r"(?i)^task\s*:\s*", "", title)[:120], "text": msg["text"][:4000],
         "requester": requester, "owner_cwd": msg.get("to_cwd", ""), "owner": msg.get("to_name") or pl.folder_name(msg.get("to_cwd", "")),
         "space": msg.get("to_space", ""), "status": "open", "created": now, "updated": now, "note": "",
         "msg": msg["id"], "parent": parent_task, "owner_id": msg.get("to", "") if msg.get("to", "") in pl.sessions else "",
         "owner_agent": pl.agent_of.get(msg.get("to", ""), "")}
    pl.next_task[0] += 1
    pl.tasks[t["id"]] = t
    msg["kind"], msg["task"] = "task", t["id"]
    save_tasks()
    return t


def task_message(t, to_cwd, text, sender=None, reply_to=None, kind="message", prefer=None):
    """A note about a task from its owner (or peerlink), or from peerlink about a change of role (t None),
    queued for an agent's folder. Called with the lock held."""
    msg = {"id": f"m{pl.next_msg[0]}", "ts": time.time(), "from": sender["id"] if sender else "peerlink",
           "from_name": pl.display_name(sender) if sender else "peerlink", "from_host": pl.HOSTNAME,
           "from_cwd": sender.get("cwd", "") if sender else "", "to_cwd": to_cwd,
           "from_space": pl.space_of(sender)[0] if sender else "", "to_space": "",
           "text": text, "expects_reply": False, "reply_to": reply_to, "hops": 0, "status": "queued", "v": 2}
    if kind == "task":
        msg["kind"], msg["task"] = "task", t["id"]
    pl.next_msg[0] += 1
    agent = pl.queue_for_folder(to_cwd, msg, prefer)
    msg["to_space"] = pl.space_of(agent)[0] if agent else ""
    return msg


def update_task(tid, body, web=False):
    """An owner marks its task in progress, done or failed; its requester can cancel it; the web UI can do any of
    that, reopen it, or give it to another folder."""
    status = body.get("status") or ""
    note = (body.get("note") or "").strip()
    owner = (body.get("owner") or "").strip()
    # Whoever asked reads the note whole, so it's never cut: one over the message limit is refused, saying so.
    limit = int(pl.config.get("max_message_chars") or 0)
    if limit and len(note) > limit:
        return 413, {"error": f"note is {len(note)} characters, over the {limit} limit: write the details to a file and give its path with a short summary"}
    with pl.lock:
        t = pl.tasks.get(tid)
        if t is None:
            return 404, {"error": f"no task {tid}"}
        if web:
            if status and status not in TASK_OPEN + TASK_CLOSED:
                return 400, {"error": "status is open, in_progress, done, failed or cancelled"}
            # The page acted on what it last drew: if the owner has changed the task since, say so, don't override it.
            if body.get("expect") and body["expect"] != t["status"]:
                return 409, {"error": f"{tid} is {t['status'].replace('_', ' ')} now ({t['owner']} changed it); nothing was changed", "task": dict(t)}
        else:
            by = pl.sessions.get(body.get("by") or "")
            if by is None:
                return 403, {"error": "unknown agent; register again"}
            owns = pl.owns_task(by, t)
            asked = by["id"] == t["requester"].get("id") or (by.get("cwd") and by.get("cwd") == t["requester"].get("cwd"))
            allowed = ({"in_progress", "done", "failed"} if owns else set()) | ({"cancelled"} if asked else set())
            if allowed and t["status"] in TASK_CLOSED:
                # Closed is closed: an owner finishing a task its requester just cancelled must not turn it to done unheard.
                return 409, {"error": f"{tid} is already {t['status']}: nothing was changed. Your user can reopen it in the web UI"}
            if status not in allowed:
                if not allowed:
                    return 403, {"error": f"{tid} belongs to {t['owner']}; only its owner can update it (and whoever asked can cancel it)"}
                if not owns:
                    return 403, {"error": f"{tid} belongs to {t['owner']}: only it marks it done or failed; you can cancel it"}
                return 400, {"error": f"status is {' or '.join(sorted(allowed))}"}
        was = t["status"]
        handed = ""
        if web and owner and owner != t["owner_cwd"]:
            if t["owner_cwd"] and was in TASK_OPEN:
                task_message(t, t["owner_cwd"], f"Task {tid} was handed to {pl.folder_name(owner)} in the web UI: stop work on it. {t['title']}")
            t["owner_cwd"], t["owner"], t["owner_id"], t["owner_agent"] = owner, pl.folder_name(owner), "", ""
            t.pop("user", None)
            status = status if status in TASK_OPEN else "open"
            handed = f"Task {tid} was handed to you"
        elif web and status in TASK_OPEN and was in TASK_CLOSED:
            handed = f"Task {tid} was reopened"
        if status:
            t["status"] = status
        if note:
            t["note"] = note
        t["updated"] = time.time()
        if note or (status and status != was):
            who = pl.USER_NAME if web else pl.display_name(by)
            task_log(t, who, "closed" if t["status"] in TASK_CLOSED else "progress", (f"{t['status'].replace('_', ' ')}: " if status != was else "") + (note or ""))
            if not web and owns:
                t["blocked"] = ""
        if handed:
            task_message(t, t["owner_cwd"], f"{handed}. When it's finished, call update_task with done or failed and a short note.\n\n{t['text']}", kind="task")
            t["owner"] = pl.folder_name(t["owner_cwd"]) if not pl.successor(t["owner_cwd"]) else pl.display_name(pl.successor(t["owner_cwd"]))
        closing = t["status"] in TASK_CLOSED and was not in TASK_CLOSED
        save_tasks()
        snapshot = dict(t)
    pl.log("task", tid, was, "->", snapshot["status"], "(web)" if web else "")
    if closing:
        task_closed(snapshot, web)
    return 200, {"task": snapshot}


def task_closed(t, web=False):
    """Tell whoever asked how the task ended; Discord hears about every failure."""
    if t.get("feedback") in pl.feedback and t["status"] == "done":
        with pl.lock:
            change = {"id": t["feedback"], "status": "done", "updated": time.time()}
            pl.feedback[t["feedback"]].update(change)
            pl.append_log_to(pl.ISSUES_PATH, change)
    mark = {"done": "✅ done", "failed": "❌ failed", "cancelled": "cancelled"}[t["status"]]
    line = f"Task {t['id']} {mark}: {t['title']}" + (f"\n{t['note']}" if t["note"] else "")
    req = t["requester"]
    d = req.get("discord")
    posts = []
    with pl.lock:
        pl.end_task_links(t["id"])
        # From the agent that owns it, and to the agent that asked: not whichever goes by either folder's name.
        owner = pl.task_owner(t)
        asker = pl.continuation(req.get("id") or "", req.get("name") or "", req.get("cwd") or "")
        if t["status"] == "cancelled" and t["owner_cwd"]:
            # The owner stops; whoever cancelled it already knows.
            task_message(t, t["owner_cwd"], f"Task {t['id']} was cancelled{' in the web UI' if web else ' by ' + req.get('name', 'whoever asked')}: stop work on it. {t['title']}")
            if web and req.get("cwd") and req["cwd"] != t["owner_cwd"]:
                task_message(t, req["cwd"], f"Task {t['id']} was cancelled by your user in the web UI: {t['title']}", reply_to=t["msg"], prefer=asker)
        elif d:
            posts.append((d["channel_id"], f"**{t['owner']}**: {line}", d["message_id"]))
            orig = next((m for m in pl.messages if m["id"] == t["msg"]), None)
            if orig:
                pl.set_reaction(orig, "✅" if t["status"] == "done" else "❌")
        elif req.get("cwd"):
            task_message(t, req["cwd"], line if owner else f"{t['owner']}: {line}", sender=owner, reply_to=t["msg"], prefer=asker)
        if t["status"] == "failed" and not d and not t.get("user"):
            chans = [r for r in pl.routes_for(t["owner_cwd"], t.get("owner", "")) + pl.routes_for(req.get("cwd", ""), req.get("name", "")) if r["channel_id"] != "dm" and r["sends"]]
            if chans:
                posts.append((chans[0]["channel_id"], f"**{t['owner']}**: {line} (asked by {req.get('name') or 'an agent'})", None))
    if posts and pl.chat_ready():
        def post_all():
            for channel, text, ref in posts:
                try:
                    pl.chat_post(channel, text, ref)
                except pl.ChatError as err:
                    pl.log("discord", "task post failed:", err)
        threading.Thread(target=post_all, daemon=True).start()


# A task's record: what was said and decided on it, read by everyone on its tree (whoever asked for it, whoever
# owns it, and the same for the tasks above and below it), so a lead needn't pass each note on by hand.
TASK_LOG_MAX = 60


def task_log(t, who, kind, text):
    """Add an entry to a task's record: progress, blocked, note, decision or closed. Called with the lock held."""
    t.setdefault("log", []).append({"ts": time.time(), "by": who, "kind": kind, "text": str(text)[:2000]})
    del t["log"][:-TASK_LOG_MAX]
    t["updated"] = time.time()


def task_chain(t):
    """The tasks above this one, the topmost first."""
    chain, seen = [], {t["id"]}
    while t.get("parent") in pl.tasks and t["parent"] not in seen:
        t = pl.tasks[t["parent"]]
        seen.add(t["id"])
        chain.insert(0, t)
    return chain


def task_below(t):
    """Every task under this one as (task, depth), each parent before its children."""
    out, todo, seen = [], [(c, 1) for c in pl.tasks.values() if c.get("parent") == t["id"]], {t["id"]}
    while todo:
        c, depth = todo.pop(0)
        if c["id"] in seen:
            continue
        seen.add(c["id"])
        out.append((c, depth))
        todo[0:0] = [(g, depth + 1) for g in pl.tasks.values() if g.get("parent") == c["id"]]
    return out


def task_party(rec, t):
    """What this agent is to the task: 'owner', 'asker' or ''."""
    if pl.owns_task(rec, t):
        return "owner"
    req = t["requester"]
    return "asker" if rec["id"] == req.get("id") or (rec.get("cwd") and rec.get("cwd") == req.get("cwd")) else ""


def on_task_tree(rec, t):
    """Whether this agent asked for or owns the task, or any task above or below it."""
    root = (task_chain(t) or [t])[0]
    return any(task_party(rec, x) for x in [root] + [c for c, _ in task_below(root)])


def task_brief(t, depth=0, log=False):
    entries = t.get("log") or []
    return {"id": t["id"], "title": t["title"], "owner": t["owner"], "requester": t["requester"].get("name", ""), "status": t["status"],
            "created": t["created"], "updated": t["updated"], "note": t.get("note", ""), "blocked": t.get("blocked", ""), "depth": depth,
            "log": list(entries) if log else [e for e in entries if e["kind"] in ("decision", "note")][-5:],
            "last": entries[-1] if entries else None}


def task_view(tid, by=None):
    """A task with its record, the tasks above it (with what was decided on them) and every task below it: for
    an agent on its tree, or for you (by None)."""
    with pl.lock:
        t = pl.tasks.get(tid)
        if t is None:
            return 404, {"error": f"no task {tid}"}
        if by is not None and not on_task_tree(by, t):
            return 403, {"error": f"{tid} isn't yours, and you're on no task above or below it"}
        return 200, {"task": {**task_brief(t, log=True), "text": t["text"]}, "above": [task_brief(x) for x in task_chain(t)],
                     "below": [task_brief(c, d) for c, d in task_below(t)]}


def task_fan_out(t, text, sender=None, skip=()):
    """Send `text` to the owner of task t and of every open task under it, once each; the names it reached.
    Called with the lock held."""
    told, seen = [], set(skip)
    for x in [t] + [c for c, _ in task_below(t) if c["status"] in TASK_OPEN]:
        if x.get("user") or not x.get("owner_cwd"):
            continue
        owner = pl.task_owner(x)
        key = owner["id"] if owner else f"{x['owner_cwd']}|{x['owner']}"
        if key in seen:
            continue
        seen.add(key)
        via = "" if x is t else f"\n(It reaches you through your task {x['id']}: {x['title']})"
        msg = task_message(x, x["owner_cwd"], text + via, sender=sender, prefer=owner)
        msg["wake"] = True
        told.append(pl.display_name(owner) if owner else x["owner"])
    return told


def task_note(tid, body):
    """A note on an open task, kept in its record. From its owner it goes up: progress, or what it's blocked on,
    to whoever asked. From whoever asked for it, or for a task above it, it goes down: to its owner and the owner
    of every open task under it at once."""
    text, blocked = str(body.get("text") or "").strip(), bool(body.get("blocked"))
    if not text:
        return 400, {"error": "text is required: the note"}
    limit = int(pl.config.get("max_message_chars") or 0)
    if limit and len(text) > limit:
        return 413, {"error": f"note is {len(text)} characters, over the {limit} limit: write the details to a file and give its path with a short summary"}
    posts = []
    with pl.lock:
        by = pl.sessions.get(body.get("by") or "")
        if by is None:
            return 403, {"error": "unknown agent; register again"}
        t = pl.tasks.get(tid)
        if t is None:
            return 404, {"error": f"no task {tid}"}
        if t["status"] not in TASK_OPEN:
            return 409, {"error": f"{tid} is {t['status']}: notes go on open tasks"}
        name = pl.display_name(by)
        if pl.owns_task(by, t):
            task_log(t, name, "blocked" if blocked else "progress", text)
            t["blocked"] = text[:300] if blocked else ""
            t["status"] = "in_progress"
            req, told = t["requester"], []
            # The note leads: a preview cut short then still shows what's new, not the task's title again.
            line = (f"{name} is blocked on {tid}: {text}" if blocked else f"{name} on {tid}: {text}") + f"\n\n(Task {tid}: {t['title']})"
            if req.get("discord"):
                posts.append((req["discord"]["channel_id"], f"**{name}**{line[len(name):]}", req["discord"]["message_id"]))
                told = [req.get("name") or pl.USER_NAME]
            elif req.get("cwd"):
                asker = pl.continuation(req.get("id") or "", req.get("name") or "", req.get("cwd") or "")
                msg = task_message(t, req["cwd"], line, sender=by, reply_to=t["msg"], prefer=asker)
                # Progress is read at the asker's next turn; only a blocker is worth starting one for.
                msg["wake"], msg["expects_reply"] = blocked or pl.config.get("wake_for", "needed") == "all", blocked
                told = [msg["to_name"]]
            save_tasks()
            out = {"task": tid, "direction": "up", "told": told}
        elif any(task_party(by, x) for x in task_chain(t) + [t]):
            task_log(t, name, "note", text)
            t["blocked"] = ""
            reach = [x for x in [t] + [c for c, _ in task_below(t) if c["status"] in TASK_OPEN]]
            told = task_fan_out(t, f"{name} on {tid}: {text}\n\n(Task {tid}: {t['title']}"
                                   + (f"; sent to everyone working under it, {len(reach)} tasks" if len(reach) > 1 else "") + ")",
                                sender=by, skip={by["id"]})
            save_tasks()
            out = {"task": tid, "direction": "down", "told": told}
        else:
            return 403, {"error": f"{tid} isn't yours, and you asked for neither it nor a task above it"}
    pl.post_async(posts)
    pl.log("task", tid, "note", out["direction"], "->", ", ".join(out["told"]) or "nobody")
    return 200, out


def about_task(sender_rec, named, text):
    """The task a question to your user is about: the one named, else the single open task on the sender's own
    trees that its text mentions. '' for none. Called with the lock held."""
    if named:
        t = pl.tasks.get(str(named))
        return t["id"] if t and on_task_tree(sender_rec, t) else ""
    ids = {i for i in re.findall(r"\bt\d+\b", text) if i in pl.tasks and pl.tasks[i]["status"] in TASK_OPEN and task_party(sender_rec, pl.tasks[i])}
    return ids.pop() if len(ids) == 1 else ""


def user_answered(asked, answer, who):
    """Your answer to an agent's question about a task is kept on the task as a decision, and goes straight to
    everyone working under it: the agent that asked doesn't have to pass it down. Called with the lock held."""
    t = pl.tasks.get(asked.get("about_task") or "")
    if not t or t["status"] not in TASK_OPEN:
        return
    question = pl.task_title_of(asked.get("text", ""))[:300]
    task_log(t, who, "decision", f"{question}\n→ {answer}")
    task_fan_out(t, f"Decision from {who} on task {t['id']} ({t['title']}), asked by {asked.get('from_name') or 'an agent'}:\n> {question}\n{answer}",
                 skip={asked.get("from", "")})
    save_tasks()


# An open task nobody has touched goes stale unseen, and its owner's summary with it. After task_nudge_h without an
# update its owner is asked to say where it stands or close it; after two asks, or when the owner isn't running,
# whoever asked for it is told, so it's cancelled or handed on.
NUDGE_EVERY_S = 600
last_nudge = [0.0]


def nudge_stale_tasks(now):
    """Called with the lock held."""
    every = float(pl.config.get("task_nudge_h") or 0) * 3600
    if not every or pl.usage_limit or now - last_nudge[0] < NUDGE_EVERY_S:
        return
    last_nudge[0] = now
    changed = False
    for t in [x for x in pl.tasks.values() if x["status"] in TASK_OPEN and not x.get("user") and x.get("owner_cwd")]:
        if now - t["updated"] < every or now - t.get("nudged", 0) < every:
            continue
        if t.get("nudged_for") != t["updated"]:
            t["nudged_for"], t["nudges"] = t["updated"], 0
        quiet = pl.when_wait(now - t["updated"])
        owner, req = pl.task_owner(t), t["requester"]
        if owner and t["nudges"] < 2:
            msg = task_message(t, t["owner_cwd"], f"Task {t['id']} ({t['title']}) is yours and hasn't moved in {quiet}. Put a note on it saying where "
                               "it stands (the task tool), or close it with update_task: done, or failed with why.", prefer=owner)
            msg["wake"] = True
        elif req.get("cwd") and not t.get("escalated_for") == t["updated"]:
            t["escalated_for"] = t["updated"]
            why = f"{t['owner']} was asked twice and hasn't answered" if owner else f"{t['owner']} isn't running"
            asker = pl.continuation(req.get("id") or "", req.get("name") or "", req.get("cwd") or "")
            msg = task_message(t, req["cwd"], f"Task {t['id']} ({t['title']}), which you gave {t['owner']}, hasn't moved in {quiet}, and {why}. "
                               "Cancel it with update_task, or put a note on it with what's needed.", prefer=asker)
            msg["wake"] = True
        else:
            continue
        t["nudged"], t["nudges"] = now, t["nudges"] + 1
        changed = True
        pl.log("task", t["id"], "nudged", t["nudges"], "quiet", quiet)
    if changed:
        save_tasks()
