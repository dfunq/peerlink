"""Named agents: ~/.peerlink/agents/<name>/AGENT.md. Who an agent is comes from its file's folder name, declared when
it starts (PEERLINK_AGENT, set by `peerlink start <name>`), never from the folder it runs in. A file is frontmatter
(description, cwd, space, leads, model, effort, memory) and, below it, what the agent is there for. AGENTS.md beside
agents/ is said to every named agent. Nothing here grants a permission: agents can edit these files."""
import json
import os
import re
import time

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
# Words messages are routed by, and folders agents/ already holds.
ID_SHAPED = re.compile(r"a[0-9]+")
HEX = re.compile(r"[0-9a-f-]+")
RESERVED = {"user", "you", "peerlink", "space", "lead", "everyone", "all", "discord", "telegram", "slack", "teams", "agents", "replies", "guest"}
KEYS = ("description", "cwd", "space", "leads", "model", "effort", "memory")
ROLE_MAX = 8000


def valid(name):
    """Whether `name` can be a named agent's: never one shaped like an agent's id (a12) or a session's (hex and
    dashes, eight hex digits or more), so a file put in the agents folder by hand can't pass for another agent."""
    return (isinstance(name, str) and bool(NAME.fullmatch(name)) and name not in RESERVED and not name.startswith("guest-")
            and not ID_SHAPED.fullmatch(name) and not (HEX.fullmatch(name) and len(name.replace("-", "")) >= 8))


def path(home, name):
    return os.path.join(home, "agents", name, "AGENT.md")


def parse(text):
    """(frontmatter as a dict of the keys above, the body)."""
    front = {}
    m = re.match(r"---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.S)
    if not m:
        return front, text.strip()
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip().lower() in KEYS:
            front[key.strip().lower()] = value.strip().strip("\"'")
    return front, text[m.end():].strip()


cache = {}  # path -> (mtime_ns, size, what it said)
# A file modified this lately isn't cached: a second edit of the same size in the same clock tick would look unchanged.
SETTLED_NS = 2 * 10**9


def read(home, name):
    """A named agent as its file says it, None when there's no such agent."""
    if not valid(name):
        return None
    p = path(home, name)
    now = time.time_ns()
    try:
        st = os.stat(p)
        stamp = (st.st_mtime_ns, st.st_size)
        if p in cache and cache[p][:2] == stamp:
            return cache[p][2]
        with open(p, encoding="utf-8") as f:
            front, body = parse(f.read())
    except (OSError, UnicodeDecodeError):
        cache.pop(p, None)
        return None
    got = {"name": name, **{k: front.get(k, "") for k in KEYS}, "role": body[:ROLE_MAX]}
    for k in ("cwd", "memory"):
        got[k] = os.path.abspath(os.path.expanduser(got[k])) if got[k] else ""
    if now - st.st_mtime_ns >= SETTLED_NS:
        cache[p] = (*stamp, got)
    return got


def names(home):
    try:
        found = os.listdir(os.path.join(home, "agents"))
    except OSError:
        return []
    return sorted(n for n in found if valid(n) and os.path.isfile(path(home, n)))


def shared(home):
    try:
        with open(os.path.join(home, "AGENTS.md"), encoding="utf-8") as f:
            return f.read().strip()[:ROLE_MAX]
    except (OSError, UnicodeDecodeError):
        return ""


def write(home, name, front, body=""):
    """A new agent's file; False when it has one already (never overwritten)."""
    p = path(home, name)
    if not valid(name) or os.path.exists(p):
        return False
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    lines = [f"name: {name}"] + [f"{k}: {front[k]}" for k in KEYS if front.get(k)]
    with open(p, "x", encoding="utf-8") as f:
        f.write("---\n" + "\n".join(lines) + "\n---\n" + (body.strip() + "\n" if body.strip() else ""))
    return True


# -- Claude Code agent definitions (herdr_first) ----------------------------------------------------------------------
# With herdr_first on, a named agent is Claude Code's own definition, ~/.claude/agents/<name>.md, started with
# `claude --agent <name>`. What Claude Code has no field for (the agent's folder, space, the space it leads, its memory
# folder) stays with peerlink, in named.json beside agents/. Each AGENT.md is copied over once; the old file stays, so
# the old path keeps working while herdr_first is off.
REGISTRY_KEYS = ("cwd", "space", "leads", "memory")
CLAUDE_KEYS = ("description", "model", "effort", "tools", "initialPrompt")


def claude_dir():
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "agents")


def claude_path(name, where=None):
    return os.path.join(where or claude_dir(), name + ".md")


def registry_path(home):
    return os.path.join(home, "named.json")


def registry(home):
    """{name: {cwd, space, leads, memory}} for the agents moved to Claude Code definitions."""
    try:
        with open(registry_path(home), encoding="utf-8") as f:
            got = json.load(f)
        return {k: v for k, v in got.items() if valid(k) and isinstance(v, dict)} if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def yaml_value(value):
    """One frontmatter value Claude Code reads back as the same string."""
    value = " ".join(str(value).split())
    return json.dumps(value) if not value or re.search(r"[:#\[\]{}&*!|>'\"%@`,]|^[-?\s]|\s$", value) else value


def claude_text(own):
    """A Claude Code agent definition for a peerlink named agent: its role is the definition's prompt."""
    lines = [f"name: {own['name']}", f"description: {yaml_value(own.get('description') or 'peerlink agent ' + own['name'])}"]
    lines += [f"{k}: {yaml_value(own[k])}" for k in ("model", "effort") if own.get(k)]
    return "---\n" + "\n".join(lines) + "\n---\n" + (own["role"].strip() + "\n" if own.get("role", "").strip() else "")


def migrate(home, where=None):
    """Copy every AGENT.md that hasn't been to a Claude Code definition, never overwriting one, and record its
    peerlink fields in named.json. The names it moved."""
    where = where or claude_dir()
    reg, moved = registry(home), []
    for name in names(home):
        if name in reg:
            continue
        own = read(home, name)
        if not own:
            continue
        try:
            os.makedirs(where, exist_ok=True)
            with open(claude_path(name, where), "x", encoding="utf-8") as f:
                f.write(claude_text(own))
        except FileExistsError:
            pass  # someone's own definition of that name: theirs wins, peerlink adds only its fields
        except OSError:
            continue
        reg[name] = {k: own.get(k, "") for k in REGISTRY_KEYS}
        moved.append(name)
    if moved:
        tmp = f"{registry_path(home)}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(reg, f, indent=2, sort_keys=True)
        os.replace(tmp, registry_path(home))
    return moved


def read_claude(home, name, where=None):
    """A moved named agent, from its Claude Code definition and its peerlink fields, in read()'s shape plus
    definition (the file). None when it hasn't been moved or its definition is gone."""
    if not valid(name):
        return None
    fields = registry(home).get(name)
    p = claude_path(name, where)
    if fields is None:
        return None
    try:
        with open(p, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return None
    front = {}
    m = re.match(r"---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            key, sep, value = line.partition(":")
            if sep and key.strip() in CLAUDE_KEYS:
                value = value.strip()
                try:
                    value = json.loads(value) if value.startswith('"') else value.strip("'")
                except ValueError:
                    pass
                front[key.strip()] = str(value)
    body = text[m.end():].strip() if m else text.strip()
    got = {"name": name, "description": front.get("description", ""), "model": front.get("model", ""),
           "effort": front.get("effort", ""), **{k: str(fields.get(k) or "") for k in REGISTRY_KEYS},
           "role": body[:ROLE_MAX], "definition": p}
    for k in ("cwd", "memory"):
        got[k] = os.path.abspath(os.path.expanduser(got[k])) if got[k] else ""
    return got
