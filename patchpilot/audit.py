"""Trace d'audit : journal JSONL horodaté de chaque décision et action de l'agent.

Ce journal est un artefact d'explicabilité : il permet à un tiers (relecteur, RSSI,
enseignant) de rejouer le raisonnement de l'agent et de vérifier chaque décision.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


class AuditTrail:
	def __init__(self, path: Path, run_id: str, scenario_id: str):
		self.path = Path(path)
		self.path.parent.mkdir(parents=True, exist_ok=True)
		self.run_id = run_id
		self.scenario_id = scenario_id
		self.events: list[dict] = []

	def log(self, actor: str, kind: str, **data) -> dict:
		event = {
			"seq": len(self.events) + 1,
			"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
			"run_id": self.run_id,
			"scenario_id": self.scenario_id,
			"actor": actor,
			"type": kind,
			**data,
		}
		self.events.append(event)
		with self.path.open("a", encoding="utf-8") as fh:
			fh.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
		return event

	def of_type(self, kind: str) -> list[dict]:
		return [e for e in self.events if e["type"] == kind]

	def count(self, kind: str) -> int:
		return len(self.of_type(kind))
