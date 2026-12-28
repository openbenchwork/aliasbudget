"""Exhaustive minimum public-name rename solver (bounded to 4,096 subsets)."""

from __future__ import annotations

import hashlib
import itertools
import re
from collections.abc import Iterable, Mapping

from .modeling import (
    ContextSpec,
    RegistrySpec,
    conflict_edges,
    effective_public_name,
    validate_alias_plan,
)

DEFAULT_SUBSET_BUDGET = 4096


class SolverBudgetExceeded(RuntimeError):
    """Raised when a registry would require enumerating more than the subset budget."""


def _sanitize_alias_seed(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", raw)
    if len(cleaned) > 64:
        digest = hashlib.sha1(cleaned.encode("utf-8")).hexdigest()[:8]
        cleaned = cleaned[:55] + "_" + digest
    return cleaned


def make_alias_plan(
    registry: RegistrySpec,
    renamed_ids: Iterable[str],
) -> dict[str, str]:
    """Build deterministic fresh aliases for the selected implementations."""
    renamed_set = set(renamed_ids)
    forbidden = {effective_public_name(tool) for tool in registry.tools}
    aliases: dict[str, str] = {}
    for tool in registry.tools:
        if tool.id not in renamed_set:
            continue
        base = effective_public_name(tool)
        seed = _sanitize_alias_seed(f"{base}__{tool.id}")
        candidate = seed
        suffix = 2
        while candidate in forbidden:
            marker = f"_{suffix}"
            candidate = seed[: 64 - len(marker)] + marker
            suffix += 1
        forbidden.add(candidate)
        aliases[tool.id] = candidate
    return aliases


def solve_minimum_renames(
    registry: RegistrySpec,
    contexts: list[ContextSpec],
    subset_budget: int = DEFAULT_SUBSET_BUDGET,
) -> dict[str, object]:
    """Find a minimum-size valid rename subset by exhaustive subset enumeration.

    Subsets are enumerated in increasing cardinality and lexicographic registry
    order. Protected implementations may never appear in a rename subset. The
    search is bounded at ``subset_budget`` subsets (4,096 by default, the full
    subset space for the maximum of 12 implementations).
    """
    edges = conflict_edges(registry, contexts)
    tool_ids = [tool.id for tool in registry.tools]
    protected_ids = sorted(tool.id for tool in registry.tools if tool.protected)
    tool_count = len(tool_ids)
    if 2**tool_count > subset_budget:
        raise SolverBudgetExceeded(
            f"registry {registry.id!r} has {tool_count} tools (2^{tool_count} subsets), "
            f"exceeding budget {subset_budget}"
        )

    enumerated = 0
    for size in range(tool_count + 1):
        for combo in itertools.combinations(range(tool_count), size):
            enumerated += 1
            if enumerated > subset_budget:
                raise SolverBudgetExceeded(f"registry {registry.id!r} exceeded subset budget {subset_budget}")
            subset_ids = {tool_ids[index] for index in combo}
            if any(registry.tools[index].protected for index in combo):
                continue
            if not all(a in subset_ids or b in subset_ids for a, b in edges):
                continue
            aliases = make_alias_plan(registry, subset_ids)
            valid, _reason = validate_alias_plan(registry, contexts, aliases)
            if not valid:
                continue
            return {
                "feasible": True,
                "min_renames": size,
                "aliases": dict(sorted(aliases.items())),
                "renamed_ids": [tool_ids[index] for index in combo],
                "subsets_enumerated": enumerated,
                "subset_budget": subset_budget,
                "subset_space": 2**tool_count,
                "conflict_edges": [list(edge) for edge in edges],
                "protected_ids": protected_ids,
                "reason": None,
            }

    return {
        "feasible": False,
        "min_renames": None,
        "aliases": {},
        "renamed_ids": [],
        "subsets_enumerated": enumerated,
        "subset_budget": subset_budget,
        "subset_space": 2**tool_count,
        "conflict_edges": [list(edge) for edge in edges],
        "protected_ids": protected_ids,
        "reason": "no subset of unprotected implementations covers all conflict edges",
    }


def rename_count(result: Mapping[str, object]) -> int | None:
    value = result.get("min_renames")
    return int(value) if isinstance(value, int) else None
