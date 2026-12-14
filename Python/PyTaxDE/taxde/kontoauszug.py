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
day the statement itself gives: no booking may be later, or from before the statement in front of it. CSV: German numbers (1.234,56) and dates (31.12.2026).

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


def pdf_buchungen(text: str, cfg: dict, konto: str, datei: str = "") -> tuple:
    """(old balance or None, new balance or None, bookings) of one statement's text."""
    zeile = _muster(cfg, "buchung", konto)
    for g in ("datum", "betrag", "text"):
        if f"(?P<{g}>" not in zeile.pattern:
            raise ValueError(f"haushalt.konten: {konto}: pdf.buchung braucht die Gruppe (?P<{g}>...)")
    salden = []
    for k in ("alter_saldo", "neuer_saldo"):
        m = _muster(cfg, k, konto).search(text) if k in cfg else None
        salden.append(zahl(m.group("betrag")) if m else None)
    buchungen, aktuell = [], None
    for z in text.splitlines():
        m = zeile.match(z.strip())
        if m:
            aktuell = Buchung(konto, datetime.strptime(m.group("datum"), cfg.get("datumsformat", "%d.%m.%Y")).date(),
                              zahl(m.group("betrag")), " ".join(m.group("text").split()), "", datei)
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


def csv_buchungen(pfad: Path, cfg: dict, konto: str) -> tuple:
    """(bookings, findings) of one CSV file; with `saldo:` every row is checked against the one before."""
    with open(pfad, encoding=cfg.get("kodierung", "utf-8-sig"), newline="") as f:
        zeilen = list(csv.DictReader(f, delimiter=cfg.get("trennzeichen", ",")))
    for k in ("datum", "betrag", "text"):
        if k not in cfg:
            raise ValueError(f"haushalt.konten: {konto}: csv.{k} fehlt")
    texte, zwecke = als_liste(cfg["text"]), als_liste(cfg.get("zweck"))
    if zeilen:
        fehlt = [s for s in [cfg["datum"], cfg["betrag"], *texte, *zwecke, *(cfg.get("bezug") or []),
                             *([cfg["saldo"]] if cfg.get("saldo") else []), *(cfg.get("filter") or {})]
                 if s not in zeilen[0]]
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
        betrag = zahl(r[cfg["betrag"]])
        text = " / ".join(r[s] for s in texte if r.get(s))
        if cfg.get("bezug") and not r.get(texte[0]):
            text = alle_texte.get(r.get(bezug), "") + (" / " + text if text else "")
        d = datetime.strptime(r[cfg["datum"]], cfg.get("datumsformat", "%d.%m.%Y")).date()
        buchungen.append(Buchung(konto, d, betrag, text, " / ".join(r[s] for s in zwecke if r.get(s)), pfad.name))
        if cfg.get("saldo"):
            neu = zahl(r[cfg["saldo"]])
            if saldo is not None and saldo + betrag != neu:
                befunde.append(f"Konto {konto}: {pfad.name}, Zeile vom {tag(d)}: Saldo "
                               f"{fmt(saldo)} + {fmt(betrag)} ergibt nicht {fmt(neu)} €")
            if saldo is None:
                buchungen[-1].saldo_vorher = neu - betrag
            saldo = neu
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
            ende = None
            for p in liste:
                b, bef, saldo = csv_buchungen(p, k["csv"], name)
                h.befunde += bef
                if k["csv"].get("saldo"):
                    _nummerieren(b)
                info["auszuege"].append({"datei": p.name, "buchungen": len(b), "summe": sum((x.betrag for x in b), D("0")),
                                         "alter_saldo": b[0].saldo_vorher if b else None, "neuer_saldo": saldo,
                                         "geht_auf": not bef and saldo is not None, "von": _von(b), "bis": _bis(b)})
                if b and b[0].saldo_vorher is not None and "saldo_anfang" not in info:
                    info["saldo_anfang"] = b[0].saldo_vorher
                ende = saldo if saldo is not None else ende
                alle += b
            if ende is not None:
                info["saldo_ende"] = ende
        # the balance on 1 January and 31 December: the statements' first and last balance, less the bookings outside
        # the year (the first statement of a year mostly covers December of the year before)
        if "saldo_anfang" in info:
            info["saldo_anfang"] += sum((x.betrag for x in alle if x.datum.year < jahr), D("0"))
        if "saldo_ende" in info:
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
