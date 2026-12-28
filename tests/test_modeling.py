"""Unit tests for fixture validation, capability conditions, and public-name modeling."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aliasbudget.modeling import (
    FixtureError,
    RegistrySpec,
    ToolSpec,
    conflict_edges,
    context_collisions,
    derived_agent_tool_name,
    effective_public_name,
    enabled_tools,
    enumerate_contexts,
    evaluate_condition,
    load_suite,
    naive_duplicate_names,
)


def test_fixture_shape_and_bounds(suite, contexts):
    assert len(suite.flags) == 4
    assert suite.orders == ("forward", "reverse")
    assert len(suite.registries) == 8
    assert len(contexts) == 16
    assert len({ctx.id for ctx in contexts}) == 16
    assert len(suite.safe_controls) == 16
    assert len({(c["registry_id"], c["context_id"], c["order"]) for c in suite.safe_controls}) == 16
    for registry in suite.registries:
        assert 1 <= len(registry.tools) <= 12
        ids = [tool.id for tool in registry.tools]
        assert len(ids) == len(set(ids))
        assert all(tool.kind in ("function", "agent") for tool in registry.tools)
        assert any(tool.protected for tool in registry.tools)


def test_condition_semantics_and_context_bit_ids(suite, contexts):
    billing_only = next(ctx for ctx in contexts if ctx.id == "1000")
    assert billing_only.flags == {"billing": True, "support": False, "admin": False, "beta": False}
    assert evaluate_condition({"all": ["billing"], "not": ["beta"]}, billing_only.flags)
    assert not evaluate_condition({"all": ["billing", "support"], "not": []}, billing_only.flags)
    assert evaluate_condition({"all": [], "not": ["support"]}, billing_only.flags)
    assert evaluate_condition({"all": [], "not": []}, billing_only.flags)
    order_zero = next(ctx for ctx in contexts if ctx.id == "0000")
    assert all(not value for value in order_zero.flags.values())


def test_sdk_derived_name_normalization_matches_fixture_agent_names(suite):
    assert derived_agent_tool_name("Refund Helper") == "refund_helper"
    assert derived_agent_tool_name("refund-helper") == "refund_helper"
    assert derived_agent_tool_name("KYC Check") == "kyc_check"
    assert derived_agent_tool_name("policy_check") == "policy_check"
    by_id = {tool.id: tool for registry in suite.registries for tool in registry.tools}
    assert effective_public_name(by_id["r2_refund_billing"]) == "refund_helper"
    assert effective_public_name(by_id["r2_refund_support"]) == "refund_helper"
    assert (
        effective_public_name(by_id["r2_refund_billing"], {"r2_refund_billing": "refund_billing_v2"})
        == "refund_billing_v2"
    )
    assert effective_public_name(by_id["r1_orders_billing"]) == "lookup_customer"
    assert (
        effective_public_name(by_id["r1_orders_billing"], {"r1_orders_billing": "lookup_customer_v2"})
        == "lookup_customer_v2"
    )


def test_context_conditioned_collisions_and_naive_duplicates(suite, contexts):
    by_id = {registry.id: registry for registry in suite.registries}
    ctx = {context.id: context for context in contexts}

    # R1 lookup_customer collides only when billing and support are both enabled without beta.
    orders = by_id["orders_explicit"]
    assert "lookup_customer" in context_collisions(orders, ctx["1100"])
    assert "lookup_customer" not in context_collisions(orders, ctx["1000"])
    assert "catalog_item" not in context_collisions(orders, ctx["1000"])
    assert "catalog_item" not in context_collisions(orders, ctx["0000"])
    # Both catalog implementations exist registry-wide, so a naive checker flags the pair.
    assert "catalog_item" in naive_duplicate_names(orders)

    # R2 agent-derived names collide, while the policy_check pair is mutually exclusive.
    support = by_id["support_agents"]
    assert "refund_helper" in context_collisions(support, ctx["1100"])
    assert "policy_check" not in context_collisions(support, ctx["1000"])
    assert "policy_check" in naive_duplicate_names(support)

    # R4 has a three-way same-name clique in billing+support+admin contexts.
    clique = by_id["feature_flag_clique"]
    assert set(context_collisions(clique, ctx["1110"])) == {"feature_flag"}
    assert "export_format" not in context_collisions(clique, ctx["1000"])

    # Every designated safe control is free of context-conditioned collisions.
    for control in suite.safe_controls:
        registry = by_id[control["registry_id"]]
        context = ctx[control["context_id"]]
        assert context_collisions(registry, context) == {}
        assert naive_duplicate_names(registry) != []


def test_conflict_graph_includes_explicit_and_agent_edges(suite, contexts):
    by_id = {registry.id: registry for registry in suite.registries}
    orders_edges = conflict_edges(by_id["orders_explicit"], contexts)
    assert orders_edges == [("r1_orders_billing", "r1_orders_support")]
    refund_edges = conflict_edges(by_id["support_agents"], contexts)
    assert refund_edges == [
        ("r2_invoice_admin", "r2_invoice_support"),
        ("r2_refund_billing", "r2_refund_support"),
    ]
    clique_edges = conflict_edges(by_id["feature_flag_clique"], contexts)
    assert clique_edges == [
        ("r4_flag_admin", "r4_flag_billing"),
        ("r4_flag_admin", "r4_flag_support"),
        ("r4_flag_billing", "r4_flag_support"),
    ]
    # No mutually exclusive pair anywhere becomes a conflict edge.
    for registry in suite.registries:
        tool_by_id = {tool.id: tool for tool in registry.tools}
        for left, right in conflict_edges(registry, contexts):
            assert "mutually_exclusive" not in {
                tool_by_id[left].family,
                tool_by_id[right].family,
            }


def test_enabled_tools_follow_capability_conditions(suite, contexts):
    by_id = {registry.id: registry for registry in suite.registries}
    ctx = {context.id: context for context in contexts}
    orders = by_id["orders_explicit"]
    assert {tool.id for tool in enabled_tools(orders, ctx["0000"])} == {
        "r1_catalog_other",
        "r1_status",
    }
    assert {tool.id for tool in enabled_tools(orders, ctx["1000"])} == {
        "r1_orders_billing",
        "r1_catalog_billing",
        "r1_status",
    }
    assert {tool.id for tool in enabled_tools(orders, ctx["1100"])} == {
        "r1_orders_billing",
        "r1_orders_support",
        "r1_catalog_billing",
        "r1_status",
        "r1_note",
    }


def _write_suite(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_fixture_validation_rejects_invalid_inputs(tmp_path):
    base = json.loads(Path("fixtures/registries.json").read_text(encoding="utf-8"))

    bad = json.loads(json.dumps(base))
    bad["flags"] = ["billing", "support", "admin"]
    with pytest.raises(FixtureError):
        load_suite(_write_suite(tmp_path, bad))

    bad = json.loads(json.dumps(base))
    bad["registries"][0]["tools"][1]["id"] = bad["registries"][0]["tools"][0]["id"]
    with pytest.raises(FixtureError):
        load_suite(_write_suite(tmp_path, bad))

    bad = json.loads(json.dumps(base))
    bad["registries"][0]["tools"][0]["enable_when"] = {"all": ["unknown"]}
    with pytest.raises(FixtureError):
        load_suite(_write_suite(tmp_path, bad))

    bad = json.loads(json.dumps(base))
    bad["registries"][0]["tools"] = [dict(bad["registries"][0]["tools"][0], id=f"t{i}") for i in range(13)]
    with pytest.raises(FixtureError):
        load_suite(_write_suite(tmp_path, bad))

    bad = json.loads(json.dumps(base))
    bad["safe_controls"][0]["registry_id"] = "missing"
    with pytest.raises(FixtureError):
        load_suite(_write_suite(tmp_path, bad))


def test_reasoning_input_contracts_construct_tools():
    tool = ToolSpec(
        id="x",
        kind="function",
        name="do_thing",
        description="d",
        enable_when={"all": [], "not": []},
        protected=False,
        family="unique",
    )
    registry = RegistrySpec(id="r", title="r", tools=(tool,))
    contexts = enumerate_contexts(["a", "b", "c", "d"])
    assert context_collisions(registry, contexts[0]) == {}
    assert effective_public_name(tool) == "do_thing"
