r"""An index letter that a row leaves free.

A row may use an index letter that neither its tail nor a sum binds:
``d_{f, n, w} \le T \forall f, n`` says nothing about ``w``. Such a row
parses, and a model grounded from it has no instance of the row at all
(the grounder cannot say which elements the letter stands for), so the row
is silently missing from the model a solver sees. The rule
``free_letter_bound`` states the row for every element of the family the
slots of the letter declare, and records that it did.

Every example has letters of its own; none is a row of a paper.
"""

from __future__ import annotations

import pytest

from mp2graph.core.scope import aggregation_loops
from mp2graph.mining.ingest import ingest_latex, normalize_latex
from mp2graph.mining.ingest.result import IngestionResult

_HEADER = r"""%@ meta id=free family=milp schema=0.1.0
%@ name :: free letters
%@ index N ordered=1 cyclic=0 :: nodes
%@ index F ordered=0 cyclic=0 :: trains
%@ index W ordered=0 cyclic=0 :: scenarios
%@ param c shape=F kind=vector domain=- :: weight
%@ param T shape=- kind=scalar domain=- :: horizon
%@ param h_min shape=- kind=scalar domain=- :: least headway
%@ param e shape=N kind=vector domain=- :: node weight
%@ var d shape=F,N,W domain=non_negative role=primary drole=- lo=- hi=- :: departure
%@ var y shape=F,N domain=binary role=primary drole=- lo=- hi=- :: stop
%@ var z shape=F,F,N domain=binary role=primary drole=- lo=- hi=- :: order
%@ obj sense=min name=total combination=sum :: total
%@ letter f over=F :: index letter
%@ letter g over=F :: index letter
%@ letter n over=N :: index letter
%@ letter w over=W :: index letter
%@ letter u over=W :: index letter
%@ letter m over=N :: index letter
%@ letter i over=N :: index letter
%@ letter h over=F :: index letter
"""
_OBJ = r"  \min\quad & \sum_{f \in \mathcal{F}, n \in \mathcal{N}} y_{f, n} \tag{total} \\"


def _ingest(row: str) -> IngestionResult:
    doc = _HEADER + "\\begin{align}\n" + _OBJ + "\n  & " + row + " \\tag{row} \\\\\n\\end{align}\n"
    return ingest_latex(doc, source="free.tex")


def _quants(r: IngestionResult) -> list[tuple[str, str]]:
    assert r.ok, r.failures
    (c,) = r.formulation.constraints
    return [(q.index, q.over) for q in c.quantifiers]


def _fired(r: IngestionResult) -> set[str]:
    return {rw.rule for rw in r.provenance.rewrites}


def test_a_tail_that_leaves_a_letter_free_is_completed() -> None:
    r = _ingest(r"d_{f, n, w} \le T \forall f \in \mathcal{F}, n \in \mathcal{N}")
    assert _quants(r) == [("f", "F"), ("n", "N"), ("w", "W")]
    assert "free_letter_bound" in _fired(r)


def test_the_firing_is_recorded_with_the_row_before_and_after() -> None:
    r = _ingest(r"d_{f, n, w} \le T \forall f \in \mathcal{F}, n \in \mathcal{N}")
    (rw,) = [rw for rw in r.provenance.rewrites if rw.rule == "free_letter_bound"]
    assert r"\forall w" not in rw.before
    assert rw.after.count(r"\forall w \in \mathcal{W}") == 1


def test_a_caller_that_repairs_declarations_gets_the_row_as_printed() -> None:
    # the quantifier is made from the declared shapes: no evidence for them
    row = r"d_{f, n, w} \le T \forall f \in \mathcal{F}, n \in \mathcal{N}"
    doc = _HEADER + "\\begin{align}\n" + _OBJ + "\n  & " + row + " \\tag{row} \\\\\n\\end{align}\n"
    text, prov = normalize_latex(doc, source="free.tex", redeclare=False)
    assert r"\forall w" not in text
    assert "free_letter_bound" not in {rw.rule for rw in prov.rewrites}


def test_a_tail_of_memberships_is_completed_in_its_own_spelling() -> None:
    r = _ingest(r"d_{f, n, w} \le T , f \in F , n \in N")
    assert _quants(r) == [("f", "F"), ("n", "N"), ("w", "W")]


def test_a_row_with_every_letter_bound_is_left_alone() -> None:
    r = _ingest(
        r"d_{f, n, w} \le T \forall f \in \mathcal{F}, n \in \mathcal{N}, w \in \mathcal{W}"
    )
    assert _quants(r) == [("f", "F"), ("n", "N"), ("w", "W")]
    assert "free_letter_bound" not in _fired(r)


def test_a_letter_of_a_sum_is_not_free() -> None:
    r = _ingest(r"\sum_{g \in \mathcal{F}} z_{f, g, n} \le 1 \forall f \in \mathcal{F}")
    assert _quants(r) == [("f", "F"), ("n", "N")]


def test_a_sum_whose_own_letter_no_slot_names_keeps_the_free_letter_of_its_family() -> None:
    # the model stores the family of a binder, not its letter: the sum over F
    # runs over h, the free letter of that family in its summand. A quantifier
    # for h would take the letter from the sum and leave a factor |F|.
    r = _ingest(r"\sum_{g \in \mathcal{F}} y_{h, n} \le 1 \forall n \in \mathcal{N}")
    assert _quants(r) == [("n", "N")]
    (c,) = r.formulation.constraints
    (term,) = c.lhs
    assert [(loop.family, loop.dummy) for loop in aggregation_loops(term, {"n"})] == [("F", "h")]
    # the same when another term of the row uses the letter of the binder
    r = _ingest(
        r"\sum_{f \in \mathcal{F}} y_{h, n} \le y_{f, n} \forall n \in \mathcal{N}, f \in \mathcal{F}"
    )
    assert "free_letter_bound" not in _fired(r)


def test_two_slot_families_are_settled_by_the_family_the_document_states() -> None:
    # f fills a slot over F in y and a slot over N in e: the header says F
    r = _ingest(r"y_{f, n} \le e_{f}")
    assert _quants(r) == [("f", "F"), ("n", "N")]
    assert "free_letter_bound" in _fired(r)
    assert "implicit_quantifier" not in _fired(r)


def test_a_letter_no_statement_settles_stays_free() -> None:
    # u fills slots over F and over N; the header binds it over W, which is neither
    r = _ingest(r"y_{u, n} \le e_{u} \forall n \in \mathcal{N}")
    assert _quants(r) == [("n", "N")]
    assert "free_letter_bound" not in _fired(r)


def test_a_name_for_one_element_is_no_letter() -> None:
    # N is the family (its last element), q is known from index arithmetic only
    r = _ingest(r"y_{f, N} \le 1 \forall f \in \mathcal{F}")
    assert _quants(r) == [("f", "F")]
    r = _ingest(r"y_{f, q + 1} \le 1 \forall f \in \mathcal{F}")
    assert _quants(r) == [("f", "F")]


def test_a_second_index_of_a_coefficients_family_is_not_bound() -> None:
    # the model keeps no indices on a coefficient: with g bound over F next to
    # f, c_{f} could no longer be told from c_{g}
    r = _ingest(
        r"c_{f} \cdot y_{f, n} \le z_{f, g, n} \forall f \in \mathcal{F}, n \in \mathcal{N}"
    )
    assert _quants(r) == [("f", "F"), ("n", "N")]
    r = _ingest(r"y_{f, n} \le z_{f, g, n} \forall f \in \mathcal{F}, n \in \mathcal{N}")
    assert _quants(r) == [("f", "F"), ("n", "N"), ("g", "F")]


def test_a_spaced_label_word_is_a_label_and_not_three_letters() -> None:
    # m, i and n are index letters of this document; m i n is still the label min
    r = _ingest(r"y_{f, n} \le h^{m i n} \forall f \in \mathcal{F}, n \in \mathcal{N}")
    assert _quants(r) == [("f", "F"), ("n", "N")]
    (c,) = r.formulation.constraints
    assert [t.ref for t in c.rhs] == ["h_min"]


def test_the_completed_row_has_instances_and_the_free_one_had_none() -> None:
    pytest.importorskip("pulp")  # the grounder is behind the optional solver extra
    from mp2graph.solve.grounder import Instance, to_lp_string

    inst = Instance(
        cardinalities={"N": 2, "F": 2, "W": 3},
        parameters={"T": 5, "c": [1, 1], "h_min": 1, "e": [1, 1]},
    )
    bound = _ingest(r"d_{f, n, w} \le T \forall f \in \mathcal{F}, n \in \mathcal{N}")
    rows = [ln for ln in to_lp_string(bound.formulation, inst).splitlines() if ln.startswith("row")]
    assert len(rows) == 2 * 2 * 3
    free = _ingest(r"y_{u, n} \le e_{u} \forall n \in \mathcal{N}")
    rows = [ln for ln in to_lp_string(free.formulation, inst).splitlines() if ln.startswith("row")]
    assert rows == []  # the known gap: a letter that stays free leaves the row out


def test_a_row_with_a_linearized_product_binds_its_free_letters() -> None:
    # the variable that stands for the product takes the letters of its factors
    r = _ingest(r"y_{f, n} \cdot y_{g, n} = 0")
    assert r.ok, r.failures
    rows = {c.name: [(q.index, q.over) for q in c.quantifiers] for c in r.formulation.constraints}
    assert sorted(rows["row"]) == [("f", "F"), ("g", "F"), ("n", "N")]
    r = _ingest(r"\sum_{n \in \mathcal{N}} y_{f, n} \cdot y_{g, n} \le 1 \forall g \in \mathcal{F}")
    assert r.ok, r.failures
    rows = {c.name: [(q.index, q.over) for q in c.quantifiers] for c in r.formulation.constraints}
    assert sorted(rows["row"]) == [("f", "F"), ("g", "F")]


def test_a_letter_that_shares_its_name_with_an_indexed_symbol_is_the_letter() -> None:
    # c_{f} is a weight; c alone in a slot over W can only be the letter
    row = r"d_{f, n, c} \le T \forall f \in \mathcal{F}, n \in \mathcal{N}"
    header = _HEADER + "%@ letter c over=W :: index letter\n"
    doc = header + "\\begin{align}\n" + _OBJ + "\n  & " + row + " \\tag{row} \\\\\n\\end{align}\n"
    assert _quants(ingest_latex(doc, source="free.tex")) == [("f", "F"), ("n", "N"), ("c", "W")]


def test_the_name_of_a_greek_letter_is_not_split_into_index_letters() -> None:
    # m and u are index letters of the document, \\mu is a label or a letter of its own
    text, _ = normalize_latex(
        _HEADER + "\\begin{align}\n  & e_{n}^{\\mu} \\le T \\tag{row} \\\\\n\\end{align}\n",
        source="free.tex",
    )
    assert "e_mu_{n}" in text and "m, u" not in text
    r = _ingest(r"d_{f n \mu} \le T")
    assert not r.ok or "mu" in dict(_quants(r))
