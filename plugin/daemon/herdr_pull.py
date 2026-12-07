"""Update & install herdr mods, the update part: bring the mods folder, a git checkout, up to date before installing.

It pulls only when that can't lose anything: the folder is the top of a git checkout, on its default branch, with no
local changes to tracked files, and the new commits are a fast-forward. Otherwise it leaves the folder as it is and
says why in plain words. A clean checkout on another branch that is simply behind its upstream may be pulled anyway
when you ask (anyway=True). Nothing here ever resets, stashes, checks out or discards anything: the only commands
that change the folder are `git merge --ff-only`, after a `git fetch`.

git runs with a timeout and never prompts (no terminal, no askpass, ssh in batch mode), so a remote that wants a
password or doesn't answer reads as "couldn't reach", and the install goes on with what's there."""
import os
import shutil
import subprocess

FETCH_TIMEOUT_S = 30
GIT_TIMEOUT_S = 10


def _env():
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", LC_ALL="C", LANG="C")
    env.pop("GIT_ASKPASS", None)
    env.pop("SSH_ASKPASS", None)
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o ConnectTimeout=15")
    return env


# The mods folder is a checkout peerlink doesn't control: its own config must not run anything (hooks, an fsmonitor,
# askpass or credential helpers, ext:: remotes).
SAFE = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "core.askPass=", "-c", "credential.helper=",
        "-c", "protocol.ext.allow=never")


def _git(src, *args, timeout=GIT_TIMEOUT_S):
    """(ok, stdout stripped, stderr stripped). A missing git or a timeout is a failure, never an exception."""
    git = shutil.which("git")
    if not git:
        return False, "", "git isn't installed"
    try:
        r = subprocess.run([git, "-C", src, *SAFE, *args], capture_output=True, text=True, timeout=timeout, env=_env(),
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, "", f"git {args[0]} took longer than {timeout} seconds"
    except OSError as e:
        return False, "", str(e)
    return r.returncode == 0, r.stdout.strip(), r.stderr.strip()


def _version(src):
    try:
        with open(os.path.join(src, "VERSION"), encoding="utf-8") as f:
            return f.readline().strip()[:40]
    except OSError:
        return ""


def _first_line(text):
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    return (lines[0] if lines else "")[:200]


def update(src, anyway=False):
    """Fetch and fast-forward the checkout at src when it's safe. Returns a dict for the web UI:
    pulled: bool; from/to: short commit ids, from_version/to_version: VERSION before and after, commits: how many;
    why: a plain sentence when it didn't pull and that matters (empty when it's simply up to date);
    can_pull_anyway: True only for a clean checkout off its default branch that is simply behind;
    fetched: False when the remote couldn't be reached (what's there is installed)."""
    out = {"pulled": False, "why": "", "can_pull_anyway": False, "fetched": False}
    if not os.path.isdir(os.path.join(src, ".git")) and not os.path.isfile(os.path.join(src, ".git")):
        out["why"] = "it isn't a git checkout, so there's nothing to pull: installed what's in the folder"
        return out
    ok, top, err = _git(src, "rev-parse", "--show-toplevel")
    if not ok:
        out["why"] = f"git couldn't read the folder ({_first_line(err) or 'not a git checkout'}): installed what's there"
        return out
    if os.path.realpath(top) != os.path.realpath(src):
        out["why"] = "the folder is inside a bigger git checkout, not the top of its own: installed what's there"
        return out
    ok, branch, _ = _git(src, "symbolic-ref", "--short", "-q", "HEAD")
    if not ok or not branch:
        out["why"] = "the folder is on a single commit, not a branch: installed what's there"
        return out
    ok, upstream, _ = _git(src, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
    if not ok or not upstream:
        out["why"] = f"its branch {branch} doesn't follow a branch on a remote: installed what's there"
        return out
    remote = upstream.split("/", 1)[0]
    ok, _, err = _git(src, "fetch", "--quiet", "--no-tags", remote, timeout=FETCH_TIMEOUT_S)
    out["fetched"] = ok
    if not ok:
        out["why"] = f"couldn't reach {remote} ({_first_line(err) or 'no answer'}): installed what's there"
        # What it last fetched still tells whether it's behind, but it isn't pulled offline: say so and stop.
        return out
    ok, counts, _ = _git(src, "rev-list", "--left-right", "--count", "HEAD...@{upstream}")
    try:
        ahead, behind = (int(x) for x in counts.split())
    except ValueError:
        out["why"] = f"couldn't compare it with {upstream}: installed what's there"
        return out
    if not behind:
        if ahead:
            out["why"] = f"it has {ahead} commit{'s' if ahead != 1 else ''} of its own that {upstream} doesn't have, and nothing new to pull"
        return out
    if ahead:
        out["why"] = (f"it and {upstream} have both moved on ({ahead} commit{'s' if ahead != 1 else ''} here, {behind} there), so "
                      "it can't simply catch up: merge or rebase it yourself, then install again")
        return out
    ok, changes, _ = _git(src, "status", "--porcelain", "--untracked-files=no")
    if not ok:
        out["why"] = "git couldn't tell whether it has local changes: installed what's there"
        return out
    if changes:
        n = len(changes.splitlines())
        out["why"] = (f"it has {n} changed file{'s' if n != 1 else ''} not committed ({behind} new commit{'s' if behind != 1 else ''} "
                      f"wait{'' if behind != 1 else 's'} on {upstream}): commit or put them aside, then install again")
        return out
    _, default, _ = _git(src, "symbolic-ref", "--short", "-q", f"refs/remotes/{remote}/HEAD")
    if not default:
        for name in ("main", "master"):
            if _git(src, "rev-parse", "-q", "--verify", f"refs/remotes/{remote}/{name}")[0]:
                default = f"{remote}/{name}"
                break
    if upstream != default and not anyway:
        out["why"] = (f"it's on branch {branch}, not {default.split('/', 1)[-1] if default else 'its main branch'}; "
                      f"{upstream} has {behind} new commit{'s' if behind != 1 else ''}")
        out["can_pull_anyway"] = True
        return out
    _, before, _ = _git(src, "rev-parse", "--short=12", "HEAD")
    from_version = _version(src)
    ok, _, err = _git(src, "merge", "--ff-only", "--quiet", "@{upstream}", timeout=FETCH_TIMEOUT_S)
    if not ok:
        out["why"] = f"git wouldn't fast-forward it ({_first_line(err) or 'no reason given'}): installed what's there"
        return out
    _, after, _ = _git(src, "rev-parse", "--short=12", "HEAD")
    out.update(pulled=True, commits=behind, upstream=upstream, **{"from": before, "to": after,
               "from_version": from_version, "to_version": _version(src)})
    return out
