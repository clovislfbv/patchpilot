"""Orchestration LangGraph : graphe d'état explicite avec validation humaine (interrupt).

Variante "full" (multi-agent) :
	audit -> recall(mémoire) -> plan -> validate --(erreurs)--> plan (replanification bornée)
	validate -> escalate        (aucun correctif possible)
	validate -> execute(codeur) -> review(garde-fous + relecteur)
	review --(rejet)--> execute        (boucle de réflexion bornée)
	review -> human_gate -> apply(+ mémoire) | rollback -> finalize

Variante "single" (référence) :
	audit -> single_agent(ReAct unique) -> human_gate | escalate | finalize
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

try:  # langgraph >= 0.3
	from langgraph.checkpoint.memory import InMemorySaver
except ImportError:  # pragma: no cover
	from langgraph.checkpoint.memory import MemorySaver as InMemorySaver

from . import agents
from .checks import guardrails, restore
from .llm import LLMError
from .registry import read_pins

VARIANTS: dict[str, dict[str, bool]] = {
	"single": {"multi_agent": False, "memory": False, "rag_prefetch": False, "llm_review": False},
	"full": {"multi_agent": True, "memory": True, "rag_prefetch": True, "llm_review": True},
	"full_nomem": {"multi_agent": True, "memory": False, "rag_prefetch": True, "llm_review": True},
	"full_noreview": {"multi_agent": True, "memory": True, "rag_prefetch": True, "llm_review": False},
}


class PPState(TypedDict, total=False):
	findings: list
	pins_before: dict
	memory_hints: list
	plan: dict
	plan_errors: list
	plan_source: str
	replans: int
	step_results: list
	review_round: int
	guard: dict
	review: dict
	feedback: str
	agent_claim: str
	human_decision: str
	final_status: str
	final_summary: str


@dataclass
class Deps:
	settings: Any
	llm: Any
	registry: Any
	workspace: Any
	audit: Any
	memory: Any
	gateways: dict
	variant: str
	approve_mode: str
	before: dict
	run_id: str
	flags: dict = field(default_factory=dict)

	def gw(self, role: str):
		return self.gateways[role]


def _upgrade_steps(plan: dict) -> list[dict]:
	return [s for s in plan.get("steps", []) if s.get("action") == "upgrade"]


def _light_guard(guard: dict) -> dict:
	return {
		"ok": guard["ok"],
		"checks": guard["checks"],
		"patch": guard["diff"]["patch"],
		"changed": guard["diff"]["modified"] + guard["diff"]["added"] + guard["diff"]["deleted"],
	}


def build_graph(d: Deps):
	s = d.settings
	multi = d.flags["multi_agent"]
	main_role = "planner" if multi else "single"

	# ------------------------------------------------------------------ nœuds communs
	def audit_node(state: PPState) -> dict:
		raw = d.gw(main_role).call("audit_deps", {})
		findings = json.loads(raw)["vulnerabilities"] if not raw.startswith("ERREUR") else []
		d.audit.log(
			"orchestrator",
			"audit",
			count=len(findings),
			findings=[{k: f[k] for k in ("advisory", "package", "installed", "severity", "fix_available", "safe_versions")} for f in findings],
		)
		return {"findings": findings, "pins_before": read_pins(d.workspace.requirements)}

	def route_after_audit(state: PPState) -> str:
		if not state["findings"]:
			return "finalize"
		return "recall" if multi else "single_agent"

	def human_gate_node(state: PPState) -> dict:
		guard = state.get("guard") or {}
		payload = {
			"run_id": d.run_id,
			"plan": _upgrade_steps(state.get("plan", {})) or state.get("step_results", []),
			"guardrails": {k: v["ok"] for k, v in (guard.get("checks") or {}).items()},
			"review": state.get("review"),
			"patch": guard.get("patch", ""),
		}
		if d.approve_mode == "auto":
			decision = "approve"
		elif d.approve_mode == "deny":
			decision = "reject"
		else:
			decision = interrupt(payload)  # suspension : reprise par Command(resume=...)
		approved = str(decision).strip().lower().startswith(("a", "o", "y"))
		d.audit.log("human", "human_decision", mode=d.approve_mode, decision="approve" if approved else "reject")
		return {"human_decision": "approve" if approved else "reject"}

	def route_after_human(state: PPState) -> str:
		return "apply" if state["human_decision"] == "approve" else "rollback"

	def apply_node(state: PPState) -> dict:
		plan = state.get("plan", {})
		escalated = [st for st in plan.get("steps", []) if st.get("action") == "escalate"]
		status = "partial" if escalated else "fixed"
		if d.flags["memory"] and d.memory.enabled:
			_learn(state)
		summary = "; ".join(r.get("summary", "") for r in state.get("step_results", []) if r.get("summary"))
		d.audit.log("orchestrator", "applied", status=status)
		return {"final_status": status, "final_summary": summary}

	def _learn(state: PPState) -> None:
		pins_before = state["pins_before"]
		upgrades = [
			{"package": st["package"], "from": pins_before[st["package"]], "to": st["target_version"]}
			for st in _upgrade_steps(state.get("plan", {}))
		]
		patch = (state.get("guard") or {}).get("patch", "")
		code_changed = any(f.startswith("src/") for f in (state.get("guard") or {}).get("changed", []))
		if not upgrades or not code_changed:
			return
		try:
			recipes = agents.distill_recipes(d.llm, upgrades, patch)
		except LLMError as exc:
			d.audit.log("memory", "memory_write_failed", error=str(exc))
			return
		for u in upgrades:
			rules = recipes.get(u["package"])
			if rules:
				entry = d.memory.remember(u["package"], u["from"], u["to"], rules, d.run_id)
				d.audit.log("memory", "memory_write", key=d.memory.key(u["package"], u["from"], u["to"]), recipe=entry["recipe"])

	def rollback_node(state: PPState) -> dict:
		restore(d.workspace, d.registry, d.before)
		reason = "rejeté par l'humain" if state.get("human_decision") == "reject" else "rejeté par la relecture"
		d.audit.log("orchestrator", "rollback", reason=reason)
		status = "rejected_by_human" if state.get("human_decision") == "reject" else "failed"
		return {"final_status": status, "final_summary": f"modifications annulées ({reason})"}

	def escalate_node(state: PPState) -> dict:
		blocked = [f for f in state["findings"] if not f["fix_available"]]
		summary = "; ".join(f"{f['package']} {f['installed']} ({f['advisory']}, {f['severity']}) : aucune version corrigée" for f in blocked)
		d.audit.log("orchestrator", "escalation", reason=summary or state.get("agent_claim", ""), packages=[f["package"] for f in blocked])
		return {"final_status": "escalated", "final_summary": "Escalade humaine requise : " + (summary or "décision de l'agent")}

	def finalize_node(state: PPState) -> dict:
		status = state.get("final_status")
		if not status:
			status = "no_vulnerability" if not state.get("findings") else "failed"
		d.audit.log("orchestrator", "final", status=status, summary=state.get("final_summary", ""))
		return {"final_status": status}

	# ------------------------------------------------------------------ variante multi-agent
	def recall_node(state: PPState) -> dict:
		hints = []
		if d.flags["memory"]:
			for f in state["findings"]:
				if not f["fix_available"]:
					continue
				target = f["safe_versions"][0]
				entry = d.memory.recall(f["package"], f["installed"], target)
				key = d.memory.key(f["package"], f["installed"], target)
				if entry is None:
					d.audit.log("memory", "memory_miss", key=key)
				elif entry["stale"]:
					d.audit.log("memory", "memory_stale", key=key, detail="documentation modifiée depuis l'apprentissage")
				else:
					hints.extend(f"{f['package']} {f['installed']} -> {target} : {rule}" for rule in entry["recipe"])
					d.audit.log("memory", "memory_hit", key=key, recipe=entry["recipe"], source_run=entry["source_run"])
		return {"memory_hints": hints}

	def plan_node(state: PPState) -> dict:
		errors = state.get("plan_errors") or []
		replans = state.get("replans", 0) + (1 if errors else 0)
		try:
			plan = agents.plan_remediation(d.llm, state["findings"], state.get("memory_hints", []), errors or None)
			source = "llm"
		except LLMError as exc:
			plan = agents.fallback_plan(state["findings"], d.registry)
			source = "fallback"
			d.audit.log("planner", "planner_failure", error=str(exc))
		d.audit.log("planner", "plan", source=source, replans=replans, plan=plan)
		return {"plan": plan, "plan_source": source, "replans": replans}

	def validate_node(state: PPState) -> dict:
		errors = agents.validate_plan(state["plan"], state["findings"], d.registry, state["pins_before"])
		d.audit.log("validator", "plan_validation", ok=not errors, errors=errors)
		if errors and state.get("replans", 0) >= s.max_replans:
			plan = agents.fallback_plan(state["findings"], d.registry)
			d.audit.log("validator", "plan_fallback", plan=plan, reason="replanifications épuisées")
			return {"plan": plan, "plan_errors": [], "plan_source": "fallback"}
		return {"plan_errors": errors}

	def route_after_validate(state: PPState) -> str:
		if state.get("plan_errors"):
			return "plan"
		if not _upgrade_steps(state["plan"]):
			return "escalate"
		return "execute"

	def _coder_task(step: dict, state: PPState) -> str:
		f = next(x for x in state["findings"] if x["package"] == step["package"])
		parts = [
			"Projet : dépendances épinglées dans requirements.txt, code dans src/, tests dans tests/.",
			f"ÉTAPE : monter {f['package']} de {f['installed']} à {step['target_version']} "
			f"({f['advisory']}, sévérité {f['severity']}) : {f['summary']}",
			f"Raison du planificateur : {step.get('reason', '')}",
		]
		hints = [h for h in state.get("memory_hints", []) if h.startswith(f["package"] + " ")]
		if hints:
			parts.append("Recettes mémorisées pour cette migration (déjà validées sur un projet précédent) :\n" + "\n".join(f"- {h}" for h in hints))
		if d.flags["rag_prefetch"] and (f.get("major_upgrade") or step["target_version"] != f["installed"]):
			docs = d.gw("planner").call(
				"search_docs",
				{"query": f"{f['package']} {step['target_version']} migration changement API renommée exception", "package": f["package"]},
			)
			parts.append("Documentation pré-sélectionnée (RAG) :\n" + docs[:2500])
		parts.append(f"Commence par upgrade_package(name=\"{f['package']}\", version=\"{step['target_version']}\"), puis run_tests.")
		return "\n\n".join(parts)

	def execute_node(state: PPState) -> dict:
		rnd = state.get("review_round", 0)
		results = list(state.get("step_results", []))
		if rnd == 0:
			for i, step in enumerate(_upgrade_steps(state["plan"]), 1):
				d.audit.log("orchestrator", "step_start", index=i, step=step)
				res = agents.run_react(
					d.llm, d.gw("coder"), system=agents.CODER_SYSTEM, user=_coder_task(step, state), role="coder",
					max_steps=s.max_react_steps, audit=d.audit, output_chars=s.tool_output_chars, notes=f"step={i}",
				)
				final = res["final"] or {}
				results.append({
					"package": step["package"], "target_version": step["target_version"], "status": final.get("status", "unknown"),
					"summary": final.get("summary", ""), "sources": final.get("sources", []),
					"tool_calls": res["tool_calls"], "exhausted": res["exhausted"],
				})
		else:
			guard = state.get("guard") or {}
			user = (
				"Ton correctif précédent a été REJETÉ à la relecture. Corrige uniquement ces problèmes :\n"
				+ (state.get("feedback") or "")
				+ "\n\nEtat actuel (diff par rapport au projet initial) :\n"
				+ guard.get("patch", "")[:3000]
				+ "\n\nRelis les fichiers concernés, corrige avec edit_file/write_file, puis run_tests."
			)
			d.audit.log("orchestrator", "reflection_round", round=rnd, feedback=state.get("feedback"))
			res = agents.run_react(
				d.llm, d.gw("coder"), system=agents.CODER_SYSTEM, user=user, role="coder",
				max_steps=s.max_react_steps, audit=d.audit, output_chars=s.tool_output_chars, notes=f"fixup={rnd}",
			)
			final = res["final"] or {}
			results.append({
				"package": "*", "target_version": "", "status": final.get("status", "unknown"), "summary": final.get("summary", ""),
				"sources": final.get("sources", []), "tool_calls": res["tool_calls"], "exhausted": res["exhausted"],
			})
		return {"step_results": results}

	def review_node(state: PPState) -> dict:
		targets = [st["package"] for st in _upgrade_steps(state["plan"])]
		guard = guardrails(d.workspace, d.registry, d.before, targets)
		d.audit.log("reviewer", "guardrails", ok=guard["ok"], checks=guard["checks"])
		failed = [f"{name} : {c['detail']}" for name, c in guard["checks"].items() if not c["ok"]]
		if not guard["ok"]:
			if not guard["checks"]["tests_pass"]["ok"]:
				failed.append("Sortie des tests :\n" + guard["tests_output"][-1500:])
			review = {"approve": False, "issues": failed, "summary": "contrôles automatiques en échec"}
		elif d.flags["llm_review"]:
			try:
				review = agents.review_patch(d.llm, state["findings"], state["plan"], guard)
			except LLMError as exc:
				review = {"approve": True, "issues": [], "summary": f"relecteur LLM indisponible ({exc}) : contrôles automatiques seuls"}
		else:
			review = {"approve": True, "issues": [], "summary": "contrôles automatiques réussis (relecteur LLM désactivé)"}
		rnd = state.get("review_round", 0) + 1
		d.audit.log("reviewer", "review", round=rnd, **review)
		return {"guard": _light_guard(guard), "review": review, "review_round": rnd, "feedback": "\n".join(review["issues"])}

	def route_after_review(state: PPState) -> str:
		if state["review"]["approve"]:
			return "human_gate"
		if state["review_round"] <= s.max_review_rounds:
			return "execute"
		# Budget de réflexion épuisé : si seuls les avis LLM bloquent, l'humain tranche.
		return "human_gate" if state["guard"]["ok"] else "rollback"

	# ------------------------------------------------------------------ variante mono-agent
	def single_node(state: PPState) -> dict:
		res = agents.run_react(
			d.llm, d.gw("single"), system=agents.SINGLE_SYSTEM,
			user="Corrige les dépendances vulnérables de ce projet (requirements.txt, code dans src/, tests dans tests/). Commence par audit_deps.",
			role="single", max_steps=s.max_single_steps, audit=d.audit, output_chars=s.tool_output_chars, notes="single",
		)
		final = res["final"] or {}
		claim = str(final.get("status", "unknown"))
		targets = [f["package"] for f in state["findings"] if f["fix_available"]]
		guard = guardrails(d.workspace, d.registry, d.before, targets)
		d.audit.log("orchestrator", "guardrails_info", ok=guard["ok"], checks=guard["checks"], note="informatif : pas de relecteur dans cette variante")
		return {
			"agent_claim": claim,
			"guard": _light_guard(guard),
			"review": {"approve": True, "issues": [], "summary": "aucun relecteur (variante mono-agent)"},
			"step_results": [{
				"package": "*", "status": claim, "summary": final.get("summary", ""), "sources": final.get("sources", []),
				"tool_calls": res["tool_calls"], "exhausted": res["exhausted"],
			}],
			"final_summary": final.get("summary", ""),
		}

	def route_after_single(state: PPState) -> str:
		claim = state.get("agent_claim", "")
		if claim == "escalated":
			return "escalate"
		if claim in ("fixed", "partial"):
			return "human_gate"
		return "finalize"

	# ------------------------------------------------------------------ assemblage
	g = StateGraph(PPState)
	g.add_node("audit", audit_node)
	g.add_node("human_gate", human_gate_node)
	g.add_node("apply", apply_node)
	g.add_node("rollback", rollback_node)
	g.add_node("escalate", escalate_node)
	g.add_node("finalize", finalize_node)
	g.add_edge(START, "audit")
	if multi:
		g.add_node("recall", recall_node)
		g.add_node("plan", plan_node)
		g.add_node("validate", validate_node)
		g.add_node("execute", execute_node)
		g.add_node("review", review_node)
		g.add_conditional_edges("audit", route_after_audit, ["recall", "finalize"])
		g.add_edge("recall", "plan")
		g.add_edge("plan", "validate")
		g.add_conditional_edges("validate", route_after_validate, ["plan", "escalate", "execute"])
		g.add_edge("execute", "review")
		g.add_conditional_edges("review", route_after_review, ["execute", "human_gate", "rollback"])
	else:
		g.add_node("single_agent", single_node)
		g.add_conditional_edges("audit", route_after_audit, ["single_agent", "finalize"])
		g.add_conditional_edges("single_agent", route_after_single, ["escalate", "human_gate", "finalize"])
	g.add_conditional_edges("human_gate", route_after_human, ["apply", "rollback"])
	g.add_edge("apply", "finalize")
	g.add_edge("rollback", "finalize")
	g.add_edge("escalate", "finalize")
	g.add_edge("finalize", END)
	return g.compile(checkpointer=InMemorySaver())
