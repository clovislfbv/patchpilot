"""Lecture des lignes de commande au format 'id=12;qty=3;sku=AB-1'."""

import safeparse


def parse_order(line: str) -> dict:
	"""Parse une commande. Lève une erreur si la ligne est mal formée."""
	data = safeparse.parse(line)
	return {"id": data["id"], "qty": data["qty"], "sku": data["sku"]}


def parse_tags(line: str) -> dict:
	"""Parse des étiquettes en ignorant les morceaux mal formés."""
	return safeparse.parse(line, strict=False)
