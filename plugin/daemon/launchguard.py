"""Tests never start a real Claude Code, herdr terminal, tmux session or Terminal window: what one started would outlive
the run in your own terminals (a real claude in bypassPermissions mode, idle in a temp folder, for days).

install() wraps subprocess.Popen and os.exec* in this process. A program named claude, hc, tmux, osascript or
herdr-app, or a shell asked to run one, is refused unless it lives under the run's temp root (a test's own stub).
A refusal raises RealLaunchBlocked, which is no OSError, so the launch code's `except OSError` can't swallow it, and is
written to the root's blocked-launches.jsonl. testdirs installs it in the test process and checks that file when the
run ends: any refusal there, in this process or a rig daemon's, fails the run. A daemon run with PEERLINK_LAUNCH_GUARD
set to that root (the rig sets it) installs it too. Stdlib only; never installed outside tests."""
import json
import os
import re
import subprocess
import sys

PROGRAMS = {"claude", "hc", "tmux", "osascript", "herdr-app", "herdr"}
SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ksh", "pwsh", "powershell", "cmd"}
# Commands that run the rest of their arguments as another command: the guard looks through them.
WRAPPERS = {"env", "nohup", "setsid", "xargs", "sudo", "time", "nice", "timeout", "stdbuf", "caffeinate", "arch", "exec"}
NAMED = re.compile(r"(?<![\w.-])(" + "|".join(map(re.escape, sorted(PROGRAMS))) + r")(?![\w.-])")
LOG = "blocked-launches.jsonl"


class RealLaunchBlocked(AssertionError):
    """A test tried to start a real claude, hc, tmux or Terminal."""


_root = ""
_installed = False


def _base(prog):
    name = os.path.basename(str(prog)).lower()
    for ext in (".exe", ".cmd", ".bat", ".ps1"):
        if name.endswith(ext):
            return name[: -len(ext)]
    return name


def _inside(path, root):
    try:
        p, r = os.path.realpath(str(path)), os.path.realpath(root)
    except (TypeError, ValueError):
        return False
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def _stubbed(text, name, root):
    """Whether a shell command defines `name` itself, as a function or alias that runs a stub under root (a test of
    how a PowerShell profile's claude is called does this). Running a real claude in a temp folder is not that."""
    defines = re.search(r"(?i)(function\s+" + re.escape(name) + r"\s*\{|alias\s+" + re.escape(name) + r"=)", text)
    return bool(defines and root) and os.path.normcase(os.path.realpath(root)) in os.path.normcase(text)


def refused(argv, shell=False, root=None):
    """Why this command may not run under tests, or '' when it may."""
    root = _root if root is None else root
    if isinstance(argv, (str, bytes)):
        text = argv.decode(errors="replace") if isinstance(argv, bytes) else argv
        if shell:
            m = NAMED.search(text)
            return f"a shell command naming {m.group(1)}" if m and not (root and _inside(text.split()[0], root)) and not _stubbed(text, m.group(1), root) else ""
        argv = [text]
    argv = [a.decode(errors="replace") if isinstance(a, bytes) else str(a) for a in (argv or [])]
    if not argv:
        return ""
    prog = _base(argv[0])
    if prog in PROGRAMS:
        return "" if root and _inside(argv[0], root) else f"a real {prog} ({argv[0]})"
    if prog in WRAPPERS:
        # env VAR=x claude ..., nohup claude ..., xargs -0 claude ...: what follows is the command that runs.
        for i in range(1, len(argv)):
            why = refused(argv[i:], root=root)
            if why:
                return f"{prog} running {why}"
        return ""
    if prog in SHELLS:
        for a in argv[1:]:
            m = NAMED.search(a)
            if m and not (root and _inside(a.split()[0] if a.split() else a, root)) and not _stubbed(a, m.group(1), root):
                return f"{prog} asked to run {m.group(1)}"
    return ""


def _record(argv, why):
    line = json.dumps({"pid": os.getpid(), "why": why, "argv": [str(a) for a in argv] if not isinstance(argv, (str, bytes)) else str(argv)})
    sys.stderr.write(f"launchguard: refused {why}: {line}\n")
    if _root:
        try:
            with open(os.path.join(_root, LOG), "a") as f:
                f.write(line + "\n")
        except OSError:
            pass


def _check(argv, shell=False):
    why = refused(argv, shell)
    if why:
        _record(argv, why)
        raise RealLaunchBlocked(f"tests may not start {why}: stub it, or patch the launcher")


def install(root):
    """Guard this process; root is where test stubs live and blocked-launches.jsonl goes."""
    global _root, _installed
    _root = os.path.realpath(root)
    if _installed:
        return
    _installed = True
    init = subprocess.Popen.__init__

    def guarded_init(self, args, *rest, **kwargs):
        exe = kwargs.get("executable")
        _check([exe, *([] if isinstance(args, (str, bytes)) else list(args)[1:])] if exe else args, kwargs.get("shell", False))
        init(self, args, *rest, **kwargs)

    subprocess.Popen.__init__ = guarded_init
    for name in ("execv", "execve", "execvp", "execvpe", "execl", "execle", "execlp", "execlpe"):
        real = getattr(os, name, None)
        if real is None:
            continue

        def guarded(path, *args, _real=real, _name=name):
            rest = list(args[0]) if _name in ("execv", "execve", "execvp", "execvpe") and args else list(args)
            _check([path, *rest[1:]])
            return _real(path, *args)

        setattr(os, name, guarded)


def blocked(root):
    """Every launch refused under root this run, by any process."""
    try:
        with open(os.path.join(root, LOG)) as f:
            return [json.loads(line) for line in f if line.strip()]
    except (OSError, ValueError):
        return []


if os.environ.get("PEERLINK_LAUNCH_GUARD"):
    install(os.environ["PEERLINK_LAUNCH_GUARD"])
