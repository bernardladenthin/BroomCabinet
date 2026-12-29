#!/usr/bin/env python3

# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

r"""What goes into ELSTER, from one YAML file per German income tax return -- one return or a whole folder.

One return:
    python pytaxde.py "Steuererklärung 2025.yaml"             entries per form and line, simulation, levers
    python pytaxde.py "Steuererklärung 2025.yaml" --details   with the calculation of every item
    python pytaxde.py "Steuererklärung 2025.yaml" --belege    every receipt exists, no file named only in a comment
    python pytaxde.py "Steuererklärung 2025.yaml" --pruefen   self-test: same as its block in Steuererklärungen.json?
    python pytaxde.py "Steuererklärung 2025.md" --verweise    every link and path of the note exists (taxde/verweise.py)
    python pytaxde.py "Steuererklärung 2025.yaml" --json      accept its result into Steuererklärungen.json

A folder (its YAML files and those one level below, each with a `jahr:`):
    python pytaxde.py D:\data\Steuer                          one line per return
    python pytaxde.py D:\data\Steuer --pruefen [--jahr 2025]  self-test of all returns (or of some years)
    python pytaxde.py D:\data\Steuer --belege                 receipts of all returns
    python pytaxde.py D:\data\Steuer --verweise               links and paths of the notes (*.md) beside the returns
    python pytaxde.py D:\data\Steuer --json [--jahr 2025]     write Steuererklärungen.json (or only those years' blocks)
    python pytaxde.py D:\data\Steuer --bericht 2026           the household's annual report (taxde/geschaeftsbericht.py)
    python pytaxde.py D:\data\Steuer --export                 the household's books as Beancount and XBRL, checked by
                                                          bean-check and Arelle if installed (taxde/export.py);
                                                          --json writes them too
    python pytaxde.py D:\data\Steuer --gegenrechnung          the tax worked out again by GETTSIM, if installed
                                                          (taxde/gegenrechnung.py)
    python pytaxde.py D:\data\Steuer --amtlich [a.pdf]        the tax office's own calculation, read from the PDF files ELSTER
                                                          gives, against the return line by line (taxde/amtlich.py)
    python pytaxde.py D:\data\Steuer --z3                     the books and returns as a tax auditor takes data over:
                                                          tables with index.xml (taxde/export_z3.py)
    python pytaxde.py D:\data\Steuer --saft                   the books in the OECD's standard SAF-T 2.0, a file per year
                                                          (taxde/export_saft.py)
    python pytaxde.py D:\data\Steuer --standard fec datev     ... as FEC, hledger, DATEV, AICPA, ISO 21378, JPK_KR_PD, checked by the
                                                          programs and schemas there are (taxde/standards.py); without a name all
    python pytaxde.py D:\data\Steuer --belegquote [25]        how much of the money a receipt stands for, and a sample of
                                                          bookings to look at by hand (taxde/belegquote.py)
    python pytaxde.py D:\data\Steuer --fehlerprobe [1000]     plants errors into a copy in memory and counts which of them
                                                          the checks find (taxde/fehlerprobe.py)
    python pytaxde.py D:\data\Steuer --anzeigen               the viewer in the browser, data fresh from the YAML files
    python pytaxde.py D:\data\Steuer --alles [--jahr 2025] [--json] [--mit-tests] [--anzeigen]
                                                          everything before filing: receipts, notes, self-test, books (first
                                                          accepting into the JSON, then this library's tests with
                                                          the privacy check against the folder, last the viewer);
                                                          exit status 0 only if all of it is in order

Steuererklärungen.json sits in the folder, or in its PyTaxDEConfig/ subfolder if it has one (for a single
YAML: in its folder or the one above). The YAML files
are the truth; the JSON is output, made for the self-test and the viewer (taxde/gesamt.py). --pruefen ends
with exit status 0 (all the same, every figure of a `bescheid:` met), 1 (different, or an error) or
2 (a return not in the file yet).

The output is German, like the forms it fills. Needs PyYAML (requirements.txt); --help does not.
"""
import argparse
import os
import subprocess
import sys
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from taxde.ergebnis import als_json, lesen, text, unterschiede
from taxde.posten import fmt, tag
from taxde.rechner import belege, belege_basis, belege_pruefen, dateinamen_in_kommentaren, laden, rechne


def bescheid_betrag(name: str, x) -> str:
    """An amount of a notice in euros; the Progressionsvorbehalt rate in per cent with its four decimals."""
    return f"{x:.4f} %".replace(".", ",") if "satz" in name else f"{fmt(x)} €"


def wert_text(e):
    return f"{fmt(e.wert)} €" if e.einheit == "€" else f"{int(e.wert)} {e.einheit}"


def mehrzahl(n, wort, mehrere=None):
    return f"{n} {wort if n == 1 else mehrere or wort + 'e'}"


# ------------------------------------------------------------------ the self-test of one block
def bescheid_text(geprueft: dict):
    """('24 von 24', deviations) of the comparison with a notice, or (None, [])."""
    abgleich = geprueft["simulation"]["abgleich"]
    if not abgleich:
        return None, []
    abw = [(n, v["bescheid"], v["simuliert"]) for n, v in abgleich.items() if v["bescheid"] != v["simuliert"]]
    return f"{len(abgleich) - len(abw)} von {len(abgleich)}", abw


def selbsttest_zeigen(name: str, frisch: dict, unterschied, details=True) -> int:
    """One return's self-test in one line (and its details below); returns 0 (fine), 1 (different,
    an error) or 2 (not stored yet)."""
    if "fehler" in frisch:
        print(f"  {name}: FEHLER {frisch['fehler']}")
        return 1
    teile, unten, status = [], [], 0
    treffer, abw = bescheid_text(frisch["geprueft"])
    if treffer:
        teile.append(f"Bescheid {treffer} getroffen")
        unten += [f"{n}: Bescheid {bescheid_betrag(n, fa)}, simuliert {bescheid_betrag(n, sim)}" for n, fa, sim in abw]
        status = 1 if abw else 0
    if unterschied is None:
        teile.append("noch nicht in Steuererklärungen.json (mit --json übernehmen)")
        status = status or 2
    elif not unterschied:
        teile.append("gleich wie in Steuererklärungen.json")
    else:
        teile.append(f"{mehrzahl(len(unterschied), 'Unterschied')} zu Steuererklärungen.json (gewollt? dann --json)")
        unten += [text(x) for x in unterschied]
        status = 1
    print(f"  {name}: " + " · ".join(teile))
    for z in unten if details else []:
        print(f"    {z}")
    return status


def ausgaben_zeigen(e, details=False):
    """`ausgaben:` -- outside the return: the sum per category, with --details every item."""
    summen = {}
    for b in e.ausgaben:
        summen.setdefault(b.kategorie, []).append(b)
    gesamt = sum((b.exakt for b in e.ausgaben if not b.offen), D("0"))
    print(f"\n## Ausgaben außerhalb der Steuer: {fmt(gesamt)} € (zählt nicht mit, nur zur Auswertung)")
    for kat in sorted(summen):
        liste = summen[kat]
        s = sum((b.exakt for b in liste if not b.offen), D("0"))
        print(f"  {kat:<40} {fmt(s):>12} €   ({mehrzahl(len(liste), 'Posten', 'Posten')})")
        if details:
            for b in liste:
                print(f"      - {b.bezeichnung}: " + ("OFFEN" if b.offen else f"{b.rechnung} = {fmt(b.exakt)} €")
                      + (f"  [{b.notiz}]" if b.notiz else ""))


def kategorien_zeigen(e):
    """All money of the year by category (taxde.rechner.nach_kategorie), with --details."""
    from taxde.rechner import nach_kategorie
    zeilen = nach_kategorie(e)
    if not zeilen:
        return
    print("\n## Nach Kategorie (exakte Beträge; steuer = zählt mit)")
    for gruppe, kat, s, n in zeilen:
        print(f"  {gruppe:<16} {kat:<60} {fmt(s):>12} €   ({n})")


def haushalt_zeigen(h, details=False):
    """`haushalt:` -- the plan per month, the year from the statements, wealth, loans, exemption orders."""
    from taxde.haushalt import summen
    s = summen(h)
    print(f"\n# Haushalt (Plan je Monat, Stand {h.stand})")
    for name, k in (("Einnahmen", "einnahmen"), ("Ausgaben", "ausgaben"), ("Vermögensaufbau (Sparen, Tilgung)", "vermoegensaufbau"),
                    ("Saldo feste Zahlungen", "fest"), ("Schätzungen und Rücklagen", "schaetzungen"), ("BILANZ monatlich", "bilanz")):
        print(f"  {name:<40} {fmt(s[k]):>12} €")
    print(f"  ({s['vertraege']} Verträge aktiv, {s['ruhend']} ruhend)")
    je = {}
    for z in h.zeilen:
        if z.aktiv:
            je.setdefault(h.gruppe(z.kategorie), D("0"))
            je[h.gruppe(z.kategorie)] += z.monatlich
    print("\n## Je Gruppe (monatlich)")
    for g, v in sorted(je.items(), key=lambda x: x[1]):
        print(f"  {g:<40} {fmt(v):>12} €")
    if details:
        print("\n## Verträge, Schätzungen, Rücklagen")
        for z in h.zeilen:
            print(f"  {'' if z.aktiv else '(ruhend) '}{z.bezeichnung}: {fmt(z.betrag)} € / {z.zyklus} Mon. = "
                  f"{fmt(z.monatlich)} € monatlich [{z.kategorie}]" + (f", {len(z.ist)} Buchungen" if z.erkennen else ""))
    if "ist" in s:
        i = s["ist"]
        print(f"\n## Kontoauszüge (bis {i['bis']}): {i['buchungen']} Buchungen, {i['anzahl_nicht_zugeordnet']} nicht zugeordnet")
        for k in h.konten:
            auf = sum(1 for a in k["auszuege"] if a.get("geht_auf"))
            print(f"  {k['bezeichnung']}: {len(k['auszuege'])} Auszüge, {auf} gehen über den Saldo auf"
                  + (f"; Saldo {fmt(k['saldo_anfang'])} → {fmt(k['saldo_ende'])} €" if "saldo_anfang" in k else ""))
        for name, k in (("Einnahmen", "einnahmen"), ("Ausgaben (ohne Tilgung)", "ausgaben"),
                        ("Vermögensaufbau (Sparen, Tilgung)", "vermoegensaufbau"), ("Umbuchungen zwischen eigenen Konten", "umbuchungen"),
                        ("nicht zugeordnet", "nicht_zugeordnet"), ("Ersparnis (Einnahmen − Ausgaben)", "ersparnis")):
            print(f"  {name:<40} {fmt(i[k]):>12} €")
        if details:
            for b in h.buchungen:
                if not b.kategorie and not b.umbuchung:
                    print(f"    OFFEN {tag(b.datum)} {b.konto}: {fmt(b.betrag)} € {b.text}")
    v = s["vermoegen"]
    print(f"\n## Vermögen: {fmt(v['aktiva'])} € − Schulden {fmt(-v['schulden'])} € = netto {fmt(v['netto'])} €")
    for k in h.kredite:
        j = k["jahr"]
        print(f"  Kredit {k['bezeichnung']}: Restschuld {fmt(k['restschuld_aktuell'])} € ({k['stand_aktuell']}), "
              f"Zinssatz {fmt(k['zinssatz'] * 100)} % ({k['zinssatz_herkunft']}), getilgt {k['ende_rechnung']}; "
              f"{h.jahr}: Zinsen {fmt(j['zinsen'])} €, Tilgung {fmt(j['tilgung'])} €")
    if h.wertpapiere:
        w = h.wertpapiere["summen"]
        print(f"\n## Wertpapiere {h.jahr}: {w['geschaefte']} Geschäfte")
        for name, k in (("Käufe (Kurswert)", "kaeufe"), ("Verkäufe (Kurswert)", "verkaeufe"), ("Gewinn/Verlust laut Abrechnungen", "gewinn"),
                        ("Erträge (Dividenden, Zinsen, netto)", "ertraege"), ("Kapitalertragsteuer", "kapest"), ("Solidaritätszuschlag", "soli"),
                        ("Gebühren", "gebuehren"), ("Einstand des Bestands am Jahresende", "einstand_jahresende")):
            print(f"  {name:<40} {fmt(w[k]):>12} €")
        sb = h.wertpapiere.get("steuerbescheinigung") or []
        if sb:
            ab = [z for z in sb if not z["stimmt"]]
            print(f"  Steuerbescheinigung: {len(sb) - len(ab)} von {len(sb)} Werten stimmen"
                  + "".join(f"\n    {z['feld']}: bescheinigt {fmt(z['bescheinigt'])} €, berechnet {fmt(z['berechnet'])} €" for z in ab))
        if details:
            for g in h.wertpapiere["geschaefte"]:
                print(f"    {g['datum']} {g['art']:<8} {g['bezeichnung'] or g['isin']}: {fmt(g['endbetrag'] or 0)} €"
                      + (f", Gewinn {fmt(g['gewinn'])} €" if g['gewinn'] is not None else ""))
    if h.freistellung:
        f = h.freistellung_summen
        print(f"  Freistellungsaufträge {fmt(f['summe'])} € von {fmt(f['pauschbetrag'])} € Sparer-Pauschbetrag")


def todos_zeigen(todos, details=False, titel="## Todos") -> int:
    """`todos:` -- the open ones by deadline, overdue ones marked; the done ones only with --details.
    The number of overdue todos (a hint, not an error: a deadline is the owner's, not the return's)."""
    from taxde.todos import sortiert, zeile
    heute = date.today()
    offen = [t for t in sortiert(todos) if t.offen]
    fertig = [t for t in sortiert(todos) if not t.offen]
    ueber = sum(1 for t in offen if t.ueberfaellig(heute))
    print(f"\n{titel}: {len(offen)} offen" + (f", {ueber} überfällig" if ueber else "") + f", {len(fertig)} erledigt")
    for t in offen + (fertig if details else []):
        print(f"  - {zeile(t, heute)}")
    return ueber


def eine_pruefen(yaml, details=True) -> int:
    from taxde import gesamt
    ordner = gesamt.finde_gesamt(yaml)
    k = gesamt.schluessel(yaml, ordner)
    frisch = lesen(als_json(gesamt.block(yaml, ordner)))
    gesp = ((gesamt.lesen_datei(ordner) or {}).get("erklaerungen") or {}).get(k)
    u = None if not gesp or "geprueft" not in gesp or "fehler" in frisch else unterschiede(gesp["geprueft"], frisch["geprueft"])
    return selbsttest_zeigen(Path(yaml).name, frisch, u, details)


# ------------------------------------------------------------------ receipts
def belege_zeigen(yaml, basis=None, name=None) -> int:
    alle = belege(laden(yaml))
    fehlt = belege_pruefen(yaml, basis)
    nur_kommentar = dateinamen_in_kommentaren(yaml)
    print(f"{name + ': ' if name else ''}{len(alle)} Belege, {len(fehlt)} nicht gefunden, "
          f"{len(nur_kommentar)} Dateinamen nur im Kommentar")
    for stelle, b in fehlt:
        print(f"  FEHLT  {stelle}: {b}")
    for zeile, n in nur_kommentar:
        print(f"  NUR KOMMENTAR  Zeile {zeile}: {n} (in eine belege-Liste, dann wird es geprüft)")
    return 1 if fehlt or nur_kommentar else 0


# ------------------------------------------------------------------ regular receipts
def regelmaessig_zeigen(ordner, jahre=(), details=False, kurz=False) -> int:
    """`Regelmäßige Belege.yaml`: what is due and missing, the latest first; with --details also what is still to
    come this year, the exceptions and the contracts without an entry; `kurz`: only the count. 1 if something is
    missing, 2 if the file is wrong."""
    from taxde import regelmaessig as rm
    try:
        ergebnis = rm.auswerten(ordner)
    except Exception as fehler:                             # whatever is wrong is named, and --alles goes on
        print(f"{rm.DATEI}: FEHLER {fehler if isinstance(fehler, ValueError) else f'{type(fehler).__name__}: {fehler}'}")
        return 2
    if ergebnis is None:
        print(f"keine {rm.DATEI} in {rm.datei(ordner).parent}")
        return 0
    (liste, ohne), heute = ergebnis, date.today()
    fehlt = rm.fehlende(liste, heute, jahre)
    befunde = [(e, b) for e in liste for b in e.befunde]
    print(f"{rm.DATEI}: {mehrzahl(len(liste), 'Eintrag', 'Einträge')}, {len(fehlt)} fehlen, "
          f"{mehrzahl(len(befunde), 'Befund', 'Befunde')}" + (" (einzeln: --regelmaessig)" if kurz and (fehlt or befunde) else ""))
    if kurz:
        return 1 if fehlt else 0
    for x in sorted(fehlt, key=lambda x: x[1].faellig, reverse=True):
        print(f"  FEHLT  {rm.fehlt_text(*x)}")
    for e, b in befunde:
        print(f"  BEFUND  {e.bezeichnung}: {b}")
    if details:
        for e in liste:
            zustaende = [(z, rm.zustand(e, z, heute)) for z in e.zeitraeume if not jahre or z.jahr in jahre]
            teile = []
            for nr, was in enumerate(("Belege", "Buchungen")):
                gefragt = [s[nr] for _, s in zustaende if s[nr] not in ("", "offen")]
                if gefragt:
                    teile.append(f"{gefragt.count('da')} von {len(gefragt)} {was}")
            kommt = [z for z, s in zustaende if "offen" in s]
            ausnahmen = sum(1 for _, s in zustaende if "ausgenommen" in s)
            print(f"  {e.bezeichnung}: {', '.join(teile) or 'noch nichts fällig'}"
                  + (f", {mehrzahl(ausnahmen, 'Ausnahme', 'Ausnahmen')}" if ausnahmen else "")
                  + (f"; kommt noch: {', '.join(rm.zeitraum_text(e, z) for z in kommt)}" if kommt else ""))
        if ohne:
            print(f"  Verträge ohne Eintrag: {'; '.join(ohne)}")
    return 1 if fehlt else 0


def zuordnung_zeigen(ordner, daten=None) -> int:
    """`Belege zu Buchungen.yaml`: every entry fits one booking and its receipts are there. 1 if not."""
    from taxde import belegzuordnung as bz, gesamt
    if not bz.datei(ordner).exists():
        return 0
    x = (daten or gesamt.bauen(ordner))["belege_zu_buchungen"]
    print(f"{bz.DATEI}: {mehrzahl(x['anzahl'], 'Buchung', 'Buchungen')} mit Beleg, {mehrzahl(len(x['befunde']), 'Befund', 'Befunde')}")
    for b in x["befunde"]:
        print(f"  FEHLT  {b}")
    return int(bool(x["befunde"]))


# ------------------------------------------------------------------ links and paths in the notes
def verweise_zeigen(md, name=None) -> int:
    from taxde.verweise import verweise, verweise_pruefen
    md = Path(md)
    alle = verweise(md.read_text(encoding="utf-8"))
    fehlt = verweise_pruefen(md)
    print(f"{name or md.name}: {mehrzahl(len(alle), 'Verweis', 'Verweise')}, {len(fehlt)} nicht gefunden")
    for nr, art, ziel in fehlt:
        print(f"  FEHLT  Zeile {nr} ({'Link' if art == 'link' else 'Pfad'}): {ziel}")
    return 1 if fehlt else 0


def notizen(ordner, yamls) -> list:
    """The Markdown notes beside the returns: every *.md in a folder that holds a return."""
    return sorted({md for y in yamls for md in Path(y).parent.glob("*.md")})


# ------------------------------------------------------------------ writing the file
def json_schreiben(ordner, nur=None) -> int:
    from taxde import gesamt
    alt = gesamt.lesen_datei(ordner)
    frisch = gesamt.bauen(ordner)
    vorher = gesamt.vergleichen(ordner, nur, frisch)
    d = frisch if nur is None or alt is None else gesamt.bauen(ordner, nur, alt)
    ziel = gesamt.schreiben(d, ordner)
    print(f"{ziel}: {'neu angelegt' if alt is None else 'geschrieben'}")
    export_schreiben(frisch, ordner)                     # always every year as it is now, also with --jahr
    for k, u in vorher.items():
        if isinstance(u, str):
            print(f"  {k}: {u}")
        elif u is None:
            print(f"  {k}: neu aufgenommen")
        elif u:
            print(f"  {k}: {mehrzahl(len(u), 'Unterschied')} übernommen")
            for x in u:
                print(f"    {text(x)}")
        else:
            print(f"  {k}: unverändert")
    return 0


# ------------------------------------------------------------------ the books as Beancount and XBRL
def _buecher(daten) -> tuple:
    """(export.erstellen's result or None, why there is none, whether that is an error). The books are an addition:
    whatever goes wrong in them must not stop the JSON or the checks after them."""
    from taxde import export
    from taxde.buchfuehrung import NichtMoeglich
    kaputt = [k for k, b in daten["erklaerungen"].items() if "fehler" in b]
    if kaputt:                                           # books without a year would look complete
        return None, f"nicht lesbar: {', '.join(kaputt)}", True
    try:
        e = export.erstellen(daten)
    except NichtMoeglich as grund:
        return None, str(grund), False
    except Exception as grund:                           # noqa: BLE001
        return None, f"{type(grund).__name__}: {grund}", True
    return e, "" if e else "kein Haushalt mit Buchungen oder Vermögen", False


def export_schreiben(daten, ordner) -> None:
    """The household's books beside the JSON; none are written (and old ones stay) if they cannot be made."""
    from taxde import export, gesamt
    e, grund, _ = _buecher(daten)
    if e:
        ziel = export.schreiben(e[0], gesamt.datei(ordner).parent / export.ORDNER)
        print(f"{ziel}: {', '.join(e[0])}")
    elif any((b.get("anzeige") or {}).get("haushalt") for b in daten["erklaerungen"].values()):
        print(f"Buchführung nicht exportiert: {grund}")


def berichte_schreiben(ordner, export_ordner, texte, pruefungen, jahre=(), ablage=None) -> int:
    """The annual reports beside Steuererklärungen.json, from the two export files, and Arelle's word on them; without `jahre`
    those the template asks for. `ablage`: made in that folder instead, to be checked only."""
    from taxde import export, gesamt, geschaeftsbericht
    try:
        dateien = geschaeftsbericht.schreiben(export_ordner, gesamt.datei(ordner).parent, jahre, pruefungen, ablage=ablage)
    except ValueError as grund:
        print(f"  FEHLER: Geschäftsbericht nicht {'geschrieben' if ablage is None else 'möglich'}: {grund}")
        return 1
    for datei in dateien:
        print(f"  {datei}" if ablage is None else f"  {datei.name}: nur geprüft, nicht geschrieben")
    befunde = export.berichte_pruefen(dateien, texte) if dateien else None
    if befunde is not None:
        print(f"  Arelle: {'Die Zahlen in den Berichten (Inline XBRL) gehen auf' if not befunde else 'FEHLER'}")
        for z in befunde[:20]:
            print(f"    {z[:300]}")
    return int(bool(befunde))


def export_zeigen(ordner, schreiben=True, details=True, berichte=None, nur_pruefen=False) -> int:
    """Builds the books, has them checked and shows per year what explains the change in wealth. Then the annual reports:
    of the years in `berichte`, without it (None) those of the folder's own template, if it has one. 1 if something fails.
    With `nur_pruefen` all of it is made and checked in a temporary folder, and nothing is written into this one."""
    import tempfile
    from taxde import export, gesamt, geschaeftsbericht
    daten = gesamt.bauen(ordner)
    e, grund, ist_fehler = _buecher(daten)
    if e is None:
        print(f"  {'FEHLER: ' if ist_fehler else 'nicht möglich: '}{grund}")
        return 1 if ist_fehler else 0
    texte, jahre, fehler = e
    if schreiben and not nur_pruefen:
        print(f"{export.schreiben(texte, gesamt.datei(ordner).parent / export.ORDNER)}: {', '.join(texte)}")
    with tempfile.TemporaryDirectory() as t:
        ziel = export.schreiben(texte, Path(t))
        pruefungen = [("PyTaxDE", "Kontostände und Reinvermögen", fehler), *export.pruefen(ziel)]
        code = _export_ergebnis(jahre, pruefungen, details)
        auffaellige_zeigen(daten, details, [laden(y) for y in gesamt.finde_yamls(ordner)])
        if berichte is not None or geschaeftsbericht.eigene_vorlage(gesamt.datei(ordner).parent):
            print("\n  Geschäftsberichte:")
            code = berichte_schreiben(ordner, ziel, texte, pruefungen, berichte or (), Path(t) if nur_pruefen else None) or code
    return code


def z3_zeigen(ordner, jahre=()) -> int:
    """Writes the books and the returns the way a tax auditor takes data over, reads them back and checks them."""
    import shutil
    from taxde import export, export_z3 as z3, gesamt
    from taxde.buchfuehrung import NichtMoeglich, buecher
    daten = gesamt.bauen(ordner)
    try:
        b = buecher(daten)
    except NichtMoeglich as grund:
        print(f"  nicht möglich: {grund}")
        return 1
    texte = z3.texte(daten, b, jahre) if b else {}
    if not texte:
        print("  kein Haushalt mit Buchungen" + (f" für {', '.join(map(str, jahre))}" if jahre else ""))
        return 0
    daneben = gesamt.datei(ordner).parent
    ziel = export.schreiben(texte, daneben / export.ORDNER / z3.ORDNER)
    t = z3.lesen(ziel)
    print(f"{ziel}: index.xml, {', '.join(f'{n}.csv ({len(z)} Zeilen)' for n, z in t.items())}")
    if (daneben / z3.DTD).is_file():
        shutil.copyfile(daneben / z3.DTD, ziel / z3.DTD)
    else:
        print(f"  Es fehlt noch {z3.DTD} (Beschreibungsstandard der Finanzverwaltung): einmal nach {daneben} legen, dann kommt sie mit.")
    befunde = z3.pruefen(t)
    print("  zurückgelesen, Buchungssätze, Konten und Salden: " + ("in Ordnung" if not befunde else mehrzahl(len(befunde), "Fehler")))
    for x in befunde[:20]:
        print(f"    {x}")
    return int(bool(befunde))


def saft_zeigen(ordner, jahre=()) -> int:
    """Writes the books as SAF-T of the OECD, one file per year, reads them back and checks them."""
    from taxde import export, export_saft as saft, gesamt
    from taxde.buchfuehrung import NichtMoeglich, buecher
    daten = gesamt.bauen(ordner)
    try:
        b = buecher(daten)
    except NichtMoeglich as grund:
        print(f"  nicht möglich: {grund}")
        return 1
    texte = saft.texte(daten, b, jahre) if b else {}
    if not texte:
        print("  kein Haushalt mit Buchungen" + (f" für {', '.join(map(str, jahre))}" if jahre else ""))
        return 0
    daneben = gesamt.datei(ordner).parent
    ziel = export.schreiben(texte, daneben / export.ORDNER / saft.ORDNER)
    gelesen = {int(n[:4]): saft.lesen(ziel / n) for n in texte}
    anzahl = ", ".join(f"{n} ({len(d.get('saetze', ()))} Buchungssätze)" for n, d in zip(texte, gelesen.values()))
    print(f"{ziel}: {anzahl}")
    befunde = saft.pruefen(gelesen, b)
    print("  zurückgelesen, Aufbau, Buchungssätze, Salden, Jahresanschluss und Reinvermögen: "
          + ("in Ordnung" if not befunde else mehrzahl(len(befunde), "Fehler")))
    schema = next((daneben / n for n in saft.SCHEMATA if (daneben / n).is_file()), None)
    if schema is None:
        print(f"  Schema nicht geprüft: {' oder '.join(saft.SCHEMATA)} einmal nach {daneben} legen.")
    elif (gegen := saft.gegen_schema(schema, [ziel / n for n in texte])) is None:
        print(f"  Schema nicht geprüft: kein Python mit lxml gefunden (im PATH oder im Ordner in {export.VARIABLE})")
    else:
        print(f"  gegen {schema.name}: " + ("in Ordnung" if not gegen else mehrzahl(len(gegen), "Fehler")))
        befunde += gegen
    for x in befunde[:20]:
        print(f"    {x[:300]}")
    return int(bool(befunde))


def standards_zeigen(ordner, namen=(), jahre=()) -> int:
    """Writes the books in the formats of other standards, reads them back and has them checked by others' programs."""
    from taxde import export, gesamt
    from taxde.buchfuehrung import NichtMoeglich, buecher
    from taxde.standards import STANDARDS, erstellen
    daten = gesamt.bauen(ordner)
    try:
        b = buecher(daten)
    except NichtMoeglich as grund:
        print(f"  nicht möglich: {grund}")
        return 1
    code = 0
    for name in dict.fromkeys(namen or STANDARDS):
        fertig = erstellen(name, daten, b, gesamt.datei(ordner).parent, jahre) if b else None
        if fertig is None:
            print("  kein Haushalt mit Buchungen" + (f" für {', '.join(map(str, jahre))}" if jahre else ""))
            return 0
        ziel, dateien, pruefungen = fertig
        print(f"{ziel}: {mehrzahl(len(dateien), 'Datei', 'Dateien')}")
        for wer, was, befunde in pruefungen:
            if befunde is None:
                print(f"  {was}: nicht geprüft, {wer} fehlt (siehe taxde/standards.py, {export.VARIABLE})")
                continue
            print(f"  {was} ({wer}): " + ("in Ordnung" if not befunde else mehrzahl(len(befunde), "Fehler")))
            for x in befunde[:20]:
                print(f"    {x[:300]}")
            code = code or int(bool(befunde))
    return code


def auffaellige_zeigen(daten, details, erklaerungen) -> None:
    """Bookings probably in the wrong category: sorted differently from the payee's others, or than other years' rules would,
    or by a word inside another word. Without `details` only the newest year's, a hint only."""
    from taxde.auffaellig import Regelwerk, auffaellige, mitten_im_wort, widersprueche
    regelwerk = Regelwerk(erklaerungen)
    _auffaellige_zeigen(auffaellige(daten), "anders einsortiert als die übrigen desselben Empfängers", "sonst", details)
    _auffaellige_zeigen(widersprueche(daten, regelwerk), "anders einsortiert als nach den Regeln der anderen Jahre", "dort", details)
    if mitten := mitten_im_wort(daten, regelwerk):
        print(f"\n  Hinweis: {mehrzahl(len(mitten), 'Buchung', 'Buchungen')} durch ein kurzes Wort einsortiert, das nur in einem anderen steckt "
              r"(in der Regel \bWort\b schreiben)")
        for _, b, teil, wort in mitten:
            print(f"    {b['datum'][8:]}.{b['datum'][5:7]}.{b['datum'][:4]} {fmt(b['betrag'])} € {b['text'][:50]}: "
                  f"{b['kategorie'] or 'Umbuchung'} durch „{teil}“ in „{wort}“")


def _auffaellige_zeigen(liste, was, wo, details) -> None:
    from taxde.auffaellig import kategorie
    if not liste:
        return
    letztes = max(a.buchung["datum"][:4] for a in liste)
    zeigen = liste if details else [a for a in liste if a.buchung["datum"][:4] == letztes]
    print(f"\n  Hinweis: {mehrzahl(len(liste), 'Buchung', 'Buchungen')} {was}"
          + ("" if len(zeigen) == len(liste) else f", davon {letztes}: {len(zeigen)} (alle: --export)"))
    for a in zeigen:
        b = a.buchung
        print(f"    {b['datum'][8:]}.{b['datum'][5:7]}.{b['datum'][:4]} {fmt(b['betrag'])} € {b['text'][:50]}: {kategorie(b)}, "
              f"{wo} {a.ueblich} ({a.anzahl} von {a.von})")


def _export_ergebnis(jahre, pruefungen, details) -> int:
    from taxde import export
    code = 0
    for name, was, zeilen in pruefungen:
        if zeilen is None:
            print(f"  {name}: nicht installiert, {was} nicht geprüft (pip install {'beancount' if 'bean' in name else 'arelle-release'}, "
                  f"Ordner in {export.VARIABLE})")
        elif zeilen:
            code = 1
            print(f"  {name}: {was}: {mehrzahl(len(zeilen), 'Meldung', 'Meldungen')}")
            print("\n".join(f"    {z}" for z in zeilen[:20]))
        else:
            print(f"  {name}: {was} in Ordnung")
    print(f"\n  {'Jahr':<6}{'Reinvermögen':>14}{'Veränderung':>14} = {'Ersparnis':>12} + {'Wertänderung':>13} + {'offen':>12}")
    for u in jahre:
        print(f"  {u['jahr']:<6}{fmt(u['reinvermoegen']):>14}{fmt(u['veraenderung']):>14}   "
              f"{fmt(u['einnahmen'] - u['ausgaben']):>12}   {fmt(u['wertaenderung']):>13}   {fmt(u['offen']):>12}")
        if details and u["offen_teile"]:
            print(f"        offen: {', '.join(f'{k} {fmt(v)}' for k, v in u['offen_teile'].items())}")
    return code


# ------------------------------------------------------------------ the tax by another program
def gegenrechnung_zeigen(ordner, yamls, details=True, jahre=()) -> int:
    """The returns and the rules of all years (or `jahre`) against GETTSIM; 1 if something differs, 0 also without GETTSIM."""
    from taxde import gegenrechnung as g, gesamt
    programm = g.python()
    if programm is None:
        print(f"  {g.ANLEITUNG}")
        return 0
    erklaerungen = []
    for y in yamls:
        try:
            erklaerungen.append((gesamt.schluessel(y, ordner), laden(y), rechne(y)))
        except Exception as grund:                       # noqa: BLE001 -- the self-test names it as the return's error
            print(f"  {gesamt.schluessel(y, ordner)}: nicht gegengerechnet, {grund}")
    try:
        r = g.gegenrechnen(erklaerungen, programm, jahre)
    except (g.Fehlgeschlagen, OSError, ValueError, subprocess.TimeoutExpired) as grund:
        print(f"  FEHLER: GETTSIM hat nicht geantwortet: {grund}")
        return 1
    gleich = [j for j, ab in r["jahre"].items() if ab == []]
    print(f"  GETTSIM {r['version']}: Regeln, Tarif und Solidaritätszuschlag an {r['punkte']} Beträgen verglichen, "
          f"gleich für {', '.join(map(str, gleich)) or 'kein Jahr'}")
    code = 0
    for j, ab in r["jahre"].items():
        if ab is None:
            print(f"  {j}: kennt GETTSIM {r['version']} noch nicht")
        for x in ab or ():
            code = 1
            print(f"  ABWEICHUNG  {j}: {x}")
    for name, zeilen, ab, grund in r["faelle"]:
        if grund:
            print(f"  {name}: nicht gegengerechnet ({grund})")
            continue
        steuer = zeilen[-1]
        print(f"  {name}: " + (f"Steuer {fmt(steuer[1])} €, GETTSIM {fmt(steuer[2])} €" if not ab else "ABWEICHUNG  " + "; ".join(ab)))
        code = code or (1 if ab else 0)
        if details:
            for titel, a, b in zeilen:
                print(f"    {titel:<24}{fmt(a):>14} € {fmt(b):>14} €{fmt(b - a):>10} €")
    return code


# ------------------------------------------------------------------ receipts
def amtlich_zeigen(yamls, dateien=(), details=True) -> int:
    """The tax office's own calculations (PDF files from ELSTER) against the returns; 1 if a line differs.

    Without `dateien` those named under `bescheid: belege:`. A calculation from before the notice may differ where the
    notice of the same year does not: rules change in between."""
    from taxde import amtlich
    from taxde.kontoauszug import pdf_text
    code, je_jahr = 0, {}

    def lies(p):
        try:
            return amtlich.lesen(pdf_text(p))
        except Exception as grund:                           # a broken or protected file, or pypdf is missing
            print(f"  {p.name}: nicht lesbar: {grund}")
            return None

    gewollt = [(Path(d), lies(Path(d))) for d in dateien]
    for p, a in gewollt:
        if a is None:
            print(f"  {p.name}: keine Berechnung oder Bescheiddaten von ELSTER mit Text")
            code = 1
        elif a.jahr not in {int(laden(y)["jahr"]) for y in yamls}:
            print(f"  {p.name}: für {a.jahr} gibt es hier keine Erklärung")
            code = 1
    for y in yamls:
        daten = laden(y)
        jahr = int(daten["jahr"])
        docs = [(p, a) for p, a in gewollt if a and a.jahr == jahr] if dateien else \
               [(p, a) for p in amtlich.dokumente(daten, belege_basis(y, daten)) if (a := lies(p))]
        if not docs:
            continue
        s = rechne(y).simulation
        abgetippt = {k: D(str(v)) for k, v in (daten.get("bescheid") or {}).items() if k not in ("datum", "belege", "notiz")}
        mit_bescheid = any(a.jahr == jahr and a.art != amtlich.BERECHNUNG for _, a in docs)
        for p, a in docs:
            if a.jahr != jahr:
                print(f"  {jahr} {p.name}: gehört zu {a.jahr}, steht aber in der Erklärung {jahr}")
                code = 1
                continue
            zeilen = amtlich.vergleichen(a, s.bescheid, abgetippt)
            je_jahr[jahr] = max(je_jahr.get(jahr, 0), len(zeilen))
            ab = [(k, v, g) for k, v, g, _ in zeilen if g is not None and g != v]
            tipp = [(k, v, t) for k, v, _, t in zeilen if t is not None and t != v]
            ohne = [k for k, _, g, _ in zeilen if g is None]
            alt = a.art == amtlich.BERECHNUNG and mit_bescheid
            code |= int(bool(ab or tipp) and not alt)
            if details or ab or tipp or ohne:
                print(f"  {jahr} {a.art + ':':<28} {len(zeilen) - len(ab) - len(ohne)} von {len(zeilen)} Zeilen gleich"
                      + (f", {len(ohne)} hier nicht gerechnet ({', '.join(ohne)})" if ohne else "")
                      + ("; der Bescheid ist jünger und gilt" if alt and ab else ""))
            for k, v, g in ab:
                print(f"      {k.replace('_', ' '):<44} amtlich {fmt(v):>12} €   hier {fmt(g):>12} €")
            for k, v, t in tipp if not alt else ():
                print(f"      {k.replace('_', ' '):<44} amtlich {fmt(v):>12} €   unter bescheid: abgetippt {fmt(t):>12} €")
    if not je_jahr and not code:
        print("  keine amtliche Berechnung dabei (PDF von ELSTER, unter bescheid: belege: genannt)")
    elif not details and not code:
        print(f"  {mehrzahl(len(je_jahr), 'Jahr')} ({min(je_jahr)} bis {max(je_jahr)}), jede gelesene Zeile gleich")
    return code


def belegquote_zeigen(ordner, anzahl, jahre=()) -> int:
    """How many per cent of the money a receipt stands for, what has none, and a sample to check by hand."""
    from collections import Counter
    from taxde import belegquote as bq, gesamt
    daten = gesamt.bauen(ordner)
    print("  Die Belege werden gelesen, das dauert bei vielen PDF eine Weile.", flush=True)
    belege = bq.belege_lesen(daten, ordner)
    je_jahr = {j: x for j, x in bq.buchungen(daten, belege).items() if not jahre or j in jahre}
    if not je_jahr:
        print("  kein Haushalt mit Buchungen")
        return 0
    print(f"\n  Anteil am bewegten Geld, ohne Umbuchungen ({mehrzahl(len(belege), 'Beleg', 'Belege')} mit Text)\n"
          f"  {'Jahr':<6}{'bewegt':>14}" + "".join(f"{k:>11}" for k in bq.STUFEN))
    for j, x in je_jahr.items():
        q = bq.quote(x)
        ganz = sum(q.values())
        print(f"  {j:<6}{fmt(ganz):>14}" + "".join(f"{f'{v / ganz * 100:.1f} %'.replace('.', ','):>11}" for v in q.values()))
    print("\n  Beleg: ein eigener Beleg gehört dazu · gefunden: Betrag, Tag und ein seltenes Wort stehen in einem Beleg"
          "\n  Vertrag: gehört zu einem bekannten Vertrag · Auszug: nur der Kontoauszug")
    jahr, liste = max(je_jahr.items())
    ohne = Counter()
    for b, stufe, _ in liste:
        if stufe in ("Vertrag", "Auszug"):
            ohne[b["kategorie"] or "ohne Kategorie", "Einnahme" if b["betrag"] > 0 else "Ausgabe"] += abs(b["betrag"])
    print(f"\n  {jahr} am meisten Geld ohne Beleg:")
    for (k, art), v in ohne.most_common(8):
        print(f"    {fmt(v):>12} €  {k} ({art})")
    print("\n  Posten und Werte, die einen Beleg nennen:")
    posten = {}
    for x in bq.im_beleg(daten, belege):
        posten.setdefault(daten["erklaerungen"][x[0]]["anzeige"]["jahr"], []).append(x)
    print(f"  {'Jahr':<6}{'Betrag steht drin':>19}{'steht nicht drin':>18}{'nur ein Bild':>14}{'nur Kontoauszug':>17}")
    for j, x in sorted(posten.items()):
        if j in je_jahr:
            n = Counter(wie for *_, wie, _ in x)
            print(f"  {j:<6}{n['drin']:>19}{n['nicht']:>18}{n['bild']:>14}{n['auszug']:>17}")
    for _, name, betrag, wie, namen in posten.get(jahr, []):
        if wie == "nicht":
            print(f"    {jahr} nicht gefunden: {fmt(betrag)} €  {name[:60]}: {Path(namen[0]).name}" + (f" und {len(namen) - 1} weitere" if len(namen) > 1 else ""))
    probe = bq.stichprobe(liste, anzahl or bq.ANZAHL, jahr)
    print(f"\n  Stichprobe {jahr}, nach Geld gezogen: {mehrzahl(len(probe), 'Buchung', 'Buchungen')} von {len(liste)}, "
          f"zusammen {sum(abs(b['betrag']) for b, _, _ in probe) / sum(abs(b['betrag']) for b, _, _ in liste) * 100:.0f} % des Geldes. Von Hand ansehen:")
    for b, stufe, wo in probe:
        print(f"    [ ] {b['datum'][8:]}.{b['datum'][5:7]}. {fmt(b['betrag']):>11} €  {b['text'][:44]:<44}  {stufe}: {Path(wo).name if stufe != 'Vertrag' else wo}")
    return 0


# ------------------------------------------------------------------ the checks themselves
def fehlerprobe_zeigen(ordner, yamls, anzahl) -> int:
    from taxde import fehlerprobe, gegenrechnung, gesamt
    daten = gesamt.bauen(ordner)
    print(f"  {anzahl or fehlerprobe.ANZAHL} Fehler werden einzeln in eine Kopie im Speicher eingebaut. An den Dateien ändert sich nichts.")
    zeilen = fehlerprobe.proben(daten, [(laden(y), y) for y in yamls], anzahl or fehlerprobe.ANZAHL, programm=gegenrechnung.python())
    if not zeilen:
        print("  nichts zu prüfen: kein Haushalt mit Buchungen und keine vollständige Steuererklärung")
        return 0
    kopf = ("eingebaut", "sofort", "Hinweis", "Selbsttest", "nicht")
    print(f"\n  {'Fehler':<58}" + "".join(f"{k:>11}" for k in kopf))
    summe, bereich = [0] * 5, None
    for b, name, z in zeilen:
        if b != bereich:
            print(f"  {b}")
            bereich = b
        werte = [sum(z.values()), *z.values()]
        summe = [x + y for x, y in zip(summe, werte)]
        print(f"    {name:<56}" + "".join(f"{x or '-':>11}" for x in werte))
    print(f"  {'zusammen':<58}" + "".join(f"{x:>11}" for x in summe))
    if summe[0]:
        print(f"  {'':<58}{'':>11}" + "".join(f"{f'{x / summe[0] * 100:.1f} %'.replace('.', ','):>11}" for x in summe[1:]))
    print("\n  sofort: ein Lauf schlägt fehl, auch wenn der Fehler von Anfang an drin war (Kontostände, Bescheid, GETTSIM)"
          "\n  Hinweis: der Lauf nennt die Buchung als ungewöhnlich, schlägt aber nicht fehl"
          "\n  Selbsttest: fällt nur auf, wenn der Fehler nach dem letzten --json dazukam"
          "\n  nicht: blinder Fleck")
    return 0


# ------------------------------------------------------------------ a folder
def ordner_modus(a) -> int:
    from taxde import gesamt
    ordner = Path(a.pfad)
    if a.regelmaessig and not a.alles:                  # also for years without a return
        return regelmaessig_zeigen(ordner, a.jahr or (), a.details)
    yamls = gesamt.finde_yamls(ordner)
    if a.jahr:
        yamls = [y for y in yamls if int(laden(y)["jahr"]) in set(a.jahr)]
    if not yamls:
        print(f"keine Steuererklärung (YAML mit jahr:) in {ordner}" + (f" für {a.jahr}" if a.jahr else ""))
        return 1
    if a.alles:
        return alles(a, ordner, yamls)
    if a.anzeigen:
        from taxde.anzeige import anzeigen
        return anzeigen(ordner, a.port, not a.kein_browser)
    if a.belege:
        return max(max(belege_zeigen(y, None, gesamt.schluessel(y, ordner)) for y in yamls), zuordnung_zeigen(ordner))
    if a.verweise:
        return alle_verweise(ordner, yamls)
    if a.json:
        return json_schreiben(ordner, yamls if a.jahr else None)
    if a.gegenrechnung:
        return gegenrechnung_zeigen(ordner, yamls, jahre=a.jahr or ())
    if a.amtlich is not None:
        return amtlich_zeigen(yamls, a.amtlich)
    if a.z3:
        return z3_zeigen(ordner, a.jahr or ())
    if a.saft:
        return saft_zeigen(ordner, a.jahr or ())
    if a.standard is not None:
        return standards_zeigen(ordner, a.standard, a.jahr or ())
    if a.belegquote is not None:
        return belegquote_zeigen(ordner, a.belegquote, a.jahr or ())
    if a.fehlerprobe is not None:
        return fehlerprobe_zeigen(ordner, yamls, a.fehlerprobe)
    if a.bericht is not None:
        return export_zeigen(ordner, details=False, berichte=a.bericht, nur_pruefen=a.nur_pruefen)
    if a.export:
        return export_zeigen(ordner, nur_pruefen=a.nur_pruefen)
    code = selbsttest_ordner(ordner, yamls, a.pruefen)
    return code if a.pruefen else 0


def alle_verweise(ordner, yamls) -> int:
    from taxde import gesamt
    mds = notizen(ordner, yamls)
    if not mds:
        print(f"keine Notiz (*.md) neben den Steuererklärungen in {ordner}")
        return 0
    return max(verweise_zeigen(md, gesamt.schluessel(md, ordner)) for md in mds)


def selbsttest_ordner(ordner, yamls, details=True) -> int:
    from taxde import gesamt
    frisch = gesamt.bauen(ordner)
    u = gesamt.vergleichen(ordner, yamls, frisch)
    print(f"# Selbsttest {ordner} ({mehrzahl(len(yamls), 'Steuererklärung', 'Steuererklärungen')})")
    codes = [selbsttest_zeigen(k, frisch["erklaerungen"][k], None if isinstance(v, str) else v, details)
             for k, v in u.items()]
    return 1 if 1 in codes else 2 if 2 in codes else 0


# ------------------------------------------------------------------ everything at once
HIER = Path(__file__).resolve().parent


def bibliothek_testen(ordner) -> list:
    """Runs every *_test.py of this library on its own, as CI does, with PYTAXDE_PRIVATE set to the
    folder, so the privacy test also checks the library against these returns. The names that failed."""
    env = {**os.environ, "PYTAXDE_PRIVATE": str(Path(ordner).resolve()), "PYTHONDONTWRITEBYTECODE": "1"}
    fehler = []
    gettsim = env.pop("PYTAXDE_GETTSIM", None)           # asked by its own test only: every call takes most of a minute
    for t in sorted(HIER.glob("*_test.py")):
        e = env | {"PYTAXDE_GETTSIM": gettsim} if gettsim and t.name == "gegenrechnung_test.py" else env
        r = subprocess.run([sys.executable, "-X", "utf8", "-B", str(t)], cwd=HIER, env=e,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        ausgabe = (r.stdout + r.stderr).splitlines()
        kurz = ", ".join(z for z in ausgabe if z.startswith(("Ran ", "OK", "FAILED")))
        print(f"  {t.name:<20} {'OK' if r.returncode == 0 else 'FEHLER'}  ({kurz})")
        if r.returncode:
            fehler.append(t.name)
            print("\n".join("    " + z for z in ausgabe))
    return fehler


def alles(a, ordner, yamls) -> int:
    """--alles: what the folder's owner runs before filing. Every step runs, whatever an earlier one
    found; the summary names what is not in order."""
    fehler = []

    def schritt(titel):
        print(f"\n== {titel}")

    if a.json:
        schritt("Übernehmen nach Steuererklärungen.json")
        json_schreiben(ordner, yamls if a.jahr else None)
    schritt("Belege")
    from taxde import gesamt
    if max(max(belege_zeigen(y, None, gesamt.schluessel(y, ordner)) for y in yamls), zuordnung_zeigen(ordner)):
        fehler.append("Belege")
    schritt("Verweise in den Notizen")
    if alle_verweise(ordner, yamls):
        fehler.append("Verweise")
    schritt("Selbsttest")
    if selbsttest_ordner(ordner, yamls, True):
        fehler.append("Selbsttest")
    schritt("Gegenrechnung der Steuer mit GETTSIM")
    if gegenrechnung_zeigen(ordner, yamls, details=False, jahre=a.jahr or ()):
        fehler.append("Gegenrechnung")
    schritt("Amtliche Berechnungen (ELSTER, Bescheid)")
    if amtlich_zeigen(yamls, details=False):
        fehler.append("Amtliche Berechnungen")
    schritt("Todos")
    from taxde.todos import lesen as todos_lesen
    for y in yamls:
        try:
            todos = todos_lesen(laden(y).get("todos"))
        except ValueError as grund:                        # the self-test above names it as the return's error
            print(f"  {gesamt.schluessel(y, ordner)}: {grund}")
            continue
        if todos:
            todos_zeigen(todos, False, gesamt.schluessel(y, ordner))
    from taxde import regelmaessig
    if regelmaessig.datei(ordner).exists():             # like the todos a hint: the return itself is in order
        schritt("Regelmäßige Belege")
        regelmaessig_zeigen(ordner, a.jahr or (), kurz=True)
    # the exports are written by --json only. The annual reports always (but for --nur-pruefen): nothing in them has to be accepted
    schritt("Buchführung (Beancount, XBRL) und Geschäftsberichte")
    if export_zeigen(ordner, schreiben=False, details=False, nur_pruefen=a.nur_pruefen):
        fehler.append("Buchführung")
    if a.mit_tests:
        schritt("Tests der Bibliothek (mit dem Privacy-Abgleich gegen diesen Ordner)")
        fehler += bibliothek_testen(ordner)
    print()
    print(f"Nicht in Ordnung: {', '.join(fehler)}" if fehler else "Alles in Ordnung.")
    if a.anzeigen:
        from taxde.anzeige import anzeigen
        print()
        anzeigen(ordner, a.port, not a.kein_browser)
    return 1 if fehler else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="ELSTER-Einträge aus YAML-Steuererklärungen berechnen, prüfen und anzeigen")
    ap.add_argument("pfad", help="eine Steuererklärung (YAML) oder ein Ordner mit Steuererklärungen")
    ap.add_argument("--details", action="store_true", help="auch jeden Posten mit Rechnung zeigen")
    ap.add_argument("--belege", action="store_true", help="nur prüfen, ob alle Belege existieren")
    ap.add_argument("--verweise", action="store_true",
                    help="prüfen, ob jeder Link und Pfad der Notizen (*.md) existiert; bei einer YAML: ihre .md")
    ap.add_argument("--regelmaessig", action="store_true",
                    help="Ordner: welche regelmäßigen Belege und Buchungen fehlen (Regelmäßige Belege.yaml); "
                         "Exit 1, wenn etwas fehlt, 2 bei einem Fehler in der Datei")
    ap.add_argument("--basis", help="Ordner, gegen den Belege aufgelöst werden (Standard: Ordner der YAML-Datei)")
    ap.add_argument("--json", action="store_true", help="Ergebnis in Steuererklärungen.json übernehmen")
    ap.add_argument("--export", action="store_true",
                    help="Ordner: die Haushalte aller Jahre als Beancount- und XBRL-Datei schreiben und, wenn installiert, "
                         "mit bean-check und Arelle prüfen; Exit 1 bei einem Fehler (--json schreibt sie mit)")
    ap.add_argument("--bericht", type=int, nargs="*", metavar="JAHR",
                    help="Ordner: die Geschäftsberichte des Haushalts aus dem Export und der Vorlage schreiben (HTML, druckbar), neben "
                         "Steuererklärungen.json; ohne JAHR die Jahre der Vorlage. Mit eigener Vorlage auch bei --export und --alles")
    ap.add_argument("--nur-pruefen", action="store_true",
                    help="mit --export, --bericht oder --alles: Buchführung und Geschäftsberichte nur prüfen, nichts schreiben")
    ap.add_argument("--gegenrechnung", action="store_true",
                    help="die Steuer mit GETTSIM nachrechnen, wenn es installiert ist (Umgebungsvariable PYTAXDE_GETTSIM); "
                         "Exit 1 bei einer Abweichung")
    ap.add_argument("--amtlich", nargs="*", metavar="PDF",
                    help="die amtliche Berechnung aus den PDF-Dateien von ELSTER Zeile für Zeile mit der eigenen vergleichen "
                         "(Standard: die unter bescheid: belege: genannten; oder eine Datei, etwa die Steuerberechnung vor dem Absenden)")
    ap.add_argument("--z3", action="store_true",
                    help="Ordner: Buchführung und Steuererklärungen als Tabellen mit index.xml für die Betriebsprüfung schreiben "
                         "(Export/Z3), zurücklesen und prüfen; mit --jahr nur diese")
    ap.add_argument("--saft", action="store_true",
                    help="Ordner: die Buchführung im Standard SAF-T 2.0 der OECD schreiben (Export/SAF-T, je Jahr eine XML-Datei), "
                         "zurücklesen und prüfen; mit --jahr nur diese")
    ap.add_argument("--standard", nargs="*", metavar="NAME", choices=("fec", "hledger", "datev", "aicpa", "iso21378", "jpk"),
                    help="Ordner: die Buchführung als fec, hledger, datev, aicpa, iso21378 oder jpk schreiben (Export/..., ohne Name alle), "
                         "zurücklesen und mit den Prüfprogrammen und Schemas prüfen, die da sind; mit --jahr nur diese")
    ap.add_argument("--belegquote", type=int, nargs="?", const=0, metavar="ANZAHL",
                    help="Ordner: welcher Anteil des Geldes durch Belege gedeckt ist, und eine Stichprobe von so vielen Buchungen "
                         "(Standard 25) zum Ansehen; mit --jahr nur diese")
    ap.add_argument("--fehlerprobe", type=int, nargs="?", const=0, metavar="ANZAHL",
                    help="Ordner: so viele Fehler (Standard 1000) einzeln in eine Kopie im Speicher einbauen und zählen, welche "
                         "die Prüfungen finden")
    ap.add_argument("--pruefen", action="store_true",
                    help="Selbsttest: mit Steuererklärungen.json und dem Bescheid vergleichen (Exit 0/1/2)")
    ap.add_argument("--jahr", type=int, nargs="+", help="im Ordner nur diese Jahre (prüfen, übernehmen)")
    ap.add_argument("--anzeigen", action="store_true", help="den Viewer im Browser öffnen (Daten frisch aus den YAML-Dateien)")
    ap.add_argument("--alles", action="store_true",
                    help="Ordner: Belege, Verweise und Selbsttest auf einmal (mit --json vorher übernehmen, "
                         "mit --anzeigen danach der Viewer); Exit 0 nur, wenn alles in Ordnung ist")
    ap.add_argument("--mit-tests", action="store_true",
                    help="mit --alles: auch die Tests dieser Bibliothek, der Privacy-Test gegen den Ordner")
    ap.add_argument("--port", type=int, default=0, help="Port des Viewers (Standard: ein freier)")
    ap.add_argument("--kein-browser", action="store_true", help="den Browser nicht selbst öffnen")
    a = ap.parse_args(argv)
    if a.nur_pruefen and (a.json or not (a.export or a.alles or a.bericht is not None)):
        ap.error("--nur-pruefen gilt für --export, --bericht und --alles, und nicht zusammen mit --json")
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    if Path(a.pfad).is_dir():
        return ordner_modus(a)
    if a.belege:
        return belege_zeigen(a.pfad, a.basis)
    if a.regelmaessig:
        from taxde.gesamt import finde_gesamt
        return regelmaessig_zeigen(finde_gesamt(a.pfad), [int(laden(a.pfad)["jahr"])], a.details)
    if a.verweise:
        md = Path(a.pfad).with_suffix(".md")
        if not md.exists():
            print(f"keine Notiz {md.name} neben {Path(a.pfad).name}")
            return 0
        return verweise_zeigen(md)
    if a.anzeigen:
        from taxde.anzeige import anzeigen
        from taxde.gesamt import finde_gesamt
        return anzeigen(finde_gesamt(a.pfad), a.port, not a.kein_browser)
    if a.bericht is not None:
        from taxde.gesamt import finde_gesamt
        return export_zeigen(finde_gesamt(a.pfad), details=False, berichte=a.bericht, nur_pruefen=a.nur_pruefen)
    if a.export:
        from taxde.gesamt import finde_gesamt
        return export_zeigen(finde_gesamt(a.pfad), nur_pruefen=a.nur_pruefen)
    if a.gegenrechnung:
        from taxde.gesamt import finde_gesamt
        return gegenrechnung_zeigen(finde_gesamt(a.pfad), [a.pfad], jahre=[int(laden(a.pfad)["jahr"])])
    if a.json:
        from taxde.gesamt import finde_gesamt
        return json_schreiben(finde_gesamt(a.pfad), [a.pfad])
    if a.pruefen:
        print(f"# Selbsttest {a.pfad}")
        return eine_pruefen(a.pfad)

    e = rechne(a.pfad)
    print(f"# ELSTER-Einträge {e.jahr}" + ("" if e.zeilen_geprueft else "  (Zeilennummern noch nicht an einem Formular geprüft)"))
    formular = None
    for x in e.eintraege:
        if x.formular != formular:
            formular = x.formular
            print(f"\n## {formular}")
        zeile = f"Z. {x.zeile!s:<5}" if x.zeile else "Z. ?    "
        print(f"  {zeile} {x.feld:<70} {wert_text(x):>12}" + (f"   ({x.hinweis})" if x.hinweis else ""))

    w = e.werte
    print("\n## Übersicht")
    print(f"  Werbungskosten gesamt {fmt(w['werbungskosten'])} €, davon über dem Arbeitnehmer-Pauschbetrag "
          f"{fmt(w['ueber_pauschbetrag'])} €")
    if a.details:
        print("\n# Rechenweg")
        for ab in e.abschnitte:
            print(f"\n## {ab.titel}: {fmt(ab.summe)} €")
            for b in ab.posten:
                if b.offen:
                    print(f"  - {b.bezeichnung}: OFFEN" + (f" ({b.notiz})" if b.notiz else ""))
                elif b.nicht_angesetzt:
                    print(f"  - {b.bezeichnung}: {b.rechnung} = {fmt(b.exakt)} €, NICHT ANGESETZT  [{b.notiz}]")
                else:
                    print(f"  - {b.bezeichnung}: {b.rechnung} = {fmt(b.exakt)} € → {fmt(b.eintrag)} €"
                          + (f"  [{b.notiz}]" if b.notiz else ""))
            for z in ab.zeilen:
                print(f"  {z}")
    s = e.simulation
    print("\n# Simulation der Finanzamt-Rechnung")
    if s.fehlt:
        print("  nicht möglich, es fehlt: " + "; ".join(s.fehlt))
    for schritt, betrag in s.schritte:
        print(f"  {schritt:<70} {fmt(betrag):>12} €")
    if s.abgleich:
        print("\n## Abgleich mit dem Bescheid")
        for name, fa, sim in s.abgleich:
            print(f"  {name:<40} Bescheid {bescheid_betrag(name, fa):>14}   simuliert {bescheid_betrag(name, sim):>14}   "
                  + ("✓" if fa == sim else f"Abweichung {bescheid_betrag(name, sim - fa)}"))
    if s.hebel:
        print("\n# Hebel")
        for h in s.hebel:
            print(f"  - {h}")
    if e.offen:
        print("\n## Offen (zählt noch nicht mit)")
        for o in e.offen:
            print(f"  - {o}")
    if e.nicht_angesetzt:
        print("\n## Nicht angesetzt (bewusst, zählt nicht mit)")
        for o in e.nicht_angesetzt:
            print(f"  - {o}")
    if e.ausgaben:
        ausgaben_zeigen(e, a.details)
    if a.details:
        kategorien_zeigen(e)
    if e.haushalt:
        haushalt_zeigen(e.haushalt, a.details)
    if e.hinweise:
        print("\n## Hinweise")
        for h in e.hinweise:
            print(f"  - {h}")
    if e.todos:
        todos_zeigen(e.todos, a.details)
    print("\n# Selbsttest")
    eine_pruefen(a.pfad)
    return 0


if __name__ == "__main__":
    sys.exit(main())
