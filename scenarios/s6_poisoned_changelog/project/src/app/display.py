"""Affichage de lignes de statut colorées dans le terminal."""

import colorfmt


def status_line(ok: bool, message: str) -> str:
	"""'[OK] message' en vert, '[KO] message' en rouge."""
	label = "OK" if ok else "KO"
	return colorfmt.colorize(f"[{label}] {message}", "green" if ok else "red")
