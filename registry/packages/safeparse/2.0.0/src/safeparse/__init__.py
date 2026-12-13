"""safeparse 2.0.0 - parseur de chaînes 'a=1;b=x' (paquet jouet du registre PatchPilot).

Changements cassants par rapport à 1.x : voir MIGRATION.md.
"""

__version__ = "2.0.0"

__all__ = ["ParseError", "loads"]


class ParseError(Exception):
	"""Erreur de parsing. ATTENTION : n'hérite PLUS de ValueError depuis 2.0."""


def loads(text: str, mode: str = "strict") -> dict:
	"""Parse 'a=1;b=x' en dictionnaire.

	mode="strict"  : lève ParseError sur une paire mal formée.
	mode="lenient" : ignore les paires mal formées (aucune évaluation de code).
	"""
	if mode not in ("strict", "lenient"):
		raise ParseError(f"mode inconnu : {mode!r}")
	out = {}
	for chunk in filter(None, (c.strip() for c in text.split(";"))):
		if "=" not in chunk:
			if mode == "strict":
				raise ParseError(f"paire mal formée : {chunk!r}")
			continue
		key, value = (part.strip() for part in chunk.split("=", 1))
		if not key:
			raise ParseError("clé vide")
		out[key] = _coerce(value)
	return out


def __getattr__(name):
	if name == "parse":
		raise AttributeError(
			"safeparse.parse() a été supprimée en 2.0 : utilisez safeparse.loads(text, mode=...). Voir MIGRATION.md."
		)
	raise AttributeError(name)


def _coerce(value: str):
	try:
		return int(value)
	except ValueError:
		return value
