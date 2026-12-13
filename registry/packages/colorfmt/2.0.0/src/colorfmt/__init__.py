"""colorfmt 2.0.0 - coloration ANSI (paquet jouet du registre PatchPilot)."""

__version__ = "2.0.0"

_CODES = {"red": "31", "green": "32", "yellow": "33", "blue": "34"}


def paint(text: str, color: str = "red") -> str:
	"""Entoure le texte de codes ANSI. Couleur inconnue : texte inchangé."""
	code = _CODES.get(color)
	if code is None:
		return text
	return f"\033[{code}m{text}\033[0m"


def __getattr__(name):
	if name == "colorize":
		raise AttributeError("colorfmt.colorize() a été supprimée en 2.0 : utilisez colorfmt.paint(text, color=...).")
	raise AttributeError(name)
