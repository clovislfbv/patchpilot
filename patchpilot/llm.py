"""Client Ollama local : tool calling natif, sorties structurées, retries et repli.

Chaque tentative d'appel (réussie ou non) est enregistrée dans costs.csv avec les
compteurs renvoyés par le serveur (prompt_eval_count / eval_count).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field

import requests

from .config import Settings
from .costs import CostLogger

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


class LLMError(RuntimeError):
	pass


@dataclass
class LLMResponse:
	content: str
	tool_calls: list[dict] = field(default_factory=list)
	thinking: str = ""
	model: str = ""
	prompt_tokens: int = 0
	completion_tokens: int = 0
	latency_ms: float = 0.0

	def assistant_message(self) -> dict:
		msg = {"role": "assistant", "content": self.content}
		if self.tool_calls:
			msg["tool_calls"] = self.tool_calls
		return msg


def _estimate_tokens(text: str) -> int:
	"""Estimation grossière (~4 caractères par token) si le serveur ne renvoie rien."""
	return max(1, len(text) // 4)


def extract_json(text: str) -> dict | None:
	"""Extrait le premier objet JSON valide d'une réponse (tolère ```json ... ```)."""
	text = _THINK_RE.sub("", text or "").strip()
	try:
		value = json.loads(text)
		return value if isinstance(value, dict) else None
	except json.JSONDecodeError:
		pass
	start = text.find("{")
	while start != -1:
		depth = 0
		for i in range(start, len(text)):
			if text[i] == "{":
				depth += 1
			elif text[i] == "}":
				depth -= 1
				if depth == 0:
					try:
						value = json.loads(text[start : i + 1])
						if isinstance(value, dict):
							return value
					except json.JSONDecodeError:
						break
					break
		start = text.find("{", start + 1)
	return None


class OllamaClient:
	endpoint = "/api/chat"

	def __init__(self, settings: Settings, costs: CostLogger):
		self.settings = settings
		self.costs = costs
		self.session = requests.Session()

	# ------------------------------------------------------------------ santé
	def available_models(self) -> list[str]:
		r = self.session.get(self.settings.ollama_host + "/api/tags", timeout=10)
		r.raise_for_status()
		return [m["name"] for m in r.json().get("models", [])]

	def check(self) -> None:
		try:
			models = self.available_models()
		except requests.RequestException as exc:
			raise LLMError(f"Ollama injoignable sur {self.settings.ollama_host} : {exc}") from exc
		if self.settings.model not in models:
			raise LLMError(
				f"Le modèle {self.settings.model} n'est pas installé (ollama pull {self.settings.model}). Disponibles : {models}"
			)

	# ------------------------------------------------------------------ appel
	def chat(
		self,
		messages: list[dict],
		*,
		role: str,
		tools: list[dict] | None = None,
		fmt: dict | str | None = None,
		notes: str = "",
	) -> LLMResponse:
		"""Appel avec retries (backoff) puis bascule vers le modèle de repli."""
		models = [self.settings.model]
		if self.settings.fallback_model and self.settings.fallback_model != self.settings.model:
			models.append(self.settings.fallback_model)
		attempt = 0
		last_error: Exception | None = None
		for model in models:
			for i in range(self.settings.max_retries + 1):
				attempt += 1
				try:
					return self._call(model, messages, tools, fmt, role, attempt, notes, model != models[0])
				except LLMError as exc:
					last_error = exc
					time.sleep(min(0.5 * 2**i, 4))
		raise LLMError(f"échec de l'appel LLM après {attempt} tentatives : {last_error}")

	def _call(self, model, messages, tools, fmt, role, attempt, notes, is_fallback) -> LLMResponse:
		payload: dict = {
			"model": model,
			"messages": messages,
			"stream": False,
			"keep_alive": "30m",
			"options": {
				"temperature": self.settings.temperature,
				"num_ctx": self.settings.num_ctx,
				"seed": self.settings.seed,
			},
		}
		if tools:
			payload["tools"] = tools
		if fmt is not None:
			payload["format"] = fmt
		if model.startswith("qwen3"):
			payload["think"] = self.settings.think
		serialized = json.dumps(messages, ensure_ascii=False, sort_keys=True)
		prompt_hash = hashlib.sha256(serialized.encode()).hexdigest()[:16]
		log_common = dict(
			model=model,
			endpoint=self.endpoint,
			agent_role=role,
			attempt=attempt,
			prompt_text_hash=prompt_hash,
		)
		t0 = time.perf_counter()
		try:
			resp = self.session.post(
				self.settings.ollama_host + self.endpoint, json=payload, timeout=self.settings.request_timeout
			)
		except requests.RequestException as exc:
			latency = (time.perf_counter() - t0) * 1000
			self.costs.log(**log_common, latency_ms=round(latency, 1), status="error_network", notes=f"{notes} | {exc}"[:300])
			raise LLMError(str(exc)) from exc
		latency = (time.perf_counter() - t0) * 1000
		if resp.status_code != 200:
			self.costs.log(
				**log_common,
				latency_ms=round(latency, 1),
				status=f"error_http_{resp.status_code}",
				notes=f"{notes} | {resp.text[:200]}",
			)
			raise LLMError(f"HTTP {resp.status_code} : {resp.text[:300]}")
		data = resp.json()
		msg = data.get("message") or {}
		content = _THINK_RE.sub("", msg.get("content") or "").strip()
		tool_calls = msg.get("tool_calls") or []
		prompt_tokens = data.get("prompt_eval_count")
		completion_tokens = data.get("eval_count")
		token_source = "server"
		if prompt_tokens is None or completion_tokens is None:
			token_source = "estimated"
			prompt_tokens = prompt_tokens if prompt_tokens is not None else _estimate_tokens(serialized)
			completion_tokens = completion_tokens if completion_tokens is not None else _estimate_tokens(content)
		empty = not content and not tool_calls
		status = "error_empty" if empty else ("ok_fallback" if is_fallback else "ok")
		self.costs.log(
			**log_common,
			prompt_tokens=prompt_tokens,
			completion_tokens=completion_tokens,
			total_tokens=prompt_tokens + completion_tokens,
			latency_ms=round(latency, 1),
			status=status,
			token_source=token_source,
			notes=notes,
		)
		if empty:
			raise LLMError("réponse vide du modèle")
		return LLMResponse(
			content=content,
			tool_calls=tool_calls,
			thinking=msg.get("thinking") or "",
			model=model,
			prompt_tokens=prompt_tokens,
			completion_tokens=completion_tokens,
			latency_ms=latency,
		)

	def chat_json(self, messages: list[dict], *, role: str, schema: dict, notes: str = "") -> tuple[dict, LLMResponse]:
		"""Sortie structurée : format=schéma JSON côté Ollama, puis validation côté code.

		En cas de JSON invalide, un appel de réparation est tenté une fois.
		"""
		resp = self.chat(messages, role=role, fmt=schema, notes=notes)
		data = extract_json(resp.content)
		if data is None:
			repair = messages + [
				resp.assistant_message(),
				{"role": "user", "content": "Ta réponse n'est pas un JSON valide. Renvoie UNIQUEMENT l'objet JSON demandé."},
			]
			resp = self.chat(repair, role=role, fmt=schema, notes=f"{notes} | repair_json")
			data = extract_json(resp.content)
		if data is None:
			raise LLMError("sortie JSON invalide après réparation")
		return data, resp
