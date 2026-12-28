"""Tests for the exhaustive subset solver and independent oracle."""

from __future__ import annotations

import itertools
import random

import pytest

from aliasbudget.modeling import (
    RegistrySpec,
    ToolSpec,
    conflict_edges,
    context_collisions,
    effective_public_name,
    enumerate_contexts,
    validate_alias_plan,
)
from aliasbudget.oracle import independent_min_renames
from aliasbudget.solver import (
    DEFAULT_SUBSET_BUDGET,
    SolverBudgetExceeded,
    make_alias_plan,
    solve_minimum_renames,
)


def _tool(
    tool_id: str,
    name: str,
    *,
    kind: str = "function",
    enable_when: dict | None = None,
    protected: bool = False,
    family: str = "explicit_duplicate",
) -> ToolSpec:
    return ToolSpec(
        id=tool_id,
        kind=kind,
        name=name,
        description=tool_id,
        enable_when=enable_when or {"all": [], "not": []},
        protected=protected,
        family=family,
    )


def test_solver_matches_oracle_on_fixture_suite(suite, contexts):
    expected_min = {
        "orders_explicit": 1,
        "support_agents": 2,
        "admin_triage": 1,
        "feature_flag_clique": 2,
        "multi_collision": 3,
        "large_registry": 3,
        "protected_explicit_infeasible": None,
        "protected_agent_infeasible": None,
    }
    feasible = 0
    infeasible = 0
    for registry in suite.registries:
        edges = conflict_edges(registry, contexts)
        protected_ids = [tool.id for tool in registry.tools if tool.protected]
        solver_result = solve_minimum_renames(registry, contexts)
        oracle_result = independent_min_renames(edges, protected_ids)
        assert solver_result["min_renames"] == oracle_result["min_renames"] == expected_min[registry.id]
        assert solver_result["feasible"] == oracle_result["feasible"]
        if solver_result["feasible"]:
            feasible += 1
            assert validate_alias_plan(registry, contexts, solver_result["aliases"])[0]
        else:
            infeasible += 1
            assert oracle_result["reason"] == "protected_protected_edge"
            assert solver_result["reason"] is not None
            assert solver_result["aliases"] == {}
    assert feasible == 6
    assert infeasible == 2


def test_protected_infeasible_registries_have_no_legal_cover(suite, contexts):
    by_id = {registry.id: registry for registry in suite.registries}
    for registry_id, expected_edge in [
        ("protected_explicit_infeasible", ["r7_place_legacy", "r7_place_new"]),
        ("protected_agent_infeasible", ["r8_priority_admin", "r8_priority_billing"]),
    ]:
        registry = by_id[registry_id]
        edges = conflict_edges(registry, contexts)
        assert expected_edge in [list(edge) for edge in edges]
        protected_edges = [
            edge for edge in edges if all(tool_id in {t.id for t in registry.tools if t.protected} for tool_id in edge)
        ]
        assert protected_edges
        result = solve_minimum_renames(registry, contexts)
        assert result["feasible"] is False
        assert result["min_renames"] is None


def test_alias_plan_removes_all_context_conflicts_and_preserves_protected_names(suite, contexts):
    for registry in suite.registries:
        result = solve_minimum_renames(registry, contexts)
        if not result["feasible"]:
            continue
        aliases = result["aliases"]
        assert len(aliases) == result["min_renames"]
        assert all(len(alias) <= 64 for alias in aliases.values())
        assert len(set(aliases.values())) == len(aliases)
        for tool in registry.tools:
            if tool.protected:
                assert tool.id not in aliases
                assert effective_public_name(tool, aliases) == effective_public_name(tool)
        assert conflict_edges(registry, contexts, aliases) == []
        for context in contexts:
            assert context_collisions(registry, context, aliases) == {}
        assert validate_alias_plan(registry, contexts, aliases)[0]


def test_alias_plan_avoids_existing_name_collisions_and_is_deterministic():
    tools = (
        _tool("a", "dup", enable_when={"all": ["x"], "not": []}),
        _tool("b", "dup", enable_when={"all": ["y"], "not": []}),
        _tool("dup__a", "dup__a", enable_when={"all": [], "not": []}, family="unique"),
    )
    registry = RegistrySpec(id="r", title="r", tools=tools)
    first = make_alias_plan(registry, {"a"})
    second = make_alias_plan(registry, {"a"})
    assert first == second
    # Candidate "dup__a" is already a registry name, so a deterministic suffix is needed.
    assert first["a"] != "dup__a"
    assert first["a"].startswith("dup__a_")
    contexts = enumerate_contexts(["x", "y", "z", "w"])
    result = solve_minimum_renames(registry, contexts)
    assert result["feasible"] is True
    assert result["min_renames"] == 1
    assert result["aliases"] == first
    assert validate_alias_plan(registry, contexts, first)[0]


def test_subset_budget_enforces_4096_and_full_twelve_tool_enumeration():
    assert DEFAULT_SUBSET_BUDGET == 4096

    # Twelve tools, two protected tools sharing an explicit name: infeasible, so the solver
    # must exhaust the entire 2^12 = 4096 subset space and then report infeasible.
    tools = [
        _tool("p1", "same", enable_when={"all": ["a"], "not": []}, protected=True),
        _tool("p2", "same", enable_when={"all": ["b"], "not": []}, protected=True),
    ]
    for index in range(10):
        tools.append(
            _tool(
                f"u{index}",
                f"unique_{index}",
                enable_when={"all": [], "not": []},
                family="unique",
            )
        )
    registry = RegistrySpec(id="full", title="full", tools=tuple(tools))
    contexts = enumerate_contexts(["a", "b", "c", "d"])
    result = solve_minimum_renames(registry, contexts)
    assert result["feasible"] is False
    assert result["subsets_enumerated"] == 4096
    assert result["subset_space"] == 4096
    assert result["subset_budget"] == 4096

    # More than 12 tools exceed the pre-registered subset bound and are rejected explicitly.
    thirteen = tuple(
        _tool(f"t{i}", f"name_{i}", family="unique", enable_when={"all": [], "not": []}) for i in range(13)
    )
    with pytest.raises(SolverBudgetExceeded):
        solve_minimum_renames(RegistrySpec(id="too_many", title="", tools=thirteen), contexts)

    # A smaller explicit budget is also enforced.
    with pytest.raises(SolverBudgetExceeded):
        solve_minimum_renames(registry, contexts, subset_budget=4095)


def test_oracle_matches_bruteforce_on_random_graphs():
    rng = random.Random(20261228)
    for _ in range(80):
        node_count = rng.randint(2, 6)
        nodes = [f"n{i}" for i in range(node_count)]
        edges = []
        for left, right in itertools.combinations(nodes, 2):
            if rng.random() < 0.3:
                edges.append((left, right))
        protected = {node for node in nodes if rng.random() < 0.25}
        result = independent_min_renames(edges, sorted(protected))

        has_protected_edge = any(u in protected and v in protected for u, v in edges)
        brute_cover = None
        if not has_protected_edge:
            candidates = [node for node in nodes if node not in protected]
            for size in range(len(candidates) + 1):
                for subset in itertools.combinations(candidates, size):
                    chosen = set(subset)
                    if all(u in chosen or v in chosen for u, v in edges):
                        brute_cover = size
                        break
                if brute_cover is not None:
                    break
        if has_protected_edge:
            assert result["feasible"] is False
            assert result["min_renames"] is None
        else:
            assert result["feasible"] is True
            assert result["min_renames"] == brute_cover
            assert set(result["cover"]).isdisjoint(protected)
            assert all(u in result["cover"] or v in result["cover"] for u, v in edges)
