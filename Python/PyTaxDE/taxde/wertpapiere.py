# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Securities beside the household: every contract note read, the holdings carried across the years, checked.

No bank is built in: what a note says, and where, is told in the YAML (the words below are an example):

    haushalt:
      wertpapiere:
        bezeichnung: Depot                       # optional: its name in the wealth (default Depot)
        belege: ["Depot/*_Abrechnung_*.pdf"]     # every note of every year: one business each
        arten: {"Kauf": kauf, "Verkauf": verkauf, "Ertrag": ertrag, "Storno": storno}   # by the field `art`
        felder:                                  # a pattern (or a list: the first that matches) with (?P<wert>...)
          art: '^(?P<wert>Kauf|Verkauf|Ertrag|Storno)'
          isin: 'ISIN (?P<wert>[A-Z]{2}[A-Z0-9]{10})'
          datum: ['Handelstag (?P<wert>\\d\\d\\.\\d\\d\\.\\d{4})', 'Zahltag (?P<wert>\\d\\d\\.\\d\\d\\.\\d{4})']
          stueck: 'Stück (?P<wert>[\\d.,]+)'
          kurswert: 'Kurswert EUR (?P<wert>[\\d.,]+)'
          gebuehren: ['Provision EUR (?P<wert>[\\d.,]+)']          # every match adds up (also for the taxes)
          endbetrag: 'Betrag zu Ihren (?P<vz>Lasten|Gunsten) EUR (?P<wert>-? ?[\\d.,]+)'
          gewinn: 'Gewinn/Verlust (?P<wert>-?[\\d.,]+) EUR'
          kapest: 'Kapitalertragsteuer EUR (?P<wert>-? ?[\\d.,]+)'   # a cancellation states it negative
          stueckzinsen: 'Stückzinsen EUR (?P<wert>[\\d.,]+)'         # accrued interest paid on a purchase
        lasten: 'Lasten'                         # the value of the group `vz` that makes `endbetrag` a debit
        aktie: 'Aktie'                           # a sale note that matches is a share (its own loss pot)
        buchung: '^Wertpapier'                   # the account bookings that belong to notes (each must have one)
        tage: 21                                 # optional: note and booking at most this many days apart
        depotauszuege:                           # optional: the holdings on a date, checked against the notes
          belege: ["Depot/*_Depotauszug_*.pdf"]
          stand: 'per (?P<wert>\\d\\d\\.\\d\\d\\.\\d{4})'
          position: '(?P<stueck>[\\d.,]+) Stück .*\\n(?:.*\\n){0,3}?ISIN (?P<isin>[A-Z0-9]{12})'
          gesamt: 'Gesamt (?P<wert>[\\d.,]+) EUR'
        steuerbescheinigung:                     # optional: the bank's annual tax certificate, checked against the notes
          belege: ["Depot/Steuerbescheinigung_*.pdf"]
          jahr: 'Kalenderjahr (?P<wert>\\d{4})'
          felder: {kapitalertraege: 'Kapitalerträge EUR (?P<wert>-? ?[\\d.,]+)',
                   kapest: '^Kapitalertragsteuer EUR (?P<wert>[\\d.,]+)', soli: '^Solidaritätszuschlag EUR (?P<wert>[\\d.,]+)'}
        steuerbuchungen: {kapest: '^Kapitalertragsteuer', soli: '^Solidarit'}   # tax the bank settles later on the account

Holdings are carried first in, first out (FIFO) over every note given -- so the notes of all years are named in
every year, and the year shows its own businesses and its holdings at the end. What it checks (the limits are in
taxde/grenzen.py):

- a sale's gain or loss as the bank states it against the FIFO gain (sale value less costs, less the cost of the
  lots sold): a difference means a purchase note is missing or a split was not booked;
- never more sold than held;
- every note of the year has its booking on an account (same amount, at most `tage` apart: a note redone after a
  cancellation is booked late), and every booking that `buchung` names has its note;
- the holdings by ISIN against every depot statement of the year;
- the year's capital income and taxes against the bank's tax certificate (to the bank's rounding). The income is
  counted the way the bank's loss pots do it: a loss on a share (`aktie`) only offsets gains on shares and is
  carried into the next year otherwise; every other loss, and accrued interest paid on a purchase, offsets any
  income. The taxes are those of the notes, less what the bank later refunds on the account (`steuerbuchungen`: a
  positive booking is a refund).

The value of the depot statement at the end of the year (`gesamt`) becomes part of the wealth.
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal as D

from . import grenzen
from . import kontoauszug
from .kontoauszug import dateien
from .posten import als_liste, cent, datum, fmt, muster, tag, zahl

FELDER = ("art", "isin", "bezeichnung", "datum", "stueck", "kurs", "kurswert", "gebuehren", "endbetrag", "gewinn",
          "ertrag", "kapest", "soli", "kist", "quellensteuer", "stueckzinsen")
TEXTFELDER = {"art", "isin", "bezeichnung", "datum"}
BETRAEGE = set(FELDER) - TEXTFELDER
SUMME = {"gebuehren", "kapest", "soli", "kist", "quellensteuer"}      # every match adds up
STEUERN = ("kapest", "soli", "kist")
ARTEN = ("kauf", "ertrag", "storno", "verkauf")    # the kinds of business, in their order on one day


@dataclass
class Geschaeft:
    datei: str
    art: str                     # one of ARTEN
    datum: object
    isin: str = ""
    bezeichnung: str = ""
    werte: dict = field(default_factory=dict)        # the amounts by field
    gewinn_fifo: D = None
    buchung: str = ""                                # the account booking it was matched with
    aktie: bool = False                              # a share: its loss only offsets gains on shares
    bestand_danach: dict = field(default_factory=dict)   # isin -> (units, cost) held after it

    def __getattr__(self, k):
        if k in BETRAEGE:
            return self.werte.get(k)
        raise AttributeError(k)

    def als_dict(self) -> dict:
        return {"datei": self.datei, "art": self.art, "datum": self.datum.isoformat(), "isin": self.isin,
                "bezeichnung": self.bezeichnung, **{k: self.werte.get(k) for k in sorted(BETRAEGE)},
                "gewinn_fifo": None if self.gewinn_fifo is None else cent(self.gewinn_fifo), "buchung": self.buchung,
                "aktie": self.aktie}


def _felder(cfg: dict) -> dict:
    """The field patterns of `felder`, checked and compiled once."""
    out = {}
    for f, werte in (cfg.get("felder") or {}).items():
        if f not in FELDER:
            raise ValueError(f"haushalt.wertpapiere.felder: unbekanntes Feld {f}, erlaubt: {', '.join(FELDER)}")
        out[f] = [muster(m, f"haushalt.wertpapiere.felder.{f}", re.MULTILINE) for m in als_liste(werte)]
    for a in (cfg.get("arten") or {}).values():
        if a not in ARTEN:
            raise ValueError(f"haushalt.wertpapiere.arten: {a!r}, erlaubt: {', '.join(ARTEN)}")
    return out


def lesen(text: str, cfg: dict, datei: str, lasten, felder=None) -> Geschaeft:
    """One note's text as a business, or None if its kind is not one of `arten`."""
    werte = {}
    for f, liste in (felder if felder is not None else _felder(cfg)).items():
        for m in liste:
            treffer = [t for t in (m.finditer(text) if f in SUMME else [m.search(text)]) if t]
            if not treffer:
                continue
            if f in BETRAEGE:
                summe = D("0")
                for t in treffer:
                    w = zahl(t.group("wert"))
                    vz = t.groupdict().get("vz")
                    summe += -abs(w) if vz and lasten and lasten.search(vz) else w
                werte[f] = werte.get(f, D("0")) + summe
            else:
                werte[f] = " ".join(treffer[0].group("wert").split())
            if f not in SUMME:
                break
    art = (cfg.get("arten") or {}).get(werte.get("art", ""))
    if art is None:
        return None
    if "datum" not in werte:
        raise ValueError(f"haushalt.wertpapiere: {datei}: kein Datum gefunden")
    g = Geschaeft(datei, art, datum(werte.pop("datum")), werte.pop("isin", ""), werte.pop("bezeichnung", ""))
    werte.pop("art", None)
    g.werte = werte
    if cfg.get("aktie"):
        g.aktie = g.art == "verkauf" and bool(muster(cfg["aktie"], "haushalt.wertpapiere.aktie").search(text))
    return g


def kapitalertrag(g) -> D:
    """What a business adds to the capital income: the taxable income the note states, else a loss on a sale, less
    the accrued interest paid on a purchase."""
    if g.ertrag is not None:
        return g.ertrag
    if g.art == "verkauf" and g.gewinn is not None and g.gewinn < 0:
        return g.gewinn
    if g.art == "kauf" and g.stueckzinsen:
        return -g.stueckzinsen
    return D("0")


def kapitalertraege(alle, jahr: int) -> dict:
    """The capital income of the year as the bank's loss pots count it, the years before carried forward."""
    vortrag_aktien = vortrag_allgemein = D("0")
    jahre = sorted({g.datum.year for g in alle} | {jahr})
    for j in jahre:
        if j > jahr:
            break
        gewinne_aktien = verluste_aktien = allgemein = D("0")
        for g in (g for g in alle if g.datum.year == j):
            k = kapitalertrag(g)
            if g.aktie:
                if k > 0:
                    gewinne_aktien += k
                else:
                    verluste_aktien -= k
            else:
                allgemein += k
        verluste_aktien += vortrag_aktien
        allgemein -= vortrag_allgemein
        verrechnet = min(gewinne_aktien, verluste_aktien)
        aktien, vortrag_aktien = gewinne_aktien - verrechnet, verluste_aktien - verrechnet
        if allgemein < 0:                    # a general loss also offsets gains on shares
            verrechnet = min(aktien, -allgemein)
            aktien -= verrechnet
            allgemein += verrechnet
        vortrag_allgemein = -allgemein if allgemein < 0 else D("0")
        allgemein = max(allgemein, D("0"))
    return {"kapitalertraege": allgemein + aktien, "aktiengewinne": aktien,
            "verlustvortrag_aktien": vortrag_aktien, "verlustvortrag_allgemein": vortrag_allgemein}


def _steuerbescheinigung(cfg, basis, jahr, h, im_jahr, ke) -> list:
    """The certificate of the year against the notes: one row per certified value."""
    sb = cfg["steuerbescheinigung"]
    stelle = "haushalt.wertpapiere.steuerbescheinigung"
    liste, fehlt = dateien(sb.get("belege"), basis or ".")
    for a in fehlt:
        h.befunde.append(f"Wertpapiere: Steuerbescheinigung {a} nicht gefunden")
    jm = muster(sb.get("jahr") or r"(?P<wert>\d{4})", f"{stelle}.jahr")
    texte = [(p.name, t) for p in liste for t in [kontoauszug.pdf_text(p)] if (m := jm.search(t)) and int(m.group("wert")) == jahr]
    if not texte:
        h.befunde.append(f"Wertpapiere: keine Steuerbescheinigung für {jahr}")
        return []
    name, text = texte[-1]
    berechnet = {"kapitalertraege": ke["kapitalertraege"], "aktiengewinne": ke["aktiengewinne"],
                 "quellensteuer": sum((g.quellensteuer or D("0") for g in im_jahr), D("0"))}
    gebucht = {k: muster(v, f"haushalt.wertpapiere.steuerbuchungen.{k}") for k, v in (cfg.get("steuerbuchungen") or {}).items()}
    for k in STEUERN:
        erstattet = sum((b.betrag for b in h.buchungen if b.datum.year == jahr and k in gebucht and gebucht[k].search(b.text)), D("0"))
        berechnet[k] = sum(((getattr(g, k) or D("0")) for g in im_jahr), D("0")) - erstattet
    zeilen = []
    for k, m in (sb.get("felder") or {}).items():
        if k not in berechnet:
            raise ValueError(f"{stelle}.felder: unbekanntes Feld {k}, erlaubt: {', '.join(berechnet)}")
        t = muster(m, f"{stelle}.felder.{k}", re.MULTILINE).search(text)
        if not t:
            h.befunde.append(f"Wertpapiere: Steuerbescheinigung {name}: {k} nicht gefunden")
            continue
        wert = zahl(t.group("wert"))
        d = berechnet[k] - wert
        stimmt = abs(d) <= grenzen.RUNDUNG_BANK
        zeilen.append({"feld": k, "bescheinigt": wert, "berechnet": cent(berechnet[k]), "differenz": cent(d),
                       "stimmt": stimmt, "datei": name})
        if not stimmt:
            h.befunde.append(f"Wertpapiere: Steuerbescheinigung {jahr} {k}: bescheinigt {fmt(wert)} €, aus den Abrechnungen "
                             f"{fmt(berechnet[k])} €")
    return zeilen


def _bestand_fifo(geschaefte, h):
    """FIFO over all businesses in order of date: each sale gets its FIFO gain; the lots held after each one."""
    lose = {}                                   # isin -> [[stueck, kosten je stueck]]
    for g in geschaefte:
        st = g.stueck or D("0")
        if g.art == "kauf" and st:
            kosten = (g.kurswert or D("0")) + (g.gebuehren or D("0"))
            lose.setdefault(g.isin, []).append([st, kosten / st])
        elif g.art == "verkauf" and st:
            rest, einstand = st, D("0")
            liste = lose.get(g.isin, [])
            while rest > 0 and liste:
                n = min(rest, liste[0][0])
                einstand += n * liste[0][1]
                liste[0][0] -= n
                rest -= n
                if liste[0][0] == 0:
                    liste.pop(0)
            if rest > 0:
                h.befunde.append(f"Wertpapiere: {tag(g.datum)} {g.bezeichnung or g.isin}: {fmt(rest)} Stück mehr "
                                 f"verkauft als nach den Abrechnungen gehalten -- fehlt eine Kaufabrechnung?")
            else:
                g.gewinn_fifo = (g.kurswert or D("0")) - (g.gebuehren or D("0")) - einstand
        for i, ls in lose.items():
            stueck = sum((los[0] for los in ls), D("0"))
            if stueck:
                g.bestand_danach[i] = (stueck, sum((los[0] * los[1] for los in ls), D("0")))
    return lose


def _depotauszuege(da: dict, basis, jahr: int, h) -> list:
    """The depot statements of the year: date, units by ISIN, total value."""
    stelle = "haushalt.wertpapiere.depotauszuege"
    st_m, pos_m, ges_m = (muster(da[k], f"{stelle}.{k}", re.MULTILINE) if da.get(k) else None for k in ("stand", "position", "gesamt"))
    liste, fehlt = dateien(da.get("belege"), basis or ".")
    for a in fehlt:
        h.befunde.append(f"Wertpapiere: Depotauszug {a} nicht gefunden")
    auszuege = []
    for p in liste:
        t = kontoauszug.pdf_text(p)
        m = st_m.search(t) if st_m else None
        if not m or datum(m.group("wert")).year != jahr:
            continue
        pos = {}
        for x in pos_m.finditer(t) if pos_m else []:
            pos[x.group("isin")] = pos.get(x.group("isin"), D("0")) + zahl(x.group("stueck"))
        gm = ges_m.search(t) if ges_m else None
        auszuege.append({"datei": p.name, "stand": datum(m.group("wert")), "positionen": pos,
                         "gesamt": zahl(gm.group("wert")) if gm else None})
    return auszuege


def wertpapiere(cfg: dict, basis, jahr: int, h):
    """Reads every note into h.wertpapiere (a dict for the display) and checks them; see the module docstring."""
    lasten = muster(cfg["lasten"], "haushalt.wertpapiere.lasten") if cfg.get("lasten") else None
    felder = _felder(cfg)
    liste, fehlt = dateien(cfg.get("belege"), basis or ".")
    for a in fehlt:
        h.befunde.append(f"Wertpapiere: Beleg {a} nicht gefunden")
    alle = [g for p in liste for g in [lesen(kontoauszug.pdf_text(p), cfg, p.name, lasten, felder)] if g is not None]
    alle.sort(key=lambda g: (g.datum, ARTEN.index(g.art)))
    _bestand_fifo(alle, h)
    im_jahr = [g for g in alle if g.datum.year == jahr]
    for g in im_jahr:
        if g.art == "verkauf" and g.gewinn is not None and g.gewinn_fifo is not None and abs(g.gewinn - g.gewinn_fifo) > grenzen.RUNDUNG_BANK:
            h.befunde.append(f"Wertpapiere: Verkauf {tag(g.datum)} {g.bezeichnung or g.isin}: Gewinn laut "
                             f"Abrechnung {fmt(g.gewinn)} €, nach FIFO aus den Kaufabrechnungen {fmt(g.gewinn_fifo)} €")

    # each note of the year with its account booking, each securities booking with its note
    tage = int(cfg.get("tage", grenzen.NOTE_BUCHUNG_TAGE))
    frei = list(h.buchungen)
    for g in im_jahr:
        if g.endbetrag is None or g.endbetrag == 0:
            continue
        b = next((b for b in frei if b.betrag == g.endbetrag and abs((b.datum - g.datum).days) <= tage), None)
        if b is None:
            if h.konten:
                h.befunde.append(f"Wertpapiere: {g.datei} ({fmt(g.endbetrag)} € am {tag(g.datum)}) ohne Buchung auf einem Konto")
            continue
        frei.remove(b)
        b.wertpapier = g.datei
        g.buchung = f"{b.datum.isoformat()} {b.konto}"
    if cfg.get("buchung"):
        bm = muster(cfg["buchung"], "haushalt.wertpapiere.buchung")
        for b in h.buchungen:
            if bm.search(b.text) and not b.wertpapier and b.datum.year == jahr:
                h.befunde.append(f"Wertpapiere: Buchung {tag(b.datum)} {b.text} ({fmt(b.betrag)} €) ohne Abrechnung")

    # holdings against the depot statements of the year; the last one becomes wealth
    auszuege = _depotauszuege(cfg["depotauszuege"], basis, jahr, h) if cfg.get("depotauszuege") else []
    vollstaendig = bool(auszuege)                # the notes give the holdings of every statement
    for a in auszuege:
        vorher = [g for g in alle if g.datum <= a["stand"]]
        unser = {i: s for i, (s, _) in (vorher[-1].bestand_danach if vorher else {}).items()}
        for isin in sorted(set(unser) | set(a["positionen"])):
            if unser.get(isin, D("0")) != a["positionen"].get(isin, D("0")):
                vollstaendig = False
                h.befunde.append(f"Wertpapiere: Depotauszug {tag(a['stand'])}: {isin} {fmt(a['positionen'].get(isin, D('0')))} "
                                 f"Stück, nach den Abrechnungen {fmt(unser.get(isin, D('0')))}")
    ende = [a for a in auszuege if a["gesamt"] is not None]
    if ende:
        a = max(ende, key=lambda a: a["stand"])
        h.vermoegen.append({"bezeichnung": str(cfg.get("bezeichnung") or "Depot"), "typ": "depot", "stand": a["stand"].isoformat(),
                            "betrag": cent(a["gesamt"]), "notiz": f"laut Depotauszug {a['datei']}", "belege": []})

    ke = kapitalertraege(alle, jahr)
    bescheinigung = _steuerbescheinigung(cfg, basis, jahr, h, im_jahr, ke) if cfg.get("steuerbescheinigung") else []
    jahresende = [g for g in alle if g.datum.year <= jahr]
    bestand = jahresende[-1].bestand_danach if jahresende else {}
    namen = {g.isin: g.bezeichnung for g in alle if g.bezeichnung}

    def s(art, f):
        return sum(((getattr(g, f) or D("0")) for g in im_jahr if art is None or g.art == art), D("0"))
    h.wertpapiere = {
        "geschaefte": [g.als_dict() for g in im_jahr],
        "bestand": [{"isin": i, "bezeichnung": namen.get(i, ""), "stueck": st, "einstand": cent(ek)} for i, (st, ek) in sorted(bestand.items())],
        "summen": {"kaeufe": s("kauf", "kurswert"), "verkaeufe": s("verkauf", "kurswert"), "gebuehren": s(None, "gebuehren"),
                   "gewinn": s("verkauf", "gewinn"), "ertraege": s("ertrag", "endbetrag") + s("storno", "endbetrag"),
                   "kapest": s(None, "kapest"), "soli": s(None, "soli"), "quellensteuer": s(None, "quellensteuer"),
                   "geschaefte": len(im_jahr), "einstand_jahresende": cent(sum((ek for _, ek in bestand.values()), D("0"))),
                   "kapitalertraege": ke["kapitalertraege"], "aktiengewinne": ke["aktiengewinne"],
                   "verlustvortrag_aktien": ke["verlustvortrag_aktien"]},
        "bezeichnung": str(cfg.get("bezeichnung") or "Depot"),
        "vollstaendig": vollstaendig,
        "steuerbescheinigung": bescheinigung,
        "depotauszuege": [{"datei": a["datei"], "stand": a["stand"].isoformat(), "gesamt": a["gesamt"], "geprueft": True}
                          for a in auszuege],
    }
