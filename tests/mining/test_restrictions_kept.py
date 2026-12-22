"""Restrictions are kept, not widened, where widening changes what a row says
(ADR-0018 point 22), and a primed letter is a letter (point 23).

Every row here is synthetic (invented symbols and sets), as in test_free_letters.py."""

from __future__ import annotations

from mp2graph.mining.ingest import IngestionResult, ingest_latex, normalize_latex

_HEADER = """%@ meta id=kept family=milp schema=0.1.0
%@ name :: Restrictions
%@ index G ordered=0 cyclic=0 :: gates
%@ index H ordered=0 cyclic=0 :: hubs
%@ param c shape=G kind=vector domain=- :: toll
%@ param T shape=- kind=scalar domain=- :: horizon
%@ var u shape=G domain=binary role=primary drole=- lo=- hi=- :: gate open
%@ var s shape=G,G domain=continuous role=primary drole=- lo=- hi=- :: load on a gate pair
%@ var v shape=H domain=binary role=primary drole=- lo=- hi=- :: hub served
%@ var q shape=H,H domain=binary role=primary drole=- lo=- hi=- :: hub before hub
%@ letter g over=G :: gate
%@ letter h over=H :: hub
%@ obj sense=min name=objective combination=sum :: cost
"""
_OBJ = r"  \min\quad & \sum_{g \in \mathcal{G}} c_{g} \cdot u_{g} \tag{obj} \\"


def _read(*rows: str) -> IngestionResult:
    doc = _HEADER + "\\begin{align}\n" + "\n".join([_OBJ, *rows]) + "\n\\end{align}\n"
    return ingest_latex(doc, source="kept.tex")


def _row(r: IngestionResult, name: str):  # type: ignore[no-untyped-def]
    (c,) = [c for c in r.formulation.constraints if c.name == name]
    return c


def test_a_restricted_sum_over_variables_keeps_its_restriction_as_a_factor() -> None:
    r = _read(
        r"  & v_{h} \le \sum_{g \in \mathcal{G}_{h}} u_{g} \forall h \in \mathcal{H} \tag{r1} \\"
    )
    assert r.ok, r.failures
    c = _row(r, "r1")
    (term,) = [t for t in c.rhs if t.ref == "u"]
    assert term.operator == "sum" and term.operator_over == ("G",)
    assert term.coefficient == "in_G"
    (ind,) = [p for p in r.formulation.parameters if p.name == "in_G"]
    assert ind.shape == ("G", "H")
    assert ind.description.startswith("derived: 1 where g \\in")
    fired = {rw.rule for rw in r.provenance.rewrites}
    assert "row_widened" not in fired  # the reader's row is exact
    # a factor the reader cannot write (h is not the one letter over H in
    # scope): the sum is read as before, widened, and the marker is gone
    r = _read(
        r"  & v_{h} + v_{m} \le \sum_{g \in \mathcal{G}_{h}} u_{g}"
        r" \forall h \in \mathcal{H}, m \in \mathcal{H} \tag{r1} \\"
    )
    assert r.ok, r.failures
    assert not [q for q in r.formulation.parameters if q.name.startswith("in_")]
    assert "\\keptset" not in str(r.provenance.rewrites[-1].after)


def test_no_factor_for_callers_that_audit_declarations() -> None:
    # redeclare=False reads the rows as printed: a factor would change the
    # evidence a declaration repair reads from them
    row = r"  & v_{h} \le \sum_{g \in \mathcal{G}_{h}} u_{g} \forall h \in \mathcal{H} \tag{r1} \\"
    doc = _HEADER + "\\begin{align}\n" + _OBJ + "\n" + row + "\n\\end{align}\n"
    norm, _prov = normalize_latex(doc, source="kept.tex", redeclare=False)
    assert "in\\_G" not in norm and "\\keptset" not in norm
    norm, _prov = normalize_latex(doc, source="kept.tex")
    assert "in\\_G" in norm


def test_a_tuple_sum_over_variables_keeps_its_set_as_a_factor() -> None:
    r = _read(r"  & \sum_{(g, e) \in \mathcal{L}} s_{g, e} \le T \tag{r1} \\")
    assert r.ok, r.failures
    (term,) = _row(r, "r1").lhs
    assert term.operator_over == ("G", "G")
    (ind,) = [p for p in r.formulation.parameters if p.name == "in_L"]
    assert ind.shape == ("G", "G")


def test_a_restricted_sum_over_data_is_widened_as_before() -> None:
    r = _read(r"  & \sum_{g \in \mathcal{G}_{h}} c_{g} \le T \forall h \in \mathcal{H} \tag{r1} \\")
    assert r.ok, r.failures
    assert not [p for p in r.formulation.parameters if p.name.startswith("in_")]
    assert "restricted_set_widen" in {rw.rule for rw in r.provenance.rewrites}


_GUARD_HEADER = _HEADER.replace(
    "%@ param c shape=G",
    "%@ index K ordered=0 cyclic=0 :: ports\n%@ param c shape=G",
).replace(
    "%@ letter g over=G :: gate\n",
    "%@ var w shape=K,H domain=continuous role=primary drole=- lo=- hi=- :: port to hub\n"
    "%@ letter g over=G :: gate\n%@ letter m over=H :: hub\n",
)


def _guarded(row: str, header: str = _GUARD_HEADER) -> tuple[IngestionResult, str]:
    doc = header + "\\begin{align}\n" + _OBJ + "\n" + row + "\n\\end{align}\n"
    norm, _prov = normalize_latex(doc, source="kept.tex")
    line = next(ln for ln in norm.splitlines() if "\\tag{r1}" in ln)
    return ingest_latex(doc, source="kept.tex"), line


def _no_factor(r: IngestionResult) -> bool:
    return not [p for p in r.formulation.parameters if p.name.startswith("in_")]


def test_a_union_is_not_kept() -> None:
    # the base of a union is one operand: a factor over it would drop the other
    r, _line = _guarded(
        r"  & \sum_{g \in \mathcal{G}_{h} \cup \mathcal{G}_{0}} u_{g} \le T"
        r" \forall h \in \mathcal{H} \tag{r1} \\"
    )
    assert r.ok, r.failures
    assert _no_factor(r)


def test_an_intersection_with_the_whole_family_is_not_kept() -> None:
    # an operand that is the whole family may have been widened before the reader
    r, _line = _guarded(
        r"  & \sum_{g \in \mathcal{G} \cap \mathcal{G}_{h}} u_{g} \le T"
        r" \forall h \in \mathcal{H} \tag{r1} \\"
    )
    assert r.ok, r.failures
    assert _no_factor(r)


def test_a_set_of_another_name_holds_elements_of_the_slots_family() -> None:
    # g is stated over G and u is declared over G: K_{h} is a set of gates, so
    # the factor ranges over G
    row = r"  & v_{h} \le \sum_{g \in \mathcal{K}_{h}} u_{g} \forall h \in \mathcal{H} \tag{r1} \\"
    r, _line = _guarded(row)
    assert r.ok, r.failures
    (ind,) = [p for p in r.formulation.parameters if p.name.startswith("in_")]
    assert (ind.name, ind.shape) == ("in_K", ("G", "H"))
    (term,) = [t for t in _row(r, "r1").rhs if t.ref == "u"]
    assert term.operator_over == ("G",) and term.coefficient == "in_K"
    # without the statement about g nothing says what K holds: a factor over K
    # would range over other elements
    r, _line = _guarded(row, header=_GUARD_HEADER.replace("%@ letter g over=G :: gate\n", ""))
    assert r.ok, r.failures
    assert _no_factor(r)


def test_a_product_names_the_index_a_value_reads() -> None:
    # in_L * c over (G, G): without the letter in the name, a row with c_{g}
    # and a row with c_{e} would share one parameter
    names = []
    for cost in ("c_{g}", "c_{e}"):
        r, _line = _guarded(
            rf"  & \sum_{{(g, e) \in \mathcal{{L}}}} {cost} \cdot s_{{g, e}} \le T \tag{{r1}} \\"
        )
        assert r.ok, r.failures
        names += [p.name for p in r.formulation.parameters if "_x_" in p.name]
    assert names == ["in_L_ge_x_c_g", "in_L_ge_x_c_e"]


def test_a_marker_does_not_change_what_the_body_binds() -> None:
    # Widened, the binder reads as before: w keeps its printed index order
    # (the marker must not turn an inexact binder into an exact one)
    r, line = _guarded(
        r"  & \sum_{h \in \mathit{K}^{-} \left(m\right)} w_{m, h} \le T"
        r" \forall m \in \mathcal{H} \tag{r1} \\"
    )
    assert r.ok, r.failures
    assert "w_{m,h}" in line
    assert "\\keptset" not in line


def test_a_primed_letter_runs_over_the_family_of_its_stem() -> None:
    r = _read(r"  & q_{h hp} + q_{hp h} \le v_{h} + v_{hp} \tag{r1} \\")
    assert r.ok, r.failures
    c = _row(r, "r1")
    assert [(q.index, q.over) for q in c.quantifiers] == [("h", "H"), ("hp", "H")]
    exprs = [tuple(b.expr for b in t.bindings) for t in c.lhs]
    assert exprs == [("h", "hp"), ("hp", "h")]


def test_two_bound_letters_glued_stay_two_letters() -> None:
    doc = _HEADER.replace("%@ letter h over=H :: hub\n", "%@ letter p over=G :: gate\n")
    doc = doc.replace("%@ letter g over=G :: gate\n", "%@ letter i over=G :: gate\n")
    row = r"  & s_{ip} \le 1 \tag{r1} \\"
    r = ingest_latex(doc + "\\begin{align}\n" + _OBJ + "\n" + row + "\n\\end{align}\n", source="k")
    assert r.ok, r.failures
    (term,) = _row(r, "r1").lhs
    assert tuple(b.expr for b in term.bindings) == ("i", "p")
