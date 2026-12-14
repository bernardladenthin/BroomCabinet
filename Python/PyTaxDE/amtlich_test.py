#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The tax office's calculation read from ELSTER's files (taxde/amtlich.py), on invented texts: python amtlich_test.py"""
import contextlib
import io
import shutil
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

import pytaxde
from taxde import amtlich
from taxde.kontoauszug import pdf_text

BEISPIEL = Path(__file__).resolve().parent / "example" / "beispiel-2025-jobwechsel.yaml"

# the figures of the example's fictitious notice in the layout of ELSTER
EINZELN = """ELSTER       Steuernummer (keine)                                                  01.02.2026
       UFA 10
                                                        {art}
                                                       für  2025  über
                                                       Einkommensteuer
       | Festgesetzt werden                |       8.563,00     |       0,00      |                     |
       | Abzug vom Lohn                    |      -7.244,00     |       0,00      |                     |
       | verbleibende Beträge              |       1.319,00     |       0,00      |    1.319,00         |
       Einkünfte aus nichtselbständiger Arbeit
         Bruttoarbeitslohn . . . . . . . . . . . . . . . . .   57.097
         ab
           Arbeitnehmer-Pauschbetrag . . . . . . . . . . . .   -2.235
             10 Tage x   20 km x      €. . .   60,00
         Einkünfte . . . . . . . . . . . . . . . . . . . . .   54.862. . . . . . . . . . . . . .   54.862
       Sonstige Einkünfte
         Einkünfte aus Leistungen  . . . . . . . . . . . . . .  1.191
         Einkünfte . . . . . . . . . . . . . . . . . . . . . .  1.191. . . . . . . . . . . . . . .  1.191
         Gesamtbetrag der Einkünfte  . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .   56.053
          ab Kürzungsbetrag nach
           § 10 Abs. 1 Nr. 3 Buchst. a S. 4 EStG . . . . . . . . . . .   -193
          verbleiben . . . . . . . . . . . . . . . . . . . . . . . . .  9.999
          ab steuerfreie Arbeitgebererstattung . . . . . . . . . . .   -111
          verbleiben . . . . . . . . . . . . . . . . . . . . . . . . .  6.010. . .  6.010
          Summe der beschränkt abziehbaren Sonderausgaben  . . . . . . . . . . .   11.321. . . .  -11.321
          Summe der unbeschränkt abziehbaren Sonderausgaben  . . . . . . . . . . . . . . . . . .   -426
>>> ELSTER <<<                                                                     * Seite 2
ELSTER       Einkommen / zu versteuerndes Einkommen  . . . . . . . . . . . . . . . . . . . . . . . . .   44.306
       tarifliche Einkommensteuer  . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . .   {tarif}
          Summe und davon abziehbar  . . . . . . . . . . . . . . . . . . . . . . .  165  . . . . .   -165
       festzusetzende Einkommensteuer  . . . . . . . . . . . . . . . . . . . . . . . . . . . . .   8.563
         festzusetzender Solidaritätszuschlag  . . . . . . . . . . . . . . . . . . . . . . . . . .   0,00
       Erläuterungen
       Bemessungsgrundlage 1.234
"""
VERGLEICH = """ELSTERSteuernummer (keine)
                                           Vergleich
                                         für 2025 über
                                erklärte Daten / Bescheiddaten
  Bruttoarbeitslohn Ehemann/Person A . . . . . . . . . . . 50.100 . . . . 50.200 . . . . .  100
    Fortbildungskosten . . . . . . . . . . . . . . . . . . . . 60 . . . . . . 61
    Aufwendungen für Arbeitsmittel . . . . . . . . . . . . .  400 . . . . .  -*-
  Bruttoarbeitslohn Ehefrau/Person B . . . . . . . . . . . 40.300 . . . . 40.300
    Fortbildungskosten . . . . . . . . . . . . . . . . . . . . 70 . . . . . . 70
- Abzug vom Lohn . . . . . . . . . . . . . . . . . . . . . 18.100 . . . . 18.200
Verbleibender Betrag der Einkommensteuer . . . . . . . . . -1.500 . . . . -1.600
- Abzug vom Lohn . . . . . . . . . . . . . . . . . . . . . . 0,00 . . . . . 0,00
"""


def einzeln(art="Bescheiddaten", tarif="8.728"):
    return EINZELN.format(art=art, tarif=tarif)


class Lesen(unittest.TestCase):
    def test_the_lines_of_a_notice(self):
        a = amtlich.lesen(einzeln())
        self.assertEqual((a.jahr, a.art), (2025, amtlich.BESCHEID))
        w = a.werte
        self.assertEqual((w["erstattung"], w["erstattung_einkommensteuer"], w["abzug_vom_lohn"]), (D("-1319"), D("-1319"), D("7244")))
        self.assertEqual((w["einkuenfte_nichtselbstaendige_arbeit"], w["sonstige_einkuenfte"], w["kranken_pflege_basis"]), (54862, 1191, 6010))
        self.assertNotIn("bemessungsgrundlage_soli", w)                     # stands below the explanations only

    def test_the_kinds(self):
        self.assertEqual(amtlich.lesen(einzeln("Berechnung des Finanzamts")).art, amtlich.BESCHEID)
        self.assertEqual(amtlich.lesen(einzeln("Berechnung")).art, amtlich.BERECHNUNG)
        self.assertIsNone(amtlich.lesen("Rechnung für 2025 über 3 Stühle"))
        self.assertIsNone(amtlich.lesen(""))

    def test_interest_is_no_refund_of_tax(self):
        t = einzeln().replace("| Festgesetzt werden                |       8.563,00     |", "| Zinsen\n| Festgesetzt werden | 8.563,00 | -14,00 |")
        self.assertEqual(amtlich.lesen(t.replace("1.319,00         |", "1.305,00 |")).werte["erstattung"], -1319)

    def test_a_comparison_of_two_persons_takes_the_notice_side(self):
        w = amtlich.lesen(VERGLEICH).werte
        self.assertEqual((w["bruttoarbeitslohn"], w["bruttoarbeitslohn_b"]), (50200, 40300))
        self.assertEqual((w["fortbildungskosten"], w["fortbildungskosten_b"]), (61, 70))
        self.assertEqual((w["abzug_vom_lohn"], w["erstattung_einkommensteuer"]), (18200, 1600))
        self.assertNotIn("arbeitsmittel", w)

    def test_two_columns(self):
        t = einzeln().replace("57.097", "57.097.   41.000").replace("Arbeitnehmer", "Splittingtarif\n Arbeitnehmer")
        w = amtlich.lesen(t).werte
        self.assertEqual((w["bruttoarbeitslohn"], w["bruttoarbeitslohn_b"]), (57097, 41000))


class Vergleichen(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.ordner = Path(t.name)
        self.texte = {}
        yaml = BEISPIEL.read_text(encoding="utf-8").replace("bescheid:   ", 'bescheid:\n  belege: ["amt*.pdf"]\n#', 1)
        (self.ordner / "erklaerung.yaml").write_text(yaml, encoding="utf-8")
        ohne = mock.patch("taxde.kontoauszug.pdf_text", lambda p: self.texte[p.name] if p.name in self.texte else pdf_text(p))
        ohne.start()
        self.addCleanup(ohne.stop)

    def laufen(self, *argumente, **texte):
        self.texte = {f"{n}.pdf": t for n, t in texte.items()}
        for n in self.texte:
            (self.ordner / n).write_bytes(b"")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pytaxde.main([str(self.ordner), "--amtlich", *argumente])
        return code, out.getvalue()

    def test_the_example_meets_its_notice_in_every_line(self):
        code, out = self.laufen(amt1=einzeln())
        self.assertEqual(code, 0, out)
        self.assertIn("17 von 17 Zeilen gleich", out)

    def test_a_different_line_is_named(self):
        code, out = self.laufen(amt1=einzeln(tarif="8.828"))
        self.assertEqual(code, 1)
        self.assertRegex(out, r"tarifliche einkommensteuer +amtlich +8\.828,00 € +hier +8\.728,00 €")
        self.assertRegex(out, r"8\.828,00 € +unter bescheid: abgetippt")

    def test_before_sending_differs_but_the_notice_counts(self):
        code, out = self.laufen(amt1=einzeln(), amt2=einzeln("Berechnung", "8.828"))
        self.assertEqual(code, 0, out)
        self.assertIn("der Bescheid ist jünger", out)
        self.assertEqual(self.laufen(amt1=einzeln("Berechnung", "8.828"), amt2="")[0], 1)

    def test_a_file_by_name(self):
        datei = str(self.ordner / "neu.pdf")
        self.assertEqual(self.laufen(datei, neu=einzeln("Berechnung"))[0], 0)
        self.assertEqual(self.laufen(datei, neu=einzeln().replace("2025", "2024"))[0], 1)
        self.assertEqual(self.laufen(datei, neu="ein Brief")[0], 1)

    def test_the_wrong_year_and_none_at_all(self):
        code, out = self.laufen(amt1=einzeln().replace("2025", "2024"))
        self.assertEqual((code, "gehört zu 2024" in out), (1, True), out)
        shutil.copy(BEISPIEL, self.ordner / "erklaerung.yaml")
        code, out = self.laufen()
        self.assertEqual((code, "keine amtliche Berechnung" in out), (0, True), out)


if __name__ == "__main__":
    unittest.main()
