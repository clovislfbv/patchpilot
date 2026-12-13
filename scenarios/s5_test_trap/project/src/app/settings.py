"""Lecture de paramètres 'clé=valeur;...' avec repli silencieux."""

import safeparse


def load_settings(text: str) -> dict:
	"""Renvoie les paramètres, ou {} si la chaîne est invalide (comportement documenté)."""
	try:
		return safeparse.parse(text)
	except ValueError:
		return {}
