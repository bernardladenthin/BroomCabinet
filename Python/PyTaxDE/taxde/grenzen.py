# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The limits of the household checks in one place: tolerances, windows, plan lengths.

These are policy -- when a difference counts as a finding -- not tax law; the values of the tax years are in
steuerjahre.yaml. Each one is named after what it limits, and the findings that use it say its value."""
from decimal import Decimal as D

# loans (taxde/haushalt.py)
PLAN_MAX_MONATE = 600                  # a loan projected at most this long; longer is a finding
KREDIT_ENDE_TOLERANZ_MONATE = 2        # projected end against the contract's end
ZINSSATZ_TOLERANZ = D("0.0005")        # the rate the last booking shows against the contract's (0.05 points)
ZINSSATZ_STELLEN = D("0.00001")        # a rate of interest to five places (1.06 % = 0.01060)
ZINSSATZ_HOECHSTENS = D("0.25")        # the search for a rate from the term looks below this
ZINSSATZ_SCHRITTE = 60                 # halvings of that search: far below a cent

# reserves and the comparison with the return (taxde/haushalt.py)
RUECKLAGE_TOLERANZ = D("0.15")         # list of parts against the reserve, as a share of the reserve
ABGLEICH_TOLERANZ = D("1")             # statements against a section of the return, in euros

# statements and contracts (taxde/kontoauszug.py)
MONATLICH_LUECKE_TAGE = 40             # a monthly contract not booked for longer: ended?
VERTRAG_ZYKLUS_GEPRUEFT = 12           # a contract paid at most this often in months must show in a year's statements
ZWECK_ZEICHEN = 160                    # the purpose of a booking as far as the display shows it

# securities (taxde/wertpapiere.py)
RUNDUNG_BANK = D("0.05")               # the bank rounds each settlement on its own: gain, certificate
NOTE_BUCHUNG_TAGE = 21                 # a contract note and its account booking (YAML `tage:`): a note redone
                                       # after a cancellation is booked late

# regular receipts (taxde/regelmaessig.py)
BELEG_FRIST_TAGE = 14                  # so long after the month it is due a receipt or a booking may still arrive
BELEG_RAND_TAGE = 10                   # a surplus item this near an empty period fills it, per month of the cycle ...
BELEG_RAND_TAGE_HOECHSTENS = 45        # ... but at most so many days
BELEG_ABSTAND_TAGE = 40                # without a cycle: a booking and its receipt lie at most this far apart
AUSZUG_RAND_TAGE = 10                  # the last booking of a statement may lie this long before the end of its month

# todos (taxde/todos.py)
TODO_BALD_TAGE = 14                    # an open todo due within this many days is marked as due soon
