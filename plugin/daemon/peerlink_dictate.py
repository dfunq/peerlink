#!/usr/bin/env python3
"""peerlink-dictate: the optional voice helper the daemon starts when Voice is on.

It listens to the microphone, finds where speech starts and stops (silero VAD), turns each utterance into text with a
local Whisper (whisper.cpp's whisper-cli), and writes one JSON line per event on stdout for the daemon:

    {"event": "ready"}                            listening
    {"event": "speech", "id": 3}                  utterance 3 started (the daemon locks its target now)
    {"event": "text", "id": 3, "text": "..."}     it ended, and this is what was said
    {"event": "silence", "id": 3}                 it ended with no words (noise)
    {"event": "error", "error": "...", "id": 3}   something is wrong (the id only when one utterance failed)

Every utterance's events carry its id, so its text goes to the tab locked at its own start even when the next one has
started before it was transcribed. Only one helper listens per home: a second one exits at once.

It exits when its stdin closes, so it never outlives the daemon. Nothing leaves the machine: the audio stays in memory
and in a temporary WAV that whisper-cli reads and that is removed at once.

Its own venv (numpy, onnxruntime, sounddevice) is made on first use by `install`, never in the daemon's Python: the
daemon stays standard-library only. Being its own process also gets it the macOS microphone permission on its own.

    peerlink_dictate.py install --home DIR       make DIR/venv and fetch the two models
    peerlink_dictate.py listen --home DIR        the microphone (run with DIR/venv's python)
    peerlink_dictate.py file WAV --home DIR      the same events for a recorded 16 kHz mono WAV
"""
import argparse
import array
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import wave

RATE = 16000
CHUNK = 512  # silero's window at 16 kHz: 32 ms
PACKAGES = ("numpy", "onnxruntime", "sounddevice")
# The exact versions of PACKAGES and everything they need, with every file's sha256: pip installs with --require-hashes.
REQUIREMENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dictate-requirements.txt")
DEPS_VERSION = 2  # bump when the requirements or the models change, so an old install is made again
# Each model from a fixed commit, checked against its sha256 before it is put in place.
SILERO_URL = ("https://raw.githubusercontent.com/snakers4/silero-vad/6478567951ae5c9979ad7b234185b5515f4be7a1"
              "/src/silero_vad/data/silero_vad.onnx")  # v5.1.2
SILERO_SHA256 = "2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f"
WHISPER_MODEL = "ggml-base.en.bin"
WHISPER_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/" + WHISPER_MODEL
WHISPER_SHA256 = "a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002"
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


def emit(event, **fields):
    sys.stdout.write(json.dumps({"event": event, **fields}) + "\n")
    sys.stdout.flush()


# -- Where speech starts and stops --------------------------------------------------------------------------------

class Segmenter:
    """Cuts a stream of fixed-size chunks into utterances from each chunk's speech probability.

    push(chunk, prob) returns the events it caused: ("speech",) once enough speech has been heard to count as an
    utterance (min_speech_ms, so a cough doesn't lock a target), then ("end", [chunks]) after silence_ms of quiet or
    max_ms in all. The chunks are opaque (bytes or arrays); a few from just before the speech are kept (pre-roll), so
    the first word isn't clipped.
    """

    def __init__(self, chunk=CHUNK, rate=RATE, speech_prob=0.5, silence_ms=800, min_speech_ms=250, max_ms=30000,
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
    def on_end(chunks, uid=None):
        pcm = b"".join(chunks)
        try:
            text = transcribe(pcm, model, cli)
        except (RuntimeError, OSError, subprocess.SubprocessError) as err:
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
    on_end = finish_utterance(os.path.join(args.home, "models", WHISPER_MODEL), args.whisper) if not args.no_text else (
        lambda ch, uid=None: emit("utterance", id=uid, ms=int(len(ch) * CHUNK / RATE * 1000)))
    run_events(chunks, probs, Segmenter(), on_end)
    return 0


def silero_path(home):
    return os.path.join(home, "models", "silero_vad.onnx")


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


def cmd_listen(args):
    held = only_helper(args.home)
    if not held:
        emit("error", error="another voice helper is already listening")
        return 5
    try:
        import numpy as np
        import sounddevice as sd
        vad = Silero(silero_path(args.home))
    except (ImportError, OSError, RuntimeError) as err:
        emit("error", error=f"the voice helper isn't installed right ({err}); install it again from the web UI")
        return 3
    model = os.path.join(args.home, "models", WHISPER_MODEL)
    if not os.path.exists(model) or not whisper_cli():
        emit("error", error="whisper-cli or its model is missing; install it again from the web UI")
        return 3
    stop = threading.Event()
    threading.Thread(target=stop_on_eof, args=(stop,), daemon=True).start()
    seg = Segmenter()
    on_end = finish_utterance(model)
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

    def audio(indata, frames, _time, status):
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
        with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=CHUNK, callback=audio):
            emit("ready")
            stop.wait()
    except Exception as err:  # PortAudio raises its own types; no microphone, or permission refused
        emit("error", error=f"couldn't open the microphone: {err}"[:300])
        return 4
    return 0


# -- Install --------------------------------------------------------------------------------------------------------

def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url, dest, sha256):
    """url to dest, put in place only when its sha256 is the one expected."""
    tmp = dest + ".part"
    try:
        with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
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


def installed(home):
    try:
        with open(os.path.join(home, "installed.json")) as f:
            mark = json.load(f)
    except (OSError, ValueError):
        return False
    return mark.get("deps") == DEPS_VERSION and os.path.exists(venv_python(home))


SUPPORTED = ((3, 13), (3, 12), (3, 11), (3, 10), (3, 9))  # Pythons onnxruntime ships wheels for, newest first


def py_version(py):
    try:
        out = subprocess.run([py, "-c", "import sys; print(sys.version_info[0], sys.version_info[1])"],
                             capture_output=True, text=True, timeout=20).stdout.split()
        return int(out[0]), int(out[1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def pick_python(given=""):
    """A Python the helper's packages install on: the one given, else the newest supported one found. The daemon's
    own may be too new for onnxruntime's wheels."""
    if given:
        return given
    seen = [sys.executable]
    for major, minor in SUPPORTED:
        seen += [f"python{major}.{minor}", f"/opt/homebrew/bin/python{major}.{minor}", f"/usr/local/bin/python{major}.{minor}"]
    seen += ["python3", "/usr/bin/python3"]
    found = {}
    for cand in seen:
        path = shutil.which(cand) or (cand if os.path.isabs(cand) and os.access(cand, os.X_OK) else "")
        if path and path not in found.values():
            ver = py_version(path)
            if ver in SUPPORTED and ver not in found:
                found[ver] = path
    best = next((found[v] for v in SUPPORTED if v in found), "")
    return best


def cmd_install(args):
    home = args.home
    os.makedirs(os.path.join(home, "models"), exist_ok=True)
    if not whisper_cli():
        emit("error", error="whisper-cli isn't installed: run brew install whisper-cpp, then install again")
        return 2
    emit("install", step="making the helper's own Python environment")
    py = venv_python(home)
    if os.path.exists(py) and py_version(py) not in SUPPORTED:
        shutil.rmtree(os.path.join(home, "venv"), ignore_errors=True)  # made by a Python the packages don't support
    if not os.path.exists(py):
        base = pick_python(args.python)
        if not base:
            emit("error", error="no Python 3.9 to 3.13 found for the voice helper (its speech packages need one): "
                                "install one, such as brew install python@3.12, then install again")
            return 2
        subprocess.run([base, "-m", "venv", os.path.join(home, "venv")], check=True, capture_output=True)
    emit("install", step="installing " + ", ".join(PACKAGES))
    pip = subprocess.run([py, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--require-hashes",
                          "--only-binary=:all:", "-r", REQUIREMENTS], capture_output=True, text=True)
    if pip.returncode != 0:
        emit("error", error="pip failed: " + (pip.stderr or pip.stdout).strip()[-300:])
        return 2
    vad = silero_path(home)
    if not model_ok(vad, SILERO_SHA256):
        emit("install", step="fetching the speech detector (silero VAD)")
        fetch(SILERO_URL, vad, SILERO_SHA256)
    model = os.path.join(home, "models", WHISPER_MODEL)
    if not model_ok(model, WHISPER_SHA256):
        emit("install", step="fetching the speech-to-text model (about 140 MB)")
        fetch(WHISPER_URL, model, WHISPER_SHA256)
    with open(os.path.join(home, "installed.json"), "w") as f:
        json.dump({"deps": DEPS_VERSION}, f)
    emit("installed")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="peerlink_dictate")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("install", "listen", "file"):
        s = sub.add_parser(name)
        s.add_argument("--home", required=True)
        if name == "install":
            s.add_argument("--python", default="")
        if name == "file":
            s.add_argument("wav")
            s.add_argument("--energy", action="store_true", help="the loudness stand-in, not silero")
            s.add_argument("--no-text", action="store_true", help="utterance lengths only, no whisper")
            s.add_argument("--whisper", default="", help="the whisper-cli to run")
    args = p.parse_args(argv)
    try:
        return {"install": cmd_install, "listen": cmd_listen, "file": cmd_file}[args.cmd](args)
    except (OSError, subprocess.SubprocessError, ValueError) as err:
        emit("error", error=str(err)[:300])
        return 2


if __name__ == "__main__":
    sys.exit(main())
