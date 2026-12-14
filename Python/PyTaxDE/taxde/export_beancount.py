# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books (taxde/buchfuehrung.py) as a Beancount file: plain text, read by bean-check, bean-query and Fava.

One transaction per booking, with the statement, the contract and the rule it comes from; what was made up to reach a
stated balance carries the flag `!`. Every known balance is a `balance` directive with a tolerance of zero, so
bean-check adds the books up on its own and names each one that is not met. No date of creation: the same data give
the same file.
"""
import re
from datetime import date
from decimal import Decimal as D

from .buchfuehrung import AKTIVA, AUSGABEN, EINNAHMEN, KAPITAL, SCHULDEN, Angabe, Buecher, Saldo, Satz

DATEI = "Haushalt.beancount"
WURZELN = {"name_assets": AKTIVA, "name_liabilities": SCHULDEN, "name_equity": KAPITAL,
           "name_income": EINNAHMEN, "name_expenses": AUSGABEN}


def _text(s) -> str:
    """A string of one line."""
    return '"' + " ".join(str(s).replace("\\", "/").replace('"', "'").split()) + '"'


def _betrag(b: D) -> str:
    return f"{b:.2f} EUR"


def _wert(k: str, v) -> str:
    """A value of metadata: money, a number, a day or a text."""
    if isinstance(v, date):
        return str(v)
    return _text(v) if isinstance(v, str) else f"{v}" if k == "zinssatz" else _betrag(v)


def _zeilen(s) -> list:
    out = [f"{s.datum} {'!' if s.offen else '*'} {_text(s.text)} {_text(s.zweck)}"]
    out += [f"  {k}: {_text(v)}" for k, v in s.angaben.items()]
    return out + [f"  {':'.join(k)}  {_betrag(b)}" for k, b in s.zeilen]


def beancount(b: Buecher) -> str:
    auf = {}                                                  # account -> the first day it is used
    for d, k in [(s.datum, k) for s in b.saetze for k, _ in s.zeilen] + [(s.datum, s.konto) for s in b.salden]:
        auf[k] = min(d, auf.get(k, d))
    out = [";; Haushalt als doppelte Buchführung, geschrieben von PyTaxDE -- nicht von Hand ändern.",
           ";; Prüfen: bean-check " + DATEI + "    Ansehen: fava " + DATEI,
           'option "title" "Haushalt"', 'option "operating_currency" "EUR"',
           *(f'option "{k}" "{v}"' for k, v in WURZELN.items()),
           f'{min(auf.values())} custom "fava-option" "language" "de"', ""]
    for k, d in sorted(auf.items(), key=lambda x: (x[1], x[0])):
        out.append(f"{d} open {':'.join(k)} EUR")
        if k in b.namen and b.namen[k] != k[-1]:
            out.append(f"  name: {_text(b.namen[k])}")
    out.append("")
    # a balance holds at the beginning of its day: before that day's bookings; what is known beside them comes after
    for _, _, zeilen in sorted([(s.datum, 1, _zeilen(s)) for s in b.saetze]
                               + [(s.datum, 0, [f"{s.datum} balance {':'.join(s.konto)}  {s.betrag:.2f} ~ 0.00 EUR",
                                                f"  quelle: {_text(s.quelle)}"]) for s in b.salden]
                               + [(a.datum, 2, [f"{a.datum} custom {_text(a.art)} {_text(a.name)}",
                                                *(f"  {k}: {_wert(k, v)}" for k, v in a.werte.items())]) for a in b.angaben],
                               key=lambda x: x[:2]):
        out += [*zeilen, ""]
    return "\n".join(out)


# ------------------------------------------------------------------ reading it back
_SATZ = re.compile(r'(\d{4}-\d\d-\d\d) ([*!]|open|balance|custom) ?(.*)')
_TEXTE = re.compile(r'"([^"]*)"')


def _zurueck(t: str):
    if t.startswith('"'):
        return t[1:-1]
    return date.fromisoformat(t) if re.fullmatch(r"\d{4}-\d\d-\d\d", t) else D(t.removesuffix(" EUR"))


def lesen(text: str) -> Buecher:
    """The books from a file beancount() wrote -- only such a one: it reads the lines as they are written there. Without
    `jahre`: where a year ends is in the XBRL report (taxde/export_xbrl.py)."""
    b, angaben, zeilen = Buecher(), {}, []
    for zeile in text.splitlines():
        m = _SATZ.match(zeile)
        if m:
            tag, art, rest = date.fromisoformat(m[1]), m[2], m[3]
            angaben, zeilen = {}, []
            if art in "*!":
                titel, zweck = _TEXTE.findall(rest)
                b.saetze.append(Satz(tag, titel, zeilen, zweck, art == "!", angaben))
            elif art == "open":
                b.namen[tuple(rest.split()[0].split(":"))] = angaben
            elif art == "balance":
                konto, betrag = rest.split()[:2]
                b.salden.append(Saldo(tag, tuple(konto.split(":")), D(betrag), ""))
            elif not rest.startswith('"fava-option"'):
                b.angaben.append(Angabe(tag, *_TEXTE.findall(rest), angaben))
        elif re.match(r"  [a-z_]+: ", zeile):
            k, v = zeile.strip().split(": ", 1)
            angaben[k] = _zurueck(v)
        elif zeile.startswith("  "):
            konto, betrag, _ = zeile.split()
            zeilen.append((tuple(konto.split(":")), D(betrag)))
    b.namen = {k: v.get("name", k[-1]) for k, v in b.namen.items()}
    return b
