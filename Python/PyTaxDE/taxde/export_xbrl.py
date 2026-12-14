# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The books (taxde/buchfuehrung.py) as an XBRL 2.1 report: per year a balance sheet and a statement of income.

XBRL is the standard companies file their accounts in. Its official taxonomies (HGB, IFRS) have no items for a private
household, so the report brings its own small one, laid out like a balance sheet under the HGB:

    Bilanz        assets by kind = debts by kind + net wealth, at the end of every year
    Ergebnis      income by group - spending by group = saving
    Veränderung   saving + change in value + what is open = the change in net wealth

Five files, all made from the data: the report (`.xbrl`), the schema with its items (`.xsd`) and the labels, the order
and the sums (`_lab`, `_pre`, `_cal`). The sums are the point: a validating processor such as Arelle adds them up
again. An item's name is fixed for the totals; the parts are named after the kinds and groups the data use. The entity
is called `Haushalt` -- no name, no tax number.
"""
import re
from datetime import date
from decimal import Decimal as D
from xml.etree import ElementTree
from xml.sax.saxutils import escape, quoteattr

from .buchfuehrung import AUSGABEN, EINNAHMEN, OFFEN, WERT, Buecher, haben_und_soll, teile, uebersicht

NAME = "Haushalt"
NS = "https://github.com/bernardladenthin/BroomCabinet/PyTaxDE/haushalt"
ROLLEN = {"Bilanz": "1 Bilanz", "Ergebnis": "2 Einnahmen und Ausgaben", "Veraenderung": "3 Veränderung des Reinvermögens"}
_UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"})


class _Bericht:
    """The items with their labels, the trees of the three parts and the facts."""
    def __init__(self):
        self.posten = {}                         # item -> (label, "instant" | "duration", "debit" | "credit" | None)
        self.baeume = {r: [] for r in ROLLEN}    # part -> (parent or None, item, weight in the parent's sum)
        self.fakten = []                         # (item, year, amount)
        self.teile = {}                          # (item of the sum, kind or group as the books name it) -> item

    def neu(self, rolle, name, titel, art, seite=None, eltern=None, gewicht=1) -> str:
        """An item, once per name and title; two titles that give the same name get a number."""
        n, basis = 1, name
        while name in self.posten and self.posten[name][0] != titel:
            n += 1
            name = f"{basis}_{n}"
        self.posten[name] = (titel, art, seite)
        if (eltern, name, gewicht) not in self.baeume[rolle]:
            self.baeume[rolle].append((eltern, name, gewicht))
        return name


def _name(*teile) -> str:
    """A name XML allows, from any text: ASCII letters and digits, every word with a capital."""
    woerter = [[w[0].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", t.translate(_UMLAUTE)) if w] for t in teile]
    return "_".join("".join(w) or "Posten" for w in woerter)


def bericht(b: Buecher) -> _Bericht:
    r = _Bericht()
    bilanz, ergebnis, aenderung = ROLLEN
    r.neu(bilanz, "SummeAktiva", "Summe Aktiva", "instant", "debit")
    r.neu(bilanz, "SummePassiva", "Summe Passiva", "instant", "credit")
    r.neu(bilanz, "Schulden", "Schulden", "instant", "credit", "SummePassiva")
    r.neu(bilanz, "Reinvermoegen", "Reinvermögen", "instant", "credit", "SummePassiva")
    r.neu(ergebnis, "Ersparnis", "Ersparnis", "duration")
    r.neu(ergebnis, "Einnahmen", "Einnahmen", "duration", "credit", "Ersparnis")
    r.neu(ergebnis, "Ausgaben", "Ausgaben", "duration", "debit", "Ersparnis", -1)
    r.neu(aenderung, "VeraenderungReinvermoegen", "Veränderung des Reinvermögens", "duration")
    r.neu(aenderung, "Ersparnis", "Ersparnis", "duration", None, "VeraenderungReinvermoegen")
    r.neu(aenderung, "Wertaenderung", "Wertänderung", "duration", None, "VeraenderungReinvermoegen")
    r.neu(aenderung, "Offen", "Offen (durch keine Buchung erklärt)", "duration", None, "VeraenderungReinvermoegen")
    for u in uebersicht(b):
        jahr, bew = u["jahr"], b.bewegung(u["jahr"])
        haben, soll = ({art: sum((v for (a, _), v in z.items() if a == art), D("0")) for art, _ in z} for z in haben_und_soll(b, u["bis"]))
        for eltern, arten, seite in (("SummeAktiva", haben, "debit"), ("Schulden", soll, "credit")):
            vorn = "Aktiva" if seite == "debit" else "Schulden"
            for k, v in sorted(arten.items()):
                r.teile[eltern, k] = r.neu(bilanz, _name(vorn, k), {"Konto": "Konto (überzogen)", "Bausparen": "Bausparen (im Minus)"}.get(k, k) if vorn == "Schulden" else k,
                                           "instant", seite, eltern)
                r.fakten.append((r.teile[eltern, k], jahr, v))
        a, s = sum(haben.values(), D("0")), sum(soll.values(), D("0"))
        r.fakten += [("SummeAktiva", jahr, a), ("Schulden", jahr, s), ("Reinvermoegen", jahr, a - s), ("SummePassiva", jahr, a)]
        for wurzel, seite, f in ((EINNAHMEN, "credit", -1), (AUSGABEN, "debit", 1)):
            for k, v in teile({k: v for k, v in bew.items() if k[:2] != WERT}, (wurzel,)).items():
                r.teile[wurzel, k] = r.neu(ergebnis, _name(wurzel, k), k, "duration", seite, _name(wurzel))
                r.fakten.append((r.teile[wurzel, k], jahr, f * v))
        for wurzel, eltern in ((WERT, "Wertaenderung"), (OFFEN, "Offen")):
            for k, v in teile(bew, wurzel).items():
                titel = {"NichtZugeordnet": "Nicht zugeordnet", "OhneTyp": "Konten ohne typ:"}.get(k, k)
                r.teile[eltern, k] = r.neu(aenderung, _name(eltern, k), titel, "duration", None, eltern)
                r.fakten.append((r.teile[eltern, k], jahr, -v))
        r.fakten += [("Einnahmen", jahr, u["einnahmen"]), ("Ausgaben", jahr, u["ausgaben"]),
                     ("Ersparnis", jahr, u["einnahmen"] - u["ausgaben"]), ("Wertaenderung", jahr, u["wertaenderung"]),
                     ("Offen", jahr, u["offen"]), ("VeraenderungReinvermoegen", jahr, u["veraenderung"])]
    return r


# ------------------------------------------------------------------ the five files
_KOPF = '<?xml version="1.0" encoding="UTF-8"?>\n<!-- geschrieben von PyTaxDE, nicht von Hand ändern -->\n'
_LINK = ('xmlns:link="http://www.xbrl.org/2003/linkbase" xmlns:xlink="http://www.w3.org/1999/xlink" '
         'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
         'xsi:schemaLocation="http://www.xbrl.org/2003/linkbase http://www.xbrl.org/2003/xbrl-linkbase-2003-12-31.xsd"')
_STANDARD = "http://www.xbrl.org/2003/role/link"


def _schema(r: _Bericht) -> str:
    out = [_KOPF + f'<xsd:schema xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xbrli="http://www.xbrl.org/2003/instance" '
           f'xmlns:link="http://www.xbrl.org/2003/linkbase" xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:hh="{NS}" '
           f'targetNamespace="{NS}" elementFormDefault="qualified">', "  <xsd:annotation><xsd:appinfo>"]
    for rolle, titel in ROLLEN.items():
        out += [f'    <link:roleType roleURI="{NS}/{rolle}" id="rolle_{rolle}"><link:definition>{escape(titel)}</link:definition>'
                "<link:usedOn>link:presentationLink</link:usedOn><link:usedOn>link:calculationLink</link:usedOn></link:roleType>"]
    for teil, art in (("lab", "label"), ("pre", "presentation"), ("cal", "calculation")):
        out.append(f'    <link:linkbaseRef xlink:type="simple" xlink:href="{NAME}_{teil}.xml" '
                   f'xlink:role="http://www.xbrl.org/2003/role/{art}LinkbaseRef" '
                   'xlink:arcrole="http://www.w3.org/1999/xlink/properties/linkbase"/>')
    out += ["  </xsd:appinfo></xsd:annotation>",
            '  <xsd:import namespace="http://www.xbrl.org/2003/instance" schemaLocation="http://www.xbrl.org/2003/xbrl-instance-2003-12-31.xsd"/>',
            '  <xsd:import namespace="http://www.xbrl.org/2003/linkbase" schemaLocation="http://www.xbrl.org/2003/xbrl-linkbase-2003-12-31.xsd"/>']
    for name, (_, art, seite) in r.posten.items():
        out.append(f'  <xsd:element name="{name}" id="hh_{name}" type="xbrli:monetaryItemType" substitutionGroup="xbrli:item" '
                   f'nillable="true" xbrli:periodType="{art}"' + (f' xbrli:balance="{seite}"' if seite else "") + "/>")
    return "\n".join([*out, "</xsd:schema>", ""])


def _loc(name: str) -> str:
    return f'    <link:loc xlink:type="locator" xlink:href="{NAME}.xsd#hh_{name}" xlink:label="{name}"/>'


def _bezeichnungen(r: _Bericht) -> str:
    out = [_KOPF + f"<link:linkbase {_LINK}>", f'  <link:labelLink xlink:type="extended" xlink:role="{_STANDARD}">']
    for name, (titel, _, _) in r.posten.items():
        out += [_loc(name), f'    <link:label xlink:type="resource" xlink:label="{name}_titel" xml:lang="de" '
                f'xlink:role="http://www.xbrl.org/2003/role/label">{escape(titel)}</link:label>',
                '    <link:labelArc xlink:type="arc" xlink:arcrole="http://www.xbrl.org/2003/arcrole/concept-label" '
                f'xlink:from="{name}" xlink:to="{name}_titel"/>']
    return "\n".join([*out, "  </link:labelLink>", "</link:linkbase>", ""])


def _baum(r: _Bericht, art: str) -> str:
    """The order of the items (art "presentation") or their sums (art "calculation")."""
    pfeil = "parent-child" if art == "presentation" else "summation-item"
    out = [_KOPF + f"<link:linkbase {_LINK}>"]
    out += [f'  <link:roleRef xlink:type="simple" xlink:href="{NAME}.xsd#rolle_{x}" roleURI="{NS}/{x}"/>' for x in ROLLEN]
    for rolle, baum in r.baeume.items():
        out.append(f'  <link:{art}Link xlink:type="extended" xlink:role="{NS}/{rolle}">')
        out += [_loc(n) for n in dict.fromkeys(x for _, x, _ in baum)]
        for i, (eltern, name, gewicht) in enumerate(baum, 1):
            if eltern:
                g = f' weight="{gewicht}"' if art == "calculation" else ""
                out.append(f'    <link:{art}Arc xlink:type="arc" xlink:arcrole="http://www.xbrl.org/2003/arcrole/{pfeil}" '
                           f'xlink:from="{eltern}" xlink:to="{name}" order="{i}"{g}/>')
        out.append(f"  </link:{art}Link>")
    return "\n".join([*out, "</link:linkbase>", ""])


def _instanz(b: Buecher, r: _Bericht) -> str:
    out = [_KOPF + '<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:link="http://www.xbrl.org/2003/linkbase" '
           f'xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:iso4217="http://www.xbrl.org/2003/iso4217" xmlns:hh="{NS}">',
           f'  <link:schemaRef xlink:type="simple" xlink:href="{NAME}.xsd"/>']
    wer = f"<xbrli:entity><xbrli:identifier scheme={quoteattr(NS)}>{NAME}</xbrli:identifier></xbrli:entity>"
    for jahr, (bis, _) in sorted(b.jahre.items()):
        out += [f'  <xbrli:context id="instant_{jahr}">{wer}<xbrli:period><xbrli:instant>{bis}</xbrli:instant></xbrli:period></xbrli:context>',
                f'  <xbrli:context id="duration_{jahr}">{wer}<xbrli:period><xbrli:startDate>{date(jahr, 1, 1)}</xbrli:startDate>'
                f"<xbrli:endDate>{bis}</xbrli:endDate></xbrli:period></xbrli:context>"]
    out.append('  <xbrli:unit id="EUR"><xbrli:measure>iso4217:EUR</xbrli:measure></xbrli:unit>')
    for name, jahr, betrag in r.fakten:
        out.append(f'  <hh:{name} contextRef="{r.posten[name][1]}_{jahr}" unitRef="EUR" decimals="2">{betrag:.2f}</hh:{name}>')
    return "\n".join([*out, "</xbrli:xbrl>", ""])


def xbrl(b: Buecher) -> dict:
    """File name -> text."""
    r = bericht(b)
    return {f"{NAME}.xbrl": _instanz(b, r), f"{NAME}.xsd": _schema(r), f"{NAME}_lab.xml": _bezeichnungen(r),
            f"{NAME}_pre.xml": _baum(r, "presentation"), f"{NAME}_cal.xml": _baum(r, "calculation")}


def lesen(text: str) -> dict:
    """{year: {"bis": its last day, item: amount}} from a report xbrl() wrote."""
    out = {}
    wurzel = ElementTree.fromstring(text)
    xbrli = "{http://www.xbrl.org/2003/instance}"
    for c in wurzel.iter(f"{xbrli}context"):
        if c.get("id").startswith("instant_"):
            out[int(c.get("id")[8:])] = {"bis": date.fromisoformat(c.find(f".//{xbrli}instant").text)}
    for e in wurzel:
        if e.tag.startswith(f"{{{NS}}}"):
            out[int(e.get("contextRef").rsplit("_", 1)[1])][e.tag.split("}")[1]] = D(e.text)
    return out
