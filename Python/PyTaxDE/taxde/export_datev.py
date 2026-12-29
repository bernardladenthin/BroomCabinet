# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books in the DATEV-Format (EXTF 700), which tax advisers in Germany import.

    EXTF_Buchungsstapel_2025.csv      the entries of a year, format version 13: Windows-1252, semicolons, decimal comma
    EXTF_Kontenbeschriftungen.csv     what the account numbers mean, format version 3

A DATEV booking has an amount and two accounts. An entry with more lines becomes several bookings; all have the number of
Journal.csv of --z3 as Belegfeld 1, and together they move every account by the same amount. Opening balances are booked against
9000000 (Saldenvorträge). The accounts have 7 digits and belong to no standard chart; adviser 1001 and client 1 are placeholders,
as DATEV asks for numbers there. Statement, receipt, contract and rule are in the Beleginfo fields.

`programm` runs the validator datev-extf (https://github.com/seamless-engineering/datev-extf, MIT licence), whose rules come from
DATEV's description of the format and the field definitions of DATEV's own Prüfprogramm. It needs Node: `node` and the folder
`datev-extf` in PYTAXDE_WERKZEUGE. It checks the Buchungsstapel line by line, of the Kontenbeschriftungen only the header.
"""
import csv
import json
import unicodedata
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from .export_saft import kurz
from .export_z3 import beleg_zu
from .jahresbuch import _netto, titel, vergleichen

ORDNER = "DATEV"
BESCHRIFTUNGEN = "EXTF_Kontenbeschriftungen.csv"
VORTRAG = "9000000"
ANFANG = "AB"
LAENGE = 7
SPALTEN = [
    "Umsatz (ohne Soll/Haben-Kz)", "Soll/Haben-Kennzeichen", "WKZ Umsatz", "Kurs", "Basis-Umsatz", "WKZ Basis-Umsatz", "Konto", "Gegenkonto (ohne BU-Schlüssel)",
    "BU-Schlüssel", "Belegdatum", "Belegfeld 1", "Belegfeld 2", "Skonto", "Buchungstext", "Postensperre", "Diverse Adressnummer", "Geschäftspartnerbank",
    "Sachverhalt", "Zinssperre", "Beleglink", *(f"Beleginfo - {x} {i}" for i in range(1, 9) for x in ("Art", "Inhalt")), "KOST1 - Kostenstelle", "KOST2 - Kostenstelle",
    "Kost-Menge", "EU-Land u. UStID (Bestimmung)", "EU-Steuersatz (Bestimmung)", "Abw. Versteuerungsart", "Sachverhalt L+L", "Funktionsergänzung L+L",
    "BU 49 Hauptfunktionstyp", "BU 49 Hauptfunktionsnummer", "BU 49 Funktionsergänzung",
    *(f"Zusatzinformation{x} {i}" for i in range(1, 21) for x in (" - Art", "- Inhalt")), "Stück", "Gewicht", "Zahlweise", "Forderungsart", "Veranlagungsjahr",
    "Zugeordnete Fälligkeit", "Skontotyp", "Auftragsnummer", "Buchungstyp", "USt-Schlüssel (Anzahlungen)", "EU-Land (Anzahlungen)", "Sachverhalt L+L (Anzahlungen)",
    "EU-Steuersatz (Anzahlungen)", "Erlöskonto (Anzahlungen)", "Herkunft-Kz", "Buchungs GUID", "KOST-Datum", "SEPA-Mandatsreferenz", "Skontosperre",
    "Gesellschaftername", "Beteiligtennummer", "Identifikationsnummer", "Zeichnernummer", "Postensperre bis", "Bezeichnung SoBil-Sachverhalt",
    "Kennzeichen SoBil-Buchung", "Festschreibung", "Leistungsdatum", "Datum Zuord. Steuerperiode", "Fälligkeit", "Generalumkehr (GU)", "Steuersatz", "Land",
    "Abrechnungsreferenz", "BVV-Position", "EU-Land u. UStID (Ursprung)", "EU-Steuersatz (Ursprung)", "Abw. Skontokonto"]
UMSATZ, KENNZEICHEN, WAEHRUNG, KONTO, GEGENKONTO, TAG, BELEG, TEXT, INFO = (SPALTEN.index(x) for x in (
    "Umsatz (ohne Soll/Haben-Kz)", "Soll/Haben-Kennzeichen", "WKZ Umsatz", "Konto", "Gegenkonto (ohne BU-Schlüssel)", "Belegdatum", "Belegfeld 1", "Buchungstext",
    "Beleginfo - Art 1"))
MEHR = {"ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ı": "i", "−": "-"}      # letters that are not another one with a mark
HOECHSTENS = 99_999                                                     # bookings in one file


def _ansi(t: str) -> str:
    """The text in the characters of Windows-1252: a letter it lacks loses its marks, any other sign becomes a question mark."""
    def zeichen(c):
        for x in (c, MEHR.get(c, ""), "".join(y for y in unicodedata.normalize("NFKD", c) if not unicodedata.combining(y))):
            if x and x.encode("cp1252", "ignore").decode("cp1252") == x:
                return x
        return "?"
    return "".join(map(zeichen, t))


def _q(t: str, laenge: int) -> str:
    return '"' + kurz(_ansi(kurz(t, laenge)), laenge).replace('"', '""') + '"'


def _kopf(kategorie: int, name: str, version: int, heute: date, jahr: int | None, bezeichnung: str) -> str:
    beginn = jahr or heute.year
    felder = ['"EXTF"', "700", str(kategorie), f'"{name}"', str(version), f"{heute:%Y%m%d}000000000", "", '""', '"PyTaxDE"', '""', "1001", "1",
              f"{beginn}0101", str(LAENGE), f"{jahr}0101" if jahr else "", f"{jahr}1231" if jahr else "", _q(bezeichnung, 30), '""', "1" if jahr else "",
              "0" if jahr else "", "0" if jahr else "", '"EUR"' if jahr else "", "", '""', "", "", '""', "", "", '""', '""']
    return ";".join(felder)


def paare(zeilen: list) -> list:
    """An entry as bookings of two accounts: [(debit account, credit account, amount)]."""
    netto = _netto(zeilen)
    soll, haben = [[k, v] for k, v in netto.items() if v > 0], [[k, -v] for k, v in netto.items() if v < 0]
    out = []
    while soll and haben:
        v = min(soll[0][1], haben[0][1])
        out.append((soll[0][0], haben[0][0], v))
        for x in (soll, haben):
            x[0][1] -= v
            if not x[0][1]:
                x.pop(0)
    return out


def _buchung(soll: str, haben: str, betrag: D, tag: date, beleg: str, text: str, infos=()) -> str:
    z = [""] * len(SPALTEN)
    z[UMSATZ], z[KENNZEICHEN], z[WAEHRUNG], z[KONTO], z[GEGENKONTO] = f"{betrag:.2f}".replace(".", ","), '"S"', '"EUR"', soll, haben
    z[TAG], z[BELEG], z[TEXT] = f"{tag:%d%m}", f'"{beleg}"', _q(text, 60)
    for i, (art, inhalt) in enumerate(infos):
        z[INFO + 2 * i], z[INFO + 2 * i + 1] = _q(art, 20), _q(inhalt, 210)
    return ";".join(z)


def _datei(jahr: int) -> str:
    return f"EXTF_Buchungsstapel_{jahr}.csv"


def texte(b, liste: list, nummer: dict, heute: date) -> dict:
    out = {}
    for j in liste:
        z = [_kopf(21, "Buchungsstapel", 13, heute, j.jahr, f"Haushalt {j.jahr}"), ";".join(SPALTEN)]
        for k, v in sorted(j.anfang.items()):
            soll, haben = (nummer[k], VORTRAG) if v > 0 else (VORTRAG, nummer[k])
            z.append(_buchung(soll, haben, abs(v), date(j.jahr, 1, 1), ANFANG, "Anfangsbestand"))
        for n, s in j.saetze:
            infos = [(a, w) for a, w in (("Datei", s.angaben.get("datei")), ("Beleg", beleg_zu(s, j.belege)), ("Vertrag", s.angaben.get("vertrag")),
                                         ("Regel", s.angaben.get("regel")), ("Stand", "offen" if s.offen else "")) if w]
            z += [_buchung(nummer[soll], nummer[haben], v, s.datum, str(n), titel(s), infos) for soll, haben, v in paare(s.zeilen)]
        out[_datei(j.jahr)] = "\r\n".join([*z, ""]).encode("cp1252")
    konten = sorted({nummer[k]: k for j in liste for k in j.konten()}.items())
    z = [_kopf(20, "Kontenbeschriftungen", 3, heute, None, "Haushalt"), "Konto;Kontenbeschriftung;SprachId;Kontenbeschriftung lang", f'{VORTRAG};"Saldenvorträge";"de-DE";"Saldenvorträge"']
    z += [f'{n};{_q(b.namen.get(k, k[-1]), 40)};"de-DE";{_q(":".join(k), 300)}' for n, k in konten]
    out[BESCHRIFTUNGEN] = "\r\n".join([*z, ""]).encode("cp1252")
    return out


def pruefen(ordner: Path, liste: list, nummer: dict) -> list:
    """Every file read back and compared with the books: per entry what every account moves by."""
    def lesen(name):
        with (ordner / name).open(encoding="cp1252", newline="") as f:
            return list(csv.reader(f, delimiter=";"))
    out, beschriftet = [], {z[0] for z in lesen(BESCHRIFTUNGEN)[2:]}
    for j in liste:
        kopf, spalten, *zeilen = lesen(_datei(j.jahr))
        if len(kopf) != 31 or spalten != SPALTEN or any(len(z) != len(SPALTEN) for z in zeilen):
            out.append(f"{j.jahr}: die Spalten sind nicht die des Standards")
            continue
        if len(zeilen) > HOECHSTENS:
            out.append(f"{j.jahr}: {len(zeilen)} Buchungen, DATEV nimmt höchstens {HOECHSTENS}")
        anfang, saetze = [], {}
        for z in zeilen:
            v = D(z[UMSATZ].replace(",", ".")) * (1 if z[KENNZEICHEN] == "S" else -1)
            tag = date(int(kopf[12][:4]), int(z[TAG][2:]), int(z[TAG][:2]))
            ziel = anfang if z[BELEG] == ANFANG else saetze.setdefault(int(z[BELEG]), (tag, []))[1]
            ziel += [(z[KONTO], v), (z[GEGENKONTO], -v)]
        vortrag = _netto(anfang)
        if rest := vortrag.pop(VORTRAG, 0):
            out.append(f"{j.jahr}: die Saldenvorträge ergeben {rest} statt 0 €")
        out += vergleichen(j, vortrag, saetze, konto=nummer.get)
        out += [f"{j.jahr}: Konto {k} ohne Beschriftung" for k in sorted({k for z in zeilen for k in (z[KONTO], z[GEGENKONTO])} - beschriftet)]
    return out


# header-category-unchecked: the validator says of the Kontenbeschriftungen that it knows only their header
_NODE = """
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
const [modul, ...dateien] = process.argv.slice(1);
const x = await import(pathToFileURL(modul));
const out = dateien.flatMap((d) => x.validateExtf(x.decodeBytes(readFileSync(d))).findings
  .filter((f) => f.code !== "header-category-unchecked").map((f) => [d, f.line ?? 0, x.formatFinding(f, "de")]));
console.log(JSON.stringify(out));
"""


def programm(ordner: Path, daneben: Path, b, liste: list) -> list:
    from .export import lauf, skript, werkzeug
    node, modul, zeilen = werkzeug("node"), skript("datev-extf/dist/index.js"), None
    if node and modul:
        code, z = lauf([node, "--input-type=module", "-e", _NODE, "--", str(modul), *(str(ordner / n) for n in (*(_datei(j.jahr) for j in liste), BESCHRIFTUNGEN))])
        zeilen = (z or [f"Exit {code}"]) if code else [f"{Path(d).name}, Zeile {n}: {t if isinstance(t, str) else json.dumps(t, ensure_ascii=False)}" for d, n, t in json.loads(z[-1])]
    return [("datev-extf", "Regeln des DATEV-Formats", zeilen)]
