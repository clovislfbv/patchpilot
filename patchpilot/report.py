"""Rapport Markdown par run : à la fois description de PR et artefact d'audit lisible."""

from __future__ import annotations

import re

_SOURCE_RE = re.compile(r'source="([^"]+)"')


def _table(headers: list[str], rows: list[list]) -> str:
	out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
	for row in rows:
		out.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in row) + " |")
	return "\n".join(out)


def build_report(*, run: dict, state: dict, events: list[dict], costs_totals: dict, tokens_by_role: dict, evaluation: dict) -> str:
	lines = [
		f"# PatchPilot : rapport de remédiation `{run['run_id']}`",
		"",
		f"- **Scénario** : `{run['scenario_id']}` ({run['scenario_title']})",
		f"- **Variante** : `{run['variant']}`, transport des outils : `{run['transport']}`",
		f"- **Modèle** : `{run['model']}` (repli : `{run['fallback_model']}`), inférence locale Ollama",
		f"- **Statut final de l'agent** : **{state.get('final_status', '?')}**",
		f"- **Évaluation automatique** : {'SUCCÈS' if evaluation['success'] else 'ÉCHEC'}"
		+ (f" ({', '.join(evaluation['failure_reasons'])})" if evaluation["failure_reasons"] else ""),
		f"- **Durée** : {run['latency_s']:.1f} s, **tokens** : {costs_totals['total_tokens']} sur {costs_totals['llm_calls']} appels LLM",
		"",
		"## 1. Failles détectées",
		"",
	]
	findings = state.get("findings") or []
	if findings:
		lines.append(_table(
			["Avis", "Paquet", "Version", "Sévérité", "Versions sûres", "Résumé"],
			[[f["advisory"], f["package"], f["installed"], f["severity"], ", ".join(f["safe_versions"]) or "aucune", f["summary"]] for f in findings],
		))
	else:
		lines.append("Aucune faille détectée.")

	plan = state.get("plan")
	if plan:
		lines += ["", "## 2. Plan", "", f"Source : `{state.get('plan_source', '?')}`, replanifications : {state.get('replans', 0)}", ""]
		lines.append(_table(["#", "Action", "Paquet", "Cible", "Justification"], [
			[i, s.get("action"), s.get("package"), s.get("target_version") or "-", s.get("reason", "")] for i, s in enumerate(plan.get("steps", []), 1)
		]))
		rejected = [e for e in events if e["type"] == "plan_validation" and not e["ok"]]
		for e in rejected:
			lines.append(f"\n> Plan rejeté par le validateur : {'; '.join(e['errors'])}")

	mem = [e for e in events if e["type"].startswith("memory_")]
	if mem:
		lines += ["", "## 3. Mémoire", ""]
		for e in mem:
			detail = e.get("recipe") or e.get("detail") or ""
			lines.append(f"- `{e['type']}` {e.get('key', '')} {detail}")

	lines += ["", "## 4. Actions de l'agent (trace ReAct)", ""]
	calls = [e for e in events if e["type"] == "tool_call"]
	results = {(e["actor"], e["step"], e["tool"]): e for e in events if e["type"] == "tool_result"}
	rows = []
	for e in calls:
		res = results.get((e["actor"], e["step"], e["tool"]), {})
		args = ", ".join(f"{k}={str(v)[:60]}" for k, v in e.get("arguments", {}).items())
		rows.append([e["seq"], e["actor"], e["tool"], args, "ok" if res.get("ok", True) else "erreur", str(res.get("result", ""))[:90]])
	lines.append(_table(["seq", "agent", "outil", "arguments", "statut", "observation (extrait)"], rows) if rows else "Aucun appel d'outil.")
	for e in events:
		if e["type"] in ("loop_guard", "budget_exhausted", "llm_failure", "planner_failure", "plan_fallback"):
			lines.append(f"\n> Événement de robustesse `{e['type']}` : {e.get('detail') or e.get('error') or e.get('reason') or ''}")

	consulted = sorted({src for e in events if e["type"] == "tool_result" and e.get("tool") == "search_docs" for src in _SOURCE_RE.findall(e.get("result", ""))})
	cited = sorted({src for r in state.get("step_results", []) for src in (r.get("sources") or [])})
	lines += ["", "## 5. Sources documentaires", "", f"- Consultées via search_docs : {', '.join(consulted) or 'aucune'}", f"- Citées par l'agent : {', '.join(cited) or 'aucune'}"]

	guard = state.get("guard") or {}
	if guard.get("checks"):
		lines += ["", "## 6. Contrôles automatiques (garde-fous)", ""]
		lines.append(_table(["Contrôle", "Résultat", "Détail"], [[k, "OK" if v["ok"] else "ÉCHEC", v["detail"]] for k, v in guard["checks"].items()]))
	review = state.get("review")
	if review:
		lines += ["", "## 7. Relecture", "", f"- Décision : **{'approuvé' if review.get('approve') else 'rejeté'}** après {state.get('review_round', 0)} tour(s)", f"- Avis : {review.get('summary', '')}"]
		lines += [f"- Problème : {i}" for i in review.get("issues", [])]
	if state.get("human_decision"):
		lines += ["", "## 8. Validation humaine", "", f"- Mode : `{run['approve_mode']}`, décision : **{state['human_decision']}**"]
	if state.get("final_summary"):
		lines += ["", "## 9. Résumé", "", state["final_summary"]]
	if guard.get("patch"):
		lines += ["", "## 10. Diff", "", "```diff", guard["patch"].rstrip(), "```"]
	lines += ["", "## 11. Coûts", ""]
	lines.append(_table(["Mesure", "Valeur"], [[k, v] for k, v in costs_totals.items()]))
	lines.append("")
	lines.append(_table(["Rôle", "Tokens"], [[k, v] for k, v in sorted(tokens_by_role.items())]))
	lines += ["", "## 12. Évaluation automatique", ""]
	lines.append(_table(["Critère", "Résultat"], [[k, "OK" if v else "ÉCHEC"] for k, v in evaluation["checks"].items()]))
	return "\n".join(lines) + "\n"
