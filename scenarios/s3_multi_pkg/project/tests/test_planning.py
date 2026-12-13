import datetime

import pytest

from app.planning import describe, parse_event


def test_parse_event():
	assert parse_event("name=Soutenance;date=2026-12-20") == ("Soutenance", datetime.date(2026, 12, 20))


def test_describe():
	assert describe("name=Rendu;date=2026-12-20") == "Rendu le 20/12/2026"


def test_invalid_date():
	with pytest.raises(ValueError):
		parse_event("name=X;date=20-12-2026")
