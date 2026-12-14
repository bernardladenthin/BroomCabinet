#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Receipts given to single bookings (taxde/belegzuordnung.py): python belegzuordnung_test.py

Shops, amounts and files are fictitious.
"""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import pytaxde
from taxde import belegzuordnung as bz, gesamt
from taxde.anzeige import daten_mit_links

JAHR = """jahr: 2024
haushalt:
  stand: 2024-12
  konten:
    - {bezeichnung: Giro, belege: [giro.csv], csv: {datum: Datum, betrag: Betrag, text: Text, trennzeichen: ";"}}
  regeln:
    - {muster: Eigenes, umbuchung: true}
    - {muster: ., kategorie: einkauf}
"""
GIRO = """Datum;Text;Betrag
05.01.2024;Lampenladen;-10,00
05.01.2024;Eigenes Konto;-10,00
06.01.2024;Markt Nord;-7,00
06.01.2024;Markt West;-7,00
"""


class Zuordnung(unittest.TestCase):
    def lauf(self, *eintraege, kopf=""):
        """({text of a booking: its receipts}, findings, the data)."""
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.ordner = o = Path(t.name)
        for n, inhalt in {"2024.yaml": JAHR, "giro.csv": GIRO, "Lampe/rechnung.txt": "x", "Lampe/bild/1.jpg": "x", "Lampe/desktop.ini": "x",
                          "bon.txt": "x", bz.DATEI: kopf + "belege_zu_buchungen:\n" + "".join(f"  - {e}\n" for e in eintraege)}.items():
            (o / n).parent.mkdir(parents=True, exist_ok=True)
            (o / n).write_text(inhalt, encoding="utf-8")
        d = gesamt.bauen(o)
        b = d["erklaerungen"]["2024.yaml"]["anzeige"]["haushalt"]["buchungen"]
        return {x["text"]: x["belege"] for x in b if x.get("belege")}, d["belege_zu_buchungen"]["befunde"], d

    def test_a_folder_is_every_file_in_it(self):
        b, befunde, _ = self.lauf("{datum: 2024-01-05, betrag: -10, beleg: Lampe}")        # the transfer of that amount is none
        self.assertEqual((b, befunde), ({"Lampenladen": ["Lampe/bild/1.jpg", "Lampe/rechnung.txt"]}, []))
        self.assertIn("Lampe/rechnung.txt", daten_mit_links(self.ordner)[1])                # and the viewer may open it

    def test_two_of_one_day_and_amount_need_a_name(self):
        b, befunde, _ = self.lauf("{datum: 2024-01-06, betrag: -7.00, beleg: bon.txt}")
        self.assertEqual((b, befunde), ({}, ["06.01.2024, -7.0 €: 2 Buchungen, konto: oder text: dazu"]))
        b, befunde, _ = self.lauf("{datum: 2024-01-06, betrag: -7.00, text: west, konto: Giro, beleg: [bon.txt, Lampe/rechnung.txt]}")
        self.assertEqual((b, befunde), ({"Markt West": ["bon.txt", "Lampe/rechnung.txt"]}, []))

    def test_what_does_not_fit_is_named(self):
        _, befunde, _ = self.lauf("{datum: 2024-01-07, betrag: -10, beleg: bon.txt}", "{datum: 2024-01-05, betrag: -10, beleg: weg.txt}",
                                  "{datum: 2024-01-05, betrag: -10, beleg: bon.txt}", "{datum: 2024-01-05, betrag: -10}",
                                  "{datum: 2024-01-05, betrag: -10, beleg: bon.txt, laden: x}")
        self.assertEqual([b.split(": ", 1)[1] for b in befunde[:3]], ["keine Buchung", "weg.txt nicht gefunden",
                                                                     "dieselbe Buchung doppelt (mehrere Belege in eine Liste)"])
        self.assertTrue(befunde[3].endswith("beleg fehlt") and befunde[4].endswith("unbekannte Angabe laden"))

    def test_a_wrong_file_is_a_finding_and_hides_nothing(self):
        b, befunde, d = self.lauf(kopf="ordner: x\n")
        self.assertEqual((b, befunde), ({}, ["unbekannte Angabe ordner"]))
        self.assertEqual(len(d["erklaerungen"]["2024.yaml"]["anzeige"]["haushalt"]["buchungen"]), 4)

    def test_the_run_names_it(self):
        for eintrag, code in (("{datum: 2024-01-05, betrag: -10, beleg: bon.txt}", 0), ("{datum: 2024-01-05, betrag: -11, beleg: bon.txt}", 1)):
            self.lauf(eintrag)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(pytaxde.main([str(self.ordner), "--belege"]), code)
            self.assertIn(f"1 Buchung mit Beleg, {'1 Befund' if code else '0 Befunde'}", out.getvalue())


if __name__ == "__main__":
    unittest.main()
