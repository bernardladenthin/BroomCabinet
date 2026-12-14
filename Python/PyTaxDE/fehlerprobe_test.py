#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Planted errors and what finds them (taxde/fehlerprobe.py), bookings sorted unusually (taxde/auffaellig.py), and the
household's part of the self-test: python fehlerprobe_test.py
"""
import contextlib
import io
import random
import tempfile
import unittest
from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path

import pytaxde
from export_test import buchung, daten, giro, jahr
from taxde import fehlerprobe as f, gegenrechnung, gesamt
from taxde.auffaellig import auffaellige
from taxde.rechner import laden
from taxde.regeln import regeln
from gegenrechnung_test import antwort

BEISPIELE = Path(__file__).resolve().parent / "example"
GIRO = """jahr: 2024
haushalt:
  stand: 2024-12
  konten:
    - {bezeichnung: Giro, belege: [giro.csv], csv: {datum: Datum, betrag: Betrag, text: Text, trennzeichen: ";"}}
  regeln:
    - {muster: Markt, kategorie: essen}
    - {muster: Bank, kategorie: gebuehr}
"""


def laden_jahr(kategorien, letzte="2023-12-31"):
    """One year of purchases in one shop, each sorted as given."""
    b = [buchung(f"2023-{i + 1:02d}-05", -10, f"Markt Nord {i:04d}", k) for i, k in enumerate(kategorien)]
    b.append(buchung(letzte, -1, "Bank", "gebuehr"))
    h = {"konten": [giro(1000, 1000 + sum(x["betrag"] for x in b), letzte)], "buchungen": b}
    d = {"erklaerungen": {"2023.yaml": jahr(2023, h["konten"][0]["saldo_ende"], **h)}}
    d["erklaerungen"]["2023.yaml"]["anzeige"]["haushalt"]["summen"]["ist"] = {"bis": letzte}
    return d


class Ziffern(unittest.TestCase):
    def test_two_digits_swapped(self):
        w = random.Random(1)
        self.assertEqual({str(f.zahlendreher(D("3.50"), w)) for _ in range(60)}, {"5.30", "3.05"})
        self.assertIsNone(f.zahlendreher(D("-77"), w))

    def test_another_digit_is_never_the_same(self):
        w = random.Random(1)
        self.assertNotIn(D("-4.5"), {f.andere_ziffer(D("-4.5"), w) for _ in range(200)})


class Auffaellig(unittest.TestCase):
    def test_the_one_sorted_differently(self):
        a, = auffaellige(laden_jahr(["essen"] * 5 + ["bank"]))
        self.assertEqual((a.buchung["kategorie"], a.ueblich, a.anzahl, a.von), ("bank", "essen", 5, 6))

    def test_a_second_category_used_again_and_again_is_meant(self):
        self.assertEqual(auffaellige(laden_jahr(["essen"] * 8 + ["bank"] * 3)), [])

    def test_one_settled_by_its_amount_is_meant(self):
        d = laden_jahr(["essen"] * 5 + ["bank"])
        d["erklaerungen"]["2023.yaml"]["anzeige"]["haushalt"]["buchungen"][5]["einzeln"] = True
        self.assertEqual(auffaellige(d), [])

    def test_too_few_to_tell(self):
        self.assertEqual(auffaellige(laden_jahr(["essen"] * 3 + ["bank"])), [])

    def test_a_transfer_among_purchases(self):
        d = laden_jahr(["essen"] * 6)
        d["erklaerungen"]["2023.yaml"]["anzeige"]["haushalt"]["buchungen"][2].update(umbuchung=True, kategorie="")
        self.assertEqual(len(auffaellige(d)), 1)


class Selbsttest(unittest.TestCase):
    def test_a_complete_year_keeps_its_sums(self):
        h = laden_jahr(["essen"] * 2)["erklaerungen"]["2023.yaml"]["anzeige"]["haushalt"]
        g = gesamt.haushalt_geprueft(h)
        self.assertEqual((g["kategorien"], g["anzahl"], g["konten"]), ({"essen": -20, "gebuehr": -1}, {"essen": 2, "gebuehr": 1}, {"Giro": 979}))

    def test_a_running_year_keeps_none(self):
        self.assertEqual(gesamt.haushalt_geprueft(laden_jahr(["essen"], "2023-11-30")["erklaerungen"]["2023.yaml"]["anzeige"]["haushalt"]), {})


class Proben(unittest.TestCase):
    def ergebnis(self, d, name):
        return {f.probe_buchungen(d, f.BUCHUNGEN[name], random.Random(i), f._hinweise(d)) for i in range(12)}

    def test_what_the_balances_find(self):
        d = laden_jahr(["essen"] * 6)
        for name in ("Betrag verlesen (eine Ziffer oder zwei vertauscht)", "Vorzeichen falsch", "Buchung fehlt", "Buchung doppelt"):
            with self.subTest(name):
                self.assertEqual(self.ergebnis(d, name), {"sofort"})

    def test_a_wrong_category_is_a_hint_or_a_changed_sum(self):
        self.assertEqual(self.ergebnis(laden_jahr(["essen"] * 6), "falsche Kategorie") - {"hinweis"}, {"selbsttest"})

    def test_a_blind_spot_is_called_one(self):
        self.assertEqual(self.ergebnis(laden_jahr(["essen", "bank"], "2023-11-30"), "falsche Kategorie"), {"nichts"})

    def test_nothing_is_changed_by_it(self):
        d = daten()
        vorher = deepcopy(d)
        for art in f.BUCHUNGEN.values():
            f.probe_buchungen(d, art, random.Random(3), set())
        self.assertEqual(d, vorher)

    def test_the_returns_and_their_rules(self):
        pfad = BEISPIELE / "beispiel-2025-jobwechsel.yaml"
        d = {k: v for k, v in laden(pfad).items() if k != "haushalt"}
        steuer = [(d, pfad, f._ergebnis(deepcopy(d), pfad)[1])]
        for art in f.ERKLAERUNG.values():
            self.assertLessEqual({f.probe_erklaerung(steuer, art, random.Random(i)) for i in range(8)}, {"sofort", "selbsttest"})
        auftrag = {"2025": {"zve": gegenrechnung.betraege(regeln(2025))[::9], "steuer": [0, 26000], "faelle": []}}
        fremd = {"2025": {**auftrag["2025"], "antwort": antwort(auftrag)["jahre"]["2025"]}}
        self.assertIn("sofort", {f.probe_regel(steuer, fremd, random.Random(i)) for i in range(8)})

    def test_the_same_seed_gives_the_same_table(self):
        d = laden_jahr(["essen"] * 6)
        self.assertEqual(f.proben(d, [], 44), f.proben(d, [], 44))


class Block(unittest.TestCase):
    def test_the_sums_of_a_complete_year_stand_beside_the_others(self):
        with tempfile.TemporaryDirectory() as o:
            Path(o, "giro.csv").write_text("Datum;Text;Betrag\n05.01.2024;Markt;-10,00\n31.12.2024;Bank;-1,00\n", encoding="utf-8")
            Path(o, "2024.yaml").write_text(GIRO, encoding="utf-8")
            g = gesamt.block(Path(o, "2024.yaml"), o)["geprueft"]["haushalt"]
        self.assertEqual(g["ist"]["ausgaben"], -11)                                  # as before ...
        self.assertEqual(g["abgeschlossen"]["kategorien"], {"essen": -10, "gebuehr": -1})    # ... and by category


class Befehl(unittest.TestCase):
    def test_the_table(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(pytaxde.main([str(BEISPIELE), "--fehlerprobe", "32"]), 0)
        self.assertRegex(out.getvalue(), r"Vorzeichen falsch +2 +2 ")
        self.assertIn("zusammen", out.getvalue())


if __name__ == "__main__":
    unittest.main()
