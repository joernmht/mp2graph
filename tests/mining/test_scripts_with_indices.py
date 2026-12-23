"""Scripts in which an index and a label stand together (ADR-0018, point 39).

An index that a row binds must not end up in the name of a symbol: the row
would then say the same thing for every value of the index.
"""

from __future__ import annotations

import pytest

from mp2graph.mining.ingest import normalize_latex

_FAMILIES = ("I", "J", "K", "S", "T")
_HEADER = (
    "%@ problem scripts\n"
    + "".join(f"%@ index {f} ordered=0 cyclic=0 :: {f}\n" for f in _FAMILIES)
    + "%@ var y shape=I domain=continuous role=primary drole=- lo=- hi=- :: Flow.\n"
)


def _norm(row: str, extra: str = "") -> str:
    doc = _HEADER + extra + "\\begin{align}\n  & " + row + " \\tag{r} \\\\\n\\end{align}\n"
    text, _ = normalize_latex(doc, source="scripts.tex")
    body = text.split("\\begin{align}", 1)[1].split(" \\tag{r}", 1)[0].strip(" &\n")
    return body.split("\\qquad")[0].split("\\forall")[0].strip().replace(" , ", ", ")


@pytest.mark.parametrize(
    ("printed", "read"),
    [
        (r"u_{i}^{k , z}", "u_z_{i, k}"),
        (r"u_{i}^{\text{max} , k}", "u_max_{i, k}"),
        (r"z_{i}^{k , 0}", "z_0_{i, k}"),
        (r"b_{i}^{k , +}", "b_plus_{i, k}"),
        (r"w^{k , L}", "w_L_{k}"),
        (r"p_{i}^{k , t}", "p_{i, k, t}"),  # two indices, no label
        (r"p_{i}^{a , b}", "p_a_b_{i}"),  # two labels, no index
    ],
)
def test_an_index_next_to_a_label_joins_the_subscript(printed: str, read: str) -> None:
    tail = r" \geq y_{i} \forall i \in \mathcal{I}, k \in \mathcal{K}, t \in \mathcal{T}"
    assert _norm(printed + tail).startswith(read + " ")


def test_a_run_next_to_a_label_is_a_word_unless_the_row_binds_it() -> None:
    letters = "".join(f"%@ letter {x} over=K\n" for x in "mox")
    assert _norm(r"z_{i}^{m o x , 1} \geq y_{i} \forall i \in \mathcal{I}", letters).startswith(
        "z_mox_1_{i}"
    )


def test_a_letter_and_its_primed_form_are_two_indices() -> None:
    tail = r" \geq 0 \forall i \in \mathcal{I}, t \in \mathcal{T}, t^{'} \in \mathcal{T}"
    assert _norm(r"g_{\mathit{tt}^{'}}" + tail).startswith("g_{t, tp}")
    assert _norm(r"a_{\mathit{tt}^{'}}^{i}" + tail).startswith("a_{t, tp, i}")


@pytest.mark.parametrize(
    ("printed", "read"),
    [
        # the row binds j and uses it nowhere else
        (r"\sum_{j \in \mathcal{J}} p_{q j} = 1", "p_{q, j}"),
        (r"\sum_{j \in \mathcal{J}} p_{\mathit{qj}} = 1", "p_{q, j}"),
        # capitals are a label
        (r"\sum_{j \in \mathcal{J}} p_{Q j} = 1", "p_Q_{j}"),
        (r"\sum_{j \in \mathcal{J}} p_{Q R j} = 1", "p_QR_{j}"),
        # looks like a word, but the row binds two of its letters and uses one only here
        (r"y_{i} \geq u_{l i m} \forall i \in \mathcal{I}, m \in \mathcal{K}", "u_{l, i, m}"),
        # another letter in the same place of the same symbol: a label
        (r"\sum_{j \in \mathcal{J}} p_{q j} = \sum_{j \in \mathcal{J}} p_{r j}", "p_q_{j}"),
    ],
)
def test_a_run_that_hides_an_index_is_no_word(printed: str, read: str) -> None:
    assert read in _norm(printed)


@pytest.mark.parametrize(
    ("printed", "read"),
    [
        # j has a use of its own
        (r"\sum_{j \in \mathcal{J}} p_{q j} \cdot x_{j} = 1", "p_qj"),
        # two unknown small letters, a letter that repeats, a known label
        (r"y_{i} \geq u_{\mathit{vom}} \forall i \in \mathcal{I}, m \in \mathcal{K}", "u_vom"),
        (r"y_{i} \geq u_{\mathit{jjq}} \forall i \in \mathcal{I}, j \in \mathcal{J}", "u_jjq"),
        (r"y_{i} \geq u_{\mathit{min}} \forall i \in \mathcal{I}, m \in \mathcal{K}", "u_min"),
        # a printed sign is no word with letters in it
        (r"u^{-} \geq 0 \forall i \in \mathcal{I}", "u_minus"),
    ],
)
def test_words_stay_words(printed: str, read: str) -> None:
    text = _norm(printed)
    assert read in text and read + "_" not in text


def test_no_index_stands_twice_on_one_symbol() -> None:
    letters = "%@ letter n over=S\n%@ letter u over=S\n"
    tail = r" \forall i \in \mathcal{I}, k \in \mathcal{K}"
    # n is an index of the paper, but G_{i, k}^{in} is what goes in
    row = _norm(r"G_{i , k}^{\mathit{in}} \geq h_{k}^{\mathit{in}}" + tail, letters)
    assert row.startswith("G_in_{i, k}") and "h_in_{k}" in row
    # the row binds both letters, and both stand below already
    both = _norm(
        r"G_{i , n}^{\mathit{in}} \geq 0 \forall i \in \mathcal{I}, n \in \mathcal{S}", letters
    )
    assert both.startswith("G_in_{i, n}")
    # k^{'} above k is a second index
    pair = _norm(r"q_{k}^{k^{'}} \geq 0 \forall k \in \mathcal{K}, k^{'} \in \mathcal{K}", letters)
    assert pair.startswith("q_{k, kp}")


def test_a_letter_where_the_symbol_carries_words_is_a_label() -> None:
    header = "%@ letter k over=K\n%@ param L_max_lo shape=I kind=vector domain=- :: Limit.\n"
    free = _norm(r"y_{i} \leq L_{i}^{\max , k} \forall i \in \mathcal{I}", header)
    assert "L_max_k_{i}" in free
    # the row binds the letter: an index
    bound = _norm(
        r"y_{i} \leq L_{i}^{\max , k} \forall i \in \mathcal{I}, k \in \mathcal{K}", header
    )
    assert "L_max_{i, k}" in bound
    # the row says something about the letter: the word is one of its values
    said = _norm(r"y_{i} \leq L_{i}^{\max , k} , k = lo , i \in \mathcal{I}", header)
    assert "L_max_{i, k}" in said
    # no word in that place: an index the row leaves free
    assert "L_max_{i, k}" in _norm(
        r"y_{i} \leq L_{i}^{\max , k} \forall i \in \mathcal{I}", "%@ letter k over=K\n"
    )


def test_reading_twice_changes_nothing() -> None:
    rows = (
        r"u_{i}^{k , z} \geq 0 \forall i \in \mathcal{I}, k \in \mathcal{K}",
        r"\sum_{j \in \mathcal{J}} p_{Q j} = 1",
        r"g_{\mathit{tt}^{'}} \geq 0 \forall t \in \mathcal{T}, t^{'} \in \mathcal{T}",
    )
    for row in rows:
        doc = _HEADER + "\\begin{align}\n  & " + row + " \\tag{r} \\\\\n\\end{align}\n"
        once, _ = normalize_latex(doc, source="a")
        assert normalize_latex(once, source="a")[0] == once


@pytest.mark.parametrize(
    ("printed", "read"),
    [
        # a set without an index of the row
        (
            r"z_{k} = \sum_{k^{'} \in K \backslash \left\{k\right\}} x_{k^{'}} \forall k \in K",
            r", kp \neq k} x_{kp}",
        ),
        (
            r"z_{k} = \sum_{k^{'} \in K \setminus \{k\}} x_{k^{'}} \forall k \in K",
            r", kp \neq k} x_{kp}",
        ),
        # the same with an open bar for "such that"
        (
            r"z_{k} = \sum_{k^{'} \in K \left|\right. k^{'} \neq k} x_{k^{'}} \forall k \in K",
            r", kp \neq k} x_{kp}",
        ),
    ],
)
def test_a_sum_leaves_out_the_index_of_the_row(printed: str, read: str) -> None:
    header = (
        "%@ var x shape=K domain=binary role=primary drole=- lo=- hi=- :: Choice.\n"
        "%@ var z shape=K domain=binary role=primary drole=- lo=- hi=- :: Other.\n"
    )
    assert read in _norm(printed, header)


def test_a_quantifier_leaves_out_an_index() -> None:
    doc = (
        _HEADER
        + "%@ var x shape=J,J domain=binary role=primary drole=- lo=- hi=- :: Order.\n"
        + "\\begin{align}\n  & x_{i , j} + x_{j , i} \\leq 1 \\forall i \\in J , "
        + "j \\in J \\backslash \\left\\{i\\right\\} \\tag{r} \\\\\n\\end{align}\n"
    )
    text, _ = normalize_latex(doc, source="a")
    assert r"j \neq i" in text and "backslash" not in text


def test_a_fixed_element_is_no_index() -> None:
    # o (a depot) and 1 are bound by nothing: the set stays a restriction
    header = "%@ var x shape=I,I domain=binary role=primary drole=- lo=- hi=- :: Arc.\n"
    for out in ("o", "1"):
        row = rf"\sum_{{j \in I \setminus \{{{out}\}}}} x_{{i , j}} = 1 \forall i \in I"
        text = _norm(row, header)
        assert r"\neq" not in text and "minus" in text
    # the exception belongs to both letters of a list: not read as one of j
    listed = _norm(
        r"\sum_{i , j \in I \setminus \{k\}} x_{i , j} \leq y_{k} \forall k \in I", header
    )
    assert r"\neq" not in listed
