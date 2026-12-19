"""Conservative hard spending limit at tau2's model completion boundary."""

from decimal import Decimal, ROUND_CEILING
import json
import os

from research.adapters.provider_config import OFFICIAL_PRICING, PROVIDERS


class BudgetStop(RuntimeError):
    """No more requests can be safely admitted within the pilot budget."""


class PilotBudget:
    # DeepSeek Flash, peak prices in RMB, checked 2026-12-19.
    # Budget all prompt tokens at the cache-miss rate even when cache hits are reported.
    PRICING = OFFICIAL_PRICING

    def __init__(self, path, max_cost, max_output_tokens, provider="deepseek"):
        self.path = path
        self.limit = int(max_cost * 1_000_000)
        self.max_output_tokens = max_output_tokens
        self.provider = PROVIDERS[provider]
        self.pricing = self.provider.pricing
        self.reservation = self.cost(self.pricing["max_context_tokens"], max_output_tokens, self.pricing)
        self.calls = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        self.halted = False
        if self.spent > self.limit:
            raise ValueError("Persisted charges exceed the configured budget")

    @classmethod
    def cost(cls, prompt, completion, pricing=None):
        # Round up fractional micro-RMB so the persisted hard cap never undercounts.
        pricing = cls.PRICING if pricing is None else pricing
        micro_rmb = (Decimal(prompt) * Decimal(str(pricing["input_rmb_per_million"]))
                     + Decimal(completion) * Decimal(str(pricing["output_rmb_per_million"])))
        return int(micro_rmb.to_integral_value(rounding=ROUND_CEILING))

    @property
    def spent(self):
        return sum(call["charged_micro_rmb"] for call in self.calls)

    def persist(self):
        temp = self.path.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8") as handle:
            json.dump(self.calls, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        temp.replace(self.path)

    def stop(self, reason):
        self.halted = True
        raise BudgetStop(reason)

    def reserve(self, kwargs):
        max_tokens = kwargs.get("max_tokens", kwargs.get("max_completion_tokens"))
        if (kwargs.get("model") != self.provider.model or kwargs.get("num_retries") != 0
                or type(max_tokens) is not int or not 1 <= max_tokens <= self.max_output_tokens
                or kwargs.get("stream")):
            self.stop("Unrecognized model or unbounded request parameters")
        if any(kwargs.get(name) not in (None, self.provider.base_url) for name in ("base_url", "api_base")):
            self.stop("Request endpoint differs from the pinned provider")
        kwargs["base_url"] = self.provider.base_url
        if self.provider.name == "gpuhome":
            # Older LiteLLM/OpenAI clients reject nonstandard top-level SDK arguments.
            # extra_body merges the DeepSeek-specific thinking field into the HTTP JSON.
            thinking = kwargs.pop("thinking", {"type": "disabled"})
            kwargs["extra_body"] = {**(kwargs.get("extra_body") or {}), "thinking": thinking}
        else:
            kwargs["allowed_openai_params"] = ["thinking"]
        api_key = os.environ.get(self.provider.key_env, "").strip()
        if api_key:
            kwargs["api_key"] = api_key
        elif self.provider.name == "gpuhome":
            self.stop(f"Missing credential: {self.provider.key_env}")
        if self.halted or self.spent + self.reservation > self.limit:
            self.stop("Remaining budget cannot cover the worst-case next request")
        kwargs["max_retries"] = 0
        if kwargs.get("tools") is not None:
            # Sort nested keys while preserving tool and array order.
            kwargs["tools"] = json.loads(json.dumps(kwargs["tools"], sort_keys=True))
        call = {"status": "reserved", "charged_micro_rmb": self.reservation}
        self.calls.append(call)
        # Reserve before any network call. A killed process retains the full reservation.
        self.persist()
        return call

    def settle(self, call, response):
        usage = getattr(response, "usage", None)
        prompt = getattr(usage, "prompt_tokens", None)
        output = getattr(usage, "completion_tokens", None)
        if (type(prompt) is not int or not 0 <= prompt <= self.pricing["max_context_tokens"]
                or type(output) is not int or not 0 <= output <= self.max_output_tokens):
            self.stop("Missing or inconsistent usage; keep full reservation")
        call.update(status="settled", charged_micro_rmb=self.cost(prompt, output, self.pricing),
                    prompt_tokens=prompt, completion_tokens=output,
                    prompt_cache_hit_tokens=getattr(usage, "prompt_cache_hit_tokens", None),
                    prompt_cache_miss_tokens=getattr(usage, "prompt_cache_miss_tokens", None))
        self.persist()

    def unknown(self, call):
        call.update(status="unknown", charged_micro_rmb=self.reservation)
        self.persist()

    def wrap(self, completion):
        def budgeted_completion(**kwargs):
            call = self.reserve(kwargs)
            try:
                response = completion(**kwargs)
                self.settle(call, response)
            except BaseException:
                self.unknown(call)
                raise
            return response

        return budgeted_completion

    def wrap_async(self, completion):
        async def budgeted_completion(**kwargs):
            call = self.reserve(kwargs)
            try:
                response = await completion(**kwargs)
                self.settle(call, response)
            except BaseException:
                self.unknown(call)
                raise
            return response

        return budgeted_completion

    def summary(self):
        return {"cost_upper_rmb": float(Decimal(self.spent) / 1_000_000),
                "max_cost_rmb": float(Decimal(self.limit) / 1_000_000),
                "model_requests": len(self.calls),
                "unsettled_requests": sum(call["status"] != "settled" for call in self.calls),
                "prompt_tokens": sum(call.get("prompt_tokens", 0) for call in self.calls),
                "completion_tokens": sum(call.get("completion_tokens", 0) for call in self.calls)}
