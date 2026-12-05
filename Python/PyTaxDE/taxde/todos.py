# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""`todos:` -- what is still to be done for a year, for the return or the household beside it.

    todos:
      - {text: "Statement of December: file it", frist: 2027-01-10, bereich: steuer}
      - {text: "Insurance: object to the increase?", frist: 2026-11-20, bereich: versicherung,
         belege: ["../insurance/letter.pdf"]}
      - {text: "Device: private or for work?", bereich: steuer, erledigt: 2026-12-05, notiz: "private"}

`text` is required; `frist` (the deadline) and `erledigt` (the day it was done) are dates, 2026-11-20 or
20.11.2026; `bereich` is a free label (tax, household, insurance ...); `notiz` and `belege` as in any item.
Any other key is an error, so a misspelt `frist` does not silently drop a deadline.

Unlike `hinweise:` (lasting notes) a todo is open until it has an `erledigt:`; an open one whose deadline
has passed is overdue. The todos are shown, never compared: adding or ticking one off changes nothing the
self-test checks, and whether a todo is overdue depends on the day it is looked at, not on the file.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta

from .grenzen import TODO_BALD_TAGE
from .posten import als_liste, datum, tag

FELDER = ("text", "frist", "erledigt", "bereich", "notiz", "belege")


@dataclass
class Todo:
    text: str
    frist: date | None = None
    erledigt: date | None = None
    bereich: str = ""
    notiz: str = ""
    belege: list = field(default_factory=list)

    @property
    def offen(self) -> bool:
        return self.erledigt is None

    def ueberfaellig(self, heute: date) -> bool:
        return self.offen and self.frist is not None and self.frist < heute

    def bald(self, heute: date) -> bool:
        """Open, not overdue, and due within TODO_BALD_TAGE days."""
        return self.offen and self.frist is not None and heute <= self.frist <= heute + timedelta(days=TODO_BALD_TAGE)


def _datum(x, stelle: str):
    if x is None:
        return None
    try:
        return datum(x)
    except ValueError:
        raise ValueError(f"{stelle}: {x!r} ist kein Datum (JJJJ-MM-TT oder TT.MM.JJJJ)") from None


def lesen(liste) -> list:
    """The `todos:` of a return as Todo, checked: a list of entries, each with a `text` and only known keys."""
    if liste is None:
        return []
    if not isinstance(liste, list):
        raise ValueError("todos: eine Liste von Einträgen erwartet")
    out = []
    for i, t in enumerate(liste, 1):
        if isinstance(t, str):
            t = {"text": t}
        if not isinstance(t, dict):
            raise ValueError(f"todos #{i}: ein Eintrag mit text: erwartet, nicht {t!r}")
        unbekannt = sorted(set(t) - set(FELDER))
        if unbekannt:
            raise ValueError(f"todos #{i}: unbekannt {', '.join(unbekannt)} (erlaubt: {', '.join(FELDER)})")
        text = str(t.get("text") or "").strip()
        if not text:
            raise ValueError(f"todos #{i}: text fehlt")
        stelle = f"todos #{i} ({text[:40]})"
        out.append(Todo(text, _datum(t.get("frist"), stelle + " frist"), _datum(t.get("erledigt"), stelle + " erledigt"),
                        str(t.get("bereich") or ""), str(t.get("notiz") or ""), als_liste(t.get("belege"))))
    return out


def sortiert(todos: list) -> list:
    """Open before done; open by deadline (none last), done by the day they were done, latest first; else as written."""
    offen = sorted((t for t in todos if t.offen), key=lambda t: (t.frist is None, t.frist or date.max))
    fertig = sorted((t for t in todos if not t.offen), key=lambda t: t.erledigt, reverse=True)
    return offen + fertig


def als_dict(t: Todo) -> dict:
    return {"text": t.text, "frist": t.frist and t.frist.isoformat(), "erledigt": t.erledigt and t.erledigt.isoformat(),
            "bereich": t.bereich, "notiz": t.notiz, "belege": list(t.belege)}


def zeile(t: Todo, heute: date) -> str:
    """One todo as the command line writes it."""
    if not t.offen:
        zustand = f"erledigt {tag(t.erledigt)}"
    elif t.ueberfaellig(heute):
        zustand = f"ÜBERFÄLLIG seit {tag(t.frist)}"
    elif t.frist:
        zustand = f"bis {tag(t.frist)}" + (" (bald)" if t.bald(heute) else "")
    else:
        zustand = "ohne Frist"
    return f"[{zustand}] " + (f"{t.bereich}: " if t.bereich else "") + t.text + (f" -- {t.notiz}" if t.notiz else "")
