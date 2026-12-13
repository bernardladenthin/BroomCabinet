# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books (taxde/buchfuehrung.py) as a Beancount file: plain text, read by bean-check, bean-query and Fava.

One transaction per booking, with the statement, the contract and the rule it comes from; what was made up to reach a
stated balance carries the flag `!`. Every known balance is a `balance` directive with a tolerance of zero, so
bean-check adds the books up on its own and names each one that is not met. No date of creation: the same data give
the same file.
"""
from decimal import Decimal as D

from .buchfuehrung import AKTIVA, AUSGABEN, EINNAHMEN, KAPITAL, SCHULDEN, Buecher

DATEI = "Haushalt.beancount"
WURZELN = {"name_assets": AKTIVA, "name_liabilities": SCHULDEN, "name_equity": KAPITAL,
           "name_income": EINNAHMEN, "name_expenses": AUSGABEN}


def _text(s) -> str:
    """A string of one line."""
    return '"' + " ".join(str(s).replace("\\", "/").replace('"', "'").split()) + '"'


def _betrag(b: D) -> str:
    return f"{b:.2f} EUR"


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
    # a balance holds at the beginning of its day: before that day's bookings
    for _, _, zeilen in sorted([(s.datum, 1, _zeilen(s)) for s in b.saetze]
                               + [(s.datum, 0, [f"{s.datum} balance {':'.join(s.konto)}  {s.betrag:.2f} ~ 0.00 EUR",
                                                f"  quelle: {_text(s.quelle)}"]) for s in b.salden],
                               key=lambda x: x[:2]):
        out += [*zeilen, ""]
    return "\n".join(out)
