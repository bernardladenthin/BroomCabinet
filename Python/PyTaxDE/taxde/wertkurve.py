# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""What a car is worth by the usual curve of depreciation: from a known value on one day to any other day,
later or earlier. In a household, instead of the amount:

    - {bezeichnung: Auto, typ: fahrzeug, stand: 2026-12-31,
       wertkurve: {erstzulassung: 2015-06-01, datum: 2023-04-01, betrag: 9000}}

or on the command line, with the value at the end of every year and an own estimate or a price beside it:

    python -m taxde.wertkurve 9000 --datum 2023-04-01 --erstzulassung 2015-06-01 --bis 2026-12-31 --vergleich 5000

The loss is a share of what the car is still worth, by its age. The rates are an own summary of published rules
of thumb, not one published table: about a quarter lost in the first year (Allianz, CosmosDirekt, carwow), a fifth
to a quarter of the new price left after ten (CosmosDirekt, FINN, Autohero), a tenth after fifteen
(carVertical; this curve stays a little above it, at an eighth).
For old cars 9 to 14 % a year are plausible, and mileage and condition are not in it: an estimate, not a valuation.
"""
import argparse
import re
from datetime import date
from decimal import ROUND_HALF_UP
from decimal import Decimal as D

from .posten import datum, dec, fmt, tag

KURVE = ((1, D("0.25")), (4, D("0.13")), (8, D("0.11")), (None, D("0.12")))      # up to this age in years: loss per year


def restwert(alter: D) -> D:
    """The share of the new price left at this age in years."""
    rest, von = D(1), 0
    for bis, satz in KURVE:
        jahre = (alter if bis is None else min(alter, D(bis))) - von
        if jahre <= 0:
            break
        rest *= (1 - satz) ** jahre
        von = bis
    return rest


def wert(betrag, am, bis, erstzulassung) -> D:
    """The value on the day `bis` of a car that was worth `betrag` on the day `am`, in whole euros; on that day
    itself the amount as given."""
    am, bis, erstzulassung, betrag = datum(am), datum(bis), datum(erstzulassung), dec(betrag)
    if min(am, bis) < erstzulassung or betrag < 0:
        raise ValueError("Wertkurve: ein Tag vor der Erstzulassung oder ein negativer Betrag")
    if am == bis:
        return betrag
    alt, neu = (restwert(D((t - erstzulassung).days) / D("365.25")) for t in (am, bis))
    return (betrag * neu / alt).quantize(D(1), rounding=ROUND_HALF_UP)


def aus_angabe(x, name: str, bis) -> D:
    """The value by `wertkurve:` of an asset."""
    if not isinstance(x, dict) or set(x) != {"erstzulassung", "datum", "betrag"}:
        raise ValueError(f"haushalt.vermoegen: {name}: wertkurve braucht erstzulassung, datum und betrag")
    try:
        return wert(x["betrag"], x["datum"], bis, x["erstzulassung"])
    except ValueError as e:
        raise ValueError(f"haushalt.vermoegen: {name}: {e}") from None
    except ArithmeticError:
        raise ValueError(f"haushalt.vermoegen: {name}: wertkurve: betrag {x['betrag']!r} ist keine Zahl") from None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m taxde.wertkurve", description="Wert eines Autos nach der üblichen Wertkurve")
    ap.add_argument("betrag", help="bekannter Wert in Euro, z. B. der Kaufpreis")
    ap.add_argument("--datum", required=True, help="Tag, an dem das Auto so viel wert war")
    ap.add_argument("--erstzulassung", required=True)
    ap.add_argument("--bis", default=date.today().isoformat(), help="gesuchter Tag, auch ein früherer (Standard: heute)")
    ap.add_argument("--vergleich", help="eigene Schätzung oder Verkaufspreis am gesuchten Tag")
    a = ap.parse_args(argv)
    try:
        if any(re.search(r"\.\d{3}$", x or "") for x in (a.betrag, a.vergleich)):       # 9.000 would be nine
            raise ArithmeticError
        am, bis, betrag = datum(a.datum), datum(a.bis), dec(a.betrag)
        tage = {am, bis, *(date(j, 12, 31) for j in range(min(am, bis).year, max(am, bis).year) if date(j, 12, 31) > min(am, bis))}
        zeilen = [(t, wert(betrag, am, t, a.erstzulassung)) for t in sorted(tage)]
        vergleich = dec(a.vergleich) if a.vergleich else None
        zurueck = wert(vergleich, bis, am, a.erstzulassung) if a.vergleich else None
    except ValueError as e:
        ap.error(str(e))
    except ArithmeticError:
        ap.error("Beträge als Zahl ohne Tausenderpunkt angeben, z. B. 9000 oder 9000.50")
    for t, w in zeilen:
        print(f"{tag(t)}  {fmt(w):>12} €")
    if vergleich is not None:
        abstand = vergleich - dict(zeilen)[bis]
        print(f"Vergleich am {tag(bis)}: {fmt(vergleich)} €, {fmt(abs(abstand))} € {'weniger' if abstand < 0 else 'mehr'} als die Kurve; "
              f"zurückgerechnet auf den {tag(am)}: {fmt(zurueck)} €")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
