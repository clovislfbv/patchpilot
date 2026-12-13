"""Suivi des coûts en tokens : une ligne de costs.csv par appel de modèle."""

from __future__ import annotations

import csv
import itertools
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

# Champs exigés par le sujet, puis champs complémentaires utiles à l'analyse.
REQUIRED_FIELDS = [
	"timestamp",
	"scenario_id",
	"call_id",
	"model",
	"endpoint",
	"prompt_tokens",
	"completion_tokens",
	"total_tokens",
	"latency_ms",
	"status",
	"notes",
]
EXTRA_FIELDS = ["eval_id", "run_id", "variant", "rep", "agent_role", "attempt", "token_source", "prompt_text_hash"]
FIELDS = REQUIRED_FIELDS + EXTRA_FIELDS


@dataclass
class RunContext:
	eval_id: str = "adhoc"
	run_id: str = "adhoc"
	scenario_id: str = "adhoc"
	variant: str = ""
	rep: int = 0


class CostLogger:
	"""Écrit chaque appel LLM dans un CSV (créé avec en-tête si absent)."""

	def __init__(self, path: Path):
		self.path = Path(path)
		self.path.parent.mkdir(parents=True, exist_ok=True)
		self._lock = threading.Lock()
		self._counter = itertools.count(1)
		self.context = RunContext()
		self.records: list[dict] = []

	def set_context(self, **kwargs) -> None:
		"""Démarre un nouveau run : les totaux repartent de zéro."""
		self.context = RunContext(**kwargs)
		self.records = []
		self._counter = itertools.count(1)

	def log(self, **fields) -> dict:
		ctx = self.context
		row = {key: "" for key in FIELDS}
		row.update(
			timestamp=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
			eval_id=ctx.eval_id,
			run_id=ctx.run_id,
			scenario_id=ctx.scenario_id,
			variant=ctx.variant,
			rep=ctx.rep,
		)
		row.update({k: v for k, v in fields.items() if k in FIELDS})
		with self._lock:
			row["call_id"] = f"{ctx.run_id}-c{next(self._counter):04d}"
			new_file = not self.path.exists() or self.path.stat().st_size == 0
			with self.path.open("a", newline="", encoding="utf-8") as fh:
				writer = csv.DictWriter(fh, fieldnames=FIELDS)
				if new_file:
					writer.writeheader()
				writer.writerow(row)
			self.records.append(row)
		return row

	def totals(self) -> dict:
		recs = self.records
		ok = [r for r in recs if str(r["status"]).startswith("ok")]
		return {
			"llm_calls": len(recs),
			"llm_calls_ok": len(ok),
			"llm_errors": len(recs) - len(ok),
			"llm_retries": sum(1 for r in recs if int(r["attempt"] or 1) > 1),
			"fallback_calls": sum(1 for r in recs if r["status"] == "ok_fallback"),
			"prompt_tokens": sum(int(r["prompt_tokens"] or 0) for r in recs),
			"completion_tokens": sum(int(r["completion_tokens"] or 0) for r in recs),
			"total_tokens": sum(int(r["total_tokens"] or 0) for r in recs),
			"llm_latency_ms": round(sum(float(r["latency_ms"] or 0) for r in recs), 1),
		}

	def tokens_by_role(self) -> dict[str, int]:
		out: dict[str, int] = {}
		for r in self.records:
			out[r["agent_role"]] = out.get(r["agent_role"], 0) + int(r["total_tokens"] or 0)
		return out
