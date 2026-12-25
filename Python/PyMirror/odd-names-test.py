# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

r"""Does a directory whose name ends in a space or a dot take part in the work at all?

THE CASE, 2026-12-25. move-mirror-test.py had been failing on Windows, where nobody ran it: Python
CI runs on Linux, and Linux drops nothing from a name. It was right. os.walk() without the
extended-path prefix does not enter `Wavefunction Inc Spartan ` and says nothing, so the tool that
MOVES a tree left such directories behind -- and because it surveys the target with the same walk,
it ended with "COMPARISON: identical", which is the signal to delete the source.

WITH A NEIGHBOUR OF THE SHORTER NAME it is worse than a gap: the neighbour's files are listed a
second time under the longer name. Every case here is therefore run with and without one.

NO NETWORK AND NO COLLECTION. Each case builds a tree of its own and throws it away.
"""
import ast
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

mm = common.load_peer("move-mirror.py", "_move_mirror_odd")

ALONE = ("ok.txt", "Dir /in.txt", "Dot./sub/deep.txt")
WITH_NEIGHBOURS = ALONE + ("Dir/other.txt", "Dot/sub/deeper.txt")


class OddTree(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="odd-names-")

    def tearDown(self):
        shutil.rmtree(common.long_path(self.tmp), ignore_errors=True)

    def build(self, name, files):
        """-> a tree under a name of its own. `files` is a list of paths or {path: bytes}."""
        root = os.path.join(self.tmp, name)
        os.makedirs(root)
        for rel in files:
            path = common.long_path(os.path.join(root, *rel.split("/")))
            if not os.path.isdir(os.path.dirname(path)):
                os.makedirs(os.path.dirname(path))
            with io.open(path, "wb") as fh:
                fh.write(files[rel] if isinstance(files, dict) else rel.encode("ascii"))
        return root

    def held(self, root):
        """-> {relative path: bytes}, read without the function under test."""
        out = {}
        for dirpath, _dirs, names in os.walk(common.long_path(root)):
            for name in names:
                full = os.path.join(dirpath, name)
                with io.open(full, "rb") as fh:
                    out[common.relative_to(root, full)] = fh.read()
        return out

    def tool(self, *args):
        env = dict(os.environ)
        env["PYTHONPYCACHEPREFIX"] = tempfile.gettempdir()
        env["PYTHONIOENCODING"] = "utf-8"
        p = subprocess.run([sys.executable, os.path.join(HERE, args[0])] + list(args[1:]),
                           capture_output=True, env=env)
        return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")


class WalkTree(OddTree):

    def files(self, root, start):
        return sorted(common.relative_to(root, os.path.join(d, f))
                      for d, _dn, fn in common.walk_every_dir(start) for f in fn)

    def test_every_file_once(self):
        for name, files in (("alone", ALONE), ("neighbours", WITH_NEIGHBOURS)):
            root = self.build(name, files)
            self.assertEqual(self.files(root, root), sorted(files))
            self.assertEqual(self.files(root, common.long_path(root)), sorted(files))

    def test_paths_are_spelled_the_way_the_root_is(self):
        root = self.build("alone", ALONE)
        for dirpath, _dirs, _files in common.walk_every_dir(root):
            self.assertTrue(dirpath.startswith(root), dirpath)

    def test_the_caller_can_still_prune(self):
        root = self.build("alone", ALONE)
        seen = []
        for dirpath, dirnames, _files in common.walk_every_dir(root):
            seen.append(common.relative_to(root, dirpath))
            dirnames[:] = [d for d in dirnames if d != "Dot."]
        self.assertEqual(sorted(seen), ["", "Dir "])

    def test_a_relative_root(self):
        # Behind the prefix "." is a name like any other, so it has to be resolved before.
        root = self.build("alone", ALONE)
        back = os.getcwd()
        os.chdir(root)
        try:
            for start in (".", os.path.join("..", "alone")):
                self.assertEqual(sum(len(f) for _d, _n, f in common.walk_every_dir(start)), len(ALONE))
        finally:
            os.chdir(back)

    def test_an_unreadable_directory_is_handed_to_the_caller(self):
        errors = []
        list(common.walk_every_dir(os.path.join(self.tmp, "absent"), onerror=errors.append))
        self.assertEqual(len(errors), 1)


class Counting(OddTree):

    def test_the_index_and_the_counts_see_every_file(self):
        for name, files in (("alone", ALONE), ("neighbours", WITH_NEIGHBOURS)):
            root = self.build(name, files)
            self.assertEqual(sorted(r for r, _f in common.iter_tree(root)), sorted(files))
            self.assertEqual(sorted(r for r, _f in common.iter_files(root)), sorted(files))
            self.assertEqual(common.scan_tree(root), (len(files), sum(len(f) for f in files)))
            code, out = self.tool("checksums.py", "--root", root)
            self.assertEqual(code, 0, out)
            index = common.read_index(os.path.join(root, common.COLLECTION_INDEX))
            self.assertEqual(sorted(index), sorted(files))


class Moving(OddTree):

    def target(self):
        dst = os.path.join(self.tmp, "dst")
        os.makedirs(dst)
        if os.name == "nt":
            got = common.set_case_sensitive(dst)
            if got is not True:
                self.skipTest("this volume will not take the case-sensitive flag: %s" % got)
        return dst

    def test_everything_arrives_and_nothing_stays_behind(self):
        for files in (ALONE, WITH_NEIGHBOURS):
            src, dst = self.build("src", files), self.target()
            before = self.held(src)
            self.assertEqual(len(before), len(files))
            code, out = self.tool("move-mirror.py", src, dst, "--go")
            self.assertEqual(code, 0, out)
            self.assertIn("COMPARISON: identical", out)
            self.assertEqual(self.held(dst), before)
            self.assertEqual(self.held(src), {})
            for tree in (src, dst):
                shutil.rmtree(common.long_path(tree))

    def test_a_directory_it_cannot_read_stops_it(self):
        # Not a gap to be noticed later: source and target would be short by the same files.
        with self.assertRaises(SystemExit):
            mm.survey(os.path.join(self.tmp, "absent"), self.tmp)


class Deleting(OddTree):

    def test_the_neighbour_is_not_the_one_that_loses_a_file(self):
        """`x.` holds a proven duplicate, `x` a file of the same name that is NOT one.

        THE DOT IS THE DANGEROUS ONE. Windows drops it in the middle of a path too, so a plain
        open() or remove() below `x.` acts on `x`. A space is dropped only while listing."""
        for number, odd in enumerate(("x.", "x ")):
            root = self.build("col%d" % number, {
                "arc/%s/page.html" % odd: b"same", "arc/%s/page.html#a" % odd: b"same",
                "arc/x/page.html": b"same", "arc/x/page.html#a": b"different"})
            code, out = self.tool("remove-fragment-copies.py", "--root", root, "--archive", "arc",
                                  "--delete")
            self.assertEqual(code, 0, out)
            left = self.held(root)
            self.assertNotIn("arc/%s/page.html#a" % odd, left)
            self.assertEqual(left["arc/x/page.html#a"], b"different")
            self.assertEqual(left["arc/%s/page.html" % odd], b"same")


class NoToolWalksWithoutThePrefix(unittest.TestCase):
    """THE RATCHET. The failure is silent and Linux CI cannot see it, so the source is checked."""

    # A name these two bind to long_path(...) themselves, a few lines above the walk.
    PREFIXED_NAMES = {"index-vs-tree.py": "pfx", "verify-extraction.py": "pfx"}

    def plain(self, name, node):
        arg = node.args[0] if node.args else None
        if isinstance(arg, ast.Call) and getattr(arg.func, "id", None) == "long_path":
            return False
        return not (isinstance(arg, ast.Name) and self.PREFIXED_NAMES.get(name) == arg.id)

    def test_os_walk_only_through_walk_every_dir(self):
        found = []
        for name in sorted(os.listdir(HERE)):
            if not name.endswith(".py") or "test" in name or name == "common.py":
                continue
            with io.open(os.path.join(HERE, name), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "walk" and getattr(node.func.value, "id", "") == "os"
                        and self.plain(name, node)):
                    found.append("%s:%d" % (name, node.lineno))
        self.assertEqual(found, [], "walk with common.walk_every_dir(): a plain os.walk() leaves out "
                                    "directories whose name ends in a space or a dot")


if __name__ == "__main__":
    unittest.main()
