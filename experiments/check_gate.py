#!/usr/bin/env python3
"""Recompute the aliasbudget gate from checked-in evidence reports and emit gate.json."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from aliasbudget.gatecheck import evaluate_gate, load_reports  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=ROOT / "reports",
        help="Directory containing matrix/baseline/safe_controls/solver/repair JSON reports",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output path for gate.json (default: <reports-dir>/gate.json)",
    )
    args = parser.parse_args(argv)
    reports = load_reports(args.reports_dir)
    gate = evaluate_gate(reports)
    out_path = args.out if args.out is not None else args.reports_dir / "gate.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(gate, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "gate_passed": gate["gate_passed"],
                "all_success_passed": gate["all_success_passed"],
                "kill_triggered": gate["kill_triggered"],
                "out": str(out_path),
            },
            sort_keys=True,
        )
    )
    return 0 if gate["gate_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
