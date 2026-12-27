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
from types import SimpleNamespace

from taxde import kontoauszug, wertkurve
from taxde.buchfuehrung import befunde, buecher, uebersicht
from taxde.haushalt import anzeige, haushalt, ist_summen, summen, tilgungsplan, zinssatz_aus_laufzeit, zyklus_monate
from taxde.kontoauszug import Buchung, csv_buchungen, pdf_buchungen, zahl
from taxde.regelmaessig import deckung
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

    def test_the_day_on_a_line_of_its_own_and_the_minus_behind(self):
        cfg = {"buchungstag": r"^Buchungsdatum: (?P<datum>\d\d\.\d\d\.\d{4})$",
               "buchung": r"^(?P<text>\S.*?)\s{2,}\d\d\.\d\d\s+(?P<betrag>[\d.]*\d,\d\d-?)$",
               "alter_saldo": r"Alter Kontostand vom \S+\s+(?P<betrag>[\d.]*\d,\d\d-?)",
               "neuer_saldo": r"Neuer Kontostand vom \S+\s+(?P<betrag>[\d.]*\d,\d\d-?)"}
        text = ("Alter Kontostand vom 28.02.2026      120,00-\n"
                "Buchungsdatum: 01.03.2026\n"
                "Stadtwerke AG               01.03            1.049,50-\n"
                "Abschlag 03/2026\n"
                "Buchungsdatum: 15.03.2026\n"
                "Arbeitgeber GmbH            15.03                        2.200,00\n"
                "Lohn März\n"
                "Neuer Kontostand vom 31.03.2026      1.030,50\n")
        alt, neu, b = pdf_buchungen(text, cfg, "Giro", "maerz.pdf")
        self.assertEqual((alt, neu), (D("-120.00"), D("1030.50")))
        self.assertEqual([(x.datum, x.betrag, x.text) for x in b], [(date(2026, 3, 1), D("-1049.50"), "Stadtwerke AG"),
                                                                    (date(2026, 3, 15), D("2200.00"), "Arbeitgeber GmbH")])
        self.assertEqual(b[0].zweck, "Abschlag 03/2026")
        self.assertEqual(alt + sum(x.betrag for x in b), neu)
        with self.assertRaises(ValueError):           # a booking before any day is an error, not a guess
            pdf_buchungen("Stadtwerke AG               01.03            49,50-\n", cfg, "Giro")
        with self.assertRaises(ValueError):           # buchungstag without its group
            pdf_buchungen(text, {**cfg, "buchungstag": "^Buchungsdatum"}, "Giro")

    # one file, several accounts: a summary first, then per account a title, a heading, its columns and a closing row
    SAMMEL = ('"Zusammenfassung",,,,\n'
              ',,,,\n'
              '"Konto (EUR)",,,,\n'
              '"Kontonummer",DE00 0000,"Eröffnet",01.01.2026\n'
              ',,Schlussguthaben,"1.070,00€"\n'
              '---------,,,,\n'
              '"Umsätze",,,,\n'
              '"Konto (EUR)",,,,\n'
              '"Umsätze des Kontos",,,,\n'
              'Datum,Beschreibung,Betrag,Guthaben,Gebühren\n'
              '02.01.2026,"Einzahlung","100,00€","100,00€","0,00€"\n'
              '05.01.2026,"Bäckerei","-30,00€","70,00€","0,00€"\n'
              '07.01.2026,"Arbeitgeber GmbH","1.000,00€","1.070,00€","0,00€"\n'
              'Gesamt,,"1.070,00€",,"0,00€"\n'
              '---------,,,,\n'
              '"Konto (CHF)",,,,\n'
              '"Umsätze des Kontos",,,,\n'
              'Datum,Beschreibung,Betrag,Betrag,Guthaben,Guthaben\n'
              '03.01.2026,"Umtausch","10,00€","9,50 CHF","10,00€","9,50 CHF"\n'
              '04.01.2026,"Kiosk","-5,10€","-4,75 CHF","4,90€","4,75 CHF"\n'
              'Gesamt,,"4,90€","4,75 CHF",,\n'
              '---------,,,,\n'
              '"Leer (EUR)",,,,\n'
              'Datum,Beschreibung,Betrag,Guthaben,Gebühren\n'
              'Gesamt,,"0,00€",,"0,00€"\n')

    def test_one_account_of_a_file_that_holds_several(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t, "sammel.csv")
            p.write_text(self.SAMMEL, encoding="utf-8")
            cfg = {"abschnitt": "Konto (EUR)", "datum": "Datum", "betrag": "Betrag", "text": "Beschreibung", "saldo": "Guthaben"}
            b, bef, saldo = csv_buchungen(p, cfg, "Konto")
            # the summary with the same title is passed over (a row with several cells before any column names),
            # the row 'Gesamt' ends the section, the euro signs are read
            self.assertEqual([(x.datum, x.betrag, x.text) for x in b], [(date(2026, 1, 2), D("100.00"), "Einzahlung"),
                                                                        (date(2026, 1, 5), D("-30.00"), "Bäckerei"),
                                                                        (date(2026, 1, 7), D("1000.00"), "Arbeitgeber GmbH")])
            self.assertEqual((bef, saldo, b[0].saldo_vorher), ([], D("1070.00"), D("0.00")))
            # a column name that comes twice: first the euro, then the account's own currency as 'Name (2)'
            chf = {**cfg, "abschnitt": "Konto (CHF)"}
            self.assertEqual([x.betrag for x in csv_buchungen(p, chf, "CHF")[0]], [D("10.00"), D("-5.10")])
            b, bef, saldo = csv_buchungen(p, {**chf, "betrag": "Betrag (2)", "saldo": "Guthaben (2)"}, "CHF")
            self.assertEqual(([x.betrag for x in b], bef, saldo), ([D("9.50"), D("-4.75")], [], D("4.75")))
            # a section without rows is no error, a missing one and a missing column are
            self.assertEqual(csv_buchungen(p, {**cfg, "abschnitt": "Leer (EUR)"}, "Leer")[0], [])
            with self.assertRaises(ValueError) as e:
                csv_buchungen(p, {**cfg, "abschnitt": "Leer (EUR)", "saldo": "Kontostand"}, "Leer")
            self.assertIn("Spalte Kontostand", str(e.exception))
            with self.assertRaises(ValueError) as e:
                csv_buchungen(p, {**cfg, "abschnitt": "Depot"}, "Depot")
            self.assertIn("Abschnitt 'Depot'", str(e.exception))

    def test_amounts_with_their_currency_and_plain_files_as_before(self):
        self.assertEqual([kontoauszug._csv_zahl(x) for x in ["17,99€", "-2,50 CHF", "EUR 3,00", "€ -1.234,56", "8,00"]],
                         [D("17.99"), D("-2.50"), D("3.00"), D("-1234.56"), D("8.00")])
        with self.assertRaises(ValueError):
            kontoauszug._csv_zahl("zwölf €")
        with tempfile.TemporaryDirectory() as t:       # without abschnitt: the first row holds the column names, as before
            p = Path(t, "a.csv")
            p.write_text('Datum,Text,Betrag\n01.02.2026,Laden,"-4,20 €"\n', encoding="utf-8")
            b, bef, _ = csv_buchungen(p, {"datum": "Datum", "betrag": "Betrag", "text": "Text"}, "A")
            self.assertEqual([(x.datum, x.betrag) for x in b], [(date(2026, 2, 1), D("-4.20"))])

    def test_a_section_with_dates_in_another_format_is_an_error(self):
        with tempfile.TemporaryDirectory() as t:        # not an empty or a shortened section
            p = Path(t, "sammel.csv")
            cfg = {"abschnitt": "Konto (EUR)", "datum": "Datum", "betrag": "Betrag", "text": "Beschreibung"}
            for alt, neu in (("02.01.2026", "2026-01-02"), ("07.01.2026", "7. Jan. 2026")):
                p.write_text(self.SAMMEL.replace(alt, neu), encoding="utf-8")
                with self.assertRaises(ValueError) as e:
                    csv_buchungen(p, cfg, "Konto")
                self.assertIn("csv.datumsformat", str(e.exception))

    def test_amounts_with_a_decimal_point_and_a_fee_of_their_own(self):
        kopf = "Art,Produkt,Datum des Beginns,Datum des Abschlusses,Beschreibung,Betrag,Gebühr,Währung,Status,Kontostand\n"
        zeilen = ("Einzahlung,Giro,2026-01-02 08:00:00,2026-01-02 08:00:05,Aufladung,\"1,200.00\",0.00,EUR,ABGESCHLOSSEN,1200.00\n"
                  "Kartenzahlung,Giro,2026-01-03 09:00:00,2026-01-04 10:00:00,Bäckerei,-4.20,0.00,EUR,ABGESCHLOSSEN,1195.80\n"
                  "Kartenzahlung,Giro,2026-01-04 09:00:00,,Hotel,-80.00,0.00,EUR,AUSSTEHEND,\n"
                  "Kartenzahlung,Giro,2026-01-04 09:30:00,,Kiosk,-3.00,0.00,EUR,STORNIERT,\n"
                  "Geldautomat,Giro,2026-01-05 09:00:00,2026-01-05 09:00:00,Bargeld,-100.00,2.00,EUR,ABGESCHLOSSEN,1093.80\n"
                  "Einzahlung,Erspartes,2026-01-05 10:00:00,2026-01-05 10:00:00,Sparen,5.00,0.00,EUR,ABGESCHLOSSEN,5.00\n")
        cfg = {"datum": "Datum des Abschlusses", "datumsformat": "%Y-%m-%d %H:%M:%S", "zahlenformat": "punkt",
               "betrag": "Betrag", "gebuehr": "Gebühr", "text": "Beschreibung", "zweck": "Art", "saldo": "Kontostand",
               "filter": {"Produkt": "Giro", "Währung": "EUR", "Status": "ABGESCHLOSSEN"}}
        with tempfile.TemporaryDirectory() as t:
            p = Path(t, "umsatz.csv")
            p.write_text(kopf + zeilen, encoding="utf-8")
            b, bef, saldo = csv_buchungen(p, cfg, "Karte")
            self.assertEqual([(x.datum, x.betrag, x.text) for x in b], [(date(2026, 1, 2), D("1200.00"), "Aufladung"),
                                                                        (date(2026, 1, 4), D("-4.20"), "Bäckerei"),
                                                                        (date(2026, 1, 5), D("-102.00"), "Bargeld")])
            self.assertEqual((bef, saldo, b[0].saldo_vorher), ([], D("1093.80"), D("0.00")))
            ohne = {k: v for k, v in cfg.items() if k != "gebuehr"}       # the fee left out shows in the balance
            self.assertEqual(len(csv_buchungen(p, ohne, "Karte")[1]), 1)
            for falsch, wort in (({**cfg, "zahlenformat": "komma"}, "zahlenformat"),       # no -420 out of -4.20
                                 ({**cfg, "zahlenformat": "englisch"}, "erlaubt: komma, punkt"),
                                 ({**cfg, "gebuehr": "Entgelt"}, "Spalte Entgelt")):
                with self.assertRaises(ValueError) as e:
                    csv_buchungen(p, falsch, "Karte")
                self.assertIn(wort, str(e.exception))

    def test_an_amount_must_fit_its_number_format(self):
        gut = {"komma": {"1.234,56": "1234.56", "1234,56": "1234.56", "-0,10": "-0.10", "- 6,88": "-6.88", "1.234.567": "1234567",
                         "12\u00a0€": "12", "$ 3,00": "3.00"},
               "punkt": {"1,234.56": "1234.56", "1234.56": "1234.56", "-0.10": "-0.10", "17.99€": "17.99", "-2.50 CHF": "-2.50",
                         "1,234,567": "1234567", "8": "8"}}
        schlecht = {"komma": ["-4.20", "10.00", "1.23,45", "1,234.56", "", "€", "12,50 Euro"],
                    "punkt": ["-4,20", "10,00", "1,23.45", "1.234,56", "", "€", "12.50 Euro"]}
        for f, werte in gut.items():
            for text, betrag in werte.items():
                with self.subTest(f, text=text):
                    self.assertEqual(kontoauszug._csv_zahl(text, f), D(betrag))
        for f, texte in schlecht.items():
            for text in texte:
                with self.subTest(f, text=text), self.assertRaisesRegex(ValueError, "zahlenformat"):
                    kontoauszug._csv_zahl(text, f)

    def test_section_and_its_accounts_through_the_household(self):
        csv_ = {"datum": "Datum", "betrag": "Betrag", "text": "Beschreibung"}
        with tempfile.TemporaryDirectory() as t:       # two accounts out of one file, each with its own bookings and balance
            Path(t, "sammel.csv").write_text(self.SAMMEL, encoding="utf-8")
            h = haushalt({"jahr": 2026, "haushalt": {
                "konten": [{"bezeichnung": "Konto", "typ": "konto", "belege": ["sammel.csv"],
                            "csv": {**csv_, "abschnitt": "Konto (EUR)", "saldo": "Guthaben"}},
                           {"bezeichnung": "Konto CHF", "belege": ["sammel.csv"], "csv": {**csv_, "abschnitt": "Konto (CHF)"}},
                           {"bezeichnung": "Leer", "belege": ["sammel.csv"], "csv": {**csv_, "abschnitt": "Leer (EUR)", "saldo": "Guthaben"}}],
                "regeln": [{"muster": "Umtausch|Einzahlung", "umbuchung": True}, {"muster": ".", "kategorie": "x"}]}}, R, t)
        self.assertEqual([(k["bezeichnung"], k["buchungen_im_jahr"]) for k in h.konten], [("Konto", 3), ("Konto CHF", 2), ("Leer", 0)])
        self.assertEqual((h.konten[0]["saldo_anfang"], h.konten[0]["saldo_ende"]), (D("0.00"), D("1070.00")))
        self.assertEqual([b.betrag for b in h.buchungen if b.umbuchung], [D("100.00"), D("10.00")])
        self.assertEqual([(v["bezeichnung"], v["betrag"]) for v in h.vermoegen], [("Konto", D("1070.00"))])

    def test_a_section_at_the_end_of_the_file_and_with_another_separator(self):
        cfg = {"abschnitt": "Konto (EUR)", "datum": "Datum", "betrag": "Betrag", "text": "Text", "trennzeichen": ";", "kodierung": "cp1252"}
        with tempfile.TemporaryDirectory() as t:       # no closing row; the title is only the first cell, not a text that holds it
            p = Path(t, "sammel.csv")
            p.write_text("Übersicht Konto (EUR)\nKonto (EUR)\nUmsätze\nDatum;Text;Betrag\n02.01.2026;Bäckerei;-1,50\n03.01.2026;Kiosk;-2,00",
                         encoding="cp1252")
            self.assertEqual([(x.text, x.betrag) for x in csv_buchungen(p, cfg, "K")[0]], [("Bäckerei", D("-1.50")), ("Kiosk", D("-2.00"))])

    # the files in example/: a bank's file with several accounts, and the text of a PDF with the day on its own line
    BEISPIELE = Path(__file__).resolve().parent / "example"
    SPALTEN = {"datum": "Datum", "betrag": "Geld ein-/ausgezahlt", "text": "Beschreibung"}
    FREMD = {**SPALTEN, "abschnitt": "Konto (CHF)", "saldo": "Guthaben (2)", "saldo_betrag": "Geld ein-/ausgezahlt (2)",
             "saldo_euro": "Guthaben"}

    def test_the_example_file_with_several_accounts(self):
        p = self.BEISPIELE / "kontoauszug-2026-sammelexport.csv"

        def lies(abschnitt, **weitere):
            b, bef, saldo = csv_buchungen(p, {**self.SPALTEN, "abschnitt": abschnitt, **weitere}, "K")
            return len(b), sum(x.betrag for x in b), saldo, len(bef)
        self.assertEqual(lies("Konto (EUR)", saldo="Guthaben"), (4, D("1070.00"), D("1070.00"), 0))    # the fee is in the amount
        self.assertEqual(lies("Konto (EUR)", saldo="Guthaben", gebuehr="Gebühren")[3], 1)              # taken off again: a finding
        self.assertEqual(lies("Konto (CHF)", saldo="Guthaben"), (2, D("4.90"), D("5.00"), 1))          # 10.00 - 5.10 is not 5.00
        self.assertEqual(lies("Konto (CHF)", betrag="Geld ein-/ausgezahlt (2)", saldo="Guthaben (2)"), (2, D("4.75"), D("4.75"), 0))
        self.assertEqual(lies("Leer (EUR)", saldo="Guthaben"), (0, 0, None, 0))

    def test_the_example_text_with_the_day_on_its_own_line(self):
        text = (self.BEISPIELE / "kontoauszug-2026-buchungstag.txt").read_text(encoding="utf-8")
        betrag = r"(?P<betrag>[\d.]*\d,\d\d-?)"
        cfg = {"stand": r"Kontoauszug vom (?P<datum>\d\d\.\d\d\.\d{4})", "buchungstag": r"^Buchungsdatum: (?P<datum>\d\d\.\d\d\.\d{4})$",
               "buchung": r"^(?P<text>\S.*?)\s{2,}\d\d\.\d\d\s+" + betrag + "$",
               "alter_saldo": r"Alter Kontostand vom \S+\s+" + betrag, "neuer_saldo": r"Neuer Kontostand vom \S+\s+" + betrag}
        alt, neu, b = pdf_buchungen(text, cfg, "Giro")
        self.assertEqual((alt, [x.betrag for x in b], neu), (D("-120.00"), [D("-1049.50"), D("2200.00")], D("1030.50")))
        self.assertEqual(kontoauszug.pdf_stand(text, cfg, "Giro"), "2026-03-31")

    def test_another_currency_is_booked_in_euro_and_checked_in_its_own(self):
        h = haushalt({"jahr": 2026, "haushalt": {
            "konten": [{"bezeichnung": "Franken", "typ": "konto", "belege": ["kontoauszug-2026-sammelexport.csv"], "csv": self.FREMD}],
            "regeln": [{"muster": "Umgetauscht", "umbuchung": True}, {"muster": ".", "kategorie": "x"}]}}, R, self.BEISPIELE)
        k = h.konten[0]
        self.assertEqual([b.betrag for b in h.buchungen], [D("10.00"), D("-5.10")])
        self.assertEqual((k["saldo_anfang"], k["saldo_ende"], k["kursaenderung"], k["eigen"]), (D("0.00"), D("5.00"), D("0.10"), [D("0.00"), D("4.75")]))
        self.assertEqual((k["auszuege"][0]["geht_auf"], h.vermoegen[0]["betrag"]), (True, D("5.00")))
        self.assertFalse([x for x in h.befunde if "Saldo" in x or "fehlt ein Auszug" in x])

    def test_another_currency_without_the_euro_balance_and_wrong_settings(self):
        p = self.BEISPIELE / "kontoauszug-2026-sammelexport.csv"
        ohne = {k: v for k, v in self.FREMD.items() if k != "saldo_euro"}
        b, bef, saldo = csv_buchungen(p, ohne, "F")                    # checked, but the wealth in euro stays unknown
        self.assertEqual((len(b), bef, saldo, b[0].saldo_vorher), (2, [], None, None))
        h = haushalt({"jahr": 2026, "haushalt": {"konten": [{"bezeichnung": "F", "typ": "konto", "belege": [p.name], "csv": ohne}],
                                                 "regeln": [{"muster": ".", "kategorie": "x"}]}}, R, self.BEISPIELE)
        self.assertEqual((h.vermoegen, "saldo_ende" in h.konten[0], h.konten[0]["auszuege"][0]["geht_auf"]), ([], False, True))
        for falsch, wort in (({k: v for k, v in ohne.items() if k != "saldo"}, "braucht csv.saldo"),
                             ({k: v for k, v in self.FREMD.items() if k != "saldo_betrag"}, "csv.saldo_euro braucht beide"),
                             ({**self.FREMD, "gebuehr": "Gebühren"}, "gehen nicht zusammen"),
                             ({**self.FREMD, "saldo_euro": "Stand"}, "Spalte Stand")):
            with self.subTest(wort), self.assertRaisesRegex(ValueError, wort):
                csv_buchungen(p, falsch, "F")

    # two years in another currency; the rate moves within them and between them
    F_KOPF = "Datum;Text;Euro;Eigen;Stand;Stand eigen\n"
    F_2025 = F_KOPF + "01.12.2025;Tausch;100,00;100,00;100,00;100,00\n20.12.2025;Kiosk;-11,00;-10,00;99,00;90,00\n"
    F_2026 = F_KOPF + "05.01.2026;Kiosk;-12,00;-10,00;96,00;80,00\n10.02.2026;Tausch;24,00;20,00;120,00;100,00\n"

    def zwei_jahre(self, eins, zwei, belege=("1.csv",), jahr2=("2.csv",)):
        cfg = {"datum": "Datum", "text": "Text", "betrag": "Euro", "saldo": "Stand eigen", "saldo_betrag": "Eigen", "saldo_euro": "Stand",
               "trennzeichen": ";"}
        out = {}
        with tempfile.TemporaryDirectory() as t:
            Path(t, "1.csv").write_text(eins, encoding="utf-8")
            Path(t, "2.csv").write_text(zwei, encoding="utf-8")
            for jahr, b in ((2025, belege), (2026, jahr2)):
                out[jahr] = haushalt({"jahr": jahr, "haushalt": {"konten": [{"bezeichnung": "Fremd", "typ": "konto", "belege": list(b), "csv": cfg}],
                                      "regeln": [{"muster": "Tausch", "umbuchung": True}, {"muster": ".", "kategorie": "x"}]}}, R, t)
        return out, buecher({"erklaerungen": {f"{j}.yaml": {"anzeige": {"jahr": j, "haushalt": anzeige(h)}} for j, h in out.items()}})

    def test_the_rate_is_a_change_in_value_in_the_books(self):
        h, b = self.zwei_jahre(self.F_2025, self.F_2026)
        self.assertEqual([h[j].konten[0]["kursaenderung"] for j in h], [D("10.00"), D("0.00")])    # 0+100-11 -> 99; 108+12 -> 120
        self.assertEqual(h[2026].konten[0]["saldo_anfang"], D("108.00"))                           # 90 at the rate of 5 January
        self.assertEqual(befunde(b), [])
        self.assertEqual([(u["wertaenderung"], u["reinvermoegen"], u["offen_teile"].get("Bestand")) for u in uebersicht(b)],
                         [(D("10.00"), D("99.00"), None), (D("9.00"), D("120.00"), None)])         # 99 -> 108 on 1 January
        # both files read in both years: the same wealth, whichever rate opens the year
        h, b = self.zwei_jahre(self.F_2025, self.F_2026, ("1.csv", "2.csv"), ("1.csv", "2.csv"))
        self.assertEqual([(k["saldo_anfang"], k["saldo_ende"]) for k in (h[2025].konten[0], h[2026].konten[0])],
                         [(D("0.00"), D("99.00")), (D("99.00"), D("120.00"))])
        self.assertEqual((befunde(b), h[2026].konten[0]["kursaenderung"]), ([], D("9.00")))

    def test_the_rate_hides_no_missing_statement_and_no_lost_booking(self):
        luecke = self.F_2026.replace("-10,00;96,00;80,00", "-10,00;84,00;70,00").replace("120,00;100,00", "108,00;90,00")
        h, b = self.zwei_jahre(self.F_2025, luecke)                    # 90 at the end of 2025, 80 at the beginning of 2026
        self.assertTrue([x for x in befunde(b) if "Bestand am 1. Januar" in x], befunde(b))
        h, b = self.zwei_jahre(self.F_2025, luecke, jahr2=("1.csv", "2.csv"))
        self.assertIn("Konto Fremd: 2.csv beginnt mit 80,00, der Auszug davor endete mit 90,00 (Stand eigen) -- fehlt ein Auszug?", h[2026].befunde)
        h, _ = self.zwei_jahre(self.F_2025, self.F_2026)
        daten = {"erklaerungen": {f"{j}.yaml": {"anzeige": {"jahr": j, "haushalt": anzeige(x)}} for j, x in h.items()}}
        daten["erklaerungen"]["2026.yaml"]["anzeige"]["haushalt"]["buchungen"].pop()               # lost after the statement was read
        self.assertTrue([x for x in befunde(buecher(daten)) if "Kontoauszug in Euro" in x])

    def test_the_accounts_days_are_covered_in_its_own_currency(self):
        def h(jahr, von, bis, eigen, euro):
            return SimpleNamespace(jahr=jahr, konten=[{"bezeichnung": "F", "auszuege": [
                {"datei": f"{jahr}.csv", "von": von, "bis": bis, "alter_saldo": D(euro[0]), "neuer_saldo": D(euro[1]), "eigen": [D(x) for x in eigen]}]}])
        eins = h(2025, "2025-12-01", "2025-12-20", (0, 90), (0, 99))
        self.assertEqual(len(deckung([eins, h(2026, "2026-01-05", "2026-02-10", (90, 100), (108, 120))])["F"]), 1)
        self.assertEqual(len(deckung([eins, h(2026, "2026-01-05", "2026-02-10", (80, 100), (99, 120))])["F"]), 2)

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
