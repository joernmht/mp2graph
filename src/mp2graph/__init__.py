"""mp2graph — typed-graph representation of LP, MIP, and MILP formulations.

The public API is intentionally small. The canonical entry points are:

    from mp2graph import load, validate
    from mp2graph import views, metrics, render, export

See ``docs/data-model.md`` for the schema and ``docs/views.md`` for the
view derivations.
"""

from __future__ import annotations

from mp2graph.codec import (
    canonical_normal_form,
    from_canonical_latex,
    to_canonical_latex,
)
from mp2graph.core.loader import load, loads
from mp2graph.core.model import (
    Binding,
    ConstraintTemplate,
    Formulation,
    Index,
    Objective,
    Parameter,
    Quantifier,
    Term,
    VariableTemplate,
)
from mp2graph.core.validate import ValidationError, validate
from mp2graph.nl import describe
from mp2graph.schema import canonical_schema, canonical_schema_path

__all__ = [
    "Binding",
    "ConstraintTemplate",
    "Formulation",
    "Index",
    "Objective",
    "Parameter",
    "Quantifier",
    "Term",
    "ValidationError",
    "VariableTemplate",
    "canonical_normal_form",
    "canonical_schema",
    "canonical_schema_path",
    "describe",
    "from_canonical_latex",
    "load",
    "loads",
    "to_canonical_latex",
    "validate",
]

__version__ = "0.7.0"
