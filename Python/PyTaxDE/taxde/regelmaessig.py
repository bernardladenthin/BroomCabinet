# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Regular receipts: what has to arrive again and again -- the invoice, the debit, the yearly statement --
and what of it is missing.

One file beside the returns, `Regelmäßige Belege.yaml`, holds for all years; nothing is copied once a year:

    belege_ordner: "../.."          # optional: the folder the receipts are relative to (default: this file's)
    regelmaessige_belege:
      - bezeichnung: Strom          # twelve invoices and twelve debits a year
        zyklus: monatlich           # as in a contract: monatlich, vierteljährlich, jährlich, "alle 2 jahre", 2 ...
        von: 2025-08                # the first month in which one is due; `bis:` the last one, optional
        belege: ["Verträge/Strom/Rechnung_{jahr}-{monat}-{tag}*.pdf"]
        buchung: {muster: "Stadtwerke"}         # or {vertrag: "Strom"}: the bookings of that contract
      - bezeichnung: Kfz-Versicherung           # once a year, the invoice before the debit
        zyklus: jährlich
        monat: 4                    # the month it is due in (default: the last one of the period)
        von: 2020-04
        belege: [{muster: "Kfz/*Rechnung*.pdf", betrag: 'Gesamtbetrag ([\\d.,]+)'}]
        buchung: {muster: "Versicherung AG", zweck: "AB-C-123"}
        quelle: "Postfach im Kundenportal"      # where to fetch it, said with every missing one
        ausnahmen: [{zeitraum: 2021, fehlt: beleg, grund: "nie verschickt"}]
      - bezeichnung: Standmitteilung            # a document only: no `buchung:`
        zyklus: jährlich
        von: 2019-12
        belege: ["Vorsorge/* Standmitteilung/*.pdf"]
      - bezeichnung: Cloud-Rechnungen           # no `zyklus:`: every booking found needs a receipt
        von: 2026-01
        belege: ["Cloud/*.pdf"]
        buchung: {muster: "CLOUD"}

A period is the calendar month, quarter, half year or year of the cycle. Each receipt and each booking goes into
the period of its date; a second one near the edge of an empty neighbour goes there (a debit on the last day of
the month before) -- of receipts only one of another day: two files of one day are one receipt and its copy.
`versatz: -1` says that receipts are dated that many months before their period (beside a pattern: only its
receipts; in `buchung:` the same for bookings). `frist:` is how many days after the month it is due something
counts as missing (default 14; without `zyklus:` after the booking).

THE BOOKINGS are those whose text matches `muster:` and whose purpose matches `zweck:`, less those that match
`ohne:`, or those of the contract `vertrag:`; `konto:` keeps to one account. Only bookings in the usual direction
count, that of most of them: money coming back does not stand for a debit. `gutschrift: true` lets both count (a
yearly bill that ends now in a payment, now in a refund). Without `zyklus:` every booking counts and takes the
receipt of its amount, else the nearest, at most `abstand:` days away (default 40).

THE DATE OF A RECEIPT comes from its name: from the placeholders {jahr} {jj} {monat} {tag} of the pattern, else
from `datum:` (a regular expression on the path, groups jahr / jj / monat / tag), else from `text:` (the same on
the text of the PDF, or one group with a date or a month like "November 2026"), else from any ISO or German date
in the name or the folder. `zeitraum: 2025-03` beside a pattern fixes its period. `betrag:` reads the amount of
the PDF, which is then compared with the booking. `ohne:` leaves out files whose path matches.

EXCEPTIONS (`ausnahmen:`) name a `zeitraum:` or `von:` / `bis:` (either may be open), the `grund:`, and with `fehlt:`
whether only the receipt or only the booking is excused. `gruppe:` and `notiz:` are only shown.

THE CONTRACTS of the last return that no entry asks about are listed. An entry covers those its bookings belong
to; `vertraege: [Hausrat, Glas]` names others, when one debit pays several or a contract has no `erkennen:`.

WHAT IS MISSING is told apart: a receipt that is not there (with the name it should have: the pointer exists
before the file does), a booking that is not there, and a booking that cannot be there because the statement of
the account is missing. Not due yet is not missing, and nothing is said of the years before the first statement.
All of it depends on the day, so it never enters the compared part of Steuererklärungen.json.
"""
import glob
import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from . import grenzen
from .haushalt import konten_lesen, zyklus_monate
from .kontoauszug import pdf_text
from .posten import cent, datum, fmt, monat, muster, tag, zahl

DATEI = "Regelmäßige Belege.yaml"
EINTRAG_KEYS = {"bezeichnung", "gruppe", "zyklus", "monat", "von", "bis", "frist", "versatz", "belege", "buchung",
                "quelle", "ausnahmen", "notiz", "abstand", "vertraege"}
MUSTER_KEYS = {"muster", "datum", "text", "betrag", "versatz", "zeitraum", "ohne"}
BUCHUNG_KEYS = {"muster", "zweck", "konto", "vertrag", "versatz", "ohne", "gutschrift"}
PLATZHALTER = {"{jahr}": r"(?P<jahr>(?:19|20)\d\d)", "{jj}": r"(?P<jj>\d\d)", "{monat}": r"(?P<monat>\d\d)", "{tag}": r"(?P<tag>\d\d)"}
DATUM_IM_NAMEN = [re.compile(x) for x in (
    r"(?<!\d)(?P<jahr>(?:19|20)\d\d)(?P<t>[-_.]?)(?P<monat>0[1-9]|1[0-2])(?P=t)(?P<tag>[0-2]\d|3[01])(?!\d)",
    r"(?<!\d)(?P<tag>[0-2]\d|3[01])(?P<t>[-_.])(?P<monat>0[1-9]|1[0-2])(?P=t)(?P<jahr>(?:19|20)\d\d)(?!\d)",
    r"(?<!\d)(?P<jahr>(?:19|20)\d\d)[-_](?P<monat>0[1-9]|1[0-2])(?!\d)")]
MONATE = ("jan", "feb", "mär", "apr", "mai", "jun", "jul", "aug", "sep", "okt", "nov", "dez")


# ------------------------------------------------------------------ months as numbers: year × 12 + month − 1
def _nr(j: int, m: int) -> int:
    return j * 12 + m - 1


def _nr_von(d: date) -> int:
    return _nr(d.year, d.month)


def _erster(nr: int) -> date:
    return date(nr // 12, nr % 12 + 1, 1)


def _letzter(nr: int) -> date:
    return _erster(nr + 1) - timedelta(days=1)


def _tag_im_monat(nr: int, t: int) -> date:
    """That day of the month; a day it does not have becomes its first (00) or its last."""
    return min(_erster(nr) + timedelta(days=max(t, 1) - 1), _letzter(nr))


def _schieben(d: date, monate: int) -> date:
    return _tag_im_monat(_nr_von(d) + monate, d.day)


def _monatsname(t: str) -> int:
    """1 to 12 from "November", "Nov.", "11"; 0 if it is no month."""
    if t.isdigit():
        return int(t) if 1 <= int(t) <= 12 else 0
    t = t.lower().replace("mrz", "mär").replace("maer", "mär")[:3]
    return MONATE.index(t) + 1 if t in MONATE else 0


# ------------------------------------------------------------------ what the file says
@dataclass
class Quelle:
    """One pattern of `belege:`."""
    muster: str
    datum: object = None
    text: object = None
    betrag: object = None
    ohne: object = None
    versatz: int = 0
    zeitraum: str = ""


@dataclass
class Beleg:
    pfad: Path
    datum: date
    betrag: object = None
    versatz: int = 0
    genau: int = 2                                  # what its date says: 2 the day, 1 the month, 0 only the year
    fest: bool = False                              # its period is given (`zeitraum:`)


@dataclass
class Zeitraum:
    """A period (or, without a cycle, one booking) with what belongs to it. Only facts, nothing that depends on
    the day: that is zustand()."""
    von: date
    bis: date
    monat: int                                      # the month it is due in, as a number
    faellig: date                                   # after this day something missing is missing
    erwartet: bool = True                           # due within `von:` and `bis:` of the entry
    zeiger: str = ""                                # the name the receipt should have
    belege: list = field(default_factory=list)      # Beleg
    buchungen: list = field(default_factory=list)   # kontoauszug.Buchung
    gegen: list = field(default_factory=list)       # those in the other direction: shown, but they prove nothing
    auszug: str = "da"                              # da, fehlt, or "" (before the first statement: nothing to say)
    konto: str = ""                                 # the account(s) that says it of
    ausnahme_beleg: str = ""
    ausnahme_buchung: str = ""

    @property
    def jahr(self) -> int:
        return self.monat // 12


@dataclass
class Eintrag:
    bezeichnung: str
    gruppe: str
    zyklus: int                                     # months; 0: every booking needs a receipt
    monat: int
    von: int
    bis: object                                     # int or None
    frist: int
    abstand: int
    quellen: list
    buchung: dict
    quelle: str
    notiz: str
    ausnahmen: list
    vertraege: list = field(default_factory=list)   # contracts it covers, beside those of its bookings
    zeitraeume: list = field(default_factory=list)
    danach: list = field(default_factory=list)      # the bookings after its end
    befunde: list = field(default_factory=list)

    def erwartet(self, nr: int) -> bool:
        return self.von <= nr and (self.bis is None or nr <= self.bis)


def _unbekannt(p: dict, erlaubt: set, stelle: str):
    if u := set(p) - erlaubt:
        raise ValueError(f"{stelle}: unbekannte Angabe {', '.join(sorted(map(str, u)))}")


def _block(p, stelle: str) -> dict:
    if not isinstance(p, dict):
        raise ValueError(f"{stelle}: {p!r} ist kein Block mit Angaben")
    return p


def _ganz(p: dict, name: str, standard: int, stelle: str) -> int:
    """A whole number; left out or empty: the default."""
    x = p.get(name)
    if x is None:
        return standard
    if isinstance(x, bool) or not isinstance(x, int):
        raise ValueError(f"{stelle}: {name}: {x!r} ist keine ganze Zahl")
    return x


def _namen(x) -> list:
    return [str(n) for n in (x if isinstance(x, list) else [x] if x else [])]


def _quelle(q, versatz: int, stelle: str) -> Quelle:
    q = {"muster": q} if isinstance(q, str) else _block(q, f"{stelle}: belege")
    _unbekannt(q, MUSTER_KEYS, f"{stelle}: belege")
    if not q.get("muster"):
        raise ValueError(f"{stelle}: belege: muster fehlt")
    regex = {k: muster(q[k], f"{stelle}: belege: {k}", re.IGNORECASE | re.MULTILINE)
             for k in ("datum", "text", "betrag", "ohne") if q.get(k)}
    if q.get("zeitraum"):
        _spanne(q["zeitraum"])
    return Quelle(str(q["muster"]), versatz=0 if q.get("zeitraum") else _ganz(q, "versatz", versatz, stelle),
                  zeitraum=str(q.get("zeitraum") or ""), **regex)


def _spanne(x) -> tuple:
    """(first, last) month of "2024" or "2024-03"."""
    if re.fullmatch(r"\d{4}", str(x)):
        return _nr(int(x), 1), _nr(int(x), 12)
    j, m = monat(x)
    if not 1 <= m <= 12:
        raise ValueError(f"{x!r}: einen Monat {m} gibt es nicht")
    return _nr(j, m), _nr(j, m)


def _ausnahme(a: dict, stelle: str) -> dict:
    stelle += ": ausnahmen"
    _unbekannt(_block(a, stelle), {"zeitraum", "von", "bis", "fehlt", "grund"}, stelle)
    if not str(a.get("grund") or "").strip():
        raise ValueError(f"{stelle}: grund fehlt")
    if ("zeitraum" in a) == ("von" in a or "bis" in a):
        raise ValueError(f"{stelle}: zeitraum: oder von:/bis:, genau eines")
    if a.get("fehlt") not in (None, "beleg", "buchung"):
        raise ValueError(f"{stelle}: fehlt: beleg oder buchung (ohne Angabe beides)")
    if "zeitraum" in a:
        von, bis = _spanne(a["zeitraum"])
    else:
        von = _spanne(a["von"])[0] if a.get("von") else 0
        bis = _spanne(a["bis"])[1] if a.get("bis") else _nr(9999, 12)
    if bis < von:
        raise ValueError(f"{stelle}: bis liegt vor von")
    return {"von": von, "bis": bis, "fehlt": a.get("fehlt"), "grund": str(a["grund"])}


def _buchung(b, stelle: str) -> dict:
    if not b:
        return {}
    stelle += ": buchung"
    _unbekannt(_block(b, stelle), BUCHUNG_KEYS, stelle)
    if not (b.get("muster") or b.get("zweck") or b.get("vertrag")):
        raise ValueError(f"{stelle}: muster, zweck oder vertrag fehlt")
    return {"konto": str(b.get("konto") or ""), "vertrag": _namen(b.get("vertrag")),
            "versatz": _ganz(b, "versatz", 0, stelle), "gutschrift": bool(b.get("gutschrift")),
            **{k: muster(b[k], f"{stelle}: {k}", re.IGNORECASE) if b.get(k) else None for k in ("muster", "zweck", "ohne")}}


def eintrag(p: dict) -> Eintrag:
    """One entry of the file, checked."""
    _block(p, "regelmaessige_belege")
    name = str(p.get("bezeichnung") or "?")
    stelle = f"regelmaessige_belege: {name}"
    _unbekannt(p, EINTRAG_KEYS, stelle)
    if not p.get("von"):
        raise ValueError(f"{stelle}: von fehlt (der erste Monat, in dem etwas fällig ist)")
    if not p.get("belege") and not p.get("buchung"):
        raise ValueError(f"{stelle}: belege oder buchung fehlt")
    zyklus = zyklus_monate(p["zyklus"]) if p.get("zyklus") else 0
    if zyklus and (12 % zyklus if zyklus < 12 else zyklus % 12):
        raise ValueError(f"{stelle}: zyklus {p['zyklus']!r}: ein Teiler von 12 Monaten oder ganze Jahre")
    if not zyklus and not (p.get("belege") and p.get("buchung")):
        raise ValueError(f"{stelle}: zyklus fehlt (ohne ihn braucht jede Buchung einen Beleg: belege und buchung angeben)")
    m = _ganz(p, "monat", 0, stelle)
    if m and not 1 <= m <= min(zyklus, 12):
        raise ValueError(f"{stelle}: monat {m}: der (erste) Monat der Fälligkeit, 1 bis {min(zyklus, 12)} bei diesem zyklus")
    von, bis = _spanne(p["von"])[0], _spanne(p["bis"])[1] if p.get("bis") else None
    if bis is not None and bis < von:
        raise ValueError(f"{stelle}: bis liegt vor von")
    if zyklus and bis is not None and not any((nr - _nr(von // 12, 1)) % zyklus == (m or zyklus) - 1 for nr in range(von, bis + 1)):
        raise ValueError(f"{stelle}: zwischen von und bis ist nichts fällig")
    belege, ausnahmen = p.get("belege") or [], p.get("ausnahmen") or []
    if not isinstance(ausnahmen, list):
        raise ValueError(f"{stelle}: ausnahmen: muss eine Liste sein")
    return Eintrag(name, str(p.get("gruppe") or ""), zyklus, m, von, bis,
                   _ganz(p, "frist", grenzen.BELEG_FRIST_TAGE, stelle), _ganz(p, "abstand", grenzen.BELEG_ABSTAND_TAGE, stelle),
                   [_quelle(q, _ganz(p, "versatz", 0, stelle), stelle) for q in (belege if isinstance(belege, list) else [belege])],
                   _buchung(p.get("buchung"), stelle), str(p.get("quelle") or ""), str(p.get("notiz") or ""),
                   [_ausnahme(a, stelle) for a in ausnahmen], _namen(p.get("vertraege")))


# ------------------------------------------------------------------ the date and the amount of a receipt
def _aus_treffer(m):
    """(date, what is known: Beleg.genau) from a match with the groups jahr / jj / monat / tag, or with one group
    that holds a date ("05.11.2026", "5. November 2026") or a month ("November 2026"); None if it says none."""
    g = {k: v for k, v in m.groupdict().items() if v}
    if "jahr" in g or "jj" in g:
        j = int(g["jahr"]) if "jahr" in g else 2000 + int(g["jj"])
        if "monat" not in g:
            return date(j, 7, 1), 0
        mo, t = _monatsname(g["monat"]), int(g.get("tag") or 0)
        return (_tag_im_monat(_nr(j, mo), t), 2 if t else 1) if mo else None
    t = next((x for x in m.groups() if x), m.group(0)).strip()
    if w := re.fullmatch(r"(?:(\d{1,2})\.\s*)?([^\W\d_]+|\d{1,2})[.\s/]\s*(\d{4}|\d\d)", t):
        mo, j = _monatsname(w.group(2)), int(w.group(3))
        return (_tag_im_monat(_nr(j if j > 99 else 2000 + j, mo), int(w.group(1) or 1)), 2 if w.group(1) else 1) if mo else None
    try:
        return datum(t), 1 if re.fullmatch(r"\d{4}-\d{1,2}", t) else 2
    except ValueError:
        return None


def _platzhalter(m: str):
    """The pattern as a regular expression that reads its placeholders; None if it has none."""
    out, namen = "", set()
    for t in re.findall(r"\{\w+\}|\*\*/|\*|\?|.", m):
        if t in PLATZHALTER:
            n = t[1:-1]
            out += f"(?P={n})" if n in namen else PLATZHALTER[t]
            namen.add(n)
        else:
            out += {"**/": "(?:.*/)?", "*": "[^/]*?", "?": "[^/]"}.get(t) or re.escape(t)
    return re.compile(out, re.IGNORECASE) if namen & {"jahr", "jj"} else None


def _suchmuster(m: str) -> str:
    for p, n in (("{jahr}", 4), ("{jj}", 2), ("{monat}", 2), ("{tag}", 2)):
        m = m.replace(p, "[0-9]" * n)
    return m


def _text(pfad: Path) -> str:
    return pdf_text(pfad) if pfad.suffix.lower() == ".pdf" else pfad.read_text(encoding="utf-8", errors="replace")


def _datum(q: Quelle, regex, rel: str, pfad: Path):
    """(date, what is known of it) of a receipt, or None."""
    if q.zeitraum:
        von, bis = _spanne(q.zeitraum)
        return (_erster(von), 1) if von == bis else (date(von // 12, 7, 1), 0)
    if regex is not None and (m := regex.fullmatch(rel)):
        return _aus_treffer(m)
    if q.datum is not None:
        return _aus_treffer(m) if (m := q.datum.search(rel)) else None
    if q.text is not None:
        return _aus_treffer(m) if (m := q.text.search(_text(pfad))) else None
    for teil in reversed(rel.split("/")):           # the name first, then its folders from the inside out
        for r in DATUM_IM_NAMEN:
            if m := r.search(teil):
                return _aus_treffer(m)
    return None


def belege_lesen(e: Eintrag, basis: Path) -> list:
    """Every receipt its patterns find, by date; each file once, read as the first pattern that names it says."""
    out, gesehen = [], set()
    for q in e.quellen:
        regex = _platzhalter(q.muster)
        for t in sorted(glob.glob(str(basis / _suchmuster(q.muster)), recursive=True)):
            p = Path(t)
            rel = Path(os.path.relpath(p, basis)).as_posix()
            if not p.is_file() or rel in gesehen or (q.ohne is not None and q.ohne.search(rel)):
                continue
            gesehen.add(rel)
            try:
                d, betrag = _datum(q, regex, rel, p), None
                if q.betrag is not None:
                    if m := q.betrag.search(_text(p)):
                        betrag = abs(zahl(next((x for x in m.groups() if x), m.group(0))))
                    else:
                        e.befunde.append(f"Betrag nicht gefunden: {rel}")
            except Exception as f:                  # one broken PDF must not hide the others
                e.befunde.append(f"nicht lesbar: {rel} ({type(f).__name__}: {f})")
                continue
            if d is None:
                e.befunde.append(f"kein Datum gefunden: {rel}")
            elif not d[1] and e.zyklus < 12:
                e.befunde.append(f"nur das Jahr bekannt, gebraucht wird der Monat: {rel}")
            else:
                out.append(Beleg(p, d[0], betrag, q.versatz, d[1], bool(q.zeitraum)))
    return sorted(out, key=lambda b: (b.datum, str(b.pfad)))


def _zeiger(e: Eintrag, nr: int) -> str:
    """The name the missing receipt should have: the last pattern without a fixed period, its placeholders filled
    in (the day stays open, and the month where the cycle does not say it)."""
    q = next((q for q in reversed(e.quellen) if not q.zeitraum), None)
    if q is None:
        return ""
    d = _erster(nr + q.versatz)
    return (q.muster.replace("{jahr}", f"{d:%Y}").replace("{jj}", f"{d:%y}")
            .replace("{monat}", f"{d:%m}" if e.monat or e.zyklus < 2 else "MM").replace("{tag}", "TT"))


# ------------------------------------------------------------------ the accounts: which days their statements cover
def deckung(jahre: list) -> dict:
    """{account: [(first day, last day)]} from the statements of all years. An interval ends where the next
    statement does not begin with the balance this one ended with: one is missing between them. Without balances the
    dates decide, and so they do when both are 0, which says little. Of each statement counts only the part in the
    year of the return that reads it: its other bookings are not read."""
    je = {}
    for h in jahre:
        for k in h.konten:
            for a in k["auszuege"]:
                if a["von"]:
                    von, bis = max(date.fromisoformat(a["von"]), date(h.jahr, 1, 1)), min(date.fromisoformat(a["bis"]), date(h.jahr, 12, 31))
                    if von <= bis:
                        je.setdefault(k["bezeichnung"], {})[a["datei"], von] = (
                            von, bis, *(a.get("eigen") or (a.get("alter_saldo"), a.get("neuer_saldo"))))
    out = {}
    for konto, auszuege in je.items():
        liste = []
        for von, bis, alt, neu in sorted(auszuege.values(), key=lambda a: a[:2]):
            if liste:
                beginn, ende, saldo = liste[-1]
                luecke = (von - ende).days
                if luecke <= 1:
                    schliesst_an = True
                elif None in (saldo, alt):
                    schliesst_an = luecke <= 2 * grenzen.AUSZUG_RAND_TAGE
                else:
                    schliesst_an = saldo == alt and (saldo != 0 or luecke <= grenzen.MONATLICH_LUECKE_TAGE)
                if schliesst_an:
                    if bis >= ende:
                        liste[-1] = (beginn, bis, neu)
                    continue
            liste.append((von, bis, neu))
        out[konto] = [x[:2] for x in liste]
    return out


def _gedeckt(intervalle: list, von: int, faellig: int) -> str:
    """Whether the statements cover the months from `von` to the one something is due in: da, fehlt, or "" in the
    years before the first statement. The first interval need only cover the month it is due in: the account may
    have been opened during the year."""
    if not intervalle:
        return "fehlt"
    if faellig // 12 < intervalle[0][0].year:
        return ""
    rand = timedelta(days=grenzen.AUSZUG_RAND_TAGE)      # between two bookings, or the last one and the statement's end
    return "da" if any(a <= _erster(von if n else faellig) + rand and b >= _letzter(faellig) - rand
                       for n, (a, b) in enumerate(intervalle)) else "fehlt"


def _auszug(e: Eintrag, z: Zeitraum, konten: dict, eigene: list):
    """Sets z.auszug and z.konto. The accounts asked are those of the entry's bookings next before and after the
    period, or all of them if it has none."""
    versatz = e.buchung["versatz"]
    if e.buchung["konto"]:
        namen = [e.buchung["konto"]]
    else:
        davor = [x.konto for x in eigene if _nr_von(x.datum) - versatz < _nr_von(z.von)]
        danach = [x.konto for x in eigene if _nr_von(x.datum) - versatz >= _nr_von(z.von)]
        namen = sorted({*davor[-1:], *danach[:1]}) or list(konten)
    je = {n: _gedeckt(konten.get(n, []), _nr_von(z.von) + versatz, z.monat + versatz) for n in namen}
    z.auszug = next((s for s in ("fehlt", "da") if s in je.values()), "" if je else "fehlt")
    z.konto = ", ".join(n for n in namen if je[n] == z.auszug)


# ------------------------------------------------------------------ periods, and what goes into them
def _zeitraeume(e: Eintrag, bis_jahr: int) -> list:
    """The periods of the cycle from the year of `von:` to the end of `bis_jahr`, and the one before them: a debit
    for January may lie in December."""
    out = []
    for start in range(_nr(e.von // 12, 1) - e.zyklus, _nr(bis_jahr, 12) + 1, e.zyklus):
        ende = start + e.zyklus - 1
        nr = start + e.monat - 1 if e.monat else ende
        out.append(Zeitraum(_erster(start), _letzter(ende), nr, _letzter(nr) + timedelta(days=e.frist), e.erwartet(nr), _zeiger(e, nr)))
    return out


def _verteilen(posten: list, e: Eintrag, feld: str, versatz):
    """Puts each item into the period of its date (less its offset). Then an empty period that expects one takes a
    surplus item of a neighbour lying close to it."""
    def tag_von(x):
        return _schieben(x.datum, -versatz(x))

    def heim(x):
        if getattr(x, "genau", 2) == 0:             # only the year is known: the one _zeiger() puts into the name
            for z in e.zeitraeume:
                if (z.monat + versatz(x)) // 12 == x.datum.year:
                    return z
        return next((z for z in e.zeitraeume if z.von <= tag_von(x) <= z.bis), None)

    def frei(x, liste, nachbar, z):
        """Whether the neighbour can give it to the period z."""
        if getattr(x, "fest", False) or getattr(x, "genau", 2) < 2 or not z.von - naehe <= tag_von(x) <= z.bis + naehe:
            return False
        # another one has to stay, of the receipts one of another day: else only the copy would go
        return not nachbar.erwartet or any(y is not x and (feld == "buchungen" or y.datum != x.datum) for y in liste)

    for x in posten:
        if z := heim(x):
            getattr(z, feld).append(x)
        elif feld == "belege" and tag_von(x) > _letzter(_nr_von(e.zeitraeume[-1].bis) + 12):
            e.befunde.append(f"Datum liegt in der Zukunft: {x.pfad.name} ({tag(x.datum)})")
    naehe = timedelta(days=min(grenzen.BELEG_RAND_TAGE * e.zyklus, grenzen.BELEG_RAND_TAGE_HOECHSTENS))
    for i, z in enumerate(e.zeitraeume):
        if getattr(z, feld) or not z.erwartet:
            continue
        for k in (i - 1, i + 1):
            if not 0 <= k < len(e.zeitraeume):
                continue
            liste = getattr(e.zeitraeume[k], feld)
            if nah := [x for x in liste if frei(x, liste, e.zeitraeume[k], z)]:
                x = nah[-1 if k < i else 0]
                liste.remove(x)
                getattr(z, feld).append(x)
                break


def _je_buchung(e: Eintrag, buchungen: list, belege: list):
    """No cycle: every booking is its own period, and takes the receipt of its amount, else the nearest by date."""
    for b in buchungen:
        nr = _nr_von(b.datum)
        if e.erwartet(nr):
            e.zeitraeume.append(Zeitraum(b.datum, b.datum, nr, b.datum + timedelta(days=e.frist), True, _zeiger(e, nr), buchungen=[b]))
    frei = dict(enumerate(belege))
    for nach_betrag in (True, False):
        paare = []
        for z in e.zeitraeume:
            for k, x in frei.items():
                d = abs((_schieben(x.datum, -x.versatz) - z.von).days)
                if d <= e.abstand and (not nach_betrag or x.betrag == abs(z.buchungen[0].betrag)):
                    paare.append((d, z.von, k, z))
        for _, _, k, z in sorted(paare, key=lambda t: t[:3]):
            if k in frei and not z.belege:
                z.belege.append(frei.pop(k))
    for x in frei.values():
        if e.erwartet(_nr_von(x.datum)):
            e.befunde.append(f"Beleg ohne Buchung: {x.pfad.name} ({tag(x.datum)})")


def _passt(b: dict, x) -> bool:
    return bool((not b["konto"] or b["konto"] == x.konto) and (not b["vertrag"] or x.vertrag in b["vertrag"])
                and (b["muster"] is None or b["muster"].search(x.text)) and (b["zweck"] is None or b["zweck"].search(x.zweck))
                and (b["ohne"] is None or not b["ohne"].search(f"{x.text} {x.zweck}")))


def _richtung(e: Eintrag, eigene: list) -> tuple:
    """(the bookings that count, those in the other direction)."""
    if e.buchung["gutschrift"]:
        return eigene, []
    lastschrift = 2 * sum(1 for x in eigene if x.betrag < 0) >= len(eigene)
    return [x for x in eigene if (x.betrag < 0) == lastschrift], [x for x in eigene if (x.betrag < 0) != lastschrift]


def _betraege_pruefen(e: Eintrag, z: Zeitraum):
    """The amounts of the receipts against the bookings: one of them, or one sum against the other (also with what
    came back taken off)."""
    soll, ist = [x.betrag for x in z.belege if x.betrag is not None], [x.betrag for x in z.buchungen]
    summen = {abs(sum(ist)), abs(sum(ist) + sum(x.betrag for x in z.gegen))}
    if soll and ist and not {*soll, sum(soll)} & {*map(abs, ist), *summen}:
        e.befunde.append(f"{zeitraum_text(e, z)}: Beleg {' + '.join(map(fmt, soll))} €, gebucht {' + '.join(fmt(abs(x)) for x in ist)} €")


def fuellen(e: Eintrag, basis: Path, buchungen: list, konten: dict, bis_jahr: int):
    """The periods of an entry up to the end of `bis_jahr`, with its receipts and its bookings (those of all years)."""
    belege = belege_lesen(e, basis)
    eigene = [x for x in buchungen if _passt(e.buchung, x)] if e.buchung else []
    letzte = e.bis
    if not e.zyklus:
        _je_buchung(e, eigene, belege)
        if not eigene:
            e.befunde.append("keine Buchung gefunden")
    else:
        e.zeitraeume = _zeitraeume(e, bis_jahr)
        _verteilen(belege, e, "belege", lambda x: x.versatz)
        if e.buchung:
            zaehlen, gegen = _richtung(e, eigene)
            _verteilen(zaehlen, e, "buchungen", lambda x: e.buchung["versatz"])
            for x in gegen:
                if z := next((z for z in e.zeitraeume if z.von <= _schieben(x.datum, -e.buchung["versatz"]) <= z.bis), None):
                    z.gegen.append(x)
            for z in e.zeitraeume:
                _auszug(e, z, konten, eigene)
                if z.gegen and z.buchungen and not sum(x.betrag for x in z.buchungen + z.gegen):
                    e.befunde.append(f"{zeitraum_text(e, z)}: {fmt(abs(z.gegen[-1].betrag))} € am {tag(z.gegen[-1].datum)} zurückgebucht")
            letzte = None if e.bis is None else e.bis + max(e.buchung["versatz"], 0) + 1
        del e.zeitraeume[0]                              # the one before the first has given what it had to give
    e.danach = [x for x in eigene if letzte is not None and _nr_von(x.datum) > letzte]
    for z in e.zeitraeume:
        for a in e.ausnahmen:
            # the month it is due in -- or the exception names a month within the period
            if a["von"] <= z.monat <= a["bis"] or (a["von"] == a["bis"] and _nr_von(z.von) <= a["von"] <= _nr_von(z.bis)):
                if a["fehlt"] != "buchung":
                    z.ausnahme_beleg = a["grund"]
                if a["fehlt"] != "beleg":
                    z.ausnahme_buchung = a["grund"]
        if not z.ausnahme_beleg:
            _betraege_pruefen(e, z)


def ende_pruefen(liste: list):
    """Names the bookings after the end of an entry that no other entry has: the one that follows it may well ask for
    the same ones."""
    for e in liste:
        vergeben = {id(b) for x in liste if x is not e for z in x.zeitraeume for b in z.buchungen + z.gegen}
        if danach := [b for b in e.danach if id(b) not in vergeben]:
            e.befunde.append(f"{len(danach)} Buchung(en) nach dem Ende {_erster(e.bis):%m/%Y}, zuletzt am {tag(danach[-1].datum)}")


# ------------------------------------------------------------------ on the day
def zustand(e: Eintrag, z: Zeitraum, heute: date) -> tuple:
    """(receipt, booking) on that day, each "" (not asked for), da, ausgenommen, offen (not due yet), fehlt; the
    booking also "kein Auszug": due, but the statement that would show it is missing."""
    def lage(gefragt, vorhanden, ausnahme):
        if vorhanden:
            return "da"
        if not gefragt or not z.erwartet:
            return ""
        return "ausgenommen" if ausnahme else "offen" if heute <= z.faellig else "fehlt"
    buchung = lage(e.buchung, z.buchungen, z.ausnahme_buchung)
    if buchung == "fehlt" and z.auszug != "da":
        buchung = "kein Auszug" if z.auszug else ""
    return lage(e.quellen, z.belege, z.ausnahme_beleg), buchung


def zeitraum_text(e: Eintrag, z: Zeitraum) -> str:
    if e.zyklus == 0:
        return tag(z.von)
    if e.zyklus == 1:
        return f"{z.von:%m/%Y}"
    if e.zyklus < 12:
        return f"{z.von:%m}-{z.bis:%m/%Y}"
    return f"{z.von:%Y}" if e.zyklus == 12 else f"{z.von:%Y}-{z.bis:%Y}"


def fehlende(liste: list, heute: date, jahre=()) -> list:
    """[(entry, period, what)] of everything due and missing; what: Beleg, Buchung or Kontoauszug."""
    out = []
    for e in liste:
        for z in e.zeitraeume:
            if jahre and z.jahr not in jahre:
                continue
            beleg, buchung = zustand(e, z, heute)
            if beleg == "fehlt":
                out.append((e, z, "Beleg"))
            if buchung in ("fehlt", "kein Auszug"):
                out.append((e, z, "Buchung" if buchung == "fehlt" else "Kontoauszug"))
    return out


def fehlt_text(e: Eintrag, z: Zeitraum, was: str) -> str:
    t = f"{e.bezeichnung}, {zeitraum_text(e, z)}: "
    if was == "Beleg":
        zu = f" zu {fmt(abs(z.buchungen[0].betrag))} € vom {tag(z.buchungen[0].datum)}" if z.buchungen else ""
        return f"{t}Beleg{zu}, erwartet als {z.zeiger}" + (f" [{e.quelle}]" if e.quelle else "")
    if was == "Buchung":
        return f"{t}Buchung" + (f" auf {z.konto}" if z.konto else "")
    return f"{t}Kontoauszug" + (f" {z.konto}" if z.konto else "") + ", daher keine Buchung zu sehen"


# ------------------------------------------------------------------ the whole file
def datei(ordner) -> Path:
    """Beside the folder's Steuererklärungen.json."""
    from .gesamt import datei as gesamt_datei
    return gesamt_datei(ordner).with_name(DATEI)


def auswerten(ordner, heute=None):
    """(entries with their periods, active contracts that no entry asks about), or None without such a file. The
    bookings are those of all returns of the folder."""
    import yaml   # here, not at the top: the imports must work without PyYAML
    from .gesamt import finde_yamls
    from .rechner import belege_basis, laden
    pfad = datei(ordner)
    if not pfad.exists():
        return None
    try:
        d = laden(pfad) or {}
    except yaml.YAMLError as fehler:
        raise ValueError(f"kein gültiges YAML: {fehler}") from fehler
    _unbekannt(_block(d, DATEI), {"belege_ordner", "regelmaessige_belege"}, DATEI)
    liste = d.get("regelmaessige_belege") or []
    if not isinstance(liste, list):
        raise ValueError("regelmaessige_belege: muss eine Liste sein")
    liste = [eintrag(p) for p in liste]
    namen = [e.bezeichnung for e in liste]
    if doppelt := sorted({n for n in namen if namen.count(n) > 1}):
        raise ValueError(f"{DATEI}: bezeichnung doppelt: {', '.join(doppelt)}")
    basis = (pfad.parent / str(d.get("belege_ordner") or ".")).resolve()
    if not basis.is_dir():
        raise ValueError(f"{DATEI}: belege_ordner {d['belege_ordner']!r} gibt es nicht")
    jahre = []
    for y in finde_yamls(ordner):
        daten = laden(y)
        if (daten.get("haushalt") or {}).get("konten"):
            jahre.append(konten_lesen(daten, belege_basis(y, daten)))
    buchungen, konten = _buchungen(jahre), deckung(jahre)
    vertraege = {z.bezeichnung for h in jahre for z in h.zeilen if z.quelle == "vertraege"}
    for e in liste:
        fuellen(e, basis, buchungen, konten, (heute or date.today()).year)
        for was, namen, bekannt in (("vertraege", e.vertraege, vertraege), ("buchung: vertrag", e.buchung.get("vertrag"), vertraege),
                                    ("buchung: konto", _namen(e.buchung.get("konto")), {k["bezeichnung"] for h in jahre for k in h.konten})):
            if unbekannt := set(namen or []) - bekannt:
                e.befunde.append(f"{was}: in keiner Erklärung: {', '.join(sorted(unbekannt))}")
    ende_pruefen(liste)
    return liste, _ohne_eintrag(jahre, liste)


def _buchungen(jahre: list) -> list:
    """The bookings of all returns by date; a statement that two returns of one year read counts once."""
    leser, out = {}, []
    for h in jahre:
        out += [b for b in h.buchungen if leser.setdefault((b.konto, h.jahr, b.datei), h) is h]
    return sorted(out, key=lambda b: (b.datum, b.konto))


def _ohne_eintrag(jahre: list, liste: list) -> list:
    """The active contracts of the last year that no entry names and whose bookings none has."""
    if not jahre:
        return []
    belegt = {id(b) for e in liste for z in e.zeitraeume for b in z.buchungen + z.gegen}
    genannt = {v for e in liste for v in e.vertraege + e.buchung.get("vertrag", [])}
    return [z.bezeichnung for z in max(jahre, key=lambda h: h.jahr).zeilen
            if z.quelle == "vertraege" and z.aktiv and z.betrag and z.bezeichnung not in genannt and not any(id(b) in belegt for b in z.ist)]


def schluessel(b) -> tuple:
    """A booking as the viewer's data names it (Buchung.als_dict), to find its receipts."""
    d = b if isinstance(b, dict) else b.als_dict()
    return d["konto"], d["datum"], cent(str(d["betrag"])), d["text"], d["zweck"], d["datei"]


def rel(pfad: Path, ordner) -> str:
    """Relative to the folder of the returns; on another drive as it is."""
    try:
        return Path(os.path.relpath(pfad, Path(ordner).resolve())).as_posix()
    except ValueError:
        return Path(pfad).as_posix()


def anzeige(liste: list, ohne: list, ordner) -> dict:
    """For the viewer: the facts of every period; what depends on the day it decides itself, as zustand() does."""
    def kurz(buchungen):
        return [{"datum": b.datum.isoformat(), "betrag": cent(b.betrag), "text": b.text} for b in buchungen]
    return {"ohne_eintrag": ohne, "eintraege": [
        {"bezeichnung": e.bezeichnung, "gruppe": e.gruppe, "zyklus": e.zyklus, "quelle": e.quelle, "notiz": e.notiz,
         "mit_beleg": bool(e.quellen), "mit_buchung": bool(e.buchung), "befunde": e.befunde,
         "zeitraeume": [
             {"text": zeitraum_text(e, z), "jahr": z.jahr, "monat": z.monat % 12 + 1, "faellig": z.faellig.isoformat(),
              "erwartet": z.erwartet, "auszug": z.auszug, "konto": z.konto, "zeiger": z.zeiger,
              "ausnahme_beleg": z.ausnahme_beleg, "ausnahme_buchung": z.ausnahme_buchung,
              "belege": [{"datei": rel(b.pfad, ordner), "datum": b.datum.isoformat(), "betrag": b.betrag} for b in z.belege],
              "buchungen": kurz(z.buchungen), "gegenbuchungen": kurz(z.gegen)}
             for z in e.zeitraeume if z.erwartet or z.belege or z.buchungen or z.gegen]}
        for e in liste]}


def belege_je_buchung(liste: list, ordner) -> dict:
    """{booking as schluessel(): [the files of its receipts, once per booking]}: two equal bookings of a day are two."""
    je = {}
    for e in liste:
        for z in e.zeitraeume:
            for b in z.buchungen:
                je.setdefault(id(b), (b, []))[1].extend(rel(x.pfad, ordner) for x in z.belege)
    out = {}
    for b, dateien in je.values():
        out.setdefault(schluessel(b), []).append(dateien)
    return out
