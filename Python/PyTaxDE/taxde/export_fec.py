# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books as France's Fichier des écritures comptables (FEC, article A47 A-1 of the Livre des procédures fiscales).

    000000000FEC20251231.txt    the entries of a year, one line per account: 18 columns, separated by tabs, UTF-8, decimal comma

A French company hands this file to the tax auditor. The rules are strict: entries numbered without a gap in the order of their
day, each adding up to 0, the opening balances first. So EcritureNum counts anew in every file, and PieceRef has the number of
Journal.csv of --z3. The file name begins with the company's SIREN; a household has none, nine zeros stand for it. The accounts
have numbers (taxde/jahresbuch.py); CompteLib is the path.

`programm` runs verificateur-fec (https://github.com/baptistekabel/verificateur-fec, MIT licence), which checks what the tax
administration's own Test Compta Demat checks. It needs Node: `node` and the folder `verificateur-fec` in PYTAXDE_WERKZEUGE.
"""
from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path

from .buchfuehrung import NULL
from .export_saft import ANGABE, AUSZUG, kurz
from .jahresbuch import quelle, titel, vergleichen

ORDNER = "FEC"
SIREN = "0" * 9
ANFANG = "AN"
JOURNALE = {ANFANG: "Anfangsbestände", AUSZUG: "Kontoauszüge", ANGABE: "Angegebene Werte"}
SPALTEN = ("JournalCode", "JournalLib", "EcritureNum", "EcritureDate", "CompteNum", "CompteLib", "CompAuxNum", "CompAuxLib", "PieceRef", "PieceDate",
           "EcritureLib", "Debit", "Credit", "EcritureLet", "DateLet", "ValidDate", "Montantdevise", "Idevise")
PRUEFER = "verificateur-fec/src/cli.js"


def _betrag(v: D) -> str:
    return f"{v:.2f}".replace(".", ",")


def _datei(jahr: int) -> str:
    return f"{SIREN}FEC{jahr}1231.txt"


def texte(b, liste: list, nummer: dict, heute: date) -> dict:
    return {_datei(j.jahr): _fec(j, nummer) for j in liste}


def _fec(j, nummer: dict) -> str:
    saetze = [(quelle(s), str(n), s.datum, titel(s), s.zeilen) for n, s in j.saetze]
    if j.anfang:
        saetze.insert(0, (ANFANG, ANFANG, date(j.jahr, 1, 1), JOURNALE[ANFANG], sorted(j.anfang.items())))
    out = ["\t".join(SPALTEN)]
    for i, (journal, beleg, tag, text, zeilen) in enumerate(saetze, 1):
        t = f"{tag:%Y%m%d}"
        out += ["\t".join((journal, JOURNALE[journal], str(i), t, nummer[k], kurz(":".join(k), 250), "", "", beleg, t, kurz(text, 250),
                           _betrag(max(v, NULL)), _betrag(max(-v, NULL)), "", "", t, "", "")) for k, v in zeilen]
    return "\r\n".join([*out, ""])


def pruefen(ordner: Path, liste: list, nummer: dict) -> list:
    """Every file read back and compared with the books."""
    out = []
    for j in liste:
        kopf, *zeilen = [z.split("\t") for z in (ordner / _datei(j.jahr)).read_text(encoding="utf-8").splitlines()]
        if tuple(kopf) != SPALTEN or any(len(z) != len(SPALTEN) for z in zeilen):
            out.append(f"{j.jahr}: die Spalten sind nicht die des Standards")
            continue
        anfang, saetze, folge = {}, {}, []
        for z in (dict(zip(SPALTEN, z)) for z in zeilen):
            betrag = D(z["Debit"].replace(",", ".")) - D(z["Credit"].replace(",", "."))
            if z["JournalCode"] == ANFANG:
                anfang[z["CompteNum"]] = betrag
            else:
                saetze.setdefault(int(z["PieceRef"]), (datetime.strptime(z["EcritureDate"], "%Y%m%d").date(), []))[1].append((z["CompteNum"], betrag))
            if not folge or folge[-1] != z["EcritureNum"]:
                folge.append(z["EcritureNum"])
        if folge != [str(i) for i in range(1, len(folge) + 1)]:
            out.append(f"{j.jahr}: die Nummern laufen nicht ohne Lücke durch")
        out += vergleichen(j, anfang, saetze, konto=nummer.get)
    return out


def programm(ordner: Path, daneben: Path, b, liste: list) -> list:
    from .export import lauf, skript, werkzeug
    node, pruefer, zeilen = werkzeug("node"), skript(PRUEFER), None
    if node and pruefer:
        zeilen = []
        for j in liste:
            code, z = lauf([node, str(pruefer), str(ordner / _datei(j.jahr))])
            zeilen += [f"{j.jahr}: {x.strip()}" for x in z] if code else []
    return [("verificateur-fec", "Regeln der französischen Finanzverwaltung", zeilen)]
