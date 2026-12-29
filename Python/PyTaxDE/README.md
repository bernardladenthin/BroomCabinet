<!--
SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>

SPDX-License-Identifier: Apache-2.0
-->

# PyTaxDE — a German income tax return as data, and the tax office's calculation replayed

A German employee's tax return is mostly bookkeeping: every receipt becomes a line in a form, and
next year nobody remembers how a number came about. Here each return is **one YAML file** — every
item with its calculation, its receipts and a comment on where it came from — and the library works
out what goes into which line of ELSTER. It then replays the tax office's calculation step by step,
the way an assessment notice (Bescheid) shows it, down to the refund or back payment. Checked
against nine real notices — 2017 to 2020, 2021 to 2023 (joint assessments), 2024 and 2025 — it met
every one of their 21, 21, 21, 20, 29, 31, 32, 20 and 24 figures to the euro. A second household's notices
2018 to 2024 -- a couple with two children, Elterngeld, church tax, joint and separate assessments -- are met
in every one of their 29 to 39 figures, to the cent where the notice has cents.

During the year the same file answers the more useful question: **where is something left?** —
allowances not used yet, a cap already reached, what one more euro of expenses is worth.

| | |
|---|---|
| `pytaxde.py` | the command line |
| `taxde/steuerjahre.yaml` | **the rules per tax year**: tariff (§ 32a EStG), solidarity surcharge, VAT, flat rates, caps, form line numbers. No personal data; every year a complete block of its own |
| `taxde/rechner.py` | reads a return and computes the ELSTER entries: Anlage N (also business trips and meal allowances), Anlage SO, Anlage V, donations, § 35a, Vorsorgeaufwand, medical costs — for one person or a jointly assessed couple |
| `taxde/simulation.py` | the tax office's calculation (splitting tariff, Riester with its Günstigerprüfung, hardship allowance § 46), the comparison with a notice, and the levers |
| `taxde/ergebnis.py` | what a result holds and how two results differ: the core of the self-test |
| `taxde/gesamt.py` | all returns of a folder in one `Steuererklärungen.json`: the self-test's snapshot and the viewer's data |
| `taxde/viewer.html` | the viewer: one page, no library, opens a `Steuererklärungen.json` |
| `taxde/anzeige.py` | `--anzeigen`: serves the viewer on 127.0.0.1 with the data fresh from the YAML files and the receipts linked |
| `taxde/posten.py` | the forms an item can take (fixed, monthly, count × price, telecom 20 %, commute, ...) |
| `taxde/arbeitstage.py` | working days in Berlin, to check office and home-office days |
| `taxde/regelmaessig.py` | `--regelmaessig`: receipts and debits that have to come again and again, and which are missing |
| `taxde/belegzuordnung.py` | `Belege zu Buchungen.yaml`: which receipt belongs to which single purchase |
| `taxde/zipinhalt.py` | a receipt inside a zip archive, found, checked and served without unpacking it |
| `taxde/buchfuehrung.py` | the households of all years as one set of double-entry books |
| `taxde/wertkurve.py` | what a car is worth by the usual curve of depreciation, forwards and backwards |
| `taxde/prognose.py` | `prognose:` of a household: the net worth carried on in straight lines, for the viewer only |
| `taxde/gegenrechnung.py`, `gettsim_lauf.py` | `--gegenrechnung`: rules, tariff and returns against GETTSIM, a program by other authors |
| `taxde/amtlich.py` | `--amtlich`: the tax office's calculation, read from ELSTER's PDF files, against the return |
| `taxde/export_z3.py` | `--z3`: the books and returns as tables with `index.xml`, as a tax auditor takes them over |
| `taxde/export_saft.py` | `--saft`: the books in the OECD's Standard Audit File - Tax 2.0, one XML file per year |
| `taxde/standards.py`, `jahresbuch.py`, `export_fec.py`, `export_hledger.py`, `export_datev.py`, `export_aicpa.py`, `export_iso21378.py`, `export_jpk.py` | `--standard`: the books in six more formats, checked by the programs and schemas of others |
| `taxde/downloads.py` | the books in every format as a download in the viewer: a file, or a ZIP of several |
| `taxde/belegquote.py` | `--belegquote`: how much of the money a receipt stands for, and a sample drawn by amount |
| `taxde/fehlerprobe.py`, `auffaellig.py` | `--fehlerprobe`: plants errors and counts what finds them; bookings sorted differently from the payee's others or than other years' rules would, or by a word inside another |
| `taxde/geschaeftsbericht.py` | `--bericht 2026`: an annual report from these two exports and a template (`geschaeftsbericht.vorlage.html`) |
| `taxde/inline_xbrl.py` | the figures of that report as Inline XBRL, so that Arelle can check the page itself |
| `taxde/export.py`, `export_beancount.py`, `export_xbrl.py` | `--export`: these books as Beancount and XBRL, and the programs that check them |
| `taxde/verweise.py` | `--verweise`: every link and every path of the Markdown note beside a return exists |
| `example/` | three **fictitious** returns with randomly drawn amounts, and their accepted result `Steuererklärungen.json` |
| `taxde_test.py` | the rules one by one, every expected figure worked out in a comment |
| `examples_test.py` | the three examples end to end, against a calculation by hand made without this library |
| `familie_test.py` | children, Progressionsvorbehalt, church tax, spouses assessed separately, capital income: fictitious figures, worked out by hand |
| `haushalt_test.py`, `wertpapiere_test.py`, `todos_test.py`, `prognose_test.py`, `regelmaessig_test.py`, `belegzuordnung_test.py`, `export_test.py`, `geschaeftsbericht_test.py` | the household with its accounts, securities, todos, regular receipts and exported books: fictitious contracts, statements and files |
| `amtlich_test.py` | ELSTER's documents in invented texts, line by line |
| `zipinhalt_test.py` | receipts inside a zip archive: found, given to a booking, checked and served |
| `export_z3_test.py` | the tables for a tax audit, read back by their `index.xml` |
| `export_saft_test.py` | the same books as SAF-T, read back; planted errors |
| `standards_test.py` | the same books in the six formats of `--standard`, read back; planted errors, also for the programs of others if they are there |
| `belegquote_test.py` | receipts found by amount, day and word; the sample |
| `fehlerprobe_test.py` | planted errors, unusual categories, the household's part of the self-test |
| `gegenrechnung_test.py` | the comparison with GETTSIM, and GETTSIM itself if it is installed |
| `privacy_test.py` | refuses drive letters, home directories, e-mail addresses, tax numbers, tax IDs and IBANs in this project; given the folder of your real returns, also every word and number of them |

Needs PyYAML (`requirements.txt`); everything else is the standard library. `--help` and the tests'
imports work without it.

    python pytaxde.py "Steuererklärung 2025.yaml"              entries per form and line, simulation, levers
    python pytaxde.py "Steuererklärung 2025.yaml" --details    with the calculation of every item
    python pytaxde.py "Steuererklärung 2025.yaml" --belege     every receipt exists, and no file is named only in a comment
    python pytaxde.py "Steuererklärung 2025.yaml" --pruefen    self-test: exit status 0 same, 1 different, 2 not stored yet
    python pytaxde.py "Steuererklärung 2025.yaml" --json       accept its result into Steuererklärungen.json
    python pytaxde.py "Steuererklärung 2025.yaml" --verweise   its note (Steuererklärung 2025.md): every link and path exists

    python pytaxde.py example                                  a folder: one line per return
    python pytaxde.py example --pruefen [--jahr 2025]          the self-test of all returns, or of some years
    python pytaxde.py example --json [--jahr 2025]             write Steuererklärungen.json, or only those years' blocks
    python pytaxde.py <folder> --regelmaessig [--details]      regular receipts and bookings that are missing
    python pytaxde.py example --export                         the household's books as Beancount and XBRL, checked
    python pytaxde.py example --export --nur-pruefen           the same, checked only: no file is written (also --bericht, --alles)
    python pytaxde.py example --gegenrechnung                  the tax worked out again by GETTSIM, if installed
    python pytaxde.py example --belegquote 10                  what share of the money has a receipt, and a sample to look at
    python pytaxde.py example --fehlerprobe                    plants errors in memory: which of them do the checks find?
    python pytaxde.py example --verweise                       the notes (*.md) beside the returns: links and paths
    python pytaxde.py example --anzeigen                       the viewer in the browser
    python pytaxde.py example --alles [--json] [--mit-tests] [--anzeigen]
                                                               all checks at once, exit status 0 only if all pass

    python -m taxde.wertkurve 9000 --datum 2023-04-01 --erstzulassung 2015-06-01
                                                               what a car is worth today by the usual curve

**German on purpose.** Keys, identifiers and output use the words of the forms (Werbungskosten,
Anlage N, Zeile 62), because that is what has to be found again in ELSTER. The documentation is
English.

## A return is a YAML file

```yaml
jahr: 2025
lohnsteuerbescheinigungen:
  - {arbeitgeber: Beispiel GmbH, von: 2025-01-01, bis: 2025-12-31, brutto: 41110.15, lohnsteuer: 5294.36}
arbeit:
  - {arbeitgeber: Beispiel GmbH, von: 2025-01-01, bis: 2025-12-31, km: 33,
     buero_tage: 60, homeoffice_tage: 80, urlaub: 22, krank: 5}
werbungskosten:
  arbeitsmittel:
    - {bezeichnung: "Drucker, beruflicher Anteil", betrag: 129.90, anteil: 0.5}
  weitere:
    - {bezeichnung: "Internet Festnetz", art: telekom, monatlich: 39.47, monate: 12}
    - bezeichnung: "Fachzeitschrift, Jahresabo"
      betrag: 89.40
      belege: ["Belege/Rechnung Fachzeitschrift.pdf"]   # relative to the YAML file (or belege_ordner:), * allowed
spenden:
  - {bezeichnung: "Tierschutzverein", monatlich: 27, monate: 12}
  - {bezeichnung: "Spende", offen: true, notiz: "Zuwendungsbestätigung fehlt"}
```

YAML and not JSON because of the comments: where a number came from — a receipt, a bank statement,
a note — is written right next to it, for a person and for an agent reading the file later. A *file*,
though, goes into a `belege:` list (anywhere in the file; a top-level `quellen: {belege: [...]}` holds
what belongs to the whole return), because there `--belege` checks that it exists. A file name that
appears only in a comment is reported, so a reference cannot quietly go stale.
`example/` shows every section; `taxde/posten.py` lists the forms of an item.

**Days at work: totals or a calendar.** An `arbeit` entry gives its days as totals (`buero_tage`,
`homeoffice_tage`, `urlaub`, `krank`), or as a `kalender` per ISO calendar week, Monday to Sunday,
from which the totals are counted -- for the commuting allowance (Anlage N lines 28/29) and the
home-office allowance alike:

```yaml
    kalender:          # A office, H home office, U leave, K sick, F free
      14: [H, A, A, A, F, F, F]     # 30.03.-05.04.2026, Good Friday on 03.04.
      15: [F, A, A, A, H, F, F]     # Easter Monday on 06.04.
      16: "H A A A H F F"           # a string works too
```

Days outside the entry's `von`/`bis` are ignored, so a week reaching into the previous year or past
the end of a job is written as it is, and each employer has its own calendar. A working day without
an entry, a working day marked free, or office or home office on a weekend or a Berlin public holiday
gives a hint. Leave and sickness count on working days only. An entry has either totals or a
calendar, not both.

**Paid studies (Anlage SO).** For a clinical study or a similar paid participation, a `studie`
block states the visits, and the expenses are computed from them: the trips by the
commuting-allowance tiers per way (there and back by default), parking tickets one by one or per
visit, and a flat amount of small expenses per visit. Further items go under `werbungskosten` as usual.

```yaml
sonstige_einkuenfte:
  - bezeichnung: "Probandenhonorar Studie X"
    einnahmen: 1200
    studie:
      termine: 12                 # the number of visits, or the list of their dates
      ort: Klinik
      km: 35                      # one way
      parken: [4.50, 6.00]        # or parken_je_termin: 5
      kleinausgaben_je_termin: 5
```

Such income (§ 22 Nr. 3 EStG) has a Freigrenze of 256 € a year: below it, all is tax-free; from it
on, all is taxed. A hint says when the result is below it or just above it (with the extra expenses
that would bring it below), and a loss is not set off against other income. The viewer shows the
income per year against that limit, split into the taxable part, trips, parking and small expenses.
The limit is counted for the return as a whole, not per spouse.

**Rules of the calculation.** Expenses are rounded up to whole euros per item, income down — as a
return filed by hand would be. The insurance figures of a wage tax certificate keep their cents in
the YAML; the simulation rounds them the way the notice does: own contributions up, the employer's
share, tax-free subsidies, refunds and the reduction for sick pay (per person) down, the deductible
share of pension contributions (84 % in 2017, 86 % in 2018, 88 % in 2019, 90 % in 2020, 92 % in 2021, 94 % in 2022) up, and the wage tax withheld
summed and then rounded up (two notices: per certificate would be a euro too much). The reasonable burden is
whole euros, rounded down. An item marked `offen: true` does not count; it is listed under
"Offen" with its note, so a return in progress shows what is missing. An item the tax office did not
recognise stays in the file as filed, marked `nicht_anerkannt: "reason"`: it does not count either, is
reported with its reason, and the simulation meets the notice. Work equipment above the limit
for immediate deduction (952 € gross) is open until its depreciation for the year is entered with
`afa: true`.

**Notes and todos.** `hinweise:` are lasting notes, printed with every run. What is still to be done for the
year -- for the return or the household beside it -- goes into `todos:`:

```yaml
todos:
  - {text: "Lohnsteuerbescheinigung eintragen", frist: 2027-03-01, bereich: steuer}
  - {text: "Hausratversicherung: Angebote vergleichen", bereich: versicherung}
  - {text: "Kontoauszug Oktober ablegen", bereich: haushalt, erledigt: 2026-11-05}
```

`text` is required; `frist` and `erledigt` are dates (2027-03-01 or 01.03.2027), `bereich` a free label,
`notiz` and `belege` as in any item; any other key is an error. A todo is open until it has `erledigt:`. The
output lists the open ones by deadline, an overdue one marked (`--details` adds the done ones), `--alles` sums
them up per return; the viewer shows the open todos of every year, and every open item as a todo of its own, at
the top of "Überblick", overdue and due-soon ones marked (`TODO_BALD_TAGE` in `taxde/grenzen.py`). Todos are
shown, never compared: ticking one off changes nothing the self-test checks.

**Kept, but not claimed; and spending beside the return.** Instead of commenting an item out, mark it
`ansetzen: false` with a `grund:` -- returned and refunded, paid by someone else, private after all. It stays
machine-checked (its amount is computed, its receipts must exist), does not count, and is listed under "Nicht
angesetzt". Spending that has nothing to do with the return goes into a section of its own, each item with a
free `kategorie`:

```yaml
werbungskosten:
  arbeitsmittel:
    - {bezeichnung: "Headset", betrag: 79.90, ansetzen: false, grund: "privat genutzt", kategorie: technik}
ausgaben:                      # outside the return: never reaches the tax, evaluated by category
  - {bezeichnung: "Konzertkarten", betrag: 89.00, kategorie: freizeit}
  - {bezeichnung: "Streaming-Abo", monatlich: 12.49, monate: 12, kategorie: unterhaltung}
```

Amounts are written as in any section and kept exact to the cent; `offen: true` works there too. The output
sums `ausgaben:` per category, `--details` adds all money of the year by category -- what counts (by the item's
`kategorie`, else its section), what is not claimed, what lies outside -- and the viewer charts it per year
(tab "Kategorien"). In the self-test file the spending is a sum per category, so a changed amount shows. Office days, home-office days, holidays and sick days are checked against the working
days of the period.

**Children, benefits, church tax.** For a family the return says, besides:

```yaml
kinder:                        # §§ 31, 32 (6): allowances per child against the Kindergeld, checked child by child
  - name: Kind A
    geburt: 2019-05-01         # counts from the month of birth; `monate:` where a notice counted differently
    freibetrag: halb           # voll (default for a joint assessment) or halb
    betreuungskosten:          # § 10 (1) no. 5: 2/3, from 2025 80 %, capped per child
      - {bezeichnung: Kita, monatlich: 120, monate: 12}
lohnersatz:                    # § 32b: Elterngeld, Krankengeld ... raise the rate on the rest (also in person_b)
  - {bezeichnung: Elterngeld, betrag: 9000}
kirchensteuer:                 # assessed on the tax with all children's allowances; a Sonderausgabe when paid
  satz: 0.09
  person: B                    # A, B or beide: in a joint assessment the member's share only
  erstattet: 120               # refunded in the year: off the Sonderausgabe, above it added to the income
kapitalertraege: {ertraege: 600, kapitalertragsteuer: 150, soli: 8.25}   # within the saver's allowance it comes back
sonstige_belastungen:          # § 33 besides medical costs (a stay at a spa, care), against the same reasonable burden
  - {bezeichnung: Kur, betrag: 220}
```

The church tax withheld goes into a wage tax certificate as `kirchensteuer:`. Older notices show the health
insurance already reduced for sick pay; `kv_kuerzung: 0` in `vorsorge.lohnsteuerbescheinigung` says so.

## The tax office's calculation, and the levers

With the wage tax certificate (`brutto`, `lohnsteuer`) and its insurance figures
(`vorsorge.lohnsteuerbescheinigung`) the simulation runs the notice's steps: Gesamtbetrag der
Einkünfte, capped and uncapped Sonderausgaben, extraordinary burdens, taxable income (zvE), tariff,
§ 35a, solidarity surcharge, and the difference to the wage tax withheld. During the year, an
estimate projected from a payslip is enough.

Once the notice is there, copy the figures of its calculation ("Berechnung des Finanzamts", the PDF
ELSTER shows with it) into a `bescheid:` block — up to 24 of them, from `bruttoarbeitslohn` through
`werbungskosten`, `kranken_pflege_basis` and `zu_versteuerndes_einkommen` to `erstattung`
(`BESCHEID_FELDER` in `taxde/simulation.py` lists them; a misspelt key is reported, not ignored).
Each one is compared on every run, so a mistake shows at the step where it happens, not only in
the refund.

`--amtlich` does it without copying: ELSTER hands the tax office's own calculation out as a PDF with text, before sending
("Steuerberechnung") and with the notice ("Bescheiddaten", "Berechnung des Finanzamts", "Vergleich"). Name these files under
`bescheid: belege:`, and some 15 to 35 lines of each are read and compared with the simulation and with what was typed in;
`--alles` does so too. Before filing, hand it the file itself: `--amtlich Steuerberechnung.pdf`. That is the tax
administration's program as the judge, without a registration: the program itself (ERiC) and the format of the returns
are given to registered makers of software only, so nothing here sends or validates a return.

The levers it reports, for example:

- **insurance without effect** — once health and care insurance exceed the 1,900 € cap, further
  insurance (unemployment, liability, disability) changes nothing;
- **room for a Rürup pension** below the cap, and what 1,000 € of it would save at the marginal rate;
- **the marginal rate** itself: what one more euro of expenses or donations is worth;
- **expenses below the employee allowance** of 1,230 €, and how much more it takes to matter;
- **home office versus office day**: which of the two a day is worth more as;
- **§ 35a** room for household services and craftsmen (a reduction of the tax itself);
- **medical costs below the reasonable burden**.

## The rules per year

`taxde/steuerjahre.yaml` holds one complete block per year, keyed by the year. **No inheritance**:
what rarely changes is repeated anyway, because "rarely" is not "never" (VAT changed in 2020). A new
year is the previous block copied and corrected; `taxde_test.py` refuses a year whose keys differ and
a tariff that jumps at a zone border, which is how a mistyped coefficient shows. Another file can
be used with the environment variable `PYTAXDE_STEUERJAHRE`.

2017 to 2025 are checked against real notices. 2026 is entered from the law and agrees with GETTSIM (below), but no
notice has confirmed it yet, and its form line numbers are 2025's.

## The self-test: all results in one file

The YAML files are the truth. What the program computes from them goes into **one**
`Steuererklärungen.json` per folder (`taxde/gesamt.py`), a block per return, keyed by the YAML's path:
the folder's YAML files and those one level below, each with a `jahr:`. A block has two parts:

| | |
|---|---|
| `geprueft` | what the self-test compares: the ELSTER entries by form and field, the key figures, every step of the simulation, the comparison with the notice, every item with its amount and status, what is open; of a household whose year is complete (bookings until its last two days) the sums per category, the balances and values |
| `anzeige` | what the viewer shows besides: the levers, the year's rules, the calculation of every item, the receipts with the files they name, the clusters below -- rewritten on every write, never compared |

From then on **every run compares** with the stored block and says `gleich`, or what is different, path
by path:

    beispiel-2025-jobwechsel.yaml: Bescheid 12 von 17 getroffen · 26 Unterschiede zu Steuererklärungen.json
      geändert  werte › spenden: 426 → 526
      neu       offen › Sonderausgaben: Spenden und Mitgliedsbeiträge: Neue Spende

That makes every return its own test. A change to a YAML shows exactly where it lands; a change to
this library shows at once whether it moved a number of a return already filed. For a filed year
together with its `bescheid:` block it is the strongest test there is: `--pruefen` exits 0 only when
the result is unchanged and every figure of the notice is met. `--jahr` checks or accepts some years
and leaves the others' blocks as they were; a return that cannot be computed shows its error and does
not hide the others. Levers and timestamps stay out of the compared part, so an unchanged result is an
unchanged file.

## A second opinion: GETTSIM

The self-test shows that a result has not changed, a notice comes months after the return. `--gegenrechnung` asks somebody
else: [GETTSIM](https://github.com/ttsim-dev/gettsim), the tax and transfer simulator German research institutes keep, works the
same year out with code of its own (`taxde/gegenrechnung.py`). Compared are

- **the rules**: the allowances and caps of `taxde/steuerjahre.yaml`, every year;
- **the tariff**: income tax and solidarity surcharge for 40,000 amounts, evenly over the range and around every border of
  a zone, basic tariff and splitting;
- **the returns**: from the wage over income and insurance to the taxable income and the tax.

Differences that only rounding makes are allowed (a notice rounds every contribution by itself, GETTSIM their sum); any other
is named, and the exit status is 1. `--alles` runs it too. GETTSIM does not know the single expenses, donations, medical costs,
§ 35a or Riester: these are taken over, not checked, and so are the halved assessments of § 26a.

It is optional and not part of PyTaxDE: 350 MB, under the AGPL, run as a program of its own in an environment of its own.
Without it one line says so and everything else works.

    python -m venv <folder>
    <folder>/Scripts/pip install gettsim                              (bin/ instead of Scripts/ on Linux)
    set PYTAXDE_GETTSIM=<folder>/Scripts

## How good are the checks? Planted errors

A check that is always green proves nothing. `--fehlerprobe` plants 1,000 errors, one at a time, into a copy of the folder's
data in memory -- digits swapped, a booking missing, twice, with the wrong sign or on the wrong account, a wrong category, a
value or an item of a return typed wrong, a wrong figure in the rules of a year -- and counts who notices (`taxde/fehlerprobe.py`):

| | |
|---|---|
| sofort | a run fails, even if the error was there from the start: balances, the notice, GETTSIM |
| Hinweis | the booking is named as sorted differently from the payee's others or than the other years' rules would (`taxde/auffaellig.py`), the run does not fail; a rule with its `betrag:` or `bewusst: true` settles it |
| Selbsttest | only the comparison with `Steuererklärungen.json` shows it: errors that slip in after the data were accepted |
| nicht | a blind spot |

Errors that change no result are not counted, there is nothing to find. The same data give the same table. It takes some
minutes and is no part of `--alles`: it tests the checks, not the returns.

## What is evidenced? Receipts and a sample

A bank statement proves that money moved, not what for. `--belegquote` asks as an auditor does (`taxde/belegquote.py`): what
share of the money has a receipt of its own, a regular one or one that `Belege zu Buchungen.yaml` gives it (a list of day,
amount and receipt, checked in every run), a receipt that says its amount, a day near it and a rare word of the
booking, only a known contract, or nothing but the statement -- per year, and for the last one where most of the money without a
receipt went. For the items and values that name receipts it looks whether the amount stands in them: the parts of a sum, the
whole of a share. And it draws a sample by amount, where every euro has the same chance, to be looked at by hand; the same year
gives the same one. Reading hundreds of PDF files takes a minute or two.

## The viewer: every year, every item, every cap

`taxde/viewer.html` is one page that loads nothing from outside: its charts are drawn by
[Apache ECharts](https://echarts.apache.org/) 6.1.0 (`taxde/echarts.min.js`, Apache-2.0 with parts of d3.js
under BSD-3-Clause), its larger tables -- sortable, a filter under every column head, grouped with a sum per
group, exported as CSV -- by [Tabulator](https://tabulator.info/) 6.7.1 (`taxde/tabulator.min.js` and `.css`,
MIT). Both are kept unchanged beside the page; licence, source and checksum in their `.license` files. It
shows a `Steuererklärungen.json`:

- **Überblick**: the open todos of every year, overdue ones first; income, taxable income and tax over the
  years, the refund of every year, the average and the marginal tax rate;
- **Grenzen**: for every cluster -- Werbungskosten (stacked: commute, home office, work equipment,
  training, business trips, further), commute, home office, pension, other insurance, donations,
  household services, craftsmen, medical costs, Riester, solidarity surcharge -- the value of every year
  as a bar against **that year's cap as a red line** (dashed where it is a threshold from which the
  cost counts), so it shows what is used up and what is not;
- **Erklärungen**: every return to unfold, down to each item with its calculation and its receipts;
- **Posten**: every item of every year, searchable; **Belege**: every receipt and its files;
- **Haushalt**: per year (a button each) the household block below -- spending and wealth building per
  month as rings beside a ranked list, the debits of the statements by group, month by month, wealth and
  debts by kind, every loan's balance to its end, then the contracts with their bookings, plan against
  actual per category, the statements with their balances, the exemption orders and the findings;
- **Kategorien**: per year (a button each) how its money splits by `kategorie`, every category to unfold.

Two ways to open it, and the page is never copied (the chart library is served beside it):

- `python pytaxde.py <folder> --anzeigen` serves it on 127.0.0.1 (nobody else can reach it) with the
  data computed from the YAML files on every reload -- nothing is written -- and the receipts as links;
  only files a `belege:` list names can be fetched, by number;
- or open `viewer.html` from disk and drop a `Steuererklärungen.json` on it; everything shows, except
  the links (a page from disk may not open other files).

Any web server can carry a copy: `viewer.html`, the libraries beside it and the data as `daten.json`. A `stand`
(an ISO date and time) at the top of that file is shown in place of "fresh from the YAML files". Such a copy
holds every number of the returns: only behind HTTPS and a login.

An item that belongs to another cluster than its section's -- a home-office allowance filed among the
further expenses, as it had to be until 2022 -- says so with `kategorie: homeoffice`. Any other `kategorie`
is a free label for the tab "Kategorien": every year's money by category, in the return or beside it.

## The household beside the return

A block `haushalt:` in the same YAML file keeps the year's whole household next to its return, so one
file is the truth for the year and the two can be checked against each other (`taxde/haushalt.py`,
`taxde/kontoauszug.py`; the 2026 example shows every part):

```yaml
haushalt:
  vertraege:                     # recurring payments: income positive, spending negative
    - {bezeichnung: Miete, betrag: -912.00, zyklus: monatlich, kategorie: miete, erkennen: "Hausverwaltung"}
    - {bezeichnung: Bausparvertrag, betrag: -50, kategorie: bausparen, art: sparen, erkennen: "Bausparkasse"}
    - {bezeichnung: Autokredit, betrag: -214.73, kategorie: kredit, kredit: Autokredit, erkennen: "Autobank"}
    - {bezeichnung: Hausrat, betrag: -83.40, zyklus: jährlich, kategorie: versicherung, erkennen: "Muster Versicherung",
       versicherung: {sparte: Wohnen, anbieter: Muster AG, nummer: "HR-1", leistung: "65.000 €", prio: 2,
                      steuer: "", stand: "Schein 04/2026", ablauf: 2027-04, kuendigung: "3 Monate vor Ablauf",
                      verlauf: [{ab: 2024-04, betrag: -79.20}], notizen: ["..."], deckt: [Einbruch]}}
                                 # an insurance is a contract with what it covers: its premium is the contract's
  risiken:                       # what could happen, 1 to 5 each; covered (an active contract deckt it), carried, or open
    - {bezeichnung: Einbruch, bereich: Wohnen, wahrscheinlichkeit: 2, tragweite: 3,
       produkt: Hausrat, empfehlung: sollte}   # optional: the usual product, advised muss/sollte/kann -- drawn behind
    - {bezeichnung: Fahrrad gestohlen, bereich: Wohnen, wahrscheinlichkeit: 3, tragweite: 1, selbst: "aus dem Ersparten"}
  schaetzungen:                  # where there is no contract, with where the figure comes from
    - {bezeichnung: Lebensmittel, betrag: -340, kategorie: lebensmittel, grundlage: "Schätzung"}
  ruecklagen:                    # value × yearly rate, optionally checked against a list of parts
    - {bezeichnung: Nächstes Auto, wert: 18500, satz: 0.10, kategorie: kfz}
  kredite:                       # balance, rate, interest -- read from the rate's bookings if they name it
    - {bezeichnung: Autokredit, restschuld: 6420, stand: 2026-01-01, rate: 214.73, ende: 2028-07,
       buchung: 'Tilgung (?P<tilgung>[\d.]+,\d\d) Zinsen (?P<zinsen>[\d.]+,\d\d)'}
  vermoegen:                     # what is owned and owed, each with its own date
    - {bezeichnung: Tagesgeld, typ: konto, stand: 2026-03-31, betrag: 4310.55}
    - {bezeichnung: Auto, typ: fahrzeug, stand: 2026-12-31, betrag: 9000, kauf: {datum: 2026-04-01, betrag: 10000}}
                                 # kauf/verkauf in the year: booked at that price, the rest is a change in value;
                                 # sold: betrag 0. The payment itself needs a rule with `art: sparen`;
                                 # zahlungen: [{datum, betrag}] further payments on their days (a house in instalments);
                                 # a loan has auszahlungen: [{datum, betrag}] for what it was paid out in;
                                 # verkauf: {datum, betrag, geschaetzt} shows the price against the estimate;
                                 # wertkurve: {erstzulassung: 2021-05-01, datum: 2026-04-01, betrag: 10000} instead of
                                 # betrag and geschaetzt: the value on the day of stand, or of the sale, reckoned
                                 # from this known one by the usual curve (taxde/wertkurve.py)
  vorjahr: "Steuererklärung 2025.yaml"   # what is not valued again this year comes from there (kept once)
  prognose:                      # straight lines of the net worth into later years: shown in the viewer, never
    bis: 2040                    # exported or compared. From the last year whose bookings reach December; the newest
    linien:                      # household that has the block decides (taxde/prognose.py)
      - {bezeichnung: "Ersparnis der letzten drei Jahre", methode: ersparnis, jahre: 3}   # mean saving a year
      - {bezeichnung: "Trend aller Jahre", methode: trend}                                # slope of the net worth
      - {bezeichnung: "Eigene Annahme", methode: betrag, je_jahr: 12000}                  # an own figure
  anwartschaften:                # pensions promised, per month; shown with their receipts, not part of the wealth
    - {bezeichnung: Gesetzliche Rente, stand: 2026-02-14, erreicht: 820.15, hochgerechnet: 2210.40, ab: 2045-02}
  freistellungsauftraege:
    - {institut: Musterbank, betrag: 600, ertraege: 41.37}
  konten:                        # statements to read: any bank, as PDF (a pattern per line) or CSV (columns)
    - bezeichnung: Girokonto
      typ: konto
      belege: ["kontoauszug-2026-girokonto.csv"]
      csv: {datum: Buchungstag, betrag: Betrag, text: [Empfänger, Buchungstext], saldo: Saldo, trennzeichen: ";"}
                                 # one file with several accounts: abschnitt: "<title row of the account>" (taxde/kontoauszug.py);
                                 # amounts written 1,234.56: zahlenformat: punkt; a column with fees: gebuehr: <column>;
                                 # another currency, booked in euro: saldo_betrag:, saldo_euro: (balance checked in its own)
  regeln:                        # bookings no contract recognises; transfers between own accounts first
    - {muster: "Übertrag Tagesgeld", umbuchung: true}
    - {muster: "Supermarkt", kategorie: lebensmittel}
  abgleich:                      # a category of the statements against a section of the return
    - {kategorie: spende, abschnitt: "Sonderausgaben: Spenden und Mitgliedsbeiträge"}
```

What comes out, per month (amount ÷ months per payment, exact until the sums): income, spending,
wealth building (saving plans and the repayment part of a loan's rate), the balance of the fixed payments
and the balance with estimates and reserves; from the statements the actual year: income, spending,
wealth building, transfers between own accounts, the saving; wealth and debts; every loan projected to
its end. What it checks, as hints of the year (the tolerances and windows of these checks are named in one place,
`taxde/grenzen.py`):

- **every statement adds up**: old balance plus its bookings is its new balance, and it starts where the
  one before ended (PDF); with a balance column, row by row (CSV) -- so a booking read twice or missed shows;
- **every day fits its statement**: a file whose balances prove the order of its bookings never goes back in time, and
  with the statement's own day (`stand`, a pattern) no booking is later or from before the statement in front;
- **every booking is classified**: by a contract's `erkennen`, else by the first matching rule; what
  nothing matches is listed, and a rule that matches nothing is named;
- **every contract against its bookings**: found at all, the last one of the contract's amount (not for
  `schwankt: true`), a monthly one still running;
- **loans**: interest and repayment of each booking add up to the rate; the rate of interest is the
  contract's, else the one the last booking shows, else the one at which the loan ends on `ende`; the
  projected end against the contract's. A private loan without interest (`zinssatz: 0`, no `buchung:`) is
  repaid in full by every booking of its contract, special payments included (`schwankt: true`);
- **exemption orders** against the saver's allowance of the year (`taxde/steuerjahre.yaml`), income above
  an order, income without `kapitalertraege:` in the return;
- **wealth** dated before the year, a reserve more than 15 % off its list of parts, and each `abgleich`.

The statements are named like receipts (`belege:`), so `--belege` checks them too; a PDF needs pypdf.

**Securities** (`haushalt.wertpapiere:`, `taxde/wertpapiere.py`). Every contract note of every year is read --
purchase, sale, redemption, dividend or interest, cancellation -- by patterns given in the YAML, as for the
statements, so any bank's notes can be read. The holdings run first in, first out across the years; each year
shows its own businesses (date, kind, ISIN, units, value, costs, amount, gain or loss, taxes) and its holdings at the
end. It checks every sale's gain as the bank states it against the FIFO gain from the purchase notes (a difference
means a purchase note is missing), that never more is sold than held, that every note has its booking on an
account and every securities booking its note, and the holdings by ISIN against every depot statement; the depot's
value at the end of the year becomes part of the wealth (as `bezeichnung:`, default "Depot"); note and booking may
lie `tage:` apart (default 21). With `steuerbescheinigung:` the year's capital income,
gains on shares and taxes are checked against the bank's annual tax certificate: the income counted the way the
bank's loss pots count it (a loss on a share only offsets gains on shares and is carried forward otherwise; accrued
interest paid on a purchase is negative income), the taxes as the notes state them less what the bank refunds later
on the account (`steuerbuchungen:`).

## Regular receipts: what has to arrive, and what is missing

Some receipts come again and again: twelve invoices and twelve debits a year, one statement every spring, a
certificate that has to be fetched for the return. `Regelmäßige Belege.yaml`, beside `Steuererklärungen.json`, says
once for all years what is expected; nothing is copied per year (`taxde/regelmaessig.py`, which describes every key):

```yaml
belege_ordner: "../.."            # what the patterns are relative to
regelmaessige_belege:
  - bezeichnung: Strom
    gruppe: Energie
    zyklus: monatlich
    von: 2025-08
    belege: ["Verträge/Strom/Rechnung_{jahr}-{monat}-{tag}*.pdf"]
    buchung: {muster: "Stadtwerke"}
  - bezeichnung: Kfz-Versicherung
    zyklus: jährlich
    monat: 4
    von: 2020-04
    belege: [{muster: "Kfz/*Rechnung*.pdf", betrag: 'Gesamtbetrag ([\d.,]+)'}]
    buchung: {muster: "Versicherung AG", zweck: "AB-C-123"}
    quelle: "Postfach im Kundenportal"
    ausnahmen: [{zeitraum: 2021, fehlt: beleg, grund: "nie verschickt"}]
```

`python pytaxde.py <folder> --regelmaessig` names everything that is due and not there, the latest first, and exits with 1
then (2: a mistake in the file):

    FEHLT  Strom, 12/2026: Kontoauszug Girokonto, daher keine Buchung zu sehen
    FEHLT  Strom, 11/2026: Beleg zu 61,00 € vom 06.11.2026, erwartet als Verträge/Strom/Rechnung_2026-11-TT*.pdf

So a receipt that does not exist yet already has its pointer, and three cases stay apart: the receipt is missing, the
booking is missing, or the statement that would show the booking is missing (the statements of all years are chained by
their balances). An entry may ask for receipts only, for bookings only, or, without `zyklus:`, for a receipt to every
booking found. Money coming back on the account does not count as a debit, and a second file of the same day not as the
receipt of another month. Amounts read from the PDFs are compared with the bookings. `--details` adds a line per entry, what is
still to come this year, and the contracts of the household without an entry (`vertraege:` names those an entry
covers when one debit pays several); `--jahr` limits it to some years.

In the viewer the tab **Regelmäßig** shows a year as a table of months, with the receipts as links, and every booking in
the tab Haushalt carries the receipts found for it. All of this depends on the day, so it is never part of the self-test,
and `--alles` only counts it, as a hint.

## The household as books: Beancount and XBRL

`--export` writes the households of all years as one set of double-entry books into `Export/` beside
`Steuererklärungen.json`, in two open formats; `--json` writes them along with the JSON, and `--alles` has them checked.
All of it comes from the same data and has to reach the same net wealth in every year (`taxde/buchfuehrung.py`).
One household per year: with the returns of two people for one year there is no export.

`--bericht 2026` writes the exports and makes an annual report from them: `Geschäftsbericht 2026.html` beside
`Steuererklärungen.json`, with key figures, balance sheet, income and spending against the year before, cash flow, notes and
outlook. It is one file without any outside part and prints on A4. The words and the order come from a template in
[Jinja](https://jinja.palletsprojects.com) (`pip install jinja2`), the same one for every year: `Geschäftsbericht
Vorlage.html` beside `Steuererklärungen.json`, else `taxde/geschaeftsbericht.vorlage.html`. It can ask for any figure, as in
`{% if ausgaben("Cloud") > 1000 %} ... {% endif %}`; what there is stands in `taxde/geschaeftsbericht.py`. So one template does
for all years: `{% if vermoegen("Immobilien") %}` is about the house, `{% if not vermoegen("Immobilien") %}` about the rent before it. Once the folder has
its own template, `--export` and `--alles` make the reports anew each time, from the year of its line `{% set ab_jahr = 2025 %}`
on, and the viewer's overview links them. Whoever puts the viewer on a site of their own can add other pages to it there:
`seiten` in its `daten.json`, a name and an address each. For the local viewer (`--anzeigen`) they stand in
`Viewer-Seiten.yaml` beside `Steuererklärungen.json`, e.g. `seiten: {Fava: "http://127.0.0.1:5000/"}`.

Under "Mehr" the overview also offers the books in every format below to download: one file as it is, several as a ZIP. The local
viewer makes them from the YAML files when clicked; a site of your own is static, so `ablegen` in `taxde/downloads.py` writes them beside the page.

| | [Beancount](https://github.com/beancount/beancount) `Haushalt.beancount` | [XBRL](https://www.xbrl.org/) `Haushalt.xbrl` with its taxonomy |
|---|---|---|
| holds | every booking with its statement, contract and rule | per year the balance sheet, income and spending by group, and what changed the net wealth |
| checked by | `bean-check`: every entry sums up to zero, every statement's balance is met to the cent | [Arelle](https://github.com/Arelle/Arelle): valid XBRL 2.1, every sum adds up |
| shown by | [Fava](https://github.com/beancount/fava): `fava Haushalt.beancount` | `arelleGUI` |

The official XBRL taxonomies are made for companies, so the report brings its own small one, laid out like a balance
sheet under the HGB. It is not an E-Bilanz and nothing to file.

**What it is for: the gaps.** Double-entry books have to explain every cent of a year's change in net wealth:

    change = saving (income - spending) + change in value (house, car, pension, depot) + open

`open` is what the data do not explain, as `Eigenkapital:Offen` in Beancount, entries made up for it marked `!`:
`Umbuchungen` (a transfer whose other account has no statements), `Bestand` (an account without statements whose
balance changed, or something that appears or ends between two years), `Sparen`, `Kredite`, `NichtZugeordnet`, `OhneTyp` (an account that is read
but not counted as wealth).
A transfer to such an account and that account's higher balance cancel out, so the sum is the real gap.
A missing or misread statement is no gap but an error: the next balance is not met, and the checks name it.

Two things are booked differently from the household's own sums: what comes back from a saving contract is `Sparen`
here, not income, and interest counts only if a booking paid it.

The checking programs are optional; without them the files are written and the check is named as left out:

    python -m venv <folder>
    <folder>/Scripts/pip install beancount fava arelle-release        (bin/ instead of Scripts/ on Linux)
    set PYTAXDE_WERKZEUGE=<folder>/Scripts                            where --export and --alles look, besides the PATH

Every file in `Export/` is output and holds the whole household: keep it where the returns are.

The report is Inline XBRL 1.1, the form in which listed companies in the EU file theirs (`taxde/inline_xbrl.py`): every printed
amount that is an item of `Haushalt.xbrl` carries its name, year and sign, in the tables and in the sentences of the template
alike. So Arelle, if installed, checks the page people read: it takes the figures out of it, adds them up again and refuses a
figure that stands there with two values. Items of the two years that no table shows are in the hidden part, the page is as
complete as the XBRL file. The standard asks for strict XHTML; the template may stay plain HTML, it is converted.

### For a tax audit: tables with index.xml

`--z3` writes the books and the items of the returns the way a German tax auditor takes data over (GoBD, "Datenträgerüberlassung"):
`Export/Z3/` with the accounts, the journal, the balances per year and the items as CSV, and `index.xml` after the tax
administration's description standard, so that a program such as IDEA loads them by itself; with `--jahr 2025` only that year.
The files are read back by nothing but `index.xml` and checked: every entry adds up, every account exists, the balances follow
from the journal and from one year to the next. The standard's `gdpdu-01-09-2004.dtd` is not part of PyTaxDE; put it beside
`Steuererklärungen.json` once and it is copied along.

### In the standard of the OECD: SAF-T

`--saft` writes the books as Standard Audit File - Tax, version 2.00, of the OECD: `Export/SAF-T/2025.xml`, one file per year (`--jahr`
picks some), with the accounts, their balances at the start and at the end, and every entry with its statement, contract, rule and
receipt. An entry has the same number as in the tables of `--z3`. Germany does not ask for such a file, and the countries that do use
variants of their own: it is for programs that read the standard, and one more check. The files are read back and compared with the
standard's structure, with one another (a year begins as the one before it ended) and with the books. The schema is not part of PyTaxDE.
Put `SAF-T_Schema_v_2.00.xsd` or Luxembourg's `FAIA_v_2.01_full.xsd` (same namespace, same structure here; in the
[FAIA](https://pfi.public.lu/fr/professionnel/tva/faia/faia-201.html) archive of the tax administration) beside `Steuererklärungen.json`
once, and the files are validated against it too, by the `lxml` that comes with Arelle.

### In six more formats, checked by the programs of others

`--standard` writes the books in the formats auditors and programs elsewhere read, below `Export/`; `--standard fec datev` only these,
`--jahr 2025` only that year (hledger always gets all). Every file is read back and compared with the books. Then whatever others
publish to check such a file is run on it, if it is there; what is missing is named and only that check left out.

| | | checked by |
|---|---|---|
| `fec` | France, Fichier des écritures comptables: a text file per year | [verificateur-fec](https://github.com/baptistekabel/verificateur-fec): the rules of the tax administration's Test Compta Demat |
| `hledger` | a journal of [hledger](https://hledger.org) with every known balance as an assertion | `hledger check --strict`, and the net worth of every year as hledger works it out |
| `datev` | DATEV-Format (EXTF 700): a Buchungsstapel per year and the names of the accounts | [datev-extf](https://github.com/seamless-engineering/datev-extf): the rules of the format, not DATEV's own program |
| `aicpa` | USA, Audit Data Standards of the AICPA, General Ledger, July 2015 | nobody publishes a program: PyTaxDE checks every field and runs the standard's validation routines |
| `iso21378` | ISO 21378:2019, nine XML files per year after ISO/TS 21377:2023 | ISO's own [schemas](https://standards.iso.org/iso/ts/21377/ed-1/en/) |
| `jpk` | Poland, JPK_KR_PD (1) version 1-1: an XML file per year | the ministry's own [schema](https://www.gov.pl/web/kas/struktury-jpk) |

These are to look at and to check, not to hand in: a household has no SIREN, NIP or adviser's number, so there are placeholders, and
accounts get numbers in the order of their first use. An entry has the number it has in the tables of `--z3`.

Nothing of others is part of PyTaxDE. The programs go into a folder that `PYTAXDE_WERKZEUGE` names (several are separated as in `PATH`):
`node`, `hledger`, `verificateur-fec/` (the repository) and `datev-extf/` (the npm package `@seamless-engineering/datev-extf`,
unpacked). The schemas go beside `Steuererklärungen.json`: ISO's `XML-Schemas-Delivery-Package-v1/*.xsd` into `Schemata/ISO-21378/`, the
Polish one and the four files it names into `Schemata/JPK_KR_PD/`; they need a Python with `lxml`, which Arelle brings along. No check
asks the net.

## Your own returns stay with you

Keep the returns next to their receipts, outside this repository, with the folder's
`Steuererklärungen.json` beside them -- or, if the folder has a subfolder `PyTaxDEConfig/`, in there,
next to whatever else belongs to the tooling rather than to a year. Nothing else is needed: no test
file of your own, no copy of your numbers here.

The YAML files themselves may live in `PyTaxDEConfig/` too, all years side by side, while each year's
receipts stay in its own folder. A top-level `belege_ordner:` then says where the receipts are,
relative to the YAML file, and every `belege:` entry keeps its path relative to that folder:

```yaml
jahr: 2025
belege_ordner: "../2025 Steuererklärung"
```

A receipt may lie inside a zip archive, such as a shop's data export, without being unpacked: a path
that runs through a file ending in `.zip` names a file in it, or a folder in it with every file below.
It is checked like any other receipt, and the viewer opens it out of the archive. Patterns (`*`, `?`)
look at files outside archives only.

```yaml
belege: ["Rechnungen/Shop/2026-12-18 Export/Alle Daten.zip/Bestellungen/Bestellverlauf.csv"]
```

A note in Markdown beside the YAML (`Steuererklärung 2025.md`: what was filed, what lies where) is
checked by `--verweise`: every link must exist relative to the note, as in any editor that follows it,
and every path in a code span (`` `2026-05-21 Bescheid\` ``) relative to the receipts' folder, as in
the YAML. "…" abbreviates a long file name; commands, web addresses and code blocks are left alone.

Before a commit, let the privacy test read your real returns: it then fails on any of their words or
numbers that made it into this project (an example modelled on your own year, say). It keeps no list
of its own; words a return shares with the library by nature are accepted in a
`privacy_allowlist.txt` in your folder (or its `PyTaxDEConfig/`), so that list stays private as well.

    PYTAXDE_PRIVATE="<your folder>" python -m unittest privacy_test

All of it in one call, before filing: `--alles` runs the receipts, the notes and the self-test, every
step whatever the one before found, and names what is not in order. `--json` first accepts the current
state, `--mit-tests` adds this library's tests with the privacy check against your folder, and
`--anzeigen` opens the viewer last. A script of your own then only passes parameters, the logic stays
here -- in PowerShell, say, kept in `PyTaxDEConfig/`:

```powershell
param([int[]]$Jahr, [switch]$Json, [switch]$Anzeigen, [switch]$MitTests, [string]$PyTaxDE = $env:PYTAXDE)
$a = @((Split-Path $PSScriptRoot -Parent), '--alles')
if ($Jahr) { $a += @('--jahr') + ($Jahr | ForEach-Object { "$_" }) }
if ($Json) { $a += '--json' }; if ($MitTests) { $a += '--mit-tests' }; if ($Anzeigen) { $a += '--anzeigen' }
& python -X utf8 -B (Join-Path $PyTaxDE 'pytaxde.py') @a
exit $LASTEXITCODE
```

## Two persons

A joint assessment is `veranlagung: zusammen` plus a `person_b:` block holding the second person's
wage tax certificates, commute, expenses and insurance figures — the same keys as the return itself.
Each person keeps their own employee allowance; caps, the solidarity-surcharge exemption and the
Sonderausgaben flat rate double; the tariff is split. Rental income (`vermietung:`) names its person.

Spouses who choose the separate assessment (§ 26a) file one return each, `veranlagung: einzeln`. Halved on
request, each names the other's file, and both get half of both spouses' Sonderausgaben, extraordinary burdens
and § 35a reductions:

```yaml
ehegatte: {aufteilung: haelftig, datei: "Steuererklärung 2023 Ehegatte.yaml"}
```

## Not covered

Self-employment, capital income beyond tax withheld at source, the costs side of rental income beyond plain
items, the relief for single parents (§ 24b), maintenance payments, the Kindergeld of a third child (give it
with `kindergeld:`), church tax capping and Kirchgeld. Working days know Berlin's holidays only.

No warranty, no tax advice.
