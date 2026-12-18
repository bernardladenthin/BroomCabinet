#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The library: compares the capture dates of a photo collection with what is known about its cameras.

A wrong camera clock leaves a perfectly valid date, so no single photo shows the mistake. It shows
only next to something else: the date in the folder name, the date in the file name, the years the
camera was in use, the photos with the neighbouring numbers. This module makes those comparisons.

IT ONLY READS. Nothing in the photo folder is ever written, renamed or moved. Writing is the other
module, datefix.

IT DOES NOT DOWNLOAD. Files a sync client keeps online only are never opened. What an earlier run read
from them stays in the cache and is used; for the others Windows can be asked, which knows the date.

WHAT IS KNOWN LIVES IN THE HINTS FILE, not here: cameras, their periods and counter restarts, known
clock errors, and settled exceptions with their reason. README.md describes the format. The hints
are private by nature; this module is not.
"""
from __future__ import annotations

import base64
import bisect
import json
import os
import re
import subprocess
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

PHOTOS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic", ".gif", ".bmp", ".dng", ".cr2", ".nef",
          ".orf", ".arw", ".webp"}
VIDEOS = {".mp4", ".mov", ".avi", ".m4v", ".3gp", ".mpg", ".mpeg", ".wmv", ".mkv"}

# FILE_ATTRIBUTE_OFFLINE, _RECALL_ON_OPEN, _RECALL_ON_DATA_ACCESS: reading such a file downloads it.
ONLINE_ONLY = 0x1000 | 0x40000 | 0x400000

CHECKS = {
    "undated": "no capture date",
    "placeholder": "a factory date or a date in the future",
    "folder-name": "the folder name holds an impossible date, lies in another year's folder, or is one the "
                   "hints replace",
    "folder-date": "the photo date does not fit the folder name",
    "scan-date": "a scan carries the day it was scanned, not the day of the photo",
    "saved-date": "the only date is the day an editor saved the file, and it does not fit the folder",
    "file-date": "the photo date does not fit the date in the file name",
    "timeline": "the day does not fit the timeline of this event",
    "camera-period": "the date lies outside the years this camera was in use",
    "clock-error": "a known clock error that has not been corrected here",
    "sequence": "the date does not fit the neighbouring picture numbers of the same camera",
    "unreadable": "the metadata could not be read",
    "unknown-camera": "a camera the hints do not know",
}

BY_ITSELF = {"folder-name", "unknown-camera"}        # the finding is the folder or camera, not a photo
FACTORY_DATES = ("1970-01-01", "1980-01-01")
DATE_TAGS = ("EXIF:DateTimeOriginal", "QuickTime:CreateDate", "EXIF:CreateDate",
             "XMP:DateTimeOriginal", "XMP:DateCreated", "XMP:CreateDate")
SAVED_TAG = "XMP:CreateDate"         # an editor writes it when saving; Windows still shows it as "taken"

# 2003-06-10 | 2003-06-10 bis 2003-06-17 | 2003-06-10 bis 17 | 2003-11-00 (day unknown)
FOLDER = re.compile(r"(\d{4})-(\d\d)-(\d\d)(?!\d)"
                    r"(?:\s*(?:bis|to|until|–)\s*(?:(?:(\d{4})-)?(\d\d)-)?(\d\d)(?![\d.:]))?")
FILE_DATE = re.compile(r"(?<!\d)((?:19|20)\d\d)([-_.]?)(0[1-9]|1[0-2])\2(0[1-9]|[12]\d|3[01])(?!\d)")


class Failed(Exception):
    """The run itself cannot go on. The text is for the person who started it."""


class HintsError(Exception):
    """The hints file says something this script does not understand."""


# ---------------------------------------------------------------- hints

@dataclass
class Camera:
    id: str
    models: list[str]
    name: re.Pattern | None
    by_name: bool
    start: date
    end: date
    restarts: list[datetime]
    scanner: bool
    sequence: bool


@dataclass
class ClockError:
    camera: str
    numbers: tuple[int, int] | None
    shown: tuple[datetime, datetime]
    taken: tuple[datetime, datetime]
    text: str


@dataclass
class Rule:
    path: str
    checks: list[str]
    start: date
    end: date
    reason: str
    used: int = 0


@dataclass
class Timeline:
    title: str
    paths: list[str]
    days: list[tuple[date, list[tuple[str, str]]]]   # each day with its first and last file names

    @property
    def span(self) -> tuple[date, date]:
        return min(d for d, _ in self.days), max(d for d, _ in self.days)

    def day_of(self, name: str) -> date | None:
        stem = os.path.splitext(name)[0].lower()
        return next((d for d, files in self.days for a, b in files
                     if len(a) == len(stem) and a <= stem <= b), None)


@dataclass
class Hints:
    cameras: list[Camera] = field(default_factory=list)
    errors: list[ClockError] = field(default_factory=list)
    exceptions: list[Rule] = field(default_factory=list)
    timelines: list[Timeline] = field(default_factory=list)
    skip: list[str] = field(default_factory=list)
    factory: set[date] = field(default_factory=set)
    tolerance: int = 1
    undated_names: list[re.Pattern] = field(default_factory=list)
    renamed: dict[str, str] = field(default_factory=dict)
    facts: dict = field(default_factory=dict)    # for people; no check reads them


def _keys(entry, allowed: str, where: str) -> None:
    # A misspelt key would silently switch a rule off, so it is an error.
    if not isinstance(entry, dict):
        raise HintsError(f"{where}: an object is expected")
    unknown = set(entry) - set(allowed.split())
    if unknown:
        raise HintsError(f"{where}: unknown key {', '.join(sorted(unknown))}")


def _day(text, where: str, default: date) -> date:
    if text is None:
        return default
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise HintsError(f"{where}: {text!r} is not a date like 2003-10-06") from None


def _span(pair, where: str) -> tuple[datetime, datetime]:
    """Two moments, or two days; a day as the end means the whole day."""
    try:
        a, b = pair
        lo = datetime.fromisoformat(a)
        hi = datetime.fromisoformat(b)
    except (TypeError, ValueError):
        raise HintsError(f"{where}: two dates are expected, got {pair!r}") from None
    if len(b) == 10:
        hi += timedelta(days=1, seconds=-1)
    if hi < lo:
        raise HintsError(f"{where}: ends before it starts")
    return lo, hi


def read_hints(path: str) -> Hints:
    try:
        with open(path, encoding="utf-8-sig") as f:
            return parse_hints(json.load(f))
    except (OSError, ValueError, HintsError) as e:
        raise Failed(f"hints: {e}") from None


def parse_hints(data: dict) -> Hints:
    _keys(data, "format note folderToleranceDays factoryDates ignoreFileDates folderNames skip cameras clockErrors clockRight "
                "timelines exceptions facts", "hints")
    if data.get("format") != 1:
        raise HintsError('hints: "format": 1 is expected')
    if not isinstance(data.get("facts", {}), dict):
        raise HintsError("facts: an object is expected")
    h = Hints(skip=[s.strip("/") for s in data.get("skip", [])],
              factory={_day(d, "factoryDates", date.min)
                       for d in (*FACTORY_DATES, *data.get("factoryDates", []))},
              tolerance=data.get("folderToleranceDays", 1),
              renamed={k.lower(): v for k, v in data.get("folderNames", {}).items()},
              facts=data.get("facts", {}))
    try:
        h.undated_names = [re.compile(x, re.IGNORECASE) for x in data.get("ignoreFileDates", [])]
    except re.error as e:
        raise HintsError(f"ignoreFileDates: {e}") from None
    for c in data.get("cameras", []):
        where = f"camera {c.get('id', '?') if isinstance(c, dict) else '?'}"
        _keys(c, "id models name identifyByName owner folder from until counterRestarts scanner "
                 "ignoreSequence note", where)
        if not c.get("id") or any(c["id"] == o.id for o in h.cameras):
            raise HintsError(f"{where}: the id is missing or used twice")
        try:
            name = re.compile(c["name"], re.IGNORECASE) if c.get("name") else None
        except re.error as e:
            raise HintsError(f"{where}: name: {e}") from None
        if name and name.groups != 1:
            raise HintsError(f"{where}: name needs exactly one group, around the picture number")
        h.cameras.append(Camera(
            c["id"], [m.strip().lower() for m in c.get("models", [])], name,
            bool(c.get("identifyByName")),
            _day(c.get("from"), where, date.min), _day(c.get("until"), where, date.max),
            sorted(_span((d, d), where)[0] for d in c.get("counterRestarts", [])),
            bool(c.get("scanner")), not c.get("ignoreSequence")))
    ids = {c.id for c in h.cameras}
    for e in data.get("clockErrors", []):
        where = f"clock error {e.get('log', '') if isinstance(e, dict) else ''}"
        _keys(e, "camera numbers shown taken offset certainty log note", where)
        if e.get("camera") not in ids:
            raise HintsError(f"{where}: unknown camera {e.get('camera')!r}")
        h.errors.append(ClockError(
            e["camera"], tuple(e["numbers"]) if e.get("numbers") else None,
            _span(e.get("shown"), where), _span(e.get("taken"), where), e.get("offset", "")))
    for r in data.get("clockRight", []):   # documentation only, but it must name a real camera
        _keys(r, "camera from until note", "clockRight")
        if r.get("camera") not in ids:
            raise HintsError(f"clockRight: unknown camera {r.get('camera')!r}")
    for t in data.get("timelines", []):
        where = f"timeline {t.get('title', '?') if isinstance(t, dict) else '?'}"
        _keys(t, "title paths days note", where)
        if not t.get("title") or not t.get("paths") or not t.get("days"):
            raise HintsError(f"{where}: title, paths and days are required")
        days = []
        for d in t["days"]:
            _keys(d, "date files what certainty", where)
            files = []
            for pair in d.get("files", []):
                if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(s, str) for s in pair)
                        and len(pair[0]) == len(pair[1]) and pair[0].lower() <= pair[1].lower()):
                    raise HintsError(f"{where}: {pair!r} is not a first and last file name of equal length")
                files.append((pair[0].lower(), pair[1].lower()))
            if not d.get("date"):
                raise HintsError(f"{where}: a day without a date")
            days.append((_day(d["date"], where, date.min), files))
        h.timelines.append(Timeline(t["title"], [p.replace("\\", "/").strip("/") for p in t["paths"]], days))
    for x in data.get("exceptions", []):
        where = f"exception {x.get('path', '?') if isinstance(x, dict) else '?'}"
        _keys(x, "path checks dates reason", where)
        if not x.get("path") or not x.get("reason"):
            raise HintsError(f"{where}: path and reason are required")
        checks = x.get("checks") or []
        if not checks or set(checks) - set(CHECKS):
            raise HintsError(f"{where}: checks must name some of {', '.join(CHECKS)}")
        a, b = x.get("dates") or (None, None)
        h.exceptions.append(Rule(x["path"].replace("\\", "/").strip("/"), checks,
                                 _day(a, where, date.min), _day(b, where, date.max), x["reason"]))
    return h


# ---------------------------------------------------------------- photos

@dataclass
class Photo:
    path: str                        # relative to the root, with /
    size: int = 0
    mtime: int = 0
    taken: datetime | None = None
    model: str = ""
    saved: bool = False              # the date comes from SAVED_TAG only
    readable: bool = True
    by_os: bool = False              # online only: the date is what the operating system shows

    @property
    def folder(self) -> str:
        return self.path.rpartition("/")[0]

    @property
    def name(self) -> str:
        return self.path.rpartition("/")[2]


def under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def online_only(st: os.stat_result) -> bool:
    """Opening such a file would download it."""
    return bool(getattr(st, "st_file_attributes", 0) & ONLINE_ONLY)


def walk(root: str, skip: list[str]) -> tuple[list[Photo], list[Photo], list[str]]:
    """(local photos, online-only photos, folders). Opens no file."""
    photos, online, folders = [], [], []
    stack = [""]
    while stack:
        rel = stack.pop()
        with os.scandir(os.path.join(root, rel)) as entries:
            for e in entries:
                path = f"{rel}/{e.name}" if rel else e.name
                if any(under(path, s) for s in skip):
                    continue
                if e.is_dir(follow_symlinks=False):
                    folders.append(path)
                    stack.append(path)
                elif os.path.splitext(e.name)[1].lower() in PHOTOS | VIDEOS:
                    st = e.stat(follow_symlinks=False)
                    (online if online_only(st) else photos).append(Photo(path, st.st_size, st.st_mtime_ns))
    photos.sort(key=lambda p: p.path)
    online.sort(key=lambda p: p.path)
    return photos, online, sorted(folders)


def parse_taken(text) -> datetime | None:
    """ExifTool's `2007:05:12 11:24:33[.sss][+02:00]`. The zone is dropped: local time counts."""
    m = re.match(r"(\d{4})[:-](\d\d)[:-](\d\d)(?:[ T](\d\d):(\d\d)(?::(\d\d))?)?", str(text or ""))
    if not m:
        return None
    try:
        return datetime(*(int(g or 0) for g in m.groups()))
    except ValueError:
        return None


def ask_exiftool(exiftool: str, options: list[str], paths: list[str]) -> list[dict]:
    run = subprocess.run([exiftool, "-@", "-"], capture_output=True,
                         input="\n".join(["-charset", "filename=utf8", "-json", *options, *paths]).encode())
    try:
        return json.loads(run.stdout.decode("utf-8", "replace") or "[]")
    except ValueError:
        return []


def read_metadata(root: str, photos: list[Photo], exiftool: str, jobs: int, progress) -> None:
    """Fills taken, model and readable. ExifTool is given read options only."""
    options = ["-G0", "-api", "QuickTimeUTC=1", "-Model", *("-" + t for t in DATE_TAGS)]

    def batch(part: list[Photo]) -> int:
        # -fast2 stops at the picture data. Videos often keep their date behind it.
        fast = [] if os.path.splitext(part[0].path)[1].lower() in VIDEOS else ["-fast2"]
        full = {os.path.join(root, p.path).replace("\\", "/"): p for p in part}
        rows = ask_exiftool(exiftool, [*options, *fast], list(full))
        found = {r.get("SourceFile", "").replace("\\", "/"): r for r in rows}
        for path, p in full.items():
            row = found.get(path)
            p.readable = row is not None
            if row:
                tag, p.taken = next(((k, t) for k in DATE_TAGS if (t := parse_taken(row.get(k)))),
                                    ("", None))
                p.saved = tag == SAVED_TAG
                p.model = str(next((v for k, v in row.items() if k.endswith(":Model")), "")).strip()
        return len(part)

    kinds = ([p for p in photos if (os.path.splitext(p.path)[1].lower() in VIDEOS) == video] for video in (False, True))
    parts = [kind[i:i + 400] for kind in kinds for i in range(0, len(kind), 400)]
    done = 0
    with ThreadPoolExecutor(jobs) as pool:
        for n in pool.map(batch, parts):
            done += n
            progress(f"read {done} of {len(photos)}")


# Asks the Windows shell for the date of files that are online only. The sync client answers from its own
# records, so nothing is opened or downloaded. Paths come in on stdin, dates go out as `index<TAB>date`.
SHELL = r"""
[Console]::InputEncoding = [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$shell = New-Object -ComObject Shell.Application
$i = 0; $at = $null
while ($null -ne ($path = [Console]::In.ReadLine())) {
    $dir = [IO.Path]::GetDirectoryName($path)
    if ($dir -ne $at) { $folder = $shell.NameSpace($dir); $at = $dir }
    $date = $null
    if ($folder -and ($item = $folder.ParseName([IO.Path]::GetFileName($path)))) {
        $date = $item.ExtendedProperty('System.Photo.DateTaken')
        if (-not $date) { $date = $item.ExtendedProperty('System.Media.DateEncoded') }
    }
    $text = if ($date) { $date.ToString('yyyy-MM-ddTHH:mm:ss', [Globalization.CultureInfo]::InvariantCulture) } else { '' }
    [Console]::Out.WriteLine("$i`t$text"); $i++
}
"""
LOCAL_TIME = {".jpg", ".jpeg", ".tif", ".tiff", ".heic", ".dng", ".cr2", ".nef", ".orf", ".arw"}


def shell_time(text: str, name: str) -> datetime | None:
    """Local time from what the shell shows for an online-only file.

    It takes the stored time for UTC less the standard offset of the zone. For photos the stored time
    is local time, for videos and screenshots UTC. Measured with OneDrive; good for the day, do not
    build on the hour.
    """
    if not (taken := parse_taken(text)):
        return None
    taken -= timedelta(seconds=time.timezone)
    if os.path.splitext(name)[1].lower() in LOCAL_TIME:
        return taken
    try:
        return taken.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    except (OSError, OverflowError, ValueError):
        return taken


def ask_shell(paths: list[str]) -> dict[int, str]:
    run = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                          base64.b64encode(SHELL.encode("utf-16-le")).decode()],
                         input="".join(p.replace("/", "\\") + "\n" for p in paths).encode(),
                         capture_output=True)
    rows = (line.split("\t") for line in run.stdout.decode("utf-8", "replace").splitlines())
    return {int(r[0]): r[1].strip() for r in rows if len(r) == 2 and r[0].isdigit()}


def read_online(root: str, photos: list[Photo], jobs: int, progress, save) -> None:
    """Fills taken and by_os of online-only photos. Stops if one of them was downloaded after all."""
    def batch(part: list[Photo]) -> list[Photo]:
        answers = ask_shell([os.path.join(root, p.path) for p in part])
        for i, p in enumerate(part):
            if i in answers:
                p.taken, p.by_os = shell_time(answers[i], p.name), True
        return part

    parts = [photos[i:i + 250] for i in range(0, len(photos), 250)]
    done = 0
    with ThreadPoolExecutor(jobs) as pool:
        for k in range(0, len(parts), jobs):     # in rounds, so a stop loses little and ends soon
            for part in pool.map(batch, parts[k:k + jobs]):
                done += len(part)
                for p in part:
                    if not online_only(os.stat(os.path.join(root, p.path))):
                        raise Failed(f"stopped: {p.path} is no longer online only, so reading dates downloads")
            progress(f"asked for {done} of {len(photos)} online-only files")
            if k // jobs % 10 == 9:
                save()


def load_cache(path: str | None, photos: list[Photo]) -> list[Photo]:
    """Takes over every photo whose size and time are unchanged; returns the others."""
    try:
        with open(path or "", encoding="utf-8") as f:
            known = json.load(f)
    except (OSError, ValueError):
        return photos
    rest = []
    for p in photos:
        row = known.get(p.path)
        # Whole seconds: the finer part does not survive a sync to another computer.
        if row and len(row) in (5, 6) and (row[0], row[1] // 10**9) == (p.size, p.mtime // 10**9):
            p.taken, p.model, p.saved = parse_taken(row[2]), row[3], row[4]
            p.by_os = len(row) == 6
        else:
            rest.append(p)
    return rest


def write_json(path: str, data) -> None:
    """Only if something changed, so that a synced file is not uploaded again for nothing."""
    text = json.dumps(data, ensure_ascii=False, indent=0)
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return
    except (OSError, ValueError):
        pass
    with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def save_cache(path: str, photos: list[Photo]) -> None:
    write_json(path, {p.path: [p.size, p.mtime, p.taken.isoformat() if p.taken else None, p.model, p.saved]
                      + [True] * p.by_os for p in sorted(photos, key=lambda p: p.path) if p.readable})


# ---------------------------------------------------------------- checks

def folder_span(name: str) -> tuple[date, date] | None:
    """The days a folder name covers, None without a date. ValueError for an impossible one."""
    m = FOLDER.match(name)
    if not m:
        return None
    y, mo, d, y2, mo2, d2 = (int(g) if g else 0 for g in m.groups())
    start = date(y, mo or 1, d or 1)
    if not m[6]:
        if d:
            return start, start
        y2, mo2, d2 = y, mo or 12, 0
    y2, mo2 = y2 or y, mo2 or mo
    end = date(y2, mo2, d2) if d2 else date(y2 + mo2 // 12, mo2 % 12 + 1, 1) - timedelta(days=1)
    if end < start:
        raise ValueError(f"{name}: ends before it starts")
    return start, end


def expected_span(folder: str) -> tuple[date, date] | None:
    """From the innermost dated folder, else from a folder that is just a year."""
    parts = folder.split("/")
    for part in reversed(parts):
        try:
            span = folder_span(part)
        except ValueError:
            return None              # reported once, as folder-name
        if span:
            return span
    years = [p for p in parts if re.fullmatch(r"(?:19|20)\d\d", p)]
    return (date(int(years[-1]), 1, 1), date(int(years[-1]), 12, 31)) if years else None


def outside_longest_run(items: list[tuple[int, date]]) -> set[int]:
    """Indexes of the fewest items to drop so that dates never fall while the numbers rise.

    This is the complement of a longest non-decreasing subsequence. It is better than comparing each
    photo with its neighbours, because a whole misdated folder agrees with itself.
    """
    order = sorted(range(len(items)), key=lambda i: items[i])
    tails, tail_index, previous = [], [], {}
    for i in order:
        pos = bisect.bisect_right(tails, items[i][1])
        previous[i] = tail_index[pos - 1] if pos else None
        tails[pos:pos + 1] = [items[i][1]]
        tail_index[pos:pos + 1] = [i]
    keep, i = set(), tail_index[-1] if tail_index else None
    while i is not None:
        keep.add(i)
        i = previous[i]
    return set(range(len(items))) - keep


@dataclass
class Finding:
    check: str
    path: str
    taken: datetime | None
    detail: str = ""


@dataclass
class Result:
    findings: list[Finding] = field(default_factory=list)
    excused: Counter = field(default_factory=Counter)
    states: Counter = field(default_factory=Counter)
    corrected: int = 0


def check(photos: list[Photo], folders: list[str], hints: Hints, today: date | None = None) -> Result:
    today = today or date.today()
    out, raw, passed, unknown = Result(), [], Counter(), Counter()
    slack = timedelta(days=hints.tolerance)
    by_model = {m: c for c in hints.cameras for m in c.models}
    by_name = [c for c in hints.cameras if c.by_name and c.name]
    numbered = defaultdict(list)

    def judge(ok: bool, name: str, p: Photo, detail: str) -> None:
        if ok:
            passed[p.path] += 1
        else:
            raw.append(Finding(name, p.path, p.taken, detail))

    for f in folders:
        own, name = f.partition("/")[0], f.rpartition("/")[2]
        if name.lower() in hints.renamed:
            raw.append(Finding("folder-name", f, None, f"should be {hints.renamed[name.lower()]}"))
        try:
            span = folder_span(name)
        except ValueError:
            raw.append(Finding("folder-name", f, None, "no such date"))
            continue
        if span and re.fullmatch(r"(?:19|20)\d\d", own) and int(own) not in (span[0].year,
                                                                           span[1].year):
            raw.append(Finding("folder-name", f, None, f"lies in {own}"))

    for p in photos:
        if not p.readable:
            raw.append(Finding("unreadable", p.path, None))
            continue
        cam = by_model.get(p.model.lower())
        if not cam and not p.model:
            fits = [c for c in by_name if c.name.match(p.name)]
            cam = fits[0] if len(fits) == 1 else None
        if p.model and not cam:
            unknown[p.model] += 1
        if not p.taken and p.by_os:
            continue                 # the system shows no date, which says little about the file
        if not p.taken:
            raw.append(Finding("undated", p.path, None))
            continue
        day = p.taken.date()
        if day in hints.factory or day > today:
            raw.append(Finding("placeholder", p.path, p.taken))
            continue                 # every other check would only repeat it
        line = next((t for t in hints.timelines if any(under(p.path, x) for x in t.paths)), None)
        span = line.span if line else expected_span(p.folder)
        if span:
            judge(span[0] - slack <= day <= span[1] + slack,
                  "scan-date" if cam and cam.scanner else "saved-date" if p.saved else "folder-date", p,
                  f"{'timeline' if line else 'folder'} says {span[0]}" + (f" to {span[1]}" if span[1] != span[0] else ""))
        due = line.day_of(p.name) if line else None
        if due:
            judge(day == due, "timeline", p, f"{line.title}: {due}")
        m = FILE_DATE.search(p.name)
        if m and not any(x.match(p.name) for x in hints.undated_names):
            try:
                named = date(int(m[1]), int(m[3]), int(m[4]))
            except ValueError:
                named = None
            if named:
                judge(abs(day - named) <= slack, "file-date", p, f"file name says {named}")
        if not cam:
            continue
        if cam.start != date.min or cam.end != date.max:
            judge(cam.start <= day <= cam.end, "camera-period", p, f"{cam.id}: {cam.start} to {cam.end}")
        m = cam.name.match(p.name) if cam.name else None
        number = int(m[1]) if m else None
        for e in hints.errors:
            if e.camera != cam.id or (e.numbers and not (
                    number is not None and e.numbers[0] <= number <= e.numbers[1])):
                continue
            if e.taken[0] <= p.taken <= e.taken[1]:
                out.corrected += 1
                break
            if e.shown[0] <= p.taken <= e.shown[1]:
                raw.append(Finding("clock-error", p.path, p.taken, f"{cam.id}: {e.text} not applied"))
                break
        if number is not None and cam.sequence:
            numbered[cam.id, bisect.bisect_right(cam.restarts, p.taken)].append((number, day, p))

    for (cam_id, _), items in numbered.items():
        wrong = outside_longest_run([(n, d) for n, d, _ in items])
        if len(items) >= 5:
            for i, (_, _, p) in enumerate(items):
                judge(i not in wrong, "sequence", p, cam_id)

    raw += [Finding("unknown-camera", m, None, f"{n} files") for m, n in sorted(unknown.items())]
    flagged = set()
    for f in raw:
        day = f.taken.date() if f.taken else None
        rule = next((x for x in hints.exceptions if f.check in x.checks and under(f.path, x.path)
                     and (day is None or x.start <= day <= x.end)), None)
        if rule:
            rule.used += 1
            out.excused[f.check] += 1
        else:
            out.findings.append(f)
            flagged.add(f.path)
    for p in photos:
        out.states["flagged" if p.path in flagged else
                   "online only and without a date in the system" if not p.taken and p.by_os else
                   "undated" if not p.taken else
                   "confirmed by two or more checks" if passed[p.path] > 1 else
                   "confirmed by one check" if passed[p.path] else
                   "settled by an exception or nothing to compare"] += 1
    return out


# ---------------------------------------------------------------- report

def split_known(result: Result, known: dict[str, list[str]], unseen: set[str]) -> tuple[list[Finding], dict]:
    """(findings that are not known, the known ones that still hold or whose file was not looked at)."""
    now = {(f.check, f.path) for f in result.findings}
    before = {(c, p) for c, ps in known.items() for p in ps}
    new = [f for f in result.findings if (f.check, f.path) not in before]
    kept = {c: [p for p in ps if (c, p) in now or p in unseen] for c, ps in known.items()}
    return new, {c: ps for c, ps in kept.items() if ps}


def as_known(findings: list[Finding]) -> dict[str, list[str]]:
    out = defaultdict(set)
    for f in findings:
        out[f.check].add(f.path)
    return {c: sorted(out[c]) for c in CHECKS if c in out}


def report(result: Result, hints: Hints, unseen: int, total: int, limit: int,
           new: list[Finding] | None = None) -> str:
    """new: the findings not known before; None if no file of known findings is in use."""
    lines = ["# Capture date check", "",
             f"{total} files checked, {unseen} online-only files never looked at.", ""]
    lines += [f"- {n} {state}" for state, n in result.states.most_common()]
    if result.corrected:
        lines.append(f"- {result.corrected} lie where a recorded clock correction put them")
    if result.excused:
        lines.append("- settled by an exception: "
                     + ", ".join(f"{n} {c}" for c, n in result.excused.most_common()))
    if new is None:
        lines += sections(result.findings, limit)
    else:
        lines += ["", f"**{len(new)} new, {len(result.findings) - len(new)} known findings**"]
        lines += sections(new, limit, "new: ")
        if not limit:
            fresh = set(map(id, new))
            lines += sections([f for f in result.findings if id(f) not in fresh], limit, "known: ")
    idle = [x for x in hints.exceptions if not x.used]
    if idle:
        lines += ["", f"## Exceptions that excuse nothing: {len(idle)}", "",
                  "The photos were corrected, moved, or never looked at.", ""]
        lines += [f"- `{x.path}` ({', '.join(x.checks)}): {x.reason}" for x in idle]
    return "\n".join(lines) + "\n"


def sections(findings: list[Finding], limit: int, prefix: str = "") -> list[str]:
    lines = []
    for name, meaning in CHECKS.items():
        groups = defaultdict(list)
        for f in findings:
            if f.check == name:
                groups[f.path if name in BY_ITSELF else f.path.rpartition("/")[0]].append(f)
        if not groups:
            continue
        count = sum(map(len, groups.values()))
        lines += ["", f"## {prefix}{name}: {count}" + ("" if name in BY_ITSELF else f" in {len(groups)} folders"),
                  "", meaning[0].upper() + meaning[1:] + ".", ""]
        ranked = sorted(groups.items(), key=lambda g: (-len(g[1]), g[0]))
        for folder, found in ranked[:limit or None]:
            days = sorted(str(f.taken.date()) for f in found if f.taken)
            seen = "" if not days else f", {days[0]}" + (f" to {days[-1]}" if days[-1] != days[0] else "")
            details = sorted({f.detail for f in found if f.detail})
            lines.append("- " + ("" if name in BY_ITSELF else f"{len(found)} × ") + f"`{folder or '.'}`{seen}"
                         + (f" — {'; '.join(details[:2])}" if details else "")
                         + ("" if name in BY_ITSELF else f" (`{found[0].path.rpartition('/')[2]}`)"))
        if limit and len(ranked) > limit:
            lines.append(f"- … and {len(ranked) - limit} more")
    return lines


# ---------------------------------------------------------------- a whole run

@dataclass
class Scan:
    photos: list[Photo]              # looked at, now or in an earlier run
    unseen: list[Photo]              # online only and never looked at
    folders: list[str]


def scan(root: str, hints: Hints, exiftool: str, cache: str | None = None, online: int | None = None,
         jobs: int = 4, progress=lambda text: None) -> Scan:
    """Reads what changed since the cache was written. online: ask Windows about files that are online
    only, at most that many, 0 = all."""
    photos, away, folders = walk(root, hints.skip)
    todo = load_cache(cache, photos) + [p for p in photos if p.by_os]    # those are local now: read them
    for p in todo:
        p.by_os = False
    unseen = load_cache(cache, away)

    def looked_at() -> list[Photo]:
        missing = set(map(id, unseen))
        return photos + [p for p in away if id(p) not in missing or p.by_os]

    if todo:
        read_metadata(root, todo, exiftool, max(1, jobs), progress)
        if not any(p.readable for p in todo):
            raise Failed("ExifTool returned nothing")
    if online is not None and unseen:
        read_online(root, unseen[:online or None], max(1, jobs), progress,
                    lambda: cache and save_cache(cache, looked_at()))
    seen = looked_at()
    if cache:
        save_cache(cache, seen)
    return Scan(seen, [p for p in unseen if not p.by_os], folders)


def read_known(path: str) -> dict[str, list[str]]:
    try:
        with open(path, encoding="utf-8") as f:
            known = json.load(f)
        if not isinstance(known, dict) or not all(isinstance(v, list) for v in known.values()):
            raise ValueError("an object of lists is expected")
    except (OSError, ValueError) as e:
        raise Failed(f"known findings: {e}") from None
    return known
