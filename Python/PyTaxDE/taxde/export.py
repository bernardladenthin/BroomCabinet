# SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
#
# SPDX-License-Identifier: Apache-2.0

"""The household's books in two standard formats beside Steuererklärungen.json, and the programs that check them.

    Export/Haushalt.beancount     every booking (taxde/export_beancount.py), checked by bean-check, shown by Fava
    Export/Haushalt.xbrl, ...     balance sheet and income per year (taxde/export_xbrl.py), checked by Arelle

Nothing here needs those programs: without them the files are written and only the check is left out. They are looked
for on the PATH and in the folders the environment variable PYTAXDE_WERKZEUGE names, separated as in PATH (the Scripts or
bin folder of a virtual environment with `pip install beancount fava arelle-release`; for more see taxde/standards.py).
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import export_beancount, export_xbrl
from .buchfuehrung import befunde, buecher, uebersicht

ORDNER = "Export"
VARIABLE = "PYTAXDE_WERKZEUGE"
ZEIT = 600                                       # seconds a checking program may take


def dateien(b) -> dict:
    """File name -> text."""
    return {export_beancount.DATEI: export_beancount.beancount(b), **export_xbrl.xbrl(b)}


def schreiben(texte: dict, ziel: Path) -> Path:
    ziel.mkdir(parents=True, exist_ok=True)
    for name, t in texte.items():
        (ziel / name).parent.mkdir(exist_ok=True)
        (ziel / name).write_bytes(t if isinstance(t, bytes) else t.encode("utf-8"))
    return ziel


def werkzeug(name: str):
    """The path of a checking program, or None."""
    ordner = os.environ.get(VARIABLE)
    return (shutil.which(name, path=ordner) if ordner else None) or shutil.which(name)


def skript(name: str):
    """A file below one of the folders in PYTAXDE_WERKZEUGE, or None."""
    return next((p for o in os.environ.get(VARIABLE, "").split(os.pathsep) if o and (p := Path(o) / name).is_file()), None)


def lauf(befehl: list) -> tuple:
    r = subprocess.run(befehl, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=ZEIT,
                       env={**os.environ, "PYTHONUTF8": "1"})
    return r.returncode, [z for z in (r.stdout + r.stderr).splitlines() if z.strip()]


# run by the Python of the checking programs: exit 3 without lxml. A schema that names another one by its web address gets the
# file of that name beside it; nothing is loaded from the net. Started with -E and without the current folder in the path, so that
# no file lying there is taken for a module; not with -I, that would also miss an lxml of `pip install --user`
_LXML = """
import sys
sys.path[:] = [p for p in sys.path if p]
import json
from pathlib import Path
from urllib.parse import unquote
try:
    from lxml import etree
except ImportError:
    sys.exit(3)
sys.stdout.reconfigure(encoding="utf-8")
class Daneben(etree.Resolver):
    def __init__(self, ordner):
        self.ordner = ordner
    def resolve(self, url, public_id, context):
        datei = self.ordner / unquote(url).replace(chr(92), "/").rsplit("/", 1)[-1]
        return self.resolve_string(datei.read_bytes(), context, base_url=url) if datei.is_file() else None
for schema, dateien in json.load(open(sys.argv[1], encoding="utf-8")):
    leser = etree.XMLParser(no_network=True)
    leser.resolvers.add(Daneben(Path(schema).parent))
    schema = etree.XMLSchema(etree.parse(schema, leser))
    for datei in dateien:
        schema.validate(etree.parse(datei))
        for f in schema.error_log:
            print(f"{datei}:{f.line}: {f.message}")
"""


def gegen_schemata(paare: list):
    """[(an XML schema, the files to hold against it)]. None (no Python with lxml) | [its findings]."""
    python = werkzeug("python")
    if not python:
        return None
    with tempfile.TemporaryDirectory() as t:
        liste = Path(t) / "liste.json"
        liste.write_text(json.dumps([(str(s), [str(d) for d in dateien]) for s, dateien in paare]), encoding="utf-8")
        code, zeilen = lauf([python, "-E", "-c", _LXML, str(liste)])
    return None if code == 3 else zeilen or ([f"Exit {code}"] if code else [])


def pruefen(ziel: Path) -> list:
    """[(program, what it checks, None (not installed) | [its findings])] for the files in `ziel`."""
    out = []
    p = werkzeug("bean-check")
    zeilen = None
    if p:
        code, zeilen = lauf([p, str(ziel / export_beancount.DATEI)])
        zeilen = zeilen or ([f"Exit {code}"] if code else [])
    out.append(("bean-check", "Buchungen und Kontostände", zeilen))
    p = werkzeug("arelleCmdLine")
    zeilen = None
    if p:
        # its exit status is 0 also for a wrong sum: every line from the level `warning` on is a finding
        code, zeilen = lauf([p, "--file", str(ziel / f"{export_xbrl.NAME}.xbrl"), "--validate", "--calc", "c10",
                             "--workOffline", "--logLevel", "warning"])
        zeilen = zeilen or ([f"Exit {code}"] if code else [])
    out.append(("Arelle", "XBRL-Standard und Summen", zeilen))
    return out


def berichte_pruefen(berichte: list, texte: dict):
    """Arelle on the annual reports themselves (taxde/inline_xbrl.py): it takes the figures out of the pages and adds them up.
    A figure printed twice with two values is a finding too. None (not installed) | [its findings]."""
    p = werkzeug("arelleCmdLine")
    if not p:
        return None
    with tempfile.TemporaryDirectory() as t:                      # beside the schema these very reports were made with
        schreiben(texte, Path(t) / ORDNER)
        for i, d in enumerate(berichte):
            (Path(t) / f"{i}.html").write_bytes(d.read_bytes())
        liste = json.dumps([{"file": str(Path(t) / f"{i}.html")} for i in range(len(berichte))])
        code, zeilen = lauf([p, "--file", liste, "--validate", "--calc", "c11r", "--workOffline", "--logLevel", "warning"])
        for i, d in enumerate(berichte):
            zeilen = [re.sub(rf"(?<![\w.]){i}\.html", lambda _, d=d: d.name, z) for z in zeilen]
    return zeilen or ([f"Exit {code}"] if code else [])


def erstellen(daten: dict) -> tuple:
    """(the files' texts, the overview per year, the books' own findings) -- or None without a household."""
    b = buecher(daten)
    return None if b is None else (dateien(b), uebersicht(b), befunde(b))
