# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books in the audit data collection standard ISO 21378:2019, as the XML files of ISO/TS 21377:2023.

    2025/AdcBasProfile.xml                  who wrote it, for which year
         AdcBasAccountingPeriod.xml         the months M1 to M12
         AdcBasCurrency.xml, AdcBasJournalEntryType.xml, AdcGlSource.xml
         AdcBasChartOfAccounts.xml          the accounts
         AdcGlDetails.xml                   the entries, one element per line; JrnId is the number of Journal.csv of --z3
         AdcGlTrialBalance.xml              every account at the start and at the end of every month, credits negative
         AdcGlAccountsPeriodBalance.xml     the same with the sums of debit and credit

The standard has 71 tables, one schema each; a household fills these nine. ISO sells the text, but the schemas can be downloaded
freely (https://standards.iso.org/iso/ts/21377/ed-1/en/); they are not part of PyTaxDE. Put the files of
XML-Schemas-Delivery-Package-v1 into `Schemata/ISO-21378/` beside Steuererklärungen.json, and `programm` validates against them.
"""
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from xml.etree import ElementTree

from .buchfuehrung import NULL
from .export_aicpa import ART, _ultimo
from .export_saft import Schreiber, konto_id, kurz
from .export_z3 import beleg_zu
from .jahresbuch import QUELLEN, quelle, vergleichen

ORDNER = "ISO-21378"
SCHEMATA = "Schemata/ISO-21378"
NS = "http://schemas.iso.org/AdcsML/Messages/{}-v1"
JE = {"normal": "Buchung", "offen": "errechnet, durch keine Buchung erklärt"}
WAEHRUNG = "EUR"


def konto(k: tuple) -> str:
    return konto_id(k, 100)


def _seite(v: D) -> str:
    return "D" if v >= 0 else "C"


def _xml(tabelle: str, zeile: str, zeilen) -> str:
    """`zeilen`: per element [(tag, a value or again such a list)]; what is empty is left out, as the standard wants."""
    def schreiben(felder):
        for name, wert in felder:
            if isinstance(wert, list):
                x.auf(name)
                schreiben(wert)
                x.zu(name)
            elif wert not in ("", None):
                x.feld(name, f"{wert:.2f}" if isinstance(wert, D) else wert)
    x = Schreiber()
    x.auf(tabelle, f' xmlns="{NS.format(tabelle)}"')
    for z in zeilen:
        x.auf(zeile)
        schreiben(z)
        x.zu(zeile)
    x.zu(tabelle)
    return "\n".join([*x.zeilen, ""])


def _buchungen(j):
    for n, s in j.saetze:
        for i, (k, v) in enumerate(s.zeilen, 1):
            yield [("JrnId", n), ("GlAcntNr", konto(k)), ("FiscYr", j.jahr), ("AcntingPer", f"M{s.datum.month}"), ("EffectiveDt", s.datum), ("JrnLnNr", i),
                   ("JeTypCd", "offen" if s.offen else "normal"), ("JeHdrDscr", kurz(s.text, 1000) or "ohne Text"), ("JeLnDscr", kurz(s.zweck, 1000)),
                   ("SrcCd", quelle(s)), ("BillNr", kurz(beleg_zu(s, j.belege), 100)), ("CrDbInd", _seite(v)),
                   ("Amt", [("FuncAmt", abs(v)), ("FuncCurCd", WAEHRUNG)])]


def _tabellen(b, j, heute: date) -> dict:
    """{table: (the name of one line, its lines)}"""
    monate = [(k, m, x) for m, zeilen in j.monate().items() for k, x in zeilen.items()]
    schluessel = {(k, m): [("GlAcntNr", konto(k)), ("FiscYr", j.jahr), ("AcntingPer", f"M{m}")] for k, m, _ in monate}
    return {
        "AdcBasProfile": ("BasProfile", [[("ProfileNr", "1"), ("ProfileNm", "Haushalt"), ("FiscYr", j.jahr), ("AcntingEntity", "Haushalt"), ("SftwNm", "PyTaxDE"),
                                          ("FuncCurCd", WAEHRUNG), ("StdVers", "ISO 21378:2019"), ("ExtractedDt", heute)]]),
        "AdcBasAccountingPeriod": ("BasAcntingPer", [[("FiscYr", j.jahr), ("AcntingPer", f"M{m}"), ("AcntingPerBegDt", date(j.jahr, m, 1)),
                                                     ("AcntingPerEndDt", _ultimo(j.jahr, m))] for m in range(1, 13)]),
        "AdcBasCurrency": ("BasCur", [[("CurCd", WAEHRUNG), ("CurNm", "Euro")]]),
        "AdcBasJournalEntryType": ("BasJrnEntryTyp", [[("JeTypCd", c), ("JeTypNm", t)] for c, t in JE.items()]),
        "AdcGlSource": ("GlSrc", [[("SrcCd", c), ("SrcDscr", t)] for c, t in QUELLEN.items()]),
        "AdcBasChartOfAccounts": ("BasChartOfAcnts", [[("GlAcntNr", konto(k)), ("GlAcntNm", kurz(b.namen.get(k, k[-1]), 100)), ("FsCaption", kurz(k[1], 100)),
                                                       ("AcntTyp", ART[k[0]])] for k in j.konten()]),
        "AdcGlDetails": ("GlDtls", _buchungen(j)),
        "AdcGlTrialBalance": ("GlTrialBal", ([*schluessel[k, m], ("BalAsOfDt", _ultimo(j.jahr, m)), ("Cur", [("FuncCurCd", WAEHRUNG)]), ("BegBal", [("FuncBal", a)]),
                                              ("EndBal", [("FuncBal", e)])] for k, m, (a, _, _, e) in monate)),
        "AdcGlAccountsPeriodBalance": ("GlAcntPerBal", (
            [*schluessel[k, m], ("BegBalInd", _seite(a)), ("EndBalInd", _seite(e)), ("DbAmt", [("FuncAmt", soll)]), ("CrAmt", [("FuncAmt", haben)]),
             ("BegBal", [("FuncBal", abs(a))]), ("EndBal", [("FuncBal", abs(e))]), ("Cur", [("FuncCurCd", WAEHRUNG)])] for k, m, (a, soll, haben, e) in monate)),
    }


def texte(b, liste: list, nummer: dict, heute: date) -> dict:
    return {f"{j.jahr}/{t}.xml": _xml(t, zeile, zeilen) for j in liste for t, (zeile, zeilen) in _tabellen(b, j, heute).items()}


# ------------------------------------------------------------------ reading it back and checking
def lesen(datei: Path) -> list:
    """Its lines as {tag, or group/tag: text}."""
    def felder(e, vor=""):
        for k in e:
            name = vor + k.tag.rsplit("}", 1)[-1]
            yield from felder(k, f"{name}/") if len(k) else [(name, k.text or "")]
    return [dict(felder(z)) for z in ElementTree.fromstring(datei.read_bytes())]


def pruefen(ordner: Path, liste: list, nummer: dict) -> list:
    out = []
    for j in liste:
        t = {n: lesen(ordner / str(j.jahr) / f"Adc{n}.xml") for n in ("GlDetails", "GlTrialBalance", "GlAccountsPeriodBalance", "BasChartOfAccounts")}
        saetze, soll_haben = {}, {}
        for z in t["GlDetails"]:
            v, k = D(z["Amt/FuncAmt"]), z["GlAcntNr"]
            saetze.setdefault(int(z["JrnId"]), (date.fromisoformat(z["EffectiveDt"]), []))[1].append((k, v if z["CrDbInd"] == "D" else -v))
            x = soll_haben.setdefault((k, z["AcntingPer"]), {"D": NULL, "C": NULL})
            x[z["CrDbInd"]] += v
        stand, salden = {}, {}
        for z in t["GlTrialBalance"]:
            k, m, a, e = z["GlAcntNr"], z["AcntingPer"], D(z["BegBal/FuncBal"]), D(z["EndBal/FuncBal"])
            if stand.get(k, a) != a:
                out.append(f"{j.jahr} {m} {k}: beginnt mit {a} statt {stand[k]} €")
            stand[k], salden[k, m] = e, (a, e)
        for z in t["GlAccountsPeriodBalance"]:
            k, m, db, cr = z["GlAcntNr"], z["AcntingPer"], D(z["DbAmt/FuncAmt"]), D(z["CrAmt/FuncAmt"])
            a, e = (D(z[f"{x}Bal/FuncBal"]) * (1 if z[f"{x}BalInd"] == "D" else -1) for x in ("Beg", "End"))
            x = soll_haben.pop((k, m), {"D": NULL, "C": NULL})
            if (x["D"], x["C"], salden.pop((k, m), None), a + db - cr) != (db, cr, (a, e), e):
                out.append(f"{j.jahr} {m} {k}: Salden, Soll und Haben widersprechen sich")
        out += [f"{j.jahr} {m} {k}: ohne Summen und Salden" for k, m in sorted({*soll_haben, *salden})]
        fehlt = {k for k, _ in (y for _, zeilen in saetze.values() for y in zeilen)} | set(stand)
        out += [f"{j.jahr}: Konto {k} fehlt im Kontenplan" for k in sorted(fehlt - {z["GlAcntNr"] for z in t["BasChartOfAccounts"]})]
        anfang = {z["GlAcntNr"]: D(z["BegBal/FuncBal"]) for z in t["GlTrialBalance"] if z["AcntingPer"] == "M1"}
        out += vergleichen(j, anfang, saetze, stand, konto)
    return out


def programm(ordner: Path, daneben: Path, b, liste: list) -> list:
    from .export import gegen_schemata
    was = "Schemas der ISO"
    if not (daneben / SCHEMATA / "AdcGlDetails.xsd").is_file():
        return [(f"{SCHEMATA}/*.xsd", was, None)]
    tabellen = sorted({d.stem for j in liste for d in (ordner / str(j.jahr)).glob("Adc*.xml")})
    return [("lxml", was, gegen_schemata([(daneben / SCHEMATA / f"{t}.xsd", [ordner / str(j.jahr) / f"{t}.xml" for j in liste]) for t in tabellen]))]
