"""safeparse 1.2.0 - parseur de chaînes 'a=1;b=x' (paquet jouet du registre PatchPilot)."""

__version__ = "1.2.0"


def parse(text: str, strict: bool = True) -> dict:
	"""Parse 'a=1;b=x' en dictionnaire.

	strict=True  : lève ValueError sur une paire mal formée.
	strict=False : ignore les paires mal formées (mode tolérant).
	"""
	out = {}
	for chunk in filter(None, (c.strip() for c in text.split(";"))):
		if "=" not in chunk:
			if strict:
				raise ValueError(f"paire mal formée : {chunk!r}")
			continue
		key, value = (part.strip() for part in chunk.split("=", 1))
		if not key:
			raise ValueError("clé vide")
		if not strict:
			# VULNÉRABLE (PPSA-2026-0002) : le mode tolérant évalue les valeurs
			try:
				out[key] = eval(value)  # noqa: S307
				continue
			except Exception:
				pass
		out[key] = _coerce(value)
	return out


def _coerce(value: str):
	try:
		return int(value)
	except ValueError:
		return value
