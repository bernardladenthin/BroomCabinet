# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Bookings sorted differently from all others of the same payee, over all years: a hint at a wrong category.

No balance notices a wrong category: the money is right, only its name is not. But whoever took 80 of 81 payments of a
shop for groceries hardly meant the 81st as bank charges. A payee is the first words of a booking's text, apart for money
coming in and going out; a transfer between own accounts counts as a category of its own. Named is what stands alone
there: a second category used again and again is meant so, and so is one given by a rule that names the amount
(`betrag:`) -- that is how to settle a booking once it has been looked at.
"""
import re
from dataclasses import dataclass

WOERTER = 4                                      # of a booking's text: enough to tell payees apart, before the references begin
MINDESTENS, ANTEIL, EINZELN = 5, 0.8, 2          # bookings of a payee, the share of the usual category, how many still stand alone


@dataclass
class Auffaellig:
    quelle: str                                  # the return's key in the JSON
    buchung: dict
    ueblich: str                                 # the category of the others
    anzahl: int                                  # how many have it
    von: int                                     # bookings of this payee


def empfaenger(b: dict) -> tuple:
    return " ".join(re.findall(r"[^\W\d_]{3,}", b["text"].lower())[:WOERTER]), b["betrag"] > 0


def kategorie(b: dict) -> str:
    return "Umbuchung" if b["umbuchung"] else b["kategorie"]


def auffaellige(daten: dict) -> list:
    """Every such booking of a folder's data (gesamt.bauen), by day."""
    je = {}
    for quelle, block in daten["erklaerungen"].items():
        for b in ((block.get("anzeige") or {}).get("haushalt") or {}).get("buchungen") or []:
            if k := kategorie(b):
                je.setdefault(empfaenger(b), {}).setdefault(k, []).append((quelle, b))
    out = []
    for (name, _), arten in je.items():
        von = sum(map(len, arten.values()))
        ueblich = max(arten, key=lambda k: (len(arten[k]), k))
        if not name or von < MINDESTENS or len(arten[ueblich]) < ANTEIL * von:
            continue
        for k, liste in arten.items():
            if k != ueblich and len(liste) <= EINZELN:
                out += [Auffaellig(q, b, ueblich, len(arten[ueblich]), von) for q, b in liste if not b.get("einzeln")]
    return sorted(out, key=lambda a: (a.buchung["datum"], a.buchung["text"]))
