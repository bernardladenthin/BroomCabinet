#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

r"""Finds photos whose capture date is wrong, and corrects the dates in two steps.

    python pydatecheck.py check D:\data\photos --hints D:\data\hints.json
    python pydatecheck.py plan  D:\data\photos "2015/Trip" --match "IMG_0\d{3}" --shift=-40d02:03:04 --out D:\data\trip.json
    python pydatecheck.py apply D:\data\trip.json

check only reads. plan writes nothing but the plan. apply writes the dates of the plan into the photos;
interrupted, it is simply started again. The work is done by datecheck.py and datefix.py.

Exit code: 0 nothing to report, 1 findings or files that could not be written, 2 the run itself failed.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from collections import Counter
from datetime import datetime

import datecheck
import datefix
from datecheck import Failed


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Finds and corrects wrong capture dates of photos.")
    sub = ap.add_subparsers(dest="command", required=True)

    def command(name: str, text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=text, description=text)
        p.add_argument("--exiftool", default="exiftool", help="path of ExifTool (default: from PATH)")
        return p

    p = command("check", "compare the dates with folder names, file names, cameras and picture numbers; only reads")
    p.add_argument("root", help="the photo folder")
    p.add_argument("--hints", required=True, help="JSON file with cameras, clock errors, exceptions")
    p.add_argument("--only", action="append", default=[], metavar="FOLDER",
                   help="report only below this folder, relative to root; repeatable")
    p.add_argument("--report", help="also write the full report to this Markdown file")
    p.add_argument("--cache", help="keep read metadata here, so the next run reads only changed files")
    p.add_argument("--online", type=int, nargs="?", const=0, metavar="N",
                   help="also check files that are online only, by the date Windows shows; nothing is downloaded. "
                        "N: ask for at most N files not known yet")
    p.add_argument("--known", metavar="FILE",
                   help="JSON file of known findings: only new ones count. What was corrected leaves it")
    p.add_argument("--accept", action="store_true", help="write all findings of this run to the --known file")
    p.add_argument("--limit", type=int, default=20, help="folders per check on screen, 0 = all")
    p.add_argument("--jobs", type=int, default=4, help="ExifTool processes at once")

    p = command("plan", "work out new dates and show them; writes only the plan")
    p.add_argument("root", help="the photo folder")
    p.add_argument("paths", nargs="+", help="files or folders (without their subfolders), relative to root")
    p.add_argument("--match", default="", metavar="REGEX", help="only files whose name starts with this pattern")
    how = p.add_mutually_exclusive_group(required=True)
    how.add_argument("--shift", help="how far the clock has to be moved, as --shift=-40d02:03:04")
    how.add_argument("--to", help="the date itself, as \"2015-05-12 12:30:00\"")
    p.add_argument("--zone", help="time zone of the place, as --zone=+01:00 (default: this computer's)")
    p.add_argument("--out", required=True, help="the plan, a JSON file that does not exist yet")

    p = command("apply", "write the dates of a plan; files that have them already are left alone")
    p.add_argument("plan", help="the file made by plan")
    return ap


def outside(root: str, *paths: str | None) -> None:
    top = os.path.realpath(root)
    for path in filter(None, paths):
        try:
            if os.path.commonpath([os.path.realpath(path), top]) == top:
                raise Failed(f"{path} lies inside the photo folder")
        except ValueError:           # another drive
            pass


def cmd_check(a: argparse.Namespace, exiftool: str) -> int:
    if a.accept and not a.known:
        raise Failed("--accept needs --known")
    if a.accept and a.only:
        raise Failed("--accept needs a run over everything, not --only")
    if a.online is not None and os.name != "nt":
        raise Failed("--online asks Windows and works only there")
    outside(a.root, a.report, a.cache, a.known)
    if a.known and not a.accept and not os.path.exists(a.known):
        raise Failed(f"no such file: {a.known}; --accept makes it")
    hints = datecheck.read_hints(a.hints)
    known = datecheck.read_known(a.known) if a.known and not a.accept else None
    scan = datecheck.scan(a.root, hints, exiftool, a.cache, a.online, a.jobs, lambda t: print(t, file=sys.stderr))
    result = datecheck.check(scan.photos, scan.folders, hints)
    if a.only:                       # checked as a whole first: numbers need their neighbours
        wanted = [o.replace("\\", "/").strip("/") for o in a.only]
        result.findings = [f for f in result.findings if any(datecheck.under(f.path, w) for w in wanted)]
    new = None
    if a.accept:
        new, known = [], datecheck.as_known(result.findings)
    elif known is not None:
        new, known = datecheck.split_known(result, known, {p.path for p in scan.unseen})
    if known is not None and not a.only:
        datecheck.write_json(a.known, known)
    counts = len(scan.unseen), len(scan.photos)
    if a.report:
        with open(a.report, "w", encoding="utf-8", newline="\n") as f:
            f.write(datecheck.report(result, hints, *counts, 0, new))
    print(datecheck.report(result, hints, *counts, a.limit, new))
    return 1 if (result.findings if new is None else new) else 0


def chosen(root: str, paths: list[str], match: str) -> list[str]:
    try:
        pattern = re.compile(match, re.IGNORECASE)
    except re.error as e:
        raise Failed(f"--match: {e}") from None
    out = []
    for path in (p.replace("\\", "/").strip("/") for p in paths):
        full = os.path.join(root, path)
        if os.path.isdir(full):
            out += [f"{path}/{n}".removeprefix("./") for n in sorted(os.listdir(full)) if os.path.isfile(os.path.join(full, n))]
        elif os.path.isfile(full):
            out.append(path)
        else:
            raise Failed(f"no such file or folder: {path}")
    out = list(dict.fromkeys(p for p in out if pattern.match(p.rpartition("/")[2])))
    if not out:
        raise Failed("no file was chosen")
    return out


def cmd_plan(a: argparse.Namespace, exiftool: str) -> int:
    outside(a.root, a.out)
    try:
        change = datefix.parse_shift(a.shift) if a.shift else datetime.fromisoformat(a.to)
    except ValueError:
        raise Failed(f"--to: not a date such as 2015-05-12 12:30:00: {a.to!r}") from None
    plan = datefix.make_plan(os.path.abspath(a.root), dict.fromkeys(chosen(a.root, a.paths, a.match), change),
                             exiftool, a.zone)
    datefix.save_plan(a.out, plan)
    for step in plan["files"]:
        old = datefix.taken_of(step["path"], step["before"], step["zone"])
        print(f"{str(old or 'no date'):<19} -> {step['taken'].replace('T', ' ')} {step['zone']}  {step['path']}")
    print(f"{len(plan['files'])} files, nothing written yet. Next: apply {a.out}")
    return 0


def cmd_apply(a: argparse.Namespace, exiftool: str) -> int:
    def tell(o: datefix.Outcome) -> None:
        if o.state == "failed":
            print(f"FAILED  {o.path}: {o.why}")
    states = Counter(o.state for o in datefix.apply_plan(datefix.read_plan(a.plan), exiftool, tell))
    print(", ".join(f"{states[s]} {s}" for s in ("written", "already", "failed")))
    return 1 if states["failed"] else 0


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        if "root" in a and not os.path.isdir(a.root):
            raise Failed(f"no such folder: {a.root}")
        exiftool = shutil.which(a.exiftool)
        if not exiftool:
            raise Failed(f"ExifTool not found: {a.exiftool}")
        return {"check": cmd_check, "plan": cmd_plan, "apply": cmd_apply}[a.command](a, exiftool)
    except Failed as e:
        print(f"pydatecheck: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
