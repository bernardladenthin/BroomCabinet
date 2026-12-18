#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The checks of datecheck on made-up photos. Standard library only: python datecheck_test.py"""
import json
import os
import unittest
from collections import Counter
from datetime import date, datetime
from types import SimpleNamespace
from unittest import mock

import datecheck as dc

HERE = os.path.dirname(os.path.abspath(__file__))
TODAY = date(2020, 1, 1)
CAMERA = {"id": "cam", "models": ["Model X"], "name": r"IMG_(\d{4})", "from": "2005-01-01",
          "until": "2012-12-31"}


def photo(path, taken=None, model="Model X", **more):
    return dc.Photo(path, taken=datetime.fromisoformat(taken) if taken else None, model=model, **more)


def run(photos, folders=(), **hints):
    h = dc.parse_hints({"format": 1, "cameras": [CAMERA], **hints})
    return dc.check(list(photos), list(folders), h, TODAY)


def found(result):
    return sorted((f.check, f.path) for f in result.findings)


class FolderNames(unittest.TestCase):
    def test_spans(self):
        for name, start, end in (
                ("2003-10-06 Party", (2003, 10, 6), (2003, 10, 6)),
                ("2003-06-10 bis 17 Trip", (2003, 6, 10), (2003, 6, 17)),
                ("2003-04-28 to 05-03 Trip", (2003, 4, 28), (2003, 5, 3)),
                ("2009-12-30 bis 2010-01-02 Trip", (2009, 12, 30), (2010, 1, 2)),
                ("2003-11-00 Fog", (2003, 11, 1), (2003, 11, 30)),
                ("2003-00-00 Various", (2003, 1, 1), (2003, 12, 31)),
                ("2003-02-00 bis 2003-03-00 Snow", (2003, 2, 1), (2003, 3, 31)),
                ("2003-01-22 bis 11.45 Uhr", (2003, 1, 22), (2003, 1, 22))):
            self.assertEqual(dc.folder_span(name), (date(*start), date(*end)), name)
        self.assertIsNone(dc.folder_span("Various"))

    def test_impossible_date_and_wrong_year_folder(self):
        r = run([], ["2003", "2003/2003-06-31 Garden", "2004/2003-05-05 Lake", "2003/2003-05-05 Lake",
                     "2010/2009-12-30 bis 2010-01-02 Trip"])
        self.assertEqual(found(r), [("folder-name", "2003/2003-06-31 Garden"),
                                    ("folder-name", "2004/2003-05-05 Lake")])


    def test_replaced_folder_name(self):
        r = run([], ["2003", "2003/2003-05-05 Lake/Sam", "2003/Sammy"], folderNames={"sam": "Samuel"})
        self.assertEqual(found(r), [("folder-name", "2003/2003-05-05 Lake/Sam")])


class PhotoChecks(unittest.TestCase):
    def test_unknown_camera_is_one_finding(self):
        r = run([photo("a.jpg", "2010-01-01T00:00:00", "Other"), photo("b.jpg", "2010-01-01T00:00:00", "Other")])
        self.assertEqual([(f.check, f.path, f.detail) for f in r.findings],
                         [("unknown-camera", "Other", "2 files")])

    def test_shell_time(self):
        with mock.patch.object(dc.time, "timezone", -3600):
            self.assertEqual(dc.shell_time("2023-06-01T16:25:16", "a.JPG"), datetime(2023, 6, 1, 17, 25, 16))
            video = dc.shell_time("2023-06-01T16:25:16", "a.mp4")
            self.assertEqual(video, datetime.fromtimestamp(1685640316))
        self.assertIsNone(dc.shell_time("", "a.jpg"))

    def test_no_date_in_the_system_is_no_finding(self):
        self.assertEqual(found(run([photo("2010/a.jpg", None, "", by_os=True)])), [])

    def test_folder_date_allows_the_evening_before(self):
        r = run([photo("2009/2009-10-12 Garden/a.jpg", "2009-10-11T22:00:00"),
                 photo("2009/2009-09-12 Garden/b.jpg", "2009-10-12T12:00:00")])
        self.assertEqual(found(r), [("folder-date", "2009/2009-09-12 Garden/b.jpg")])

    def test_timeline_replaces_the_folder_date_and_checks_the_day(self):
        line = {"title": "Sea", "paths": ["2004/2004-08-10 Sea"], "days": [
            {"date": "2004-08-07", "files": [["IMG_0001", "IMG_0005"]]},
            {"date": "2004-08-15", "files": [["IMG_0010", "IMG_0019"], ["Boat", "Boat"]], "what": "Boat trip"}]}
        f = "2004/2004-08-10 Sea/"
        r = run([photo(f + "IMG_0003.JPG", "2004-08-07T10:00:00", ""),
                 photo(f + "img_0012.jpg", "2004-08-15T10:00:00", ""),
                 photo(f + "IMG_0013.jpg", "2004-08-14T10:00:00", ""),
                 photo(f + "IMG_0012 (1).jpg", "2004-08-13T10:00:00", ""),
                 photo(f + "Boat.jpg", "2004-08-25T10:00:00", "")], timelines=[line])
        self.assertEqual(found(r), [("folder-date", f + "Boat.jpg"), ("timeline", f + "Boat.jpg"),
                                    ("timeline", f + "IMG_0013.jpg")])
        for bad in ({**line, "days": []}, {**line, "path": "x"},
                    {**line, "days": [{"files": []}]},
                    {**line, "days": [{"date": "2004-08-15", "files": [["IMG_2", "IMG_10"]]}]}):
            with self.assertRaises(dc.HintsError):
                run([], timelines=[bad])

    def test_year_folder_is_enough(self):
        r = run([photo("2010/Various/a.jpg", "2011-06-01T00:00:00")])
        self.assertEqual(found(r), [("folder-date", "2010/Various/a.jpg")])

    def test_undated_placeholder_and_unreadable(self):
        r = run([photo("a.jpg"), photo("b.jpg", "1970-01-01T01:00:00"),
                 photo("c.jpg", "2050-01-01T00:00:00"), photo("d.jpg", readable=False)])
        self.assertEqual(found(r), [("placeholder", "b.jpg"), ("placeholder", "c.jpg"),
                                    ("undated", "a.jpg"), ("unreadable", "d.jpg")])

    def test_saved_and_scanned_are_named_as_such(self):
        scanner = {"id": "scan", "models": ["Scanner 1"], "scanner": True}
        r = run([photo("2004/2004-08-10 Sea/a.jpg", "2013-05-06T09:00:00", "", saved=True),
                 photo("2004/2004-08-10 Sea/b.jpg", "2011-01-21T09:00:00", "Scanner 1")],
                cameras=[scanner])
        self.assertEqual([c for c, _ in found(r)], ["saved-date", "scan-date"])

    def test_file_name_date(self):
        photos = [photo("IMG_20030524_1.jpg", "2003-05-12T10:00:00", ""),
                  photo("2003-05-24 x.jpg", "2003-05-24T10:00:00", ""),
                  photo("Video_20030601_1.mp4", "2003-05-12T10:00:00", ""),
                  photo("1234567890123.jpg", "2003-05-12T10:00:00", "")]
        self.assertEqual(found(run(photos, ignoreFileDates=["Video_"])),
                         [("file-date", "IMG_20030524_1.jpg")])
        self.assertEqual(len(found(run(photos))), 2)

    def test_camera_period_and_unknown_camera(self):
        r = run([photo("a.jpg", "2004-01-01T00:00:00"), photo("b.jpg", "2004-01-01T00:00:00", "Other")])
        self.assertEqual(found(r), [("camera-period", "a.jpg"), ("unknown-camera", "Other")])

    def test_camera_by_name_only_without_a_model(self):
        cam = {**CAMERA, "identifyByName": True}
        r = run([photo("IMG_0001.jpg", "2004-01-01T00:00:00", ""),
                 photo("IMG_0002.jpg", "2004-01-01T00:00:00", "Other")], cameras=[cam])
        self.assertEqual(found(r), [("camera-period", "IMG_0001.jpg"), ("unknown-camera", "Other")])

    def test_known_clock_error(self):
        error = {"camera": "cam", "numbers": [10, 20], "shown": ["2007-03-02", "2007-03-02"],
                 "taken": ["2007-04-01", "2007-04-01"], "offset": "+30d"}
        r = run([photo("IMG_0010.jpg", "2007-03-02T13:00:00"), photo("IMG_0011.jpg", "2007-04-01T13:00:00"),
                 photo("IMG_0030.jpg", "2007-03-02T13:00:00")], clockErrors=[error])
        self.assertEqual(found(r), [("clock-error", "IMG_0010.jpg")])
        self.assertEqual(r.corrected, 1)


class Sequence(unittest.TestCase):
    def photos(self, *days):
        return [photo(f"IMG_{i:04}.jpg", f"2010-{d}T12:00:00") for i, d in enumerate(days, 1)]

    def test_one_photo_out_of_line(self):
        r = run(self.photos("03-01", "03-02", "01-24", "03-03", "03-04", "03-05"))
        self.assertEqual(found(r), [("sequence", "IMG_0003.jpg")])

    def test_a_whole_misdated_folder_is_found_not_only_its_edges(self):
        r = run(self.photos(*["02-01"] * 4, *["01-24"] * 3, *["03-01"] * 4))
        self.assertEqual([p for _, p in found(r)], ["IMG_0005.jpg", "IMG_0006.jpg", "IMG_0007.jpg"])

    def test_counter_restart(self):
        photos = [photo(f"a/IMG_{i:04}.jpg", f"2010-03-0{i}T12:00:00") for i in range(1, 8)] \
            + [photo(f"b/IMG_{i:04}.jpg", f"2010-05-0{i}T12:00:00") for i in range(1, 8)]
        self.assertTrue(found(run(photos)))
        self.assertEqual(found(run(photos, cameras=[{**CAMERA, "counterRestarts": ["2010-05-01"]}])), [])

    def test_against_brute_force(self):
        import itertools
        import random
        rng = random.Random(1)
        for _ in range(200):
            items = [(rng.randrange(6), date(2010, 1, rng.randrange(1, 7))) for _ in range(7)]
            best = max(len(c) for n in range(8) for c in itertools.combinations(sorted(items), n)
                       if all(a[1] <= b[1] for a, b in itertools.pairwise(c)))
            self.assertEqual(len(items) - len(dc.outside_longest_run(items)), best)


class Exceptions(unittest.TestCase):
    def test_bound_to_path_check_and_dates(self):
        rule = {"path": "2011/2011-02-08 Paint", "checks": ["folder-date"],
                "dates": ["2011-03-15", "2011-03-15"], "reason": "the finished room"}
        r = run([photo("2011/2011-02-08 Paint/a.jpg", "2011-03-15T12:00:00"),
                 photo("2011/2011-02-08 Paint/b.jpg", "2011-04-20T12:00:00"),
                 photo("2011/2011-02-08 Painting/c.jpg", "2011-03-15T12:00:00")], exceptions=[rule])
        self.assertEqual([p for _, p in found(r)],
                         ["2011/2011-02-08 Paint/b.jpg", "2011/2011-02-08 Painting/c.jpg"])
        self.assertEqual(r.excused, Counter({"folder-date": 1}))

    def test_an_exception_without_use_is_reported(self):
        h = dc.parse_hints({"format": 1, "exceptions": [
            {"path": "gone", "checks": ["undated"], "reason": "old"}]})
        text = dc.report(dc.check([], [], h, TODAY), h, 0, 0, 0)
        self.assertIn("excuse nothing: 1", text)


class HintsFile(unittest.TestCase):
    def test_mistakes_are_errors(self):
        for bad in ({}, {"format": 2}, {"format": 1, "camera": []},
                    {"format": 1, "cameras": [{"id": "a", "form": "2001-01-01"}]},
                    {"format": 1, "cameras": [{"id": "a"}, {"id": "a"}]},
                    {"format": 1, "cameras": [{"id": "a", "name": "IMG_"}]},
                    {"format": 1, "cameras": [{"id": "a", "from": "2001-02-30"}]},
                    {"format": 1, "clockErrors": [{"camera": "x"}]},
                    {"format": 1, "ignoreFileDates": ["("]},
                    {"format": 1, "exceptions": [{"path": "a", "checks": ["nope"], "reason": "b"}]},
                    {"format": 1, "exceptions": [{"path": "a", "checks": ["undated"]}]}):
            with self.assertRaises(dc.HintsError, msg=bad):
                dc.parse_hints(bad)

    def test_facts_are_kept_for_people_and_not_read(self):
        facts = {"birthdays": [{"who": "Alex", "date": "1990-05-24"}], "note": "anything"}
        h = dc.parse_hints({"format": 1, "facts": facts})
        self.assertEqual(h.facts, facts)
        for bad in ([], "text", 1):
            with self.assertRaises(dc.HintsError, msg=bad):
                dc.parse_hints({"format": 1, "facts": bad})

    def test_the_example_is_valid(self):
        with open(os.path.join(HERE, "hints.example.json"), encoding="utf-8") as f:
            h = dc.parse_hints(json.load(f))
        self.assertTrue(h.cameras and h.errors and h.exceptions and h.facts)


class OnlineOnly(unittest.TestCase):
    def test_each_of_the_three_attributes_counts(self):
        for bit in (0x1000, 0x40000, 0x400000):
            self.assertTrue(dc.online_only(SimpleNamespace(st_file_attributes=0x20 | bit)))
        self.assertFalse(dc.online_only(SimpleNamespace(st_file_attributes=0x20)))
        self.assertFalse(dc.online_only(SimpleNamespace()))      # not Windows


if __name__ == "__main__":
    unittest.main()
