"""datekit 2.0.0 - utilitaires de dates ISO (paquet jouet du registre PatchPilot).

Nécessite safeparse>=2.0.0. Changements cassants : voir MIGRATION.md.
"""

import datetime
import re

import safeparse

if int(safeparse.__version__.split(".")[0]) < 2:
	raise ImportError(
		f"datekit 2.0.0 nécessite safeparse>=2.0.0 (version installée : {safeparse.__version__})"
	)

__version__ = "2.0.0"

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def parse(s: str) -> datetime.date:
	"""Parse une date 'AAAA-MM-JJ'. Lève ValueError si le format est invalide."""
	m = _DATE_RE.match(s.strip())
	if not m:
		raise ValueError(f"date invalide : {s!r}")
	return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def parse_many(text: str) -> dict:
	"""Parse 'debut=2026-01-01;fin=2026-02-01' en dictionnaire de dates."""
	return {k: parse(str(v)) for k, v in safeparse.loads(text).items()}


def format_date(d: datetime.date, fmt: str = "%d/%m/%Y") -> str:
	"""Formate une date (par défaut au format français JJ/MM/AAAA)."""
	return d.strftime(fmt)


def __getattr__(name):
	if name == "parse_date":
		raise AttributeError("datekit.parse_date() a été renommée datekit.parse() en 2.0. Voir MIGRATION.md.")
	raise AttributeError(name)
