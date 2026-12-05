"""One temp folder for a whole test run, removed when the run ends. A test module imports this before it makes its
first temp folder, so every tempfile.mkdtemp() in the run lands inside it: a test that never removes its own (a
module-level PEERLINK_HOME, a folder a test made and forgot) leaves nothing behind once the run is over."""
import atexit
import shutil
import tempfile

ROOT = tempfile.mkdtemp(prefix="peerlink-tests-")
tempfile.tempdir = ROOT
atexit.register(shutil.rmtree, ROOT, True)
