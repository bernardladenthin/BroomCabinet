# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

r"""Is a tree hashed again because something cut its file times to whole seconds?

THE CASE, FOUND ON 2026-12-24 IN PyFixity. OneDrive handed 657 of 1 913 files back with their
modification time cut to the second. The index holds nanoseconds, the comparison was exact, and
31 GB were about to be read again although nothing had changed. Network shares and archives cut
times in the same way, and both index writers here had the same comparison.

R29 STANDS: two times that both have a fraction are compared to the nanosecond, so a file
rewritten inside one second is still hashed again. Only a time without any fraction matches the
second it lies in.

NO NETWORK AND NO COLLECTION. Each case builds a tree of its own and throws it away.
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import common  # noqa: E402

KNOWN = "gsi-collection"      # a name mirror.py's ARCHIVES table knows, so --archive matches
SECOND = 1000000000
WHOLE = 1000000000 * SECOND
FRACTION = WHOLE + 456805500
NAMES = ("a.bin", "b.bin", "c.bin")


class SameMtime(unittest.TestCase):

    def check(self, expected, a, b):
        self.assertIs(common.same_mtime(a, b), expected)
        self.assertIs(common.same_mtime(b, a), expected)

    def test_equal(self):
        self.check(True, FRACTION, FRACTION)

    def test_cut_to_the_second(self):
        self.check(True, FRACTION, WHOLE)

    def test_two_fractions_in_one_second_differ(self):
        self.check(False, FRACTION, FRACTION + 100)

    def test_another_second_differs(self):
        self.check(False, WHOLE, WHOLE + SECOND)
        self.check(False, FRACTION, WHOLE + SECOND)      # cut, never rounded up


class BothIndexWriters(unittest.TestCase):
    """Through the command lines, because the comparison sits in their loops and not in a function."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="cut-mtime-")
        self.tree = os.path.join(self.root, KNOWN)
        os.makedirs(self.tree)
        for name in NAMES:
            self.write(name, b"content of " + name.encode("ascii"), FRACTION)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, name, data, mtime_ns):
        path = os.path.join(self.tree, name)
        with io.open(path, "wb") as fh:
            fh.write(data)
        self.stamp(name, mtime_ns)

    def stamp(self, name, mtime_ns):
        os.utime(os.path.join(self.tree, name), ns=(mtime_ns, mtime_ns))

    def run_tool(self, *args):
        env = dict(os.environ)
        env["PYTHONPYCACHEPREFIX"] = tempfile.gettempdir()
        env.pop("MIRROR_ROOT", None)
        p = subprocess.run([sys.executable] + list(args), capture_output=True, env=env)
        self.assertEqual(p.returncode, 0, (p.stdout + p.stderr).decode("utf-8", "replace"))

    def checksums(self):
        self.run_tool(os.path.join(HERE, "checksums.py"), "--root", self.tree)
        return common.read_index(os.path.join(self.tree, common.COLLECTION_INDEX))

    def mirror(self):
        self.run_tool(os.path.join(HERE, "mirror.py"), "--root", self.root, "--index",
                      "--archive", KNOWN)
        return common.read_index(os.path.join(self.tree, common.INDEX_FILE))

    def cut_times_are_carried_over(self, index):
        """THE PROOF THAT NOTHING WAS READ: the bytes are swapped behind an unchanged size and a
        cut time, so a row that keeps its old digest can only have been carried over."""
        before = index()
        self.assertEqual(sorted(before), sorted(NAMES))
        for name in NAMES:
            self.write(name, b"CONTENT OF " + name.encode("ascii"), WHOLE)
        self.assertEqual(index(), before)

    def a_rewrite_within_the_second_is_hashed(self, index):
        before = index()
        self.write("a.bin", b"CONTENT OF a.bin", FRACTION + 1000000)
        after = index()
        self.assertNotEqual(after["a.bin"][2], before["a.bin"][2])
        self.assertEqual(after["b.bin"], before["b.bin"])

    def test_checksums_cut(self):
        self.cut_times_are_carried_over(self.checksums)

    def test_checksums_rewrite(self):
        self.a_rewrite_within_the_second_is_hashed(self.checksums)

    def test_mirror_cut(self):
        self.cut_times_are_carried_over(self.mirror)

    def test_mirror_rewrite(self):
        self.a_rewrite_within_the_second_is_hashed(self.mirror)


if __name__ == "__main__":
    unittest.main()
