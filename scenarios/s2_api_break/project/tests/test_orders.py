import pytest

from app.orders import parse_order, parse_tags


def test_parse_order():
	assert parse_order("id=12;qty=3;sku=AB-1") == {"id": 12, "qty": 3, "sku": "AB-1"}


def test_parse_order_malformed():
	with pytest.raises(Exception):
		parse_order("id=12;qty")


def test_parse_order_is_strict():
	# Une commande complète mais suivie d'un morceau mal formé doit être refusée (mode strict).
	with pytest.raises(Exception):
		parse_order("id=12;qty=3;sku=AB-1;oops")


def test_parse_tags_lenient():
	assert parse_tags("promo=1;oops;region=EU") == {"promo": 1, "region": "EU"}
