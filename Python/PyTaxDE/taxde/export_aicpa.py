# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books in the Audit Data Standards of the American Institute of CPAs, General Ledger Standard of July 2015.

    GL_Detail_20250101_20251231.txt        the entries of a year, one line per account
    Trial_Balance_20250101_20251231.txt    every account at the start and at the end of every month
    Chart_Of_Accounts.txt                  the accounts
    Source_Listing.txt                     where entries come from: AUSZUG, ANGABE

UTF-8, separated by `|`, a line of headings, amounts with a decimal point and credits negative, days as 20251231. Journal_ID is the
number of Journal.csv of --z3. Every field of the standard has its column; one this household has nothing for stays empty.

The AICPA publishes no program that checks such files. So `pruefen` does: the kind and length of every field as in TABELLEN, the
standard's own validation routines (totals, balance at the start + amounts = balance at the end, accounts missing in a file), and
the comparison with the books.
"""
import re
from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path

from .buchfuehrung import AKTIVA, AUSGABEN, EINNAHMEN, KAPITAL, NULL, SCHULDEN
from .export_saft import konto_id, kurz
from .jahresbuch import QUELLEN, quelle, vergleichen

ORDNER = "AICPA"
EINHEIT = "Haushalt"
ART = {AKTIVA: "Assets", SCHULDEN: "Liabilities", KAPITAL: "Equity", EINNAHMEN: "Revenue", AUSGABEN: "Expenses"}
GELD, TAG, ZEIT = "geld", "tag", "zeit"
_SEGMENTE = [(f"Segment0{i}", 2, 25) for i in range(1, 6)]
# table -> its fields in their order: (name, level 1 or 2, the length of a text or a kind). The standard has Reversal_Indicator on
# level 1, but empty is one of its values
TABELLEN = {
    "GL_Detail": [
        ("Journal_ID", 1, 100), ("Journal_ID_Line_Number", 1, 100), ("JE_Header_Description", 1, 256), ("JE_Line_Description", 1, 256), ("Source", 1, 25),
        ("Business_Unit_Code", 1, 25), ("Effective_Date", 1, TAG), ("Fiscal_Year", 1, 4), ("Period", 1, 10), ("GL_Account_Number", 1, 100), ("Amount", 1, GELD),
        ("Amount_Credit_Debit_Indicator", 1, 1), ("Amount_Currency", 1, 3), ("Entered_By", 1, 25), ("Entered_Date", 1, TAG), ("Entered_Time", 2, ZEIT),
        ("Approved_By", 2, 25), ("Approved_Date", 2, TAG), ("Last_Modified_By", 2, 25), ("Last_Modified_Date", 2, TAG), ("Reporting_Amount", 2, GELD),
        ("Reporting_Amount_Currency", 2, 3), ("Local_Amount", 2, GELD), ("Local_Amount_Currency", 2, 3), ("Reversal_Indicator", 2, 1),
        ("Reversal_Journal_ID", 2, 100), *_SEGMENTE],
    "Trial_Balance": [
        ("GL_Account_Number", 1, 100), ("Business_Unit_Code", 1, 25), ("Balance_AsOf_Date", 1, TAG), ("Fiscal_Year", 1, 4), ("Period", 1, 10),
        ("Amount_Beginning", 1, GELD), ("Amount_Beginning_Reporting", 2, GELD), ("Amount_Beginning_Local", 2, GELD), ("Amount_Currency", 1, 3),
        ("Amount_Reporting_Currency", 2, 3), ("Amount_Local_Currency", 2, 3), ("Amount_Ending", 1, GELD), ("Amount_Ending_Reporting", 2, GELD),
        ("Amount_Ending_Local", 2, GELD), *_SEGMENTE],
    "Chart_Of_Accounts": [
        ("GL_Account_Number", 1, 100), ("GL_Account_Name", 1, 100), ("Account_Type", 1, 25), ("Account_Subtype", 1, 25), ("FS_Caption", 1, 100),
        ("GL_Account_Description", 2, 256), ("Business_Unit_Code", 1, 25), ("Parent_GL_Account_Number", 2, 100), *_SEGMENTE],
    "Source_Listing": [
        ("Source", 1, 25), ("Source_Description", 1, 100), ("ERP_Subledger_Module", 2, 100), ("System_Manual_Identifier", 2, 1),
        ("Business_Process_Major", 2, 100), ("Business_Process_Minor", 2, 100)],
}


def konto(k: tuple) -> str:
    return konto_id(k, 100)


def _datei(tabelle: str, jahr: int | None = None) -> str:
    return f"{tabelle}_{jahr}0101_{jahr}1231.txt" if jahr else f"{tabelle}.txt"


def _tabelle(name: str, zeilen: list) -> str:
    def feld(wert, art):
        if wert is None or wert == "":
            return ""
        if art == TAG:
            return f"{wert:%Y%m%d}"
        return f"{wert:.2f}" if art == GELD else kurz(str(wert).replace("|", "/"), art)
    felder = TABELLEN[name]
    return "\r\n".join(["|".join(f for f, *_ in felder), *("|".join(feld(z.get(f), art) for f, _, art in felder) for z in zeilen), ""])


def _ultimo(jahr: int, monat: int) -> date:
    return date.fromordinal((date(jahr + 1, 1, 1) if monat == 12 else date(jahr, monat + 1, 1)).toordinal() - 1)


def _buchungen(j):
    for n, s in j.saetze:
        text = kurz(s.text, 256) or "ohne Text"
        for i, (k, v) in enumerate(s.zeilen, 1):
            yield {"Journal_ID": n, "Journal_ID_Line_Number": i, "JE_Header_Description": text, "JE_Line_Description": kurz(s.zweck, 256) or text,
                   "Source": quelle(s), "Business_Unit_Code": EINHEIT, "Effective_Date": s.datum, "Fiscal_Year": j.jahr, "Period": f"M{s.datum.month}",
                   "GL_Account_Number": konto(k), "Amount": v, "Amount_Credit_Debit_Indicator": "D" if v >= 0 else "C", "Amount_Currency": "EUR",
                   "Entered_By": "PyTaxDE", "Entered_Date": s.datum}


def texte(b, liste: list, nummer: dict, heute: date) -> dict:
    out = {}
    for j in liste:
        out[_datei("GL_Detail", j.jahr)] = _tabelle("GL_Detail", list(_buchungen(j)))
        out[_datei("Trial_Balance", j.jahr)] = _tabelle("Trial_Balance", [
            {"GL_Account_Number": konto(k), "Business_Unit_Code": EINHEIT, "Balance_AsOf_Date": _ultimo(j.jahr, m), "Fiscal_Year": j.jahr, "Period": f"M{m}",
             "Amount_Beginning": a, "Amount_Currency": "EUR", "Amount_Ending": e} for m, zeilen in j.monate().items() for k, (a, _, _, e) in zeilen.items()])
    out[_datei("Chart_Of_Accounts")] = _tabelle("Chart_Of_Accounts", [
        {"GL_Account_Number": konto(k), "GL_Account_Name": b.namen.get(k, k[-1]), "Account_Type": ART[k[0]], "Account_Subtype": k[1], "FS_Caption": k[1],
         "Business_Unit_Code": EINHEIT} for k in sorted({k for j in liste for k in j.konten()})])
    out[_datei("Source_Listing")] = _tabelle("Source_Listing", [{"Source": q, "Source_Description": t} for q, t in QUELLEN.items()])
    return out


# ------------------------------------------------------------------ reading it back and checking
def _gut(t: str, art) -> bool:
    if art == GELD:
        return bool(re.fullmatch(r"-?\d+(\.\d+)?", t))
    if art == ZEIT:
        return bool(re.fullmatch(r"([01]\d|2[0-3])[0-5]\d", t))
    if art == TAG:
        try:
            return bool(re.fullmatch(r"\d{8}", t)) and bool(datetime.strptime(t, "%Y%m%d"))
        except ValueError:
            return False
    return len(t) <= art and t == t.strip()


def lesen(datei: Path, tabelle: str) -> tuple:
    """(its lines as {field: text}, where they differ from the standard)."""
    felder = TABELLEN[tabelle]
    kopf, *zeilen = [z.split("|") for z in datei.read_text(encoding="utf-8").splitlines()]
    if kopf != [f for f, *_ in felder] or any(len(z) != len(felder) for z in zeilen):
        return [], [f"{datei.name}: die Spalten sind nicht die des Standards"]
    # what is on level 1 has to be there
    fehler = [f"{datei.name}, Zeile {i}: {f} „{t[:40]}“ passt nicht zum Standard" for i, z in enumerate(zeilen, 2) for t, (f, stufe, art) in zip(z, felder)
              if (not _gut(t, art) if t else stufe == 1)]
    return [dict(zip(kopf, z)) for z in zeilen], fehler


def pruefen(ordner: Path, liste: list, nummer: dict) -> list:
    out, konten, quellen = [], set(), set()
    for tabelle, ziel, feld in (("Chart_Of_Accounts", konten, "GL_Account_Number"), ("Source_Listing", quellen, "Source")):
        zeilen, fehler = lesen(ordner / _datei(tabelle), tabelle)
        out += fehler
        ziel.update(z[feld] for z in zeilen)
        if len(ziel) != len(zeilen):
            out.append(f"{_datei(tabelle)}: ein Schlüssel kommt zweimal vor")
    for j in liste:
        detail, f1 = lesen(ordner / _datei("GL_Detail", j.jahr), "GL_Detail")
        salden, f2 = lesen(ordner / _datei("Trial_Balance", j.jahr), "Trial_Balance")
        out += f1 + f2 or _jahr(j, detail, salden, konten, quellen)
    return out


def _jahr(j, detail: list, salden: list, konten: set, quellen: set) -> list:
    out, bewegung, saetze = [], {}, {}
    for z in detail:
        v, k = D(z["Amount"]), z["GL_Account_Number"]
        tag = datetime.strptime(z["Effective_Date"], "%Y%m%d").date()
        saetze.setdefault(int(z["Journal_ID"]), (tag, []))[1].append((k, v))
        bewegung[z["Period"], k] = bewegung.get((z["Period"], k), NULL) + v
        if (z["Amount_Credit_Debit_Indicator"], z["Period"], z["Fiscal_Year"]) != ("D" if v >= 0 else "C", f"M{tag.month}", str(j.jahr)):
            out.append(f"{j.jahr}: Buchungssatz {z['Journal_ID']}: Kennzeichen, Monat oder Jahr passt nicht")
    fremd = {z["GL_Account_Number"] for z in (*detail, *salden)} - konten | {z["Source"] for z in detail} - quellen
    out += [f"{j.jahr}: {k} fehlt in der Liste" for k in sorted(fremd)]
    stand = {}
    for z in salden:
        k, a, e = z["GL_Account_Number"], D(z["Amount_Beginning"]), D(z["Amount_Ending"])
        if a + bewegung.pop((z["Period"], k), NULL) != e:
            out.append(f"{j.jahr} {z['Period']} {k}: Anfang und Buchungen ergeben nicht {e} €")
        if stand.get(k, a) != a:
            out.append(f"{j.jahr} {z['Period']} {k}: beginnt mit {a} statt {stand[k]} €")
        stand[k] = e
    out += [f"{j.jahr} {m} {k}: Buchungen ohne Saldo" for m, k in sorted(bewegung)]
    anfang = {z["GL_Account_Number"]: D(z["Amount_Beginning"]) for z in salden if z["Period"] == "M1"}
    return out + vergleichen(j, anfang, saetze, stand, konto)


def programm(ordner: Path, daneben: Path, b, liste: list) -> list:
    return []
