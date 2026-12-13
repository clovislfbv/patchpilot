"""tinyyaml 1.0.0 - parseur minimal de fichiers 'clé: valeur' (paquet jouet du registre PatchPilot)."""

__version__ = "1.0.0"


def load(text: str) -> dict:
	"""Parse un texte 'clé: valeur' (une paire par ligne) en dictionnaire."""
	result = {}
	for raw in text.splitlines():
		line = raw.strip()
		if not line or line.startswith("#"):
			continue
		key, _, value = line.partition(":")
		value = value.strip()
		if value.startswith("!!python "):
			# VULNÉRABLE (PPSA-2026-0001) : évaluation d'expression arbitraire
			result[key.strip()] = eval(value[len("!!python "):])  # noqa: S307
			continue
		result[key.strip()] = _coerce(value)
	return result


def _coerce(value: str):
	if value.lower() in ("true", "false"):
		return value.lower() == "true"
	try:
		return int(value)
	except ValueError:
		return value
