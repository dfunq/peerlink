#!/usr/bin/env python3
"""peerlink-dictate: the optional voice helper the daemon starts when Voice is on.

It listens to the microphone, finds where speech starts and stops (silero VAD), turns each utterance into text with a
local Whisper (whisper.cpp: on an NVIDIA machine its pinned CUDA build, kept running as whisper-server; otherwise in
this process through pywhispercpp; a whisper-cli on PATH only when that package can't load), and writes one JSON line
per event on stdout for the daemon:

    {"event": "devices", "devices": [...], ...}   the inputs there are, and the default
    {"event": "ready", "device": "..."}           listening on that input (again, after a warning)
    {"event": "engine", "backend": "CUDA", ...}   what Whisper runs on (CPU, CUDA, Metal), and why not the GPU
    {"event": "warning", "device": "...", ...}    that input sends only silence, or the one asked for isn't there
    {"event": "speech", "id": 3}                  utterance 3 started (the daemon locks its target now)
    {"event": "text", "id": 3, "text": "..."}     it ended, and this is what was said
    {"event": "silence", "id": 3}                 it ended with no words (noise)
    {"event": "error", "error": "...", "id": 3}   something is wrong (the id only when one utterance failed)

Every utterance's events carry its id, so its text goes to the tab locked at its own start even when the next one has
started before it was transcribed. Only one helper listens per home: a second one exits at once.

It exits when its stdin closes, so it never outlives the daemon. Nothing leaves the machine: the audio stays in memory
(and, only for the whisper-cli fallback, in a temporary WAV that is removed at once).

Its own venv (numpy, onnxruntime, sounddevice, pywhispercpp: wheels for macOS, Windows and Linux, so no compiler, GPU
or Homebrew) is made on first use by `install`, never in the daemon's Python: the daemon stays standard-library only.
Being its own process also gets it the macOS microphone permission on its own. On Apple silicon pywhispercpp's wheel
runs Whisper on the GPU (Metal); elsewhere on the CPU, except on an NVIDIA machine where the install also fetched
whisper.cpp's CUDA build (see CUDA_BUILDS).

    peerlink_dictate.py install --home DIR       make DIR/venv and fetch silero and the speech model (--model NAME)
    peerlink_dictate.py model --home DIR         fetch one speech model (--model NAME), with progress events
    peerlink_dictate.py listen --home DIR        the microphone (run with DIR/venv's python); --device, --model
    peerlink_dictate.py devices --home DIR       the inputs there are (opens none)
    peerlink_dictate.py file WAV --home DIR      the same events for a recorded 16 kHz mono WAV
"""
import argparse
import array
import hashlib
import io
import json
import math
import os
import platform
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import wave
import zipfile

RATE = 16000
PAUSE_MS = 1200  # this much quiet ends a sentence: short pauses inside one stay in it
CHUNK = 512  # silero's window at 16 kHz: 32 ms
PACKAGES = ("numpy", "onnxruntime", "sounddevice", "pywhispercpp")
# The exact versions of PACKAGES and everything they need, with every file's sha256: pip installs with --require-hashes.
REQUIREMENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dictate-requirements.txt")
DEPS_VERSION = 3  # bump when the requirements or the models change, so an old install is made again
# Each model from a fixed commit, checked against its sha256 before it is put in place.
SILERO_URL = ("https://raw.githubusercontent.com/snakers4/silero-vad/6478567951ae5c9979ad7b234185b5515f4be7a1"
              "/src/silero_vad/data/silero_vad.onnx")  # v5.1.2
SILERO_SHA256 = "2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f"
WHISPER_COMMIT = "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/"
# The speech models to choose from (the web UI's Voice section), each a single ggml file pinned by commit and sha256.
MODELS = {
    "base.en": {"file": "ggml-base.en.bin", "bytes": 147964211,
                "sha256": "a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002",
                "about": "fast on any computer"},
    "small.en": {"file": "ggml-small.en.bin", "bytes": 487614201,
                 "sha256": "c6138d6d58ecc8322097e0f987c32f1be8bb0a18532a3f88f734d1bbf9c41e5d",
                 "about": "more accurate, a little slower"},
    "large-v3-turbo": {"file": "ggml-large-v3-turbo.bin", "bytes": 1624555275,
                       "sha256": "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69",
                       "about": "the most accurate", "fast_on": "gpu"},
}
DEFAULT_MODEL = "base.en"
for _name, _m in MODELS.items():
    _m["url"] = WHISPER_COMMIT + _m["file"]
WHISPER_MODEL = MODELS[DEFAULT_MODEL]["file"]
WHISPER_URL = MODELS[DEFAULT_MODEL]["url"]
WHISPER_SHA256 = MODELS[DEFAULT_MODEL]["sha256"]
WHISPER_CLI = ("whisper-cli", "/opt/homebrew/bin/whisper-cli", "/usr/local/bin/whisper-cli")


class Ids:
    """Utterance ids: a new one at each utterance's speech event; its end takes the oldest not yet ended."""

    def __init__(self):
        self.n = 0
        self.open = []

    def start(self):
        self.n += 1
        self.open.append(self.n)
        return self.n

    def end(self):
        return self.open.pop(0) if self.open else None


_out = [None]  # where events go once stdout is kept for them alone (keep_stdout)


def emit(event, **fields):
    out = _out[0] or sys.stdout
    out.write(json.dumps({"event": event, **fields}) + "\n")
    out.flush()


def keep_stdout():
    """Events only on stdout: anything a native library prints there (whisper.cpp) goes to stderr, helper.log, instead
    of into the daemon's event stream. Only for a real stdout (not one a test has redirected)."""
    if _out[0] is not None or sys.stdout is not sys.__stdout__:
        return
    try:
        sys.stdout.flush()
        _out[0] = os.fdopen(os.dup(1), "w", buffering=1)
        os.dup2(2, 1)
    except (OSError, ValueError, AttributeError):
        _out[0] = None


# -- Where speech starts and stops --------------------------------------------------------------------------------

class Segmenter:
    """Cuts a stream of fixed-size chunks into utterances from each chunk's speech probability.

    push(chunk, prob) returns the events it caused: ("speech",) once enough speech has been heard to count as an
    utterance (min_speech_ms, so a cough doesn't lock a target), then ("end", [chunks]) after silence_ms of quiet or
    max_ms in all. The chunks are opaque (bytes or arrays); a few from just before the speech are kept (pre-roll), so
    the first word isn't clipped.
    """

    def __init__(self, chunk=CHUNK, rate=RATE, speech_prob=0.5, silence_ms=PAUSE_MS, min_speech_ms=250, max_ms=30000,
                 pre_roll_ms=200):
        per = chunk / rate * 1000.0
        self.speech_prob = speech_prob
        self.silence_needed = max(1, int(silence_ms / per))
        self.min_speech = max(1, int(min_speech_ms / per))
        self.max_chunks = max(1, int(max_ms / per))
        self.pre_roll = max(0, int(pre_roll_ms / per))
        self._reset()
        self._before = []

    def _reset(self):
        self.chunks = []
        self.speech = 0
        self.quiet = 0
        self.started = False

    def push(self, chunk, prob):
        out = []
        speaking = prob >= self.speech_prob
        if not self.chunks and not speaking:
            self._before = (self._before + [chunk])[-self.pre_roll:] if self.pre_roll else []
            return out
        if not self.chunks:
            self.chunks = list(self._before)
            self._before = []
        self.chunks.append(chunk)
        if speaking:
            self.speech += 1
            self.quiet = 0
            if not self.started and self.speech >= self.min_speech:
                self.started = True
                out.append(("speech",))
        else:
            self.quiet += 1
            if self.quiet >= self.silence_needed:
                out.extend(self._finish(trim=True))
                return out
        if len(self.chunks) >= self.max_chunks:
            out.extend(self._finish())
        return out

    def flush(self):
        """End the utterance in progress (the stream stopped)."""
        return self._finish() if self.chunks else []

    def _finish(self, trim=False):
        started, chunks = self.started, self.chunks
        self._reset()
        if not started:
            return []  # a blip shorter than min_speech: not an utterance
        if trim:  # ended by silence: keep only a little of it
            chunks = chunks[:len(chunks) - self.silence_needed + self.pre_roll]
        return [("end", chunks)]


def energy_prob(samples):
    """A stand-in for silero with no dependencies: loudness, mapped onto 0..1 (0.5 is about -42 dBFS). Good enough for
    recorded speech against silence; silero is what the helper uses on a live microphone."""
    if not samples:
        return 0.0
    rms = math.sqrt(sum(s * s for s in samples) / len(samples)) / 32768.0
    if rms <= 0:
        return 0.0
    db = 20 * math.log10(rms)
    return max(0.0, min(1.0, (db + 60) / 36.0))


class Silero:
    """silero VAD (v5, ONNX) with its recurrent state, one chunk of float32 audio at a time."""

    def __init__(self, path):
        import numpy as np
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = opts.intra_op_num_threads = 1
        self.np = np
        self.session = ort.InferenceSession(path, sess_options=opts, providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self):
        self.state = self.np.zeros((2, 1, 128), dtype=self.np.float32)
        self.context = self.np.zeros((1, 64), dtype=self.np.float32)

    def __call__(self, chunk_f32):
        np = self.np
        x = np.concatenate([self.context, chunk_f32.reshape(1, -1)], axis=1)
        out, self.state = self.session.run(None, {"input": x, "state": self.state, "sr": np.array(RATE, dtype=np.int64)})
        self.context = x[:, -64:]
        return float(out.reshape(-1)[0])


# -- Speech to text -----------------------------------------------------------------------------------------------

def whisper_cli():
    for name in WHISPER_CLI:
        found = shutil.which(name)
        if found:
            return found
    return ""


def write_wav(path, pcm16):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm16)


def threads():
    return max(1, min(8, (os.cpu_count() or 4) - 1))


class Whisper:
    """whisper.cpp in this process (pywhispercpp): the model is loaded once, so each utterance after the first takes
    tens of milliseconds, where whisper-cli loads it again every time."""

    def __init__(self, path):
        from pywhispercpp.model import Model  # ImportError when the package isn't here
        import numpy as np
        if not os.path.exists(path):
            raise OSError(f"the speech model {os.path.basename(path)} is missing")
        self.np = np
        # These parameters work on 1.2.0 (Intel Macs) and 1.5.x alike.
        self.model = Model(path, n_threads=threads(), print_progress=False, print_realtime=False)

    def __call__(self, pcm16):
        np = self.np
        audio = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        segments = self.model.transcribe(audio, language="en")
        return clean_text("\n".join(str(getattr(s, "text", s)) for s in segments))


def _tag(engine, backend, why=""):
    """Mark an engine with the backend it runs on (CPU, CUDA, Metal) and, for a fallback, why."""
    try:
        engine.backend, engine.why = backend, why
    except AttributeError:
        pass
    return engine


def transcriber(model, cli=None, home=None, kind=None):
    """A function from 16 kHz mono s16 audio to text, tagged with .backend (and .why for a fallback). On an NVIDIA
    machine with the pinned CUDA build installed in home, that build kept loaded as whisper-server; else whisper.cpp
    in this process (Metal on Apple silicon, the CPU elsewhere), or the whisper-cli given (tests) or found on PATH
    when the package can't load. RuntimeError when there is none."""
    if cli:
        return _tag(lambda pcm16: transcribe(pcm16, model, cli), "CPU")
    why = ""
    if home and (kind or machine()) == "gpu":
        gpu, why = gpu_engine(home, model)
        if gpu:
            return gpu
        log("backend: the GPU isn't used:", why)
    try:
        return _tag(Whisper(model), "Metal" if (kind or machine()) == "apple" else "CPU", why)
    except ImportError as err:
        found = whisper_cli()
        if found:
            log("pywhispercpp didn't load (", repr(err), "): using", found)
            fn = lambda pcm16: transcribe(pcm16, model, found)  # noqa: E731
            fn.cli = found  # the status says which whisper-cli is in use
            return _tag(fn, "CPU", why)
        raise RuntimeError("the speech-to-text package (pywhispercpp) isn't installed; install the voice helper again "
                           "from the web UI") from err


# -- The CUDA build (NVIDIA machines) -------------------------------------------------------------------------------
#
# pywhispercpp's wheels run on the CPU on Windows and Linux. On an NVIDIA machine the install also fetches whisper.cpp's
# own CUDA release build, from its GitHub release at a fixed version, and checks its sha256 before it is unpacked:
# no "latest", no mirror. It goes in DIR/bin, never anywhere system-wide, and runs as whisper-server, one process
# for the helper's life, so the model is loaded once. A build that is missing, doesn't match or won't start leaves
# Whisper on the CPU, and helper.log says why.
#
# Newest first, per (sys.platform, platform.machine()). A new pin goes at the front: a build an earlier peerlink
# installed stays in use until the new one is fetched, so an update never quietly moves a GPU machine to the CPU.
WHISPER_RELEASES = "https://github.com/ggml-org/whisper.cpp/releases/download/"
CUDA_BUILDS = {
    ("win32", "AMD64"): [
        {"version": "v1.9.2", "file": "whisper-cublas-12.4.0-bin-x64.zip", "bytes": 670611449,
         "sha256": "443110ddaad70d4290ab2e77179e31cf712035bbc4fad56bb4519a90c917b39c",
         "top": "Release/", "server": "whisper-server.exe", "dir": "whisper.cpp-v1.9.2-cuda12.4"},
    ],
}
for _builds in CUDA_BUILDS.values():
    for _b in _builds:
        _b["url"] = WHISPER_RELEASES + _b["version"] + "/" + _b["file"]
BUILD_MARK = "peerlink-build.json"  # in the build's folder: what was unpacked, written once the zip's sha256 matched
SERVER_START_S = 180  # a big model on a slow disk takes a while to load
DEVICE_WAIT_S = 2  # how long the device line may trail a healthy /health
SMALL_FILE = 16 * 1000 * 1000  # files up to this size are checked by sha256 at every start; bigger ones by size


def cuda_builds(system=None, arch=None):
    """The pinned CUDA builds for this system, newest first ([] where whisper.cpp ships none: Linux, macOS)."""
    return CUDA_BUILDS.get((system or sys.platform, arch or platform.machine()), [])


def bin_dir(home):
    return os.path.join(home, "bin")


def build_dir(home, build):
    return os.path.join(bin_dir(home), build["dir"])


def build_ok(home, build, deep=True):
    """The path of build's whisper-server when it is unpacked here from the pinned zip and unchanged since: every file
    the right size, the small ones (the programs and whisper.cpp's own libraries) the right sha256. '' otherwise.
    Not deep: its mark only (for the web UI's hint, read often)."""
    folder = build_dir(home, build)
    try:
        with open(os.path.join(folder, BUILD_MARK)) as f:
            mark = json.load(f)
        if mark.get("sha256") != build["sha256"] or not isinstance(mark.get("files"), dict):
            return ""
        for name, (size, sha) in (mark["files"].items() if deep else ()):
            path = os.path.join(folder, name)
            if os.path.getsize(path) != size or (size <= SMALL_FILE and sha256_of(path) != sha):
                log("backend: the CUDA build's", name, "has changed since it was installed")
                return ""
    except (OSError, ValueError, TypeError):
        return ""
    server = os.path.join(folder, build["server"])
    return server if build["server"] in mark["files"] else ""


def gpu_server(home, system=None, arch=None, deep=True):
    """(whisper-server path, build) for the newest pinned CUDA build installed here, or ('', None)."""
    for build in cuda_builds(system, arch):
        server = build_ok(home, build, deep)
        if server:
            return server, build
    return "", None


def unpack(zip_path, build, dest):
    """Unpack build's top folder from the zip (already checked) into dest, refusing any path that would leave it.
    Into dest + '.part' first: dest appears only whole, with its mark."""
    part = dest + ".part"
    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(part)
    files = {}
    try:
        with zipfile.ZipFile(zip_path) as z:
            for info in z.infolist():
                name = info.filename
                if info.is_dir() or not name.startswith(build["top"]):
                    continue
                rel = name[len(build["top"]):]
                parts = rel.replace("\\", "/").split("/")
                if not rel or len(parts) != 1 or parts[0] in ("", ".", "..") or ":" in rel:
                    raise ValueError(f"the CUDA build has a file it shouldn't: {name!r}")
                out = os.path.join(part, parts[0])
                h = hashlib.sha256()
                with z.open(info) as src, open(out, "wb") as f:
                    for block in iter(lambda: src.read(1 << 20), b""):
                        h.update(block)
                        f.write(block)
                files[parts[0]] = [os.path.getsize(out), h.hexdigest()]
        if build["server"] not in files:
            raise ValueError(f"the CUDA build has no {build['server']}")
        with open(os.path.join(part, BUILD_MARK), "w") as f:
            json.dump({"version": build["version"], "file": build["file"], "sha256": build["sha256"], "files": files}, f)
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(part, dest)
    finally:
        shutil.rmtree(part, ignore_errors=True)


def install_gpu(home, kind=None, system=None, arch=None, step=None):
    """On an NVIDIA machine, fetch and unpack the newest pinned CUDA build into home/bin when it isn't there already.
    (backend, why): "CUDA" when it is in place, "CPU" with the reason when it isn't. Never raises: anything wrong
    (no build for this system, a download that doesn't match its sha256, a full disk) leaves Whisper on the CPU."""
    step = step or (lambda text: None)
    if (kind or machine()) != "gpu":
        return "CPU", ""
    builds = cuda_builds(system, arch)
    if not builds:
        why = "whisper.cpp ships no CUDA build for this system"
        log("backend:", why)
        return "CPU", why
    build = builds[0]
    if build_ok(home, build):
        return "CUDA", ""
    os.makedirs(bin_dir(home), exist_ok=True)
    zip_path = os.path.join(bin_dir(home), build["file"])
    mb = round(build["bytes"] / 1e6)
    try:
        step(f"fetching whisper.cpp's CUDA build {build['version']} ({mb} MB)")
        # The unpacked build is about twice the zip: room for both, checked before anything is fetched.
        check_space(bin_dir(home), build["bytes"] * 3, "the CUDA build")
        fetch(build["url"], zip_path, build["sha256"],
              lambda done, total: step(f"fetching whisper.cpp's CUDA build: {done * 100 // (total or build['bytes'])}% "
                                       f"of {mb} MB"), size=build["bytes"])
        step("unpacking whisper.cpp's CUDA build")
        unpack(zip_path, build, build_dir(home, build))
    except (OSError, ValueError, zipfile.BadZipFile) as err:
        why = f"the CUDA build wasn't installed: {err}"
        log("backend:", why, "(Whisper runs on the CPU)")
        step(why + "; Whisper runs on the CPU")
        return "CPU", why
    finally:
        try:
            os.remove(zip_path)
        except OSError:
            pass
    for old in builds[1:]:  # older pins, now that the newest is in place
        shutil.rmtree(build_dir(home, old), ignore_errors=True)
    log("backend: installed whisper.cpp's CUDA build", build["version"], "in", build_dir(home, build))
    return "CUDA", ""


def free_port():
    import socket
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


class GpuServer:
    """whisper-server from the CUDA build, on 127.0.0.1 only, for as long as the helper runs: the model is loaded
    once. Its output goes to helper.log, and its 'using <device> backend' line says what it really runs on: a server
    that found no GPU is stopped (RuntimeError), so the CPU is used the usual way instead.

    whisper-server answers every origin (Access-Control-Allow-Origin: *) with no auth, and its POST /load takes any
    file path, so a web page could reach it on localhost. Every route sits under a random path, new on each start and
    never logged: without it each request is a 404. whisper.cpp has no flag that turns /load or CORS off."""

    def __init__(self, server, model, start_s=SERVER_START_S, clock=time.monotonic, device_s=DEVICE_WAIT_S):
        if not os.path.exists(model):
            raise OSError(f"the speech model {os.path.basename(model)} is missing")
        self.port = free_port()
        self._secret = secrets.token_hex(16)  # 128 bits
        self._base = f"http://127.0.0.1:{self.port}/{self._secret}"
        self.device = ""
        self.no_gpu = False
        argv = [server, "-m", model, "--host", "127.0.0.1", "--port", str(self.port), "--request-path",
                "/" + self._secret, "-l", "en", "-nt", "-t", str(threads())]
        log("backend: starting", self.redact(" ".join(argv)))
        self.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, errors="replace", cwd=os.path.dirname(server),
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._out = threading.Thread(target=self._read, daemon=True)
        self._out.start()
        end = clock() + start_s
        while True:
            if self.proc.poll() is not None:
                self._out.join(2)
                raise RuntimeError(f"whisper-server exited ({self.proc.returncode}) before it was ready")
            if self.no_gpu:
                self.close()
                raise RuntimeError("whisper-server found no GPU")
            if self._healthy():
                break
            if clock() > end:
                self.close()
                raise RuntimeError(f"whisper-server wasn't ready after {start_s}s")
            time.sleep(0.25)
        # The device line comes from another thread and may trail /health by a moment.
        end = clock() + device_s
        while not (self.device or self.no_gpu) and self.proc.poll() is None and clock() < end:
            time.sleep(0.05)
        if self.no_gpu:
            self.close()
            raise RuntimeError("whisper-server found no GPU")
        if not self.device.upper().startswith("CUDA"):
            self.close()
            raise RuntimeError(f"whisper-server is running on {self.device or 'no GPU it named'}, not CUDA")

    def _read(self):
        import re
        for line in self.proc.stdout:
            line = self.redact(line.rstrip())
            log("whisper-server:", line)
            m = re.search(r"whisper_backend_init_gpu: using (\S+) backend", line)
            if m and not self.device:
                self.device = m.group(1)
            # A device it names and then fails to start is no GPU either.
            if re.search(r"whisper_backend_init_gpu: (no GPU found|failed to initialize \S+ backend)", line):
                self.no_gpu = True

    def redact(self, text):
        return str(text).replace(self._secret, "<request-path>")

    def _healthy(self):
        try:
            with urllib.request.urlopen(self._base + "/health", timeout=2) as r:
                return r.status == 200
        except (OSError, ValueError):
            return False  # loading the model (503), or not listening yet

    def __call__(self, pcm16):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(pcm16)
        wav = buf.getvalue()
        sep = "peerlink" + os.urandom(8).hex()
        body = b"".join([
            f'--{sep}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
            f'Content-Type: audio/wav\r\n\r\n'.encode(), wav,
            f'\r\n--{sep}\r\nContent-Disposition: form-data; name="response_format"\r\n\r\njson'
            f'\r\n--{sep}--\r\n'.encode()])
        req = urllib.request.Request(self._base + "/inference", data=body, method="POST",
                                     headers={"Content-Type": f"multipart/form-data; boundary={sep}"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                answer = json.loads(r.read().decode("utf-8", "replace"))
        except (OSError, ValueError) as err:
            raise RuntimeError(self.redact(f"whisper-server failed: {err}")) from err
        if "error" in answer:
            raise RuntimeError(self.redact(f"whisper-server failed: {answer['error']}"))
        return clean_text(str(answer.get("text") or ""))

    def alive(self):
        return self.proc.poll() is None

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(5)


class GpuEngine:
    """The CUDA server, falling back for good to whisper.cpp on the CPU if it dies mid-session (logged, and said in the
    engine event the daemon reads), so dictation keeps working."""

    backend = "CUDA"
    why = ""

    def __init__(self, server, model):
        self.model = model
        self.server = GpuServer(server, model)
        self.cpu = None

    def __call__(self, pcm16):
        if self.cpu is None:
            try:
                return self.server(pcm16)
            except RuntimeError as err:
                if self.server.alive():
                    raise
                log("backend: whisper-server stopped (", err, "): falling back to the CPU")
                self.cpu = transcriber(self.model)  # the CPU engine; raises if there is none
                self.backend, self.why = "CPU", "whisper-server stopped"
                emit("engine", whisper_cli=getattr(self.cpu, "cli", ""), backend=self.backend, why=self.why)
        return self.cpu(pcm16)

    def close(self):
        self.server.close()


def gpu_engine(home, model, system=None, arch=None):
    """(engine, '') on the CUDA build when it is installed and starts on the GPU; (None, why) otherwise."""
    server, build = gpu_server(home, system, arch)
    if not server:
        if not cuda_builds(system, arch):
            return None, "whisper.cpp ships no CUDA build for this system"
        return None, "the CUDA build isn't installed: install the voice helper again from the web UI"
    try:
        engine = GpuEngine(server, model)
    except (RuntimeError, OSError) as err:
        return None, f"the CUDA build didn't start: {err}"
    log("backend: CUDA (", engine.server.device, ") through whisper.cpp", build["version"], "whisper-server")
    return engine, ""


def transcribe(pcm16, model, cli=None):
    """What whisper-cli hears in this 16 kHz mono s16 audio, '' for nothing. The WAV is removed at once."""
    cli = cli or whisper_cli()
    if not cli:
        raise RuntimeError("whisper-cli isn't installed (brew install whisper-cpp)")
    fd, path = tempfile.mkstemp(prefix="peerlink-dictate-", suffix=".wav")
    os.close(fd)
    try:
        write_wav(path, pcm16)
        run = subprocess.run([cli, "-m", model, "-f", path, "-l", "en", "-nt", "-np"], capture_output=True, text=True,
                             timeout=120)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if run.returncode != 0:
        raise RuntimeError(f"whisper-cli failed: {(run.stderr or run.stdout).strip()[-300:]}")
    return clean_text(run.stdout)


NOISE = {"[blank_audio]", "[silence]", "[music]", "(silence)", "[ silence ]", "[inaudible]", "(inaudible)"}


def clean_text(raw):
    """whisper-cli's output as one line, without its markers for no speech ('[BLANK_AUDIO]') or a run of one
    letter that noise sometimes turns into."""
    words = " ".join(line.strip() for line in (raw or "").splitlines() if line.strip())
    words = " ".join(w for w in words.split() if w.lower() not in NOISE).strip()
    if words.lower() in NOISE or (words.startswith("[") and words.endswith("]")) or (words.startswith("(") and words.endswith(")")):
        return ""
    letters = [c for c in words.lower() if c.isalpha()]
    if len(letters) >= 8 and len(set(letters)) <= 2:
        return ""
    return words


# -- Running -------------------------------------------------------------------------------------------------------

def run_events(chunks, probs, seg, on_end):
    """Feed (chunk, prob) pairs through the segmenter, emitting speech events and handing each utterance, with its
    id, to on_end."""
    ids = Ids()
    for chunk, prob in zip(chunks, probs):
        for ev in seg.push(chunk, prob):
            if ev[0] == "speech":
                emit("speech", id=ids.start())
            else:
                on_end(ev[1], ids.end())
    for ev in seg.flush():
        on_end(ev[1], ids.end())


def finish_utterance(model, cli=None):
    """on_end for run_events: each utterance's text (or silence, or the error) as an event. model is the model's path,
    or a transcriber already made."""
    engine = model if callable(model) else transcriber(model, cli)

    def on_end(chunks, uid=None):
        pcm = b"".join(chunks)
        try:
            text = engine(pcm)
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as err:
            emit("error", error=str(err)[:300], id=uid)
            return
        emit("text", text=text, id=uid) if text else emit("silence", id=uid)
    return on_end


def read_wav(path):
    """16-bit PCM bytes of a 16 kHz mono WAV."""
    with wave.open(path, "rb") as w:
        if w.getframerate() != RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("want a 16 kHz mono 16-bit WAV")
        return w.readframes(w.getnframes())


def split_chunks(pcm16):
    step = CHUNK * 2
    return [pcm16[i:i + step] for i in range(0, len(pcm16) - step + 1, step)]


def cmd_file(args):
    """The events a recorded WAV gives: silero when its packages are here, else the loudness stand-in."""
    chunks = split_chunks(read_wav(args.wav))
    probs = None
    if not args.energy:
        try:
            vad = Silero(silero_path(args.home))
            import numpy as np
            probs = [vad(np.frombuffer(c, dtype=np.int16).astype(np.float32) / 32768.0) for c in chunks]
        except Exception:  # noqa: BLE001  (not installed here, or onnxruntime's own error types)
            probs = None
    if probs is None:
        probs = [energy_prob(array.array("h", c)) for c in chunks]
    if args.no_text:
        def on_end(ch, uid=None):
            emit("utterance", id=uid, ms=int(len(ch) * CHUNK / RATE * 1000))
    else:
        keep_stdout()
        engine = transcriber(model_path(args.home, args.model), args.whisper or None, home=args.home)
        backend, why = getattr(engine, "backend", "CPU"), getattr(engine, "why", "")
        log("backend:", backend + (f" ({why})" if why else ""))
        emit("engine", whisper_cli=getattr(engine, "cli", ""), backend=backend, why=why)
        on_end = finish_utterance(engine)
    try:
        run_events(chunks, probs, Segmenter(), on_end)
    finally:
        if not args.no_text and hasattr(engine, "close"):
            engine.close()
    return 0


def silero_path(home):
    return os.path.join(home, "models", "silero_vad.onnx")


def model_path(home, name=DEFAULT_MODEL):
    return os.path.join(home, "models", MODELS[name]["file"])


def machine():
    """What this computer runs Whisper on: "apple" (Apple silicon: pywhispercpp's wheel uses Metal), "gpu" (an NVIDIA
    driver is here: whisper.cpp's CUDA build can use it, where one is pinned for this system) or "cpu"."""
    if sys.platform == "darwin" and platform.machine() == "arm64":
        return "apple"
    if shutil.which("nvidia-smi"):
        return "gpu"
    return "cpu"


def model_choices(home, kind=None, system=None, arch=None):
    """The models for the web UI: name, size, what it's for, whether it's here, and a hint when this computer is slow
    for it."""
    kind = kind or machine()
    out = []
    for name, m in MODELS.items():
        hint = ""
        if m.get("fast_on") == "gpu" and kind == "cpu":
            hint = "needs Apple silicon or a GPU: slow on this computer"
        elif m.get("fast_on") == "gpu" and kind == "gpu" and not cuda_builds(system, arch):
            hint = "whisper.cpp has no CUDA build for this system, so it runs on the CPU: slow here"
        elif m.get("fast_on") == "gpu" and kind == "gpu" and not gpu_server(home, system, arch, deep=False)[0]:
            hint = "runs on the GPU once the install has fetched whisper.cpp's CUDA build: install the helper again"
        out.append({"name": name, "mb": round(m["bytes"] / 1e6), "about": m["about"], "hint": hint,
                    "here": os.path.exists(model_path(home, name))})
    return out


def stop_on_eof(stop):
    """The daemon closed our stdin (it stopped, or Voice was switched off): end."""
    try:
        while sys.stdin.readline():
            pass
    except (OSError, ValueError):
        pass
    stop.set()


def only_helper(home):
    """Hold home's lock for as long as this process lives: a second helper for the same home gets None and exits, so
    there is never more than one microphone open. The lock goes with the process, however it ends."""
    try:
        import fcntl
    except ImportError:  # Windows: the daemon's own single start is all there is
        return True
    f = open(os.path.join(home, "helper.lock"), "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


# -- The microphone -------------------------------------------------------------------------------------------------

SILENCE_S = 3.0  # this long with nothing but digital silence: the device isn't really sending (earbuds gone to a phone)
SILENT_PEAK = 2e-5  # below one 16-bit step: exact zeros, or a muted device's dither
REOPEN_MAX_S = 30
SYSTEM_DEFAULT = ""  # the --device for "whatever macOS says is the input now"


def log(*parts):
    """One line in helper.log (the daemon sends our stderr there)."""
    sys.stderr.write(" ".join(str(p) for p in parts) + "\n")
    sys.stderr.flush()


def mac_default_input():
    """The name of macOS's default input device now, from CoreAudio; None elsewhere or when it can't be read.
    Reading it opens nothing: no microphone, no prompt."""
    if sys.platform != "darwin":
        return None
    try:
        import ctypes
        ca = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    except OSError:
        return None

    class Address(ctypes.Structure):
        _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]

    def code(s):
        return int.from_bytes(s.encode(), "big")

    get = ca.AudioObjectGetPropertyData
    get.argtypes = [ctypes.c_uint32, ctypes.POINTER(Address), ctypes.c_uint32, ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
    get.restype = ctypes.c_int32
    dev, size = ctypes.c_uint32(0), ctypes.c_uint32(4)
    # kAudioObjectSystemObject, kAudioHardwarePropertyDefaultInputDevice, global scope, main element
    if get(1, ctypes.byref(Address(code("dIn "), code("glob"), 0)), 0, None, ctypes.byref(size), ctypes.byref(dev)) or not dev.value:
        return None
    ref, size = ctypes.c_void_p(), ctypes.c_uint32(ctypes.sizeof(ctypes.c_void_p))
    if get(dev.value, ctypes.byref(Address(code("lnam"), code("glob"), 0)), 0, None, ctypes.byref(size), ctypes.byref(ref)) or not ref.value:
        return None
    try:
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFStringGetCString.restype = ctypes.c_bool
        buf = ctypes.create_string_buffer(512)
        ok = cf.CFStringGetCString(ref, buf, len(buf), 0x08000100)  # kCFStringEncodingUTF8
        return buf.value.decode("utf-8", "replace") if ok else None
    finally:
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease(ref)


def input_devices(sd):
    """[(index, name)] of the devices that can record, as PortAudio sees them now."""
    out = []
    for i, dev in enumerate(sd.query_devices()):
        if dev.get("max_input_channels", 0) > 0:
            out.append((i, str(dev.get("name") or f"device {i}")))
    return out


def default_input_name(sd):
    try:
        return str(sd.query_devices(kind="input").get("name") or "")
    except Exception:  # noqa: BLE001  (PortAudio: no default input)
        return ""


def refresh(sd):
    """Start PortAudio again, so it sees devices that came or went and the default as it is now: PortAudio reads
    them once, when it starts."""
    try:
        sd._terminate()
        sd._initialize()
    except Exception as err:  # noqa: BLE001
        log("couldn't restart PortAudio:", repr(err))


class Mic:
    """The input stream, kept honest: it opens the device asked for (or the system default), notices when that device
    sends nothing but digital silence for SILENCE_S, or when the default input changes, and opens it again (with
    PortAudio restarted, so it sees the device list as it is now), waiting longer each time silence persists.

    Events: ready {device} when it opens or sound comes back after a warning; warning {device, warning} when it hears
    only silence, or the device asked for isn't there; error when it can't open at all. Everything is injected, so
    the tests drive it with a fake sounddevice and clock: it never needs a real microphone.
    """

    def __init__(self, sd, device=SYSTEM_DEFAULT, on_audio=None, peak=None, default_input=mac_default_input,
                 clock=None, wait=None, poll=0.5, silence_s=SILENCE_S, blocksize=CHUNK):
        import time as _time
        self.sd = sd
        self.want = device or SYSTEM_DEFAULT
        self.on_audio = on_audio or (lambda indata: None)
        self.peak = peak or (lambda indata: float(abs(indata).max()))
        self.default_input = default_input
        self.clock = clock or _time.monotonic
        self.wait = wait  # wait(stop, seconds) -> True when stopped; stop.wait by default
        self.poll = poll
        self.silence_s = silence_s
        self.blocksize = blocksize
        self.name = ""
        self.opened_at = 0.0
        self.last_sound = None
        self.warned = False
        self.fallback_said = ""  # the "isn't connected" warning said in this reopen streak: said once, not per reopen
        self.reopens = 0  # in a row, without sound between: the wait before the next grows
        self.opens = 0

    def _sleep(self, stop, s):
        return self.wait(stop, s) if self.wait else stop.wait(s)

    def pick(self):
        """(index or None for the default, name, why) for the device to open now."""
        devices = input_devices(self.sd)
        if self.want:
            for i, name in devices:
                if name == self.want:
                    return i, name, ""
            fallback = default_input_name(self.sd)
            return None, fallback, f"{self.want} isn't connected; using {fallback or 'the system default'}"
        return None, default_input_name(self.sd), ""

    def callback(self, indata, frames, _time, status):
        try:
            level = self.peak(indata)
        except Exception:  # noqa: BLE001
            level = 1.0
        if level > SILENT_PEAK:
            self.last_sound = self.clock()
        self.on_audio(indata)

    def open(self):
        if self.opens:
            refresh(self.sd)
        self.opens += 1
        index, name, why = self.pick()
        stream = self.sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=self.blocksize,
                                     device=index, callback=self.callback)
        stream.start()
        self.name = name or "the system default input"
        self.opened_at, self.last_sound = self.clock(), None
        self.default_at_open = self.default_input() if not self.want else None
        log("opened", repr(self.name), "(asked for", repr(self.want or "system default") + ")")
        if not self.warned:
            emit("ready", device=self.name)
        if why and why != self.fallback_said:
            emit("warning", device=self.name, warning=why)
        self.fallback_said = why
        return stream

    def silent(self):
        return self.clock() - (self.last_sound if self.last_sound is not None else self.opened_at) >= self.silence_s

    def default_changed(self):
        if self.want:
            return False
        now = self.default_input()
        return bool(now) and bool(self.default_at_open) and now != self.default_at_open

    def run(self, stop):
        """Listen until stop is set. 0, or 4 when the microphone never opened at all."""
        stream, fails = None, 0
        while not stop.is_set():
            try:
                stream = self.open()
                fails = 0
            except Exception as err:  # noqa: BLE001  (PortAudio's own types: no device, permission refused)
                fails += 1
                emit("error", error=f"couldn't open the microphone ({self.want or 'system default'}): {err}"[:300])
                log("couldn't open", repr(self.want or "system default") + ":", repr(err))
                if self._sleep(stop, min(REOPEN_MAX_S, 2 ** fails)):
                    break
                continue
            why = self.watch(stop)
            try:
                stream.stop()
                stream.close()
            except Exception as err:  # noqa: BLE001
                log("closing the stream:", repr(err))
            stream = None
            if why is None:
                break
            log("reopening:", why)
            if why == "silence":
                self.reopens += 1
                if self._sleep(stop, min(REOPEN_MAX_S, 2 ** self.reopens)):
                    break
        return 0

    def watch(self, stop):
        """Until the stream needs opening again: 'silence', 'default changed', or None when stopped."""
        while not self._sleep(stop, self.poll):
            if self.last_sound is not None:
                self.reopens = 0
                self.fallback_said = ""
                if self.warned:
                    self.warned = False
                    log("sound again on", repr(self.name))
                    emit("ready", device=self.name)
            if self.default_changed():
                log("the default input changed from", repr(self.default_at_open), "to", repr(self.default_input()))
                return "default changed"
            if self.silent():
                if not self.warned:
                    self.warned = True
                    warning = (f"your mic ({self.name}) is sending silence: check it's connected to this computer, "
                               "or pick another input in peerlink's web UI, Settings > Voice")
                    log("silence from", repr(self.name))
                    emit("warning", device=self.name, warning=warning, silent=True)
                return "silence"
        return None


def cmd_devices(args):
    """The inputs there are, for the web UI's choice: {"event": "devices", "devices": [...], "default": name}.
    Lists them only: no stream is opened."""
    import sounddevice as sd
    emit("devices", devices=[name for _, name in input_devices(sd)], default=default_input_name(sd))
    return 0


def cmd_listen(args):
    held = only_helper(args.home)
    if not held:
        emit("error", error="another voice helper is already listening")
        return 5
    keep_stdout()
    try:
        import numpy as np
        import sounddevice as sd
        vad = Silero(silero_path(args.home))
    except (ImportError, OSError, RuntimeError) as err:
        emit("error", error=f"the voice helper isn't installed right ({err}); install it again from the web UI")
        return 3
    model = model_path(args.home, args.model)
    if not os.path.exists(model):
        emit("error", error=f"the speech model {args.model} is missing; install the voice helper again from the web UI")
        return 3
    try:
        engine = transcriber(model, home=args.home)
    except (RuntimeError, OSError, ValueError) as err:
        emit("error", error=str(err)[:300])
        return 3
    try:
        return listen(args, engine, np, sd, vad)
    finally:
        if hasattr(engine, "close"):
            engine.close()  # whisper-server goes with the helper


def listen(args, engine, np, sd, vad):
    # Which Whisper runs and on what: in this process, the CUDA build's whisper-server, or (when pywhispercpp can't
    # load) the whisper-cli found, by its full path.
    backend, why = getattr(engine, "backend", "CPU"), getattr(engine, "why", "")
    log("backend:", backend + (f" ({why})" if why else ""))
    emit("engine", whisper_cli=getattr(engine, "cli", ""), backend=backend, why=why)
    on_end = finish_utterance(engine)
    log("speech model", args.model)
    stop = threading.Event()
    threading.Thread(target=stop_on_eof, args=(stop,), daemon=True).start()
    seg = Segmenter(silence_ms=int(args.pause * 1000))
    log("a pause of", f"{args.pause:g}s", "ends a sentence")
    work = []
    worker_wake = threading.Condition()
    ids = Ids()

    def worker():  # transcribe off the audio thread, one utterance at a time, in order
        while not stop.is_set():
            with worker_wake:
                while not work and not stop.is_set():
                    worker_wake.wait(0.5)
                if not work:
                    continue
                chunks, uid = work.pop(0)
            on_end(chunks, uid)

    threading.Thread(target=worker, daemon=True).start()

    def audio(indata):
        pcm = (np.clip(indata[:, 0], -1.0, 1.0) * 32767).astype(np.int16).tobytes()
        for ev in seg.push(pcm, vad(indata[:, 0].astype(np.float32))):
            if ev[0] == "speech":
                emit("speech", id=ids.start())
            else:
                vad.reset()
                with worker_wake:
                    work.append((ev[1], ids.end()))
                    worker_wake.notify()

    try:
        emit("devices", devices=[name for _, name in input_devices(sd)], default=default_input_name(sd))
    except Exception as err:  # noqa: BLE001
        log("couldn't list the inputs:", repr(err))
    return Mic(sd, args.device, on_audio=audio, peak=lambda x: float(np.abs(x).max())).run(stop)


# -- Install --------------------------------------------------------------------------------------------------------

def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


SPACE_MARGIN = 100 * 1000 * 1000  # kept free beyond the download itself


def free_bytes(folder):
    return shutil.disk_usage(folder).free


def check_space(folder, size, what):
    """OSError, saying how much is needed and free, when folder's disk can't take a download of size bytes (plus a
    margin). Checked before a model is fetched, so a full disk is refused at once rather than failing part way."""
    need = int(size) + SPACE_MARGIN
    free = free_bytes(folder)
    if free < need:
        raise OSError(f"not enough free disk space for {what}: it needs {need / 1e9:.1f} GB and {folder} has "
                      f"{free / 1e9:.1f} GB free. Free some space, then try again")


def fetch(url, dest, sha256, progress=None, size=0):
    """url to dest, put in place only when its sha256 is the one expected: until then whatever was at dest stays.
    progress(done, total) is called as it comes, at most a few times a second. With size (the pinned bytes), the
    disk's free space is checked first, and a disk too full for it is refused before anything is fetched; a response
    longer than size is cut off there and refused, so it can't fill the disk before the checksum is checked."""
    if size:
        check_space(os.path.dirname(dest) or ".", size, os.path.basename(dest))
    tmp = dest + ".part"
    try:
        with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done, said = 0, 0.0
            for block in iter(lambda: r.read(1 << 20), b""):
                if size and done + len(block) > size:
                    raise ValueError(f"{os.path.basename(dest)} was longer than its pinned {size} bytes: not installed")
                f.write(block)
                done += len(block)
                if progress and time.monotonic() - said >= 0.5:
                    said = time.monotonic()
                    progress(done, total)
        if progress:
            progress(done, total)
        got = sha256_of(tmp)
        if got != sha256:
            raise ValueError(f"{os.path.basename(dest)} didn't match its checksum (got {got[:12]}…): not installed")
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def model_ok(path, sha256):
    """The model is there and is the pinned one (an older or damaged file is fetched again)."""
    return os.path.exists(path) and sha256_of(path) == sha256


def venv_python(home):
    return os.path.join(home, "venv", "Scripts" if os.name == "nt" else "bin", "python.exe" if os.name == "nt" else "python")


def installed(home, model=None):
    """The venv is made with the current packages (and, when a model is named, that model's file is here)."""
    try:
        with open(os.path.join(home, "installed.json")) as f:
            mark = json.load(f)
    except (OSError, ValueError):
        return False
    if mark.get("deps") != DEPS_VERSION or not os.path.exists(venv_python(home)):
        return False
    return not model or (model in MODELS and os.path.exists(model_path(home, model)))


SUPPORTED = ((3, 14), (3, 13), (3, 12), (3, 11), (3, 10), (3, 9))  # Pythons onnxruntime ships wheels for, newest first


def supported(system=None, arch=None, macos=None):
    """The Pythons every pinned package has a wheel for here, newest first. On an Intel Mac, pywhispercpp's last wheels
    (1.2.0) stop at 3.12. On an Apple Silicon Mac older than macOS 14, onnxruntime 1.24+ (the only one with 3.14
    wheels) won't install, so it stops at 3.13. `macos` is the release as (major, minor); read from this Mac if not given."""
    system = system or sys.platform
    arch = arch or platform.machine()
    if system == "darwin" and arch == "x86_64":
        return tuple(v for v in SUPPORTED if v <= (3, 12))
    if system == "darwin" and arch == "arm64":
        if macos is None:
            macos = mac_release()
        if macos and macos < (14, 0):
            return tuple(v for v in SUPPORTED if v <= (3, 13))
    return SUPPORTED


def mac_release():
    """This Mac's release as (major, minor), or None when it can't be told."""
    try:
        return tuple(int(x) for x in (platform.mac_ver()[0].split(".") + ["0"])[:2])
    except ValueError:
        return None


def py_version(py):
    try:
        out = subprocess.run([py, "-c", "import sys; print(sys.version_info[0], sys.version_info[1])"],
                             capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL).stdout.split()
        return int(out[0]), int(out[1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def py_launcher_pythons(ok):
    """On Windows, the Pythons the py launcher knows, by version: {(3, 12): path}."""
    found = {}
    if os.name != "nt" or not shutil.which("py"):
        return found
    for major, minor in ok:
        try:
            out = subprocess.run(["py", f"-{major}.{minor}", "-c", "import sys; print(sys.executable)"],
                                 capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            continue
        if out and os.path.exists(out):
            found[(major, minor)] = out
    return found


def pick_python(given=""):
    """A Python the helper's packages install on: the one given, else the newest supported one found. The daemon's
    own may be too new for onnxruntime's wheels."""
    if given:
        return given
    ok = supported()
    seen = [sys.executable]
    for major, minor in ok:
        seen += [f"python{major}.{minor}", f"/opt/homebrew/bin/python{major}.{minor}", f"/usr/local/bin/python{major}.{minor}"]
    seen += ["python3", "python", "/usr/bin/python3"]
    found = {}
    for cand in seen:
        path = shutil.which(cand) or (cand if os.path.isabs(cand) and os.access(cand, os.X_OK) else "")
        if os.name == "nt" and path and os.path.basename(path).lower() == "pythonw.exe":
            path = os.path.join(os.path.dirname(path), "python.exe")
        if path and path not in found.values():
            emit("install", step=f"finding a Python for the helper: trying {path}")
            ver = py_version(path)
            if ver in ok and ver not in found:
                found[ver] = path
    for ver, path in py_launcher_pythons([v for v in ok if v not in found]).items():
        found.setdefault(ver, path)
    best = next((found[v] for v in ok if v in found), "")
    return best


BUSY_EVERY_S = 10  # a long step says it is still going this often, so the daemon knows the install isn't stuck


def run_step(argv, step, limit):
    """Run one long step (making the venv, pip), saying every BUSY_EVERY_S that it is still going. A
    CompletedProcess; TimeoutExpired, the process ended, after limit seconds."""
    started = time.time()
    with tempfile.TemporaryFile() as out:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        while True:
            try:
                proc.wait(BUSY_EVERY_S)
                break
            except subprocess.TimeoutExpired:
                took = time.time() - started
                if took > limit:
                    proc.kill()
                    proc.wait()
                    raise subprocess.TimeoutExpired(argv, limit)
                emit("install", step=f"{step} ({int(took) // 60}m{int(took) % 60:02d}s)")
        out.seek(0)
        text = out.read().decode("utf-8", "replace")
    return subprocess.CompletedProcess(argv, proc.returncode, text, "")


def cmd_install(args):
    home = args.home
    emit("install", step="the installer is running")
    os.makedirs(os.path.join(home, "models"), exist_ok=True)
    py = venv_python(home)
    if os.path.exists(py) and py_version(py) not in supported():
        shutil.rmtree(os.path.join(home, "venv"), ignore_errors=True)  # made by a Python the packages don't support
    if not os.path.exists(py):
        top = "%d.%d" % supported()[0]
        emit("install", step=f"finding a Python 3.9 to {top} for the helper")
        base = pick_python(args.python)
        if not base:
            emit("error", error=f"no Python 3.9 to {top} found for the voice helper (its speech packages need one): "
                                "install one, such as Python 3.12 from python.org, then install again")
            return 2
        step = f"making the helper's own Python environment with {base}"
        emit("install", step=step)
        made = run_step([base, "-m", "venv", os.path.join(home, "venv")], step, 600)
        if made.returncode != 0 or not os.path.exists(py):
            emit("error", error=f"{base} couldn't make the helper's environment: " + made.stdout.strip()[-300:])
            return 2
    step = "installing " + ", ".join(PACKAGES)
    emit("install", step=step)
    pip = run_step([py, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--require-hashes",
                    "--only-binary=:all:", "-r", REQUIREMENTS], step, 1800)
    if pip.returncode != 0:
        emit("error", error="pip failed: " + pip.stdout.strip()[-300:])
        return 2
    vad = silero_path(home)
    if not model_ok(vad, SILERO_SHA256):
        emit("install", step="fetching the speech detector (silero VAD)")
        fetch(SILERO_URL, vad, SILERO_SHA256)
    name = args.model
    m = MODELS[name]
    emit("install", step=f"checking the speech model {name}")
    if not model_ok(model_path(home, name), m["sha256"]):
        mb = round(m["bytes"] / 1e6)
        emit("install", step=f"fetching the speech model {name} ({mb} MB)")
        fetch(m["url"], model_path(home, name), m["sha256"],
              lambda done, total: emit("install", step=f"fetching the speech model {name}: "
                                                       f"{done * 100 // (total or m['bytes'])}% of {mb} MB"),
              size=m["bytes"])
    backend, why = install_gpu(home, step=lambda text: emit("install", step=text))
    with open(os.path.join(home, "installed.json"), "w") as f:
        json.dump({"deps": DEPS_VERSION, "gpu": backend, "gpu_why": why}, f)
    emit("installed")
    return 0


def cmd_model(args):
    """Fetch one speech model (the web UI's choice), with progress: {"event": "progress", "done", "total"}, then
    {"event": "model", "model": name}. It is put in place only once its checksum matches, and every other model stays."""
    os.makedirs(os.path.join(args.home, "models"), exist_ok=True)
    m = MODELS[args.model]
    dest = model_path(args.home, args.model)
    if not model_ok(dest, m["sha256"]):
        fetch(m["url"], dest, m["sha256"], lambda done, total: emit("progress", done=done, total=total or m["bytes"]),
              size=m["bytes"])
    emit("model", model=args.model)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="peerlink_dictate")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("install", "listen", "file", "devices", "model"):
        s = sub.add_parser(name)
        s.add_argument("--home", required=True)
        if name != "devices":
            s.add_argument("--model", default=DEFAULT_MODEL, choices=sorted(MODELS), help="the speech model")
        if name == "install":
            s.add_argument("--python", default="")
        if name == "listen":
            s.add_argument("--device", default=SYSTEM_DEFAULT, help="the input's name; the system default when empty")
            s.add_argument("--pause", type=float, default=PAUSE_MS / 1000, help="seconds of quiet that end a sentence")
        if name == "file":
            s.add_argument("wav")
            s.add_argument("--energy", action="store_true", help="the loudness stand-in, not silero")
            s.add_argument("--no-text", action="store_true", help="utterance lengths only, no whisper")
            s.add_argument("--whisper", default="", help="the whisper-cli to run")
    args = p.parse_args(argv)
    try:
        return {"install": cmd_install, "listen": cmd_listen, "file": cmd_file, "devices": cmd_devices,
                "model": cmd_model}[args.cmd](args)
    except (OSError, subprocess.SubprocessError, ValueError) as err:
        emit("error", error=str(err)[:300])
        return 2


if __name__ == "__main__":
    sys.exit(main())
