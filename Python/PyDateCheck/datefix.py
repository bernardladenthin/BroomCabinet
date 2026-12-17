#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The library: gives photos and videos the right capture date, in two steps.

A PLAN holds for every file the date it has now and the date it will get. The new date is worked out
ONCE, from the file as it was found. Applying the plan compares each file with it:

  * still as planned     it is written
  * already as wanted    it is left alone, so an interrupted run is simply started again
  * anything else        it is refused

So a shift can never be applied twice. Working the date out again from a file that had been corrected
before is the mistake this split exists for.

EVERY CHANGE IS PROVED BEFORE IT REACHES THE FILE. The new content is made in memory, read again there,
and has to show the new dates, the same picture data and every other date as before. Only then is it
written into the existing file, in place, which a sync client sees as a change and not as a new file.

A file that is online only is refused, because reading it would download it.
"""
from __future__ import annotations

import json
import os
import re
import struct
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from datecheck import Failed, online_only, parse_taken

JPEG = {".jpg", ".jpeg"}
QUICKTIME = {".mp4", ".mov", ".m4v", ".3gp"}
DIGEST = "File:ImageDataHash"
TAKEN = "ExifIFD:DateTimeOriginal"
EXIF_DATES = {0x9003: TAKEN, 0x9004: "ExifIFD:CreateDate"}
VIDEO_DATE = re.compile(r"(QuickTime:(Create|Modify)Date|Track\d+:(Track|Media)(Create|Modify)Date)$")
A_DATE = re.compile(r"(?!System:|File:|Composite:|ExifTool:|ICC)[^:]+:.*(Date|Time)")
SHIFT = re.compile(r"([+-])(?:(\d+)d)?\s*(?:(\d+):(\d\d):(\d\d))?$")
ZONE = re.compile(r"[+-][01]\d:[0-5]\d$")


@dataclass
class Outcome:
    path: str
    state: str                       # "written", "already" or "failed"
    why: str = ""


def parse_shift(text: str) -> timedelta:
    """'-40d 02:03:04': the sign covers days and time, as `offset` does in the hints file."""
    m = SHIFT.match(text.strip())
    if not m or not (m[2] or m[3]):
        raise Failed(f"not a shift such as '-40d 02:03:04': {text!r}")
    days, *clock = (int(g or 0) for g in m.groups()[1:])
    shift = timedelta(days=days, hours=clock[0], minutes=clock[1], seconds=clock[2])
    return -shift if m[1] == "-" else shift


def offset(zone: str) -> timedelta:
    if not ZONE.match(zone):
        raise Failed(f"not a time zone such as +01:00: {zone!r}")
    return timedelta(hours=int(zone[1:3]), minutes=int(zone[4:])) * (-1 if zone[0] == "-" else 1)


def local_zone(taken: datetime) -> str:
    return taken.astimezone().isoformat()[-6:]


def extension(path: str) -> str:
    return os.path.splitext(path)[1].lower()


def run_exiftool(exiftool: str, options: list[str], data: bytes) -> tuple[int, bytes, str]:
    """(exit code, output, errors). The file goes in and out through pipes: ExifTool never touches one itself."""
    run = subprocess.run([exiftool, *options, "-"], input=data, capture_output=True)
    return run.returncode, run.stdout, run.stderr.decode("utf-8", "replace").strip()


def read_dates(exiftool: str, data: bytes) -> dict[str, str]:
    """Every date and time in the file, and the digest of its picture data."""
    _, out, errors = run_exiftool(exiftool, ["-json", "-G1", "-a", "-time:all", "-ImageDataHash",
                                             "-api", "requesttags=imagedatahash"], data)
    try:
        row = json.loads(out.decode("utf-8", "replace"))[0]
    except (ValueError, IndexError):
        raise Failed(f"not readable: {errors}") from None
    return {k: str(v) for k, v in row.items() if k == DIGEST or A_DATE.match(k)}


def wanted(path: str, taken: datetime, zone: str, before: dict[str, str]) -> dict[str, str]:
    """The date fields of this kind of file and what they have to say."""
    text = taken.strftime("%Y:%m:%d %H:%M:%S")
    if extension(path) in JPEG:
        return {TAKEN: text, "ExifIFD:CreateDate": text, "XMP-xmp:CreateDate": text + zone,
                "XMP-photoshop:DateCreated": text, "IPTC:DateCreated": text[:10], "IPTC:TimeCreated": text[11:] + zone}
    utc = (taken - offset(zone)).strftime("%Y:%m:%d %H:%M:%S")      # a video stores UTC
    return {k: utc for k in before if VIDEO_DATE.match(k)}


def taken_of(path: str, dates: dict[str, str], zone: str | None) -> datetime | None:
    if extension(path) in JPEG:
        return parse_taken(dates.get(TAKEN))
    utc = parse_taken(dates.get("QuickTime:CreateDate"))
    if not utc:
        return None
    return utc + offset(zone) if zone else utc.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def load(root: str, path: str) -> bytes:
    full = os.path.join(root, path)
    if online_only(os.stat(full)):
        raise Failed("online only: reading it would download it")
    with open(full, "rb") as f:
        return f.read()


# ---------------------------------------------------------------- the plan

def make_plan(root: str, changes: dict[str, datetime | timedelta], exiftool: str, zone: str | None = None) -> dict:
    """changes: for each path, relative to root, its date or how far its date is moved.
    zone: of the place where it was taken, such as +01:00; None is this computer's. Writes nothing."""
    if zone:
        offset(zone)                 # a wrong one must not end up in a photo
    files = []
    for path, change in changes.items():
        try:
            if extension(path) not in JPEG | QUICKTIME:
                raise Failed("dates in this kind of file are not supported")
            before = read_dates(exiftool, load(root, path))
            if DIGEST not in before:
                raise Failed("ExifTool gives no digest of the picture data, so nothing could be proved")
            if isinstance(change, timedelta):
                old = taken_of(path, before, zone)
                if not old:
                    raise Failed("has no capture date that could be moved")
                change = old + change
            here = zone or local_zone(change)
            if not wanted(path, change, here, before):
                raise Failed("has no date fields to write")
        except (Failed, OSError) as e:
            raise Failed(f"{path}: {e}") from None
        files.append({"path": path, "taken": change.isoformat(), "zone": here, "before": before})
    return {"format": 1, "root": root, "files": files}


def save_plan(path: str, plan: dict) -> None:
    """Never over an existing plan: it holds the dates as they were before."""
    try:
        with open(path, "x", encoding="utf-8", newline="\n") as f:
            json.dump(plan, f, ensure_ascii=False, indent=1)
    except FileExistsError:
        raise Failed(f"{path} exists. Apply it, or choose another name: "
                     "a new plan would start from dates that may have been corrected already") from None


def read_plan(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            plan = json.load(f)
        if plan.get("format") != 1:
            raise ValueError("expected \"format\": 1")
        return plan
    except (OSError, ValueError, AttributeError) as e:
        raise Failed(f"plan: {e}") from None


# ---------------------------------------------------------------- writing

def patch_exif(data: bytes, text: str) -> bytes:
    """Overwrites the two capture dates where they stand and nothing else.

    For files with a damaged EXIF entry, which ExifTool refuses to rewrite.
    """
    start = data.find(b"Exif\0\0", 0, 1 << 16) + 6
    order = {b"II": "<", b"MM": ">"}.get(data[start:start + 2])
    if start < 6 or not order:
        raise Failed("no EXIF block to patch")

    def entries(at: int) -> dict[int, tuple[int, int, int]]:
        count, = struct.unpack_from(order + "H", data, start + at)
        rows = (struct.unpack_from(order + "HHII", data, start + at + 2 + 12 * i) for i in range(count))
        return {tag: rest for tag, *rest in rows}

    out = bytearray(data)
    try:
        first, = struct.unpack_from(order + "I", data, start + 4)
        exif = entries(entries(first)[0x8769][2])
        for tag in EXIF_DATES:
            kind, length, at = exif[tag]
            if (kind, length) != (2, 20):
                raise Failed("the capture date is stored in an unusual way")
            out[start + at:start + at + 19] = text.encode("ascii")
    except (KeyError, struct.error):
        raise Failed("no capture date to patch") from None
    if len(out) != len(data):
        raise Failed("the EXIF block is cut off")
    return bytes(out)


def rewrite(exiftool: str, data: bytes, fields: dict[str, str]) -> bytes:
    """The file with these fields. It is not checked here."""
    def write(fields: dict[str, str], *options: str) -> tuple[bytes, str]:
        code, out, errors = run_exiftool(
            exiftool, [*options, *(f"-{k}={v}" for k, v in fields.items()), "-o", "-"], data)
        return b"" if code else out, errors      # a failed run still puts out the first bytes

    new, errors = write(fields)
    if not new:
        new, _ = write(fields, "-m")             # minor errors, such as a tag twice in an XMP block
    if not new and TAKEN in fields:
        data = patch_exif(data, fields[TAKEN])
        new, errors = write({k: v for k, v in fields.items() if k not in EXIF_DATES.values()})
    if not new:
        raise Failed(f"ExifTool wrote nothing: {errors}")
    return new


def prove(before: dict[str, str], after: dict[str, str], fields: dict[str, str]) -> None:
    for key, value in {**before, **fields}.items():
        if after.get(key) != value:
            raise Failed(f"nothing was written: {key} would be {after.get(key)!r} instead of {value!r}")


def apply_file(root: str, step: dict, exiftool: str) -> Outcome:
    path, before = step["path"], step["before"]
    try:
        fields = wanted(path, datetime.fromisoformat(step["taken"]), step["zone"], before)
        data = load(root, path)
        now = read_dates(exiftool, data)
        if now.get(DIGEST) == before[DIGEST] and all(now.get(k) == v for k, v in fields.items()):
            return Outcome(path, "already")
        if now != before:
            raise Failed("changed since the plan was made")
        new = rewrite(exiftool, data, fields)
        prove(before, read_dates(exiftool, new), fields)
        with open(os.path.join(root, path), "r+b") as f:
            f.write(new)
            f.truncate()
        if load(root, path) != new:
            raise Failed("the file does not hold what was written to it")
    except (Failed, OSError) as e:
        return Outcome(path, "failed", str(e))
    return Outcome(path, "written")


def apply_plan(plan: dict, exiftool: str, progress=lambda outcome: None) -> list[Outcome]:
    out = []
    for step in plan["files"]:
        out.append(apply_file(plan["root"], step, exiftool))
        progress(out[-1])
    return out
