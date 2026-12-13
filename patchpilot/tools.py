"""Déclaration des outils, permissions par rôle et passerelles d'accès (MCP ou locale).

- TOOL_SPECS : schémas JSON des outils (source unique pour MCP et pour Ollama).
- ROLE_TOOLS : scoping des permissions (le relecteur est en lecture seule, etc.).
- MCPToolGateway : lance le serveur MCP du rôle (stdio) et découvre ses outils.
- LocalToolGateway : appel direct, pour les tests unitaires ou en cas de besoin.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import os
import sys
import threading
from pathlib import Path

from .config import ROOT

TOOL_SPECS: dict[str, dict] = {
	"list_files": {
		"description": "Liste les fichiers du projet (ou d'un sous-dossier). Le code des dépendances installées est dans .deps/.",
		"parameters": {
			"type": "object",
			"properties": {"path": {"type": "string", "description": "Sous-dossier relatif, '.' par défaut"}},
			"required": [],
		},
	},
	"read_file": {
		"description": "Lit un fichier texte du projet (chemin relatif, ex. 'src/app/orders.py' ou '.deps/safeparse/__init__.py').",
		"parameters": {
			"type": "object",
			"properties": {"path": {"type": "string", "description": "Chemin relatif du fichier"}},
			"required": ["path"],
		},
	},
	"edit_file": {
		"description": "Remplace un extrait exact (unique) d'un fichier src/**/*.py par un nouveau texte. À privilégier pour les petites modifications.",
		"parameters": {
			"type": "object",
			"properties": {
				"path": {"type": "string", "description": "Fichier sous src/"},
				"old_text": {"type": "string", "description": "Texte exact à remplacer (indentation comprise)"},
				"new_text": {"type": "string", "description": "Texte de remplacement"},
			},
			"required": ["path", "old_text", "new_text"],
		},
	},
	"write_file": {
		"description": "Réécrit entièrement un fichier src/**/*.py (contenu Python complet et valide). Les tests et requirements.txt sont protégés.",
		"parameters": {
			"type": "object",
			"properties": {
				"path": {"type": "string", "description": "Fichier sous src/"},
				"content": {"type": "string", "description": "Nouveau contenu complet du fichier"},
			},
			"required": ["path", "content"],
		},
	},
	"upgrade_package": {
		"description": "Monte une dépendance vers une version du registre local : met à jour requirements.txt et installe. Refuse les conflits de dépendances.",
		"parameters": {
			"type": "object",
			"properties": {
				"name": {"type": "string", "description": "Nom du paquet"},
				"version": {"type": "string", "description": "Version cible exacte, ex. '2.0.0'"},
			},
			"required": ["name", "version"],
		},
	},
	"run_tests": {
		"description": "Lance la suite de tests pytest du projet et renvoie le résultat.",
		"parameters": {"type": "object", "properties": {}, "required": []},
	},
	"audit_deps": {
		"description": "Audit de sécurité des dépendances : vulnérabilités connues, versions corrigées disponibles et leurs prérequis.",
		"parameters": {"type": "object", "properties": {}, "required": []},
	},
	"search_docs": {
		"description": "Recherche dans les CHANGELOG et guides de migration des paquets. Renvoie des passages avec leur source à citer.",
		"parameters": {
			"type": "object",
			"properties": {
				"query": {"type": "string", "description": "Question ou mots-clés, ex. 'safeparse 2.0 parse loads ValueError'"},
				"package": {"type": "string", "description": "Filtrer sur un paquet (optionnel)"},
			},
			"required": ["query"],
		},
	},
}

ROLE_TOOLS: dict[str, list[str]] = {
	# Planificateur : lecture de l'audit et de la documentation uniquement
	"planner": ["audit_deps", "search_docs"],
	# Codeur : seul rôle autorisé à écrire (et seulement dans src/)
	"coder": ["list_files", "read_file", "edit_file", "write_file", "upgrade_package", "run_tests", "audit_deps", "search_docs"],
	# Relecteur : lecture seule, peut relancer les tests
	"reviewer": ["list_files", "read_file", "run_tests", "audit_deps", "search_docs"],
	# Variante mono-agent : mêmes droits que le codeur
	"single": ["list_files", "read_file", "edit_file", "write_file", "upgrade_package", "run_tests", "audit_deps", "search_docs"],
}


def ollama_schema(name: str, description: str, parameters: dict) -> dict:
	return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}


class LocalToolGateway:
	"""Appel direct des outils dans le processus courant (même contrôle de permissions)."""

	transport = "local"

	def __init__(self, workspace, role: str):
		self.workspace = workspace
		self.role = role
		self.allowed = ROLE_TOOLS[role]

	def schemas(self) -> list[dict]:
		return [ollama_schema(n, TOOL_SPECS[n]["description"], TOOL_SPECS[n]["parameters"]) for n in self.allowed]

	def call(self, name: str, arguments: dict) -> str:
		return self.workspace.call(name, arguments, self.allowed)

	def close(self) -> None:
		pass


class MCPToolGateway:
	"""Client MCP synchrone : un serveur MCP (stdio) par rôle, découverte des outils.

	La session MCP vit dans une boucle asyncio dédiée (thread) ; les appels sont
	transmis par une file pour que l'ouverture et la fermeture de la session aient
	lieu dans la même tâche (contrainte d'anyio).
	"""

	transport = "mcp"

	def __init__(self, workdir: Path, role: str, startup_timeout: float = 60):
		self.role = role
		self._queue: asyncio.Queue | None = None
		self._ready: concurrent.futures.Future = concurrent.futures.Future()
		self._loop = asyncio.new_event_loop()
		self._thread = threading.Thread(target=self._loop.run_forever, name=f"mcp-{role}", daemon=True)
		self._thread.start()
		self._main = asyncio.run_coroutine_threadsafe(self._session_main(Path(workdir)), self._loop)
		try:
			self._tools = self._ready.result(timeout=startup_timeout)
		except Exception:
			self.close()
			raise
		self.allowed = [t.name for t in self._tools]

	def _server_env(self) -> dict:
		# Moindre privilège : seules les variables utiles sont transmises au serveur d'outils.
		keep = {"PATH", "HOME", "LANG", "LC_ALL", "SYSTEMROOT"}
		env = {k: v for k, v in os.environ.items() if k in keep or k.startswith("PP_")}
		env["PYTHONPATH"] = str(ROOT)
		env["PYTHONDONTWRITEBYTECODE"] = "1"
		return env

	async def _session_main(self, workdir: Path) -> None:
		from mcp import ClientSession, StdioServerParameters
		from mcp.client.stdio import stdio_client

		params = StdioServerParameters(
			command=sys.executable,
			args=["-m", "patchpilot.mcp_server", "--role", self.role, "--workdir", str(workdir)],
			env=self._server_env(),
			cwd=str(ROOT),
		)
		self._queue = asyncio.Queue()
		try:
			async with stdio_client(params) as (read, write):
				async with ClientSession(read, write) as session:
					await session.initialize()
					listed = await session.list_tools()
					self._ready.set_result(listed.tools)
					while True:
						item = await self._queue.get()
						if item is None:
							break
						name, arguments, future = item
						try:
							result = await session.call_tool(name, arguments)
							text = "\n".join(c.text for c in result.content if getattr(c, "type", "") == "text")
							is_error = getattr(result, "is_error", None) or getattr(result, "isError", False)
							future.set_result(("ERREUR : " + text) if is_error and not text.startswith("ERREUR") else text)
						except Exception as exc:
							future.set_exception(exc)
		except Exception as exc:
			if not self._ready.done():
				self._ready.set_exception(exc)
			raise

	def schemas(self) -> list[dict]:
		return [
			ollama_schema(t.name, t.description or "", dict(getattr(t, "input_schema", None) or getattr(t, "inputSchema", {})))
			for t in self._tools
		]

	def call(self, name: str, arguments: dict, timeout: float = 300) -> str:
		if name not in self.allowed:
			return f"ERREUR : outil '{name}' non exposé par le serveur MCP du rôle {self.role}. Outils : {self.allowed}"
		future: concurrent.futures.Future = concurrent.futures.Future()
		self._loop.call_soon_threadsafe(self._queue.put_nowait, (name, arguments or {}, future))
		return future.result(timeout=timeout)

	def close(self) -> None:
		if self._queue is not None:
			self._loop.call_soon_threadsafe(self._queue.put_nowait, None)
		try:
			self._main.result(timeout=10)
		except Exception:
			pass
		self._loop.call_soon_threadsafe(self._loop.stop)
		self._thread.join(timeout=5)


def open_gateway(transport: str, workspace, role: str):
	if transport == "mcp":
		return MCPToolGateway(workspace.workdir, role)
	return LocalToolGateway(workspace, role)
