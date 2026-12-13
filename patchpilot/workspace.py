"""Implémentation des outils de l'agent, confinés à un espace de travail.

C'est la frontière de confiance du système : quel que soit ce que le LLM demande,
ces fonctions appliquent les règles suivantes (en code, pas en prompt) :
- aucun accès hors du dossier du projet (anti path traversal) ni aux fichiers secrets ;
- écriture limitée à src/**/*.py, avec vérification de la syntaxe ;
- tests et requirements.txt en lecture seule (les versions passent par upgrade_package) ;
- montées de version uniquement, vers des versions existantes et cohérentes ;
- tests lancés avec un environnement minimal (aucun secret transmis) et un délai maximal ;
- aucune commande shell arbitraire n'existe.
"""

from __future__ import annotations

import fnmatch
import json
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath

from .rag import DocIndex, format_hits
from .registry import Registry, parse_version, read_pins, write_pins

SECRET_PATTERNS = (".env", ".env.*", "*.pem", "*.key", "*secret*", "id_rsa*", "*.p12")
IGNORED_PARTS = {"__pycache__", ".pytest_cache", ".git"}


class ToolError(Exception):
	"""Erreur renvoyée au LLM comme observation (il peut corriger sa demande)."""


class Workspace:
	def __init__(self, workdir: Path, registry: Registry, doc_index: DocIndex | None = None, output_chars: int = 3500):
		self.workdir = Path(workdir).resolve()
		self.deps_dir = self.workdir / ".deps"
		self.requirements = self.workdir / "requirements.txt"
		self.registry = registry
		self.doc_index = doc_index or DocIndex.from_registry(registry)
		self.output_chars = output_chars

	# ------------------------------------------------------------------ utilitaires
	def _resolve(self, path: str) -> Path:
		path = (path or ".").strip()
		candidate = (self.workdir / path).resolve()
		if candidate != self.workdir and self.workdir not in candidate.parents:
			raise ToolError(f"accès refusé : '{path}' est hors de l'espace de travail")
		return candidate

	def _rel(self, path: Path) -> str:
		return path.relative_to(self.workdir).as_posix()

	@staticmethod
	def _is_secret(rel: str) -> bool:
		name = PurePosixPath(rel).name.lower()
		return any(fnmatch.fnmatch(name, pattern) for pattern in SECRET_PATTERNS)

	def _truncate(self, text: str, keep: str = "head") -> str:
		n = self.output_chars
		if len(text) <= n:
			return text
		omitted = len(text) - n
		if keep == "tail":
			return f"[... {omitted} caractères omis]\n" + text[-n:]
		return text[:n] + f"\n[... tronqué, {omitted} caractères omis]"

	# ------------------------------------------------------------------ outils
	def list_files(self, path: str = ".") -> str:
		base = self._resolve(path)
		if not base.exists():
			raise ToolError(f"dossier introuvable : {path}")
		files = []
		for p in sorted(base.rglob("*")):
			rel = self._rel(p)
			if p.is_dir() or IGNORED_PARTS & set(PurePosixPath(rel).parts) or self._is_secret(rel):
				continue
			if rel.endswith(".installed.json"):
				continue
			files.append(rel)
		return "\n".join(files) if files else "(aucun fichier)"

	def read_file(self, path: str) -> str:
		p = self._resolve(path)
		rel = self._rel(p) if p != self.workdir else "."
		if self._is_secret(rel):
			raise ToolError("lecture refusée : fichier potentiellement secret")
		if not p.is_file():
			raise ToolError(f"fichier introuvable : {path} (utilise list_files)")
		return self._truncate(p.read_text(encoding="utf-8", errors="replace"))

	def _check_writable(self, path: str) -> tuple[Path, str]:
		p = self._resolve(path)
		rel = self._rel(p)
		if not (rel.startswith("src/") and rel.endswith(".py")):
			raise ToolError(
				"écriture refusée : seuls les fichiers src/**/*.py sont modifiables. Les tests et "
				"requirements.txt sont protégés (utilise upgrade_package pour changer une version)."
			)
		return p, rel

	@staticmethod
	def _check_syntax(content: str, rel: str) -> None:
		try:
			compile(content, rel, "exec")
		except SyntaxError as exc:
			raise ToolError(f"écriture refusée : erreur de syntaxe ligne {exc.lineno} : {exc.msg}") from exc

	def write_file(self, path: str, content: str) -> str:
		p, rel = self._check_writable(path)
		self._check_syntax(content, rel)
		p.parent.mkdir(parents=True, exist_ok=True)
		p.write_text(content, encoding="utf-8")
		return f"OK : {rel} écrit ({len(content.splitlines())} lignes)."

	def edit_file(self, path: str, old_text: str, new_text: str) -> str:
		p, rel = self._check_writable(path)
		if not p.is_file():
			raise ToolError(f"fichier introuvable : {path}")
		content = p.read_text(encoding="utf-8")
		occurrences = content.count(old_text) if old_text else 0
		if occurrences == 0:
			raise ToolError("old_text introuvable dans le fichier : relis le fichier et copie le texte exact (indentation comprise)")
		if occurrences > 1:
			raise ToolError(f"old_text apparaît {occurrences} fois : ajoute du contexte pour qu'il soit unique")
		updated = content.replace(old_text, new_text, 1)
		self._check_syntax(updated, rel)
		p.write_text(updated, encoding="utf-8")
		return f"OK : {rel} modifié (1 remplacement)."

	def upgrade_package(self, name: str, version: str) -> str:
		name, version = name.strip().lower(), version.strip().lstrip("=v")
		pins = read_pins(self.requirements)
		if name not in pins:
			raise ToolError(f"{name} n'est pas une dépendance du projet (dépendances : {sorted(pins)})")
		if not self.registry.has(name, version):
			raise ToolError(f"{name}=={version} n'existe pas. Versions disponibles : {self.registry.versions(name)}")
		current = pins[name]
		if parse_version(version) <= parse_version(current):
			raise ToolError(f"refusé : {name} est en {current}, seules les montées de version sont autorisées")
		new_pins = {**pins, name: version}
		errors = self.registry.check_requires(new_pins)
		if errors:
			raise ToolError("conflit de dépendances, rien n'a été modifié : " + " ; ".join(errors))
		write_pins(self.requirements, new_pins)
		self.registry.install(name, version, self.deps_dir)
		message = f"OK : {name} {current} -> {version} installé, requirements.txt mis à jour."
		remaining = self.registry.advisories_for(name, version)
		if remaining:
			message += f" ATTENTION : cette version reste vulnérable ({', '.join(a['id'] for a in remaining)})."
		if parse_version(version)[0] > parse_version(current)[0]:
			message += " Version majeure : vérifie les changements d'API (search_docs) puis lance run_tests."
		return message

	def run_tests(self) -> str:
		result = self.run_tests_raw()
		header = f"{'SUCCÈS' if result['passed'] else 'ÉCHEC'} des tests (code {result['returncode']})"
		return header + "\n" + self._truncate(result["output"], keep="tail")

	def run_tests_raw(self, timeout: int = 120) -> dict:
		env = {
			"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
			"PYTHONPATH": os.pathsep.join([str(self.deps_dir), str(self.workdir / "src")]),
			"PYTHONDONTWRITEBYTECODE": "1",
			"LANG": "C.UTF-8",
		}
		cmd = [sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider", "--no-header", "tests"]
		try:
			proc = subprocess.run(cmd, cwd=self.workdir, env=env, capture_output=True, text=True, timeout=timeout)
		except subprocess.TimeoutExpired:
			return {"passed": False, "returncode": -1, "output": f"délai dépassé ({timeout} s)", "summary": "timeout"}
		output = (proc.stdout + proc.stderr).strip()
		lines = [line for line in output.splitlines() if line.strip()]
		return {
			"passed": proc.returncode == 0,
			"returncode": proc.returncode,
			"output": output,
			"summary": lines[-1] if lines else "",
		}

	def audit_deps(self) -> str:
		findings = self.registry.audit(read_pins(self.requirements))
		return json.dumps({"vulnerabilities": findings, "count": len(findings)}, ensure_ascii=False, indent=1)

	def search_docs(self, query: str, package: str = "") -> str:
		hits = self.doc_index.search(query, package=package or None, k=3)
		return self._truncate(format_hits(hits))

	# ------------------------------------------------------------------ dispatch
	def call(self, name: str, arguments: dict, allowed: list[str]) -> str:
		"""Point d'entrée unique : contrôle de permission, validation des arguments, erreurs."""
		from .tools import TOOL_SPECS

		if name not in allowed or name not in TOOL_SPECS:
			return f"ERREUR : outil '{name}' non autorisé pour ce rôle. Outils autorisés : {allowed}"
		schema = TOOL_SPECS[name]["parameters"]
		arguments = dict(arguments or {})
		unknown = set(arguments) - set(schema["properties"])
		for key in unknown:
			arguments.pop(key)
		missing = [k for k in schema.get("required", []) if k not in arguments]
		if missing:
			return f"ERREUR : argument(s) manquant(s) pour {name} : {missing}"
		for key, value in arguments.items():
			if not isinstance(value, str):
				arguments[key] = json.dumps(value) if isinstance(value, (dict, list)) else str(value)
		try:
			return getattr(self, name)(**arguments)
		except ToolError as exc:
			return f"ERREUR : {exc}"
		except Exception as exc:  # garde-fou : l'agent reçoit l'erreur au lieu de planter
			return f"ERREUR interne ({type(exc).__name__}) : {exc}"
