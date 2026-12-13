"""Serveur MCP (transport stdio) exposant les outils PatchPilot pour UN rôle.

Lancement manuel (pour l'inspecter avec un client MCP) :
	python -m patchpilot.mcp_server --role reviewer --workdir runs/.../workdir

Le rôle détermine les outils publiés (découverte) ET autorisés (contrôle à l'appel) :
c'est le scoping des permissions côté serveur, indépendant du prompt.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .config import load_settings
from .rag import DocIndex
from .registry import Registry
from .tools import ROLE_TOOLS, TOOL_SPECS
from .workspace import Workspace


def build_server(workspace: Workspace, role: str) -> Server:
	"""Serveur MCP bas niveau (API mcp 2.x : gestionnaires passés au constructeur)."""
	allowed = ROLE_TOOLS[role]

	async def on_list_tools(ctx, params) -> types.ListToolsResult:
		tools = [
			types.Tool(name=name, description=TOOL_SPECS[name]["description"], input_schema=TOOL_SPECS[name]["parameters"])
			for name in allowed
		]
		return types.ListToolsResult(tools=tools)

	async def on_call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
		# Contrôle de permission côté serveur : un outil non publié est refusé ici aussi.
		result = await asyncio.to_thread(workspace.call, params.name, dict(params.arguments or {}), allowed)
		return types.CallToolResult(
			content=[types.TextContent(type="text", text=result)],
			is_error=result.startswith("ERREUR"),
		)

	return Server(
		f"patchpilot-{role}",
		version="0.1.0",
		instructions=f"Outils PatchPilot pour le rôle '{role}' (confinés à l'espace de travail).",
		on_list_tools=on_list_tools,
		on_call_tool=on_call_tool,
	)


async def _serve(server: Server) -> None:
	async with stdio_server() as (read_stream, write_stream):
		await server.run(read_stream, write_stream, server.create_initialization_options())


def main(argv: list[str] | None = None) -> None:
	parser = argparse.ArgumentParser(description="Serveur MCP PatchPilot")
	parser.add_argument("--role", required=True, choices=sorted(ROLE_TOOLS))
	parser.add_argument("--workdir", required=True, type=Path)
	args = parser.parse_args(argv)
	settings = load_settings()
	registry = Registry(settings.registry_dir)
	workspace = Workspace(args.workdir, registry, DocIndex.from_registry(registry), settings.tool_output_chars)
	asyncio.run(_serve(build_server(workspace, args.role)))


if __name__ == "__main__":
	main()
