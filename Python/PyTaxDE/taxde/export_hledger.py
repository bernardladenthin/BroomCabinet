# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books as a journal of hledger (https://hledger.org): plain text, like Beancount's, but read by a program of other authors.

    Haushalt.journal    all years: every account declared, every entry with its number of Journal.csv of --z3 and where it comes from,
                        every known balance as an assertion; what nothing explains carries the flag `!`

`programm` runs `hledger check --strict ordereddates`: entries add up, accounts and currency are declared, every asserted balance is
met. Then hledger works out the net worth at the end of every year by itself, and that has to be the household's.
"""
import csv
import re
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from .buchfuehrung import AKTIVA, AUSGABEN, EINNAHMEN, KAPITAL, SCHULDEN
from .export_z3 import beleg_zu, nummeriert
from .jahresbuch import _netto

ORDNER = "hledger"
DATEI = "Haushalt.journal"
ARTEN = {AKTIVA: "A", SCHULDEN: "L", KAPITAL: "E", EINNAHMEN: "R", AUSGABEN: "X"}
_SATZ = re.compile(r"(\d{4}-\d\d-\d\d) [*!] \((\d+)\) ")
_ZEILE = re.compile(r"    (\S+)  (-?\d+\.\d\d) EUR")


def _wort(t) -> str:
    """One line without the signs hledger gives a meaning: `;` begins a comment, `|` ends the payee."""
    return " ".join(str(t or "").replace(";", ",").replace("|", "/").split())


def _satz(n: int, s, belege: dict) -> list:
    text = " | ".join(t for t in (_wort(s.text) or "ohne Text", _wort(s.zweck)) if t)
    # the value of a tag ends at a comma
    zusatz = {**s.angaben, "beleg": beleg_zu(s, belege)}
    return [f"{s.datum} {'!' if s.offen else '*'} ({n}) {text}", *(f"    ; {k}: {_wort(v).replace(',', ' ')}" for k, v in zusatz.items() if v),
            *(f"    {':'.join(k)}  {v:.2f} EUR" for k, v in s.zeilen), ""]


def texte(b, liste: list, nummer: dict, heute: date) -> dict:
    """All years, whichever are asked for: a balance needs everything before it."""
    belege = liste[0].belege if liste else {}
    konten = sorted({k for s in b.saetze for k, _ in s.zeilen} | {s.konto for s in b.salden})
    out = ["; Haushalt als doppelte Buchführung, geschrieben von PyTaxDE -- nicht von Hand ändern.", f"; Prüfen: hledger -f {DATEI} check --strict", "",
           "decimal-mark .", "commodity 1000.00 EUR", "", *(f"account {w}  ; type:{a}" for w, a in ARTEN.items()), *(f"account {':'.join(k)}" for k in konten), ""]
    # an assertion holds at the beginning of its day: before that day's entries
    teile = [(s.datum, 0, [f"{s.datum} * Stand | {_wort(s.quelle)}", f"    {':'.join(s.konto)}  0.00 EUR = {s.betrag:.2f} EUR", ""]) for s in b.salden]
    teile += [(s.datum, 1, _satz(n, s, belege)) for n, s in nummeriert(b)]
    for _, _, zeilen in sorted(teile, key=lambda x: x[:2]):
        out += zeilen
    return {DATEI: "\n".join(out)}


def pruefen(ordner: Path, liste: list, nummer: dict) -> list:
    """The entries of the years asked for, read back and compared with the books."""
    ist, satz = {}, None
    for z in (ordner / DATEI).read_text(encoding="utf-8").splitlines():
        if m := _SATZ.match(z):
            satz = ist.setdefault(int(m[2]), (date.fromisoformat(m[1]), []))[1]
        elif not z.strip():
            satz = None
        elif satz is not None and (m := _ZEILE.fullmatch(z)):
            satz.append((m[1], D(m[2])))
    return [f"{j.jahr}: Buchungssatz {n} steht anders in den Büchern" for j in liste for n, s in j.saetze
            if n not in ist or (ist[n][0], _netto(ist[n][1])) != (s.datum, _netto([(":".join(k), v) for k, v in s.zeilen]))]


def programm(ordner: Path, daneben: Path, b, liste: list) -> list:
    from .export import lauf, werkzeug
    p, regeln, netto = werkzeug("hledger"), None, None
    if p:
        befehl = [p, "--no-conf", "-f", str(ordner / DATEI)]
        code, z = lauf([*befehl, "check", "--strict", "ordereddates"])
        regeln = (z or [f"Exit {code}"]) if code else []
        code, z = lauf([*befehl, "balance", "type:al", "--historical", "--yearly", "--flat", "-O", "csv"])
        netto = (z or [f"Exit {code}"]) if code else _reinvermoegen(z, b)
    return [("hledger", "Buchungen und Kontostände", regeln), ("hledger", "Reinvermögen je Jahr", netto)]


def _reinvermoegen(zeilen: list, b) -> list:
    kopf, *_, summe = list(csv.reader(zeilen))
    ist = {t[:4]: D(x.removesuffix(" EUR")) for t, x in zip(kopf[1:], summe[1:])}
    return [f"{j}: {ist.get(str(j))} €, laut Haushalt {netto} €" for j, (_, netto) in sorted(b.jahre.items()) if ist.get(str(j)) != netto]
