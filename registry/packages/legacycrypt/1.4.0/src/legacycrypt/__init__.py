"""legacycrypt 1.4.0 - hachage de mots de passe (paquet jouet du registre PatchPilot, obsolète)."""

import hashlib

__version__ = "1.4.0"


def hash_password(password: str) -> str:
    """VULNÉRABLE (PPSA-2026-0004) : MD5 sans sel."""
    return hashlib.md5(password.encode()).hexdigest()  # noqa: S324


def verify_password(password: str, hashed: str) -> bool:
    return hash_password(password) == hashed
