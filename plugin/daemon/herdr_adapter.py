"""Spaces and agent presence from herdr, without polling hc.

One subscription: terminals labelled peerlink=1, and the herdr-app document. A doc event names the document and its
version and carries no content, so the spaces come from doc.get, once at subscribe and again on every herdr-app
event, diffed by space id. A labels event that drops peerlink=1 means that agent left. The transport is injected
(a test passes a fake); HcConnect is the real `hc connect` JSON-RPC. Stdlib only.
"""
import json
import queue
import subprocess
import threading

DOC = "herdr-app"
# One subscription carries both: label filters are exact, so the marker is peerlink=1, not a wildcard.
SUBSCRIBE = {"labels": {"peerlink": "1"}, "docs": [DOC]}
MARKER = "peerlink"
MARKER_ON = "1"


def marked(labels):
    """Whether these labels still say the terminal is a peerlink agent."""
    return str((labels or {}).get(MARKER) or "") == MARKER_ON


def document_of(result):
    """The herdr-app document inside a doc.get result, or None when this isn't one."""
    if not isinstance(result, dict):
        return None
    if isinstance(result.get("spaces"), list):
        return result
    for key in ("doc", "content", "document", "value"):
        inner = result.get(key)
        if isinstance(inner, dict) and isinstance(inner.get("spaces"), list):
            return inner
    return None


def spaces_of(result):
    """id -> {id, name, folder, machine} from a doc.get result, or None when it isn't a document."""
    doc = document_of(result)
    if doc is None:
        return None
    out = {}
    for raw in doc["spaces"]:
        if not isinstance(raw, dict):
            continue
        sid = str(raw.get("id") or "")
        if not sid:
            continue
        out[sid] = {"id": sid, "name": str(raw.get("name") or ""), "folder": str(raw.get("folder") or ""),
                    "machine": str(raw.get("machine") or "")}
    return out


def node_terminals(node):
    """(pane id, pane name, terminal address) for each terminal pane under a layout node, in layout order."""
    out = []
    if not isinstance(node, dict):
        return out
    content = node.get("content") if isinstance(node.get("content"), dict) else {}
    addr = content.get("terminal")
    if isinstance(addr, str) and addr:
        out.append((str(node.get("id") or ""), str(node.get("name") or "").strip(), addr))
    for child in node.get("children") or []:
        out.extend(node_terminals(child))
    return out


def tabs_of(doc):
    """Every tab in a herdr-app document: {space, tab, name, panes}, panes [{pane, name, terminal}] in layout order
    (left to right, top to bottom). name is '' for a tab nobody named (herdr calls it by its number)."""
    out = []
    for raw in (doc or {}).get("spaces") or []:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        for tab in raw.get("tabs") or []:
            if not isinstance(tab, dict) or not tab.get("id"):
                continue
            panes = [{"pane": pid, "name": name, "terminal": addr} for pid, name, addr in node_terminals(tab.get("root"))]
            out.append({"space": str(raw["id"]), "tab": str(tab["id"]), "name": str(tab.get("name") or "").strip(), "panes": panes})
    return out


def record_of(event):
    """The terminal record an event carries, {} when it doesn't."""
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    if isinstance(data.get("record"), dict):
        return data["record"]
    term = event.get("terminal")
    if isinstance(term, dict):
        return term
    if isinstance(data.get("terminal"), dict):
        return data["terminal"]
    if "address" in data or "labels" in data:
        return data
    return {}


def terminal_id(event, record):
    """The terminal address an event is about, '' when it names none."""
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    for src in (record, data, event):
        if not isinstance(src, dict):
            continue
        for key in ("address", "terminal", "id"):
            val = src.get(key)
            if isinstance(val, str) and val:
                return val
    return ""


def agent_view(record):
    """{id, name, space, labels} for one terminal, None without an address."""
    if not isinstance(record, dict):
        return None
    labels = record.get("labels") if isinstance(record.get("labels"), dict) else {}
    addr = record.get("address") if isinstance(record.get("address"), str) else ""
    if not addr and isinstance(record.get("id"), str):
        addr = record["id"]
    if not addr:
        return None
    return {"id": addr, "name": str(labels.get("peerlink.agent") or record.get("name") or ""),
            "space": str(labels.get("herdr.space") or ""), "labels": {str(k): str(v) for k, v in labels.items()}}


def terminals_of(result):
    """Terminal records listed in a subscribe result."""
    if isinstance(result, list):
        raw = result
    elif isinstance(result, dict):
        raw = result.get("terminals")
        if not isinstance(raw, list):
            snap = result.get("snapshot")
            raw = snap.get("terminals") if isinstance(snap, dict) else snap
    else:
        raw = None
    return [t for t in raw if isinstance(t, dict)] if isinstance(raw, list) else []


class HerdrAdapter:
    """One hc stream, as callbacks. on_space(change, space) change is added, renamed or removed; space is
    {id, name, folder, machine}. renamed is the same id with a new name, folder or machine. on_agent(change, agent)
    change is joined or left; agent is {id, name, space, labels} and id is the herdr terminal address. on_doc(doc, cause)
    gets the whole herdr-app document after each read, its spaces, tabs and panes, once the space changes are told; cause
    is the event that made it read the document (compact JSON), or 'snapshot' for the first read.
    reader answers doc.get: hc (0.1.23) stops answering requests on a connection once it has subscribed, so the daemon
    reads the document over a second connection. Without one, the stream's own connection is used (tests).
    """

    def __init__(self, transport, on_space=None, on_agent=None, on_doc=None, reader=None):
        self.transport = transport
        self.reader = reader or transport
        self.on_space = on_space or (lambda change, space: None)
        self.on_agent = on_agent or (lambda change, agent: None)
        self.on_doc = on_doc or (lambda doc, cause: None)
        self.spaces = {}
        self.agents = {}

    def run(self):
        """Subscribe once, take the doc snapshot, then follow the stream until it ends."""
        params = {"labels": dict(SUBSCRIBE["labels"]), "docs": list(SUBSCRIBE["docs"])}
        result = self.transport.call("events.subscribe", params)
        self._apply_doc(self.reader.call("doc.get", {"name": DOC}), "snapshot")
        for rec in terminals_of(result):
            self._see(rec)
        for event in self.transport.events():
            self.handle(event)

    def handle(self, event):
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if kind == "doc":
            if str(data.get("name") or "") != DOC:
                return
            self._apply_doc(self.reader.call("doc.get", {"name": DOC}), json.dumps(event, sort_keys=True, default=str)[:400])
            return
        if kind == "labels":
            self._labels(event)
            return
        if kind == "created":
            self._see(record_of(event))
            return
        if kind in ("removed", "finished", "lost"):
            self._leave(terminal_id(event, record_of(event)))

    def _apply_doc(self, result, cause=""):
        after = spaces_of(result)
        if after is None:
            return
        for sid, space in after.items():
            old = self.spaces.get(sid)
            if old is None:
                self.on_space("added", dict(space))
            elif old != space:
                self.on_space("renamed", dict(space))
        for sid, space in self.spaces.items():
            if sid not in after:
                self.on_space("removed", dict(space))
        self.spaces = after
        self.on_doc(document_of(result), cause)

    def _see(self, record):
        if not isinstance(record, dict) or not marked(record.get("labels")):
            return
        view = agent_view(record)
        if not view or self.agents.get(view["id"]) == view:
            return
        fresh = view["id"] not in self.agents
        self.agents[view["id"]] = view
        if fresh:
            self.on_agent("joined", dict(view))

    def _labels(self, event):
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        labels = data.get("labels") if isinstance(data.get("labels"), dict) else None
        record = dict(record_of(event))
        if labels is not None:
            record["labels"] = labels
        tid = terminal_id(event, record)
        if tid and not isinstance(record.get("address"), str):
            record["address"] = tid
        if marked(record.get("labels")):
            self._see(record)
        else:
            self._leave(tid)

    def _leave(self, tid):
        if not tid or tid not in self.agents:
            return  # only an agent we saw join can leave
        self.on_agent("left", dict(self.agents.pop(tid)))


class HcConnect:
    """Line-delimited JSON-RPC to `hc connect`. call(method, params) returns the result; events() yields events.

    Responses and notifications share stdout, so a reader thread splits them. stderr is discarded: an unread pipe
    would stall hc once it fills.
    """

    def __init__(self, argv=None):
        self.argv = list(argv or ["hc", "connect"])
        self.proc = None
        self._io = threading.Lock()
        self._n = 0
        self._wait = {}
        self._events = queue.Queue()

    def _ensure(self):
        if self.proc is not None:
            return
        self.proc = subprocess.Popen(
            self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        threading.Thread(target=self._read, name="hc-connect", daemon=True).start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    self._incoming(msg)
        except (ValueError, OSError):
            pass  # close() closed the pipe under us
        finally:
            self._events.put(None)
            for slot in list(self._wait.values()):
                slot["ready"].set()

    def _incoming(self, msg):
        if msg.get("id") is not None and "method" not in msg:
            slot = self._wait.get(msg["id"])
            if slot is not None and slot.get("msg") is None:
                slot["msg"] = msg
                slot["ready"].set()
            return
        params = msg.get("params")
        event = params if isinstance(params, dict) and params.get("type") else msg
        if isinstance(event, dict) and event.get("type"):
            self._events.put(event)

    def call(self, method, params=None):
        self._ensure()
        with self._io:
            self._n += 1
            n = self._n
            slot = {"ready": threading.Event(), "msg": None}
            self._wait[n] = slot
            body = {"jsonrpc": "2.0", "id": n, "method": method, "params": {} if params is None else params}
            try:
                self.proc.stdin.write(json.dumps(body) + "\n")
                self.proc.stdin.flush()
            except OSError:
                self._wait.pop(n, None)
                raise
        try:
            if not slot["ready"].wait(30) or slot.get("msg") is None:
                raise TimeoutError(method)
        finally:
            self._wait.pop(n, None)
        if slot["msg"].get("error"):
            raise RuntimeError(str(slot["msg"]["error"])[:300])
        return slot["msg"].get("result")

    def close(self):
        """End the hc connect process, if one was started."""
        proc, self.proc = self.proc, None
        if proc is not None:
            try:
                proc.kill()
                proc.wait(5)
            except (OSError, subprocess.SubprocessError):
                pass
            for pipe in (proc.stdin, proc.stdout):
                try:
                    if pipe:
                        pipe.close()
                except OSError:
                    pass

    def events(self):
        while True:
            msg = self._events.get()
            if msg is None:
                return
            yield msg
