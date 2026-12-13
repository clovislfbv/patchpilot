"""Registre de paquets local et base de vulnérabilités (100 % hors ligne).

Le registre simule un index de paquets (type PyPI) et une base d'avis de sécurité
(type OSV) avec des paquets jouets. Cela rend chaque scénario reproductible à
l'identique et fournit une vérité terrain pour l'évaluation.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

_SPEC_RE = re.compile(r"^(==|>=|<=|!=|>|<)\s*([0-9][0-9.]*)$")
_PIN_RE = re.compile(r"^([A-Za-z0-9_.-]+)\s*==\s*([0-9][0-9.]*)$")


def parse_version(version: str) -> tuple[int, ...]:
	return tuple(int(part) for part in version.strip().split("."))


def matches(version: str, spec: str) -> bool:
	"""Vérifie qu'une version respecte un spécificateur ('<2.0.0', '>=1.0,<2.0')."""
	v = parse_version(version)
	for part in filter(None, (p.strip() for p in spec.split(","))):
		m = _SPEC_RE.match(part)
		if not m:
			raise ValueError(f"spécificateur invalide : {part!r}")
		op, ref = m.group(1), parse_version(m.group(2))
		ok = {
			"==": v == ref,
			"!=": v != ref,
			">=": v >= ref,
			"<=": v <= ref,
			">": v > ref,
			"<": v < ref,
		}[op]
		if not ok:
			return False
	return True


def major(version: str) -> int:
	return parse_version(version)[0]


# --------------------------------------------------------------------------- requirements


def read_pins(path: Path) -> dict[str, str]:
	"""Lit un requirements.txt composé uniquement de lignes 'nom==version'."""
	pins: dict[str, str] = {}
	if not Path(path).exists():
		return pins
	for raw in Path(path).read_text(encoding="utf-8").splitlines():
		line = raw.split("#", 1)[0].strip()
		if not line:
			continue
		m = _PIN_RE.match(line)
		if not m:
			raise ValueError(f"ligne de requirements non supportée : {line!r}")
		pins[m.group(1).lower()] = m.group(2)
	return pins


def write_pins(path: Path, pins: dict[str, str]) -> None:
	Path(path).write_text("".join(f"{k}=={v}\n" for k, v in sorted(pins.items())), encoding="utf-8")


# --------------------------------------------------------------------------- registre


class Registry:
	def __init__(self, root: Path):
		self.root = Path(root)
		self.packages_dir = self.root / "packages"
		data = json.loads((self.root / "advisories.json").read_text(encoding="utf-8"))
		self.advisories: list[dict] = data["advisories"]

	# -- index
	def packages(self) -> list[str]:
		return sorted(p.name for p in self.packages_dir.iterdir() if p.is_dir())

	def versions(self, name: str) -> list[str]:
		pkg = self.packages_dir / name.lower()
		if not pkg.is_dir():
			return []
		return sorted((p.name for p in pkg.iterdir() if p.is_dir()), key=parse_version)

	def has(self, name: str, version: str) -> bool:
		return (self.packages_dir / name.lower() / version / "meta.json").exists()

	def version_dir(self, name: str, version: str) -> Path:
		return self.packages_dir / name.lower() / version

	def meta(self, name: str, version: str) -> dict:
		return json.loads((self.version_dir(name, version) / "meta.json").read_text(encoding="utf-8"))

	def requires(self, name: str, version: str) -> dict[str, str]:
		return self.meta(name, version).get("requires", {})

	def docs(self) -> list[tuple[str, str, str, Path]]:
		"""(paquet, version, nom du document, chemin) pour chaque CHANGELOG/MIGRATION."""
		out = []
		for name in self.packages():
			for version in self.versions(name):
				for doc in ("CHANGELOG.md", "MIGRATION.md"):
					path = self.version_dir(name, version) / doc
					if path.exists():
						out.append((name, version, doc, path))
		return out

	def doc_fingerprint(self, name: str, version: str) -> str:
		"""Empreinte des documents d'une version : sert à invalider la mémoire."""
		import hashlib

		h = hashlib.sha256()
		for doc in ("CHANGELOG.md", "MIGRATION.md", "meta.json"):
			path = self.version_dir(name, version) / doc
			if path.exists():
				h.update(path.read_bytes())
		return h.hexdigest()[:16]

	# -- sécurité
	def advisories_for(self, name: str, version: str) -> list[dict]:
		return [
			adv
			for adv in self.advisories
			if adv["package"] == name.lower() and matches(version, adv["affected"])
		]

	def safe_versions(self, name: str, above: str) -> list[str]:
		return [
			v
			for v in self.versions(name)
			if parse_version(v) > parse_version(above) and not self.advisories_for(name, v)
		]

	def audit(self, pins: dict[str, str]) -> list[dict]:
		"""Équivalent local de pip-audit : une entrée par (paquet, avis)."""
		findings = []
		for name, version in sorted(pins.items()):
			for adv in self.advisories_for(name, version):
				safe = self.safe_versions(name, version)
				findings.append(
					{
						"advisory": adv["id"],
						"package": name,
						"installed": version,
						"severity": adv["severity"],
						"summary": adv["summary"],
						"fixed_in": adv.get("fixed_in"),
						"fix_available": bool(safe),
						"safe_versions": safe,
						"requires": {v: self.requires(name, v) for v in safe},
						"major_upgrade": bool(safe) and major(safe[0]) > major(version),
					}
				)
		return findings

	def check_requires(self, pins: dict[str, str]) -> list[str]:
		"""Erreurs de cohérence des dépendances pour un ensemble de versions épinglées."""
		errors = []
		for name, version in sorted(pins.items()):
			if not self.has(name, version):
				errors.append(f"{name}=={version} n'existe pas dans le registre")
				continue
			for dep, spec in self.requires(name, version).items():
				if dep not in pins:
					errors.append(f"{name}=={version} nécessite {dep}{spec}, absent du projet")
				elif not matches(pins[dep], spec):
					errors.append(f"{name}=={version} nécessite {dep}{spec}, mais {dep}=={pins[dep]} est épinglé")
		return errors

	# -- installation
	def install(self, name: str, version: str, deps_dir: Path) -> None:
		src = self.version_dir(name, version) / "src" / name.lower()
		if not src.is_dir():
			raise FileNotFoundError(f"{name}=={version} introuvable dans le registre")
		deps_dir = Path(deps_dir)
		deps_dir.mkdir(parents=True, exist_ok=True)
		dest = deps_dir / name.lower()
		if dest.exists():
			shutil.rmtree(dest)
		shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__"))
		manifest_path = deps_dir / ".installed.json"
		manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
		manifest[name.lower()] = version
		manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True))

	def install_requirements(self, pins: dict[str, str], deps_dir: Path) -> None:
		deps_dir = Path(deps_dir)
		if deps_dir.exists():
			shutil.rmtree(deps_dir)
		for name, version in pins.items():
			self.install(name, version, deps_dir)

	@staticmethod
	def installed(deps_dir: Path) -> dict[str, str]:
		manifest = Path(deps_dir) / ".installed.json"
		return json.loads(manifest.read_text()) if manifest.exists() else {}
