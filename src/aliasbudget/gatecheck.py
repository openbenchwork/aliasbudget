"""Evaluate the pre-registered aliasbudget gate from checked-in evidence reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPORT_FILES = (
    "matrix.json",
    "baseline.json",
    "safe_controls.json",
    "solver.json",
    "repair.json",
)


def _read_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def load_reports(reports_dir: str | Path) -> dict[str, dict[str, Any]]:
    root = Path(reports_dir)
    reports: dict[str, dict[str, Any]] = {}
    for filename in REPORT_FILES:
        path = root / filename
        if not path.is_file():
            raise FileNotFoundError(f"missing checked-in evidence report: {path}")
        reports[filename.removesuffix(".json")] = _read_json(path)
    return reports


def evaluate_gate(reports: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Compute every criterion and kill criterion from evidence report values."""
    matrix = reports["matrix"]
    baseline = reports["baseline"]
    safe_controls = reports["safe_controls"]
    solver = reports["solver"]
    repair = reports["repair"]

    matrix_executed = matrix.get("executed")
    unreachable_pairs = baseline.get("unreachable_pairs")
    collision_families = baseline.get("collision_families")
    safe_checked = safe_controls.get("checked")
    safe_false_positives = safe_controls.get("false_positives")
    solver_optimal = solver.get("optimal")
    solver_infeasible = solver.get("correct_infeasible")
    repair_combinations = repair.get("combinations")
    repair_unreachable = repair.get("unreachable")
    repair_protected_changes = repair.get("protected_changes")

    criteria = [
        {
            "id": "C1",
            "description": (
                "Execute eight registries across 16 contexts and two registration orders, "
                "for exactly 256 registry-context-order combinations."
            ),
            "threshold": "matrix.executed == 256",
            "observed": {"matrix.executed": matrix_executed},
            "passed": matrix_executed == 256,
        },
        {
            "id": "C2",
            "description": (
                "Reproduce at least 12 genuinely unreachable implementation/context pairs "
                "across explicit duplicate names and SDK-generated agent names."
            ),
            "threshold": "baseline.unreachable_pairs >= 12 and baseline.collision_families >= 2",
            "observed": {
                "baseline.unreachable_pairs": unreachable_pairs,
                "baseline.collision_families": collision_families,
            },
            "passed": (
                isinstance(unreachable_pairs, int)
                and unreachable_pairs >= 12
                and isinstance(collision_families, int)
                and collision_families >= 2
            ),
        },
        {
            "id": "C3",
            "description": (
                "Report zero collisions for 16 designated safe combinations where same-name "
                "tools are mutually exclusive."
            ),
            "threshold": "safe_controls.checked == 16 and safe_controls.false_positives == 0",
            "observed": {
                "safe_controls.checked": safe_checked,
                "safe_controls.false_positives": safe_false_positives,
            },
            "passed": safe_checked == 16 and safe_false_positives == 0,
        },
        {
            "id": "C4",
            "description": (
                "Match independently enumerated minimum rename counts for six feasible "
                "registries and correctly classify two protected-name registries as infeasible."
            ),
            "threshold": "solver.optimal == 6 and solver.correct_infeasible == 2",
            "observed": {
                "solver.optimal": solver_optimal,
                "solver.correct_infeasible": solver_infeasible,
            },
            "passed": solver_optimal == 6 and solver_infeasible == 2,
        },
        {
            "id": "C5",
            "description": (
                "Replay every feasible repaired registry across all contexts and both "
                "registration orders with zero unreachable enabled implementations and zero "
                "protected-name changes."
            ),
            "threshold": ("repair.combinations == 192 and repair.unreachable == 0 and repair.protected_changes == 0"),
            "observed": {
                "repair.combinations": repair_combinations,
                "repair.unreachable": repair_unreachable,
                "repair.protected_changes": repair_protected_changes,
            },
            "passed": (repair_combinations == 192 and repair_unreachable == 0 and repair_protected_changes == 0),
        },
    ]

    family_counts = baseline.get("family_unreachable_pairs", {})
    if not isinstance(family_counts, dict):
        family_counts = {}
    explicit_count = family_counts.get("explicit_duplicate", 0)
    agent_count = family_counts.get("agent_derived", 0)

    excess_records = repair.get("min_rename_checks", [])
    if not isinstance(excess_records, list):
        excess_records = []
    excess_values = [
        max(
            int(record.get("solver_excess", 0) or 0),
            int(record.get("repair_excess", 0) or 0),
        )
        for record in excess_records
        if isinstance(record, dict)
    ]
    max_excess = max(excess_values) if excess_values else 0
    excess_violations = [
        record
        for record in excess_records
        if isinstance(record, dict)
        and (int(record.get("solver_excess", 0) or 0) > 0 or int(record.get("repair_excess", 0) or 0) > 0)
    ]
    kill_criteria = [
        {
            "id": "K1",
            "description": "Actual SDK dispatch cannot reproduce both collision families offline.",
            "observed": {
                "explicit_duplicate_unreachable_pairs": explicit_count,
                "agent_derived_unreachable_pairs": agent_count,
                "verified_families": baseline.get("verified_families", []),
            },
            "triggered": not (
                isinstance(explicit_count, int)
                and explicit_count > 0
                and isinstance(agent_count, int)
                and agent_count > 0
            ),
        },
        {
            "id": "K2",
            "description": "The tool flags mutually exclusive capabilities as unsafe.",
            "observed": {
                "safe_controls.checked": safe_checked,
                "safe_controls.false_positives": safe_false_positives,
                "safe_controls.unexpected_unreachable": safe_controls.get("unexpected_unreachable"),
            },
            "triggered": not (isinstance(safe_false_positives, int) and safe_false_positives == 0),
        },
        {
            "id": "K3",
            "description": ("Any feasible repair exceeds the independently established minimum rename count."),
            "observed": {
                "max_excess_over_independent_min": max_excess,
                "violations": excess_violations,
            },
            "triggered": max_excess > 0,
        },
        {
            "id": "K4",
            "description": ("A renamed registry remains order-dependent or changes a protected name."),
            "observed": {
                "repair.order_dependent": repair.get("order_dependent"),
                "repair.protected_changes": repair_protected_changes,
            },
            "triggered": not (repair.get("order_dependent") == 0 and repair_protected_changes == 0),
        },
    ]

    all_success_passed = all(bool(item["passed"]) for item in criteria)
    kill_triggered = any(bool(item["triggered"]) for item in kill_criteria)
    return {
        "schema_version": 1,
        "criteria": criteria,
        "kill_criteria": kill_criteria,
        "all_success_passed": all_success_passed,
        "kill_triggered": kill_triggered,
        "gate_passed": all_success_passed and not kill_triggered,
    }


def write_gate(reports_dir: str | Path, output_path: str | Path | None = None) -> dict[str, Any]:
    root = Path(reports_dir)
    gate = evaluate_gate(load_reports(root))
    target = Path(output_path) if output_path is not None else root / "gate.json"
    target.write_text(json.dumps(gate, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return gate
