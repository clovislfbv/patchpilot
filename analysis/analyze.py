"""Analyse d'une évaluation : métriques avec intervalles de confiance, coûts et graphiques.

Usage : python -m analysis.analyze results/<eval_id>   (ou : python -m patchpilot analyze)

Produit dans results/<eval_id>/analysis/ :
- summary_by_variant.csv / .md   : taux de succès (IC 95 % de Wilson), latence, tokens, tokens/succès, robustesse
- by_scenario.csv / .md          : détail scénario x variante (moyenne ± écart-type)
- costly_runs.md   : runs triés par total_tokens (les plus coûteux)
- tokens_by_role.csv      : répartition des tokens par agent
- *.png            : boxplots, histogramme, courbes cumulées, effet mémoire
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
	if n == 0:
		return (0.0, 0.0)
	p = successes / n
	denom = 1 + z**2 / n
	centre = (p + z**2 / (2 * n)) / denom
	half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
	return (max(0.0, centre - half), min(1.0, centre + half))


def mean_ci(series: pd.Series, z: float = 1.96) -> str:
	s = series.dropna().astype(float)
	if s.empty:
		return "-"
	std = s.std(ddof=1) if len(s) > 1 else 0.0
	half = z * std / math.sqrt(len(s)) if len(s) > 1 else 0.0
	return f"{s.mean():.1f} ± {std:.1f} (IC95 ±{half:.1f})"


def to_markdown(df: pd.DataFrame) -> str:
	cols = list(df.columns)
	lines = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
	for _, row in df.iterrows():
		lines.append("| " + " | ".join(str(row[c]) for c in cols) + " |")
	return "\n".join(lines) + "\n"


def summarize(results: pd.DataFrame, gpu_watts: float) -> pd.DataFrame:
	rows = []
	for variant, g in results.groupby("variant", sort=False):
		n, ok = len(g), int(g["success"].sum())
		lo, hi = wilson(ok, n)
		gpu_h = g["latency_s"].sum() / 3600
		rows.append({
			"variante": variant,
			"runs": n,
			"taux_succes_%": round(100 * ok / n, 1),
			"IC95_succes_%": f"[{100 * lo:.0f} ; {100 * hi:.0f}]",
			"latence_s": mean_ci(g["latency_s"]),
			"tokens_par_scenario": mean_ci(g["total_tokens"]),
			"tokens_par_succes": round(g["total_tokens"].sum() / ok) if ok else "inf",
			"appels_llm_moyen": round(g["llm_calls"].mean(), 1),
			"taux_pannes_%": round(100 * g["crashed"].mean(), 1),
			"erreurs_llm_par_run": round(g["llm_errors"].mean(), 2),
			"tentatives_moy": round(1 + g["llm_retries"].sum() / max(1, g["llm_calls"].sum()), 3),
			"GPU_heures": round(gpu_h, 3),
			"energie_Wh_estimee": round(gpu_h * gpu_watts, 1),
		})
	return pd.DataFrame(rows)


def by_scenario(results: pd.DataFrame) -> pd.DataFrame:
	rows = []
	for (scenario, variant), g in results.groupby(["scenario_id", "variant"], sort=True):
		rows.append({
			"scenario": scenario,
			"variante": variant,
			"succes": f"{int(g['success'].sum())}/{len(g)}",
			"tokens": f"{g['total_tokens'].mean():.0f} ± {g['total_tokens'].std(ddof=1) if len(g) > 1 else 0:.0f}",
			"latence_s": f"{g['latency_s'].mean():.0f} ± {g['latency_s'].std(ddof=1) if len(g) > 1 else 0:.0f}",
			"statuts": ", ".join(sorted(set(g["final_status"].astype(str)))),
			"echecs": "; ".join(sorted({r for r in g["failure_reasons"].fillna("").astype(str) if r})),
		})
	return pd.DataFrame(rows)


def _boxplot(results: pd.DataFrame, column: str, ylabel: str, path: Path) -> None:
	variants = list(dict.fromkeys(results["variant"]))
	fig, ax = plt.subplots(figsize=(7, 4.5))
	ax.boxplot([results.loc[results["variant"] == v, column] for v in variants], tick_labels=variants)
	ax.set_ylabel(ylabel)
	ax.set_title(f"{ylabel} par variante (tous scénarios)")
	ax.grid(axis="y", alpha=0.3)
	fig.tight_layout()
	fig.savefig(path, dpi=130)
	plt.close(fig)


def plots(results: pd.DataFrame, costs: pd.DataFrame, out: Path) -> None:
	_boxplot(results, "total_tokens", "Tokens par scénario", out / "box_tokens.png")
	_boxplot(results, "latency_s", "Latence (s)", out / "box_latency.png")

	# Succès par scénario et variante
	pivot = results.pivot_table(index="scenario_id", columns="variant", values="success", aggfunc="mean")
	ax = (100 * pivot).plot.bar(figsize=(9, 4.5), rot=20)
	ax.set_ylabel("Taux de succès (%)")
	ax.set_ylim(0, 105)
	ax.set_title("Taux de succès par scénario")
	ax.grid(axis="y", alpha=0.3)
	ax.figure.tight_layout()
	ax.figure.savefig(out / "success_by_scenario.png", dpi=130)
	plt.close(ax.figure)

	# Tokens moyens par scénario (ordre d'exécution) : met en évidence l'effet mémoire
	order = list(dict.fromkeys(results["scenario_id"]))
	pivot_t = results.pivot_table(index="scenario_id", columns="variant", values="total_tokens", aggfunc="mean").reindex(order)
	ax = pivot_t.plot(marker="o", figsize=(9, 4.5), rot=20)
	ax.set_ylabel("Tokens moyens")
	ax.set_title("Tokens par scénario dans l'ordre d'exécution (mémoire accumulée)")
	ax.grid(alpha=0.3)
	ax.figure.tight_layout()
	ax.figure.savefig(out / "tokens_by_scenario.png", dpi=130)
	plt.close(ax.figure)

	if costs.empty:
		return
	# Histogramme des tokens par appel
	fig, ax = plt.subplots(figsize=(7, 4.5))
	for variant, g in costs.groupby("variant"):
		ax.hist(g["total_tokens"], bins=30, alpha=0.5, label=variant)
	ax.set_xlabel("Tokens par appel LLM")
	ax.set_ylabel("Nombre d'appels")
	ax.set_title("Distribution des tokens par appel")
	ax.legend()
	fig.tight_layout()
	fig.savefig(out / "hist_tokens_per_call.png", dpi=130)
	plt.close(fig)

	# Courbe cumulée des tokens
	fig, ax = plt.subplots(figsize=(8, 4.5))
	for variant, g in costs.groupby("variant"):
		ax.plot(range(1, len(g) + 1), g["total_tokens"].cumsum(), label=variant)
	ax.set_xlabel("Appels LLM (ordre chronologique)")
	ax.set_ylabel("Tokens cumulés")
	ax.set_title("Consommation cumulée de tokens")
	ax.legend()
	ax.grid(alpha=0.3)
	fig.tight_layout()
	fig.savefig(out / "cumulative_tokens.png", dpi=130)
	plt.close(fig)

	# Tokens par rôle d'agent
	roles = costs.pivot_table(index="variant", columns="agent_role", values="total_tokens", aggfunc="sum").fillna(0)
	ax = roles.plot.bar(stacked=True, figsize=(7, 4.5), rot=0)
	ax.set_ylabel("Tokens totaux")
	ax.set_title("Répartition des tokens par agent")
	ax.figure.tight_layout()
	ax.figure.savefig(out / "tokens_by_role.png", dpi=130)
	plt.close(ax.figure)


def analyze(eval_dir: Path, gpu_watts: float = 150.0) -> Path:
	eval_dir = Path(eval_dir)
	out = eval_dir / "analysis"
	out.mkdir(parents=True, exist_ok=True)
	results = pd.read_csv(eval_dir / "results.csv")
	costs_path = eval_dir / "costs.csv"
	costs = pd.read_csv(costs_path) if costs_path.exists() else pd.DataFrame()
	if not costs.empty:
		costs = costs[costs["scenario_id"] != "warmup"].copy()
		costs["total_tokens"] = pd.to_numeric(costs["total_tokens"], errors="coerce").fillna(0)

	summary = summarize(results, gpu_watts)
	scen = by_scenario(results)
	summary.to_csv(out / "summary_by_variant.csv", index=False)
	scen.to_csv(out / "by_scenario.csv", index=False)
	(out / "summary_by_variant.md").write_text(to_markdown(summary), encoding="utf-8")
	(out / "by_scenario.md").write_text(to_markdown(scen), encoding="utf-8")
	costly = results.sort_values("total_tokens", ascending=False)[
		["run_id", "scenario_id", "variant", "success", "total_tokens", "llm_calls", "latency_s", "final_status"]
	].head(15)
	(out / "costly_runs.md").write_text(to_markdown(costly), encoding="utf-8")
	if not costs.empty:
		costs.groupby(["variant", "agent_role"])["total_tokens"].agg(["count", "sum", "mean"]).round(1).to_csv(out / "tokens_by_role.csv")
	plots(results, costs, out)
	print(to_markdown(summary))
	return out


if __name__ == "__main__":
	if len(sys.argv) != 2:
		raise SystemExit("usage : python -m analysis.analyze results/<eval_id>")
	analyze(Path(sys.argv[1]))
