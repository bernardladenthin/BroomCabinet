#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books as FEC, hledger, DATEV, AICPA, ISO 21378 and JPK_KR_PD (taxde/standards.py): python standards_test.py

The programs of others are run too, on good files and on files with a planted error, if PYTAXDE_WERKZEUGE names their folder; the
schemas are looked for in the folder PYTAXDE_SCHEMATA (with ISO-21378/ and JPK_KR_PD/ in it). Without them those tests are skipped."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

import pytaxde
from geschaeftsbericht_test import mit_kredit
from taxde import anzeige, downloads, export, export_aicpa, export_datev as datev, export_fec as fec, standards
from taxde.buchfuehrung import buecher
from taxde.jahresbuch import VORJAHRE, jahre, nummern

BEISPIELE = Path(__file__).resolve().parent / "example"
HEUTE = date(2026, 1, 2)


class Basis(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.ordner = Path(t.name)
        self.daten = mit_kredit()
        self.b = buecher(self.daten)

    def schreiben(self, name, jahre=()):
        """(folder, findings of our own check)"""
        with mock.patch.object(standards.STANDARDS[name], "programm", return_value=[]):
            ziel, _, [(_, _, befunde)] = standards.erstellen(name, self.daten, self.b, self.ordner, jahre, HEUTE)
        return ziel, befunde

    def lesen(self, name, ziel):
        """Our own check alone, on files changed in the meantime."""
        return " ".join(standards.STANDARDS[name].pruefen(ziel, jahre(self.daten, self.b), nummern(self.b)))

    def aendern(self, datei, alt, neu, kodierung="utf-8"):
        t = datei.read_bytes().decode(kodierung)
        self.assertIn(alt, t, datei.name)
        datei.write_bytes(t.replace(alt, neu, 1).encode(kodierung))


class Selbst(Basis):
    def test_what_is_read_back_is_what_the_books_say(self):
        s = next(s for s in self.b.saetze if s.datum.year == 2024)
        s.text, s.zweck = 'Müller "&" Çelik; <A>|B\t§\x00 Łódź 下 ' + "x" * 600, "50 %, a; b | c"
        for name in standards.STANDARDS:
            with self.subTest(name):
                self.assertEqual(self.schreiben(name)[1], [])

    def test_a_changed_amount_is_found(self):
        s = next(s for s in self.b.saetze if s.datum.year == 2024 and len(s.zeilen) == 2)
        s.zeilen[:] = [(k, D("77.31") if v > 0 else D("-77.31")) for k, v in s.zeilen]
        dateien = {"fec": ("*2024*.txt", "77,31", "77,32"), "hledger": ("*.journal", " 77.31", " 77.32"), "datev": ("*2024.csv", "77,31", "77,32"),
                   "aicpa": ("GL_Detail_2024*", "|77.31", "|77.32"), "iso21378": ("2024/AdcGlDetails.xml", "77.31", "77.32"), "jpk": ("2024.xml", "<Z_4>77.31", "<Z_4>77.32")}
        # the balances were stated for the old amount: here only the files are held against the books
        for name, (muster, alt, neu) in dateien.items():
            with self.subTest(name):
                ziel, befunde = self.schreiben(name)
                self.assertEqual(befunde, [])
                self.aendern(next(ziel.glob(muster)), alt, neu, "cp1252" if name == "datev" else "utf-8")
                self.assertIn("steht anders in den Büchern", self.lesen(name, ziel))

    def test_a_missing_entry_is_found(self):
        dateien = {"fec": "*2024*.txt", "datev": "*2024.csv", "aicpa": "GL_Detail_2024*"}
        for name, muster in dateien.items():
            with self.subTest(name):
                ziel, _ = self.schreiben(name)
                datei = next(ziel.glob(muster))
                datei.write_bytes(b"".join(datei.read_bytes().splitlines(keepends=True)[:-1]))
                self.assertIn("steht anders in den Büchern", self.lesen(name, ziel))

    def test_one_year_alone_has_its_opening_balances(self):
        for name, dateien in (("fec", 1), ("datev", 2), ("aicpa", 4), ("iso21378", 9), ("jpk", 1)):
            with self.subTest(name):
                ziel, befunde = self.schreiben(name, (2024,))
                self.assertEqual(befunde, [])
                self.assertEqual(sum(d.is_file() for d in ziel.rglob("*")), dateien)
        self.assertTrue(jahre(self.daten, self.b, (2024,))[0].anfang)
        self.assertIsNone(standards.erstellen("fec", self.daten, self.b, self.ordner, (1999,), HEUTE))

    def test_months_follow_from_one_another(self):
        for j in jahre(self.daten, self.b):
            m = j.monate()
            self.assertEqual({k: x[0] for k, x in m[1].items() if x[0]}, j.anfang)
            self.assertEqual({k: x[3] for k, x in m[12].items() if x[3]}, j.ende())
            for i in range(1, 12):
                self.assertEqual([x[3] for x in m[i].values()], [x[0] for x in m[i + 1].values()])
            self.assertEqual(sum(j.anfang.values()), 0)

    def test_account_numbers(self):
        n = nummern(self.b)
        self.assertEqual(len(set(n.values())), len(n))
        self.assertTrue(all(len(x) == 7 and x.isdigit() for x in n.values()))
        self.assertEqual(n[VORJAHRE], "1100001")
        neu = buecher(self.daten)
        neu.saetze.append(type(neu.saetze[0])(date(2099, 1, 1), "neu", [(("Ausgaben", "Aaa"), D(1)), (("Vermögen", "Konto", "Aaa"), D(-1))]))
        self.assertEqual({k: v for k, v in nummern(neu).items() if k in n}, n)


class Datev(Basis):
    def test_an_entry_of_many_lines_as_pairs(self):
        a, b, c, d = "abcd"
        self.assertEqual(datev.paare([(a, D(10)), (b, D(5)), (c, D(-12)), (d, D(-3))]), [(a, c, D(10)), (b, c, D(2)), (b, d, D(3))])
        self.assertEqual(datev.paare([(a, D(10)), (a, D(-4)), (b, D(-6))]), [(a, b, D(6))])

    def test_letters_windows_1252_does_not_have(self):
        self.assertEqual(datev._ansi("Łódź − őß € „x“ 下"), "Lódz - oß € „x“ ?")

    def test_the_columns(self):
        self.assertEqual(len(datev.SPALTEN), 125)
        self.assertEqual([datev.SPALTEN.index(x) + 1 for x in ("Belegdatum", "Beleginfo - Art 1", "KOST1 - Kostenstelle", "Festschreibung")], [10, 21, 37, 114])

    def test_an_account_without_a_name_is_found(self):
        ziel, _ = self.schreiben("datev")
        datei = ziel / datev.BESCHRIFTUNGEN
        datei.write_bytes(b"".join(datei.read_bytes().splitlines(keepends=True)[:-1]))
        self.assertIn("ohne Beschriftung", self.lesen("datev", ziel))


class Fec(Basis):
    def test_the_opening_balances_come_first(self):
        ziel, _ = self.schreiben("fec", (2024,))
        [datei] = ziel.iterdir()
        self.assertEqual(datei.name, "000000000FEC20241231.txt")
        zeilen = [z.split("\t") for z in datei.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(zeilen[1][:4], ["AN", "Anfangsbestände", "1", "20240101"])
        self.assertEqual({len(z) for z in zeilen}, {18})

    def test_a_gap_in_the_numbers_is_found(self):
        ziel, _ = self.schreiben("fec")
        datei = next(ziel.glob("*2024*"))
        t = datei.read_text(encoding="utf-8").splitlines()
        letzte = t[-1].split("\t")[2]
        datei.write_text("\r\n".join(z.replace(f"\t{letzte}\t", f"\t{int(letzte) + 1}\t", 1) for z in t), encoding="utf-8", newline="")
        self.assertIn("ohne Lücke", self.lesen("fec", ziel))


class Aicpa(Basis):
    def test_the_fields_of_the_standard(self):
        self.assertEqual({n: len(f) for n, f in export_aicpa.TABELLEN.items()}, {"GL_Detail": 31, "Trial_Balance": 19, "Chart_Of_Accounts": 13, "Source_Listing": 6})

    def test_fields_that_do_not_fit_are_found(self):
        for muster, alt, neu, befund in (("GL_Detail_2024*", "|D|EUR|", "|S|EUR|", "Kennzeichen"), ("GL_Detail_2024*", "|D|EUR|", "|D|EURO|", "passt nicht zum Standard"),
                                         ("GL_Detail_2024*", "|AUSZUG|", "|WOANDERS|", "fehlt in der Liste"), ("GL_Detail_2024*", "|2024|M", "||M", "Fiscal_Year"),
                                         ("GL_Detail_2024*", "Journal_ID|", "Nummer|", "die Spalten"), ("Trial_Balance_2024*", "|20240131|", "|20240132|", "Balance_AsOf_Date"),
                                         ("Trial_Balance_2024*", "|M1|0.00|", "|M1|1.00|", "Anfang und Buchungen ergeben nicht")):
            with self.subTest(neu):
                ziel, _ = self.schreiben("aicpa")
                self.aendern(next(ziel.glob(muster)), alt, neu)
                self.assertIn(befund, self.lesen("aicpa", ziel))


class Xml(Basis):
    def test_balances_that_do_not_fit_are_found(self):
        for name, datei, alt, neu, befund in (
                ("iso21378", "2024/AdcGlTrialBalance.xml", "<BegBal>\n   <FuncBal>0.00", "<BegBal>\n   <FuncBal>1.00", "widersprechen sich"),
                ("iso21378", "2024/AdcGlAccountsPeriodBalance.xml", "<FuncAmt>0.00", "<FuncAmt>1.00", "widersprechen sich"),
                ("jpk", "2024.xml", "<S_8>0.00", "<S_8>1.00", "ergeben nicht"), ("jpk", "2024.xml", "<S_6>0.00", "<S_6>1.00", "Umsatz"),
                ("jpk", "2024.xml", "<C_1>", "<C_1>1", "Kontrollsummen"), ("jpk", "2024.xml", "<D_1>2<", "<D_1>3<", "ohne Lücke")):
            with self.subTest(f"{name} {alt}"):
                ziel, _ = self.schreiben(name)
                self.aendern(ziel / datei, alt, neu)
                self.assertIn(befund, self.lesen(name, ziel))

    def test_a_schema_naming_another_by_its_web_address(self):
        kopf = '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"'
        (self.ordner / "typen.xsd").write_text(f'{kopf} targetNamespace="urn:t"><xs:simpleType name="T"><xs:restriction base="xs:string"><xs:maxLength value="3"/>'
                                               "</xs:restriction></xs:simpleType></xs:schema>", encoding="utf-8")
        haupt = self.ordner / "haupt.xsd"
        haupt.write_text(f'{kopf} xmlns:t="urn:t"><xs:import namespace="urn:t" schemaLocation="http://example.org/x/typen.xsd"/><xs:element name="A" type="t:T"/></xs:schema>',
                         encoding="utf-8")
        for t in ("abc", "abcd"):
            (self.ordner / f"{t}.xml").write_text(f"<A>{t}</A>", encoding="utf-8")
        befunde = export.gegen_schemata([(haupt, [self.ordner / "abc.xml", self.ordner / "abcd.xml"])])
        if befunde is None:
            self.skipTest("lxml")
        self.assertTrue(befunde and all("abcd.xml" in x for x in befunde), befunde)


class Programme(Basis):
    """The checks of others: a good file passes, a planted error is found."""

    def pruefer(self, name, daneben=None):
        ziel, _ = self.schreiben(name)
        def lauf():
            return standards.STANDARDS[name].programm(ziel, daneben or self.ordner, self.b, jahre(self.daten, self.b))
        ergebnis = lauf()
        if any(x is None for _, _, x in ergebnis):
            self.skipTest(ergebnis[0][0])
        self.assertEqual([x for _, _, x in ergebnis], [[] for _ in ergebnis])
        return ziel, lambda: " ".join(z for _, _, x in lauf() for z in x)

    def test_fec(self):
        ziel, lauf = self.pruefer("fec")
        datei = next(ziel.glob("*2024*"))
        gut = datei.read_bytes()
        for suchen, ersetzen in (("\t0,00\t", "\t0,01\t"), ("\tValidDate", "\tDatum"), ("\t20240101\t", "\t20240230\t"), ("\t1\t", "\t2\t")):
            self.aendern(datei, suchen, ersetzen)
            self.assertIn("2024", lauf(), ersetzen)
            datei.write_bytes(gut)
        self.assertEqual(lauf(), "")

    def test_hledger(self):
        ziel, lauf = self.pruefer("hledger")
        datei = ziel / "Haushalt.journal"
        gut = datei.read_bytes()
        konto = next(z for z in gut.decode().splitlines() if z.startswith("account Vermögen:Konto"))
        # an entry that does not add up: its last line one euro more
        zeile = next(z for z in gut.decode().split("\n\n") if " (2) " in z).splitlines()[-1]
        self.assertRegex(zeile, r"\.\d\d EUR$")
        for suchen, ersetzen in ((" EUR = ", " EUR = 1"), (konto + "\n", ""), ("commodity 1000.00 EUR\n", ""), (zeile, zeile.replace(".", "1."))):
            self.aendern(datei, suchen, ersetzen)
            self.assertTrue(lauf(), suchen)
            datei.write_bytes(gut)
        jahr = max(self.b.jahre)
        self.b.jahre[jahr] = (self.b.jahre[jahr][0], self.b.jahre[jahr][1] + 1)
        self.assertIn("laut Haushalt", lauf())

    def test_datev(self):
        ziel, lauf = self.pruefer("datev")
        datei = next(ziel.glob("*2024.csv"))
        gut = datei.read_bytes()
        for suchen, ersetzen in (('"S";"EUR"', '"X";"EUR"'), (";0101;", ";3102;"), ('"EXTF";700', '"EXTF";600'), ("Belegdatum", "Tag")):
            self.aendern(datei, suchen, ersetzen, "cp1252")
            self.assertIn("2024", lauf(), ersetzen)
            datei.write_bytes(gut)
        self.assertEqual(lauf(), "")

    def schemata(self):
        if not (ordner := os.environ.get("PYTAXDE_SCHEMATA")):
            self.skipTest("PYTAXDE_SCHEMATA")
        shutil.copytree(ordner, self.ordner / "Schemata")
        return self.ordner

    def test_iso(self):
        ziel, lauf = self.pruefer("iso21378", self.schemata())
        for tabelle, suchen, ersetzen in (("GlDetails", "<CrDbInd>D", "<CrDbInd>DD"), ("GlTrialBalance", "<FiscYr>", "<FiscYr>x"), ("BasCurrency", "<CurNm>", "<Neu/><CurNm>")):
            self.aendern(ziel / f"2024/Adc{tabelle}.xml", suchen, ersetzen)
            self.assertIn(f"Adc{tabelle}.xml", lauf())

    def test_jpk(self):
        ziel, lauf = self.pruefer("jpk", self.schemata())
        datei = ziel / "2024.xml"
        gut = datei.read_bytes()
        for suchen, ersetzen in (("<S_12_1>", "<S_12_1>x"), ("<KodUrzedu>0402", "<KodUrzedu>9999"), ("<Z_1>1</Z_1>", ""), ("<etd:NIP>9", "<etd:NIP>0")):
            self.aendern(datei, suchen, ersetzen)
            self.assertIn("2024.xml", lauf(), ersetzen)
            datei.write_bytes(gut)


class Downloads(Basis):
    def test_one_file_as_it_is_several_as_an_archive(self):
        angebot = downloads.ablegen(self.daten, self.ordner, HEUTE)
        self.assertEqual([x["name"] for x in angebot], [n for n, _, _ in downloads.FORMATE.values()])
        endungen = {k: Path(x["href"]).suffix for k, x in zip(downloads.FORMATE, angebot)}
        self.assertEqual({k: v for k, v in endungen.items() if v != ".zip"}, {"beancount": ".beancount", "hledger": ".journal"})
        for x in angebot:
            datei = self.ordner / x["href"]
            self.assertTrue(datei.stat().st_size)
            if datei.suffix == ".zip":
                with zipfile.ZipFile(datei) as z:
                    self.assertIsNone(z.testzip())
                    self.assertGreater(len(z.namelist()), 1)

    def test_an_archive_holds_what_the_command_writes(self):
        for name in standards.STANDARDS:
            with self.subTest(name):
                ziel, _ = self.schreiben(name)
                datei, inhalt = downloads.paket(self.daten, name, HEUTE)
                geschrieben = {d.relative_to(ziel).as_posix(): d.read_bytes() for d in ziel.rglob("*") if d.is_file()}
                if datei.endswith(".zip"):
                    with zipfile.ZipFile(io.BytesIO(inhalt)) as z:
                        self.assertEqual({n: z.read(n) for n in z.namelist()}, geschrieben)
                else:
                    self.assertEqual({datei: inhalt}, geschrieben)

    def test_nothing_without_books(self):
        self.assertEqual(downloads.liste({"erklaerungen": {}}), [])
        self.assertIsNone(downloads.paket({"erklaerungen": {}}, "fec"))
        self.assertIsNone(downloads.paket(self.daten, "../x"))

    def test_the_viewer_serves_them(self):
        s = anzeige.server(BEISPIELE)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            def hole(pfad):
                with urllib.request.urlopen(f"http://127.0.0.1:{s.server_address[1]}/{pfad}") as r:
                    return r.headers, r.read()
            angebot = json.loads(hole("daten.json")[1])["downloads"]
            self.assertEqual(len(angebot), len(downloads.FORMATE))
            kopf, inhalt = hole(next(x["href"] for x in angebot if x["name"].startswith("FEC")))
            self.assertIn("attachment", kopf["Content-Disposition"])
            self.assertTrue(inhalt)
            with self.assertRaises(urllib.error.HTTPError) as f:
                hole("download/x")
            f.exception.close()
            self.assertEqual(f.exception.code, 404)
        finally:
            s.shutdown()
            s.server_close()


class Befehl(unittest.TestCase):
    def test_the_command(self):
        with tempfile.TemporaryDirectory() as t:
            for d in BEISPIELE.iterdir():
                if d.is_file():
                    shutil.copy(d, t)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {export.VARIABLE: ""}), mock.patch.object(shutil, "which", return_value=None):
                self.assertEqual(pytaxde.main([t, "--standard"]), 0, out.getvalue())
            for modul in standards.STANDARDS.values():
                self.assertTrue(any((Path(t) / "Export" / modul.ORDNER).iterdir()))
        self.assertEqual(out.getvalue().count("verglichen (PyTaxDE): in Ordnung"), len(standards.STANDARDS))
        self.assertIn("nicht geprüft, verificateur-fec fehlt", out.getvalue())

    def test_a_program_in_one_of_several_folders(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {export.VARIABLE: os.pathsep.join(("", str(Path(t) / "a"), str(Path(t) / "b")))}):
            self.assertIsNone(export.skript(fec.PRUEFER))
            datei = Path(t) / "b" / fec.PRUEFER
            datei.parent.mkdir(parents=True)
            datei.touch()
            self.assertEqual(export.skript(fec.PRUEFER), datei)


if __name__ == "__main__":
    unittest.main()
