# aliasbudget v0.1.0 findings

Generated deterministically by `python -m aliasbudget gate --suite fixtures/registries.json` from real OpenAI Agents SDK dispatch probes; no numbers are hand-edited.

## Snapshot

- Pinned SDK: `openai-agents==0.19.2`, real `Agent`, `FunctionTool`, `Agent.as_tool()`, and `Runner`, deterministic local model stub, tracing disabled, CPU-only and offline.
- Matrix: 8 registries x 16 capability contexts x 2 registration orders = **256** real Runner combinations.
- Baseline: **72** unique unreachable implementation/context pairs across **2** verified collision families (56 explicit-duplicate, 16 SDK-generated agent-name; 74 order-combo pair observations).
- Safe controls: **16** designated mutually-exclusive combinations checked, **0** detector false positives, **0** unexpected unreachable observations; **16** of 16 would be flagged by a registry-wide duplicate-name checker.
- Solver: **6** feasible registries matched the independent minimum-rename oracle, **2** protected-name registries correctly classified infeasible; subset budget `4096` (max tools 12, max subsets enumerated 91).
- Repair replay: **192** real SDK combinations replayed, **0** unreachable enabled implementations, **0** protected-name changes, **0** order-dependent repaired contexts; 12 total public-name renames.
- Gate result: **PASS** (all_success_passed=True, kill_triggered=False).

## Gate criteria

| ID | Threshold | Observed | Result |
|---|---|---|---|
| C1 | matrix.executed == 256 | `matrix.executed` = 256 | PASS |
| C2 | baseline.unreachable_pairs >= 12 and baseline.collision_families >= 2 | `baseline.collision_families` = 2, `baseline.unreachable_pairs` = 72 | PASS |
| C3 | safe_controls.checked == 16 and safe_controls.false_positives == 0 | `safe_controls.checked` = 16, `safe_controls.false_positives` = 0 | PASS |
| C4 | solver.optimal == 6 and solver.correct_infeasible == 2 | `solver.correct_infeasible` = 2, `solver.optimal` = 6 | PASS |
| C5 | repair.combinations == 192 and repair.unreachable == 0 and repair.protected_changes == 0 | `repair.combinations` = 192, `repair.protected_changes` = 0, `repair.unreachable` = 0 | PASS |

## Kill criteria

| ID | Kill criterion | Status |
|---|---|---|
| K1 | Actual SDK dispatch cannot reproduce both collision families offline. | not triggered |
| K2 | The tool flags mutually exclusive capabilities as unsafe. | not triggered |
| K3 | Any feasible repair exceeds the independently established minimum rename count. | not triggered |
| K4 | A renamed registry remains order-dependent or changes a protected name. | not triggered |

## Per-registry solver snapshot

| Registry | Tools | Conflict edges | Feasible | Solver min renames | Oracle min renames |
|---|---:|---:|---|---:|---:|
| orders_explicit | 6 | 1 | yes | 1 | 1 |
| support_agents | 6 | 2 | yes | 2 | 2 |
| admin_triage | 6 | 1 | yes | 1 | 1 |
| feature_flag_clique | 7 | 3 | yes | 2 | 2 |
| multi_collision | 7 | 3 | yes | 3 | 3 |
| large_registry | 12 | 3 | yes | 3 | 3 |
| protected_explicit_infeasible | 6 | 1 | no | infeasible | infeasible |
| protected_agent_infeasible | 6 | 2 | no | infeasible | infeasible |

## What was and was not run

Ran locally, offline, CPU-only: exhaustive 8x16x2 real SDK dispatch matrix; context-conditioned collision detection; 16 designated safe controls; exhaustive subset solver (<=4,096 subsets) and independent branch-and-bound oracle; rebuilt and replayed feasible repaired registries over 6x16x2=192 real SDK combinations.

Not run: hosted OpenAI API calls, remote model inference, real user-account data, more than 12 implementations per registry, more than four Boolean flags, more than two registration orders, or evaluation on production registries. The deterministic local Model stub only emits function calls for the tool declarations passed to it and returns unique markers, so this is a dispatch-semantics study, not a model-quality evaluation.

## Prior art and honesty notes

- OpenAI Agents Python issue #4116 reports duplicate function-tool names and last-wins dispatch; issue #4118 demonstrates distinct agent names collapsing to one derived tool name. This project reproduces those two collision families against pinned `openai-agents==0.19.2`; those upstream reports are cited as prior art and were not independently re-verified against maintainers here.
- LangGraph issue #7988 and Deep Agents issue #4665 are related duplicate-tool-name reports in other frameworks; aliasbudget does not test those frameworks.
- The contribution is bounded: context-conditioned reachability probing through real SDK dispatch plus minimum-change public-name repair with protected names and safe controls. No claim is made that no existing tool provides a similar checker; the proposal's bounded search log found the cited issue reports and no identical combined checker.
- Repairs use deterministic fresh aliases (`<public_name>__<implementation_id>`) and minimize the count of changed public names; they do not optimize readability, preserve prompt wording, or rewrite persisted workflows. Protected-name registries with a protected/protected co-enabled conflict are reported infeasible, not forced.
