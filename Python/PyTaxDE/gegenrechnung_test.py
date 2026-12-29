#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The tax worked out again by GETTSIM (taxde/gegenrechnung.py): python gegenrechnung_test.py

The comparison is tested against an answer made up here. With GETTSIM installed (environment variable PYTAXDE_GETTSIM)
the real program is asked too; without it that test is skipped.
"""
import contextlib
import datetime as dt
import io
import unittest
from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

import pytaxde
from taxde import Rechner, gegenrechnung as g
from taxde.posten import fmt
from taxde.regeln import alle_jahre, regeln
from taxde.simulation import soli, tarif_veranlagung

BEISPIELE = Path(__file__).resolve().parent / "example"
SV = {"rv_an": 5580, "rv_ag": 5580, "kv_an": 5130, "pv_an": 1070, "av_an": 780}


def lohn(brutto, **sv):
    j = {"von": dt.date(2025, 1, 1), "bis": dt.date(2025, 12, 31)}
    return {"lohnsteuerbescheinigungen": [{"arbeitgeber": "X", **j, "brutto": brutto, "lohnsteuer": 0}],
            "arbeit": [], "werbungskosten": {}, "vorsorge": {"lohnsteuerbescheinigung": sv or SV}}


def antwort(auftrag: dict) -> dict:
    """What a program that agrees with PyTaxDE would say, the returns left to the test."""
    jahre = {}
    for j, a in auftrag.items():
        r = regeln(int(j))
        jahre[j] = {"tarif": [[float(tarif_veranlagung(D(x), r, z)) for z in (False, True)] for x in a["zve"]],
                    "soli": [[float(soli(D(x), r, z)) for z in (False, True)] for x in a["steuer"]],
                    "werte": {k: float(v) for k, v in g.unsere_werte(r).items()}, "faelle": [None] * len(a["faelle"])}
    return {"version": "0", "bis": 2026, "jahre": jahre}


class Vergleich(unittest.TestCase):
    def setUp(self):
        self.r = regeln(2025)
        self.a = antwort({"2025": {"zve": g.betraege(self.r), "steuer": g.steuern(self.r), "faelle": []}})["jahre"]["2025"]

    def test_the_same_figures_are_no_difference(self):
        self.assertEqual(g.vergleiche_jahr(self.r, self.a), [])

    def test_a_euro_of_rounding_is_none_either(self):
        for paar in self.a["tarif"][::40]:
            paar[0] += 1
        self.assertEqual(g.vergleiche_jahr(self.r, self.a), [])

    def test_a_euro_everywhere_is_a_wrong_coefficient(self):
        for x, paar in zip(g.betraege(self.r), self.a["tarif"]):
            paar[0] += 12096 < x <= 17443                                        # one zone, as if its constant were wrong
        self.assertIn("(Grundtarif)", g.vergleiche_jahr(self.r, self.a)[0])

    def test_a_wrong_rule_a_wrong_tax_and_a_wrong_surcharge(self):
        self.a["werte"]["sparer_pauschbetrag"] = 801.0
        x = next(x for x in g.betraege(self.r) if x > 100_000)
        i = g.betraege(self.r).index(x)
        self.a["tarif"][i][1] += 3
        self.a["soli"][-1][0] += 0.02
        ab = g.vergleiche_jahr(self.r, self.a)
        self.assertEqual(len(ab), 3)
        self.assertEqual(ab[0], "sparer_pauschbetrag: PyTaxDE 1000, GETTSIM 801")
        self.assertIn(f"Einkommensteuer auf {fmt(D(x))} € (Splitting)", ab[1])
        self.assertIn("Solidaritätszuschlag auf 79.900,00 € (Grundtarif)", ab[2])

    def test_every_border_of_a_zone_is_among_the_incomes(self):
        x = set(g.betraege(self.r))
        for z in self.r.tarif[:-1]:
            self.assertLessEqual({int(z["bis"]) + i for i in (-1, 0, 1)}, x)


class Faelle(unittest.TestCase):
    def test_what_goes_over_and_what_is_compared(self):
        d = {"jahr": 2025, **lohn(60000)}
        e = Rechner(d).rechnen()
        f, unser = g.fall(d, e)
        self.assertEqual(f["personen"], [{"brutto": 60000, "werbungskosten": 0, "rente": 5580, "kranken": 5130, "pflege": 1070, "arbeitslos": 780}])
        self.assertEqual((f["sonderausgaben"], f["weitere_abzuege"], f["kindergeld"]), (36, 0, 0))
        # 60,000 - 1,230; insurance 5,580 + (5,130 less 4 %: 205) + 1,070 = 11,575
        self.assertEqual((unser["einkuenfte"], unser["vorsorge"], unser["einkommen"]), (58770, 11575, 47159))
        gleich = {k: float(v) for k, v in unser.items()}
        self.assertEqual(g.vergleiche_fall(unser, gleich, 1)[1], [])
        self.assertEqual(g.vergleiche_fall(unser, {**gleich, "steuer": gleich["steuer"] + 5}, 1)[1], [])
        self.assertEqual(len(g.vergleiche_fall(unser, {**gleich, "steuer": gleich["steuer"] + 6}, 1)[1]), 1)

    def test_children_are_weighed_one_by_one(self):
        # two incomes of 58,000: the allowances pay off for the first child and not for the second (§ 31, child by
        # child), so only the first child's allowances and Kindergeld go over; GETTSIM would weigh both at once
        d = {"jahr": 2025, "veranlagung": "zusammen", **lohn(58000), "person_b": lohn(58000),
             "kinder": [{"name": "Kind A", "geburt": dt.date(2015, 3, 1)}, {"name": "Kind B", "geburt": dt.date(2018, 6, 1)}]}
        e = Rechner(d).rechnen()
        s = e.simulation.werte
        self.assertEqual((s["freibetraege_kinder"], s["freibetraege_kinder_alle"]), (9600, 19200))
        f, unser = g.fall(d, e)
        self.assertEqual((f["kinderfreibetrag"], f["kindergeld"]), (9600, e.kinder[0]["kindergeld"]))
        self.assertEqual(unser["steuer"], s["tarif"] + e.kinder[0]["kindergeld"])
        # with both children or with none, all of them go over as before
        for brutto, frei in [(40000, 0), (70000, 19200)]:
            d2 = {**d, **lohn(brutto), "person_b": lohn(brutto)}
            f2, _ = g.fall(d2, Rechner(d2).rechnen())
            self.assertEqual((f2["kinderfreibetrag"], f2["kindergeld"]), (19200, sum(k["kindergeld"] for k in e.kinder)))
            self.assertEqual(Rechner(d2).rechnen().simulation.werte.get("freibetraege_kinder", 0), frei)

    def test_what_gettsim_cannot_say(self):
        def grund(d):
            return g.fall(d, Rechner(d).rechnen())
        ohne = {"jahr": 2025, **lohn(60000)}
        ohne["lohnsteuerbescheinigungen"] = []
        self.assertIsNone(grund(ohne)[0])
        self.assertIn("setzt sie gleich", grund({"jahr": 2025, **lohn(60000, **{**SV, "rv_ag": 0})})[1])


class Befehl(unittest.TestCase):
    def lauf(self, programm, frage):
        out = io.StringIO()
        with mock.patch.object(g, "python", return_value=programm), mock.patch.object(g, "_frage", side_effect=frage), \
                contextlib.redirect_stdout(out):
            code = pytaxde.main([str(BEISPIELE), "--gegenrechnung"])
        return code, out.getvalue()

    def test_without_gettsim_it_says_how_to_get_it(self):
        code, text = self.lauf(None, AssertionError)
        self.assertEqual(code, 0)
        self.assertIn("pip install gettsim", text)

    def test_a_program_that_fails_is_an_error(self):
        code, text = self.lauf("python", g.Fehlgeschlagen("kaputt"))
        self.assertEqual(code, 1)
        self.assertIn("kaputt", text)

    def test_a_year_it_does_not_know_and_a_return_that_differs(self):
        def frage(_, auftrag):
            a = antwort({j: x for j, x in auftrag.items() if j != "2026"})
            for j in a["jahre"].values():
                j["faelle"] = [dict.fromkeys(g.SCHRITTE, 0.0) for _ in j["faelle"]]
            return a
        code, text = self.lauf("python", frage)
        self.assertEqual(code, 1)
        self.assertIn("2026: kennt GETTSIM 0 noch nicht", text)
        self.assertIn("beispiel-2026-laufendes-jahr.yaml: nicht gegengerechnet (GETTSIM kennt 2026 noch nicht)", text)
        self.assertIn("beispiel-2025-jobwechsel.yaml: ABWEICHUNG", text)


@unittest.skipUnless(g.python(), "GETTSIM is not installed")
class Echt(unittest.TestCase):
    """One call for all of it: every year of the rules, a couple with a child and parental benefits, a planted error."""
    def test_the_rules_and_a_family(self):
        paar = {"jahr": 2025, "veranlagung": "zusammen", **lohn(90000), "person_b": lohn(30000, rv_an=2790, rv_ag=2790, kv_an=2565, pv_an=540, av_an=390),
                "kinder": [{"name": "K", "geburt": dt.date(2020, 5, 1)}], "lohnersatz": [{"bezeichnung": "Elterngeld", "betrag": 3000}]}
        e = Rechner(deepcopy(paar)).rechnen()
        r = g.gegenrechnen([("paar", paar, e)], g.python())
        self.assertEqual([j for j, ab in r["jahre"].items() if ab == []], [j for j in sorted(alle_jahre()) if j <= 2026])
        (_, zeilen, ab, grund), = r["faelle"]
        self.assertEqual((ab, grund), ([], ""))
        self.assertGreater(zeilen[-1][1], 10000)


if __name__ == "__main__":
    unittest.main()
