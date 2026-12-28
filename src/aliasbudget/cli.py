"""Command-line interface for aliasbudget."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .pipeline import DEFAULT_REPORTS_DIR, DEFAULT_SUITE, run_gate_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aliasbudget")
    sub = parser.add_subparsers(dest="command", required=True)
    gate = sub.add_parser(
        "gate",
        help="Run real SDK probes, solver, repair replay, and write checked-in evidence reports",
    )
    gate.add_argument("--suite", default=DEFAULT_SUITE, help="Path to registry suite JSON")
    gate.add_argument(
        "--reports-dir",
        default=DEFAULT_REPORTS_DIR,
        help="Directory for generated reports (default: reports)",
    )
    check = sub.add_parser(
        "check-gate",
        help="Recompute reports/gate.json from existing checked-in evidence reports only",
    )
    check.add_argument("--reports-dir", default=DEFAULT_REPORTS_DIR)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "gate":
        result = run_gate_pipeline(args.suite, args.reports_dir)
        gate = result["gate"]
        matrix = result["reports"]["matrix"]
        baseline = result["reports"]["baseline"]
        solver = result["reports"]["solver"]
        repair = result["reports"]["repair"]
        print(
            json.dumps(
                {
                    "gate_passed": gate["gate_passed"],
                    "all_success_passed": gate["all_success_passed"],
                    "kill_triggered": gate["kill_triggered"],
                    "matrix_executed": matrix["executed"],
                    "unreachable_pairs": baseline["unreachable_pairs"],
                    "collision_families": baseline["collision_families"],
                    "solver_optimal": solver["optimal"],
                    "solver_correct_infeasible": solver["correct_infeasible"],
                    "repair_combinations": repair["combinations"],
                    "reports_dir": str(Path(args.reports_dir)),
                },
                sort_keys=True,
            )
        )
        return 0 if gate["gate_passed"] else 1
    if args.command == "check-gate":
        from .gatecheck import write_gate

        gate = write_gate(args.reports_dir)
        print(
            json.dumps(
                {
                    "gate_passed": gate["gate_passed"],
                    "all_success_passed": gate["all_success_passed"],
                    "kill_triggered": gate["kill_triggered"],
                    "reports_dir": str(Path(args.reports_dir)),
                },
                sort_keys=True,
            )
        )
        return 0 if gate["gate_passed"] else 1
    parser.error(f"unknown command {args.command!r}")
    return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
