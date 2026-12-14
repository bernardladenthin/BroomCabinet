# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""How good are the checks? Errors are planted one at a time into a copy of the data, and it is counted what finds them.

A check that is always green proves nothing. So the typical slips -- digits swapped, a sign lost, a booking missing or
twice, a wrong category, a wrong rate in the rules -- are made on purpose, and every check is asked whether it notices.
Nothing is written: all of it happens in memory, on the data as they were just read.

    at once     a check finds it in the first run, without knowing the right value: balances, the notice, GETTSIM
    hint        it is named as unusual (taxde/auffaellig.py), which does not fail the check
    self-test   only the comparison with Steuererklärungen.json finds it: an error that slips in after the data were
                accepted once is named, one that was in them from the start is not
    nothing     a blind spot

An error that changes no result at all (a digit in a figure below an allowance) is not counted as planted: there is
nothing to find. The errors are drawn with a fixed seed, so the same data give the same table.
"""
import random
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal as D

from . import gegenrechnung
from .auffaellig import Regelwerk, auffaellige, widersprueche
from .buchfuehrung import NichtMoeglich, befunde, buecher
from .ergebnis import als_json, lesen, unterschiede
from .gesamt import geprueft, haushalt_geprueft
from .rechner import Rechner
from .regeln import Regeln

ANZAHL, SAAT, VERSUCHE = 1000, 2026, 40          # errors planted, the seed, attempts for one that changes something
ERGEBNISSE = ("sofort", "hinweis", "selbsttest", "nichts")
# What of a return is no input to the tax: the notice is the measure, the rest is kept beside the return.
NICHT_STEUER = {"jahr", "bescheid", "haushalt", "todos", "ausgaben", "belege", "belege_ordner", "hinweise"}


# ------------------------------------------------------------------ one slip
def zahlendreher(x: D, w: random.Random):
    """Two neighbouring digits swapped, None where that changes nothing."""
    s = str(x)
    stellen = [i for i in range(len(s) - 1) if s[i:i + 2].isdigit() and s[i] != s[i + 1]]
    stellen += [i for i in range(len(s) - 2) if s[i].isdigit() and s[i + 1] == "." and s[i + 2].isdigit() and s[i] != s[i + 2]]
    if not stellen:
        return None
    i = w.choice(stellen)
    j = i + (2 if s[i + 1] == "." else 1)
    return D(s[:i] + s[j] + s[i + 1:j] + s[i] + s[j + 1:])


def andere_ziffer(x: D, w: random.Random):
    s = str(x)
    i = w.choice([i for i, c in enumerate(s) if c.isdigit()])
    return D(s[:i] + w.choice([c for c in "0123456789" if c != s[i]]) + s[i + 1:])


# ------------------------------------------------------------------ the books: errors of reading and sorting bookings
def _betrag(h, b, w):
    neu = (zahlendreher if w.random() < 0.5 else andere_ziffer)(b["betrag"], w)
    if neu is None or neu == b["betrag"]:
        return False
    b["betrag"] = neu


def _vorzeichen(h, b, w):
    b["betrag"] = -b["betrag"]


def _fehlt(h, b, w):
    h["buchungen"].remove(b)


def _doppelt(h, b, w):
    h["buchungen"].insert(h["buchungen"].index(b), dict(b))


def _datum(h, b, w):
    neu = date.fromisoformat(b["datum"]) + timedelta(days=w.choice((-1, 1)) * w.randint(28, 62))
    if str(neu.year) != b["datum"][:4]:
        return False
    b["datum"] = neu.isoformat()


def _konto(h, b, w):
    andere = [k["bezeichnung"] for k in h["konten"] if k["bezeichnung"] != b["konto"]]
    if not andere:
        return False
    b["konto"] = w.choice(andere)


def _kategorie(h, b, w):
    andere = sorted({(x["kategorie"], x["gruppe"]) for x in h["buchungen"] if x["kategorie"] and x["kategorie"] != b["kategorie"]
                     and (x["betrag"] > 0) == (b["betrag"] > 0)})
    if not b["kategorie"] or b["umbuchung"] or not andere:
        return False
    b["kategorie"], b["gruppe"] = w.choice(andere)


def _umbuchung(h, b, w):
    if b["umbuchung"] or not b["kategorie"]:
        return False
    b.update(umbuchung=True, kategorie="", gruppe="")


def _vertauscht(h, b, w):
    andere = [x for x in h["buchungen"] if x["datei"] == b["datei"] and x["betrag"] != b["betrag"] and x["kategorie"] != b["kategorie"]]
    if not andere:
        return False
    x = w.choice(andere)
    x["betrag"], b["betrag"] = b["betrag"], x["betrag"]


def _auszug(h, b, w):
    h["buchungen"] = [x for x in h["buchungen"] if x["datei"] != b["datei"]]
    for k in h["konten"]:
        k["auszuege"] = [a for a in k.get("auszuege") or [] if a["datei"] != b["datei"]]


def _wert(h, b, w):
    """A value typed wrong: house, car, savings without statements. The household's wealth changes with it."""
    mit_auszug = {k["bezeichnung"] for k in h["konten"] if "saldo_ende" in k}
    werte = [v for v in h["vermoegen"] if v["betrag"] and v["bezeichnung"] not in mit_auszug and not v.get("vorjahr")]
    if not werte:
        return False
    v = w.choice(werte)
    neu = zahlendreher(v["betrag"], w) or andere_ziffer(v["betrag"], w)
    h["summen"]["vermoegen"]["netto"] += neu - v["betrag"]
    v["betrag"] = neu


BUCHUNGEN = {"Betrag verlesen (eine Ziffer oder zwei vertauscht)": _betrag, "Vorzeichen falsch": _vorzeichen,
             "Buchung fehlt": _fehlt, "Buchung doppelt": _doppelt, "Datum um ein bis zwei Monate falsch": _datum,
             "Buchung auf dem falschen Konto": _konto, "Beträge zweier Buchungen eines Auszugs vertauscht": _vertauscht,
             "ganzer Kontoauszug fehlt": _auszug, "falsche Kategorie": _kategorie, "Ausgabe als Umbuchung verbucht": _umbuchung,
             "Wert falsch eingetragen (Haus, Auto, Guthaben)": _wert}


def _hinweise(daten: dict, regelwerk: Regelwerk) -> set:
    return {(a.quelle, a.buchung["datum"], a.buchung["text"], a.buchung["betrag"], a.buchung["kategorie"])
            for a in [*auffaellige(daten), *widersprueche(daten, regelwerk)]}


def _summen(h: dict) -> tuple:
    """What the self-test compares of a household, worked out from its bookings (as taxde/haushalt.py ist_summen does)."""
    je = {}
    for b in h["buchungen"]:
        k = "umbuchung" if b["umbuchung"] else "offen" if not b["kategorie"] else "ein" if b["betrag"] > 0 else "sparen" if b.get("art") else "aus"
        je[k] = je.get(k, D("0")) + b["betrag"]
    return len(h["buchungen"]), je, h["summen"]["vermoegen"], haushalt_geprueft(h)


def probe_buchungen(daten: dict, art, w: random.Random, vorher: set, regelwerk: Regelwerk):
    """Plants one error and names who finds it; `vorher`: the hints there are without it."""
    for _ in range(VERSUCHE):
        schluessel = w.choice([k for k, x in daten["erklaerungen"].items() if ((x.get("anzeige") or {}).get("haushalt") or {}).get("buchungen")])
        block = daten["erklaerungen"][schluessel]
        alt = block["anzeige"]["haushalt"]
        h = deepcopy({"summen": alt["summen"], **{k: alt.get(k) or [] for k in ("konten", "buchungen", "vermoegen")}})
        if art(h, w.choice(h["buchungen"]), w) is False:
            continue
        neu = {**alt, **h}
        kopie = {"erklaerungen": {**daten["erklaerungen"], schluessel: {**block, "anzeige": {**block["anzeige"], "haushalt": neu}}}}
        try:
            if befunde(buecher(kopie)):
                return "sofort"
        except (NichtMoeglich, KeyError, ValueError):
            return "sofort"
        if _hinweise(kopie, regelwerk) - vorher:
            return "hinweis"
        return "selbsttest" if _summen(neu) != _summen(alt) else "nichts"
    return None


# ------------------------------------------------------------------ the return: errors of typing
def _zahlen(x, pfad=()):
    """Every number of a return as (container, key): booleans and texts are none."""
    for k, v in x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ():
        if isinstance(x, dict) and not pfad and k in NICHT_STEUER:
            continue
        if isinstance(v, (int, float, D)) and not isinstance(v, bool):
            yield x, k
        else:
            yield from _zahlen(v, (*pfad, k))


def _listen(x, pfad=()):
    """Every list of items of a return."""
    for k, v in x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ():
        if isinstance(x, dict) and (k == "belege" or not pfad and k in NICHT_STEUER):
            continue
        if isinstance(v, list) and v and isinstance(v[0], dict):
            yield v
        yield from _listen(v, (*pfad, k))


def _getippt(d, w):
    x, k = w.choice(list(_zahlen(d)))
    neu = zahlendreher(D(str(x[k])), w) or andere_ziffer(D(str(x[k])), w)
    x[k] = int(neu) if isinstance(x[k], int) else neu


def _komma(d, w):
    x, k = w.choice(list(_zahlen(d)))
    x[k] = x[k] * 10


def _posten_fehlt(d, w):
    liste = w.choice(list(_listen(d)))
    del liste[w.randrange(len(liste))]


def _posten_doppelt(d, w):
    liste = w.choice(list(_listen(d)))
    liste.append(deepcopy(w.choice(liste)))


ERKLAERUNG = {"Zahl in der Steuererklärung vertippt": _getippt, "Komma verrutscht (zehnfach)": _komma,
              "Posten in der Steuererklärung vergessen": _posten_fehlt, "Posten in der Steuererklärung doppelt": _posten_doppelt}


def _ergebnis(d: dict, pfad, r=None):
    rechner = Rechner(d, pfad)
    if r is not None:
        rechner.r = r
    e = rechner.rechnen()
    return e, lesen(als_json(geprueft(e)))


def _abweichung(e) -> bool:
    return any(fa != sim for _, fa, sim in e.simulation.abgleich)


def probe_erklaerung(erklaerungen: list, art, w: random.Random):
    """`erklaerungen`: [(data without the household, path, checked part)]."""
    for _ in range(VERSUCHE):
        daten, pfad, vorher = w.choice(erklaerungen)
        d = deepcopy(daten)
        art(d, w)
        try:
            e, neu = _ergebnis(d, pfad)
        except Exception:                                    # noqa: BLE001 -- refused: named as the return's error
            return "sofort"
        if not unterschiede(vorher, neu):
            continue
        return "sofort" if _abweichung(e) else "selbsttest"
    return None


# ------------------------------------------------------------------ the rules of a year
def probe_regel(erklaerungen: list, antworten: dict, w: random.Random):
    """A digit of the year's rules wrong: ("sofort" | ..., whether GETTSIM, whether the notice finds it)."""
    for _ in range(VERSUCHE):
        daten, pfad, vorher = w.choice(erklaerungen)
        rechner = Rechner(deepcopy(daten), pfad)
        werte = deepcopy(rechner.r._w)
        x, k = w.choice([(x, k) for x, k in _zahlen({k: v for k, v in werte.items() if k not in ("zeilen", "zeilen_geprueft")}) if x[k]])
        x[k] = zahlendreher(x[k], w) or andere_ziffer(x[k], w)
        # a top-level number sits in the filtered copy, not in `werte`
        if k in werte and not isinstance(werte[k], (dict, list)) and isinstance(x, dict) and x.get("grundfreibetrag") is not None:
            werte[k] = x[k]
        r = Regeln(rechner.jahr, werte)
        fremd = antworten.get(str(rechner.jahr))
        try:
            g = bool(fremd and gegenrechnung.vergleiche_jahr(r, fremd["antwort"], fremd["zve"], fremd["steuer"]))
            e, neu = _ergebnis(deepcopy(daten), pfad, r)
        except Exception:                                    # noqa: BLE001
            return "sofort"
        if g or _abweichung(e):
            return "sofort"
        if unterschiede(vorher, neu):
            return "selbsttest"
    return None


# ------------------------------------------------------------------ all of it
def proben(daten: dict, erklaerungen: list, anzahl: int = ANZAHL, saat: int = SAAT, programm=None, fortschritt=None) -> list:
    """[(area, kind of error, {each of ERGEBNISSE: how many})]. `daten`: gesamt.bauen's result;
    `erklaerungen`: [(data of a return, its path)]; `programm`: the Python GETTSIM is installed in, or None."""
    steuer = []
    for d, pfad in erklaerungen:
        d = {k: v for k, v in d.items() if k != "haushalt"}
        try:
            e, g = _ergebnis(deepcopy(d), pfad)
        except Exception:                                    # noqa: BLE001 -- the self-test names it
            continue
        if not e.simulation.fehlt:
            steuer.append((d, pfad, g))
    antworten = {}
    if programm and steuer:
        from .regeln import regeln
        jahre = sorted({int(d["jahr"]) for d, *_ in steuer})
        auftrag = {str(j): {"zve": gegenrechnung.betraege(regeln(j)), "steuer": gegenrechnung.steuern(regeln(j)), "faelle": []} for j in jahre}
        antworten = {j: {**auftrag[j], "antwort": a} for j, a in gegenrechnung.fragen(programm, auftrag)["jahre"].items()}
    plan = []
    if any(((x.get("anzeige") or {}).get("haushalt") or {}).get("buchungen") for x in daten["erklaerungen"].values()):
        regelwerk = Regelwerk([d for d, _ in erklaerungen])
        hinweise = _hinweise(daten, regelwerk)
        plan += [("Buchführung", name, lambda w, art=art: probe_buchungen(daten, art, w, hinweise, regelwerk)) for name, art in BUCHUNGEN.items()]
    if steuer:
        plan += [("Steuererklärung", name, lambda w, art=art: probe_erklaerung(steuer, art, w)) for name, art in ERKLAERUNG.items()]
        plan.append(("Steuerregeln", "Zahl in den Regeln eines Jahres falsch", lambda w: probe_regel(steuer, antworten, w)))
    out = []
    for i, (bereich, name, probe) in enumerate(plan):
        w = random.Random(f"{saat}/{name}")
        n = anzahl // len(plan) + (i < anzahl % len(plan))
        zaehler = dict.fromkeys(ERGEBNISSE, 0)
        for _ in range(n):
            x = probe(w)
            if x:
                zaehler[x] += 1
        out.append((bereich, name, zaehler))
        if fortschritt:
            fortschritt(i + 1, len(plan))
    return out
