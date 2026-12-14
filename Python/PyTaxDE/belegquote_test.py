#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""How well the books are evidenced, and the sample (taxde/belegquote.py): python belegquote_test.py"""
import contextlib
import io
import unittest
from decimal import Decimal as D
from pathlib import Path

import pytaxde
from export_test import buchung
from taxde import belegquote as bq


def daten(buchungen, **anzeige):
    return {"erklaerungen": {"2023.yaml": {"anzeige": {"jahr": 2023, "haushalt": {"buchungen": buchungen, "vermoegen": anzeige.pop("werte", [])}, **anzeige}}}}


def b(tag, betrag, text, **mehr):
    return {**buchung(tag, betrag, text, "essen"), "zweck": "", "vertrag": "", "datei": "auszug.pdf", **mehr}


def lesen(**texte):
    return {f"{n}.pdf": bq.beleg(f"{n}.pdf", t) for n, t in texte.items()}


class Lesen(unittest.TestCase):
    def test_amounts_and_days(self):
        x = bq.beleg("2023-04-02 Rechnung.pdf", "vom 1.3.23, netto 1.234,50 EUR, USD 1,234.56, Nr. 20230305, 12,345 l, am 31.02.2023, Wert 640.000 €.")
        self.assertEqual(x.betraege, {123450, 123456, 64000000})
        self.assertEqual({str(t) for t in x.tage}, {"2023-03-01", "2023-03-05", "2023-04-02"})


class Stufen(unittest.TestCase):
    def stufe(self, buchung_, **texte):
        return [x[1:] for x in bq.buchungen(daten([buchung_]), lesen(**texte))[2023]]

    def test_amount_day_and_a_rare_word_make_a_receipt(self):
        kauf = b("2023-05-10", -12.5, "Laden Sonnenblume")
        self.assertEqual(self.stufe(kauf, a="Sonnenblume 07.05.2023 Summe 12,50"), [("gefunden", "a.pdf")])
        for text in ("Sonnenblume 07.05.2023 Summe 12,51", "Sonnenblume 09.05.2021 Summe 12,50", "Nordwind 07.05.2023 Summe 12,50"):
            self.assertEqual(self.stufe(kauf, a=text), [("Auszug", "auszug.pdf")], text)

    def test_a_word_every_receipt_has_tells_nothing(self):
        texte = {f"r{i}": "Laden 07.05.2023 Summe 12,50" for i in range(5)}
        self.assertEqual(self.stufe(b("2023-05-10", -12.5, "Laden"), **texte), [("Auszug", "auszug.pdf")])

    def test_a_statement_is_no_receipt(self):
        self.assertEqual(self.stufe(b("2023-05-10", -12.5, "Sonnenblume"), Kontoauszug_5="Sonnenblume 07.05.2023 12,50"), [("Auszug", "auszug.pdf")])

    def test_a_regular_receipt_stands_for_its_own_booking_only(self):
        zwei = [b("2023-05-10", -12.5, "Sonnenblume", belege=["a.pdf"]), b("2023-05-20", -12.5, "Sonnenblume", vertrag="Abo"),
                b("2023-05-21", -3, "Eigenes Konto", umbuchung=True)]
        x = bq.buchungen(daten(zwei), lesen(a="Sonnenblume 07.05.2023 12,50"))[2023]
        self.assertEqual([y[1:] for y in x], [("Beleg", "a.pdf"), ("Vertrag", "Abo")])
        self.assertEqual(bq.quote(x), {"Beleg": D("12.5"), "gefunden": 0, "Vertrag": D("12.5"), "Auszug": 0})


class ImBeleg(unittest.TestCase):
    def wie(self, betrag, rechnung, text, name="a.pdf"):
        posten = {"bezeichnung": "P", "exakt": D(str(betrag)), "rechnung": rechnung, "belege": [{"angabe": name, "dateien": [name]}]}
        x, = bq.im_beleg(daten([], abschnitte=[{"posten": [posten]}]), {name: bq.beleg(name, text)} if text else {})
        return x[3]

    def test_the_amount_its_parts_or_the_whole_of_a_share(self):
        self.assertEqual(self.wie(5, "Betrag", "zu zahlen 5,00"), "drin")
        self.assertEqual(self.wie(5, "2,00 + 3,00 €", "2,00 und 3,00"), "drin")
        self.assertEqual(self.wie(5, "2,00 + 3,00 €", "2,00 und 4,00"), "nicht")
        self.assertEqual(self.wie(1.69, "Betrag × 20 % Anteil", "Summe 8,43"), "drin")
        self.assertEqual(self.wie(1.69, "Betrag × 20 % Anteil", "Summe 8,60"), "nicht")
        self.assertEqual(self.wie(6, "Σ 12 Monatsbeträge (30,00 €) × 20 %", "30,00"), "nicht")

    def test_a_picture_and_a_statement(self):
        self.assertEqual(self.wie(5, "Betrag", ""), "bild")
        self.assertEqual(self.wie(5, "Betrag", "5,00", "Kontoauszug 3.pdf"), "auszug")


class Stichprobe(unittest.TestCase):
    def test_every_euro_has_the_same_chance(self):
        liste = [(b("2023-01-01", -1, f"klein {i}"), "Auszug", "") for i in range(100)] + [(b("2023-06-01", 100, "groß"), "Auszug", "")]
        oft = [bq.stichprobe(liste, 10, s) for s in range(50)]
        self.assertTrue(all(any(x[0]["text"] == "groß" for x in p) for p in oft))          # larger than a step: always
        self.assertAlmostEqual(sum(len(p) - 1 for p in oft) / 50, 5, delta=.6)             # the small ones hold the other half
        self.assertEqual(bq.stichprobe(liste, 10, 2023), bq.stichprobe(liste, 10, 2023))
        self.assertEqual(bq.stichprobe([], 10), [])


class Befehl(unittest.TestCase):
    def test_the_example(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(pytaxde.main([str(Path(__file__).resolve().parent / "example"), "--belegquote", "5"]), 0)
        for was in ("Anteil am bewegten Geld", "am meisten Geld ohne Beleg", "Stichprobe 2026"):
            self.assertIn(was, out.getvalue())


if __name__ == "__main__":
    unittest.main()
