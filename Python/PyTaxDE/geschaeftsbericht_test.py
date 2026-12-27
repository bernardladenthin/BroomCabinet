#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The annual report made from the two exports and a template (taxde/geschaeftsbericht.py): python geschaeftsbericht_test.py

The same fictitious years as in export_test.py. Without Jinja2 the tests that fill a template are skipped."""
import contextlib
import importlib.util
import io
import json
import re
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

import pytaxde
from export_test import daten
from taxde import export, export_beancount, export_xbrl, geschaeftsbericht as g, inline_xbrl as ix
from taxde.anzeige import server
from taxde.buchfuehrung import AKTIVA, LIQUIDE, buecher, haben_und_soll, uebersicht

JINJA = unittest.skipUnless(importlib.util.find_spec("jinja2"), "Jinja2 nicht installiert")


def mit_kredit():
    d = daten()
    for e in d["erklaerungen"].values():
        for k in e["anzeige"]["haushalt"].get("kredite") or []:
            k.update(rate=D(110), zinssatz=D("0.12"), ende_rechnung="2024-12")
    d["erklaerungen"]["2024.yaml"]["anzeige"]["haushalt"]["anwartschaften"] = [
        {"bezeichnung": "Rente", "stand": "2024-06-30", "erreicht": D("10.50"), "hochgerechnet": None, "ab": "2050-01"}]
    return d


class AusDemExport(unittest.TestCase):
    """What the report reads is what was written."""

    def setUp(self):
        self.b = buecher(mit_kredit())
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.ordner = export.schreiben(export.dateien(self.b), Path(t.name))

    def test_the_books_come_back(self):
        z = g.aus_export(self.ordner)
        self.assertEqual(uebersicht(z), uebersicht(self.b))
        self.assertEqual([(s.datum, s.zeilen, s.offen) for s in z.saetze],
                         [(s.datum, s.zeilen, s.offen) for s in sorted(self.b.saetze, key=lambda s: s.datum)])
        self.assertEqual(sorted((a.datum, a.art, a.name, sorted(a.werte.items())) for a in z.angaben),
                         sorted((a.datum, a.art, a.name, sorted(a.werte.items())) for a in self.b.angaben))
        self.assertEqual(export_beancount.beancount(z).split("balance")[0], export_beancount.beancount(self.b).split("balance")[0])

    def test_two_files_that_differ_are_refused(self):
        datei = self.ordner / f"{export_xbrl.NAME}.xbrl"
        text = datei.read_text(encoding="utf-8")
        datei.write_text(re.sub(r'(<hh:Einnahmen contextRef="duration_2023"[^>]*>)[^<]*', r"\g<1>1.00", text), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Einnahmen 2023"):
            g.aus_export(self.ordner)

    @unittest.skipUnless(export.werkzeug("bean-query"), "bean-query nicht installiert")
    def test_beancount_reads_the_same(self):
        p = subprocess.run([export.werkzeug("bean-query"), "-f", "csv", str(self.ordner / export_beancount.DATEI),
                            "SELECT account, sum(number) AS s GROUP BY account"], capture_output=True, encoding="utf-8")
        seins = {k.strip(): D(v.strip()) for k, v in (z.rsplit(",", 1) for z in p.stdout.splitlines()[1:] if z.strip())}
        meins = {}
        for s in g.aus_export(self.ordner).saetze:
            for k, v in s.zeilen:
                meins[":".join(k)] = meins.get(":".join(k), D(0)) + v
        self.assertTrue(meins)
        self.assertEqual(seins, meins)


class Zahlen(unittest.TestCase):
    def setUp(self):
        self.b = buecher(mit_kredit())

    def test_every_table_adds_up_to_the_books(self):
        for u in uebersicht(self.b):
            j = u["jahr"]
            x, e = g.bilanz(self.b, j), g.ergebnis(self.b, j)
            self.assertEqual(x["summe"], x["reinvermoegen"] + sum(x["schulden"].values()))
            self.assertEqual(sum(v for _, v in x["eigenkapital"]), x["reinvermoegen"])
            self.assertEqual(sum(e["einnahmen"].values()), u["einnahmen"])
            self.assertEqual(sum(v for z in e["ausgaben"].values() for v in z.values()), u["ausgaben"])
            self.assertEqual(sum(e["wert"].values()), u["wertaenderung"])
            self.assertEqual(sum(v for v, _ in g.monate(self.b, j)), u["einnahmen"])
            self.assertEqual(sum(v for _, v in g.monate(self.b, j)), u["ausgaben"])
        fluss = g.kapitalfluss(self.b, 2024)
        self.assertEqual((fluss["Zinsen"], fluss[g.TILGUNG], fluss[g.SPAREN]), (D(-10), D(-100), D(-450)))

    def test_below_zero_is_a_debt_in_both_exports(self):
        giro = next(k for k in self.b.namen if k[:2] == LIQUIDE)
        neu = {k: (*LIQUIDE, k) for k in ("Dezember", "Zweites")}
        self.b.namen |= {neu["Dezember"]: f"{self.b.namen[giro]} (Dezember, vorläufig)", neu["Zweites"]: "Zweites"}
        stand = {giro: D(50), neu["Dezember"]: D(-80), neu["Zweites"]: D(-7), (AKTIVA, "Bausparen", "Vertrag"): D(-3), (AKTIVA, "Depot", "D"): D(9)}
        self.b.stand = lambda bis: stand
        haben, soll = haben_und_soll(self.b, None)
        self.assertEqual((haben, soll), ({("Depot", "D"): D(9)}, {("Konto", self.b.namen[giro]): D(30), ("Konto", "Zweites"): D(7), ("Bausparen", "Vertrag"): D(3)}))
        x = g.bilanz(self.b, 2024)
        self.assertEqual((x["summe"], sum(x["schulden"].values())), (D(9), D(40)))
        self.assertIn("Vertrag (im Minus)", x["schulden"])
        w = ix.Werte(self.b).betraege
        self.assertEqual((w["SummeAktiva", 2024], w["Schulden", 2024], w["Schulden_Konto", 2024]), (D(9), D(40), D(37)))

    def test_single_figures(self):
        z = g.Bericht(self.b, 2024, heute=date(2025, 3, 1))
        self.assertEqual((z.einnahmen("Gehalt"), z.einnahmen("gehalt", 2023)), (D(0), D(2000)))
        self.assertEqual((z.ausgaben("Essen", z.vorjahr), z.gruppe("Zinsen"), z.schulden("Kredit")), (D(300), D(10), D(900)))
        self.assertEqual((z.vermoegen("Fahrzeuge"), z.vermoegen("Auto", 2023)), (D(4000), D(5000)))
        self.assertFalse(z.vorlaeufig)
        self.assertTrue(g.Bericht(self.b, 2024, heute=date(2024, 12, 31)).vorlaeufig)
        with self.assertRaisesRegex(g.Vorlagenfehler, "Essne.*Essen"):
            z.ausgaben("Essne")
        with self.assertRaisesRegex(ValueError, "2020"):
            g.Bericht(self.b, 2020)

    def test_what_came_and_went(self):
        je = {j: {p.name: p for p in g.Bericht(self.b, j).posten()} for j in (2023, 2024, 2025)}
        self.assertFalse(any(p.neu or p.weg for p in je[2023].values()))                 # nothing is new in the first year
        self.assertEqual((je[2024]["Auto"].betrag, je[2024]["Auto"].vorjahr, je[2024]["Auto"].neu), (D(4000), D(5000), False))
        for j in (2024, 2025):
            for n, p in je[j].items():
                self.assertEqual((p.neu, p.weg), (not p.vorjahr, not p.betrag), n)
        self.assertTrue(any(p.neu or p.weg for j in (2024, 2025) for p in je[j].values()))
        z = g.Bericht(self.b, 2024)
        self.assertEqual([p.name for p in z.posten("fahrzeuge")], ["Auto"])
        self.assertEqual((z.wertaenderung("Fahrzeuge"), z.wertaenderung()), (D(-1000), next(u for u in uebersicht(self.b) if u["jahr"] == 2024)["wertaenderung"]))
        self.assertEqual((z.vermoegen("Immobilien"), z.wertaenderung("Immobilien"), z.posten("Immobilien")), (D(0), D(0), []))
        with self.assertRaises(g.Vorlagenfehler):
            z.posten("Fahrzeug")

    def test_the_axis_holds_every_column(self):
        for werte in ([D(287383), D(18552)], [D(-50), D(120)], [D(0)], [D(-7)]):
            f = g._Feld(werte)
            self.assertTrue(f.unten <= min(werte) and f.oben >= max(werte), werte)


@JINJA
class Inline(unittest.TestCase):
    """The figures of the page as items of the XBRL report (taxde/inline_xbrl.py)."""
    def setUp(self):
        self.b = buecher(mit_kredit())

    def seite(self, vorlage, jahr=2024):
        return g.fuellen(vorlage, g.Bericht(self.b, jahr, heute=date(2026, 3, 1)))

    def soll(self, *jahre):
        return {k: v for k, v in ix.Werte(self.b).betraege.items() if k[1] in jahre}

    def test_the_page_is_as_complete_as_the_xbrl_report(self):
        v = g.VORLAGE_MITGELIEFERT.read_text(encoding="utf-8")
        for j in (2023, 2024, 2025):
            da = ix.lesen(self.seite(v, j))                       # and where the year before began, the end of the one before that
            self.assertEqual(da, self.soll(j, j - 1) | {k: w for k, w in self.soll(j - 2).items() if k == ("Reinvermoegen", j - 2)})
        self.assertEqual(ix.lesen(self.seite("<h2>Nichts</h2>")), self.soll(2024, 2023))     # all of it hidden

    def test_only_an_item_is_called_one(self):
        t = self.seite("<h2>A</h2>{{ ausgaben()|euro }} {{ (ausgaben() + 1)|euro }} {{ ausgaben()|ganz }}").split("</ix:header>")[1]
        self.assertEqual(re.findall(r'name="(\S+)" contextRef="(\S+)" unitRef="EUR" decimals="(\d)"', t),
                         [("hh:Ausgaben", "duration_2024", "2"), ("hh:Ausgaben", "duration_2024", "0")])

    def test_a_loss_keeps_its_sign(self):
        t = self.seite("<h2>A</h2>{{ wertaenderung()|euro(true) }}").split("</ix:header>")[1]
        self.assertRegex(t, r'−<ix:nonFraction [^>]*sign="-">[\d.,]+</ix:nonFraction> €')
        self.assertEqual(ix.lesen(self.seite("<h2>A</h2>"))["Wertaenderung", 2024], g.Bericht(self.b, 2024).wertaenderung())

    def test_two_values_for_one_item_are_refused(self):
        t = self.seite("<h2>A</h2>{{ ausgaben()|euro }}{{ ausgaben()|ganz }}")
        ix.lesen(t)
        with self.assertRaisesRegex(ValueError, "Ausgaben 2024"):
            ix.lesen(re.sub(r'(name="hh:Ausgaben" contextRef="duration_2024" unitRef="EUR" decimals="0"[^>]*>)', r"\g<1>9", t))

    def test_html_becomes_xhtml(self):
        for html, soll in (("<p>a<p>b<br>c", "<p>a</p><p>b<br/>c</p>"), ("<ul><li>a<li>b</ul>", "<ul><li>a</li><li>b</li></ul>"),
                           ("<section id=k>&nbsp;&amp;</section>", '<div id="k" class="section">\xa0&amp;</div>'),
                           ('<b data-tip="1 &lt; 2"></b></i><!-- x -->', '<b title="1 &lt; 2"></b>'), ('<tr class=""><td class=n>1<td>2', '<tr><td class="n">1</td><td>2</td></tr>')):
            self.assertEqual(ix.xhtml(html), soll)

    @unittest.skipUnless(export.werkzeug("arelleCmdLine"), "Arelle nicht installiert")
    def test_arelle_reads_the_page(self):
        v = g.VORLAGE_MITGELIEFERT.read_text(encoding="utf-8")
        texte = export.dateien(self.b)
        with tempfile.TemporaryDirectory() as t:
            gut, falsch = Path(t, "gut.html"), Path(t, "falsch.html")
            gut.write_text(self.seite(v), encoding="utf-8")
            falsch.write_text(re.sub(r'(name="hh:SummeAktiva" contextRef="instant_2024"[^>]*>)', r"\g<1>9", self.seite(v)), encoding="utf-8")
            self.assertEqual(export.berichte_pruefen([gut], texte), [])
            self.assertIn("falsch.html", " ".join(export.berichte_pruefen([gut, falsch], texte)))


@JINJA
class Vorlage(unittest.TestCase):
    def setUp(self):
        self.b = buecher(mit_kredit())

    def text(self, vorlage, jahr=2024, heute=date(2025, 3, 1), pruefungen=()):
        return g.fuellen(vorlage, g.Bericht(self.b, jahr, pruefungen, heute))

    def test_conditions_and_figures(self):
        v = '<h2>A</h2>{% if ausgaben("Essen") > 200 %}viel: {{ ausgaben("Essen")|euro }}{% else %}wenig{% endif %}'
        self.assertIn("viel: 300,00 €", re.sub(r"</?ix:nonFraction[^>]*>", "", self.text(v, 2023)))
        self.assertIn("wenig", self.text(v, 2024))

    def test_the_contents_are_made_from_the_headings(self):
        t = self.text("vorn<h2>Eins &amp; zwei</h2>x<h2>Drei</h2>y")
        self.assertIn('<li><a href="#k1">Eins &amp; zwei</a></li><li><a href="#k2">Drei</a></li></ol></div>vorn</div>', t)

    def test_a_mistake_is_named_with_its_line(self):
        for v, was in (('\n\n{{ ausgaben("Essne") }}', "Zeile 3.*Essen"), ("\n{% if jahr %}", "Zeile 2"), ("{{ gibtsnicht }}", "gibtsnicht")):
            with self.assertRaisesRegex(g.Vorlagenfehler, was):
                self.text(v)

    def test_a_name_cannot_break_the_page(self):
        self.b.namen = {k: "<b>&" if v == "Kredit" else v for k, v in self.b.namen.items()}
        t = self.text("<h2>B</h2>{{ bilanz() }}")
        self.assertIn("&lt;b&gt;&amp;", t)
        self.assertNotIn("<b>&<", t)

    def test_the_template_that_comes_along_fits_every_year(self):
        v = g.VORLAGE_MITGELIEFERT.read_text(encoding="utf-8")
        for j in (2023, 2024, 2025):
            t = self.text(v, j, pruefungen=[("bean-check", "Buchungen", [])])
            self.assertIn(f"<h1>Geschäftsbericht<br/>{j}</h1>", t)
            self.assertIn("gehen alle Summen auf", t)
            self.assertNotRegex(t, r'(?<!xlink:)(?:src|href)="(?!#|data:)')              # nothing from outside
        self.assertIn("Rente in Aussicht", self.text(v, 2024))
        self.assertIn("nicht bestätigen", self.text(v, pruefungen=[("bean-check", "Buchungen", ["falsch"])]))
        self.assertIn("nicht bestätigen", self.text(v, pruefungen=[("Arelle", "XBRL", None)]))

    def test_the_first_year_stands_alone(self):
        alles = "<h2>A</h2>{{ kennzahlen() }}{{ bilanz() }}{{ ergebnis() }}{{ kapitalfluss() }}{{ erstes_jahr }}"
        erstes, zweites = self.text(alles, 2023), self.text(alles, 2024)
        self.assertNotRegex(erstes, "2022|Vorjahr|Unterschied")
        self.assertIn("True</div>", erstes)
        for was in ("2023 in €", "Vorjahr", "Unterschied", "False</div>"):
            self.assertIn(was, zweites)

    def test_from_the_command_line(self):
        with tempfile.TemporaryDirectory() as t:
            ordner = Path(t)
            quelle = Path(__file__).with_name("example")
            for d in quelle.iterdir():
                if d.suffix in (".yaml", ".csv"):
                    (ordner / d.name).write_bytes(d.read_bytes())
            jahr = re.search(r"\d{4}", next(d.name for d in quelle.glob("*.yaml") if "haushalt:" in d.read_text(encoding="utf-8")))[0]
            (ordner / g.VORLAGE).write_text("{% set name = 'Muster' %}<h2>Nur {{ jahr }}</h2>", encoding="utf-8")
            aus = io.StringIO()
            with contextlib.redirect_stdout(aus):
                ende = pytaxde.main([t, "--bericht", jahr])
            self.assertEqual(ende, 0, aus.getvalue())
            (datei,) = ordner.rglob(f"Geschäftsbericht {jahr}.html")
            self.assertIn(f"<h2>Nur {jahr}</h2>", datei.read_text(encoding="utf-8"))


@JINJA
class ImLauf(unittest.TestCase):
    """The reports come out of every full run, once the folder has its own template."""
    HAUSHALT = "jahr: {}\nhaushalt:\n  vermoegen:\n    - {{bezeichnung: Auto, typ: fahrzeug, stand: {}-06-30, betrag: 5000}}\n"

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.ordner = Path(t.name)
        for j in (2023, 2024, 2025):
            (self.ordner / f"{j}.yaml").write_text(self.HAUSHALT.format(j, j), encoding="utf-8")

    def lauf(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(export, "werkzeug", return_value=None):
            return pytaxde.main([str(self.ordner), *argv]), out.getvalue()

    def vorlage(self, text):
        (self.ordner / g.VORLAGE).write_text(text, encoding="utf-8")

    def test_every_full_run_writes_them(self):
        self.lauf("--json")
        self.assertEqual((self.lauf("--alles")[0], g.vorhandene(self.ordner)), (0, {}))      # no template of its own
        self.vorlage("{# {% set ab_jahr = 2020 %} #}{% set ab_jahr = 2024 %}<h2>{{ jahr }}</h2>")
        code, text = self.lauf("--alles")
        self.assertEqual((code, list(g.vorhandene(self.ordner))), (0, [2024, 2025]), text)
        datei = g.vorhandene(self.ordner)[2025]
        vorher = datei.stat().st_mtime_ns
        self.lauf("--alles")
        self.assertEqual(datei.stat().st_mtime_ns, vorher)                   # the same report is not written again

    def test_checked_only_writes_nothing(self):
        def stand():
            return {p.relative_to(self.ordner).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns) for p in self.ordner.rglob("*") if p.is_file()}
        self.vorlage("{% set ab_jahr = 2024 %}<h2>{{ jahr }}</h2>")
        for vorher in ("nichts", "alles da, aber alt"):
            if vorher != "nichts":
                self.lauf("--json")
                self.lauf("--bericht")
                for p in (*g.vorhandene(self.ordner).values(), self.ordner / export.ORDNER / "Haushalt.beancount"):
                    p.write_text("alt", encoding="utf-8")
            alt = stand()
            for was in (["--export"], ["--bericht"], ["--bericht", "2025"], ["--alles"]):
                with self.subTest(vorher, was=was):
                    code, text = self.lauf(*was, "--nur-pruefen")
                    self.assertEqual(stand(), alt)
                    self.assertIn("Geschäftsbericht 2025.html: nur geprüft", text)
                    self.assertIn("PyTaxDE: Kontostände und Reinvermögen in Ordnung", text)
                    if was != ["--alles"]:                                   # that one asks for a Steuererklärungen.json too
                        self.assertEqual(code, 0, text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):                                # one return instead of the folder
            self.assertEqual(pytaxde.main([str(self.ordner / "2025.yaml"), "--export", "--nur-pruefen"]), 0)
        self.assertEqual(stand(), alt)

    def test_checked_only_still_finds_the_mistake(self):
        self.vorlage("\n{{ ausgaben('gibtsnicht') }}")
        code, text = self.lauf("--export", "--nur-pruefen")
        self.assertEqual(code, 1)
        self.assertIn("FEHLER: Geschäftsbericht nicht möglich: Geschäftsbericht Vorlage.html, Zeile 2", text)

    def test_checked_only_needs_something_to_check(self):
        for argv in ([], ["--json"], ["--alles", "--json"], ["--export", "--json"], ["--z3"], ["--pruefen"]):
            with self.subTest(argv), contextlib.redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit) as e:
                    self.lauf(*argv, "--nur-pruefen")
                self.assertEqual(e.exception.code, 2)
                self.assertIn("--nur-pruefen gilt für", err.getvalue())
        self.assertFalse((self.ordner / "Steuererklärungen.json").exists())

    def test_a_broken_template_is_not_in_order(self):
        self.lauf("--json")
        self.vorlage("\n{{ ausgaben('gibtsnicht') }}")
        code, text = self.lauf("--alles")
        self.assertEqual(code, 1)
        self.assertIn("Geschäftsbericht Vorlage.html, Zeile 2", text)
        self.assertIn("Nicht in Ordnung: Buchführung", text)

    def test_a_year_that_has_not_begun_waits(self):
        v = "{% set ab_jahr = 2024 %}"
        self.assertEqual(g.jahre_der_vorlage(v, (2023, 2024, 2025, 2026), date(2025, 12, 31)), [2024, 2025])
        self.assertEqual(g.jahre_der_vorlage(v, (2023, 2024, 2025, 2026), date(2026, 1, 1)), [2024, 2025, 2026])
        self.assertEqual(g.jahre_der_vorlage("", (2023, 2024), date(2026, 1, 1)), [2023, 2024])

    def test_the_viewer_links_them(self):
        self.vorlage("{% set ab_jahr = 2025 %}<h2>{{ jahr }}</h2>")
        self.lauf("--bericht")
        s = server(self.ordner)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            basis = f"http://127.0.0.1:{s.server_address[1]}/"
            with urllib.request.urlopen(basis + "daten.json") as r:
                self.assertEqual(json.loads(r.read())["berichte"], {"2025": "bericht/2025"})
            with urllib.request.urlopen(basis + "bericht/2025") as r:
                self.assertIn(b"<h2>2025</h2>", r.read())
            for pfad in ("bericht/2024", "bericht/..%2F2025.yaml"):
                with self.assertRaises(urllib.error.HTTPError):
                    urllib.request.urlopen(basis + pfad)
        finally:
            s.shutdown()
            s.server_close()


if __name__ == "__main__":
    unittest.main()
