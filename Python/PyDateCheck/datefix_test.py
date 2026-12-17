#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""datefix on photos made in memory, with the real ExifTool: python datefix_test.py"""
import os
import unittest
from datetime import datetime, timedelta
from unittest import mock

import datefix
import madeup
from datecheck import Failed
from madeup import EXIFTOOL, ROOT, SCAN, jpeg, movie

SHOWN, RIGHT = "2015-06-20T10:20:30", "2015:05:11 08:17:26"
FAST = -timedelta(days=40, hours=2, minutes=3, seconds=4)      # the camera was ahead by this much


class Fix(madeup.Virtual):
    def plan(self, changes, zone="+01:00"):
        return datefix.make_plan(ROOT, changes, EXIFTOOL, zone)

    def apply(self, plan):
        return [(o.path, o.state) for o in datefix.apply_plan(plan, EXIFTOOL)]


class Shifting(Fix):
    def test_all_six_fields_get_the_date_and_nothing_else_changes(self):
        path = self.put("a.jpg", jpeg(SHOWN, "Model X", modified="2015-06-21T01:02:03"))
        before = self.dates(path)
        self.assertEqual(self.apply(self.plan({path: FAST})), [(path, "written")])
        self.assertEqual(self.dates(path), {
            **before, "ExifIFD:DateTimeOriginal": RIGHT, "ExifIFD:CreateDate": RIGHT,
            "XMP-xmp:CreateDate": RIGHT + "+01:00", "XMP-photoshop:DateCreated": RIGHT,
            "IPTC:DateCreated": "2015:05:11", "IPTC:TimeCreated": "08:17:26+01:00"})
        self.assertIn(SCAN, self.content(path))
        self.assertIn(b"Model X", self.content(path))

    def test_applying_again_does_not_shift_again(self):
        """What happened: a second run worked the date out from the corrected photo, 40 days too far."""
        path = self.put("a.jpg", jpeg(SHOWN))
        plan = self.plan({path: FAST})
        self.apply(plan)
        once = self.content(path)
        self.assertEqual(self.apply(plan), [(path, "already")])
        self.assertEqual(self.content(path), once)

    def test_a_plan_is_never_replaced(self):
        """The other way to shift twice: plan again over photos that are corrected."""
        path = self.put("a.jpg", jpeg(SHOWN))
        datefix.save_plan("/plan.json", self.plan({path: FAST}))
        self.apply(datefix.read_plan("/plan.json"))
        with self.assertRaisesRegex(Failed, "exists"):
            datefix.save_plan("/plan.json", self.plan({path: FAST}))
        self.assertEqual(self.apply(datefix.read_plan("/plan.json")), [(path, "already")])

    def test_an_interrupted_run_is_finished_by_the_next(self):
        paths = [self.put(f"{i}.jpg", jpeg(f"2015-06-20T10:20:3{i}")) for i in range(3)]
        plan = self.plan(dict.fromkeys(paths, FAST))
        real, done = datefix.rewrite, []

        def pulled_plug(*args):
            if len(done) == 1:
                raise KeyboardInterrupt
            done.append(1)
            return real(*args)
        with mock.patch.object(datefix, "rewrite", pulled_plug), self.assertRaises(KeyboardInterrupt):
            self.apply(plan)
        self.assertEqual([s for _, s in self.apply(plan)], ["already", "written", "written"])
        self.assertEqual([self.dates(p)[datefix.TAKEN][-2:] for p in paths], ["26", "27", "28"])

    def test_set_to_a_date_works_without_one(self):
        path = self.put("a.jpg", jpeg())
        self.assertEqual(self.apply(self.plan({path: datetime(2015, 5, 11, 9, 8, 7)})), [(path, "written")])
        self.assertEqual(self.dates(path)[datefix.TAKEN], "2015:05:11 09:08:07")
        other = self.put("b.jpg", jpeg())
        with self.assertRaisesRegex(Failed, "b.jpg: has no capture date"):
            self.plan({other: FAST})


class Videos(Fix):
    def test_every_video_ending_gets_video_fields(self):
        """What happened: .m4v was missing in a list, so the video was given the fields of a photo."""
        self.assertEqual(datefix.QUICKTIME, {".mp4", ".mov", ".m4v", ".3gp"})
        for ending in sorted(datefix.QUICKTIME):
            for upper in (ending, ending.upper()):
                with self.subTest(upper):
                    path = self.put("v" + upper, movie("2016-01-02T03:04:05"))
                    before = self.dates(path)
                    self.assertEqual(self.apply(self.plan({path: datetime(2015, 5, 12, 12, 30)})), [(path, "written")])
                    after = self.dates(path)
                    self.assertEqual(set(after), set(before))            # no XMP, no IPTC, no EXIF
                    self.assertEqual({v for k, v in after.items() if k != datefix.DIGEST}, {"2015:05:12 11:30:00"})
                    self.assertIn(SCAN, self.content(path))
                    os.remove(f"{ROOT}/{path}")                          # V.MP4 and v.mp4 may be one file

    def test_a_shift_counts_from_the_time_of_the_place(self):
        path = self.put("v.mp4", movie("2015-05-12T12:10:20"))
        step, = self.plan({path: timedelta(hours=-1)})["files"]
        self.assertEqual(step["taken"], "2015-05-12T12:10:20")           # 13:10:20 there, an hour less
        self.assertEqual(datefix.wanted(path, datetime.fromisoformat(step["taken"]), "+01:00",
                                        step["before"])["QuickTime:CreateDate"], "2015:05:12 11:10:20")

    def test_other_kinds_are_refused_not_guessed(self):
        for name in ("a.avi", "a.png", "a.m4vx", "a"):
            with self.subTest(name), self.assertRaisesRegex(Failed, "not supported"):
                self.plan({self.put(name, jpeg(SHOWN)): FAST})


class Damaged(Fix):
    def test_a_damaged_exif_directory_is_patched_in_place(self):
        """What happened: ExifTool refuses to rewrite photos whose directory counts one entry too many."""
        path = self.put("a.jpg", jpeg(SHOWN, "Model X", modified="2015-06-21T01:02:03", damaged=True))
        code, _, errors = datefix.run_exiftool(
            EXIFTOOL, ["-ExifIFD:DateTimeOriginal=2020:01:01 00:00:00", "-o", "-"], self.content(path))
        self.assertTrue(code)
        self.assertIn("Bad format", errors)                  # otherwise this test proves nothing
        exif = self.content(path)[:300]
        self.assertEqual(self.apply(self.plan({path: FAST})), [(path, "written")])
        dates = self.dates(path)
        self.assertEqual((dates[datefix.TAKEN], dates["ExifIFD:CreateDate"], dates["XMP-xmp:CreateDate"]),
                         (RIGHT, RIGHT, RIGHT + "+01:00"))
        self.assertEqual(dates["IFD0:ModifyDate"], "2015:06:21 01:02:03")
        start, end = exif.index(b"Exif\0\0"), exif.index(b"\xff\xdb")
        self.assertIn(exif[start:end].replace(b"2015:06:20 10:20:30", RIGHT.encode()), self.content(path))

    def test_patch_refuses_what_it_does_not_know(self):
        for data in (b"", jpeg(), jpeg(model="Model X"), jpeg(SHOWN)[:60]):
            with self.assertRaises(Failed):
                datefix.patch_exif(data, RIGHT)


class NothingUnproved(Fix):
    def test_a_result_that_does_not_hold_up_never_reaches_the_file(self):
        right = datefix.wanted("a.jpg", datetime(2015, 5, 11, 8, 17, 26), "+01:00", {})
        path = self.put("a.jpg", jpeg(SHOWN, modified="2015-06-21T01:02:03"))
        before, plan = self.content(path), self.plan({path: FAST})
        good = datefix.rewrite(EXIFTOOL, before, right)
        for name, result in {
            "another picture": good.replace(SCAN, SCAN[::-1]),
            "the old date": before,
            "another date lost": good.replace(b"2015:06:21 01:02:03", b"2016:06:21 01:02:03"),
            "half a file": good[:40],
        }.items():
            with self.subTest(name), mock.patch.object(datefix, "rewrite", lambda *a, r=result: r):
                self.assertEqual(self.apply(plan), [(path, "failed")])
                self.assertEqual(self.content(path), before)
        self.assertEqual(self.apply(plan), [(path, "written")])
        self.assertEqual(self.content(path), good)

    def test_one_failure_does_not_stop_the_others(self):
        paths = [self.put(n, jpeg(SHOWN)) for n in ("a.jpg", "b.jpg", "c.jpg")]
        plan = self.plan(dict.fromkeys(paths, FAST))
        os.remove(f"{ROOT}/b.jpg")
        self.assertEqual([s for _, s in self.apply(plan)], ["written", "failed", "written"])

    def test_a_photo_changed_since_the_plan_is_refused(self):
        for other in (jpeg("2015-06-20T10:20:31"), jpeg(SHOWN).replace(SCAN, SCAN[::-1])):
            path = self.put("a.jpg", jpeg(SHOWN))
            plan = self.plan({path: FAST})
            os.remove(f"{ROOT}/{path}")
            self.put(path, other)
            self.assertEqual(self.apply(plan), [(path, "failed")])
            self.assertEqual(self.content(path), other)
            os.remove(f"{ROOT}/{path}")

    def test_the_file_stays_the_same_file(self):
        """A sync client takes a replaced file for a new one."""
        path = self.put("a.jpg", jpeg(SHOWN))
        plan, inode = self.plan({path: FAST}), os.stat(f"{ROOT}/{path}").st_ino
        self.apply(plan)
        self.assertEqual(os.stat(f"{ROOT}/{path}").st_ino, inode)
        self.assertEqual(os.listdir(ROOT), ["a.jpg"])

    def test_an_online_only_file_is_not_opened(self):
        """What happened: a look at some photos downloaded 1.7 GB."""
        path = self.put("a.jpg", jpeg(SHOWN))
        plan = self.plan({path: FAST})
        self.away.add(f"{ROOT}/{path}")
        calls = self.calls
        with mock.patch("builtins.open", side_effect=AssertionError("opened")):
            with self.assertRaisesRegex(Failed, "online only"):
                self.plan({path: FAST})
            self.assertEqual(self.apply(plan), [(path, "failed")])
        self.assertEqual(self.calls, calls)


class Reading(unittest.TestCase):
    def test_shift(self):
        for text, seconds in {"-40d 02:03:04": -(40 * 86400 + 7384), "+1d": 86400, "-00:15:00": -900,
                              "+7d03:30:00": 7 * 86400 + 12600}.items():
            self.assertEqual(datefix.parse_shift(text).total_seconds(), seconds)
        for text in ("", "-", "40d", "-1:2:3", "-1d 5"):
            with self.assertRaises(Failed):
                datefix.parse_shift(text)

    def test_zone(self):
        self.assertEqual(datefix.offset("-03:30"), timedelta(hours=-3, minutes=-30))
        with self.assertRaises(Failed):
            datefix.offset("Berlin")


if __name__ == "__main__":
    unittest.main()
