# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The household's annual report: a template filled with the figures of the two exports, laid out like a company's report.

    Export/Haushalt.beancount    every booking, the loans, the stated values   }  read back, and they have to agree
    Export/Haushalt.xbrl         where each year ends and its totals           }
    the template                 the words, with conditions, and which table or chart stands where
    -> Geschäftsbericht 2026.html: one file without any outside part, made to be printed (A4) as well; its figures are
       Inline XBRL (taxde/inline_xbrl.py), so that programs can read and check the very page people read

THE TEMPLATE is `Geschäftsbericht Vorlage.html` beside Steuererklärungen.json, else the one that comes along
(taxde/geschaeftsbericht.vorlage.html). It is the same for every year: what is true in one year only stands under a
condition. Its language is Jinja (https://jinja.palletsprojects.com), the only thing needed beyond the standard library:

    {{ ausgaben("Cloud")|euro }}                                            a figure
    {% if ausgaben("Cloud") > 1000 %} ... {% else %} ... {% endif %}        a condition
    {% for k in kredite if k.ende_jahr == jahr %} ... {% endfor %}          a list
    {{ bilanz() }}                                                          a table or a chart
    <h2>...</h2>                                                            a chapter; the contents are made from them

`Bericht` below is what a template can use. A name nobody ever booked under is an error and not 0: a slip of the pen must
not print a wrong sentence. What was booked in another year only is 0, and so is a line of the balance sheet no year has.
So one template does for every year, with a rent or with a house. The first year in the books has none before it
(`erstes_jahr`): its tables and key figures stand alone.

THE LAYOUT of the balance sheet follows the HGB where a household has something to put there (assets by how long they
stay, net wealth and debts on the other side). THE VALUATION does not: a house or a pension contract is shown at what it
is estimated to be worth, where a merchant would keep to what it cost.
"""
import difflib
import math
import re
from datetime import date
from decimal import Decimal as D
from html import escape
from pathlib import Path
from types import SimpleNamespace

from . import export_beancount, export_xbrl, inline_xbrl
from .buchfuehrung import AKTIVA, AUSGABEN, EINNAHMEN, LIQUIDE, NULL, OFFEN, SCHULDEN, WERT, ZINSEN, Buecher, haben_und_soll, konto_teil, summe, uebersicht
from .export import ORDNER
from .inline_xbrl import eur, geld

VORLAGE = "Geschäftsbericht Vorlage.html"
VORLAGE_MITGELIEFERT = Path(__file__).with_name("geschaeftsbericht.vorlage.html")
SCHEMA = f"{ORDNER}/{export_xbrl.NAME}.xsd"                 # what the items mean, seen from the report
# kind of asset -> (section, line, how it is valued)
ARTEN = {
    "Immobilie": ("Sachanlagen", "Immobilien", "geschätzter Marktwert, ohne eine Schätzung der Kaufpreis"),
    "Fahrzeug": ("Sachanlagen", "Fahrzeuge", "geschätzter Wert; mit einer Wertkurve aus Alter und Kaufpreis gerechnet"),
    "Altersvorsorge": ("Finanzanlagen", "Altersvorsorge", "Guthaben laut letzter Mitteilung des Anbieters"),
    "Bausparen": ("Finanzanlagen", "Bausparverträge", "Guthaben laut Auszug, seither um die Sparraten erhöht"),
    "Genossenschaft": ("Finanzanlagen", "Genossenschaftsanteile", "Nennwert der Anteile"),
    "Depot": ("Finanzanlagen", "Wertpapiere", "Kurswert laut Depotauszug"),
    "Forderung": ("Forderungen", "Forderungen", "Nennwert"),
    "Konto": ("Bankguthaben und Kasse", "Bankguthaben und Kasse", "Saldo laut Kontoauszug"),
}
SONSTIGE = "Sonstige Vermögensgegenstände"
_LEER = {zeile: NULL for _, zeile, _ in ARTEN.values()}           # lines a template may always ask for
GLIEDERUNG = [("A. Anlagevermögen", ("Sachanlagen", "Finanzanlagen")),
              ("B. Umlaufvermögen", ("Forderungen", "Bankguthaben und Kasse", SONSTIGE))]
MONATE = ("Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez")
# categories are written without umlauts in the YAML files: how the common ones read
TITEL = {"oepnv": "ÖPNV", "kfz": "Auto", "koerperpflege": "Körperpflege", "gebuehren": "Gebühren", "einkaeufe": "Einkäufe",
         "buecher": "Bücher", "mobilitaet": "Mobilität", "vermoegensaufbau": "Vermögensaufbau", "haushaltsgeraete": "Haushaltsgeräte",
         "nebeneinkuenfte": "Nebeneinkünfte", "versicherung-haus": "Versicherungen Haus", "versicherung-kfz": "Versicherungen Auto",
         "versicherung-person": "Versicherungen Person", "bank": "Bankentgelte", "unklar": "Nicht geklärt", "zuwendung": "Zuwendungen",
         "erstattung": "Steuererstattung", "verkauf": "Verkäufe", "dividende": "Dividenden", "spende": "Spenden",
         "einnahmen": "Zurückgezahlte Einnahmen"}          # as a group of spending: what went back to who had paid it
BLAU, HELLBLAU, ORANGE, TUERKIS, GRUEN, VIOLETT = "#257de0", "#9dc8f7", "#f47230", "#00b894", "#008a17", "#6a4ce2"


class Vorlagenfehler(ValueError):
    """Something in the template that cannot be filled in, with its line."""


def aus_export(ordner: Path) -> Buecher:
    """The books from the two files in `ordner`; they have to tell the same."""
    b = export_beancount.lesen((ordner / export_beancount.DATEI).read_text(encoding="utf-8"))
    x = export_xbrl.lesen((ordner / f"{export_xbrl.NAME}.xbrl").read_text(encoding="utf-8"))
    b.jahre = {j: (f["bis"], f["Reinvermoegen"]) for j, f in x.items()}
    for u in uebersicht(b):
        for k, name in (("reinvermoegen", "Reinvermoegen"), ("einnahmen", "Einnahmen"), ("ausgaben", "Ausgaben"),
                        ("wertaenderung", "Wertaenderung"), ("offen", "Offen")):
            if u[k] != x[u["jahr"]][name]:
                raise ValueError(f"{ordner}: {name} {u['jahr']} ist in der Beancount-Datei {u[k]} und in der XBRL-Datei {x[u['jahr']][name]}")
    return b


# ------------------------------------------------------------------ the figures
def _summe(werte) -> D:
    return sum(werte, NULL)


def bilanz(b: Buecher, jahr: int) -> dict:
    """The balance sheet on 31 December (of a running year: after the last booking). {"aktiva": {(section, line): {name:
    amount}}, "eigenkapital": [(text, amount)], "reinvermoegen", "schulden": {name: amount}, "summe"}."""
    haben, soll = haben_und_soll(b, date(jahr, 12, 31))
    aktiva = {}
    for (art, n), v in haben.items():
        aktiva.setdefault(ARTEN[art][:2] if art in ARTEN else (SONSTIGE, titel(art)), {})[n] = v
    schulden = {n + {"Kredite": "", "Sonstige": "", "Konto": " (überzogen)"}.get(art, " (im Minus)"): v for (art, n), v in soll.items()}
    u = next(x for x in uebersicht(b) if x["jahr"] == jahr)
    eigen = [("Reinvermögen am 1. Januar", u["reinvermoegen"] - u["veraenderung"]), ("Ersparnis des Jahres", u["einnahmen"] - u["ausgaben"]),
             ("Wertänderungen", u["wertaenderung"]), ("Noch nicht zugeordnet", u["offen"])]
    return {"aktiva": aktiva, "eigenkapital": eigen, "reinvermoegen": u["reinvermoegen"], "schulden": schulden,
            "summe": _summe(v for z in aktiva.values() for v in z.values())}


def ergebnis(b: Buecher, jahr: int) -> dict:
    """{"einnahmen": {title: amount}, "ausgaben": {group: {title: amount}}, "wert": {title: amount}}; what comes back from a
    group of spending stands among the income, as in the books."""
    out = {"einnahmen": {}, "ausgaben": {}, "wert": {}}
    bewegung = b.bewegung(jahr)
    gruppen = {k[1] for k in bewegung if k[0] == AUSGABEN}
    for k, v in sorted(bewegung.items()):
        if k[:2] == WERT:
            z, n, v = out["wert"], ARTEN[k[2]][1] if k[2] in ARTEN else titel(k[2]), -v
        elif k[0] == EINNAHMEN:
            z, n, v = out["einnahmen"], f"Rückflüsse {titel(k[1])}" if len(k) > 2 or k[1] in gruppen else titel(k[1]), -v
        elif k[0] == AUSGABEN:
            z = out["ausgaben"].setdefault(titel(k[1]), {})
            n = next((x for x in b.namen.values() if k[:2] == ZINSEN and konto_teil(x) == k[-1]), titel(k[-1]))
        else:
            continue
        if v:
            z[n] = z.get(n, NULL) + v
    out["ausgaben"] = {g: z for g, z in out["ausgaben"].items() if z}
    return out


TILGUNG, SPAREN = "Tilgung", "Sparen und Anschaffungen"
OHNE = "Neue Kredite, zurückgezahltes Geld, offene Umbuchungen"      # its other side is on no account
FLUSS = [("Laufendes Leben", (EINNAHMEN, AUSGABEN)), ("Anlegen", (SPAREN,)), ("Finanzieren", (TILGUNG, "Zinsen")), ("Übriges", (OHNE,))]


def kapitalfluss(b: Buecher, jahr: int) -> dict:
    """What moved the money on the accounts, {line: amount}: every entry with a bank account in it, by its other side."""
    out = {n: NULL for _, zeilen in FLUSS for n in zeilen}
    for s in b.saetze:
        if s.datum.year != jahr or all(k[:2] != LIQUIDE for k, _ in s.zeilen):
            continue
        for k, v in s.zeilen:
            if k[:2] == LIQUIDE:
                continue
            if k[:2] == ZINSEN:
                n = "Zinsen"
            elif k[0] in (EINNAHMEN, AUSGABEN):
                n = k[0]
            elif k[0] == SCHULDEN or k == OFFEN + ("Kredite",) or s.angaben.get("art") == "tilgung":
                n = TILGUNG
            elif k[0] == AKTIVA or k == OFFEN + ("Sparen",):
                n = SPAREN
            else:
                n = OHNE
            out[n] -= v
    return out


def monate(b: Buecher, jahr: int) -> list:
    """[(income, spending)] of the twelve months."""
    out = [[NULL, NULL] for _ in MONATE]
    for s in b.saetze:
        if s.datum.year == jahr:
            for k, v in s.zeilen:
                if k[0] == AUSGABEN:
                    out[s.datum.month - 1][1] += v
                elif k[0] == EINNAHMEN and k[:2] != WERT:
                    out[s.datum.month - 1][0] -= v
    return [tuple(x) for x in out]


# ------------------------------------------------------------------ writing
def titel(teil: str) -> str:
    return TITEL.get(teil.lower().replace("_", "-")) or (teil[0].upper() + teil[1:]).replace("-", " ")


def prozent(a, b) -> str:
    return f"{a / b * 100:.1f} %".replace(".", ",").replace("-", "−") if b else "–"


def anteil(a, stellen=1) -> str:
    """0.375 as 37,5 %."""
    return f"{a * 100:.{stellen}f} %".replace(".", ",").replace("-", "−")


def tag(d) -> str:
    return f"{date.fromisoformat(str(d)[:10]):%d.%m.%Y}"


def _tabelle(kopf: list, zeilen: list, klasse="", spalten=None) -> str:
    """Rows of (css class, cells); the first cell is text, the others are figures. `spalten`: only the first so many."""
    def z(zellen, t):
        return "".join(f"<{t}{' class=n' if i else ''}>{x}</{t}>" for i, x in enumerate(zellen[:spalten]))
    if not zeilen:
        return ""
    return (f'<table class="{klasse}"><thead><tr>{z(kopf, "th")}</tr></thead><tbody>'
            + "".join(f'<tr class="{k}">{z(x, "td")}</tr>' for k, x in zeilen) + "</tbody></table>")


def _schritt(hoechst: D, ziel=4) -> D:
    """A round step that divides 0..hoechst into about `ziel` parts."""
    roh = max(hoechst, D(1)) / ziel
    zehn = D(10) ** roh.adjusted()
    return next(zehn * f for f in (1, 2, D("2.5"), 5, 10) if zehn * f >= roh)


def _kurz(b: D) -> str:
    return f"{eur(b / 1000, 0)} T€" if abs(b) >= 10000 else f"{eur(b, 0)} €"


class _Feld:
    """A chart's plane: the value axis from a round number below to one above, with its grid."""
    B, H, LINKS, OBEN, UNTEN = 720, 250, 58, 18, 26

    def __init__(self, werte):
        schritt = _schritt(max(max(werte), -min(werte), D(1)))
        self.oben = max(math.ceil(max(werte) / schritt), 1) * schritt
        self.unten = min(math.floor(min(werte) / schritt), 0) * schritt
        self.teile = []
        for i in range(int((self.oben - self.unten) / schritt) + 1):
            w = self.unten + i * schritt
            self.teile.append(f'<line x1="{self.LINKS}" x2="{self.B}" y1="{self.y(w)}" y2="{self.y(w)}" class="{"netz" if w else "basis"}"/>'
                              f'<text x="{self.LINKS - 8}" y="{self.y(w) + 4}" class="achse r">{_kurz(w) if w else 0}</text>')

    def y(self, w) -> float:
        return round(float(self.OBEN + (self.oben - w) / (self.oben - self.unten) * (self.H - self.OBEN - self.UNTEN)), 1)

    def saeule(self, x, breite, w, farbe, tip):
        """Rounded at the value, square at the baseline."""
        y, null = self.y(w), self.y(NULL)
        r, s = min(4, abs(null - y)), 1 if null >= y else -1
        self.teile.append(f'<path d="M{x:.1f} {null}V{y + s * r:.1f}Q{x:.1f} {y} {x + r:.1f} {y}H{x + breite - r:.1f}Q{x + breite:.1f} {y} '
                          f'{x + breite:.1f} {y + s * r:.1f}V{null}Z" fill="{farbe}" data-tip="{escape(tip)}"/>')

    def text(self, x, y, t, klasse="achse m"):
        self.teile.append(f'<text x="{x:.1f}" y="{y:.1f}" class="{klasse}">{escape(str(t))}</text>')

    def svg(self, name) -> str:
        return inline_xbrl.zeichnung(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.B} {self.H}" role="img" aria-label="{escape(name)}">'
                                     f'{"".join(self.teile)}</svg>', STIL_BILD, name)


def bild_jahre(reihe: list, name: str) -> str:
    """One column per year, the last one in the accent, each with its value."""
    f = _Feld([w for _, w in reihe])
    band = (f.B - f.LINKS) / len(reihe)
    breite = min(24, band * .6)
    for i, (j, w) in enumerate(reihe):
        x = f.LINKS + band * (i + .5)
        f.saeule(x - breite / 2, breite, w, BLAU if i == len(reihe) - 1 else HELLBLAU, f"{j}: {eur(w)} €")
        f.text(x, f.y(max(w, NULL)) - 6, _kurz(w), "wert m")
        f.text(x, f.H - 8, j)
    return f.svg(name)


def bild_monate(reihe: list, name: str) -> str:
    f = _Feld([w for x in reihe for w in x])
    band, breite = (f.B - f.LINKS) / len(reihe), 15
    for i, (ein, aus) in enumerate(reihe):
        x = f.LINKS + band * (i + .5)
        f.saeule(x - breite - 1, breite, ein, BLAU, f"{MONATE[i]}: Einnahmen {eur(ein)} €")
        f.saeule(x + 1, breite, aus, ORANGE, f"{MONATE[i]}: Ausgaben {eur(aus)} €")
        f.text(x, f.H - 8, MONATE[i])
    return _legende([(BLAU, "Einnahmen"), (ORANGE, "Ausgaben")]) + f.svg(name)


def bild_schulden(reihe: list, name: str) -> str:
    f = _Feld([w for _, w in reihe])
    schritt = (f.B - f.LINKS - 40) / max(len(reihe) - 1, 1)
    p = [(f.LINKS + 14 + schritt * i, f.y(w)) for i, (_, w) in enumerate(reihe)]
    linie = "L".join(f"{x:.1f} {y}" for x, y in p)
    f.teile.append(f'<path d="M{linie}V{f.y(NULL)}H{p[0][0]:.1f}Z" fill="{BLAU}" opacity=".1"/>'
                   f'<path d="M{linie}" fill="none" stroke="{BLAU}" stroke-width="2" stroke-linejoin="round"/>')
    enden = {reihe[0][0], reihe[-1][0]}
    for (x, y), (j, w) in zip(p, reihe):
        punkt = f'r="5" fill="{BLAU}" stroke="#fff" stroke-width="2"' if j in enden else 'r="11" fill="transparent"'
        f.teile.append(f'<circle cx="{x:.1f}" cy="{y}" {punkt} data-tip="Ende {j}: {eur(w)} €"/>')
        if j in enden or j % 5 == 0 and all(abs(j - k) > 1 for k in enden):
            f.text(x, f.H - 8, j)
    f.text(p[0][0] + 10, p[0][1] - 8, _kurz(reihe[0][1]), "wert")
    return f.svg(name)


def bild_balken(reihe: list) -> str:
    """Horizontal bars as plain HTML: name, bar, amount."""
    hoechst = max((w for _, w in reihe), default=NULL) or D(1)
    return '<div class="balken">' + "".join(
        f'<span>{escape(n)}</span><i><b style="width:{max(float(w / hoechst * 100), 0):.1f}%" data-tip="{escape(n)}: {eur(w)} €"></b></i>'
        f'<em>{eur(w, 0)} €</em>' for n, w in reihe) + "</div>"


def _legende(liste: list) -> str:
    return '<p class="legende">' + "".join(f'<span><i style="background:{f}"></i>{escape(n)}</span>' for f, n in liste) + "</p>"


def bild_struktur(x: dict) -> str:
    """Assets above, what paid for them below: two bars of the same length."""
    def s(*abschnitte):
        return _summe(v for (a, _), z in x["aktiva"].items() for v in z.values() if a in abschnitte)
    oben = [(BLAU, "Sachanlagen", s("Sachanlagen")), (ORANGE, "Finanzanlagen", s("Finanzanlagen")), (TUERKIS, "Umlaufvermögen", s(*GLIEDERUNG[1][1]))]
    unten = [(GRUEN, "Eigenkapital", x["reinvermoegen"]), (VIOLETT, "Schulden", _summe(x["schulden"].values()))]
    out = ""
    for name, liste in (("Aktiva", oben), ("Passiva", unten)):
        liste = [t for t in liste if t[2] > 0]
        ganz = _summe(t[2] for t in liste)
        out += f'<div class="struktur"><span>{name}</span><div>' + "".join(
            f'<b style="flex:{float(w / ganz):.4f} 0 0;background:{f}" data-tip="{n}: {eur(w)} € ({prozent(w, ganz)})">'
            f'{prozent(w, ganz) if w / ganz > D("0.09") else ""}</b>' for f, n, w in liste) + "</div></div>"
    return out + _legende([(f, n) for f, n, w in oben + unten if w > 0])


def _zeile(kind: str) -> str:
    """The line of the balance sheet a kind of asset stands in."""
    return ARTEN[kind][1] if kind in ARTEN else titel(kind)


class _Posten:
    """The items of the books by the words of the report: what says "Immobilien" here is Aktiva_Immobilie there."""
    def __init__(self, b: Buecher):
        self.werte = inline_xbrl.Werte(b)
        self.namen = {}
        for (summe_, k), name in self.werte.teile.items():
            namen = (_zeile(k),) if summe_ in ("SummeAktiva", "Wertaenderung") else (titel(k), f"Rückflüsse {titel(k)}") if summe_ == EINNAHMEN else (titel(k),)
            self.namen.update({(summe_, n): name for n in namen})

    def __call__(self, posten, jahr: int, wert: D) -> D:
        return self.werte(self.namen.get(posten, "") if isinstance(posten, tuple) else posten, jahr, wert)


def _bilanz_html(x: dict, v: dict, jahr: int, f: _Posten, spalten=None) -> str:
    jahre = (jahr, jahr - 1)

    def beide(posten, werte):
        return [geld(f(posten, j, w)) for j, w in zip(jahre, werte)]

    def aktiva():
        for teil, abschnitte in GLIEDERUNG:
            s = [_summe(w for (a, _), z in q["aktiva"].items() if a in abschnitte for w in z.values()) for q in (x, v)]
            if any(s):
                yield "gruppe", [teil, *map(eur, s)]
            for a in abschnitte:
                zeilen = [t[1] for t in ARTEN.values() if t[0] == a]
                for z in dict.fromkeys(zeilen + sorted(z for q in (x, v) for ab, z in q["aktiva"] if ab == a)):
                    w = [_summe(q["aktiva"].get((a, z), {}).values()) for q in (x, v)]
                    if any(w):
                        yield "", [escape(z), *beide(("SummeAktiva", z), w)]
        yield "summe", ["Bilanzsumme", *beide("SummeAktiva", (x["summe"], v["summe"]))]

    def passiva():
        yield "gruppe", ["A. Eigenkapital", *beide("Reinvermoegen", (x["reinvermoegen"], v["reinvermoegen"]))]
        for i, ((n, w), (_, alt)) in enumerate(zip(x["eigenkapital"], v["eigenkapital"])):
            if w or alt:                                          # the first line is the end of the year before
                yield "", [n, *(geld(f(("Reinvermoegen", "Ersparnis", "Wertaenderung", "Offen")[i], j - (not i), b)) for j, b in zip(jahre, (w, alt)))]
        s = [_summe(q["schulden"].values()) for q in (x, v)]
        if any(s):
            yield "gruppe", ["B. Schulden", *beide("Schulden", s)]
        for n in dict.fromkeys([*x["schulden"], *v["schulden"]]):
            yield "", [escape(n), eur(x["schulden"].get(n, NULL)), eur(v["schulden"].get(n, NULL))]
        yield "summe", ["Bilanzsumme", *beide("SummePassiva", (x["reinvermoegen"] + s[0], v["reinvermoegen"] + s[1]))]
    kopf = [f"{jahr} in €", f"{jahr - 1} in €"]
    return ('<div class="zwei">' + _tabelle(["Aktiva", *kopf], list(aktiva()), "bilanz", spalten)
            + _tabelle(["Passiva", *kopf], list(passiva()), "bilanz", spalten) + "</div>")


def _ergebnis_html(x: dict, v: dict, u: dict, w: dict, jahr: int, f: _Posten, spalten=None) -> str:
    def zeile(n, a, b, klasse="", posten=""):
        return klasse, [escape(n), geld(f(posten, jahr, a)), geld(f(posten, jahr - 1, b)), eur(a - b, plus=True)]

    def je(a, b, klasse="", vorne="", summe_=""):
        return [zeile(vorne + n, a.get(n, NULL), b.get(n, NULL), klasse, (summe_, n)) for n in sorted({*a, *b}, key=lambda n: -max(a.get(n, NULL), b.get(n, NULL)))]
    z = [zeile("Einnahmen", u["einnahmen"], w["einnahmen"], "gruppe", EINNAHMEN), *je(x["einnahmen"], v["einnahmen"], summe_=EINNAHMEN),
         zeile("Ausgaben", u["ausgaben"], w["ausgaben"], "gruppe", AUSGABEN)]
    gruppen = {g: [q["ausgaben"].get(g, {}) for q in (x, v)] for g in {*x["ausgaben"], *v["ausgaben"]}}
    for g, (a, b) in sorted(gruppen.items(), key=lambda i: -max(_summe(q.values()) for q in i[1])):
        z.append(zeile(g, _summe(a.values()), _summe(b.values()), "unter", (AUSGABEN, g)))
        if {*a, *b} != {g}:
            z += je(a, b, "klein")
    z.append(zeile("Ersparnis (Einnahmen − Ausgaben)", u["einnahmen"] - u["ausgaben"], w["einnahmen"] - w["ausgaben"], "summe", "Ersparnis"))
    z += je(x["wert"], v["wert"], vorne="Wertänderung ", summe_="Wertaenderung")
    if u["offen"] or w["offen"]:
        z.append(zeile("Noch nicht zugeordnet", u["offen"], w["offen"], posten="Offen"))
    z.append(zeile("Veränderung des Reinvermögens", u["veraenderung"], w["veraenderung"], "summe", "VeraenderungReinvermoegen"))
    return _tabelle(["", f"{jahr} in €", f"{jahr - 1} in €", "Unterschied"], z, "ergebnis", spalten)


def _fluss_html(b: Buecher, jahr: int, spalten=None) -> str:
    beide = [kapitalfluss(b, jahr), kapitalfluss(b, jahr - 1)]
    z = []
    for gruppe, zeilen in FLUSS:
        if any(q[n] for q in beide for n in zeilen):
            z.append(("gruppe", [gruppe, *(eur(_summe(q[n] for n in zeilen), plus=True) for q in beide)]))
            z += [("", [n, *(eur(q[n], plus=True) for q in beide)]) for n in zeilen]
    anfang, mitte, ende = (summe(b.stand(date(j, 12, 31)), *LIQUIDE) for j in (jahr - 2, jahr - 1, jahr))
    z += [("summe", ["Veränderung der Konten", eur(ende - mitte, plus=True), eur(mitte - anfang, plus=True)]),
          ("", ["Alle Konten am Anfang des Jahres", eur(mitte), eur(anfang)]), ("", ["Alle Konten am Ende", eur(ende), eur(mitte)])]
    return _tabelle(["", f"{jahr} in €", f"{jahr - 1} in €"], z, "ergebnis", spalten)


def _notiz(t: str) -> str:
    """A note without the sentences that are about the YAML files or tell what is still to be entered there."""
    t = re.sub(r"^aus \S.*?\.yaml(; |$)", "", t)
    saetze = [x for x in re.split(r"(?<=[.;])\s+", t) if not re.search(r"YAML|[{}]|taxde/|eintragen|ersetzen", x)]
    return " ".join(saetze).rstrip(";")


def _monat(t: str) -> str:
    return f"{t[5:7]}/{t[:4]}" if t else "–"


STIL = """
:root{color-scheme:light;--tinte:#191919;--grau:#666;--netz:#e7e7e7;--blau:#0e3d7e}
*{box-sizing:border-box}body{margin:0;background:#f3f4f6;color:var(--tinte);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
.main>.section{background:#fff;max-width:900px;margin:24px auto;padding:48px 56px;border-radius:6px}
.main>.deckel{background:var(--blau);color:#fff;min-height:560px;display:flex;flex-direction:column;justify-content:space-between}
.deckel h1{font-size:56px;line-height:1.1;margin:0;font-weight:650}.deckel p{margin:0;font-size:18px}.deckel .stand{font-size:15px}
h2{font-size:28px;line-height:1.2;margin:0 0 20px;color:var(--blau)}h3{font-size:17px;margin:32px 0 8px}p{margin:0 0 12px;max-width:72ch}
.nav ol{margin:0;padding-left:1.4em;line-height:2}a{color:var(--blau)}ul{padding-left:1.2em;margin:0 0 16px}
.kacheln{display:grid;grid-template-columns:repeat(3,1fr);gap:24px 32px;margin:0 0 28px}.kacheln div{border-top:2px solid var(--blau);padding-top:8px}
.kacheln span{display:block;color:var(--grau);font-size:13px}.kacheln b{display:block;font-size:24px;font-weight:600;line-height:1.35}
.kacheln .gross{grid-column:1/-1}.kacheln .gross b{font-size:48px}
table{border-collapse:collapse;width:100%;font-size:14px;margin:0 0 12px}th{font-weight:600;font-size:12.5px;color:var(--grau);text-align:left;vertical-align:bottom}
th,td{padding:5px 0 5px 14px;border-bottom:1px solid var(--netz);vertical-align:top}th:first-child,td:first-child{padding-left:0}
.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}th.n{white-space:normal}
.pruefer .n:nth-child(2){text-align:left}.gruppe td{font-weight:650;border-bottom-color:#c2c2c2;padding-top:14px}.unter td{font-weight:600}.klein td{font-size:13px;color:#444}.klein td:first-child{padding-left:16px}
.summe td{font-weight:650;border-top:1.5px solid var(--tinte);border-bottom:3px double var(--tinte)}
.zwei{display:grid;grid-template-columns:1fr 1fr;gap:36px;margin-top:28px}.bilanz{font-size:13px;align-self:start}.bilanz th,.bilanz td{padding-left:8px}
td small{display:block;color:var(--grau);font-size:12px;line-height:1.4;max-width:64ch}
.bild,.bild svg{width:100%;height:auto;display:block}.bild{margin:4px 0 12px}
.legende{display:flex;flex-wrap:wrap;gap:4px 18px;font-size:13px;color:var(--grau);margin:6px 0}.legende i{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:6px}
.balken{display:grid;grid-template-columns:max-content 1fr max-content;gap:7px 12px;align-items:center;font-size:13.5px;margin:8px 0 16px}
.balken i{display:block}.balken b{display:block;height:16px;background:#257de0;border-radius:0 4px 4px 0;min-width:1px}.balken em{font-style:normal;text-align:right;font-variant-numeric:tabular-nums}
.struktur{display:grid;grid-template-columns:64px 1fr;align-items:center;font-size:13.5px;margin:8px 0}.struktur div{display:flex;gap:2px}
.struktur b{height:28px;border-radius:4px;color:#fff;font-size:12.5px;font-weight:600;line-height:28px;padding-left:8px;min-width:3px;white-space:nowrap}
.struktur b:empty{padding:0}.hinweis{border-left:3px solid #f2a600;padding:8px 14px;background:#fdf7e8;margin-top:28px}
.siegel{border:1.5px solid var(--blau);border-radius:6px;padding:20px 24px;margin:20px 0 0}.fuss{color:var(--grau);font-size:13px;margin:0}
#tip{position:fixed;display:none;background:#191919;color:#fff;font-size:13px;padding:5px 9px;border-radius:5px;pointer-events:none;z-index:9}
@media screen and (max-width:760px){.main>.section{padding:28px 20px;margin:12px 0;border-radius:0}.zwei{grid-template-columns:1fr}.kacheln{grid-template-columns:1fr 1fr}
.deckel h1{font-size:38px}.kacheln .gross b{font-size:36px}.posten,.ergebnis{display:block;overflow-x:auto}}
@page{size:A4;margin:16mm 15mm}
@media print{body{background:#fff;font-size:10.5pt;print-color-adjust:exact;-webkit-print-color-adjust:exact}
.main>.section{margin:0;padding:0;max-width:none;border-radius:0;break-before:page}.main>.deckel{break-before:auto;min-height:260mm;padding:24mm 16mm}
.main>.section:nth-child(3){break-before:auto;margin-top:14mm}.klein td{font-size:8.5pt}
.zwei{gap:20px}.bilanz{font-size:8pt}table{font-size:9pt}tr,.bild,.kurz,.kacheln,.siegel,.struktur,.balken{break-inside:avoid}h2,h3{break-after:avoid}}
"""
# of the drawings alone: an image does not know the page's style
STIL_BILD = """svg{font-family:system-ui,-apple-system,"Segoe UI",sans-serif}.netz{stroke:#e7e7e7}.basis{stroke:#c2c2c2}.achse{font-size:12px;fill:#666;font-variant-numeric:tabular-nums}
.wert{font-size:12px;fill:#191919;font-weight:600}.m{text-anchor:middle}.r{text-anchor:end}"""
SKRIPT = """const t=document.getElementById('tip');addEventListener('pointermove',e=>{const z=e.target.closest('[data-tip]');
t.style.display=z?'block':'none';if(z){t.textContent=z.dataset.tip;t.style.left=Math.min(e.clientX+14,innerWidth-t.offsetWidth-8)+'px';
t.style.top=Math.max(e.clientY-36,4)+'px'}})"""


# ------------------------------------------------------------------ what a template can use
class Kredit:
    """A loan at its last booking of the year: name, restschuld, rate, zinssatz, zinsen (paid in the year), ende ("2031-09"),
    ende_jahr, and plan: {year: what is owed at its end}."""
    def __init__(self, a, b: Buecher, jahr: int):
        from .haushalt import tilgungsplan
        w = a.werte
        self.name, self.restschuld, self.rate, self.zinssatz = a.name, w["restschuld"], w["rate"], w["zinssatz"]
        self.zinsen = summe(b.bewegung(jahr), *ZINSEN, konto_teil(a.name))
        ab = date(w["stand"].year + (w["stand"].month == 12), w["stand"].month % 12 + 1, 1)
        schritte = tilgungsplan(self.restschuld, ab, self.rate, self.zinssatz)
        self.plan = {jahr: self.restschuld, **{x[0].year: x[4] for x in schritte}}
        self.ende = w["ende"]
        self.ende_jahr = int(self.ende[:4])


class Bericht:
    """The figures of one year and of the one before. Every amount is a Decimal. With `j` the figure of another year:
    ausgaben("Cloud", vorjahr)."""

    def __init__(self, b: Buecher, jahr: int, pruefungen=(), heute=None):
        self._b, self._u, self._f = b, {u["jahr"]: u for u in uebersicht(b)}, _Posten(b)
        if jahr not in self._u:
            raise ValueError(f"für {jahr} gibt es keinen Haushalt in den Büchern, nur {', '.join(map(str, self._u))}")
        self.jahr, self.vorjahr = jahr, jahr - 1
        self.erstes_jahr = self.vorjahr not in self._u
        self._spalten = 2 if self.erstes_jahr else None            # the name and this year
        self.stand = min(self._u[jahr]["bis"], date(jahr, 12, 31))
        self.vorlaeufig = (heute or date.today()) <= date(jahr, 12, 31) or self.stand < date(jahr, 12, 31)
        self.pruefungen = list(pruefungen)
        self.alles_geprueft = bool(self.pruefungen) and all(z == [] for _, _, z in self.pruefungen)
        self.kredite = sorted((Kredit(a, b, jahr) for a in self._angaben("kredit") if a.werte["restschuld"]), key=lambda k: -k.restschuld)
        leer = {"aktiva": {}, "schulden": {}, "summe": NULL, "reinvermoegen": NULL, "eigenkapital": [(n, NULL) for n, _ in bilanz(b, jahr)["eigenkapital"]]}
        self._bilanzen = {j: bilanz(b, j) if j in self._u else leer for j in {*self._u, jahr - 1}}
        self._ergebnisse = {j: ergebnis(b, j) for j in {*self._u, jahr - 1}}

    def _angaben(self, art: str) -> list:
        return [a for a in self._b.angaben if a.art == art and a.datum.year == self.jahr]

    # ---- single figures
    def _zahl(self, was: str, j, posten: str) -> D:
        return self._f(posten, j or self.jahr, self._u.get(j or self.jahr, {}).get(was, NULL))

    def _finden(self, was: str, name: str, j, je_jahr, summe_="") -> D:
        """The amount under a name, in any case of letters; `je_jahr(year)`: {name: amount}; `summe_`: the item it is a part of."""
        alle = {n.casefold(): n for jahr in self._u for n in je_jahr(jahr)}
        n = alle.get(name.casefold())
        if n is None:
            aehnlich = [alle[x] for x in difflib.get_close_matches(name.casefold(), alle, 3, .5)]
            raise Vorlagenfehler(f"{was}({name!r}) gibt es in keinem Jahr" + (f", gemeint vielleicht: {', '.join(aehnlich)}" if aehnlich else ""))
        return self._f((summe_, n), j or self.jahr, je_jahr(j or self.jahr).get(n, NULL))

    def reinvermoegen(self, j=None) -> D:
        return self._zahl("reinvermoegen", j, "Reinvermoegen")

    def veraenderung(self, j=None) -> D:
        return self._zahl("veraenderung", j, "VeraenderungReinvermoegen")

    def wertaenderung(self, name=None, j=None) -> D:
        """The change in value of everything, or of a line of the balance sheet ("Immobilien")."""
        return self._finden("wertaenderung", name, j, lambda y: {**_LEER, **self._ergebnisse[y]["wert"]}, "Wertaenderung") if name \
            else self._zahl("wertaenderung", j, "Wertaenderung")

    def offen(self, j=None) -> D:
        return self._zahl("offen", j, "Offen")

    def ersparnis(self, j=None) -> D:
        return self._f("Ersparnis", j or self.jahr, self.einnahmen(None, j) - self.ausgaben(None, j))

    def bilanzsumme(self, j=None) -> D:
        return self._f("SummeAktiva", j or self.jahr, self._bilanzen[j or self.jahr]["summe"])

    def konten(self, j=None) -> D:
        """The balance of all accounts and the cash."""
        return self._f(("SummeAktiva", ARTEN["Konto"][1]), j or self.jahr, summe(self._b.stand(date(j or self.jahr, 12, 31)), *LIQUIDE))

    def einnahmen(self, name=None, j=None) -> D:
        return self._finden("einnahmen", name, j, lambda y: self._ergebnisse[y]["einnahmen"], EINNAHMEN) if name else self._zahl("einnahmen", j, EINNAHMEN)

    def ausgaben(self, name=None, j=None) -> D:
        """All spending, or that of a category ("Cloud") or a group ("Computer"); for a name that is both: the group is in gruppe()."""
        def je(y):
            z = self._ergebnisse[y]["ausgaben"]
            return {**{g: _summe(t.values()) for g, t in z.items()}, **{n: v for t in z.values() for n, v in t.items()}}
        return self._finden("ausgaben", name, j, je, AUSGABEN) if name else self._zahl("ausgaben", j, AUSGABEN)

    def gruppe(self, name, j=None) -> D:
        return self._finden("gruppe", name, j, lambda y: {g: _summe(t.values()) for g, t in self._ergebnisse[y]["ausgaben"].items()}, AUSGABEN)

    def vermoegen(self, name=None, j=None) -> D:
        """All assets, or a line of the balance sheet ("Immobilien") or a single one by its name."""
        def je(y):
            z = self._bilanzen[y]["aktiva"]
            return {**_LEER, **{n: v for t in z.values() for n, v in t.items()}, **{n: _summe(t.values()) for (_, n), t in z.items()}}
        return self._finden("vermoegen", name, j, je, "SummeAktiva") if name else self.bilanzsumme(j)

    def posten(self, zeile=None) -> list:
        """The single assets of this year and the last, the accounts aside, or those of one line ("Fahrzeuge"); each with name,
        zeile, betrag, vorjahr (amounts), neu and weg (it came or went between the two years)."""
        if zeile:
            self.vermoegen(zeile)                                 # an unknown name is an error here too
        je = {}
        for i, j in enumerate((self.jahr, self.vorjahr)):
            for (_, z), t in self._bilanzen[j]["aktiva"].items():
                if z.casefold() == zeile.casefold() if zeile else z != ARTEN["Konto"][1]:
                    for n, v in t.items():
                        je.setdefault((z, n), [NULL, NULL])[i] = v
        return [SimpleNamespace(name=n, zeile=z, betrag=a, vorjahr=b, neu=not b and not self.erstes_jahr, weg=not a)
                for (z, n), (a, b) in sorted(je.items(), key=lambda i: (-max(i[1]), i[0]))]

    def schulden(self, name=None, j=None) -> D:
        z = self._bilanzen[j or self.jahr]["schulden"]
        return self._finden("schulden", name, j, lambda y: self._bilanzen[y]["schulden"]) if name \
            else self._f("Schulden", j or self.jahr, _summe(z.values()))

    def sparquote(self, j=None) -> D:
        return self.ersparnis(j) / (self.einnahmen(None, j) or D(1))

    def eigenkapitalquote(self, j=None) -> D:
        return self.reinvermoegen(j) / (self.bilanzsumme(j) or D(1))

    # ---- tables and charts
    def kennzahlen(self) -> str:
        def kachel(name, f, schreiben, klasse=""):
            vorjahr = "" if self.erstes_jahr else f"<span>Vorjahr {schreiben(f(self.vorjahr))}</span>"
            return f'<div class="{klasse}"><span>{name}</span><b>{schreiben(f())}</b>{vorjahr}</div>'

        def ganz(x):
            return f"{geld(x, 0)} €"

        def mit(x):
            return f"{geld(x, 0, True)} €"
        return ('<div class="kacheln">' + kachel("Reinvermögen", self.reinvermoegen, lambda x: f"{geld(x)} €", "gross")
                + kachel("Veränderung im Jahr", self.veraenderung, mit) + kachel("Ersparnis", self.ersparnis, mit)
                + kachel("Sparquote", self.sparquote, anteil) + kachel("Eigenkapitalquote", self.eigenkapitalquote, anteil)
                + kachel("Schulden", lambda j=None: self.schulden(None, j), ganz) + kachel("Bilanzsumme", self.bilanzsumme, ganz) + "</div>")

    def bild_reinvermoegen(self, ab=0) -> str:
        return bild_jahre([(j, u["reinvermoegen"]) for j, u in self._u.items() if ab <= j <= self.jahr], "Reinvermögen je Jahr")

    def bilanz(self) -> str:
        return bild_struktur(self._bilanzen[self.jahr]) + _bilanz_html(self._bilanzen[self.jahr], self._bilanzen[self.vorjahr], self.jahr, self._f, self._spalten)

    def bild_monate(self) -> str:
        return bild_monate(monate(self._b, self.jahr), "Einnahmen und Ausgaben je Monat")

    def bild_ausgaben(self) -> str:
        return bild_balken(sorted(((g, _summe(z.values())) for g, z in self._ergebnisse[self.jahr]["ausgaben"].items()), key=lambda i: -i[1]))

    def ergebnis(self) -> str:
        leer = dict.fromkeys(("einnahmen", "ausgaben", "wertaenderung", "offen", "veraenderung"), NULL)
        return _ergebnis_html(self._ergebnisse[self.jahr], self._ergebnisse[self.vorjahr], self._u[self.jahr], self._u.get(self.vorjahr, leer), self.jahr, self._f, self._spalten)

    def kapitalfluss(self) -> str:
        return _fluss_html(self._b, self.jahr, self._spalten)

    def groesste_aenderungen(self, anzahl=6) -> str:
        """The categories of spending that changed most against the year before."""
        neu, alt = ({n: v for t in self._ergebnisse[j]["ausgaben"].values() for n, v in t.items()} for j in (self.jahr, self.vorjahr))
        je = {n: (neu.get(n, NULL), alt.get(n, NULL)) for n in {*neu, *alt}}
        oben = sorted(je.items(), key=lambda i: (-abs(i[1][0] - i[1][1]), i[0]))[:anzahl]
        return _tabelle(["", f"{self.jahr} in €", f"{self.vorjahr} in €", "Unterschied"],
                        [("", [escape(n), eur(a), eur(c), eur(a - c, plus=True)]) for n, (a, c) in oben], "ergebnis kurz")

    def werte(self) -> str:
        """How every stated value comes about: by kind, then one by one with its day and its note."""
        liste = [a for a in self._angaben("wert") if a.werte["betrag"] and a.werte["typ"] not in ("konto", "kredit")]
        arten = {konto_teil(a.werte["typ"]) for a in liste} | {"Konto"}
        return ("<ul>" + "".join(f"<li><b>{z}:</b> {wie}</li>" for a, (_, z, wie) in ARTEN.items() if a in arten) + "</ul>"
                + _tabelle(["Posten", "Stand vom", "Wert in €"], [
                    ("", [f"{escape(a.name)}<small>{escape(_notiz(a.werte.get('notiz', '')))}</small>", tag(a.werte["stand"]), eur(a.werte["betrag"])])
                    for a in sorted(liste, key=lambda a: -a.werte["betrag"])], "posten"))

    def tabelle_kredite(self) -> str:
        return _tabelle(["Kredit", "Restschuld in €", "Zinssatz", "Monatsrate in €", "Zinsen im Jahr in €", "Letzte Rate"], [
            ("", [escape(k.name), eur(k.restschuld), anteil(k.zinssatz, 2), eur(k.rate), eur(k.zinsen), _monat(k.ende)]) for k in self.kredite], "posten")

    def bild_schulden(self) -> str:
        if not self.kredite:
            return ""
        ende = max(max(k.plan) for k in self.kredite)
        return bild_schulden([(j, _summe(k.plan.get(j, NULL) for k in self.kredite)) for j in range(self.jahr, ende + 1)], "Schulden je Jahr")

    def renten(self) -> str:
        liste = self._angaben("anwartschaft")
        return _tabelle(["Vertrag", "Schon erreicht in €", "Hochgerechnet in €", "Ab"], [
            ("", [escape(a.name), *(eur(a.werte[k]) if k in a.werte else "–" for k in ("erreicht", "hochgerechnet")), _monat(a.werte.get("ab", ""))])
            for a in liste], "posten") if liste else ""

    def pruefung(self) -> str:
        return _tabelle(["Prüfer", "Was geprüft wurde", "Ergebnis"], [
            ("", [escape(p), escape(was), "nicht geprüft" if z is None else f"Meldungen: {len(z)}" if z else "in Ordnung"])
            for p, was, z in self.pruefungen], "posten kurz pruefer")


def _umgebung():
    """Jinja with this report's filters; a template can reckon but not touch anything else."""
    try:
        from jinja2 import StrictUndefined
        from jinja2.sandbox import SandboxedEnvironment
    except ImportError:
        raise Vorlagenfehler("der Geschäftsbericht braucht Jinja2 (pip install jinja2)") from None
    env = SandboxedEnvironment(autoescape=True, undefined=StrictUndefined)
    from markupsafe import Markup
    env.filters.update(euro=lambda b, plus=False: Markup(f"{geld(b, 2, plus)} €"), ganz=lambda b, plus=False: Markup(f"{geld(b, 0, plus)} €"),
                       prozent=anteil, datum=tag, monat=_monat)
    return env


def _text(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s).strip()


def fuellen(vorlage: str, z: Bericht, name="Vorlage") -> str:
    """The report: the template filled in, every <h2> a chapter, with cover and contents."""
    env = _umgebung()
    from jinja2 import TemplateError, TemplateSyntaxError
    from markupsafe import Markup
    zeichnen = ("kennzahlen", "bild_reinvermoegen", "bilanz", "bild_monate", "bild_ausgaben", "ergebnis", "kapitalfluss", "groesste_aenderungen",
                "werte", "tabelle_kredite", "bild_schulden", "renten", "pruefung")

    def sicher(f):
        return lambda *a, **k: Markup(f(*a, **k))
    was = {n: getattr(z, n) for n in dir(z) if not n.startswith("_")}
    was.update({n: sicher(was[n]) for n in zeichnen})
    try:
        v = env.from_string(vorlage)
        m = v.make_module(was)
    except TemplateSyntaxError as e:
        raise Vorlagenfehler(f"{name}, Zeile {e.lineno}: {e.message}") from None
    except (TemplateError, ArithmeticError, TypeError, ValueError) as e:
        zeile, t = "", e.__traceback__
        while t:                                  # the line of the template is the innermost one Jinja compiled
            if t.tb_frame.f_code.co_filename == "<template>":
                zeile = f", Zeile {v.get_corresponding_lineno(t.tb_lineno)}"
            t = t.tb_next
        raise Vorlagenfehler(f"{name}{zeile}: {e}") from None
    wer = str(getattr(m, "name", "Haushalt"))
    vorn, *kapitel = re.split(r"(?=<h2[ >])", str(m))
    titel_von = [_text(re.match(r"<h2[^>]*>(.*?)</h2>", k, re.S)[1]) for k in kapitel]
    stand = f"{'Vorläufig, ' if z.vorlaeufig else ''}Stand {tag(z.stand)}"
    html = (f'<main><section class="deckel"><p>{escape(wer)}</p><h1>Geschäftsbericht<br>{z.jahr}</h1><p class="stand">{stand}</p></section>\n'
            "<section><h2>Inhalt</h2><nav><ol>" + "".join(f'<li><a href="#k{i}">{t}</a></li>' for i, t in enumerate(titel_von, 1)) + f"</ol></nav>{vorn}</section>\n"
            + "\n".join(f'<section id="k{i}">{k}</section>' for i, k in enumerate(kapitel, 1)) + '\n</main><div id="tip"></div>')
    return inline_xbrl.seite(f"Geschäftsbericht {z.jahr} – {wer}", STIL, html, SKRIPT, z._b, z._f.werte, (z.jahr, z.vorjahr), SCHEMA)


def eigene_vorlage(ziel: Path):
    """The folder's own template, or None."""
    return ziel / VORLAGE if (ziel / VORLAGE).is_file() else None


def vorhandene(ziel: Path) -> dict:
    """{year: path} of the reports in a folder."""
    return {int(d.stem[-4:]): d for d in sorted(ziel.glob("Geschäftsbericht 2[0-9][0-9][0-9].html"))}


def jahre_der_vorlage(vorlage: str, jahre, heute: date) -> list:
    """The years a template is for: from its line {% set ab_jahr = 2025 %} on, without it all. A year that is only prepared
    and has not begun gets no report yet."""
    m = re.search(r"\{%-?\s*set\s+ab_jahr\s*=\s*(\d{4})\b", re.sub(r"\{#.*?#\}", "", vorlage, flags=re.S))
    return [j for j in sorted(jahre) if (int(m[1]) if m else 0) <= j <= heute.year]


def schreiben(export: Path, ziel: Path, jahre=(), pruefungen=(), heute=None, ablage=None) -> list:
    """Writes the reports into the folder `ziel`, from the files in the folder `export`: of `jahre`, else of the years the
    template is for. A report that is the same as before is not touched. Their paths. `ablage`: a folder they go to
    instead (to be checked only); the template is still the one in `ziel`."""
    vorlage = eigene_vorlage(ziel) or VORLAGE_MITGELIEFERT
    text, b = vorlage.read_text(encoding="utf-8"), aus_export(export)
    out = []
    for jahr in jahre or jahre_der_vorlage(text, b.jahre, heute or date.today()):
        neu = fuellen(text, Bericht(b, jahr, pruefungen, heute), vorlage.name).encode("utf-8")
        datei = (ablage or ziel) / f"Geschäftsbericht {jahr}.html"
        if not datei.is_file() or datei.read_bytes() != neu:
            datei.write_bytes(neu)
        out.append(datei)
    return out
