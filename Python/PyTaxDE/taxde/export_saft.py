# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books as a Standard Audit File - Tax (SAF-T) version 2.00 of the OECD, one XML file per year.

SAF-T is what the OECD proposes to all countries, the counterpart of taxde/export_z3.py: the chart of accounts with opening and
closing balances, and every entry with its lines. Germany does not ask for it; countries that do use variants of their own. So this
is a file that programs and people elsewhere can read, and one more independent check of the books, but nothing to file.

    2025.xml    Header                  who wrote it, the days it covers
                GeneralLedgerAccounts   every account in use: its path, its name, what it held at the start and at the end
                GeneralLedgerEntries    AUSZUG: entries read from a statement, ANGABE: those from a stated value. An entry has the
                                        number it has in Journal.csv of --z3; an entry nothing explains is of the type "offen".
                                        Analysis holds what the standard has no field for: DATEI, BELEG, VERTRAG, REGEL

The standard wants amounts without a sign, on the debit or on the credit side, and opening balances that add up. So what earlier years
earned and spent stands in the account Eigenkapital:Ergebnis-Vorjahre. Its types of account are Asset, Liability, Sale and Expense:
equity goes with the liabilities.

STRUKTUR below is the part of the schema used here, after the OECD's Guidance for the Standard Audit File - Tax, version 2.0 (April
2010), appendix B. `pruefen` holds a file against it. The schema itself is not part of PyTaxDE: put it beside Steuererklärungen.json
once, and it is asked too, if lxml is installed (Arelle brings it along). Luxembourg's FAIA_v_2.01_full.xsd does as well: it has the
OECD's namespace and the same structure in this part.
"""
import hashlib
import re
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from .buchfuehrung import AKTIVA, AUSGABEN, EINNAHMEN, KAPITAL, NULL, SCHULDEN, Buecher
from .export_z3 import beleg_zu, belege_je_buchung, nummeriert

ORDNER = "SAF-T"
NS = "urn:OECD:StandardAuditFile-Taxation/2.00"
SCHEMATA = ("SAF-T_Schema_v_2.00.xsd", "FAIA_v_2.01_full.xsd")
VORJAHRE = (KAPITAL, "Ergebnis-Vorjahre")
ART = {AKTIVA: "Asset", SCHULDEN: "Liability", KAPITAL: "Liability", EINNAHMEN: "Sale", AUSGABEN: "Expense"}
AUSZUG, ANGABE = "AUSZUG", "ANGABE"
FEHLT = "nicht angegeben"                        # the standard asks for an address and a telephone; a household keeps them to itself

CODE, KURZ, MITTEL, MITTEL2, LANG = 9, 18, 35, 70, 256      # the lengths of the standard's five kinds of text
GELD, TAG, ZAHL = "geld", "tag", "zahl"
# element -> its children in their order: (name, how often: "1", "?", "+", "*", what is in it: a length, a kind, or None for children)
_KONTAKT = [("ContactPerson", "1", None), ("Telephone", "1", KURZ)]
STRUKTUR = {
    "AuditFile": [("Header", "1", None), ("MasterFiles", "?", None), ("GeneralLedgerEntries", "?", None)],
    "Header": [("AuditFileVersion", "1", CODE), ("AuditFileCountry", "1", 2), ("AuditFileDateCreated", "1", TAG), ("SoftwareCompanyName", "1", MITTEL2),
               ("SoftwareID", "1", LANG), ("SoftwareVersion", "1", KURZ), ("Company", "1", None), ("DefaultCurrencyCode", "1", 3),
               ("SelectionCriteria", "?", None), ("HeaderComment", "?", LANG), ("TaxAccountingBasis", "1", KURZ)],
    "Company": [("RegistrationNumber", "1", MITTEL), ("Name", "1", MITTEL2), ("Address", "+", None), ("Contact", "+", None)],
    "Address": [("City", "1", MITTEL), ("PostalCode", "1", KURZ), ("Country", "?", 2)],
    "Contact": _KONTAKT,
    "ContactPerson": [("FirstName", "1", MITTEL), ("LastName", "1", MITTEL2)],
    "SelectionCriteria": [("SelectionStartDate", "1", TAG), ("SelectionEndDate", "1", TAG)],
    "MasterFiles": [("GeneralLedgerAccounts", "?", None)],
    "GeneralLedgerAccounts": [("Account", "+", None)],
    "Account": [("AccountID", "1", MITTEL2), ("AccountDescription", "1", LANG), ("GroupingCategory", "?", MITTEL), ("GroupingCode", "?", MITTEL),
                ("AccountType", "1", KURZ), ("OpeningDebitBalance|OpeningCreditBalance", "1", GELD), ("ClosingDebitBalance|ClosingCreditBalance", "1", GELD)],
    "GeneralLedgerEntries": [("NumberOfEntries", "1", ZAHL), ("TotalDebit", "1", GELD), ("TotalCredit", "1", GELD), ("Journal", "*", None)],
    "Journal": [("JournalID", "1", KURZ), ("Description", "1", LANG), ("Type", "1", CODE), ("Transaction", "*", None)],
    "Transaction": [("TransactionID", "1", MITTEL2), ("Period", "1", ZAHL), ("PeriodYear", "1", ZAHL), ("TransactionDate", "1", TAG), ("TransactionType", "?", KURZ),
                    ("Description", "1", LANG), ("SystemEntryDate", "1", TAG), ("GLPostingDate", "1", TAG), ("Line", "+", None)],
    "Line": [("RecordID", "1", KURZ), ("AccountID", "1", MITTEL2), ("Analysis", "*", None), ("Description", "1", LANG), ("DebitAmount|CreditAmount", "1", None)],
    "Analysis": [("AnalysisType", "1", CODE), ("AnalysisID", "1", LANG)],
    "DebitAmount": [("Amount", "1", GELD)],
    "CreditAmount": [("Amount", "1", GELD)],
}


# ------------------------------------------------------------------ writing
def _text(wert, laenge: int) -> str:
    """One line, without what XML does not allow, no longer than the standard's field."""
    t = " ".join(re.sub(r"[^\t\n\r\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]", " ", str(wert or "")).split())
    return t if len(t) <= laenge else t[:laenge - 1].rstrip() + "…"


def konto_id(k: tuple) -> str:
    """The account's path; one longer than the field ends in a checksum, so that no two become the same."""
    pfad = ":".join(k)
    return pfad if len(pfad) <= MITTEL2 else f"{pfad[:MITTEL2 - 9]}~{hashlib.sha256(pfad.encode()).hexdigest()[:8]}"


class _Schreiber:
    def __init__(self):
        self.zeilen, self.tiefe = ['<?xml version="1.0" encoding="UTF-8"?>', "<!-- geschrieben von PyTaxDE, nicht von Hand ändern -->"], 0

    def auf(self, name: str, attribute: str = ""):
        self.zeilen.append(f"{' ' * self.tiefe}<{name}{attribute}>")
        self.tiefe += 1

    def zu(self, name: str):
        self.tiefe -= 1
        self.zeilen.append(f"{' ' * self.tiefe}</{name}>")

    def feld(self, name: str, wert):
        self.zeilen.append(f"{' ' * self.tiefe}<{name}>{escape(str(wert))}</{name}>")

    def seite(self, vor: str, wert: D, nach: str = ""):
        """An amount on its side; nothing at all is a debit of 0."""
        self.feld(f"{vor}{'Debit' if wert >= 0 else 'Credit'}{nach}", f"{abs(wert):.2f}")


def eroeffnung(b: Buecher, jahr: int) -> dict:
    """What every account holds as the year begins; income and spending of the years before are in one account of their own."""
    out = {}
    for k, v in b.stand(date(jahr - 1, 12, 31)).items():
        k = VORJAHRE if k[0] in (EINNAHMEN, AUSGABEN) else k
        out[k] = out.get(k, NULL) + v
    return {k: v for k, v in out.items() if v}


def _kopf(x: _Schreiber, jahr: int, heute: date):
    x.auf("Header")
    for n, w in (("AuditFileVersion", "2.00"), ("AuditFileCountry", "DE"), ("AuditFileDateCreated", heute.isoformat()), ("SoftwareCompanyName", "BroomCabinet"),
                 ("SoftwareID", "PyTaxDE"), ("SoftwareVersion", FEHLT)):
        x.feld(n, w)
    x.auf("Company")
    x.feld("RegistrationNumber", FEHLT)
    x.feld("Name", "Haushalt")
    x.auf("Address")
    for n, w in (("City", FEHLT), ("PostalCode", FEHLT), ("Country", "DE")):
        x.feld(n, w)
    x.zu("Address")
    x.auf("Contact")
    x.auf("ContactPerson")
    x.feld("FirstName", FEHLT)
    x.feld("LastName", FEHLT)
    x.zu("ContactPerson")
    x.feld("Telephone", FEHLT)
    x.zu("Contact")
    x.zu("Company")
    x.feld("DefaultCurrencyCode", "EUR")
    x.auf("SelectionCriteria")
    x.feld("SelectionStartDate", f"{jahr}-01-01")
    x.feld("SelectionEndDate", f"{jahr}-12-31")
    x.zu("SelectionCriteria")
    x.feld("HeaderComment", "Einnahmen, Ausgaben und Vermögen eines Haushalts, keine Buchführung eines Unternehmens")
    x.feld("TaxAccountingBasis", "Cash Accounting")
    x.zu("Header")


def _saft(b: Buecher, jahr: int, saetze: list, belege: dict, heute: date) -> str:
    x = _Schreiber()
    x.auf("AuditFile", f' xmlns="{NS}"')
    _kopf(x, jahr, heute)
    anfang, bewegung = eroeffnung(b, jahr), {}
    for _, s in saetze:
        for k, v in s.zeilen:
            bewegung[k] = bewegung.get(k, NULL) + v
    x.auf("MasterFiles")
    x.auf("GeneralLedgerAccounts")
    for k in sorted({*anfang, *bewegung}):
        x.auf("Account")
        x.feld("AccountID", konto_id(k))
        x.feld("AccountDescription", _text(b.namen.get(k, k[-1]), LANG))
        x.feld("GroupingCategory", k[0])
        x.feld("GroupingCode", _text(k[1], MITTEL))
        x.feld("AccountType", ART[k[0]])
        x.seite("Opening", anfang.get(k, NULL), "Balance")
        x.seite("Closing", anfang.get(k, NULL) + bewegung.get(k, NULL), "Balance")
        x.zu("Account")
    x.zu("GeneralLedgerAccounts")
    x.zu("MasterFiles")
    x.auf("GeneralLedgerEntries")
    x.feld("NumberOfEntries", len(saetze))
    x.feld("TotalDebit", f"{sum((v for _, s in saetze for _, v in s.zeilen if v > 0), NULL):.2f}")
    x.feld("TotalCredit", f"{-sum((v for _, s in saetze for _, v in s.zeilen if v < 0), NULL):.2f}")
    for journal, was in ((AUSZUG, "Buchungen aus Kontoauszügen"), (ANGABE, "aus angegebenen Werten und Ständen errechnet")):
        teil = [(n, s) for n, s in saetze if (AUSZUG if s.angaben.get("datei") else ANGABE) == journal]
        if not teil:
            continue
        x.auf("Journal")
        x.feld("JournalID", journal)
        x.feld("Description", was)
        x.feld("Type", journal)
        for n, s in teil:
            _satz(x, n, s, belege)
        x.zu("Journal")
    x.zu("GeneralLedgerEntries")
    x.zu("AuditFile")
    return "\n".join([*x.zeilen, ""])


def _satz(x: _Schreiber, nummer: int, s, belege: dict):
    text = _text(s.text, LANG) or "ohne Text"
    x.auf("Transaction")
    for n, w in (("TransactionID", nummer), ("Period", s.datum.month), ("PeriodYear", s.datum.year), ("TransactionDate", s.datum.isoformat()),
                 ("TransactionType", "offen" if s.offen else "normal"), ("Description", text), ("SystemEntryDate", s.datum.isoformat()),
                 ("GLPostingDate", s.datum.isoformat())):
        x.feld(n, w)
    zusatz = [("DATEI", s.angaben.get("datei")), ("BELEG", beleg_zu(s, belege)), ("VERTRAG", s.angaben.get("vertrag")), ("REGEL", s.angaben.get("regel"))]
    for i, (k, v) in enumerate(s.zeilen, 1):
        x.auf("Line")
        x.feld("RecordID", i)
        x.feld("AccountID", konto_id(k))
        for art, w in zusatz if i == 1 else ():
            if w:
                x.auf("Analysis")
                x.feld("AnalysisType", art)
                x.feld("AnalysisID", _text(w, LANG))
                x.zu("Analysis")
        x.feld("Description", _text(s.zweck, LANG) or text)
        seite = "DebitAmount" if v > 0 else "CreditAmount"
        x.auf(seite)
        x.feld("Amount", f"{abs(v):.2f}")
        x.zu(seite)
        x.zu("Line")
    x.zu("Transaction")


def texte(daten: dict, b: Buecher, jahre=(), heute: date | None = None) -> dict:
    """File name -> text, one file per year of the books. What was there before the first year is its opening balance."""
    belege, je_jahr = belege_je_buchung(daten), {}
    for n, s in nummeriert(b):
        je_jahr.setdefault(s.datum.year, []).append((n, s))
    return {f"{j}.xml": _saft(b, j, je_jahr.get(j, []), belege, heute or date.today())
            for j in sorted(b.jahre) if (not jahre or j in jahre) and (je_jahr.get(j) or eroeffnung(b, j))}


# ------------------------------------------------------------------ reading it back and checking
def _name(e) -> str:
    return e.tag.removeprefix(f"{{{NS}}}")


def _inhalt(e, art, wo: str) -> list:
    t = e.text or ""
    if art == GELD:
        gut = re.fullmatch(r"\d{1,16}\.\d\d", t)
    elif art == TAG:
        gut = re.fullmatch(r"\d{4}-\d\d-\d\d", t)
    elif art == ZAHL:
        gut = re.fullmatch(r"\d+", t)
    else:
        gut = t.strip() and (len(t) == art if art in (2, 3) else len(t) <= art)
    return [] if gut and not len(e) else [f"{wo}: „{t[:40]}“ passt nicht zum Standard"]


def struktur(e, wo: str = "") -> list:
    """Where an element and all below it differ from STRUKTUR: a wrong name or order, one missing, a text too long."""
    name = _name(e)
    wo = f"{wo}/{name}"
    out, kinder, i = [], list(e), 0
    for namen, wie_oft, art in STRUKTUR[name]:
        n = 0
        while i < len(kinder) and _name(kinder[i]) in namen.split("|") and (n == 0 or wie_oft in "+*"):
            out += struktur(kinder[i], wo) if art is None else _inhalt(kinder[i], art, f"{wo}/{_name(kinder[i])}")
            i, n = i + 1, n + 1
        if n == 0 and wie_oft in "1+":
            out.append(f"{wo}: {namen} fehlt")
    if i < len(kinder):
        out.append(f"{wo}: {_name(kinder[i])} steht nicht an der richtigen Stelle")
    return out


def _seite(e, vor: str, nach: str) -> D:
    soll, haben = e.find(f"{{{NS}}}{vor}Debit{nach}"), e.find(f"{{{NS}}}{vor}Credit{nach}")
    return D(soll.text) if soll is not None else -D(haben.text)


def lesen(datei: Path) -> dict:
    """A file as it is: its accounts {id: (opening, closing)}, its entries [(number, day, open?, [(account, amount)])], its totals."""
    wurzel = ElementTree.fromstring(datei.read_bytes())
    n = {"s": NS}
    if fehler := struktur(wurzel):
        return {"struktur": fehler}
    konten = [(k.find("s:AccountID", n).text, _seite(k, "Opening", "Balance"), _seite(k, "Closing", "Balance")) for k in wurzel.iterfind(".//s:Account", n)]
    saetze = []
    for t in wurzel.iterfind(".//s:Transaction", n):
        zeilen = []
        for z in t.iterfind("s:Line", n):
            soll = z.find("s:DebitAmount/s:Amount", n)
            zeilen.append((z.find("s:AccountID", n).text, D(soll.text) if soll is not None else -D(z.find("s:CreditAmount/s:Amount", n).text)))
        saetze.append((int(t.find("s:TransactionID", n).text), date.fromisoformat(t.find("s:TransactionDate", n).text),
                       t.find("s:TransactionType", n).text == "offen", zeilen))
    g = wurzel.find("s:GeneralLedgerEntries", n)
    return {"struktur": [], "von": date.fromisoformat(wurzel.find(".//s:SelectionStartDate", n).text), "bis": date.fromisoformat(wurzel.find(".//s:SelectionEndDate", n).text),
            "konten": konten, "saetze": saetze, "anzahl": int(g.find("s:NumberOfEntries", n).text), "soll": D(g.find("s:TotalDebit", n).text),
            "haben": D(g.find("s:TotalCredit", n).text)}


def pruefen(dateien: dict, b: Buecher | None = None) -> list:
    """The files read back ({year: lesen(...)}): each by itself, each against the one of the year before, and all against the books."""
    out, vorher = [], {}
    for j, d in sorted(dateien.items()):
        if d["struktur"]:
            out += [f"{j}: {x}" for x in d["struktur"]]
            continue
        out += [f"{j}: {x}" for x in _eine(d)]
        if j - 1 in vorher:
            out += [f"{j}: {x}" for x in _anschluss(vorher[j - 1], d)]
        vorher[j] = d
        if b:
            out += [f"{j}: {x}" for x in _gegen_buecher(j, d, b)]
    return out


def _eine(d: dict) -> list:
    out, bewegung = [], {}
    konten = {k: (a, e) for k, a, e in d["konten"]}
    if len(konten) != len(d["konten"]):
        out.append("eine Kontonummer kommt zweimal vor")
    if len({n for n, *_ in d["saetze"]}) != len(d["saetze"]):
        out.append("eine Buchungsnummer kommt zweimal vor")
    for n, tag, _, zeilen in d["saetze"]:
        if s := sum(v for _, v in zeilen):
            out.append(f"Buchungssatz {n} geht nicht auf, {s} €")
        if not d["von"] <= tag <= d["bis"]:
            out.append(f"Buchungssatz {n} vom {tag:%d.%m.%Y} liegt nicht im Zeitraum")
        for k, v in zeilen:
            bewegung[k] = bewegung.get(k, NULL) + v
    out += [f"Konto {k} fehlt im Kontenplan" for k in sorted(bewegung.keys() - konten.keys())]
    out += [f"Konto {k}: Anfang {a} und Buchungen {bewegung.get(k, NULL)} ergeben nicht {e} €" for k, (a, e) in konten.items() if a + bewegung.get(k, NULL) != e]
    for was, i in (("Anfangsbestände", 0), ("Endbestände", 1)):
        if s := sum((x[i] for x in konten.values()), NULL):
            out.append(f"die {was} ergeben {s} statt 0 €")
    alle = [v for *_, zeilen in d["saetze"] for _, v in zeilen]
    ist = len(d["saetze"]), sum((v for v in alle if v > 0), NULL), -sum((v for v in alle if v < 0), NULL)
    if ist != (soll := (d["anzahl"], d["soll"], d["haben"])):
        out.append(f"Anzahl, Soll und Haben {ist}, angegeben {soll}")
    return out


def _anschluss(alt: dict, neu: dict) -> list:
    """The closing balances of a year, income and spending moved into equity, are the opening ones of the next."""
    soll = {}
    for k, _, e in alt["konten"]:
        k = konto_id(VORJAHRE) if k.split(":")[0] in (EINNAHMEN, AUSGABEN) else k
        soll[k] = soll.get(k, NULL) + e
    ist = {k: a for k, a, _ in neu["konten"]}
    return [f"Konto {k} beginnt mit {ist.get(k, NULL)} statt {soll.get(k, NULL)} €" for k in sorted({*soll, *ist}) if soll.get(k, NULL) != ist.get(k, NULL)]


def _gegen_buecher(jahr: int, d: dict, b: Buecher) -> list:
    out = []
    soll = {n: (s.datum, s.offen, [(konto_id(k), v) for k, v in s.zeilen]) for n, s in nummeriert(b) if s.datum.year == jahr}
    ist = {n: (tag, offen, zeilen) for n, tag, offen, zeilen in d["saetze"]}
    out += [f"Buchungssatz {n} steht anders in den Büchern" for n in sorted({*soll, *ist}) if soll.get(n) != ist.get(n)]
    netto = sum((e for k, _, e in d["konten"] if k.split(":")[0] in (AKTIVA, SCHULDEN)), NULL)
    if netto != b.jahre[jahr][1]:
        out.append(f"Reinvermögen {netto} €, laut Haushalt {b.jahre[jahr][1]} €")
    return out


# run by the Python of the checking programs: exit 3 without lxml
_LXML = """
import sys
try:
    from lxml import etree
except ImportError:
    sys.exit(3)
sys.stdout.reconfigure(encoding="utf-8")
schema = etree.XMLSchema(etree.parse(sys.argv[1]))
for datei in sys.argv[2:]:
    schema.validate(etree.parse(datei))
    for f in schema.error_log:
        print(f"{datei}:{f.line}: {f.message}")
"""


def gegen_schema(schema: Path, dateien: list):
    """The files against the schema itself. None (no Python with lxml) | [its findings]."""
    from .export import lauf, werkzeug
    python = werkzeug("python")
    if not python:
        return None
    code, zeilen = lauf([python, "-I", "-c", _LXML, str(schema), *map(str, dateien)])
    return None if code == 3 else zeilen or ([f"Exit {code}"] if code else [])
