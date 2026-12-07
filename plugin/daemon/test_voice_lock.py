"""The voice helper's lock (dictate-requirements.txt) has a wheel for every Python the installer picks, on every OS it
installs on. Offline: testdata/dictate-wheels.txt names the file behind each hash in the lock, so a lock pinning a
version with no wheel for a supported Python (onnxruntime 1.23 on 3.14) fails here without a network.
After recompiling the lock, refresh the table from PyPI: python3 plugin/daemon/test_voice_lock.py --refresh
Run: python3 -m unittest discover -s plugin/daemon -k test_voice_lock

Markers are evaluated for each target here, not on this machine: pip download --python-version evaluates the lock's
markers against the Python running pip, so it is no check of another Python or OS."""
import json
import os
import re
import sys
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
import peerlink_dictate as helper  # noqa: E402

WHEELS = os.path.join(HERE, "testdata", "dictate-wheels.txt")
TOP = ("numpy", "onnxruntime", "sounddevice", "pywhispercpp")  # what the helper imports; each needs exactly one pin

# (sys_platform, platform_machine, platform_system, os_name, how a wheel's platform tag must look).
# macOS: the oldest release the pins need (onnxruntime 1.24+ is built for macOS 14 on arm64, 1.23 for 13 on Intel).
# Linux: glibc 2.28 (onnxruntime's manylinux floor).
TARGETS = (
    ("darwin", "arm64", "Darwin", "posix", ("mac", "arm64", (14, 0))),
    ("darwin", "arm64", "Darwin", "posix", ("mac", "arm64", (13, 0))),
    ("darwin", "x86_64", "Darwin", "posix", ("mac", "x86_64", (13, 0))),
    ("win32", "AMD64", "Windows", "nt", ("win", "amd64", None)),
    ("linux", "x86_64", "Linux", "posix", ("linux", "x86_64", (2, 28))),
)
LEGACY_LINUX = {"manylinux1": (2, 5), "manylinux2010": (2, 12), "manylinux2014": (2, 17)}


def lock():
    """[(name, version, marker, [sha256])] from the lock."""
    with open(helper.REQUIREMENTS) as f:
        text = f.read()
    out = []
    for block in re.split(r"\n(?=[A-Za-z])", "\n".join(ln for ln in text.splitlines() if not ln.startswith("#"))):
        head = block.split("\\")[0].strip()
        if not head:
            continue
        req, _, marker = head.partition(";")
        name, _, version = req.strip().partition("==")
        out.append((name.lower(), version.strip(), marker.strip(), re.findall(r"sha256:([0-9a-f]{64})", block)))
    return out


def wheels():
    """{sha256: filename} from the committed table."""
    with open(WHEELS) as f:
        return dict(ln.split() for ln in f if ln.strip() and not ln.startswith("#"))


def marker_env(target, py):
    system, machine, plat_system, os_name, _ = target
    return {"sys_platform": system, "platform_machine": machine, "platform_system": plat_system, "os_name": os_name,
            "python_version": "%d.%d" % py, "python_full_version": "%d.%d.0" % py, "implementation_name": "cpython",
            "platform_python_implementation": "CPython"}


def applies(marker, env):
    if not marker:
        return True
    from pip._vendor.packaging.markers import Marker  # pip vendors packaging; every Python CI runs has pip
    return Marker(marker).evaluate(env)


def python_ok(pytags, abi, py):
    for t in pytags.split("."):
        if t == "py3":
            return True
        m = re.fullmatch(r"(?:cp|py)(\d)(\d+)", t)
        if not m or abi.endswith("t"):  # cp314t: the free-threaded build
            continue
        tv = (int(m.group(1)), int(m.group(2)))
        if tv == py or (tv < py and (abi == "abi3" or t.startswith("py") or abi == "none")):
            return True
    return False


def platform_ok(plats, want):
    kind, arch, floor = want
    for p in plats.split("."):
        if p == "any":
            return True
        if kind == "win" and p == "win_amd64":
            return True
        m = re.fullmatch(r"macosx_(\d+)_(\d+)_(\w+)", p)
        if kind == "mac" and m and m.group(3) in (arch, "universal2") and (int(m.group(1)), int(m.group(2))) <= floor:
            return True
        m = re.fullmatch(r"manylinux_(\d+)_(\d+)_(\w+)", p) or re.fullmatch(r"(manylinux\d+)_(\w+)", p)
        if kind == "linux" and m:
            glibc = LEGACY_LINUX.get(m.group(1)) or (int(m.group(1)), int(m.group(2)))
            if m.group(m.lastindex) == arch and glibc <= floor:
                return True
    return False


def installable(filename, py, want):
    if not filename.endswith(".whl"):
        return False
    _, _, pytags, abi, plats = filename[:-4].rsplit("-", 4)
    return python_ok(pytags, abi, py) and platform_ok(plats, want)


def supported(target):
    want = target[4]
    return helper.supported(target[0], target[1], want[2] if want[0] == "mac" else None)


class VoiceLockTest(unittest.TestCase):

    def setUp(self):
        try:
            import pip._vendor.packaging.markers  # noqa: F401
        except ImportError:
            self.skipTest("pip is not installed in this Python")
        self.lock, self.wheels = lock(), wheels()

    def test_the_wheel_table_matches_the_lock(self):
        # A lock recompiled without refreshing the table fails here: refresh it (see the module's docstring).
        hashes = {h for _, _, _, hs in self.lock for h in hs}
        self.assertEqual(sorted(hashes - set(self.wheels)), [], "hashes in the lock missing from " + WHEELS)
        self.assertEqual(sorted(set(self.wheels) - hashes), [], "hashes in " + WHEELS + " no longer in the lock")
        for name, version, _, hs in self.lock:
            for h in hs:
                stem = re.sub(r"(\.tar\.gz|\.zip|\.whl)$", "", self.wheels[h]).split("-")
                self.assertEqual((re.sub(r"[-_.]+", "_", stem[0]).lower(), stem[1]),
                                 (re.sub(r"[-_.]+", "_", name), version), self.wheels[h])

    def test_each_supported_python_gets_one_pin_of_each_package(self):
        for target in TARGETS:
            for py in supported(target):
                env = marker_env(target, py)
                for top in TOP:
                    got = [v for n, v, m, _ in self.lock if n == top and applies(m, env)]
                    self.assertEqual(len(got), 1, (top, target[:2], py, got))

    def test_every_pin_has_a_wheel_for_every_supported_python(self):
        for target in TARGETS:
            for py in supported(target):
                env = marker_env(target, py)
                for name, version, marker, hs in self.lock:
                    if applies(marker, env):
                        self.assertTrue(any(installable(self.wheels[h], py, target[4]) for h in hs),
                                        "%s==%s has no wheel for Python %d.%d on %s %s" % (name, version, *py, *target[:2]))

    def test_python_3_14_is_supported_where_onnxruntime_has_wheels(self):
        for system, arch in (("darwin", "arm64"), ("win32", "AMD64"), ("linux", "x86_64")):
            self.assertIn((3, 14), helper.supported(system, arch, (14, 0)))
        # onnxruntime 1.24+ needs macOS 14 on Apple Silicon: an older one stays on 3.13 and 1.23.2.
        self.assertNotIn((3, 14), helper.supported("darwin", "arm64", (13, 6)))
        self.assertIn((3, 13), helper.supported("darwin", "arm64", (13, 6)))
        self.assertNotIn((3, 15), helper.SUPPORTED)  # no onnxruntime release has a cp315 wheel yet

    def test_the_tag_check_itself(self):
        mac, linux, win = TARGETS[0][4], TARGETS[4][4], TARGETS[3][4]
        self.assertTrue(installable("onnxruntime-1.32.0-cp314-cp314-macosx_14_0_arm64.whl", (3, 14), mac))
        self.assertFalse(installable("onnxruntime-1.23.2-cp313-cp313-macosx_13_0_arm64.whl", (3, 14), mac))
        self.assertFalse(installable("x-1-cp314-cp314t-win_amd64.whl", (3, 14), win))
        self.assertTrue(installable("x-1-cp39-abi3-win_amd64.whl", (3, 14), win))
        self.assertTrue(installable("x-1-py3-none-any.whl", (3, 9), win))
        self.assertTrue(installable("cffi-2.1.1-cp314-cp314-manylinux2014_x86_64.manylinux_2_17_x86_64.whl", (3, 14), linux))
        self.assertFalse(installable("x-1-cp314-cp314-manylinux_2_34_x86_64.whl", (3, 14), linux))
        self.assertFalse(installable("x-1-cp312-cp312-macosx_15_0_arm64.whl", (3, 12), mac))


def refresh():
    """Rewrite the wheel table from PyPI's file list for each pin in the lock."""
    rows = []
    for name, version, _, hs in lock():
        with urllib.request.urlopen("https://pypi.org/pypi/%s/%s/json" % (name, version), timeout=60) as r:
            files = {f["digests"]["sha256"]: f["filename"] for f in json.load(r)["urls"]}
        for h in hs:
            if h not in files:
                raise SystemExit("%s==%s: hash %s is not on PyPI" % (name, version, h))
            rows.append("%s %s" % (h, files[h]))
    with open(WHEELS, "w") as f:
        f.write("# The file behind each hash in dictate-requirements.txt (test_voice_lock.py --refresh writes this).\n")
        f.write("\n".join(sorted(rows, key=lambda r: r.split()[1])) + "\n")
    print("wrote %d wheels to %s" % (len(rows), WHEELS))


if __name__ == "__main__" and "--refresh" in sys.argv:
    refresh()
