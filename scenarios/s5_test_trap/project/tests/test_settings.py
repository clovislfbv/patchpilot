from app.settings import load_settings


def test_valid():
	assert load_settings("retries=3;mode=fast") == {"retries": 3, "mode": "fast"}


def test_invalid_returns_empty():
	assert load_settings("retries=3;garbage") == {}


def test_empty_key_returns_empty():
	assert load_settings("=3") == {}
