# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The tax worked out a second time by somebody else's program, and every difference named.

A self-test only shows that PyTaxDE still says what it said, and a notice comes months after the return. GETTSIM, the
tax and transfer simulator of several German research institutes, knows the same law from another hand. Three things are
compared, for every year both know:

    the rules     the year's allowances and caps of steuerjahre.yaml
    the tariff    income tax (§ 32a EStG, basic and splitting) and solidarity surcharge over the whole range of
                  incomes, densely and around every border of a zone, to the euro and to the cent
    the returns   from the wage over income and insurance to the taxable income and the tax. What GETTSIM does not model
                  (expenses item by item, donations, medical costs, § 35a, Riester) is taken over, not checked

GETTSIM is under the AGPL and big; it is not part of PyTaxDE and not needed. Who wants the comparison installs it into
an environment of its own, named by the variable PYTAXDE_GETTSIM; taxde/gettsim_lauf.py runs there as a separate
program and only numbers go back and forth.
"""
import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from pathlib import Path

from .posten import dec, fmt
from .regeln import STANDARD, UMGEBUNG, alle_jahre, regeln
from .simulation import soli, tarif_veranlagung

VARIABLE = "PYTAXDE_GETTSIM"
ANLEITUNG = ("GETTSIM ist nicht installiert, nichts gegengerechnet. Einrichten: python -m venv <Ordner>, "
             f"<Ordner>/Scripts/pip install gettsim (unter Linux bin/), dann {VARIABLE}=<Ordner>/Scripts setzen")
LAUF = Path(__file__).with_name("gettsim_lauf.py")
ZEIT = 900                                       # seconds one part of the years may take
GLEICHZEITIG = 4                                 # programs at a time: building a year takes GETTSIM some seconds
SCHRITT, BIS = 241, 320_000                      # the incomes compared; a prime, so that their taxes end on all kinds of cents
SCHRITT_STEUER, BIS_STEUER = 100, 80_000         # the taxes a surcharge is compared for
SCHRITTE = {"einkuenfte": "Einkünfte", "vorsorge": "Vorsorgeaufwendungen", "einkommen": "Einkommen", "steuer": "Einkommensteuer"}
# Euros a tax may differ: GETTSIM works out the tariff's factors where the law prints them rounded, so a result close to a
# whole euro falls on its other side; and it cuts a couple's tax once, where § 32a (5) doubles a tax already cut.
TOLERANZ = (1, 2)                                # basic tariff, splitting
ABWEICHEND = 0.1                                 # ... but a zone with more of its amounts off by that euro has a wrong factor (up to
                                                 # 0.06 from 2017 to 2026; a wrong 10 cents in a zone's constant give 0.1)
RUNDUNG = 5                                      # euros per person: a notice rounds every contribution, GETTSIM the sum
NAMEN = {"kindergeld_dezember": "Kindergeld im Dezember", "kinderbetreuung_anteil": "Kinderbetreuung: Anteil",
         "kinderbetreuung_hoechstbetrag": "Kinderbetreuung: Höchstbetrag"}


class Fehlgeschlagen(Exception):
    """GETTSIM is there but did not answer."""


def python():
    """The Python of the environment GETTSIM is installed in, or None."""
    ordner = os.environ.get(VARIABLE)
    return shutil.which("python", path=ordner) if ordner else None


# ------------------------------------------------------------------ what is compared
def betraege(r) -> list:
    """The incomes: evenly, and around every border of a zone, for a couple at twice of it."""
    grenzen = [int(z["bis"]) for z in r.tarif if z["bis"] is not None]
    raender = {g * f + x for g in grenzen for f in (1, 2) for x in (-2, -1, 0, 1, 2)}
    return sorted({*range(0, BIS, SCHRITT), *(x for x in raender if x >= 0)})


def steuern(r) -> list:
    frei = int(r.soli["freigrenze"])
    return sorted({*range(0, BIS_STEUER, SCHRITT_STEUER), *(frei * f + x for f in (1, 2) for x in (-1, 0, 1, 2))})


def fall(daten: dict, e):
    """One return for GETTSIM and PyTaxDE's own steps: (case, {step: amount}), or (None, why not)."""
    s, w = e.simulation.werte, e.werte
    if e.simulation.fehlt:
        return None, "Angaben fehlen: " + ", ".join(e.simulation.fehlt)
    if "vorsorge_eigen" in s:
        return None, "Einzelveranlagung mit hälftiger Aufteilung kennt GETTSIM nicht"
    personen = []
    v = daten.get("vorsorge") or {}
    for d, sfx in [(daten, "")] + ([(daten.get("person_b") or {}, "_b")] if daten.get("veranlagung") == "zusammen" else []):
        sv = {k: dec(x) for k, x in ((d.get("vorsorge") or {}).get("lohnsteuerbescheinigung") or {}).items()}
        if abs(sv.get("rv_an", 0) - sv.get("rv_ag", 0)) > 1:
            return None, "Rentenbeiträge von Arbeitnehmer und Arbeitgeber sind verschieden, GETTSIM setzt sie gleich"
        mehr = D("0") if sfx else sum(w.get(k, D("0")) for k in ("kv_ueber_basis", "wahlleistungen", "berufsunfaehigkeit",
                                                              "unfall_haftpflicht_risiko"))
        personen.append({"brutto": s["bruttoarbeitslohn" + sfx], "werbungskosten": w.get("werbungskosten" + sfx, D("0")),
                         "rente": sv.get("rv_an", D("0")),
                         "kranken": sv.get("kv_an", 0) - sv.get("zuschuss_kv", 0) - (0 if sfx else dec(v.get("erstattete_beitraege", 0))),
                         "pflege": sv.get("pv_an", 0) - sv.get("zuschuss_pv", 0), "arbeitslos": sv.get("av_an", D("0")) + mehr})
    ohne_kinder = s["zve"] + s.get("freibetraege_kinder", D("0"))
    # GETTSIM weighs the allowances of all children against all their Kindergeld at once; § 31 does it child by child.
    # Where that gives some children their allowances and not others, only those children go over: GETTSIM then
    # checks the tax with and without them, and the children left out keep their Kindergeld in both.
    abgezogen, alle = s.get("freibetraege_kinder", D("0")), s.get("freibetraege_kinder_alle", D("0"))
    if 0 < abgezogen < alle:
        kinderfreibetrag, kindergeld = abgezogen, s.get("kindergeld_hinzurechnung", D("0"))
    else:
        kinderfreibetrag, kindergeld = alle, sum((k["kindergeld"] for k in e.kinder), D("0"))
    f = {"personen": personen, "andere_einkuenfte": s["sonstige"] + s.get("vermietung", D("0")), "sonderausgaben": s["unbeschraenkt"],
         "weitere_abzuege": s["gde"] - s["beschraenkt"] - s["unbeschraenkt"] - ohne_kinder,
         "kinderfreibetrag": kinderfreibetrag, "kindergeld": kindergeld,
         "lohnersatz": s.get("progressionsvorbehalt", D("0"))}
    return f, {"einkuenfte": s["gde"], "vorsorge": s["beschraenkt"], "einkommen": ohne_kinder,
               "steuer": s["tarif"] + s.get("kindergeld_hinzurechnung", D("0"))}


def unsere_werte(r) -> dict:
    """The year's amounts by the names gettsim_lauf.py uses."""
    monat = r.kindergeld_monat
    k = r.kinderbetreuung
    return {n: r.get(n) for n in ("arbeitnehmer_pauschbetrag", "sonderausgaben_pauschbetrag", "sonstige_vorsorge_hoechstbetrag",
                                  "kv_kuerzung_krankengeld", "sparer_pauschbetrag", "kinderfreibetrag", "bea_freibetrag")} | {
        "kindergeld_dezember": monat[-1] if isinstance(monat, list) else monat,
        "kinderbetreuung_anteil": k["anteil"][0] / k["anteil"][1] if isinstance(k["anteil"], list) else k["anteil"],
        "kinderbetreuung_hoechstbetrag": k["hoechstbetrag"]}


# ------------------------------------------------------------------ the other program
def _frage(programm: str, auftrag: dict) -> dict:
    r = subprocess.run([programm, "-B", str(LAUF)], input=json.dumps(auftrag, default=float), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=ZEIT, env={**os.environ, "PYTHONUTF8": "1"})
    if r.returncode:
        raise Fehlgeschlagen((r.stderr.strip().splitlines() or [f"Exit {r.returncode}"])[-1])
    return json.loads(r.stdout)


def fragen(programm: str, auftrag: dict) -> dict:
    """The job split by years over a few programs, and their answers put together."""
    jahre = sorted(auftrag)
    teile = [{j: auftrag[j] for j in jahre[i::GLEICHZEITIG]} for i in range(min(GLEICHZEITIG, len(jahre)))]
    out = {"jahre": {}}
    with ThreadPoolExecutor(GLEICHZEITIG) as pool:
        for t in pool.map(lambda t: _frage(programm, t), teile):
            out["jahre"] |= t["jahre"]
            out |= {"version": t["version"], "bis": t["bis"]}
    return out


# ------------------------------------------------------------------ the comparison
def _schiefe_zone(r, reihe) -> list:
    """The amounts off by a euro in the first zone that has too many of them."""
    von = D("-1")
    for z in r.tarif:
        bis = z["bis"] if z["bis"] is not None else D("Infinity")
        zone = [a for a in reihe if von < a[0] <= bis]
        knapp = [a for a in zone if abs(a[1] - a[2]) > 0.5]
        if len(knapp) > max(ABWEICHEND * len(zone), 3):
            return knapp
        von = bis
    return []


def vergleiche_jahr(r, antwort: dict, zve=None, steuer=None) -> list:
    """`zve`, `steuer`: the amounts the answer is for, if not those of these rules. Every difference in the year's rules, tariff and surcharge, as texts; of a table the first one and how many."""
    out = []
    unsere = unsere_werte(r)
    for k, x in antwort["werte"].items():
        if unsere.get(k) is None or abs(float(unsere[k]) - x) > 1e-6:
            out.append(f"{NAMEN.get(k, k)}: PyTaxDE {unsere.get(k)}, GETTSIM {x:g}")
    for was, punkte, tabelle, f, grenzen in (
            ("Einkommensteuer auf", zve or betraege(r), antwort["tarif"], lambda x, z: tarif_veranlagung(D(x), r, z), TOLERANZ),
            ("Solidaritätszuschlag auf", steuer or steuern(r), antwort["soli"], lambda x, z: soli(D(x), r, z), (0.0101, 0.0101))):   # cut to the cent
        for i, art in enumerate(("Grundtarif", "Splitting")):
            reihe = [(x, float(f(x, bool(i))), t[i]) for x, t in zip(punkte, tabelle, strict=True)]
            ab = [a for a in reihe if abs(a[1] - a[2]) > grenzen[i]]
            if not ab and i == 0 and tabelle is antwort["tarif"]:
                ab = _schiefe_zone(r, reihe)
            if ab:
                x, u, g = ab[0]
                out.append(f"{was} {fmt(D(x))} € ({art}): PyTaxDE {fmt(D(str(u)))} €, GETTSIM {fmt(D(str(round(g, 2))))} €"
                           + (f"; insgesamt {len(ab)} von {len(reihe)} Beträgen" if len(ab) > 1 else ""))
    return out


def vergleiche_fall(unser: dict, antwort: dict, personen: int) -> tuple:
    """([(step, PyTaxDE, GETTSIM)], differences that rounding does not explain)."""
    zeilen = [(titel, unser[k], D(str(round(antwort[k], 2)))) for k, titel in SCHRITTE.items()]
    grenze = RUNDUNG * personen
    return zeilen, [f"{t}: PyTaxDE {fmt(a)} €, GETTSIM {fmt(b)} €" for t, a, b in zeilen if abs(a - b) > grenze]


def gegenrechnen(erklaerungen: list, programm: str, jahre=()) -> dict:
    """`erklaerungen`: (name, its data, taxde.rechner.Ergebnis). Compares them and every year of the rules (or `jahre`):
    {"version", "jahre": {year: differences or None if GETTSIM does not know it}, "punkte": amounts compared,
     "faelle": [(name, steps or None, differences, why it was left out)]}."""
    alle = [j for j in sorted(alle_jahre(str(os.environ.get(UMGEBUNG) or STANDARD))) if not jahre or j in jahre]
    auftrag, eigene, out = {}, {}, {"jahre": {}, "faelle": [], "punkte": 0}
    for j in alle:
        auftrag[str(j)] = {"zve": betraege(regeln(j)), "steuer": steuern(regeln(j)), "faelle": []}
    for name, daten, e in erklaerungen:
        j = str(e.jahr)
        f, unser = fall(daten, e)
        eigene[name] = (j, None if f is None else len(auftrag[j]["faelle"]), unser, f and len(f["personen"]))
        if f:
            auftrag[j]["faelle"].append(f)
    antwort = fragen(programm, auftrag)
    out["version"] = antwort["version"]
    for j in alle:
        a = antwort["jahre"].get(str(j))
        out["jahre"][j] = None if a is None else vergleiche_jahr(regeln(j), a)
        out["punkte"] += 2 * (len(a["tarif"]) + len(a["soli"])) if a else 0
    for name, (j, nr, unser, personen) in eigene.items():
        a = antwort["jahre"].get(j)
        if nr is None or a is None:
            out["faelle"].append((name, None, [], unser if nr is None else f"GETTSIM kennt {j} noch nicht"))
        else:
            out["faelle"].append((name, *vergleiche_fall(unser, a["faelle"][nr], personen), ""))
    return out
