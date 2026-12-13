"""Interface en ligne de commande de PatchPilot."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from .config import load_settings
from .costs import CostLogger
from .graph import VARIANTS
from .llm import LLMError, OllamaClient
from .runner import RESULT_FIELDS, list_scenarios, run_scenario


def _ask_human(payload: dict) -> str:
	print("\n" + "=" * 70)
	print("VALIDATION HUMAINE REQUISE avant d'appliquer le correctif")
	print("=" * 70)
	print("Plan :", json.dumps(payload.get("plan"), ensure_ascii=False, indent=1))
	print("Garde-fous :", payload.get("guardrails"))
	review = payload.get("review") or {}
	print("Relecture :", review.get("summary"), review.get("issues"))
	print("-" * 70 + "\n" + (payload.get("patch") or "(diff vide)") + "-" * 70)
	answer = input("Appliquer ce correctif ? [o/N] ").strip()
	return "approve" if answer.lower().startswith(("o", "y")) else "reject"


def _check_ollama(settings) -> None:
	try:
		OllamaClient(settings, CostLogger(Path("/dev/null"))).check()
	except LLMError as exc:
		raise SystemExit(f"[ERREUR] {exc}")


def cmd_check(args, settings) -> None:
	client = OllamaClient(settings, CostLogger(Path("/dev/null")))
	print(f"Ollama : {settings.ollama_host}")
	try:
		print("Modèles :", ", ".join(client.available_models()))
		client.check()
		print(f"OK : {settings.model} disponible (repli : {settings.fallback_model})")
	except Exception as exc:
		raise SystemExit(f"[ERREUR] {exc}")


def cmd_scenarios(args, settings) -> None:
	for s in list_scenarios(settings):
		print(f"{s['id']:<24} attendu={s['expected_outcome']:<10} {s['title']}")


def cmd_run(args, settings) -> None:
	_check_ollama(settings)
	eval_id = "adhoc"
	costs = CostLogger(settings.results_dir / eval_id / "costs.csv")
	memory_path = Path(args.memory) if args.memory else settings.results_dir / "memory" / "recipes.json"
	row = run_scenario(
		args.scenario, args.variant, settings=settings, costs=costs, eval_id=eval_id, memory_path=memory_path,
		approve_mode=args.approve, transport=args.transport, human_prompt=_ask_human,
	)
	print(f"\nStatut : {row['final_status']} | succès évalué : {bool(row['success'])} | {row['total_tokens']} tokens, {row['llm_calls']} appels, {row['latency_s']} s")
	if row["failure_reasons"]:
		print("Raisons d'échec :", row["failure_reasons"])
	print(f"Rapport : {row['run_dir']}/report.md\nTrace d'audit : {row['run_dir']}/audit.jsonl\nCoûts : {costs.path}")


def cmd_eval(args, settings) -> None:
	_check_ollama(settings)
	eval_id = args.eval_id or datetime.now().strftime("eval-%Y%m%d-%H%M%S")
	out_dir = settings.results_dir / eval_id
	out_dir.mkdir(parents=True, exist_ok=True)
	costs = CostLogger(out_dir / "costs.csv")
	variants = [v.strip() for v in args.variants.split(",") if v.strip()]
	all_ids = [s["id"] for s in list_scenarios(settings)]
	scenario_ids = all_ids if args.scenarios == "all" else [s.strip() for s in args.scenarios.split(",")]
	results_path = out_dir / "results.csv"
	(out_dir / "eval_config.json").write_text(json.dumps({
		"eval_id": eval_id, "variants": variants, "scenarios": scenario_ids, "reps": args.reps, "transport": args.transport,
		"model": settings.model, "fallback_model": settings.fallback_model, "think": settings.think, "num_ctx": settings.num_ctx,
		"temperature": settings.temperature, "seed": settings.seed, "started_at": datetime.now().isoformat(timespec="seconds"),
	}, indent=2), encoding="utf-8")

	# Préchauffage : charge le modèle en VRAM pour ne pas fausser la latence du premier scénario.
	costs.set_context(eval_id=eval_id, run_id="warmup", scenario_id="warmup")
	try:
		OllamaClient(settings, costs).chat([{"role": "user", "content": "Réponds OK."}], role="warmup", notes="warmup")
	except LLMError as exc:
		print("[avertissement] préchauffage :", exc)

	total = len(variants) * args.reps * len(scenario_ids)
	done = 0
	for rep in range(1, args.reps + 1):
		for variant in variants:
			# Mémoire neuve par séquence : elle s'enrichit au fil des scénarios d'une même répétition.
			memory_path = out_dir / "memory" / f"{variant}_r{rep}.json"
			memory_path.unlink(missing_ok=True)
			for scenario_id in scenario_ids:
				done += 1
				print(f"[{done}/{total}] rep={rep} variante={variant} scénario={scenario_id} ...", flush=True)
				row = run_scenario(
					scenario_id, variant, settings=settings, costs=costs, eval_id=eval_id, rep=rep,
					memory_path=memory_path, approve_mode="auto", transport=args.transport,
				)
				print(f" -> {'SUCCÈS' if row['success'] else 'ÉCHEC'} statut={row['final_status']} tokens={row['total_tokens']} {row['latency_s']}s {row['failure_reasons']}", flush=True)
				new_file = not results_path.exists()
				with results_path.open("a", newline="", encoding="utf-8") as fh:
					writer = csv.DictWriter(fh, fieldnames=RESULT_FIELDS, extrasaction="ignore")
					if new_file:
						writer.writeheader()
					writer.writerow(row)
	print(f"\nTerminé : {results_path}\nCoûts : {costs.path}\nAnalyse : python -m patchpilot analyze --eval-id {eval_id}")


def cmd_analyze(args, settings) -> None:
	from analysis.analyze import analyze

	eval_id = args.eval_id
	if not eval_id:
		candidates = sorted(p.parent.name for p in settings.results_dir.glob("eval-*/results.csv"))
		if not candidates:
			raise SystemExit("Aucune évaluation trouvée dans results/.")
		eval_id = candidates[-1]
	out = analyze(settings.results_dir / eval_id, gpu_watts=settings.gpu_watts)
	print(f"Analyse écrite dans {out}")


def main(argv: list[str] | None = None) -> None:
	settings = load_settings()
	parser = argparse.ArgumentParser(prog="patchpilot", description="Agent local de remédiation de dépendances vulnérables")
	sub = parser.add_subparsers(dest="command", required=True)
	sub.add_parser("check", help="vérifie Ollama et le modèle")
	sub.add_parser("scenarios", help="liste les scénarios")
	p_run = sub.add_parser("run", help="exécute un scénario")
	p_run.add_argument("--scenario", required=True)
	p_run.add_argument("--variant", default="full", choices=list(VARIANTS))
	p_run.add_argument("--approve", default="ask", choices=["ask", "auto", "deny"], help="validation humaine (ask = interactive)")
	p_run.add_argument("--transport", default="mcp", choices=["mcp", "local"])
	p_run.add_argument("--memory", help="fichier de mémoire (défaut : results/memory/recipes.json)")
	p_eval = sub.add_parser("eval", help="banc d'évaluation reproductible")
	p_eval.add_argument("--variants", default="single,full")
	p_eval.add_argument("--scenarios", default="all")
	p_eval.add_argument("--reps", type=int, default=3)
	p_eval.add_argument("--transport", default="mcp", choices=["mcp", "local"])
	p_eval.add_argument("--eval-id")
	p_an = sub.add_parser("analyze", help="tableaux et graphiques d'une évaluation")
	p_an.add_argument("--eval-id")
	args = parser.parse_args(argv)
	{"check": cmd_check, "scenarios": cmd_scenarios, "run": cmd_run, "eval": cmd_eval, "analyze": cmd_analyze}[args.command](args, settings)


if __name__ == "__main__":
	main(sys.argv[1:])
