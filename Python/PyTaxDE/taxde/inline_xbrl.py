# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""A page that people read and programs check: an annual report as Inline XBRL 1.1, as listed companies in the EU file it.

Every printed amount that is an item of Haushalt.xbrl carries the item's name, its year and its sign:

    <td><ix:nonFraction name="hh:SummeAktiva" contextRef="instant_2026" ...>1.234,50</ix:nonFraction></td>

So the report itself can be checked: Arelle takes the figures out of the page a reader sees and adds them up again.

    Werte       the items of the books by what a report calls them; an amount comes back as a `Betrag` that knows its item
    geld        writes an amount, with the tag if it is a Betrag. Whatever is reckoned with it is a plain Decimal again
                and stays without: only what is exactly an item is called one
    seite       a page's HTML as the strict XHTML the standard asks for, with the items' contexts
    lesen       takes the items out again

The standard knows no HTML5: <section> becomes <div class="section">, data-tip becomes title, a drawing becomes an image.
In a browser the page's own script turns the last two back, so nothing is lost there.
"""
import base64
import re
from datetime import date
from decimal import Decimal as D
from html import escape
from html.parser import HTMLParser
from xml.etree import ElementTree

from . import export_xbrl
from .export_xbrl import NS

IX = "http://www.xbrl.org/2013/inlineXBRL"
KOPF = ('<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="' + IX + '" '
        'xmlns:ixt="http://www.xbrl.org/inlineXBRL/transformation/2020-02-12" xmlns:xbrli="http://www.xbrl.org/2003/instance" '
        'xmlns:link="http://www.xbrl.org/2003/linkbase" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'xmlns:iso4217="http://www.xbrl.org/2003/iso4217" xmlns:hh="' + NS + '" xml:lang="de">\n')


def eur(b, stellen=2, plus=False) -> str:
    """1.234,50 -- with a real minus sign; `plus` shows the sign of a gain too."""
    t = f"{abs(b):,.{stellen}f}".translate(str.maketrans(",.", ".,"))
    return ("" if _null(t) else "−" if b < 0 else "+" if plus else "") + t


def _null(t: str) -> bool:
    return not any(c in "123456789" for c in t)


class Betrag(D):
    """An amount that is an item of the books: `posten`, its name there, and `jahr`."""
    posten = jahr = art = None


class Werte:
    def __init__(self, b):
        r = export_xbrl.bericht(b)
        self.betraege = {(name, jahr): v for name, jahr, v in r.fakten}
        self.zeitpunkt = {name: art for name, (_, art, _) in r.posten.items()}         # "instant" | "duration"
        self.teile = r.teile                                                           # (sum, part) -> item

    def __call__(self, posten, jahr: int, wert: D) -> D:
        """`wert` as this item (a name, or (sum, part)), if the books have the same there; else as it is."""
        name = self.teile.get(posten) if isinstance(posten, tuple) else posten
        if self.betraege.get((name, jahr)) != wert:
            return wert
        b = Betrag(wert)
        b.posten, b.jahr, b.art = name, jahr, self.zeitpunkt[name]
        return b


def geld(b, stellen=2, plus=False) -> str:
    """eur() as HTML. The sign stands before the tag, which says it in its own way."""
    t = eur(b, stellen, plus)
    if not isinstance(b, Betrag):
        return t
    vorn, zahl = re.fullmatch(r"([−+]?)(.*)", t).groups()
    return (f'{vorn}<ix:nonFraction name="hh:{b.posten}" contextRef="{b.art}_{b.jahr}" unitRef="EUR" decimals="{stellen}" '
            f'format="ixt:num-comma-decimal"{" sign=" + chr(34) + "-" + chr(34) if vorn == "−" else ""}>{zahl}</ix:nonFraction>')


# ------------------------------------------------------------------ HTML -> XHTML
LEER = {"br", "hr", "img", "col", "wbr"}
BLOCK = {"section", "main", "nav", "article", "aside", "header", "footer", "figure", "figcaption"}       # HTML5 only
SCHLIESST = {"li": {"li"}, "tr": {"tr", "td", "th"}, "td": {"td", "th"}, "th": {"td", "th"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"},
             **dict.fromkeys(("p", "ul", "ol", "table", "div", "h2", "h3", "h4", *BLOCK), {"p"})}
_GROSS = {n.lower(): n for n in ("ix:nonFraction", "contextRef", "unitRef")}                             # the parser writes all small


class _Xhtml(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.offen = [], []

    def handle_starttag(self, tag, attrs):
        while self.offen and self.offen[-1][0] in SCHLIESST.get(tag, ()):
            self._zu()
        a = {_GROSS.get(n, n): v if v is not None else n for n, v in attrs}
        name = _GROSS.get(tag, tag)
        if tag in BLOCK:
            name, a["class"] = "div", f"{tag} {a.get('class', '')}".strip()
        if not a.get("class", "x"):
            del a["class"]                                        # the standard refuses an empty one
        if "data-tip" in a:
            a["title"] = a.pop("data-tip")
        self.out.append(f"<{name}" + "".join(f' {n}="{escape(v)}"' for n, v in a.items()) + ("/>" if tag in LEER else ">"))
        if tag not in LEER:
            self.offen.append((tag, name))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in LEER:
            self._zu()

    def handle_endtag(self, tag):
        if any(t == tag for t, _ in self.offen):
            while self._zu() != tag:
                pass

    def _zu(self) -> str:
        tag, name = self.offen.pop()
        self.out.append(f"</{name}>")
        return tag

    def handle_data(self, data):
        self.out.append(escape(data, quote=False))


def xhtml(html: str) -> str:
    """Any HTML of a template as well-formed XHTML; what is left open is closed, comments go."""
    p = _Xhtml()
    p.feed(html)
    p.close()
    while p.offen:
        p._zu()
    return "".join(p.out)


def zeichnung(svg: str, stil: str, name: str) -> str:
    """A drawing as an image that brings its own style."""
    daten = base64.b64encode(svg.replace(">", f"><style>{escape(stil, quote=False)}</style>", 1).encode("utf-8")).decode("ascii")
    return f'<img class="bild" alt="{escape(name)}" src="data:image/svg+xml;base64,{daten}"/>'


# turns the images back into drawings whose parts can be pointed at; no < and no & may stand in here
SKRIPT = """document.querySelectorAll('img.bild').forEach(i=>{const d=document.createElement('div');d.className='bild';
d.innerHTML=new TextDecoder().decode(Uint8Array.from(atob(i.src.split(',')[1]),c=>c.charCodeAt(0)));i.replaceWith(d)});
document.querySelectorAll('[title]').forEach(e=>{e.dataset.tip=e.title;e.removeAttribute('title')});
"""


def _kontexte(b, welche) -> str:
    wer = f'<xbrli:entity><xbrli:identifier scheme="{NS}">{export_xbrl.NAME}</xbrli:identifier></xbrli:entity>'
    out = ""
    for art, jahr in sorted(welche):
        bis = b.jahre[jahr][0]
        tage = (f"<xbrli:instant>{bis}</xbrli:instant>" if art == "instant"
                else f"<xbrli:startDate>{date(jahr, 1, 1)}</xbrli:startDate><xbrli:endDate>{bis}</xbrli:endDate>")
        out += f'<xbrli:context id="{art}_{jahr}">{wer}<xbrli:period>{tage}</xbrli:period></xbrli:context>\n'
    return out


def seite(titel: str, stil: str, html: str, skript: str, b, werte: Werte, jahre, schema: str) -> str:
    """The whole page. The items of `jahre` that its tables do not show stand in the hidden part, so the page is as complete
    as Haushalt.xbrl for these years. `schema`: where Haushalt.xsd is, seen from the page."""
    koerper = xhtml(html)
    da = set(re.findall(r'name="hh:(\w+)" contextRef="\w+?_(\d+)"', koerper))
    rest = "".join(geld(werte(n, j, v)).lstrip("−") for (n, j), v in werte.betraege.items() if j in jahre and (n, str(j)) not in da)
    kontexte = {(art, int(j)) for art, j in re.findall(r'contextRef="([a-z]+)_(\d+)"', koerper + rest)}
    kopf = ('<div style="display:none"><ix:header>' + (f"<ix:hidden>{rest}</ix:hidden>" if rest else "")
            + f'<ix:references><link:schemaRef xlink:type="simple" xlink:href="{escape(schema)}"></link:schemaRef></ix:references>\n'
            f'<ix:resources>{_kontexte(b, kontexte)}<xbrli:unit id="EUR"><xbrli:measure>iso4217:EUR</xbrli:measure></xbrli:unit>'
            "</ix:resources></ix:header></div>\n")
    return (KOPF + '<head><meta http-equiv="Content-Type" content="text/html; charset=utf-8"/>'
            '<meta name="viewport" content="width=device-width,initial-scale=1"/>'
            f'<title>{escape(titel)}</title><style type="text/css">{stil}</style></head>\n<body>{kopf}{koerper}'
            f'<script type="text/javascript">{SKRIPT}{skript}</script></body></html>\n')


def lesen(text: str) -> dict:
    """{(item, year): amount} of a page; the same item twice has to say the same, to its own rounding."""
    out = {}
    for e in ElementTree.fromstring(text).iter(f"{{{IX}}}nonFraction"):
        k = e.get("name").split(":")[1], int(e.get("contextRef").rsplit("_", 1)[1])
        stellen = int(e.get("decimals"))
        v = D(e.text.replace(".", "").replace(",", ".")) * (-1 if e.get("sign") else 1)
        alt, genau = out.get(k, (v, stellen))
        if abs(alt - v) > D(1).scaleb(-min(stellen, genau)):
            raise ValueError(f"{k[0]} {k[1]} steht mit {alt} und mit {v} im Bericht")
        out[k] = (v, stellen) if stellen >= genau else (alt, genau)
    return {k: v for k, (v, _) in out.items()}
