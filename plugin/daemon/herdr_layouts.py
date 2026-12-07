"""Layout upgrades for Install herdr mods: a layout you already have is yours (herdr-app saves your arrangement into it),
so it's never replaced. A mods repo can instead ship layouts/upgrades.json, a list of named steps per layout, and each
step not yet applied here is applied to your copy. Steps are data, never code: nothing from the mods folder is run.

    {"layouts": {"herdr-work.json": [
        {"name": "git-side", "op": "insert", "parent": "root", "before": "work-panel", "block": {"id": "side-git", ...}},
        {"name": "no-changes", "op": "remove", "id": "changes"},
        {"name": "bar-under-header", "op": "move", "id": "work-panel", "from": "root", "parent": "work-main", "after": "work-body"},
        {"name": "sysmon", "op": "option", "key": "system_monitor", "value": {...}}]}}

- insert adds `block` under `parent` (before or after a sibling id, else last), only if no block with its id exists
  anywhere: a block you moved is left where you put it.
- remove drops the block with that id. A stack showing it shows its first remaining block instead.
- move takes the block with that id out of `from` and puts it under `parent` (before or after a sibling id, else
  last), only while it's still in `from`: a block you moved somewhere else stays there.
- option adds a layout option only if the layout doesn't have one of that name; with `replace: true` it replaces
  the one it has.

A step whose parent or sibling is missing is skipped with a note and tried again next time. Every other step, including
one with nothing left to do, is recorded as applied, so a block you removed after it was added stays removed."""
import copy
import json
import os
import re

UPGRADES = "layouts/upgrades.json"  # as named in notes; joined per platform where it's read
OPS = ("insert", "remove", "move", "option")


def _children(node):
    kids = node.get("children") if isinstance(node, dict) else None
    return kids if isinstance(kids, list) else []


def find(node, ident, parent=None):
    """(node, its parent) for the block with this id, or (None, None)."""
    if not isinstance(node, dict):
        return None, None
    if node.get("id") == ident:
        return node, parent
    for c in _children(node):
        hit = find(c, ident, node)
        if hit[0] is not None:
            return hit
    return None, None


def _drop(parent, node):
    """Takes node out of parent's children; a stack showing it shows its first remaining block instead."""
    parent["children"] = [c for c in parent["children"] if c is not node]
    if parent.get("active") == node.get("id"):
        rest = [c.get("id") for c in parent["children"] if isinstance(c, dict) and c.get("id")]
        if rest:
            parent["active"] = rest[0]
        else:
            parent.pop("active")


def _place(step, kids):
    """Where in kids a step's before/after puts a block: (index, None), or (None, why) when the sibling is missing."""
    for side, shift in (("before", 0), ("after", 1)):
        if step.get(side) is not None:
            ids = [c.get("id") if isinstance(c, dict) else None for c in kids]
            if step[side] not in ids:
                return None, f"{step.get('parent')!r} has no block {step[side]!r} to put it {side}"
            return ids.index(step[side]) + shift, None
    return len(kids), None


def apply_step(layout, step):
    """Applies one step to the layout in place: 'applied', 'already' (nothing to do), or ('skipped', why)."""
    root = layout.get("root", layout) if isinstance(layout.get("root"), dict) else layout
    op = step.get("op")
    if op == "insert":
        block = step.get("block")
        if not isinstance(block, dict) or not isinstance(block.get("id"), str) or not block["id"]:
            return "skipped", "its block has no id"
        if find(root, block["id"])[0] is not None:
            return "already"
        parent = find(root, step.get("parent"))[0]
        if parent is None or not isinstance(parent.get("children"), list):
            return "skipped", f"there's no block {step.get('parent')!r} to put it in"
        at, why = _place(step, parent["children"])
        if why:
            return "skipped", why
        parent["children"].insert(at, copy.deepcopy(block))
        return "applied"
    if op == "remove":
        node, parent = find(root, step.get("id"))
        if node is None:
            return "already"
        if parent is None:
            return "skipped", "the layout's outermost block can't be removed"
        _drop(parent, node)
        return "applied"
    if op == "move":
        node, parent = find(root, step.get("id"))
        if node is None:
            return "already"
        target = find(root, step.get("parent"))[0]
        if parent is not None and target is parent:
            return "already"
        # Somewhere other than `from`: you put it there, so it stays.
        if parent is None or parent.get("id") != step.get("from"):
            return "already"
        if target is None or not isinstance(target.get("children"), list):
            return "skipped", f"there's no block {step.get('parent')!r} to put it in"
        if find(node, step.get("parent"))[0] is not None:
            return "skipped", f"{step.get('parent')!r} is inside {step.get('id')!r}"
        at, why = _place(step, target["children"])
        if why:
            return "skipped", why
        _drop(parent, node)
        # Placed by sibling id, so taking it out of the same list first can't shift the spot.
        at, _ = _place(step, target["children"])
        target["children"].insert(at, node)
        return "applied"
    if op == "option":
        key = step.get("key")
        if not isinstance(key, str) or not key or "value" not in step:
            return "skipped", "it needs a key and a value"
        options = layout.setdefault("options", {})
        if not isinstance(options, dict):
            return "skipped", "the layout's options aren't a list of named options"
        # replace: true swaps in this value even when the layout has the option (a step runs once, so a later change
        # you make to it stays).
        if key in options and not step.get("replace"):
            return "already"
        options[key] = copy.deepcopy(step["value"])
        return "applied"
    return "skipped", f"unknown op {op!r}"


def read_upgrades(src):
    """{layout file name: [steps]} from the mods folder's layouts/upgrades.json, and a note when it can't be used."""
    path = os.path.join(src, *UPGRADES.split("/"))
    if not os.path.isfile(path):
        return {}, ""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as err:
        return {}, f"{UPGRADES} can't be read: {err}"
    layouts = data.get("layouts") if isinstance(data, dict) else None
    if not isinstance(layouts, dict):
        return {}, f"{UPGRADES} has no \"layouts\""
    out = {}
    for name, steps in layouts.items():
        # A plain file name in the layouts folder: never a path that leads anywhere else.
        if not (isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.json", name) and isinstance(steps, list)):
            continue
        out[name] = [s for s in steps if isinstance(s, dict) and isinstance(s.get("name"), str) and s["name"]]
    return out, ""


def upgrade_layouts(src, layouts_dir, record_path, backup):
    """Applies the steps in src's layouts/upgrades.json that haven't run here to the layouts in layouts_dir. `backup`
    is called with a layout's path before it's first changed. The names of applied steps are kept in record_path.
    Returns {"ran": [...], "notes": [...]}, each entry naming its layout."""
    upgrades, note = read_upgrades(src)
    ran, notes = [], [note] if note else []
    if not upgrades:
        return {"ran": ran, "notes": notes}
    try:
        with open(record_path, encoding="utf-8") as f:
            record = json.load(f)
        if not isinstance(record, dict):
            record = {}
    except (OSError, ValueError):
        record = {}
    changed_record = False
    for name, steps in sorted(upgrades.items()):
        path = os.path.join(layouts_dir, name)
        done = record.get(name) if isinstance(record.get(name), list) else []
        todo = [s for s in steps if s["name"] not in done]
        if not todo or not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                layout = json.load(f)
            if not isinstance(layout, dict):
                raise ValueError("not a layout")
        except (OSError, ValueError) as err:
            notes.append(f"{name}: left alone, it can't be read ({err})")
            continue
        applied, newly_done = [], []
        for step in todo:
            result = apply_step(layout, step)
            if result == "applied":
                applied.append(step["name"])
            if isinstance(result, tuple):
                notes.append(f"{name}: skipped {step['name']}: {result[1]}")
            else:
                newly_done.append(step["name"])
        if applied:
            try:
                backup(path)
                tmp = f"{path}.peerlink-{os.getpid()}"
                with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                    f.write(json.dumps(layout, indent=2, ensure_ascii=False) + "\n")
                os.replace(tmp, path)
            except OSError as err:
                notes.append(f"{name}: couldn't be saved ({err}), so nothing was changed")
                continue
            ran += [f"{name}: {s}" for s in applied]
        if newly_done:
            record[name] = done + [s for s in newly_done if s not in done]
            changed_record = True
    if changed_record:
        os.makedirs(os.path.dirname(record_path) or ".", exist_ok=True)
        tmp = f"{record_path}.peerlink-{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2)
        os.replace(tmp, record_path)
    return {"ran": ran, "notes": notes}


def source_version(src):
    """The mods folder's VERSION, or ''."""
    try:
        with open(os.path.join(src, "VERSION"), encoding="utf-8") as f:
            return f.readline().strip()[:40]
    except OSError:
        return ""


def _git_dir(src):
    git = os.path.join(src, ".git")
    if os.path.isfile(git):  # a worktree or submodule: "gitdir: <path>"
        try:
            with open(git, encoding="utf-8") as f:
                line = f.readline().strip()
        except OSError:
            return ""
        if not line.startswith("gitdir:"):
            return ""
        git = os.path.join(src, line[len("gitdir:"):].strip())
    return git if os.path.isdir(git) else ""


def _ref(git_dirs, ref):
    for g in git_dirs:
        try:
            with open(os.path.join(g, *ref.split("/")), encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            pass
        try:
            with open(os.path.join(g, "packed-refs"), encoding="utf-8") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) == 2 and parts[1] == ref:
                        return parts[0]
        except OSError:
            pass
    return ""


def _git_dirs_and_head(src):
    """([the .git folder, and the main repository's for a worktree], HEAD's text), or ([], "")."""
    git = _git_dir(src)
    if not git:
        return [], ""
    dirs = [git]
    try:  # a worktree keeps its refs in the main repository
        with open(os.path.join(git, "commondir"), encoding="utf-8") as f:
            dirs.append(os.path.normpath(os.path.join(git, f.read().strip())))
    except OSError:
        pass
    try:
        with open(os.path.join(git, "HEAD"), encoding="utf-8") as f:
            return dirs, f.read().strip()
    except OSError:
        return [], ""


def head_commit(src):
    """The commit the mods folder has checked out (12 characters), on a branch or detached, or ''."""
    dirs, head = _git_dirs_and_head(src)
    if head.startswith("ref: "):
        head = _ref(dirs, head[len("ref: "):].strip())
    return head[:12] if re.fullmatch(r"[0-9a-f]{40,64}", head or "") else ""


def clone_state(src):
    """Whether the mods folder, a git clone, is at origin's copy of its branch as of its last fetch: {"branch", "head",
    "origin"}, or None when that can't be told. Read from the .git files: git itself is never run in the folder."""
    dirs, head = _git_dirs_and_head(src)
    if not head:
        return None
    if not head.startswith("ref: refs/heads/"):
        return None
    branch = head[len("ref: refs/heads/"):]
    head_sha, origin_sha = _ref(dirs, f"refs/heads/{branch}"), _ref(dirs, f"refs/remotes/origin/{branch}")
    if not head_sha or not origin_sha:
        return None
    return {"branch": branch, "head": head_sha[:12], "origin": origin_sha[:12]}


# What Install herdr mods last installed, written beside the mods (a file, not a folder, so herdr-app runs nothing
# from it): {"version", "commit", "installed_at", "source"}. The Spaces list reads it to tell installed from loaded.
STAMP = "peerlink-version.json"
# What the running herdr app loaded: the herdr-mods Spaces list sets this shared key when it starts (herdr-app
# saves shared state to shared.json): {"version", "commit", "at"}.
LOADED_KEY = "herdr-mods.loaded"


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _clean(rec, keys):
    """The record's keys as short strings or numbers, or None when it has no version."""
    if not rec or not isinstance(rec.get("version"), str) or not rec["version"].strip():
        return None
    out = {}
    for k in keys:
        v = rec.get(k)
        if isinstance(v, str):
            out[k] = v.strip()[:200]
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = v
    return out


def read_stamp(app):
    """What Install herdr mods last installed into this herdr app, or None."""
    return _clean(_read_json(os.path.join(app, "mods", STAMP)), ("version", "commit", "installed_at", "source"))


def write_stamp(app, stamp):
    path = os.path.join(app, "mods", STAMP)
    tmp = f"{path}.peerlink-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(stamp, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def read_loaded(app):
    """The mods version the herdr app loaded, as its Spaces list last recorded it, or None."""
    shared = _read_json(os.path.join(app, "shared.json")) or {}
    rec = shared.get(LOADED_KEY)
    return _clean(rec if isinstance(rec, dict) else None, ("version", "commit", "at"))


def same(a, b):
    """Whether two records name the same mods: the same version, and the same commit when both know theirs."""
    if not a or not b or a.get("version") != b.get("version"):
        return False
    return not (a.get("commit") and b.get("commit")) or a["commit"][:12] == b["commit"][:12]
