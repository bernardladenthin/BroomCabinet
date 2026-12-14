# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""How well the books are evidenced, in euros, and a sample to look at by hand -- what an auditor asks first.

A bank statement proves that money moved, not what for. So every booking but a transfer between own accounts has the best
of these:

    Beleg      a regular receipt stands for it (taxde/regelmaessig.py), or one it was given (taxde/belegzuordnung.py)
    gefunden   a receipt that some return, value or entry names says its amount and a day near it, and a word or number of
               the booking that hardly any other receipt has
    Vertrag    it belongs to a contract of the plan, whose amount and rhythm are known
    Auszug     nothing but the statement

The same question for what stands in the balance sheet and in a return: where it names receipts with a text, does its
amount stand in there? Of a sum every part is looked for ("4,10 + 3,60 €"), of a share the whole it was taken from
("Betrag × 20 % Anteil"). What is not found need not be wrong, the list says where to look.

THE SAMPLE (`stichprobe`) is drawn by amount, as auditors do: the money is cut into equal steps and the booking each step
falls into is taken. A booking larger than a step is always in, a small one rarely, every euro has the same chance. The
same year gives the same sample.

A receipt that is only a picture has no text and finds nothing by itself.
"""
import random
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from .kontoauszug import pdf_text

STUFEN = ("Beleg", "gefunden", "Vertrag", "Auszug")
TEXT = {".eml", ".txt", ".elfo", ".md"}
VORHER, NACHHER = 45, 21                          # days a receipt may be older or younger than its booking
SELTEN = 0.05                                     # a word that more than this share of the receipts have tells nothing
KEIN_BELEG = re.compile(r"auszug|ums[aä](?:e)?tze|transaktion", re.IGNORECASE)      # a list of bookings is no receipt for one
ANZAHL = 25                                       # bookings in the sample
_BETRAG = re.compile(r"(?<![\d.,])\d{1,3}(?:(?:[.,' ]\d{3})+|\d*)[.,]\d\d(?!\d|\.\d)")
_GANZ = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3})+(?![\d.,]*\d)")                     # 640.000 €
_TAG = re.compile(r"\b(\d{1,2})\.\s?(\d{1,2})\.\s?(20\d\d|\d\d)\b|\b(20\d\d)-?(\d\d)-?(\d\d)\b")
_WORT = re.compile(r"[^\W\d_]{4,}|\d{6,}")


@dataclass
class Beleg:
    datei: str
    betraege: set                                 # in cents
    tage: set
    woerter: set


def _cent(t: str) -> int:
    return int(re.sub(r"\D", "", t))


def _tage(text: str) -> set:
    out = set()
    for m in _TAG.finditer(text):
        t, mo, j, j2, mo2, t2 = m.groups()
        try:
            out.add(date(int(j2 or (j if len(j) == 4 else f"20{j}")), int(mo2 or mo), int(t2 or t)))
        except ValueError:
            pass
    return out


def beleg(datei: str, text: str) -> Beleg:
    alles = f"{text}\n{Path(datei).name}"
    return Beleg(datei, {_cent(m) for m in _BETRAG.findall(text)} | {_cent(m) * 100 for m in _GANZ.findall(text)}, _tage(alles), set(_WORT.findall(alles.lower())))


def _text(pfad: Path) -> str:
    try:
        return pdf_text(pfad) if pfad.suffix.lower() == ".pdf" else pfad.read_text(encoding="utf-8", errors="replace") if pfad.suffix.lower() in TEXT else ""
    except Exception:                             # one broken PDF must not hide the others
        return ""


def _angaben(x):
    """Every block of the data that names receipts."""
    if isinstance(x, dict):
        if isinstance(x.get("belege"), list):
            yield x
        for v in x.values():
            yield from _angaben(v)
    elif isinstance(x, list):
        for v in x:
            yield from _angaben(v)


def dateien(block: dict) -> list:
    """The files a block names: as paths (a booking), or each with its state (an item, a value, a regular receipt)."""
    out = []
    for b in block.get("belege") or []:
        out += [b] if isinstance(b, str) else b.get("dateien") or ([b["datei"]] if "datei" in b else [])
    return out


def belege_lesen(daten: dict, ordner: Path, text=_text) -> dict:
    """{file: Beleg} of every receipt named somewhere that has a text."""
    namen = sorted({d for x in _angaben(daten) for d in dateien(x)})
    texte = {n: text(Path(ordner) / n) for n in namen}
    return {n: beleg(n, t) for n, t in texte.items() if t.strip()}


class Suche:
    def __init__(self, belege: dict):
        self.belege = [b for n, b in belege.items() if not KEIN_BELEG.search(Path(n).name)]
        self.je_betrag = {}
        for b in self.belege:
            for c in b.betraege:
                self.je_betrag.setdefault(c, []).append(b)
        wie_oft = Counter(w for b in self.belege for w in b.woerter)
        grenze = max(SELTEN * len(self.belege), 1)
        self.sagt_nichts = {w for w, n in wie_oft.items() if n > grenze}

    def __call__(self, b: dict) -> str:
        """The receipt that fits a booking best, or ""."""
        tag = date.fromisoformat(b["datum"])
        woerter = set(_WORT.findall(f"{b['text']} {b['zweck']}".lower())) - self.sagt_nichts
        treffer = []
        for x in self.je_betrag.get(_cent(f"{abs(b['betrag']):.2f}"), ()):
            nah = min((abs(t - tag) for t in x.tage if tag - timedelta(VORHER) <= t <= tag + timedelta(NACHHER)), default=None)
            gemeinsam = len(woerter & x.woerter)
            if nah is not None and gemeinsam:
                treffer.append((-gemeinsam, nah, x.datei))
        return min(treffer)[2] if treffer else ""


def buchungen(daten: dict, belege: dict) -> dict:
    """{year: [(booking, level, file or contract)]}, transfers aside. A regular receipt stands for its own booking only."""
    vergeben = {d for block in daten["erklaerungen"].values()
                for b in ((block.get("anzeige") or {}).get("haushalt") or {}).get("buchungen") or [] for d in b.get("belege") or []}
    suche, out = Suche({n: b for n, b in belege.items() if n not in vergeben}), {}
    for block in daten["erklaerungen"].values():
        a = block.get("anzeige") or {}
        for b in (a.get("haushalt") or {}).get("buchungen") or []:
            if b["umbuchung"]:
                continue
            if b.get("belege"):
                wie = ("Beleg", b["belege"][0])
            elif datei := suche(b):
                wie = ("gefunden", datei)
            else:
                wie = ("Vertrag", b["vertrag"]) if b.get("vertrag") else ("Auszug", b["datei"])
            out.setdefault(a["jahr"], []).append((b, *wie))
    return dict(sorted(out.items()))


def quote(liste: list) -> dict:
    """{level: euros}, money in and money out alike."""
    out = dict.fromkeys(STUFEN, 0)
    for b, stufe, _ in liste:
        out[stufe] += abs(b["betrag"])
    return out


def stichprobe(liste: list, anzahl=ANZAHL, saat=0) -> list:
    """Bookings drawn by amount; each once, so there may be fewer than `anzahl`."""
    ganz = sum(abs(b["betrag"]) for b, _, _ in liste)
    if not ganz:
        return []
    schritt = ganz / anzahl
    ziel, bis, out = schritt * type(ganz)(str(random.Random(int(saat)).random())), 0, []
    for x in sorted(liste, key=lambda x: (x[0]["datum"], x[0]["text"], x[0]["betrag"])):
        bis += abs(x[0]["betrag"])
        if bis > ziel:
            out.append(x)
            while bis > ziel:
                ziel += schritt
    return out


def _steht_drin(betrag, rechnung: str, betraege: set) -> bool:
    if _cent(f"{abs(betrag):.2f}") in betraege:
        return True
    if m := re.fullmatch(r"Betrag × (\d+) % Anteil", rechnung):              # the whole, as far as the rounding lets it be known
        teil, prozent = float(abs(betrag)) * 100, int(m[1])
        return prozent > 0 and any(abs(c * prozent / 100 - teil) <= 0.51 for c in betraege)
    teile = [_cent(x) for x in re.findall(r"\d[\d.]*,\d\d", rechnung.split("höchstens")[0])] if "Σ" not in rechnung else []
    return bool(teile) and betraege.issuperset(teile)


def im_beleg(daten: dict, belege: dict) -> list:
    """[(key of the return, name, amount, "drin" | "nicht" | "bild" | "auszug", files)] of values and items that name receipts:
    the amount stands in them or not, they have no text, or they are bank statements only."""
    out = []
    for key, block in daten["erklaerungen"].items():
        a = block.get("anzeige") or {}
        h = a.get("haushalt") or {}
        posten = [(p["bezeichnung"], p["betrag"], p) for p in h.get("vermoegen") or []]
        posten += [(p["bezeichnung"], p["exakt"], p) for s in a.get("abschnitte") or [] for p in s["posten"]]
        for name, betrag, p in posten:
            namen = dateien(p)
            if not namen or not betrag:
                continue
            mit_text = [belege[n] for n in namen if n in belege]
            if all(KEIN_BELEG.search(Path(n).name) for n in namen):
                wie = "auszug"
            elif not mit_text:
                wie = "bild"
            else:
                wie = "drin" if _steht_drin(betrag, p.get("rechnung", ""), set().union(*(b.betraege for b in mit_text))) else "nicht"
            out.append((key, name, betrag, wie, namen))
    return out
