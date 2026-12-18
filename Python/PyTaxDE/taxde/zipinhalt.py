# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Receipts inside a zip archive, read where they are, never unpacked.

A receipt path that runs through a file ending in `.zip` names what is inside that archive:

    belege: ["Rechnungen/Shop/2026-12-18 Export/Alle Daten.zip/Bestellungen/Bestellverlauf.csv"]   # one file in it
    belege: ["Rechnungen/Shop/2026-12-18 Export/Alle Daten.zip/Bestellungen"]                      # every file under it

Such a receipt is found when the archive holds that file or that folder; the viewer serves the file out of the
archive. Patterns (* and ?) look at the files outside archives only. Each archive's table of contents is read once
per change of the archive, so a large export costs little.
"""
import functools
import os
import zipfile
from pathlib import Path


def teilen(pfad):
    """(archive, path inside it with /) when the path runs through an existing .zip file, else None."""
    teile = Path(os.path.normpath(pfad)).parts
    for i, t in enumerate(teile[:-1]):
        if t.lower().endswith(".zip"):
            archiv = Path(*teile[:i + 1])
            return (archiv, "/".join(teile[i + 1:])) if archiv.is_file() else None
    return None


@functools.lru_cache(maxsize=16)
def _namen(archiv: str, stand: float, groesse: int) -> frozenset:
    with zipfile.ZipFile(archiv) as z:
        return frozenset(n for n in z.namelist() if not n.endswith("/"))


def _inhalt(archiv: Path) -> frozenset:
    s = archiv.stat()
    return _namen(str(archiv), s.st_mtime, s.st_size)


def mitglieder(pfad) -> list:
    """The files a path names inside an archive: the one file, or every file under a folder (sorted); [] when the path
    does not run through an archive or the archive has nothing there."""
    t = teilen(pfad)
    if not t:
        return []
    archiv, innen = t
    alle = _inhalt(archiv)
    if innen in alle:
        return [archiv / innen]
    vorn = innen.rstrip("/") + "/"
    return [archiv / n for n in sorted(alle) if n.startswith(vorn)]


def gibt_es(pfad) -> bool:
    """The path exists on disk or inside an archive."""
    return Path(pfad).exists() or bool(mitglieder(pfad))


def lesen(pfad):
    """The bytes of one file inside an archive, or None when the path names no such file."""
    t = teilen(pfad)
    if not t or t[1] not in _inhalt(t[0]):
        return None
    with zipfile.ZipFile(t[0]) as z:
        return z.read(t[1])
