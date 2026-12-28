"""Shared fixtures for aliasbudget tests."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from aliasbudget.modeling import SuiteSpec, enumerate_contexts, load_suite  # noqa: E402
from aliasbudget.pipeline import run_gate_pipeline  # noqa: E402

SUITE_PATH = ROOT / "fixtures" / "registries.json"
REPORTS_DIR = ROOT / "reports"


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def suite_path() -> Path:
    return SUITE_PATH


@pytest.fixture(scope="session")
def suite() -> SuiteSpec:
    return load_suite(SUITE_PATH)


@pytest.fixture(scope="session")
def contexts(suite: SuiteSpec) -> list[Any]:
    return enumerate_contexts(suite.flags)


@pytest.fixture(scope="session")
def full_run(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    out_dir = tmp_path_factory.mktemp("aliasbudget_gate_reports")
    return run_gate_pipeline(SUITE_PATH, out_dir)
