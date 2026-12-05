#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""`todos:` (taxde/todos.py): read and checked, sorted, overdue on the day, shown but never compared.
python todos_test.py"""
import contextlib
import io
import unittest
from datetime import date
from pathlib import Path

import pytaxde
from taxde import gesamt
from taxde.ergebnis import als_dict
from taxde.grenzen import TODO_BALD_TAGE
from taxde.rechner import Rechner
from taxde.todos import Todo, lesen, sortiert, zeile

BEISPIEL = Path(__file__).resolve().parent / "example" / "beispiel-2026-laufendes-jahr.yaml"


class Lesen(unittest.TestCase):
    def test_fields_and_dates_in_both_notations(self):
        t = lesen([{"text": "Antrag stellen", "frist": date(2027, 1, 15), "bereich": "steuer", "belege": "a.pdf"},
                   {"text": "Brief beantworten", "frist": "20.11.2026", "erledigt": "2026-12-05", "notiz": "erledigt per Mail"},
                   "Ordner aufräumen"])
        self.assertEqual([x.text for x in t], ["Antrag stellen", "Brief beantworten", "Ordner aufräumen"])
        self.assertEqual(t[0].frist, date(2027, 1, 15))
        self.assertEqual(t[0].belege, ["a.pdf"])
        self.assertEqual((t[1].frist, t[1].erledigt), (date(2026, 11, 20), date(2026, 12, 5)))
        self.assertFalse(t[1].offen)
        self.assertEqual((t[2].frist, t[2].bereich, t[2].offen), (None, "", True))
        self.assertEqual(lesen(None), [])

    def test_mistakes_are_errors(self):
        for falsch, teil in (([{"text": "x", "fritst": "2026-12-01"}], "unbekannt fritst"),
                             ([{"frist": "2026-12-01"}], "text fehlt"),
                             ([{"text": "x", "frist": "bald"}], "kein Datum"),
                             ({"text": "x"}, "Liste"),
                             ([42], "text: erwartet")):
            with self.subTest(teil), self.assertRaises(ValueError) as f:
                lesen(falsch)
            self.assertIn(teil, str(f.exception))


class Stand(unittest.TestCase):
    HEUTE = date(2031, 12, 10)

    def setUp(self):
        self.t = lesen([{"text": "ohne Frist"},
                        {"text": "später", "frist": date(2032, 3, 1)},
                        {"text": "überfällig", "frist": date(2031, 11, 3)},
                        {"text": "erledigt früh", "erledigt": date(2031, 11, 1)},
                        {"text": "bald", "frist": date(2031, 12, 10 + TODO_BALD_TAGE - 1)},
                        {"text": "erledigt spät", "frist": date(2031, 11, 3), "erledigt": date(2031, 12, 9)}])

    def test_open_by_deadline_then_done_latest_first(self):
        self.assertEqual([x.text for x in sortiert(self.t)],
                         ["überfällig", "bald", "später", "ohne Frist", "erledigt spät", "erledigt früh"])

    def test_overdue_and_due_soon_on_the_day(self):
        h = self.HEUTE
        self.assertEqual([x.text for x in self.t if x.ueberfaellig(h)], ["überfällig"])   # done is never overdue
        self.assertEqual([x.text for x in self.t if x.bald(h)], ["bald"])
        self.assertTrue(Todo("x", date(2031, 12, 10)).bald(h))                          # due today: soon, not overdue
        self.assertFalse(Todo("x", date(2031, 12, 10)).ueberfaellig(h))

    def test_command_line_text(self):
        h = self.HEUTE
        texte = [zeile(x, h) for x in sortiert(self.t)]
        self.assertTrue(texte[0].startswith("[ÜBERFÄLLIG seit 03.11.2031]"))
        self.assertIn("(bald)", texte[1])
        self.assertTrue(texte[3].startswith("[ohne Frist]"))
        self.assertTrue(texte[4].startswith("[erledigt 09.12.2031]"))


class ImErgebnis(unittest.TestCase):
    def test_shown_never_compared(self):
        """Adding or ticking off a todo changes nothing the self-test compares."""
        basis = {"jahr": 2026, "hinweise": ["eine Notiz"]}
        ohne = als_dict(Rechner(basis).rechnen())
        e = Rechner({**basis, "todos": [{"text": "etwas tun", "frist": "2026-12-31"}]}).rechnen()
        self.assertEqual([x.text for x in e.todos], ["etwas tun"])
        self.assertEqual(als_dict(e), ohne)

    def test_example_in_the_viewer_data(self):
        d = gesamt.bauen(BEISPIEL.parent)
        a = d["erklaerungen"][BEISPIEL.name]["anzeige"]
        self.assertEqual([x["text"] for x in a["todos"]][:1], ["Lohnsteuerbescheinigung eintragen"])
        self.assertTrue(all(x["frist"] is None or len(x["frist"]) == 10 for x in a["todos"]))
        u = d["uebergreifend"]
        self.assertEqual(u["todo_bald_tage"], TODO_BALD_TAGE)
        arten = {x["art"] for x in u["todos"]}
        self.assertEqual(arten, {"todo", "posten"})                    # the open items are todos as well
        offen = [x for x in u["todos"] if not x["erledigt"]]
        self.assertEqual(u["todos"][:len(offen)], offen)               # open first
        self.assertTrue(any(x["art"] == "posten" and "Schreibtisch" in x["text"] for x in u["todos"]))

    def test_command_line_lists_open_todos(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            pytaxde.main([str(BEISPIEL)])
        text = out.getvalue()
        self.assertIn("## Todos: 2 offen", text)
        self.assertIn("Lohnsteuerbescheinigung eintragen", text)
        self.assertNotIn("Kontoauszug Oktober ablegen", text)             # done: only with --details


if __name__ == "__main__":
    unittest.main()
