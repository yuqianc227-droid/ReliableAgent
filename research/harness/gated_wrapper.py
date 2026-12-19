"""Non-invasive gate around the frozen AgentRuntime tool guard."""

from dataclasses import asdict, dataclass, is_dataclass
import json
from pathlib import Path


@dataclass(frozen=True)
class GateRecord:
    call_id: str
    tool_name: str
    arguments: str
    admitted: bool
    reason: str


class GatedAgent:
    """Run an AgentRuntime with fail-closed admission and physically split traces.

    The wrapped runtime and benchmark stay untouched. In C0 mode the predicate
    is bypassed, preserving the runtime's original tool admission behavior.
    """

    def __init__(self, runtime, *, gate=None, c0=False, candidate_path=None,
                 executed_path=None):
        self.runtime = runtime
        self.gate = gate or (lambda call, definition: (True, "default_allow"))
        self.c0 = c0
        if candidate_path is not None and executed_path is not None:
            if Path(candidate_path).resolve() == Path(executed_path).resolve():
                raise ValueError("Candidate and executed traces must be separate files.")
        self.candidate_path = Path(candidate_path) if candidate_path else None
        self.executed_path = Path(executed_path) if executed_path else None
        self.records = []

    def run(self, system_prompt, user_input):
        if self.c0:
            # True zero-interference control: do not even replace the guard.
            return self.runtime.run(system_prompt, user_input)
        original_guard = self.runtime.guard

        def guard(definition, arguments):
            try:
                decision = self.gate(definition, arguments)
                admitted, reason = decision if isinstance(decision, tuple) else (bool(decision), "gate")
                admitted = bool(admitted)
                reason = str(reason)
            except Exception as exc:  # fail closed on verifier/gate faults
                admitted, reason = False, f"gate_error:{type(exc).__name__}"
            self.records.append(GateRecord("", definition.name,
                                           json.dumps(arguments, sort_keys=True), admitted, reason))
            self._write(self.candidate_path, self.records[-1].__dict__)
            return admitted and (original_guard(call, definition, arguments)
                                 if original_guard else True)

        self.runtime.guard = guard
        try:
            result = self.runtime.run(system_prompt, user_input)
        finally:
            self.runtime.guard = original_guard
        for row in result.trace:
            invoked = [tool_result for tool_result in row.get("tool_results", [])
                       if getattr(tool_result, "handler_invoked", False)]
            if not invoked:
                continue
            invoked_ids = {item.tool_call_id for item in invoked}
            executed_row = dict(row)
            executed_row["tool_calls"] = [call for call in row.get("tool_calls", [])
                                          if getattr(call, "id", None) in invoked_ids]
            executed_row["tool_results"] = invoked
            self._write(self.executed_path, executed_row)
        return result

    @staticmethod
    def _write(path, record):
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, sort_keys=True, ensure_ascii=False,
                                     default=lambda value: asdict(value) if is_dataclass(value)
                                     else str(value)) + "\n")
