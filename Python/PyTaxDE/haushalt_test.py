#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The household beside the return (taxde/haushalt.py, taxde/kontoauszug.py): python haushalt_test.py

Every figure here is fictitious and worked out by hand: the plan per month, a loan's schedule, the
statements read from a PDF's text and from a CSV, their balances, the classification of each booking.
"""
import contextlib
import io
import tempfile
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from taxde import kontoauszug, wertkurve
from taxde.haushalt import haushalt, ist_summen, summen, tilgungsplan, zinssatz_aus_laufzeit, zyklus_monate
from taxde.kontoauszug import Buchung, csv_buchungen, pdf_buchungen, zahl
from taxde.regeln import regeln
from taxde.rechner import Rechner

R = None      # the rules of 2026, see setUpModule


def setUpModule():
    """Not at import: the rules are a YAML file, and `--help` must work without PyYAML."""
    global R
    R = regeln(2026)


def hh(block, **weitere):
    return haushalt({"jahr": 2026, "haushalt": block, **weitere}, R)


class Plan(unittest.TestCase):
    def test_cycles(self):
        self.assertEqual([zyklus_monate(x) for x in ("monatlich", "vierteljährlich", "halbjaehrlich", "jährlich",
                                                     "alle 2 monate", "alle 3 jahre", 24)], [1, 3, 6, 12, 2, 36, 24])
        with self.assertRaises(ValueError):
            zyklus_monate("wöchentlich")

    def test_per_month_exact_then_rounded(self):
        h = hh({"vertraege": [
            {"bezeichnung": "Lohn", "betrag": 2400, "kategorie": "gehalt"},
            {"bezeichnung": "Miete", "betrag": -700, "kategorie": "miete"},
            {"bezeichnung": "Haftpflicht", "betrag": -55.55, "zyklus": "jährlich", "kategorie": "versicherung"},
            {"bezeichnung": "Sparplan", "betrag": -100, "kategorie": "sparen", "art": "sparen"},
            {"bezeichnung": "Verein", "betrag": -10, "kategorie": "freizeit", "bis": "2026-06"},       # ended
            {"bezeichnung": "Zeitung", "betrag": -20, "kategorie": "abos", "ruhend": True}],
            "schaetzungen": [{"bezeichnung": "Essen", "betrag": -250, "kategorie": "essen", "grundlage": "Schätzung"}],
            "ruecklagen": [{"bezeichnung": "Dach", "wert": 30000, "satz": 0.01, "kategorie": "haus"}]})
        s = summen(h)
        self.assertEqual(s["einnahmen"], D("2400.00"))
        self.assertEqual(s["ausgaben"], D("-704.63"))           # 700 + 55.55 / 12 = 4.629...
        self.assertEqual(s["vermoegensaufbau"], D("-100.00"))
        self.assertEqual(s["fest"], D("1595.37"))
        self.assertEqual(s["schaetzungen"], D("-275.00"))       # 250 + 30000 × 1 % / 12
        self.assertEqual(s["bilanz"], D("1320.37"))
        self.assertEqual((s["vertraege"], s["ruhend"]), (4, 2))

    def test_an_estimate_needs_its_basis_and_every_line_a_category(self):
        with self.assertRaises(ValueError):
            hh({"schaetzungen": [{"bezeichnung": "Essen", "betrag": -250, "kategorie": "essen"}]})
        with self.assertRaises(ValueError):
            hh({"vertraege": [{"bezeichnung": "Miete", "betrag": -700}]})
        with self.assertRaises(ValueError):
            hh({"vertraege": [{"bezeichnung": "Miete", "betrag": -700, "kategorie": "x", "zyklus_": 1}]})

    def test_parts_list_against_the_reserve(self):
        h = hh({"ruecklagen": [{"bezeichnung": "Haus", "wert": 100000, "satz": 0.02, "kategorie": "haus",
                                "bauteile": [{"bezeichnung": "Dach", "kosten": 12000, "jahre": 40}]}]})
        self.assertEqual(h.bauteile[0]["monatlich_teile"], D("-25.00"))        # 12000 / 40 / 12
        self.assertIn("mehr als 15 % auseinander", h.befunde[0])               # against 166.67 a month


class Anwartschaften(unittest.TestCase):
    def test_shown_but_no_wealth(self):
        h = hh({"anwartschaften": [{"bezeichnung": "Rente", "stand": "2026-02-14", "erreicht": 820.15, "ab": "2045-02"}]})
        self.assertEqual(h.anwartschaften[0], {"bezeichnung": "Rente", "stand": "2026-02-14", "erreicht": D("820.15"),
                                               "hochgerechnet": None, "ab": "2045-02", "notiz": "", "belege": []})
        self.assertEqual(summen(h)["vermoegen"]["netto"], 0)
        with self.assertRaises(ValueError):
            hh({"anwartschaften": [{"bezeichnung": "Rente", "stand": "2026-02-14"}]})


class Kredit(unittest.TestCase):
    def test_schedule_by_hand(self):
        plan = tilgungsplan(D("1000"), date(2026, 1, 1), D("300"), D("0.06"))
        self.assertEqual([(x[1], x[2]) for x in plan], [(D("5.00"), D("295.00")), (D("3.53"), D("296.47")),
                                                        (D("2.04"), D("297.96")), (D("0.55"), D("110.57"))])
        self.assertEqual(plan[-1][4], 0)

    def test_special_repayment_shortens_it(self):
        plan = tilgungsplan(D("1000"), date(2026, 1, 1), D("300"), D("0"), [{"datum": "2026-02-10", "betrag": 400}])
        self.assertEqual([x[4] for x in plan], [D("700"), D("0")])

    def test_rate_from_the_term(self):
        # 1000 in 4 rates of 256.28: 2 % a year (annuity formula worked out by hand)
        self.assertAlmostEqual(float(zinssatz_aus_laufzeit(D("1000"), D("251.0436"), 4)), 0.02, places=4)

    def test_interest_and_repayment_read_from_the_bookings(self):
        h = Rechner({"jahr": 2026}).r
        d = {"jahr": 2026, "haushalt": {
            "vertraege": [{"bezeichnung": "Rate", "betrag": -300, "kategorie": "kredit", "kredit": "Darlehen",
                           "erkennen": "Bank"}],
            "kredite": [{"bezeichnung": "Darlehen", "restschuld": 1000, "stand": "2026-01-01", "rate": 300,
                         "buchung": r"T (?P<tilgung>[\d,]+) Z (?P<zinsen>[\d,]+)"}]}}
        with tempfile.TemporaryDirectory() as t:
            Path(t, "k.csv").write_text("Tag;Text;Zweck;Betrag\n31.01.2026;Bank;T 295,00 Z 5,00;-300,00\n"
                                        "28.02.2026;Bank;T 296,47 Z 3,53;-300,00\n", encoding="utf-8")
            d["haushalt"]["konten"] = [{"bezeichnung": "Giro", "belege": ["k.csv"],
                                        "csv": {"datum": "Tag", "betrag": "Betrag", "text": "Text", "zweck": "Zweck",
                                                "trennzeichen": ";"}}]
            x = haushalt(d, h, t)
        k = x.kredite[0]
        self.assertEqual(k["restschuld_aktuell"], D("408.53"))
        self.assertEqual(k["zinssatz_herkunft"], "aus der letzten Buchung")
        # 3.53 × 12 / 705.00: the interest rounded to the cent makes 6.009 % of the 6 % the bank charges
        self.assertEqual(k["zinssatz"], D("0.06009"))
        self.assertEqual((k["jahr"]["zinsen"], k["jahr"]["tilgung"]), (D("11.13"), D("1000.00")))   # 5.00 + 3.53 booked, 2.05 + 0.55 projected
        s = summen(x)
        self.assertEqual(s["ist"]["vermoegensaufbau"], D("-591.47"))           # the repayments
        self.assertEqual(s["ist"]["ausgaben"], D("-8.53"))                     # the interest

    def test_interest_only_before_repayment_begins(self):
        d = {"jahr": 2026, "haushalt": {
            "vertraege": [{"bezeichnung": "Rate", "betrag": -300, "kategorie": "kredit", "kredit": "Darlehen", "erkennen": "Bank"}],
            "kredite": [{"bezeichnung": "Darlehen", "restschuld": 1000, "stand": "2026-03-01", "rate": 300, "zinssatz": 0.06,
                         "buchung": r"(?:T (?P<tilgung>[\d,]+) )?Z (?P<zinsen>[\d,]+)"}]}}
        with tempfile.TemporaryDirectory() as t:
            Path(t, "k.csv").write_text("Tag;Text;Zweck;Betrag\n31.01.2026;Bank;Z 1,50;-1,50\n"          # paid out in part
                                        "31.03.2026;Bank;T 295,00 Z 5,00;-300,00\n", encoding="utf-8")
            d["haushalt"]["konten"] = [{"bezeichnung": "Giro", "belege": ["k.csv"],
                                        "csv": {"datum": "Tag", "betrag": "Betrag", "text": "Text", "zweck": "Zweck", "trennzeichen": ";"}}]
            k = haushalt(d, R, t).kredite[0]
        self.assertEqual([(x["zinsen"], x["tilgung"]) for x in k["ist"]], [(D("1.50"), D("0")), (D("5.00"), D("295.00"))])
        self.assertEqual(k["restschuld_aktuell"], D("705.00"))
        self.assertFalse(k.get("befunde"))

    def test_a_private_loan_without_interest_is_repaid_by_every_payment(self):
        d = {"jahr": 2026, "haushalt": {
            "vertraege": [{"bezeichnung": "Abzahlung", "betrag": -270, "kategorie": "kredit", "kredit": "Privat", "erkennen": "Freund",
                           "schwankt": True}],
            "kredite": [{"bezeichnung": "Privat", "restschuld": 6000, "stand": "2026-01-01", "rate": 270, "zinssatz": 0}]}}
        with tempfile.TemporaryDirectory() as t:
            Path(t, "k.csv").write_text("Tag;Text;Zweck;Betrag\n31.01.2026;Freund;Rate;-270,00\n"
                                        "15.02.2026;Freund;Sonderzahlung;-1.000,00\n", encoding="utf-8")
            d["haushalt"]["konten"] = [{"bezeichnung": "Giro", "belege": ["k.csv"],
                                        "csv": {"datum": "Tag", "betrag": "Betrag", "text": "Text", "zweck": "Zweck", "trennzeichen": ";"}}]
            h = haushalt(d, R, t)
        k = h.kredite[0]
        self.assertEqual([(x["zinsen"], x["tilgung"]) for x in k["ist"]], [(D("0"), D("270.00")), (D("0"), D("1000.00"))])
        self.assertEqual(k["restschuld_aktuell"], D("4730.00"))
        self.assertEqual(k["ende_rechnung"], "2027-08")              # 17 rates of 270 and 140 from March 2026
        s = ist_summen(h)
        self.assertEqual((s["ausgaben"], s["vermoegensaufbau"]), (D("0"), D("-1270.00")))


class Kontoauszug(unittest.TestCase):
    PDF = {"buchung": r"^(?P<datum>\d\d\.\d\d\.\d{4}) (?P<text>(?:Lastschrift|Gutschrift) .*?) (?P<betrag>-?[\d.]*\d,\d\d)$",
           "alter_saldo": r"Alter Saldo (?P<betrag>-?[\d.]*\d,\d\d)", "neuer_saldo": r"Neuer Saldo (?P<betrag>-?[\d.]*\d,\d\d)"}
    TEXT = ("Kontoauszug März\nAlter Saldo 1.000,00\nNeuer Saldo 2.150,50\n"
            "02.03.2026 Lastschrift Stadtwerke -49,50\n02.03.2026 Abschlag 03/2026\nKundennummer 4711\n"
            "15.03.2026 Gutschrift Arbeitgeber 1.200,00\n15.03.2026 Lohn März\n")

    def test_amounts(self):
        self.assertEqual([zahl(x) for x in ("1.234,56", "-0,10", "231, 91", "7")], [D("1234.56"), D("-0.10"), D("231.91"), D("7")])

    def test_a_statement_from_its_text(self):
        alt, neu, b = pdf_buchungen(self.TEXT, self.PDF, "Giro", "maerz.pdf")
        self.assertEqual((alt, neu), (D("1000.00"), D("2150.50")))
        self.assertEqual([(x.datum, x.betrag, x.text) for x in b], [(date(2026, 3, 2), D("-49.50"), "Lastschrift Stadtwerke"),
                                                                    (date(2026, 3, 15), D("1200.00"), "Gutschrift Arbeitgeber")])
        self.assertEqual(b[0].zweck, "02.03.2026 Abschlag 03/2026 Kundennummer 4711")

    def test_a_statement_that_does_not_add_up_is_reported(self):
        texte = {"a.pdf": self.TEXT, "b.pdf": self.TEXT.replace("1.200,00", "1.100,00").replace("Alter Saldo 1.000,00", "Alter Saldo 2.100,00")}
        alt = kontoauszug.pdf_text
        kontoauszug.pdf_text = lambda p: texte[p.name]
        try:
            with tempfile.TemporaryDirectory() as t:
                for n in texte:
                    Path(t, n).write_bytes(b"")
                h = haushalt({"jahr": 2026, "haushalt": {"konten": [{"bezeichnung": "Giro", "belege": ["*.pdf"], "pdf": self.PDF}]}}, R, t)
        finally:
            kontoauszug.pdf_text = alt
        bef = " | ".join(h.befunde)
        self.assertIn("b.pdf: alter Saldo 2.100,00 + 2 Buchungen", bef)        # 2100 − 49.50 + 1100 ≠ 2150.50
        self.assertIn("b.pdf beginnt mit 2.100,00 €, der Auszug davor endete mit 2.150,50 €", bef)
        self.assertEqual([a["geht_auf"] for a in h.konten[0]["auszuege"]], [True, False])

    def test_the_day_a_statement_gives_itself(self):
        texte = {"a.pdf": "Datum 31.03.2026\n" + self.TEXT, "b.pdf": self.TEXT}
        cfg = {**self.PDF, "stand": r"^Datum (?P<datum>[\d.]+)$"}
        alt, kontoauszug.pdf_text = kontoauszug.pdf_text, lambda p: texte[p.name]
        try:
            with tempfile.TemporaryDirectory() as t:
                for n in texte:
                    Path(t, n).write_bytes(b"")
                h = haushalt({"jahr": 2026, "haushalt": {"konten": [{"bezeichnung": "Giro", "belege": ["*.pdf"], "pdf": cfg}],
                                                          "regeln": [{"muster": ".", "kategorie": "x", "bewusst": True}]}}, R, t)
        finally:
            kontoauszug.pdf_text = alt
        self.assertEqual([a["stand"] for a in h.konten[0]["auszuege"]], ["2026-03-31", ""])
        self.assertIn("Konto Giro: b.pdf: kein Datum des Auszugs gefunden (pdf.stand)", h.befunde)
        self.assertEqual([(b.datei, b.nr) for b in h.buchungen], [("a.pdf", 1), ("b.pdf", 1), ("a.pdf", 2), ("b.pdf", 2)])
        self.assertTrue(all(b.einzeln for b in h.buchungen))                         # bewusst: meant so
        with self.assertRaisesRegex(ValueError, "pdf.stand braucht die Gruppe"):
            kontoauszug.pdf_stand("", {"stand": "Datum"}, "Giro")

    def test_balance_on_1_january_without_the_december_before(self):
        cfg = {"datum": "Tag", "betrag": "Betrag", "text": "Text", "saldo": "Saldo", "trennzeichen": ";"}
        with tempfile.TemporaryDirectory() as t:
            Path(t, "k.csv").write_text("Tag;Text;Betrag;Saldo\n30.12.2025;Alt;-10,00;90,00\n05.01.2026;Neu;50,00;140,00\n"
                                        "02.01.2027;Danach;-5,00;135,00\n", encoding="utf-8")
            h = haushalt({"jahr": 2026, "haushalt": {"konten": [{"bezeichnung": "Giro", "belege": ["k.csv"], "csv": cfg}],
                                                      "regeln": [{"muster": ".", "kategorie": "x"}]}}, R, t)
        k = h.konten[0]
        self.assertEqual((k["saldo_anfang"], k["saldo_ende"]), (D("90.00"), D("140.00")))     # 31.12.2025 and 31.12.2026
        self.assertEqual(len(h.buchungen), 1)

    def test_csv_balance_row_by_row_and_text_from_the_related_row(self):
        cfg = {"datum": "Datum", "betrag": "Netto", "text": ["Name", "Beschreibung"], "saldo": "Guthaben",
               "filter": {"Währung": "EUR"}, "bezug": ["Code", "Bezug"]}
        with tempfile.TemporaryDirectory() as t:
            p = Path(t, "d.csv")
            p.write_text('"Datum","Name","Beschreibung","Währung","Netto","Guthaben","Code","Bezug"\n'
                         '"01.02.2026","Shop","Zahlung","USD","-10,00","0,00","A",""\n'
                         '"01.02.2026","","Umrechnung","EUR","-9,20","40,80","B","A"\n'
                         '"03.02.2026","Freund","Handyzahlung","EUR","5,00","46,00","C",""\n', encoding="utf-8")
            b, bef, saldo = csv_buchungen(p, cfg, "Dienst")
        self.assertEqual([x.text for x in b], ["Shop / Zahlung / Umrechnung", "Freund / Handyzahlung"])
        self.assertEqual(saldo, D("46.00"))
        self.assertEqual(bef, ["Konto Dienst: d.csv, Zeile vom 03.02.2026: Saldo 40,80 + 5,00 ergibt nicht 46,00 €"])

    def test_classification_transfers_first_then_contracts_by_amount_then_rules(self):
        h = hh({"vertraege": [{"bezeichnung": "Kredit Eins", "betrag": -500, "kategorie": "kredit", "erkennen": "Bank"},
                              {"bezeichnung": "Kredit Zwei", "betrag": -200, "kategorie": "kredit", "erkennen": "Bank"},
                              {"bezeichnung": "Musik", "betrag": -9.99, "kategorie": "abos", "erkennen": "Musikdienst"}]})
        h.buchungen = [Buchung("Giro", date(2026, 1, 2), D("-200"), "Bank"),
                       Buchung("Dienst", date(2026, 1, 3), D("9.99"), "Musikdienst / Bankgutschrift"),
                       Buchung("Dienst", date(2026, 1, 3), D("-9.99"), "Musikdienst / Zahlung"),
                       Buchung("Giro", date(2026, 1, 4), D("-30"), "Markt"),
                       Buchung("Giro", date(2026, 1, 5), D("-4"), "Kiosk")]
        kontoauszug.zuordnen(h, [{"muster": "Bankgutschrift", "umbuchung": True},
                                 {"muster": "Markt", "kategorie": "essen"},
                                 {"muster": "Nirgends", "kategorie": "x"}])
        self.assertEqual([(b.vertrag, b.kategorie, b.umbuchung) for b in h.buchungen],
                         [("Kredit Zwei", "kredit", False), ("", "", True), ("Musik", "abos", False),
                          ("", "essen", False), ("", "", False)])
        bef = " | ".join(h.befunde)
        self.assertIn("Regel 'Nirgends': trifft keine Buchung", bef)
        self.assertIn("1 von 5 Buchungen nicht zugeordnet (-4,00 €)", bef)
        self.assertIn("Vertrag Kredit Eins: keine Buchung im Jahr gefunden", bef)

    def test_a_rule_for_a_span_of_dates_and_one_that_builds_wealth(self):
        h = hh({"stand": "2026-12"})
        h.buchungen = [Buchung("Giro", date(2026, 3, 1), D("-20"), "Karte Zahlungsdienst"),
                       Buchung("Giro", date(2026, 9, 1), D("-30"), "Karte Zahlungsdienst"),
                       Buchung("Giro", date(2026, 9, 2), D("-500"), "Darlehen zurück")]
        kontoauszug.zuordnen(h, [{"muster": "Zahlungsdienst", "umbuchung": True, "von": "2026-06-01"},
                                 {"muster": "Zahlungsdienst", "kategorie": "einkauf"},
                                 {"muster": "Darlehen", "kategorie": "privatdarlehen", "art": "tilgung"}])
        self.assertEqual([(b.kategorie, b.umbuchung, b.art) for b in h.buchungen],
                         [("einkauf", False, ""), ("", True, ""), ("privatdarlehen", False, "tilgung")])
        i = ist_summen(h)
        self.assertEqual((i["ausgaben"], i["vermoegensaufbau"]), (D("-20"), D("-500")))


class Freistellung(unittest.TestCase):
    def test_above_the_allowance_and_above_the_order(self):
        h = hh({"freistellungsauftraege": [{"institut": "Bank Eins", "betrag": 800, "ertraege": 900},
                                           {"institut": "Bank Zwei", "betrag": 300}]})
        bef = " | ".join(h.befunde)
        self.assertIn("zusammen 1.100,00 €, mehr als der Sparer-Pauschbetrag (1.000,00 €): um 100,00 € senken", bef)
        self.assertIn("Freistellungsauftrag Bank Eins: Erträge 900,00 € über dem Auftrag (800,00 €)", bef)
        self.assertIn("kein `kapitalertraege:`", bef)

    def test_a_couple_has_twice_the_allowance(self):
        h = haushalt({"jahr": 2026, "veranlagung": "zusammen",
                      "haushalt": {"freistellungsauftraege": [{"institut": "Bank Eins", "betrag": 1600}]}}, R)
        self.assertFalse(h.befunde)


class Vermoegen(unittest.TestCase):
    def test_net_wealth_with_loans_and_an_old_date(self):
        h = hh({"vermoegen": [{"bezeichnung": "Konto", "typ": "konto", "stand": "2026-12-31", "betrag": 1500, "anfang": 1000},
                              {"bezeichnung": "Auto", "typ": "fahrzeug", "stand": "2025-06-30", "betrag": 8000},
                              {"bezeichnung": "Ratenkauf", "typ": "kredit", "stand": "2026-12-31", "betrag": -700}],
                "kredite": [{"bezeichnung": "Darlehen", "restschuld": 5000, "stand": "2026-12-01", "rate": 1000, "zinssatz": 0}]})
        self.assertEqual(summen(h)["vermoegen"], {"aktiva": D("9500.00"), "schulden": D("-5700.00"), "netto": D("3800.00")})
        self.assertEqual(h.vermoegen[0]["veraenderung"], D("500.00"))
        self.assertIn("Vermögen Auto: Stand 30.06.2025 ist älter als das Jahr 2026", h.befunde)

    def test_an_asset_bought_and_sold(self):
        auto = {"bezeichnung": "Auto", "typ": "fahrzeug", "stand": "2026-12-31", "betrag": 900}
        kauf, verkauf = {"datum": "2026-03-01", "betrag": 1000}, {"datum": "2026-09-01", "betrag": 800}
        h = hh({"vermoegen": [{**auto, "kauf": kauf}, {**auto, "betrag": 0, "kauf": kauf, "verkauf": verkauf}]})
        self.assertEqual(h.vermoegen[0]["kauf"], {"datum": "2026-03-01", "betrag": D("1000.00")})
        self.assertEqual(h.vermoegen[1]["verkauf"], {"datum": "2026-09-01", "betrag": D("800.00")})
        h = hh({"vermoegen": [{**auto, "betrag": 0, "verkauf": {**verkauf, "geschaetzt": 850}}]})
        self.assertEqual(h.vermoegen[0]["verkauf"]["geschaetzt"], D("850.00"))
        for falsch in ({"betrag": 0, "verkauf": {**verkauf, "geschaetzt": -1}}, {"kauf": {**kauf, "geschaetzt": 1}}, {"kauf": 1000},
                       {"kauf": {"datum": "2026-03-01"}}, {"kauf": {**kauf, "ort": "x"}}, {"kauf": {**kauf, "betrag": -1}},
                       {"kauf": {**kauf, "datum": "2027-01-01"}}, {"verkauf": verkauf},
                       {"betrag": 0, "kauf": {**kauf, "datum": "2026-10-01"}, "verkauf": verkauf}):
            with self.subTest(falsch), self.assertRaisesRegex(ValueError, "Auto"):
                hh({"vermoegen": [{**auto, **falsch}]})

    def test_payments_and_payouts_in_parts(self):
        def teil(tag, betrag):
            return {"datum": tag, "betrag": betrag}
        haus = {"bezeichnung": "Bau", "typ": "immobilie", "stand": "2026-12-31", "betrag": 900}
        bau = {"bezeichnung": "Bau", "restschuld": 5000, "stand": "2026-12-01", "rate": 1000, "zinssatz": 0}
        h = hh({"vermoegen": [{**haus, "zahlungen": [teil("2026-09-01", 50), teil("2026-03-01", -20)]}],
                "kredite": [{**bau, "auszahlungen": [teil("2025-12-29", 4000), teil("2026-03-10", 1000)]}]})
        self.assertEqual(h.vermoegen[0]["zahlungen"], [teil("2026-03-01", D("-20.00")), teil("2026-09-01", D("50.00"))])
        self.assertEqual(h.kredite[0]["auszahlungen"], [teil("2025-12-29", D("4000.00")), teil("2026-03-10", D("1000.00"))])
        for falsch in (5, [5], [{"datum": "2026-03-01"}], [teil("2027-01-01", 1)]):
            for art, p, k in (("vermoegen", haus, "zahlungen"), ("kredite", bau, "auszahlungen")):
                with self.subTest(falsch, art=art), self.assertRaisesRegex(ValueError, f"Bau: {k}"):
                    hh({art: [{**p, k: falsch}]})
        with self.assertRaisesRegex(ValueError, "Bau: auszahlungen"):
            hh({"kredite": [{**bau, "auszahlungen": [teil("2026-03-01", -1)]}]})
        with self.assertRaisesRegex(ValueError, "Bau: zahlungen"):
            hh({"vermoegen": [{**haus, "betrag": 0, "verkauf": teil("2026-05-01", 9), "zahlungen": [teil("2026-06-01", 1)]}]})

    def test_a_car_valued_by_the_curve(self):
        kurve = {"erstzulassung": "2016-01-01", "datum": "2026-01-01", "betrag": 1000}      # ten years old: 12 % a year
        auto = {"bezeichnung": "Auto", "typ": "fahrzeug", "stand": "2026-12-31", "wertkurve": kurve}
        verkauf = {"datum": "2026-07-02", "betrag": 900}
        h = hh({"vermoegen": [auto, {**auto, "stand": "2026-07-02", "verkauf": verkauf}]})
        self.assertEqual(h.vermoegen[0]["betrag"], D("880.00"))
        self.assertEqual((h.vermoegen[1]["betrag"], h.vermoegen[1]["verkauf"]["geschaetzt"]), (D("0.00"), D("938.00")))
        for falsch in ({"betrag": 880}, {"verkauf": {**verkauf, "geschaetzt": 938}}, {"verkauf": 900}, {"wertkurve": 1000},
                       {"wertkurve": {"datum": "2026-01-01", "betrag": 1000}}, {"wertkurve": {**kurve, "erstzulassung": "2026-02-01"}},
                       {"wertkurve": {**kurve, "betrag": -1}},
                       {"wertkurve": {**kurve, "betrag": "1.000,00"}}, {"wertkurve": {**kurve, "datum": "2026-02-30"}}):
            with self.subTest(falsch), self.assertRaisesRegex(ValueError, "Auto"):
                hh({"vermoegen": [{**auto, **falsch}]})

    def test_the_curve_itself(self):
        neu = "2010-01-01"
        for jahr, rest in ((2010, 10000), (2011, 7500), (2014, 4939), (2018, 3099), (2020, 2400)):     # 25 %, 3 × 13 %, 4 × 11 %, 2 × 12 %
            with self.subTest(jahr):
                self.assertAlmostEqual(wertkurve.wert(10000, neu, f"{jahr}-01-01", neu), D(rest), delta=2)
        self.assertEqual(wertkurve.wert("1000.50", "2013-05-05", "2013-05-05", neu), D("1000.50"))
        spaeter = wertkurve.wert(100000, "2013-05-05", "2022-03-01", neu)      # and back again, through three of the rates
        self.assertAlmostEqual(wertkurve.wert(spaeter, "2022-03-01", "2013-05-05", neu), D(100000), delta=2)

    def test_the_curve_on_the_command_line(self):
        def lauf(*a):
            aus = io.StringIO()
            with contextlib.redirect_stdout(aus), contextlib.redirect_stderr(aus):
                try:
                    return wertkurve.main([*a, "--datum", "2024-01-01", "--erstzulassung", "2012-01-01"]), aus.getvalue()
                except SystemExit as e:
                    return e.code, aus.getvalue()
        code, aus = lauf("1000", "--bis", "2026-01-01", "--vergleich", "700")
        self.assertEqual((code, [z.split()[0] for z in aus.splitlines()[:-1]]), (0, ["01.01.2024", "31.12.2024", "31.12.2025", "01.01.2026"]))
        self.assertIn("700,00 €, 74,00 € weniger als die Kurve; zurückgerechnet auf den 01.01.2024: 904,00 €", aus)
        self.assertEqual(lauf("1000", "--bis", "2022-06-01")[1].split()[0], "01.06.2022")                 # an earlier day
        self.assertEqual([lauf(*a)[0] for a in (("1.000,00",), ("1.000",), ("1000", "--vergleich", "1.000"), ("1000", "--bis", "2011-01-01"),
                                                     ("1000", "--bis", "2023-06-31"), ("1000", "--bis", "morgen"))], [2] * 6)

    def test_previous_year_supplies_what_is_not_valued_again(self):
        with tempfile.TemporaryDirectory() as t:
            Path(t, "vor.yaml").write_text(
                "jahr: 2025\nhaushalt:\n  vermoegen:\n"
                "    - {bezeichnung: Haus, typ: immobilie, stand: 2025-10-01, betrag: 300000}\n"
                "    - {bezeichnung: Abbezahlt, typ: kredit, stand: 2025-12-31, betrag: 0}\n"
                "    - {bezeichnung: Konto, typ: konto, stand: 2025-12-31, betrag: 900}\n", encoding="utf-8")
            h = haushalt({"jahr": 2026, "haushalt": {"vorjahr": "vor.yaml", "vermoegen": [
                {"bezeichnung": "Konto", "typ": "konto", "stand": "2026-12-31", "betrag": 1200}]}}, R, t, (), Path(t, "dieses.yaml"))
        self.assertEqual([(v["bezeichnung"], v["betrag"], v.get("vorjahr", False)) for v in h.vermoegen],
                         [("Konto", D("1200.00"), False), ("Haus", D("300000.00"), True)])     # Konto is valued again
        self.assertEqual(h.vermoegen[1]["notiz"], "aus vor.yaml")
        self.assertIn("Vermögen Haus: Stand 01.10.2025 ist älter als das Jahr 2026", h.befunde)


class Versicherungen(unittest.TestCase):
    """An insurance is a contract with a `versicherung:` block; the risks are a map of what it covers."""
    VERTRAEGE = [
        {"bezeichnung": "Haftpflicht", "betrag": -60, "zyklus": "jährlich", "kategorie": "versicherung",
         "versicherung": {"sparte": "Haftung", "anbieter": "Muster AG", "nummer": "1-2-3", "leistung": "10 Mio. €",
                          "prio": 1, "ablauf": "2027-03", "verlauf": [{"ab": "2020-09", "betrag": -48}],
                          "notizen": ["Kinder mitversichert", " "], "deckt": ["Schaden an Dritten"]}},
        {"bezeichnung": "Hausrat", "betrag": -6.50, "kategorie": "versicherung",
         "versicherung": {"sparte": "Wohnen", "deckt": ["Einbruch", "Schaden an Dritten"]}},
        {"bezeichnung": "Alte Unfall", "betrag": -9, "kategorie": "versicherung", "bis": "2026-04",
         "versicherung": {"sparte": "Unfall", "deckt": ["Unfall"]}},
        {"bezeichnung": "Miete", "betrag": -700, "kategorie": "miete"}]
    RISIKEN = [
        {"bezeichnung": "Schaden an Dritten", "bereich": "Haftung", "wahrscheinlichkeit": 2, "tragweite": 5,
         "produkt": "Privathaftpflicht", "empfehlung": "muss"},
        {"bezeichnung": "Einbruch", "bereich": "Wohnen", "wahrscheinlichkeit": 2, "tragweite": 3},
        {"bezeichnung": "Fahrrad gestohlen", "bereich": "Wohnen", "wahrscheinlichkeit": 3, "tragweite": 1,
         "selbst": "aus dem Ersparten"},
        {"bezeichnung": "Unfall", "bereich": "Gesundheit", "wahrscheinlichkeit": 2, "tragweite": 4}]

    def test_block_read_and_summed(self):
        from taxde.haushalt import anzeige
        h = hh({"vertraege": self.VERTRAEGE, "risiken": self.RISIKEN})
        v = h.zeilen[0].versicherung
        self.assertEqual((v["sparte"], v["prio"], v["ablauf"], v["notizen"]), ("Haftung", 1, "2027-03", ["Kinder mitversichert"]))
        self.assertEqual(v["verlauf"], [{"ab": "2020-09", "betrag": D("-48.00")}])
        self.assertIsNone(h.zeilen[3].versicherung)
        # in force: Haftpflicht 5.00 and Hausrat 6.50 a month; the accident insurance ended in April
        self.assertEqual(summen(h)["versicherungen"], {"anzahl": 2, "monatlich": D("-11.50")})
        a = anzeige(h)
        self.assertEqual(a["zeilen"][1]["versicherung"]["sparte"], "Wohnen")
        self.assertNotIn("versicherung", a["zeilen"][3])
        self.assertNotIn("versicherungen", summen(hh({"vertraege": self.VERTRAEGE[3:]})))

    def test_risks_covered_carried_open(self):
        h = hh({"vertraege": self.VERTRAEGE, "risiken": self.RISIKEN})
        r = {x["bezeichnung"]: x for x in h.risiken}
        self.assertEqual(r["Schaden an Dritten"]["status"], "abgesichert")
        self.assertEqual(r["Schaden an Dritten"]["durch"], ["Haftpflicht", "Hausrat"])
        self.assertEqual(r["Schaden an Dritten"]["monatlich"], D("-11.50"))
        self.assertEqual(r["Fahrrad gestohlen"]["status"], "selbst getragen")
        self.assertEqual((r["Unfall"]["status"], r["Unfall"]["ruhend"]), ("offen", ["Alte Unfall"]))
        # the usual product and how much it is advised: optional, empty where not given
        self.assertEqual((r["Schaden an Dritten"]["produkt"], r["Schaden an Dritten"]["empfehlung"]), ("Privathaftpflicht", "muss"))
        self.assertEqual((r["Einbruch"]["produkt"], r["Einbruch"]["empfehlung"]), ("", ""))
        from taxde.haushalt import anzeige
        self.assertEqual(len(anzeige(h)["risiken"]), 4)

    def test_mistakes_are_named(self):
        def fehler(block):
            with self.assertRaises(ValueError) as c:
                hh(block)
            return str(c.exception)

        def v(**x):
            return {"vertraege": [{"bezeichnung": "V", "betrag": -1, "kategorie": "k", "versicherung": {"sparte": "S", **x}}]}

        self.assertIn("unbekannte Angabe tarif", fehler(v(tarif="X")))
        self.assertIn("sparte fehlt", fehler({"vertraege": [{"bezeichnung": "V", "betrag": -1, "kategorie": "k", "versicherung": {}}]}))
        self.assertIn("prio", fehler(v(prio=0)))
        self.assertIn("deckt 'Sturm', das unter risiken: fehlt", fehler(v(deckt=["Sturm"])))
        self.assertIn("nur bei vertraege", fehler({"schaetzungen": [{"bezeichnung": "S", "betrag": -1, "kategorie": "k",
                                                                      "grundlage": "g", "versicherung": {"sparte": "S"}}]}))

        def r(**x):
            return {"risiken": [{"bezeichnung": "R", "bereich": "B", "wahrscheinlichkeit": 1, "tragweite": 1, **x}]}

        self.assertIn("tragweite ist eine ganze Zahl von 1 bis 5", fehler(r(tragweite=6)))
        self.assertIn("bereich fehlt", fehler(r(bereich="")))
        self.assertIn("empfehlung ist muss, sollte, kann", fehler(r(empfehlung="unbedingt")))
        self.assertIn("steht zweimal da", fehler({"risiken": r()["risiken"] * 2}))


if __name__ == "__main__":
    unittest.main()
