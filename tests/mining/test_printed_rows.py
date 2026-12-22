"""Printed forms of rows and what the reader makes of them (ADR-0018 points 22 and 27 to 38).

Every row is synthetic (invented symbols and sets). A case states the row as a publisher
prints it, the canonical row it becomes, and whether the reading is exact, widened (recorded
as such) or left to the canonical parser as it stands."""

from __future__ import annotations

import pytest

from mp2graph.mining.ingest import IngestionResult, ingest_latex, normalize_latex

_HEADER = """%@ meta id=t family=milp schema=0.1.0
%@ name :: printed rows
%@ index I ordered=0 cyclic=0 :: trains
%@ index J ordered=0 cyclic=0 :: stations
%@ index T ordered=1 cyclic=0 :: periods
%@ index A ordered=0 cyclic=0 :: arcs
%@ letter i over=I :: train
%@ letter k over=I :: train
%@ letter j over=J :: station
%@ letter l over=J :: station
%@ letter t over=T :: period
%@ letter s over=T :: period
%@ letter a over=A :: arc
%@ param M shape=- kind=big_m domain=- :: large constant
%@ param H shape=- kind=scalar domain=- :: horizon
%@ param n shape=- kind=scalar domain=- :: a number
%@ param b shape=- kind=scalar domain=- :: a number
%@ param c shape=I kind=vector domain=- :: cost
%@ param r shape=I kind=vector domain=- :: release
%@ param o shape=J kind=vector domain=- :: a train of a station
%@ param d shape=I,J kind=matrix domain=- :: delay
%@ param h shape=I,I kind=matrix domain=- :: headway
%@ var x shape=I,J domain=binary role=primary drole=- lo=- hi=- :: x
%@ var g shape=I,I domain=binary role=primary drole=- lo=- hi=- :: g
%@ var y shape=I domain=continuous role=primary drole=- lo=- hi=- :: y
%@ var u shape=J domain=non_negative role=primary drole=- lo=- hi=- :: u
%@ var w shape=A domain=binary role=primary drole=- lo=- hi=- :: w
%@ var v shape=I,T domain=continuous role=primary drole=- lo=- hi=- :: v
%@ var z shape=- domain=continuous role=primary drole=- lo=- hi=- :: z
%@ obj sense=min name=objective combination=sum :: o
"""
_OBJ = r"  \min\quad & z \tag{objective} \\"


def _doc(row: str, extra: tuple[str, ...]) -> str:
    header = _HEADER.replace("%@ obj", "".join(f"%@ {line}\n" for line in extra) + "%@ obj")
    return "\n".join(
        [
            header + "\\begin{align}",
            _OBJ,
            rf"  & {row} \tag{{r}} \\",
            "\\end{align}",
            "",
        ]
    )


def _read(row: str, extra: tuple[str, ...]) -> tuple[IngestionResult, str, str]:
    """The result, the canonical text of the row and how the reader marks it."""
    doc = _doc(row, extra)
    text, prov = normalize_latex(doc, source="t.tex")
    line = next(ln for ln in text.splitlines() if "\\tag{r}" in ln)
    canonical = line.strip().removeprefix("& ").rsplit(" \\tag", 1)[0]
    rules = {rw.rule for rw in prov.rewrites}
    mark = next((m for m in ("widened", "exact") if f"row_{m}" in rules), "as printed")
    return ingest_latex(doc, source="t.tex"), canonical, mark


#: Letters of two sets, and symbols over one of them.
_LISTED = (
    "index P ordered=0 cyclic=0 :: parts",
    "index O ordered=0 cyclic=0 :: open parts",
    "letter p over=P :: part",
    "letter q over=O :: open part",
    "var e shape=O domain=continuous role=primary drole=- lo=- hi=- :: e",
    "var f shape=T domain=continuous role=primary drole=- lo=- hi=- :: f",
    "var m shape=O,O domain=binary role=primary drole=- lo=- hi=- :: m",
)
#: The second cost of a train, declared under its number.
_NUMBERED = (
    "var e shape=I domain=continuous role=primary drole=- lo=- hi=- :: e",
    "var e_2 shape=I domain=continuous role=primary drole=- lo=- hi=- :: e_2",
)
#: Cycles, and a decision taken for each.
_CYCLES = (
    "index C ordered=0 cyclic=0 :: cycles",
    "var q shape=C domain=integer role=primary drole=- lo=- hi=- :: q",
)
#: Two parts of a set that is declared nowhere as a whole.
_PARTS = (
    "index Q_hat ordered=0 cyclic=0 :: one part",
    "index Q_bar ordered=0 cyclic=0 :: the other part",
    "param e shape=Q_hat kind=vector domain=- :: e",
    "var f shape=Q_bar domain=continuous role=primary drole=- lo=- hi=- :: f",
)
_LABELLED = (
    "var e shape=A domain=continuous role=primary drole=- lo=- hi=- :: e",
    "var e_a shape=I domain=continuous role=primary drole=- lo=- hi=- :: e",
    "label e^a :: a label above the indices",
)

_READ = [
    # Lists, ranges and quantifiers as they are printed (point 27)
    pytest.param(
        r"x_{i , j} \leq 1 , i \in I , j = 1 , . . . , n",
        (),
        r"x_{i,j} \le 1 \qquad \forall i \in \mathcal{I},\; \forall j \in \mathcal{J}",
        "widened",
        id="dots_typed_one_by_one",
    ),
    pytest.param(
        r"\sum_{j = 1 \ldots n} x_{i , j} \leq 1 , \forall i \in I",
        (),
        r"\sum_{j \in \mathcal{J}} x_{i,j} \le 1 \qquad \forall i \in \mathcal{I}",
        "widened",
        id="a_range_without_its_commas",
    ),
    pytest.param(
        r"y_{i} \leq H \left(i = 1 , \ldots , n\right)",
        (),
        r"y_{i} \le H \qquad \forall i \in \mathcal{I}",
        "widened",
        id="a_tail_in_parentheses",
    ),
    pytest.param(
        r"y_{i} \leq H \text{ for all } i \in I",
        (),
        r"y_{i} \leq H \forall i \in I",
        "as printed",
        id="for_all_in_words",
    ),
    pytest.param(
        r"x_{i , j} \leq 1 , \forall i \in I a n d j \in J",
        (),
        r"x_{i,j} \le 1 \qquad \forall i \in \mathcal{I},\; \forall j \in \mathcal{J}",
        "exact",
        id="and_in_letters",
    ),
    pytest.param(
        r"v_{i , t^{+}} - v_{i , t} \leq H , \forall i \in I , t , t^{+} \in T",
        (),
        r"v_{i,t_plus} - v_{i,t} \le H \qquad \forall i \in \mathcal{I},\; \forall t \in \mathcal{T},\; \forall t_plus \in \mathcal{T}",
        "exact",
        id="a_letter_with_a_sign",
    ),
    pytest.param(
        r"y_{i} - y_{i '} \leq H , \forall i , i ' \in I",
        (),
        r"y_{i} - y_{ip} \le H \qquad \forall i \in \mathcal{I},\; \forall ip \in \mathcal{I}",
        "exact",
        id="a_prime_behind_a_gap",
    ),
    pytest.param(
        r"y_{i_{1}} - y_{i_{2}} \leq H , \forall i_{1} , i_{2} \in I",
        (),
        r"y_{i_1} - y_{i_2} \le H \qquad \forall i_1 \in \mathcal{I},\; \forall i_2 \in \mathcal{I}",
        "exact",
        id="letters_with_numbers",
    ),
    pytest.param(
        r"\sum_{i \to j \in A} x_{i , j} \leq 1",
        (),
        r"\sum_{i \in \mathcal{I}, j \in \mathcal{J}} \mathit{in\_A}_{i,j} \cdot x_{i,j} \le 1",
        "exact",
        id="an_arc_written_with_an_arrow",
    ),
    pytest.param(
        r"\sum_{\genfrac{}{}{0pt}{}{i \in I}{j \in J}} x_{i , j} \leq H",
        (),
        r"\sum_{i \in I , j \in J} x_{i , j} \leq H",
        "as printed",
        id="a_binder_on_two_lines",
    ),
    pytest.param(
        r"\sum_{k < i \in I} y_{k} \leq H , \forall i \in I",
        (),
        r"\sum_{k \in \mathcal{I}, k < i} y_{k} \le H \qquad \forall i \in \mathcal{I}",
        "widened",
        id="an_order_in_front_of_the_set",
    ),
    pytest.param(
        r"\sum_{s \in \left[1 , t\right]} v_{i , s} \leq H , \forall i \in I , t \in T",
        (),
        r"\sum_{s \in \mathcal{T}, s \leq t} v_{i,s} \le H \qquad \forall i \in \mathcal{I},\; \forall t \in \mathcal{T}",
        "widened",
        id="a_sum_over_an_interval",
    ),
    pytest.param(
        r"y_{i} - y_{k} \leq H , \forall \left(i , k\right) \in I^{2}",
        (),
        r"y_{i} - y_{k} \le H \qquad \forall i \in \mathcal{I},\; \forall k \in \mathcal{I}",
        "exact",
        id="a_tuple_over_a_power",
    ),
    pytest.param(
        r"x_{i , j} + x_{k , l} \leq 1 \left(i , j\right) , \left(k , l\right) \in A",
        (),
        r"x_{i,j} + x_{k,l} \le 1 \qquad \forall i \in \mathcal{I},\; \forall j \in \mathcal{J},\; \forall k \in \mathcal{I},\; \forall l \in \mathcal{J}",
        "widened",
        id="pairs_listed_behind_a_number",
    ),
    pytest.param(
        r"x_{i , j} + x_{k , l} \leq h_{i , k} \left(i , k\right) , \left(j , l\right) \in A",
        (),
        r"x_{i,j} + x_{k,l} \le h_{i,k} \qquad \forall i \in \mathcal{I},\; \forall k \in \mathcal{I},\; \forall j \in \mathcal{J},\; \forall l \in \mathcal{J}",
        "widened",
        id="pairs_listed_behind_a_symbol",
    ),
    pytest.param(
        r"y_{i} - y_{k} \leq H , \forall \left\{i , k\right\} \subseteq I",
        (),
        r"y_{i} - y_{k} \le H \qquad \forall i \in \mathcal{I},\; \forall k \in \mathcal{I},\; i \neq k",
        "exact",
        id="letters_of_a_set_are_different",
    ),
    pytest.param(
        r"y_{i} - y_{k} \geq H , \quad i \neq k",
        (),
        r"y_{i} - y_{k} \ge H \qquad \forall i \in \mathcal{I},\; \forall k \in \mathcal{I},\; i \neq k",
        "exact",
        id="letters_a_condition_compares",
    ),
    # Index letters and labels (point 28)
    pytest.param(
        r"\sum_{i \in I_{q}} x_{i , j} \leq 1 , j \in J , q \in Q",
        (
            "index Q ordered=0 cyclic=0 :: depots",
            "letter q over=Q :: depot",
        ),
        r"\sum_{i \in \mathcal{I}} \mathit{in\_I}_{i,q} \cdot x_{i,j} \le 1 \qquad \forall j \in \mathcal{J},\; \forall q \in \mathcal{Q}",
        "exact",
        id="set_names_in_a_list_of_memberships_are_no_letters",
    ),
    pytest.param(
        r"d_{i , min} \leq y_{i} \leq d_{i , max} , \forall i \in I",
        (
            "param d_min shape=I kind=vector domain=- :: d",
            "param d_max shape=I kind=vector domain=- :: d",
        ),
        r"\mathit{d\_min}_{i} \le y_{i} \le \mathit{d\_max}_{i} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_label_word_in_a_slot",
    ),
    pytest.param(
        r"x_{i , J} \leq 1 , \forall i \in I",
        (),
        r"x_{i,J} \le 1 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_capital_in_a_slot_is_the_last_element",
    ),
    pytest.param(
        r"y_{o_{j}} \leq M , \forall j \in J",
        (),
        r"y_{o_{j}} \le M \qquad \forall j \in \mathcal{J}",
        "exact",
        id="an_index_read_off_a_table",
    ),
    pytest.param(
        r"x_{i} \left(1\right) + z \leq 1 , \forall i \in I",
        (),
        r"x_{i,1} + z \le 1 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_number_in_brackets_is_an_element",
    ),
    pytest.param(
        r"\sum_{t r \in T R} f_{i , t r} \leq 1 , \forall i \in I",
        (
            "index TR ordered=0 cyclic=0 :: tracks",
            "index tr ordered=0 cyclic=0 :: track",
            "letter tr over=TR :: track",
            "run tr :: one name",
            "run TR :: one name",
            "var f shape=I,TR domain=binary role=primary drole=- lo=- hi=- :: f",
        ),
        r"\sum_{tr \in \mathcal{TR}} f_{i,tr} \le 1 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_run_recorded_as_one_letter",
    ),
    # Scripts (point 32)
    pytest.param(
        r"v_{i \left(t + 1\right)} \geq v_{i t} , \forall i \in I , t \in T",
        (),
        r"v_{i,t + 1} \ge v_{i,t} \qquad \forall i \in \mathcal{I},\; \forall t \in \mathcal{T}",
        "exact",
        id="an_offset_in_brackets_behind_a_letter",
    ),
    pytest.param(
        r"x_{i 1} \leq 1 , \forall i \in I",
        (),
        r"x_{i,1} \le 1 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_letter_and_a_digit_where_the_shape_has_both_places",
    ),
    pytest.param(
        r"y_{i} \geq c_{i}^{\text{lit}} , \forall i \in I",
        ("param c_lit shape=I kind=vector domain=- :: c",),
        r"y_{i} \ge \mathit{c\_lit}_{i} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_word_whose_letters_are_all_indices",
    ),
    pytest.param(
        r"p_{i}^{a} \leq p_{i}^{s} , \forall i \in I",
        (
            "var p_a shape=I domain=continuous role=primary drole=- lo=- hi=- :: p",
            "var p_s shape=I domain=continuous role=primary drole=- lo=- hi=- :: p",
            "label p_a",
            "label p_s",
        ),
        r"\mathit{p\_a}_{i} \le \mathit{p\_s}_{i} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="letters_recorded_as_labels",
    ),
    pytest.param(
        r"q_{i , j}^{a , t} \leq H , \forall i \in I , j \in J , t \in T",
        (
            "var q_a shape=I,J,T domain=continuous role=primary drole=- lo=- hi=- :: q",
            "label q_a",
        ),
        r"\mathit{q\_a}_{i,j,t} \le H \qquad \forall i \in \mathcal{I},\; \forall j \in \mathcal{J},\; \forall t \in \mathcal{T}",
        "exact",
        id="a_label_beside_an_index",
    ),
    pytest.param(
        r"u_{f_{i}^{t}} \leq M , \forall i \in I , t \in T",
        ("param f shape=I,T kind=matrix domain=- :: a station",),
        r"u_{f_{i, t}} \le M \qquad \forall i \in \mathcal{I},\; \forall t \in \mathcal{T}",
        "exact",
        id="a_script_inside_a_script",
    ),
    # Sums that are not over a whole set (points 22 and 29)
    pytest.param(
        r"\sum_{i \in \tilde{I}_{j}} x_{i , j} \leq 1 , \forall j \in J",
        (),
        r"\sum_{i \in \mathcal{I}} \mathit{in\_I\_tilde}_{i,j} \cdot x_{i,j} \le 1 \qquad \forall j \in \mathcal{J}",
        "exact",
        id="a_set_with_an_accent",
    ),
    pytest.param(
        r"\sum_{a \in A_{i}^{+}} w_{a} = \sum_{a \in A_{i}^{-}} w_{a} , \forall i \in I",
        (),
        r"\sum_{a \in \mathcal{A}} \mathit{in\_A\_plus}_{a,i} \cdot w_{a} = \sum_{a \in \mathcal{A}} \mathit{in\_A\_minus}_{a,i} \cdot w_{a} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="subsets_with_a_sign",
    ),
    pytest.param(
        r"\sum_{j : \left(i , j\right) \in A} x_{i , j} \leq 1 , \forall i \in I",
        (),
        r"\sum_{j \in \mathcal{J}} \mathit{in\_A}_{i,j} \cdot x_{i,j} \le 1 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="arcs_out_of_a_node",
    ),
    pytest.param(
        r"\sum_{k : \left(i , k\right) \in A} g_{i , k} - \sum_{k : \left(k , i\right) \in A} g_{k , i} = 0 , \forall i \in I",
        (),
        r"\sum_{k \in \mathcal{I}} \mathit{in\_A}_{i,k} \cdot g_{i,k} - \sum_{k \in \mathcal{I}} \mathit{in\_A}_{k,i} \cdot g_{k,i} = 0 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="arcs_out_and_in",
    ),
    pytest.param(
        r"\sum_{k : \left(i , k\right) \in A} g_{i , k} - \sum_{k : \left(k , i\right) \in A} g_{k , i} = 0",
        (),
        r"\sum_{k \in \mathcal{I}} \mathit{in\_A}_{i,k} \cdot g_{i,k} - \sum_{k \in \mathcal{I}} \mathit{in\_A}_{k,i} \cdot g_{k,i} = 0 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="arcs_out_and_in_without_a_tail",
    ),
    pytest.param(
        r"\sum_{k \in I} g_{i , k} - \sum_{k \in I} g_{k , i} = 0 , \forall i \in I",
        (),
        r"\sum_{k \in \mathcal{I}} g_{i,k} - \sum_{k \in \mathcal{I}} g_{k,i} = 0 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="both_orders_of_two_letters",
    ),
    pytest.param(
        r"\sum_{i \in I : c_{i} = r_{k}} g_{i , k} + \sum_{i \in I : c_{k} = r_{i}} g_{k , i} \leq 1 , \forall k \in I",
        (),
        r"\sum_{i \in \mathcal{I}} \mathit{in\_c\_eq\_r}_{i,k} \cdot g_{i,k} + \sum_{i \in \mathcal{I}} \mathit{in\_c\_eq\_r}_{k,i} \cdot g_{k,i} \le 1 \qquad \forall k \in \mathcal{I}",
        "exact",
        id="a_condition_on_data",
    ),
    pytest.param(
        r"\sum_{i \in I : j \in J_{i}} x_{i , j} = 1 , \forall j \in J",
        (),
        r"\sum_{i \in \mathcal{I}} \mathit{in\_J}_{j,i} \cdot x_{i,j} = 1 \qquad \forall j \in \mathcal{J}",
        "exact",
        id="a_condition_that_names_an_index_of_the_row",
    ),
    pytest.param(
        r"\sum_{i \in I : i \geq H + 1} x_{i , j} \leq 1 , \forall j \in J",
        (),
        r"\sum_{i \in \mathcal{I}} \mathit{in\_ge\_H\_plus\_1}_{i} \cdot x_{i,j} \le 1 \qquad \forall j \in \mathcal{J}",
        "exact",
        id="a_bound_on_a_summed_letter",
    ),
    pytest.param(
        r"\sum_{k \in I : k > i} g_{i , k} \leq 1 , \forall i \in I",
        (),
        r"\sum_{k \in \mathcal{I}, k > i} g_{i,k} \le 1 \qquad \forall i \in \mathcal{I}",
        "widened",
        id="an_ordered_sum",
    ),
    pytest.param(
        r"\sum_{k = 1 , i \neq k}^{n} g_{i , k} \leq 1 , \forall i \in I",
        (),
        r"\sum_{k \in \mathcal{I}, k \neq i} g_{i,k} \le 1 \qquad \forall i \in \mathcal{I}",
        "widened",
        id="a_range_and_a_condition",
    ),
    pytest.param(
        r"\sum_{i \in I : q_{i} = q} y_{i} \leq H , \forall q \in Q",
        (
            "param q shape=I kind=vector domain=- :: q",
            "index Q ordered=0 cyclic=0 :: Q",
            "letter q over=Q :: q",
        ),
        r"\sum_{i \in \mathcal{I}} \mathit{in\_q\_eq}_{i,q} \cdot y_{i} \le H"
        r" \qquad \forall q \in \mathcal{Q}",
        "exact",
        id="a_letter_and_a_symbol_of_one_name_in_a_condition",
    ),
    pytest.param(
        r"\sum_{i \in I_{t}} \sum_{j \in J_{t}} x_{i , j} \leq 1 , \forall t \in T",
        (),
        r"\sum_{i \in \mathcal{I}, j \in \mathcal{J}} \mathit{in\_I\_x\_in\_J}_{i,t,j} \cdot x_{i,j} \le 1 \qquad \forall t \in \mathcal{T}",
        "exact",
        id="two_restrictions_in_one_sum",
    ),
    pytest.param(
        r"y_{i} - y_{k} \leq h_{i , k} , \forall i \in I , k \in \Phi_{i}",
        ("index Phi ordered=0 cyclic=0 :: neighbours",),
        r"y_{i} - y_{k} \le h_{i,k} \qquad \forall i \in \mathcal{I},\; \forall k \in \mathcal{I}",
        "exact",
        id="neighbours_are_a_part_of_their_letters_set",
    ),
    pytest.param(
        r"\sum_{k \in \Phi_{i}} g_{i , k} \leq 1 , \forall i \in I",
        ("index Phi ordered=0 cyclic=0 :: neighbours",),
        r"\sum_{k \in \mathcal{I}} \mathit{in\_Phi\_ki\_on\_g}_{i,k} \cdot g_{i,k} \le 1 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="neighbours_in_a_sum",
    ),
    # Named pairs, nested sums and equations in a binder (points 33 and 34)
    pytest.param(
        r"\sum_{a = \left(i , j\right) \in A} w_{a} \leq H",
        (),
        r"\sum_{a \in \mathcal{A}} w_{a} \le H",
        "exact",
        id="a_named_arc",
    ),
    pytest.param(
        r"\sum_{a = \left(i , k\right) \in A} w_{a} \leq 1 , \forall i \in I",
        (),
        r"\sum_{a \in \mathcal{A}} \mathit{in\_eq}_{a,i} \cdot w_{a} \le 1 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_named_arc_out_of_a_node_of_the_row",
    ),
    pytest.param(
        r"\sum_{a = \left(i , j\right) \in A} x_{i , j} \leq H",
        (),
        r"\sum_{i \in \mathcal{I}, j \in \mathcal{J}} \mathit{in\_A}_{i,j} \cdot x_{i,j} \le H",
        "exact",
        id="a_named_arc_of_which_only_the_ends_are_used",
    ),
    pytest.param(
        r"\sum_{a = \left(i , k\right) \in A} \left(y_{i} - w_{a}\right) \leq H",
        (),
        r"\sum_{i \in \mathcal{I}, k \in \mathcal{I}} y_{i} - \sum_{a \in \mathcal{A}} w_{a} \le H",
        "widened",
        id="a_named_arc_and_an_end_in_different_terms",
    ),
    pytest.param(
        r"w_{a} \leq 1 , \forall a = \left(i , k\right) \in A",
        (),
        r"w_{a} \le 1 \qquad \forall a \in \mathcal{A}",
        "exact",
        id="a_named_arc_in_the_tail",
    ),
    pytest.param(
        r"\sum_{i \in I_{t}} \sum_{j \in J} x_{i , j} \leq 1 , \forall t \in T",
        (),
        r"\sum_{i \in \mathcal{I}, j \in \mathcal{J}} \mathit{in\_I}_{i,t} \cdot x_{i,j} \le 1 \qquad \forall t \in \mathcal{T}",
        "exact",
        id="a_restriction_of_the_outer_sum",
    ),
    pytest.param(
        r"\sum_{t \in T} \sum_{i \in I_{t}} x_{i , j} \leq 1 , \forall j \in J",
        (),
        r"\sum_{t \in \mathcal{T}, i \in \mathcal{I}} \mathit{in\_I}_{i,t} \cdot x_{i,j} \le 1 \qquad \forall j \in \mathcal{J}",
        "exact",
        id="a_restriction_by_the_letter_of_the_outer_sum",
    ),
    pytest.param(
        r"\sum_{k \in I , i \in I_{k}} g_{i , k} \leq 1 , \forall i \in I",
        (),
        r"\sum_{k \in \mathcal{I}} \mathit{in\_I}_{i,k} \cdot g_{i,k} \le 1 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_membership_of_the_index_of_the_row",
    ),
    pytest.param(
        r"\sum_{j \in J , i = o_{j}} x_{i , j} \leq H",
        (),
        r"\sum_{j \in \mathcal{J}, i \in \mathcal{I}} \mathit{in\_eq\_o}_{i,j} \cdot x_{i,j} \le H",
        "exact",
        id="an_equation_that_fixes_a_letter",
    ),
    pytest.param(
        r"\sum_{i \in I_{j} \cap I_{t}} x_{i , j} \leq 1 , \forall j \in J , t \in T",
        (),
        r"\sum_{i \in \mathcal{I}} \mathit{in\_I\_cap\_I}_{i,j,t} \cdot x_{i,j} \le 1 \qquad \forall j \in \mathcal{J},\; \forall t \in \mathcal{T}",
        "exact",
        id="two_parts_of_one_family_in_an_intersection",
    ),
    pytest.param(
        r"\sum_{i \in \bar{I} \cup \underline{I}} y_{i} \leq H",
        ("index I_bar ordered=0 cyclic=0 :: trains",),
        r"\sum_{i \in \mathcal{I}} y_{i} \le H",
        "widened",
        id="two_accents_of_one_family_in_a_union",
    ),
    pytest.param(
        r"y_{i} \leq H , \forall i \in \bar{I} \text{or} i \in \underline{I}",
        ("index I_bar ordered=0 cyclic=0 :: trains",),
        r"y_{i} \le H \qquad \forall i \in \mathcal{I}",
        "widened",
        id="two_accents_of_one_family_as_alternatives",
    ),
    pytest.param(
        r"\sum_{i \in I_{j}^{t u r n}} x_{i , j} \leq 1 , \forall j \in J",
        (),
        r"\sum_{i \in \mathcal{I}} \mathit{in\_I\_turn}_{i,j} \cdot x_{i,j} \le 1 \qquad \forall j \in \mathcal{J}",
        "exact",
        id="a_set_with_a_label_letter_by_letter",
    ),
    pytest.param(
        r"\sum_{a \in K^{+}} w_{a} - \sum_{a \in K^{-}} w_{a} \leq n",
        ("index K ordered=0 cyclic=0 :: cycles",),
        r"\sum_{a \in \mathcal{A}} \mathit{in\_K\_plus}_{a} \cdot w_{a} - \sum_{a \in \mathcal{A}} \mathit{in\_K\_minus}_{a} \cdot w_{a} \le n",
        "exact",
        id="signed_sets_under_the_name_of_another_family",
    ),
    # Data that is not printed as one symbol (point 30)
    pytest.param(
        r"M \left(1 - x_{i , j}\right) c_{i} \geq y_{i} , \forall i \in I , j \in J",
        (),
        r"M \cdot c_{i} - \mathit{M\_x\_c}_{i} \cdot x_{i,j} \ge y_{i} \qquad \forall i \in \mathcal{I},\; \forall j \in \mathcal{J}",
        "exact",
        id="a_factor_behind_a_bracket",
    ),
    pytest.param(
        r"\frac{H - n}{H} y_{i} \leq M , \forall i \in I",
        (),
        r"y_{i} - \mathit{n\_over\_H} \cdot y_{i} \le M \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_factor_above_and_below_the_bar",
    ),
    pytest.param(
        r"y_{i} = \left\{\begin{matrix} 1 , & i = n \\ 0 , & otherwise \end{matrix}\right. , \forall i \in I",
        (),
        r"y_{i} = \mathit{case\_r\_1}_{i} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="branches_of_data",
    ),
    pytest.param(
        r"y_{i} = \left\{\begin{matrix} u_{j} , & i = n \\ 0 , & otherwise \end{matrix}\right. , \forall i \in I , j \in J",
        (),
        r"y_{i} = \mathit{case\_r\_1\_is\_1}_{i} \cdot u_{j} \qquad \forall i \in \mathcal{I},\; \forall j \in \mathcal{J}",
        "exact",
        id="branches_that_hold_a_variable",
    ),
    pytest.param(
        r"y_{i} \leq \left\{\begin{matrix} H , & i = 1 \\ n , & i = 2 \end{matrix}\right. , \forall i \in I",
        (),
        r"y_{i} \le \mathit{case\_r\_1}_{i} \qquad \forall i \in \mathcal{I}",
        "widened",
        id="branches_without_an_otherwise",
    ),
    pytest.param(
        r"y_{i} = \begin{cases} 1 \\ 0 \end{cases} \begin{matrix} i = n \\ o t h e r w i s e \end{matrix} , \forall i \in I",
        (),
        r"y_{i} = \mathit{case\_r\_1}_{i} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="conditions_in_a_matrix_beside_the_values",
    ),
    pytest.param(
        r"\sum_{k \in I} g_{i , k} - \sum_{k \in I} g_{k , i} = \left\{\begin{matrix} 1 , & i = n \\ - 1 , & i = b \\ 0 , & otherwise \end{matrix}\right. , \forall i \in I",
        (),
        r"\sum_{k \in \mathcal{I}} g_{i,k} - \sum_{k \in \mathcal{I}} g_{k,i} = \mathit{case\_r\_1}_{i} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="flow_with_a_case_distinction",
    ),
    pytest.param(
        r"\lceil \sum_{j \in J_{i}} d_{i , j} / H \rceil \leq y_{i} , \forall i \in I",
        (),
        r"\mathit{rounded\_up\_r\_1}_{i} \le y_{i} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="data_rounded_up",
    ),
    pytest.param(
        r"y_{i} \leq \max \left\{c_{i} , H\right\} , \forall i \in I",
        (),
        r"y_{i} \le \mathit{max\_r\_1}_{i} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="the_largest_of_data",
    ),
    pytest.param(
        r"y_{i} \leq \max_{j \in J_{i}} d_{i , j} , \forall i \in I",
        (),
        r"y_{i} \le \mathit{max\_r\_1}_{i} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="the_largest_over_a_restricted_set",
    ),
    pytest.param(
        r"y_{i} \geq \left|c_{i} - H\right| , \forall i \in I",
        (),
        r"- y_{i} \le c_{i} - H \le y_{i} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="an_absolute_value_of_data",
    ),
    # One element, a label above, parts of a set (points 35 to 37)
    pytest.param(
        r"x_{i , S} \leq 1",
        (),
        r"x_{i , S} \leq 1 \qquad \forall i \in \mathcal{I}",
        "as printed",
        id="a_capital_names_one_element",
    ),
    pytest.param(
        r"\sum_{i \in I} \sum_{s = 1}^{t} v_{i , s} \leq H , \forall t \in T",
        (),
        r"\sum_{i \in \mathcal{I}, s \in \mathcal{T}, s \leq t} v_{i,s} \le H"
        r" \qquad \forall t \in \mathcal{T}",
        "widened",
        id="the_bound_of_an_inner_sum",
    ),
    pytest.param(
        r"g_{\mathit{bus} , o_{j}} \leq 1",
        (),
        r"g_{\mathit{bus} , o_{j}} \leq 1 \qquad \forall j \in \mathcal{J}",
        "as printed",
        id="a_word_names_one_element",
    ),
    pytest.param(
        r"x_{i , 2 J} - x_{k , 1} \leq 1 , \forall i , k \in I",
        (),
        r"x_{i,n2_J} - x_{k,1} \le 1 \qquad \forall i \in \mathcal{I},\; \forall k \in \mathcal{I}",
        "exact",
        id="a_multiple_of_a_capital_is_one_element",
    ),
    pytest.param(
        r"x_{i , S} + x_{i , j} \leq 1 , \forall j \in J",
        (),
        r"x_{i,S} + x_{i,j} \le 1 \qquad \forall j \in \mathcal{J},\; \forall i \in \mathcal{I}",
        "exact",
        id="a_capital_beside_a_letter",
    ),
    pytest.param(
        r"e_{C} \leq 1",
        (
            "index B ordered=0 cyclic=0 :: cycles",
            "letter C over=B :: cycle",
            "var e shape=B domain=binary role=primary drole=- lo=- hi=- :: e",
        ),
        r"e_{C} \leq 1 \qquad \forall C \in \mathcal{B}",
        "as printed",
        id="a_capital_the_header_states_as_a_letter",
    ),
    pytest.param(
        r"e_{a} + e_{i}^{a} \geq 0",
        _LABELLED,
        r"e_{a} + e_a_{i} \geq 0 \qquad \forall a \in \mathcal{A}, i \in \mathcal{I}",
        "as printed",
        id="a_label_above_and_an_index_below",
    ),
    pytest.param(
        r"f_{p} - f_{p - 1} \geq 1 , \forall p , p - 1 \in \bar{Q}",
        _PARTS,
        r"f_{p} - f_{p - 1} \ge 1 \qquad \forall p \in \mathcal{Q\_bar}",
        "widened",
        id="a_letter_and_its_neighbour_in_a_set",
    ),
    pytest.param(
        r"e_{p} + f_{q} \geq 1 , \forall p , q \in \bar{Q}",
        _PARTS,
        r"\mathit{e\_idx\_Q\_bar}_{p} + f_{q} \ge 1"
        r" \qquad \forall p \in \mathcal{Q\_bar},\; \forall q \in \mathcal{Q\_bar}",
        "widened",
        id="a_list_over_one_part_of_a_set",
    ),
    pytest.param(
        r"f_{q} \geq e_{p} , \forall p \in \hat{Q} , q \in \bar{Q}",
        _PARTS,
        r"f_{q} \ge e_{p} \qquad \forall p \in \mathcal{Q\_hat},\; \forall q \in \mathcal{Q\_bar}",
        "exact",
        id="two_parts_of_a_set",
    ),
    # A set that the row quantifies (point 38)
    pytest.param(
        r"\sum_{i \in C} y_{i} \leq 1 , \forall C \in \mathcal{C}",
        _CYCLES,
        r"\sum_{i \in \mathcal{I}} \mathit{in\_C}_{i,C} \cdot y_{i} \le 1"
        r" \qquad \forall C \in \mathcal{C}",
        "exact",
        id="the_elements_of_a_set_of_the_row",
    ),
    pytest.param(
        r"\sum_{i \in C^{+}} y_{i} - \sum_{i \in C^{-}} y_{i} = q_{C} , \forall C \in \mathcal{C}",
        _CYCLES,
        r"\sum_{i \in \mathcal{I}} \mathit{in\_C\_plus}_{i,C} \cdot y_{i}"
        r" - \sum_{i \in \mathcal{I}} \mathit{in\_C\_minus}_{i,C} \cdot y_{i} = q_{C}"
        r" \qquad \forall C \in \mathcal{C}",
        "exact",
        id="the_two_parts_of_a_cycle",
    ),
    pytest.param(
        r"\sum_{i \in C^{+}} y_{i} = q_{C}",
        (*_CYCLES, "letter C over=C :: C"),
        r"\sum_{i \in \mathcal{I}} \mathit{in\_C\_plus}_{i,C} \cdot y_{i} = q_{C}"
        r" \qquad \forall C \in \mathcal{C}",
        "exact",
        id="a_part_of_a_cycle_without_a_quantifier",
    ),
    # nothing says for which j the row holds: the restriction has no index
    pytest.param(
        r"\sum_{i \in I_{j}} y_{i} \geq 1",
        (),
        r"\sum_{i \in I} y_{i} \geq 1",
        "as printed",
        id="a_restriction_by_a_letter_only_the_binder_names",
    ),
    pytest.param(
        r"\sum_{i \in I_{j}} y_{i} \geq u_{j}",
        (),
        r"\sum_{i \in \mathcal{I}} \mathit{in\_I}_{i,j} \cdot y_{i} \ge u_{j}"
        r" \qquad \forall j \in \mathcal{J}",
        "exact",
        id="a_restriction_by_a_letter_of_the_row_without_a_tail",
    ),
    pytest.param(
        r"y_{i} \leq H , for i \in I",
        (),
        r"y_{i} \le H \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_word_in_front_of_the_tail",
    ),
    pytest.param(
        r"y_{k} - y_{i} \leq \left(k - i\right) w_{max} , i , k \in I , i < k",
        ("param w_max shape=- kind=scalar domain=- :: w_max",),
        r"y_{k} - y_{i} \le \mathit{w\_max} \cdot \mathit{val\_I}_{k}"
        r" - \mathit{w\_max} \cdot \mathit{val\_I}_{i}"
        r" \qquad \forall i \in \mathcal{I},\; \forall k \in \mathcal{I},\; i < k",
        "exact",
        id="a_labelled_factor_in_front_of_the_tail",
    ),
    pytest.param(
        r"\sum_{i \in \mathcal{C}^{+}} y_{i} \leq q_{C} , \forall C \in \mathcal{C}",
        (*_CYCLES, "letter i over=C :: i", "var y shape=C domain=binary role=primary :: y"),
        r"\sum_{i \in \mathcal{C}} \mathit{in\_C\_plus}_{i} \cdot y_{i} \le q_{C}"
        r" \qquad \forall C \in \mathcal{C}",
        "exact",
        id="a_part_of_the_family_next_to_a_letter_of_its_name",
    ),
    pytest.param(
        r"\sum_{i \in P_{\mathit{od}}} y_{i} \leq 1 , \forall \mathit{od} \in \mathcal{OD}",
        ("index OD ordered=0 cyclic=0 :: relations",),
        r"\sum_{i \in \mathcal{I}} \mathit{in\_P}_{i,od} \cdot y_{i} \le 1"
        r" \qquad \forall od \in \mathcal{OD}",
        "exact",
        id="an_index_of_two_letters_in_a_restriction",
    ),
    pytest.param(
        r"\sum_{j \in J} m_{i , j} \leq 1 , \forall i \in I",
        ("var m shape=J,I domain=binary role=primary drole=- lo=- hi=- :: m",),
        r"\sum_{j \in \mathcal{J}} m_{i,j} \le 1 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="the_printed_order_of_the_indices",
    ),
    # Letters listed in front of one set (point 38)
    pytest.param(
        r"e_{p} \leq e_{q} + M , \forall p , q \in O",
        _LISTED,
        r"e_{p} \le e_{q} + M \qquad \forall p \in \mathcal{O},\; \forall q \in \mathcal{O}",
        "exact",
        id="letters_of_one_place_share_the_set",
    ),
    pytest.param(
        r"f_{t} + e_{q} \geq 1 , \forall t , q \in O",
        _LISTED,
        r"f_{t} + e_{q} \ge 1 \qquad \forall t \in \mathcal{T},\; \forall q \in \mathcal{O}",
        "exact",
        id="the_letter_of_another_quantifier_keeps_its_set",
    ),
    pytest.param(
        r"e_{p} \leq M \cdot m_{q , p^{'}} , \forall q \in O , p , p^{'} \in O",
        _LISTED,
        r"e_{p} \le M \cdot m_{q,pp} \qquad \forall q \in \mathcal{O},\; \forall p \in \mathcal{O},\;"
        r" \forall pp \in \mathcal{O}",
        "exact",
        id="a_letter_and_its_prime_share_the_set",
    ),
    pytest.param(
        r"\sum_{p , q \in O} \left(e_{p} - e_{q}\right) = 0",
        _LISTED,
        r"\sum_{p \in \mathcal{O}, q \in \mathcal{O}} e_{p}"
        r" - \sum_{p \in \mathcal{O}, q \in \mathcal{O}} e_{q} = 0",
        "exact",
        id="listed_letters_under_a_sum",
    ),
    pytest.param(
        r"m_{p q} \geq m_{q p} , \forall t \in T , p , q \in O",
        _LISTED,
        r"m_{p,q} \ge m_{q,p} \qquad \forall t \in \mathcal{T},\; \forall p \in \mathcal{O},\;"
        r" \forall q \in \mathcal{O}",
        "exact",
        id="listed_letters_printed_side_by_side",
    ),
    # A number next to an index letter (point 38)
    pytest.param(
        r"e_{i 2} \leq e_{i} , \forall i \in I",
        _NUMBERED,
        r"\mathit{e\_2}_{i} \le e_{i} \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_number_that_is_the_label",
    ),
    pytest.param(
        r"g_{i 2} \leq 1 , \forall i \in I",
        (),
        r"g_{i,2} \le 1 \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_number_that_is_an_element",
    ),
    # Relations between letters (point 38)
    pytest.param(
        r"g_{i , s} \leq 1 , \forall i \in I , s \in I , s \neq i",
        ("letter s over=I :: train", "param s shape=J kind=vector domain=- :: s"),
        r"g_{i,s} \le 1 \qquad \forall i \in \mathcal{I},\; \forall s \in \mathcal{I},\; s \neq i",
        "exact",
        id="a_relation_of_a_letter_that_is_also_a_symbol",
    ),
    pytest.param(
        r"\sum_{i \in I \text{and} i < k} y_{i} \leq H , \forall k \in I",
        (),
        r"\sum_{i \in \mathcal{I}, i < k} y_{i} \le H \qquad \forall k \in \mathcal{I}",
        "widened",
        id="a_relation_behind_and",
    ),
    pytest.param(
        r"g_{i , k} \leq 1 , i , k \in I , i < k .",
        (),
        r"g_{i,k} \le 1 \qquad \forall i \in \mathcal{I},\; \forall k \in \mathcal{I},\; i < k",
        "exact",
        id="a_strict_relation_that_ends_the_sentence",
    ),
    # What a sum covers, and which letters a list names (point 38)
    pytest.param(
        r"y_{i} = \sum_{j \in J} d_{i , j} x_{i , j} - u_{j} + H , \forall i \in I",
        (),
        r"y_{i} = \sum_{j \in \mathcal{J}} d_{i,j} \cdot x_{i,j} - \sum_{j \in \mathcal{J}} u_{j}"
        r" + H \qquad \forall i \in \mathcal{I}",
        "exact",
        id="a_summand_that_only_the_sum_can_index",
    ),
    pytest.param(
        r"\sum_{k \in I} g_{i , k} + y_{k} \leq H , \forall i , k \in I",
        (),
        r"\sum_{kp \in \mathcal{I}} g_{i,kp} + y_{k} \le H \qquad \forall i \in \mathcal{I},\;"
        r" \forall k \in \mathcal{I}",
        "exact",
        id="a_summand_that_the_row_quantifies",
    ),
    pytest.param(
        r"\sum_{i_{1} , \ldots , i_{3}} q_{i_{1} , i_{2} , i_{3}} = 1",
        ("var q shape=I,I,I domain=binary role=primary drole=- lo=- hi=- :: q",),
        r"\sum_{i_1 \in \mathcal{I}, i_2 \in \mathcal{I}, i_3 \in \mathcal{I}} q_{i_1 , i_2 , i_3} = 1",
        "as printed",
        id="a_counted_list_of_letters",
    ),
    pytest.param(
        r"\sum_{i_1,\ldots,i_3} q_{i_1,i_2,i_3} = 1",
        ("var q shape=I,I,I domain=binary role=primary drole=- lo=- hi=- :: q",),
        r"\sum_{i_1 \in \mathcal{I}, i_2 \in \mathcal{I}, i_3 \in \mathcal{I}} q_{i_1,i_2,i_3} = 1",
        "as printed",
        id="a_counted_list_without_braces",
    ),
    pytest.param(
        r"g_{i_{1} , i_{1}^{'}} \leq 1 , \forall i_{1} , i_{1}^{'} \in I",
        (),
        r"g_{i_1,ip_1} \le 1 \qquad \forall i_1 \in \mathcal{I},\; \forall ip_1 \in \mathcal{I}",
        "exact",
        id="a_numbered_letter_with_a_prime",
    ),
]

_REFUSED = [
    pytest.param(r"y_{i} \leq H \left(i , n\right)", (), id="a_group_that_is_no_list_of_ranges"),
    pytest.param(
        r"\sum_{i , \ldots , k \in I} g_{i , k} = 1", (), id="dots_between_letters_without_numbers"
    ),
    pytest.param(
        r"c_{i} \left(y_{i}\right) \leq M , \forall i \in I", (), id="a_function_of_a_decision"
    ),
    pytest.param(
        r"f \left(y_{i}\right) \leq M , \forall i \in I",
        ("param f shape=- kind=scalar domain=- :: f",),
        id="a_function_of_one_symbol",
    ),
    pytest.param(
        r"sgn \left(y_{i} - H\right) \leq M , \forall i \in I",
        (),
        id="a_function_that_is_not_linear",
    ),
    pytest.param(r"z \left(0\right) = 0", (), id="a_value_at_a_number"),
    pytest.param(r"u_{y_{i}} \leq M , \forall i \in I", (), id="an_index_that_is_a_decision"),
    pytest.param(
        r"y_{k} \leq \sum_{j \in J , i = o_{j}} d_{i , j} , \forall k \in I",
        (),
        id="an_equation_under_a_sum_of_data",
    ),
    pytest.param(r"x_{i , j} = 0 o r 1 , \forall i \in I , j \in J", (), id="zero_or_one_in_words"),
    pytest.param(
        r"y_{i} \leq H , - y_{i} \leq - n , \forall i \in I", (), id="two_relations_in_one_row"
    ),
    pytest.param(
        r"y_{i} = \left\{\begin{matrix} 1 , & if train i starts early \\ 0 , & otherwise \end{matrix}\right. , \forall i \in I",
        (),
        id="a_case_in_words",
    ),
    pytest.param(
        r"y_{i} = \begin{cases} 1 \\ 0 \end{cases} \begin{matrix} i f t r a i n i i s l a t e \\ o t h e r w i s e \end{matrix} , \forall i \in I",
        (),
        id="a_case_in_words_letter_by_letter",
    ),
    pytest.param(
        r"y_{i} = \left\{\begin{matrix} H + u_{j} , & t = n \\ u_{j} , & otherwise \end{matrix}\right. , \forall i \in I , j \in J",
        (),
        id="a_case_that_tests_an_unbound_letter",
    ),
    pytest.param(
        r"y_{i} \leq H , \forall i \in I : u_{j} \leq 1", (), id="a_condition_on_a_decision"
    ),
    # What is no factor and what is no set of data (point 38)
    pytest.param(
        r"0 \leq \left(y_{i} - y_{k}\right) mod H \leq n",
        ("param mod shape=- kind=scalar domain=- :: mod",),
        id="modulo",
    ),
    pytest.param(
        r"y_{i} \geq y_{k} , \forall i , k \in \left\{i , k \left|"
        r" \sum_{j \in J} x_{i , j} = 1\right.\right\}",
        (),
        id="a_set_that_depends_on_a_decision",
    ),
    pytest.param(
        r"\sum_{t \in \left[y_{i} , y_{i} + n\right)} v_{i , t} \leq 1 , \forall i \in I",
        (),
        id="a_range_that_depends_on_a_decision",
    ),
    # the pairs of sets are quantified, and nothing says what the sets lie in
    pytest.param(
        r"\sum_{i \in U} y_{i} + \sum_{i \in V} y_{i} \leq 1 , \forall (U , V) \in O",
        tuple(f"index {x} ordered=0 cyclic=0 :: {x}" for x in "UVO"),
        id="a_pair_of_sets_of_the_row",
    ),
]


@pytest.mark.parametrize(("row", "extra", "canonical", "mark"), _READ)
def test_a_printed_row_is_read(row: str, extra: tuple[str, ...], canonical: str, mark: str) -> None:
    result, text, how = _read(row, extra)
    assert result.ok, result.failures
    assert text == canonical
    assert how == mark


@pytest.mark.parametrize(("row", "extra"), _REFUSED)
def test_a_row_that_says_something_else_is_refused(row: str, extra: tuple[str, ...]) -> None:
    result, _text, how = _read(row, extra)
    assert not result.ok
    assert how == "as printed"


@pytest.mark.parametrize(("row", "extra", "canonical", "mark"), _READ)
def test_a_canonical_row_is_a_fixed_point(
    row: str, extra: tuple[str, ...], canonical: str, mark: str
) -> None:
    once, _prov = normalize_latex(_doc(row, extra), source="t.tex")
    twice, _prov = normalize_latex(once, source="t.tex")
    assert twice == once


def test_a_declaration_with_other_places_says_nothing_about_the_letters() -> None:
    # m is declared over two families and printed with three indices: the row is
    # refused, and its letters keep the families the header states
    result, text, _how = _read(
        r"\sum_{(i , j , t) \in E} m_{i , j , t} \leq 1",
        (
            "index E ordered=0 cyclic=0 :: arcs",
            "var m shape=J,I domain=binary role=primary drole=- lo=- hi=- :: m",
        ),
    )
    assert not result.ok
    assert r"\sum_{i \in \mathcal{I}, j \in \mathcal{J}, t \in \mathcal{T}}" in text


# --------------------------------------------------------------------------- #
# Two letters in one script: a pair of indices or a label (point 28)
# --------------------------------------------------------------------------- #

_UNSTATED = "\n".join(ln for ln in _HEADER.splitlines() if not ln.startswith("%@ letter")) + "\n"


def _unstated(row: str, *extra: str) -> str:
    """The canonical row under a header that states no index letters."""
    header = _UNSTATED.replace("%@ obj", "".join(f"%@ {line}\n" for line in extra) + "%@ obj")
    doc = "\n".join(
        [header + "\\begin{align}", _OBJ, rf"  & {row} \tag{{r}} \\", "\\end{align}", ""]
    )
    result = ingest_latex(doc, source="t.tex")
    assert result.ok, result.failures
    text, _prov = normalize_latex(doc, source="t.tex")
    return next(ln for ln in text.splitlines() if "\\tag{r}" in ln)


@pytest.mark.parametrize("pair", [r"x_{\mathit{ij}}", r"x_{i j}", r"x^{\mathit{ij}}"])
def test_letters_the_row_uses_alone_are_a_pair_of_indices(pair: str) -> None:
    assert "x_{i, j}" in _unstated(rf"y_{{i}} - u_{{j}} \leq H {pair}")


def test_a_row_that_binds_both_letters_of_an_index_word_reads_a_pair() -> None:
    extra = ("index IJ ordered=0 cyclic=0 :: pairs", "letter ij over=IJ :: a pair")
    pair = _unstated(r"\sum_{i \in I, j \in J} x_{\mathit{ij}} \leq H", *extra)
    assert "x_{i, j}" in pair
    # q is declared over the pairs: two indices do not fit, the row is refused
    header = _UNSTATED.replace("%@ obj", "".join(f"%@ {ln}\n" for ln in extra) + "%@ obj")
    header = header.replace(
        "%@ obj", "%@ var q shape=IJ domain=continuous role=primary :: q\n%@ obj"
    )
    for row, read in (
        (r"\sum_{i \in I, j \in J} q_{\mathit{ij}} \leq H", False),
        (r"q_{\mathit{ij}} \leq H \qquad \forall \mathit{ij} \in \mathcal{IJ}", True),
    ):
        doc = "\n".join(
            [header + "\\begin{align}", _OBJ, rf"  & {row} \tag{{r}} \\", "\\end{align}", ""]
        )
        assert ingest_latex(doc, source="t.tex").ok is read, row


def test_a_primed_letter_is_no_pair_of_the_letters_a_row_binds() -> None:
    # p' is written pp, and the row binds p
    header = (
        "index P ordered=0 cyclic=0 :: P",
        "letter p over=P :: p",
        "letter pp over=P :: p'",
        "var q shape=P domain=binary role=primary :: q",
    )
    row = _unstated(r"q_{p^{'}} \geq q_{p} \qquad \forall p \in P", *header)
    assert "q_{pp}" in row and "p, p" not in row


def test_two_letters_are_a_label_where_one_is_no_index_of_the_row() -> None:
    label = "param H_ij shape=- kind=scalar domain=- :: H"
    assert "H_ij" in _unstated(r"y_{i} \leq H_{\mathit{ij}}", label)


def test_a_number_without_a_place_and_without_a_name_is_refused() -> None:
    # neither the element 3 of a second index nor a declared e_3
    result, _text, _how = _read(r"e_{i 3} \leq H , \forall i \in I", _NUMBERED)
    assert not result.ok


def test_a_direction_is_a_label_where_its_letters_are_indices() -> None:
    letters = "".join(f"%@ letter {x} over=F :: {x}\n" for x in ("d", "n", "u", "p"))
    doc = (
        "%@ meta id=t family=lp schema=0.1.0\n%@ name :: directions\n"
        "%@ index F ordered=0 cyclic=0 :: F\n"
        + letters
        + "%@ param H_dn shape=- kind=scalar domain=- :: H\n"
        "%@ param H_up shape=- kind=scalar domain=- :: H\n"
        "%@ var z shape=- domain=continuous role=primary drole=- lo=- hi=- :: z\n"
        "%@ obj sense=min name=objective combination=sum :: o\n\\begin{align}\n"
        + _OBJ
        + "\n  & z \\leq H^{\\mathit{dn}} + H^{u p} \\tag{r} \\\\\n\\end{align}\n"
    )
    result = ingest_latex(doc, source="t.tex")
    assert result.ok, result.failures
    refs = {t.ref for c in result.formulation.constraints for t in (*c.lhs, *c.rhs)}
    assert refs == {"z", "H_dn", "H_up"}
