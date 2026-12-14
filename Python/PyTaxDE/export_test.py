#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The household's books and their two exports (taxde/buchfuehrung.py, export_beancount.py, export_xbrl.py, export.py):
python export_test.py

Three fictitious years, every figure worked out by hand. With bean-check and Arelle installed (see taxde/export.py)
the files are checked by them too, and a planted error has to be found; without them those tests are skipped.
"""
import contextlib
import io
import tempfile
import unittest
from unittest import mock
from copy import deepcopy
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from xml.etree import ElementTree

import pytaxde
from taxde import export
from taxde.buchfuehrung import befunde, buecher, konto_teil, summe, uebersicht


def buchung(tag, betrag, text, kategorie="", **weitere):
    return {"konto": "Giro", "datum": tag, "betrag": D(betrag), "text": text, "zweck": "", "datei": "a.csv", "kategorie": kategorie,
            "gruppe": kategorie, "vertrag": "", "regel": "", "umbuchung": False, **weitere}


def wert(name, typ, stand, betrag, **weitere):
    return {"bezeichnung": name, "typ": typ, "stand": stand, "betrag": D(betrag), "notiz": "", "belege": [], **weitere}


def giro(anfang, ende, bis):
    return {"bezeichnung": "Giro", "typ": "konto", "saldo_anfang": D(anfang), "saldo_ende": D(ende),
            "auszuege": [{"datei": "a.csv", "von": bis[:4] + "-01-01", "bis": bis, "alter_saldo": D(anfang), "neuer_saldo": D(ende)}]}


def jahr(nummer, netto, **haushalt):
    return {"geprueft": {}, "anzeige": {"jahr": D(nummer), "haushalt": {"summen": {"vermoegen": {"netto": D(netto)}}, **haushalt}}}


def daten():
    """2023: salary 2,000, food 300, 500 to a savings account without statements (1,000 -> 1,510: 10 of interest).
    2024: a depot is opened, 400 paid in (contract note), worth 450 at the end; a rate of 110 = 100 + 10 interest on
    a loan of 1,000; 50 into a saving plan; the car falls from 5,000 to 4,000.
    2025: only a booking no rule knows (-7) and the savings account is not listed any more."""
    auto = [wert("Auto", "fahrzeug", "2023-06-30", 5000), wert("Auto", "fahrzeug", "2024-06-30", 4000)]
    kredit = {"bezeichnung": "Kredit", "restschuld": D(1000), "stand": "2023-12-31", "restschuld_aktuell": D(900),
              "stand_aktuell": "2024-03-01", "sondertilgungen": [], "ist": [{"datum": "2024-03-01", "zinsen": D(10), "tilgung": D(100)}]}
    return {"erklaerungen": {
        "2023.yaml": jahr(2023, 100 + 2000 - 300 - 500 + 1510 + 5000, konten=[giro(100, 1300, "2023-12-20")],
                          buchungen=[buchung("2023-01-31", 2000, "Firma", "gehalt"), buchung("2023-02-01", -300, "Markt", "essen"),
                                     buchung("2023-12-20", -500, "Sparkonto", umbuchung=True)],
                          vermoegen=[wert("Giro", "konto", "2023-12-20", 1300), auto[0],
                                     wert("Sparkonto", "konto", "2023-12-31", 1510, anfang=D(1000))]),
        "2024.yaml": jahr(2024, 1300 - 400 - 110 - 50 + 450 + 1510 + 4000 - 900, konten=[giro(1300, 740, "2024-05-02")],
                          zeilen=[{"bezeichnung": "Rate", "kredit": "Kredit"}], kredite=[kredit],
                          wertpapiere={"bezeichnung": "Depot", "vollstaendig": True, "bestand": [{"isin": "A", "stueck": D(4)}],
                                       "geschaefte": [{"art": "kauf", "isin": "A", "stueck": D(4), "endbetrag": D(-400), "buchung": "2024-02-01 Giro"}]},
                          buchungen=[buchung("2024-02-01", -400, "Wertpapier", umbuchung=True),
                                     buchung("2024-03-01", -110, "Bank", "kredit", vertrag="Rate"),
                                     buchung("2024-05-02", -50, "Bausparkasse", "bausparen", art="sparen")],
                          vermoegen=[auto[1], wert("Depot", "depot", "2024-12-31", 450), wert("Sparkonto", "konto", "2024-12-31", 1510)]),
        "2025.yaml": jahr(2025, 733 + 4000 + 450 - 900, konten=[giro(740, 733, "2025-01-15")],
                          buchungen=[buchung("2025-01-15", -7, "Wer?")],
                          kredite=[{**kredit, "restschuld": D(900), "stand": "2024-03-01", "stand_aktuell": "2024-03-01",
                                    "restschuld_aktuell": D(900), "ist": []}],
                          vermoegen=[{**auto[1], "vorjahr": True}, wert("Depot", "depot", "2024-12-31", 450, vorjahr=True)])}}


class Buchfuehrung(unittest.TestCase):
    def setUp(self):
        self.b = buecher(daten())

    def test_every_entry_sums_up_to_zero(self):
        self.assertEqual({sum(x for _, x in s.zeilen) for s in self.b.saetze}, {D(0)})

    def test_the_known_balances_and_the_wealth_are_met(self):
        self.assertEqual(befunde(self.b), [])

    def test_what_explains_the_change_in_wealth(self):
        a, b, c = uebersicht(self.b)
        # 2023: 1,700 saved; -500 left to the savings account, which shows +510 -- 10 nobody explained
        self.assertEqual((a["veraenderung"], a["einnahmen"], a["ausgaben"], a["wertaenderung"], a["offen"]), (1710, 2000, 300, 0, 10))
        self.assertEqual(a["offen_teile"], {"Umbuchungen": -500, "Bestand": 510})
        # 2024: interest 10 spent; car -1,000, depot +50; -50 saved without a target, -1,000 for the loan that appears
        self.assertEqual((b["einnahmen"], b["ausgaben"], b["wertaenderung"]), (0, 10, -950))
        self.assertEqual(b["offen_teile"], {"Sparen": -50, "Bestand": -1000})
        # 2025: the savings account is gone, 7 are not classified
        self.assertEqual(c["offen_teile"], {"NichtZugeordnet": -7, "Bestand": -1510})
        for u in (a, b, c):
            self.assertEqual(u["veraenderung"], u["einnahmen"] - u["ausgaben"] + u["wertaenderung"] + u["offen"])

    def test_both_sides_of_a_transfer_cancel_out(self):
        d = daten()
        h = d["erklaerungen"]["2023.yaml"]["anzeige"]["haushalt"]
        h["konten"].append({**giro(1000, 1510, "2023-12-31"), "bezeichnung": "Sparkonto"})
        h["vermoegen"] = [v for v in h["vermoegen"] if v["bezeichnung"] != "Sparkonto"]
        h["buchungen"] += [buchung("2023-12-21", 500, "Giro", konto="Sparkonto", umbuchung=True),
                           buchung("2023-12-31", 10, "Zinsen", "zinsen", konto="Sparkonto")]
        a = uebersicht(buecher(d))[0]
        self.assertEqual((a["einnahmen"], a["offen"], a["offen_teile"]), (2010, 0, {}))

    def test_the_loans_rate_is_split(self):
        st = self.b.stand(date(2024, 12, 31))
        self.assertEqual((summe(st, "Schulden"), summe(st, "Ausgaben", "Zinsen")), (-900, 10))

    def test_a_missing_booking_is_found(self):
        d = daten()
        del d["erklaerungen"]["2023.yaml"]["anzeige"]["haushalt"]["buchungen"][1]
        self.assertIn("Giro: am 21.12.2023 gebucht 1600.00 €, a.csv: 1300.00 €", befunde(buecher(d)))

    def test_a_balance_on_a_day_with_later_bookings_is_not_asserted(self):
        d = daten()
        k = d["erklaerungen"]["2023.yaml"]["anzeige"]["haushalt"]["konten"][0]
        k["auszuege"].insert(0, {"datei": "vorher.csv", "von": "2023-01-01", "bis": "2023-12-20", "alter_saldo": D(100), "neuer_saldo": D(1800)})
        k["auszuege"][1]["von"] = "2023-12-20"
        self.assertNotIn("vorher.csv", {s.quelle for s in buecher(d).salden})

    def test_no_household_and_two_of_one_year(self):
        self.assertIsNone(buecher({"erklaerungen": {"x.yaml": {"geprueft": {}, "anzeige": {"jahr": 2023}}, "y.yaml": {"fehler": "?"}}}))
        d = daten()
        d["erklaerungen"]["zwei.yaml"] = deepcopy(d["erklaerungen"]["2023.yaml"])
        with self.assertRaisesRegex(ValueError, "zwei Haushalte für 2023"):
            buecher(d)

    def test_an_account_without_typ_is_no_wealth_and_the_sums_still_add_up(self):
        d = {"erklaerungen": {"2023.yaml": jahr(2023, 0, konten=[{**giro(100, 60, "2023-01-05"), "typ": ""}],
                                                buchungen=[buchung("2023-01-05", -40, "Markt", "essen")])}}
        b = buecher(d)
        self.assertEqual(befunde(b), [])
        u = uebersicht(b)[0]
        self.assertEqual((u["veraenderung"], u["ausgaben"], u["offen_teile"]), (0, 40, {"OhneTyp": 40}))

    def test_account_names(self):
        self.assertEqual([konto_teil(x) for x in ("strom", "Haus (alt), 2. Wert", "98.765 €", "a_b", "--", "übrig")],
                         ["Strom", "Haus-alt-2-Wert", "98-765", "A-b", "Ohne-Namen", "Übrig"])

    def test_two_names_that_read_the_same_stay_apart(self):
        d = {"erklaerungen": {"2023.yaml": jahr(2023, 3, vermoegen=[wert("A B", "konto", "2023-01-01", 1), wert("A-B", "konto", "2023-01-01", 2)])}}
        self.assertEqual(sorted(k[-1] for k in buecher(d).namen), ["A-B", "A-B-2"])


def jahre(**je_jahr):
    """The books of years given as j2023=(net wealth, {household})."""
    return buecher({"erklaerungen": {k: jahr(int(k[1:]), netto, **h) for k, (netto, h) in je_jahr.items()}})


def depot(kauf, stand, betrag, netto, buchungen=(), giro_ende=600, vollstaendig=True):
    """One year of a depot: what was bought by which booking, and its value on the day of its statement."""
    b = [buchung("2024-03-01", -kauf, "Wertpapier", umbuchung=True), *buchungen]
    alle = [{"art": "kauf", "isin": "A", "stueck": D(1), "endbetrag": x["betrag"], "buchung": f"{x['datum']} Giro"} for x in b]
    return (netto, dict(konten=[giro(1000, giro_ende, "2024-12-01")], buchungen=b, vermoegen=[wert("Depot", "depot", stand, betrag)],
                        wertpapiere={"bezeichnung": "Depot", "vollstaendig": vollstaendig, "geschaefte": alle,
                                     "bestand": [{"isin": "A", "stueck": D(len(b) if vollstaendig else 99)}]}))


class Sonderfaelle(unittest.TestCase):
    """Households the books once got wrong."""

    def pruefen(self, b, n=-1, **erwartet):
        self.assertEqual(befunde(b), [])
        for texte in export.dateien(b).values():
            self.assertTrue(texte)
        u = uebersicht(b)[n]
        self.assertEqual({k: u[k] for k in erwartet}, erwartet)

    def test_categories_called_like_a_root(self):
        for k in ("einnahmen", "wertänderung"):
            with self.subTest(k):
                b = jahre(j2023=(150, dict(konten=[giro(100, 150, "2023-02-01")], buchungen=[buchung("2023-02-01", 50, "Firma", k)])))
                self.pruefen(b, einnahmen=50, wertaenderung=0, offen=0)

    def test_groups_that_read_the_same_get_a_number(self):
        for a, c in (("möbel", "moebel"), ("haus & garten", "haus Garten"), ("еда", "жильё")):
            with self.subTest(a):
                b = jahre(j2023=(70, dict(konten=[giro(100, 70, "2023-02-01")], buchungen=[
                    buchung("2023-01-01", -10, "A", a), buchung("2023-02-01", -20, "B", c)])))
                self.pruefen(b, ausgaben=30)
                self.assertEqual(export.dateien(b)["Haushalt.xbrl"].count("<hh:Ausgaben_"), 2)

    def test_contracts_alone_are_no_books(self):
        self.assertIsNone(jahre(j2023=(0, {"zeilen": [{"bezeichnung": "Strom"}]})))

    def test_a_year_without_any_date_ends_in_december(self):
        b = jahre(j2023=(5, {"vermoegen": [wert("Auto", "fahrzeug", "2023-06-30", 5)]}), j2024=(0, {}))
        self.pruefen(b, bis=date(2024, 12, 31), offen_teile={"Bestand": -5})

    def test_a_year_that_is_only_prepared_is_left_out(self):
        auto = wert("Auto", "fahrzeug", "2023-06-30", 5)
        vorbereitet = (5, {"vermoegen": [{**auto, "vorjahr": True}]})
        b = jahre(j2023=(5, {"vermoegen": [auto]}), j2024=vorbereitet, j2025=vorbereitet)
        self.assertEqual([u["jahr"] for u in uebersicht(b)], [2023])
        b = jahre(j2023=(5, {"vermoegen": [auto]}), j2024=vorbereitet, j2025=(4, {"vermoegen": [wert("Auto", "fahrzeug", "2025-01-02", 4)]}))
        self.assertEqual([u["jahr"] for u in uebersicht(b)], [2023, 2024, 2025])           # a gap would be wrong

    def test_an_asset_bought_losing_value_and_sold(self):
        auto = {"name": "Auto", "typ": "fahrzeug"}
        for erstes in (True, False):             # bought in the first year of the books or in a later one
            with self.subTest(erstes=erstes):
                je = {} if erstes else {"j2022": (900, dict(konten=[giro(900, 900, "2022-12-01")]))}
                b = jahre(**je,
                          j2023=(700, dict(konten=[giro(900, 100, "2023-05-01")], vermoegen=[
                              wert(**auto, stand="2023-12-31", betrag=600, kauf={"datum": "2023-05-01", "betrag": D(800)})],
                              buchungen=[buchung("2023-05-01", -800, "Händler", "auto", art="sparen")])),
                          j2024=(550, dict(konten=[giro(100, 550, "2024-06-03")], vermoegen=[
                              wert(**auto, stand="2024-06-01", betrag=0, verkauf={"datum": "2024-06-01", "betrag": D(450)})],
                              buchungen=[buchung("2024-06-03", 450, "Käufer", "auto", art="sparen")])),
                          j2025=(550, dict(konten=[giro(550, 550, "2025-02-01")])))
                self.assertEqual(befunde(b), [])
                self.assertEqual([(u["jahr"], u["wertaenderung"], u["einnahmen"], u["ausgaben"], u["offen"]) for u in uebersicht(b)
                                  if u["jahr"] > 2022], [(2023, -200, 0, 0, 0), (2024, -150, 0, 0, 0), (2025, 0, 0, 0, 0)])

    def test_savings_that_begin_below_zero_are_no_debt(self):
        b = jahre(j2023=(-60, dict(vermoegen=[wert("Bausparen", "bausparen", "2023-12-31", -50), wert("Schuld", "kredit", "2023-12-31", -10)])),
                  j2024=(150, dict(vermoegen=[wert("Bausparen", "bausparen", "2024-12-31", 150)])))
        self.assertEqual(befunde(b), [])
        self.assertEqual({k[:2] for s in b.saetze for k, _ in s.zeilen if k[0] in ("Vermögen", "Schulden")},
                         {("Vermögen", "Bausparen"), ("Schulden", "Sonstige")})

    def test_a_house_paid_in_instalments_by_a_loan_paid_out_in_parts(self):
        kredit = {"bezeichnung": "Bau", "restschuld": D(300), "stand": "2023-11-01", "restschuld_aktuell": D(290), "stand_aktuell": "2023-11-01",
                  "sondertilgungen": [], "ist": [{"datum": "2023-11-01", "zinsen": D(1), "tilgung": D(10)}],
                  "auszahlungen": [{"datum": t, "betrag": D(x)} for t, x in (("2022-12-29", 200), ("2023-03-10", 60), ("2023-09-20", 40))]}
        haus = {"kauf": {"datum": "2023-01-01", "betrag": D(200)},
                "zahlungen": [{"datum": "2023-03-10", "betrag": D(60)}, {"datum": "2023-09-20", "betrag": D(90)}]}
        for erstes in (True, False):
            with self.subTest(erstes=erstes):
                je = {} if erstes else {"j2022": (100, dict(konten=[giro(100, 100, "2022-12-01")]))}
                b = jahre(**je, j2023=(89 + 400 - 290 - 50, dict(
                    konten=[giro(100, 89, "2023-11-01")], kredite=[kredit], zeilen=[{"bezeichnung": "Rate", "kredit": "Bau"}],
                    vermoegen=[wert("Haus", "immobilie", "2023-12-31", 400, **haus),
                               wert("Privat", "kredit", "2023-12-31", -50, zahlungen=[{"datum": "2023-09-20", "betrag": D(-50)}])],
                    buchungen=[buchung("2023-11-01", -11, "Bank", "kredit", vertrag="Rate")])))
                self.pruefen(b, wertaenderung=50, ausgaben=1, **({} if erstes else {"offen": 0}))
                for tag in ((1, 1), (3, 10), (9, 19), (9, 20), (10, 31)):          # what was paid out went into the house
                    stand = b.stand(date(2023, *tag))
                    self.assertEqual(summe(stand, "Vermögen") + summe(stand, "Schulden"), 100, tag)

    def test_a_sale_against_its_estimate(self):
        for preis, abweichung in ((450, -50), (520, 20)):
            with self.subTest(preis):
                b = jahre(j2023=(600, dict(vermoegen=[wert("Auto", "fahrzeug", "2023-12-31", 600)])),
                          j2024=(preis, dict(konten=[giro(0, preis, "2024-06-03")], vermoegen=[wert(
                              "Auto", "fahrzeug", "2024-06-01", 0,
                              verkauf={"datum": "2024-06-01", "betrag": D(preis), "geschaetzt": D(500)})],
                              buchungen=[buchung("2024-06-03", preis, "Käufer", "auto", art="sparen")])))
                self.pruefen(b, wertaenderung=preis - 600, offen=0)
                self.assertEqual({k[-1]: -v for k, v in b.bewegung(2024).items() if k[1:2] == ("Wertänderung",)},
                                 {"Fahrzeug": -100, "Verkauf-gegen-Schätzung": abweichung})

    def test_a_sale_that_was_never_paid_in_is_open(self):
        b = jahre(j2023=(600, dict(vermoegen=[wert("Auto", "fahrzeug", "2023-12-31", 600)])),
                  j2024=(0, dict(vermoegen=[wert("Auto", "fahrzeug", "2024-06-01", 0, verkauf={"datum": "2024-06-01", "betrag": D(450)})])))
        self.pruefen(b, wertaenderung=-150, offen=-450, offen_teile={"Sparen": -450})

    def test_a_missing_year_opens_the_account_again(self):
        b = jahre(j2023=(60, dict(konten=[giro(100, 60, "2023-02-01")], buchungen=[buchung("2023-02-01", -40, "Markt", "essen")])),
                  j2025=(90, dict(konten=[giro(80, 90, "2025-02-01")], buchungen=[buchung("2025-02-01", 10, "Firma", "gehalt")])))
        self.pruefen(b, einnahmen=10, offen_teile={"Bestand": 20})

    def test_a_loan_stated_after_the_year(self):
        k = {"bezeichnung": "Auto", "restschuld": D(800), "stand": "2024-01-01", "restschuld_aktuell": D(800), "stand_aktuell": "2024-01-01",
             "sondertilgungen": [], "ist": [{"datum": "2023-05-01", "zinsen": D(1), "tilgung": D(200)}]}
        b = jahre(j2023=(-1 - 800 + 1000 - 200 + 7000, dict(
            konten=[giro(1000, 799, "2023-05-01")], kredite=[k], zeilen=[{"bezeichnung": "Rate", "kredit": "Auto"}],
            vermoegen=[wert("Auto", "fahrzeug", "2023-06-30", 7000)],           # called like its loan
            buchungen=[buchung("2023-05-01", -201, "Bank", "kredit", vertrag="Rate")])))
        self.pruefen(b, veraenderung=-1, ausgaben=1, offen=0, bis=date(2023, 12, 31))

    def test_an_account_valued_by_hand(self):
        bu = [buchung("2023-05-01", 50, "Firma", "gehalt")]
        v = [wert("Giro", "konto", "2023-12-31", 150)]
        ohne_saldo = {"bezeichnung": "Giro", "typ": "konto", "auszuege": []}
        for konto in ({**giro(100, 150, "2023-05-01"), "typ": ""}, ohne_saldo):
            with self.subTest(konto):
                self.pruefen(jahre(j2023=(150, dict(konten=[konto], buchungen=bu, vermoegen=v))), veraenderung=50, einnahmen=50, offen=0)

    def test_an_account_becomes_wealth_later(self):
        b = jahre(j2023=(0, dict(konten=[{**giro(100, 100, "2023-05-01"), "typ": ""}])),
                  j2024=(100, dict(konten=[giro(100, 100, "2024-05-01")])))
        self.pruefen(b, offen_teile={"OhneTyp": 100})

    def test_a_new_year_before_its_first_statement(self):
        b = jahre(j2023=(100, dict(konten=[giro(100, 100, "2023-05-01")])),
                  j2024=(0, dict(konten=[{"bezeichnung": "Giro", "typ": "konto", "auszuege": []}])))
        self.pruefen(b, offen_teile={"OhneTyp": -100})

    def test_a_depot_opened_in_the_first_year_gains_only_its_gain(self):
        self.pruefen(jahre(j2024=depot(400, "2024-12-31", 450, 1050)), veraenderung=50, wertaenderung=50, offen=0)

    def test_a_depot_that_was_there_before_is_no_gain(self):
        davor = (1000, dict(konten=[giro(1000, 1000, "2023-12-31")]))
        b = jahre(j2023=davor, j2024=depot(400, "2024-12-31", 10450, 11050, vollstaendig=False))
        self.pruefen(b, wertaenderung=0, offen_teile={"Bestand": 10050})

    def test_bought_after_the_last_depot_statement(self):
        b = jahre(j2024=depot(400, "2024-06-30", 450, 850, [buchung("2024-11-03", -200, "Wertpapier", umbuchung=True)], giro_ende=400))
        self.pruefen(b, reinvermoegen=1050, wertaenderung=50, offen=0)

    def test_two_loans_behind_contracts_of_one_name(self):
        def k(name, zinsen):
            return {"bezeichnung": name, "restschuld": D(100), "stand": "2023-01-01", "restschuld_aktuell": D(90), "stand_aktuell": "2023-05-01",
                    "sondertilgungen": [], "ist": [{"datum": "2023-05-01", "zinsen": D(zinsen), "tilgung": D(10)}]}
        b = jahre(j2023=(67 - 180, dict(konten=[giro(90, 67, "2023-05-01")], kredite=[k("A", 1), k("B", 2)],
                                        zeilen=[{"bezeichnung": "Rate", "kredit": n} for n in "AB"],
                                        buchungen=[buchung("2023-05-01", -x, "Bank", "kredit", vertrag="Rate") for x in (11, 12)])))
        self.pruefen(b, ausgaben=3, offen=0)


class Kommandozeile(unittest.TestCase):
    HAUSHALT = "jahr: {}\nhaushalt:\n  vermoegen:\n    - {{bezeichnung: Auto, typ: fahrzeug, stand: {}-06-30, betrag: 5000}}\n"

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.ordner = Path(t.name)
        self.datei("a.yaml", 2024)
        self.export = self.ordner / "Export" / "Haushalt.beancount"

    def datei(self, name, jahr):
        (self.ordner / name).write_text(self.HAUSHALT.format(jahr, jahr), encoding="utf-8")

    def lauf(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(export, "werkzeug", return_value=None):
            return pytaxde.main([str(self.ordner), *argv]), out.getvalue()

    def test_json_and_export_write_the_same(self):
        self.assertEqual(self.lauf("--json")[0], 0)
        t = self.export.read_bytes()
        self.export.unlink()
        code, text = self.lauf("--export")
        self.assertEqual((code, self.export.read_bytes()), (0, t))
        self.assertIn("bean-check: nicht installiert, Buchungen und Kontostände nicht geprüft", text)

    def test_everything_at_once_writes_nothing(self):
        self.lauf("--json")
        self.export.unlink()
        code, text = self.lauf("--alles")
        self.assertEqual((code, self.export.exists()), (0, False), text)

    def test_a_broken_return_keeps_the_old_export(self):
        self.lauf("--json")
        t = self.export.read_bytes()
        (self.ordner / "b.yaml").write_text("jahr: 2025\nhaushalt: {quatsch: 1}\n", encoding="utf-8")
        code, text = self.lauf("--export")
        self.assertEqual((code, self.export.read_bytes()), (1, t))
        self.assertIn("nicht lesbar: b.yaml", text)

    def test_two_households_of_one_year_are_no_error(self):
        self.datei("b.yaml", 2024)
        code, text = self.lauf("--export")
        self.assertEqual((code, self.export.exists()), (0, False))
        self.assertIn("nicht möglich: zwei Haushalte für 2024", text)

    def test_a_failure_here_stops_neither_the_json_nor_the_checks(self):
        with mock.patch.object(export, "erstellen", side_effect=IndexError("kaputt")):
            code, text = self.lauf("--json")
            self.assertEqual(code, 0)
            self.assertIn("a.yaml: neu aufgenommen", text)
            code, text = self.lauf("--alles")
        self.assertEqual(code, 1)
        self.assertIn("Nicht in Ordnung: Buchführung", text)


class Dateien(unittest.TestCase):
    def setUp(self):
        self.b = buecher(daten())
        self.texte = export.dateien(self.b)

    def test_beancount(self):
        t = self.texte["Haushalt.beancount"]
        self.assertIn('2023-02-01 * "Markt" ""\n  datei: "a.csv"\n  Vermögen:Konto:Giro  -300.00 EUR\n  Ausgaben:Essen  300.00 EUR\n', t)
        self.assertIn("2023-12-21 balance Vermögen:Konto:Giro  1300.00 ~ 0.00 EUR", t)
        self.assertIn('2025-01-01 ! "Sparkonto: 2025 nicht mehr aufgeführt" ""', t)

    def test_a_text_cannot_break_the_file(self):
        d = daten()
        d["erklaerungen"]["2023.yaml"]["anzeige"]["haushalt"]["buchungen"][0]["text"] = 'A "B"\nC\\'
        self.assertIn("""* "A 'B' C/" \"\"""", export.dateien(buecher(d))["Haushalt.beancount"])

    def test_the_same_data_give_the_same_files(self):
        self.assertEqual(self.texte, export.dateien(buecher(daten())))

    def test_xbrl_sums(self):
        """The sums of the calculation file, added up here without any XBRL library."""
        x = "{http://www.w3.org/1999/xlink}"
        werte = {}
        for e in ElementTree.fromstring(self.texte["Haushalt.xbrl"].encode()):
            if "contextRef" in e.attrib:
                schluessel = (e.tag.split("}")[1], e.get("contextRef").split("_")[1])
                self.assertNotIn(schluessel, werte)                  # every figure once
                werte[schluessel] = D(e.text)
        self.assertEqual((werte["SummeAktiva", "2024"], werte["Schulden", "2024"], werte["Reinvermoegen", "2024"]), (6700, 900, 5800))
        self.assertEqual((werte["Offen", "2023"], werte["Aktiva_Konto", "2023"]), (10, 2810))
        summen = {}
        for e in ElementTree.fromstring(self.texte["Haushalt_cal.xml"].encode()).iter("{http://www.xbrl.org/2003/linkbase}calculationArc"):
            summen.setdefault(e.get(x + "from"), []).append((e.get(x + "to"), D(e.get("weight"))))
        self.assertEqual(set(summen), {"SummeAktiva", "SummePassiva", "Schulden", "Einnahmen", "Ausgaben", "Ersparnis",
                                       "Wertaenderung", "Offen", "VeraenderungReinvermoegen"})
        for eltern, teile in summen.items():
            for j in ("2023", "2024", "2025"):
                self.assertEqual(werte[eltern, j], sum(g * werte.get((t, j), D(0)) for t, g in teile), (eltern, j))

    def _pruefen(self, texte):
        with tempfile.TemporaryDirectory() as t:
            return {name: zeilen for name, _, zeilen in export.pruefen(export.schreiben(texte, Path(t) / "neu"))}

    @unittest.skipUnless(export.werkzeug("bean-check"), "bean-check nicht installiert")
    def test_bean_check(self):
        self.assertEqual(self._pruefen(self.texte)["bean-check"], [])
        t = self.texte["Haushalt.beancount"]
        falsch = t.replace("1300.00 ~", "1300.01 ~")
        self.assertNotEqual(t, falsch)
        self.assertIn("Balance failed", "\n".join(self._pruefen({**self.texte, "Haushalt.beancount": falsch})["bean-check"]))

    @unittest.skipUnless(export.werkzeug("arelleCmdLine"), "Arelle nicht installiert")
    def test_arelle(self):
        self.assertEqual(self._pruefen(self.texte)["Arelle"], [])
        t = self.texte["Haushalt.xbrl"]
        falsch = t.replace('<hh:Schulden contextRef="instant_2024" unitRef="EUR" decimals="2">900.00', '<hh:Schulden contextRef="instant_2024" unitRef="EUR" decimals="2">901.00')
        self.assertNotEqual(t, falsch)
        self.assertIn("calcInconsistency", "\n".join(self._pruefen({**self.texte, "Haushalt.xbrl": falsch})["Arelle"]))


if __name__ == "__main__":
    unittest.main()
