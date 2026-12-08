"""Tests for M1 -- the heterogeneous ingestion front-end.

Covers the M1b non-canonical LaTeX normalizer (held-out reference
round-trip, failure reporting, determinism), the dispatcher's routing of
unsupported formats, and the M1a Pyomo importer (skipped where pyomo is
absent).
"""

# Greek/look-alike codepoints are the subject under test here, not a typo.
# ruff: noqa: RUF001

from __future__ import annotations

from pathlib import Path

import pytest

from mp2graph import load
from mp2graph.codec import from_canonical_latex, to_canonical_latex
from mp2graph.mining import REWRITE_RULES_VERSION
from mp2graph.mining.ingest import (
    IngestionResult,
    from_pyomo,
    ingest,
    ingest_latex,
    normalize_latex,
)

ROOT = Path(__file__).resolve().parents[2]


def _reference_canonical() -> str:
    """A canonical LaTeX string the codec is known to accept."""
    return to_canonical_latex(load(ROOT / "formulations/constraints/assignment.json"))


def _decanonicalize(canonical: str) -> str:
    """Deliberately de-canonicalize: unicode operators, ascii, '*', \\mathbb,
    and stray whitespace -- everything the normalizer must undo."""
    body_start = canonical.index(r"\begin{align}")
    head, body = canonical[:body_start], canonical[body_start:]
    body = (
        body.replace(r"\sum", "∑")
        .replace(r"\cdot", " * ")
        .replace(r"\forall", "∀")
        .replace(r"\in", "∈")
        .replace(r"\mathcal{W}", r"\mathbb{W}")
        .replace(r"\mathcal{J}", r"\mathbb{J}")
        .replace(" = 1", "  =  1")  # stray whitespace
    )
    return head + body


# ---------------------------------------------------------------------------
# M1b: held-out reference round-trip (the acceptance test)
# ---------------------------------------------------------------------------


def test_held_out_reference_roundtrip():
    reference = _reference_canonical()
    noncanonical = _decanonicalize(reference)
    assert noncanonical != reference  # we really de-canonicalized it

    result = ingest_latex(noncanonical, source="assignment.tex")
    assert result.ok, [f.message for f in result.failures]

    # The recovered formulation reproduces the canonical normal form.
    target = to_canonical_latex(from_canonical_latex(reference))
    assert to_canonical_latex(result.formulation) == target

    # Provenance: non-empty, every span indexes back into the ORIGINAL text.
    rewrites = result.provenance.rewrites
    assert rewrites
    for rw in rewrites:
        span = rw.span
        assert span.source == "assignment.tex"
        assert noncanonical[span.start : span.end] == rw.before
        assert rw.rules_version  # stamped with REWRITE_RULES_VERSION


def test_held_out_reference_via_dispatch(tmp_path):
    reference = _reference_canonical()
    noncanonical = _decanonicalize(reference)
    p = tmp_path / "author.tex"
    p.write_text(noncanonical, encoding="utf-8")

    result = ingest(p)
    assert result.ok
    target = to_canonical_latex(from_canonical_latex(reference))
    assert to_canonical_latex(result.formulation) == target


def test_inequality_reference_roundtrip():
    """A second held-out case exercising \\le/\\ge comparators."""
    reference = to_canonical_latex(load(ROOT / "formulations/constraints/mip_2_1_big_m.json"))
    noncanonical = (
        reference.replace(r"\le", "≤")
        .replace(r"\ge", "≥")
        .replace(r"\cdot", "*")
        .replace(r"\forall", "∀")
        .replace(r"\in", "∈")
    )
    result = ingest_latex(noncanonical, source="bigm.tex")
    assert result.ok
    target = to_canonical_latex(from_canonical_latex(reference))
    assert to_canonical_latex(result.formulation) == target
    assert result.provenance.rewrites


# ---------------------------------------------------------------------------
# Failure reporting: never an uncaught exception
# ---------------------------------------------------------------------------


def test_malformed_latex_is_reported():
    # Header present but a body that the canonical grammar cannot parse
    # (a comparison with no comparator).
    reference = _reference_canonical()
    header = reference[: reference.index(r"\begin{align}")]
    broken = header + "\\begin{align}\n  & x_{w,j} \\tag{oops} \\\\\n\\end{align}\n"
    result = ingest_latex(broken, source="broken.tex")
    assert result.ok is False
    assert result.failures
    assert result.failures[0].stage in {"parse", "validate"}


def test_unknown_extension_reported(tmp_path):
    p = tmp_path / "model.xyz"
    p.write_text("whatever", encoding="utf-8")
    result = ingest(p, fmt=None)
    assert result.ok is False
    assert result.failures[0].stage == "unsupported"


def test_pdf_reported_unsupported(tmp_path):
    p = tmp_path / "paper.pdf"
    p.write_bytes(b"%PDF-1.7 not real")
    result = ingest(p)
    assert result.ok is False
    assert result.failures[0].stage == "unsupported"
    assert "PDF" in result.failures[0].message


def test_missing_file_reported():
    result = ingest(Path("/no/such/file.tex"))
    assert result.ok is False
    assert result.failures[0].stage == "read"


def test_non_utf8_source_reported(tmp_path):
    # Third-party corpus files are not guaranteed UTF-8; a lone latin-1 byte
    # must be reported as a read-stage failure, never raised (M1 invariant).
    p = tmp_path / "model.tex"
    p.write_bytes(b"\\begin{align}\n x \\le 5 \\quad \xe9\n\\end{align}\n")
    result = ingest(p)
    assert result.ok is False
    assert result.failures[0].stage == "read"
    assert "UTF-8" in result.failures[0].message


def test_unopenable_path_reported_not_raised():
    # An embedded NUL makes ``open`` raise ``ValueError``, not ``OSError``; it
    # must still come back as a read-stage failure (M1 invariant).
    result = ingest("a\x00b.tex")
    assert result.ok is False
    assert result.failures[0].stage == "read"


def test_python_source_reports_unsupported(tmp_path):
    # Executing arbitrary .py source stays out of scope by design.
    p = tmp_path / "m.py"
    p.write_text("import gurobipy", encoding="utf-8")
    result = ingest(p)
    assert result.ok is False
    assert result.failures[0].stage == "unsupported"


def test_code_formats_report_parse_failures(tmp_path):
    # Unparseable solver-language sources fail at the parse stage --
    # reported, never swallowed (the importers are real now).
    for ext in (".gms", ".mod", ".jl", ".lp", ".mps"):
        p = tmp_path / f"m{ext}"
        p.write_text("@@ not a model @@", encoding="utf-8")
        result = ingest(p)
        assert result.ok is False
        assert result.failures[0].stage == "parse"


def test_gams_file_ingests_to_validated_formulation(tmp_path):
    p = tmp_path / "knap.gms"
    p.write_text(
        "Binary Variables a, b, c;\n"
        "Variables profit;\n"
        "Equations obj, cap;\n"
        "obj .. profit =e= 60*a + 100*b + 120*c;\n"
        "cap .. 10*a + 20*b + 30*c =l= 50;\n"
        "Model knap / all /;\n"
        "Solve knap using mip maximizing profit;\n",
        encoding="utf-8",
    )
    result = ingest(p)
    assert result.ok is True
    assert result.formulation.id == "knap"
    assert len(result.formulation.variables) == 3
    assert result.formulation.objective.sense == "max"


def test_unwrap_raises_on_failure():
    from mp2graph.mining.ingest import IngestionError

    result = IngestionResult.single_failure(source="x", stage="unsupported", message="nope")
    with pytest.raises(IngestionError):
        result.unwrap()


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_normalize_is_deterministic():
    noncanonical = _decanonicalize(_reference_canonical())
    text_a, prov_a = normalize_latex(noncanonical, source="d.tex")
    text_b, prov_b = normalize_latex(noncanonical, source="d.tex")
    assert text_a == text_b
    assert prov_a.rewrites == prov_b.rewrites


def test_underset_bigop_rewritten_to_subscript_form():
    text, prov = normalize_latex(
        r"\underset{s_{i} \in \mathcal{S}}{\sum} t_{s_{i}}", source="d.tex"
    )
    assert text == r"\sum_{s_{i} \in \mathcal{S}} t_{s_{i}}"
    assert "underset_bigop" in {r.rule for r in prov.rewrites}


def test_underset_bigop_all_operators():
    for op in (r"\sum", r"\prod", r"\min", r"\max", r"\int", r"\bigcup", r"\bigcap"):
        text, _ = normalize_latex(r"\underset{i \in \mathcal{N}}{" + op + "} x_i", source="d.tex")
        assert text.startswith(op + r"_{i \in \mathcal{N}}"), text


def test_mathop_overset_underbrace_unwrapped():
    text, prov = normalize_latex(r"\mathop{\sum}_{i} x_i", source="d.tex")
    assert text == r"\sum_{i} x_i"
    text2, prov2 = normalize_latex(
        r"\overset{\text{def}}{\mathrm{Z}} + \underbrace{c x}", source="d.tex"
    )
    assert r"\overset" not in text2 and r"\underbrace" not in text2
    fired = {r.rule for r in prov.rewrites} | {r.rule for r in prov2.rewrites}
    assert {"mathop_unwrap", "overset_base", "underbrace_unwrap"} <= fired


# ---------------------------------------------------------------------------
# M1a: Pyomo importer (skipped where pyomo is absent)
# ---------------------------------------------------------------------------


def test_from_pyomo_concrete_model():
    pyomo = pytest.importorskip("pyomo")  # noqa: F841
    from pyomo.environ import (
        Binary,
        ConcreteModel,
        Constraint,
        NonNegativeReals,
        Objective,
        Set,
        Var,
        minimize,
    )

    m = ConcreteModel(name="tiny")
    m.I = Set(initialize=[1, 2, 3])
    m.x = Var(m.I, domain=Binary)
    m.y = Var(domain=NonNegativeReals)
    m.obj = Objective(expr=m.y, sense=minimize)
    m.c = Constraint(m.I, rule=lambda mm, i: mm.x[i] <= 1)

    result = from_pyomo(m)
    assert result.ok, [f.message for f in result.failures]
    f = result.formulation
    assert {v.name for v in f.variables} == {"x", "y"}
    assert f.variable_map()["x"].domain == "binary"
    assert f.variable_map()["y"].domain == "non_negative"
    assert f.family == "milp"
    assert {c.name for c in f.constraints} == {"c"}


def test_from_pyomo_without_pyomo_is_reported(monkeypatch):
    """If pyomo cannot be imported, from_pyomo reports an 'import' failure
    instead of raising."""
    import builtins

    real_import = builtins.__import__

    def _fake(name, *args, **kwargs):
        if name.startswith("pyomo"):
            raise ImportError("simulated missing pyomo")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _fake)
    result = from_pyomo(object())
    assert result.ok is False
    assert result.failures[0].stage == "import"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))


def test_greek_command_identifiers_become_mathit_names():
    text, prov = normalize_latex(r"\min \lambda \cdot x_{i} + \pi_{i} + \tau", source="d.tex")
    assert text == r"\min \mathit{lambda} \cdot x_{i} + \mathit{pi}_{i} + \mathit{tau}"
    assert "greek_ident" in {r.rule for r in prov.rewrites}


def test_greek_rewrite_never_touches_non_greek_commands():
    for untouched in (r"a \le b", r"x \neq y", r"\forall i \in \mathcal{I}", r"\left( x \right)"):
        text, _ = normalize_latex(untouched, source="d.tex")
        assert "mathit" not in text, text


def test_ell_command_and_le_are_distinguished():
    text, _ = normalize_latex(r"\ell \le \ell_{max}", source="d.tex")
    assert text == r"\mathit{ell} \le \mathit{ell}_{max}"


def test_unicode_greek_identifiers_become_mathit_names():
    text, prov = normalize_latex("λ_{j} + Δ + ς + ℓ", source="d.tex")
    assert text == r"\mathit{lambda}_{j} + \mathit{Delta} + \mathit{sigma} + \mathit{ell}"
    assert "greek_unicode_ident" in {r.rule for r in prov.rewrites}


def test_greek_rewrite_is_deterministic():
    src = r"\min \varepsilon + λ \cdot x"
    assert normalize_latex(src, source="d.tex")[0] == normalize_latex(src, source="d.tex")[0]


# ---------------------------------------------------------------------------
# M1b rule batch rewrite-2026.08.1: \times, sum_merge, accents, primes
# (lp2graph#52 to lp2graph#57; corpus evidence in the 2026-08 sprint)
# ---------------------------------------------------------------------------


def test_times_command_becomes_cdot():
    text, prov = normalize_latex(r"w_{1} \times f_{1} + a \times b", source="d.tex")
    assert text == r"w_{1} \cdot f_{1} + a \cdot b"
    assert "times_cdot" in {r.rule for r in prov.rewrites}


def test_consecutive_sums_merge_into_one_multi_binder():
    text, prov = normalize_latex(
        r"\sum_{a \in \mathcal{A}} \sum_{b \in \mathcal{B}} x_{a,b}", source="d.tex"
    )
    assert text == r"\sum_{a \in \mathcal{A}, b \in \mathcal{B}} x_{a,b}"
    assert "sum_merge" in {r.rule for r in prov.rewrites}


def test_triple_sum_merges_in_one_firing_preserving_order():
    text, prov = normalize_latex(
        r"\sum_{j \in T} \sum_{a \in A_{j}} \sum_{k \in K} x", source="d.tex"
    )
    assert text == r"\sum_{j \in T, a \in A_{j}, k \in K} x"
    assert sum(1 for r in prov.rewrites if r.rule == "sum_merge") == 1


def test_underset_sums_merge_after_bigop_rewrite():
    text, _ = normalize_latex(
        r"\underset{a \in A}{\sum} \underset{b \in B}{\sum} x_{a,b}", source="d.tex"
    )
    assert text == r"\sum_{a \in A, b \in B} x_{a,b}"


def test_separated_sums_do_not_merge():
    src = r"\sum_{a \in \mathcal{A}} x_{a} + \sum_{b \in \mathcal{B}} y_{b}"
    text, prov = normalize_latex(src, source="d.tex")
    assert "sum_merge" not in {r.rule for r in prov.rewrites}
    assert text == src


def test_accented_identifiers_become_plain_suffixed_names():
    text, prov = normalize_latex(r"\hat{tc}_{e} + \bar{h w}_{i} + \bar t", source="d.tex")
    assert text == r"tc_hat_{e} + hw_bar_{i} + t_bar"
    assert "accent_ident" in {r.rule for r in prov.rewrites}


def test_accent_over_greek_composes_via_mathit_unwrap():
    text, _ = normalize_latex(r"\tilde{\beta} + \hat{\lambda}_{k}", source="d.tex")
    assert text == r"beta_tilde + lambda_hat_{k}"


def test_overset_accent_wins_over_overset_base():
    text, prov = normalize_latex(r"\overset{~}{\beta}_{k} + \overset{def}{=}", source="d.tex")
    assert text == r"beta_tilde_{k} + {=}"
    fired = {r.rule for r in prov.rewrites}
    assert {"overset_accent", "overset_base"} <= fired


def test_underset_accent_collapses_to_underline_name():
    text, _ = normalize_latex(r"\underset{\underline}{h w}_{i}", source="d.tex")
    assert text == r"hw_underline_{i}"


def test_accent_rewrite_never_touches_lookalikes():
    for untouched in (r"\barwedge x", r"\bar{x + y}", r"\dotsc", r"\left| x \right|"):
        text, _ = normalize_latex(untouched, source="d.tex")
        assert text == untouched, text


def test_primed_identifiers_get_p_suffix():
    text, prov = normalize_latex(r"t' + k^{'} + l^{\prime\prime} + x_{t'}", source="d.tex")
    assert text == r"tp + kp + lpp + x_{tp}"
    assert "prime_ident" in {r.rule for r in prov.rewrites}


def test_decorated_rewrites_are_deterministic():
    src = r"\hat{tc}' + \overset{~}{\beta} + \sum_{a \in A} \sum_{b \in B} x"
    a1, p1 = normalize_latex(src, source="d.tex")
    a2, p2 = normalize_latex(src, source="d.tex")
    assert a1 == a2
    assert p1.rewrites == p2.rewrites


# ---------------------------------------------------------------------------
# Grammar extensions (codec parser through ingest_latex): comparators,
# chained relations, subscripted coefficients, \frac, residue guard
# ---------------------------------------------------------------------------

_PROBE_HEADER = """%@ meta id=probe family=lp schema=0.1.0
%@ name :: Probe
%@ index E ordered=0 cyclic=0 :: Edges.
%@ index J ordered=0 cyclic=0 :: Jobs.
%@ param w shape=E kind=vector domain=- :: Weight.
%@ param a shape=J,E kind=matrix domain=- :: Matrix.
%@ param c shape=E kind=vector domain=- :: Cost.
%@ param l shape=- kind=scalar domain=- :: Low.
%@ param u shape=- kind=scalar domain=- :: Up.
%@ param b shape=J kind=vector domain=- :: Bound.
%@ var x shape=E domain=non_negative role=primary drole=- lo=- hi=- :: Flow.
%@ obj sense=min name=cost combination=sum :: Minimize.
%@ con cap kind=capacity domain=- indicator=- :: Capacity.
"""

_PROBE_OBJ = "  \\min\\quad & \\sum_{e \\in \\mathcal{E}} c \\cdot x_{e} \\tag{cost} \\\\"


def _probe(*rows: str) -> IngestionResult:
    doc = _PROBE_HEADER + "\\begin{align}\n" + "\n".join(rows) + "\n\\end{align}\n"
    return ingest_latex(doc, source="probe.tex")


def test_subscripted_coefficient_resolves_via_binder_index():
    # Issue lp2graph#52 acceptance probe: the binder carries the index, so w_{e}
    # resolves to the bare parameter w.
    r = _probe(r"  \min\quad & \sum_{e \in \mathcal{E}} w_{e} \cdot x_{e} \tag{cost} \\")
    assert r.ok, r.failures
    (term,) = r.formulation.objective.terms
    assert term.coefficient == "w"
    assert term.ref == "x"


def test_subscripted_coefficient_resolves_via_quantifier_index():
    # The standard LP row: a_{j,e} x_e <= b_j forall j.
    r = _probe(
        _PROBE_OBJ,
        r"  & \sum_{e \in \mathcal{E}} a_{j,e} \cdot x_{e} \le b_{j}"
        r" \qquad \forall j \in \mathcal{J} \tag{cap} \\",
    )
    assert r.ok, r.failures
    (cap,) = r.formulation.constraints
    assert cap.lhs[0].coefficient == "a"


def test_subscripted_coefficient_with_foreign_index_is_refused_by_name():
    # b is declared over another family than the letter it is written with.
    # The exact rules refuse it; the widening rule reads the coefficient as
    # data at the referent's position and records the departure (ADR-0018,
    # point 15), so the provenance tells such a row from an exact one.
    r = _probe(r"  \min\quad & \sum_{e \in \mathcal{E}} b_{e} \cdot x_{e} \tag{cost} \\")
    assert r.ok, r.failures
    fired = {rw.rule for rw in r.provenance.rewrites}
    assert "row_widened" in fired and "row_exact" not in fired
    (term,) = r.formulation.objective.terms
    assert term.coefficient == "b_idx_E"
    derived = {p.name: p for p in r.formulation.parameters}["b_idx_E"]
    assert derived.shape == ("E",) and "declared over" in derived.description
    # a coefficient indexed by a letter nothing binds is still refused by name
    r = _probe(r"  \min\quad & \sum_{e \in \mathcal{E}} b_{q} \cdot x_{e} \tag{cost} \\")
    assert not r.ok
    assert r.failures[0].stage == "parse"
    assert "subscripted coefficient" in r.failures[0].message


def test_leq_and_geq_are_row_comparators_not_le_plus_junk():
    r = _probe(_PROBE_OBJ, r"  & x_{e} \leq u \qquad \forall e \in \mathcal{E} \tag{cap} \\")
    assert r.ok, r.failures
    assert r.formulation.constraints[0].comparator == "le"
    r = _probe(_PROBE_OBJ, r"  & x_{e} \geq l \qquad \forall e \in \mathcal{E} \tag{cap} \\")
    assert r.ok, r.failures
    assert r.formulation.constraints[0].comparator == "ge"


def test_abs_on_constraint_lhs_is_not_mistaken_for_le():
    r = _probe(
        _PROBE_OBJ,
        r"  & \left| x_{e} \right| \le u \qquad \forall e \in \mathcal{E} \tag{cap} \\",
    )
    assert r.ok, r.failures
    (cap,) = r.formulation.constraints
    assert cap.lhs[0].operator == "abs"


def test_chained_relation_splits_into_lo_and_up_rows():
    r = _probe(
        _PROBE_OBJ,
        r"  & l \leq x_{e} \leq u \qquad \forall e \in \mathcal{E} \tag{cap} \\",
    )
    assert r.ok, r.failures
    lo, up = r.formulation.constraints
    assert (lo.name, up.name) == ("cap_lo", "cap_up")
    assert lo.comparator == up.comparator == "le"
    # Both halves inherit the row's quantifier tail.
    assert [q.index for q in lo.quantifiers] == [q.index for q in up.quantifiers] == ["e"]
    # Shared con metadata reaches both halves.
    assert lo.kind == up.kind == "capacity"


def test_ge_chain_names_upper_bound_first():
    r = _probe(_PROBE_OBJ, r"  & u \ge x_{e} \ge l \qquad \forall e \in \mathcal{E} \tag{cap} \\")
    assert r.ok, r.failures
    assert [c.name for c in r.formulation.constraints] == ["cap_up", "cap_lo"]


def test_mixed_direction_chain_splits_into_pairs():
    # a R1 b R2 c is the conjunction a R1 b and b R2 c whatever the comparators
    r = _probe(_PROBE_OBJ, r"  & l \le x_{e} \ge u \qquad \forall e \in \mathcal{E} \tag{cap} \\")
    assert r.ok, r.failures
    assert [(c.name, c.comparator) for c in r.formulation.constraints] == [
        ("cap_1", "le"),
        ("cap_2", "ge"),
    ]


def test_binder_range_chain_is_not_split():
    # A comparator chain INSIDE a binder subscript is a range, not a row
    # relation (corpusbuilder.split refuses the same look-alike).
    r = _probe(
        _PROBE_OBJ,
        r"  & \sum_{t \leq t + T} x_{e} \le u \qquad \forall e \in \mathcal{E} \tag{cap} \\",
    )
    assert len(r.formulation.constraints if r.ok else ()) <= 1


def test_numeric_frac_folds_into_the_coefficient():
    r = _probe(r"  \min\quad & \frac{1}{2} \sum_{e \in \mathcal{E}} x_{e} \tag{cost} \\")
    assert r.ok, r.failures
    assert r.formulation.objective.terms[0].coefficient == 0.5
    r = _probe(r"  \min\quad & \sum_{e \in \mathcal{E}} \frac{3}{4} \cdot x_{e} \tag{cost} \\")
    assert r.ok, r.failures
    assert r.formulation.objective.terms[0].coefficient == 0.75


def test_bare_numeric_frac_is_a_literal():
    r = _probe(
        _PROBE_OBJ, r"  & x_{e} \le \frac{1}{2} \qquad \forall e \in \mathcal{E} \tag{cap} \\"
    )
    assert r.ok, r.failures
    rhs = r.formulation.constraints[0].rhs[0]
    assert rhs.ref_kind == "literal" and rhs.coefficient == 0.5


def test_nonterminating_frac_is_refused_by_name():
    r = _probe(r"  \min\quad & \frac{1}{3} \sum_{e \in \mathcal{E}} x_{e} \tag{cost} \\")
    assert not r.ok
    assert "terminating" in r.failures[0].message


def test_symbolic_frac_becomes_a_derived_parameter():
    # a ratio of parameters is a parameter: named, declared and recorded
    r = _probe(r"  \min\quad & \sum_{e \in \mathcal{E}} \frac{u}{l} \cdot x_{e} \tag{cost} \\")
    assert r.ok, r.failures
    (term,) = r.formulation.objective.terms
    assert term.coefficient == "u_over_l"
    assert "u_over_l" in {p.name for p in r.formulation.parameters}
    derived = [rw for rw in r.provenance.rewrites if rw.rule == "derived_parameter"]
    assert len(derived) == 1 and "derived: u / l" in derived[0].after


def test_trailing_superscript_is_refused_not_dropped():
    r = _probe(_PROBE_OBJ, r"  & x_{e}^{k} \le u \qquad \forall e \in \mathcal{E} \tag{cap} \\")
    assert not r.ok
    # ``k`` is bound nowhere, so the script rules read it as a label and the
    # row names the undeclared symbol x_k; still refused by name, not dropped.
    assert "x_k" in r.failures[0].message
    assert "not a declared" in r.failures[0].message


def test_juxtaposed_second_factor_is_refused_not_dropped():
    # Regression lock: p_{e} x_{e} used to parse "successfully" with the
    # second factor silently discarded (ADR-0015's silent-loss class). A
    # juxtaposition of two DECLARED symbols is now an exact, recorded rewrite
    # to a product (rewrite-2026.09.2); an undeclared one is still refused.
    r = _probe(r"  \min\quad & \sum_{e \in \mathcal{E}} w_{e} x_{e} \tag{cost} \\")
    assert r.ok, r.failures
    (term,) = r.formulation.objective.terms
    assert (term.coefficient, term.ref) == ("w", "x")
    assert "declared_product" in {rw.rule for rw in r.provenance.rewrites}
    r = _probe(r"  \min\quad & \sum_{e \in \mathcal{E}} q_{e} x_{e} \tag{cost} \\")
    assert not r.ok
    assert "not a declared" in r.failures[0].message or "trailing" in r.failures[0].message


def test_declared_constant_subscript_parses_as_element_reference():
    # Issue lp2graph#54: with the family declared, t_{0}-style refs are legal
    # bindings (expr '0'); only undeclared symbols get the named error.
    r = _probe(_PROBE_OBJ, r"  & b_{0} \le u \tag{cap} \\")
    assert r.ok, r.failures
    assert r.formulation.constraints[0].lhs[0].bindings[0].expr == "0"


def test_undeclared_constant_subscript_gets_a_named_error():
    r = _probe(_PROBE_OBJ, r"  & z_{0} \le u \tag{cap} \\")
    assert not r.ok
    assert "declare" in r.failures[0].message


# ---------------------------------------------------------------------------
# M1b rule batch rewrite-2026.09.0: declaration-driven script resolution
# (issues lp2graph#62 regression, lp2graph#63; corpus evidence: 49 + 21 of 220 failing papers
# in the 2026-09 promote re-run stall on superscripts and label subscripts)
# ---------------------------------------------------------------------------

_CTX_HEADER = """%@ meta id=ctx family=lp schema=0.1.0
%@ name :: Context probe
%@ index I ordered=0 cyclic=0 :: Items.
%@ index T ordered=1 cyclic=0 :: Periods.
%@ param B shape=T kind=vector domain=- :: Demand.
%@ var w shape=T domain=continuous role=primary drole=- lo=- hi=- :: Waiting.
%@ var t shape=I domain=continuous role=primary drole=- lo=- hi=- :: Time.
%@ var x shape=I,T domain=continuous role=primary drole=- lo=- hi=- :: Flow.
%@ var Z_1 shape=- domain=continuous role=primary drole=- lo=- hi=- :: Component.
"""


def _norm(row: str) -> tuple[str, set[str]]:
    """Normalize one row under ``_CTX_HEADER``; return the row and the rules that fired."""
    doc = _CTX_HEADER + "\\begin{align}\n  & " + row + " \\tag{r} \\\\\n\\end{align}\n"
    text, prov = normalize_latex(doc, source="ctx.tex")
    body = text.split("\\begin{align}", 1)[1].split(" \\tag{r}", 1)[0]
    return body.strip(" &\n"), {r.rule for r in prov.rewrites}


def test_unbraced_scripts_brace_against_declarations():
    row, fired = _norm(
        r"\sum_{u \in \mathcal{T}} B_u \cdot w_u + Z_1 + x_i \forall i \in \mathcal{I}"
    )
    assert (
        row == r"\sum_{u \in \mathcal{T}} B_{u} \cdot w_{u} + Z_1 + x_{i} \forall i \in \mathcal{I}"
    )
    assert "bare_sub_brace" in fired


def test_unbraced_subscript_on_an_unknown_symbol_is_left_alone():
    # Neither ``q`` is shaped nor ``v`` bound: nothing to resolve against.
    row, fired = _norm(r"q_v + x_{i} \forall i \in \mathcal{I}")
    assert row.startswith("q_v")
    assert "bare_sub_brace" not in fired


def test_bound_superscripts_move_into_the_subscript():
    row, fired = _norm(
        r"x_{i}^{k} + p_{n}^{t + 1} + N_{b}^{i j} + \sum_{p = 1}^{f^{i}} y_{p}"
        r" \forall i \in \mathcal{I}, k \in \mathcal{K}, t \in \mathcal{T}, j \in \mathcal{J}"
    )
    assert row.startswith(r"x_{i, k} + p_{n, t + 1} + N_{b, i, j} + \sum_{p = 1}^{f_{i}} y_{p}")
    assert "superscript_index" in fired
    assert "superscript_label" not in fired


def test_label_superscripts_fold_into_plain_names():
    row, fired = _norm(
        r"t_{i}^{arr} + v_{i}^{c} + \mathit{tau}_{k}^{de} + x_{k}^{\text{end}}"
        r" + t_{i,s}^{d e p} + Y_{i,s}^{1} + q^{*} + r^* \forall i \in \mathcal{I}, k \in \mathcal{K}, s \in \mathcal{S}"
    )
    assert row.startswith(
        r"t_arr_{i} + v_c_{i} + tau_de_{k} + x_end_{k} + t_dep_{i,s} + Y_1_{i,s} + q_star + r_star"
    )
    row, _ = _norm(r"d_{i}^{+} - d_{i}^{-} + e^+ \forall i \in \mathcal{I}")
    assert row.startswith(r"d_plus_{i} - d_minus_{i} + e_plus")
    assert {"superscript_label", "bare_sup_brace"} <= fired


def test_label_subscripts_fold_into_plain_names():
    row, fired = _norm(
        r"h_{min} + Z_{1} + z_{1} + t_{0} + x_{i, \mathit{dep}} + f_{cost}"
        r" \forall i \in \mathcal{I}"
    )
    # t is declared with a shape, so t_{0} is a fixed-element reference (lp2graph#54)
    # and stays; Z_{1}/z_{1} have no shape and become plain names.
    assert row.startswith(r"h_min + Z_1 + z_1 + t_{0} + x_dep_{i} + f_cost")
    assert "label_subscript" in fired


def test_complex_scripts_are_left_for_the_parser_to_refuse():
    src = r"a_{k}^{v \left(u\right)} + a_{i}^{m_{d}} + x_{u \rightarrow v}^{e} \forall i \in \mathcal{I}, k \in \mathcal{K}"
    row, fired = _norm(src)
    # Nested or delimited superscripts stay as written; a label superscript
    # over an unresolvable subscript folds into the name and leaves the
    # subscript for the parser to refuse.
    assert row == (
        r"a_{k}^{v \left(u\right)} + a_{i}^{m_{d}} + x_e_{u \rightarrow v}"
        r" \forall i \in \mathcal{I}, k \in \mathcal{K}"
    )
    assert "superscript_index" not in fired
    r = _probe(
        r"  \min\quad & \sum_{e \in \mathcal{E}} c \cdot x_{e}^{k \left(e\right)} \tag{cost} \\"
    )
    assert not r.ok
    assert "trailing" in r.failures[0].message


def test_script_rules_never_touch_the_header_or_binders():
    doc = (
        _CTX_HEADER
        + "\\begin{align}\n  & \\sum_{i \\in \\mathcal{I}} t_{i}^{arr} \\tag{r} \\\\\n\\end{align}\n"
    )
    text, _ = normalize_latex(doc, source="ctx.tex")
    assert text.startswith(_CTX_HEADER)
    assert r"\sum_{i \in \mathcal{I}} t_arr_{i}" in text


def test_unbraced_subscript_regression_round_trips():
    # Issue lp2graph#62: B_u \cdot w_u used to ingest as a literal term with a string
    # coefficient and not round-trip. Now the scripts brace against the
    # declarations and the row is the ordinary bound product.
    r = _probe(r"  \min\quad & \sum_{e \in \mathcal{E}} w_e \cdot x_e \tag{cost} \\")
    assert r.ok, r.failures
    (term,) = r.formulation.objective.terms
    assert (term.ref, term.ref_kind, term.coefficient) == ("x", "variable", "w")
    assert [b.expr for b in term.bindings] == ["e"]
    again = from_canonical_latex(to_canonical_latex(r.formulation))
    assert again.model_dump() == r.formulation.model_dump()


def test_undeclared_referent_and_coefficient_are_refused_by_name():
    r = _probe(r"  \min\quad & \sum_{e \in \mathcal{E}} c \cdot y_{e} \tag{cost} \\")
    assert not r.ok
    assert "not a declared variable or parameter" in r.failures[0].message
    r = _probe(r"  \min\quad & \sum_{e \in \mathcal{E}} q \cdot x_{e} \tag{cost} \\")
    assert not r.ok
    assert "not a declared parameter" in r.failures[0].message
    r = _probe(r"  \min\quad & \sum_{e \in \mathcal{E}} x \cdot x_{e} \tag{cost} \\")
    assert not r.ok
    assert "nonlinear" in r.failures[0].message


def test_script_resolution_is_deterministic_and_versioned():
    src = r"t_{i}^{arr} + x_{i}^{k} + h_{min} + B_u \forall i \in \mathcal{I}, k \in \mathcal{K}, u \in \mathcal{T}"
    doc = _CTX_HEADER + "\\begin{align}\n  & " + src + " \\tag{r} \\\\\n\\end{align}\n"
    a1, p1 = normalize_latex(doc, source="ctx.tex")
    a2, p2 = normalize_latex(doc, source="ctx.tex")
    assert a1 == a2
    assert p1.rewrites == p2.rewrites
    assert {r.rules_version for r in p1.rewrites} == {REWRITE_RULES_VERSION}


def test_glued_bound_letters_are_indices_not_labels():
    # x_{wj} with both letters bound expands to two indices (the repo corpus
    # writes this spelling); h_{min} with only i bound stays a label.
    row, fired = _norm(
        r"c_{wj} \cdot x_{wj} + h_{min} \forall w \in \mathcal{W}, j \in \mathcal{J}, i \in \mathcal{I}"
    )
    assert row.startswith(r"c_{w, j} \cdot x_{w, j} + h_min")
    assert "label_subscript" in fired


def test_script_rules_leave_header_less_snippets_alone():
    # No %@ declarations -> nothing to resolve against: a bare row keeps its
    # spelling (the repo converter normalizes such rows and applies its own
    # symbol table afterwards).
    src = r"\sum_{j \in J} x_{wj} + t_{i}^{arr} + h_{min} + B_u"
    text, prov = normalize_latex(src, source="d.tex")
    assert text == src
    assert not {r.rule for r in prov.rewrites} & {
        "bare_sub_brace",
        "bare_sup_brace",
        "superscript_index",
        "superscript_label",
        "label_subscript",
    }


# ---------------------------------------------------------------------------
# rewrite-2026.09.2 / codec: the row conventions the corpus writes (issue lp2graph#64)
# ---------------------------------------------------------------------------


def test_quantifier_tail_after_a_comma_or_without_qquad():
    for row in (
        r"  & x_{e} \le u , \forall e \in \mathcal{E} \tag{cap} \\",
        r"  & x_{e} \le u \forall e \in \mathcal{E} \tag{cap} \\",
        r"  & x_{e} \le u \quad \forall e \in \mathcal{E} . \tag{cap} \\",
    ):
        r = _probe(_PROBE_OBJ, row)
        assert r.ok, (row, r.failures)
        (cap,) = r.formulation.constraints
        assert [(q.index, q.over) for q in cap.quantifiers] == [("e", "E")]
        assert cap.comparator == "le"


def test_bare_and_mathit_families_bind_in_quantifiers_and_binders():
    r = _probe(
        r"  \min\quad & \sum_{e \in E} c \cdot x_{e} \tag{cost} \\",
        r"  & x_{e} \le u \qquad \forall e \in \mathit{E} \tag{cap} \\",
    )
    assert r.ok, r.failures
    assert r.formulation.objective.terms[0].operator_over == ("E",)
    assert r.formulation.constraints[0].quantifiers[0].over == "E"


def test_several_letters_over_one_family_expand():
    r = _probe(_PROBE_OBJ, r"  & x_{e} \le x_{f} \forall e, f \in \mathcal{E} \tag{cap} \\")
    assert r.ok, r.failures
    assert [q.index for q in r.formulation.constraints[0].quantifiers] == ["e", "f"]


def test_tuple_range_and_dangling_restriction_are_widened_and_recorded():
    # The model binds one letter over one family. A tuple, a range and a
    # restriction against a letter the row never binds are widened to the
    # family the declared shapes give the letter, by the row_widened rule only:
    # the provenance tells an exact row from a widened one.
    rows = (
        r"  & x_{e} \le u \forall (e, f) \in \mathcal{E} \tag{cap} \\",
        r"  & x_{e} \le u \forall e = 1 , \ldots , n \tag{cap} \\",
        r"  & x_{e} \le u \forall e \in \mathcal{E} : e \ne f \tag{cap} \\",
    )
    for row in rows:
        r = _probe(_PROBE_OBJ, row)
        assert r.ok, (row, r.failures)
        (q,) = r.formulation.constraints[0].quantifiers
        assert (q.index, q.over, q.restriction) == ("e", "E", "none"), row
        fired = {rw.rule for rw in r.provenance.rewrites}
        assert "row_widened" in fired and "row_exact" not in fired, (row, fired)
    r = _probe(r"  \min\quad & \sum_{e = 1}^{n} c \cdot x_{e} \tag{cost} \\")
    assert r.ok, r.failures
    assert r.formulation.objective.terms[0].operator_over == ("E",)
    assert "row_widened" in {rw.rule for rw in r.provenance.rewrites}


def test_trailing_punctuation_is_typography_not_algebra():
    r = _probe(
        r"  \min\quad & \sum_{e \in \mathcal{E}} c \cdot x_{e} , \tag{cost} \\",
        r"  & x_{e} \le u ; \tag{cap} \\",
        r"  & l \le x_{e} . \tag{lo} \\",
    )
    assert r.ok, r.failures
    assert [c.name for c in r.formulation.constraints] == ["cap", "lo"]


def test_text_wrapped_letters_in_scripts_are_indices():
    row, fired = _norm(r"t_{\text{i}}^{\mathit{arr}} = t_{\mathrm{i}} \forall i \in \mathcal{I}")
    assert row.startswith(r"t_arr_{i} = t_{i}")
    assert "text_ident_script" in fired


def test_declared_juxtaposition_gets_cdot_with_the_coefficient_first():
    row, fired = _norm(
        r"B_{u} w_{u} + w_{u} B_{u} + 2 B_{u} w_{u} + q_{u} w_{u} \forall u \in \mathcal{T}"
    )
    assert row.startswith(
        r"B_{u} \cdot w_{u} + B_{u} \cdot w_{u} + 2 B_{u} \cdot w_{u} + q_{u} w_{u}"
    )
    assert "declared_product" in fired
    # inside a binder group two names are never a product
    row, _ = _norm(r"\sum_{u \in T, B \in T} w_{u} \forall u \in \mathcal{T}")
    assert row.startswith(r"\sum_{u \in T, B \in T} w_{u}")


def test_restricted_sets_are_widened_and_recorded():
    r = _probe(
        r"  \min\quad & \sum_{e \in \mathcal{E}_{j}} c \cdot x_{e} \tag{cost} \\",
        r"  & x_{e} \le u \forall e \in \mathcal{E}^{+} \tag{cap} \\",
    )
    assert r.ok, r.failures
    assert r.formulation.objective.terms[0].operator_over == ("E",)
    assert r.formulation.constraints[0].quantifiers[0].over == "E"
    widened = [rw for rw in r.provenance.rewrites if rw.rule == "restricted_set_widen"]
    assert [w.before for w in widened] == [r"\in \mathcal{E}_{j}", r"\in \mathcal{E}^{+}"]


def test_greek_index_letters_and_colon_predicates_in_quantifiers():
    r = _probe(
        _PROBE_OBJ,
        r"  & x_{e} \le u \forall \mathit{delta} \in \mathcal{E}, e \in \mathcal{E}"
        r" : \mathit{delta} \ne e \tag{cap} \\",
    )
    assert r.ok, r.failures
    q, _e = r.formulation.constraints[0].quantifiers
    assert (q.index, q.over, q.restriction, q.restriction_other) == ("delta", "E", "ne_other", "e")


def test_equality_and_long_chains_split_into_consecutive_rows():
    r = _probe(
        _PROBE_OBJ,
        r"  & l \le x_{e} \le u \le b_{j} \forall e \in \mathcal{E}, j \in \mathcal{J} \tag{cap} \\",
        r"  & x_{e} = l = u \forall e \in \mathcal{E} \tag{fix} \\",
    )
    assert r.ok, r.failures
    names = [c.name for c in r.formulation.constraints]
    assert names == ["cap_1", "cap_2", "cap_3", "fix_1", "fix_2"]
    assert {c.comparator for c in r.formulation.constraints[:3]} == {"le"}
    assert {c.comparator for c in r.formulation.constraints[3:]} == {"eq"}
    r = _probe(_PROBE_OBJ, r"  & l = x_{e} \le u \forall e \in \mathcal{E} \tag{cap} \\")
    assert r.ok, r.failures
    assert [c.comparator for c in r.formulation.constraints] == ["eq", "le"]


def test_interval_membership_is_the_pair_of_bounds():
    r = _probe(
        _PROBE_OBJ,
        r"  & x_{e} \in \left[l , u\right] \forall e \in \mathcal{E} \tag{box} \\",
    )
    assert r.ok, r.failures
    lo, up = r.formulation.constraints
    assert (lo.name, up.name) == ("box_lo", "box_up")
    assert lo.lhs[0].ref == "l" and up.rhs[0].ref == "u"


# ---------------------------------------------------------------------------
# rewrite-2026.09.3: implicit quantifiers, membership tails, wrappers, set algebra
# ---------------------------------------------------------------------------

_SHAPE_HEADER = """%@ meta id=shp family=milp schema=0.1.0
%@ name :: Shapes
%@ index I ordered=0 cyclic=0 :: items
%@ index K ordered=1 cyclic=0 :: periods
%@ index H ordered=0 cyclic=0 :: hubs
%@ param c shape=I kind=vector domain=- :: cost
%@ param T shape=- kind=scalar domain=- :: horizon
%@ param a_bar shape=I,K kind=matrix domain=- :: bound
%@ var x shape=I,K domain=binary role=primary drole=- lo=- hi=- :: choice
%@ var u shape=H domain=continuous role=primary drole=- lo=- hi=- :: use
%@ obj sense=min name=objective combination=sum :: cost
"""
_SHAPE_OBJ = (
    r"  \min\quad & \sum_{i \in \mathcal{I}, k \in \mathcal{K}} c_{i} \cdot x_{i, k} \tag{obj} \\"
)


def _shaped(*rows: str) -> IngestionResult:
    doc = _SHAPE_HEADER + "\\begin{align}\n" + "\n".join([_SHAPE_OBJ, *rows]) + "\n\\end{align}\n"
    return ingest_latex(doc, source="shaped.tex")


def _quants(r: IngestionResult, name: str) -> list[tuple[str, str]]:
    (c,) = [c for c in r.formulation.constraints if c.name == name]
    return [(q.index, q.over) for q in c.quantifiers]


def test_rows_without_quantifier_bind_free_letters_from_declared_shapes():
    r = _shaped(
        r"  & x_{i, k} \le a_bar_{i, k} \tag{r1} \\",
        r"  & \sum_{i \in \mathcal{I}} x_{i, k} \le T \tag{r2} \\",
        r"  & x_{i, k + 1} \le T , i \in I , k \in K \tag{r3} \\",
        r"  & u_{h} \ge x_{i, k} \forall h, i \in \mathcal{I}, k \tag{r4} \\",
    )
    assert r.ok, r.failures
    assert _quants(r, "r1") == [("i", "I"), ("k", "K")]
    assert _quants(r, "r2") == [("k", "K")]  # i is bound by the sum, only k is free
    assert _quants(r, "r3") == [("i", "I"), ("k", "K")]  # membership tail without \forall
    assert _quants(r, "r4") == [("h", "H"), ("i", "I"), ("k", "K")]  # lone letters get their family
    fired = {rw.rule for rw in r.provenance.rewrites}
    assert {"implicit_quantifier", "forall_lone_letters"} <= fired


def test_a_letter_with_two_slot_families_is_left_to_the_rule_for_free_letters():
    # k sits in x's second position (family K) and in c's first (family I):
    # the implicit quantifier declines the row. free_letter_bound takes it up
    # (tests/test_free_letters.py): the objective binds k over K, which settles k.
    r = _shaped(r"  & x_{i, k} \le c_{k} \tag{bad} \\")
    assert r.ok and _quants(r, "bad") == [("i", "I"), ("k", "K")]
    fired = {rw.rule for rw in r.provenance.rewrites}
    assert "implicit_quantifier" not in fired and "free_letter_bound" in fired


def test_wrappers_bold_sets_text_symbols_and_set_algebra_are_normalized():
    r = _shaped(
        r"  & \begin{matrix} x_{i, k} \le \left(\bar{a}\right)_{i k} \end{matrix} \forall i \in \mathbf{\mathcal{I}}, k \in \mathbf{K} \tag{r1} \\",
        r"  & \text{u}_{h} \le T \forall \text{h} \in \text{H} \backslash \left\{h_{0}\right\} \tag{r2} \\",
        r"  & u_{h} \le T \forall h \in H \left(k\right), k \in \mathcal{K} \cap \mathcal{K}_{h} \tag{r3} \\",
    )
    assert r.ok, r.failures
    assert _quants(r, "r1") == [("i", "I"), ("k", "K")]
    assert _quants(r, "r2") == [("h", "H")]
    assert _quants(r, "r3") == [("h", "H"), ("k", "K")]
    widened = [rw.before for rw in r.provenance.rewrites if rw.rule == "restricted_set_widen"]
    assert len(widened) == 3
    fired = {rw.rule for rw in r.provenance.rewrites}
    assert {
        "env_wrapper_strip",
        "mathbf_set_unwrap",
        "text_ident_symbol",
        "paren_symbol_unwrap",
    } <= fired


def test_set_union_is_not_widened():
    r = _shaped(r"  & u_{h} \le T \forall h \in \mathcal{H} \cup \mathcal{K} \tag{r} \\")
    assert not r.ok and "not understood" in r.failures[0].message


def test_strict_inequalities_relax_only_in_the_algebra():
    r = _shaped(
        r"  & 0 < \sum_{i \in \mathcal{I}} x_{i, k} - T \tag{r1} \\",
        r"  & x_{i, k} \le x_{j, k} \forall i \in \mathcal{I}, j \in \mathcal{I}, k \in \mathcal{K} : i < j \tag{r2} \\",
    )
    assert r.ok, r.failures
    (r1,) = [c for c in r.formulation.constraints if c.name == "r1"]
    assert r1.comparator == "le"
    (r2,) = [c for c in r.formulation.constraints if c.name == "r2"]
    assert (r2.quantifiers[0].restriction, r2.quantifiers[0].restriction_other) == ("lt_other", "j")
    relaxed = [rw for rw in r.provenance.rewrites if rw.rule == "strict_relaxed"]
    assert len(relaxed) == 1


def test_bare_binder_letters_and_set_algebra_inside_binder_groups():
    r = _shaped(
        r"  & \sum_{i} x_{i, k} \le T \forall k \in \mathcal{K} \tag{r1} \\",
        r"  & \sum_{i \in \mathcal{I} \cap \mathcal{I}_{k}^{p}} x_{i, k} \le T \forall k \in \mathcal{K} \tag{r2} \\",
    )
    assert r.ok, r.failures
    (r1,) = [c for c in r.formulation.constraints if c.name == "r1"]
    assert r1.lhs[0].operator_over == ("I",)
    (r2,) = [c for c in r.formulation.constraints if c.name == "r2"]
    assert r2.lhs[0].operator_over == ("I",)
    # an intersection with the whole family is widened as before (ADR-0018 point 22)
    assert r2.lhs[0].coefficient == 1.0
    fired = {rw.rule for rw in r.provenance.rewrites}
    assert {"bigop_lone_binder", "restricted_set_widen"} <= fired


def test_parameter_distributes_over_a_parenthesised_sum_exactly():
    r = _shaped(
        r"  & u_{h} \le T \left(1 - x_{i, k}\right) \forall h \in \mathcal{H}, i \in \mathcal{I}, k \in \mathcal{K} \tag{r1} \\",
        r"  & u_{h} \ge c_{i} \left(x_{i, k} + 2\right) \forall h \in \mathcal{H}, i \in \mathcal{I}, k \in \mathcal{K} \tag{r2} \\",
    )
    assert r.ok, r.failures
    (r1,) = [c for c in r.formulation.constraints if c.name == "r1"]
    assert [(t.ref, t.coefficient, t.sign) for t in r1.rhs] == [("T", 1, 1), ("x", "T", -1)]
    (r2,) = [c for c in r.formulation.constraints if c.name == "r2"]
    assert [(t.ref, t.coefficient) for t in r2.rhs] == [("x", "c"), ("c", 2)]
    assert "distribute_param" in {rw.rule for rw in r.provenance.rewrites}


def test_products_are_not_inserted_inside_quantifier_tails():
    row, fired = _norm(r"x_{i} \le u \forall i \in \mathcal{I} : B u \ne w")
    assert row.endswith(r"\forall i \in \mathcal{I} : B u \ne w")
    assert "declared_product" not in fired


def test_a_sign_above_a_symbol_is_part_of_its_name():
    # a left arrow is the other direction of the same letter, a dot a derivative
    text, _ = normalize_latex(
        r"\overset{\leftarrow}{S}_{k} + \overset{\rightarrow}{S}_{k} + \overset{˜}{d}",
        source="d.tex",
    )
    assert text == "S_lvec_{k} + S_vec_{k} + d_tilde"
    # a sign the table does not know stays: the row is refused, not read as x
    text, prov = normalize_latex(r"\overset{⌢}{x} + \overset{0}{y}", source="d.tex")
    assert text == r"\overset{⌢}{x} + \overset{0}{y}"
    assert "overset_base" not in {r.rule for r in prov.rewrites}
    # an annotation in words, and anything above a relation, is dropped
    text, _ = normalize_latex(r"a \overset{(3)}{\leq} b \overset{def}{=} c", source="d.tex")
    assert r"\overset" not in text


def test_bound_letters_reads_every_binder_form():
    from mp2graph.mining.ingest.latex_normalizer import bound_letters

    body = (
        r"\sum_{i \in I} x_{i} + \sum_{k = 1}^{n} y_{k} \le 1 \forall \left(a , b\right) \in E , "
        r"T \in \mathcal{T} , z_{s + 1}"
    )
    assert bound_letters(body) >= {"i", "k", "a", "b", "T", "s"}


# ---------------------------------------------------------------------------
# rewrite-2026.12.0: a product set as one \mathit run (lab ADR-0029)
# ---------------------------------------------------------------------------

_GLUED_HEADER = """%@ meta id=glued family=milp schema=0.1.0
%@ name :: Glued product probe
%@ index S ordered=0 cyclic=0 :: Stations.
%@ index T ordered=0 cyclic=0 :: Trains.
%@ param M shape=- kind=big_m domain=- :: Big M.
%@ param h shape=- kind=scalar domain=- :: Headway.
%@ param c shape=S kind=vector domain=- :: Cost.
%@ var D shape=S domain=non_negative role=primary drole=- lo=- hi=- :: Dwell.
%@ var Y shape=S,T domain=binary role=primary drole=- lo=- hi=- :: Order.
%@ obj sense=min name=cost combination=sum :: Minimize.
%@ con r kind=linear domain=- indicator=- :: Row.
%@ letter s over=S :: index letter
%@ letter t over=T :: index letter
"""


def _glued(row: str, extra_header: str = "") -> IngestionResult:
    doc = (
        _GLUED_HEADER
        + extra_header
        + "\\begin{align}\n  \\min\\quad & \\sum_{s \\in \\mathcal{S}} D_{s} \\tag{cost} \\\\\n"
        + "  & "
        + row
        + " \\tag{r} \\\\\n\\end{align}\n"
    )
    return ingest_latex(doc, source="glued.tex")


def test_parameter_and_variable_set_as_one_run_are_a_product():
    # Publisher markup sets "M Y" in one <mi>: \mathit{MY}. Read as one name the
    # row would lose its variable; the run names nothing, so it is the product.
    r = _glued(
        r"D_{s} + \mathit{MY}_{\mathit{st}} \geq h \forall s \in \mathcal{S}, \forall t \in \mathcal{T}"
    )
    assert r.ok, r.failures
    (row,) = r.formulation.constraints
    assert [(t.ref, t.coefficient, [b.expr for b in t.bindings]) for t in row.lhs] == [
        ("D", 1, ["s"]),
        ("Y", "M", ["s", "t"]),
    ]
    assert "glued_product" in {rw.rule for rw in r.provenance.rewrites}


def test_a_declared_run_is_a_name_and_is_left_alone():
    declared = "%@ param MY shape=S,T kind=matrix domain=- :: A table.\n"
    r = _glued(
        r"D_{s} + \mathit{MY}_{\mathit{st}} \geq h \forall s \in \mathcal{S}, \forall t \in \mathcal{T}",
        declared,
    )
    assert r.ok, r.failures
    assert "glued_product" not in {rw.rule for rw in r.provenance.rewrites}
    (row,) = r.formulation.constraints
    assert [t.ref for t in row.lhs] == ["D", "MY"]


def test_a_run_that_is_the_base_of_a_declared_variant_is_left_alone():
    variant = "%@ param MY_max shape=- kind=scalar domain=- :: A bound.\n"
    r = _glued(r"D_{s} + \mathit{MY}_{\mathit{max}} \geq h \forall s \in \mathcal{S}", variant)
    assert "glued_product" not in {rw.rule for rw in r.provenance.rewrites}


def _glued_fired(row: str, extra_header: str = "") -> bool:
    doc = (
        _GLUED_HEADER
        + extra_header
        + "\\begin{align}\n  & "
        + row
        + " \\tag{r} \\\\\n\\end{align}\n"
    )
    _text, prov = normalize_latex(doc, source="glued.tex")
    return "glued_product" in {rw.rule for rw in prov.rewrites}


def test_a_run_is_split_only_into_a_scalar_parameter_and_a_variable():
    # c is a shaped parameter, h and M are both parameters, D is a variable:
    # none of these runs is the idiom, and the parser refuses them by name
    for row in (
        r"\mathit{cD}_{s} \geq h \forall s \in \mathcal{S}",
        r"D_{s} + \mathit{hM} \geq h \forall s \in \mathcal{S}",
        r"\mathit{DY}_{\mathit{st}} \geq h \forall s \in \mathcal{S}, \forall t \in \mathcal{T}",
    ):
        assert not _glued_fired(row), row
        assert not _glued(row).ok, row


def test_a_run_inside_a_script_or_a_quantifier_tail_is_not_a_product():
    assert not _glued_fired(r"D_{\mathit{MY}} \geq h")
    assert not _glued_fired(r"D_{s} \geq h \forall s \in \mathcal{S} : \mathit{MY} \ne h")
    assert _glued_fired(r"D_{s} + \mathit{MY}_{\mathit{st}} \geq h \forall s \in \mathcal{S}")


def test_a_bare_run_of_a_parameter_and_a_variable_is_a_product_too():
    # a row written by hand has no \mathit: Mx_{t, r} is M times x_{t, r}
    r = _glued(r"D_{s} + MY_{s, t} \geq h \forall s \in \mathcal{S}, \forall t \in \mathcal{T}")
    assert r.ok, r.failures
    (row,) = r.formulation.constraints
    assert [(t.ref, t.coefficient) for t in row.lhs] == [("D", 1), ("Y", "M")]
    # words in a tail, names in scripts and commands are not runs of the algebra
    assert not _glued_fired(r"D_{s} \geq h \forall s \in MY")
    assert not _glued_fired(r"\sum_{s \in MY} D_{s} \geq h")
    assert not _glued_fired(r"D_{s} \geq h \text{MY}")


def test_a_primed_symbol_is_never_split_into_a_product():
    # W' is spelled Wp by the prime rule; with a variable p declared the run
    # "Wp" would look like W times p. The product rule only sees source runs.
    extra = (
        "%@ param W shape=- kind=scalar domain=- :: Width.\n"
        "%@ var p shape=S domain=integer role=primary drole=- lo=- hi=- :: Periodicity.\n"
    )
    assert not _glued_fired(r"D_{s} + W^{'} \geq h \forall s \in \mathcal{S}", extra)
    assert not _glued_fired(r"D_{s} + W' \geq h \forall s \in \mathcal{S}", extra)
    # a caller may have folded the prime already: the run Wp is still W'
    assert not _glued_fired(r"D_{s} + Wp \geq h \forall s \in \mathcal{S}", extra)
    assert not _glued_fired(r"D_{s} + \mathit{Wp}_{s} \geq h \forall s \in \mathcal{S}", extra)


def test_a_greek_letter_is_never_split_into_a_product():
    extra = (
        "%@ param p shape=- kind=scalar domain=- :: Price.\n"
        "%@ var i shape=S domain=integer role=primary drole=- lo=- hi=- :: Count.\n"
    )
    assert not _glued_fired(r"D_{s} + \mathit{pi}_{s} \geq h \forall s \in \mathcal{S}", extra)
