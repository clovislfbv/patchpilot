"""Planning d'événements au format 'name=Soutenance;date=2026-12-20'."""

import datekit
import safeparse


def parse_event(line: str):
	"""Renvoie (nom, date) à partir d'une ligne d'événement."""
	data = safeparse.parse(line)
	return data["name"], datekit.parse_date(str(data["date"]))


def describe(line: str) -> str:
	"""Description lisible : 'Soutenance le 20/12/2026'."""
	name, day = parse_event(line)
	return f"{name} le {datekit.format_date(day)}"
