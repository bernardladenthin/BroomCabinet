#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books in the OECD's SAF-T 2.0 (taxde/export_saft.py): python export_saft_test.py"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

import pytaxde
from geschaeftsbericht_test import mit_kredit
from taxde import export, export_saft as saft, export_z3 as z3
from taxde.buchfuehrung import buecher

BEISPIELE = Path(__file__).resolve().parent / "example"
HEUTE = date(2026, 1, 2)
# just enough of a schema: the root and its namespace
SCHEMA = f"""<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" targetNamespace="{saft.NS}" elementFormDefault="qualified">
<xs:element name="%s"/></xs:schema>"""


def hat_lxml() -> bool:
    try:
        import lxml.etree  # noqa: F401
    except ImportError:
        return False
    return True


class Saft(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.ordner = Path(t.name)
        self.daten = mit_kredit()
        self.b = buecher(self.daten)

    def schreiben(self, jahre=()):
        texte = saft.texte(self.daten, self.b, jahre, HEUTE)
        export.schreiben(texte, self.ordner)
        return {int(n[:4]): saft.lesen(self.ordner / n) for n in texte}

    def befunde(self, d):
        return " ".join(saft.pruefen(d, self.b))

    def test_what_is_read_back_is_what_the_books_say(self):
        d = self.schreiben()
        self.assertEqual(saft.pruefen(d, self.b), [])
        self.assertEqual(sorted(d), sorted(self.b.jahre))
        self.assertGreater(len(d), 1)
        ab = date(min(d), 1, 1)
        self.assertEqual(sum(len(x["saetze"]) for x in d.values()), sum(s.datum >= ab for s in self.b.saetze))
        for j, x in d.items():
            ist = {k: e for k, _, e in x["konten"] if e and k.startswith(("Vermögen", "Schulden"))}
            self.assertEqual(ist, {":".join(k): v for k, v in self.b.stand(date(j, 12, 31)).items() if v and k[0] in ("Vermögen", "Schulden")})

    def test_the_same_numbers_as_the_tables_for_the_audit(self):
        journal = {}
        for n, _, tag, konto, betrag, *_ in z3.tabellen(self.daten, self.b)["Journal"]:
            journal.setdefault((n, tag), []).append((konto, betrag))
        saetze = {(n, tag): zeilen for d in self.schreiben().values() for n, tag, _, zeilen in d["saetze"]}
        self.assertEqual(saetze, {k: v for k, v in journal.items() if k[1].year in self.b.jahre})

    def test_one_year_alone(self):
        alle, eins = self.schreiben(), self.schreiben((2024,))
        self.assertEqual(eins, {2024: alle[2024]})
        self.assertTrue(any(a for _, a, _ in eins[2024]["konten"]))

    def test_texts_of_every_kind(self):
        s = next(s for s in self.b.saetze if s.datum.year == 2024)
        s.text, s.zweck = "A & <B>\x00\n„C“ " + "x" * 300, ""
        self.assertEqual(self.befunde(self.schreiben()), "")
        t = (self.ordner / "2024.xml").read_text(encoding="utf-8")
        self.assertIn("<Description>A &amp; &lt;B&gt; „C“ xxx", t)
        s.text = "\x01"
        self.assertEqual(self.befunde(self.schreiben()), "")

    def test_long_accounts_stay_two(self):
        a, b = ("Ausgaben", "x" * 80, "a"), ("Ausgaben", "x" * 80, "b")
        self.assertEqual({len(saft.konto_id(k)) for k in (a, b)}, {70})
        self.assertNotEqual(saft.konto_id(a), saft.konto_id(b))
        self.assertEqual(saft.konto_id(("Ausgaben", "Wohnen")), "Ausgaben:Wohnen")

    def test_changed_figures_are_found(self):
        d = self.schreiben()
        n, tag, offen, zeilen = d[2024]["saetze"][0]
        d[2024]["saetze"][0] = (n, tag, offen, [(zeilen[0][0], zeilen[0][1] + D("0.01")), *zeilen[1:]])
        for x in ("geht nicht auf", "ergeben nicht", "Anzahl, Soll und Haben", "steht anders in den Büchern"):
            self.assertIn(x, self.befunde(d))

        d = self.schreiben()
        d[2024]["saetze"].pop()
        self.assertIn("steht anders in den Büchern", self.befunde(d))

        d = self.schreiben()
        i = next(i for i, k in enumerate(d[2024]["konten"]) if k[0].startswith("Vermögen"))
        k, a, e = d[2024]["konten"][i]
        d[2024]["konten"][i] = (k, a + 1, e + 1)
        for x in ("beginnt mit", "statt 0 €", "Reinvermögen"):
            self.assertIn(x, self.befunde(d))

        d = self.schreiben()
        benutzt = d[2024]["saetze"][0][3][0][0]
        d[2024]["konten"] = [k for k in d[2024]["konten"] if k[0] != benutzt]
        self.assertIn(f"Konto {benutzt} fehlt im Kontenplan", self.befunde(d))

        d = self.schreiben()
        n, tag, offen, zeilen = d[2024]["saetze"][0]
        d[2024]["saetze"][0] = (n, date(2023, 12, 31), offen, zeilen)
        self.assertIn("liegt nicht im Zeitraum", self.befunde(d))

    def test_a_wrong_structure_is_found(self):
        self.schreiben((2024,))
        datei = self.ordner / "2024.xml"
        gut = datei.read_text(encoding="utf-8")
        for alt, neu, befund in (("<Period>", "<Perioda>", "Period fehlt"), ("<Name>Haushalt</Name>", "", "Name fehlt"),
                                 ("<Name>Haushalt</Name>", "<Name>" + "x" * 71 + "</Name>", "passt nicht"), ("<Amount>", "<Amount>-", "passt nicht"),
                                 ("<DefaultCurrencyCode>EUR", "<DefaultCurrencyCode>EURO", "passt nicht"), ("</Header>", "<Neu/></Header>", "nicht an der richtigen Stelle")):
            t = gut.replace(alt, neu)
            if alt == "<Period>":
                t = t.replace("</Period>", "</Perioda>")
            self.assertNotEqual(t, gut)
            datei.write_text(t, encoding="utf-8")
            self.assertIn(befund, " ".join(saft.pruefen({2024: saft.lesen(datei)})), alt)

    def test_the_schema(self):
        self.schreiben((2024,))
        dateien = [self.ordner / "2024.xml"]
        (self.ordner / "gut.xsd").write_text(SCHEMA % "AuditFile", encoding="utf-8")
        (self.ordner / "anders.xsd").write_text(SCHEMA % "Anders", encoding="utf-8")
        with mock.patch.object(export, "werkzeug", return_value=None):
            self.assertIsNone(saft.gegen_schema(self.ordner / "gut.xsd", dateien))
        with mock.patch.object(export, "werkzeug", return_value=sys.executable):
            gut, anders = (saft.gegen_schema(self.ordner / n, dateien) for n in ("gut.xsd", "anders.xsd"))
            kaputt = saft.gegen_schema(self.ordner / "fehlt.xsd", dateien)
        if hat_lxml():
            self.assertEqual(gut, [])
            self.assertIn("AuditFile", " ".join(anders))
            self.assertTrue(kaputt)
        else:
            self.assertEqual((gut, anders, kaputt), (None, None, None))

    def test_lxml_of_the_user_alone(self):
        """`pip install --user lxml` is found, a file in the current folder is not taken for a module."""
        umgebung = {"APPDATA": str(self.ordner), "HOME": str(self.ordner)}
        with mock.patch.dict(os.environ, umgebung), mock.patch.object(export, "werkzeug", return_value=sys.executable):
            _, zeilen = export.lauf([sys.executable, "-E", "-c", "import site; print(site.ENABLE_USER_SITE is False, site.getusersitepackages(), sep='\\n')"])
            if zeilen[0] == "True" or not Path(zeilen[1]).is_relative_to(self.ordner):
                self.skipTest("no packages of the user in this environment")
            paket = Path(zeilen[1]) / "lxml"
            paket.mkdir(parents=True)
            (paket / "__init__.py").write_text("raise SystemExit(7)", encoding="utf-8")
            (self.ordner / "json.py").write_text("raise SystemExit(9)", encoding="utf-8")
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(self.ordner)
            self.assertEqual(export.gegen_schemata([]), ["Exit 7"])

    def test_the_command(self):
        for d in BEISPIELE.iterdir():
            if d.is_file():
                shutil.copy(d, self.ordner)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(pytaxde.main([str(self.ordner), "--saft"]), 0, out.getvalue())
        self.assertTrue(list((self.ordner / "Export" / saft.ORDNER).glob("*.xml")))
        self.assertIn("in Ordnung", out.getvalue())
        self.assertIn("Schema nicht geprüft", out.getvalue())


if __name__ == "__main__":
    unittest.main()
