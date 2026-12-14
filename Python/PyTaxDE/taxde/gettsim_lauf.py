# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Runs GETTSIM on a job from standard input and prints its result as JSON: a program of its own.

taxde/gegenrechnung.py starts it with the Python of the environment GETTSIM is installed in. The two only exchange
numbers: GETTSIM (https://github.com/ttsim-dev/gettsim, AGPL-3.0) is neither part of PyTaxDE nor needed by it, and
nothing else here imports it.

    in   {year: {"zve": [...], "steuer": [...], "faelle": [{"personen": [{...}], ...}]}}
    out  {"version": ..., "bis": the last year its tariff knows,
          "jahre": {year: {"tarif": [[single, couple], ...], "soli": [[...]], "werte": {...}, "faelle": [...]}}}
"""
import json
import sys
import warnings
from pathlib import Path

EST, SOLI = "einkommensteuer", "solidaritätszuschlag"
# a case's figure -> where it enters GETTSIM, per person; the rest is computed there
PERSON = {"brutto": ("einnahmen", "bruttolohn_y"),
          "werbungskosten": (EST, "einkünfte", "aus_nichtselbstständiger_arbeit", "tatsächliche_werbungskosten_y"),
          "rente": (EST, "abzüge", "abziehbare_rentenversicherungsbeiträge_y"),
          "kranken": (EST, "abzüge", "abziehbare_krankenversicherungsbeiträge_y"),
          "pflege": (EST, "abzüge", "abziehbare_pflegeversicherungsbeiträge_y"),
          "arbeitslos": (EST, "abzüge", "abziehbare_arbeitslosenversicherungsbeiträge_y")}
# ... and of the whole assessment
FALL = {"sonderausgaben": (EST, "abzüge", "sonderausgaben_y_sn"),
        "weitere_abzuege": (EST, "abzüge", "betrag_ind_y_sn"),
        "kinderfreibetrag": (EST, "kinderfreibetrag_y_sn"),
        "kindergeld": (EST, "relevantes_kindergeld_y_sn"),
        "lohnersatz": (EST, "dem_progressionsvorbehalt_unterliegende_leistungen_y_sn")}
NULL = [(EST, "einkünfte", "aus_forst_und_landwirtschaft", "betrag_y"), (EST, "einkünfte", "aus_gewerbebetrieb", "betrag_y"),
        (EST, "einkünfte", "aus_selbstständiger_arbeit", "betrag_y"), (EST, "einkünfte", "aus_vermietung_und_verpachtung", "betrag_y"),
        (EST, "einkünfte", "aus_nichtselbstständiger_arbeit", "steuerbefreite_einnahmen_y"),
        (EST, "abzüge", "beitrag_private_rentenversicherung_y"), (EST, "abgeltungssteuer", "betrag_y_sn")]
SONSTIGE = (EST, "einkünfte", "sonstige", "betrag_y")
ZIELE = {"einkuenfte": (EST, "einkünfte", "gesamtbetrag_der_einkünfte_y_sn"), "vorsorge": (EST, "abzüge", "vorsorgeaufwendungen_y_sn"),
         "einkommen": (EST, "gesamteinkommen_y_sn"), "zve": (EST, "zu_versteuerndes_einkommen_y_sn"),
         "steuer": (EST, "betrag_y_sn"), "soli": (SOLI, "betrag_y_sn")}
OHNE, MIT = (EST, "betrag_ohne_kinderfreibetrag_y_sn"), (EST, "betrag_mit_kinderfreibetrag_y_sn")


def baum(werte: dict) -> dict:
    """{("a", "b"): x} -> {"a": {"b": x}}"""
    out = {}
    for pfad, x in werte.items():
        d = out
        for p in pfad[:-1]:
            d = d.setdefault(p, {})
        d[pfad[-1]] = x
    return out


class Jahr:
    def __init__(self, jahr: int):
        from gettsim import main
        self.main, self.datum = main, f"{jahr}-12-31"
        self.umgebung = main(main_target="policy_environment", policy_date_str=self.datum)

    def rechne(self, spalten: dict, ziele) -> dict:
        """Columns by path -> the target columns by path, as lists."""
        from gettsim import InputData, MainTarget, TTTargets
        r = self.main(main_target=MainTarget.results.tree, policy_date_str=self.datum, policy_environment=self.umgebung,
                      input_data=InputData.tree(baum(spalten)), tt_targets=TTTargets.tree(baum({z: None for z in ziele})),
                      include_warn_nodes=False)
        out = {}
        for z in ziele:
            x = r
            for p in z:
                x = x[p]
            out[z] = [float(v) for v in x]
        return out

    def tabelle(self, betraege, hinein, heraus) -> list:
        """[[single, couple], ...]: one function of one amount."""
        import numpy as np
        n = len(betraege)
        spalten = {("p_id",): np.arange(2 * n), ("sn_id",): np.arange(2 * n), hinein: np.array([*betraege, *betraege], float),
                   ("familie", "anzahl_personen_sn"): np.repeat([1, 2], n)}
        if heraus == OHNE:
            spalten |= {FALL["lohnersatz"]: np.zeros(2 * n), (EST, "besonderer_steuersatz_ohne_kinderfreibetrag"): np.zeros(2 * n)}
        else:
            spalten[(EST, "abgeltungssteuer", "betrag_y_sn")] = np.zeros(2 * n)
        x = self.rechne(spalten, [heraus])[heraus]
        return [list(p) for p in zip(x[:n], x[n:])]

    def faelle(self, faelle: list) -> list:
        """The whole way from the wage to the tax, every case an assessment of one or two people."""
        import numpy as np
        zeilen = [(i, f, p, not k) for i, f in enumerate(faelle) for k, p in enumerate(f["personen"])]
        spalten = {("p_id",): np.arange(len(zeilen)), ("sn_id",): np.array([i for i, *_ in zeilen]),
                   ("sozialversicherung", "geringfügig_beschäftigt"): np.zeros(len(zeilen), bool)}
        for k, pfad in PERSON.items():
            spalten[pfad] = np.array([p[k] for *_, p, _ in zeilen], float)
        for k, pfad in FALL.items():
            spalten[pfad] = np.array([f[k] for _, f, *_ in zeilen], float)
        for pfad in NULL:
            spalten[pfad] = np.zeros(len(zeilen))
        spalten[SONSTIGE] = np.array([f["andere_einkuenfte"] if erste else 0 for _, f, _, erste in zeilen], float)
        r = self.rechne(spalten, list(ZIELE.values()))
        return [{k: r[z][j] for k, z in ZIELE.items()} for j, (*_, erste) in enumerate(zeilen) if erste]

    def wert(self, *pfad):
        x = self.umgebung
        for p in pfad:
            if not isinstance(x, dict) or p not in x:
                return None
            x = x[p]
        return getattr(x, "value", None)

    def werte(self) -> dict:
        """The year's amounts and rates GETTSIM states, by PyTaxDE's names."""
        kfb = self.wert(EST, "parameter_kinderfreibetrag")
        betreuung = self.wert(EST, "abzüge", "parameter_absetzbare_kinderbetreuungskosten")
        staffel = self.wert("kindergeld", "satz_gestaffelt")
        einzeln = {
            "arbeitnehmer_pauschbetrag": self.wert(EST, "einkünfte", "aus_nichtselbstständiger_arbeit", "arbeitnehmerpauschbetrag"),
            "sonderausgaben_pauschbetrag": self.wert(EST, "abzüge", "sonderausgabenpauschbetrag"),
            "sonstige_vorsorge_hoechstbetrag": self.wert(EST, "abzüge", "maximalbetrag_sonstige_vorsorgeaufwendungen"),
            "kv_kuerzung_krankengeld": self.wert(EST, "abzüge", "minderungsanteil_vorsorgeaufwendungen_für_krankenversicherungsbeiträge"),
            "sparer_pauschbetrag": self.wert(EST, "einkünfte", "aus_kapitalvermögen", "sparerpauschbetrag_y"),
            "kinderfreibetrag": kfb and 2 * kfb["sächliches_existenzminimum"],
            "bea_freibetrag": kfb and 2 * kfb["betreuung_erziehung_ausbildung"],
            "kindergeld_dezember": staffel[1] if staffel else self.wert("kindergeld", "satz_m"),
            "kinderbetreuung_anteil": betreuung and betreuung["anteil"],
            "kinderbetreuung_hoechstbetrag": betreuung and betreuung["maximum"]}
        return {k: float(v) for k, v in einzeln.items() if v is not None}


def letztes_jahr() -> int:
    """The last year GETTSIM has a tariff for; later dates would silently get that one."""
    import gettsim
    import yaml
    text = (Path(gettsim.__file__).parent / "germany" / EST / "einkommensteuertarif.yaml").read_text(encoding="utf-8")
    jahre = []

    def gehe(x):
        for k, v in x.items() if isinstance(x, dict) else ():
            if hasattr(k, "year"):
                jahre.append(k.year)
            gehe(v)
    gehe(yaml.safe_load(text))
    return max(jahre)


def main():
    warnings.filterwarnings("ignore")
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    auftrag = json.load(sys.stdin)
    import gettsim
    out = {"version": gettsim.__version__, "bis": letztes_jahr(), "jahre": {}}
    for jahr, a in auftrag.items():
        if int(jahr) <= out["bis"]:
            j = Jahr(int(jahr))
            out["jahre"][jahr] = {"tarif": j.tabelle(a["zve"], (EST, "gesamteinkommen_y_sn"), OHNE),
                                  "soli": j.tabelle(a["steuer"], MIT, (SOLI, "betrag_y_sn")),
                                  "werte": j.werte(), "faelle": j.faelle(a["faelle"]) if a["faelle"] else []}
    json.dump(out, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
