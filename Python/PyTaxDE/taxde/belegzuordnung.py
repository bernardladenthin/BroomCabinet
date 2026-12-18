# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""Which receipt belongs to which booking: the single purchases, beside the regular receipts (taxde/regelmaessig.py).

One file beside the returns, `Belege zu Buchungen.yaml`, holds for all years:

    belege_ordner: "../.."          # optional: the folder the receipts are relative to (default: this file's)
    belege_zu_buchungen:
      - {datum: 2026-03-04, betrag: -49.90, beleg: "Rechnungen/20260302 Lampe"}      # a folder: every file in it
      - {datum: 2026-03-09, betrag: -12.00, konto: Giro, text: "Markt", beleg: ["a.pdf", "b.jpg"]}

Day and amount name the booking, `konto` and `text` (a regular expression on text and purpose) where several share them.
An entry that fits no booking or more than one, or whose receipt is not there, is a finding: what is written here is
certain or it is not written. The booking then shows its receipts in the viewer, in `--belegquote` and in `--z3`.
"""
import re
from pathlib import Path

from . import zipinhalt
from .posten import als_liste, cent, datum, muster

DATEI = "Belege zu Buchungen.yaml"
SCHLUESSEL = {"datum", "betrag", "konto", "text", "beleg", "notiz"}
NICHT = {"desktop.ini", "thumbs.db", ".ds_store"}


def datei(ordner) -> Path:
    from .gesamt import datei as gesamt_datei
    return gesamt_datei(ordner).with_name(DATEI)


def _dateien(basis: Path, name: str) -> list:
    p = basis / name
    if p.is_dir():
        return sorted(x for x in p.rglob("*") if x.is_file() and x.name.lower() not in NICHT)
    return [p] if p.is_file() else zipinhalt.mitglieder(p)


def zuordnen(ordner, buchungen: list, rel):
    """(number of entries, findings), or None without such a file. Every booking (as the viewer's data has it) that an entry
    names gets its files appended under `belege`; `rel`: a path -> how the data name it."""
    from .rechner import laden
    pfad = datei(ordner)
    if not pfad.exists():
        return None
    d = laden(pfad) or {}
    if unbekannt := set(d) - {"belege_ordner", "belege_zu_buchungen"}:
        return 0, [f"unbekannte Angabe {', '.join(sorted(unbekannt))}"]
    basis = (pfad.parent / str(d.get("belege_ordner") or ".")).resolve()
    je, befunde, gesehen = {}, [], set()
    for b in buchungen:
        if not b["umbuchung"]:
            je.setdefault((b["datum"], cent(str(b["betrag"]))), []).append(b)
    liste = d.get("belege_zu_buchungen") or []
    for e in liste:
        if fehler := _pruefen(e):
            befunde.append(f"{e}: {fehler}")
            continue
        tag = datum(e["datum"]).isoformat()
        name = f"{tag[8:]}.{tag[5:7]}.{tag[:4]}, {e['betrag']} €"
        r = muster(e["text"], name, re.IGNORECASE) if e.get("text") else None
        passt = [b for b in je.get((tag, cent(str(e["betrag"]))), ()) if e.get("konto") in (None, b["konto"])
                 and (r is None or r.search(f"{b['text']} {b['zweck']}"))]
        if len(passt) != 1:
            befunde.append(f"{name}: {'keine Buchung' if not passt else f'{len(passt)} Buchungen, konto: oder text: dazu'}")
            continue
        if id(passt[0]) in gesehen:
            befunde.append(f"{name}: dieselbe Buchung doppelt (mehrere Belege in eine Liste)")
            continue
        gesehen.add(id(passt[0]))
        for beleg in als_liste(e["beleg"]):
            gefunden = [rel(x) for x in _dateien(basis, str(beleg))]
            if not gefunden:
                befunde.append(f"{name}: {beleg} nicht gefunden")
            alt = passt[0].get("belege") or []
            if neu := [x for x in gefunden if x not in alt]:
                passt[0]["belege"] = alt + neu
    return len(liste), befunde


def _pruefen(e) -> str:
    if not isinstance(e, dict):
        return "muss ein Block sein"
    if unbekannt := set(e) - SCHLUESSEL:
        return f"unbekannte Angabe {', '.join(sorted(unbekannt))}"
    fehlt = [k for k in ("datum", "betrag", "beleg") if not e.get(k)]
    return f"{', '.join(fehlt)} fehlt" if fehlt else ""
