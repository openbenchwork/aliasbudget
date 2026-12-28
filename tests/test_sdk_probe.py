"""Live real OpenAI Agents SDK dispatch tests (offline deterministic local model stub)."""

from __future__ import annotations

import asyncio
import socket

import pytest

from aliasbudget.modeling import derived_agent_tool_name, effective_public_name, enabled_tools
from aliasbudget.probe import build_tools, probe_combo
from aliasbudget.solver import solve_minimum_renames

pytestmark = pytest.mark.live


def _ctx(contexts, context_id: str):
    return next(context for context in contexts if context.id == context_id)


def test_real_sdk_explicit_duplicate_dispatch_is_last_wins(suite, contexts):
    registry = next(r for r in suite.registries if r.id == "orders_explicit")
    context = _ctx(contexts, "1100")  # billing + support enabled, beta disabled
    forward = asyncio.run(probe_combo(registry, context, "forward"))
    reverse = asyncio.run(probe_combo(registry, context, "reverse"))

    assert forward["declared_names"].count("lookup_customer") == 2
    assert reverse["declared_names"].count("lookup_customer") == 2
    # Last registration wins in the real Runner dispatch map.
    assert forward["dispatch"]["lookup_customer"] == "r1_orders_support"
    assert reverse["dispatch"]["lookup_customer"] == "r1_orders_billing"
    assert forward["dispatch"]["catalog_item"] == "r1_catalog_billing"
    assert forward["dispatch"]["order_status"] == "r1_status"
    assert forward["dispatch"]["order_note"] == "r1_note"


def test_real_sdk_agent_derived_name_collision_dispatch(suite, contexts):
    registry = next(r for r in suite.registries if r.id == "support_agents")
    built = {tool.name for tool in build_tools(registry)}
    assert "refund_helper" in built
    agent_tools = [tool for tool in build_tools(registry) if getattr(tool, "_is_agent_tool", False)]
    assert {tool.name for tool in agent_tools} == {"refund_helper", "policy_check", "policy_check"}
    assert derived_agent_tool_name("Refund Helper") == "refund_helper"
    assert derived_agent_tool_name("refund-helper") == "refund_helper"

    context = _ctx(contexts, "1100")  # billing + support enabled, beta disabled
    forward = asyncio.run(probe_combo(registry, context, "forward"))
    reverse = asyncio.run(probe_combo(registry, context, "reverse"))
    assert forward["declared_names"].count("refund_helper") == 2
    assert reverse["declared_names"].count("refund_helper") == 2
    # Nested real Runner execution returns the unique marker of the last registered agent tool.
    assert forward["dispatch"]["refund_helper"] == "r2_refund_support"
    assert reverse["dispatch"]["refund_helper"] == "r2_refund_billing"
    assert forward["dispatch"]["invoice_lookup"] == "r2_invoice_support"
    assert forward["dispatch"]["policy_check"] == "r2_audit_billing"


def test_real_sdk_capability_enablement_filters_model_tool_declarations(suite, contexts):
    registry = next(r for r in suite.registries if r.id == "orders_explicit")
    context = _ctx(contexts, "0000")
    forward = asyncio.run(probe_combo(registry, context, "forward"))
    reverse = asyncio.run(probe_combo(registry, context, "reverse"))
    enabled_ids = {tool.id for tool in enabled_tools(registry, context)}
    assert enabled_ids == {"r1_catalog_other", "r1_status"}
    assert forward["declared_names"] == ["catalog_item", "order_status"]
    assert reverse["declared_names"] == ["order_status", "catalog_item"]
    assert set(forward["dispatch"].values()) == enabled_ids
    assert "r1_orders_billing" not in forward["dispatch"].values()
    assert "r1_orders_support" not in forward["dispatch"].values()


def test_real_sdk_alias_override_restores_agent_and_function_dispatch(suite, contexts):
    by_id = {registry.id: registry for registry in suite.registries}
    for registry_id, context_id, expected_ids in [
        (
            "support_agents",
            "1110",  # billing, support, admin enabled, beta disabled
            {
                "r2_refund_billing",
                "r2_refund_support",
                "r2_invoice_admin",
                "r2_invoice_support",
            },
        ),
        (
            "orders_explicit",
            "1100",
            {"r1_orders_billing", "r1_orders_support"},
        ),
    ]:
        registry = by_id[registry_id]
        context = _ctx(contexts, context_id)
        result = solve_minimum_renames(registry, contexts)
        assert result["feasible"] is True
        aliases = result["aliases"]
        forward = asyncio.run(probe_combo(registry, context, "forward", aliases=aliases))
        reverse = asyncio.run(probe_combo(registry, context, "reverse", aliases=aliases))
        for probe in (forward, reverse):
            assert len(probe["declared_names"]) == len(set(probe["declared_names"]))
            assert expected_ids <= set(probe["dispatch"].values())
        assert forward["dispatch"] == reverse["dispatch"]
        for impl_id in expected_ids:
            if impl_id in aliases:
                assert forward["dispatch"][aliases[impl_id]] == impl_id
            else:
                name = effective_public_name(next(tool for tool in registry.tools if tool.id == impl_id), aliases)
                assert forward["dispatch"][name] == impl_id


def test_real_sdk_probe_runs_without_api_key_or_network(suite, contexts, monkeypatch):
    def _forbid_network(*_args, **_kwargs):
        raise AssertionError("offline probe attempted a network connection")

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(socket, "create_connection", _forbid_network)
    registry = next(r for r in suite.registries if r.id == "admin_triage")
    context = _ctx(contexts, "0000")
    probe = asyncio.run(probe_combo(registry, context, "forward"))
    assert probe["dispatch"] == {"queue_owner": "r3_queue_other"}
