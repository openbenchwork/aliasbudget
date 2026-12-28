"""aliasbudget: context-conditioned agent tool collision audit and minimum alias repair."""

from .gatecheck import evaluate_gate, load_reports, write_gate
from .modeling import (
    ContextSpec,
    RegistrySpec,
    SuiteSpec,
    ToolSpec,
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
from .pipeline import run_gate_pipeline
from .probe import ProbeContext, ProbeError, probe_combo
from .solver import (
    DEFAULT_SUBSET_BUDGET,
    SolverBudgetExceeded,
    make_alias_plan,
    solve_minimum_renames,
)

__version__ = "0.1.0"

__all__ = [
    "ContextSpec",
    "DEFAULT_SUBSET_BUDGET",
    "ProbeContext",
    "ProbeError",
    "RegistrySpec",
    "SolverBudgetExceeded",
    "SuiteSpec",
    "ToolSpec",
    "conflict_edges",
    "context_collisions",
    "effective_public_name",
    "enabled_tools",
    "enumerate_contexts",
    "evaluate_gate",
    "independent_min_renames",
    "load_reports",
    "load_suite",
    "make_alias_plan",
    "naive_duplicate_names",
    "probe_combo",
    "run_gate_pipeline",
    "solve_minimum_renames",
    "validate_alias_plan",
    "write_gate",
    "__version__",
]
