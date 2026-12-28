"""Packaging, pin, and real-SDK identity checks (no live dispatch required)."""

from __future__ import annotations

import importlib.metadata
import inspect
import tomllib
from pathlib import Path

import agents
from agents import Agent, FunctionTool, Runner
from agents.models.interface import Model

import aliasbudget
from aliasbudget.probe import MarkerModel, ProbeModel

ROOT = Path(__file__).resolve().parents[1]


def test_exact_openai_agents_pin_is_installed_and_real():
    assert importlib.metadata.version("openai-agents") == "0.19.2"
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == ["openai-agents==0.19.2"]
    assert (ROOT / "uv.lock").is_file()
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.12"

    assert inspect.isclass(Agent)
    assert inspect.isclass(FunctionTool)
    assert inspect.isclass(Runner)
    assert Agent.__module__.startswith("agents")
    assert FunctionTool.__module__.startswith("agents")
    assert callable(Agent.as_tool)
    assert "site-packages" in Path(inspect.getsourcefile(agents)).as_posix()
    # Real classes, not unittest.mock substitutes.
    assert type(Agent).__module__ != "unittest.mock"
    assert type(FunctionTool).__module__ != "unittest.mock"


def test_local_stub_models_implement_real_model_interface():
    assert issubclass(ProbeModel, Model)
    assert issubclass(MarkerModel, Model)
    probe = ProbeModel()
    assert probe.call_count == 0
    assert probe.declared_names == []
    marker = MarkerModel("ALIASBUDGET::demo")
    assert marker.marker == "ALIASBUDGET::demo"


def test_public_api_surface():
    assert aliasbudget.__version__ == "0.1.0"
    for name in [
        "load_suite",
        "enumerate_contexts",
        "conflict_edges",
        "context_collisions",
        "probe_combo",
        "solve_minimum_renames",
        "independent_min_renames",
        "evaluate_gate",
        "run_gate_pipeline",
    ]:
        assert callable(getattr(aliasbudget, name))
