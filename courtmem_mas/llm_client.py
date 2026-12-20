"""Unified LLM client for local vLLM small model and DeepSeek API large model with exact cost & call accounting."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from .schemas import LLMCallRecord, ModelRole


# Verified official DeepSeek API pricing (USD per 1M tokens, Dec 2026, api-docs.deepseek.com)
# Standard (Peak) list rate is used as primary comparable benchmark; Off-Peak (50% off) also recorded.
PRICING_PER_1M_USD: Dict[str, Dict[str, float]] = {
    "deepseek-v4-pro": {
        "input_miss": 1.32,
        "input_hit": 0.044,
        "output": 3.96,
        "off_peak_multiplier": 0.5,
    },
    "deepseek-flash": {
        "input_miss": 0.30,
        "input_hit": 0.006,
        "output": 1.20,
        "off_peak_multiplier": 0.5,
    },
    # Local small models: actual API spend = 0; equivalent cloud serverless rate for comparison
    "qwen3.5-4b": {
        "input_miss": 0.05,
        "input_hit": 0.05,
        "output": 0.15,
        "is_local": 1.0,
    },
    "qwen4-35b-a3b-bf16": {
        "input_miss": 0.10,
        "input_hit": 0.10,
        "output": 0.30,
        "is_local": 1.0,
    },
}

DEFAULT_DEEPSEEK_CONFIG_PATH = Path(
    os.environ.get("DEEPSEEK_CONFIG_PATH", "private/deepseek-audit.json")
)


def load_deepseek_credentials(config_path: Optional[Path] = None) -> Tuple[str, str]:
    """Load DeepSeek (base_url, api_key) from env or local private JSON config without ever logging secrets."""
    env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    env_base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip()
    if env_key:
        return env_base.rstrip("/"), env_key

    candidates = [
        config_path,
        DEFAULT_DEEPSEEK_CONFIG_PATH,
        Path.home() / "spatialclaw-work/private/deepseek-audit.json",
    ]
    for cfg_path in candidates:
        if cfg_path and cfg_path.exists():
            data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
            key = str(data.get("api_key", "")).strip()
            base = str(data.get("base_url", "https://api.deepseek.com")).strip().rstrip("/")
            if key:
                return base, key

    raise RuntimeError(
        "DeepSeek API key not found. Set DEEPSEEK_API_KEY env var or provide private/deepseek-audit.json."
    )


def strip_thinking(text: str) -> str:
    """Remove <think>...</think> blocks if present."""
    if not text:
        return ""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    return cleaned


def extract_json_object(text: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Robustly parse the first/outermost JSON object from model text."""
    cleaned = strip_thinking(text)
    if not cleaned:
        return None, "empty_response"

    # Try fenced ```json ... ``` first
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.S)
    candidates = fenced + [cleaned]

    # Also try outermost { ... }
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(cleaned[first_brace : last_brace + 1])

    for cand in candidates:
        cand = cand.strip()
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj, None
        except json.JSONDecodeError:
            # Try removing trailing commas before } or ]
            fixed = re.sub(r",\s*([}\]])", r"\1", cand)
            try:
                obj = json.loads(fixed)
                if isinstance(obj, dict):
                    return obj, None
            except json.JSONDecodeError:
                continue

    return None, f"json_parse_failed: {cleaned[:160]}"


def compute_cost_usd(
    model_id: str,
    prompt_tokens: int,
    completion_tokens: int,
    cache_hit_tokens: int = 0,
    cache_miss_tokens: Optional[int] = None,
) -> Tuple[float, float]:
    """Return (actual_api_cost_usd_standard_list, equivalent_cloud_cost_usd)."""
    key = model_id.lower()
    if "v4-pro" in key:
        rates = PRICING_PER_1M_USD["deepseek-v4-pro"]
    elif "flash" in key:
        rates = PRICING_PER_1M_USD["deepseek-flash"]
    elif "35b-a3b" in key:
        rates = PRICING_PER_1M_USD["qwen4-35b-a3b-bf16"]
    else:
        rates = PRICING_PER_1M_USD["qwen3.5-4b"]

    if cache_miss_tokens is None:
        cache_miss_tokens = max(0, prompt_tokens - cache_hit_tokens)

    cloud_cost = (
        (cache_miss_tokens / 1_000_000.0) * rates["input_miss"]
        + (cache_hit_tokens / 1_000_000.0) * rates["input_hit"]
        + (completion_tokens / 1_000_000.0) * rates["output"]
    )
    if rates.get("is_local", 0.0) > 0:
        return 0.0, cloud_cost
    return cloud_cost, cloud_cost


class HybridLLMClient:
    """Manages local small-model vLLM calls and cloud DeepSeek API calls with exact telemetry."""

    def __init__(
        self,
        small_base_url: str = "http://127.0.0.1:8108/v1",
        small_model_id: str = "qwen3.5-4b",
        large_model_id: str = "deepseek-v4-pro",
        deepseek_config_path: Optional[Path] = None,
        small_enable_thinking: bool = False,
        timeout_sec: float = 180.0,
        max_retries: int = 2,
    ) -> None:
        self.small_base_url = small_base_url.rstrip("/")
        self.small_model_id = small_model_id
        self.large_model_id = large_model_id
        self.small_enable_thinking = small_enable_thinking
        self.timeout_sec = timeout_sec
        self.max_retries = max_retries

        self.large_base_url, self._deepseek_api_key = load_deepseek_credentials(deepseek_config_path)

        # Local vLLM bypasses HTTP proxy; DeepSeek uses environment proxy if configured
        self._small_http = httpx.Client(trust_env=False, timeout=timeout_sec)
        self._large_http = httpx.Client(trust_env=True, timeout=timeout_sec)

        self.call_logs: List[LLMCallRecord] = []
        self._call_seq = 0

    def close(self) -> None:
        self._small_http.close()
        self._large_http.close()

    def reset_logs(self) -> None:
        self.call_logs = []
        self._call_seq = 0

    def call_json(
        self,
        *,
        tier: ModelRole,
        step: int,
        agent_role: str,
        system_prompt: str,
        user_prompt: str,
        trigger_reason: str = "",
        arbitration_mode: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
        validator: Optional[Callable[[Dict[str, Any]], List[str]]] = None,
        max_schema_retries: int = 2,
    ) -> Tuple[Dict[str, Any], str, LLMCallRecord]:
        """Execute chat completion with structured JSON type validation and bounded corrective retries.
        Every retry attempt is honestly logged as an individual LLM call in call_logs."""
        messages: List[Dict[str, str]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        final_parsed: Dict[str, Any] = {}
        final_raw = ""
        final_rec: Optional[LLMCallRecord] = None

        for schema_attempt in range(max_schema_retries + 1):
            self._call_seq += 1
            call_id = self._call_seq

            if tier == "small":
                url = f"{self.small_base_url}/chat/completions"
                model_id = self.small_model_id
                headers = {"Content-Type": "application/json", "Authorization": "Bearer local-vllm"}
                http = self._small_http
                payload: Dict[str, Any] = {
                    "model": model_id,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens or 3072,
                    "chat_template_kwargs": {"enable_thinking": self.small_enable_thinking},
                }
            else:
                url = f"{self.large_base_url}/chat/completions"
                model_id = self.large_model_id
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self._deepseek_api_key}",
                }
                http = self._large_http
                payload = {
                    "model": model_id,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens or 3072,
                    "response_format": {"type": "json_object"},
                    "thinking": {"type": "disabled"},
                }

            last_err: Optional[str] = None
            raw_content = ""
            usage: Dict[str, Any] = {}
            t0 = time.perf_counter()

            for attempt in range(self.max_retries + 1):
                try:
                    resp = http.post(url, headers=headers, json=payload)
                    if resp.status_code != 200:
                        last_err = f"http_{resp.status_code}: {resp.text[:200]}"
                        if attempt < self.max_retries:
                            time.sleep(1.5 * (attempt + 1))
                            continue
                        break
                    body = resp.json()
                    usage = body.get("usage") or {}
                    msg = body["choices"][0]["message"]
                    raw_content = msg.get("content") or ""
                    last_err = None
                    break
                except Exception as exc:
                    last_err = f"{type(exc).__name__}: {str(exc)[:180]}"
                    if attempt < self.max_retries:
                        time.sleep(1.5 * (attempt + 1))
                        continue

            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
            completion_tokens = int(usage.get("completion_tokens", 0) or 0)
            total_tokens = int(usage.get("total_tokens", prompt_tokens + completion_tokens) or 0)
            cache_hit = int(
                usage.get("prompt_cache_hit_tokens")
                or (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
                or 0
            )
            cache_miss = int(
                usage.get("prompt_cache_miss_tokens")
                if usage.get("prompt_cache_miss_tokens") is not None
                else max(0, prompt_tokens - cache_hit)
            )
            reasoning_tokens = int(
                (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
            )

            actual_cost, equiv_cost = compute_cost_usd(
                model_id=model_id,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cache_hit_tokens=cache_hit,
                cache_miss_tokens=cache_miss,
            )

            parsed_obj: Optional[Dict[str, Any]] = None
            parse_err: Optional[str] = None
            schema_errors: List[str] = []
            if last_err is None:
                parsed_obj, parse_err = extract_json_object(raw_content)
                if parsed_obj is not None and validator is not None:
                    schema_errors = validator(parsed_obj)

            parsed_ok = (last_err is None and parsed_obj is not None)
            schema_valid = parsed_ok and (len(schema_errors) == 0)
            combined_err = last_err or parse_err or (f"schema_validation_failed: {'; '.join(schema_errors)}" if schema_errors else None)

            rec = LLMCallRecord(
                call_id=call_id,
                step=step,
                agent_role=agent_role,
                model_tier=tier,
                model_id=model_id,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cache_hit_tokens=cache_hit,
                cache_miss_tokens=cache_miss,
                reasoning_tokens=reasoning_tokens,
                latency_ms=latency_ms,
                actual_api_cost_usd=round(actual_cost, 6),
                equivalent_cloud_cost_usd=round(equiv_cost, 6),
                trigger_reason=trigger_reason if schema_attempt == 0 else f"{trigger_reason}:schema_retry_{schema_attempt}",
                arbitration_mode=arbitration_mode,
                parsed_ok=parsed_ok,
                schema_valid=schema_valid,
                retry_attempt=schema_attempt,
                error=combined_err,
            )
            self.call_logs.append(rec)

            final_parsed = parsed_obj or {}
            final_raw = strip_thinking(raw_content)
            final_rec = rec

            if schema_valid or last_err is not None:
                break

            # Bounded corrective retry on JSON parse or structured type violation
            if schema_attempt < max_schema_retries:
                messages = list(messages) + [
                    {"role": "assistant", "content": raw_content[:1200] if raw_content else "(empty)"},
                    {
                        "role": "user",
                        "content": (
                            f"上一次输出未通过结构化 JSON 类型校验，错误如下：{combined_err}\n"
                            "请严格修复上述字段类型错误，仅输出一个完整、合法且简洁的 JSON 对象，不要附加额外解释。"
                        ),
                    },
                ]

        assert final_rec is not None
        return final_parsed, final_raw, final_rec

    def usage_summary(self) -> Dict[str, Any]:
        small_calls = [c for c in self.call_logs if c.model_tier == "small"]
        large_calls = [c for c in self.call_logs if c.model_tier == "large"]
        total_calls = len(self.call_logs)

        small_prompt = sum(c.prompt_tokens for c in small_calls)
        small_comp = sum(c.completion_tokens for c in small_calls)
        large_prompt = sum(c.prompt_tokens for c in large_calls)
        large_comp = sum(c.completion_tokens for c in large_calls)

        actual_cost_peak = sum(c.actual_api_cost_usd for c in self.call_logs)
        equiv_cost_peak = sum(c.equivalent_cloud_cost_usd for c in self.call_logs)
        large_offpeak = sum(c.actual_api_cost_usd for c in large_calls) * 0.5
        small_equiv = sum(c.equivalent_cloud_cost_usd for c in small_calls)

        return {
            "small_model_id": self.small_model_id,
            "large_model_id": self.large_model_id,
            "total_model_calls": total_calls,
            "small_model_calls": len(small_calls),
            "large_model_calls": len(large_calls),
            "large_call_ratio": round(len(large_calls) / total_calls, 4) if total_calls else 0.0,
            "small_prompt_tokens": small_prompt,
            "small_completion_tokens": small_comp,
            "small_total_tokens": small_prompt + small_comp,
            "large_prompt_tokens": large_prompt,
            "large_completion_tokens": large_comp,
            "large_total_tokens": large_prompt + large_comp,
            "total_tokens": small_prompt + small_comp + large_prompt + large_comp,
            "large_cache_hit_tokens": sum(c.cache_hit_tokens for c in large_calls),
            "large_reasoning_tokens": sum(c.reasoning_tokens for c in large_calls),
            "actual_api_cost_usd_peak_rate": round(actual_cost_peak, 6),
            "actual_api_cost_usd_offpeak_rate": round(large_offpeak, 6),
            "equivalent_cloud_cost_usd_peak_rate": round(equiv_cost_peak, 6),
            "equivalent_cloud_cost_usd_offpeak_rate": round(large_offpeak + small_equiv, 6),
            "parse_failures": sum(1 for c in self.call_logs if not c.parsed_ok),
            "schema_validation_failures": sum(1 for c in self.call_logs if not c.schema_valid),
            "schema_retries": sum(1 for c in self.call_logs if c.retry_attempt > 0),
            "total_latency_ms": round(sum(c.latency_ms for c in self.call_logs), 1),
        }
