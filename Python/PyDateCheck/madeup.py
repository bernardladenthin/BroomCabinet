#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""For the tests: photos and videos built in memory, and a file system that exists only there.

No picture is checked in and none is written to the disk. A test builds the file it needs, with the
fields it is about, puts it into the virtual file system (pyfakefs) and runs the real code on it. The
real ExifTool answers: it gets the bytes through a pipe, so it needs no file either.

ExifTool is found by the environment variable EXIFTOOL, else in PATH. If it is missing the tests FAIL.
Skipping them would look like success.
"""
import contextlib
import io
import json
import os
import shutil
import struct
import subprocess
import threading
import unittest
from datetime import datetime, timezone
from unittest import mock

import datecheck
import datefix
import pydatecheck

try:                                 # absent while CI only asks for --help
    from pyfakefs.fake_filesystem_unittest import Patcher
except ImportError:
    Patcher = None

EXIFTOOL = shutil.which(os.environ.get("EXIFTOOL") or "exiftool")
ROOT = "/photos"
SCAN = bytes(range(1, 64))           # stands for the picture; whatever is done to a file, this must survive


# ---------------------------------------------------------------- a photo

def ifd(at: int, entries: list, after: bytes = b"", extra_entry: bytes = b"") -> bytes:
    """One TIFF directory at offset `at`: (tag, type, count, value), long values behind the entries."""
    count = len(entries) + bool(extra_entry)
    free, rows, values = at + 2 + 12 * count + 4, b"", b""
    for tag, kind, number, value in entries:
        if len(value) > 4:
            rows += struct.pack("<HHII", tag, kind, number, free + len(values))
            values += value + b"\0" * (len(value) % 2)
        else:
            rows += struct.pack("<HHI", tag, kind, number) + value.ljust(4, b"\0")
    return struct.pack("<H", count) + rows + extra_entry + b"\0" * 4 + values + after


def ascii_tag(tag: int, text: str) -> tuple:
    return tag, 2, len(text) + 1, text.encode() + b"\0"


def jpeg(taken: str | None = None, model: str = "", modified: str | None = None, damaged: bool = False,
         editor_saved: str | None = None) -> bytes:
    """damaged: the EXIF directory counts one entry too many, as some phones write it.
    editor_saved: an XMP block with the day an editor saved the file."""
    stamp = lambda t: t.replace("-", ":").replace("T", " ")      # noqa: E731
    first = [ascii_tag(0x0110, model)] if model else []
    if modified:
        first.append(ascii_tag(0x0132, stamp(modified)))
    exif = [ascii_tag(t, stamp(taken)) for t in (0x9003, 0x9004)] if taken else []
    blocks = b""
    if first or exif:
        link = [(0x8769, 4, 1, b"\0\0\0\0")] if exif else []
        where = 8 + len(ifd(8, first + link))
        if exif:
            link = [(0x8769, 4, 1, struct.pack("<I", where))]
        garbage = struct.pack("<HHII", 0, 0, 303109, 1) if damaged else b""
        tiff = b"II*\0" + struct.pack("<I", 8) + ifd(8, first + link) + (ifd(where, exif, b"", garbage) if exif else b"")
        blocks += segment(0xE1, b"Exif\0\0" + tiff)
    if editor_saved:
        blocks += segment(0xE1, b"http://ns.adobe.com/xap/1.0/\0" + (
            '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
            f'xmp:CreateDate="{editor_saved}"/></rdf:RDF></x:xmpmeta>').encode())
    size = segment(0xC0, struct.pack(">BHHB3B", 8, 8, 8, 1, 1, 0x11, 0))
    table = segment(0xDB, b"\0" + b"\1" * 64)
    codes = b"".join(segment(0xC4, bytes([kind, 1]) + b"\0" * 15 + b"\0") for kind in (0x00, 0x10))
    return b"\xff\xd8" + blocks + table + size + codes + segment(0xDA, b"\1\1\0\0\x3f\0") + SCAN + b"\xff\xd9"


def segment(marker: int, content: bytes) -> bytes:
    return struct.pack(">BBH", 0xFF, marker, len(content) + 2) + content


# ---------------------------------------------------------------- a video

def atom(kind: bytes, *parts: bytes) -> bytes:
    body = b"".join(parts)
    return struct.pack(">I", len(body) + 8) + kind + body


def movie(taken_utc: str | None, date_first: bool = False) -> bytes:
    """date_first: the index before the picture data. Phones write it behind, which is the default."""
    began = datetime.fromisoformat(taken_utc).replace(tzinfo=timezone.utc).timestamp() if taken_utc else 0
    when = struct.pack(">II", *[int(began) + 2082844800 if taken_utc else 0] * 2)     # seconds since 1904
    matrix = struct.pack(">9I", 1 << 16, 0, 0, 0, 1 << 16, 0, 0, 0, 1 << 30)
    head = atom(b"ftyp", b"isom\0\0\2\0isommp42")

    def index(picture_at: int) -> bytes:
        tables = atom(b"stbl",
                      atom(b"stsd", struct.pack(">II", 0, 1), atom(b"mp4v", b"\0" * 6, struct.pack(">H", 1), b"\0" * 70)),
                      atom(b"stts", struct.pack(">4I", 0, 1, 1, 1000)),
                      atom(b"stsc", struct.pack(">5I", 0, 1, 1, 1, 1)),
                      atom(b"stsz", struct.pack(">4I", 0, 0, 1, len(SCAN))),
                      atom(b"stco", struct.pack(">3I", 0, 1, picture_at)))
        media = atom(b"mdia",
                     atom(b"mdhd", b"\0" * 4, when, struct.pack(">IIHH", 1000, 1000, 0x55C4, 0)),
                     atom(b"hdlr", b"\0" * 8, b"vide", b"\0" * 13),
                     atom(b"minf", atom(b"vmhd", b"\0\0\0\1", b"\0" * 8),
                          atom(b"dinf", atom(b"dref", struct.pack(">II", 0, 1), atom(b"url ", b"\0\0\0\1"))), tables))
        track = atom(b"trak", atom(b"tkhd", b"\0\0\0\7", when, struct.pack(">III", 1, 0, 1000), b"\0" * 16, matrix,
                                   struct.pack(">II", 8 << 16, 8 << 16)), media)
        return atom(b"moov", atom(b"mvhd", b"\0" * 4, when, struct.pack(">IIIH", 1000, 1000, 1 << 16, 256),
                                  b"\0" * 10, matrix, b"\0" * 24, struct.pack(">I", 2)), track)

    picture = atom(b"mdat", SCAN)
    if date_first:
        return head + index(len(head) + len(index(0)) + 8) + picture
    return head + picture + index(len(head) + 8)


def command(*argv: str) -> tuple[int, str]:
    """The command line: exit code and what it printed."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = pydatecheck.main(list(argv))
    return code, out.getvalue() + err.getvalue()


# ---------------------------------------------------------------- the place where they lie

class Virtual(unittest.TestCase):
    """A virtual file system with the folder /photos. Nothing in these tests reaches the disk."""

    def setUp(self):
        if Patcher is None:
            self.fail("pyfakefs is missing: pip install -r requirements-test.txt")
        if not EXIFTOOL:
            self.fail("ExifTool is missing: put it into PATH or name it in EXIFTOOL")
        self.away = set()            # these files are online only
        self.opened = []             # every photo whose content was read
        self.one_at_a_time = threading.Lock()
        self.calls = 0               # how often ExifTool ran
        files = Patcher()
        files.setUp()
        self.addCleanup(files.tearDown)
        self.fs = files.fs
        self.fs.create_dir(ROOT)
        self.swap(datecheck, "ask_exiftool", self.ask_exiftool)
        self.swap(datefix, "run_exiftool", self.run_exiftool)
        for module in (datecheck, datefix):
            self.swap(module, "online_only", lambda st: st.st_ino in {os.stat(p).st_ino for p in self.away})
        self.swap(pydatecheck.shutil, "which", lambda name: EXIFTOOL)

    def swap(self, target, name, value):
        patch = mock.patch.object(target, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    # ---- files
    def put(self, path: str, data: bytes) -> str:
        self.fs.create_file(f"{ROOT}/{path}", contents=data)
        return path

    def content(self, path: str) -> bytes:
        with open(f"{ROOT}/{path}", "rb") as f:
            return f.read()

    # ---- ExifTool, the real one, through pipes
    def pipe(self, command: list[str], data: bytes) -> subprocess.CompletedProcess:
        self.calls += 1
        self.fs.pause()              # a process needs real pipes
        try:
            return subprocess.run(command, input=data, capture_output=True)
        finally:
            self.fs.resume()

    def run_exiftool(self, exiftool: str, options: list[str], data: bytes) -> tuple[int, bytes, str]:
        run = self.pipe([exiftool, *options, "-"], data)
        return run.returncode, run.stdout, run.stderr.decode("utf-8", "replace").strip()

    def ask_exiftool(self, exiftool: str, options: list[str], paths: list[str]) -> list[dict]:
        """What datecheck does with a list of files: the same options, one virtual file at a time."""
        rows = []
        with self.one_at_a_time:     # datecheck asks from several threads, but the file system is paused for all
            for path in paths:
                self.opened.append(path)
                with open(path, "rb") as f:
                    out = self.pipe([exiftool, "-json", *options, "-"], f.read()).stdout
                rows += [{**row, "SourceFile": path} for row in json.loads(out or b"[]")]
        return rows

    def dates(self, path: str) -> dict[str, str]:
        return datefix.read_dates(EXIFTOOL, self.content(path))

    def command(self, *argv: str) -> tuple[int, str]:
        return command(*argv)


if __name__ == "__main__":
    print(__doc__)
