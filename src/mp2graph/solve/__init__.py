"""Concrete grounding and solving of formulations.

    from mp2graph import load
    from mp2graph.solve import Instance, solve

    f = load("formulations/constraints/mip_2_4_time_indexed.json")
    inst = Instance(cardinalities={"I": 3, "T": 3}, parameters={"cap": 1})
    print(solve(f, inst).objective)

``Instance`` is importable without a solver installed; the grounder
(``solve``, ``solve_lexicographic``, ``build_problem``, ``to_lp_string``,
``SolveResult``, ``LexicographicResult``, ``UnsupportedModel``) is loaded lazily on first access and requires the
optional ``solver`` extra (``pip install "mp2graph[solver]"``). See
:mod:`mp2graph.solve.grounder` for the supported feature set.

The CBC / HiGHS / Gurobi back-end is selected by name through
:func:`make_solver` (see :mod:`mp2graph.solve.solvers`); :func:`available_solvers`
reports which are installed. CBC ships with pulp; HiGHS and Gurobi are
optional extras imported only when requested.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from mp2graph.solve.instance import Instance

# Pure-Python, pulp-free at import time — safe to expose eagerly.
from mp2graph.solve.solvers import (
    SOLVER_NAMES,
    SolverName,
    available_solvers,
    make_solver,
)

if TYPE_CHECKING:  # for type checkers / IDEs only — no runtime pulp import
    from mp2graph.solve.grounder import (
        LexicographicResult,
        SolveResult,
        UnsupportedModel,
        build_problem,
        default_solver,
        solve,
        solve_lexicographic,
        to_lp_string,
    )

_LAZY = {
    "LexicographicResult",
    "SolveResult",
    "UnsupportedModel",
    "build_problem",
    "default_solver",
    "solve",
    "solve_lexicographic",
    "to_lp_string",
}


def __getattr__(name: str) -> Any:
    if name in _LAZY:
        from mp2graph.solve import grounder

        return getattr(grounder, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "SOLVER_NAMES",
    "Instance",
    "LexicographicResult",
    "SolveResult",
    "SolverName",
    "UnsupportedModel",
    "available_solvers",
    "build_problem",
    "default_solver",
    "make_solver",
    "solve",
    "solve_lexicographic",
    "to_lp_string",
]
