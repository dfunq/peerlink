"""A named agent's file is read again after every edit, even two of the same size in one clock tick."""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdirs  # noqa: E402,F401
import agentfiles  # noqa: E402


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        agentfiles.cache.clear()
        self.addCleanup(agentfiles.cache.clear)
        self.path = agentfiles.path(self.home, "web")
        os.makedirs(os.path.dirname(self.path))

    def put(self, role, modified):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(role)
        os.utime(self.path, ns=(modified, modified))

    def role(self):
        return agentfiles.read(self.home, "web")["role"]

    def test_a_second_same_size_edit_in_one_tick_is_seen(self):
        now = time.time_ns()
        self.put("one", now)
        self.assertEqual(self.role(), "one")
        self.put("two", now)
        self.assertEqual(self.role(), "two")

    def test_a_file_that_settled_is_served_from_the_cache(self):
        self.put("one", time.time_ns() - 60 * 10**9)
        first = agentfiles.read(self.home, "web")
        self.assertIs(agentfiles.read(self.home, "web"), first)

    def test_an_edit_of_a_cached_file_is_seen(self):
        self.put("one", time.time_ns() - 60 * 10**9)
        self.assertEqual(self.role(), "one")
        self.put("two", time.time_ns())
        self.assertEqual(self.role(), "two")


if __name__ == "__main__":
    unittest.main()
