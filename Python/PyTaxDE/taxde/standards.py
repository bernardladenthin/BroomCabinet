# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""`--standard`: the books in the formats auditors and programs elsewhere read, each checked as far as anybody publishes a check.

    fec         France, Fichier des écritures comptables      verificateur-fec (Node)
    hledger     hledger's journal                             hledger check --strict
    datev       DATEV-Format, EXTF 700                        datev-extf (Node)
    aicpa       USA, Audit Data Standards of the AICPA        nobody publishes one: only the check here
    iso21378    ISO 21378, audit data collection              the XML schemas of ISO/TS 21377
    jpk         Poland, JPK_KR_PD                             the ministry's XML schema

Every module has `texte` (file name -> content), `pruefen` (reads the files back and compares them with the books) and `programm`
(runs the check of others: [(program, what it checks, None (not there) | [its findings])]). The programs are looked for as in
taxde/export.py: a folder in PYTAXDE_WERKZEUGE with `node`, `hledger`, `verificateur-fec/` and `datev-extf/` (the npm package
@seamless-engineering/datev-extf, unpacked) does. No check asks the net, no figure leaves the computer.
"""
from datetime import date
from pathlib import Path

from . import export_aicpa, export_datev, export_fec, export_hledger, export_iso21378, export_jpk
from .export import ORDNER, schreiben
from .jahresbuch import jahre, nummern

STANDARDS = {"fec": export_fec, "hledger": export_hledger, "datev": export_datev, "aicpa": export_aicpa, "iso21378": export_iso21378, "jpk": export_jpk}


def erstellen(name: str, daten: dict, b, daneben: Path, nur=(), heute: date | None = None):
    """Writes one of them below `daneben`/Export: (the folder, its files, [(who checked, what, None | findings)]), or None without bookings."""
    modul, liste, nummer = STANDARDS[name], jahre(daten, b, nur), nummern(b)
    if not liste:
        return None
    texte = modul.texte(b, liste, nummer, heute or date.today())
    ziel = schreiben(texte, daneben / ORDNER / modul.ORDNER)
    return ziel, list(texte), [("PyTaxDE", "zurückgelesen und mit den Büchern verglichen", modul.pruefen(ziel, liste, nummer)), *modul.programm(ziel, daneben, b, liste)]
