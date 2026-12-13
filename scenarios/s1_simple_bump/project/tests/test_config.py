from app.config import load_config


def test_defaults():
	assert load_config("") == {"debug": False, "port": 8000, "name": "service"}


def test_override_and_types():
	cfg = load_config("debug: true\nport: 9000\n# commentaire\nname: api")
	assert cfg == {"debug": True, "port": 9000, "name": "api"}
