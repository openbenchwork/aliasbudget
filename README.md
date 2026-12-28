# aliasbudget

Context-conditioned agent tool collision audit and minimum public-name alias repair.

`aliasbudget` finds implementations that become unreachable in specific capability
combinations — including explicit duplicate public names and distinct agent names
that the OpenAI Agents SDK normalizes to the same derived tool name — and computes
the fewest public-name renames needed to restore every enabled implementation while
preserving protected names.

It is a bounded, offline, CPU-only reference implementation built on the real
`openai-agents==0.19.2` SDK (`Agent`, `FunctionTool`, `Agent.as_tool()`, `Runner`)
with a deterministic local model stub and tracing disabled. It makes no network
calls, uses no model weights, needs no API keys, and starts no services/listeners.

## Gate result (v0.1.0)

The gate in [`GATE.md`](GATE.md) was pre-registered verbatim from
`proposals/batch-15-selected.md` before implementation and was **not weakened**.

**Gate PASSED:** `gate_passed = true`, `all_success_passed = true`,
`kill_triggered = false`. Checked-in result: [`reports/gate.json`](reports/gate.json).

| ID | Criterion (threshold) | Observed | Result |
|---|---|---|---|
| C1 | `matrix.executed == 256` | `matrix.executed = 256` (8 registries x 16 contexts x 2 orders) | PASS |
| C2 | `baseline.unreachable_pairs >= 12`, `baseline.collision_families >= 2` | 72 unreachable implementation/context pairs; 2 families (56 explicit-duplicate, 16 SDK-derived agent-name) | PASS |
| C3 | `safe_controls.checked == 16`, `safe_controls.false_positives == 0` | 16 checked, 0 false positives, 0 unexpected unreachable; a naive registry-wide checker would have flagged 16/16 | PASS |
| C4 | `solver.optimal == 6`, `solver.correct_infeasible == 2` | 6 feasible registries matched the independent oracle, 2 protected-name registries correctly classified infeasible | PASS |
| C5 | `repair.combinations == 192`, `repair.unreachable == 0`, `repair.protected_changes == 0` | 192 replayed combinations, 0 unreachable, 0 protected-name changes, 0 order-dependent repaired contexts | PASS |

Kill criteria K1–K4 (SDK dispatch fails to reproduce both families offline;
mutually exclusive capabilities flagged unsafe; repair exceeds independent minimum;
renamed registry remains order-dependent or changes a protected name) were all
**not triggered**. Details are in [`reports/findings.md`](reports/findings.md) and
[`reports/gate.json`](reports/gate.json).

### Snapshot of generated evidence

| Report | Observed |
|---|---|
| `reports/matrix.json` | `executed = 256`; 8 registries, 16 contexts, orders `forward`/`reverse` |
| `reports/baseline.json` | `unreachable_pairs = 72`; `collision_families = 2`; `unreachable_order_combo_pairs = 74`; `mutually_exclusive` unreachable pairs = 0 |
| `reports/safe_controls.json` | `checked = 16`; `false_positives = 0`; `naive_flagged = 16`; `unexpected_unreachable = 0` |
| `reports/solver.json` | `optimal = 6`; `correct_infeasible = 2`; min rename counts `1,2,1,2,3,3`; 12 total renames; subset budget `4096`; max tools `12`; max subsets enumerated `91` on this suite (full 4,096-subset exhaustion covered by tests) |
| `reports/repair.json` | `combinations = 192`; `unreachable = 0`; `protected_changes = 0`; `order_dependent = 0`; `renames_total = 12` |
| `reports/gate.json` | `all_success_passed = true`; `kill_triggered = false`; `gate_passed = true` |

## Quick start

Requires Python 3.12 (`.python-version`) and [uv](https://docs.astral.sh/uv/).
Everything runs offline after dependencies are installed.

```bash
uv sync                      # install pinned dependencies from uv.lock
uv run python -m aliasbudget gate --suite fixtures/registries.json
uv run python experiments/check_gate.py
uv run pytest                # 30 real tests, 0 skipped
uv run ruff check .
uv build
```

Regenerate all checked-in reports deterministically and verify freshness:

```bash
uv run python experiments/regenerate_reports.py
git diff --exit-code reports/
```

The pre-registered gate command is:

```bash
python -m aliasbudget gate --suite fixtures/registries.json
```

It runs the real SDK dispatch matrix, safe controls, exhaustive solver, repair
replay, writes the evidence reports, evaluates `reports/gate.json`, and exits
non-zero if the gate fails.

## CLI

```
python -m aliasbudget gate --suite fixtures/registries.json --reports-dir reports
python -m aliasbudget check-gate --reports-dir reports
python experiments/check_gate.py --reports-dir reports --out reports/gate.json
python experiments/regenerate_reports.py
```

- `gate` runs the full bounded experiment and writes `reports/matrix.json`,
  `baseline.json`, `safe_controls.json`, `solver.json`, `repair.json`,
  `gate.json`, and `findings.md`.
- `check-gate` / `experiments/check_gate.py` only re-evaluate the pre-registered
  gate from checked-in evidence JSON; they never rerun or edit evidence.
- Artifacts/scratch data belong under ignored `.runtime/`.

## Python API

```python
from aliasbudget import (
    load_suite,
    enumerate_contexts,
    context_collisions,
    conflict_edges,
    probe_combo,
    solve_minimum_renames,
    independent_min_renames,
    run_gate_pipeline,
    evaluate_gate,
    load_reports,
)

suite = load_suite("fixtures/registries.json")
contexts = enumerate_contexts(suite.flags)          # 16 contexts for 4 flags
registry = suite.registries[0]
edges = conflict_edges(registry, contexts)          # co-enabled same-name pairs
collisions = context_collisions(registry, contexts[0])
plan = solve_minimum_renames(registry, contexts)    # exact min public-name renames
oracle = independent_min_renames(edges, plan["protected_ids"])
result = run_gate_pipeline("fixtures/registries.json", "reports")
gate = result["gate"]
```

Key modules:

- `aliasbudget.modeling`: suite loading/validation, 4-flag context enumeration,
  capability predicates, SDK-derived effective public names, conflict graph, and
  context-conditioned collision detection.
- `aliasbudget.probe`: real `Agent`/`FunctionTool`/`Agent.as_tool()`/`Runner`
  dispatch probes with `ProbeModel` and `MarkerModel` local model stubs; tracing
  is disabled for every run.
- `aliasbudget.solver`: exhaustive subset enumeration up to 4,096 subsets
  (12 implementations), fresh deterministic aliases, and protected-name checks.
- `aliasbudget.oracle`: independent branch-and-bound minimum vertex cover with
  forced moves for protected names.
- `aliasbudget.pipeline`: baseline matrix, safe controls, solver, repaired replay
  and report/finding generation.
- `aliasbudget.gatecheck`: evaluates frozen thresholds and kill criteria from
  reports only.

## Input format

`fixtures/registries.json` declares:

- `flags`: four Boolean capability flags (`billing`, `support`, `admin`, `beta`).
- `registries`: each has an `id`, `title`, and at most 12 implementations. Each
  implementation has a stable `id`, `kind` (`function` or `agent`), `name`
  (public name for functions; agent name for SDK-derived agent tools),
  `enable_when` (`all` positive and `not` negative capability literals),
  `protected` (name may not change), and a descriptive `family` tag.
- `safe_controls`: 16 designated `(registry_id, context_id, order)` combinations
  where same-name implementations are mutually exclusive.

Agent implementations are registered with `tool_name=None`, so the real SDK
derives the public name with `transform_string_function_style` (for example,
`"Refund Helper"` and `"refund-helper"` both become `refund_helper`). Repair
aliases are passed through `as_tool(tool_name=alias)` for agents and
`FunctionTool(name=alias)` for functions.

## What was and was not run

Ran: the full 8x16x2 = 256-combination matrix through the real SDK Runner;
context-conditioned detection; 16 designated safe controls; exhaustive minimum
rename solver (bounded at 4,096 subsets; the checked-in suite enumerates at most
91 subsets because the first minimum cover is found early, while tests exercise
full 4,096 enumeration for a 12-tool infeasible registry); independent oracle
comparison; and replay of all 6 feasible repaired registries over 6x16x2 = 192
real SDK combinations.

Not run: hosted OpenAI API calls, remote/hosted models, real user registries,
model-weight inference, more than 12 implementations per registry, more than
four Boolean flags, more than two registration orders, or alternative agent
frameworks. The deterministic local model stub emits one function call per
distinct declared public tool name and returns unique markers from tool
implementations, so this evaluates SDK dispatch semantics rather than LLM
tool-selection quality.

## Prior art and limitations

- Prior art cited by the proposal: OpenAI Agents Python issues
  [#4116](https://github.com/openai/openai-agents-python/issues/4116)
  (duplicate function-tool names and last-wins dispatch) and
  [#4118](https://github.com/openai/openai-agents-python/issues/4118)
  (distinct agent names collapsing into one derived tool name); LangGraph issue
  [#7988](https://github.com/langchain-ai/langgraph/issues/7988); Deep Agents
  issue [#4665](https://github.com/langchain-ai/deepagents/issues/4665); and the
  pinned [SDK source v0.19.2](https://raw.githubusercontent.com/openai/openai-agents-python/v0.19.2/src/agents/agent.py).
  This project reproduces the two OpenAI-style collision families offline against
  the pinned SDK; maintainers have not confirmed these reproductions, and no
  upstream issue/PR was filed.
- A simple duplicate-name checker is not sufficient: in this suite it would flag
  all 16 designated safe controls (16/16) even though the same-name tools are
  mutually exclusive. Context-conditioned reachability is the point.
- Scope is deliberately bounded: four Boolean flags, 16 contexts, two orders,
  at most 12 implementations, protected names as an all-or-nothing constraint,
  and exact minimum cardinality rather than semantic name preference. Fresh
  aliases are deterministic (`<public_name>__<implementation_id>`) and do not
  preserve prompt wording or rewrite persisted workflows.
- The solver's 4,096-subset bound follows from 12 implementations; if a
  protected/protected same-name conflict is co-enabled, the registry is correctly
  infeasible rather than silently forced. No claim of exhaustive novelty is made
  beyond the bounded search log in the proposal; an earlier combined checker may
  exist outside that search.

## Development and tests

- Package: `src/aliasbudget`, build backend `hatchling`, lockfile `uv.lock`,
  Apache-2.0 [`LICENSE`](LICENSE).
- 30 tests: offline unit/modeling/solver/gate-failure tests and `live`-marked
  real-SDK dispatch/pipeline tests (still offline via local model stubs, no
  secrets or paid APIs). CI runs offline and live jobs on `ubuntu-latest`,
  builds the package, and verifies gate freshness and deterministic report
  regeneration.
- Methodology details: [`docs/methodology.md`](docs/methodology.md). Evidence
  narrative: [`reports/findings.md`](reports/findings.md).

## License

Apache-2.0.
