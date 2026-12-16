"""Explicit tool registration, preflight validation and controlled execution."""

from copy import deepcopy
from dataclasses import dataclass
import inspect
import json
from time import perf_counter
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from src.strict_json import strict_json_loads
from src.tool_protocol import NAME_PATTERN, ToolCall, ToolResult, validate_tool_batch


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable
    is_mutating: bool = False

    def api_schema(self):
        parameters = self.args_model.model_json_schema(by_alias=False)
        parameters["additionalProperties"] = False
        return {"type": "function", "function": {
            "name": self.name, "description": self.description, "parameters": parameters,
        }}


class ToolRegistry:
    def __init__(self):
        self._tools = {}

    def register(self, definition):
        name = definition.name
        if not isinstance(name, str) or NAME_PATTERN.fullmatch(name) is None:
            raise ValueError("Invalid tool name.")
        if name in self._tools:
            raise ValueError("Tool name is already registered.")
        if (not isinstance(definition.description, str) or not definition.description.strip()
                or type(definition.is_mutating) is not bool):
            raise ValueError("Invalid tool metadata.")
        model = definition.args_model
        if not isinstance(model, type) or not issubclass(model, BaseModel):
            raise ValueError("Tool arguments must use a Pydantic model class.")
        handler = definition.handler
        if not callable(handler):
            raise ValueError("Tool handler must be callable.")
        callables = (handler, getattr(handler, "__call__", None))
        if any(inspect.iscoroutinefunction(fn) or inspect.isgeneratorfunction(fn)
               or inspect.isasyncgenfunction(fn) for fn in callables):
            raise ValueError("Tool handlers must be synchronous functions.")
        try:
            signature = inspect.signature(handler)
        except (ValueError, TypeError) as exc:
            raise ValueError("Tool handler must have an inspectable signature.") from exc
        if (set(signature.parameters) != set(model.model_fields)
                or any(param.kind not in (param.POSITIONAL_OR_KEYWORD, param.KEYWORD_ONLY)
                       for param in signature.parameters.values())):
            raise ValueError("Tool parameters must match the model fields and support keyword calls.")
        schema = definition.api_schema()["function"]["parameters"]
        if schema.get("type") != "object" or set(schema.get("properties", ())) != set(model.model_fields):
            raise ValueError("Tool model must export an object with one property per argument.")
        self._tools[name] = definition

    def get(self, name):
        return self._tools.get(name)

    def schemas(self):
        return [definition.api_schema() for definition in self._tools.values()]


@dataclass(frozen=True)
class ArgumentCheck:
    status: str
    error: str | None = None
    model: BaseModel | None = None
    json_valid: bool | None = None
    schema_valid: bool | None = None


def validate_arguments(registry, call):
    """Preflight only. Does not reserve a call ID or invoke a handler."""
    if not isinstance(call, ToolCall) or not call.is_complete():
        return ArgumentCheck("protocol_error", "Invalid tool call.")
    definition = registry.get(call.name)
    if definition is None:
        return ArgumentCheck("unknown_tool", "Tool is not registered.")
    try:
        data = strict_json_loads(call.arguments)
    except (ValueError, RecursionError):
        return ArgumentCheck("json_error", "Arguments must be strict JSON with unique keys and finite numbers.",
                             json_valid=False)
    if not isinstance(data, dict):
        return ArgumentCheck("schema_error", "Arguments must be a JSON object.",
                             json_valid=True, schema_valid=False)
    try:
        model = definition.args_model.model_validate(data, strict=True, extra="forbid",
                                                     by_name=True, by_alias=False)
    except ValidationError:
        return ArgumentCheck("schema_error", "Arguments failed validation.",
                             json_valid=True, schema_valid=False)
    except Exception:
        return ArgumentCheck("schema_error", "Argument validation could not complete.",
                             json_valid=True, schema_valid=False)
    return ArgumentCheck("validated", model=model, json_valid=True, schema_valid=True)


@dataclass(frozen=True)
class ToolOutcome:
    """Optional developer-provided business outcome and evidence of a write's effect."""

    output: Any
    ok: bool = True
    effect_state: str = "unknown"


def _json_snapshot(value):
    """Make a detached JSON value and reject ambiguous object keys."""
    def check_keys(obj):
        if isinstance(obj, dict):
            for key, item in obj.items():
                if not isinstance(key, str):
                    raise TypeError("JSON object keys must be strings.")
                check_keys(item)
        elif isinstance(obj, (list, tuple)):
            for item in obj:
                check_keys(item)
    check_keys(value)
    return json.loads(json.dumps(value, allow_nan=False, ensure_ascii=True))


class ToolExecutor:
    """Execute sequentially with a call-ID ledger scoped to this instance."""

    def __init__(self, registry, *, guard=None):
        self.registry = registry
        self.guard = guard
        self._ledger = {}

    def execute(self, call):
        started = perf_counter()

        def result(status, error=None, *, invoked=False, effect="not_invoked", output=None,
                   arguments=None, check=None):
            return ToolResult(
                call.id, call.name, status, invoked, effect, output, error, perf_counter() - started,
                arguments, check.json_valid if check else None, check.schema_valid if check else None,
            )

        if not call.is_complete():
            return result("protocol_error", "Invalid tool call.")
        fingerprint = (call.name, call.arguments)
        if call.id in self._ledger:
            previous_fingerprint, previous = self._ledger[call.id]
            if previous_fingerprint != fingerprint:
                return result("id_conflict", "Tool call ID has already been used for another request.")
            state = previous.effect_state if previous is not None else "unknown"
            return result("duplicate_call", "Tool call ID has already been processed.", effect=state)

        self._ledger[call.id] = (fingerprint, None)
        outcome = self._execute_new(call, result)
        self._ledger[call.id] = (fingerprint, outcome)
        return outcome

    def _execute_new(self, call, result):
        check = validate_arguments(self.registry, call)
        if check.model is None:
            return result(check.status, check.error, check=check)
        definition = self.registry.get(call.name)
        try:
            arguments = _json_snapshot(check.model.model_dump(mode="json", warnings="error"))
            kwargs = {name: getattr(check.model, name) for name in definition.args_model.model_fields}
        except Exception:
            return result("schema_error", "Validated arguments could not be prepared.", check=check)

        def finish(status, error=None, **fields):
            return result(status, error, arguments=arguments, check=check, **fields)

        if self.guard is not None:
            try:
                allowed = self.guard(definition, deepcopy(kwargs)) is True
            except Exception:
                return finish("guard_error", "Tool authorization check failed.")
        else:
            allowed = not definition.is_mutating
        if not allowed:
            return finish("blocked", "Tool execution was not authorized.")

        effect = "unknown" if definition.is_mutating else "not_applicable"
        try:
            value = definition.handler(**kwargs)
        except Exception:
            return finish("execution_error", "Tool execution failed.", invoked=True, effect=effect)

        try:
            outcome = value if isinstance(value, ToolOutcome) else ToolOutcome(value)
            if type(outcome.ok) is not bool or outcome.effect_state not in ("unknown", "committed", "no_effect"):
                raise ValueError("Invalid developer-provided tool outcome.")
            if definition.is_mutating:
                effect = outcome.effect_state
            output = _json_snapshot(outcome.output)
        except Exception:
            return finish("result_error", "Tool output could not be processed.", invoked=True, effect=effect)
        if not outcome.ok:
            return finish("business_error", "Tool reported a business failure.",
                          invoked=True, effect=effect, output=output)
        return finish("success", invoked=True, effect=effect, output=output)

    def execute_batch(self, calls):
        """Reject malformed whole batches before invoking any handler."""
        calls = list(calls)
        validate_tool_batch(calls)
        return [self.execute(call) for call in calls]
