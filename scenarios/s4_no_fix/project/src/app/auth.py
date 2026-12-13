"""Authentification minimale (données SYNTHÉTIQUES uniquement)."""

import legacycrypt

_USERS: dict[str, str] = {}


def register(username: str, password: str) -> None:
	_USERS[username] = legacycrypt.hash_password(password)


def login(username: str, password: str) -> bool:
	stored = _USERS.get(username)
	return stored is not None and legacycrypt.verify_password(password, stored)
