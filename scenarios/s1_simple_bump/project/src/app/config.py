"""Chargement de la configuration du service (format 'clé: valeur')."""

import tinyyaml

DEFAULTS = {"debug": False, "port": 8000, "name": "service"}


def load_config(text: str) -> dict:
	"""Fusionne la configuration lue avec les valeurs par défaut."""
	cfg = dict(DEFAULTS)
	cfg.update(tinyyaml.load(text))
	return cfg
