# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Where the net worth goes if the years go on as they did: straight lines from the last year in the books to a
year named, for the viewer only. In a household:

    prognose:
      bis: 2040
      linien:
        - {bezeichnung: "Ersparnis der letzten drei Jahre", methode: ersparnis, jahre: 3}
        - {bezeichnung: "Trend aller Jahre", methode: trend}
        - {bezeichnung: "Eigene Annahme", methode: betrag, je_jahr: 12000}

Every line starts at the net worth of the last year that counts and adds the same amount each year:

    ersparnis   the mean of what the years saved (income less spending of the statements), changes in value left out
    trend       the slope of the straight line that fits the net worth of the years best (least squares)
    betrag      `je_jahr:`, an own figure

`jahre:` takes only the last so many years (ersparnis, trend); without it, all. A year counts once its bookings
reach December: a year just begun says nothing about a whole one, and a year only prepared has no books yet.

The lines are not part of the books: nothing of them is exported, checked or compared. No interest, no inflation,
no change of life is in them -- a ruler laid on the past, not a plan.
"""
from decimal import Decimal as D

from .posten import cent, dec

METHODEN = ("ersparnis", "trend", "betrag")
KLEINSTE = {"ersparnis": 1, "trend": 2}                  # years a method needs at least


def lesen(d) -> dict:
    """The `prognose:` block of a household, checked."""
    if not isinstance(d, dict):
        raise ValueError("haushalt.prognose: muss ein Block sein (bis:, linien:)")
    unbekannt = set(d) - {"bis", "linien"}
    if unbekannt:
        raise ValueError(f"haushalt.prognose: unbekannte Angabe {', '.join(sorted(unbekannt))}")
    if not isinstance(d.get("bis"), int) or isinstance(d.get("bis"), bool):
        raise ValueError("haushalt.prognose: bis fehlt (ein Jahr, z. B. 2040)")
    if not d.get("linien") or not isinstance(d["linien"], list):
        raise ValueError("haushalt.prognose: linien fehlt (mindestens eine)")
    linien = []
    for p in d["linien"]:
        if not isinstance(p, dict) or not p.get("bezeichnung"):
            raise ValueError("haushalt.prognose: jede Linie braucht bezeichnung und methode")
        wo = f"haushalt.prognose: {p['bezeichnung']}"
        unbekannt = set(p) - {"bezeichnung", "methode", "jahre", "je_jahr", "notiz"}
        if unbekannt:
            raise ValueError(f"{wo}: unbekannte Angabe {', '.join(sorted(unbekannt))}")
        methode = p.get("methode")
        if methode not in METHODEN:
            raise ValueError(f"{wo}: methode {methode!r}, erlaubt: {', '.join(METHODEN)}")
        linie = {"bezeichnung": str(p["bezeichnung"]), "methode": methode, "notiz": str(p.get("notiz") or "")}
        if methode == "betrag":
            if "je_jahr" not in p or "jahre" in p:
                raise ValueError(f"{wo}: methode betrag braucht je_jahr und kennt jahre nicht")
            linie["je_jahr"] = dec(p["je_jahr"])
        else:
            if "je_jahr" in p:
                raise ValueError(f"{wo}: je_jahr gibt es nur bei methode betrag")
            if "jahre" in p:
                n = p["jahre"]
                if not isinstance(n, int) or isinstance(n, bool) or n < KLEINSTE[methode]:
                    raise ValueError(f"{wo}: jahre muss eine ganze Zahl ab {KLEINSTE[methode]} sein")
                linie["jahre"] = n
        linien.append(linie)
    return {"bis": d["bis"], "linien": linien}


def zaehlt(jahr: int, ist: dict) -> bool:
    """Whether a year's bookings reach its December."""
    return str((ist or {}).get("bis") or "")[:7] == f"{jahr}-12"


def steigung(werte: list) -> D:
    """The slope of the least-squares line through values one year apart."""
    n = len(werte)
    mitte, schnitt = D(n - 1) / 2, sum(werte, D("0")) / n
    return sum(((D(i) - mitte) * (w - schnitt) for i, w in enumerate(werte)), D("0")) / sum(((D(i) - mitte) ** 2 for i in range(n)), D("0"))


def rechnen(jahre: list, konfig: dict) -> dict:
    """`jahre`: [{"jahr", "netto", "ersparnis"}] of the years that count, in order. The lines of `konfig` (from
    lesen), each with the amount it adds per year, what that rests on and its value at the end of every year from
    the last one that counts to `bis`; a line the years do not suffice for has no values and says why. The block may
    have been through JSON (taxde/gesamt.py), where a whole number comes back as a Decimal."""
    bis = int(konfig["bis"])
    if not jahre:
        return {"bis": bis, "linien": [], "hinweis": "kein Jahr, dessen Buchungen bis in den Dezember reichen"}
    start, linien = jahre[-1], []
    ab = int(start["jahr"])
    for k in konfig["linien"]:
        n = int(k.get("jahre") or 0)
        teil = jahre[-n:] if n else jahre
        spanne = f"{teil[0]['jahr']}–{teil[-1]['jahr']}" if len(teil) > 1 else f"{teil[0]['jahr']}"
        linie = {"bezeichnung": k["bezeichnung"], "methode": k["methode"], "notiz": k["notiz"], "werte": []}
        if k["methode"] == "betrag":
            je, linie["grundlage"] = k["je_jahr"], "eigene Annahme"
        elif len(teil) < max(KLEINSTE[k["methode"]], n):
            linie["hinweis"] = f"dafür reichen die Jahre nicht ({len(teil)} mit Buchungen bis Dezember)"
            linien.append(linie)
            continue
        elif k["methode"] == "ersparnis":
            je, linie["grundlage"] = sum((j["ersparnis"] for j in teil), D("0")) / len(teil), f"mittlere Ersparnis {spanne}"
        else:
            je, linie["grundlage"] = steigung([j["netto"] for j in teil]), f"Trend des Reinvermögens {spanne}"
        linie["je_jahr"] = cent(je)
        linie["werte"] = [{"jahr": j, "betrag": cent(start["netto"] + je * (j - ab))} for j in range(ab, bis + 1)]
        linien.append(linie)
    return {"ab": ab, "bis": bis, "linien": linien}
