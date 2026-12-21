"""Structural row canonicalizer (M1b rules ``row_exact`` / ``row_widened``).

The reader restructures a row only when it can prove the row is a linear
relation over declared symbols; these tests pin the identities it applies,
the two recorded departures from exactness (derived parameters, widening)
and, above all, what it must leave untouched.
"""

from __future__ import annotations

from mp2graph.codec import to_canonical_latex
from mp2graph.mining.ingest import ingest_latex, normalize_latex
from mp2graph.mining.ingest.result import IngestionResult
from mp2graph.mining.ingest.row_canon import outline_row, scan_symbols

_HEADER = """%@ meta id=t family=milp schema=0.1.0
%@ name :: t
%@ index I ordered=0 cyclic=0 :: i
%@ index J ordered=0 cyclic=0 :: j
%@ index T ordered=1 cyclic=0 :: t
%@ param M shape=- kind=big_m domain=- :: M
%@ param c shape=I kind=vector domain=- :: c
%@ param w shape=- kind=scalar domain=- :: w
%@ param d shape=I,J kind=matrix domain=- :: d
%@ param H shape=- kind=scalar domain=- :: H
%@ var x shape=I,J domain=binary role=primary drole=- lo=- hi=- :: x
%@ var y shape=I domain=continuous role=primary drole=- lo=- hi=- :: y
%@ var f shape=I,T domain=continuous role=primary drole=- lo=- hi=- :: f
%@ var z shape=- domain=continuous role=primary drole=- lo=- hi=- :: z
%@ obj sense=min name=objective combination=sum :: o
"""
_OBJ = r"  \min\quad & z \tag{objective} \\"


def _doc(*rows: str, objective: str = _OBJ, header: str = _HEADER) -> str:
    return header + "\\begin{align}\n" + "\n".join([objective, *rows]) + "\n\\end{align}\n"


def _ingest(*rows: str, objective: str = _OBJ, header: str = _HEADER) -> IngestionResult:
    return ingest_latex(_doc(*rows, objective=objective, header=header), source="t.tex")


def _fired(r: IngestionResult) -> set[str]:
    return {rw.rule for rw in r.provenance.rewrites}


def _terms(r: IngestionResult, name: str, side: str) -> list[tuple]:
    (c,) = [c for c in r.formulation.constraints if c.name == name]
    return [
        (t.sign, t.coefficient, t.ref, tuple(b.expr for b in t.bindings), t.operator_over)
        for t in getattr(c, side)
    ]


def test_product_distributes_over_a_nested_parenthesised_sum():
    r = _ingest(
        r"  & y_{i} - y_{k} \leq M \left(1 - \left(x_{i j} - x_{k j}\right)\right)"
        r" \forall i \in I, k \in I, j \in J \tag{r} \\"
    )
    assert r.ok, r.failures
    assert _terms(r, "r", "rhs") == [
        (1, 1, "M", (), ()),
        (-1, "M", "x", ("i", "j"), ()),
        (1, "M", "x", ("k", "j"), ()),
    ]
    assert "row_exact" in _fired(r) and "row_widened" not in _fired(r)


def test_sum_of_a_sum_splits_and_outer_factor_moves_inside():
    r = _ingest(
        r"  & c_{i} \sum_{j \in J} \left(x_{i j} + 2 x_{i j}\right) \le H \forall i \in I \tag{r} \\"
    )
    assert r.ok, r.failures
    assert _terms(r, "r", "lhs") == [
        (1, "c", "x", ("i", "j"), ("J",)),
        (1, "n2_x_c", "x", ("i", "j"), ("J",)),
    ]


def test_products_and_ratios_of_parameters_become_derived_parameters():
    r = _ingest(
        r"  & y_{i} \ge \frac{d_{i j}}{H} x_{i j} \forall i \in I, j \in J \tag{r} \\",
        objective=r"  \min\quad & w \sum_{i \in I} c_{i} y_{i} + (1 - w) z \tag{objective} \\",
    )
    assert r.ok, r.failures
    params = {p.name: p for p in r.formulation.parameters}
    assert params["w_x_c"].shape == ("I",) and params["d_over_H"].shape == ("I", "J")
    assert params["w_x_c"].description == "derived: w * c"
    obj = [(t.sign, t.coefficient, t.ref) for t in r.formulation.objective.terms]
    assert obj == [(1, "w_x_c", "y"), (1, 1, "z"), (-1, "w", "z")]
    lines = [rw.after for rw in r.provenance.rewrites if rw.rule == "derived_parameter"]
    assert len(lines) == 2 and all(ln.startswith("%@ param ") for ln in lines)
    # the canonical document carries the derived parameters and reads back
    again = ingest_latex(to_canonical_latex(r.formulation), source="again.tex")
    assert again.ok and again.formulation == r.formulation


def test_a_denominator_that_is_a_sum_of_parameters_is_one_derived_parameter():
    r = _ingest(objective=r"  \min\quad & w \frac{z - H}{M - H} \tag{objective} \\")
    assert r.ok, r.failures
    names = {p.name for p in r.formulation.parameters}
    assert {"sum_p_M_m_H", "w_over_sum_p_M_m_H", "w_x_H_over_sum_p_M_m_H"} <= names


def test_rows_outside_the_linear_model_are_left_for_the_parser():
    for row, needle in (
        # two continuous factors: no binary, so no exact linear form
        (r"  & y_{i} z \le 1 \forall i \in I \tag{r} \\", "trailing"),
        (r"  & y_{i} y_{i} \le 1 \forall i \in I \tag{r} \\", "trailing"),
        (r"  & y_{i}^{2} \le 1 \forall i \in I \tag{r} \\", "not a declared"),
        (r"  & q_{i} \le 1 \forall i \in I \tag{r} \\", "not a declared"),
        (r"  & y_{i} \le H , z \ge 1 \forall i \in I \tag{r} \\", ""),
    ):
        r = _ingest(row)
        assert not r.ok, row
        assert needle in r.failures[0].message, (row, r.failures[0].message)
        _text, prov = normalize_latex(_doc(row), source="t.tex")
        assert not {rw.rule for rw in prov.rewrites} & {"row_exact", "row_widened"}, row


def test_widening_is_its_own_rule_and_keeps_exact_restrictions():
    r = _ingest(
        r"  & y_{i} \le H \forall i \in I \setminus \{1\}, k \in I, i \neq k \tag{a} \\",
        r"  & \sum_{j = 1}^{n} x_{i j} \le 1 \forall i \in I \tag{b} \\",
        r"  & y_{i} \le c_{i} \forall i \in I : c_{i} \ge H \tag{c} \\",
    )
    assert r.ok, r.failures
    a, b, c = r.formulation.constraints
    assert [(q.index, q.over, q.restriction, q.restriction_other) for q in a.quantifiers] == [
        ("i", "I", "ne_other", "k"),
        ("k", "I", "none", None),
    ]
    assert b.lhs[0].operator_over == ("J",)
    assert [(q.index, q.over) for q in c.quantifiers] == [("i", "I")]
    assert "row_widened" in _fired(r)


def test_a_tail_condition_about_a_variable_is_never_dropped():
    r = _ingest(r"  & y_{i} \le H \forall i \in I : z \ge 1 \tag{r} \\")
    assert not r.ok
    assert "row_widened" not in {
        rw.rule
        for rw in normalize_latex(
            _doc(r"  & y_{i} \le H \forall i \in I : z \ge 1 \tag{r} \\"), source="t"
        )[1].rewrites
    }


def test_widening_that_would_merge_two_sums_is_refused():
    # in-arcs minus out-arcs: widened to the base family both sums are the
    # same term and the row a tautology
    row = (
        r"  & \sum_{j \in J_{i}^{+}} x_{i j} - \sum_{j \in J_{i}^{-}} x_{i j} = 0"
        r" \forall i \in I \tag{r} \\"
    )
    text, _prov = normalize_latex(_doc(row), source="t.tex")
    assert r"\sum_{j \in \mathcal{J}} x_{i,j} - \sum_{j \in \mathcal{J}} x_{i,j}" not in text


def test_an_index_letter_used_as_a_number_is_the_value_parameter_of_its_family():
    r = _ingest(r"  & y_{i} = \sum_{t \in T} t \cdot f_{i t} \forall i \in I \tag{r} \\")
    assert r.ok, r.failures
    assert _terms(r, "r", "rhs") == [(1, "val_T", "f", ("i", "t"), ("T",))]
    assert {p.name: p.shape for p in r.formulation.parameters}["val_T"] == ("T",)


def test_header_letters_make_unbound_scripts_indices():
    header = _HEADER + "%@ letter i over=I :: index letter\n%@ letter j over=J :: index letter\n"
    r = _ingest(r"  & x_{i}^{j} \le 1 \tag{r} \\", header=header)
    assert r.ok, r.failures
    assert _terms(r, "r", "lhs") == [(1, 1, "x", ("i", "j"), ())]
    (c,) = r.formulation.constraints
    assert [(q.index, q.over) for q in c.quantifiers] == [("i", "I"), ("j", "J")]


def test_label_words_are_never_split_into_index_letters():
    header = _HEADER.replace("%@ param H shape=-", "%@ param H_min shape=-") + (
        "%@ letter m over=I :: l\n%@ letter i over=I :: l\n%@ letter n over=I :: l\n"
    )
    r = _ingest(r"  & y_{i} \ge H_{min} \tag{r} \\", header=header)
    assert r.ok, r.failures
    assert _terms(r, "r", "rhs") == [(1, 1, "H_min", (), ())]


def test_canonical_documents_are_a_fixed_point():
    r = _ingest(
        r"  & y_{i} - y_{k} \leq M \left(1 - x_{i j}\right) \forall i \in I, k \in I, j \in J \tag{r} \\",
        objective=r"  \min\quad & w \sum_{i \in I} c_{i} y_{i} \tag{objective} \\",
    )
    assert r.ok, r.failures
    canonical = to_canonical_latex(r.formulation)
    text, prov = normalize_latex(canonical, source="c.tex")
    assert text.split() == canonical.split()
    assert {rw.rule for rw in prov.rewrites} <= {"collapse_ws"}


def test_scan_and_outline_read_a_row_without_interpreting_it():
    row = r"& \sum_{j \in \mathcal{J}} d_{i,j} \cdot x_{i j}^{k} - t_arr_{i+1} \le M \qquad \forall i \in \mathcal{I}"
    uses = scan_symbols(row)
    assert [(u.name, u.pieces, u.sup, u.multiplies) for u in uses if not u.in_tail] == [
        ("d", ("i", "j"), None, "x"),
        ("x", ("i", "j"), "k", None),
        ("t_arr", ("i+1",), None, None),
        ("M", (), None, None),
    ]
    o = outline_row(r"u_{i} = \sum_{j \in \mathcal{J}} x_{i,j} , i \in I", frozenset({"u", "x"}))
    assert o is not None and o.comparators == ("eq",) and o.alone == (True, False)
    assert [u.name for u in o.sides[1]] == ["x"]


def test_an_absolute_value_bound_is_the_two_sided_chain():
    r = _ingest(r"  & \left| y_{i} - c_{i} \right| \le H \forall i \in I \tag{r} \\")
    assert r.ok, r.failures
    assert [(c.name, c.comparator) for c in r.formulation.constraints] == [
        ("r_lo", "le"),
        ("r_up", "le"),
    ]
    lo, up = r.formulation.constraints
    assert [(t.sign, t.ref) for t in lo.lhs] == [(-1, "H")]
    assert [(t.sign, t.ref) for t in lo.rhs] == [(1, "y"), (-1, "c")]
    assert [(t.sign, t.ref) for t in up.rhs] == [(1, "H")]
    # anywhere else an absolute value has no linear spelling and is refused
    for row in (
        r"  & \left| y_{i} - c_{i} \right| \ge H \forall i \in I \tag{r} \\",
        r"  & z + \left| y_{i} \right| \le H \forall i \in I \tag{r} \\",
    ):
        _text, prov = normalize_latex(_doc(row), source="t.tex")
        assert not {rw.rule for rw in prov.rewrites} & {"row_exact", "row_widened"}, row


def test_a_coefficient_the_term_cannot_index_becomes_a_parameter_over_the_referent():
    # t_{k-1} x_{i,k}: the canonical coefficient is a bare name whose indices
    # are implied; an offset (or two letters of one family) has no such reading
    header = _HEADER + "%@ param tm shape=T kind=vector domain=- :: times\n"
    r = _ingest(
        r"  & \sum_{t \in T} tm_{t - 1} f_{i t} \le H \forall i \in I \tag{r} \\", header=header
    )
    assert r.ok, r.failures
    assert _terms(r, "r", "lhs") == [(1, "tm_tm1_on_f", "f", ("i", "t"), ("T",))]
    assert {p.name: p.shape for p in r.formulation.parameters}["tm_tm1_on_f"] == ("I", "T")
    # the plain case keeps the paper's own parameter
    r = _ingest(
        r"  & \sum_{j \in J} d_{i j} x_{i j} \le c_{i} \cdot y_{i} \forall i \in I \tag{r} \\"
    )
    assert r.ok, r.failures
    assert _terms(r, "r", "lhs") == [(1, "d", "x", ("i", "j"), ("J",))]
    assert _terms(r, "r", "rhs") == [(1, "c", "y", ("i",), ())]


def test_extrema_bounding_from_the_convex_side_are_conjunctions():
    r = _ingest(
        r"  & \max \left\{ y_{i} , c_{i} \right\} \le z \forall i \in I \tag{a} \\",
        r"  & z \le \min \left( y_{i} , H \right) \forall i \in I \tag{b} \\",
        r"  & \max_{j \in J} d_{i j} x_{i j} \le y_{i} \forall i \in I \tag{c} \\",
    )
    assert r.ok, r.failures
    got = [
        (c.name, c.comparator, [t.ref for t in c.lhs], [t.ref for t in c.rhs])
        for c in r.formulation.constraints
    ]
    assert got == [
        ("a_1", "le", ["y"], ["z"]),
        ("a_2", "ge", ["z"], ["c"]),
        ("b_1", "ge", ["y"], ["z"]),
        ("b_2", "le", ["z"], ["H"]),
        ("c", "le", ["x"], ["y"]),
    ]
    (c,) = [c for c in r.formulation.constraints if c.name == "c"]
    assert [(q.index, q.over) for q in c.quantifiers] == [("i", "I"), ("j", "J")]
    # the non-convex side has no linear spelling
    row = r"  & z = \max \left\{ y_{i} , c_{i} \right\} \forall i \in I \tag{a} \\"
    _text, prov = normalize_latex(_doc(row), source="t.tex")
    assert not {rw.rule for rw in prov.rewrites} & {"row_exact", "row_widened"}


def test_a_minimised_deviation_becomes_an_explicit_auxiliary_variable():
    r = _ingest(
        objective=r"  \min\quad & \sum_{i \in I} c_{i} \left| y_{i} - H \right| + z \tag{objective} \\"
    )
    assert r.ok, r.failures
    aux = {v.name: v for v in r.formulation.variables}["aux_objective_1"]
    assert (aux.shape, aux.domain, aux.role) == (("I",), "non_negative", "auxiliary")
    assert [(t.sign, t.coefficient, t.ref) for t in r.formulation.objective.terms] == [
        (1, "c", "aux_objective_1"),
        (1, 1, "z"),
    ]
    rows = {c.name: c for c in r.formulation.constraints}
    assert set(rows) == {"objective_aux1_1", "objective_aux1_2"}
    up = rows["objective_aux1_1"]
    assert up.comparator == "ge" and [(t.sign, t.ref) for t in up.rhs] == [(1, "y"), (-1, "H")]
    assert [(q.index, q.over) for q in up.quantifiers] == [("i", "I")]
    lo = rows["objective_aux1_2"]
    assert [(t.sign, t.ref) for t in lo.rhs] == [(-1, "y"), (1, "H")]
    fired = _fired(r)
    assert "derived_variable" in fired
    # the canonical document reads back unchanged
    again = ingest_latex(to_canonical_latex(r.formulation), source="again.tex")
    assert again.ok and again.formulation == r.formulation


def test_min_max_objective_and_the_non_convex_direction():
    r = _ingest(objective=r"  \min\quad & \max_{i \in I} y_{i} \tag{objective} \\")
    assert r.ok, r.failures
    (row,) = r.formulation.constraints
    assert row.comparator == "ge" and [t.ref for t in row.lhs] == ["aux_objective_1"]
    assert [(q.index, q.over) for q in row.quantifiers] == [("i", "I")]
    # maximising a maximum is not a linear program
    r = _ingest(objective=r"  \max\quad & \max_{i \in I} y_{i} \tag{objective} \\")
    assert not r.ok


def test_a_case_distinction_of_constants_is_one_derived_parameter():
    # node balance: the right-hand side depends on the node only, so it is data
    r = _ingest(
        r"  & \sum_{j \in J} x_{i j} = \begin{cases} 1 & \text{if} i = o \\ - 1 & \text{if} i = d"
        r" \\ 0 & \text{otherwise} \end{cases} \forall i \in I \tag{bal} \\"
    )
    assert r.ok, r.failures
    assert _terms(r, "bal", "rhs") == [(1, 1, "case_bal_1", ("i",), ())]
    param = {p.name: p for p in r.formulation.parameters}["case_bal_1"]
    assert param.shape == ("I",) and param.description.startswith(
        "derived: value by index condition"
    )
    # a branch that holds a variable is another constraint under another
    # condition: not expressible, left to the parser
    row = (
        r"  & y_{i} = \begin{cases} 0 & \text{if} i = o \\ z & \text{otherwise} \end{cases}"
        r" \forall i \in I \tag{bal} \\"
    )
    _text, prov = normalize_latex(_doc(row), source="t.tex")
    assert not {rw.rule for rw in prov.rewrites} & {"row_exact", "row_widened"}
    # a condition in words describes what a variable means: a definition, no constraint
    row = (
        r"  & y_{i} = \begin{cases} 0 & \text{if train i is cancelled} \\ 1 & \text{otherwise}"
        r" \end{cases} \forall i \in I \tag{bal} \\"
    )
    _text, prov = normalize_latex(_doc(row), source="t.tex")
    assert not {rw.rule for rw in prov.rewrites} & {"row_exact", "row_widened"}


def test_two_restrictions_of_one_set_are_not_widened_into_one():
    # in-arcs minus out-arcs: widened to the base family the two sums would
    # cancel, so neither the set-widening rule nor the reader may merge them
    row = (
        r"  & \sum_{j \in J^{-}} x_{i j} - \sum_{j \in J^{+}} x_{i j} = 0"
        r" \forall i \in I \tag{bal} \\"
    )
    text, prov = normalize_latex(_doc(row), source="t.tex")
    assert "restricted_set_widen" not in {rw.rule for rw in prov.rewrites}
    assert r"\sum_{j \in \mathcal{J}} x_{i,j} - \sum_{j \in \mathcal{J}} x_{i,j}" not in text
    # the sum spelled with \underset, the restriction an intersection
    row = (
        r"  & \underset{j \in J_{i}^{\text{In}} \cap J_{c}}{\sum} \left(x_{i j} + d_{i j}\right) ="
        r" \underset{j \in J_{i}^{\text{Out}} \cap J_{c}}{\sum} \left(x_{i j} + d_{i j}\right)"
        r" \forall i \in I \tag{bal} \\"
    )
    text, _prov = normalize_latex(_doc(row), source="t.tex")
    assert r"\sum_{j \in \mathcal{J}} x_{i,j}" not in text
    # the same inside a bracket, where the second summand ends at \right)
    row = (
        r"  & \sum_{i \in I} \left(\sum_{j \in J_{i}^{-}} x_{i j} - \sum_{j \in J_{i}^{+}} x_{i j}\right)"
        r" = 0 \tag{bal} \\"
    )
    _text, prov = normalize_latex(_doc(row), source="t.tex")
    assert "restricted_set_widen" not in {rw.rule for rw in prov.rewrites}


def test_a_family_and_a_symbol_may_share_a_name():
    # the periods \mathcal{T} and the horizon T: both declared, each use read
    # by where it stands
    header = (
        _HEADER
        + "%@ param T shape=- kind=scalar domain=- :: horizon\n"
        + "%@ letter t over=T :: index letter\n"
    )
    r = _ingest(
        r"  & \sum_{t \in T} f_{i t} \leq T \cdot c_{i} , \forall i \in I \tag{r} \\", header=header
    )
    assert r.ok, r.failures
    assert _terms(r, "r", "lhs") == [(1, 1, "f", ("i", "t"), ("T",))]
    assert _terms(r, "r", "rhs") == [(1, "T", "c", ("i",), ())]
    # between bars the name is the set: its size, not the number's modulus
    r = _ingest(r"  & y_{i} \leq \left|T\right| , \forall i \in I \tag{r} \\", header=header)
    assert r.ok, r.failures
    assert _terms(r, "r", "rhs") == [(1, 1, "card_T", (), ())]


def test_a_letter_that_names_a_subscripted_symbol_still_binds():
    # the time index t next to the times t_{i}: bare, it is the letter
    header = (
        _HEADER
        + "%@ var t shape=I domain=continuous role=primary drole=- lo=- hi=- :: time\n"
        + "%@ letter t over=T :: index letter\n"
    )
    r = _ingest(
        r"  & t_{i} \geq \sum_{t = 1}^{H} f_{i t} , \forall i \in I \tag{r} \\", header=header
    )
    assert r.ok, r.failures
    assert _terms(r, "r", "lhs") == [(1, 1, "t", ("i",), ())]
    assert _terms(r, "r", "rhs") == [(1, 1, "f", ("i", "t"), ("T",))]


def test_a_coefficient_against_its_declaration_is_a_recorded_departure():
    header = (
        _HEADER
        + "%@ index R ordered=0 cyclic=0 :: r\n"
        + "%@ param v shape=R kind=vector domain=- :: value\n"
        + "%@ param g shape=I,J kind=matrix domain=- :: g\n"
    )
    # another family: v is declared over R, the row writes v_i with i in I
    r = _ingest(r"  & \sum_{i \in I} v_{i} y_{i} \leq 1 \tag{r} \\", header=header)
    assert r.ok, r.failures
    assert _terms(r, "r", "lhs") == [(1, "v_idx_I", "y", ("i",), ("I",))]
    assert _fired(r) >= {"row_widened"} and "row_exact" not in _fired(r)
    over = {p.name: p for p in r.formulation.parameters}["v_idx_I"]
    assert over.shape == ("I",) and "declared over (R)" in over.description
    # another number of indices
    r = _ingest(r"  & g_{i} y_{i} \leq w , \forall i \in I \tag{r} \\", header=header)
    assert r.ok, r.failures
    assert _terms(r, "r", "lhs") == [(1, "g_idx_I", "y", ("i",), ())]
    # a letter nothing binds is a label: still refused by name
    r = _ingest(r"  & v_{L} y_{i} \leq w , \forall i \in I \tag{r} \\", header=header)
    assert not r.ok and "subscripted coefficient" in r.failures[0].message


def test_an_index_from_outside_the_referent_is_not_exact():
    # c_{k} x_{i,k}: every index is the referent's own, the reading is exact
    r = _ingest(r"  & c_{k} x_{i k} \leq w , \forall i \in I , k \in I \tag{r} \\")
    assert r.ok, r.failures
    assert _terms(r, "r", "lhs") == [(1, "c_k_on_x", "x", ("i", "k"), ())]
    assert "row_exact" in _fired(r)
    # d_{i,k} y_{i} with i and k of one family: k is not y's, so the derived
    # parameter over y's shape cannot hold it. Kept, as a departure.
    header = _HEADER + "%@ param e shape=I,I kind=matrix domain=- :: e\n"
    r = _ingest(r"  & e_{i k} y_{i} \leq w , \forall i \in I , k \in I \tag{r} \\", header=header)
    assert r.ok, r.failures
    assert _terms(r, "r", "lhs") == [(1, "e_ik_on_y", "y", ("i",), ())]
    assert "row_widened" in _fired(r) and "row_exact" not in _fired(r)


def test_a_parameter_alone_against_its_declaration_and_the_audit_switch():
    header = (
        _HEADER
        + "%@ index R ordered=0 cyclic=0 :: r\n%@ param v shape=R kind=vector domain=- :: v\n"
    )
    row = r"  & y_{i} \leq v_{i} , \forall i \in I \tag{r} \\"
    r = _ingest(row, header=header)
    assert r.ok, r.failures
    assert _terms(r, "r", "rhs") == [(1, 1, "v_idx_I", ("i",), ())]
    assert "row_widened" in _fired(r) and "row_exact" not in _fired(r)
    # a caller that audits declarations switches the reading off: the row
    # keeps the name as written, so the mismatch stays visible
    text, prov = normalize_latex(_doc(row, header=header), source="t.tex", redeclare=False)
    assert "v_idx_I" not in text and "v_{i}" in text
    assert "derived_parameter" not in {rw.rule for rw in prov.rewrites}
    # a variable written against its declaration is never re-declared
    r = _ingest(r"  & y_{i, j} \leq w , \forall i \in I , j \in J \tag{r} \\", header=header)
    assert not r.ok


def test_an_objective_stated_twice_is_read_from_the_statement_that_parses():
    # Z = (its parts by name) = (the expression): the parts are not declared,
    # the expression is; a trailing value is never taken for the objective
    r = _ingest(
        objective=(
            r"  \min\quad & Z = Z_{1} + w Z_{2} = \sum_{i \in I} c_{i} y_{i} + w \sum_{i \in I} y_{i}"
            r" \tag{objective} \\"
        )
    )
    assert r.ok, r.failures
    assert [(t.coefficient, t.ref) for t in r.formulation.objective.terms] == [
        ("c", "y"),
        ("w", "y"),
    ]
    r = _ingest(objective=r"  \min\quad & Z = \sum_{i \in I} c_{i} y_{i} = 100 \tag{objective} \\")
    assert r.ok, r.failures
    assert [(t.coefficient, t.ref) for t in r.formulation.objective.terms] == [("c", "y")]


def test_reading_aids_see_through_fractions_but_not_into_set_differences():
    from mp2graph.mining.ingest.row_canon import denominator_names, scan_symbols

    row = r"& Z = w \cdot \frac{Y}{N} + a_{i} / T , \forall k \in \mathcal{K} / K"
    assert denominator_names(row) == ["N", "T"]  # K / K in the tail is a set difference
    (w,) = [u for u in scan_symbols(row) if u.name == "w"]
    assert w.product == ("Y",)  # the numerator is what w multiplies
    assert denominator_names(r"& \sum_{i \in I / J} x_{i} \le \frac{\frac{a}{b}}{c}") == ["b", "c"]


def test_one_letter_for_two_variables_reads_the_declared_sibling():
    # The header declares a second variable of the letter y for (I, T): a row
    # that writes y over those families means that one, an exact reading.
    header = (
        _HEADER
        + "%@ var y_idx_I_T shape=I,T domain=binary role=primary drole=- lo=- hi=- :: "
        + "second variable written y\n"
    )
    r = _ingest(
        r"  & \sum_{t \in T} y_{i t} \leq 1 , \forall i \in I \tag{a} \\",
        r"  & y_{i} \leq w , \forall i \in I \tag{b} \\",
        r"  & c_{i} y_{i t} \leq y_{i} , \forall i \in I , t \in T \tag{c} \\",
        header=header,
    )
    assert r.ok, r.failures
    assert _terms(r, "a", "lhs") == [(1, 1, "y_idx_I_T", ("i", "t"), ("T",))]
    assert _terms(r, "b", "lhs") == [(1, 1, "y", ("i",), ())]
    # one row can relate the two, and the coefficient is read against the sibling
    assert [t[2] for t in _terms(r, "c", "lhs")] == ["y_idx_I_T"]
    assert [t[2] for t in _terms(r, "c", "rhs")] == ["y"]
    assert "row_widened" not in _fired(r)


def test_without_a_declared_sibling_a_variable_is_never_split():
    # no header line for a second y: the row is refused, not re-declared
    r = _ingest(r"  & \sum_{t \in T} y_{i t} \leq 1 , \forall i \in I \tag{a} \\")
    assert not r.ok
    assert "y_idx_I_T" not in str(r.failures)
    # a sibling declared over other families than the row writes is not it
    header = (
        _HEADER
        + "%@ var y_idx_I_T shape=I,J domain=binary role=primary drole=- lo=- hi=- :: other\n"
    )
    r = _ingest(r"  & \sum_{t \in T} y_{i t} \leq 1 , \forall i \in I \tag{a} \\", header=header)
    assert not r.ok


# --------------------------------------------------------------------------- #
# Products with a binary factor (ADR-0018 point 24)
# --------------------------------------------------------------------------- #

_PRODUCT_HEADER = """%@ meta id=t family=milp schema=0.1.0
%@ name :: t
%@ index I ordered=0 cyclic=0 :: i
%@ index J ordered=0 cyclic=0 :: j
%@ param c shape=I kind=vector domain=- :: c
%@ var x shape=I,J domain=binary role=primary drole=- lo=- hi=- :: x
%@ var b shape=I domain=binary role=primary drole=- lo=- hi=- :: b
%@ var s shape=- domain=binary role=primary drole=- lo=- hi=- :: s
%@ var y shape=I domain=continuous role=primary drole=- lo=- hi=- :: y
%@ var a shape=I,J domain=non_negative role=primary drole=- lo=- hi=- :: a
%@ var v shape=- domain=continuous role=primary drole=- lo=- hi=- :: v
%@ var u shape=- domain=non_negative role=primary drole=- lo=- hi=- :: u
%@ var q shape=- domain=binary role=primary drole=- lo=- hi=- :: q
%@ var z shape=- domain=continuous role=primary drole=- lo=- hi=- :: z
%@ obj sense=min name=objective combination=sum :: o
"""


def _value(terms, point: dict[str, int]) -> int:
    total = 0
    for t in terms:
        coef = point[t.coefficient] if isinstance(t.coefficient, str) else t.coefficient
        total += t.sign * coef * point.get(t.ref, 1)
    return total


def _holds(c, point: dict[str, int]) -> bool:
    lhs, rhs = _value(c.lhs, point), _value(c.rhs, point)
    return lhs <= rhs if c.comparator == "le" else lhs >= rhs


def test_a_product_with_a_binary_becomes_a_variable_with_its_defining_rows():
    r = _ingest(
        r"  & \sum_{j \in J} x_{i,j} b_{i} \le 1 \forall i \in I \tag{r} \\",
        r"  & x_{i,j} b_{i} \ge c_{i} \forall i \in I, j \in J \tag{q} \\",
        header=_PRODUCT_HEADER,
    )
    assert r.ok, r.failures
    (made,) = [v for v in r.formulation.variables if v.name.startswith("prod_")]
    assert made.shape == ("I", "J") and made.domain == "binary"
    # defined once, by the row that writes the product first
    names = [c.name for c in r.formulation.constraints]
    assert names == ["r", "r_prod1", "r_prod2", "r_prod3", "q"]
    again = ingest_latex(to_canonical_latex(r.formulation), source="again.tex")
    assert again.ok and again.formulation == r.formulation


def test_the_defining_rows_of_a_product_are_exact():
    bound = 3
    for other, values in (("q", (0, 1)), ("u", range(bound + 1)), ("v", range(-bound, bound + 1))):
        r = _ingest(rf"  & s {other} \le 1 \tag{{r}} \\", header=_PRODUCT_HEADER)
        assert r.ok, (other, r.failures)
        rows = [c for c in r.formulation.constraints if c.name.startswith("r_prod")]
        (made,) = [v for v in r.formulation.variables if v.name.startswith("prod_")]
        candidates = {
            "binary": range(2),
            "non_negative": range(2 * bound + 1),
            "continuous": range(-2 * bound, 2 * bound + 1),
        }[made.domain]
        for s in (0, 1):
            for value in values:
                point = {"s": s, other: value, f"bound_{other}": bound}
                feasible = [
                    p for p in candidates if all(_holds(c, {**point, made.name: p}) for c in rows)
                ]
                assert feasible == [s * value], (other, s, value, feasible)


def test_the_square_of_a_binary_is_the_binary():
    r = _ingest(r"  & b_{i} b_{i} \le 1 \forall i \in I \tag{r} \\", header=_PRODUCT_HEADER)
    assert r.ok, r.failures
    assert [c.name for c in r.formulation.constraints] == ["r"]
    assert _terms(r, "r", "lhs") == [(1, 1, "b", ("i",), ())]


def test_a_factor_written_with_another_number_of_indices_is_no_product():
    # ``b a_{i,j}`` for a symbol ``ba``: the binary has an index the row does
    # not write, so nothing says the two letters are factors
    r = _ingest(r"  & b a_{i,j} \le 1 \forall i \in I, j \in J \tag{r} \\", header=_PRODUCT_HEADER)
    assert not r.ok
    assert not [n for n in r.failures if "prod_" in n.message]


def test_a_quantifier_printed_without_forall_is_written_as_one():
    r = _ingest(r"  & \sum_{j \in J} x_{i,j} \le 1 , i \in I \tag{r} \\")
    assert r.ok, r.failures
    (c,) = [c for c in r.formulation.constraints if c.name == "r"]
    assert [(q.index, q.over) for q in c.quantifiers] == [("i", "I")]


# --------------------------------------------------------------------------- #
# Runs of letters and calls (ADR-0018 points 25 and 26)
# --------------------------------------------------------------------------- #


def test_a_recorded_run_of_letters_is_never_taken_apart():
    row = r"  & \mathit{My}_{i} \le H \forall i \in I \tag{r} \\"
    split, _ = normalize_latex(_doc(row), source="t.tex")
    assert r"M \cdot" in split  # My unknown: big-M times y
    kept, _ = normalize_latex(
        _doc(row, header=_HEADER + "%@ run My :: one symbol\n"), source="t.tex"
    )
    assert r"M \cdot" not in kept
    assert "My" in kept


def test_a_call_with_an_argument_that_is_no_index_is_not_a_product():
    # f_{i} (t + d_{i,j}) with f over two families: the bracket is the second
    # index, shifted by a quantity; reading it as a factor changes the model
    r = _ingest(
        r"  & f_{i} \left(t + d_{i,j}\right) \le H"
        r" \forall i \in I, t \in T, j \in J \tag{r} \\"
    )
    assert not r.ok
    # a complete symbol in front of a bracket still multiplies it
    r = _ingest(r"  & c_{i} \left(z + H\right) \le H \forall i \in I \tag{r} \\")
    assert r.ok, r.failures
