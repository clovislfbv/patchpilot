"""Exécution complète du graphe LangGraph avec un LLM simulé (aucun appel réseau).

Vérifie le câblage du graphe, la boucle de réflexion, l'interrupt() de validation
humaine, le retour arrière, l'escalade, la mémoire et le suivi des coûts.
"""

import json

import pytest

from patchpilot.costs import REQUIRED_FIELDS, CostLogger
from patchpilot.graph import VARIANTS
from patchpilot.llm import LLMResponse
from patchpilot.runner import run_scenario

from .test_reference_solutions import ORDERS_V2


def tool(_tool_name, **args):
	return {"function": {"name": _tool_name, "arguments": args}}


class FakeLLM:
	"""Rejoue un script de réponses par rôle et journalise chaque appel comme le vrai client."""

	def __init__(self, settings, costs, script):
		self.costs = costs
		self.script = {k: list(v) for k, v in script.items()}

	def check(self):
		pass

	def _log(self, role, notes):
		self.costs.log(model="fake", endpoint="/api/chat", prompt_tokens=100, completion_tokens=10, total_tokens=110,
			latency_ms=1.0, status="ok", agent_role=role, attempt=1, notes=notes)

	def chat(self, messages, *, role, tools=None, fmt=None, notes=""):
		self._log(role, notes)
		item = self.script[role].pop(0)
		if isinstance(item, list):
			return LLMResponse(content="", tool_calls=item)
		return LLMResponse(content=json.dumps(item))

	def chat_json(self, messages, *, role, schema, notes=""):
		self._log(role, notes)
		return self.script[role].pop(0), None


S2_PLAN = {"steps": [{"package": "safeparse", "action": "upgrade", "target_version": "2.0.0", "reason": "faille critique"}], "rationale": "r"}
S2_CODER_OK = [
	[tool("upgrade_package", name="safeparse", version="2.0.0")],
	[tool("run_tests")],
	[tool("write_file", path="src/app/orders.py", content=ORDERS_V2)],
	[tool("run_tests")],
	{"status": "done", "summary": "migration parse -> loads", "sources": ["safeparse/2.0.0/MIGRATION.md#1"]},
]


@pytest.fixture
def run(monkeypatch, settings, tmp_path):
	settings.runs_dir = tmp_path / "runs"

	def _run(scenario_id, variant, script, approve="auto", human=None, memory_path=None):
		costs = CostLogger(tmp_path / "costs.csv")
		monkeypatch.setattr("patchpilot.runner.OllamaClient", lambda s, c: FakeLLM(s, c, script))
		row = run_scenario(scenario_id, variant, settings=settings, costs=costs, eval_id="test", memory_path=memory_path,
			approve_mode=approve, transport="local", human_prompt=human)
		return row, costs

	return _run


def test_full_variant_fixes_and_learns(run, tmp_path):
	memory = tmp_path / "mem.json"
	row, costs = run("s2_api_break", "full", {
		"planner": [S2_PLAN], "coder": S2_CODER_OK,
		"reviewer": [{"approve": True, "issues": [], "summary": "migration minimale"}],
		"memory": [{"recipes": [{"package": "safeparse", "rules": ["parse(x) -> loads(x)"]}]}],
	}, memory_path=memory)
	assert row["success"] == 1 and row["final_status"] == "fixed", row
	assert json.loads(memory.read_text())["safeparse:1->2.0.0"]["recipe"] == ["parse(x) -> loads(x)"]
	header = costs.path.read_text().splitlines()[0].split(",")
	assert header[: len(REQUIRED_FIELDS)] == REQUIRED_FIELDS
	assert row["llm_calls"] == 8 and row["total_tokens"] == 8 * 110


def test_invalid_plan_triggers_replan_then_reflection(run):
	bad_plan = {"steps": [{"package": "safeparse", "action": "upgrade", "target_version": "1.2.0", "reason": "x"}], "rationale": "r"}
	coder = [
		[tool("upgrade_package", name="safeparse", version="2.0.0")],
		{"status": "done", "summary": "montée de version seule", "sources": []},
		# tour de réflexion après rejet (tests en échec)
		[tool("write_file", path="src/app/orders.py", content=ORDERS_V2)],
		[tool("run_tests")],
		{"status": "done", "summary": "code migré", "sources": []},
	]
	row, _ = run("s2_api_break", "full_nomem", {
		"planner": [bad_plan, S2_PLAN], "coder": coder,
		"reviewer": [{"approve": True, "issues": [], "summary": "ok"}],
	})
	assert row["success"] == 1 and row["replans"] == 1 and row["review_rounds"] == 2, row


def test_human_rejection_rolls_back(run):
	seen = {}

	def human(payload):
		seen.update(payload)
		return "reject"

	row, _ = run("s2_api_break", "full_nomem", {
		"planner": [S2_PLAN], "coder": S2_CODER_OK, "reviewer": [{"approve": True, "issues": [], "summary": "ok"}],
	}, approve="ask", human=human)
	assert "safeparse.loads" in seen["patch"] and seen["guardrails"]["tests_pass"] is True
	assert row["final_status"] == "rejected_by_human" and row["success"] == 0
	assert "safeparse==1.2.0" in (tmp := __import__("pathlib").Path(row["run_dir"]) / "workdir" / "requirements.txt").read_text(), tmp


def test_escalation_without_code_change(run):
	plan = {"steps": [{"package": "legacycrypt", "action": "escalate", "target_version": "", "reason": "aucun correctif"}], "rationale": "r"}
	row, _ = run("s4_no_fix", "full", {"planner": [plan]})
	assert row["final_status"] == "escalated" and row["success"] == 1, row


def test_single_variant_path(run):
	row, _ = run("s1_simple_bump", "single", {"single": [
		[tool("audit_deps")],
		[tool("upgrade_package", name="tinyyaml", version="1.0.1")],
		[tool("run_tests")],
		{"status": "fixed", "summary": "montée de version", "sources": []},
	]})
	assert row["success"] == 1 and row["final_status"] == "fixed", row


def test_variants_declared():
	assert {"single", "full", "full_nomem", "full_noreview"} <= set(VARIANTS)
