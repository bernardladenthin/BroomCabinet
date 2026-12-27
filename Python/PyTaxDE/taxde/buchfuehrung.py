# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The households of all years as one set of double-entry books, the source of both exports.

Made from the same data as the viewer (taxde/gesamt.py, the `haushalt` of every year), so the JSON, the Beancount
file (taxde/export_beancount.py) and the XBRL report (taxde/export_xbrl.py) cannot show different figures.

WHAT IS BOOKED
    the statements     every booking: the account against income or spending by group and category, a loan's rate
                       against the loan (repayment) and its interest
    securities         a booking that pays a contract note: against the depot itself
    a valuation        an asset stated once a year (a house, a car, a pension contract, a depot with its notes): the
                       change the bookings do not explain is a change in value, `Einnahmen:Wertänderung`
    another currency   an account whose statements check in its own currency: what its balance in euro changed by
                       without a booking (`kursaenderung`), `Einnahmen:Wertänderung:Wechselkurs`
    everything else    what the data do not explain goes to `Eigenkapital:Offen`, marked `!`:
        Umbuchungen    money moved between own accounts -- both sides read, they cancel out; a rest means that
                       the other account's statements are missing
        Sparen         saving plans and other bookings with `art:`: the account they went to is not named --
                       against it what an asset cost (`kauf:`, `zahlungen:`) and brought (`verkauf:`)
        Bestand        accounts without statements whose balance changed, and what appears or ends between two years
        Kredite        a loan's balance that its bookings do not give, and its payouts (`auszahlungen:`)
        NichtZugeordnet  bookings no contract and no rule recognises
        OhneTyp        what an account without `typ:` holds: taxde/haushalt.py does not count it as wealth
A last year that only carries on the one before it (its file prepared, no statement and no new value yet) is left out.

So a transfer to an account without statements (Umbuchungen) and that account's higher balance (Bestand) cancel out
in `Offen`; what is left there in a year is the change in wealth nobody can explain yet.

WHAT IS ASSERTED: every statement's new balance, the balance on 1 January and every stated value -- checked again by
whoever reads the books (bean-check). So a missing statement is an error of the books and not `Offen`. The wealth at
the end of each year must be the one taxde/haushalt.py sums up, plus what was bought after the last depot statement.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal as D

NULL = D("0")
# the five roots of the books
AKTIVA, SCHULDEN, KAPITAL, EINNAHMEN, AUSGABEN = "Vermögen", "Schulden", "Eigenkapital", "Einnahmen", "Ausgaben"
ANFANG = (KAPITAL, "Anfangsbestand")
OFFEN = (KAPITAL, "Offen")
OHNE_TYP = OFFEN + ("OhneTyp",)                   # the accounts whose statements are read, but without a `typ:`
LIQUIDE = (AKTIVA, "Konto")                       # the accounts and the cash
WERT = (EINNAHMEN, "Wertänderung")
KURS = WERT + ("Wechselkurs",)
ZINSEN = (AUSGABEN, "Zinsen")
# valued, not moved: between two dates their value changes by itself (a depot too, if its contract notes are read).
# Every other kind changes only by money moved to it
BEWERTET = {"immobilie", "fahrzeug", "altersvorsorge"}


@dataclass
class Satz:
    """One entry: its lines sum up to zero."""
    datum: date
    text: str
    zeilen: list                                 # (account, amount)
    zweck: str = ""
    offen: bool = False                          # made up to reach a stated balance, not read from a booking
    angaben: dict = field(default_factory=dict)  # where it comes from


@dataclass
class Saldo:
    """A balance that is known: what the account holds at the BEGINNING of `datum`."""
    datum: date
    konto: tuple
    betrag: D
    quelle: str


@dataclass
class Angabe:
    """What is known beside the bookings: a stated value ("wert"), a loan's terms ("kredit"), a pension ("anwartschaft")."""
    datum: date
    art: str
    name: str
    werte: dict


@dataclass
class Buecher:
    saetze: list = field(default_factory=list)
    salden: list = field(default_factory=list)
    angaben: list = field(default_factory=list)
    namen: dict = field(default_factory=dict)    # account -> its name in the YAML file
    jahre: dict = field(default_factory=dict)    # year -> (last day with data, the wealth it has to come to)
    zeitfolge: list = field(default_factory=list)    # bookings whose day cannot be right

    def stand(self, bis: date) -> dict:
        """Every account's balance at the end of `bis`."""
        out = {}
        for s in self.saetze:
            if s.datum <= bis:
                for k, b in s.zeilen:
                    out[k] = out.get(k, NULL) + b
        return out

    def bewegung(self, jahr: int) -> dict:
        """What every account moved by in a year."""
        out = {}
        for s in self.saetze:
            if s.datum.year == jahr:
                for k, b in s.zeilen:
                    out[k] = out.get(k, NULL) + b
        return out


def summe(salden: dict, *wurzel) -> D:
    return sum((b for k, b in salden.items() if k[:len(wurzel)] == wurzel), NULL)


def teile(salden: dict, wurzel: tuple) -> dict:
    """The accounts below a root summed up by their next part."""
    out = {}
    for k, v in sorted(salden.items()):
        if k[:len(wurzel)] == wurzel:
            out[k[len(wurzel)]] = out.get(k[len(wurzel)], NULL) + v
    return {k: v for k, v in out.items() if v}


def konto_teil(name: str) -> str:
    """A name as one part of an account: letters, digits and dashes, beginning with a capital or a digit."""
    t = re.sub(r"[^\w]+|_", "-", str(name)).strip("-") or "Ohne-Namen"
    return t[0].upper() + t[1:]


def _tag(s) -> date:
    return date.fromisoformat(str(s)[:10])


class _Bau:
    """Builds the books year by year. An account of the books belongs to a key: the name of an asset or account, or
    ("kredit", name) -- a loan may be called like the car it paid for."""
    def __init__(self, guthaben=()):
        self.b = Buecher()
        self.guthaben = set(guthaben)            # what is worth something in any year: no debt, even if it begins below zero
        self.zeilen = {}                         # account -> [(date, amount)]
        self.posten = {}                         # key -> account
        self.vergeben = {}                       # account -> the key it belongs to
        self.mit_auszug = set()                  # accounts with a known balance at the end of the year before
        self.eigen = {}                          # accounts in another currency: their balance in it at the end of the year before
        self.letztes = None                      # the year before

    # ---- writing
    def satz(self, datum, text, *zeilen, **weitere):
        zeilen = [(k, b) for k, b in zeilen if b]
        if not zeilen:
            return
        self.b.saetze.append(Satz(datum, text, zeilen, **weitere))
        for k, b in zeilen:
            self.zeilen.setdefault(k, []).append((datum, b))

    def am(self, konto, tag: date) -> D:
        """The balance at the end of a day; bookings of later days do not count, whenever they were entered."""
        return sum((b for d, b in self.zeilen.get(konto, ()) if d <= tag), NULL)

    def saldo(self, datum, konto, betrag, quelle):
        self.b.salden.append(Saldo(datum, konto, betrag, quelle))

    def konto(self, wurzel: tuple, schluessel) -> tuple:
        """A new account for a key; two names that read the same get a number."""
        name = str(schluessel[1] if isinstance(schluessel, tuple) else schluessel)
        k, n = wurzel + (konto_teil(name),), 1
        while self.vergeben.get(k, schluessel) != schluessel:
            n += 1
            k = wurzel + (f"{konto_teil(name)}-{n}",)
        self.vergeben[k] = schluessel
        self.b.namen[k] = name
        self.posten[schluessel] = k
        return k

    def auf(self, datum, konto, ziel, gegen, text, offen, **angaben):
        """Brings an account to a stated balance."""
        fehlt = ziel - self.am(konto, datum)
        self.satz(datum, text, (konto, fehlt), (gegen, -fehlt), offen=offen, angaben=angaben)

    # ---- one year
    def jahr(self, jahr: int, h: dict):
        self.neujahr, self.silvester, self.erstes = date(jahr, 1, 1), date(jahr, 12, 31), self.letztes is None
        # the first year opens the evening before, later ones have to say where something comes from
        self.eroeffnung = self.neujahr - timedelta(days=1) if self.erstes else self.neujahr
        self.gegen_neu = ANFANG if self.erstes else OFFEN + ("Bestand",)
        if self.letztes != jahr - 1:
            self.mit_auszug = set()
        konten = {k["bezeichnung"]: k for k in h.get("konten") or []}
        werte = _werte(h, konten)
        kredite = _benannt(h.get("kredite") or [])
        papiere = h.get("wertpapiere") or {}
        depot = next((n for n, v in werte.items() if v["typ"] == "depot" and v["bezeichnung"] == papiere.get("bezeichnung")), None)
        noten = [(g["buchung"], g["endbetrag"]) for g in papiere.get("geschaefte") or [] if depot and g.get("buchung")]
        buchungen = h.get("buchungen") or []

        da = {*konten, *werte, *(("kredit", n) for n in kredite)}
        for schluessel in [s for s in self.posten if s not in da]:
            ko = self.posten.pop(schluessel)
            self.auf(self.neujahr, ko, NULL, OFFEN + ("Bestand",), f"{self.b.namen[ko]}: {jahr} nicht mehr aufgeführt", True)
        for name, k in konten.items():
            self._konto(name, k, werte.get(name), buchungen)
        for name, k in kredite.items():
            if ("kredit", name) not in self.posten:
                self.auf(self.eroeffnung, self.konto((SCHULDEN, "Kredite"), ("kredit", name)), -_kredit_anfang(k, jahr),
                         self.gegen_neu, f"{name}: Restschuld zum Jahresanfang", not self.erstes)
        for name, v in werte.items():
            if name not in self.posten and (self.erstes or name == depot) and not self._im_jahr(v, "kauf"):
                gekauft = _gebucht(noten, buchungen, self._tag_im_jahr(v["stand"])) if name == depot else NULL
                self._eroeffnen(name, v, NULL if name == depot and _alles_gekauft(papiere) else v["betrag"] - gekauft
                                - sum((b for _, b in self._teile_im_jahr(v, "zahlungen")), NULL))

        tage = [self._buchungen(buchungen, h, kredite, depot, noten)]
        for name, k in konten.items():
            self._auszuege(name, k, jahr)
        tage += [self._kredit(name, k, jahr) for name, k in kredite.items()]
        tage += [self._wert(name, v, name == depot) for name, v in werte.items()]

        for name, v in werte.items():
            self._angabe("wert", name, v["stand"], betrag=v["betrag"], typ=v["typ"], stand=_tag(v["stand"]), notiz=v.get("notiz"))
        for name, k in kredite.items():
            self._angabe("kredit", name, k["stand_aktuell"], restschuld=k["restschuld_aktuell"], stand=_tag(k["stand_aktuell"]),
                         rate=k.get("rate"), zinssatz=k.get("zinssatz"), ende=k.get("ende_rechnung"))
        for a in h.get("anwartschaften") or []:
            self._angabe("anwartschaft", a["bezeichnung"], a["stand"], erreicht=a["erreicht"], hochgerechnet=a["hochgerechnet"],
                         ab=a["ab"], stand=_tag(a["stand"]))

        self.mit_auszug = {n for n, k in konten.items() if "saldo_ende" in k}
        self.eigen = {n: k["eigen"][1] for n, k in konten.items() if "kursaenderung" in k}
        self.letztes = jahr
        netto = h["summen"]["vermoegen"]["netto"]
        if depot:      # bought or sold after the last depot statement: the household still shows the value stated there
            netto += self.am(self.posten[depot], self.silvester) - werte[depot]["betrag"]
        self.b.jahre[jahr] = (max((t for t in tage if t), default=self.silvester), netto)

    def _angabe(self, art: str, name: str, tag, /, **werte):
        self.b.angaben.append(Angabe(self._tag_im_jahr(tag), art, name, {k: v for k, v in werte.items() if v not in (None, "")}))

    def _im_jahr(self, v: dict, was: str):
        """The purchase or sale of an asset if it falls into this year."""
        x = v.get(was)
        return x if x and _tag(x["datum"]).year == self.neujahr.year else None

    def _teile_im_jahr(self, x: dict, was: str) -> list:
        """The parts of this year: payments into an asset, payouts of a loan."""
        return [(_tag(t["datum"]), t["betrag"]) for t in x.get(was) or [] if _tag(t["datum"]).year == self.neujahr.year]

    def _tag_im_jahr(self, stand) -> date:
        return min(max(_tag(stand), self.neujahr), self.silvester)

    def _konto(self, name: str, k: dict, v, buchungen: list):
        """An account with statements. Wealth only as taxde/haushalt.py counts it: with a `typ:` and a known balance,
        or with its value stated by hand (`v`)."""
        zaehlt = (v or k)["typ"] if v or (k.get("typ") and "saldo_ende" in k) else ""
        wurzel = (AKTIVA, konto_teil(zaehlt)) if zaehlt else OHNE_TYP
        alt = self.posten.get(name)
        if alt is None or (alt[:len(OHNE_TYP)] == OHNE_TYP) == bool(zaehlt):
            ko, stand = self.konto(wurzel, name), NULL if alt is None else self.am(alt, self.neujahr)
            if alt is not None:
                self.satz(self.neujahr, f"{name}: zählt {'ab' if zaehlt else 'ohne Kontoauszug oder typ: nicht mehr,'} "
                          f"{self.neujahr.year}{' zum Vermögen' if zaehlt else ''}", (ko, stand), (alt, -stand), offen=True)
        ko = self.posten[name]
        if "saldo_anfang" in k:
            if alt == ko and name in self.mit_auszug and "kursaenderung" in k and self.eigen.get(name) == k["eigen"][0]:
                # nothing is missing, its own currency says: only the rate is another one
                self.auf(self.neujahr, ko, k["saldo_anfang"], KURS, f"{name}: Wechselkurs zum Jahresanfang", False)
            elif alt == ko and name in self.mit_auszug:
                self.saldo(self.neujahr, ko, k["saldo_anfang"], "Bestand am 1. Januar")
            else:
                self.auf(self.eroeffnung, ko, k["saldo_anfang"], self.gegen_neu, f"{name}: Bestand zum Jahresanfang", not self.erstes)
        elif v and alt is None:                  # no balances in the statements: the stated one less what was booked until then
            tag = self._tag_im_jahr(v["stand"])
            self.auf(self.eroeffnung, ko, v["betrag"] - sum((b["betrag"] for b in buchungen if b["konto"] == name
                                                            and _tag(b["datum"]) <= tag), NULL),
                     self.gegen_neu, f"{name}: Bestand zum Jahresanfang", not self.erstes)

    def _wurzel(self, name: str, v: dict) -> tuple:
        return (SCHULDEN, "Sonstige") if v["betrag"] < 0 and name not in self.guthaben else (AKTIVA, konto_teil(v["typ"]))

    def _eroeffnen(self, name: str, v: dict, betrag: D):
        ko = self.konto(self._wurzel(name, v), name)
        if self.erstes:
            betrag = v.get("anfang", betrag)
        self.auf(self.eroeffnung, ko, betrag, self.gegen_neu, f"{name}: {'Anfangsbestand' if self.erstes else 'neu aufgenommen'}",
                 not self.erstes)

    def _buchungen(self, buchungen: list, h: dict, kredite: dict, depot, noten: list):
        """Books every booking; the day of the last one."""
        vertraege = {}                           # contract -> its loans: two contracts may have one name
        for z in h.get("zeilen") or []:
            if z.get("kredit"):
                vertraege.setdefault(z["bezeichnung"], []).append(z["kredit"])
        raten = {n: [(x["datum"], x["zinsen"], x["tilgung"]) for x in k["ist"]] for n, k in kredite.items()}
        noten, letzter = list(noten), None
        for b in buchungen:
            d, betrag = _tag(b["datum"]), b["betrag"]
            letzter = max(letzter or d, d)
            eigene = vertraege.get(b["vertrag"], [])
            kredit, rate = next(((n, x) for n in eigene for x in raten.get(n, []) if x[0] == b["datum"] and x[1] + x[2] == -betrag),
                                (None, None))
            note = _note(b)
            if note in noten:
                noten.remove(note)
                gegen = [(self.posten[depot], -betrag)]
            elif b["umbuchung"]:
                gegen = [(OFFEN + ("Umbuchungen",), -betrag)]
            elif rate:
                raten[kredit].remove(rate)
                gegen = [(self.posten["kredit", kredit], rate[2]), (ZINSEN + (konto_teil(kredit),), rate[1])]
            elif eigene:
                gegen = [(OFFEN + ("Kredite",), -betrag)]
            elif b.get("art"):
                gegen = [(OFFEN + ("Sparen",), -betrag)]
            elif not b["kategorie"]:
                gegen = [(OFFEN + ("NichtZugeordnet",), -betrag)]
            else:
                gegen = [(_kategorie(EINNAHMEN if betrag > 0 else AUSGABEN, b), -betrag)]
            self.satz(d, b["text"], (self.posten[b["konto"]], betrag), *gegen, zweck=b["zweck"],
                      angaben={k: b[k] for k in ("datei", "vertrag", "regel", "art") if b.get(k)})
        return letzter

    def _auszuege(self, name: str, k: dict, jahr: int):
        """Every statement's new balance, where no later booking falls on its last day."""
        auszuege = k.get("auszuege") or []
        if "kursaenderung" in k:                 # in euro only the end of the year is known; the amount is the one read, not
            if k["bis"]:                         # what is missing here, so that a lost booking still shows
                tag = _tag(k["bis"])
                self.satz(tag, f"{name}: Änderung des Wechselkurses", (self.posten[name], k["kursaenderung"]), (KURS, -k["kursaenderung"]))
                self.saldo(tag + timedelta(days=1), self.posten[name], k["saldo_ende"], "Kontoauszug in Euro")
            return
        for a, danach in zip(auszuege, auszuege[1:] + [None]):
            if a.get("neuer_saldo") is None or not a.get("bis") or _tag(a["bis"]).year != jahr:
                continue
            if danach is None or not danach.get("von") or danach["von"] > a["bis"]:
                self.saldo(_tag(a["bis"]) + timedelta(days=1), self.posten[name], a["neuer_saldo"], a["datei"])

    def _kredit(self, name: str, k: dict, jahr: int) -> date:
        ko, tag = self.posten["kredit", name], self._tag_im_jahr(k["stand_aktuell"])
        for am, betrag in self._teile_im_jahr(k, "auszahlungen"):
            self.satz(am, f"{name}: Auszahlung", (ko, -betrag), (OFFEN + ("Kredite",), betrag), offen=True)
        for s in k.get("sondertilgungen") or []:
            if _tag(s["datum"]).year == jahr and _tag(s["datum"]) <= tag:
                self.satz(_tag(s["datum"]), f"{name}: Sondertilgung", (ko, s["betrag"]), (OFFEN + ("Kredite",), -s["betrag"]), offen=True)
        self.auf(tag, ko, -k["restschuld_aktuell"], OFFEN + ("Kredite",), f"{name}: Restschuld laut Angabe", True)
        self.saldo(tag + timedelta(days=1), ko, -k["restschuld_aktuell"], "Restschuld laut Angabe")
        return tag

    def _wert(self, name: str, v: dict, mit_noten: bool) -> date:
        typ, betrag, tag = v["typ"], v["betrag"], self._tag_im_jahr(v["stand"])
        neu = name not in self.posten            # appears in a later year: on the day it is stated
        if neu:
            self.konto(self._wurzel(name, v), name)
            kauf = self._im_jahr(v, "kauf")
            if kauf:                             # at its price, against the bookings that paid for it (art: sparen)
                self.satz(_tag(kauf["datum"]), f"{name}: gekauft", (self.posten[name], kauf["betrag"]),
                          (OFFEN + ("Sparen",), -kauf["betrag"]))
        ko = self.posten[name]
        for am, teil in self._teile_im_jahr(v, "zahlungen"):
            self.satz(am, f"{name}: Zahlung", (ko, teil), (OFFEN + ("Sparen",), -teil), offen=True)
        if neu and not kauf:
            self.auf(tag, ko, betrag, self.gegen_neu, f"{name}: neu aufgenommen", True)
        bewertet = mit_noten or typ in BEWERTET
        gegen, verkauf = WERT + (konto_teil(typ),) if bewertet else OFFEN + ("Bestand",), self._im_jahr(v, "verkauf")
        if verkauf:                              # first worth what it brought, then gone
            am, besser = _tag(verkauf["datum"]), gegen
            if "geschaetzt" in verkauf:          # the loss up to that day, and on its own what the price differs from it
                self.auf(am, ko, verkauf["geschaetzt"], gegen, f"{name}: geschätzter Wert beim Verkauf", not bewertet)
                besser = WERT + ("Verkauf-gegen-Schätzung",) if bewertet else gegen
            self.auf(am, ko, verkauf["betrag"], besser, f"{name}: Wert beim Verkauf", not bewertet)
            self.satz(am, f"{name}: verkauft", (ko, -verkauf["betrag"]), (OFFEN + ("Sparen",), verkauf["betrag"]))
        self.auf(tag, ko, betrag, gegen,
                 f"{name}: {'Wert' if bewertet else 'Stand'} laut Angabe", not bewertet,
                 **({"notiz": v["notiz"]} if v.get("notiz") else {}))
        self.saldo(tag + timedelta(days=1), ko, betrag, "Stand laut Angabe")
        return self.neujahr if v.get("vorjahr") else tag


# ------------------------------------------------------------------ reading one year's household
def _benannt(liste: list) -> dict:
    """By name; a name used twice gets a number."""
    out = {}
    for x in liste:
        n, name = 1, x["bezeichnung"]
        while name in out:
            n += 1
            name = f"{x['bezeichnung']} ({n})"
        out[name] = x
    return out


def _werte(h: dict, konten: dict) -> dict:
    """What is stated with a value and a date, by name; the balances taken from the statements are left out."""
    aus_auszug = [(n, k["typ"], k["saldo_ende"]) for n, k in konten.items() if k.get("typ") and "saldo_ende" in k]
    werte = []
    for v in h.get("vermoegen") or []:
        x = (v["bezeichnung"], v["typ"], v["betrag"])
        if x in aus_auszug:
            aus_auszug.remove(x)
        else:
            werte.append(v)
    out = _benannt(werte)
    # an account counted by its statements keeps its name, what else is called so gets another
    for n, k in konten.items():
        if n in out and k.get("typ") and "saldo_ende" in k:
            out = {(f"{n} ({v['typ']})" if m == n else m): v for m, v in out.items()}
    return out


def _note(b: dict) -> tuple:
    return f"{b['datum']} {b['konto']}", b["betrag"]


def _gebucht(noten: list, buchungen: list, bis: date) -> D:
    """What went into the depot (came out: negative) by the bookings of its contract notes."""
    rest, out = list(noten), NULL
    for b in buchungen:
        if _note(b) in rest:
            rest.remove(_note(b))
            out -= b["betrag"] if _tag(b["datum"]) <= bis else NULL
    return out


def _alles_gekauft(papiere: dict) -> bool:
    """Whether the year's notes alone explain every unit held at its end -- nothing was in the depot before."""
    stueck = {}
    for g in papiere.get("geschaefte") or []:
        if g["art"] == "storno":
            return False
        if g["art"] in ("kauf", "verkauf"):
            stueck[g["isin"]] = stueck.get(g["isin"], NULL) + (g["stueck"] if g["art"] == "kauf" else -g["stueck"])
    bestand = {x["isin"]: x["stueck"] for x in papiere.get("bestand") or [] if x["stueck"]}
    return bool(papiere.get("vollstaendig")) and {i: s for i, s in stueck.items() if s} == bestand


def _kredit_anfang(k: dict, jahr: int) -> D:
    """The balance on 1 January: the stated one plus what was repaid in the year before its date, less what was paid out."""
    st = str(k["stand"])[:10]
    return k["restschuld"] + sum((x["tilgung"] for x in k["ist"] if x["datum"][:4] == str(jahr) and x["datum"] < st), NULL) \
        + sum((s["betrag"] for s in k.get("sondertilgungen") or [] if s["datum"][:4] == str(jahr) and s["datum"] < st), NULL) \
        - sum((x["betrag"] for x in k.get("auszahlungen") or [] if x["datum"][:4] == str(jahr)), NULL)


def _kategorie(wurzel: str, b: dict) -> tuple:
    """Root, group, category -- each once: income of a group "einnahmen" is not Einnahmen:Einnahmen:Gehalt."""
    kategorie = konto_teil(b["kategorie"])
    teile = [t for t in dict.fromkeys((konto_teil(b.get("gruppe") or kategorie), kategorie)) if t != wurzel] or [kategorie]
    if (wurzel, teile[0]) == WERT:               # somebody's own category must not count as a change in value
        teile[0] += "-gebucht"
    return (wurzel, *teile)


class NichtMoeglich(ValueError):
    """A folder these books do not cover."""


def _nur_vorbereitet(jahr: int, h: dict) -> bool:
    """A year that so far only carries on the one before: no account, no booking, no value of its own year."""
    werte = h.get("vermoegen") or []
    return bool(werte) and not h.get("konten") and not h.get("buchungen") and all(int(str(v["stand"])[:4]) < jahr for v in werte)


def zeitfolge(h: dict) -> list:
    """Bookings whose day cannot be right, by what the statements say themselves: a file whose balances prove the order of
    its bookings never goes back in time, and no booking is later than its statement or from before the one in front."""
    out, je = [], {}
    for b in h.get("buchungen") or []:
        if b.get("nr"):
            je.setdefault((b["konto"], b["datei"]), []).append(b)
    for (konto, datei), liste in je.items():
        liste.sort(key=lambda b: b["nr"])
        for a, b in zip(liste, liste[1:]):
            if b["datum"] < a["datum"]:
                out.append(f"{konto}, {datei}: nach dem {_deutsch(a['datum'])} ({a['text'][:30]}) steht der {_deutsch(b['datum'])} ({b['text'][:30]})")
                break
    for k in h.get("konten") or []:
        davor = ""
        for a in k.get("auszuege") or []:
            if stand := a.get("stand"):
                for b in je.get((k["bezeichnung"], a["datei"]), []):
                    if b["datum"] > stand or davor and b["datum"] <= davor:
                        out.append(f"{k['bezeichnung']}, {a['datei']}: {b['text'][:30]} vom {_deutsch(b['datum'])} gehört nicht in den Auszug vom {_deutsch(stand)}")
                davor = stand
    return out


def _deutsch(iso: str) -> str:
    return f"{iso[8:]}.{iso[5:7]}.{iso[:4]}"


def buecher(daten: dict) -> Buecher:
    """The books of a folder's Steuererklärungen.json (as gesamt.bauen gives it); without a household, None."""
    je_jahr = {}
    for quelle, block in daten["erklaerungen"].items():
        a = block.get("anzeige") or {}
        if not a.get("haushalt"):
            continue
        jahr = int(a["jahr"])
        if jahr in je_jahr:
            raise NichtMoeglich(f"zwei Haushalte für {jahr} (auch in {quelle}): die Buchführung kennt je Jahr einen")
        je_jahr[jahr] = a["haushalt"]
    while len(je_jahr) > 1 and _nur_vorbereitet(letztes := max(je_jahr), je_jahr[letztes]):
        del je_jahr[letztes]                                 # its file is ready, its books have not begun
    if not je_jahr:
        return None
    bau = _Bau(n for h in je_jahr.values() for n, v in _werte(h, {k["bezeichnung"]: k for k in h.get("konten") or []}).items()
               if v["betrag"] > 0)
    for jahr in sorted(je_jahr):
        bau.jahr(jahr, je_jahr[jahr])
        bau.b.zeitfolge += zeitfolge(je_jahr[jahr])
    if not bau.b.saetze:                                     # a plan alone (contracts, estimates) moves nothing
        return None
    bau.b.saetze.sort(key=lambda s: s.datum)                 # stable: what was booked first stays first
    bau.b.salden.sort(key=lambda s: (s.datum, s.konto))
    return bau.b


def haben_und_soll(b: Buecher, bis) -> tuple:
    """What is owned and what is owed on a day, each {(kind, name): amount}, by its sign and not by its account: an overdrawn
    one is a debt. "Giro (Dezember, vorläufig)" beside "Giro" is the same account."""
    stand = {k: v for k, v in b.stand(bis).items() if v and k[0] in (AKTIVA, SCHULDEN)}
    konten = [b.namen.get(k, k[-1]) for k in stand if k[:2] == LIQUIDE]
    je = {}
    for k, v in stand.items():
        n = b.namen.get(k, k[-1])
        art = k[1] if k[0] == AKTIVA or k[1] == "Kredite" else "Sonstige"
        if k[:2] == LIQUIDE:
            n = next((x for x in konten if x != n and n.startswith(f"{x} (")), n)
        je[k[0], art, n] = je.get((k[0], art, n), NULL) + v
    haben, soll = {}, {}
    for (_, art, n), v in je.items():
        if v:
            z = haben if v > 0 else soll
            z[art, n] = z.get((art, n), NULL) + abs(v)
    return haben, soll


def uebersicht(b: Buecher) -> list:
    """Per year what explains the change in wealth: saving, change in value, and what is open -- with its parts."""
    st = b.stand(date(min(b.jahre) - 1, 12, 31))
    out, vorher = [], summe(st, AKTIVA) + summe(st, SCHULDEN)
    for jahr, (bis, netto) in sorted(b.jahre.items()):
        st, bew = b.stand(date(jahr, 12, 31)), b.bewegung(jahr)
        rein = summe(st, AKTIVA) + summe(st, SCHULDEN)
        wert = -summe(bew, *WERT)
        out.append({"jahr": jahr, "bis": bis, "reinvermoegen": rein, "laut_haushalt": netto, "veraenderung": rein - vorher,
                    "einnahmen": -summe(bew, EINNAHMEN) - wert, "ausgaben": summe(bew, AUSGABEN), "wertaenderung": wert,
                    "offen": -summe(bew, *OFFEN),
                    "offen_teile": {k: -v for k, v in teile(bew, OFFEN).items()}})
        vorher = rein
    return out


def befunde(b: Buecher) -> list:
    """Where the books contradict the data they were made from: a known balance not reached, another wealth, an impossible day."""
    out, stand, i = list(b.zeitfolge), {}, 0
    saetze = sorted(b.saetze, key=lambda s: s.datum)
    for s in sorted(b.salden, key=lambda s: s.datum):        # once through the books: a balance holds before its day's bookings
        while i < len(saetze) and saetze[i].datum < s.datum:
            for k, x in saetze[i].zeilen:
                stand[k] = stand.get(k, NULL) + x
            i += 1
        ist = stand.get(s.konto, NULL)
        if ist != s.betrag:
            out.append(f"{b.namen.get(s.konto, ':'.join(s.konto))}: am {s.datum:%d.%m.%Y} gebucht {ist:.2f} €, {s.quelle}: {s.betrag:.2f} €")
    for u in uebersicht(b):
        if u["reinvermoegen"] != u["laut_haushalt"]:
            out.append(f"{u['jahr']}: Reinvermögen {u['reinvermoegen']:.2f} €, laut Haushalt {u['laut_haushalt']:.2f} €")
    return out
