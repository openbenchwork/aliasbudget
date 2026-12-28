"""End-to-end gate pipeline, checked-in evidence freshness, and kill-criterion tests."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys

import pytest
from conftest import REPORTS_DIR, ROOT, SUITE_PATH

from aliasbudget.gatecheck import evaluate_gate, load_reports
from aliasbudget.pipeline import run_gate_pipeline

EVIDENCE_FILES = [
    "matrix.json",
    "baseline.json",
    "safe_controls.json",
    "solver.json",
    "repair.json",
]


def _base_reports() -> dict:
    return load_reports(REPORTS_DIR)


@pytest.mark.live
def test_full_pipeline_meets_preregistered_gate(full_run):
    reports = full_run["reports"]
    gate = full_run["gate"]
    matrix = reports["matrix"]
    baseline = reports["baseline"]
    safe = reports["safe_controls"]
    solver = reports["solver"]
    repair = reports["repair"]

    assert matrix["executed"] == 256
    assert matrix["registries"] == 8
    assert matrix["contexts"] == 16
    assert matrix["orders"] == ["forward", "reverse"]
    assert len(matrix["combinations"]) == 256

    assert baseline["unreachable_pairs"] == 72
    assert baseline["unreachable_pairs"] >= 12
    assert baseline["collision_families"] == 2
    assert baseline["verified_families"] == ["explicit_duplicate", "agent_derived"]
    assert baseline["family_unreachable_pairs"]["explicit_duplicate"] == 56
    assert baseline["family_unreachable_pairs"]["agent_derived"] == 16
    assert baseline["family_unreachable_pairs"]["mutually_exclusive"] == 0
    assert baseline["family_unreachable_pairs"]["unique"] == 0

    assert safe["checked"] == 16
    assert safe["false_positives"] == 0
    assert safe["unexpected_unreachable"] == 0
    assert safe["naive_flagged"] == 16

    assert solver["optimal"] == 6
    assert solver["correct_infeasible"] == 2
    assert solver["feasible_count"] == 6
    assert solver["infeasible_count"] == 2
    assert solver["subset_budget"] == 4096
    assert solver["max_tools"] == 12
    assert solver["max_subsets_enumerated"] <= 4096
    assert solver["renames_by_registry"] == {
        "orders_explicit": 1,
        "support_agents": 2,
        "admin_triage": 1,
        "feature_flag_clique": 2,
        "multi_collision": 3,
        "large_registry": 3,
        "protected_explicit_infeasible": None,
        "protected_agent_infeasible": None,
    }
    assert all(entry["match"] for entry in solver["registries"])
    assert solver["registries"][-2]["oracle"]["reason"] == "protected_protected_edge"
    assert solver["registries"][-1]["oracle"]["reason"] == "protected_protected_edge"

    assert repair["combinations"] == 192
    assert repair["expected_combinations"] == 192
    assert repair["unreachable"] == 0
    assert repair["unreachable_combinations"] == 0
    assert repair["protected_changes"] == 0
    assert repair["order_dependent"] == 0
    assert repair["renames_total"] == 12
    assert all(check["solver_excess"] == 0 and check["repair_excess"] == 0 for check in repair["min_rename_checks"])

    assert gate["all_success_passed"] is True
    assert gate["kill_triggered"] is False
    assert gate["gate_passed"] is True
    assert [c["id"] for c in gate["criteria"]] == ["C1", "C2", "C3", "C4", "C5"]
    assert [k["id"] for k in gate["kill_criteria"]] == ["K1", "K2", "K3", "K4"]
    assert all(c["passed"] for c in gate["criteria"])
    assert all(not k["triggered"] for k in gate["kill_criteria"])

    # Each criterion's observed values are copied from the generated evidence reports.
    by_id = {criterion["id"]: criterion for criterion in gate["criteria"]}
    assert by_id["C1"]["observed"] == {"matrix.executed": 256}
    assert by_id["C2"]["observed"] == {
        "baseline.unreachable_pairs": 72,
        "baseline.collision_families": 2,
    }
    assert by_id["C3"]["observed"] == {
        "safe_controls.checked": 16,
        "safe_controls.false_positives": 0,
    }
    assert by_id["C4"]["observed"] == {
        "solver.optimal": 6,
        "solver.correct_infeasible": 2,
    }
    assert by_id["C5"]["observed"] == {
        "repair.combinations": 192,
        "repair.unreachable": 0,
        "repair.protected_changes": 0,
    }


@pytest.mark.live
def test_checked_in_reports_regenerate_byte_identically(full_run, tmp_path):
    fresh = tmp_path / "reports"
    run_gate_pipeline(SUITE_PATH, fresh)
    for name in [*EVIDENCE_FILES, "gate.json", "findings.md"]:
        checked_in = REPORTS_DIR / name
        regenerated = fresh / name
        assert checked_in.is_file(), f"missing checked-in report {checked_in}"
        assert regenerated.read_text(encoding="utf-8") == checked_in.read_text(encoding="utf-8"), (
            f"report {name} is not byte-identical on regeneration"
        )


@pytest.mark.live
def test_standalone_check_gate_recomputes_same_gate_json(tmp_path):
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    for name in EVIDENCE_FILES:
        shutil.copy2(REPORTS_DIR / name, reports_dir / name)
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "experiments" / "check_gate.py"),
            "--reports-dir",
            str(reports_dir),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip()
    assert (reports_dir / "gate.json").read_text(encoding="utf-8") == (REPORTS_DIR / "gate.json").read_text(
        encoding="utf-8"
    )
    gate = json.loads((reports_dir / "gate.json").read_text(encoding="utf-8"))
    assert gate["gate_passed"] is True


@pytest.mark.live
def test_cli_gate_subcommand_generates_reports_and_exit_code(tmp_path):
    reports_dir = tmp_path / "reports"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "aliasbudget",
            "gate",
            "--suite",
            str(SUITE_PATH),
            "--reports-dir",
            str(reports_dir),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout.strip())
    assert summary["gate_passed"] is True
    for name in [*EVIDENCE_FILES, "gate.json", "findings.md"]:
        assert (reports_dir / name).is_file()
    gate = json.loads((reports_dir / "gate.json").read_text(encoding="utf-8"))
    assert gate["criteria"] and gate["kill_criteria"]


def test_gate_check_detects_success_criterion_failures():
    base = _base_reports()

    reports = copy.deepcopy(base)
    reports["matrix"]["executed"] = 255
    gate = evaluate_gate(reports)
    assert gate["all_success_passed"] is False and gate["gate_passed"] is False
    assert next(c for c in gate["criteria"] if c["id"] == "C1")["passed"] is False

    reports = copy.deepcopy(base)
    reports["baseline"]["unreachable_pairs"] = 11
    gate = evaluate_gate(reports)
    assert next(c for c in gate["criteria"] if c["id"] == "C2")["passed"] is False

    reports = copy.deepcopy(base)
    reports["baseline"]["collision_families"] = 1
    gate = evaluate_gate(reports)
    assert next(c for c in gate["criteria"] if c["id"] == "C2")["passed"] is False

    reports = copy.deepcopy(base)
    reports["safe_controls"]["checked"] = 15
    gate = evaluate_gate(reports)
    assert next(c for c in gate["criteria"] if c["id"] == "C3")["passed"] is False

    reports = copy.deepcopy(base)
    reports["solver"]["optimal"] = 5
    gate = evaluate_gate(reports)
    assert next(c for c in gate["criteria"] if c["id"] == "C4")["passed"] is False

    reports = copy.deepcopy(base)
    reports["solver"]["correct_infeasible"] = 1
    gate = evaluate_gate(reports)
    assert next(c for c in gate["criteria"] if c["id"] == "C4")["passed"] is False

    for field, value in [
        ("combinations", 191),
        ("unreachable", 1),
        ("protected_changes", 1),
    ]:
        reports = copy.deepcopy(base)
        reports["repair"][field] = value
        gate = evaluate_gate(reports)
        assert next(c for c in gate["criteria"] if c["id"] == "C5")["passed"] is False


def test_gate_check_triggers_each_kill_criterion():
    base = _base_reports()

    # K1: one collision family not reproduced by actual dispatch.
    reports = copy.deepcopy(base)
    reports["baseline"]["family_unreachable_pairs"]["agent_derived"] = 0
    gate = evaluate_gate(reports)
    assert gate["kill_triggered"] is True and gate["gate_passed"] is False
    assert next(k for k in gate["kill_criteria"] if k["id"] == "K1")["triggered"] is True

    # K2: safe control flagged unsafe.
    reports = copy.deepcopy(base)
    reports["safe_controls"]["false_positives"] = 1
    gate = evaluate_gate(reports)
    assert next(k for k in gate["kill_criteria"] if k["id"] == "K2")["triggered"] is True
    assert gate["gate_passed"] is False

    # K3: repair exceeds independently established minimum rename count.
    reports = copy.deepcopy(base)
    reports["repair"]["min_rename_checks"][0]["repair_excess"] = 1
    gate = evaluate_gate(reports)
    assert next(k for k in gate["kill_criteria"] if k["id"] == "K3")["triggered"] is True
    assert gate["gate_passed"] is False

    reports = copy.deepcopy(base)
    reports["repair"]["min_rename_checks"][1]["solver_excess"] = 2
    gate = evaluate_gate(reports)
    assert next(k for k in gate["kill_criteria"] if k["id"] == "K3")["triggered"] is True

    # K4: order-dependent repaired registry or protected-name change.
    for field in ("order_dependent", "protected_changes"):
        reports = copy.deepcopy(base)
        reports["repair"][field] = 1
        gate = evaluate_gate(reports)
        assert next(k for k in gate["kill_criteria"] if k["id"] == "K4")["triggered"] is True
        assert gate["gate_passed"] is False


def test_gate_json_schema_and_checked_in_gate_consistency():
    gate = json.loads((REPORTS_DIR / "gate.json").read_text(encoding="utf-8"))
    reports = _base_reports()
    assert gate == evaluate_gate(reports)
    for criterion in gate["criteria"]:
        assert set(criterion) >= {"id", "description", "threshold", "observed", "passed"}
        assert isinstance(criterion["passed"], bool)
    for kill in gate["kill_criteria"]:
        assert set(kill) >= {"id", "description", "observed", "triggered"}
        assert isinstance(kill["triggered"], bool)
    assert {"all_success_passed", "kill_triggered", "gate_passed"} <= set(gate)
    assert gate["gate_passed"] == (gate["all_success_passed"] and not gate["kill_triggered"])


def test_checked_in_reports_have_no_wall_clock_timestamps():
    for name in [*EVIDENCE_FILES, "gate.json", "findings.md"]:
        text = (REPORTS_DIR / name).read_text(encoding="utf-8")
        assert "2026-" not in text
        assert "timestamp" not in text.lower()
