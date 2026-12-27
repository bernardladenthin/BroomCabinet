# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Bank statements read into bookings, every booking classified, every statement checked by its balances.

No bank is built in. How a statement reads is told in the YAML, so the same code reads any bank's PDF or CSV:

    haushalt:
      konten:
        - bezeichnung: Girokonto
          typ: konto                  # optional: its balance after the last statement goes into the wealth
          belege: ["Auszüge/Giro_*.pdf"]          # the statements, relative like any receipt, * allowed
          pdf:
            buchung: '^(?P<datum>\\d\\d\\.\\d\\d\\.\\d{4}) (?P<text>(?:Lastschrift|Gutschrift) .*) (?P<betrag>-?[\\d.]+,\\d\\d)$'
            alter_saldo: 'Alter Saldo (?P<betrag>-?[\\d.]+,\\d\\d)'
            neuer_saldo: 'Neuer Saldo (?P<betrag>-?[\\d.]+,\\d\\d)'
        - bezeichnung: Zahlungsdienst
          belege: ["Zahlungsdienst *.csv"]
          csv:
            datum: Datum              # column names
            betrag: Netto
            text: [Name, Beschreibung]          # joined: what the rules match
            saldo: Guthaben           # optional: the balance after each row, checked row by row
            filter: {Währung: EUR}    # optional: only these rows
            bezug: [Transaktionscode, Zugehöriger Transaktionscode]   # optional: a row without text takes it
                                                                      # from the row it refers to

PDF (needs pypdf): a line that matches `buchung` starts a booking (named groups `datum`, `betrag` and `text`),
the lines up to the next booking are its purpose (`zweck`). A statement whose old balance plus its bookings is
not its new balance, or whose old balance is not the new balance of the one before, is a finding: then a booking
was missed or read twice, and the pattern needs work. `stand` (optional, a pattern with the group `datum`) is the
day the statement itself gives: no booking may be later, or from before the statement in front of it. `buchungstag`
(optional, a pattern with the group `datum`) is a line of its own giving the day of the bookings below it, for banks
that print the full date once per day; `buchung` then needs no `datum`. Amounts may carry their minus behind them
('8,47-'), as many banks print a debit. CSV: German numbers (1.234,56) and dates (31.12.2026); an amount may carry
its currency ('17,99€', '-2,50 CHF'). `abschnitt` (optional) reads one account of a file that holds several, each
under a title row, with its own column names and a closing row such as 'Gesamt':

          csv:
            abschnitt: "Gemeinschaftskonto (EUR)"    # the title row of the section
            datum: Datum
            betrag: "Geld ein-/ausgezahlt"           # a name that comes twice: the second is "Geld ein-/ausgezahlt (2)"
            text: Beschreibung
            saldo: Guthaben

`zahlenformat: punkt` (optional; default `komma`) reads amounts written 1,234.56. `gebuehr` (optional) is a column
with a fee the bank takes on top of the amount: the booking is the amount less the fee, as the balance shows it. A bank
that lists pending and cancelled payments too needs a `filter`; the rows it leaves out may have no date or balance:

          csv:
            datum: Datum des Abschlusses
            datumsformat: "%Y-%m-%d %H:%M:%S"
            zahlenformat: punkt
            betrag: Betrag
            gebuehr: Gebühr
            text: Beschreibung
            zweck: Art
            saldo: Kontostand
            filter: {Produkt: Giro, Währung: EUR, Status: ABGESCHLOSSEN}

An account in another currency whose statement gives every amount in euro as well: booked is the euro, but its balance
only adds up in the account's own currency, because the bank converts each row at the rate of its day. `saldo_betrag`
is the amount `saldo` is checked with, both in that currency; `saldo_euro` (optional) the balance in euro, for the wealth.
What the balance in euro changed by without a booking is a change in value (`kursaenderung`, in the books
Einnahmen:Wertänderung:Wechselkurs):

          csv:
            abschnitt: "Konto (CHF)"
            datum: Datum
            betrag: "Geld ein-/ausgezahlt"
            text: Beschreibung
            saldo: "Guthaben (2)"
            saldo_betrag: "Geld ein-/ausgezahlt (2)"
            saldo_euro: Guthaben

Classified are the bookings of the return's year: by the first contract whose `erkennen` matches the booking's
text (and `zweck`, if given), else by the first rule of `regeln:` -- `muster` on the text, optionally `zweck` on
the purpose, `konto` for one account only, `betrag` for one amount, `von` / `bis` for a span of dates (a payment
service whose statements begin late: before, its top-ups are spending). A rule gives a `kategorie`, or
`umbuchung: true` for money moved between own accounts (neither income nor spending), and like a contract
`art: sparen` / `art: tilgung` for money that builds wealth (a saving, the repayment of a private loan); umbuchung rules are tried
before the contracts, because the top-up of a payment service carries the name of the shop it pays. `bewusst: true`
says the category is meant although other bookings or years say otherwise (taxde/auffaellig.py). Where
several contracts match one booking (two loans at one bank), the one of the booking's amount wins. What
nothing matches is listed as not classified, so the statements are complete when that list is empty.
"""
import csv
import glob
import os
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal as D
from pathlib import Path

from . import grenzen
from .posten import als_liste, datum, fmt, muster, tag
from .posten import zahl  # noqa: F401 -- as before also taxde.kontoauszug.zahl

ARTEN = ("", "sparen", "tilgung")       # what a booking does: spending, or (sparen, tilgung) building wealth


@dataclass
class Buchung:
    konto: str
    datum: object               # date
    betrag: D
    text: str
    zweck: str = ""
    datei: str = ""
    kategorie: str = ""
    umbuchung: bool = False
    vertrag: str = ""
    regel: str = ""
    art: str = ""               # sparen / tilgung (from its contract or rule): builds wealth, is no spending
    saldo_vorher: D = None      # the first row of a CSV with balances: the balance before it
    eigen: tuple = None         # an account in another currency: its balance before and after the row, in that currency
    euro_danach: D = None       # ... and after the row in euro, at the rate of its day
    nr: int = 0                 # its place in a file whose balances prove the order; 0: the file proves none
    einzeln: bool = False       # its rule names the amount: written for this very booking
    wertpapier: str = ""        # the contract note it pays (taxde/wertpapiere.py)

    def als_dict(self) -> dict:
        return {"konto": self.konto, "datum": self.datum.isoformat(), "betrag": self.betrag, "text": self.text,
                "zweck": self.zweck[:grenzen.ZWECK_ZEICHEN], "datei": self.datei, "kategorie": self.kategorie, "vertrag": self.vertrag,
                "regel": self.regel, "umbuchung": self.umbuchung, **({"art": self.art} if self.art else {}),
                **({"nr": self.nr} if self.nr else {}), **({"einzeln": True} if self.einzeln else {})}


# ------------------------------------------------------------------ files
def dateien(angaben, basis) -> tuple:
    """(the files a receipt list names, * allowed; the names given that do not exist)."""
    out, fehlt = [], []
    for a in als_liste(angaben):
        if "*" in a or "?" in a:
            out += sorted(Path(p) for p in glob.glob(str(Path(basis) / a)))
        elif (Path(basis) / a).is_file():
            out.append(Path(basis) / a)
        else:
            fehlt.append(a)
    return out, fehlt


_PDF_CACHE = {}


def pdf_text(pfad: Path) -> str:
    """The text of a PDF, every page; kept per file and modification time, so one run reads each file once."""
    k = (os.path.normcase(os.path.realpath(pfad)), os.path.getmtime(pfad))   # one key however the path is written
    if k not in _PDF_CACHE:
        try:
            from pypdf import PdfReader
        except ImportError:
            raise ValueError("Kontoauszüge als PDF brauchen pypdf (pip install pypdf)") from None
        _PDF_CACHE[k] = "\n".join(p.extract_text() or "" for p in PdfReader(str(pfad)).pages)
    return _PDF_CACHE[k]


def _muster(cfg: dict, k: str, konto: str):
    if k not in cfg:
        raise ValueError(f"haushalt.konten: {konto}: pdf.{k} fehlt")
    return muster(cfg[k], f"haushalt.konten: {konto}: pdf.{k}", re.MULTILINE)


def _betrag(t: str) -> D:
    """An amount of a statement: also the minus behind it, as banks print a debit ('8,47-')."""
    t = str(t).strip().replace(" ", "")
    return -zahl(t[:-1]) if t.endswith("-") else zahl(t)


def pdf_buchungen(text: str, cfg: dict, konto: str, datei: str = "") -> tuple:
    """(old balance or None, new balance or None, bookings) of one statement's text.

    `buchungstag` (optional, a pattern with the group `datum`): a line of its own that gives the day of the bookings
    below it, for banks that print the full date once per day and on the booking line only the day without the year;
    `buchung` then needs no `datum`."""
    zeile = _muster(cfg, "buchung", konto)
    tag_zeile = _muster(cfg, "buchungstag", konto) if "buchungstag" in cfg else None
    if tag_zeile is not None and "(?P<datum>" not in tag_zeile.pattern:
        raise ValueError(f"haushalt.konten: {konto}: pdf.buchungstag braucht die Gruppe (?P<datum>...)")
    for g in ("betrag", "text") + (() if tag_zeile is not None else ("datum",)):
        if f"(?P<{g}>" not in zeile.pattern:
            raise ValueError(f"haushalt.konten: {konto}: pdf.buchung braucht die Gruppe (?P<{g}>...)")
    fmt_datum = cfg.get("datumsformat", "%d.%m.%Y")
    salden = []
    for k in ("alter_saldo", "neuer_saldo"):
        m = _muster(cfg, k, konto).search(text) if k in cfg else None
        salden.append(_betrag(m.group("betrag")) if m else None)
    buchungen, aktuell, am = [], None, None
    for z in text.splitlines():
        if tag_zeile is not None and (t := tag_zeile.match(z.strip())):
            am, aktuell = datetime.strptime(t.group("datum"), fmt_datum).date(), None
            continue
        m = zeile.match(z.strip())
        if m:
            if tag_zeile is None:
                d = datetime.strptime(m.group("datum"), fmt_datum).date()
            elif am is None:
                raise ValueError(f"haushalt.konten: {konto}: {datei}: Buchung {z.strip()!r} vor der ersten Zeile pdf.buchungstag")
            else:
                d = am
            aktuell = Buchung(konto, d, _betrag(m.group("betrag")), " ".join(m.group("text").split()), "", datei)
            buchungen.append(aktuell)
        elif aktuell is not None and z.strip():
            aktuell.zweck = (aktuell.zweck + " " + z.strip()).strip()
    return salden[0], salden[1], buchungen


def pdf_stand(text: str, cfg: dict, konto: str) -> str:
    """The day a statement gives itself, ISO; "" where `stand:` is not asked for."""
    if "stand" not in cfg:
        return ""
    if "(?P<datum>" not in (m := _muster(cfg, "stand", konto)).pattern:
        raise ValueError(f"haushalt.konten: {konto}: pdf.stand braucht die Gruppe (?P<datum>...)")
    m = m.search(text)
    return datetime.strptime(m.group("datum"), cfg.get("datumsformat", "%d.%m.%Y")).date().isoformat() if m else ""


def _nummerieren(buchungen: list):
    for nr, b in enumerate(buchungen, 1):
        b.nr = nr


_WAEHRUNG = r"(?:[€$£]|[A-Z]{3})"
_ZAHLENFORMAT = {"komma": r"-?(?:\d+|\d{1,3}(?:\.\d{3})+)(?:,\d+)?",       # 1.234,56
                 "punkt": r"-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?"}       # 1,234.56


def _csv_zahl(t: str, zahlenformat: str = "komma") -> D:
    """An amount of a CSV, also with its currency before or behind it ('17,99€', '-2,50 CHF', 'EUR 3,00').

    An amount that does not fit the format is an error: '-4.20' read as a German number would be -420."""
    m = re.fullmatch(rf"\s*{_WAEHRUNG}?\s*(.*?)\s*{_WAEHRUNG}?\s*", str(t))
    z = (m.group(1) if m else str(t)).replace(" ", "")
    if not re.fullmatch(_ZAHLENFORMAT[zahlenformat], z):
        raise ValueError(f"{t!r} ist kein Betrag im Zahlenformat {zahlenformat} (csv.zahlenformat: {' | '.join(_ZAHLENFORMAT)})")
    return zahl(z) if zahlenformat == "komma" else D(z.replace(",", ""))


def _ist_datum(t: str, fmt_datum: str) -> bool:
    try:
        datetime.strptime(str(t).strip(), fmt_datum)
        return True
    except ValueError:
        return False


def _abschnitt(rohzeilen: list, cfg: dict, konto: str, pfad: Path) -> list:
    """The rows of one section of a CSV that holds several accounts, as dicts.

    The section begins at the row whose first cell is `abschnitt`; its column names are the first row after it that
    holds the column `datum`, with nothing in between but rows of a single cell (a heading). A row with more cells
    there (an account's summary, say) means this was not the section: the next row with that title is tried. The
    section ends before the first row whose `datum` is no date (a row 'Gesamt', a separator, an empty row); one with
    digits there is a date in another format, and an error, or the bookings from there on would be missing. A column
    name that comes twice (an amount in euro and in the account's own currency) is 'Name', then 'Name (2)'."""
    titel, fmt_datum = str(cfg["abschnitt"]).strip(), cfg.get("datumsformat", "%d.%m.%Y")
    i = 0
    while i < len(rohzeilen):
        if rohzeilen[i] and rohzeilen[i][0].strip() == titel:
            j = i + 1
            while j < len(rohzeilen) and sum(1 for c in rohzeilen[j] if c.strip()) <= 1 \
                    and cfg["datum"] not in rohzeilen[j]:
                j += 1
            if j < len(rohzeilen) and cfg["datum"] in rohzeilen[j]:
                kopf, gesehen = [], {}
                for c in rohzeilen[j]:
                    gesehen[c] = gesehen.get(c, 0) + 1
                    kopf.append(c if gesehen[c] == 1 else f"{c} ({gesehen[c]})")
                spalte, out = kopf.index(cfg["datum"]), []
                for r in rohzeilen[j + 1:]:
                    if len(r) <= spalte or not _ist_datum(r[spalte], fmt_datum):
                        if len(r) > spalte and re.search(r"\d", r[spalte]):
                            raise ValueError(f"haushalt.konten: {konto}: {pfad.name}: {r[spalte]!r} ist kein Datum "
                                             f"im Format {fmt_datum} (csv.datumsformat)")
                        break
                    out.append(dict(zip(kopf, r)))
                return out or _leer(kopf)
        i += 1
    raise ValueError(f"haushalt.konten: {konto}: Abschnitt {titel!r} mit der Spalte {cfg['datum']!r} gibt es in {pfad.name} nicht")


class _leer(list):
    """No rows, but the column names of the section, so missing columns are still named."""
    def __init__(self, kopf):
        super().__init__()
        self.kopf = kopf


def csv_buchungen(pfad: Path, cfg: dict, konto: str) -> tuple:
    """(bookings, findings) of one CSV file; with `saldo:` every row is checked against the one before.

    `abschnitt` (optional): the title of one account's section in a file that holds several (see _abschnitt).
    Amounts may carry their currency ('17,99€', '-2,50 CHF')."""
    if "datum" in cfg and cfg.get("abschnitt"):
        with open(pfad, encoding=cfg.get("kodierung", "utf-8-sig"), newline="") as f:
            zeilen = _abschnitt(list(csv.reader(f, delimiter=cfg.get("trennzeichen", ","))), cfg, konto, pfad)
    else:
        with open(pfad, encoding=cfg.get("kodierung", "utf-8-sig"), newline="") as f:
            zeilen = list(csv.DictReader(f, delimiter=cfg.get("trennzeichen", ",")))
    for k in ("datum", "betrag", "text"):
        if k not in cfg:
            raise ValueError(f"haushalt.konten: {konto}: csv.{k} fehlt")
    zahlenformat = cfg.get("zahlenformat", "komma")
    if zahlenformat not in _ZAHLENFORMAT:
        raise ValueError(f"haushalt.konten: {konto}: csv.zahlenformat {zahlenformat!r}, erlaubt: {', '.join(_ZAHLENFORMAT)}")
    fremd = bool(cfg.get("saldo_betrag"))
    if fremd and not cfg.get("saldo") or cfg.get("saldo_euro") and not fremd:
        raise ValueError(f"haushalt.konten: {konto}: csv.saldo_betrag braucht csv.saldo, csv.saldo_euro braucht beide")
    if fremd and cfg.get("gebuehr"):
        raise ValueError(f"haushalt.konten: {konto}: csv.gebuehr und csv.saldo_betrag gehen nicht zusammen")
    texte, zwecke = als_liste(cfg["text"]), als_liste(cfg.get("zweck"))
    spalten = zeilen[0] if zeilen else getattr(zeilen, "kopf", None)
    if spalten:
        fehlt = [s for s in [cfg["datum"], cfg["betrag"], *texte, *zwecke, *(cfg.get("bezug") or []),
                             *(cfg[k] for k in ("saldo", "gebuehr", "saldo_betrag", "saldo_euro") if cfg.get(k)), *(cfg.get("filter") or {})]
                 if s not in spalten]
        if fehlt:
            raise ValueError(f"haushalt.konten: {konto}: Spalte {', '.join(fehlt)} gibt es in {pfad.name} nicht")
    alle_texte = {}                  # the text of every row by its code, before the filter: what `bezug` refers to
    if cfg.get("bezug"):
        code, bezug = cfg["bezug"]
        for r in zeilen:
            t = " / ".join(r[s] for s in texte if r.get(s))
            if r.get(code) and t:
                alle_texte.setdefault(r[code], t)
    zeilen = [r for r in zeilen if all(r.get(k) == str(v) for k, v in (cfg.get("filter") or {}).items())]
    buchungen, befunde, saldo = [], [], None
    for nr, r in enumerate(zeilen, 2):
        betrag = _csv_zahl(r[cfg["betrag"]], zahlenformat)
        if cfg.get("gebuehr"):
            betrag -= _csv_zahl(r[cfg["gebuehr"]], zahlenformat)
        text = " / ".join(r[s] for s in texte if r.get(s))
        if cfg.get("bezug") and not r.get(texte[0]):
            text = alle_texte.get(r.get(bezug), "") + (" / " + text if text else "")
        d = datetime.strptime(r[cfg["datum"]], cfg.get("datumsformat", "%d.%m.%Y")).date()
        buchungen.append(Buchung(konto, d, betrag, text, " / ".join(r[s] for s in zwecke if r.get(s)), pfad.name))
        if cfg.get("saldo"):
            neu = _csv_zahl(r[cfg["saldo"]], zahlenformat)
            bewegt = _csv_zahl(r[cfg["saldo_betrag"]], zahlenformat) if fremd else betrag
            if saldo is not None and saldo + bewegt != neu:
                befunde.append(f"Konto {konto}: {pfad.name}, Zeile vom {tag(d)}: Saldo "
                               f"{fmt(saldo)} + {fmt(bewegt)} ergibt nicht {fmt(neu)}" + (f" ({cfg['saldo']})" if fremd else " €"))
            if fremd:
                buchungen[-1].eigen = (neu - bewegt, neu)
                if cfg.get("saldo_euro"):
                    buchungen[-1].euro_danach = _csv_zahl(r[cfg["saldo_euro"]], zahlenformat)
            if len(buchungen) == 1:
                buchungen[0].saldo_vorher = neu - betrag if not fremd else \
                    buchungen[0].euro_danach - betrag if cfg.get("saldo_euro") else None
            saldo = neu
    if fremd:                        # the balance handed on is in euro, or not known
        saldo = buchungen[-1].euro_danach if buchungen else None
    return buchungen, befunde, saldo


# ------------------------------------------------------------------ all accounts of a return
def _bis(buchungen) -> str:
    """The date of the last booking, ISO, or ""."""
    d = max((b.datum for b in buchungen), default=None)
    return d.isoformat() if d else ""


def _von(buchungen) -> str:
    """The date of the first booking, ISO, or ""."""
    d = min((b.datum for b in buchungen), default=None)
    return d.isoformat() if d else ""


def _fremdwaehrung(info: dict, alle: list, jahr: int):
    """The balances of an account in another currency on 1 January and 31 December: as the last row until then gives
    them -- later or earlier bookings cannot be taken off, each was converted at a rate of its own."""
    vor, bis = [b for b in alle if b.datum.year < jahr], [b for b in alle if b.datum.year <= jahr]
    info["eigen"] = [vor[-1].eigen[1] if vor else alle[0].eigen[0], bis[-1].eigen[1] if bis else alle[0].eigen[0]]
    if alle[0].euro_danach is None:
        return
    anfang = vor[-1].euro_danach if vor else alle[0].saldo_vorher
    ende = bis[-1].euro_danach if bis else anfang
    info["saldo_anfang"], info["saldo_ende"] = anfang, ende
    info["kursaenderung"] = ende - anfang - sum((b.betrag for b in alle if b.datum.year == jahr), D("0"))


def einlesen(konten: list, basis, jahr: int, h):
    """Reads every account's statements into h.buchungen (only the bookings of `jahr`) and h.konten."""
    for k in konten:
        name = k.get("bezeichnung") or "?"
        if ("pdf" in k) == ("csv" in k):
            raise ValueError(f"haushalt.konten: {name}: pdf: oder csv:, genau eines")
        liste, fehlt = dateien(k.get("belege"), basis or ".")
        for a in fehlt:
            h.befunde.append(f"Konto {name}: Kontoauszug {a} nicht gefunden")
        if not liste and not fehlt:
            h.befunde.append(f"Konto {name}: keine Kontoauszüge gefunden")
        info = {"bezeichnung": name, "typ": str(k.get("typ") or ""), "dateien": len(liste), "auszuege": []}
        alle = []
        if "pdf" in k:
            vorher = None
            for p in liste:
                text = pdf_text(p)
                alt, neu, b = pdf_buchungen(text, k["pdf"], name, p.name)
                summe = sum((x.betrag for x in b), D("0"))
                a = {"datei": p.name, "alter_saldo": alt, "neuer_saldo": neu, "buchungen": len(b), "summe": summe,
                     "von": _von(b), "bis": _bis(b)}
                if "stand" in k["pdf"]:
                    if not (a_stand := pdf_stand(text, k["pdf"], name)):
                        h.befunde.append(f"Konto {name}: {p.name}: kein Datum des Auszugs gefunden (pdf.stand)")
                    a["stand"] = a_stand
                _nummerieren(b)
                if alt is not None and neu is not None and alt + summe != neu:
                    h.befunde.append(f"Konto {name}: {p.name}: alter Saldo {fmt(alt)} + {len(b)} Buchungen "
                                     f"({fmt(summe)}) ergibt {fmt(alt + summe)} €, nicht den neuen Saldo {fmt(neu)} € "
                                     f"-- eine Buchung fehlt oder ist doppelt")
                    a["geht_auf"] = False
                else:
                    a["geht_auf"] = alt is not None and neu is not None
                if vorher is not None and alt is not None and vorher != alt:
                    h.befunde.append(f"Konto {name}: {p.name} beginnt mit {fmt(alt)} €, der Auszug davor endete mit "
                                     f"{fmt(vorher)} € -- fehlt ein Auszug?")
                vorher = neu if neu is not None else vorher
                info["auszuege"].append(a)
                alle += b
            ims = [a for a in info["auszuege"] if a["alter_saldo"] is not None]
            if ims:
                info["saldo_anfang"], info["saldo_ende"] = ims[0]["alter_saldo"], ims[-1]["neuer_saldo"]
        else:
            ende, davor = None, None
            for p in liste:
                b, bef, saldo = csv_buchungen(p, k["csv"], name)
                h.befunde += bef
                if k["csv"].get("saldo"):
                    _nummerieren(b)
                info["auszuege"].append({"datei": p.name, "buchungen": len(b), "summe": sum((x.betrag for x in b), D("0")),
                                         "alter_saldo": b[0].saldo_vorher if b else None, "neuer_saldo": saldo,
                                         "geht_auf": not bef and (saldo is not None or bool(b and b[0].eigen)), "von": _von(b), "bis": _bis(b)})
                if b and b[0].eigen:
                    info["auszuege"][-1]["eigen"] = [b[0].eigen[0], b[-1].eigen[1]]
                    # in euro a missing statement would look like a change of the rate, so it is looked for here
                    if davor is not None and davor != b[0].eigen[0]:
                        h.befunde.append(f"Konto {name}: {p.name} beginnt mit {fmt(b[0].eigen[0])}, der Auszug davor endete mit "
                                         f"{fmt(davor)} ({k['csv']['saldo']}) -- fehlt ein Auszug?")
                    davor = b[-1].eigen[1]
                if b and b[0].saldo_vorher is not None and "saldo_anfang" not in info:
                    info["saldo_anfang"] = b[0].saldo_vorher
                ende = saldo if saldo is not None else ende
                alle += b
            if ende is not None:
                info["saldo_ende"] = ende
        # the balance on 1 January and 31 December: the statements' first and last balance, less the bookings outside
        # the year (the first statement of a year mostly covers December of the year before)
        if alle and alle[0].eigen:
            _fremdwaehrung(info, alle, jahr)
        elif "saldo_anfang" in info:
            info["saldo_anfang"] += sum((x.betrag for x in alle if x.datum.year < jahr), D("0"))
        if "saldo_ende" in info and "eigen" not in info:
            info["saldo_ende"] -= sum((x.betrag for x in alle if x.datum.year > jahr), D("0"))
        im_jahr = [b for b in alle if b.datum.year == jahr]
        info["buchungen_im_jahr"] = len(im_jahr)
        info["bis"] = _bis(im_jahr)
        h.buchungen += im_jahr
        h.konten.append(info)
        if info["typ"] and "saldo_ende" in info:     # the balance after the last statement is part of the wealth
            h.vermoegen.append({"bezeichnung": name, "typ": info["typ"], "stand": info["bis"] or f"{jahr}-12-31",
                                "betrag": info["saldo_ende"], "notiz": "laut letztem Kontoauszug", "belege": [],
                                **({"anfang": info["saldo_anfang"], "veraenderung": info["saldo_ende"] - info["saldo_anfang"]}
                                   if "saldo_anfang" in info else {})})
    h.buchungen.sort(key=lambda b: (b.datum, b.konto))


def _regel(r: dict) -> dict:
    """A rule read once: its patterns compiled, its amount and dates parsed, its `name` for the findings."""
    name = str(r.get("muster") or r.get("zweck") or "")
    if not name:
        raise ValueError(f"haushalt.regeln: {r}: muster oder zweck fehlt")
    out = {"name": name, "konto": r.get("konto") or "",
           "betrag": None if r.get("betrag") is None else D(str(r["betrag"]))}
    for k in ("muster", "zweck"):
        if r.get(k):
            out[k] = muster(r[k], f"haushalt.regeln: {name!r}", re.IGNORECASE)
    if not r.get("kategorie") and not r.get("umbuchung"):
        raise ValueError(f"haushalt.regeln: {name!r}: kategorie oder umbuchung: true fehlt")
    if str(r.get("art") or "") not in ARTEN:
        raise ValueError(f"haushalt.regeln: {name!r}: art {r['art']!r}, erlaubt: {', '.join(a for a in ARTEN if a)}")
    unbekannt = set(r) - {"muster", "zweck", "konto", "betrag", "von", "bis", "kategorie", "umbuchung", "art", "notiz", "bewusst"}
    if unbekannt:
        raise ValueError(f"haushalt.regeln: {name!r}: unbekannte Angabe {', '.join(sorted(unbekannt))}")
    for k in ("von", "bis"):
        if r.get(k):
            out[k] = datum(r[k])
    return out


def _passt(m: dict, b: Buchung) -> bool:
    # the cheap tests first, the patterns last
    return ((not m["konto"] or m["konto"] == b.konto) and (m["betrag"] is None or m["betrag"] == b.betrag)
            and ("von" not in m or b.datum >= m["von"]) and ("bis" not in m or b.datum <= m["bis"])
            and ("muster" not in m or m["muster"].search(b.text)) and ("zweck" not in m or m["zweck"].search(b.zweck)))


def zuordnen(h, regeln: list):
    """Classifies every booking of h.buchungen: contracts first, then the rules. Then checks each contract
    against its bookings."""
    vertraege = [(z, muster(z.erkennen, z.bezeichnung, re.IGNORECASE), muster(z.zweck, z.bezeichnung, re.IGNORECASE) if z.zweck else None)
                 for z in h.zeilen if z.erkennen]
    regeln = [(r, _regel(r)) for r in regeln]
    genutzt = {id(r): 0 for r, _ in regeln}
    # money moved between own accounts first: the top-up of a payment service names the shop it pays,
    # and must not count as a payment to that shop's contract
    umbuchungen = [(r, m) for r, m in regeln if r.get("umbuchung")]
    uebrige = [(r, m) for r, m in regeln if not r.get("umbuchung")]
    for b in h.buchungen:
        r = next(((r, m) for r, m in umbuchungen if _passt(m, b)), None)
        if r is not None:
            genutzt[id(r[0])] += 1
            b.umbuchung, b.regel = True, r[1]["name"]
            continue
        treffer = [z for z, m, zw in vertraege if m.search(b.text) and (zw is None or zw.search(b.zweck))]
        # several contracts with one payee (two loans at one bank): the one of this amount, else the first
        z = next((z for z in treffer if z.betrag == b.betrag), treffer[0] if treffer else None)
        if z is not None:
            b.kategorie, b.vertrag, b.art = z.kategorie, z.bezeichnung, z.art
            z.ist.append(b)
            continue
        for r, m in uebrige:
            if _passt(m, b):
                genutzt[id(r)] += 1
                b.regel, b.einzeln = m["name"], m["betrag"] is not None or bool(r.get("bewusst"))
                b.kategorie, b.art = str(r["kategorie"]), str(r.get("art") or "")
                break
    for r, m in regeln:
        if not genutzt[id(r)]:
            h.befunde.append(f"Regel {m['name']!r}: trifft keine Buchung des Jahres")
    _vertraege_pruefen(h)
    offen = [b for b in h.buchungen if not b.kategorie and not b.umbuchung]
    if offen:
        h.befunde.append(f"Kontoauszüge: {len(offen)} von {len(h.buchungen)} Buchungen nicht zugeordnet "
                         f"({fmt(sum((b.betrag for b in offen), D('0')))} €) -- Regel oder Vertrag mit erkennen: ergänzen")


def _vertraege_pruefen(h):
    """A contract against its bookings: found at all, and the last one of the amount the contract says."""
    bis = max((b.datum for b in h.buchungen), default=None)
    for z in h.zeilen:
        if not z.erkennen or not z.aktiv:
            continue
        if not z.ist:
            if z.zyklus <= grenzen.VERTRAG_ZYKLUS_GEPRUEFT:
                h.befunde.append(f"Vertrag {z.bezeichnung}: keine Buchung im Jahr gefunden (erkennen: {z.erkennen!r})")
            continue
        letzte = z.ist[-1]
        if letzte.betrag != z.betrag and not z.schwankt:
            h.befunde.append(f"Vertrag {z.bezeichnung}: letzte Buchung {tag(letzte.datum)} "
                             f"{fmt(letzte.betrag)} €, im Vertrag {fmt(z.betrag)} €")
        if z.zyklus == 1 and bis and (bis - letzte.datum).days > grenzen.MONATLICH_LUECKE_TAGE:
            h.befunde.append(f"Vertrag {z.bezeichnung}: monatlich, aber zuletzt gebucht am "
                             f"{tag(letzte.datum)} (Auszüge bis {tag(bis)}) -- beendet?")
