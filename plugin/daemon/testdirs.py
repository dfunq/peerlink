"""One temp folder for a whole test run, removed when the run ends. A test module imports this before it makes its
first temp folder, so every tempfile.mkdtemp() in the run lands inside it: a test that never removes its own (a
module-level PEERLINK_HOME, a folder a test made and forgot) leaves nothing behind once the run is over.

It also guards the run (launchguard.py): no test starts a real claude, hc, tmux or Terminal, and a run in which any
process tried to, the test process or a rig's daemon, exits failed even when the launch code swallowed the error."""
import atexit
import os
import shutil
import sys
import tempfile

import launchguard

ROOT = os.path.realpath(tempfile.mkdtemp(prefix="peerlink-tests-"))
tempfile.tempdir = ROOT
launchguard.install(ROOT)
# A daemon in this process finds no real claude or hc unless a test stubs them, so no test reads your live herdr either.
# Tests that drive launch() with every launcher stubbed turn this off for themselves.
os.environ["PEERLINK_NO_LAUNCH"] = "1"


def _end():
    tried = launchguard.blocked(ROOT)
    shutil.rmtree(ROOT, True)
    if tried:
        sys.stderr.write(f"\nFAILED: tests tried to start {len(tried)} real program(s) (claude, hc, tmux, osascript):\n")
        for t in tried:
            sys.stderr.write(f"  {t['why']}: {t['argv']}\n")
        sys.stderr.flush()
        os._exit(1)


atexit.register(_end)
