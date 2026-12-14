# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Bookings sorted differently from all others of the same payee, over all years: a hint at a wrong category.

No balance notices a wrong category: the money is right, only its name is not. But whoever took 80 of 81 payments of a
shop for groceries hardly meant the 81st as bank charges. A payee is the first words of a booking's text, apart for money
coming in and going out; a transfer between own accounts counts as a category of its own. Named is what stands alone
there: a second category used again and again is meant so, and so is one given by a rule that names the amount
(`betrag:`) or says `bewusst: true` -- that is how to settle a booking once it has been looked at.

A rule too broad for its year is wrong in every booking it catches: then none stands alone. So the rules are checked too,
one year's against the others' (`widersprueche`), and for a short word that is only part of another one: "Rad" is in
"Kamerad" (`mitten_im_wort`).
"""
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date

from .kontoauszug import Buchung, _passt, _regel

WOERTER = 4                                      # of a booking's text: enough to tell payees apart, before the references begin
MINDESTENS, ANTEIL, EINZELN = 5, 0.8, 2          # bookings of a payee, the share of the usual category, how many still stand alone
KURZ = 5                                         # letters: so short a word turns up inside others by chance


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


# ------------------------------------------------------------------ the rules themselves
class Regelwerk:
    """The rules of all years (`haushalt.regeln`), from the data of the returns (their YAML files)."""
    def __init__(self, erklaerungen):
        self.je_jahr, self._gemerkt, self._eigene = {}, {}, {}
        for d in erklaerungen:
            regeln = [(r, _regel(r)) for r in (d.get("haushalt") or {}).get("regeln") or []]
            self.je_jahr[int(d["jahr"])] = sorted(regeln, key=lambda x: not x[0].get("umbuchung"))     # tried first, as zuordnen does

    def eigene(self, b: dict, jahr: int) -> tuple:
        """(rule, read rule) that sorted a booking, or (None, None): a contract did."""
        if b["vertrag"]:
            return None, None
        k = (b["konto"], b["text"], b["zweck"], b["betrag"], b["datum"])
        if k not in self._eigene:
            x = _buchung(b)
            self._eigene[k] = next(((r, m) for r, m in self.je_jahr.get(jahr, ()) if _passt(m, x)), (None, None))
        return self._eigene[k]

    def andere(self, b: dict, jahr: int) -> Counter:
        """{category: how many other years' rules give it}. A transfer says nothing: whether a payment service is an account
        of its own differs by year. Nor does a rule for one amount or a span of days: it was written for its own bookings."""
        k = (b["konto"], b["text"], b["zweck"], b["betrag"], jahr)
        if k not in self._gemerkt:
            x = _buchung(b)
            treffer = (next((r for r, m in regeln if not any(r.get(a) for a in ("betrag", "von", "bis")) and _passt(m, x)), None)
                       for j, regeln in self.je_jahr.items() if j != jahr)
            self._gemerkt[k] = Counter(str(r["kategorie"]) for r in treffer if r and not r.get("umbuchung"))
        return self._gemerkt[k]


def _buchung(b: dict) -> Buchung:
    return Buchung(b["konto"], date.fromisoformat(b["datum"]), b["betrag"], b["text"], b["zweck"])


def _alle(daten: dict):
    """(the return's key, year, booking) of every booking."""
    for quelle, block in daten["erklaerungen"].items():
        a = block.get("anzeige") or {}
        for b in (a.get("haushalt") or {}).get("buchungen") or []:
            yield quelle, int(a["jahr"]), b


def widersprueche(daten: dict, regelwerk: Regelwerk) -> list:
    """Every booking sorted by a rule into a category that no other year's rules would give it, though they know it. Not where
    the rule reads the purpose (`zweck:`): it knows more than the others, which may go by the payment service's name alone."""
    out = []
    for quelle, jahr, b in _alle(daten):
        if b["umbuchung"] or b["vertrag"] or not b["kategorie"] or b.get("einzeln"):
            continue
        st = regelwerk.andere(b, jahr)
        if st and b["kategorie"] not in st and not (regelwerk.eigene(b, jahr)[0] or {}).get("zweck"):
            ueblich, n = max(st.items(), key=lambda x: (x[1], x[0]))
            out.append(Auffaellig(quelle, b, ueblich, n, sum(st.values())))
    return sorted(out, key=lambda a: (a.buchung["datum"], a.buchung["text"]))


def mitten_im_wort(daten: dict, regelwerk: Regelwerk) -> list:
    """[(the return's key, booking, the part, the word)]: sorted by a short word that is only the middle or the end of another."""
    out = []
    for quelle, jahr, b in _alle(daten):
        m = regelwerk.eigene(b, jahr)[1] if not b.get("einzeln") else None
        treffer = m["muster"].search(b["text"]) if m and "muster" in m else None
        if not treffer or not 0 < treffer.end() - treffer.start() <= KURZ:
            continue
        i, j, t = *treffer.span(), b["text"]
        if i and t[i - 1].isalpha() and t[i].isalpha():
            wort = re.search(r"\w*$", t[:i])[0] + t[i:j] + re.match(r"\w*", t[j:])[0]
            out.append((quelle, b, treffer[0], wort))
    return sorted(out, key=lambda x: (x[1]["datum"], x[1]["text"]))
