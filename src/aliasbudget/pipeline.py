"""Deterministic end-to-end aliasbudget gate pipeline."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from agents.tracing import set_tracing_disabled

from .gatecheck import write_gate
from .modeling import (
    VALID_FAMILIES,
    ContextSpec,
    RegistrySpec,
    SuiteSpec,
    conflict_edges,
    context_collisions,
    effective_public_name,
    enabled_tools,
    enumerate_contexts,
    load_suite,
    naive_duplicate_names,
    validate_alias_plan,
)
from .oracle import independent_min_renames
from .probe import ProbeError, probe_combo
from .solver import DEFAULT_SUBSET_BUDGET, solve_minimum_renames

DEFAULT_SUITE = "fixtures/registries.json"
DEFAULT_REPORTS_DIR = "reports"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _unreachable_ids(
    registry: RegistrySpec,
    context: ContextSpec,
    dispatch: Mapping[str, str],
    aliases: Mapping[str, str] | None = None,
) -> tuple[dict[str, str], list[str]]:
    name_by_id: dict[str, str] = {}
    unreachable: list[str] = []
    for spec in enabled_tools(registry, context):
        public_name = effective_public_name(spec, aliases)
        name_by_id[spec.id] = public_name
        if dispatch.get(public_name) != spec.id:
            unreachable.append(spec.id)
    return dict(sorted(name_by_id.items())), sorted(unreachable)


async def _run_matrix(suite: SuiteSpec, contexts: list[ContextSpec]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for registry in suite.registries:
        for context in contexts:
            for order in suite.orders:
                probe = await probe_combo(registry, context, order)
                name_by_id, unreachable = _unreachable_ids(registry, context, probe["dispatch"])
                records.append(
                    {
                        "registry_id": registry.id,
                        "context_id": context.id,
                        "order": order,
                        "flags": dict(context.flags),
                        "enabled_ids": sorted(name_by_id),
                        "public_names": name_by_id,
                        "declared_names": probe["declared_names"],
                        "dispatch": probe["dispatch"],
                        "unreachable_ids": unreachable,
                    }
                )
    return records


def _baseline_report(suite: SuiteSpec, records: list[dict[str, Any]]) -> dict[str, Any]:
    registry_by_id = {registry.id: registry for registry in suite.registries}
    tool_by_id = {tool.id: tool for registry in suite.registries for tool in registry.tools}
    unique_pairs: dict[tuple[str, str, str], str] = {}
    for record in records:
        for impl_id in record["unreachable_ids"]:
            key = (record["registry_id"], impl_id, record["context_id"])
            unique_pairs[key] = tool_by_id[impl_id].family

    family_counts = {family: 0 for family in VALID_FAMILIES}
    detail: list[dict[str, Any]] = []
    per_registry: dict[str, int] = {registry.id: 0 for registry in suite.registries}
    for (registry_id, impl_id, context_id), family in sorted(unique_pairs.items()):
        family_counts[family] = family_counts.get(family, 0) + 1
        per_registry[registry_id] += 1
        detail.append(
            {
                "registry_id": registry_id,
                "implementation_id": impl_id,
                "context_id": context_id,
                "family": family,
                "protected": tool_by_id[impl_id].protected,
            }
        )
    verified_families = [
        family for family in ("explicit_duplicate", "agent_derived") if family_counts.get(family, 0) > 0
    ]
    return {
        "schema_version": 1,
        "unreachable_pairs": len(unique_pairs),
        "collision_families": len(verified_families),
        "verified_families": verified_families,
        "family_unreachable_pairs": family_counts,
        "unreachable_order_combo_pairs": sum(len(record["unreachable_ids"]) for record in records),
        "unreachable_combinations": sum(1 for record in records if record["unreachable_ids"]),
        "per_registry": per_registry,
        "unreachable_pairs_detail": detail,
        "method": (
            "Unique (registry_id, implementation_id, context_id) triples where the implementation "
            "is capability-enabled and is not the implementation dispatched by the real SDK for its "
            "public name in at least one registration order; observed from actual Runner dispatch."
        ),
        "registry_ids": [registry.id for registry in suite.registries],
        "registry_by_id_checked": len(registry_by_id),
    }


def _safe_controls_report(
    suite: SuiteSpec,
    contexts: list[ContextSpec],
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    registry_by_id = {registry.id: registry for registry in suite.registries}
    context_by_id = {context.id: context for context in contexts}
    record_by_key = {(record["registry_id"], record["context_id"], record["order"]): record for record in records}
    details: list[dict[str, Any]] = []
    for control in suite.safe_controls:
        registry_id = control["registry_id"]
        context_id = control["context_id"]
        order = control["order"]
        key = (registry_id, context_id, order)
        if key not in record_by_key:
            raise ProbeError(f"designated safe control was not executed: {key}")
        registry = registry_by_id[registry_id]
        context = context_by_id[context_id]
        collisions = context_collisions(registry, context)
        record = record_by_key[key]
        naive = naive_duplicate_names(registry)
        false_positive = bool(collisions)
        details.append(
            {
                "registry_id": registry_id,
                "context_id": context_id,
                "order": order,
                "detector_collisions": collisions,
                "false_positive": false_positive,
                "actual_unreachable_ids": record["unreachable_ids"],
                "naive_duplicate_names": naive,
            }
        )
    return {
        "schema_version": 1,
        "checked": len(details),
        "false_positives": sum(1 for detail in details if detail["false_positive"]),
        "naive_flagged": sum(1 for detail in details if detail["naive_duplicate_names"]),
        "unexpected_unreachable": sum(1 for detail in details if detail["actual_unreachable_ids"]),
        "combinations": details,
        "method": (
            "Designated safe registry/context/order combinations where same-name implementations "
            "have mutually exclusive capability predicates; the context-conditioned detector must "
            "flag no collision and real SDK dispatch must leave no enabled implementation unreachable."
        ),
    }


def _solver_report(suite: SuiteSpec, contexts: list[ContextSpec]) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    optimal = 0
    correct_infeasible = 0
    for registry in suite.registries:
        edges = conflict_edges(registry, contexts)
        protected_ids = sorted(tool.id for tool in registry.tools if tool.protected)
        solver_result = solve_minimum_renames(registry, contexts)
        oracle_result = independent_min_renames(edges, protected_ids)
        alias_valid: bool | None = None
        if solver_result["feasible"]:
            valid, _reason = validate_alias_plan(
                registry,
                contexts,
                solver_result["aliases"],  # type: ignore[arg-type]
            )
            alias_valid = valid
        feasible_match = bool(solver_result["feasible"]) == bool(oracle_result["feasible"])
        if solver_result["feasible"] and oracle_result["feasible"]:
            count_match = solver_result["min_renames"] == oracle_result["min_renames"]
        elif not solver_result["feasible"] and not oracle_result["feasible"]:
            count_match = True
        else:
            count_match = False
        matched = bool(feasible_match and count_match and (not solver_result["feasible"] or alias_valid))
        if solver_result["feasible"] and oracle_result["feasible"] and matched:
            optimal += 1
        if not solver_result["feasible"] and not oracle_result["feasible"] and matched:
            correct_infeasible += 1
        entries.append(
            {
                "registry_id": registry.id,
                "tools_count": len(registry.tools),
                "conflict_edges": [list(edge) for edge in edges],
                "protected_ids": protected_ids,
                "solver": solver_result,
                "oracle": oracle_result,
                "match": matched,
                "alias_plan_valid": alias_valid,
            }
        )
    return {
        "schema_version": 1,
        "optimal": optimal,
        "correct_infeasible": correct_infeasible,
        "feasible_count": sum(1 for entry in entries if entry["solver"]["feasible"]),
        "infeasible_count": sum(1 for entry in entries if not entry["solver"]["feasible"]),
        "subset_budget": DEFAULT_SUBSET_BUDGET,
        "max_tools": max(entry["tools_count"] for entry in entries),
        "max_subsets_enumerated": max(int(entry["solver"]["subsets_enumerated"]) for entry in entries),
        "total_subsets_enumerated": sum(int(entry["solver"]["subsets_enumerated"]) for entry in entries),
        "renames_by_registry": {entry["registry_id"]: entry["solver"]["min_renames"] for entry in entries},
        "oracle_min_by_registry": {entry["registry_id"]: entry["oracle"]["min_renames"] for entry in entries},
        "registries": entries,
    }


async def _run_repair(
    suite: SuiteSpec,
    contexts: list[ContextSpec],
    solver_report: dict[str, Any],
) -> dict[str, Any]:
    registry_by_id = {registry.id: registry for registry in suite.registries}
    targets = [entry for entry in solver_report["registries"] if entry["solver"]["feasible"]]
    records: list[dict[str, Any]] = []
    protected_changes_detail: list[dict[str, str]] = []
    order_dependent_detail: list[dict[str, str]] = []
    min_rename_checks: list[dict[str, Any]] = []
    renames_by_registry: dict[str, int] = {}

    for entry in targets:
        registry = registry_by_id[entry["registry_id"]]
        aliases: dict[str, str] = dict(entry["solver"]["aliases"])
        renames_by_registry[registry.id] = len(aliases)
        for tool in registry.tools:
            if tool.protected and effective_public_name(tool, aliases) != effective_public_name(tool):
                protected_changes_detail.append({"registry_id": registry.id, "implementation_id": tool.id})
        oracle_min = entry["oracle"]["min_renames"]
        solver_min = entry["solver"]["min_renames"]
        if isinstance(oracle_min, int):
            solver_excess = max(0, int(solver_min) - oracle_min) if isinstance(solver_min, int) else 0
            repair_excess = max(0, len(aliases) - oracle_min)
            min_rename_checks.append(
                {
                    "registry_id": registry.id,
                    "oracle_min": oracle_min,
                    "solver_min": solver_min,
                    "repaired_renames": len(aliases),
                    "solver_excess": solver_excess,
                    "repair_excess": repair_excess,
                }
            )
        for context in contexts:
            for order in suite.orders:
                probe = await probe_combo(registry, context, order, aliases=aliases)
                name_by_id, unreachable = _unreachable_ids(registry, context, probe["dispatch"], aliases)
                records.append(
                    {
                        "registry_id": registry.id,
                        "context_id": context.id,
                        "order": order,
                        "flags": dict(context.flags),
                        "enabled_ids": sorted(name_by_id),
                        "public_names": name_by_id,
                        "declared_names": probe["declared_names"],
                        "dispatch": probe["dispatch"],
                        "unreachable_ids": unreachable,
                    }
                )

    record_by_key = {(record["registry_id"], record["context_id"], record["order"]): record for record in records}
    for entry in targets:
        registry_id = entry["registry_id"]
        for context in contexts:
            forward = record_by_key.get((registry_id, context.id, "forward"))
            reverse = record_by_key.get((registry_id, context.id, "reverse"))
            if forward is None or reverse is None:
                continue
            if forward["dispatch"] != reverse["dispatch"]:
                order_dependent_detail.append({"registry_id": registry_id, "context_id": context.id})

    return {
        "schema_version": 1,
        "feasible_registries": [entry["registry_id"] for entry in targets],
        "combinations": len(records),
        "expected_combinations": len(targets) * len(contexts) * len(suite.orders),
        "unreachable": sum(len(record["unreachable_ids"]) for record in records),
        "unreachable_combinations": sum(1 for record in records if record["unreachable_ids"]),
        "protected_changes": len(protected_changes_detail),
        "protected_changes_detail": protected_changes_detail,
        "order_dependent": len(order_dependent_detail),
        "order_dependent_detail": order_dependent_detail,
        "renames_by_registry": dict(sorted(renames_by_registry.items())),
        "renames_total": sum(renames_by_registry.values()),
        "min_rename_checks": min_rename_checks,
        "combinations_detail": records,
        "method": (
            "Every solver-feasible alias plan is rebuilt with real FunctionTool and Agent.as_tool "
            "registrations and replayed across all 16 contexts and both orders through Runner."
        ),
    }


def _render_findings(reports: Mapping[str, Any], gate: Mapping[str, Any]) -> str:
    matrix = reports["matrix"]
    baseline = reports["baseline"]
    safe = reports["safe_controls"]
    solver = reports["solver"]
    repair = reports["repair"]

    criteria_lines = []
    for criterion in gate["criteria"]:
        observed = criterion["observed"]
        observed_text = ", ".join(f"`{key}` = {value}" for key, value in sorted(observed.items()))
        criteria_lines.append(
            f"| {criterion['id']} | {criterion['threshold']} | {observed_text} | "
            f"{'PASS' if criterion['passed'] else 'FAIL'} |"
        )
    kill_lines = []
    for kill in gate["kill_criteria"]:
        kill_lines.append(
            f"| {kill['id']} | {kill['description']} | {'TRIGGERED' if kill['triggered'] else 'not triggered'} |"
        )
    registry_rows = []
    for entry in solver["registries"]:
        registry_rows.append(
            "| {rid} | {tools} | {edges} | {feasible} | {min_renames} | {oracle} |".format(
                rid=entry["registry_id"],
                tools=entry["tools_count"],
                edges=len(entry["conflict_edges"]),
                feasible="yes" if entry["solver"]["feasible"] else "no",
                min_renames=(
                    entry["solver"]["min_renames"] if entry["solver"]["min_renames"] is not None else "infeasible"
                ),
                oracle=(entry["oracle"]["min_renames"] if entry["oracle"]["min_renames"] is not None else "infeasible"),
            )
        )
    family_counts = baseline["family_unreachable_pairs"]
    lines = [
        "# aliasbudget v0.1.0 findings",
        "",
        "Generated deterministically by `python -m aliasbudget gate --suite fixtures/registries.json` "
        "from real OpenAI Agents SDK dispatch probes; no numbers are hand-edited.",
        "",
        "## Snapshot",
        "",
        "- Pinned SDK: `openai-agents==0.19.2`, real `Agent`, `FunctionTool`, `Agent.as_tool()`, "
        "and `Runner`, deterministic local model stub, tracing disabled, CPU-only and offline.",
        f"- Matrix: 8 registries x 16 capability contexts x 2 registration orders = "
        f"**{matrix['executed']}** real Runner combinations.",
        f"- Baseline: **{baseline['unreachable_pairs']}** unique unreachable implementation/context "
        f"pairs across **{baseline['collision_families']}** verified collision families "
        f"({family_counts.get('explicit_duplicate', 0)} explicit-duplicate, "
        f"{family_counts.get('agent_derived', 0)} SDK-generated agent-name; "
        f"{baseline['unreachable_order_combo_pairs']} order-combo pair observations).",
        f"- Safe controls: **{safe['checked']}** designated mutually-exclusive combinations checked, "
        f"**{safe['false_positives']}** detector false positives, "
        f"**{safe['unexpected_unreachable']}** unexpected unreachable observations; "
        f"**{safe['naive_flagged']}** of {safe['checked']} would be flagged by a registry-wide "
        "duplicate-name checker.",
        f"- Solver: **{solver['optimal']}** feasible registries matched the independent minimum-"
        f"rename oracle, **{solver['correct_infeasible']}** protected-name registries correctly "
        f"classified infeasible; subset budget `{solver['subset_budget']}` (max tools "
        f"{solver['max_tools']}, max subsets enumerated {solver['max_subsets_enumerated']}).",
        f"- Repair replay: **{repair['combinations']}** real SDK combinations replayed, "
        f"**{repair['unreachable']}** unreachable enabled implementations, "
        f"**{repair['protected_changes']}** protected-name changes, "
        f"**{repair['order_dependent']}** order-dependent repaired contexts; "
        f"{repair['renames_total']} total public-name renames.",
        f"- Gate result: **{'PASS' if gate['gate_passed'] else 'FAIL'}** "
        f"(all_success_passed={gate['all_success_passed']}, "
        f"kill_triggered={gate['kill_triggered']}).",
        "",
        "## Gate criteria",
        "",
        "| ID | Threshold | Observed | Result |",
        "|---|---|---|---|",
        *criteria_lines,
        "",
        "## Kill criteria",
        "",
        "| ID | Kill criterion | Status |",
        "|---|---|---|",
        *kill_lines,
        "",
        "## Per-registry solver snapshot",
        "",
        "| Registry | Tools | Conflict edges | Feasible | Solver min renames | Oracle min renames |",
        "|---|---:|---:|---|---:|---:|",
        *registry_rows,
        "",
        "## What was and was not run",
        "",
        "Ran locally, offline, CPU-only: exhaustive 8x16x2 real SDK dispatch matrix; context-"
        "conditioned collision detection; 16 designated safe controls; exhaustive subset solver "
        "(<=4,096 subsets) and independent branch-and-bound oracle; rebuilt and replayed feasible "
        "repaired registries over 6x16x2=192 real SDK combinations.",
        "",
        "Not run: hosted OpenAI API calls, remote model inference, real user-account data, more than "
        "12 implementations per registry, more than four Boolean flags, more than two registration "
        "orders, or evaluation on production registries. The deterministic local Model stub only "
        "emits function calls for the tool declarations passed to it and returns unique markers, "
        "so this is a dispatch-semantics study, not a model-quality evaluation.",
        "",
        "## Prior art and honesty notes",
        "",
        "- OpenAI Agents Python issue #4116 reports duplicate function-tool names and last-wins "
        "dispatch; issue #4118 demonstrates distinct agent names collapsing to one derived tool "
        "name. This project reproduces those two collision families against pinned "
        "`openai-agents==0.19.2`; those upstream reports are cited as prior art and were not "
        "independently re-verified against maintainers here.",
        "- LangGraph issue #7988 and Deep Agents issue #4665 are related duplicate-tool-name reports "
        "in other frameworks; aliasbudget does not test those frameworks.",
        "- The contribution is bounded: context-conditioned reachability probing through real SDK "
        "dispatch plus minimum-change public-name repair with protected names and safe controls. "
        "No claim is made that no existing tool provides a similar checker; the proposal's bounded "
        "search log found the cited issue reports and no identical combined checker.",
        "- Repairs use deterministic fresh aliases (`<public_name>__<implementation_id>`) and "
        "minimize the count of changed public names; they do not optimize readability, preserve "
        "prompt wording, or rewrite persisted workflows. Protected-name registries with a "
        "protected/protected co-enabled conflict are reported infeasible, not forced.",
        "",
    ]
    return "\n".join(lines)


def _write_reports(out_dir: Path, reports: Mapping[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("matrix", "baseline", "safe_controls", "solver", "repair"):
        _write_json(out_dir / f"{name}.json", reports[name])


def run_gate_pipeline(
    suite_path: str | Path = DEFAULT_SUITE,
    out_dir: str | Path = DEFAULT_REPORTS_DIR,
) -> dict[str, Any]:
    """Run baseline probes, safe controls, solver, repair replay, and gate evaluation."""
    set_tracing_disabled(True)
    suite = load_suite(suite_path)
    contexts = enumerate_contexts(suite.flags)
    if len(contexts) != 16:
        raise ProbeError(f"expected 16 contexts from four flags, got {len(contexts)}")

    async def _run_all() -> tuple[list[dict[str, Any]], dict[str, Any]]:
        records = await _run_matrix(suite, contexts)
        baseline = _baseline_report(suite, records)
        safe = _safe_controls_report(suite, contexts, records)
        matrix = {
            "schema_version": 1,
            "executed": len(records),
            "registries": len(suite.registries),
            "registry_ids": [registry.id for registry in suite.registries],
            "contexts": len(contexts),
            "context_ids": [context.id for context in contexts],
            "orders": list(suite.orders),
            "combinations": records,
        }
        solver = _solver_report(suite, contexts)
        repair = await _run_repair(suite, contexts, solver)
        reports = {
            "matrix": matrix,
            "baseline": baseline,
            "safe_controls": safe,
            "solver": solver,
            "repair": repair,
        }
        return records, reports

    _records, reports = asyncio.run(_run_all())
    out_path = Path(out_dir)
    _write_reports(out_path, reports)
    gate = write_gate(out_path)
    findings = _render_findings(reports, gate)
    (out_path / "findings.md").write_text(findings, encoding="utf-8")
    return {"reports": reports, "gate": gate, "out_dir": str(out_path)}
