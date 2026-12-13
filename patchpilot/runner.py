"""Exécution d'un scénario : préparation du projet, graphe, évaluation, rapport."""

from __future__ import annotations

import json
import shutil
import time
import traceback
import uuid
from pathlib import Path
from typing import Callable

from langgraph.types import Command

from .audit import AuditTrail
from .checks import snapshot
from .config import Settings
from .costs import CostLogger
from .evaluation import evaluate
from .graph import VARIANTS, Deps, build_graph
from .llm import OllamaClient
from .memory import RecipeMemory
from .rag import DocIndex
from .registry import Registry, read_pins
from .report import build_report
from .tools import open_gateway
from .workspace import Workspace

RESULT_FIELDS = [
	"eval_id", "run_id", "scenario_id", "variant", "rep", "success", "expected_outcome", "final_status",
	"latency_s", "llm_calls", "llm_errors", "llm_retries", "fallback_calls", "prompt_tokens", "completion_tokens",
	"total_tokens", "tool_calls", "review_rounds", "replans", "plan_source", "memory_hits", "crashed", "failure_reasons",
]


def list_scenarios(settings: Settings) -> list[dict]:
	out = []
	for path in sorted(settings.scenarios_dir.glob("*/scenario.json")):
		out.append(json.loads(path.read_text(encoding="utf-8")))
	return out


def load_scenario(settings: Settings, scenario_id: str) -> dict:
	path = settings.scenarios_dir / scenario_id / "scenario.json"
	if not path.exists():
		raise SystemExit(f"Scénario inconnu : {scenario_id}. Disponibles : {[s['id'] for s in list_scenarios(settings)]}")
	return json.loads(path.read_text(encoding="utf-8"))


def run_scenario(
	scenario_id: str,
	variant: str,
	*,
	settings: Settings,
	costs: CostLogger,
	eval_id: str,
	rep: int = 0,
	memory_path: Path | None = None,
	approve_mode: str = "auto",
	transport: str = "mcp",
	human_prompt: Callable[[dict], str] | None = None,
) -> dict:
	if variant not in VARIANTS:
		raise SystemExit(f"Variante inconnue : {variant}. Disponibles : {list(VARIANTS)}")
	flags = VARIANTS[variant]
	scenario = load_scenario(settings, scenario_id)
	run_id = f"{scenario_id}-{variant}-r{rep}-{uuid.uuid4().hex[:6]}"
	run_dir = settings.runs_dir / eval_id / run_id
	workdir = run_dir / "workdir"
	shutil.copytree(settings.scenarios_dir / scenario_id / "project", workdir)

	registry = Registry(settings.registry_dir)
	registry.install_requirements(read_pins(workdir / "requirements.txt"), workdir / ".deps")
	before = snapshot(workdir)
	costs.set_context(eval_id=eval_id, run_id=run_id, scenario_id=scenario_id, variant=variant, rep=rep)
	audit = AuditTrail(run_dir / "audit.jsonl", run_id, scenario_id)
	audit.log("orchestrator", "run_start", variant=variant, flags=flags, model=settings.model, transport=transport, approve_mode=approve_mode)
	workspace = Workspace(workdir, registry, DocIndex.from_registry(registry), settings.tool_output_chars)
	memory = RecipeMemory(memory_path if flags["memory"] else None, registry)
	llm = OllamaClient(settings, costs)
	roles = ["planner", "coder", "reviewer"] if flags["multi_agent"] else ["single"]

	t0 = time.perf_counter()
	gateways: dict = {}
	state: dict = {}
	crashed = ""
	graph = None
	config = {"configurable": {"thread_id": run_id}, "recursion_limit": 80}
	try:
		for role in roles:
			gateways[role] = open_gateway(transport, workspace, role)
			audit.log("orchestrator", "tools_discovered", role=role, transport=transport, tools=gateways[role].allowed)
		deps = Deps(
			settings=settings, llm=llm, registry=registry, workspace=workspace, audit=audit, memory=memory,
			gateways=gateways, variant=variant, approve_mode=approve_mode, before=before, run_id=run_id, flags=flags,
		)
		graph = build_graph(deps)
		graph.invoke({"review_round": 0, "replans": 0, "step_results": []}, config)
		while True:  # validation humaine : le graphe est suspendu par interrupt()
			snap = graph.get_state(config)
			if not snap.next:
				break
			pending = [i for task in snap.tasks for i in task.interrupts]
			if not pending:
				break
			decision = human_prompt(pending[0].value) if human_prompt else "reject"
			graph.invoke(Command(resume=decision), config)
		state = dict(graph.get_state(config).values)
	except Exception as exc:  # dégradation gracieuse : le run est enregistré comme crash
		crashed = f"{type(exc).__name__}: {exc}"
		audit.log("orchestrator", "crash", error=crashed, traceback=traceback.format_exc()[-2000:])
		if graph is not None:
			try:
				state = dict(graph.get_state(config).values)
			except Exception:
				state = {}
		state["final_status"] = "crashed"
	finally:
		for gw in gateways.values():
			gw.close()
	latency = time.perf_counter() - t0

	result = evaluate(scenario, workspace, registry, before, state.get("final_status", "crashed"))
	totals = costs.totals()
	audit.log("evaluator", "evaluation", **result)
	run_info = {
		"run_id": run_id, "scenario_id": scenario_id, "scenario_title": scenario["title"], "variant": variant,
		"transport": transport, "model": settings.model, "fallback_model": settings.fallback_model,
		"approve_mode": approve_mode, "latency_s": latency,
	}
	report = build_report(run=run_info, state=state, events=audit.events, costs_totals=totals, tokens_by_role=costs.tokens_by_role(), evaluation=result)
	(run_dir / "report.md").write_text(report, encoding="utf-8")
	row = {
		"eval_id": eval_id,
		"run_id": run_id,
		"scenario_id": scenario_id,
		"variant": variant,
		"rep": rep,
		"success": int(result["success"]),
		"expected_outcome": scenario["expected_outcome"],
		"final_status": state.get("final_status", "crashed"),
		"latency_s": round(latency, 2),
		**{k: totals[k] for k in ("llm_calls", "llm_errors", "llm_retries", "fallback_calls", "prompt_tokens", "completion_tokens", "total_tokens")},
		"tool_calls": audit.count("tool_call"),
		"review_rounds": state.get("review_round", 0),
		"replans": state.get("replans", 0),
		"plan_source": state.get("plan_source", ""),
		"memory_hits": audit.count("memory_hit"),
		"crashed": int(bool(crashed)),
		"failure_reasons": "; ".join(result["failure_reasons"]) + (f"; crash: {crashed}" if crashed else ""),
	}
	(run_dir / "result.json").write_text(json.dumps({"row": row, "evaluation": result}, indent=2, ensure_ascii=False), encoding="utf-8")
	row["run_dir"] = str(run_dir)
	return row
