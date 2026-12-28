"""Independent exact minimum-renames oracle (branch-and-bound vertex cover).

This is intentionally implemented differently from ``solver.solve_minimum_renames``:
the solver enumerates implementation subsets and materializes aliases, while this
oracle works only on the conflict graph with forced moves for protected names and
recursive branching on the first uncovered edge. Both must agree on the minimum
rename count and feasibility classification.
"""

from __future__ import annotations

from collections.abc import Iterable


def independent_min_renames(
    edges: Iterable[tuple[str, str] | list[str]],
    protected_ids: Iterable[str],
) -> dict[str, object]:
    protected = set(protected_ids)
    forced: set[str] = set()
    residual: list[tuple[str, str]] = []
    for edge in edges:
        if len(edge) != 2:
            raise ValueError(f"conflict edge must have two endpoints: {edge!r}")
        u, v = sorted((str(edge[0]), str(edge[1])))
        if u == v:
            raise ValueError(f"self-edge is invalid: {edge!r}")
        u_protected = u in protected
        v_protected = v in protected
        if u_protected and v_protected:
            return {
                "feasible": False,
                "min_renames": None,
                "cover": [],
                "protected_forced": sorted(forced),
                "reason": "protected_protected_edge",
                "bad_edge": [u, v],
                "branches_explored": 1,
            }
        if u_protected:
            forced.add(v)
        elif v_protected:
            forced.add(u)
        else:
            residual.append((u, v))

    # Drop edges already covered by forced vertices.
    remaining = [(u, v) for u, v in residual if u not in forced and v not in forced]
    best: list[str] | None = None
    branches = 0

    def search(remaining_edges: list[tuple[str, str]], chosen: set[str]) -> None:
        nonlocal best, branches
        branches += 1
        if best is not None and len(chosen) >= len(best):
            return
        uncovered = [(u, v) for u, v in remaining_edges if u not in chosen and v not in chosen]
        if not uncovered:
            best = sorted(chosen)
            return
        u, v = uncovered[0]
        search(uncovered, chosen | {u})
        search(uncovered, chosen | {v})

    search(remaining, set())
    if best is None:  # pragma: no cover - defensive; search always terminates with a cover
        best = []
    cover = sorted(forced | set(best))
    return {
        "feasible": True,
        "min_renames": len(cover),
        "cover": cover,
        "protected_forced": sorted(forced),
        "reason": None,
        "bad_edge": None,
        "branches_explored": branches,
    }
