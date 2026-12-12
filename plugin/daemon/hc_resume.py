"""Telling Herdr Core how to bring a Claude Code session back (the program resume protocol, OSC 7577).

Herdr Core restores a kept terminal after a reboot with the resume command its program reported. Claude Code reports
none, so peerlink's hook does it for the session: `claude --resume <session id>` plus the flags the session started
with, and its folder. The report is one escape sequence written to the session's terminal:

    ESC ] 7577 ; pid=<claude pid>:time=<unix s>:argv=<b64>,<b64>...:cwd=<b64>:mac=<sha256 hex> ESC \\

where mac is SHA-256 of the body before ":mac=", then ":", then the terminal's OSC7577_TOKEN. A report with
clear=1 in place of argv/cwd removes the record. The protocol has no way to carry environment variables, and this
module adds a second guard: the command holds only an allowlist of flags, and a flag whose value looks like a secret is
left out. Python stdlib only; also a small CLI the hooks module calls:

    hc_resume.py set <claude pid> <session id> <folder>
    hc_resume.py clear <claude pid>
"""
import base64
import hashlib
import os
import re
import subprocess
import sys
import time

# Flags that take one value / none and are safe to carry over. Anything else (the prompt, system prompts, inline
# settings, anything unknown) is left out: a session that resumes without it is better than one that leaks.
VALUE_FLAGS = {"--model", "--effort", "--permission-mode", "--fallback-model", "--agent", "--add-dir", "--plugin-dir",
               "--settings", "--setting-sources", "--mcp-config", "--allowedTools", "--allowed-tools",
               "--disallowedTools", "--disallowed-tools", "--tools", "--betas", "--output-style"}
BOOL_FLAGS = {"--dangerously-skip-permissions", "--allow-dangerously-skip-permissions", "--verbose", "--chrome",
              "--no-chrome", "--ide", "--strict-mcp-config"}
SECRET_RES = [re.compile(p) for p in (
    r"(?i)\b(sk|pk|rk)-[A-Za-z0-9_-]{8,}",          # API keys
    r"gh[pousr]_[A-Za-z0-9]{16,}", r"github_pat_", r"xox[abprs]-", r"AKIA[0-9A-Z]{12,}", r"AIza[0-9A-Za-z_-]{20,}",
    r"eyJ[A-Za-z0-9_-]{8,}\.",                       # a JWT
    r"(?i)\b(bearer|basic)\s+\S", r"(?i)(pass(word|wd)?|secret|token|api[_-]?key|auth(orization)?|credential|private[_-]?key)\s*[=:]",
    r"://[^/\s:@]+:[^/\s@]+@",                       # a URL with a password
    r"(?i)[?&](key|token|secret|sig|signature|password|auth)=",
    r"^\s*[{\[]",                                    # inline JSON: settings or MCP config that may hold keys
)]
LONG_RUN = re.compile(r"[A-Za-z0-9_-]{32,}")


def looks_secret(value):
    """Whether a flag value may be a secret: a known key shape, a password in a URL, JSON, or a long run of letters
    and digits that isn't a word or a path segment."""
    v = str(value)
    if any(r.search(v) for r in SECRET_RES):
        return True
    for run in LONG_RUN.findall(v):
        if re.search(r"\d", run) and re.search(r"[A-Za-z]", run):
            return True
    return False


def clean_flags(args):
    """The flags of a claude command line worth resuming with: only allowlisted ones, none whose value looks like a
    secret. The prompt, --resume, --continue and the rest are dropped. A list, in order."""
    out, i = [], 0
    args = [str(a) for a in args]
    while i < len(args):
        a = args[i]
        i += 1
        name, eq, val = a.partition("=")
        if name in BOOL_FLAGS and not eq:
            out.append(name)
        elif name in VALUE_FLAGS:
            if not eq:
                if i >= len(args) or args[i].startswith("-"):
                    continue
                val, i = args[i], i + 1
            if val and not looks_secret(val) and not re.search(r"[\x00-\x1f\x7f-\x9f]", val):
                out += [name, val]
    return out


def resume_argv(session_id, args):
    return ["claude", "--resume", session_id] + clean_flags(args)


# -- the report ----------------------------------------------------------------------------------------------------

def _b64(s):
    return base64.b64encode(str(s).encode("utf-8")).decode("ascii")


def _sign(body, token):
    mac = hashlib.sha256(f"{body}:{token}".encode("utf-8")).hexdigest()
    return f"\x1b]7577;{body}:mac={mac}\x1b\\".encode("ascii")


def set_report(token, pid, argv, cwd="", now=None):
    """The bytes that tell the terminal how to resume pid: argv (at most 64 elements, no control characters) in cwd."""
    if not argv or len(argv) > 64 or re.search(r"[\x00-\x1f\x7f-\x9f]", "".join(argv) + cwd):
        raise ValueError("a resume command the protocol can't carry")
    body = f"pid={int(pid)}:time={int(now if now is not None else time.time())}:argv={','.join(_b64(a) for a in argv)}"
    if cwd:
        if not os.path.isabs(cwd):
            raise ValueError("cwd must be absolute")
        body += f":cwd={_b64(cwd)}"
    return _sign(body, token)


def clear_report(token, pid, now=None):
    return _sign(f"pid={int(pid)}:time={int(now if now is not None else time.time())}:clear=1", token)


# -- the process -----------------------------------------------------------------------------------------------------

def process_args(pid):
    """The arguments (not the program) pid was started with, as a list; None when they can't be read."""
    try:
        if sys.platform.startswith("linux"):
            with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
                parts = f.read().split(b"\0")
            if parts and parts[-1] == b"":
                parts.pop()
            return [p.decode("utf-8", "replace") for p in parts[1:]]
        if sys.platform == "darwin":
            return _darwin_args(int(pid))
    except (OSError, ValueError):
        pass
    return None


def _darwin_args(pid):
    import ctypes
    libc = ctypes.CDLL("libc.dylib", use_errno=True)
    mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2
    size = ctypes.c_size_t(0)
    if libc.sysctl(mib, 3, None, ctypes.byref(size), None, 0) != 0 or not size.value:
        return None
    buf = ctypes.create_string_buffer(size.value)
    if libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0) != 0:
        return None
    data = buf.raw[: size.value]
    argc = int.from_bytes(data[:4], "little")
    rest = data[4:]
    end = rest.find(b"\0")  # the executable path
    if end < 0:
        return None
    rest = rest[end:].lstrip(b"\0")
    parts = rest.split(b"\0")
    return [p.decode("utf-8", "replace") for p in parts[1:argc]]


def tty_of(pid):
    """The terminal device pid runs in, or ''."""
    try:
        out = subprocess.run(["ps", "-o", "tty=", "-p", str(int(pid))], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    if not out or out in ("?", "??"):
        return ""
    return out if out.startswith("/") else "/dev/" + out


def write_tty(pid, data):
    """Write the report to pid's terminal in one write. Whether the terminal took it is its own business."""
    dev = tty_of(pid)
    if not dev:
        return False
    try:
        fd = os.open(dev, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        os.write(fd, data)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def usable(env=None):
    """Whether this process runs in a Herdr Core terminal that takes resume reports."""
    env = os.environ if env is None else env
    return bool(env.get("OSC7577_TOKEN") and env.get("HC_TERMINAL_ID"))


def report_set(pid, session_id, cwd, env=None, args=None):
    env = os.environ if env is None else env
    if not usable(env) or not re.fullmatch(r"[0-9a-fA-F-]{8,64}", str(session_id)):
        return False
    argv = resume_argv(session_id, process_args(pid) if args is None else args)
    return write_tty(pid, set_report(env["OSC7577_TOKEN"], pid, argv, cwd if os.path.isabs(cwd or "") else ""))


def report_clear(pid, env=None):
    env = os.environ if env is None else env
    return usable(env) and write_tty(pid, clear_report(env["OSC7577_TOKEN"], pid))


def main(argv):
    try:
        if argv[1] == "set" and len(argv) == 5:
            return 0 if report_set(int(argv[2]), argv[3], argv[4]) else 1
        if argv[1] == "clear" and len(argv) == 3:
            return 0 if report_clear(int(argv[2])) else 1
    except (IndexError, ValueError):
        pass
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
