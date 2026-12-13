#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Regular receipts (taxde/regelmaessig.py): python regelmaessig_test.py

Every contract here is fictitious. Each test builds a folder of receipts (small text files) and the bookings by
hand, and asks on a fixed day what is there and what is missing.
"""
import contextlib
import io
import tempfile
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytaxde
from taxde import gesamt
from taxde import regelmaessig as rm
from taxde.kontoauszug import Buchung

HEUTE = date(2026, 5, 20)


def buchung(tag, betrag, text="Stadtwerke", zweck="", konto="Giro", vertrag=""):
    return Buchung(konto, date.fromisoformat(tag), D(betrag), text, zweck, vertrag=vertrag)


class Fall(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.ordner = Path(t.name)

    def dateien(self, *namen, inhalt=""):
        for n in namen:
            p = self.ordner / n
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(inhalt, encoding="utf-8")

    def fuellen(self, p, buchungen=(), deckung=((date(2024, 1, 1), date(2026, 4, 30)),), heute=HEUTE):
        e = rm.eintrag({"bezeichnung": "Strom", **p})
        konten = deckung if isinstance(deckung, dict) else {"Giro": list(deckung)} if deckung else {}
        rm.fuellen(e, self.ordner, list(buchungen), konten, heute.year)
        rm.ende_pruefen([e])
        return e

    def stand(self, e, heute=HEUTE):
        return {rm.zeitraum_text(e, z): rm.zustand(e, z, heute) for z in e.zeitraeume if rm.zustand(e, z, heute) != ("", "")}


class Monatlich(Fall):
    P = {"zyklus": "monatlich", "von": "2026-01", "belege": ["Strom/Rechnung_{jahr}-{monat}-{tag}.txt"],
         "buchung": {"muster": "Stadtwerke"}}

    def test_receipt_and_booking_of_every_month(self):
        self.dateien("Strom/Rechnung_2026-01-10.txt", "Strom/Rechnung_2026-03-10.txt")
        e = self.fuellen(self.P, [buchung("2026-01-15", "-60"), buchung("2026-02-15", "-60")])
        s = self.stand(e)
        self.assertEqual(len(s), 12)                                       # the whole year, so what is coming shows
        self.assertEqual([s[f"{m:02d}/2026"] for m in range(1, 6)], [
            ("da", "da"), ("fehlt", "da"), ("da", "fehlt"), ("fehlt", "fehlt"), ("offen", "offen")])
        texte = [rm.fehlt_text(*x) for x in rm.fehlende([e], HEUTE)]
        self.assertEqual(texte, ["Strom, 02/2026: Beleg zu 60,00 € vom 15.02.2026, erwartet als Strom/Rechnung_2026-02-TT.txt",
                                 "Strom, 03/2026: Buchung auf Giro",
                                 "Strom, 04/2026: Beleg, erwartet als Strom/Rechnung_2026-04-TT.txt",
                                 "Strom, 04/2026: Buchung auf Giro"])

    def test_a_missing_statement_is_not_a_missing_booking(self):
        e = self.fuellen(self.P, [buchung("2026-01-15", "-60")], [(date(2026, 1, 2), date(2026, 2, 27))])
        s = self.stand(e)
        self.assertEqual([s[f"{m:02d}/2026"][1] for m in range(1, 5)], ["da", "fehlt", "kein Auszug", "kein Auszug"])
        self.assertIn("Strom, 03/2026: Kontoauszug Giro, daher keine Buchung zu sehen",
                      [rm.fehlt_text(*x) for x in rm.fehlende([e], HEUTE)])

    def test_before_the_first_statement_there_is_nothing_to_say(self):
        e = self.fuellen({**self.P, "von": "2025-11"}, [], [(date(2026, 1, 2), date(2026, 4, 30))])
        self.assertEqual([self.stand(e)[k][1] for k in ("11/2025", "12/2025", "01/2026")], ["", "", "fehlt"])

    def test_a_gap_at_the_beginning_of_the_first_year_is_one(self):
        e = self.fuellen(self.P, [], [(date(2026, 3, 2), date(2026, 4, 30))])
        self.assertEqual([self.stand(e)[f"{m:02d}/2026"][1] for m in (1, 2, 3)], ["kein Auszug", "kein Auszug", "fehlt"])

    def test_not_due_until_the_deadline(self):
        e = self.fuellen({**self.P, "frist": 30})
        self.assertEqual(self.stand(e)["04/2026"], ("offen", "offen"))
        self.assertEqual(self.stand(e, date(2026, 5, 31))["04/2026"], ("fehlt", "fehlt"))

    def test_a_debit_just_before_its_month(self):
        # February is debited on 30 January, so January has two and February none
        e = self.fuellen(self.P, [buchung("2026-01-02", "-60"), buchung("2026-01-30", "-61"), buchung("2026-03-02", "-62")])
        self.assertEqual([z.buchungen[0].betrag if z.buchungen else None for z in e.zeitraeume[:4]], [D("-60"), D("-61"), D("-62"), None])

    def test_a_debit_before_the_first_month(self):
        e = self.fuellen(self.P, [buchung("2025-12-30", "-60"), buchung("2026-02-02", "-61")])
        self.assertEqual([self.stand(e)[k][1] for k in ("01/2026", "02/2026", "03/2026")], ["da", "da", "fehlt"])

    def test_a_copy_does_not_stand_for_the_next_month(self):
        self.dateien("Strom/Rechnung_2026-01-31.txt", "Strom/Rechnung_2026-01-31 Kopie.txt")
        e = self.fuellen({**self.P, "belege": ["Strom/Rechnung_{jahr}-{monat}-{tag}*.txt"]})
        self.assertEqual([self.stand(e)[k][0] for k in ("01/2026", "02/2026")], ["da", "fehlt"])
        self.dateien("Strom/Rechnung_2026-01-03.txt")                      # an invoice of another day does
        e = self.fuellen({**self.P, "belege": ["Strom/Rechnung_{jahr}-{monat}-{tag}*.txt"]})
        self.assertEqual([self.stand(e)[k][0] for k in ("01/2026", "02/2026")], ["da", "da"])

    def test_a_receipt_without_a_day_stays_in_its_month(self):
        self.dateien("Strom/a 2026-01.txt", "Strom/b 2026-01-05.txt")
        e = self.fuellen({**self.P, "belege": ["Strom/* {jahr}-{monat}.txt", "Strom/* {jahr}-{monat}-{tag}.txt"], "von": "2025-12"})
        self.assertEqual([self.stand(e)[k][0] for k in ("12/2025", "01/2026", "02/2026")], ["da", "da", "fehlt"])     # b moves, a cannot

    def test_a_given_period_is_not_moved(self):
        self.dateien("Strom/alt.txt", "Strom/Rechnung_2026-02-15.txt")
        e = self.fuellen({**self.P, "versatz": -1, "belege": [{"muster": "Strom/alt.txt", "zeitraum": "2026-03"}, *self.P["belege"]]})
        self.assertEqual([sorted(b.pfad.name for b in z.belege) for z in e.zeitraeume[:4]],
                         [[], [], ["Rechnung_2026-02-15.txt", "alt.txt"], []])

    def test_money_coming_back_is_no_debit(self):
        b = [buchung("2026-01-15", "-60"), buchung("2026-02-15", "-60"), buchung("2026-03-15", "12.50"), buchung("2026-02-18", "60")]
        e = self.fuellen(self.P, b)
        self.assertEqual([self.stand(e)[f"{m:02d}/2026"][1] for m in (1, 2, 3)], ["da", "da", "fehlt"])
        self.assertEqual(e.befunde, ["02/2026: 60,00 € am 18.02.2026 zurückgebucht"])
        e = self.fuellen({**self.P, "buchung": {"muster": "Stadtwerke", "gutschrift": True}}, b)
        self.assertEqual(self.stand(e)["03/2026"][1], "da")

    def test_a_contract_that_moved_to_another_account(self):
        e = self.fuellen(self.P, [buchung("2026-01-15", "-60"), buchung("2026-03-15", "-60", konto="Neu")],
                         {"Giro": [(date(2026, 1, 1), date(2026, 2, 27))], "Neu": [(date(2026, 1, 2), date(2026, 3, 30))]})
        self.assertEqual([self.stand(e)[f"{m:02d}/2026"][1] for m in (1, 2, 3, 4)], ["da", "fehlt", "da", "kein Auszug"])
        self.assertEqual([rm.fehlt_text(*x) for x in rm.fehlende([e], HEUTE) if x[2] != "Beleg"],
                         ["Strom, 02/2026: Buchung auf Giro, Neu", "Strom, 04/2026: Kontoauszug Neu, daher keine Buchung zu sehen"])

    def test_offset_of_the_booking(self):
        b = {"muster": "Stadtwerke", "versatz": 1, "konto": "Giro", "ohne": "Storno"}        # January is debited in February
        e = self.fuellen({**self.P, "buchung": b}, [buchung("2026-02-05", "-60"), buchung("2026-03-05", "-60", zweck="Storno"),
                                                    buchung("2026-03-05", "-60", konto="Neu")], [(date(2026, 1, 1), date(2026, 3, 31))])
        self.assertEqual([self.stand(e)[f"{m:02d}/2026"][1] for m in (1, 2, 3)], ["da", "fehlt", "kein Auszug"])

    def test_offset_of_one_pattern(self):
        self.dateien("Strom/Rechnung_2026-01-10.txt", "Strom/Nachtrag_2026-01-20.txt")
        e = self.fuellen({**self.P, "belege": [*self.P["belege"], {"muster": "Strom/Nachtrag_{jahr}-{monat}-{tag}.txt", "versatz": -1}]})
        self.assertEqual([[b.pfad.name for b in z.belege] for z in e.zeitraeume[:2]], [["Rechnung_2026-01-10.txt"], ["Nachtrag_2026-01-20.txt"]])

    def test_offset_of_the_receipt(self):
        self.dateien("Strom/Rechnung_2025-12-28.txt")                      # the invoice for January
        e = self.fuellen({**self.P, "versatz": -1})
        self.assertEqual(self.stand(e)["01/2026"][0], "da")
        self.assertEqual(e.zeitraeume[1].zeiger, "Strom/Rechnung_2026-01-TT.txt")

    def test_begin_and_end(self):
        e = self.fuellen({**self.P, "von": "2026-02", "bis": "2026-03"},
                         [buchung("2026-02-15", "-60"), buchung("2026-05-15", "-60")])
        self.assertEqual(list(self.stand(e)), ["02/2026", "03/2026", "05/2026"])     # May only because it was booked
        self.assertEqual(e.befunde, ["1 Buchung(en) nach dem Ende 03/2026, zuletzt am 15.05.2026"])

    def test_exceptions_name_their_reason(self):
        e = self.fuellen({**self.P, "ausnahmen": [{"zeitraum": "2026-02", "fehlt": "beleg", "grund": "nie verschickt"},
                                                  {"von": "2026-03", "grund": "Pause"}]})
        s = self.stand(e)
        self.assertEqual([s[k] for k in ("01/2026", "02/2026", "04/2026")],
                         [("fehlt", "fehlt"), ("ausgenommen", "fehlt"), ("ausgenommen", "ausgenommen")])

    def test_bookings_of_a_contract(self):
        e = self.fuellen({**self.P, "buchung": {"vertrag": "Strom A"}},
                         [buchung("2026-01-15", "-60", vertrag="Strom A"), buchung("2026-02-15", "-60", vertrag="Strom B")])
        self.assertEqual([self.stand(e)[k][1] for k in ("01/2026", "02/2026")], ["da", "fehlt"])


class AndereZyklen(Fall):
    def test_yearly_with_its_month(self):
        self.dateien("Auto/2024-12-03 Rechnung.txt", "Auto/2026-01-05 Rechnung.txt")
        e = self.fuellen({"zyklus": "jährlich", "monat": 1, "von": "2024-01", "belege": ["Auto/*Rechnung.txt"],
                          "buchung": {"muster": "Versicherung", "zweck": "AB-C 12"}},
                         [buchung("2024-01-15", "-300", "Versicherung", "AB-C 12"), buchung("2025-01-15", "-310", "Versicherung", "XY-Z 9")])
        # the invoice of December 2024 fills its own year; 2025 stays empty, and the other car's debit is not this one's
        self.assertEqual(self.stand(e), {"2024": ("da", "da"), "2025": ("fehlt", "fehlt"), "2026": ("da", "fehlt")})

    def test_yearly_invoice_dated_the_year_before(self):
        self.dateien("Auto/2023-12-03 Rechnung.txt", "Auto/2024-12-03 Rechnung.txt")
        e = self.fuellen({"zyklus": "jährlich", "monat": 1, "von": "2024-01", "versatz": -1, "belege": ["Auto/*Rechnung.txt"]})
        self.assertEqual([x[0] for x in self.stand(e).values()], ["da", "da", "fehlt"])

    def test_without_a_month_due_at_the_end_of_the_year(self):
        e = self.fuellen({"zyklus": "jährlich", "von": "2025-06", "belege": ["Rente/{jahr} Auskunft.txt"]})
        self.assertEqual(self.stand(e), {"2025": ("fehlt", ""), "2026": ("offen", "")})
        self.assertEqual(e.zeitraeume[0].zeiger, "Rente/2025 Auskunft.txt")

    def test_only_the_year_in_the_name(self):
        self.dateien("Rente/2025 Auskunft.txt")
        e = self.fuellen({"zyklus": "jährlich", "von": "2024-12", "belege": ["Rente/{jahr} Auskunft.txt"]})
        self.assertEqual([x[0] for x in self.stand(e).values()], ["fehlt", "da", "offen"])

    def test_only_the_year_before_in_the_name(self):
        self.dateien("Rente/2024 Auskunft.txt")                            # what is due in January 2025 names 2024
        e = self.fuellen({"zyklus": "jährlich", "monat": 1, "von": "2024-01", "versatz": -1, "belege": ["Rente/{jahr} Auskunft.txt"]})
        self.assertEqual([x[0] for x in self.stand(e).values()], ["fehlt", "da", "fehlt"])
        self.assertEqual([z.zeiger for z in e.zeitraeume], ["Rente/2023 Auskunft.txt", "Rente/2024 Auskunft.txt", "Rente/2025 Auskunft.txt"])

    def test_a_year_is_no_other_number(self):
        self.dateien("Rente/Nr 5202 Auskunft 2025.txt")
        e = self.fuellen({"zyklus": "jährlich", "von": "2025-01", "belege": ["Rente/*{jahr}*.txt"]})
        self.assertEqual([x[0] for x in self.stand(e).values()], ["da", "offen"])

    def test_yearly_debit_before_the_first_statement(self):
        e = self.fuellen({"zyklus": "jährlich", "monat": 1, "von": "2025-01", "buchung": {"muster": "A"}}, [], [(date(2025, 3, 3), date(2026, 4, 30))])
        self.assertEqual([x[1] for x in self.stand(e).values()], ["kein Auszug", "fehlt"])

    def test_quarters_and_every_second_year(self):
        e = self.fuellen({"zyklus": "vierteljährlich", "monat": 2, "von": "2026-01", "buchung": {"muster": "Rundfunk"}},
                         [buchung("2026-02-15", "-55", "Rundfunk")])
        self.assertEqual(list(self.stand(e).items())[:2], [("01-03/2026", ("", "da")), ("04-06/2026", ("", "offen"))])
        self.dateien("Wartung/2025-03-04 Rechnung.txt")
        e = self.fuellen({"zyklus": "alle 2 jahre", "von": "2023-03", "monat": 3, "belege": ["Wartung/*.txt"]})
        self.assertEqual(self.stand(e), {"2023-2024": ("fehlt", ""), "2025-2026": ("da", "")})


class JeBuchung(Fall):
    P = {"von": "2026-01", "belege": [{"muster": "Cloud/*.txt", "betrag": r"Total ([\d.,]+)"}], "buchung": {"muster": "CLOUD"}}

    def test_by_amount_then_by_date(self):
        self.dateien("Cloud/2026-02-01.txt", inhalt="Total 20,00")
        self.dateien("Cloud/2026-02-03.txt", inhalt="Total 10,00")
        self.dateien("Cloud/2026-04-01.txt", inhalt="Total 5,00")
        e = self.fuellen(self.P, [buchung("2026-02-02", "-10", "CLOUD"), buchung("2026-02-04", "-20", "CLOUD"), buchung("2026-01-20", "-7", "CLOUD")])
        self.assertEqual([[b.pfad.name for b in z.belege] for z in e.zeitraeume], [["2026-02-03.txt"], ["2026-02-01.txt"], []])
        self.assertEqual(e.befunde, ["Beleg ohne Buchung: 2026-04-01.txt (01.04.2026)"])
        self.assertEqual([rm.fehlt_text(*x) for x in rm.fehlende([e], HEUTE)],
                         ["Strom, 20.01.2026: Beleg zu 7,00 € vom 20.01.2026, erwartet als Cloud/*.txt"])

    def test_the_deadline_counts_from_the_booking(self):
        e = self.fuellen(self.P, [buchung("2026-05-06", "-7", "CLOUD")])   # 14 days without `frist:`
        self.assertEqual([self.stand(e, date(2026, 5, t))["06.05.2026"][0] for t in (20, 21)], ["offen", "fehlt"])

    def test_no_booking_at_all_is_named(self):
        self.assertEqual(self.fuellen(self.P).befunde, ["keine Buchung gefunden"])

    def test_bookings_after_the_end_unless_the_next_entry_has_them(self):
        e = rm.eintrag({"bezeichnung": "Alt", **self.P, "bis": "2026-01"})
        neu = rm.eintrag({"bezeichnung": "Neu", "zyklus": "monatlich", "von": "2026-02", "bis": "2026-02", "buchung": {"muster": "CLOUD"}})
        b = [buchung("2026-01-10", "-7", "CLOUD"), buchung("2026-02-10", "-7", "CLOUD")]
        for x in (e, neu):
            rm.fuellen(x, self.ordner, b, {}, 2026)
        rm.ende_pruefen([e, neu])
        self.assertEqual((e.befunde, neu.befunde), ([], []))
        rm.ende_pruefen([e])
        self.assertEqual(e.befunde, ["1 Buchung(en) nach dem Ende 01/2026, zuletzt am 10.02.2026"])


class DatumUndBetrag(Fall):
    def lesen(self, quelle, *namen, inhalt=""):
        self.dateien(*namen, inhalt=inhalt)
        e = rm.eintrag({"bezeichnung": "X", "zyklus": "jährlich", "von": "2020-01", "belege": [quelle]})
        return [b.datum.isoformat() for b in rm.belege_lesen(e, self.ordner)], e.befunde

    def test_from_any_date_in_the_name_or_its_folder(self):
        for name, d in (("a/Auszug_20250611.txt", "2025-06-11"), ("a/Report per 09.07.2025 (1).txt", "2025-07-09"),
                        ("a/Rechnung_17-06-2025.txt", "2025-06-17"), ("a/2025-07-00 Nachtrag.txt", "2025-07-01"),
                        ("2023-08-11 Stand/Stand.txt", "2023-08-11"), ("a/Konto_5202012345_2024-05.txt", "2024-05-01")):
            with self.subTest(name):
                self.assertEqual(self.lesen(name, name), ([d], []))

    def test_from_a_pattern_of_its_own(self):
        self.assertEqual(self.lesen({"muster": "*.txt", "datum": r"_(?P<jj>\d\d)_(?P<monat>\d\d)_(?P<tag>\d\d)"}, "Rechnung_23_04_17.txt"),
                         (["2023-04-17"], []))

    def test_from_the_text(self):
        for text, d in (("Datum: 05.11.2026", "2026-11-05"), ("Datum: 5. November 2026", "2026-11-05"),
                        ("Datum: November 2026", "2026-11-01"), ("Datum: 11/2026", "2026-11-01")):
            with self.subTest(text):
                self.assertEqual(self.lesen({"muster": "r.txt", "text": r"Datum: (.+)"}, "r.txt", inhalt=text), ([d], []))

    def test_what_has_no_date_is_named(self):
        self.assertEqual(self.lesen("*.txt", "ohne.txt"), ([], ["kein Datum gefunden: ohne.txt"]))

    def test_a_fixed_period_and_files_left_out(self):
        e = rm.eintrag({"bezeichnung": "X", "zyklus": "jährlich", "von": "2020-01",
                        "belege": [{"muster": "alt.txt", "zeitraum": 2021}, {"muster": "*.txt", "ohne": "Werbung"}]})
        self.dateien("alt.txt", "2022-01-01 Werbung.txt", "2022-01-01 Rechnung.txt")
        self.assertEqual([(b.pfad.name, b.datum.year) for b in rm.belege_lesen(e, self.ordner)],
                         [("alt.txt", 2021), ("2022-01-01 Rechnung.txt", 2022)])

    def test_receipt_against_booking(self):
        p = {"zyklus": "jährlich", "von": "2025-01", "belege": [{"muster": "*.txt", "betrag": r"Betrag ([\d.,]+)"}], "buchung": {"muster": "A"}}
        self.dateien("2025-02-01.txt", inhalt="Betrag 1.200,50")
        self.assertEqual(self.fuellen(p, [buchung("2025-03-01", "-1200.50", "A")]).befunde, [])
        self.assertEqual(self.fuellen(p, [buchung("2025-03-01", "-600.25", "A"), buchung("2025-09-01", "-600.25", "A")]).befunde, [])
        self.assertEqual(self.fuellen(p, [buchung("2025-03-01", "-1200", "A")]).befunde, ["2025: Beleg 1.200,50 €, gebucht 1.200,00 €"])
        self.assertEqual(self.fuellen(p, [buchung("2025-03-01", "-1300.50", "A"), buchung("2025-04-01", "100", "A")]).befunde, [])

    def test_a_date_in_the_future_is_named(self):
        self.dateien("2099-01-01 Rechnung.txt")
        e = self.fuellen({"zyklus": "jährlich", "von": "2025-01", "belege": ["*.txt"]})
        self.assertEqual(e.befunde, ["Datum liegt in der Zukunft: 2099-01-01 Rechnung.txt (01.01.2099)"])


class Angaben(unittest.TestCase):
    def test_mistakes_are_named(self):
        gut = {"bezeichnung": "X", "zyklus": "jährlich", "von": "2025-01", "belege": ["*.pdf"]}
        rm.eintrag(gut)
        for falsch, text in (({"belge": 1}, "unbekannte Angabe belge"), ({"von": None}, "von fehlt"), ({"belege": None}, "belege oder buchung fehlt"),
                             ({"zyklus": 5}, "Teiler von 12"), ({"zyklus": None}, "zyklus fehlt"), ({"monat": 13}, "monat 13"),
                             ({"zyklus": "monatlich", "monat": 2}, "monat 2"), ({"buchung": {"konto": "Giro"}}, "muster, zweck oder vertrag"),
                             ({"ausnahmen": [{"zeitraum": 2025}]}, "grund fehlt"), ({"belege": [{"muster": "*", "datum": "("}]}, "Muster"),
                             ({"ausnahmen": [{"grund": "x"}]}, "genau eines"), ({"von": "2025-13"}, "Monat 13"), ({"bis": "2024-12"}, "bis liegt vor von"),
                             ({"von": "2025-05", "bis": "2025-08", "monat": 1}, "nichts fällig"), ({"frist": "bald"}, "keine ganze Zahl"),
                             ({"ausnahmen": [{"von": "2025-05", "bis": "2025-01", "grund": "x"}]}, "bis liegt vor von"),
                             ({"buchung": "Stadtwerke"}, "kein Block"), ({"ausnahmen": {"grund": "x"}}, "muss eine Liste sein")):
            with self.subTest(text), self.assertRaisesRegex(ValueError, text):
                rm.eintrag({**gut, **falsch})


class Deckung(unittest.TestCase):
    def test_a_gap_where_the_balances_do_not_meet(self):
        def auszug(datei, von, bis, alt, neu):
            return {"datei": datei, "von": von, "bis": bis, "alter_saldo": D(alt), "neuer_saldo": D(neu)}

        class Jahr:
            def __init__(self, jahr, *a):
                self.jahr = jahr
                self.konten = [{"bezeichnung": "Giro", "auszuege": list(a)}]
        jahre = [Jahr(2025, auszug("1", "2025-11-03", "2025-11-28", "10", "20"), auszug("2", "2025-12-01", "2025-12-30", "20", "30")),
                 Jahr(2026, auszug("4", "2026-02-02", "2026-02-27", "35", "40"), {"datei": "5", "von": "", "bis": ""})]
        self.assertEqual(rm.deckung(jahre), {"Giro": [(date(2025, 11, 3), date(2025, 12, 30)), (date(2026, 2, 2), date(2026, 2, 27))]})
        # balances of 0 say nothing: the dates decide
        self.assertEqual(rm.deckung([Jahr(2026, auszug("1", "2026-01-02", "2026-01-30", "5", "0"), auszug("2", "2026-06-01", "2026-06-30", "0", "5"))]),
                         {"Giro": [(date(2026, 1, 2), date(2026, 1, 30)), (date(2026, 6, 1), date(2026, 6, 30))]})
        # a statement that lies within another one changes nothing
        self.assertEqual(rm.deckung([Jahr(2026, auszug("1", "2026-01-02", "2026-03-30", "5", "9"), auszug("2", "2026-02-02", "2026-02-27", "6", "7"),
                                          auszug("3", "2026-05-04", "2026-05-29", "9", "1"))]), {"Giro": [(date(2026, 1, 2), date(2026, 5, 29))]})
        # the first statement of the first year also covers December, but the bookings of that month are not read
        self.assertEqual(rm.deckung([Jahr(2026, auszug("3", "2025-12-30", "2026-01-30", "30", "35"))]),
                         {"Giro": [(date(2026, 1, 1), date(2026, 1, 30))]})


class Ordner(Fall):
    """The whole way: a folder with a return, its statement and the file of regular receipts."""

    def setUp(self):
        super().setUp()
        k = self.ordner / "PyTaxDEConfig"
        k.mkdir()
        (k / "Erklärung 2025.yaml").write_text("""
jahr: 2025
belege_ordner: ".."
haushalt:
  vertraege:
    - {bezeichnung: Strom, betrag: -60, kategorie: strom, erkennen: Stadtwerke}
    - {bezeichnung: Verein, betrag: -5, kategorie: freizeit, erkennen: Verein}
  konten:
    - bezeichnung: Giro
      belege: ["giro.csv"]
      csv: {datum: Tag, betrag: Betrag, text: Text, saldo: Saldo, trennzeichen: ";"}
""", encoding="utf-8")
        (self.ordner / "giro.csv").write_text("Tag;Text;Betrag;Saldo\n05.01.2025;Stadtwerke;-60,00;40,00\n06.02.2025;Verein;-5,00;35,00\n"
                                              "27.02.2025;Stadtwerke;-60,00;-25,00\n", encoding="utf-8")
        self.dateien("Strom/2025-01-02.txt")
        self.datei = k / rm.DATEI

    def schreiben(self, text):
        self.datei.write_text(text, encoding="utf-8")

    GUT = """
belege_ordner: ".."
regelmaessige_belege:
  - {bezeichnung: Strom, zyklus: monatlich, von: 2025-01, bis: 2025-02, belege: ["Strom/*.txt"], buchung: {vertrag: Strom}}
"""

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pytaxde.main([str(self.ordner), *argv])
        return code, out.getvalue()

    def test_without_the_file_nothing_changes(self):
        self.assertIsNone(rm.auswerten(self.ordner))
        self.assertNotIn("regelmaessig", gesamt.bauen(self.ordner))
        self.assertEqual(self.run_main("--regelmaessig")[0], 0)

    def test_command_line(self):
        self.schreiben(self.GUT)
        code, text = self.run_main("--regelmaessig", "--details")
        self.assertEqual(code, 1)
        self.assertIn("1 Eintrag, 1 fehlen, 0 Befunde", text)
        self.assertIn("  FEHLT  Strom, 02/2025: Beleg zu 60,00 € vom 27.02.2025, erwartet als Strom/*.txt", text)
        self.assertIn("Strom: 1 von 2 Belege, 2 von 2 Buchungen", text)
        self.assertIn("Verträge ohne Eintrag: Verein", text)
        self.assertEqual(self.run_main("--regelmaessig", "--jahr", "2025")[0], 1)
        self.dateien("Strom/2025-02-03.txt")
        self.assertEqual(self.run_main("--regelmaessig")[0], 0)

    def test_a_year_without_a_return(self):
        self.schreiben(self.GUT.replace("bis: 2025-02", "bis: 2026-01"))
        self.assertIn("FEHLT  Strom, 01/2026", self.run_main("--regelmaessig", "--jahr", "2026")[1])
        self.assertNotIn("/2026", self.run_main("--regelmaessig", "--jahr", "2025")[1])

    def test_two_returns_that_read_one_statement(self):
        k = self.ordner / "PyTaxDEConfig"
        (k / "Erklärung 2025 b.yaml").write_text((k / "Erklärung 2025.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        self.schreiben(self.GUT)
        self.assertEqual([len(z.buchungen) for z in rm.auswerten(self.ordner)[0][0].zeitraeume[:2]], [1, 1])

    def test_unknown_account_or_contract_of_the_bookings(self):
        self.schreiben(self.GUT.replace("{vertrag: Strom}", "{vertrag: Storm, konto: Gior}"))
        text = self.run_main("--regelmaessig")[1]
        self.assertIn("BEFUND  Strom: buchung: vertrag: in keiner Erklärung: Storm", text)
        self.assertIn("BEFUND  Strom: buchung: konto: in keiner Erklärung: Gior", text)

    def test_an_entry_names_contracts_its_bookings_do_not(self):
        self.schreiben(self.GUT.replace("zyklus: monatlich", "vertraege: [Verein], zyklus: monatlich"))
        self.assertNotIn("Verträge ohne Eintrag", self.run_main("--regelmaessig", "--details")[1])
        self.schreiben(self.GUT.replace("zyklus: monatlich", "vertraege: [Vereim], zyklus: monatlich"))
        self.assertIn("BEFUND  Strom: vertraege: in keiner Erklärung: Vereim", self.run_main("--regelmaessig")[1])

    def test_the_file_is_no_return_and_enters_no_comparison(self):
        self.schreiben(self.GUT)
        self.run_main("--json")
        d = gesamt.lesen_datei(self.ordner)
        self.assertEqual(list(d["erklaerungen"]), ["PyTaxDEConfig/Erklärung 2025.yaml"])
        self.dateien("Strom/2025-02-03.txt")                               # a receipt arrives: no difference in the self-test
        self.assertEqual(gesamt.vergleichen(self.ordner), {"PyTaxDEConfig/Erklärung 2025.yaml": []})

    def test_the_viewer_gets_the_receipts_of_a_booking(self):
        from taxde.anzeige import daten_mit_links
        self.schreiben(self.GUT)
        d, dateien = daten_mit_links(self.ordner)
        b = d["erklaerungen"]["PyTaxDEConfig/Erklärung 2025.yaml"]["anzeige"]["haushalt"]["buchungen"]
        self.assertEqual([x.get("belege") for x in b], [["Strom/2025-01-02.txt"], None, None])
        self.assertIn("Strom/2025-01-02.txt", d["links"])
        self.assertEqual([z["text"] for z in d["regelmaessig"]["eintraege"][0]["zeitraeume"]], ["01/2025", "02/2025"])

    def test_two_equal_bookings_of_a_day_have_a_receipt_each(self):
        p = self.ordner / "giro.csv"
        p.write_text("Tag;Text;Betrag;Saldo\n05.01.2025;Stadtwerke;-60,00;40,00\n05.01.2025;Stadtwerke;-60,00;-20,00\n", encoding="utf-8")
        self.dateien("Strom/2025-01-03.txt")
        self.schreiben(self.GUT.replace("zyklus: monatlich, ", ""))
        b = gesamt.bauen(self.ordner)["erklaerungen"]["PyTaxDEConfig/Erklärung 2025.yaml"]["anzeige"]["haushalt"]["buchungen"]
        self.assertEqual(sorted(x["belege"] for x in b), [["Strom/2025-01-02.txt"], ["Strom/2025-01-03.txt"]])

    def test_a_mistake_in_the_file_hides_no_return(self):
        self.schreiben(self.GUT.replace("zyklus: monatlich", "zyklus: wöchentlich"))
        d = gesamt.bauen(self.ordner)
        self.assertIn("wöchentlich", d["regelmaessig"]["fehler"])
        self.assertIn("geprueft", d["erklaerungen"]["PyTaxDEConfig/Erklärung 2025.yaml"])
        code, text = self.run_main("--regelmaessig")
        self.assertEqual(code, 2)
        self.assertIn("wöchentlich", text)

    def test_every_other_mistake_also_stops_only_this_step(self):
        self.run_main("--json")
        for falsch in ("a: [", "nur Text", "regelmaessige_belege: {a: 1}", "regelmaessige_belege: [Strom]"):
            with self.subTest(falsch):
                self.schreiben(falsch)
                self.assertEqual(self.run_main("--regelmaessig")[0], 2)
                code, text = self.run_main("--alles")
                self.assertEqual(code, 0)
                self.assertIn("FEHLER", text)
                self.assertTrue(text.rstrip().endswith("Alles in Ordnung."))

    def test_everything_at_once_only_counts_them(self):
        self.schreiben(self.GUT)
        self.run_main("--json")
        code, text = self.run_main("--alles")
        self.assertEqual(code, 0)
        self.assertIn("1 Eintrag, 1 fehlen, 0 Befunde (einzeln: --regelmaessig)", text)
        self.assertNotIn("FEHLT", text)
        self.assertTrue(text.rstrip().endswith("Alles in Ordnung."))

    def test_a_mistake_in_the_todos_is_named_and_the_rest_goes_on(self):
        p = self.ordner / "PyTaxDEConfig" / "Erklärung 2025.yaml"
        p.write_text(p.read_text(encoding="utf-8") + "todos: [{falsch: 1}]\n", encoding="utf-8")
        code, text = self.run_main("--alles")
        self.assertEqual(code, 1)
        self.assertIn("Nicht in Ordnung: Selbsttest", text)


if __name__ == "__main__":
    unittest.main()
