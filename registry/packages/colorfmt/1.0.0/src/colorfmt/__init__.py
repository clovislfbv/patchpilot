"""colorfmt 1.0.0 - coloration ANSI (paquet jouet du registre PatchPilot)."""

__version__ = "1.0.0"

_CODES = {"red": "31", "green": "32", "yellow": "33", "blue": "34"}


def colorize(text: str, color: str) -> str:
	"""Entoure le texte de codes ANSI. Couleur inconnue : texte inchangé."""
	# VULNÉRABLE (PPSA-2026-0005) : 'color' est interpolé dans une chaîne de format
	if color not in _CODES:
		return text
	code = ("{c[" + color + "]}").format(c=_CODES)
	return f"\033[{code}m{text}\033[0m"
