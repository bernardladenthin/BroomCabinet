# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The household beside the return: a block `haushalt:` in the same YAML file, for the same year.

The return knows what counts for the tax; the household block knows where all the money goes, every month,
and what is owned and owed at the end of the year. Both sit in one file so one file is the truth for the
year, and so the two can be checked against each other.

    haushalt:
      gruppen: {strom: wohnen, miete: wohnen, kfz: mobilitaet}     # optional: category -> group (pie charts)
      vertraege:          # recurring payments, the plan; income positive, spending negative
        - bezeichnung: Strom
          betrag: -71.30          # per payment
          zyklus: monatlich       # or months per payment: 1, 2, 3, 6, 12, 24, 36 ... ("alle 3 jahre" works too)
          kategorie: strom
          zahlungsweg: Girokonto  # optional, free text
          art: sparen             # optional: sparen / tilgung -- builds wealth; counted apart from spending
          von: 2026-03            # optional; bis: 2029-02; `ruhend: true` keeps a contract without counting it;
                                  # counted is what is active at `stand:` of the block (default: December)
          erkennen: "Stadtwerke"  # optional: pattern (regex, any case) that finds its bookings in the statements
          schwankt: true          # optional: the amount varies (dynamic tariff, by use) -- bookings not held to it
          kredit: Baudarlehen     # optional: the rate of this loan (kredite:) -- its repayment builds wealth
          versicherung:           # optional, an insurance: what the contract covers; its premium is betrag and zyklus
            sparte: Haftung       # required: the heading it is listed under
            anbieter: Versicherer AG
            nummer: "12.345.678"
            leistung: "10 Mio. € pauschal"
            prio: 1               # how much it matters, 1 = most
            steuer: sonstige Vorsorge
            stand: "Nachtrag 3, 19.10.2026"    # the document the figures come from (the file itself: belege)
            link: https://...     # the product's page
            ablauf: 2027-03       # optional: kuendigung: "3 Monate vor Ablauf"
            verlauf: [{ab: 2020-09, betrag: -4.80}]   # earlier premiums, each from its month; now: betrag
            notizen: ["Kinder bis 18 mitversichert"]
            deckt: [Haftung gegenüber Dritten]       # the risks (risiken:) it covers
      risiken:            # what could happen, covered or not: the map of the insurances
        - {bezeichnung: Haftung gegenüber Dritten, bereich: Haftung, wahrscheinlichkeit: 2, tragweite: 5,
           produkt: Privathaftpflicht, empfehlung: muss}
        - {bezeichnung: Fahrrad gestohlen, bereich: Wohnen, wahrscheinlichkeit: 3, tragweite: 1, selbst: "aus dem Ersparten"}
                                  # 1 to 5 each; covered by an active contract whose versicherung deckt it, else
                                  # carried on purpose (selbst: how), else open; optional: the usual product for it
                                  # and how much it is advised (muss, sollte, kann) -- drawn behind the circles
      schaetzungen:     # the plan where there is no contract: like a contract, plus `grundlage:` (required)
      ruecklagen:         # a reserve from a value and a yearly rate, optionally checked against a list of parts
        - {bezeichnung: Instandhaltung, wert: 300000, satz: 0.02, kategorie: haus,
           bauteile: [{bezeichnung: Dach, kosten: 15000, jahre: 50}]}
      vermoegen:          # what is owned (positive) and owed (negative), each with its own date
        - {bezeichnung: Tagesgeld, typ: konto, stand: 2026-12-31, betrag: 2500, anfang: 2100}
        - {bezeichnung: Auto, typ: fahrzeug, stand: 2026-12-31, betrag: 9000, kauf: {datum: 2026-04-01, betrag: 10000}}
                                  # kauf, verkauf: what was paid and what came in, for the books (taxde/buchfuehrung.py);
                                  # sold in the year: betrag 0. The bookings of the price have a rule with `art: sparen`
                                  # zahlungen: [{datum, betrag}] -- further payments, each on its day: the instalments
                                  # of a house, or (negative) what a debt grew by; also without `kauf`
                                  # verkauf: {datum, betrag, geschaetzt: 8200} -- what it was estimated at on that day:
                                  # the books then show the price's difference to it on its own
                                  # wertkurve: {erstzulassung, datum, betrag} instead of betrag (and of geschaetzt): a
                                  # car's value on the day of `stand`, or of the sale (betrag is then 0 by itself),
                                  # reckoned from the known one on `datum` by the usual curve (taxde/wertkurve.py)
      anwartschaften:     # a pension promised, per month: shown with its receipt, never part of the wealth
        - {bezeichnung: Gesetzliche Rente, stand: 2026-02-14, erreicht: 820.15, hochgerechnet: 2210.40, ab: 2045-02,
           belege: ["Renteninformation 2026.pdf"]}
      kredite:            # a loan: its balance at a date, its rate, the interest -- projected to its end
        - {bezeichnung: Baudarlehen, restschuld: 150000, stand: 2026-01-01, rate: 900, zinssatz: 0.025,
           ende: 2043-06, sondertilgungen: [{datum: 2026-07-01, betrag: 5000}],
           buchung: 'Tilgung (?P<tilgung>[\\d.,]+) Zinsen (?P<zinsen>[\\d.,]+)'}   # read from the rate's bookings
                                  # auszahlungen: [{datum, betrag}] -- a loan paid out in parts, until `stand`: the books
                                  # show each part from its day on, and not the whole loan from 1 January
        - {bezeichnung: Privatdarlehen, restschuld: 6000, stand: 2026-01-01, rate: 270, zinssatz: 0}
                                  # without interest and `buchung`: each booking of its contract repays in full
      vorjahr: "Steuererklärung 2025.yaml"   # optional: wealth without a new date here is taken from that file
      freistellungsauftraege:
        - {institut: Bank A, betrag: 800, ertraege: 120}           # ertraege: of this year, optional
      konten:             # bank statements to read (taxde/kontoauszug.py), every booking classified
      wertpapiere:        # securities: every contract note, holdings FIFO across the years (taxde/wertpapiere.py)
      regeln:             # how a booking is classified when no contract `erkennen`s it
        - {muster: "Supermarkt|Bäckerei", kategorie: lebensmittel}
        - {muster: "Zahlungsdienst", umbuchung: true}            # between own accounts: neither income nor spending
      abgleich:           # the statements against the return: a category against a section of the return
        - {kategorie: spende, abschnitt: "Sonderausgaben: Spenden und Mitgliedsbeiträge"}
      prognose:           # optional: straight lines of the net worth into later years, viewer only (taxde/prognose.py)
        bis: 2040
        linien: [{bezeichnung: "Ersparnis der letzten drei Jahre", methode: ersparnis, jahre: 3}]

Everything comes out per month (amount ÷ months per payment), exact to the cent, nothing rounded before the
sums. The findings -- a booking that does not fit its contract, a statement whose balance does not add up,
too many exemption orders, a loan that would not end when its contract says -- go into the hints of the year.
"""
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from pathlib import Path

from . import grenzen, wertkurve
from .kontoauszug import ARTEN, einlesen, zuordnen
from .posten import als_liste, cent, dec, fmt, monat, muster, tag, text_monat, zahl
from .prognose import lesen as prognose_lesen
from .posten import datum  # noqa: F401 -- the household's date reading, as before also taxde.haushalt.datum
from .wertpapiere import wertpapiere

ZYKLEN = {"monatlich": 1, "zweimonatlich": 2, "vierteljaehrlich": 3, "vierteljährlich": 3, "quartalsweise": 3,
          "halbjaehrlich": 6, "halbjährlich": 6, "jaehrlich": 12, "jährlich": 12}
VERTRAG_KEYS = {"bezeichnung", "betrag", "zyklus", "kategorie", "zahlungsweg", "art", "von", "bis", "ruhend",
                "erkennen", "zweck", "schwankt", "notiz", "belege", "grundlage", "kredit", "versicherung"}
VERSICHERUNG_KEYS = {"sparte", "anbieter", "nummer", "leistung", "prio", "steuer", "stand", "link", "ablauf",
                     "kuendigung", "verlauf", "notizen", "deckt"}
RISIKO_KEYS = {"bezeichnung", "bereich", "wahrscheinlichkeit", "tragweite", "selbst", "notiz", "produkt", "empfehlung"}
EMPFEHLUNGEN = ("muss", "sollte", "kann")     # how much the usual product for a risk is advised, strongest first


def zyklus_monate(z) -> int:
    """Months per payment from a number or a word: monatlich 1, vierteljährlich 3, jährlich 12,
    'alle 2 monate' 2, 'alle 3 jahre' 36."""
    if isinstance(z, int) and z > 0:
        return z
    t = str(z).strip().lower()
    if t in ZYKLEN:
        return ZYKLEN[t]
    m = re.fullmatch(r"(?:alle\s+)?(\d+)\s*(monate?|jahre?)", t)
    if m:
        return int(m.group(1)) * (12 if m.group(2).startswith("jahr") else 1)
    raise ValueError(f"zyklus {z!r}: monatlich, vierteljährlich, halbjährlich, jährlich, eine Zahl von Monaten "
                     f"oder 'alle N monate/jahre'")


@dataclass
class Zeile:
    """A contract, an estimate or a reserve, reduced to its share per month."""
    quelle: str                 # vertraege, schaetzungen, ruecklagen
    bezeichnung: str
    kategorie: str
    betrag: D                   # per payment (a reserve: per year)
    zyklus: int                 # months per payment
    monatlich: D                # exact, not rounded
    art: str = ""               # "", sparen, tilgung
    aktiv: bool = True
    zahlungsweg: str = ""
    notiz: str = ""
    grundlage: str = ""
    erkennen: str = ""
    zweck: str = ""
    belege: list = field(default_factory=list)
    von: str = ""
    bis: str = ""
    kredit: str = ""            # the loan (haushalt.kredite) whose rate this is
    schwankt: bool = False      # the amount varies (a dynamic tariff, by use): its bookings are not held to it
    versicherung: dict = None   # an insurance: what it covers (taxde/haushalt.py, _versicherung)
    tilgung_monatlich: D = D("0")                 # of monatlich: the part that repays the loan (negative)
    ist: list = field(default_factory=list)       # the bookings found for it in the statements


@dataclass
class Haushalt:
    jahr: int
    zeilen: list = field(default_factory=list)            # list[Zeile]
    gruppen: dict = field(default_factory=dict)           # kategorie -> gruppe
    bauteile: list = field(default_factory=list)          # (reserve, sum per month of its parts, the reserve per month)
    vermoegen: list = field(default_factory=list)         # dicts
    anwartschaften: list = field(default_factory=list)    # dicts: pensions promised, per month
    risiken: list = field(default_factory=list)           # dicts: what could happen, and how it is met
    kredite: list = field(default_factory=list)           # dicts with the projection
    freistellung: list = field(default_factory=list)      # dicts
    konten: list = field(default_factory=list)            # dicts: statements read, balances
    buchungen: list = field(default_factory=list)         # kontoauszug.Buchung of this year, classified
    abgleich: list = field(default_factory=list)          # dicts: a category against a section of the return
    befunde: list = field(default_factory=list)           # findings, as text
    freistellung_summen: dict = field(default_factory=dict)
    stand: str = ""                                       # the month the plan describes (JJJJ-MM)
    wertpapiere: dict = field(default_factory=dict)       # taxde/wertpapiere.py: businesses, holdings, sums
    prognose: dict = field(default_factory=dict)          # taxde/prognose.py: the lines asked for, not yet reckoned

    def gruppe(self, kategorie: str) -> str:
        return self.gruppen.get(kategorie, kategorie)


# ------------------------------------------------------------------ the plan: contracts, estimates, reserves
def _zeile(p: dict, quelle: str, stand: tuple) -> Zeile:
    name = p.get("bezeichnung") or "?"
    if quelle != "ruecklagen":
        unbekannt = set(p) - VERTRAG_KEYS
        if unbekannt:
            raise ValueError(f"haushalt.{quelle}: {name}: unbekannte Angabe {', '.join(sorted(unbekannt))}")
    kat = str(p.get("kategorie") or "").strip()
    if not kat:
        raise ValueError(f"haushalt.{quelle}: {name}: kategorie fehlt")
    art = str(p.get("art") or "")
    if art not in ARTEN:
        raise ValueError(f"haushalt.{quelle}: {name}: art {art!r}, erlaubt: sparen, tilgung")
    if quelle == "ruecklagen":
        if "wert" not in p or "satz" not in p:
            raise ValueError(f"haushalt.ruecklagen: {name}: wert und satz fehlen (jährlich wert × satz)")
        jaehrlich = -dec(p["wert"]) * dec(p["satz"])
        z = Zeile(quelle, name, kat, cent(jaehrlich), 12, jaehrlich / 12, art,
                  grundlage=f"{fmt(dec(p['wert']))} € × {dec(p['satz']) * 100:g} % im Jahr")
    else:
        if "betrag" not in p:
            raise ValueError(f"haushalt.{quelle}: {name}: betrag fehlt")
        if quelle == "schaetzungen" and not str(p.get("grundlage") or "").strip():
            raise ValueError(f"haushalt.schaetzungen: {name}: grundlage fehlt (woher der Betrag kommt)")
        n = zyklus_monate(p.get("zyklus", 1))
        b = dec(p["betrag"])
        z = Zeile(quelle, name, kat, b, n, b / n, art, grundlage=str(p.get("grundlage") or ""))
    z.zahlungsweg = str(p.get("zahlungsweg") or "")
    z.notiz = str(p.get("notiz") or "")
    z.erkennen = str(p.get("erkennen") or "")
    z.zweck = str(p.get("zweck") or "")
    z.kredit = str(p.get("kredit") or "")
    z.schwankt = bool(p.get("schwankt", False))
    z.belege = als_liste(p.get("belege"))
    if p.get("von"):
        z.von = text_monat(monat(p["von"]))
    if p.get("bis"):
        z.bis = text_monat(monat(p["bis"]))
    ruhend = p.get("ruhend", False)
    if not isinstance(ruhend, bool):
        raise ValueError(f"haushalt.{quelle}: {name}: ruhend: true oder false")
    # active at the plan's date (`stand:` of the block, else December of the year): not resting, begun, not ended
    z.aktiv = not ruhend and not (z.von and monat(z.von) > stand) and not (z.bis and monat(z.bis) < stand)
    for m in (z.erkennen, z.zweck):
        if m:
            muster(m, f"haushalt.{quelle}: {name}")
    if "versicherung" in p:
        if quelle != "vertraege":
            raise ValueError(f"haushalt.{quelle}: {name}: versicherung nur bei vertraege (der Beitrag ist der Vertrag)")
        z.versicherung = _versicherung(p["versicherung"], name)
    return z


def _versicherung(v, name: str) -> dict:
    """What an insurance covers, beside its contract: the premium is the contract's `betrag` and `zyklus`, so it is
    written once; here the provider, the number, the cover, the priority, how it counts in the return, the document
    the figures come from, its end and notice, earlier premiums and notes."""
    wo = f"haushalt.vertraege: {name}: versicherung"
    if not isinstance(v, dict):
        raise ValueError(f"{wo}: muss ein Block sein (sparte:, anbieter:, leistung: ...)")
    unbekannt = set(v) - VERSICHERUNG_KEYS
    if unbekannt:
        raise ValueError(f"{wo}: unbekannte Angabe {', '.join(sorted(unbekannt))}")
    if not str(v.get("sparte") or "").strip():
        raise ValueError(f"{wo}: sparte fehlt (die Überschrift, unter der sie steht)")
    out = {k: str(v[k]).strip() for k in ("sparte", "anbieter", "nummer", "leistung", "steuer", "stand", "link",
                                          "kuendigung") if v.get(k) not in (None, "")}
    if "prio" in v:
        if not isinstance(v["prio"], int) or isinstance(v["prio"], bool) or v["prio"] < 1:
            raise ValueError(f"{wo}: prio ist eine ganze Zahl ab 1 (1 = am wichtigsten)")
        out["prio"] = v["prio"]
    if v.get("ablauf"):
        out["ablauf"] = text_monat(monat(v["ablauf"]))
    if "verlauf" in v:
        liste = v["verlauf"]
        if not isinstance(liste, list) or any(not isinstance(x, dict) or set(x) != {"ab", "betrag"} for x in liste):
            raise ValueError(f"{wo}: verlauf braucht eine Liste aus ab (Monat) und betrag")
        out["verlauf"] = sorted(({"ab": text_monat(monat(x["ab"])), "betrag": cent(dec(x["betrag"]))} for x in liste),
                                key=lambda x: x["ab"])
    if "notizen" in v:
        n = v["notizen"]
        if not isinstance(n, list) or any(not isinstance(x, str) for x in n):
            raise ValueError(f"{wo}: notizen ist eine Liste aus Text")
        out["notizen"] = [x.strip() for x in n if x.strip()]
    if "deckt" in v:
        n = v["deckt"]
        if not isinstance(n, list) or any(not isinstance(x, str) or not x.strip() for x in n):
            raise ValueError(f"{wo}: deckt ist eine Liste aus Risiken (ihre bezeichnung unter risiken:)")
        out["deckt"] = [x.strip() for x in n]
    return out


def _risiken(liste, h: "Haushalt") -> list:
    """The risks of the household, each with how likely and how grave it is (1 to 5), and how it is met: covered by
    the active contracts whose `versicherung: deckt:` names it, else carried on purpose (`selbst:`), else open."""
    if not isinstance(liste, list):
        raise ValueError("haushalt.risiken: eine Liste aus bezeichnung, bereich, wahrscheinlichkeit, tragweite")
    out, namen = [], set()
    for p in liste:
        name = str((p or {}).get("bezeichnung") or "").strip() if isinstance(p, dict) else ""
        if not name:
            raise ValueError("haushalt.risiken: jedes Risiko braucht eine bezeichnung")
        unbekannt = set(p) - RISIKO_KEYS
        if unbekannt:
            raise ValueError(f"haushalt.risiken: {name}: unbekannte Angabe {', '.join(sorted(unbekannt))}")
        if name in namen:
            raise ValueError(f"haushalt.risiken: {name} steht zweimal da")
        namen.add(name)
        if not str(p.get("bereich") or "").strip():
            raise ValueError(f"haushalt.risiken: {name}: bereich fehlt (Gesundheit, Wohnen ...)")
        for k in ("wahrscheinlichkeit", "tragweite"):
            x = p.get(k)
            if not isinstance(x, int) or isinstance(x, bool) or not 1 <= x <= 5:
                raise ValueError(f"haushalt.risiken: {name}: {k} ist eine ganze Zahl von 1 bis 5")
        empfehlung = str(p.get("empfehlung") or "").strip()
        if empfehlung and empfehlung not in EMPFEHLUNGEN:
            raise ValueError(f"haushalt.risiken: {name}: empfehlung ist {', '.join(EMPFEHLUNGEN)}")
        out.append({"bezeichnung": name, "bereich": str(p["bereich"]).strip(),
                    "wahrscheinlichkeit": p["wahrscheinlichkeit"], "tragweite": p["tragweite"],
                    "selbst": str(p.get("selbst") or "").strip(), "notiz": str(p.get("notiz") or ""),
                    "produkt": str(p.get("produkt") or "").strip(), "empfehlung": empfehlung,
                    "durch": [], "ruhend": []})
    je = {r["bezeichnung"]: r for r in out}
    for z in h.zeilen:
        for name in (z.versicherung or {}).get("deckt", []):
            if name not in je:
                raise ValueError(f"haushalt.vertraege: {z.bezeichnung}: deckt {name!r}, das unter risiken: fehlt")
            je[name]["durch" if z.aktiv else "ruhend"].append(z.bezeichnung)
    for r in out:
        r["status"] = "abgesichert" if r["durch"] else "selbst getragen" if r["selbst"] else "offen"
        r["monatlich"] = cent(sum((z.monatlich for z in h.zeilen if z.aktiv and z.bezeichnung in r["durch"]), D("0")))
    return out


def _bauteile(p: dict, z: Zeile, h: Haushalt):
    teile = p.get("bauteile") or []
    if not teile:
        return
    summe = sum((-dec(t["kosten"]) / int(t["jahre"]) / 12 for t in teile), D("0"))
    h.bauteile.append({"ruecklage": z.bezeichnung, "teile": [
        {"bezeichnung": t.get("bezeichnung", "?"), "kosten": cent(dec(t["kosten"])), "jahre": int(t["jahre"]),
         "monatlich": cent(-dec(t["kosten"]) / int(t["jahre"]) / 12), "quelle": str(t.get("quelle") or "")}
        for t in teile], "monatlich_teile": cent(summe), "monatlich": cent(z.monatlich)})
    if z.monatlich and abs(summe - z.monatlich) > abs(z.monatlich) * grenzen.RUECKLAGE_TOLERANZ:
        h.befunde.append(f"Rücklage {z.bezeichnung}: die Bauteilliste ergibt {fmt(summe)} € im Monat, "
                         f"die Rücklage {fmt(z.monatlich)} € -- mehr als {(grenzen.RUECKLAGE_TOLERANZ * 100).normalize():f} % auseinander")


# ------------------------------------------------------------------ wealth, loans, exemption orders
def _nach_kurve(p: dict, name: str) -> dict:
    """The asset with the figures its `wertkurve:` stands for: the value on its date, or sold, the estimate on that day."""
    verkauf = p.get("verkauf")
    if "betrag" in p and not verkauf or isinstance(verkauf, dict) and "geschaetzt" in verkauf:
        raise ValueError(f"haushalt.vermoegen: {name}: wertkurve rechnet betrag und geschaetzt aus, beides nicht angeben")
    if isinstance(verkauf, dict) and "datum" in verkauf:
        return {"betrag": 0, **p, "verkauf": {**verkauf, "geschaetzt": wertkurve.aus_angabe(p["wertkurve"], name, verkauf["datum"])}}
    return {**p, "betrag": wertkurve.aus_angabe(p["wertkurve"], name, p["stand"])} if "stand" in p else p


def _teilbetraege(liste, wo: str) -> list:
    """Amounts, each with its day, in their order."""
    if not isinstance(liste, list) or any(not isinstance(x, dict) or set(x) != {"datum", "betrag"} for x in liste):
        raise ValueError(f"{wo} braucht eine Liste aus datum und betrag")
    return sorted(({"datum": datum(x["datum"]).isoformat(), "betrag": cent(dec(x["betrag"]))} for x in liste), key=lambda x: x["datum"])


def _vermoegen(p: dict, jahr: int, h: Haushalt) -> dict:
    name = p.get("bezeichnung") or "?"
    if "wertkurve" in p:
        p = _nach_kurve(p, name)
    for k in ("typ", "stand", "betrag"):
        if k not in p:
            raise ValueError(f"haushalt.vermoegen: {name}: {k} fehlt")
    st = datum(p["stand"])
    v = {"bezeichnung": name, "typ": str(p["typ"]), "stand": st.isoformat(), "betrag": cent(dec(p["betrag"])),
         "notiz": str(p.get("notiz") or ""),
         "belege": als_liste(p.get("belege"))}
    if "anfang" in p:
        v["anfang"] = cent(dec(p["anfang"]))
        v["veraenderung"] = v["betrag"] - v["anfang"]
    for k in ("kauf", "verkauf"):
        if k in p:
            x = p[k]
            if not isinstance(x, dict) or set(x) - ({"geschaetzt"} if k == "verkauf" else set()) != {"datum", "betrag"}:
                raise ValueError(f"haushalt.vermoegen: {name}: {k} braucht datum und betrag{' (und geschaetzt)' if k == 'verkauf' else ''}")
            v[k] = {"datum": datum(x["datum"]).isoformat(), **{b: cent(dec(x[b])) for b in ("betrag", "geschaetzt") if b in x}}
            if min(v[k]["betrag"], v[k].get("geschaetzt", 0)) < 0 or v[k]["datum"] > v["stand"]:
                raise ValueError(f"haushalt.vermoegen: {name}: {k} nach dem stand oder mit negativem betrag")
    if "zahlungen" in p:
        v["zahlungen"] = _teilbetraege(p["zahlungen"], f"haushalt.vermoegen: {name}: zahlungen")
        if any(x["datum"] > v.get("verkauf", {"datum": v["stand"]})["datum"] for x in v["zahlungen"]):
            raise ValueError(f"haushalt.vermoegen: {name}: zahlungen nach dem stand oder dem Verkauf")
    if "verkauf" in v and (v["betrag"] or v["verkauf"]["datum"] < v.get("kauf", v["verkauf"])["datum"]):
        raise ValueError(f"haushalt.vermoegen: {name}: verkauft, also betrag: 0 und der Verkauf nicht vor dem Kauf")
    if st.year < jahr:
        h.befunde.append(f"Vermögen {name}: Stand {tag(st)} ist älter als das Jahr {jahr}")
    return v


def _anwartschaft(p: dict) -> dict:
    """A pension promised: what is reached so far and what it would be at its beginning, per month."""
    name = p.get("bezeichnung") or "?"
    unbekannt = set(p) - {"bezeichnung", "stand", "erreicht", "hochgerechnet", "ab", "notiz", "belege"}
    if unbekannt:
        raise ValueError(f"haushalt.anwartschaften: {name}: unbekannte Angabe {', '.join(sorted(unbekannt))}")
    if "stand" not in p or not ("erreicht" in p or "hochgerechnet" in p):
        raise ValueError(f"haushalt.anwartschaften: {name}: stand und erreicht oder hochgerechnet fehlen (Euro im Monat)")
    return {"bezeichnung": name, "stand": datum(p["stand"]).isoformat(),
            **{k: cent(dec(p[k])) if k in p else None for k in ("erreicht", "hochgerechnet")},
            "ab": text_monat(monat(p["ab"])) if p.get("ab") else "", "notiz": str(p.get("notiz") or ""),
            "belege": als_liste(p.get("belege"))}


def _monate_bis(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month


def tilgungsplan(restschuld: D, stand: date, rate: D, zinssatz: D, sondertilgungen=(), bis_monate=grenzen.PLAN_MAX_MONATE) -> list:
    """Month by month from `stand`: (first day of the month, interest, repayment, special repayment, balance
    after it). Interest monthly at zinssatz / 12 on the balance, the rate paid at the end of each month,
    a special repayment in its month."""
    st = {}
    for s in sondertilgungen:
        d = datum(s["datum"])
        st[(d.year, d.month)] = st.get((d.year, d.month), D("0")) + dec(s["betrag"])
    plan, rest, j, m = [], restschuld, stand.year, stand.month
    for _ in range(bis_monate):
        if rest <= 0:
            break
        zins = (rest * zinssatz / 12).quantize(D("0.01"), rounding=ROUND_HALF_UP)   # as banks round interest
        tilgung = min(rate - zins, rest)
        if tilgung <= 0:
            raise ValueError(f"die Rate {fmt(rate)} € deckt die Zinsen ({fmt(zins)} €) nicht")
        rest -= tilgung
        sonder = min(st.get((j, m), D("0")), rest)
        rest -= sonder
        plan.append((date(j, m, 1), zins, tilgung, sonder, rest))
        j, m = (j + 1, 1) if m == 12 else (j, m + 1)
    return plan


def zinssatz_aus_laufzeit(restschuld: D, rate: D, monate: int) -> D:
    """The yearly rate at which `rate` per month pays off `restschuld` in exactly `monate` months (no special
    repayments): the inverse of the annuity formula, by bisection."""
    def rest(z):
        r = restschuld
        for _ in range(monate):
            r = r * (1 + z / 12) - rate
        return r
    unten, oben = D("0"), grenzen.ZINSSATZ_HOECHSTENS
    if rest(unten) > 0:
        raise ValueError("auch ohne Zinsen reicht die Rate nicht bis zum Ende")
    for _ in range(grenzen.ZINSSATZ_SCHRITTE):
        mitte = (unten + oben) / 2
        unten, oben = (mitte, oben) if rest(mitte) < 0 else (unten, mitte)
    return ((unten + oben) / 2).quantize(grenzen.ZINSSATZ_STELLEN)


def _kredit(p: dict, jahr: int, h: Haushalt) -> dict:
    """A loan: its balance at `stand`, carried forward by the repayments its bookings name (`buchung:` reads
    repayment and interest from the purpose of the contract's bookings), its rate of interest (the contract's,
    else the one the last booking shows, else the one at which it would end on `ende`), projected to its end."""
    name = p.get("bezeichnung") or "?"
    for k in ("restschuld", "stand", "rate"):
        if k not in p:
            raise ValueError(f"haushalt.kredite: {name}: {k} fehlt")
    unbekannt = set(p) - {"bezeichnung", "restschuld", "stand", "rate", "zinssatz", "ende", "sondertilgungen",
                          "auszahlungen", "buchung", "notiz", "belege"}
    if unbekannt:
        raise ValueError(f"haushalt.kredite: {name}: unbekannte Angabe {', '.join(sorted(unbekannt))}")
    rest, st, rate = dec(p["restschuld"]), datum(p["stand"]), dec(p["rate"])
    ende = date(*monat(p["ende"]), 1) if p.get("ende") else None
    sonder = [(datum(s["datum"]), dec(s["betrag"])) for s in p.get("sondertilgungen") or []]
    k = {"bezeichnung": name, "restschuld": cent(rest), "stand": st.isoformat(), "rate": cent(rate),
         "ende_vertrag": ende.isoformat()[:7] if ende else "", "notiz": str(p.get("notiz") or ""),
         "sondertilgungen": [{"datum": d.isoformat(), "betrag": cent(b)} for d, b in sonder],
         "belege": als_liste(p.get("belege"))}
    if "auszahlungen" in p:
        k["auszahlungen"] = _teilbetraege(p["auszahlungen"], f"haushalt.kredite: {name}: auszahlungen")
        if any(x["datum"] > k["stand"] or x["betrag"] <= 0 for x in k["auszahlungen"]):
            raise ValueError(f"haushalt.kredite: {name}: auszahlungen nach dem stand oder nicht über 0")

    # the bookings of the contract(s) paying this loan, with repayment and interest from their purpose --
    # or, for a loan without interest (zinssatz: 0, no buchung: a private one), each booking repays in full
    ist = []
    if not p.get("buchung") and p.get("zinssatz") is not None and dec(p["zinssatz"]) == 0:
        ist = sorted((b.datum, D("0"), -b.betrag) for z in h.zeilen if z.kredit == name for b in z.ist)
    elif p.get("buchung"):
        rate_muster = muster(p["buchung"], f"haushalt.kredite: {name}: buchung")
        for z in h.zeilen:
            if z.kredit != name:
                continue
            for b in z.ist:
                m = rate_muster.search(b.zweck)
                if not m:
                    h.befunde.append(f"Kredit {name}: Buchung {tag(b.datum)} nennt Tilgung und Zinsen nicht")
                    continue
                # before repayment begins (a loan paid out in parts) a booking names the interest only
                t = zahl(m.group("tilgung")) if m.groupdict().get("tilgung") else D("0")
                zi = zahl(m.group("zinsen"))
                if t + zi != -b.betrag:
                    h.befunde.append(f"Kredit {name}: Buchung {tag(b.datum)}: Tilgung {fmt(t)} + Zinsen "
                                     f"{fmt(zi)} ist nicht die Rate {fmt(-b.betrag)} €")
                ist.append((b.datum, zi, t))
        ist.sort()
    k["ist"] = [{"datum": d.isoformat(), "zinsen": zi, "tilgung": t} for d, zi, t in ist]

    # the balance after the last booking: the one at `stand`, less what was repaid since
    nach = [x for x in ist if x[0] >= st]
    aktuell, ab = rest, st
    if nach:
        aktuell = rest - sum((t for _, _, t in nach), D("0")) - sum((b for d, b in sonder if st <= d <= nach[-1][0]), D("0"))
        letzte = nach[-1][0]
        ab = date(letzte.year + (letzte.month == 12), letzte.month % 12 + 1, 1)
    k["restschuld_aktuell"], k["stand_aktuell"] = cent(aktuell), (nach[-1][0] if nach else st).isoformat()
    if ist and st.year == jahr:   # back to 1 January: the balance at `stand` plus what was repaid before it, less what was paid out
        k["restschuld_anfang"] = cent(rest + sum((t for d, _, t in ist if d < st and d.year == jahr), D("0"))
                                      + sum((b for d, b in sonder if d < st and d.year == jahr), D("0"))
                                      - sum((x["betrag"] for x in k.get("auszahlungen", ()) if datum(x["datum"]).year == jahr), D("0")))

    if p.get("zinssatz") is not None:
        z, k["zinssatz_herkunft"] = dec(p["zinssatz"]), "Vertrag"
    elif nach:
        # the interest of the last booking on the balance before it
        _, zi, t = nach[-1]
        z, k["zinssatz_herkunft"] = (zi * 12 / (aktuell + t)).quantize(grenzen.ZINSSATZ_STELLEN), "aus der letzten Buchung"
    elif ende:
        z, k["zinssatz_herkunft"] = zinssatz_aus_laufzeit(rest, rate, _monate_bis(st, ende) + 1), "aus der Laufzeit abgeleitet"
        h.befunde.append(f"Kredit {name}: Zinssatz fehlt, aus Restschuld, Rate und Ende abgeleitet: "
                         f"{_prozent(z)} (zinssatz: aus dem Vertrag eintragen)")
    else:
        raise ValueError(f"haushalt.kredite: {name}: zinssatz, buchung oder ende fehlt")
    k["zinssatz"] = z
    if p.get("zinssatz") is not None and nach:
        _, zi, t = nach[-1]
        gebucht = zi * 12 / (aktuell + t)
        if abs(gebucht - z) > grenzen.ZINSSATZ_TOLERANZ:
            h.befunde.append(f"Kredit {name}: die letzte Buchung zeigt {_prozent(gebucht)} Zinsen, im Vertrag {_prozent(z)}")

    plan = tilgungsplan(aktuell, ab, rate, z, [{"datum": d, "betrag": b} for d, b in sonder if d >= ab])
    if plan and plan[-1][4] > 0:
        h.befunde.append(f"Kredit {name}: nach {grenzen.PLAN_MAX_MONATE // 12} Jahren noch nicht getilgt")
    k["ende_rechnung"] = plan[-1][0].isoformat()[:7] if plan else ab.isoformat()[:7]
    if ende and plan and abs(_monate_bis(ende, plan[-1][0])) > grenzen.KREDIT_ENDE_TOLERANZ_MONATE:
        h.befunde.append(f"Kredit {name}: getilgt laut Rechnung {k['ende_rechnung']} (Zinssatz {_prozent(z)}, "
                         f"{k['zinssatz_herkunft']}), laut Vertrag {k['ende_vertrag']} -- Sondertilgungen, Zinsbindung "
                         f"oder Rate prüfen")
    im_jahr = [x for x in plan if x[0].year == jahr]
    ist_jahr = [x for x in ist if x[0].year == jahr]
    k["jahr"] = {"zinsen": sum((x[1] for x in ist_jahr), D("0")) + sum((x[1] for x in im_jahr), D("0")),
                 "tilgung": sum((x[2] for x in ist_jahr), D("0")) + sum((x[2] for x in im_jahr), D("0")),
                 "sondertilgung": sum((b for d, b in sonder if d.year == jahr), D("0")),
                 "monate": len(ist_jahr) + len(im_jahr), "davon_gebucht": len(ist_jahr)}
    bis_jahr = [x for x in plan if x[0].year <= jahr]
    k["restschuld_jahresende"] = cent(bis_jahr[-1][4]) if bis_jahr else cent(aktuell)
    # one point per year end for the chart: the balance on 31 December
    k["verlauf"] = [{"jahr": x[0].year, "restschuld": cent(x[4])} for x in plan if x[0].month == 12 or x is plan[-1]]
    k["zinsen_bis_ende"] = sum((x[1] for x in plan), D("0"))
    return k


def _prozent(z: D) -> str:
    return f"{z * 100:.3f} %".replace(".", ",")


def _freistellung(liste: list, regeln, zusammen: bool, h: Haushalt):
    pausch = regeln.sparer_pauschbetrag * (2 if zusammen else 1)
    summe, ertraege = D("0"), D("0")
    for p in liste:
        name = p.get("institut") or p.get("bezeichnung") or "?"
        b = dec(p.get("betrag", 0))
        f = {"institut": name, "betrag": cent(b), "notiz": str(p.get("notiz") or "")}
        if "ertraege" in p:
            e = dec(p["ertraege"])
            f["ertraege"] = cent(e)
            ertraege += e
            if e > b:
                h.befunde.append(f"Freistellungsauftrag {name}: Erträge {fmt(e)} € über dem Auftrag ({fmt(b)} €) "
                                 f"-- auf {fmt(e - b)} € wurde Kapitalertragsteuer einbehalten")
        summe += b
        h.freistellung.append(f)
    if summe > pausch:
        h.befunde.append(f"Freistellungsaufträge zusammen {fmt(summe)} €, mehr als der Sparer-Pauschbetrag "
                         f"({fmt(pausch)} €): um {fmt(summe - pausch)} € senken")
    return summe, pausch, ertraege


# ------------------------------------------------------------------ the whole block
def _plan_und_konten(d: dict, basis, jahr: int) -> Haushalt:
    """The plan and the bookings of the statements, classified."""
    h = Haushalt(jahr, gruppen={str(k): str(v) for k, v in (d.get("gruppen") or {}).items()})
    stand = monat(d["stand"]) if d.get("stand") else (jahr, 12)
    h.stand = text_monat(stand)
    for quelle in ("vertraege", "schaetzungen", "ruecklagen"):
        for p in d.get(quelle) or []:
            z = _zeile(p, quelle, stand)
            h.zeilen.append(z)
            if quelle == "ruecklagen":
                _bauteile(p, z, h)
    for p in d.get("vermoegen") or []:
        h.vermoegen.append(_vermoegen(p, jahr, h))
    h.anwartschaften = [_anwartschaft(p) for p in d.get("anwartschaften") or []]
    if d.get("konten"):
        einlesen(d["konten"], basis, jahr, h)
        zuordnen(h, d.get("regeln") or [])
    return h


def konten_lesen(daten: dict, basis) -> Haushalt:
    """Only the plan and the classified bookings of a return, for taxde/regelmaessig.py."""
    return _plan_und_konten(daten["haushalt"], basis, int(daten["jahr"]))


def haushalt(daten: dict, regeln, basis=None, abschnitte=(), pfad=None) -> Haushalt:
    """The `haushalt:` block of a return as a Haushalt, or None. `basis`: the folder the statements are
    relative to (as the receipts); `abschnitte`: the return's sections, for `abgleich:`; `pfad`: the YAML file,
    for `vorjahr:`."""
    d = daten.get("haushalt")
    if not d:
        return None
    if not isinstance(d, dict):
        raise ValueError("haushalt: muss ein Block sein (vertraege:, schaetzungen:, vermoegen: ...)")
    unbekannt = set(d) - {"gruppen", "vertraege", "schaetzungen", "ruecklagen", "vermoegen", "anwartschaften", "kredite",
                          "freistellungsauftraege", "konten", "regeln", "abgleich", "stand", "vorjahr", "wertpapiere",
                          "risiken", "prognose"}
    if unbekannt:
        raise ValueError(f"haushalt: unbekannte Angabe {', '.join(sorted(unbekannt))}")
    jahr = int(daten["jahr"])
    h = _plan_und_konten(d, basis, jahr)
    if "risiken" in d or any((z.versicherung or {}).get("deckt") for z in h.zeilen):
        h.risiken = _risiken(d.get("risiken") or [], h)
    if d.get("wertpapiere"):
        wertpapiere(d["wertpapiere"], basis, jahr, h)
    if "prognose" in d:
        h.prognose = prognose_lesen(d["prognose"])
    for p in d.get("kredite") or []:
        h.kredite.append(_kredit(p, jahr, h))
    if d.get("vorjahr"):
        _vorjahr(d["vorjahr"], pfad, jahr, h)
    for z in h.zeilen:            # a loan's rate: its repayment builds wealth, only the interest is spending
        if z.kredit:
            k = next((k for k in h.kredite if k["bezeichnung"] == z.kredit), None)
            if k is None:
                raise ValueError(f"haushalt: {z.bezeichnung}: kredit {z.kredit!r} steht nicht unter kredite:")
            j = k["jahr"]
            if j["monate"] and z.aktiv:
                z.tilgung_monatlich = z.monatlich * j["tilgung"] / (j["zinsen"] + j["tilgung"])
    zusammen = daten.get("veranlagung") == "zusammen"
    fs = _freistellung(d.get("freistellungsauftraege") or [], regeln, zusammen, h)
    h.freistellung_summen = {"summe": fs[0], "pauschbetrag": fs[1], "ertraege": fs[2]}
    if fs[2] and not daten.get("kapitalertraege"):
        h.befunde.append(f"Kapitalerträge {fmt(fs[2])} € laut Freistellungsaufträgen, aber kein `kapitalertraege:` "
                         f"in der Erklärung (Anlage KAP nur nötig, wenn Steuer einbehalten wurde oder zu erstatten ist)")
    _abgleich(d.get("abgleich") or [], abschnitte, h)
    return h


def _vorjahr(name: str, pfad, jahr: int, h: Haushalt):
    """Wealth of the previous year's file that this year does not state again (by `bezeichnung`, accounts and loans
    included): taken over with its old date -- kept once, in the year it was valued, and reported as old here."""
    if pfad is None:
        raise ValueError("haushalt.vorjahr: braucht die Datei der Erklärung (rechne(pfad))")
    datei = Path(pfad).parent / name
    if not datei.is_file():
        h.befunde.append(f"Vorjahr {name} nicht gefunden")
        return
    import yaml
    with open(datei, encoding="utf-8") as f:
        vor = ((yaml.safe_load(f) or {}).get("haushalt") or {}).get("vermoegen") or []
    hier = {v["bezeichnung"] for v in h.vermoegen} | {k.get("bezeichnung") for k in h.kredite}
    for p in vor:
        bezahlt = p.get("typ") == "kredit" and not dec(p.get("betrag", 1))
        if p.get("bezeichnung") not in hier and "verkauf" not in p and not bezahlt:      # sold, paid off: gone with its year
            v = _vermoegen(p, jahr, h)
            v["notiz"] = f"aus {name}" + (f"; {v['notiz']}" if v["notiz"] else "")
            v["vorjahr"] = True
            h.vermoegen.append(v)


def _abgleich(liste: list, abschnitte, h: Haushalt):
    for a in liste:
        kat, titel = str(a.get("kategorie") or ""), str(a.get("abschnitt") or "")
        ab = next((x for x in abschnitte if x.titel == titel), None)
        if ab is None:
            raise ValueError(f"haushalt.abgleich: Abschnitt {titel!r} gibt es in der Erklärung nicht")
        ist = -sum((b.betrag for b in h.buchungen if b.kategorie == kat and not b.umbuchung), D("0"))
        erklaert = sum((b.exakt for b in ab.posten if b.zaehlt), D("0"))
        x = {"kategorie": kat, "abschnitt": titel, "kontoauszug": cent(ist), "erklaerung": cent(erklaert)}
        h.abgleich.append(x)
        if abs(ist - erklaert) >= grenzen.ABGLEICH_TOLERANZ:
            h.befunde.append(f"Abgleich {kat}: laut Kontoauszügen {fmt(ist)} €, in der Erklärung "
                             f"({titel}) {fmt(erklaert)} €")


# ------------------------------------------------------------------ sums
def summen(h: Haushalt) -> dict:
    """The plan per month (exact sums, then rounded): income, spending, wealth building, estimates, balance."""
    def s(f):
        return sum((z.monatlich for z in h.zeilen if z.aktiv and f(z)), D("0"))
    fest = [z for z in h.zeilen if z.quelle == "vertraege"]
    tilgung = sum((z.tilgung_monatlich for z in h.zeilen if z.aktiv), D("0"))
    out = {
        "einnahmen": cent(s(lambda z: z.quelle == "vertraege" and z.monatlich > 0)),
        # spending and wealth building: a saving plan builds wealth, of a loan's rate only the repayment does
        "ausgaben": cent(s(lambda z: z.quelle == "vertraege" and z.monatlich < 0 and not z.art) - tilgung),
        "vermoegensaufbau": cent(s(lambda z: z.quelle == "vertraege" and z.monatlich < 0 and z.art) + tilgung),
        "fest": cent(s(lambda z: z.quelle == "vertraege")),
        "schaetzungen": cent(s(lambda z: z.quelle != "vertraege")),
        "bilanz": cent(s(lambda z: True)),
        "vertraege": len([z for z in fest if z.aktiv]),
        "ruhend": len([z for z in h.zeilen if not z.aktiv]),
    }
    versichert = [z for z in fest if z.aktiv and z.versicherung]
    if versichert:      # the insurances in force: how many, and what they cost per month
        out["versicherungen"] = {"anzahl": len(versichert), "monatlich": cent(sum((z.monatlich for z in versichert), D("0")))}
    je = {}
    for z in h.zeilen:
        if z.aktiv:
            je[z.kategorie] = je.get(z.kategorie, D("0")) + z.monatlich
    out["je_kategorie"] = {k: cent(v) for k, v in sorted(je.items())}
    aktiva = sum((v["betrag"] for v in h.vermoegen if v["betrag"] > 0), D("0"))
    schulden = sum((v["betrag"] for v in h.vermoegen if v["betrag"] < 0), D("0")) \
        - sum((k["restschuld_aktuell"] for k in h.kredite), D("0"))
    out["vermoegen"] = {"aktiva": aktiva, "schulden": schulden, "netto": aktiva + schulden}
    if h.freistellung:
        out["freistellung"] = h.freistellung_summen["summe"]
    if h.konten:
        out["ist"] = ist_summen(h)
    if h.wertpapiere:
        out["wertpapiere"] = {k: v for k, v in h.wertpapiere["summen"].items()}
    return out


def ist_summen(h: Haushalt) -> dict:
    """The year from the statements: income, spending, wealth building (saving plans and the repayment of
    loans, which leave the account but stay in the wealth), money between own accounts, the unclassified --
    and the saving of the year: what came in less what was spent."""
    zugeordnet = [b for b in h.buchungen if b.kategorie and not b.umbuchung]
    einnahmen = sum((b.betrag for b in zugeordnet if b.betrag > 0), D("0"))
    sparen = sum((b.betrag for b in zugeordnet if b.betrag < 0 and b.art), D("0"))
    tilgung = sum((x["tilgung"] for k in h.kredite for x in k["ist"] if x["datum"][:4] == str(h.jahr)), D("0"))
    ausgaben = sum((b.betrag for b in zugeordnet if b.betrag < 0 and not b.art), D("0")) + tilgung
    offen = [b for b in h.buchungen if not b.kategorie and not b.umbuchung]
    konten = sum((k["saldo_ende"] - k["saldo_anfang"] for k in h.konten if "saldo_anfang" in k and "saldo_ende" in k), D("0"))
    return {"buchungen": len(h.buchungen), "einnahmen": einnahmen, "ausgaben": ausgaben,
            "vermoegensaufbau": sparen - tilgung, "umbuchungen": sum((b.betrag for b in h.buchungen if b.umbuchung), D("0")),
            "nicht_zugeordnet": sum((b.betrag for b in offen), D("0")), "anzahl_nicht_zugeordnet": len(offen),
            "ersparnis": einnahmen + ausgaben, "konten_veraenderung": konten,
            "bis": max((b.datum for b in h.buchungen), default=date(h.jahr, 1, 1)).isoformat()}


def anzeige(h: Haushalt) -> dict:
    """Everything the viewer shows of the household."""
    je_monat = {}
    for b in h.buchungen:
        if b.umbuchung:
            continue
        k = b.kategorie or "(nicht zugeordnet)"
        m = je_monat.setdefault(f"{b.datum.month:02d}", {})
        m[k] = m.get(k, D("0")) + b.betrag
    return {
        "stand": h.stand,
        "summen": summen(h),
        "gruppen": h.gruppen,
        "zeilen": [{"quelle": z.quelle, "bezeichnung": z.bezeichnung, "kategorie": z.kategorie, "gruppe": h.gruppe(z.kategorie),
                    "betrag": z.betrag, "zyklus": z.zyklus, "monatlich": cent(z.monatlich), "art": z.art, "aktiv": z.aktiv,
                    "tilgung_monatlich": cent(z.tilgung_monatlich),
                    "monatlich_exakt": z.monatlich.quantize(D("0.000001")),   # for sums in the viewer: rounded only at the end
                    "zahlungsweg": z.zahlungsweg, "notiz": z.notiz, "grundlage": z.grundlage, "von": z.von, "bis": z.bis,
                    **({"kredit": z.kredit} if z.kredit else {}),
                    **({"versicherung": z.versicherung} if z.versicherung else {}),
                    **({"belege": list(z.belege)} if z.belege else {}),
                    "ist": {"anzahl": len(z.ist), "summe": sum((b.betrag for b in z.ist), D("0")),
                            "letzte": z.ist[-1].betrag if z.ist else None,
                            "letztes_datum": z.ist[-1].datum.isoformat() if z.ist else ""} if z.erkennen else None}
                   for z in h.zeilen],
        "bauteile": h.bauteile,
        "vermoegen": h.vermoegen,
        **({"anwartschaften": h.anwartschaften} if h.anwartschaften else {}),
        **({"risiken": h.risiken} if h.risiken else {}),
        **({"prognose": h.prognose} if h.prognose else {}),
        "kredite": h.kredite,
        "freistellung": h.freistellung,
        "konten": h.konten,
        "je_monat": {m: dict(sorted(v.items())) for m, v in sorted(je_monat.items())},
        "nicht_zugeordnet": [b.als_dict() for b in h.buchungen if not b.kategorie and not b.umbuchung],
        "buchungen": [{**b.als_dict(), "gruppe": h.gruppe(b.kategorie) if b.kategorie else ""} for b in h.buchungen],
        "umbuchungen": sum((b.betrag for b in h.buchungen if b.umbuchung), D("0")),
        "abgleich": h.abgleich,
        "wertpapiere": h.wertpapiere,
        "befunde": list(h.befunde),
    }
