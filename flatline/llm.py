"""Meta Model API client with a hard budget guard.

The Meta Model API is OpenAI-SDK compatible (base URL https://api.meta.ai/v1, key in
``MODEL_API_KEY``). Every call is priced from the published Standard-mode rates and written
to a ledger; a call is refused *before* it is sent if its worst-case cost would push total
spend past ``FLATLINE_BUDGET_USD`` (default $140 -- a margin under the $150 hackathon grant).
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

# USD per 1M tokens: (input, cached input, output). Source: dev.meta.ai/docs/pricing-rate-limits
PRICES = {
    "muse-wonder-1.0": (4.00, 0.20, 20.00),
    "muse-spark-1.3": (1.25, 0.15, 4.25),
    "muse-spark-1.2": (1.25, 0.15, 4.25),
    "muse-spark-1.3-contributor": (0.10, 0.002, 0.20),
}
DEFAULT_BASE_URL = "https://api.meta.ai/v1"
LEDGER = Path(os.environ.get("FLATLINE_LEDGER", Path.home() / ".flatline" / "ledger.jsonl"))


class BudgetExceeded(RuntimeError):
    pass


def spent_usd() -> float:
    if not LEDGER.exists():
        return 0.0
    total = 0.0
    for line in LEDGER.read_text().splitlines():
        try:
            total += json.loads(line)["usd"]
        except (ValueError, KeyError):
            continue
    return total


def price_call(model: str, prompt_tokens: int, cached_tokens: int, completion_tokens: int) -> float:
    pin, pcache, pout = PRICES.get(model, PRICES["muse-wonder-1.0"])  # unknown -> priciest
    fresh = max(0, prompt_tokens - cached_tokens)
    return (fresh * pin + cached_tokens * pcache + completion_tokens * pout) / 1e6


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    usd: float = 0.0

    def to_dict(self):
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in self.__dict__.items()}


class MetaLLM:
    """Thin wrapper around the OpenAI SDK pointed at the Meta Model API."""

    live = True

    def __init__(self, *, run_cap_usd: float = 4.0, budget_usd: float | None = None,
                 base_url: str | None = None, api_key: str | None = None):
        from openai import OpenAI  # imported lazily so offline use needs no SDK

        key = api_key or os.environ.get("MODEL_API_KEY")
        if not key:
            raise RuntimeError("MODEL_API_KEY is not set. Get a key at dev.meta.ai and export it, "
                               "or add it as a GitHub Actions secret for the autopilot workflow.")
        self.client = OpenAI(base_url=base_url or os.environ.get("FLATLINE_BASE_URL", DEFAULT_BASE_URL),
                             api_key=key, timeout=240.0, max_retries=3)
        self.run_cap = run_cap_usd
        self.budget = budget_usd if budget_usd is not None else float(os.environ.get("FLATLINE_BUDGET_USD", "140"))
        self.usage = Usage()
        self.by_model: dict[str, Usage] = {}

    def _guard(self, model: str, est_prompt: int, max_out: int):
        worst = price_call(model, est_prompt, 0, max_out)
        if self.usage.usd + worst > self.run_cap:
            raise BudgetExceeded(f"run cap ${self.run_cap:.2f} would be exceeded "
                                 f"(spent ${self.usage.usd:.3f}, next call up to ${worst:.3f})")
        total = spent_usd()
        if total + worst > self.budget:
            raise BudgetExceeded(f"global budget ${self.budget:.2f} would be exceeded "
                                 f"(ledger ${total:.2f}, next call up to ${worst:.3f})")

    def _create_with_fallbacks(self, kwargs: dict):
        """Retry once per incompatible parameter instead of failing the whole run."""
        import openai

        for _ in range(4):
            try:
                return self.client.chat.completions.create(**kwargs)
            except openai.BadRequestError as exc:
                msg = str(exc).lower()
                if "tool_choice" in msg and isinstance(kwargs.get("tool_choice"), dict):
                    kwargs["tool_choice"] = "required"
                elif "tool_choice" in msg and kwargs.get("tool_choice"):
                    kwargs.pop("tool_choice")
                elif "max_tokens" in msg and "max_tokens" in kwargs:
                    kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
                elif "reasoning" in msg and "reasoning_effort" in kwargs:
                    kwargs.pop("reasoning_effort")
                elif "temperature" in msg and "temperature" in kwargs:
                    kwargs.pop("temperature")
                else:
                    raise
        return self.client.chat.completions.create(**kwargs)

    def chat(self, *, model: str, messages: list, tools: list | None = None, tool_choice=None,
             max_tokens: int = 8000, reasoning_effort: str | None = None, temperature: float | None = None,
             tag: str = ""):
        est_prompt = sum(len(json.dumps(m)) for m in messages) // 3  # conservative chars->tokens
        self._guard(model, est_prompt, max_tokens)
        kwargs = dict(model=model, messages=messages, max_tokens=max_tokens)
        if tools:
            kwargs["tools"] = tools
        if tool_choice:
            kwargs["tool_choice"] = tool_choice
        if reasoning_effort:
            kwargs["reasoning_effort"] = reasoning_effort
        if temperature is not None:
            kwargs["temperature"] = temperature
        t0 = time.time()
        resp = self._create_with_fallbacks(kwargs)
        u = resp.usage
        cached = 0
        if getattr(u, "prompt_tokens_details", None) is not None:
            cached = getattr(u.prompt_tokens_details, "cached_tokens", 0) or 0
        usd = price_call(model, u.prompt_tokens, cached, u.completion_tokens)
        for acc in (self.usage, self.by_model.setdefault(model, Usage())):
            acc.calls += 1
            acc.prompt_tokens += u.prompt_tokens
            acc.cached_tokens += cached
            acc.completion_tokens += u.completion_tokens
            acc.usd += usd
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with LEDGER.open("a") as f:
            f.write(json.dumps({"ts": time.time(), "model": model, "tag": tag, "prompt": u.prompt_tokens,
                                "cached": cached, "completion": u.completion_tokens, "usd": usd,
                                "secs": round(time.time() - t0, 1)}) + "\n")
        return resp.choices[0].message


class ScriptedLLM:
    """Offline stand-in used by tests: returns pre-written messages in order.

    Never used for anything presented as a model result -- runs made with it are marked
    ``"live": false`` in run.json and the report says so in a banner.
    """

    live = False

    def __init__(self, script: list):
        self.script = list(script)
        self.usage = Usage()
        self.by_model: dict[str, Usage] = {}

    def chat(self, *, model: str, messages: list, tag: str = "", **_):
        if not self.script:
            raise RuntimeError("ScriptedLLM ran out of scripted replies")
        item = self.script.pop(0)
        self.usage.calls += 1
        return item(messages) if callable(item) else item
