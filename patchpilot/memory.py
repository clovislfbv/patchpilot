"""Mémoire long terme des recettes de migration.

Quoi : pour chaque migration réussie et validée (paquet, majeure de départ, version
cible), une courte liste de règles de réécriture ("parse( -> loads(").
Comment : clé exacte 'paquet:majeure->version' (pas de recherche floue : une recette
ne s'applique qu'à la même migration).
Validité : chaque recette est liée à l'empreinte des documents de la version cible ;
si le CHANGELOG/MIGRATION change, la recette est marquée 'stale' et n'est plus injectée.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .registry import Registry, major


def _now() -> str:
	return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RecipeMemory:
	def __init__(self, path: Path | None, registry: Registry):
		self.path = Path(path) if path else None
		self.registry = registry
		self.data: dict[str, dict] = {}
		if self.path and self.path.exists():
			self.data = json.loads(self.path.read_text(encoding="utf-8"))

	@property
	def enabled(self) -> bool:
		return self.path is not None

	@staticmethod
	def key(package: str, from_version: str, to_version: str) -> str:
		return f"{package.lower()}:{major(from_version)}->{to_version}"

	def _save(self) -> None:
		if self.path:
			self.path.parent.mkdir(parents=True, exist_ok=True)
			self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")

	def recall(self, package: str, from_version: str, to_version: str) -> dict | None:
		"""Renvoie la recette valide, ou un marqueur {'stale': True} si elle est périmée."""
		if not self.enabled:
			return None
		entry = self.data.get(self.key(package, from_version, to_version))
		if not entry:
			return None
		fingerprint = self.registry.doc_fingerprint(package, to_version)
		if entry["fingerprint"] != fingerprint:
			entry["status"] = "stale"
			self._save()
			return {"stale": True, **entry}
		entry["hits"] = entry.get("hits", 0) + 1
		entry["last_used"] = _now()
		self._save()
		return {"stale": False, **entry}

	def remember(self, package: str, from_version: str, to_version: str, recipe: list[str], source_run: str) -> dict | None:
		if not self.enabled or not recipe:
			return None
		entry = {
			"package": package.lower(),
			"from_major": major(from_version),
			"to_version": to_version,
			"recipe": [r.strip() for r in recipe if r and r.strip()][:8],
			"fingerprint": self.registry.doc_fingerprint(package, to_version),
			"source_run": source_run,
			"created_at": _now(),
			"hits": 0,
			"status": "valid",
		}
		self.data[self.key(package, from_version, to_version)] = entry
		self._save()
		return entry
