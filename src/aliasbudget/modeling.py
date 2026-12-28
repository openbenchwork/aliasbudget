"""Modeling for aliasbudget: contexts, capability enablement, and public names."""

from __future__ import annotations

import itertools
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agents.util._transforms import transform_string_function_style

VALID_KINDS = ("function", "agent")
VALID_FAMILIES = ("explicit_duplicate", "agent_derived", "mutually_exclusive", "unique")
VALID_ORDERS = ("forward", "reverse")


class FixtureError(ValueError):
    """Raised when a registry suite fails validation."""


@dataclass(frozen=True)
class ContextSpec:
    id: str
    flags: dict[str, bool]


@dataclass(frozen=True)
class ToolSpec:
    id: str
    kind: str
    name: str
    description: str
    enable_when: dict[str, list[str]]
    protected: bool
    family: str


@dataclass(frozen=True)
class RegistrySpec:
    id: str
    title: str
    tools: tuple[ToolSpec, ...]


@dataclass(frozen=True)
class SuiteSpec:
    flags: tuple[str, ...]
    orders: tuple[str, ...]
    registries: tuple[RegistrySpec, ...]
    safe_controls: tuple[dict[str, str], ...]


def derived_agent_tool_name(agent_name: str) -> str:
    """Use the pinned SDK's own agent-name-to-tool-name normalization."""
    return transform_string_function_style(agent_name)


def enumerate_contexts(flags: tuple[str, ...] | list[str]) -> list[ContextSpec]:
    contexts: list[ContextSpec] = []
    for values in itertools.product((False, True), repeat=len(flags)):
        mapping = dict(zip(flags, values, strict=True))
        ctx_id = "".join("1" if mapping[f] else "0" for f in flags)
        contexts.append(ContextSpec(id=ctx_id, flags=mapping))
    return contexts


def _validate_condition(cond: Any, flags: tuple[str, ...], where: str) -> dict[str, list[str]]:
    if not isinstance(cond, dict):
        raise FixtureError(f"{where}: enable_when must be an object")
    unknown_keys = set(cond) - {"all", "not"}
    if unknown_keys:
        raise FixtureError(f"{where}: unsupported enable_when keys {sorted(unknown_keys)}")
    cleaned: dict[str, list[str]] = {}
    for key in ("all", "not"):
        values = cond.get(key, [])
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise FixtureError(f"{where}: enable_when.{key} must be a list of flag names")
        for value in values:
            if value not in flags:
                raise FixtureError(f"{where}: unknown flag {value!r} in enable_when.{key}")
        cleaned[key] = list(values)
    return cleaned


def evaluate_condition(enable_when: Mapping[str, list[str]], flags: Mapping[str, bool]) -> bool:
    """Evaluate a conjunction of positive/negative Boolean capability literals."""
    for flag in enable_when.get("all", []):
        if not flags[flag]:
            return False
    for flag in enable_when.get("not", []):
        if flags[flag]:
            return False
    return True


def load_suite(path: str | Path) -> SuiteSpec:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise FixtureError("suite root must be an object")
    if raw.get("schema_version") != 1:
        raise FixtureError("schema_version must be 1")
    flags_raw = raw.get("flags")
    if (
        not isinstance(flags_raw, list)
        or len(flags_raw) != 4
        or len(set(flags_raw)) != 4
        or not all(isinstance(f, str) and f for f in flags_raw)
    ):
        raise FixtureError("flags must be four distinct non-empty names")
    flags = tuple(flags_raw)
    orders = tuple(raw.get("orders", []))
    if orders != VALID_ORDERS:
        raise FixtureError(f"orders must be {list(VALID_ORDERS)}")

    registries_raw = raw.get("registries")
    if not isinstance(registries_raw, list) or not registries_raw:
        raise FixtureError("registries must be a non-empty list")
    registries: list[RegistrySpec] = []
    registry_ids: set[str] = set()
    tool_ids: set[str] = set()
    for registry_index, registry_raw in enumerate(registries_raw):
        if not isinstance(registry_raw, dict):
            raise FixtureError(f"registry #{registry_index} must be an object")
        registry_id = registry_raw.get("id")
        if not isinstance(registry_id, str) or not registry_id:
            raise FixtureError(f"registry #{registry_index}: missing id")
        if registry_id in registry_ids:
            raise FixtureError(f"duplicate registry id {registry_id!r}")
        registry_ids.add(registry_id)
        title = registry_raw.get("title", "")
        if not isinstance(title, str):
            raise FixtureError(f"{registry_id}: title must be a string")
        tools_raw = registry_raw.get("tools")
        if not isinstance(tools_raw, list) or not tools_raw:
            raise FixtureError(f"{registry_id}: tools must be a non-empty list")
        if len(tools_raw) > 12:
            raise FixtureError(f"{registry_id}: at most 12 tools are supported")
        tools: list[ToolSpec] = []
        for tool_index, tool_raw in enumerate(tools_raw):
            where = f"{registry_id}.tools[{tool_index}]"
            if not isinstance(tool_raw, dict):
                raise FixtureError(f"{where}: must be an object")
            tool_id = tool_raw.get("id")
            if not isinstance(tool_id, str) or not tool_id:
                raise FixtureError(f"{where}: missing id")
            if tool_id in tool_ids:
                raise FixtureError(f"duplicate implementation id {tool_id!r}")
            tool_ids.add(tool_id)
            kind = tool_raw.get("kind")
            if kind not in VALID_KINDS:
                raise FixtureError(f"{where}: kind must be one of {VALID_KINDS}")
            name = tool_raw.get("name")
            if not isinstance(name, str) or not name:
                raise FixtureError(f"{where}: name must be a non-empty string")
            family = tool_raw.get("family")
            if family not in VALID_FAMILIES:
                raise FixtureError(f"{where}: family must be one of {VALID_FAMILIES}")
            protected = tool_raw.get("protected", False)
            if not isinstance(protected, bool):
                raise FixtureError(f"{where}: protected must be a boolean")
            description = tool_raw.get("description", name)
            if not isinstance(description, str):
                raise FixtureError(f"{where}: description must be a string")
            enable_when = _validate_condition(tool_raw.get("enable_when"), flags, where)
            tools.append(
                ToolSpec(
                    id=tool_id,
                    kind=kind,
                    name=name,
                    description=description,
                    enable_when=enable_when,
                    protected=protected,
                    family=family,
                )
            )
        registries.append(RegistrySpec(id=registry_id, title=title, tools=tuple(tools)))

    raw_controls = raw.get("safe_controls", [])
    if not isinstance(raw_controls, list):
        raise FixtureError("safe_controls must be a list")
    context_ids = {ctx.id for ctx in enumerate_contexts(flags)}
    controls: list[dict[str, str]] = []
    seen_controls: set[tuple[str, str, str]] = set()
    for index, control in enumerate(raw_controls):
        where = f"safe_controls[{index}]"
        if not isinstance(control, dict):
            raise FixtureError(f"{where}: must be an object")
        registry_id = control.get("registry_id")
        context_id = control.get("context_id")
        order = control.get("order")
        if registry_id not in registry_ids:
            raise FixtureError(f"{where}: unknown registry {registry_id!r}")
        if context_id not in context_ids:
            raise FixtureError(f"{where}: unknown context {context_id!r}")
        if order not in VALID_ORDERS:
            raise FixtureError(f"{where}: unknown order {order!r}")
        key = (str(registry_id), str(context_id), str(order))
        if key in seen_controls:
            raise FixtureError(f"{where}: duplicate safe control {key}")
        seen_controls.add(key)
        controls.append({"registry_id": str(registry_id), "context_id": str(context_id), "order": str(order)})

    return SuiteSpec(
        flags=flags,
        orders=orders,
        registries=tuple(registries),
        safe_controls=tuple(controls),
    )


def effective_public_name(tool: ToolSpec, aliases: Mapping[str, str] | None = None) -> str:
    """Public tool name for an implementation, before/after an alias plan."""
    if aliases and tool.id in aliases:
        return aliases[tool.id]
    if tool.kind == "function":
        return tool.name
    return derived_agent_tool_name(tool.name)


def public_name_map(registry: RegistrySpec, aliases: Mapping[str, str] | None = None) -> dict[str, str]:
    return {tool.id: effective_public_name(tool, aliases) for tool in registry.tools}


def enabled_tools(registry: RegistrySpec, context: ContextSpec) -> list[ToolSpec]:
    return [tool for tool in registry.tools if evaluate_condition(tool.enable_when, context.flags)]


def context_collisions(
    registry: RegistrySpec,
    context: ContextSpec,
    aliases: Mapping[str, str] | None = None,
) -> dict[str, list[str]]:
    """Enabled implementations sharing a public name in one context (context-conditioned check)."""
    groups: dict[str, list[str]] = {}
    for tool in enabled_tools(registry, context):
        name = effective_public_name(tool, aliases)
        groups.setdefault(name, []).append(tool.id)
    return {name: sorted(ids) for name, ids in sorted(groups.items()) if len(ids) > 1}


def naive_duplicate_names(registry: RegistrySpec) -> list[str]:
    """Registry-wide duplicate names ignoring capability enablement (what a naive checker flags)."""
    groups: dict[str, list[str]] = {}
    for tool in registry.tools:
        groups.setdefault(effective_public_name(tool), []).append(tool.id)
    return sorted(name for name, ids in groups.items() if len(ids) > 1)


def conflict_edges(
    registry: RegistrySpec,
    contexts: list[ContextSpec],
    aliases: Mapping[str, str] | None = None,
) -> list[tuple[str, str]]:
    """Undirected conflict graph edges: same effective public name in >=1 co-enabled context."""
    edges: set[tuple[str, str]] = set()
    for index, left in enumerate(registry.tools):
        for right in registry.tools[index + 1 :]:
            if effective_public_name(left, aliases) != effective_public_name(right, aliases):
                continue
            for context in contexts:
                if evaluate_condition(left.enable_when, context.flags) and evaluate_condition(
                    right.enable_when, context.flags
                ):
                    a, b = sorted((left.id, right.id))
                    edges.add((a, b))
                    break
    return sorted(edges)


def validate_alias_plan(
    registry: RegistrySpec,
    contexts: list[ContextSpec],
    aliases: Mapping[str, str],
) -> tuple[bool, str | None]:
    """Validate that an alias plan is name-safe, protected-safe, and removes all conflicts."""
    tool_by_id = {tool.id: tool for tool in registry.tools}
    for impl_id, alias in aliases.items():
        if impl_id not in tool_by_id:
            return False, f"alias targets unknown implementation {impl_id!r}"
        if tool_by_id[impl_id].protected:
            return False, f"alias changes protected implementation {impl_id!r}"
        if not alias or len(alias) > 64 or not alias.isascii():
            return False, f"invalid alias {alias!r} for {impl_id!r}"
        if not all(ch.isalnum() or ch in {"_", "-"} for ch in alias):
            return False, f"invalid alias characters in {alias!r}"
    names = [effective_public_name(tool, aliases) for tool in registry.tools]
    for tool in registry.tools:
        if tool.protected and effective_public_name(tool, aliases) != effective_public_name(tool):
            return False, f"protected name changed for {tool.id!r}"
    if len(set(names)) != len(names):
        # Duplicate names are only acceptable if never co-enabled.
        if conflict_edges(registry, contexts, aliases):
            return False, "aliases still leave a context conflict edge"
    for context in contexts:
        if context_collisions(registry, context, aliases):
            return False, f"aliases still collide in context {context.id}"
    return True, None
