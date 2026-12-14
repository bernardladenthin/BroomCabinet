#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books as a tax auditor takes them over (taxde/export_z3.py): python export_z3_test.py"""
import contextlib
import io
import shutil
import tempfile
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from xml.etree import ElementTree

import pytaxde
from geschaeftsbericht_test import mit_kredit
from taxde import export_z3 as z3
from taxde.buchfuehrung import buecher

BEISPIELE = Path(__file__).resolve().parent / "example"


class Z3(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.ordner = Path(t.name)
        self.daten = mit_kredit()
        self.b = buecher(self.daten)

    def schreiben(self, jahre=()):
        for n, t in z3.texte(self.daten, self.b, jahre).items():
            (self.ordner / n).write_bytes(t.encode("utf-8"))
        return z3.lesen(self.ordner)

    def test_what_is_read_back_is_what_the_books_say(self):
        t = self.schreiben()
        self.assertEqual(z3.pruefen(t), [])
        self.assertEqual(len({z["Nummer"] for z in t["Journal"]}), len(self.b.saetze))
        for j in sorted({s.datum.year for s in self.b.saetze}):
            ende = {tuple(z["Konto"].split(":")): z["Ende"] for z in t["Salden"] if z["Jahr"] == j and not z["Konto"].startswith(("Einnahmen", "Ausgaben"))}
            stand = {k: v for k, v in self.b.stand(date(j, 12, 31)).items() if v and k[0] not in ("Einnahmen", "Ausgaben")}
            self.assertEqual({k: v for k, v in ende.items() if v}, stand)

    def test_one_year_keeps_its_opening_balances(self):
        t = self.schreiben((2024,))
        self.assertEqual({z["Datum"].year for z in t["Journal"]}, {2024})
        self.assertEqual({z["Jahr"] for z in t["Salden"]}, {2024})
        self.assertTrue(any(z["Anfang"] for z in t["Salden"]))
        self.assertEqual(z3.pruefen(t), [])

    def test_text_with_every_separator(self):
        self.b.saetze[0].text, self.b.saetze[0].zweck = 'A; "B"\nC', "1;2"
        z = self.schreiben()["Journal"]
        self.assertIn(('A; "B" C', "1;2"), {(x["Text"], x["Zweck"]) for x in z})

    def test_the_order_the_standard_asks_for(self):
        self.schreiben()
        text = (self.ordner / "index.xml").read_text(encoding="utf-8")
        self.assertIn(f'<!DOCTYPE DataSet SYSTEM "{z3.DTD}">', text)
        for t in ElementTree.fromstring(text).iter("Table"):
            self.assertEqual([x.tag for x in t], ["URL", "Name", "Description", "Validity", "UTF8", "DecimalSymbol", "DigitGroupingSymbol", "VariableLength"])
            folge = list(dict.fromkeys(x.tag for x in t.find("VariableLength")))
            soll = ["ColumnDelimiter", "RecordDelimiter", "TextEncapsulator", "VariablePrimaryKey", "VariableColumn", "ForeignKey"]
            self.assertEqual(folge, soll[:len(folge)])

    def test_a_changed_amount_is_found(self):
        t = self.schreiben()
        t["Journal"][0]["Betrag"] += D("0.01")
        self.assertIn("geht nicht auf", " ".join(z3.pruefen(t)))
        self.assertIn("passt nicht zum Journal", " ".join(z3.pruefen(t)))
        t["Konten"].pop()
        self.assertIn("fehlt in Konten", " ".join(z3.pruefen(t)))

    def test_the_command(self):
        for d in BEISPIELE.iterdir():
            if d.is_file():
                shutil.copy(d, self.ordner)
        (self.ordner / z3.DTD).write_text("x", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(pytaxde.main([str(self.ordner), "--z3"]), 0, out.getvalue())
        self.assertIn("in Ordnung", out.getvalue())
        self.assertTrue((self.ordner / "Export" / z3.ORDNER / z3.DTD).is_file())


if __name__ == "__main__":
    unittest.main()
