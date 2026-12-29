# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books and the returns as a German tax auditor takes data over (GoBD, "Z3"): tables, and index.xml that says what is in them.

`index.xml` follows the tax administration's Beschreibungsstandard für die Datenträgerüberlassung (version 1.5 of September
2004, gdpdu-01-09-2004.dtd); an auditor's program such as IDEA reads it and loads the tables by itself. A household need not
keep such books. But this way they can be looked through with the same tool, and no other program has to be trusted.

    Konten.csv      every account: its path, its name in the YAML file, its root (Vermögen, Schulden, Ausgaben ...)
    Journal.csv     every entry, one line per account: number, day, account, amount (debit +, credit -), text, where it
                    comes from, the receipt; the lines of one number add up to 0
    Salden.csv      per year and account: at its start, debit, credit, at its end
    Steuer.csv      per year the items of the return: form, item, amount, how it was reckoned, the receipts

The tables are UTF-8, separated by semicolons, with a decimal comma and no thousands separator, and have no line of
headings: the standard puts the names into index.xml. The file gdpdu-01-09-2004.dtd belongs beside it. It is not part of
PyTaxDE; put it beside Steuererklärungen.json once and it is copied along.
"""
import csv
import io
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from xml.sax.saxutils import escape

from .belegquote import dateien
from .buchfuehrung import AUSGABEN, EINNAHMEN, NULL, Buecher

ORDNER = "Z3"
DTD = "gdpdu-01-09-2004.dtd"
TEXT, TAG, ZAHL, GELD = "text", "tag", "zahl", "geld"
# table -> (what it is, its columns: (name, kind, what it is), how many of them are the key, {column: table it refers to})
TABELLEN = {
    "Konten": ("Alle Konten der Buchführung", [
        ("Konto", TEXT, "Pfad des Kontos"), ("Bezeichnung", TEXT, "Name des Kontos"), ("Art", TEXT, "Vermögen, Schulden, Eigenkapital, Einnahmen oder Ausgaben")],
        1, {}),
    "Journal": ("Alle Buchungssätze, je Konto eine Zeile; die Zeilen einer Nummer ergeben 0", [
        ("Nummer", ZAHL, "Nummer des Buchungssatzes"), ("Zeile", ZAHL, "Zeile im Buchungssatz"), ("Datum", TAG, "Buchungstag"), ("Konto", TEXT, "Konto"),
        ("Betrag", GELD, "Soll positiv, Haben negativ, in Euro"), ("Text", TEXT, "Empfänger und Buchungstext"), ("Zweck", TEXT, "Verwendungszweck"),
        ("Quelle", TEXT, "Datei, aus der die Buchung stammt"), ("Beleg", TEXT, "Beleg zu dieser Buchung"), ("Offen", TEXT, "ja: errechnet, durch keine Buchung erklärt")],
        2, {"Konto": "Konten"}),
    "Salden": ("Summen und Salden je Jahr und Konto", [
        ("Jahr", ZAHL, "Kalenderjahr"), ("Konto", TEXT, "Konto"), ("Anfang", GELD, "Saldo am 1. Januar, bei Einnahmen und Ausgaben 0"), ("Soll", GELD, "Summe Soll"),
        ("Haben", GELD, "Summe Haben"), ("Ende", GELD, "Saldo am Jahresende")], 2, {"Konto": "Konten"}),
    "Steuer": ("Posten der Einkommensteuererklärungen", [
        ("Jahr", ZAHL, "Veranlagungszeitraum"), ("Nummer", ZAHL, "Nummer im Jahr"), ("Anlage", TEXT, "Anlage und Abschnitt"), ("Posten", TEXT, "Bezeichnung"),
        ("Betrag", GELD, "Betrag in Euro"), ("Eintrag", ZAHL, "so eingetragen, in vollen Euro"), ("Rechnung", TEXT, "wie der Betrag entstanden ist"), ("Belege", TEXT, "Dateien")],
        2, {}),
}


def _konto(k: tuple) -> str:
    return ":".join(k)


def nummeriert(b: Buecher) -> list:
    """[(number, entry)]: the same number in every export and for every choice of years."""
    return list(enumerate(sorted(b.saetze, key=lambda s: s.datum), 1))


def belege_je_buchung(daten: dict) -> dict:
    out = {}
    for block in daten["erklaerungen"].values():
        for x in ((block.get("anzeige") or {}).get("haushalt") or {}).get("buchungen") or []:
            if x.get("belege"):
                out[x["datum"], x["betrag"], x["text"], x["datei"]] = ", ".join(x["belege"])
    return out


def beleg_zu(s, belege: dict) -> str:
    return next((belege[k] for _, v in s.zeilen if (k := (s.datum.isoformat(), v, s.text, s.angaben.get("datei", ""))) in belege), "")


def _journal(b: Buecher, belege: dict, jahre) -> list:
    out = []
    for n, s in nummeriert(b):
        if jahre and s.datum.year not in jahre:
            continue
        datei = s.angaben.get("datei", "")
        beleg = beleg_zu(s, belege)
        out += [(n, i, s.datum, _konto(k), v, s.text, s.zweck, datei, beleg, "ja" if s.offen else "") for i, (k, v) in enumerate(s.zeilen, 1)]
    return out


def _salden(b: Buecher, jahre) -> list:
    out, stand = [], {}
    for j in sorted({s.datum.year for s in b.saetze}):
        soll, haben = {}, {}
        for s in b.saetze:
            if s.datum.year == j:
                for k, v in s.zeilen:
                    z = soll if v > 0 else haben
                    z[k] = z.get(k, NULL) + abs(v)
        for k in sorted({*stand, *soll, *haben}):
            anfang = NULL if k[0] in (EINNAHMEN, AUSGABEN) else stand.get(k, NULL)
            stand[k] = ende = anfang + soll.get(k, NULL) - haben.get(k, NULL)
            if (not jahre or j in jahre) and (anfang or ende or k in soll or k in haben):
                out.append((j, _konto(k), anfang, soll.get(k, NULL), haben.get(k, NULL), ende))
    return out


def _steuer(daten: dict, jahre) -> list:
    out = []
    for block in daten["erklaerungen"].values():
        a = block.get("anzeige") or {}
        if not a.get("abschnitte") or jahre and a["jahr"] not in jahre:
            continue
        posten = [(s["titel"], p) for s in a["abschnitte"] for p in s["posten"]]
        out += [(a["jahr"], i, titel, p["bezeichnung"], D(str(p["exakt"] or 0)), p["eintrag"] or 0, p["rechnung"], ", ".join(dateien(p)))
                for i, (titel, p) in enumerate(posten, 1)]
    return out


def tabellen(daten: dict, b: Buecher, jahre=()) -> dict:
    """{table: its rows}, of `jahre` or of all. Accounts only as far as the other tables name them."""
    journal, salden = _journal(b, belege_je_buchung(daten), jahre), _salden(b, jahre)
    konten = sorted({z[3] for z in journal} | {z[1] for z in salden})
    namen = {_konto(k): n for k, n in b.namen.items()}
    return {"Konten": [(k, namen.get(k, k.rsplit(":", 1)[-1]), k.split(":")[0]) for k in konten], "Journal": journal, "Salden": salden,
            "Steuer": _steuer(daten, jahre)}


# ------------------------------------------------------------------ writing
def _feld(wert, art: str) -> str:
    if art == GELD:
        return f"{wert:.2f}".replace(".", ",")
    if art == TAG:
        return f"{wert:%d.%m.%Y}"
    return str(wert) if art == ZAHL else " ".join(str(wert or "").split())


def _csv(name: str, zeilen: list) -> str:
    arten = [art for _, art, _ in TABELLEN[name][1]]
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    w.writerows([_feld(x, art) for x, art in zip(z, arten)] for z in zeilen)
    return out.getvalue()


def _index(zeilen: dict, von: date, bis: date) -> str:
    def spalte(name, art, was, schluessel):
        element = "VariablePrimaryKey" if schluessel else "VariableColumn"
        typ = {TEXT: "<AlphaNumeric/>", TAG: "<Date><Format>DD.MM.YYYY</Format></Date>", ZAHL: "<Numeric/>", GELD: "<Numeric><Accuracy>2</Accuracy></Numeric>"}[art]
        return f"          <{element}><Name>{name}</Name><Description>{escape(was)}</Description>{typ}</{element}>"
    out = ['<?xml version="1.0" encoding="UTF-8"?>', f'<!DOCTYPE DataSet SYSTEM "{DTD}">', "<DataSet>", "  <Version>1.0</Version>",
           "  <DataSupplier><Name>Haushalt</Name><Location></Location><Comment>geschrieben von PyTaxDE, Einnahmen, Ausgaben und Vermögen eines Haushalts"
           "</Comment></DataSupplier>", "  <Media>", "    <Name>Datenträger 1</Name>"]
    for name in zeilen:
        was, spalten, schluessel, verweise = TABELLEN[name]
        out += ["    <Table>", f"      <URL>{name}.csv</URL>", f"      <Name>{name}</Name>", f"      <Description>{escape(was)}</Description>",
                f"      <Validity><Range><From>{von:%d.%m.%Y}</From><To>{bis:%d.%m.%Y}</To></Range><Format>DD.MM.YYYY</Format></Validity>",
                "      <UTF8/>", "      <DecimalSymbol>,</DecimalSymbol>", "      <DigitGroupingSymbol>.</DigitGroupingSymbol>", "      <VariableLength>",
                "          <ColumnDelimiter>;</ColumnDelimiter>", "          <RecordDelimiter>&#13;&#10;</RecordDelimiter>", "          <TextEncapsulator>\"</TextEncapsulator>"]
        out += [spalte(*s, i < schluessel) for i, s in enumerate(spalten)]
        out += [f"          <ForeignKey><Name>{s}</Name><References>{t}</References></ForeignKey>" for s, t in verweise.items()]
        out += ["      </VariableLength>", "    </Table>"]
    return "\n".join([*out, "  </Media>", "</DataSet>", ""])


def texte(daten: dict, b: Buecher, jahre=()) -> dict:
    """File name -> text; an empty table is left out, the standard knows none."""
    zeilen = {n: z for n, z in tabellen(daten, b, jahre).items() if z}
    tage = [z[2] for z in zeilen.get("Journal", [])]
    if not tage:
        return {}
    return {"index.xml": _index(zeilen, min(tage), max(tage)), **{f"{n}.csv": _csv(n, z) for n, z in zeilen.items()}}


# ------------------------------------------------------------------ reading it back and checking
def lesen(ordner: Path) -> dict:
    """{table: [{column: value}]} as index.xml describes it -- by the file alone, as an auditor's program does."""
    from xml.etree import ElementTree
    out = {}
    for t in ElementTree.fromstring((ordner / "index.xml").read_text(encoding="utf-8")).iter("Table"):
        v = t.find("VariableLength")
        spalten = [(s.find("Name").text, s.find("Numeric") is not None, s.find("Date") is not None) for s in v if s.tag in ("VariablePrimaryKey", "VariableColumn")]
        trenner, ende, text = (v.find(n).text for n in ("ColumnDelimiter", "RecordDelimiter", "TextEncapsulator"))
        komma = t.find("DecimalSymbol").text
        inhalt = (ordner / t.find("URL").text).read_bytes().decode("utf-8")
        if not inhalt.endswith(ende):
            raise ValueError(f"{t.find('URL').text}: die letzte Zeile ist nicht abgeschlossen")
        zeilen = []
        for z in csv.reader(io.StringIO(inhalt, newline=""), delimiter=trenner, quotechar=text):
            if len(z) != len(spalten):
                raise ValueError(f"{t.find('URL').text}: {len(z)} statt {len(spalten)} Spalten: {z}")
            zeilen.append({n: D(x.replace(komma, ".")) if zahl else date(int(x[6:]), int(x[3:5]), int(x[:2])) if tag else x for (n, zahl, tag), x in zip(spalten, z)})
        out[t.find("Name").text] = zeilen
    return out


def pruefen(t: dict) -> list:
    """What an auditor tries first on the tables read back: entries that add up, accounts that exist, balances that follow."""
    out, saetze, bewegung = [], {}, {}
    konten = {z["Konto"] for z in t.get("Konten", [])}
    for z in t.get("Journal", []):
        saetze[z["Nummer"]] = saetze.get(z["Nummer"], NULL) + z["Betrag"]
        k = int(z["Datum"].year), z["Konto"]
        bewegung[k] = bewegung.get(k, NULL) + z["Betrag"]
    out += [f"Journal: Buchungssatz {n} geht nicht auf, {s} €" for n, s in saetze.items() if s]
    out += [f"{name}: Konto {k} fehlt in Konten" for name in ("Journal", "Salden") for k in sorted({z["Konto"] for z in t.get(name, [])} - konten)]
    ende = {}
    for z in t.get("Salden", []):
        j, k = int(z["Jahr"]), z["Konto"]
        if z["Anfang"] + z["Soll"] - z["Haben"] != z["Ende"] or z["Soll"] - z["Haben"] != bewegung.get((j, k), NULL):
            out.append(f"Salden {j} {k}: passt nicht zum Journal")
        if (vor := ende.get((j - 1, k))) is not None and vor != z["Anfang"] and not k.startswith((EINNAHMEN, AUSGABEN)):
            out.append(f"Salden {j} {k}: beginnt mit {z['Anfang']} statt {vor} €")
        ende[j, k] = z["Ende"]
    return out
