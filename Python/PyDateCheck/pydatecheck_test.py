#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The command line, end to end, on photos made in memory: python pydatecheck_test.py"""
import json
import os
import tempfile
import unittest
from unittest import mock

import datecheck
import madeup
from madeup import ROOT, jpeg, movie

CAMERA = {"id": "cam", "models": ["Model X"], "name": r"IMG_(\d{4})"}
GOOD, SAVED = "2009/2009-10-12 Trip/IMG_0001.jpg", "2009/2009-09-12 Ü/IMG_0002.jpg"
HINTS, CACHE, KNOWN = "/side/hints.json", "/side/cache.json", "/side/known.json"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Check(madeup.Virtual):
    def setUp(self):
        super().setUp()
        self.put(GOOD, jpeg("2009-10-12T10:00:00", "Model X"))
        self.put(SAVED, jpeg("2009-02-30T10:00:00", "Model X", editor_saved="2013-05-06T07:08:09+02:00"))
        self.put("skip/x.jpg", jpeg("1999-01-01T10:00:00"))
        self.fs.create_file(HINTS, contents=json.dumps({"format": 1, "cameras": [CAMERA], "skip": ["skip"]}))

    def check(self, *more):
        return self.command("check", ROOT, "--hints", HINTS, *more)

    def all_away(self):
        self.away = {f"{ROOT}/{p}" for p in (GOOD, SAVED)}

    def test_report_cache_and_nothing_written_inside(self):
        before = {p: (self.content(p), os.stat(f"{ROOT}/{p}").st_mtime_ns) for p in (GOOD, SAVED)}
        code, text = self.check("--report", "/side/r.md", "--cache", CACHE)
        self.assertEqual(code, 1)
        self.assertIn("saved-date: 1 in 1", text)      # 30 February is no date, XMP is the next best
        self.assertIn("2 files checked", text)
        self.assertIn("2009-09-12 Ü", read("/side/r.md"))
        calls = self.calls
        self.assertEqual(self.check("--cache", CACHE)[0], 1)
        self.assertEqual(self.check("--cache", CACHE, "--only", "2009/2009-10-12 Trip")[0], 0)
        self.assertEqual(self.calls, calls)            # both came from the cache
        self.assertEqual({p: (self.content(p), os.stat(f"{ROOT}/{p}").st_mtime_ns) for p in before}, before)

    def test_refuses_to_write_into_the_photos(self):
        for option in ("--report", "--cache", "--known"):
            self.assertEqual(self.check(option, f"{ROOT}/x")[0], 2)
        self.assertEqual(self.calls, 0)

    def test_a_video_with_its_date_behind_the_picture_is_not_undated(self):
        """What happened: ExifTool's -fast2 stops at the picture data, so 100 videos counted as undated."""
        for name, first in (("behind.mp4", False), ("before.MOV", True)):
            self.put("2009/2009-10-12 Trip/" + name, movie("2009-10-12T10:00:00", date_first=first))
        code, text = self.check("--cache", CACHE, "--only", "2009/2009-10-12 Trip")
        self.assertEqual(code, 0, text)
        dates = {p: row[2] for p, row in json.loads(read(CACHE)).items() if p.lower().endswith(("mp4", "mov"))}
        self.assertEqual([d[:10] for d in dates.values()], ["2009-10-12"] * 2)

    def test_online_only_files_are_never_opened(self):
        self.all_away()
        code, text = self.check()
        self.assertEqual((code, self.opened), (0, []))
        self.assertIn("2 online-only files never looked at", text)

    def test_what_was_read_stays_known_when_a_file_goes_online_only(self):
        first, calls = self.check("--cache", CACHE)[1], self.calls
        self.all_away()
        code, text = self.check("--cache", CACHE)
        self.assertEqual((code, self.calls), (1, calls))
        self.assertIn("0 online-only files never", text)
        self.assertEqual(text, first[:len(text)])

    def test_online_asks_the_system_and_stops_at_a_download(self):
        asked = []

        def shell(paths):
            asked.append(len(paths))
            return {i: "2009-10-12T09:00:00" for i in range(len(paths))}

        def downloading(paths):
            self.away.clear()
            return shell(paths)
        self.swap(madeup.pydatecheck.os, "name", "nt")
        self.all_away()
        with mock.patch.object(datecheck, "ask_shell", downloading):
            self.assertEqual(self.check("--online")[0], 2)
        self.all_away()
        with mock.patch.object(datecheck, "ask_shell", shell):
            self.assertIn("1 online-only files never", self.check("--online", "1", "--cache", CACHE)[1])
            code, text = self.check("--online", "--cache", CACHE)
        self.assertEqual((code, self.opened), (1, []))
        self.assertIn("folder-date: 1", text)
        self.assertEqual(asked, [2, 1, 1])              # the last run asked only for the new one
        self.away.clear()
        self.check("--cache", CACHE)                    # local again: both are read
        self.assertEqual(len(self.opened), 2)

    def test_only_new_findings_count(self):
        def known(content):
            with open(KNOWN, "w", encoding="utf-8") as f:
                json.dump(content, f)
        self.assertEqual(self.check("--known", KNOWN)[0], 2)      # a typo must not look like all is new
        self.assertEqual(self.check("--known", KNOWN, "--accept")[0], 0)
        self.assertEqual(self.check("--known", KNOWN)[0], 0)
        self.assertEqual(json.loads(read(KNOWN)), {"saved-date": [SAVED]})
        known({"undated": ["2010/gone.jpg"]})
        code, text = self.check("--known", KNOWN)
        self.assertEqual(code, 1)
        self.assertIn("1 new, 0 known", text)
        self.assertEqual(json.loads(read(KNOWN)), {})             # gone: would be new if it came back
        self.all_away()                                           # not looked at is not corrected
        known({"saved-date": [SAVED]})
        self.check("--known", KNOWN)
        self.assertTrue(json.loads(read(KNOWN)))
        self.assertEqual(self.check("--accept")[0], 2)

    def test_bad_input_is_exit_2(self):
        with open(HINTS, "w") as f:
            f.write("{")
        self.assertEqual(self.check()[0], 2)
        self.assertEqual(self.command("check", "/nowhere", "--hints", HINTS)[0], 2)


class PlanAndApply(madeup.Virtual):
    def test_the_whole_way(self):
        wrong = [self.put(f"2015/Trip/IMG_000{i}.JPG", jpeg(f"2015-06-20T10:20:3{i}")) for i in (1, 2)]
        right = self.put("2015/Trip/IMG_7001.JPG", jpeg("2015-05-11T09:08:07"))
        before = self.content(right)
        how = ("plan", ROOT, "2015/Trip", "--match", r"IMG_0\d{3}", "--shift=-40d02:03:04", "--zone=+01:00")
        self.fs.create_dir("/side")
        code, text = self.command(*how, "--out", "/side/plan.json")
        self.assertEqual(code, 0, text)
        self.assertIn("2015-06-20 10:20:31 -> 2015-05-11 08:17:27 +01:00  2015/Trip/IMG_0001.JPG", text)
        self.assertEqual(self.dates(wrong[0])["ExifIFD:DateTimeOriginal"], "2015:06:20 10:20:31")  # not yet
        self.assertEqual(self.command("apply", "/side/plan.json"), (0, "2 written, 0 already, 0 failed\n"))
        self.assertEqual(self.dates(wrong[1])["ExifIFD:DateTimeOriginal"], "2015:05:11 08:17:28")
        self.assertEqual(self.command("apply", "/side/plan.json"), (0, "0 written, 2 already, 0 failed\n"))
        self.assertEqual(self.command(*how, "--out", "/side/plan.json")[0], 2)
        self.assertEqual(self.content(right), before)

    def test_bad_input_is_exit_2_and_writes_no_plan(self):
        self.put("a.jpg", jpeg("2015-06-20T10:20:30"))
        self.put("b.png", jpeg("2015-06-20T10:20:30"))
        self.fs.create_dir("/side")
        for more in (["a.jpg", "--shift=5"], ["a.jpg", "--to", "yesterday"], ["gone.jpg", "--shift=+1d"],
                     ["a.jpg", "--match", "x", "--shift=+1d"], ["a.jpg", "b.png", "--shift=+1d"],
                     ["a.jpg", "--shift=+1d", "--zone=CET"]):
            with self.subTest(more):
                self.assertEqual(self.command("plan", ROOT, *more, "--out", "/side/p.json")[0], 2)
        self.assertEqual(self.command("plan", ROOT, "a.jpg", "--shift=+1d", "--out", f"{ROOT}/p.json")[0], 2)
        self.assertEqual(os.listdir("/side"), [])
        self.assertEqual(self.command("apply", "/side/p.json")[0], 2)

    def test_a_failure_is_named_and_exit_1(self):
        self.put("a.jpg", jpeg("2015-06-20T10:20:30"))
        self.fs.create_dir("/side")
        self.command("plan", ROOT, "a.jpg", "--shift=+1d", "--out", "/side/p.json")
        os.remove(f"{ROOT}/a.jpg")
        code, text = self.command("apply", "/side/p.json")
        self.assertEqual(code, 1)
        self.assertIn("FAILED  a.jpg", text)


class OnDisk(unittest.TestCase):
    """The two calls of ExifTool that the virtual file system replaces, once for real, in a temporary folder."""

    def test_the_whole_way_on_a_real_disk(self):
        with tempfile.TemporaryDirectory() as side:
            root = os.path.join(side, "photos")
            files = {"2015/2015-05-11 Ünterwegs/IMG_0001.JPG": jpeg("2015-06-20T10:20:30", "Model X"),
                     "2015/2015-05-11 Ünterwegs/Ä.m4v": movie("2015-06-20T10:20:30")}
            for name, data in files.items():
                os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
                with open(os.path.join(root, name), "wb") as f:
                    f.write(data)
            hints, plan = os.path.join(side, "hints.json"), os.path.join(side, "plan.json")
            with open(hints, "w", encoding="utf-8") as f:
                json.dump({"format": 1, "cameras": [CAMERA]}, f)

            def run(*argv):
                return madeup.command(*argv, "--exiftool", madeup.EXIFTOOL)
            code, text = run("check", root, "--hints", hints)
            self.assertEqual(code, 1)
            self.assertIn("folder-date: 2 in 1", text)
            code, text = run("plan", root, "2015/2015-05-11 Ünterwegs", "--shift=-40d02:03:04", "--out", plan)
            self.assertEqual(code, 0, text)
            self.assertEqual(run("apply", plan), (0, "2 written, 0 already, 0 failed\n"))
            self.assertEqual(run("check", root, "--hints", hints)[0], 0)
            self.assertEqual(sorted(os.listdir(os.path.join(root, "2015/2015-05-11 Ünterwegs"))),
                             ["IMG_0001.JPG", "Ä.m4v"])


if __name__ == "__main__":
    unittest.main()
