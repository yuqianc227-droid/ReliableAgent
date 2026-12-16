"""Request, validate, and optionally repair a structured retail intent."""

from dataclasses import dataclass, field
import json
from time import perf_counter
from typing import Any

from pydantic import ValidationError

from src.llm_client import LLMRequestError
from src.schemas import RetailIntent
from src.strict_json import DuplicateKey, NonstandardConstant, NonfiniteNumber, strict_json_loads

REPAIRABLE = frozenset({"empty_response", "json_error", "schema_error"})


@dataclass
class Attempt:
    status: str
    api_success: bool = True
    json_valid: bool | None = None
    schema_valid: bool | None = None
    intent: RetailIntent | None = None
    output: Any = None
    response_model: str | None = None
    response_id: str | None = None
    finish_reason: str | None = None
    usage: dict | None = None
    elapsed_seconds: float | None = None
    processing_seconds: float = 0.0
    errors: list[str] = field(default_factory=list)


def validate_output(attempt):
    """Validate the result in place. Error feedback contains no model-supplied text."""
    if attempt.finish_reason == "length":
        attempt.status = "truncated"
        attempt.errors = ["Output was truncated."]
        return
    if attempt.finish_reason != "stop":
        attempt.status = "unexpected_finish"
        attempt.errors = ["Model did not stop normally."]
        return
    if attempt.output is None or (isinstance(attempt.output, str) and not attempt.output.strip()):
        attempt.status = "empty_response"
        attempt.errors = ["Response is empty; produce one JSON object."]
        return
    if not isinstance(attempt.output, str):
        attempt.status = "invalid_content"
        attempt.errors = ["Response content must be text."]
        return
    try:
        obj = strict_json_loads(attempt.output)
    except DuplicateKey:
        attempt.errors = ["Duplicate JSON keys are forbidden."]
    except NonstandardConstant:
        attempt.errors = ["NaN and Infinity are forbidden in JSON."]
    except NonfiniteNumber:
        attempt.errors = ["JSON number is outside the finite floating-point range."]
    except json.JSONDecodeError as exc:
        attempt.errors = [f"Invalid JSON syntax at line {exc.lineno}, column {exc.colno}."]
    except (ValueError, RecursionError):
        attempt.errors = ["JSON exceeds the decoder's value or nesting limits."]
    else:
        attempt.json_valid = True
        if not isinstance(obj, dict):
            attempt.status = "schema_error"
            attempt.schema_valid = False
            attempt.errors = ["The JSON root must be an object."]
            return
        try:
            attempt.intent = RetailIntent.model_validate(obj, strict=True)
        except ValidationError as exc:
            attempt.status = "schema_error"
            attempt.schema_valid = False
            for error in exc.errors(include_input=False, include_context=False, include_url=False):
                field_name = error["loc"][0] if error["loc"] else None
                label = field_name if field_name in RetailIntent.model_fields else "object"
                attempt.errors.append(f"{label}: {error['type']}")
            attempt.errors = list(dict.fromkeys(attempt.errors))
        else:
            attempt.status = "schema_valid"
            attempt.schema_valid = True
        return
    attempt.status = "json_error"
    attempt.json_valid = False


class StructuredOutputPipeline:
    def __init__(self, client):
        self.client = client

    def attempt(self, messages, *, max_tokens=512, json_mode=False):
        started = perf_counter()
        try:
            response = self.client.chat(messages, max_tokens=max_tokens, json_mode=json_mode)
        except LLMRequestError as exc:
            result = Attempt(status="api_error", api_success=False, elapsed_seconds=exc.elapsed_seconds,
                             errors=["API request failed."])
        else:
            result = Attempt(
                status="unvalidated", output=response.get("content"), response_model=response.get("model"),
                response_id=response.get("response_id"), finish_reason=response.get("finish_reason"),
                usage=response.get("usage"), elapsed_seconds=response.get("elapsed_seconds"),
            )
            if response.get("tool_calls"):
                result.status = "unexpected_finish"
                result.errors = ["Tool calls are outside the structured output pipeline."]
            else:
                validate_output(result)
        result.processing_seconds = perf_counter() - started
        return result

    def repair(self, messages, initial, *, max_tokens=512, json_mode=False):
        """Return at most one additional attempt; reuse the caller's initial attempt."""
        if initial.status not in REPAIRABLE:
            return None
        feedback = "Validation feedback: " + " ".join(initial.errors)
        repair_messages = [*messages, {
            "role": "user",
            "content": feedback + " Retry the original request and return only a corrected JSON object.",
        }]
        return self.attempt(repair_messages, max_tokens=max_tokens, json_mode=json_mode)

    def run(self, messages, *, max_tokens=512, json_mode=False, allow_repair=False):
        initial = self.attempt(messages, max_tokens=max_tokens, json_mode=json_mode)
        repair = (self.repair(messages, initial, max_tokens=max_tokens, json_mode=json_mode)
                  if allow_repair else None)
        return (initial,) if repair is None else (initial, repair)
