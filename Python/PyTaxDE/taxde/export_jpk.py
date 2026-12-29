# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books as Poland's Jednolity plik kontrolny for the ledger, JPK_KR_PD (1), schema 1-1: one XML file per year.

    2025.xml    Naglowek    the head: year, currency, tax office
                Podmiot1    who it is about
                ZOiS        every account: opening balance, turnover, closing balance, and the ministry's marker for its kind (S_12_1)
                Dziennik    the entries; D_4 is the number of Journal.csv of --z3, D_1 counts anew every year
                Ctrl        the control totals
                RPD         from the profit in the books to the taxable one: all 0, a household has none of it

Polish companies hand this to their tax administration. This file is to look at and to check, not to hand in: the amounts are in euro
(the schema allows that as the currency of the head, but speaks of złoty), the tax number 9999999999 and the tax office are placeholders.

The schema is not part of PyTaxDE. Put `Schemat_JPK_KR_PD(1)_v1-1.xsd` (https://www.gov.pl/web/kas/struktury-jpk) and the four files
it names (StrukturyDanych, ElementarneTypyDanych, KodyKrajow, KodyUrzedowSkarbowych, from crd.gov.pl) into `Schemata/JPK_KR_PD/`
beside Steuererklärungen.json, and `programm` validates against it.
"""
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from xml.etree import ElementTree

from .buchfuehrung import AKTIVA, AUSGABEN, EINNAHMEN, KAPITAL, NULL, SCHULDEN
from .export_saft import ANGABE, AUSZUG, Schreiber, konto_id, kurz
from .jahresbuch import QUELLEN, VORJAHRE, quelle, vergleichen

ORDNER = "JPK_KR_PD"
SCHEMA = "Schemata/JPK_KR_PD/Schemat_JPK_KR_PD(1)_v1-1.xsd"
NS = "http://jpk.mf.gov.pl/wzor/2024/09/04/09041/"
NS_TYPEN = "http://crd.gov.pl/xml/schematy/dziedzinowe/mf/2022/01/05/eD/DefinicjeTypy/"
NIP, AMT = "9999999999", "0402"
BUCH = {AUSZUG: QUELLEN[AUSZUG], ANGABE: QUELLEN[ANGABE]}
# the ministry's markers for accounts of "other units": money in banks, buildings, vehicles, other long-term investments, loans, capital,
# the result of earlier years, other income, other cost
_MARKE = {(AKTIVA, "Konto"): "BABIII1c1_SPKR", (AKTIVA, "Immobilie"): "BAAII1b_W", (AKTIVA, "Fahrzeug"): "BAAII1d_W", (AKTIVA,): "BAAIV4_W",
          (SCHULDEN,): "BPBII3a", VORJAHRE: "BPAV", (KAPITAL,): "BPAI", (EINNAHMEN,): "RPDIV_RKGIV_P", (AUSGABEN,): "RPEIII_RKHIII_P"}


def konto(k: tuple) -> str:
    return konto_id(k, 256)


def _kopf(x: Schreiber, jahr: int, heute: date):
    x.auf("Naglowek")
    x.zeilen.append('  <KodFormularza kodSystemowy="JPK_KR_PD (1)" wersjaSchemy="1-1">JPK_KR_PD</KodFormularza>')
    for n, w in (("WariantFormularza", 1), ("CelZlozenia", 1), ("DataWytworzeniaJPK", f"{heute}T00:00:00"), ("DataOd", f"{jahr}-01-01"), ("DataDo", f"{jahr}-12-31"),
                 ("RokDataOd", f"{jahr}-01-01"), ("RokDataDo", f"{jahr}-12-31"), ("DomyslnyKodWaluty", "EUR"), ("KodUrzedu", AMT)):
        x.feld(n, w)
    x.zu("Naglowek")
    x.auf("Podmiot1")
    x.auf("IdentyfikatorPodmiotu")
    x.feld("etd:NIP", NIP)
    x.feld("etd:PelnaNazwa", "Haushalt")
    x.zu("IdentyfikatorPodmiotu")
    x.auf("Adres")
    x.auf("AdresZagr")
    x.feld("etd:KodKraju", "DE")
    x.feld("etd:Miejscowosc", "nicht angegeben")
    x.zu("AdresZagr")
    x.zu("Adres")
    x.zu("Podmiot1")


def _seiten(v: D) -> tuple:
    return max(v, NULL), max(-v, NULL)


def _jpk(b, j, heute: date) -> str:
    x = Schreiber()
    x.auf("JPK", f' xmlns="{NS}" xmlns:etd="{NS_TYPEN}"')
    _kopf(x, j.jahr, heute)
    soll, haben = {}, {}
    for _, s in j.saetze:
        for k, v in s.zeilen:
            z = soll if v > 0 else haben
            z[k] = z.get(k, NULL) + abs(v)
    ende = j.ende()
    x.auf("ZOiS")
    for k in j.konten():
        umsatz = soll.get(k, NULL), haben.get(k, NULL)
        x.auf("ZOiS7")
        for n, w in (("S_1", konto(k)), ("S_2", kurz(b.namen.get(k, k[-1]), 256)), ("S_3", konto(k[:-1]))):
            x.feld(n, w)
        for i, w in enumerate((*_seiten(j.anfang.get(k, NULL)), *umsatz, *umsatz, *_seiten(ende.get(k, NULL))), 4):
            x.feld(f"S_{i}", f"{w:.2f}")
        x.feld("S_12_1", _MARKE.get(k[:2]) or _MARKE[k[:1]])
        x.zu("ZOiS7")
    x.zu("ZOiS")
    for i, (n, s) in enumerate(j.saetze, 1):
        text = kurz(s.text, 512) or "ohne Text"
        x.auf("Dziennik")
        for name, w in (("D_1", i), ("D_2", BUCH[quelle(s)]), ("D_4", n), ("D_5", "offen" if s.offen else "Buchung"), ("D_6", s.datum), ("D_7", s.datum), ("D_8", s.datum),
                        ("D_9", "PyTaxDE"), ("D_10", text), ("D_11", f"{sum((v for _, v in s.zeilen if v > 0), NULL):.2f}")):
            x.feld(name, w)
        for zeile, (k, v) in enumerate(s.zeilen, 1):
            x.auf("KontoZapis")
            for name, w in (("Z_1", zeile), ("Z_2", kurz(s.zweck, 512) or text), ("Z_3", konto(k)), ("Z_4" if v >= 0 else "Z_7", f"{abs(v):.2f}")):
                x.feld(name, w)
            x.zu("KontoZapis")
        x.zu("Dziennik")
    x.auf("Ctrl")
    summe = sum(soll.values(), NULL)
    for name, w in (("C_1", len(j.saetze)), ("C_2", f"{summe:.2f}"), ("C_3", sum(len(s.zeilen) for _, s in j.saetze)), ("C_4", f"{summe:.2f}"),
                    ("C_5", f"{sum(haben.values(), NULL):.2f}")):
        x.feld(name, w)
    x.zu("Ctrl")
    x.auf("RPD")
    for i in range(1, 9):
        x.feld(f"K_{i}", "0.00")
    x.zu("RPD")
    x.zu("JPK")
    return "\n".join([*x.zeilen, ""])


def texte(b, liste: list, nummer: dict, heute: date) -> dict:
    return {f"{j.jahr}.xml": _jpk(b, j, heute) for j in liste}


def pruefen(ordner: Path, liste: list, nummer: dict) -> list:
    out = []
    for j in liste:
        wurzel = ElementTree.fromstring((ordner / f"{j.jahr}.xml").read_bytes())
        n = {"j": NS}

        def geld(e, name):
            return D(e.findtext(f"j:{name}", "0", n))
        anfang, ende, umsatz = {}, {}, {}
        for k in wurzel.iterfind("j:ZOiS/j:ZOiS7", n):
            name = k.findtext("j:S_1", "", n)
            anfang[name], ende[name] = geld(k, "S_4") - geld(k, "S_5"), geld(k, "S_10") - geld(k, "S_11")
            umsatz[name] = [geld(k, "S_6"), geld(k, "S_7")]
            if anfang[name] + geld(k, "S_8") - geld(k, "S_9") != ende[name]:
                out.append(f"{j.jahr}: Konto {name}: Anfang, Soll und Haben ergeben nicht {ende[name]} €")
        saetze, summen = {}, [0, NULL, 0, NULL, NULL]
        for i, d in enumerate(wurzel.iterfind("j:Dziennik", n), 1):
            zeilen = [(z.findtext("j:Z_3", "", n), geld(z, "Z_4"), geld(z, "Z_7")) for z in d.iterfind("j:KontoZapis", n)]
            saetze[int(d.findtext("j:D_4", "", n))] = date.fromisoformat(d.findtext("j:D_8", "", n)), [(k, s - h) for k, s, h in zeilen]
            summen = [a + b for a, b in zip(summen, (1, geld(d, "D_11"), len(zeilen), sum(z[1] for z in zeilen), sum(z[2] for z in zeilen)))]
            for k, s, h in zeilen:
                rest = umsatz.setdefault(k, [NULL, NULL])
                rest[0], rest[1] = rest[0] - s, rest[1] - h
            if d.findtext("j:D_1", "", n) != str(i):
                out.append(f"{j.jahr}: die Nummern laufen nicht ohne Lücke durch")
        out += [f"{j.jahr}: Konto {k}: der Umsatz ist nicht die Summe der Buchungen" for k, r in umsatz.items() if any(r)]
        if (soll := [geld(wurzel.find("j:Ctrl", n), f"C_{i}") for i in range(1, 6)]) != summen:
            out.append(f"{j.jahr}: Kontrollsummen {soll} statt {summen}")
        out += vergleichen(j, anfang, saetze, ende, konto)
    return out


def programm(ordner: Path, daneben: Path, b, liste: list) -> list:
    from .export import gegen_schemata
    was = "Schema des polnischen Finanzministeriums"
    if not (daneben / SCHEMA).is_file():
        return [(SCHEMA, was, None)]
    return [("lxml", was, gegen_schemata([(daneben / SCHEMA, [ordner / f"{j.jahr}.xml" for j in liste])]))]
