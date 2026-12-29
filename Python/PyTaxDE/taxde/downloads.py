# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books in every format PyTaxDE writes, to download from the viewer's overview ("Mehr").

A format of one file is that file, one of several files a ZIP archive. They are made from the same data as the page, not taken
from Export/, so they are never older than it. The local viewer (taxde/anzeige.py) makes one when it is asked for; a page on a
site is static, nothing can be made there: whoever puts the
viewer on a site of their own writes all of them with `ablegen` and puts the list it returns into daten.json as `downloads`.
Nothing is checked here: that is what --export, --z3, --saft and --standard do.
"""
import io
import zipfile
from datetime import date
from pathlib import Path

from . import export, export_beancount, export_saft, export_xbrl, export_z3
from .buchfuehrung import NichtMoeglich, buecher
from .jahresbuch import jahre, nummern
from .standards import STANDARDS


def _standard(name: str):
    return lambda daten, b, heute: STANDARDS[name].texte(b, jahre(daten, b), nummern(b), heute)


# key (also the address) -> (what the button says, what it is, the files' texts)
FORMATE = {
    "beancount": ("Beancount", "alle Buchungen, für Beancount und Fava",
                  lambda daten, b, heute: {export_beancount.DATEI: export_beancount.beancount(b)}),
    "hledger": ("hledger", "alle Buchungen, für hledger", _standard("hledger")),
    "xbrl": ("XBRL (Bilanz)", "Bilanz und Ergebnis je Jahr mit Taxonomie", lambda daten, b, heute: export_xbrl.xbrl(b)),
    "z3": ("Z3 (Betriebsprüfung)", "Tabellen für die deutsche Betriebsprüfung, mit index.xml", lambda daten, b, heute: export_z3.texte(daten, b)),
    "datev": ("DATEV", "Buchungsstapel je Jahr und Kontenbeschriftungen", _standard("datev")),
    "saft": ("SAF-T (OECD)", "Standard der OECD, eine Datei je Jahr", lambda daten, b, heute: export_saft.texte(daten, b, heute=heute)),
    "iso21378": ("ISO 21378", "internationaler Standard für Prüfungsdaten", _standard("iso21378")),
    "aicpa": ("AICPA (USA)", "Audit Data Standards, USA", _standard("aicpa")),
    "fec": ("FEC (Frankreich)", "Fichier des écritures comptables, Frankreich", _standard("fec")),
    "jpk": ("JPK_KR_PD (Polen)", "Buchführung für die Finanzverwaltung, Polen", _standard("jpk")),
}


def _buecher(daten: dict):
    try:
        b = buecher(daten)
    except NichtMoeglich:
        return None
    return b if b and b.saetze else None


def packen(titel: str, texte: dict, heute: date) -> tuple:
    """(file name, content): the file itself, or an archive of several."""
    inhalt = {n: t if isinstance(t, bytes) else t.encode("utf-8") for n, t in texte.items()}
    if len(inhalt) == 1:
        [(n, t)] = inhalt.items()
        return Path(n).name, t
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        for n, t in inhalt.items():
            z.writestr(zipfile.ZipInfo(n, (heute.year, heute.month, heute.day, 0, 0, 0)), t, zipfile.ZIP_DEFLATED)
    return f"{export_xbrl.NAME}-{titel.split(' (')[0].replace(' ', '-')}.zip", puffer.getvalue()


def liste(daten: dict) -> list:
    """What the overview shows: name, what it is and the address of every format; empty without books."""
    return [{"name": n, "was": was, "href": f"download/{k}"} for k, (n, was, _) in FORMATE.items()] if _buecher(daten) else []


def paket(daten: dict, name: str, heute: date | None = None):
    """(file name, content) of one format, or None."""
    b = _buecher(daten) if name in FORMATE else None
    heute = heute or date.today()
    return packen(FORMATE[name][0], FORMATE[name][2](daten, b, heute), heute) if b else None


def ablegen(daten: dict, ordner: Path, heute: date | None = None) -> list:
    """Writes every format to `ordner`/download/ and returns the list for daten.json, with the addresses of these files."""
    out = []
    for name, eintrag in zip(FORMATE, liste(daten)):
        datei, inhalt = paket(daten, name, heute)
        export.schreiben({datei: inhalt}, Path(ordner) / "download")
        out.append({**eintrag, "href": f"download/{datei}"})
    return out
