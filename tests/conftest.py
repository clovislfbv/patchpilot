import shutil
from pathlib import Path

import pytest

from patchpilot.checks import snapshot
from patchpilot.config import load_settings
from patchpilot.registry import Registry, read_pins
from patchpilot.workspace import Workspace


@pytest.fixture(scope="session")
def settings():
	return load_settings()


@pytest.fixture(scope="session")
def registry(settings):
	return Registry(settings.registry_dir)


@pytest.fixture
def make_ws(tmp_path, settings, registry):
	"""Prépare une copie d'un scénario avec ses dépendances installées."""

	def _make(scenario_id: str):
		workdir = tmp_path / scenario_id
		shutil.copytree(settings.scenarios_dir / scenario_id / "project", workdir)
		registry.install_requirements(read_pins(workdir / "requirements.txt"), workdir / ".deps")
		ws = Workspace(workdir, registry)
		return ws, snapshot(workdir)

	return _make


@pytest.fixture
def scenario(settings):
	import json

	def _load(scenario_id: str) -> dict:
		return json.loads((settings.scenarios_dir / scenario_id / "scenario.json").read_text())

	return _load


def write(ws: Workspace, rel: str, content: str) -> None:
	path = Path(ws.workdir) / rel
	path.write_text(content, encoding="utf-8")
