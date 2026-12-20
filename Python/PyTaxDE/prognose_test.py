#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""`haushalt: prognose:` (taxde/prognose.py): read and checked, the three methods, which years count, and that
nothing of it reaches the checked part.
python prognose_test.py"""
import unittest
from decimal import Decimal as D

from taxde import gesamt
from taxde.ergebnis import als_json
from taxde.ergebnis import lesen as json_lesen
from taxde.haushalt import anzeige, haushalt
from taxde.prognose import lesen, rechnen, steigung, zaehlt
from taxde.regeln import regeln

JAHRE = [{"jahr": 2021, "netto": D("10100"), "ersparnis": D("3100")},
         {"jahr": 2022, "netto": D("16200"), "ersparnis": D("5000")},
         {"jahr": 2023, "netto": D("19100"), "ersparnis": D("2000")},
         {"jahr": 2024, "netto": D("30100"), "ersparnis": D("8000")}]


def konfig(*linien, bis=2027):
    return lesen({"bis": bis, "linien": list(linien)})


class Lesen(unittest.TestCase):
    def test_block_as_written(self):
        k = konfig({"bezeichnung": "A", "methode": "ersparnis", "jahre": 3}, {"bezeichnung": "B", "methode": "trend"},
                   {"bezeichnung": "C", "methode": "betrag", "je_jahr": 12000, "notiz": "geschätzt"})
        self.assertEqual(k["bis"], 2027)
        self.assertEqual(k["linien"][0], {"bezeichnung": "A", "methode": "ersparnis", "notiz": "", "jahre": 3})
        self.assertEqual(k["linien"][2], {"bezeichnung": "C", "methode": "betrag", "notiz": "geschätzt", "je_jahr": D("12000")})

    def test_mistakes_are_errors(self):
        a = {"bezeichnung": "A", "methode": "trend"}
        for falsch, teil in (("2040", "muss ein Block sein"),
                             ({"bis": 2040, "linien": [a], "ab": 2020}, "unbekannte Angabe ab"),
                             ({"linien": [a]}, "bis fehlt"),
                             ({"bis": 2040}, "linien fehlt"),
                             ({"bis": 2040, "linien": [{"methode": "trend"}]}, "bezeichnung und methode"),
                             ({"bis": 2040, "linien": [{**a, "methode": "kurve"}]}, "methode 'kurve'"),
                             ({"bis": 2040, "linien": [{**a, "zins": 1}]}, "unbekannte Angabe zins"),
                             ({"bis": 2040, "linien": [{**a, "jahre": 1}]}, "ganze Zahl ab 2"),
                             ({"bis": 2040, "linien": [{**a, "je_jahr": 5}]}, "nur bei methode betrag"),
                             ({"bis": 2040, "linien": [{"bezeichnung": "C", "methode": "betrag"}]}, "braucht je_jahr"),
                             ({"bis": 2040, "linien": [{"bezeichnung": "C", "methode": "betrag", "je_jahr": 1, "jahre": 2}]}, "kennt jahre nicht")):
            with self.assertRaises(ValueError) as c:
                lesen(falsch)
            self.assertIn(teil, str(c.exception))

    def test_household_carries_the_block_and_rejects_a_wrong_one(self):
        R = regeln(2026)
        d = {"jahr": 2026, "haushalt": {"prognose": {"bis": 2030, "linien": [{"bezeichnung": "A", "methode": "trend"}]}}}
        a = anzeige(haushalt(d, R))
        self.assertEqual(a["prognose"]["bis"], 2030)
        self.assertNotIn("prognose", anzeige(haushalt({"jahr": 2026, "haushalt": {"stand": "2026-12"}}, R)))
        with self.assertRaises(ValueError):
            haushalt({"jahr": 2026, "haushalt": {"prognose": {"bis": 2030}}}, R)


class Rechnen(unittest.TestCase):
    def test_saving_is_the_mean_of_the_years_asked_for(self):
        p = rechnen(JAHRE, konfig({"bezeichnung": "alle", "methode": "ersparnis"},
                                  {"bezeichnung": "zwei", "methode": "ersparnis", "jahre": 2}))
        alle, zwei = p["linien"]
        self.assertEqual((p["ab"], p["bis"]), (2024, 2027))
        self.assertEqual((alle["je_jahr"], alle["grundlage"]), (D("4525.00"), "mittlere Ersparnis 2021–2024"))
        self.assertEqual((zwei["je_jahr"], zwei["grundlage"]), (D("5000.00"), "mittlere Ersparnis 2023–2024"))
        self.assertEqual(zwei["werte"], [{"jahr": 2024, "betrag": D("30100.00")}, {"jahr": 2025, "betrag": D("35100.00")},
                                         {"jahr": 2026, "betrag": D("40100.00")}, {"jahr": 2027, "betrag": D("45100.00")}])

    def test_trend_is_the_least_squares_slope_of_the_net_worth(self):
        # by hand: the years as -1.5, -0.5, 0.5, 1.5 times each value's distance from the mean, over 5
        self.assertEqual(steigung([j["netto"] for j in JAHRE]), D("6290"))
        self.assertEqual(steigung([D("5"), D("5"), D("5")]), D("0"))
        t = rechnen(JAHRE, konfig({"bezeichnung": "T", "methode": "trend"}))["linien"][0]
        self.assertEqual((t["je_jahr"], t["grundlage"]), (D("6290.00"), "Trend des Reinvermögens 2021–2024"))
        self.assertEqual(t["werte"][-1], {"jahr": 2027, "betrag": D("48970.00")})      # from the last net worth, not from the line

    def test_own_amount_and_a_falling_line(self):
        b = rechnen(JAHRE, konfig({"bezeichnung": "B", "methode": "betrag", "je_jahr": "-1000.50"}))["linien"][0]
        self.assertEqual((b["je_jahr"], b["grundlage"]), (D("-1000.50"), "eigene Annahme"))
        self.assertEqual([w["betrag"] for w in b["werte"]], [D("30100.00"), D("29099.50"), D("28099.00"), D("27098.50")])

    def test_too_few_years_say_so_and_draw_nothing(self):
        p = rechnen(JAHRE[-1:], konfig({"bezeichnung": "T", "methode": "trend"}, {"bezeichnung": "E", "methode": "ersparnis"},
                                       {"bezeichnung": "D", "methode": "ersparnis", "jahre": 3}))
        t, e, d = p["linien"]
        self.assertEqual((t["werte"], d["werte"]), ([], []))
        self.assertIn("reichen die Jahre nicht (1 ", t["hinweis"])
        self.assertEqual((e["je_jahr"], e["grundlage"]), (D("8000.00"), "mittlere Ersparnis 2024"))
        leer = rechnen([], konfig({"bezeichnung": "T", "methode": "trend"}))
        self.assertEqual(leer["linien"], [])
        self.assertIn("Dezember", leer["hinweis"])

    def test_an_end_before_the_last_year_leaves_no_values(self):
        self.assertEqual(rechnen(JAHRE, konfig({"bezeichnung": "T", "methode": "trend"}, bis=2020))["linien"][0]["werte"], [])


def block(jahr, netto, ersparnis, bis, prognose=None):
    h = {"summen": {"vermoegen": {"netto": D(netto)}, **({"ist": {"ersparnis": D(ersparnis), "bis": bis}} if bis else {})},
         **({"prognose": prognose} if prognose else {})}
    return {"anzeige": {"jahr": jahr, "haushalt": h}}


class Jahre(unittest.TestCase):
    def test_a_year_counts_once_its_bookings_reach_december(self):
        self.assertTrue(zaehlt(2026, {"bis": "2026-12-01"}))
        self.assertFalse(zaehlt(2026, {"bis": "2026-11-30"}))
        self.assertFalse(zaehlt(2027, {"bis": "2026-12-31"}))
        self.assertFalse(zaehlt(2026, None))

    def test_newest_block_decides_and_a_year_just_begun_does_not_count(self):
        alt = konfig({"bezeichnung": "alt", "methode": "trend"}, bis=2030)
        neu = konfig({"bezeichnung": "neu", "methode": "ersparnis"}, bis=2040)
        p = gesamt._prognose({"a": block(2024, "100", "40", "2024-12-30", alt), "b": block(2025, "160", "60", "2025-12-31"),
                              "c": block(2026, "170", "10", "2026-02-03", neu), "ohne": {"fehler": "x"},
                              "steuer": {"anzeige": {"jahr": 2025}}})["prognose"]
        self.assertEqual((p["ab"], p["bis"]), (2025, 2040))
        self.assertEqual([(x["bezeichnung"], x["je_jahr"]) for x in p["linien"]], [("neu", D("50.00"))])
        self.assertEqual(gesamt._prognose({"a": block(2024, "100", "40", "2024-12-30")}), {})     # nobody asks: nothing

    def test_blocks_that_were_through_json(self):
        # as gesamt.bauen hands them over: every whole number of the block has become a Decimal
        k = konfig({"bezeichnung": "drei", "methode": "ersparnis", "jahre": 3}, {"bezeichnung": "T", "methode": "trend", "jahre": 2}, bis=2030)
        bloecke = json_lesen(als_json({"a": block(2023, "50", "30", "2023-12-29"), "b": block(2024, "100", "40", "2024-12-30"),
                                       "c": block(2025, "160", "50", "2025-12-31", k)}))
        self.assertIsInstance(bloecke["c"]["anzeige"]["haushalt"]["prognose"]["bis"], D)
        p = gesamt._prognose(bloecke)["prognose"]
        self.assertEqual((p["ab"], p["bis"]), (2025, 2030))
        self.assertEqual([(x["je_jahr"], x["werte"][-1]) for x in p["linien"]],
                         [(D("40.00"), {"jahr": 2030, "betrag": D("360.00")}), (D("60.00"), {"jahr": 2030, "betrag": D("460.00")})])


if __name__ == "__main__":
    unittest.main()
