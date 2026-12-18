<!--
SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>

SPDX-License-Identifier: Apache-2.0
-->

# PyDateCheck — finds photos whose capture date is wrong, and corrects them

A camera with a wrong clock writes a perfectly valid date. Nothing in the photo gives it away. The
mistake shows only next to something else: the date in the folder name, the date in the file name,
the years the camera was in use, or the photos with the neighbouring picture numbers.

This tool makes those comparisons for a whole collection. What you find out about your cameras
goes into a JSON file, so a question answered once stays answered, and the next run reports only
what is new. A second part gives the photos the right date, see [Correcting dates](#correcting-dates).

| | |
|---|---|
| `datecheck.py` | the library that finds wrong dates. Only reads |
| `datefix.py` | the library that corrects them, from a plan |
| `pydatecheck.py` | the command line: `check`, `plan`, `apply` |
| `hints.example.json` | a made-up hints file to start from |
| `madeup.py` | for the tests: photos and videos built in memory, and the virtual file system they lie in |
| `*_test.py` | the tests, see [Tests](#tests) |

Standard library only. Needs [ExifTool](https://exiftool.org/); `plan` and `apply` need a version that
knows `ImageDataHash` (tested with 12.76 and 13.66, while 12.57 is too old and is refused).

    python pydatecheck.py check D:\data\photos --hints D:\data\hints.json --exiftool D:\data\exiftool.exe

| Option | |
|---|---|
| `--report FILE` | the full report as Markdown; the screen shows 20 folders per check (`--limit`) |
| `--cache FILE` | keeps the metadata, so the next run reads only new and changed files. What was read once stays known when a file later goes online only |
| `--online [N]` | Windows: also checks files that are online only, see below. `N`: asks for at most N files not known yet |
| `--known FILE` | a JSON file of known findings: only new ones are shown and count for the exit code. A finding that was corrected leaves the file, so it counts as new if it comes back |
| `--accept` | writes all findings of this run to the `--known` file, also to make the first one |
| `--only FOLDER` | reports only below this folder; repeatable. Everything is still read, because picture numbers need their neighbours |

Exit code: 0 nothing to report, 1 findings, 2 the run itself failed.

**`check` only reads.** No photo is written, renamed or moved, and a report or cache path inside the
photo folder is refused. **It does not download**: on Windows, files that OneDrive or a similar
client keeps online only are never opened.

## Files that are online only

With `--online`, `check` asks the Windows shell for their date, as the Explorer does in its "Date
taken" column. The sync client answers from its own records. If a file was downloaded by that after
all, the run stops. About 800 files a second were measured with OneDrive, and only the first run asks.

Such a date is good for the day, not for the hour. The camera model is missing, so a camera is known
only by its file names (`identifyByName`), and a date an editor wrote when saving looks like any other
(`folder-date` instead of `saved-date`). A file for which Windows shows no date is no finding.

## The checks

| Check | Reports |
|---|---|
| `undated` | no capture date at all |
| `placeholder` | a factory date (1970-01-01, 1980-01-01, your own) or a date in the future |
| `folder-name` | an impossible date such as 31 September, a folder in another year's folder, or a name the hints replace |
| `folder-date` | a photo date that does not fit the folder name |
| `scan-date` | the same for a scanner: the day of the scan, not of the photo |
| `saved-date` | the same where the only date is the one an editor wrote when saving. Windows shows it as the date taken |
| `file-date` | a photo date that does not fit the date in the file name |
| `timeline` | a photo on another day than the timeline of its event says |
| `camera-period` | a date outside the years the camera was in use |
| `clock-error` | a known clock error that was not corrected in this photo |
| `sequence` | a date that does not fit the picture numbers of the same camera |
| `unreadable` | ExifTool returned nothing for the file |
| `unknown-camera` | a camera model that is not in the hints |

Folder names are read as `2003-10-06 Name`, `2003-06-10 bis 2003-06-17 Name` (also `to`, `until`,
`–`, and short forms such as `bis 17`) and `2003-11-00 Name` for an unknown day. The innermost dated
folder counts. Without one, a folder that is just a year does. One day of tolerance covers the
evening before and the night after.

`sequence` looks for the smallest set of photos that would have to go so that dates never fall while
the numbers rise. That finds a whole misdated folder, which agrees with itself and would pass a
comparison with the nearest neighbours.

## What it cannot see

**A clock that is wrong by hours but right about the day.** On the collection this was written for,
the old dates of 4467 photos that had since been corrected by hand were put back, with the known
clock errors removed from the hints. It found 2396 of 2405 photos that had been on a wrong day, and
92 of 2062 whose time alone was wrong. Some folders had been renamed to the right date by then, which
helps. A wrong hour takes a second camera at the same event, or a clock in the picture.

A photo counted as "confirmed" passed the checks that apply to it. That is not proof.

## Correcting dates

    python pydatecheck.py plan  D:\data\photos "2015/Trip" --match "IMG_0\d{3}" --shift=-40d02:03:04 --zone=+01:00 --out D:\data\trip.json
    python pydatecheck.py apply D:\data\trip.json

`plan` shows the old and the new date of every file and writes only the plan. `--shift` moves the dates,
`--to "2015-05-12 12:30:00"` sets one. `--zone` is the zone of the place; without it, this computer's.
`apply` writes the dates. Keep the plan: it holds every date as it was before.

* **A shift cannot be applied twice.** The new date is worked out once, when the plan is made. `apply` leaves
  files alone that already have it, so an interrupted run is simply started again. A file that is neither as
  planned nor done is refused, and an existing plan is never overwritten.
* **Every file is proved before it is written.** The new content is made in memory and read again there. It must
  have the new dates, the same picture data (`ImageDataHash`) and every other date as before.
* **The file stays the same file.** It is written in place, without a copy beside it. A power failure in that
  moment can still damage it, so have a backup.
* **Files that are online only are refused**, because reading them would download them.

| Kind | Fields |
|---|---|
| `.jpg`, `.jpeg` | `ExifIFD:DateTimeOriginal`, `ExifIFD:CreateDate`, `XMP-xmp:CreateDate`, `XMP-photoshop:DateCreated`, `IPTC:DateCreated`, `IPTC:TimeCreated`. `IFD0:ModifyDate` stays |
| `.mp4`, `.mov`, `.m4v`, `.3gp` | the create and modify dates of the film and its tracks that are there already, in UTC |

Any other kind is refused. Some phones write an EXIF directory with a damaged entry, which ExifTool does not
rewrite. There the two EXIF dates are overwritten where they stand, and only the other fields go through ExifTool.

## Tests

    pip install -r requirements-test.txt
    python datefix_test.py

No picture is checked in. Each test builds the photo or video it needs, with the fields it is about, and
puts it into a virtual file system ([pyfakefs](https://github.com/pytest-dev/pyfakefs)). The real ExifTool
answers, through a pipe; it is found by the environment variable `EXIFTOOL`, else in `PATH`. One test goes the
whole way on a real temporary folder. Without ExifTool the tests fail instead of being skipped.

Tests marked "What happened" repeat a mistake that was really made on a collection.

## The hints file

JSON, with `"format": 1`. An unknown key is an error, because a misspelt one would switch a rule off
without a word. The file is private by nature: keep it with the photos, not with the script.

| Key | |
|---|---|
| `folderToleranceDays` | days a photo may lie outside its folder's date, default 1 |
| `factoryDates` | further dates your cameras start with |
| `ignoreFileDates` | patterns of file names whose date means something else, such as the download |
| `folderNames` | folder names that should be another one, such as `{"Sam": "Samuel"}` |
| `skip` | folders to leave out, relative to the root |
| `cameras` | `id` and `models` (exactly as EXIF has them); `name`, a pattern with one group around the picture number; `from` and `until`; `counterRestarts`, dates or moments at which the numbers start again; `scanner`; `ignoreSequence`; `identifyByName` to recognise files without a model by their name. `owner`, `folder` and `note` are for people |
| `clockErrors` | `camera`, `numbers` (first and last), `shown` (what the camera wrote) and `taken` (what is right), each first and last. `offset`, `certainty`, `log` and `note` are for people. The sign of `offset` covers days and time |
| `clockRight` | periods in which a clock was found to be right; for people |
| `timelines` | the days of one event, for photos that had no date and were placed by what they show: `title`, `paths` (folders or files) and `days`, each with `date`, `files` (pairs of first and last file name without extension, equally long), `what` and `certainty` (both for people). The first and last day replace the date in the folder name |
| `exceptions` | `path` (folder or file), `checks`, `reason`, and optionally `dates`: only photos from these days are excused, so a new mistake in the same folder still shows |
| `facts` | an object with anything else worth keeping in a machine-readable form, such as birthdays; no check reads it, only its shape is checked |

An exception that no longer excuses anything is listed at the end of the report.

Patterns ignore upper and lower case and match from the start of the file name.
