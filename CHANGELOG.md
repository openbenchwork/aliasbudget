# Changelog

## v0.1.0 — 2026-12-28

Initial release of `aliasbudget`: context-conditioned agent tool reachability
audit and minimum public-name alias planning.

### Added

- Pre-registered gate copied verbatim in `GATE.md` (criteria C1–C5, kill
  criteria K1–K4) before implementation.
- Real OpenAI Agents SDK (`openai-agents==0.19.2`) dispatch probes using real
  `Agent`, `FunctionTool`, `Agent.as_tool()`, and `Runner` with deterministic
  local `Model` stubs (`ProbeModel`, `MarkerModel`) and tracing disabled.
- Capability-conditioned enablement evaluation over four Boolean flags, 16
  contexts, two registration orders, and 8 registries (max 12 implementations).
- Context-conditioned collision detector handling explicit duplicate public
  names and SDK-derived agent-as-tool names, with 16 designated mutually
  exclusive safe controls.
- Exhaustive minimum public-name rename solver bounded to 4,096 subsets,
  deterministic fresh aliases, protected-name constraints, and an independent
  branch-and-bound oracle.
- Verified repair replay through real SDK dispatch (192 combinations for the
  six feasible registries).
- `experiments/check_gate.py` and `aliasbudget.gatecheck` computing
  `reports/gate.json` only from checked-in generated evidence, with per-criterion
  `{id, description, threshold, observed, passed}` and kill criteria
  `triggered` flags.
- Deterministic report regeneration (`experiments/regenerate_reports.py`),
  checked-in evidence under `reports/` including `findings.md` and `gate.json`.
- 30 tests (offline unit tests plus `live`-marked real-SDK dispatch tests), zero
  skipped; CI workflow with offline and live SDK jobs and gate freshness check.
- Packaging (`pyproject.toml`, `uv.lock`, `.python-version`, Apache-2.0
  `LICENSE`), `README.md`, `AGENTS.md`, `docs/methodology.md`.

### Gate result

PASS — `gate_passed = true`, `all_success_passed = true`,
`kill_triggered = false`.

- 256/256 matrix combinations executed.
- 72 unreachable implementation/context pairs across 2 collision families
  (56 explicit duplicate, 16 SDK-derived agent-name).
- 16/16 safe controls checked with 0 false positives (naive duplicate checker
  would flag 16/16).
- 6/6 feasible registries matched independent minimum rename counts
  (1, 2, 1, 2, 3, 3; 12 renames total); 2/2 protected-name registries
  classified infeasible.
- 192/192 repaired replay combinations with 0 unreachable enabled
  implementations, 0 protected-name changes, and 0 order-dependent contexts.

### Limitations

- Bounded fixture suite: four Boolean flags, 16 contexts, two orders, at most 12
  implementations per registry, synthetic marker implementations only.
- Deterministic local model stub; no hosted API calls, remote models, weights,
  production registries, or alternative frameworks were evaluated.
- Prior art: OpenAI Agents Python #4116/#4118, LangGraph #7988, Deep Agents
  #4665; reproductions are offline and not maintainer-confirmed; no upstream
  issue or PR was filed.
