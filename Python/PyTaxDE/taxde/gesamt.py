# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""All returns of a folder in one JSON: the self-test's snapshot and the viewer's data at once.

    Steuererklärungen/               (any folder)
      2024 Steuererklärung/Steuererklärung 2024.yaml
      2025 Steuererklärung/Steuererklärung 2025.yaml
      Steuererklärungen.json         <- written here, one block per YAML
                                        (or in PyTaxDEConfig/, if the folder has one)

THE YAML FILES ARE THE TRUTH; this file is output, built from them and made for checking and showing. Every
YAML of the folder and of its subfolders (one level) that has a `jahr:` is a return; its block is keyed by
its path relative to the folder, so two returns of one year (or of two people) live side by side.

A block has two parts:
    geprueft   what the self-test compares (taxde/ergebnis.py): ELSTER entries, key figures, the simulation,
               the comparison with a notice, every item with its amount and status, what is open; of a complete
               year's household the sums per category, the balances and values
    anzeige    what the viewer shows besides: levers, the year's rules, the calculation of every item, the
               receipts with the files they name, the clusters with their caps -- rewritten on every
               write, never compared, so rewording a lever raises no alarm
Across all returns, `uebergreifend` holds the time series and the clusters: for every kind of cost or
deduction its value per year against that year's cap (or the threshold from which it counts), so the
viewer shows what is used up and what is not; and `prognose`, where a household asks for one (taxde/prognose.py).
"""
import os
from decimal import Decimal as D
from pathlib import Path

from .ergebnis import als_dict, als_json, lesen, unterschiede
from .posten import STUDIE_KATEGORIEN, dec, euro_ab
from .grenzen import TODO_BALD_TAGE
from .rechner import Rechner, belege, belege_basis, laden, nach_kategorie
from .todos import als_dict as todo_dict
from .todos import sortiert as todos_sortiert
from . import prognose, zipinhalt

DATEI = "Steuererklärungen.json"
KONFIG = "PyTaxDEConfig"            # optional subfolder for the JSON (and the private scripts, lists)
FORMAT = 2
MAX_DATEIEN = 200                   # files listed per receipt (a folder or a pattern)


# ------------------------------------------------------------------ finding the returns
def finde_yamls(ordner) -> list:
    """Every return of the folder: *.yaml in it and one level below, with a `jahr:`; sorted by year, then path."""
    ordner = Path(ordner)
    gefunden = []
    for p in sorted(list(ordner.glob("*.yaml")) + list(ordner.glob("*/*.yaml"))):
        try:
            d = laden(p)
        except Exception:                                   # not YAML we understand: not a return
            continue
        if isinstance(d, dict) and "jahr" in d:
            gefunden.append((int(d["jahr"]), p.relative_to(ordner).as_posix(), p))
    return [p for _, _, p in sorted(gefunden)]


def schluessel(yaml, ordner) -> str:
    return Path(yaml).resolve().relative_to(Path(ordner).resolve()).as_posix()


def datei(ordner) -> Path:
    """Where the folder's Steuererklärungen.json lives: in its PyTaxDEConfig/ if there is one, else in it."""
    ordner = Path(ordner)
    return ordner / KONFIG / DATEI if (ordner / KONFIG).is_dir() else ordner / DATEI


def finde_gesamt(yaml):
    """The folder whose Steuererklärungen.json holds this YAML: its own folder or the one above (always
    the one above for a YAML in PyTaxDEConfig/).
    Without such a file: the folder above if the YAML sits in a year folder, else its own folder."""
    p = Path(yaml).resolve()
    if p.parent.name == KONFIG:                         # the returns kept in PyTaxDEConfig/ of their folder
        return p.parent.parent
    for o in (p.parent, p.parent.parent):
        if datei(o).exists():
            return o
    return p.parent.parent if p.parent.name.endswith("Steuererklärung") else p.parent


# ------------------------------------------------------------------ the checked part
def geprueft(e) -> dict:
    d = als_dict(e)
    for k in ("format", "erzeugt_von", "quelle"):
        d.pop(k, None)
    d["posten"] = {}
    for ab in e.abschnitte:
        if not ab.posten:
            continue
        titel, n = ab.titel, 1
        while titel in d["posten"]:
            n += 1
            titel = f"{ab.titel} ({n})"
        posten = {}
        for b in ab.posten:
            name, m = b.bezeichnung, 1
            while name in posten:
                m += 1
                name = f"{b.bezeichnung} ({m})"
            posten[name] = {"exakt": b.exakt, "eintrag": b.eintrag, "status": _status(b)}
        d["posten"][titel] = {"summe": ab.summe, "posten": posten}
    return d


def haushalt_geprueft(h: dict) -> dict:
    """What the self-test keeps of a household beside its sums (taxde/ergebnis.py): what came in and went out per
    category, how many bookings, every balance, value and loan. Only once the year is complete (bookings until its last two days): until then every new statement changes it."""
    if not str(((h["summen"].get("ist") or {}).get("bis") or "")).endswith(("-12-30", "-12-31")):
        return {}
    je, anzahl = {}, {}
    for b in h["buchungen"]:
        k = "Umbuchungen" if b["umbuchung"] else b["kategorie"] or "nicht zugeordnet"
        je[k] = je.get(k, D("0")) + b["betrag"]
        anzahl[k] = anzahl.get(k, 0) + 1
    return {"kategorien": {k: je[k] for k in sorted(je)}, "anzahl": {k: anzahl[k] for k in sorted(anzahl)},
            "konten": {k["bezeichnung"]: k["saldo_ende"] for k in h.get("konten") or [] if "saldo_ende" in k},
            "werte": {v["bezeichnung"]: v["betrag"] for v in h.get("vermoegen") or []},
            "kredite": {k["bezeichnung"]: k["restschuld_aktuell"] for k in h.get("kredite") or []}}


def _status(b) -> str:
    return ("offen" if b.offen else "nicht anerkannt" if b.nicht_anerkannt
            else "nicht angesetzt" if b.nicht_angesetzt else "")


# ------------------------------------------------------------------ receipts with their files
def belegstatus(angabe: str, basis: Path, ordner: Path) -> dict:
    """A receipt as given, whether it exists, and the files it names (a folder or a pattern: its files; inside a zip
    archive: see zipinhalt), each relative to the folder of the JSON."""
    if "*" in angabe or "?" in angabe:
        treffer = sorted(basis.glob(angabe))
    else:
        treffer = [basis / angabe] if (basis / angabe).exists() else zipinhalt.mitglieder(basis / angabe)
    dateien = []
    for t in treffer:
        if t.is_dir():
            dateien += sorted(f for f in t.rglob("*") if f.is_file())
        else:
            dateien.append(t)
    rel = [Path(os.path.relpath(f, ordner)).as_posix() for f in dateien[:MAX_DATEIEN]]
    return {"angabe": angabe, "gefunden": bool(treffer), "dateien": rel,
            **({"weitere": len(dateien) - MAX_DATEIEN} if len(dateien) > MAX_DATEIEN else {})}


# ------------------------------------------------------------------ clusters: value against the year's cap
def _person(titel: str) -> str:
    return "B" if titel.startswith("Anlage N (Person B)") else "A" if titel.startswith("Anlage N") else ""


def cluster(e, daten, r) -> list:
    """(cluster id, person, value, cap or threshold, parts) of one return, for the overview across years."""
    w, s = e.werte, e.simulation.werte
    zusammen = daten.get("veranlagung") == "zusammen"
    f = 2 if zusammen else 1
    out = []

    def punkt(cid, person, wert, grenze, **extra):
        if wert is not None:
            out.append({"cluster": cid, "person": person, "wert": D(wert),
                        "grenze": None if grenze is None else D(grenze), **extra})

    ho_extra = {}                                   # home-office items filed among the further expenses
    for ab in e.abschnitte:
        for b in ab.posten:
            if b.kategorie == "homeoffice" and b.zaehlt:
                ho_extra[_person(ab.titel)] = ho_extra.get(_person(ab.titel), D("0")) + b.eintrag
    personen = [("A", "", daten)] + ([("B", "_b", daten.get("person_b") or {})] if zusammen else [])
    for person, sfx, d in personen:
        if "werbungskosten" + sfx not in w:
            continue
        ho = w.get("homeoffice" + sfx, D("0")) + ho_extra.get(person, D("0"))
        teile = {"fahrt": w.get("entfernungspauschale" + sfx, D("0")), "homeoffice": ho,
                 "arbeitsmittel": w.get("arbeitsmittel" + sfx, D("0")), "fortbildung": w.get("fortbildung" + sfx, D("0")),
                 "reisekosten": w.get("reisekosten" + sfx, D("0")),
                 "weitere": w.get("weitere" + sfx, D("0")) - ho_extra.get(person, D("0"))}
        punkt("werbungskosten", person, w["werbungskosten" + sfx], r.arbeitnehmer_pauschbetrag, teile=teile)
        ho_cap = r.homeoffice_je_tag * r.homeoffice_max_tage
        punkt("homeoffice", person, ho, ho_cap if ho_cap else None)
        # the cap is always shown; it binds only for trips without a car ("gilt"), by car there is none
        ohne_pkw = any(a.get("verkehrsmittel") == "sonstige" for a in d.get("arbeit") or [])
        punkt("fahrt", person, w.get("entfernungspauschale_brutto" + sfx, D("0")),
              r.entfernung_hoechstbetrag_ohne_pkw, gilt=ohne_pkw)
    if daten.get("sonstige_einkuenfte"):              # Anlage SO: studies, surveys -- against the Freigrenze
        teile = {"fahrten": D("0"), "parken": D("0"), "kleinausgaben": D("0"), "weitere": D("0")}
        for ab in e.abschnitte:
            if ab.titel.startswith("Anlage SO: Werbungskosten"):
                for b in ab.posten:
                    if b.zaehlt:
                        teile[STUDIE_KATEGORIEN.get(b.kategorie, "weitere")] += b.eintrag
        einnahmen = sum((euro_ab(dec(q["einnahmen"])) for q in daten["sonstige_einkuenfte"]), D("0"))
        punkt("sonstige", "", w.get("sonstige_einkuenfte", D("0")), r.so_freigrenze_leistungen,
              teile=teile, einnahmen=einnahmen)
    if s:
        hb = r.altersvorsorge_hoechstbetrag
        punkt("altersvorsorge", "", s.get("altersvorsorge_summe"), None if hb is None else hb * f)
        if "beschraenkt" in s:
            punkt("sonstige_vorsorge", "", s["sonstige_unwirksam"] + s["beschraenkt"] - s["altersvorsorge"],
                  r.sonstige_vorsorge_hoechstbetrag * f)
        punkt("spenden", "", w.get("spenden"), euro_ab(s["gde"] * r.spenden_hoechstsatz) if "gde" in s else None)
        punkt("soli", "", s.get("festgesetzt"), r.soli["freigrenze"] * f)
        if daten.get("riester"):
            ri = daten["riester"]
            punkt("riester", "", D(str(ri.get("beitraege", 0))) + D(str(ri.get("zulage_sonderausgaben", 0))),
                  r.riester_hoechstbetrag * len(personen))
    else:
        punkt("spenden", "", w.get("spenden"), None)
    punkt("haushaltsnahe", "", w.get("35a_dienstleistungen"), r.p35a_dienstleistung_max / r.p35a_dienstleistung_satz)
    punkt("handwerker", "", w.get("35a_handwerker"), r.p35a_handwerker_max / r.p35a_handwerker_satz)
    if "zumutbare_belastung" in w:
        k = next((a.summe for a in e.abschnitte if a.titel.startswith("Außergewöhnliche")), D("0"))
        punkt("krankheitskosten", "", k, w["zumutbare_belastung"])
    return out


CLUSTER = {   # id: (title, kind, explanation); kind "obergrenze": a cap; "schwelle": counts only above it
    "werbungskosten": ("Werbungskosten", "schwelle",
                       "Werbungskosten je Person; erst über dem Arbeitnehmer-Pauschbetrag wirkt jeder weitere Euro"),
    "fahrt": ("Fahrten zur Arbeit", "obergrenze",
              "Entfernungspauschale gegen den Höchstbetrag; der gilt nur für Wege ohne eigenen Pkw, mit dem Pkw gibt es keine Grenze"),
    "homeoffice": ("Homeoffice", "obergrenze",
                   "Homeoffice-Pauschale (auch wo sie unter den weiteren Werbungskosten erklärt wurde); vor 2020 gab es sie nicht"),
    "altersvorsorge": ("Altersvorsorge", "obergrenze",
                       "Rentenbeiträge (Arbeitnehmer + Arbeitgeber) gegen den Höchstbetrag; darunter wäre Platz für Rürup"),
    "sonstige_vorsorge": ("Sonstige Vorsorge", "obergrenze",
                          "Kranken-, Pflege-, Arbeitslosen- und weitere Versicherungen gegen den Höchstbetrag; "
                          "die Basis-Kranken- und Pflegeversicherung zählt auch darüber"),
    "spenden": ("Spenden", "obergrenze", "Spenden gegen 20 % des Gesamtbetrags der Einkünfte"),
    "haushaltsnahe": ("Haushaltsnahe Dienstleistungen", "obergrenze", "Aufwand gegen den Höchstbetrag (20 % davon, höchstens 4.000 €)"),
    "handwerker": ("Handwerkerleistungen", "obergrenze", "Lohnanteil gegen den Höchstbetrag (20 % davon, höchstens 1.200 €)"),
    "krankheitskosten": ("Krankheitskosten", "schwelle", "wirken erst über der zumutbaren Belastung"),
    "riester": ("Riester", "obergrenze", "Beiträge und Zulage gegen den Höchstbetrag"),
    "sonstige": ("Sonstige Einkünfte (Studien, Umfragen)", "freigrenze",
                 "Einnahmen abzüglich Fahrten, Parken und Kleinausgaben gegen die Freigrenze; darunter steuerfrei, "
                 "ab der Grenze ist alles steuerpflichtig"),
    "soli": ("Solidaritätszuschlag", "schwelle", "festgesetzte Einkommensteuer gegen die Freigrenze; darüber wird Soli fällig"),
}


# ------------------------------------------------------------------ the display part
REGELN = ("grundfreibetrag", "arbeitnehmer_pauschbetrag", "entfernung", "homeoffice_je_tag", "homeoffice_max_tage",
          "altersvorsorge_hoechstbetrag", "altersvorsorge_quote", "sonstige_vorsorge_hoechstbetrag",
          "sonderausgaben_pauschbetrag", "soli", "verpflegung_8h", "verpflegung_24h", "gwg_grenze_netto")


def anzeige(e, daten, yaml: Path, ordner: Path, r) -> dict:
    basis = belege_basis(yaml, daten)
    abschnitte = []
    for ab in e.abschnitte:
        abschnitte.append({
            "titel": ab.titel, "summe": ab.summe, "zeilen": list(ab.zeilen),
            "posten": [{"bezeichnung": b.bezeichnung, "rechnung": b.rechnung, "exakt": b.exakt, "eintrag": b.eintrag,
                        "status": _status(b), "notiz": b.notiz, "kategorie": b.kategorie,
                        "belege": [belegstatus(x, basis, ordner) for x in b.belege]} for b in ab.posten],
        })
    personen = [{"person": "A", "name": (daten.get("steuerpflichtig") or {}).get("name", "")}]
    if daten.get("veranlagung") == "zusammen":
        personen.append({"person": "B", "name": (daten.get("person_b") or {}).get("name", "")})
    return {
        "jahr": e.jahr,
        "veranlagung": daten.get("veranlagung", "einzeln"),
        "personen": personen,
        "zeilen_geprueft": e.zeilen_geprueft,
        "hebel": list(e.simulation.hebel),
        "regeln": {k: r.get(k) for k in REGELN},
        "abschnitte": abschnitte,
        "belege": [dict(stelle=stelle, **belegstatus(x, basis, ordner)) for stelle, x in belege(daten)],
        "cluster": cluster(e, daten, r),
        "ausgaben": [{"bezeichnung": b.bezeichnung, "kategorie": b.kategorie, "rechnung": b.rechnung, "exakt": b.exakt,
                      "status": "offen" if b.offen else "", "notiz": b.notiz,
                      "belege": [belegstatus(x, basis, ordner) for x in b.belege]} for b in e.ausgaben],
        "kategorien": [{"gruppe": g, "kategorie": k, "summe": s, "anzahl": n} for g, k, s, n in nach_kategorie(e)],
        "todos": [{**todo_dict(x), "belege": [belegstatus(b, basis, ordner) for b in x.belege]} for x in todos_sortiert(e.todos)],
        **({"haushalt": _haushalt_anzeige(e.haushalt, basis, ordner)} if e.haushalt else {}),
    }


def _haushalt_anzeige(h, basis: Path, ordner: Path) -> dict:
    from .haushalt import anzeige as haushalt_anzeige
    a = haushalt_anzeige(h)
    for v in a["vermoegen"] + a.get("anwartschaften", []) + a["kredite"]:
        v["belege"] = [belegstatus(x, basis, ordner) for x in v.get("belege") or []]
    for z in a["zeilen"]:
        if z.get("belege"):
            z["belege"] = [belegstatus(x, basis, ordner) for x in z["belege"]]
    return a


# ------------------------------------------------------------------ one block, all blocks
def block(yaml, ordner) -> dict:
    yaml, ordner = Path(yaml), Path(ordner)
    try:
        daten = laden(yaml)
        rechner = Rechner(daten, yaml)
        e = rechner.rechnen()
    except Exception as fehler:                              # one broken return must not hide the others
        return {"fehler": f"{type(fehler).__name__}: {fehler}"}
    g, a = geprueft(e), anzeige(e, daten, yaml, ordner, rechner.r)
    if a.get("haushalt") and (h := haushalt_geprueft(a["haushalt"])):
        g["haushalt"] = {**g["haushalt"], "abgeschlossen": h}
    return {"geprueft": g, "anzeige": a}


def uebergreifend(bloecke: dict) -> dict:
    reihe, punkte, kategorien, todos = [], {cid: [] for cid in CLUSTER}, [], []
    for quelle, b in bloecke.items():
        if "geprueft" not in b:
            continue
        g, a = b["geprueft"], b["anzeige"]
        s = g["simulation"]["werte"]
        zeile = {"quelle": quelle, "jahr": g["jahr"], "veranlagung": a["veranlagung"]}
        if s:
            brutto = s.get("bruttoarbeitslohn", D("0")) + s.get("bruttoarbeitslohn_b", D("0"))
            zeile.update(brutto=brutto, gesamtbetrag=s["gde"], zve=s["zve"], tarif=s["tarif"],
                         festgesetzt=s["festgesetzt"], soli=s["soli"], lohnsteuer=s["lohnsteuer"],
                         erstattung=s["erstattung"], grenzsteuersatz=s["grenzsteuersatz"],
                         durchschnittssteuersatz=(s["festgesetzt"] / s["zve"]).quantize(D("0.0001")) if s["zve"] else D("0"))
        reihe.append(zeile)
        for p in a["cluster"]:
            punkte[p["cluster"]].append({"quelle": quelle, "jahr": g["jahr"], **{k: v for k, v in p.items() if k != "cluster"}})
        for k in a.get("kategorien") or []:
            kategorien.append({"quelle": quelle, "jahr": g["jahr"], **k})
        # every year's todos, and its open items as todos of their own: settle them
        todos += [{"quelle": quelle, "jahr": g["jahr"], "art": "todo", **x} for x in a.get("todos") or []]
        todos += [{"quelle": quelle, "jahr": g["jahr"], "art": "posten", "text": o, "frist": None, "erledigt": None,
                   "bereich": "offener Posten", "notiz": "", "belege": []} for o in g.get("offen") or []]
    reihe.sort(key=lambda z: (z["jahr"], z["quelle"]))
    mit = [z for z in reihe if "erstattung" in z]
    return {
        **_prognose(bloecke),
        "zeitreihe": reihe,
        "summen": {"jahre": len(reihe), "festgesetzt": sum((z["festgesetzt"] for z in mit), D("0")),
                   "erstattung": sum((z["erstattung"] for z in mit), D("0"))},
        "cluster": [{"id": cid, "titel": t, "art": art, "erklaerung": erkl,
                     "punkte": sorted(punkte[cid], key=lambda p: (p["jahr"], p["quelle"], p["person"]))}
                    for cid, (t, art, erkl) in CLUSTER.items() if punkte[cid]],
        "kategorien": sorted(kategorien, key=lambda k: (k["jahr"], k["quelle"], k["gruppe"], k["kategorie"])),
        # open first, by deadline (none last), then by year; whether one is overdue the viewer decides on the day
        "todos": sorted(todos, key=lambda x: (x["erledigt"] is not None, x["frist"] is None, x["frist"] or "",
                                              x["jahr"], x["quelle"])),
        "todo_bald_tage": TODO_BALD_TAGE,
    }


def _prognose(bloecke: dict) -> dict:
    """The forecast of the net worth (taxde/prognose.py), as the newest household that asks for one wants it, from
    the years whose bookings reach December; a year only prepared may ask for it, it does not count."""
    je_jahr, konfig = {}, None
    for b in bloecke.values():
        h = (b.get("anzeige") or {}).get("haushalt")
        if not h:
            continue
        jahr = int(b["anzeige"]["jahr"])
        if h.get("prognose") and (konfig is None or jahr >= konfig[0]):
            konfig = (jahr, h["prognose"])
        ist = h["summen"].get("ist")
        if prognose.zaehlt(jahr, ist):
            je_jahr[jahr] = {"jahr": jahr, "netto": h["summen"]["vermoegen"]["netto"], "ersparnis": ist["ersparnis"]}
    if konfig is None:
        return {}
    return {"prognose": prognose.rechnen([je_jahr[j] for j in sorted(je_jahr)], konfig[1])}


def bauen(ordner, nur=None, alt=None) -> dict:
    """The whole file. `nur`: the YAML paths whose blocks are built anew; every other block is taken from
    `alt` (the file as it was) where it exists there -- so one year can be accepted without the others."""
    ordner = Path(ordner)
    nur = None if nur is None else {schluessel(y, ordner) for y in nur}
    alte = (alt or {}).get("erklaerungen", {})
    bloecke = {}
    for y in finde_yamls(ordner):
        k = schluessel(y, ordner)
        bloecke[k] = alte[k] if nur is not None and k not in nur and k in alte else block(y, ordner)
    weiteres = {**_regelmaessig(ordner, bloecke), **_zugeordnet(ordner, bloecke)}
    # through JSON once, so every block holds the same types whether it was computed or read
    bloecke = lesen(als_json(bloecke))
    return {"format": FORMAT, "erzeugt_von": "PyTaxDE", "erklaerungen": bloecke,
            "uebergreifend": uebergreifend(bloecke), **weiteres}


def _regelmaessig(ordner: Path, bloecke: dict) -> dict:
    """What the folder's file of regular receipts asks for (taxde/regelmaessig.py); every booking in the blocks gets
    the receipts found for it. {} without such a file."""
    from . import regelmaessig as rm
    buchungen = [((b.get("anzeige") or {}).get("haushalt") or {}).get("buchungen") or [] for b in bloecke.values()]
    for liste in buchungen:
        for x in liste:                                      # a block read from the stored file still has the old ones
            x.pop("belege", None)
    try:
        ergebnis = rm.auswerten(ordner)
        if ergebnis is None:
            return {}
        je_buchung, out = rm.belege_je_buchung(ergebnis[0], ordner), lesen(als_json(rm.anzeige(*ergebnis, ordner)))
    except Exception as fehler:                              # must not hide the returns
        return {"regelmaessig": {"fehler": f"{type(fehler).__name__}: {fehler}"}}
    for liste in buchungen:
        rest = {k: list(v) for k, v in je_buchung.items()}
        for x in liste:
            if (gefunden := rest.get(rm.schluessel(x))) and (dateien := gefunden.pop(0)):
                x["belege"] = dateien
    return {"regelmaessig": out}


def _zugeordnet(ordner: Path, bloecke: dict) -> dict:
    """The receipts of single purchases (taxde/belegzuordnung.py), after the regular ones. {} without such a file."""
    from . import belegzuordnung as bz, regelmaessig as rm
    buchungen = [x for b in bloecke.values() for x in ((b.get("anzeige") or {}).get("haushalt") or {}).get("buchungen") or []]
    try:
        ergebnis = bz.zuordnen(ordner, buchungen, lambda p: rm.rel(p, ordner))
    except Exception as fehler:                              # must not hide the returns
        ergebnis = 0, [f"{type(fehler).__name__}: {fehler}"]
    return {} if ergebnis is None else {"belege_zu_buchungen": {"anzahl": ergebnis[0], "befunde": ergebnis[1]}}


def lesen_datei(ordner):
    p = datei(ordner)
    return lesen(p.read_text(encoding="utf-8")) if p.exists() else None


def schreiben(daten: dict, ordner) -> Path:
    ziel = datei(ordner)
    ziel.write_bytes(als_json(daten).encode("utf-8"))
    return ziel


# ------------------------------------------------------------------ the self-test against the file
def vergleichen(ordner, nur=None, frisch=None) -> dict:
    """{key: None (no block stored yet) | "fehler: ..." | [differences]} for every return of the folder,
    or only for the YAML paths in `nur`. Only the checked part is compared."""
    ordner = Path(ordner)
    gespeichert = (lesen_datei(ordner) or {}).get("erklaerungen", {})
    frisch = frisch or bauen(ordner)
    auswahl = None if nur is None else {schluessel(y, ordner) for y in nur}
    out = {}
    for k, b in frisch["erklaerungen"].items():
        if auswahl is not None and k not in auswahl:
            continue
        if "fehler" in b:
            out[k] = "fehler: " + b["fehler"]
        elif k not in gespeichert or "geprueft" not in gespeichert[k]:
            out[k] = None
        else:
            out[k] = unterschiede(gespeichert[k]["geprueft"], b["geprueft"])
    return out
