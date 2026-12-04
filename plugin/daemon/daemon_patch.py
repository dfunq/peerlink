"""For tests: patch a daemon name wherever the daemon's code reads it.

What the modules split out of peerlinkd (MODULES below) define is imported back into peerlinkd, so such a name is bound
in two modules, and code in each reads its own binding. patched() replaces it in every module that binds it, with one object.
Import it after peerlinkd, once PEERLINK_HOME is set.
"""
import unittest.mock

import approvals
import auth
import registry
import router
import chatbridge
import herdr_wiring
import peerlinkd
import schedules
import spawns
import tasks

MODULES = (peerlinkd, tasks, schedules, chatbridge, spawns, approvals, herdr_wiring, auth, registry, router)


class patched:
    """unittest.mock.patch.object(peerlinkd, name, ...) for every module binding `name`: start() and stop(), or a with."""

    def __init__(self, name, new=unittest.mock.DEFAULT, **kwargs):
        self.new = unittest.mock.MagicMock(**kwargs) if new is unittest.mock.DEFAULT else new
        self.ps = [unittest.mock.patch.object(m, name, self.new) for m in MODULES if name in vars(m)]

    def start(self):
        for p in self.ps:
            p.start()
        return self.new

    def stop(self):
        for p in reversed(self.ps):
            p.stop()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
