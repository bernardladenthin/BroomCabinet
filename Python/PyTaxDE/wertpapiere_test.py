#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Securities (taxde/wertpapiere.py): python wertpapiere_test.py

Fictitious contract notes as text, worked out by hand: two purchases and a sale over two years, first in first
out, the bank's gain against the FIFO gain, the notes against the account bookings, the holdings against a depot
statement.
"""
import tempfile
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from taxde import kontoauszug
from taxde.haushalt import haushalt
from taxde.kontoauszug import Buchung
from taxde.regeln import regeln

R = None      # the rules of 2026, see setUpModule


def setUpModule():
    """Not at import: the rules are a YAML file, and `--help` must work without PyYAML."""
    global R
    R = regeln(2026)


CFG = {
    "belege": ["*.pdf"],
    "arten": {"Abrechnung Kauf": "kauf", "Abrechnung Verkauf": "verkauf", "Ertrag": "ertrag"},
    "felder": {
        "art": r"^(?P<wert>Abrechnung Kauf|Abrechnung Verkauf|Ertrag)",
        "isin": r"ISIN (?P<wert>[A-Z]{2}[A-Z0-9]{10})",
        "bezeichnung": r"Papier (?P<wert>.+)",
        "datum": [r"Tag (?P<wert>\d\d\.\d\d\.\d{4})"],
        "stueck": r"Stück (?P<wert>[\d.,]+)",
        "kurswert": r"Kurswert EUR (?P<wert>[\d.,]+)",
        "gebuehren": [r"Provision EUR (?P<wert>[\d.,]+)", r"Börse EUR (?P<wert>[\d.,]+)"],
        "endbetrag": r"Endbetrag zu Ihren (?P<vz>Lasten|Gunsten) EUR (?P<wert>[\d.,]+)",
        "gewinn": r"Gewinn (?P<wert>-?[\d.,]+) EUR",
        "kapest": r"Steuer EUR (?P<wert>[\d.,]+)",
    },
    "lasten": "Lasten",
    "buchung": "^Wertpapier",
    "depotauszuege": {"belege": ["depot_*.txt"], "stand": r"per (?P<wert>\d\d\.\d\d\.\d{4})",
                      "position": r"(?P<stueck>[\d.,]+) Stück .*\n(?P<isin>[A-Z]{2}[A-Z0-9]{10})", "gesamt": r"Gesamt (?P<wert>[\d.,]+) EUR"},
}
TEXTE = {
    "k1.pdf": "Abrechnung Kauf\nISIN XX0000000001\nPapier Muster AG\nStück 10\nTag 10.11.2025\nKurswert EUR 100,00\n"
              "Provision EUR 1,00\nEndbetrag zu Ihren Lasten EUR 101,00\n",
    "k2.pdf": "Abrechnung Kauf\nISIN XX0000000001\nPapier Muster AG\nStück 10\nTag 05.02.2026\nKurswert EUR 120,00\n"
              "Provision EUR 1,00\nBörse EUR 0,50\nEndbetrag zu Ihren Lasten EUR 121,50\n",
    # 15 sold: 10 of the first lot (101.00) and 5 of the second (60.75); 225.00 - 1.00 - 161.75 = 62.25
    "v1.pdf": "Abrechnung Verkauf\nISIN XX0000000001\nPapier Muster AG\nStück 15\nTag 20.03.2026\nKurswert EUR 225,00\n"
              "Provision EUR 1,00\nSteuer EUR 15,56\nEndbetrag zu Ihren Gunsten EUR 208,44\nGewinn 62,25 EUR\n",
    "e1.pdf": "Ertrag\nISIN XX0000000001\nStück 5\nTag 15.05.2026\nEndbetrag zu Ihren Gunsten EUR 3,00\n",
    "depot_1.txt": "Depot per 31.03.2026\n5 Stück Muster AG\nXX0000000001\nGesamt 80,00 EUR\n",
}


def lauf(texte, buchungen=(), cfg=CFG):
    alt = kontoauszug.pdf_text
    kontoauszug.pdf_text = lambda p: texte[p.name]
    try:
        with tempfile.TemporaryDirectory() as t:
            for n in texte:
                Path(t, n).write_bytes(b"")
            h = haushalt({"jahr": 2026, "haushalt": {"stand": "2026-12", "wertpapiere": cfg}}, R, t)
            if buchungen:                      # the account bookings, then the notes once more against them
                h2 = haushalt({"jahr": 2026, "haushalt": {"stand": "2026-12"}}, R, t)
                h2.buchungen, h2.konten = list(buchungen), [{"bezeichnung": "Giro"}]
                from taxde.wertpapiere import wertpapiere
                wertpapiere(cfg, t, 2026, h2)
                return h2
            return h
    finally:
        kontoauszug.pdf_text = alt


class Wertpapiere(unittest.TestCase):
    def test_fifo_across_the_years_and_the_sums_of_the_year(self):
        h = lauf(TEXTE)
        w = h.wertpapiere
        self.assertEqual([g["art"] for g in w["geschaefte"]], ["kauf", "verkauf", "ertrag"])      # 2025's purchase not shown
        verkauf = w["geschaefte"][1]
        self.assertEqual((verkauf["gewinn"], verkauf["gewinn_fifo"]), (D("62.25"), D("62.25")))
        self.assertEqual(w["bestand"], [{"isin": "XX0000000001", "bezeichnung": "Muster AG", "stueck": D("5"), "einstand": D("60.75")}])
        s = w["summen"]
        self.assertEqual((s["kaeufe"], s["verkaeufe"], s["gebuehren"], s["kapest"], s["ertraege"]),
                         (D("120.00"), D("225.00"), D("2.50"), D("15.56"), D("3.00")))
        self.assertFalse([b for b in h.befunde if b.startswith("Wertpapiere")])              # depot statement matches too
        self.assertEqual([v["betrag"] for v in h.vermoegen if v["typ"] == "depot"], [D("80.00")])

    def test_a_missing_purchase_note_shows(self):
        texte = {k: v for k, v in TEXTE.items() if k != "k1.pdf"}
        bef = " | ".join(lauf(texte).befunde)
        self.assertIn("5,00 Stück mehr verkauft als nach den Abrechnungen gehalten", bef)
        self.assertIn("Depotauszug 31.03.2026: XX0000000001 5,00 Stück, nach den Abrechnungen 0,00", bef)

    def test_a_gain_that_does_not_match_fifo_shows(self):
        texte = dict(TEXTE, **{"v1.pdf": TEXTE["v1.pdf"].replace("Gewinn 62,25", "Gewinn 70,00")})
        self.assertIn("Gewinn laut Abrechnung 70,00 €, nach FIFO aus den Kaufabrechnungen 62,25 €", " | ".join(lauf(texte).befunde))

    def test_notes_against_the_account_bookings(self):
        buchungen = [Buchung("Giro", date(2026, 2, 7), D("-121.50"), "Wertpapierkauf"),
                     Buchung("Giro", date(2026, 3, 22), D("208.44"), "Wertpapiergutschrift"),
                     Buchung("Giro", date(2026, 6, 2), D("-50.00"), "Wertpapierkauf")]
        h = lauf(TEXTE, buchungen)
        bef = " | ".join(h.befunde)
        self.assertIn("e1.pdf (3,00 € am 15.05.2026) ohne Buchung auf einem Konto", bef)
        self.assertIn("Buchung 02.06.2026 Wertpapierkauf (-50,00 €) ohne Abrechnung", bef)
        self.assertEqual([g["buchung"] for g in h.wertpapiere["geschaefte"]], ["2026-02-07 Giro", "2026-03-22 Giro", ""])


AKTIE = dict(CFG, aktie=r"Aktie", steuerbuchungen={"kapest": "^Kapitalertragsteuer"},
             steuerbescheinigung={"belege": ["bescheinigung.txt"], "jahr": r"Jahr (?P<wert>\d{4})",
                                  "felder": {"kapitalertraege": r"Erträge EUR (?P<wert>-?[\d.,]+)",
                                             "aktiengewinne": r"Aktiengewinne EUR (?P<wert>-?[\d.,]+)",
                                             "kapest": r"Steuer EUR (?P<wert>[\d.,]+)"}},
             felder=dict(CFG["felder"], ertrag=r"Ertrag (?P<wert>-?[\d.,]+) EUR", stueckzinsen=r"Stückzinsen EUR (?P<wert>[\d.,]+)"))
# 2025: a share bought and sold at a loss of 101.00 -- the loss pot for shares carries it into 2026.
# 2026: the share bought again and sold with a gain of 151.00 (101.00 of it offset), a dividend of 10.00, a bond
# bought with 2.00 of accrued interest: income 50.00 + 10.00 - 2.00 = 58.00; tax 15.00 on the notes, 1.15 refunded.
TOPF = {
    "k1.pdf": "Abrechnung Kauf\nISIN XX0000000002\nPapier Muster Aktie\nStück 10\nTag 10.03.2025\nKurswert EUR 200,00\n"
              "Provision EUR 1,00\nEndbetrag zu Ihren Lasten EUR 201,00\n",
    "v1.pdf": "Abrechnung Verkauf\nISIN XX0000000002\nPapier Muster Aktie\nStück 10\nTag 10.06.2025\nKurswert EUR 101,00\n"
              "Provision EUR 1,00\nEndbetrag zu Ihren Gunsten EUR 100,00\nGewinn -101,00 EUR\n",
    "k2.pdf": "Abrechnung Kauf\nISIN XX0000000002\nPapier Muster Aktie\nStück 10\nTag 10.02.2026\nKurswert EUR 100,00\n"
              "Endbetrag zu Ihren Lasten EUR 100,00\n",
    "v2.pdf": "Abrechnung Verkauf\nISIN XX0000000002\nPapier Muster Aktie\nStück 10\nTag 10.04.2026\nKurswert EUR 251,00\n"
              "Steuer EUR 12,50\nEndbetrag zu Ihren Gunsten EUR 238,50\nGewinn 151,00 EUR\nErtrag 151,00 EUR\n",
    "e1.pdf": "Ertrag\nISIN XX0000000003\nStück 5\nTag 15.05.2026\nSteuer EUR 2,50\nEndbetrag zu Ihren Gunsten EUR 7,50\nErtrag 10,00 EUR\n",
    "k3.pdf": "Abrechnung Kauf\nISIN XX0000000004\nPapier Muster Anleihe\nStück 100\nTag 01.07.2026\nKurswert EUR 100,00\n"
              "Stückzinsen EUR 2,00\nEndbetrag zu Ihren Lasten EUR 102,00\n",
    "bescheinigung.txt": "Jahr 2026\nErträge EUR 58,00\nAktiengewinne EUR 50,00\nSteuer EUR 13,85\n",
}


class Steuerbescheinigung(unittest.TestCase):
    def setUp(self):
        self.buchungen = [Buchung("Giro", date(2026, 12, 30), D("1.15"), "Kapitalertragsteuer")]

    def test_the_loss_pot_for_shares_and_the_refund_on_the_account(self):
        from taxde.wertpapiere import kapitalertraege, lesen
        h = lauf(TOPF, self.buchungen, AKTIE)
        self.assertEqual([(z["feld"], z["berechnet"], z["differenz"]) for z in h.wertpapiere["steuerbescheinigung"]],
                         [("kapitalertraege", D("58.00"), D("0.00")), ("aktiengewinne", D("50.00"), D("0.00")),
                          ("kapest", D("13.85"), D("0.00"))])
        self.assertFalse([b for b in h.befunde if "Steuerbescheinigung" in b])
        alle = [g for n, t in TOPF.items() if n.endswith(".pdf") for g in [lesen(t, AKTIE, n, None)]]
        alle.sort(key=lambda g: g.datum)
        self.assertEqual(kapitalertraege(alle, 2025)["verlustvortrag_aktien"], D("101.00"))      # nothing to offset in 2025

    def test_a_difference_shows(self):
        texte = dict(TOPF, **{"bescheinigung.txt": TOPF["bescheinigung.txt"].replace("58,00", "60,00")})
        bef = " | ".join(lauf(texte, self.buchungen, AKTIE).befunde)
        self.assertIn("Steuerbescheinigung 2026 kapitalertraege: bescheinigt 60,00 €, aus den Abrechnungen 58,00 €", bef)

    def test_no_certificate_for_the_year_shows(self):
        texte = dict(TOPF, **{"bescheinigung.txt": TOPF["bescheinigung.txt"].replace("Jahr 2026", "Jahr 2025")})
        self.assertIn("keine Steuerbescheinigung für 2026", " | ".join(lauf(texte, self.buchungen, AKTIE).befunde))


if __name__ == "__main__":
    unittest.main()
