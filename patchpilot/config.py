"""Configuration centralisée, lue depuis les variables d'environnement."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool) -> bool:
	value = os.getenv(name)
	if value is None:
		return default
	return value.strip().lower() in ("1", "true", "yes", "on")


def _normalize_host(host: str) -> str:
	host = host.strip().rstrip("/")
	if not host.startswith(("http://", "https://")):
		host = "http://" + host
	if host.count(":") == 1:  # pas de port explicite
		host += ":11434"
	return host.replace("0.0.0.0", "localhost")


@dataclass
class Settings:
	# Modèles (inférence strictement locale)
	ollama_host: str
	model: str
	fallback_model: str
	think: bool
	num_ctx: int
	temperature: float
	seed: int
	request_timeout: float
	max_retries: int
	# Bornes de la boucle agentique
	max_react_steps: int
	max_single_steps: int
	max_review_rounds: int
	max_replans: int
	tool_output_chars: int
	# Chemins
	registry_dir: Path
	scenarios_dir: Path
	runs_dir: Path
	results_dir: Path
	# Analyse économique
	gpu_watts: float


def load_settings() -> Settings:
	return Settings(
		ollama_host=_normalize_host(os.getenv("OLLAMA_HOST", "http://localhost:11434")),
		model=os.getenv("PP_MODEL", "qwen3:8b"),
		fallback_model=os.getenv("PP_FALLBACK_MODEL", "qwen2.5:3b"),
		think=_env_bool("PP_THINK", False),
		num_ctx=int(os.getenv("PP_NUM_CTX", "16384")),
		temperature=float(os.getenv("PP_TEMPERATURE", "0.2")),
		seed=int(os.getenv("PP_SEED", "42")),
		request_timeout=float(os.getenv("PP_REQUEST_TIMEOUT", "300")),
		max_retries=int(os.getenv("PP_MAX_RETRIES", "2")),
		max_react_steps=int(os.getenv("PP_MAX_REACT_STEPS", "16")),
		max_single_steps=int(os.getenv("PP_MAX_SINGLE_STEPS", "24")),
		max_review_rounds=int(os.getenv("PP_MAX_REVIEW_ROUNDS", "2")),
		max_replans=int(os.getenv("PP_MAX_REPLANS", "2")),
		tool_output_chars=int(os.getenv("PP_TOOL_OUTPUT_CHARS", "3500")),
		registry_dir=Path(os.getenv("PP_REGISTRY_DIR", ROOT / "registry")),
		scenarios_dir=Path(os.getenv("PP_SCENARIOS_DIR", ROOT / "scenarios")),
		runs_dir=Path(os.getenv("PP_RUNS_DIR", ROOT / "runs")),
		results_dir=Path(os.getenv("PP_RESULTS_DIR", ROOT / "results")),
		gpu_watts=float(os.getenv("PP_GPU_WATTS", "150")),
	)
