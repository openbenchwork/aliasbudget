"""Real OpenAI Agents SDK dispatch probes with a deterministic local model stub."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from agents import Agent, FunctionTool, RunConfig, Runner
from agents.items import ModelResponse, ToolCallOutputItem, TResponseInputItem
from agents.models.interface import Model, ModelTracing
from agents.tool import ToolContext
from agents.tracing import set_tracing_disabled
from agents.usage import Usage
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

from .modeling import (
    ContextSpec,
    RegistrySpec,
    ToolSpec,
    effective_public_name,
    enabled_tools,
    evaluate_condition,
)

MARKER_PREFIX = "ALIASBUDGET::"


def _empty_schema() -> dict[str, object]:
    return {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    }


class ProbeError(RuntimeError):
    """Raised when real SDK execution diverges from the expected probe setup."""


@dataclass(frozen=True)
class ProbeContext:
    flags: dict[str, bool]


def marker_for(impl_id: str) -> str:
    return f"{MARKER_PREFIX}{impl_id}"


def _marker_to_impl_id(marker: str) -> str | None:
    if marker.startswith(MARKER_PREFIX):
        return marker[len(MARKER_PREFIX) :]
    return None


def _final_message(text: str, message_id: str) -> ResponseOutputMessage:
    return ResponseOutputMessage(
        id=message_id,
        type="message",
        role="assistant",
        status="completed",
        content=[ResponseOutputText(text=text, type="output_text", annotations=[])],
    )


def _agent_tool_arguments(tool: Any) -> str:
    schema = getattr(tool, "params_json_schema", None)
    if not isinstance(schema, dict):
        return "{}"
    required = schema.get("required") or []
    if isinstance(required, list) and "input" in required:
        return json.dumps({"input": "aliasbudget-probe"}, sort_keys=True, separators=(",", ":"))
    return "{}"


class ProbeModel(Model):
    """Deterministic model stub that calls every distinct declared public tool name once."""

    def __init__(self) -> None:
        self.call_count = 0
        self.declared_names: list[str] = []
        self.issued_calls: dict[str, str] = {}

    async def get_response(
        self,
        system_instructions: str | None,
        input: str | list[TResponseInputItem],
        model_settings: Any,
        tools: list[Any],
        output_schema: Any,
        handoffs: list[Any],
        tracing: ModelTracing,
        *,
        previous_response_id: str | None,
        conversation_id: str | None,
        prompt: Any,
    ) -> ModelResponse:
        self.call_count += 1
        if self.call_count == 1:
            self.declared_names = [
                name for name in (getattr(tool, "name", None) for tool in tools) if isinstance(name, str) and name
            ]
            outputs: list[ResponseFunctionToolCall] = []
            seen: set[str] = set()
            for tool in tools:
                name = getattr(tool, "name", None)
                if not isinstance(name, str) or not name or name in seen:
                    continue
                seen.add(name)
                call_id = f"call_{len(seen) - 1}_{name}"
                self.issued_calls[call_id] = name
                outputs.append(
                    ResponseFunctionToolCall(
                        type="function_call",
                        call_id=call_id,
                        name=name,
                        arguments=_agent_tool_arguments(tool),
                    )
                )
            if outputs:
                return ModelResponse(output=outputs, usage=Usage(), response_id=None)
        return ModelResponse(
            output=[_final_message("aliasbudget-probe-complete", "msg_probe_final")],
            usage=Usage(),
            response_id=None,
        )

    async def stream_response(
        self,
        system_instructions: str | None,
        input: str | list[TResponseInputItem],
        model_settings: Any,
        tools: list[Any],
        output_schema: Any,
        handoffs: list[Any],
        tracing: ModelTracing,
        *,
        previous_response_id: str | None,
        conversation_id: str | None,
        prompt: Any,
    ) -> Any:  # pragma: no cover - probes use non-streaming Runner.run
        raise NotImplementedError("aliasbudget probes use Runner.run, not streaming")
        yield  # type: ignore[misc]


class MarkerModel(Model):
    """Deterministic model for an agent-as-tool subagent: returns its unique marker as output."""

    def __init__(self, marker: str) -> None:
        self.marker = marker
        self.call_count = 0

    async def get_response(
        self,
        system_instructions: str | None,
        input: str | list[TResponseInputItem],
        model_settings: Any,
        tools: list[Any],
        output_schema: Any,
        handoffs: list[Any],
        tracing: ModelTracing,
        *,
        previous_response_id: str | None,
        conversation_id: str | None,
        prompt: Any,
    ) -> ModelResponse:
        self.call_count += 1
        return ModelResponse(
            output=[_final_message(self.marker, "msg_marker")],
            usage=Usage(),
            response_id=None,
        )

    async def stream_response(
        self,
        system_instructions: str | None,
        input: str | list[TResponseInputItem],
        model_settings: Any,
        tools: list[Any],
        output_schema: Any,
        handoffs: list[Any],
        tracing: ModelTracing,
        *,
        previous_response_id: str | None,
        conversation_id: str | None,
        prompt: Any,
    ) -> Any:  # pragma: no cover - probes use non-streaming Runner.run
        raise NotImplementedError("aliasbudget probes use Runner.run, not streaming")
        yield  # type: ignore[misc]


def _enabled_predicate(spec: ToolSpec, context: ContextSpec | None = None) -> Any:
    def predicate(run_context: Any, _agent: Any = None) -> bool:
        try:
            flags = run_context.context.flags
        except AttributeError:
            if context is None:
                raise
            flags = context.flags
        return evaluate_condition(spec.enable_when, flags)

    return predicate


def _make_function_tool(spec: ToolSpec, public_name: str, context: ContextSpec | None = None) -> FunctionTool:
    marker = marker_for(spec.id)

    async def invoke_tool(_tool_context: ToolContext[Any], _args: str) -> str:
        return marker

    return FunctionTool(
        name=public_name,
        description=spec.description,
        params_json_schema=_empty_schema(),
        on_invoke_tool=invoke_tool,
        is_enabled=_enabled_predicate(spec, context),
    )


def _make_agent_tool(
    spec: ToolSpec,
    public_name: str | None,
    context: ContextSpec | None = None,
) -> FunctionTool:
    marker = marker_for(spec.id)
    subagent = Agent(
        name=spec.name,
        instructions=f"Return the marker {marker} as the final output.",
        model=MarkerModel(marker),
    )
    return subagent.as_tool(
        tool_name=public_name,
        tool_description=spec.description,
        is_enabled=_enabled_predicate(spec, context),
    )


def build_tools(
    registry: RegistrySpec,
    aliases: Mapping[str, str] | None = None,
    context: ContextSpec | None = None,
) -> list[FunctionTool]:
    """Build real SDK tools for every implementation in registration order."""
    tools: list[FunctionTool] = []
    for spec in registry.tools:
        alias = aliases.get(spec.id) if aliases else None
        if spec.kind == "function":
            public_name = alias if alias is not None else spec.name
            tools.append(_make_function_tool(spec, public_name, context))
        else:
            # With no alias, pass tool_name=None so the real SDK derives the name.
            tools.append(_make_agent_tool(spec, alias, context))
    return tools


def order_tools(tools: list[FunctionTool], order: str) -> list[FunctionTool]:
    if order == "forward":
        return list(tools)
    if order == "reverse":
        return list(reversed(tools))
    raise ValueError(f"unknown registration order {order!r}")


async def probe_combo(
    registry: RegistrySpec,
    context: ContextSpec,
    order: str,
    aliases: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run one registry/context/registration-order probe through real SDK dispatch."""
    set_tracing_disabled(True)
    all_tools = order_tools(build_tools(registry, aliases=aliases, context=context), order)
    probe_model = ProbeModel()
    root = Agent(
        name="aliasbudget_root",
        instructions="aliasbudget probe harness",
        model=probe_model,
        tools=all_tools,
    )
    result = await Runner.run(
        root,
        input="aliasbudget-probe",
        context=ProbeContext(flags=dict(context.flags)),
        run_config=RunConfig(tracing_disabled=True),
    )

    enabled = enabled_tools(registry, context)
    if order == "reverse":
        enabled = list(reversed(enabled))
    expected_names = [effective_public_name(spec, aliases) for spec in enabled]
    if probe_model.declared_names != expected_names:
        raise ProbeError(
            f"{registry.id}/{context.id}/{order}: model declarations {probe_model.declared_names!r} "
            f"do not match capability-enabled expected names {expected_names!r}"
        )

    marker_to_impl = {marker_for(spec.id): spec.id for spec in registry.tools}
    outputs_by_call: dict[str, str] = {}
    for item in result.new_items:
        if not isinstance(item, ToolCallOutputItem):
            continue
        raw = item.raw_item
        call_id = raw.get("call_id") if isinstance(raw, dict) else getattr(raw, "call_id", None)
        if not isinstance(call_id, str):
            continue
        if call_id in outputs_by_call:
            raise ProbeError(f"{registry.id}/{context.id}/{order}: duplicate output for {call_id}")
        outputs_by_call[call_id] = item.output if isinstance(item.output, str) else str(item.output)

    if set(outputs_by_call) != set(probe_model.issued_calls):
        raise ProbeError(
            f"{registry.id}/{context.id}/{order}: issued calls {sorted(probe_model.issued_calls)} "
            f"did not all produce outputs: {sorted(outputs_by_call)}"
        )

    dispatch: dict[str, str] = {}
    for call_id, public_name in probe_model.issued_calls.items():
        output = outputs_by_call[call_id]
        impl_id = marker_to_impl.get(output)
        if impl_id is None:
            raise ProbeError(
                f"{registry.id}/{context.id}/{order}: tool {public_name!r} returned unexpected "
                f"output {output!r} instead of an implementation marker"
            )
        dispatch[public_name] = impl_id

    return {
        "declared_names": probe_model.declared_names,
        "dispatch": dict(sorted(dispatch.items())),
        "model_calls": probe_model.call_count,
        "enabled_ids": [spec.id for spec in enabled],
    }
