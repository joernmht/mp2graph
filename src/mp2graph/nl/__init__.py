"""Deterministic natural-language description of a formulation.

    from mp2graph import load
    from mp2graph.nl import describe

    print(describe(load("formulations/constraints/assignment.json")))

See :func:`mp2graph.nl.describe.describe`.
"""

from __future__ import annotations

from mp2graph.nl.describe import describe

__all__ = ["describe"]
