r"""What a sum runs over when the row names one of its letters as well.

The canonical model has no shadowing: a summed letter that carries the name
of a quantified index *is* that index, and the sum then repeats one summand
(``|S|`` times ``D_q``). Printed rows reach that form in three ways, and the
row reader tells them apart from the binder of the sum (issue 68):

- the index of the row inside a binder (``\sum_{i : (i, j) \in A}`` under
  ``\forall j``): the sum runs over the letters the row does not bind;
- the range of a summed letter stated in the tail (``\sum_{i \in N} y_{i}``
  under ``\forall i \in N``): the letter is the sum's, the quantifier goes;
- a letter used twice (``\sum_{j} a_{i,j} \le y_{j}`` under ``\forall i, j``):
  the sum's letter gets a name of its own.

The codec refuses the ambiguous spelling, so it cannot come back.
"""

from __future__ import annotations

import pytest

from mp2graph import from_canonical_latex, to_canonical_latex
from mp2graph.core.model import ConstraintTemplate, Term
from mp2graph.core.scope import aggregation_loops, binding_base
from mp2graph.mining.ingest import ingest_latex, normalize_latex

_HEADER = r"""%@ meta id=scope family=milp schema=0.1.0
%@ name :: sum scope probe
%@ index N ordered=1 cyclic=0 :: nodes
%@ index F ordered=0 cyclic=0 :: trains
%@ index K ordered=0 cyclic=0 :: lines
%@ index L ordered=1 cyclic=0 :: levels
%@ param b shape=N kind=vector domain=- :: demand
%@ param M shape=- kind=big_m domain=- :: big M
%@ var x shape=F,N,N domain=binary role=primary drole=- lo=- hi=- :: arc use
%@ var y shape=N domain=non_negative role=primary drole=- lo=- hi=- :: node value
%@ var w shape=K,N domain=binary role=primary drole=- lo=- hi=- :: line stops
%@ var a shape=N,N domain=binary role=primary drole=- lo=- hi=- :: pair
%@ var h shape=F domain=non_negative role=primary drole=- lo=- hi=- :: value
%@ var q shape=F,L domain=binary role=primary drole=- lo=- hi=- :: level
%@ obj sense=min name=total combination=sum :: total
%@ con row kind=linear domain=- indicator=- :: probe
%@ letter u over=N :: index letter
%@ letter v over=N :: index letter
"""
_OBJ = r"  \min\quad & \sum_{i \in \mathcal{N}} y_{i} \tag{total} \\"


def _doc(row: str, objective: str = _OBJ) -> str:
    return (
        _HEADER
        + "\\begin{align}\n"
        + objective
        + "\n  & "
        + row
        + " \\tag{row} \\\\\n\\end{align}\n"
    )


def _row(row: str) -> ConstraintTemplate:
    result = ingest_latex(_doc(row), source="scope.tex")
    assert result.ok, result.failures
    (constraint,) = result.formulation.constraints
    return constraint


def _sums(c: ConstraintTemplate) -> list[tuple[str, tuple[str | None, ...]]]:
    """Per summed term: its referent and the dummies of its loops."""
    quantified = {q.index for q in c.quantifiers}
    return [
        (t.ref, tuple(loop.dummy for loop in aggregation_loops(t, quantified)))
        for t in (*c.lhs, *c.rhs)
        if t.operator == "sum"
    ]


def _sum_is_a_factor(c: ConstraintTemplate) -> bool:
    """The reading of issue 68: a loop no dummy takes, over a family whose
    slot in the summand a quantified index fills."""
    quantified = {q.index for q in c.quantifiers}

    def idle(t: Term) -> bool:
        families = {loop.family for loop in aggregation_loops(t, quantified) if loop.dummy is None}
        return any(b.index in families and binding_base(b.expr) in quantified for b in t.bindings)

    return any(idle(t) for t in (*c.lhs, *c.rhs) if t.operator == "sum")


# ----------------------------------------------- the index of the row in a binder


@pytest.mark.parametrize(
    ("row", "quantifiers", "sums"),
    [
        (  # the arcs into a node and out of it: the letter before the colon is summed
            r"\sum_{i : (i , j) \in A_{f}} x_{f,i,j} = \sum_{k : (j , k) \in A_{f}} x_{f,j,k} "
            r"\forall f \in F , \forall j \in N",
            ["f", "j"],
            [("x", ("i",)), ("x", ("k",))],
        ),
        (  # a tuple binder that repeats the index of the row
            r"\sum_{(j , i) \in A} x_{f,j,i} = \sum_{(i , j) \in A} x_{f,i,j} , "
            r"\forall i \in N , f \in F",
            ["i", "f"],
            [("x", ("j",)), ("x", ("j",))],
        ),
        (  # both letters before the colon, one of them the index of the row
            r"\sum_{i , j : (i , j) \in A_{f}} x_{f,i,j} \le 1 , \forall f \in F, j \in N",
            ["f", "j"],
            [("x", ("i",))],
        ),
        (  # a membership after the colon is a condition on the summed letter
            r"\sum_{k \in K : j \in N_{k}} w_{k,j} \geq b_{j} , j \in N",
            ["j"],
            [("w", ("k",))],
        ),
        (  # a second sum after such a binder is a sum of its own
            r"\sum_{k \in K : j \in N_{k}} \sum_{f \in F} w_{k,j} \leq M \forall j \in N",
            ["j"],
            [("w", ("k", None))],
        ),
    ],
)
def test_the_index_of_the_row_inside_a_binder_is_not_summed(
    row: str, quantifiers: list[str], sums: list[tuple[str, tuple[str | None, ...]]]
) -> None:
    c = _row(row)
    assert [q.index for q in c.quantifiers] == quantifiers
    assert _sums(c) == sums
    assert not _sum_is_a_factor(c)


def test_a_row_without_a_tail_fixes_the_letter_it_uses_outside_the_sum() -> None:
    # \sum_{(i, j) \in A} a_{i,j} = b_{j}: j is free on the right, so the
    # balance holds at every j and the sum runs over i
    c = _row(r"\sum_{(i , j) \in A} a_{i,j} = b_{j}")
    assert [q.index for q in c.quantifiers] == ["j"]
    assert _sums(c) == [("a", ("i",))]


def test_a_condition_letter_the_summand_does_not_use_is_no_loop() -> None:
    # the tuple after the bar only says which trains are summed
    c = _row(r"y_{j} = \sum_{f | (u , v) \in A_{f}} x_{f,j,j} - 1 \forall j \in N")
    assert _sums(c) == [("x", ("f",))]
    assert not _sum_is_a_factor(c)


# ----------------------------------------------- the range of the summed letter


@pytest.mark.parametrize(
    ("row", "quantifiers", "dummies"),
    [
        (r"\sum_{i \in N} y_{i} \le M \forall i \in N", [], ("i",)),
        (  # a plain letter is a group of its own, in one binder or in two sums
            r"\sum_{i \in N} \sum_{j \in N} a_{i,j} \le 1 \forall j \in N",
            [],
            ("i", "j"),
        ),
        (r"\sum_{i \in N, j \in N} a_{i,j} \le 1 \forall j \in N", [], ("i", "j")),
        (
            r"\sum_{f \in F} \sum_{i \in N} \sum_{j \in N} x_{f,i,j} \le M "
            r"\forall f \in F, \forall i , j \in N",
            [],
            ("f", "i", "j"),
        ),
        (
            r"\sum_{u < v} y_{u} \leq M \cdot (1 - \sum_{j \in N} a_{v,j}) "
            r"\qquad \forall v \in N, u \in N",
            ["v"],
            ("u",),
        ),
    ],
)
def test_a_tail_that_states_the_range_of_the_summed_letter_does_not_quantify_it(
    row: str, quantifiers: list[str], dummies: tuple[str, ...]
) -> None:
    c = _row(row)
    assert [q.index for q in c.quantifiers] == quantifiers
    assert _sums(c)[0][1] == dummies
    assert not _sum_is_a_factor(c)


def test_the_restriction_of_such_a_sum_is_kept() -> None:
    c = _row(
        r"\sum_{u < v} y_{u} \leq M \cdot (1 - \sum_{j \in N} a_{v,j}) \qquad \forall v \in N, u \in N"
    )
    (term,) = c.lhs
    assert [(r.index, r.restriction, r.other) for r in term.operator_where] == [
        ("u", "lt_other", "v")
    ]


def test_a_restriction_the_tail_states_on_the_summed_letter_moves_into_the_sum() -> None:
    c = _row(r"\sum_{i \in N} a_{i,j} \le 1 \forall i \in N, j \in N, i \neq j")
    assert [q.index for q in c.quantifiers] == ["j"]
    assert all(q.restriction == "none" for q in c.quantifiers)
    (term,) = c.lhs
    assert [(r.index, r.restriction, r.other) for r in term.operator_where] == [
        ("i", "ne_other", "j")
    ]


# ----------------------------------------------- a letter used twice


def test_a_letter_summed_in_one_term_and_free_in_another_gets_a_name_of_its_own() -> None:
    c = _row(
        r"\sum_{i \in N} a_{i,j} + \sum_{j \in N} a_{i,j} \leq 1 \forall i \in N , \forall j \in N"
    )
    assert [q.index for q in c.quantifiers] == ["i", "j"]
    first, second = (t for t in c.lhs if t.operator == "sum")
    assert [b.expr for b in first.bindings] == ["ip", "j"]
    assert [b.expr for b in second.bindings] == ["i", "jp"]
    assert not _sum_is_a_factor(c)


def test_the_new_name_avoids_the_letters_of_the_row() -> None:
    # jp is taken by the row itself
    c = _row(r"\sum_{j \in N} a_{i,j} \leq a_{j,jp} \forall i , j, jp \in N")
    (term,) = c.lhs
    assert [b.expr for b in term.bindings] == ["i", "jpp"]


# ----------------------------------------------- the tail cut and the round trip


def test_a_summed_letter_after_a_factor_is_a_factor_not_the_start_of_the_tail() -> None:
    # "q_{f,l} l , f \in F": the value of the level, then the tail
    c = _row(r"h_{f} = \sum_{l = 1}^{L} q_{f,l} l , f \in F")
    assert [q.index for q in c.quantifiers] == ["f"]
    (term,) = c.rhs
    assert (term.ref, term.coefficient) == ("q", "val_L")
    assert _sums(c) == [("q", ("l",))]


def test_an_index_letter_next_to_a_symbol_that_does_not_carry_it_is_still_refused() -> None:
    result = ingest_latex(_doc(r"h_{f} = \sum_{l = 1}^{L} y_{i} l , f \in F"), source="scope.tex")
    assert not result.ok


@pytest.mark.parametrize(
    "row",
    [
        r"\sum_{i : (i , j) \in A_{f}} x_{f,i,j} = \sum_{k : (j , k) \in A_{f}} x_{f,j,k} "
        r"\forall f \in F , \forall j \in N",
        r"\sum_{i \in N} y_{i} \le M \forall i \in N",
        r"\sum_{i \in N} a_{i,j} + \sum_{j \in N} a_{i,j} \leq 1 \forall i \in N , \forall j \in N",
        r"\sum_{u < v} y_{u} \leq M \cdot (1 - \sum_{j \in N} a_{v,j}) \qquad \forall v \in N, u \in N",
    ],
)
def test_what_the_reader_writes_reads_back_the_same(row: str) -> None:
    result = ingest_latex(_doc(row), source="scope.tex")
    assert result.ok, result.failures
    text = to_canonical_latex(result.formulation)
    again = from_canonical_latex(text)
    assert again == result.formulation
    assert to_canonical_latex(again) == text


def test_the_rule_is_deterministic() -> None:
    doc = _doc(
        r"\sum_{i \in N} a_{i,j} + \sum_{j \in N} a_{i,j} \leq 1 \forall i \in N , \forall j \in N"
    )
    first, _ = normalize_latex(doc, source="scope.tex")
    second, _ = normalize_latex(doc, source="scope.tex")
    assert first == second


# ----------------------------------------------- a chain in a binder


def test_a_chain_in_a_binder_sums_over_the_letter_in_the_middle() -> None:
    # \sum_{i \le j \le n} a_{i,j}: j runs from the index of the row upwards
    c = _row(r"y_{i} = \sum_{i \leq j \leq n} a_{i,j} , \forall i \in N")
    assert [q.index for q in c.quantifiers] == ["i"]
    (term,) = c.rhs
    assert _sums(c) == [("a", ("j",))]
    assert [(r.index, r.restriction, r.other) for r in term.operator_where] == [
        ("j", "ge_other", "i")
    ]


def test_an_explicit_sum_over_a_letter_stays_a_sum_in_a_row_without_a_tail() -> None:
    # \sum_{f} \sum_{i} x_{f,i,j} = h_{f}: the first sum names f itself, so f
    # is not taken for the index of the row (it would be with a tuple binder)
    c = _row(r"\sum_{f \in F} \sum_{i \in N} x_{f,i,j} = h_{f} + b_{j}")
    assert _sums(c) == [("x", ("f", "i"))]


def test_an_inner_tuple_may_name_the_letter_of_an_outer_sum() -> None:
    c = _row(r"\sum_{i \in N : b_{i} > 0} \sum_{(i , j) \in A} a_{i,j} \le M")
    assert _sums(c) == [("a", ("i", "j"))]
    assert c.quantifiers == ()


# ----------------------------------------------- the codec


def test_the_codec_refuses_a_binder_letter_that_the_row_quantifies() -> None:
    row = r"\sum_{i \in \mathcal{N}} y_{i} \le M \qquad \forall i \in \mathcal{N}"
    with pytest.raises(ValueError, match="which the row quantifies as well"):
        from_canonical_latex(_doc(row))
    # the reader settles the same row before the codec sees it
    assert _row(row).quantifiers == ()
