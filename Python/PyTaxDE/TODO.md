<!--
SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>

SPDX-License-Identifier: Apache-2.0
-->

# PyTaxDE -- open points

Larger clean-ups that a review of the household, statement and securities modules found but did not do, because
each changes behaviour or reaches well beyond that change.

## Securities (`taxde/wertpapiere.py`)

- [ ] `wertpapiere:` as a list of depots: FIFO runs per depot and the loss pots per bank, so two depots at two
      banks cannot be described today (one shared FIFO, one certificate).
- [ ] A cancellation (`storno`) only sorts and adds its amount to the income; it should name and reverse the
      business it cancels (a cancelled purchase leaves FIFO).
- [ ] Every year of a run reads and parses every note again (FIFO needs them all): parse once per run, keep only
      the per-year filters.

## Loans (`taxde/haushalt.py`)

- [ ] One explicit way to split a booking into interest and repayment (`aufteilung: buchung | plan | tilgung`)
      instead of the special case "no `buchung:` and `zinssatz: 0` repays in full"; and a rule for a special
      repayment that is both booked and listed under `sondertilgungen:`.
- [ ] `_kredit` is long: split into reading the bookings, the rate of interest and the projection.
- [ ] `art: tilgung` together with `kredit:` on one contract counts the repayment twice: reject the pair.

## Statements and contracts (`taxde/kontoauszug.py`)

- [ ] "No booking for a while" only for monthly contracts: one rule from the cycle for every contract.
- [ ] Amounts in German notation only (`1.234,56`); a `zahlenformat:` for statements that write `1,234.56`.
- [ ] A text cache for PDFs on disk, so each run does not extract every statement again.
- [ ] One resolver for receipt names (`kontoauszug.dateien`, `rechner.belege_pruefen`, `gesamt.belegstatus`
      resolve them in three ways).

## Viewer and output

- [ ] The viewer re-derives what Python knows (a contract that fits its bookings ignores `schwankt`, a stale
      date, sums per group): send these from `haushalt.anzeige()`.
- [ ] Charts and tables are not disposed when the year changes; resize redraws without throttling.
- [ ] Every year's display carries all its bookings into the stored JSON; keep them for the live viewer only.
- [ ] One check for unknown keys (contracts, loans, rules, the block; reserves have none yet).
