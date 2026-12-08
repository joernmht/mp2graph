"""A sum restricted relative to another index: ``\\sum_{q \\in S, q \\le s}``.

A running sum (the total up to the element of the row) is no sum over a whole
family. The canonical model states the restriction on the term
(``operator_where``); the codec, the solver back-end, the ground view and the
row reader all read it the same way.
"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError

from mp2graph import from_canonical_latex, to_canonical_latex
from mp2graph.core.model import SumRestriction, Term
from mp2graph.core.scope import AggregationError, restrictions_hold
from mp2graph.export.latex import to_latex
from mp2graph.mining.ingest import ingest_latex
from mp2graph.nl.describe import describe
from mp2graph.views import ground, hybrid, schema

_HEADER = r"""%@ meta id=running family=milp schema=0.1.0
%@ name :: running sum probe
%@ index S ordered=1 cyclic=0 :: stations
%@ index T ordered=0 cyclic=0 :: trains
%@ param cap shape=S kind=vector domain=- :: caps
%@ param M shape=- kind=big_m domain=- :: big M
%@ var D shape=S domain=non_negative role=primary drole=- lo=- hi=- :: dwell
%@ var Y shape=S,T domain=binary role=primary drole=- lo=- hi=- :: order
%@ obj sense=max name=total combination=sum :: total
%@ con run kind=linear domain=- indicator=- :: running sum
"""

_OBJ = r"  \max\quad & \sum_{s \in \mathcal{S}} D_{s} \tag{total} \\"
_RUN = (
    r"  & \sum_{q \in \mathcal{S}, q \leq s} D_{q} \le \mathit{cap}_{s} "
    r"\qquad \forall s \in \mathcal{S} \tag{run} \\"
)


def _doc(*rows: str, header: str = _HEADER) -> str:
    return header + "\\begin{align}\n" + "\n".join(rows) + "\n\\end{align}\n"


def _term(**kw: object) -> Term:
    base: dict[str, object] = {
        "ref": "D",
        "bindings": [{"index": "S", "expr": "q"}],
        "role": "lhs",
        "operator": "sum",
        "operator_over": ("S",),
    }
    return Term(**{**base, **kw})  # type: ignore[arg-type]


# --------------------------------------------------------------------------- model


def test_a_restriction_belongs_to_a_sum_and_to_a_dummy_the_term_uses() -> None:
    t = _term(operator_where=[{"index": "q", "restriction": "le_other", "other": "s"}])
    assert t.operator_where == (SumRestriction(index="q", restriction="le_other", other="s"),)
    with pytest.raises(ValidationError, match="restricts the loops of a sum"):
        _term(operator="none", operator_over=(), operator_where=t.operator_where)
    with pytest.raises(ValidationError, match="no binding"):
        _term(operator_where=[{"index": "k", "restriction": "le_other", "other": "s"}])
    with pytest.raises(ValidationError, match="with itself"):
        SumRestriction(index="q", restriction="lt_other", other="q")


def test_the_json_schema_knows_the_field() -> None:
    schema_file = Path(__file__).resolve().parents[1] / "schema" / "canonical.schema.json"
    validator = jsonschema.Draft202012Validator(json.loads(schema_file.read_text(encoding="utf-8")))
    f = from_canonical_latex(_doc(_OBJ, _RUN))
    validator.validate(json.loads(f.model_dump_json()))
    bad = json.loads(f.model_dump_json())
    bad["constraints"][0]["lhs"][0]["operator_where"][0]["restriction"] = "ordered_pair"
    assert list(validator.iter_errors(bad))


def test_restrictions_hold_compares_positions_and_refuses_an_unbound_index() -> None:
    t = _term(operator_where=[{"index": "q", "restriction": "lt_other", "other": "s"}])
    assert restrictions_hold(t, {"q": 0, "s": 1})
    assert not restrictions_hold(t, {"q": 1, "s": 1})
    with pytest.raises(AggregationError, match="neither the row nor the sum binds"):
        restrictions_hold(t, {"q": 1})
    assert restrictions_hold(_term(), {})


# --------------------------------------------------------------------------- codec


def test_the_codec_round_trips_a_restricted_sum() -> None:
    f = from_canonical_latex(_doc(_OBJ, _RUN))
    (term,) = f.constraints[0].lhs
    assert term.operator_over == ("S",)
    assert [(r.index, r.restriction, r.other) for r in term.operator_where] == [
        ("q", "le_other", "s")
    ]
    text = to_canonical_latex(f)
    assert r"\sum_{q \in \mathcal{S}, q \leq s} D_{q}" in text
    assert from_canonical_latex(text) == f
    assert to_canonical_latex(from_canonical_latex(text)) == text


@pytest.mark.parametrize(
    ("spelled", "relation"),
    [
        (r"q < s", "lt_other"),
        (r"q \le s", "le_other"),
        (r"q > s", "gt_other"),
        (r"q \geq s", "ge_other"),
        (r"q \neq s", "ne_other"),
    ],
)
def test_every_relation_is_read(spelled: str, relation: str) -> None:
    row = _RUN.replace(r"q \leq s", spelled)
    (term,) = from_canonical_latex(_doc(_OBJ, row)).constraints[0].lhs
    assert term.operator_where[0].restriction == relation


def test_a_restriction_on_an_index_nothing_binds_is_refused_by_name() -> None:
    with pytest.raises(ValueError, match="bound neither"):
        from_canonical_latex(_doc(_OBJ, _RUN.replace(r"q \leq s", r"q \leq k")))
    with pytest.raises(ValueError, match="does not sum over"):
        from_canonical_latex(_doc(_OBJ, _RUN.replace(r"q \leq s", r"k \leq s")))


# --------------------------------------------------------------------------- solving


def test_the_solver_grounds_the_running_sum() -> None:
    pytest.importorskip("pulp")
    from mp2graph.solve.grounder import solve
    from mp2graph.solve.instance import Instance

    instance = Instance(cardinalities={"S": 3, "T": 1}, parameters={"cap": [1, 2, 2.5], "M": 9})
    running = solve(from_canonical_latex(_doc(_OBJ, _RUN)), instance)
    assert running.status == "optimal"
    assert running.objective == pytest.approx(2.5)  # the last running sum is the total
    whole = solve(from_canonical_latex(_doc(_OBJ, _RUN.replace(r", q \leq s", ""))), instance)
    assert whole.objective == pytest.approx(1.0)  # every row bounds the whole sum


def test_the_ground_view_wires_only_the_summands() -> None:
    f = from_canonical_latex(_doc(_OBJ, _RUN))
    g = ground(f, cardinalities={"S": 3, "T": 1})
    per_row: dict[str, int] = {}
    for e in g.edges:
        if e.type == "ground_var_in_constraint" and "run" in e.src:
            per_row[e.src] = per_row.get(e.src, 0) + 1
    assert sorted(per_row.values()) == [1, 2, 3]  # rows s = 1, 2, 3 sum 1, 2, 3 dwell times


def test_the_views_and_the_descriptions_carry_the_restriction() -> None:
    f = from_canonical_latex(_doc(_OBJ, _RUN))
    for view in (schema(f), hybrid(f)):
        (op,) = [n for n in view.nodes if n.cls == "operator" and "run" in n.id]
        assert op.data["operator_where"] == [
            {"index": "q", "restriction": "le_other", "other": "s"}
        ]
    plain = from_canonical_latex(_doc(_OBJ, _RUN.replace(r", q \leq s", "")))
    (op,) = [n for n in schema(plain).nodes if n.cls == "operator" and "run" in n.id]
    assert "operator_where" not in op.data  # an unrestricted sum looks as it always did
    assert "q up to s" in describe(f)
    assert r"q \leq s" in to_latex(f)


# --------------------------------------------------------------------------- reader

_LETTERS = (
    "%@ letter s over=S :: index letter\n"
    "%@ letter q over=S :: index letter\n"
    "%@ letter t over=T :: index letter\n"
)


def _read(row: str) -> list[tuple[str, str, str]]:
    doc = _doc(_OBJ, "  & " + row + r" \tag{run} \\", header=_HEADER + _LETTERS)
    result = ingest_latex(doc, source="running.tex")
    assert result.ok, result.failures
    (constraint,) = result.formulation.constraints
    return [
        (r.index, r.restriction, r.other)
        for term in (*constraint.lhs, *constraint.rhs)
        for r in term.operator_where
    ]


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (
            r"\sum_{q = 1}^{s} D_{q} \leq \mathit{cap}_{s} \forall s \in \mathcal{S}",
            [("q", "le_other", "s")],
        ),
        (
            r"\sum_{q = 1}^{s - 1} D_{q} \leq \mathit{cap}_{s} \forall s \in \mathcal{S}",
            [("q", "lt_other", "s")],
        ),
        (
            r"\sum_{q = s}^{S} D_{q} \leq \mathit{cap}_{s} \forall s \in \mathcal{S}",
            [("q", "ge_other", "s")],
        ),
        (
            r"\sum_{q = s + 1}^{S} D_{q} \leq \mathit{cap}_{s} \forall s \in \mathcal{S}",
            [("q", "gt_other", "s")],
        ),
        (
            r"\sum_{q \in \mathcal{S} : q \le s} D_{q} \leq \mathit{cap}_{s} "
            r"\forall s \in \mathcal{S}",
            [("q", "le_other", "s")],
        ),
        # a range over the whole family is a sum over the family, as before
        (r"\sum_{q = 1}^{S} D_{q} \leq M", []),
    ],
)
def test_the_reader_states_a_running_sum_as_a_restricted_sum(
    row: str, expected: list[tuple[str, str, str]]
) -> None:
    assert _read(row) == expected


def test_two_running_sums_of_one_variable_stay_two_terms() -> None:
    # Taken over the whole family both sums would be the same term, and the
    # widening guard refused the row. Restricted, they are what the row says.
    row = (
        r"\sum_{q = 1}^{s} D_{q} - \sum_{q = 1}^{s - 1} D_{q} \leq \mathit{cap}_{s} "
        r"\forall s \in \mathcal{S}"
    )
    assert _read(row) == [("q", "le_other", "s"), ("q", "lt_other", "s")]


def test_an_end_over_another_family_is_no_restriction() -> None:
    # t runs over the trains; positions of stations and trains do not compare
    row = r"\sum_{q = 1}^{t} D_{q} \leq M \forall t \in \mathcal{T}"
    assert _read(row) == []


def test_the_row_decides_once_all_its_letters_are_read() -> None:
    # No letter record: q takes its family from D, s from the quantifier that
    # follows the sum. The restriction is settled when the row is complete.
    doc = _doc(
        _OBJ,
        r"  & \sum_{q = 1}^{s} D_{q} \leq \mathit{cap}_{s} \forall s \in \mathcal{S} \tag{run} \\",
    )
    result = ingest_latex(doc, source="running.tex")
    assert result.ok, result.failures
    (term,) = result.formulation.constraints[0].lhs
    assert [(r.index, r.restriction, r.other) for r in term.operator_where] == [
        ("q", "le_other", "s")
    ]


def test_a_range_up_to_a_number_nobody_binds_stays_a_sum_over_the_family() -> None:
    # n is no index of the row (an objective has none): the range is the family
    doc = _doc(r"  \max\quad & \sum_{q = 1}^{n} D_{q} \tag{total} \\")
    result = ingest_latex(doc, source="running.tex")
    assert result.ok, result.failures
    (term,) = result.formulation.objective.terms
    assert term.operator_over == ("S",) and term.operator_where == ()


def test_a_restricted_sum_may_count() -> None:
    # \sum_{m \le i} 1 is the number of elements up to i: no binding names m,
    # so the restriction states the family of its loop
    row = r"  & \sum_{m \in \mathcal{S}, m \leq s} 1 - \sum_{m \in \mathcal{S}, m \leq s} D_{m} \ge 0 \qquad \forall s \in \mathcal{S} \tag{run} \\"
    f = from_canonical_latex(_doc(_OBJ, row))
    count, running = f.constraints[0].lhs
    assert count.ref_kind == "literal"
    assert [(r.index, r.over) for r in count.operator_where] == [("m", "S")]
    assert [(r.index, r.over) for r in running.operator_where] == [("m", None)]
    text = to_canonical_latex(f)
    assert r"\sum_{m \in \mathcal{S}, m \leq s} 1" in text
    assert from_canonical_latex(text) == f
    with pytest.raises(ValidationError, match="must state the summed family"):
        Term(
            ref="_const",
            ref_kind="literal",
            coefficient=1,
            role="lhs",
            operator="sum",
            operator_over=("S",),
            operator_where=[{"index": "m", "restriction": "le_other", "other": "s"}],
        )
    with pytest.raises(ValidationError, match="decides its family"):
        _term(operator_where=[{"index": "q", "restriction": "le_other", "other": "s", "over": "S"}])


def test_the_solver_counts_only_the_admitted_elements() -> None:
    pytest.importorskip("pulp")
    from mp2graph.solve.grounder import solve
    from mp2graph.solve.instance import Instance

    # row s: s - (D_1 + .. + D_s) >= 0, so the running sum is at most s: total 3
    row = r"  & \sum_{m \in \mathcal{S}, m \leq s} 1 - \sum_{m \in \mathcal{S}, m \leq s} D_{m} \ge 0 \qquad \forall s \in \mathcal{S} \tag{run} \\"
    f = from_canonical_latex(_doc(_OBJ, row))
    result = solve(
        f, Instance(cardinalities={"S": 3, "T": 1}, parameters={"cap": [0, 0, 0], "M": 9})
    )
    assert result.objective == pytest.approx(3.0)


def test_a_relation_next_to_a_membership_restricts_the_summed_letter() -> None:
    # \sum_{q \in S, s < q}: the sum runs over q; s is the index of the row
    assert _read(
        r"\sum_{q \in \mathcal{S}, s < q} D_{q} \leq \mathit{cap}_{s} \forall s \in \mathcal{S}"
    ) == [("q", "gt_other", "s")]
    # both letters bound by the binder: a restriction between two dummies
    doc = _doc(
        r"  \max\quad & \sum_{q \in \mathcal{S}, r \in \mathcal{S}, q < r} D_{q} \tag{total} \\",
        header=_HEADER + _LETTERS,
    )
    result = ingest_latex(doc, source="running.tex")
    assert result.ok, result.failures


def test_a_restriction_between_a_used_dummy_and_a_counting_loop_grounds() -> None:
    pytest.importorskip("pulp")
    from mp2graph.solve.grounder import solve
    from mp2graph.solve.instance import Instance

    # \sum_{q, r, q < r} D_q counts the r above q: 2 D_1 + 1 D_2 + 0 D_3
    obj = r"  \max\quad & \sum_{q \in \mathcal{S}, r \in \mathcal{S}, q < r} D_{q} \tag{total} \\"
    cap = r"  & D_{s} \le \mathit{cap}_{s} \qquad \forall s \in \mathcal{S} \tag{run} \\"
    f = from_canonical_latex(_doc(obj, cap))
    (term,) = f.objective.terms
    assert [(r.index, r.restriction, r.other, r.over) for r in term.operator_where] == [
        ("r", "gt_other", "q", "S")
    ]
    text = to_canonical_latex(f)
    assert (
        from_canonical_latex(text) == f and to_canonical_latex(from_canonical_latex(text)) == text
    )
    result = solve(
        f, Instance(cardinalities={"S": 3, "T": 1}, parameters={"cap": [1, 1, 1], "M": 9})
    )
    assert result.objective == pytest.approx(3.0)


_PAIRS = (
    "%@ var W shape=S,S domain=non_negative role=primary drole=- lo=- hi=- :: flow\n"
    "%@ letter r over=S :: index letter\n"
)


def _lhs_term(row: str) -> Term:
    doc = _doc(_OBJ, "  & " + row + r" \tag{run} \\", header=_HEADER + _LETTERS + _PAIRS)
    result = ingest_latex(doc, source="running.tex")
    assert result.ok, result.failures
    (constraint,) = result.formulation.constraints
    (term,) = constraint.lhs
    return term


def test_two_sums_in_a_row_keep_the_index_of_the_row_out_of_the_sum() -> None:
    # "r \leq s" closes the first binder: the s that follows it is no subject
    # of the membership "q \in S", and stays the index of the row
    term = _lhs_term(
        r"\sum_{r \in \mathcal{S}, r \leq s} \sum_{q \in \mathcal{S}, s < q} W_{r,q} "
        r"\leq \mathit{cap}_{s} \forall s \in \mathcal{S}"
    )
    assert term.operator_over == ("S", "S")
    assert sorted((r.index, r.restriction, r.other) for r in term.operator_where) == [
        ("q", "gt_other", "s"),
        ("r", "le_other", "s"),
    ]


@pytest.mark.parametrize("spelled", [r"\neq", r"\ne"])
def test_a_sum_over_all_but_the_element_of_the_row(spelled: str) -> None:
    assert _read(
        rf"\sum_{{q \in \mathcal{{S}}, q {spelled} s}} D_{{q}} \leq \mathit{{cap}}_{{s}} "
        r"\forall s \in \mathcal{S}"
    ) == [("q", "ne_other", "s")]


def test_a_letter_the_row_does_not_quantify_stays_a_letter_of_the_sum() -> None:
    # no tail names r: the sum runs over the pairs, restricted between its two letters
    term = _lhs_term(r"\sum_{q \in \mathcal{S}, r < q} W_{r,q} \leq M")
    assert term.operator_over == ("S", "S")
    assert [(r.index, r.restriction, r.other) for r in term.operator_where] == [
        ("q", "gt_other", "r")
    ]


def test_a_letter_summed_in_one_term_is_no_index_of_a_row_without_a_tail() -> None:
    # r is summed on the right and free on the left: the implicit quantifier
    # does not bind it, so "q \neq r" has nothing to compare with and is dropped
    doc = _doc(
        _OBJ,
        r"  & \sum_{q \in \mathcal{S}, q \neq r} W_{q,r} = \sum_{r \in \mathcal{S}} D_{r} \tag{run} \\",
        header=_HEADER + _LETTERS + _PAIRS,
    )
    result = ingest_latex(doc, source="running.tex")
    assert result.ok, result.failures
    (constraint,) = result.formulation.constraints
    assert not any(t.operator_where for t in (*constraint.lhs, *constraint.rhs))


def test_a_summed_letter_whose_range_the_tail_states_keeps_its_restriction() -> None:
    # some papers list the summed letter among the quantifiers of the row to
    # state its range; the letter is the sum's, the quantifier goes (issue 68)
    doc = _doc(
        _OBJ,
        r"  & \sum_{q \in \mathcal{S}, q < s} D_{q} \leq \mathit{cap}_{s} "
        r"\forall s \in \mathcal{S}, q \in \mathcal{S} \tag{run} \\",
        header=_HEADER + _LETTERS,
    )
    result = ingest_latex(doc, source="running.tex")
    assert result.ok, result.failures
    (constraint,) = result.formulation.constraints
    assert [q.index for q in constraint.quantifiers] == ["s"]
    (term,) = constraint.lhs
    assert [(r.index, r.restriction, r.other) for r in term.operator_where] == [
        ("q", "lt_other", "s")
    ]


def test_a_restriction_on_a_quantified_index_is_refused_by_validation() -> None:
    from mp2graph.core.model import Quantifier
    from mp2graph.core.validate import ValidationError as SemanticError
    from mp2graph.core.validate import validate

    # the codec refuses the spelling (a binder letter the row quantifies), so
    # the model is built by hand: the running sum, with its letter quantified
    f = from_canonical_latex(_doc(_OBJ, _RUN))
    (run,) = f.constraints
    shadowed = run.model_copy(
        update={"quantifiers": (*run.quantifiers, Quantifier(index="q", over="S"))}
    )
    with pytest.raises(SemanticError) as refused:
        validate(f.model_copy(update={"constraints": (shadowed,)}))
    assert any("which the constraint quantifies" in e for e in refused.value.errors)
    row = (
        r"  & \sum_{q \in \mathcal{S}, q \leq s} D_{q} \le \mathit{cap}_{s} "
        r"\qquad \forall s \in \mathcal{S},\; \forall q \in \mathcal{S} \tag{run} \\"
    )
    with pytest.raises(ValueError, match="which the row quantifies as well"):
        from_canonical_latex(_doc(_OBJ, row))
