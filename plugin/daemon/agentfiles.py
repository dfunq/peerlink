"""Named agents: ~/.peerlink/agents/<name>/AGENT.md. Who an agent is comes from its file's folder name, declared when
it starts (PEERLINK_AGENT, set by `peerlink start <name>`), never from the folder it runs in. A file is frontmatter
(description, cwd, space, leads, model, effort, memory) and, below it, what the agent is there for. AGENTS.md beside
agents/ is said to every named agent. Nothing here grants a permission: agents can edit these files."""
import os
import re

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
# Words messages are routed by, and folders agents/ already holds.
RESERVED = {"user", "you", "peerlink", "space", "lead", "everyone", "all", "discord", "telegram", "slack", "teams", "agents", "replies", "guest"}
KEYS = ("description", "cwd", "space", "leads", "model", "effort", "memory")
ROLE_MAX = 8000


def valid(name):
    return isinstance(name, str) and bool(NAME.fullmatch(name)) and name not in RESERVED and not name.startswith("guest-")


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


def read(home, name):
    """A named agent as its file says it, None when there's no such agent."""
    if not valid(name):
        return None
    p = path(home, name)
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
