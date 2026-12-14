# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The tax office's own calculation, read from the PDF files ELSTER gives, against the return -- line by line.

ELSTER works a return out with the tax offices' own program and hands the result out as a PDF. Three of them have a text:

    Berechnung       "Steuerberechnung", before sending the return: so it can be checked before it counts
    Bescheid         "Bescheiddaten" or "Berechnung des Finanzamts", with the notice
    Vergleich        what was declared beside what the notice says

Name them under `belege:`, best of `bescheid:`. Every line known here is compared with what this program works out and with
what was typed into `bescheid:`. That needs no registration. (The program itself, ERiC, is given to
registered makers of software only, and so are the formats of the returns; nothing of it is used or rebuilt here.)

A year's document is known by what stands in it, not by its name. In a joint assessment a line has a column per person, or
stands once for each; the first is the person of the return.
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal as D

BERECHNUNG, BESCHEID, VERGLEICH = "Berechnung beim Absenden", "Bescheiddaten", "Vergleich mit dem Bescheid"
PERSON, SUMME = "person", "summe"
# (label: a regular expression for the whole of it, key of `bescheid:`, per person or for both)
ZEILEN = [
    (r"Bruttoarbeitslohn", "bruttoarbeitslohn", PERSON),
    (r"Entfernungspauschale", "entfernungspauschale", PERSON),
    (r"Fortbildungskosten", "fortbildungskosten", PERSON),
    (r"Aufwendungen für Arbeitsmittel", "arbeitsmittel", PERSON),
    (r"Tagespauschale|Homeoffice-Pauschale", "homeoffice_tagespauschale", PERSON),
    (r"(?:weitere|übrige) Werbungskosten", "weitere_werbungskosten", PERSON),
    (r"Arbeitnehmer-Pauschbetrag|Summe der Werbungskosten", "werbungskosten", PERSON),
    (r"Einkünfte", "einkuenfte_nichtselbstaendige_arbeit", PERSON),
    (r"Einkünfte aus Leistungen|sonstige Einkünfte", "sonstige_einkuenfte", SUMME),
    (r"Gesamtbetrag der Einkünfte", "gesamtbetrag_der_einkuenfte", SUMME),
    (r"Summe der Altersvorsorgeaufwendungen", "altersvorsorge_summe", SUMME),
    (r"§ 10 Abs\.? 1 Nr\.? 3 Buchst\.? a S\.? 4 EStG", "kuerzung_krankengeld", SUMME),
    (r"Summe der beschränkt abziehbaren Sonderausgaben|Summe der abziehbaren Vorsorgeaufwendungen|abzugsfähige Vorsorgeaufwendungen",
     "beschraenkt_abziehbare_sonderausgaben", SUMME),
    (r"Summe der unbeschränkt abziehbaren Sonderausgaben|mindestens jedoch Sonderausgaben-Pauschbetrag|ab unbeschränkt abziehbare Sonderausgaben"
     r"|abzugsfähige Sonderausgaben",
     "unbeschraenkt_abziehbare_sonderausgaben", SUMME),
    (r"davon abziehbar|abzugsfähige Altersvorsorgebeiträge", "altersvorsorgebeitraege", SUMME),
    (r"Einkommen", "einkommen", SUMME),
    (r"Betrag nach § 46 Abs\.? 3 und 5 EStG", "haerteausgleich", SUMME),
    (r"(?:Einkommen / )?zu versteuerndes Einkommen", "zu_versteuerndes_einkommen", SUMME),
    (r"tarifliche Einkommensteuer", "tarifliche_einkommensteuer", SUMME),
    (r"im Privathaushalt und haushaltsnahe Dienstleistungen", "ermaessigung_haushaltsnahe_dienstleistungen", SUMME),
    (r"Ermäßigung für Handwerkerleistungen", "ermaessigung_handwerker", SUMME),
    (r"Summe und davon abziehbar|Ermäßigung für Aufwendungen nach § 35a EStG", "ermaessigung_35a", SUMME),
    (r"Altersvorsorgezulage", "altersvorsorgezulage", SUMME),
    (r"festzusetzende Einkommensteuer", "festgesetzte_einkommensteuer", SUMME),
    (r"Bemessungsgrundlage", "bemessungsgrundlage_soli", SUMME),
    (r"festzusetzender Solidaritätszuschlag|davon 5,5 v\.\s?H\.? Solidaritätszuschlag|Solidaritätszuschlag", "solidaritaetszuschlag", SUMME),
    (r"Abzug vom Lohn", "abzug_vom_lohn", SUMME),
    (r"verbleibende Beträge|Verbleibender Betrag der Einkommensteuer", "erstattung_einkommensteuer", SUMME),
]
# the first amount of the line, and the first such line: the same words come again for something else (the Soli, other income)
ERSTE = {"abzug_vom_lohn", "einkuenfte_nichtselbstaendige_arbeit", "altersvorsorge_summe", "erstattung_einkommensteuer"}
NACH = [("abzüglich Arbeitgeberanteil", "altersvorsorge"), ("ab steuerfreie Arbeitgebererstattung", "kranken_pflege_basis")]    # "verbleiben", after which line
_ZAHL = r"-?\d{1,3}(?:\.\d{3})*(?:,\d\d)?(?!\d)"
_ZEILE = re.compile(rf"^(.*?[^\W\d].*?)[\s.|:]+({_ZAHL}(?:[\s.|]+{_ZAHL})*)[\s.|]*$")
_MUSTER = [(re.compile(m), k, wer) for m, k, wer in ZEILEN]


@dataclass
class Amtlich:
    jahr: int
    art: str                                      # BERECHNUNG, BESCHEID or VERGLEICH
    werte: dict = field(default_factory=dict)     # key of `bescheid:` -> the document's amount


def _zahl(t: str) -> D:
    return D(t.replace(".", "").replace(",", "."))


def lesen(text: str):
    """The Amtlich of a document's text, or None if it is none."""
    kopf = " ".join(text[:2500].split())
    if not kopf.upper().startswith("ELSTER"):
        return None
    if m := re.search(r"Vergleich für (20\d\d) (?:von|über)", kopf):
        art = VERGLEICH
    elif m := re.search(r"(Bescheiddaten|Berechnung des Finanzamts|Berechnung) für (20\d\d) über Einkommensteuer", kopf):
        art = BERECHNUNG if m[1] == "Berechnung" else BESCHEID
    else:
        return None
    out = Amtlich(int(m[m.lastindex]), art)
    zwei = "Splittingtarif" in text or "Person B" in text
    zinsen, davor = D(0), ""
    for zeile in re.split(r"\n\s*Erläuterungen\s*\n", text)[0].splitlines():
        m = _ZEILE.match(re.sub(r"^\s*(?:ELSTER\s+)?[|-]?\s*", "", zeile).rstrip())
        if not m:
            continue
        name = re.sub(r"[\s.]{2,}", " ", m[1]).strip(" .")
        name = re.sub(r" (?:Ehemann|Ehefrau|Ehegatte)?/?Person [AB]$", "", name)
        zahlen = [_zahl(x) for x in re.findall(_ZAHL, m[2])]
        if name == "Festgesetzt werden" and "Zinsen" in text.split("Festgesetzt werden")[0]:
            zinsen = zahlen[1]                    # of the refund, no tax
        elif name == "verbleibende Beträge" and len(zahlen) > 1:
            out.werte["erstattung"] = zinsen - zahlen[-1]
        elif name == "verbleiben":
            for beginn, k in NACH:
                if davor.startswith(beginn):
                    _merken(out, k, SUMME, zahlen, zwei)
        for muster, k, wer in _MUSTER:
            if muster.fullmatch(name):
                _merken(out, k, wer, zahlen, zwei)
                break
        davor = name
    return out


def _merken(a: Amtlich, k: str, wer: str, zahlen: list, zwei: bool):
    if a.art == VERGLEICH:
        if len(zahlen) < 2:                       # one side is "-*-": not known which
            return
        zahlen = [zahlen[1]]
    if wer == PERSON and zwei:
        # two columns, or the line stands once for each person
        werte = {k: zahlen[0], f"{k}_b": zahlen[1]} if len(zahlen) > 1 else {f"{k}_b" if k in a.werte else k: zahlen[0]}
        for n, v in werte.items():
            a.werte.setdefault(n, abs(v))
    elif k not in ERSTE:
        a.werte[k] = abs(zahlen[0] if wer == PERSON else zahlen[-1])
    elif k not in a.werte:
        a.werte[k] = -zahlen[0] if k == "erstattung_einkommensteuer" else abs(zahlen[0])


def vergleichen(a: Amtlich, gerechnet: dict, abgetippt: dict) -> list:
    """[(key, the document's amount, what this program works out, what was typed into `bescheid:`)]; None where there is none."""
    return [(k, v, gerechnet.get(k), abgetippt.get(k)) for k, v in a.werte.items()]


def dokumente(daten: dict, basis) -> list:
    """The PDF files named under `bescheid: belege:` (a pattern or a folder: all in it), without doubles."""
    angaben = (daten.get("bescheid") or {}).get("belege") or []
    out = {}
    for b in [angaben] if isinstance(angaben, str) else angaben:
        for t in sorted(basis.glob(b)) if "*" in b or "?" in b else [basis / b]:
            for f in sorted(t.rglob("*")) if t.is_dir() else [t]:
                if f.suffix.lower() == ".pdf" and f.is_file():
                    out[f.resolve()] = f
    return list(out.values())
