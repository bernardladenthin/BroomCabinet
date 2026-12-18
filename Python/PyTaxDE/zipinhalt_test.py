#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Receipts inside a zip archive (taxde/zipinhalt.py): python zipinhalt_test.py

Shops, amounts and files are fictitious.
"""
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from pathlib import Path

from belegzuordnung_test import GIRO, JAHR
from taxde import belege_pruefen, gesamt, zipinhalt
from taxde import belegzuordnung as bz
from taxde.anzeige import daten_mit_links, server

ARCHIV = "Export 2024/Alle Daten.zip"
INHALT = {"Bestellungen/Verlauf.csv": "Bestellung;Betrag\nA-1;10,00\n", "Bestellungen/Bilder/1.jpg": "bild",
          "Guthaben/Buchungen.csv": "x"}


class Archiv(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.o = Path(t.name)
        (self.o / ARCHIV).parent.mkdir(parents=True)
        with zipfile.ZipFile(self.o / ARCHIV, "w") as z:
            for n, x in INHALT.items():
                z.writestr(n, x)

    def test_a_file_or_a_folder_inside(self):
        a = self.o / ARCHIV
        self.assertEqual(zipinhalt.mitglieder(a / "Bestellungen/Verlauf.csv"), [a / "Bestellungen/Verlauf.csv"])
        self.assertEqual(zipinhalt.mitglieder(a / "Bestellungen"), [a / "Bestellungen/Bilder/1.jpg", a / "Bestellungen/Verlauf.csv"])
        self.assertEqual(zipinhalt.lesen(a / "Guthaben/Buchungen.csv"), b"x")
        self.assertTrue(zipinhalt.gibt_es(self.o / "Export 2024/../Export 2024/Alle Daten.zip/Guthaben"))
        for nicht in (a / "Rechnungen", a / "Bestell", self.o / "Export 2024/Fehlt.zip/x.csv", self.o / "Export 2024"):
            self.assertEqual(zipinhalt.mitglieder(nicht), [], nicht)
        self.assertIsNone(zipinhalt.lesen(a / "Bestellungen"))           # a folder is no file
        self.assertTrue(zipinhalt.gibt_es(self.o / "Export 2024"))      # what is on disk stays as it was

    def test_checked_like_any_receipt(self):
        y = self.o / "2024.yaml"
        y.write_text("jahr: 2024\nsonderausgaben:\n  spenden:\n    - {bezeichnung: S, betrag: 10, belege: "
                     f"[\"{ARCHIV}/Bestellungen/Verlauf.csv\", \"{ARCHIV}/Bestellungen/Fehlt.csv\"]}}\n", encoding="utf-8")
        self.assertEqual([b for _, b in belege_pruefen(y)], [f"{ARCHIV}/Bestellungen/Fehlt.csv"])

    def test_given_to_a_booking_and_served_by_the_viewer(self):
        for n, x in {"2024.yaml": JAHR, "giro.csv": GIRO,
                     bz.DATEI: f"belege_zu_buchungen:\n  - {{datum: 2024-01-05, betrag: -10, beleg: \"{ARCHIV}/Bestellungen\"}}\n"}.items():
            (self.o / n).write_text(x, encoding="utf-8")
        d = gesamt.bauen(self.o)
        b = {x["text"]: x.get("belege") for x in d["erklaerungen"]["2024.yaml"]["anzeige"]["haushalt"]["buchungen"]}
        self.assertEqual(b["Lampenladen"], [f"{ARCHIV}/Bestellungen/Bilder/1.jpg", f"{ARCHIV}/Bestellungen/Verlauf.csv"])
        self.assertEqual(d["belege_zu_buchungen"]["befunde"], [])
        links = daten_mit_links(self.o)[0]["links"]
        s = server(self.o)
        self.addCleanup(s.server_close)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.shutdown)
        url = f"http://127.0.0.1:{s.server_address[1]}/{links[f'{ARCHIV}/Bestellungen/Verlauf.csv']}"
        with urllib.request.urlopen(url) as r:
            self.assertEqual(r.read().decode("utf-8"), INHALT["Bestellungen/Verlauf.csv"])


if __name__ == "__main__":
    unittest.main()
