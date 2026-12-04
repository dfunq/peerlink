"""Cursor agents as peers: the launch argv, and the fixed line that wakes one.

The program is the newest cursor-agent under ~/.local/share/cursor-agent/versions, never `cursor-agent` or `agent`
on PATH (those start a different host). The argv is --trust and --approve-mcps, an optional --model and --resume,
and the first prompt. --force, --yolo, -f and --sandbox enabled are refused: Cursor keeps its own allowlist.
This module starts nothing; the daemon runs the argv. Stdlib only.
"""
import os

# What an idle Cursor agent is told. A message's own text never goes in this: it can hold a secret.
NUDGE = "You have new peerlink messages: read your inbox."

# An argv element, not a substring. A folder or a prompt that merely mentions one of these is not a flag.
_FORBIDDEN = ("--force", "--yolo", "-f")


class CursorRefused(Exception):
    """The launch asked for a flag Cursor must not be given."""


def is_cursor(value):
    """True when this runtime, harness name or spawn says the agent is Cursor. Anything else is Claude."""
    if isinstance(value, str):
        return value.strip().lower() == "cursor"
    if isinstance(value, dict):
        return str(value.get("harness") or "").strip().lower() == "cursor"
    return False


def find_cli(home=None):
    """The newest executable cursor-agent under <home>/.local/share/cursor-agent/versions, or '' when there is none.

    Version directory names sort lexicographically; the dated folders (2026.11.13-...) put the newest last.
    PATH is not consulted."""
    base = os.path.expanduser("~") if home is None else home
    root = os.path.join(base, ".local", "share", "cursor-agent", "versions")
    found = []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return ""
    for name in names:
        path = os.path.join(root, name, "cursor-agent")
        if os.path.isfile(path) and os.access(path, os.X_OK):
            found.append(path)
    return found[-1] if found else ""


def forbidden_reason(argv):
    """The forbidden flag this argv carries, or '' when it carries none."""
    args = [str(a) for a in argv]
    for a in args:
        if a in _FORBIDDEN:
            return a
        for long_flag in ("--force", "--yolo"):
            if a.startswith(long_flag + "="):
                return long_flag
        # A cluster of short flags, such as -fp, carries -f too.
        if a.startswith("-") and not a.startswith("--") and "f" in a.split("=", 1)[0][1:]:
            return "-f"
        if a.replace(" ", "") in ("--sandbox=enabled", "--sandboxenabled"):
            return "--sandbox enabled"
    for a, b in zip(args, args[1:]):
        if a == "--sandbox" and b == "enabled":
            return "--sandbox enabled"
    return ""


def refuse_message(flag):
    return f"refusing to launch Cursor with {flag}: Cursor runs in its own allowlist approval mode"


def _tokens(value):
    """Flag tokens from a string (split on whitespace) or a list. A prompt is passed as a one-element list so a
    sentence is one token, not a flag."""
    if value is None or value == "":
        return []
    if isinstance(value, str):
        return value.split()
    if isinstance(value, (list, tuple)):
        return [a for a in value if a is not None and a != ""]
    return []


def guard(*groups):
    """Raise CursorRefused when any of these flag lists names a forbidden flag."""
    parts = []
    for g in groups:
        parts.extend(_tokens(g))
    why = forbidden_reason(parts)
    if why:
        raise CursorRefused(refuse_message(why))


def extra_flags(sp, cfg):
    """Flag tokens a spawn or config.json carried (cursor_flags, or flags on the request). Not PATH, not the prompt."""
    parts = []
    for src in ((sp or {}).get("cursor_flags"), (sp or {}).get("flags"), (cfg or {}).get("cursor_flags")):
        parts.extend(_tokens(src))
    return parts


def cursor_argv(cli, prompt, model="", resume="", extra=()):
    """[cli, --trust, --approve-mcps, optional --model, optional --resume, prompt]. extra is checked and not appended:
    the only flags Cursor is given are the ones this builds. Raises CursorRefused when a forbidden flag is in it or
    in extra."""
    argv = [cli, "--trust", "--approve-mcps"]
    if model:
        argv += ["--model", str(model)]
    if resume:
        argv += ["--resume", str(resume)]
    if str(prompt or "") != "":
        # The prompt is Cursor's last argv element, where a leading dash would be read as a flag.
        if str(prompt).lstrip().startswith("-"):
            raise CursorRefused("a first prompt can't start with '-': Cursor would read it as a flag")
        argv.append(str(prompt))
    guard(argv, extra)
    return argv


def command_argv(cli, name, space, cwd, prompt, model="", resume="", extra=()):
    """What the herdr tab runs: the three PEERLINK_MCP_* variables, then the Cursor CLI argv."""
    argv = cursor_argv(cli, prompt, model=model, resume=resume, extra=extra)
    return ["/usr/bin/env",
            f"PEERLINK_MCP_NAME={name}",
            f"PEERLINK_MCP_SPACE={space}",
            f"PEERLINK_MCP_CWD={cwd}",
            *argv]


def hc_run_argv(hc, sp, command, parent="", space="", tab=""):
    """hc run for a visible tab, labelled peerlink=1, then the Cursor command. hc's own --bg only detaches hc from
    the daemon (as every herdr launch does); it is not a background agent, and the tab is visible.

    space and tab are the herdr space and the new tab; without them the terminal is still visible, just not placed.
    Raises CursorRefused when the argv that would run carries a forbidden flag."""
    name = str(sp.get("hc_name") or sp.get("name") or "agent")[:32]
    argv = [hc, "run", "--bg", "--json"]
    if parent:
        argv += ["--parent", parent, "--no-notify"]
    else:
        argv.append("--no-parent")
    argv += ["--outlive-parent", "--rm", "--cwd", sp.get("dir") or "", "--name", name,
             "--label", "peerlink=1",
             "--label", "peerlink.agent=" + str(sp.get("name") or ""),
             "--label", "peerlink.spawn=" + str(sp.get("id") or ""),
             "--label", "peerlink.space=" + str(sp.get("space") or "")]
    if space and tab:
        argv += ["--label", f"herdr.space={space}", "--label", f"herdr.tab={tab}"]
    argv.extend(command)
    why = forbidden_reason(argv)
    if why:
        raise CursorRefused(refuse_message(why))
    return argv