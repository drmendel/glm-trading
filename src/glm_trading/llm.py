"""LLM access with schema validation, a content-addressed cache and a JSONL call log.

Every request is keyed by a SHA-256 of (model, temperature, messages, schema). The response is stored
under runs/llm_cache/, so a later run in `replay` mode reproduces the study without network access
and without the API key. Model outputs are the project's own data and are committed to the repo.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import jsonschema

from .config import Config

# A transport takes (model, temperature, messages, schema) and returns
# {"content": str, "reasoning": str | None, "usage": dict, "model": str}.
Transport = Callable[[str, float, list[dict], dict], dict]


class ReplayMissError(RuntimeError):
    """Raised in replay mode when a request has no cached response."""


def request_key(model: str, temperature: float, messages: list[dict], schema: dict) -> str:
    blob = json.dumps(
        {"model": model, "temperature": temperature, "messages": messages, "schema": schema},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(blob.encode()).hexdigest()


def openai_transport(cfg: Config) -> Transport:
    """OpenAI-compatible endpoint (OE GenAI / Open WebUI). The key is read from the environment only."""
    from openai import OpenAI

    client = OpenAI(base_url=cfg.llm_base_url, api_key=os.environ["OE_GENAI_API_KEY"], timeout=300, max_retries=3)

    import openai

    def call(model: str, temperature: float, messages: list[dict], schema: dict) -> dict:
        # The university endpoint occasionally answers a valid request with a bare HTTP 400 or 5xx;
        # the same request succeeds moments later, so retry server-side failures
        # with backoff, and wait out its limit of 15 requests a minute.
        for attempt in range(5):
            try:
                r = client.chat.completions.create(
                    model=model,
                    temperature=temperature,
                    messages=messages,
                    response_format={"type": "json_schema", "json_schema": {"name": "output", "strict": True, "schema": schema}},
                )
                break
            except (openai.BadRequestError, openai.RateLimitError, openai.InternalServerError, openai.APIConnectionError):
                if attempt == 4:
                    raise
                time.sleep(15 * (attempt + 1))
        msg = r.choices[0].message
        extra = msg.model_extra or {}
        return {
            "content": msg.content or "",
            "reasoning": extra.get("reasoning_content"),
            "usage": r.usage.model_dump() if r.usage else {},
            "model": r.model,
            "finish_reason": r.choices[0].finish_reason,
        }

    return call


@dataclass
class LLMResult:
    ok: bool
    data: dict | None
    error: str | None
    attempts: list[dict] = field(default_factory=list)


class LLMClient:
    def __init__(self, cfg: Config, mode: str = "live", transport: Transport | None = None, log_path: Path | None = None):
        if mode not in ("live", "replay"):
            raise ValueError(mode)
        self.cfg = cfg
        self.mode = mode
        self._transport = transport
        self.cache_dir = cfg.llm_cache_dir
        self.log_path = log_path

    @property
    def transport(self) -> Transport:
        if self._transport is None:
            self._transport = openai_transport(self.cfg)
        return self._transport

    def _call(self, messages: list[dict], schema: dict) -> dict:
        model, temp = self.cfg.llm_model, self.cfg.llm_temperature
        key = request_key(model, temp, messages, schema)
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            rec = json.loads(path.read_text())
            rec["cached"] = True
            return rec
        if self.mode == "replay":
            raise ReplayMissError(f"no cached response for request {key[:12]}")
        t0 = time.time()
        resp = self.transport(model, temp, messages, schema)
        rec = {
            "key": key,
            "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "requested_model": model,
            "temperature": temp,
            "latency_s": round(time.time() - t0, 2),
            "messages": messages,
            "schema": schema,
            **resp,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rec, indent=1, ensure_ascii=False))
        rec["cached"] = False
        return rec

    def complete_json(self, stage: str, messages: list[dict], schema: dict, meta: dict | None = None, repair=None) -> LLMResult:
        """Ask for JSON matching `schema`; one corrective retry; never raises on bad model output.
        `repair` may mend known harmless slips before validation (see schemas.repair_fundamental)."""
        attempts = []
        msgs = list(messages)
        error = None
        for _ in range(2):
            rec = self._call(msgs, schema)
            attempts.append({"key": rec["key"], "cached": rec["cached"], "model": rec.get("model")})
            self._log(stage, meta, rec)
            try:
                data = json.loads(rec["content"])
                if repair is not None:
                    data = repair(data)
                jsonschema.validate(data, schema)
                return LLMResult(True, data, None, attempts)
            except (json.JSONDecodeError, jsonschema.ValidationError) as e:
                error = f"{type(e).__name__}: {str(e).splitlines()[0][:300]}"
                msgs = msgs + [
                    {"role": "assistant", "content": rec["content"]},
                    {"role": "user", "content": f"That output was invalid ({error}). Reply again with only valid JSON matching the schema."},
                ]
        return LLMResult(False, None, error, attempts)

    def _log(self, stage: str, meta: dict | None, rec: dict) -> None:
        if self.log_path is None:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        line = {
            "stage": stage,
            "meta": meta or {},
            "key": rec["key"],
            "cached": rec["cached"],
            "model": rec.get("model"),
            "latency_s": rec.get("latency_s"),
            "usage": rec.get("usage"),
        }
        with self.log_path.open("a") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
