# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""One year of the books as every standard for audit files wants it: opening balances, entries, closing balances.

What earlier years earned and spent stands in the account Eigenkapital:Ergebnis-Vorjahre (taxde/export_saft.py), so the opening
balances add up to 0. An entry keeps the number it has in Journal.csv of --z3. `vergleichen` holds what was read back from a file
against the year it was written from: it is the same check for every format.
"""
from dataclasses import dataclass, field

from .buchfuehrung import AKTIVA, AUSGABEN, EINNAHMEN, KAPITAL, NULL, SCHULDEN, Buecher
from .export_saft import ANGABE, AUSZUG, VORJAHRE, eroeffnung
from .export_z3 import belege_je_buchung, nummeriert

QUELLEN = {AUSZUG: "Buchungen aus Kontoauszügen", ANGABE: "aus angegebenen Werten und Ständen errechnet"}


@dataclass
class Jahr:
    jahr: int
    anfang: dict                                     # account -> balance, without zeros
    saetze: list                                     # [(number, Satz)]
    belege: dict = field(default_factory=dict)
    namen: dict = field(default_factory=dict)

    def monate(self) -> dict:
        """{month: {account: (at its start, debit, credit, at its end)}}, for every account in use that year."""
        out, stand = {}, dict.fromkeys(self.konten(), NULL) | self.anfang
        for m in range(1, 13):
            soll, haben = {}, {}
            for _, s in self.saetze:
                if s.datum.month == m:
                    for k, v in s.zeilen:
                        z = soll if v > 0 else haben
                        z[k] = z.get(k, NULL) + abs(v)
            out[m] = {k: (a, soll.get(k, NULL), haben.get(k, NULL), a + soll.get(k, NULL) - haben.get(k, NULL)) for k, a in stand.items()}
            stand = {k: x[3] for k, x in out[m].items()}
        return out

    def konten(self) -> list:
        return sorted({*self.anfang, *(k for _, s in self.saetze for k, _ in s.zeilen)})

    def ende(self) -> dict:
        out = dict(self.anfang)
        for _, s in self.saetze:
            for k, v in s.zeilen:
                out[k] = out.get(k, NULL) + v
        return {k: v for k, v in out.items() if v}


def jahre(daten: dict, b: Buecher, nur=()) -> list:
    """Every year of the books, or some. What was there before the first one is its opening balance."""
    belege, je_jahr = belege_je_buchung(daten), {}
    for n, s in nummeriert(b):
        je_jahr.setdefault(s.datum.year, []).append((n, s))
    alle = (Jahr(j, eroeffnung(b, j), je_jahr.get(j, []), belege, b.namen) for j in sorted(b.jahre) if not nur or j in nur)
    return [j for j in alle if j.saetze]


def quelle(s) -> str:
    return AUSZUG if s.angaben.get("datei") else ANGABE


def titel(s) -> str:
    """Payee and purpose in one text."""
    return " - ".join(t for t in (" ".join(str(s.text or "").split()), " ".join(str(s.zweck or "").split())) if t) or "ohne Text"


# ------------------------------------------------------------------ account numbers, for the standards that know no names
# the first three digits after the French chart (Plan comptable général), which FEC asks for; DATEV takes any
_KLASSE = {(AKTIVA, "Konto"): "512", (AKTIVA, "Immobilie"): "213", (AKTIVA, "Fahrzeug"): "218", (AKTIVA, "Depot"): "271", (AKTIVA, "Forderung"): "467",
           (AKTIVA,): "276", (SCHULDEN,): "164", VORJAHRE: "110", (KAPITAL,): "108", (EINNAHMEN,): "758", (AUSGABEN,): "658"}


def nummern(b: Buecher) -> dict:
    """account -> a number of 7 digits. Counted in the order of first use, so a new account changes no other's number."""
    out, je = {}, {}
    for k in [VORJAHRE, *(k for s in b.saetze for k, _ in s.zeilen)]:
        if k not in out:
            klasse = _KLASSE.get(k[:2]) or _KLASSE[k[:1]]
            je[klasse] = je.get(klasse, 0) + 1
            out[k] = f"{klasse}{je[klasse]:04d}"
    return out


# ------------------------------------------------------------------ what was read back against the year
def _ohne_null(d: dict) -> dict:
    return {k: v for k, v in d.items() if v}


def _netto(zeilen: list) -> dict:
    out = {}
    for k, v in zeilen:
        out[k] = out.get(k, NULL) + v
    return _ohne_null(out)


def vergleichen(j: Jahr, anfang: dict, saetze: dict, ende: dict | None = None, konto=":".join) -> list:
    """`saetze` {number: (day, [(account, amount)])}, accounts as `konto` writes them. [findings]"""
    out = []
    for was, ist, soll in (("Anfangsbestand", anfang, j.anfang), ("Endbestand", ende, j.ende())):
        if ist is not None:
            ist, soll = _ohne_null(ist), {konto(k): v for k, v in soll.items()}
            out += [f"{j.jahr}: {was} {k}: {ist.get(k, NULL)} statt {soll.get(k, NULL)} €" for k in sorted({*ist, *soll}) if ist.get(k) != soll.get(k)]
    soll = {n: (s.datum, _netto([(konto(k), v) for k, v in s.zeilen])) for n, s in j.saetze}
    ist = {n: (tag, _netto(zeilen)) for n, (tag, zeilen) in saetze.items()}
    return out + [f"{j.jahr}: Buchungssatz {n} steht anders in den Büchern" for n in sorted({*soll, *ist}) if soll.get(n) != ist.get(n)]
