"""Starting agents: a request to start one, the worktree and folder trust it needs, and the launchers (herdr's hc,
tmux, a terminal window, Cursor).

Moved out of peerlinkd.py unchanged. Daemon state and helpers are reached as pl.<name> (pl is the peerlinkd module),
so a test that patches peerlinkd still reaches this code; peerlinkd imports every name defined here back.
"""

import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import threading
import time

import cursor_agents

import peerlinkd as pl


def load_spawns():
    try:
        for x in pl.read_json(pl.SPAWNS_PATH, []) or []:
            pl.spawns[x["id"]] = x
    except (KeyError, TypeError):
        pass


def save_spawns():
    pl.write_json(pl.SPAWNS_PATH, list(pl.spawns.values()), indent=1)


def spawn_told(sp, text):
    """Tell the agent that asked how its request went: that agent while it runs, not whichever goes by its folder's
    name (another agent sharing the folder never asked). Called with the lock held."""
    req = sp["requester"]
    if req.get("cwd"):
        asker = pl.sessions.get(req.get("id") or "")
        pl.task_message({"id": sp["id"]}, req["cwd"], text, prefer=asker if asker and pl.is_live(asker) else None)


def spawn_agent(sp):
    """The agent id of the agent a spawn started, '' before it registered."""
    return sp.get("agent") or pl.agent_of.get(sp.get("agent_id") or "", "")


RETIRED_STILL_S = 600  # a worker retired this recently, still running, is still a worker


def worker_spawn(rec):
    """The spawn that started this agent as a worker, or None: kept by agent, so it holds across /clear. The spawn of
    this very session first; else the newest one still running for its agent, never one that ended long ago (a
    worker that retired long ago may have had the same agent id, from before ids were never reused). One retired just
    now still counts while its agent runs: a retiring worker back from /clear is a worker until its process is gone,
    and must not pass for a standing agent that leads its hirer's space in that moment."""
    sid, aid = (rec or {}).get("id") or "", (rec or {}).get("agent") or ""
    mine = [sp for sp in pl.spawns.values() if sp.get("worker") and sid and sp.get("agent_id") == sid]
    if mine:
        return mine[-1]
    theirs = [sp for sp in pl.spawns.values() if sp.get("worker") and aid and spawn_agent(sp) == aid
              and (sp["status"] == "started" or (sp["status"] == "retired" and time.time() - sp.get("updated", 0) < RETIRED_STILL_S))]
    return max(theirs, key=lambda sp: sp.get("created", 0)) if theirs else None


def git(repo, *args, timeout=60):
    """(returncode, output) of a git command in repo."""
    try:
        r = subprocess.run(["git", "-C", repo, *args], timeout=timeout, capture_output=True, text=True)
        return r.returncode, (r.stdout if r.returncode == 0 else r.stderr or r.stdout).strip()
    except (OSError, subprocess.SubprocessError) as err:
        return 1, str(err)


def git_common_dir(path):
    """The real path of the git dir a checkout or worktree shares with its repo, or "" when it isn't one."""
    code, out = git(path, "rev-parse", "--git-common-dir")
    return os.path.normcase(os.path.realpath(os.path.join(path, out))) if code == 0 and out else ""


def worktree_in_the_way(path, repo, branch):
    """'' when the existing folder `path` is already this repo's worktree on `branch`, else why it can't be used.
    Two repos with the same folder name share <worktree_root>/<name>/<branch>, so the branch alone isn't enough."""
    if git(path, "rev-parse", "--abbrev-ref", "HEAD") != (0, branch):
        return f"{path} already exists and isn't a worktree on {branch}"
    mine = git_common_dir(repo)
    if not mine or git_common_dir(path) != mine:
        return f"{path} already exists for another repo; give dir, a new folder, for this one"
    return ""


def plan_worktree(spec, folder):
    """A spawn's worktree from request_spawn's worktree: {repo, branch, base}: (worktree, "") or (None, why not).
    Its folder is `dir` when given, else <worktree_root>/<repo>/<branch> (~/Repos/worktrees by default), the branch
    made safe as a folder name. `dir` naming the repo itself (or a worktree with no repo given) means that repo, with
    the worktree in the default folder.
    Nothing is created until it starts."""
    if not isinstance(spec, dict):
        return None, "worktree is {repo, branch, base}"
    repo = os.path.abspath(os.path.expanduser(str(spec.get("repo") or folder or "")))
    branch, base = str(spec.get("branch") or "").strip(), str(spec.get("base") or "HEAD").strip()
    code, top = git(repo, "rev-parse", "--show-toplevel")
    if code != 0:
        return None, f"{repo} isn't a git repository"
    top = os.path.normpath(top)  # git prints C:/Users/x/app on Windows; agents report C:\Users\x\app
    if not branch or git(repo, "check-ref-format", "--branch", branch)[0] != 0:
        return None, f"'{branch}' isn't a branch name git takes"
    if folder and os.path.realpath(folder) in (os.path.realpath(repo), os.path.realpath(top)):
        folder = ""
    root = os.path.abspath(os.path.expanduser(str(pl.config.get("worktree_root") or "").strip() or pl.DEFAULT_CONFIG["worktree_root"]))
    path = folder or os.path.join(root, os.path.basename(top.rstrip(os.sep)), re.sub(r'[^A-Za-z0-9._-]', '-', branch))
    if os.path.exists(path):
        why = worktree_in_the_way(path, top, branch)
        if why:
            return None, why
    return {"repo": top, "branch": branch, "base": base, "path": path, "created": False}, ""


def claude_project_key(path):
    """A folder as Claude Code names it in ~/.claude.json's projects: its absolute path, with forward slashes on
    Windows (C:/Users/x/app), as Claude Code writes them there."""
    p = os.path.abspath(path)
    return p.replace("\\", "/") if os.name == "nt" else p


def claude_trusts(path):
    """Whether Claude Code trusts this folder or one above it, so it starts there without asking."""
    try:
        with open(os.path.expanduser("~/.claude.json")) as f:
            projects = json.load(f).get("projects") or {}
    except (OSError, ValueError):
        return False
    p = os.path.abspath(path)
    while True:
        if any((projects.get(k) or {}).get("hasTrustDialogAccepted") for k in {p, claude_project_key(p)}):
            return True
        up = os.path.dirname(p)
        if up == p:
            return False
        p = up


def claude_config_in(path):
    """Whether a folder has Claude Code settings, hooks or MCP servers of its own, which trusting it would run: in it
    or any folder above it that Claude Code reads them from, up to its repo's root (or, outside a repo, up to but not
    including the home folder, whose settings are your own). It walks the real folder, so a symlink into a repo counts
    that repo's settings."""
    home, p = os.path.realpath(os.path.expanduser("~")), os.path.realpath(path)
    while p != home:
        if any(os.path.exists(os.path.join(p, n)) for n in (".claude", ".mcp.json", ".claude.json", "CLAUDE.local.md")):
            return True
        up = os.path.dirname(p)
        if os.path.exists(os.path.join(p, ".git")) or up == p:
            return False
        p = up
    return False


def trust_folder(path):
    """Mark a folder trusted for Claude Code, as answering its "trust this folder" question would, so an agent
    started there with nobody watching doesn't stop at it. Only when no folder above it is trusted already, and never
    the home folder or one above it, even through a symlink: that would trust every folder under it."""
    if claude_trusts(path):
        return
    try:
        real = os.path.realpath(path)
        if os.path.commonpath([real, os.path.realpath(os.path.expanduser("~"))]) == real:
            pl.log("not marking", path, "trusted for Claude Code: it holds the home folder")
            return
    except ValueError:  # another drive than home's
        pass
    conf = os.path.expanduser("~/.claude.json")
    try:
        with open(conf) as f:
            data = json.load(f)
        data.setdefault("projects", {}).setdefault(claude_project_key(path), {})["hasTrustDialogAccepted"] = True
        tmp = f"{conf}.peerlink-{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, conf)
        pl.log("trusted", path, "for Claude Code")
    except (OSError, ValueError) as err:
        pl.log("couldn't mark", path, "trusted for Claude Code:", err)


def make_worktree(sp):
    """Create the spawn's worktree before its agent starts: '' when it's there, else why not. A remote base is
    fetched first, best effort, so the branch starts from what's pushed."""
    wt = sp.get("worktree")
    if not wt or wt.get("created"):
        return ""
    path, repo, branch, base = wt["path"], wt["repo"], wt["branch"], wt["base"]
    if os.path.exists(path):
        why = worktree_in_the_way(path, repo, branch)
        if why:
            return why
    else:
        remote = base.split("/", 1)[0] if "/" in base else ""
        if remote and git(repo, "remote", "get-url", remote)[0] == 0:
            git(repo, "fetch", "--quiet", remote, timeout=120)
        exists = git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")[0] == 0
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)  # <worktree_root>/<repo>, the first time
        except OSError as err:
            return f"couldn't make {os.path.dirname(path)}: {err}"
        code, out = git(repo, "worktree", "add", path, branch) if exists else git(repo, "worktree", "add", "-b", branch, path, base)
        if code != 0:
            return f"git couldn't add the worktree: {out[:300]}"
    wt["created"], wt["created_ts"] = True, time.time()
    pl.log("worktree", sp["id"], path, branch)
    return ""


def launch_opts(sp):
    return {k: sp[k] for k in ("model", "effort") if sp.get(k)}


def launch_args(sp):
    """The flags a spawn asked for, after any of your own alias's: Claude Code takes the last one given. An agent
    resumed after a reboot gets --resume and its session id, nothing else: it starts as your own claude would."""
    own = pl.named_agent(sp.get("declares")) if sp.get("declares") else None
    memory = ["--settings", json.dumps({"autoMemoryDirectory": own["memory"]})] if own and own.get("memory") else []
    # A named agent moved to a Claude Code definition (herdr_first) starts as that agent: its prompt, model and tools.
    agent = ["--agent", own["name"]] if own and own.get("definition") else []
    if sp.get("resume"):
        return ["--resume", sp["resume"], *agent, *memory]
    return agent + [a for k in ("model", "effort") if sp.get(k) for a in (f"--{k}", sp[k])] + memory


def declared_argv(sp, argv):
    """argv saying which named agent it starts, through an environment variable; a guest says so too, so that one the
    daemon was started by never lends its name."""
    name = sp.get("declares") or ""
    if not pl.IS_WINDOWS:
        return ["/usr/bin/env", f"PEERLINK_AGENT={name}", *argv]
    ps = windows_shell()
    return [ps, "-NoLogo", "-Command", f"$env:PEERLINK_AGENT={ps_quote(name)}; & " + " ".join(ps_arg(ps, a) for a in argv)] if ps else argv


def restart_note(sp):
    if not sp.get("restarts"):
        return ""
    return (f" It comes back as the {sp['name']} that leads the {sp['space']} space, and stays its lead, when it starts in the "
            "herdr tab or tmux pane peerlink opens for it; started any other way it is a new agent.")


def launch_note(sp):
    args = launch_args(sp)
    return f" It starts with {' '.join(args)}." if args else ""


OFFLINE_WARN_S = 3600  # an agent seen in the folder this lately, and not running now, may be resumed by a new one


def pinned_lead(name, folder):
    """(space, agent id) of the space lead a start named `name` in `folder` would be: the agent a space's lead is pinned
    to, going by that name and kept in that folder. ('', '') for any other start. A named agent (AGENT.md) isn't one:
    it starts as itself by its own name. Called with the lock held."""
    low = str(name or "").strip().lower()
    for space, entry in sorted((pl.config.get("space_leads") or {}).items()):
        a = pl.agents.get((entry or {}).get("agent") or "")
        if (low and a and not a.get("declared") and entry.get("how") in ("set", "only") and str(a.get("name") or "").lower() == low
                and pl.same_folder(entry.get("cwd") or "", folder) and pl.same_folder(a.get("cwd") or "", folder)):
            return space, a["id"]
    return "", ""


def leads_above(by, space):
    """Whether `by` leads a space that holds `space`, at any depth, by the parents you set in the web UI: the lead that
    may start that space's lead again as itself. A space's own .peerlink can't put it under a lead, and lead_only_spaces
    doesn't wall it off here: that setting is about which hires skip your approval, and such a start still waits for it
    unless auto-approve covers it. Called with the lock held."""
    own = pl.space_of(by)[0]
    if not own or own == pl.DEFAULT_SPACE or not pl.leads(by) or worker_spawn(by):
        return False
    parents, seen = pl.config.get("space_parents") or {}, {space}
    while True:
        space = parents.get(space, "")
        if not space or space in seen:
            return False
        if space == own:
            return True
        seen.add(space)


def started_by_pane(sp, pid):
    """Whether process `pid` runs under the herdr terminal or tmux pane a spawn started: proof it is that spawn's agent,
    which a session that only registered fresh in the same folder (a claude an agent ran itself, say) never has."""
    pane = pl.tmux_pane_pid(sp["tmux"]) if sp.get("tmux") else pl.hc_pid(sp["hc"]) if sp.get("hc") else 0
    return bool(pane) and pl.descends_from(pid, pane)


def folder_taken(folder, by, restarts=""):
    """Why starting another agent in `folder` needs force: an agent of it running there now (in any space, the asker
    aside), or one that went offline there lately, whose conversation a new start may resume and split in two.
    '' when neither. An agent the asker can't see (out of its spaces, not linked) is never named, nor its space: the
    answer would show who runs where outside its view. `restarts`: the agent this start brings back, whose own sessions
    there going offline are the reason for it. Called with the lock held."""
    now = time.time()
    mine, linked = pl.reach(by), pl.links_of(by)

    def in_view(r):
        return bool(pl.reach(r) & mine) or (r.get("agent") or "") in linked

    live = [r for r in pl.sessions.values() if r.get("cwd") == folder and r["id"] != by["id"] and pl.is_live(r, now)]
    if live:
        named = sorted((r for r in live if in_view(r)), key=lambda r: pl.display_name(r))
        if named:
            who = ", ".join(f"{pl.display_name(r)} (space {pl.space_of(r)[0]})" for r in named)
            who += f" {'is' if len(named) == 1 else 'are'} already running in {pl.tilde_path(folder)}."
            if len(named) < len(live):
                who += " So is an agent out of your view."
            return (f"{who} Message it, or its space's lead, instead. "
                    "To start another agent there anyway, ask again with force: true")
        return (f"An agent out of your view is running in {pl.tilde_path(folder)}. Ask your space's lead about it "
                "instead. To start another agent there anyway, ask again with force: true")
    gone = [r for r in pl.sessions.values() if r.get("cwd") == folder and r["id"] != by["id"] and not pl.is_live(r, now)
            and now - r["last_seen"] < OFFLINE_WARN_S and not (r.get("agent") and pl.agent_session(r["agent"]))
            and not (restarts and r.get("agent") == restarts)]
    if gone:
        r = max(gone, key=lambda r: r["last_seen"])
        mins = int((now - r["last_seen"]) // 60)
        when = f"{mins} min ago" if mins else "moments ago"
        who = f"{pl.display_name(r)} (space {pl.space_of(r)[0]})" if in_view(r) else "An agent out of your view"
        return (f"{who} went offline in {pl.tilde_path(folder)} {when} "
                "and may come back by itself. A new agent there may resume its conversation, and the two then split "
                "it. To start one anyway, ask again with force: true")
    return ""


def request_spawn(body):
    by = pl.sessions.get(body.get("by") or "")
    if by is None:
        return 403, {"error": "unknown agent; register again"}
    with pl.lock:
        if worker_spawn(by):
            return 403, {"error": "a worker doesn't start agents: ask your lead, who hired you, if the work needs another"}
    worker = bool(body.get("worker"))
    if worker and pl.night_guard_on():
        return 409, {"error": f"the night guard is on ({pl.config.get('night_guard')}): no workers start in those hours unless your user changes it in the web UI"}
    folder = os.path.abspath(os.path.expanduser(str(body.get("dir") or ""))) if body.get("dir") else ""
    purpose, prompt = str(body.get("purpose") or "").strip(), str(body.get("first_prompt") or "").strip()
    model, effort = str(body.get("model") or "").strip(), str(body.get("effort") or "").strip().lower()
    if model and not re.fullmatch(r"[A-Za-z0-9._\[\]-]{1,60}", model):
        return 400, {"error": f"model '{model}' isn't a model name, like opus, sonnet or claude-opus-5-5"}
    if effort and effort not in pl.EFFORTS:
        return 400, {"error": f"effort is one of {', '.join(pl.EFFORTS)}"}
    # Off, harness is ignored and the spawn is Claude Code, as a request that doesn't say it always was.
    cursor = bool(pl.config.get("cursor_agents")) and str(body.get("harness") or "").strip().lower() == "cursor"
    resume = str(body.get("resume") or "").strip() if cursor else ""
    cflags = body.get("cursor_flags") if body.get("cursor_flags") is not None else body.get("flags")
    if cursor:
        try:
            cursor_agents.guard(cflags, pl.config.get("cursor_flags"),
                                ["--model", model] if model else [],
                                ["--resume", resume] if resume else [],
                                [prompt])
        except cursor_agents.CursorRefused as err:
            return 400, {"error": str(err)}
        if resume and not re.fullmatch(r"[A-Za-z0-9-]{8,80}", resume):
            return 400, {"error": "resume is a Cursor chat id"}
    worktree = None
    if body.get("worktree"):
        worktree, why = plan_worktree(body["worktree"], folder)
        if not worktree:
            return 400, {"error": why}
        folder = worktree["path"]
    elif not os.path.isdir(folder):
        return 400, {"error": f"{folder or 'dir'} isn't a folder on this machine; it has to exist already, or give worktree to have one made"}
    if not purpose or not prompt:
        return 400, {"error": "purpose and first_prompt are both required"}
    with pl.lock:
        if any(x["dir"] == folder and x["status"] == "pending" for x in pl.spawns.values()):
            return 409, {"error": f"a request to start an agent in {folder} is already waiting for your user"}
        running = pl.successor(folder)
        n = max([int(i[1:]) for i in pl.spawns if i[1:].isdigit()] or [0]) + 1
        why = body.get("name") and pl.name_refused(body["name"])
        if why:
            return 400, {"error": f"name: {why}"}
        name = re.sub(r"[^A-Za-z0-9_.-]", "-", str(body.get("name") or "").strip())[:40].strip("-")
        why = name and pl.name_refused(name)
        if why:
            return 400, {"error": f"name: {why}"}
        # A space's lead started again by its name, in its folder: the start brings that agent back, so the space keeps
        # its lead (i94). Only a lead above its space asks for that; anyone else's start is a new agent, which your user
        # can make the lead again in one click (offer_repins). No start ever makes an agent a lead it wasn't.
        restarts, led, lead_note = "", "", ""
        if name and not cursor:
            led, lead_id = pinned_lead(name, folder)
            live = pl.agent_session(lead_id) if lead_id else None
            seen = live and (pl.reach(live) & pl.reach(by) or lead_id in pl.links_of(by))
            if live:
                if not seen:  # out of the asker's view: neither named nor placed, as folder_taken says it
                    return 409, {"error": f"An agent out of your view is running in {pl.tilde_path(folder)}. Ask your space's "
                                          "lead about it instead, or start another agent there under another name"}
                return 409, {"error": f"{name} leads the {led} space and is running in {pl.tilde_path(folder)}: message it "
                                      "instead. To start it again, end it first (your user can, in the web UI or chat), then "
                                      "ask again; or start another agent under another name"}
            if lead_id and worker:
                return 400, {"error": f"name: {name} is the name of a space's lead; a worker goes by its own"}
            if lead_id and leads_above(by, led):
                restarts = lead_id
            elif lead_id:
                led, lead_note = "", (f" It starts as a new agent, not as the {name} that led its space: only a lead of a space "
                                      "above that one starts it again as itself. Your user is offered to make it the lead again.")
        why = "" if body.get("force") else folder_taken(folder, by, restarts)
        if why:
            return 409, {"error": why}
        role = str(body.get("role") or "").strip()[:pl.ROLE_MAX]
        if running and not role:
            role = purpose[:pl.ROLE_MAX]  # not the folder's role: that one is the running agent's
        if restarts:
            role = str(body.get("role") or "").strip()[:pl.ROLE_MAX]  # its own role comes back with it
        sp = {"id": f"s{n}", "dir": folder, "purpose": purpose[:1000], "prompt": prompt[:8000], "name": name, "role": role,
              "space": led or pl.clean_space(body.get("space") or "") or pl.space_of(by)[0],
              "requester": {"id": by["id"], "agent": by.get("agent") or "", "name": pl.display_name(by), "cwd": by.get("cwd", ""),
                            "space": pl.space_of(by)[0]},
              "status": "pending", "created": time.time(), "updated": time.time(), "note": ""}
        if worker:
            sp["worker"] = True
        if restarts:
            sp["restarts"] = restarts
        if model:
            sp["model"] = model
        if effort:
            sp["effort"] = effort
        if cursor:
            sp["harness"] = "cursor"
            sp["runtime"] = pl.clean_runtime({"harness": "cursor", "model": model})
            if resume:
                sp["resume"] = resume
            kept = cursor_agents.extra_flags({"cursor_flags": cflags}, {})
            if kept:
                sp["cursor_flags"] = kept
        if worktree:
            sp["worktree"] = worktree
        pl.spawns[sp["id"]] = sp
        save_spawns()
        channel = pl.approval_channel(by)
        # Auto-approve covers the spaces the asker can already message, and a lead's hires into the spaces nested under
        # the one it leads. Any other space is yours to open to it: that request waits for you like any other.
        own = pl.space_of(by)[0]
        auto = pl.auto_approved(by) and (sp["space"] == own or sp["space"] in pl.reach(by) or (bool(pl.leads(by)) and pl.nested_in(sp["space"], own)))
    pl.log("spawn asked", sp["id"], sp["requester"]["name"], folder)
    if auto:
        pl.decide_spawn(sp["id"], True, "auto-approve")
        if channel and pl.chat_ready(channel):
            pl.post_async([(channel, f"**{sp['requester']['name']}** {'queued' if sp['status'] == 'queued' else 'started'} {sp['name'] or pl.folder_name(folder)}", None)])
        return 200, {"id": sp["id"], "status": sp["status"], "note": f" Auto-approved: {sp['note']}{restart_note(sp)}{lead_note}{launch_note(sp)}", **launch_opts(sp)}
    if channel and pl.chat_ready(channel):
        try:
            sent = pl.chat_post(channel,
                             f"**{sp['requester']['name']}** asks to start an agent in `{pl.tilde_path(folder)}` (space {sp['space']}): {purpose}\nIts first prompt: {prompt[:600]}",
                             None, pl.choices(["Approve", "Deny"], f"ps:{sp['id']}"))
            with pl.lock:
                sp["discord_out"] = {"channel_id": channel, "message_id": sent}
                save_spawns()
        except pl.ChatError as err:
            pl.log("discord", "spawn post failed:", err)
    note = (f" An agent is already running there ({pl.display_name(running)})." if running else "") + restart_note(sp) + lead_note + launch_note(sp) + pl.terminal_approval_note(sp["id"], channel)
    return 200, {"id": sp["id"], "status": "pending", "note": note, **launch_opts(sp)}


def launches_off():
    """A test's daemon (the rig sets PEERLINK_NO_LAUNCH; PEERLINK_TEST on a scratch home) starts no real Claude Code
    and touches no real herdr, tmux or Terminal: what it started would outlive the test in your own terminals. Read at
    each call, so a daemon's environment decides, not a module imported before it was set."""
    return bool(pl.TEST_MODE) or os.environ.get("PEERLINK_NO_LAUNCH") == "1"


def test_program(var):
    """In a test's daemon, the only program it may name: the stub or fake its environment gives, never one on PATH."""
    p = os.environ.get(var) or ""
    return p if p and os.access(p, os.X_OK) else ""


def find_claude():
    if launches_off():
        return test_program("PEERLINK_CLAUDE")
    found = os.environ.get("PEERLINK_CLAUDE") or shutil.which("claude")
    for p in ([found] if found else []) + [os.path.expanduser("~/.local/bin/claude"), os.path.expanduser("~/.claude/local/claude"),
                                            "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]:
        if p and os.access(p, os.X_OK):
            return p
    return ""


def user_shell():
    sh = os.environ.get("SHELL") or ""
    if not sh and os.name != "nt":
        try:
            import pwd
            sh = pwd.getpwuid(os.getuid()).pw_shell
        except (ImportError, KeyError):
            sh = ""
    return sh if os.path.basename(sh) in ("zsh", "bash") and os.access(sh, os.X_OK) else ""


def ps_quote(v):
    return "'" + str(v).replace("'", "''") + "'"


def ps_arg(ps, v):
    """v as an argument in a command that PowerShell `ps` runs. Windows PowerShell (5.1) passes a program its arguments
    without escaping the double quotes in them, so each is escaped here, with the backslashes before it doubled, or
    JSON arrives without its quotes. It wraps an argument in quotes when there is whitespace after an even number of its
    own, so backslashes at the end of one are doubled too. One whose only whitespace follows an odd number (compact
    JSON with a space inside a string) is never wrapped and can't be sent whole. pwsh (7.3 and later) escapes them itself."""
    v = str(v)
    if re.split(r"[\\/]", ps)[-1].lower() in ("powershell", "powershell.exe"):
        v = re.sub(r'(\\*)"', r'\1\1\\"', v)
        if any(c.isspace() and v[:i].count('"') % 2 == 0 for i, c in enumerate(v)):
            v = re.sub(r"(\\+)$", r"\1\1", v)
    return ps_quote(v)


def windows_shell():
    """The PowerShell whose profile defines `claude` as an alias or function (your own flags, such as a permission
    mode), pwsh first, then Windows PowerShell; '' when neither does."""
    for name in ("pwsh", "powershell"):
        ps = shutil.which(name)
        if not ps:
            continue
        try:
            r = subprocess.run([ps, "-NoLogo", "-NonInteractive", "-Command", "(Get-Command claude -ErrorAction SilentlyContinue).CommandType"],
                               timeout=20, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            continue
        if ((r.stdout or "").strip().splitlines()[-1:] or [""])[0].strip() in ("Alias", "Function"):
            return ps
    return ""


def claude_argv(claude, extra=()):
    """How to start Claude Code: through your login shell (on Windows, PowerShell with your profile) when `claude` is an
    alias or function there (your own flags, such as a model or permission mode), else the program itself.
    PEERLINK_CLAUDE names one outright."""
    extra = list(extra)
    if os.environ.get("PEERLINK_CLAUDE"):
        return [claude, *extra]
    if pl.IS_WINDOWS:
        ps = windows_shell()
        return [ps, "-NoLogo", "-Command", " ".join(["claude", *(ps_arg(ps, a) for a in extra)])] if ps else [claude, *extra]
    sh = user_shell()
    if not sh:
        return [claude, *extra]
    ask = "whence -w claude" if sh.endswith("zsh") else "type -t claude"
    try:
        r = subprocess.run([sh, "-lic", ask], timeout=15, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return [claude, *extra]
    kind = (r.stdout or "").strip().splitlines()[-1:] or [""]
    if re.search(r"\b(alias|function)\b", kind[0]):
        return [sh, "-lic", " ".join(["claude", *map(shlex.quote, extra)])]
    return [claude, *extra]


def best_python():
    """The newest Python 3 on this machine, to run the daemon: macOS's own python3 (3.9) no longer gets security fixes,
    and PATH often lists it ahead of Homebrew's. PEERLINK_PYTHON picks one outright."""
    if os.environ.get("PEERLINK_PYTHON"):
        return os.environ["PEERLINK_PYTHON"]
    best, best_ver = sys.executable, sys.version_info[:2]
    names = ["python3", "python"] + [f"python3.{n}" for n in range(20, 9, -1)]
    found = {shutil.which(n) for n in names} | {f"{d}/{n}" for d in ("/opt/homebrew/bin", "/usr/local/bin") for n in names}
    for p in sorted(p for p in found if p and os.access(p, os.X_OK)):
        try:
            out = subprocess.run([p, "-c", "import sys; print(*sys.version_info[:2])"], capture_output=True, text=True, timeout=5).stdout.split()
            ver = (int(out[0]), int(out[1]))
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            continue
        if ver > best_ver:
            best, best_ver = p, ver
    return best


def find_hc():
    """herdr's hc, which runs programs in terminals the herdr app shows; '' when it isn't installed. A test's daemon
    gets only the fake one PEERLINK_HC names: the real one would type into, start or close your own terminals."""
    if launches_off():
        return test_program("PEERLINK_HC")
    return shutil.which("hc") or next((p for p in (os.path.expanduser("~/.local/bin/hc"), "/opt/homebrew/bin/hc", "/usr/local/bin/hc") if os.access(p, os.X_OK)), "")


def asker_space(hc, rec, cwd):
    """The herdr app space a hire goes in: that of the asking agent's own terminal (the herdr.space label of its hc
    terminal, else of the terminal running its process). Its folder picks a terminal only when neither is known: the
    folder it registered in may be another agent's now. '' when it isn't in one."""
    addr = pl.hc_address(rec.get("terminal") or "")
    if addr:
        space = (pl.hc_terminal(addr).get("labels") or {}).get("herdr.space") or ""
        if space:
            return space
    pid = int(rec.get("pid") or 0)
    if pid:
        return pl.hc_app_space(hc, "", pid)
    return "" if addr or not cwd else pl.hc_app_space(hc, cwd)


def launch_hc(hc, claude, sp):
    """Start the agent in a herdr terminal: (how, "") or ("", why not). It outlives the terminal the daemon was
    started from, and is removed once it exits, so a retired agent's terminal doesn't linger. Any agent that won't lead
    its space gets its space's lead's terminal as parent, so herdr nests it under the lead (a worker whose space has no
    running lead, under whoever hired it); the lead itself has no parent."""
    if sp.get("hc") and pl.hc_pid(sp["hc"]):
        return f"still starting in the herdr app (hc attach {sp['hc']})", ""
    name = re.sub(r"[^a-z0-9_-]", "-", (sp.get("name") or os.path.basename(sp["dir"])).lower())[:24].strip("-") + "-" + sp["id"]
    asker = sp.get("requester") or {}
    with pl.lock:
        hirer = pl.sessions.get(asker.get("id") or "") or {}
        pspace = sp.get("space") or (pl.space_of(hirer)[0] if hirer else "")
        head = pl.lead_rec(pspace) if pspace and pspace != pl.DEFAULT_SPACE else None
        leads_it = bool(pspace) and not sp.get("worker") and pl.space_lead(pspace)[0] == sp["dir"]
    under = None if leads_it else head or (hirer if sp.get("worker") else None)
    parent = pl.lead_terminal((under or {}).get("terminal") or "")
    argv = [hc, "run", "--bg", "--json", *(["--parent", parent, "--no-notify"] if parent else ["--no-parent"]), "--outlive-parent",
            "--rm", "--cwd", sp["dir"], "--name", name[:32],
            "--label", f"peerlink.spawn={sp['id']}", "--label", f"peerlink.space={sp.get('space') or ''}"]
    if pl.config.get("herdr_first"):
        # The herdr adapter follows terminals by this exact-match marker; peerlink.agent names the agent in it.
        argv += ["--label", "peerlink=1", "--label", f"peerlink.agent={sp.get('name') or os.path.basename(sp['dir'])}"]
    # The herdr app shows a terminal only once it's in one of its spaces: a hire goes in its lead's, as a new tab.
    space = asker_space(hc, hirer, asker.get("cwd") or "")
    tab = ""
    if space:
        # A tab id the app doesn't know yet becomes a new tab with that id, so it can be named after the agent.
        tab = "tb" + secrets.token_hex(16)
        argv += ["--label", f"herdr.space={space}", "--label", f"herdr.tab={tab}"]
    argv += declared_argv(sp, claude_argv(claude, launch_args(sp)))
    r = subprocess.run(argv, timeout=20, capture_output=True, text=True)
    if r.returncode != 0:
        return "", (r.stderr or r.stdout).strip()[:300] or f"hc exited with {r.returncode}"
    try:
        out = json.loads(r.stdout)
        address = out.get("address") or (out.get("terminal") or {}).get("address") or ""
    except ValueError:
        address = ""
    sp["hc"] = address or name[:32]
    if tab:
        threading.Thread(target=pl.name_herdr_tab, args=(tab, sp.get("name") or os.path.basename(sp["dir"])), daemon=True).start()
    return f"in the herdr app (hc attach {sp['hc']})", ""


def launch_cursor(sp):
    """Start a Cursor agent as a visible herdr tab: (how, "") or ("", why not). There is no --bg. --force, --yolo,
    -f and --sandbox enabled, from the spawn or from config, refuse the launch."""
    if not pl.config.get("cursor_agents"):
        return "", "cursor agents are off"
    cli = cursor_agents.find_cli()
    if not cli:
        return "", "the Cursor CLI isn't under ~/.local/share/cursor-agent/versions (the cursor-agent on PATH is a different program)"
    hc = find_hc()
    if not hc:
        return "", "a Cursor agent opens as a herdr tab, and hc isn't installed"
    if not sp.get("name"):
        return "", "a Cursor agent needs a name"
    try:
        command = cursor_agents.command_argv(
            cli, sp.get("name") or "", sp.get("space") or "", sp.get("dir") or "", sp.get("prompt") or "",
            model=sp.get("model") or "", resume=sp.get("resume") or "",
            extra=cursor_agents.extra_flags(sp, pl.config))
    except cursor_agents.CursorRefused as err:
        return "", str(err)
    if sp.get("hc") and pl.hc_pid(sp["hc"]):
        return f"still starting in the herdr app (hc attach {sp['hc']})", ""
    name = re.sub(r"[^a-z0-9_-]", "-", (sp.get("name") or os.path.basename(sp["dir"])).lower())[:24].strip("-") + "-" + sp["id"]
    asker = sp.get("requester") or {}
    with pl.lock:
        hirer = pl.sessions.get(asker.get("id") or "") or {}
        pspace = sp.get("space") or (pl.space_of(hirer)[0] if hirer else "")
        head = pl.lead_rec(pspace) if pspace and pspace != pl.DEFAULT_SPACE else None
        leads_it = bool(pspace) and not sp.get("worker") and pl.space_lead(pspace)[0] == sp["dir"]
    under = None if leads_it else head or (hirer if sp.get("worker") else None)
    parent = pl.lead_terminal((under or {}).get("terminal") or "")
    # The herdr app shows the terminal in the asking agent's space, as a new tab. No --bg: the tab is visible.
    space = asker_space(hc, hirer, asker.get("cwd") or "")
    tab = "tb" + secrets.token_hex(16) if space else ""
    try:
        argv = cursor_agents.hc_run_argv(hc, {**sp, "hc_name": name[:32]}, command, parent=parent, space=space, tab=tab)
    except cursor_agents.CursorRefused as err:
        return "", str(err)
    r = subprocess.run(argv, timeout=20, capture_output=True, text=True)
    if r.returncode != 0:
        return "", (r.stderr or r.stdout).strip()[:300] or f"hc exited with {r.returncode}"
    try:
        out = json.loads(r.stdout)
        address = out.get("address") or (out.get("terminal") or {}).get("address") or ""
    except ValueError:
        address = ""
    sp["hc"] = address or name[:32]
    sp["harness"] = "cursor"
    sp["runtime"] = pl.clean_runtime({"harness": "cursor", "model": sp.get("model") or ""})
    return f"in the herdr app (hc attach {sp['hc']})", ""


def launch(sp):
    """Start the agent in the folder: (how, "") when it started, ("", why not) when it didn't. A Cursor agent
    (cursor_agents on, harness cursor) opens as a visible herdr tab. Otherwise Claude Code, in a herdr terminal
    when hc is installed, else tmux, else (on a Mac) a Terminal window."""
    sink = os.environ.get("PEERLINK_TEST_LAUNCH") if pl.SCRATCH_HOME else None
    if sink:  # a test's daemon: what would start is a line in a file the test reads
        with open(sink, "a") as f:
            f.write(json.dumps({"dir": sp["dir"], "args": launch_args(sp), "agent": sp.get("declares") or ""}) + "\n")
        return "in the test's launch file", ""
    if launches_off():  # a test's daemon never starts a real Claude Code: it would outlive the test in your herdr or tmux
        return "", "a test daemon starts no real agents (set PEERLINK_TEST_LAUNCH to record what would start)"
    if pl.config.get("cursor_agents") and (cursor_agents.is_cursor(sp.get("runtime")) or cursor_agents.is_cursor(sp.get("harness"))):
        return launch_cursor(sp)
    claude = find_claude()
    if not claude:
        return "", "Claude Code (claude) isn't on this machine's PATH"
    # herdr is optional: used only when it's installed and not turned off; nothing else in peerlink needs it.
    hc = find_hc() if pl.config.get("use_herdr", True) else ""
    if hc:
        try:
            how, err = launch_hc(hc, claude, sp)
            if how:
                return how, ""
            pl.log("spawn", sp["id"], "hc couldn't start it, trying tmux:", err)
        except (OSError, subprocess.SubprocessError) as err:
            pl.log("spawn", sp["id"], "hc couldn't start it, trying tmux:", err)
    tmux = shutil.which("tmux") or next((p for p in ("/opt/homebrew/bin/tmux", "/usr/local/bin/tmux") if os.access(p, os.X_OK)), "")
    try:
        if tmux:
            name = "peerlink-" + re.sub(r"[^A-Za-z0-9_-]", "-", os.path.basename(sp["dir"]))[:30] + "-" + sp["id"]
            # One started for this before is still there: its agent hasn't registered yet, so don't start a second.
            if subprocess.run([tmux, "has-session", "-t", "=" + name], timeout=10, capture_output=True).returncode == 0:
                pane = subprocess.run([tmux, "capture-pane", "-p", "-t", f"={name}:"], timeout=10, capture_output=True, text=True).stdout
                if "trust this folder" in pane:
                    return "", f"Claude Code there is waiting for you to trust the folder: run tmux attach -t {name} and choose \"Yes, I trust this folder\""
                return f"still starting in tmux (tmux attach -t {name})", ""
            subprocess.run([tmux, "new-session", "-d", "-s", name, "-c", sp["dir"], *declared_argv(sp, claude_argv(claude, launch_args(sp)))], check=True, timeout=10, capture_output=True)
            sp["tmux"] = name
            return f"in tmux (tmux attach -t {name})", ""
        if sys.platform == "darwin":
            quote = lambda v: '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
            # Terminal runs your shell, so an alias of yours named claude applies by itself.
            inner = claude_argv(claude, launch_args(sp))
            # An alias of yours: type the command line your shell would run, after the agent's name.
            env_word = shlex.quote(f"PEERLINK_AGENT={sp.get('declares') or ''}")
            run = quote(f"export {env_word} && {inner[-1]}") if inner[0] != claude else " & \" \" & ".join(f"quoted form of {quote(a)}" for a in declared_argv(sp, inner))
            script = f'tell application "Terminal" to do script "cd " & quoted form of {quote(sp["dir"])} & " && " & {run}'
            subprocess.run(["osascript", "-e", script], check=True, timeout=15, capture_output=True)
            return "in a new Terminal window", ""
    except (OSError, subprocess.SubprocessError) as err:
        return "", f"could not start it: {err}"
    return "", "starting an agent needs tmux on this machine"


def start_spawn(sp, via):
    """Start an approved spawn, or queue a worker while the cap is reached; a queued one starts when a slot frees."""
    cap = int(pl.config.get("max_live_spawns") or 0)
    with pl.lock:
        busy = len([x for x in pl.live_workers() if x is not sp]) if sp.get("worker") and cap else 0  # never itself
        if cap and busy >= cap:
            sid = sp["id"]
            if sp["status"] != "queued":
                sp["status"], sp["updated"] = "queued", time.time()
                spawn_told(sp, f"{sid} is queued: {busy} of {cap} workers are running, the most your user allows at once. "
                               f"It starts in {sp['dir']} when one retires, and you'll be told.")
                save_spawns()
            return
    sid = sp["id"]
    why = make_worktree(sp)
    if not why and (sp.get("worktree") or not claude_config_in(sp["dir"])):
        # A folder Claude Code doesn't trust stops the new agent at its trust question with nobody watching, so it
        # never joins. Trusted for it: a worktree peerlink made, or a folder with no Claude settings, hooks or MCP
        # servers of its own (trusting one that has them would run them with nobody having looked).
        trust_folder(sp["dir"])
    if why:
        with pl.lock:
            sp["status"], sp["note"] = "failed", why
            spawn_told(sp, f"{sid} didn't start: {why}")
            save_spawns()
        return
    how, err = launch(sp)
    with pl.lock:
        if err:
            sp["status"], sp["note"] = "failed", err
            spawn_told(sp, f"Your user approved {sid}, but the agent in {sp['dir']} didn't start: {err}")
        else:
            # Stamped now: a worker that sat in the queue longer than the grace window would otherwise take no slot
            # until it registers, and every queued one would start at once.
            sp["status"], sp["note"], sp["updated"] = "started", how, time.time()
            # The first prompt waits for the new agent's folder, as a message from whoever asked, so replies go back.
            req = pl.sessions.get(sp["requester"]["id"]) or pl.successor(sp["requester"]["cwd"])
            msg = {"id": f"m{pl.next_msg[0]}", "ts": time.time(), "from": req["id"] if req else "peerlink",
                   "from_name": pl.display_name(req) if req else sp["requester"]["name"], "from_host": pl.HOSTNAME,
                   "from_cwd": sp["requester"]["cwd"], "to_cwd": sp["dir"], "from_space": sp["space"], "to_space": sp["space"],
                   "text": sp["prompt"], "expects_reply": True, "reply_to": None, "hops": 0, "status": "queued", "v": 2}
            pl.next_msg[0] += 1
            # Held for the agent this starts, never one already running there: that may be the one that asked.
            msg["to"], msg["to_name"] = f"spawn:{sid}", f"the agent starting for {sid}"
            pl.deliver(None, msg)
            pl.record(msg)
            approved = (f"{sid} was approved automatically (your user lets this folder's agents start agents without asking)"
                        if via == "auto-approve" else f"{sid} left the queue" if via == "queue" else f"Your user approved {sid}")
            spawn_told(sp, f"{approved}: an agent is starting in {sp['dir']} {how}, and your first prompt is waiting for it ({msg['id']}).")
        save_spawns()
