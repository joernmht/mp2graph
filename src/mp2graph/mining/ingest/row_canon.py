r"""Structural row canonicalizer (M1b, rules ``row_exact`` / ``row_widened``).

The regex rewrite rules of :mod:`mp2graph.mining.ingest.latex_normalizer` map
*spellings* onto the canonical grammar. They cannot restructure algebra: a
parenthesised sum under a coefficient, a product written by juxtaposition
three levels deep, a ``\sum`` whose body is itself a sum, a quantifier tail
that names a tuple or a range. This module does that structurally. It reads
one ``align`` row into a small expression tree, proves that the row is a
*linear* relation over the document's declared symbols, and re-emits it in
the canonical spelling. Every step is an algebraic identity:

* a product distributes over a parenthesised sum,
* a ``\sum`` of a sum is the sum of the ``\sum``\ s,
* nested ``\sum`` operators merge into one multi-binder ``\sum``,
* a factor written outside a ``\sum`` moves inside it,
* a numeric denominator scales the coefficient.

Nothing is guessed. A row that mentions an undeclared symbol, multiplies two
variables, raises to a power, or contains any token the reader has no rule
for is returned unchanged, so the canonical parser refuses it by name exactly
as before.

Two things the canonical model cannot carry are handled explicitly and
recorded, never silently:

**Derived parameters.** A canonical term has one coefficient. A product of
parameters (``\lambda \cdot C_{k} \cdot z_{k}``), a number times a parameter
on a variable (``2 M x``) or a parameter ratio (``d_{k} / T``) is itself a
parameter: data, not structure. The canonicalizer names it deterministically
(``lambda_x_C``, ``n2_x_M``, ``d_over_T``), uses it as the coefficient and
reports the declaration line it needs; the normalizer appends those lines to
the ``%@`` header and records one rewrite per derived parameter.

**Widening.** The canonical quantifier binds one index over one declared
family. A binder over a restricted set (``i \in I \setminus \{1\}``), a tuple
(``(i, j) \in A``), a range (``i = 1, \ldots, n``) or a tail condition the
model has no field for is widened to the base families of its letters. That
is the same recorded approximation as the ``restricted_set_widen`` rule
(lab ADR-0015); it is applied only by the ``row_widened`` rule, so the
provenance shows which rows are exact and which were widened.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
from fractions import Fraction
from functools import lru_cache
from itertools import pairwise
from typing import Final

__all__ = [
    "RowContext",
    "RowOutline",
    "SymbolUse",
    "binder_has_condition",
    "canonicalize_row",
    "derived_declaration",
    "fixed_element",
    "outline_row",
    "scan_symbols",
]


#: Functions of one expression that no linear row holds. A header may declare
#: the word as a parameter; in front of a bracket it stays the function.
NONLINEAR_FUNCTIONS: Final = frozenset(
    {"arccos", "arcsin", "arctan", "cos", "cosh", "exp", "ln", "log", "sgn", "sign", "sin"}
    | {"sinh", "sqrt", "tan", "tanh"}
)

#: ``(x - y) \\bmod T``, also glued to the period (``modT``).
_REMAINDER_RE: Final = re.compile(r"mod[A-Z]?")

#: Runs that are spellings of ONE symbol, however they split: Greek letters
#: (``\\pi`` is written ``pi``) are never a product of ``p`` and ``i``,
#: nor two indices.
GREEK_NAMES: Final = frozenset(
    [
        "alpha",
        "beta",
        "gamma",
        "delta",
        "epsilon",
        "zeta",
        "eta",
        "theta",
        "iota",
        "kappa",
        "lambda",
        "mu",
        "nu",
        "xi",
        "omicron",
        "pi",
        "rho",
        "sigma",
        "tau",
        "upsilon",
        "phi",
        "chi",
        "psi",
        "omega",
        "ell",
    ]
)

#: Words that, written as a subscript or superscript, name a variant of the
#: symbol (a bound, a phase, a direction) and never a run of index letters.
#: Part of the rewrite-rule resource (``REWRITE_RULES_VERSION``).
SCRIPT_LABELS: Final = frozenset(
    [
        "acc",
        "accel",
        "act",
        "actual",
        "after",
        "arc",
        "arr",
        "arrival",
        "aux",
        "avg",
        "bar",
        "base",
        "before",
        "begin",
        "best",
        "blk",
        "block",
        "bound",
        "brake",
        "buf",
        "buffer",
        "cap",
        "capacity",
        "close",
        "closed",
        "cost",
        "crew",
        "cum",
        "cumulative",
        "cur",
        "curr",
        "current",
        "dec",
        "decel",
        "del",
        "delay",
        "dem",
        "demand",
        "dep",
        "departure",
        "dest",
        "destination",
        "dis",
        "disr",
        "disruption",
        "dist",
        "distance",
        "dn",
        "down",
        "driver",
        "dual",
        "dwell",
        "dyn",
        "dynamic",
        "early",
        "edge",
        "end",
        "est",
        "estimated",
        "exp",
        "expected",
        "fin",
        "final",
        "first",
        "fix",
        "fixed",
        "flow",
        "free",
        "hat",
        "head",
        "headway",
        "high",
        "idle",
        "init",
        "initial",
        "last",
        "late",
        "len",
        "length",
        "line",
        "link",
        "load",
        "low",
        "lower",
        "max",
        "mean",
        "min",
        "new",
        "next",
        "node",
        "nom",
        "nominal",
        "obs",
        "observed",
        "occ",
        "occupied",
        "off",
        "old",
        "open",
        "opt",
        "optimal",
        "orig",
        "origin",
        "out",
        "pass",
        "passenger",
        "passing",
        "path",
        "pax",
        "pen",
        "penalty",
        "plan",
        "planned",
        "plat",
        "platform",
        "post",
        "pre",
        "prev",
        "previous",
        "prime",
        "real",
        "ref",
        "res",
        "rev",
        "route",
        "run",
        "running",
        "safe",
        "safety",
        "sched",
        "scheduled",
        "sec",
        "section",
        "seg",
        "segment",
        "sink",
        "slack",
        "snk",
        "source",
        "speed",
        "src",
        "sta",
        "star",
        "start",
        "static",
        "station",
        "stn",
        "stop",
        "sum",
        "supply",
        "temp",
        "tilde",
        "time",
        "tmp",
        "tot",
        "total",
        "track",
        "train",
        "turn",
        "unit",
        "up",
        "upper",
        "var",
        "variable",
        "veh",
        "vehicle",
        "vel",
        "velocity",
        "wait",
        "waiting",
        "worst",
    ]
)


class _Refuse(Exception):
    """The row is outside what this reader can prove; leave it untouched."""


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RowContext:
    """What the document declares, as the row reader needs it."""

    params: frozenset[str]
    variables: frozenset[str]
    indices: frozenset[str]
    shapes: dict[str, tuple[str, ...]]
    #: Letters the body binds anywhere (binders, quantifiers, ranges).
    bound: frozenset[str]
    #: letter -> the one family the body binds it over in exact binders
    #: (absent when the body binds it over several families or none).
    letter_family: dict[str, str] = field(default_factory=dict)
    #: letter -> the family the header states for it.
    stated_family: dict[str, str] = field(default_factory=dict)
    #: Derived parameters created so far: name -> (shape, definition). Shared
    #: and mutable on purpose: the normalizer collects them across rows.
    derived: dict[str, tuple[tuple[str, ...], str]] = field(default_factory=dict)
    #: What the restriction behind every 0/1 factor says, its letters numbered.
    readings: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: What the emission of the current row read against a declaration
    #: (cleared per row): a non-empty list makes the row a widened one.
    departures: list[str] = field(default_factory=list)
    #: ``False`` for callers that audit or repair declarations: a symbol
    #: written against its declaration is then left as written.
    redeclare: bool = True
    #: Declared domain of every variable (``binary``, ``non_negative``, ...).
    domains: dict[str, str] = field(default_factory=dict)

    def domain(self, name: str) -> str:
        """The domain of a declared or derived variable."""
        if name in self.derived and self.derived[name][1].startswith("var:"):
            return self.derived[name][1].split(":", 2)[1]
        return self.domains.get(name, "continuous")

    def shape(self, name: str) -> tuple[str, ...]:
        if name in self.derived:
            return self.derived[name][0]
        return self.shapes.get(name, ())

    def is_symbol(self, name: str) -> bool:
        return name in self.params or name in self.variables or name in self.derived

    def is_var(self, name: str) -> bool:
        """A declared variable, or a derived one (an auxiliary variable the
        reader introduced; its definition is marked ``var:<domain>:``)."""
        return name in self.variables or (
            name in self.derived and self.derived[name][1].startswith("var:")
        )

    def is_param(self, name: str) -> bool:
        return name in self.params or (name in self.derived and not self.is_var(name))


_PRINTED_LETTER = r"(?:\\mathit\{[A-Za-z]\w*\}|[A-Za-z]\w*)"  # i, \mathit{od}
_EXACT_BINDER_RE = re.compile(
    rf"(?<![\\A-Za-z0-9_])(?<!\\mathit\{{)({_PRINTED_LETTER}(?:\s*,\s*{_PRINTED_LETTER})*)\s*\\in\s*"
    r"(?:\\mathcal\{([A-Za-z_]\w*)\}|\\mathit\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*)(?<!_))"
    r"(?![A-Za-z0-9_]|\s*[_^(]|\s*\\left\()"
)


def spells_greek(word: str) -> bool:
    r"""Whether a word is the name of one Greek letter (``\pi`` is written ``pi``)."""
    return word.lower().removeprefix("var") in GREEK_NAMES


@lru_cache(maxsize=8)
def body_letter_families(body: str) -> dict[str, str]:
    """letter -> family for every letter the body binds over exactly one family."""
    seen: dict[str, set[str]] = {}
    for m in _EXACT_BINDER_RE.finditer(body):
        fam = m.group(2) or m.group(3) or m.group(4)
        for letter in re.split(r"\s*,\s*", m.group(1)):
            seen.setdefault(re.sub(r"\\mathit\{(.*)\}", r"\1", letter), set()).add(fam)
    return {k: next(iter(v)) for k, v in sorted(seen.items()) if len(v) == 1}


# ---------------------------------------------------------------------------
# Lexer
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Tok:
    kind: str  # num name cmd open close lb rb bar op text sep
    val: str
    start: int
    end: int


_LEX_RE = re.compile(
    r"""
    (?P<ws>(?:\s|&|\\[,;!:\ ]|\\(?:displaystyle|limits|nolimits|nonumber|notag|hfill|allowbreak)(?![A-Za-z]))+)
  | (?P<num>\d+(?:\.\d+)?)
  | (?P<mathit>\\mathit\{\s*(?P<mi>[A-Za-z_][\w\\]*)\s*\})
  | (?P<text>\\(?:text|textrm|mathrm|textit|textbf|mbox|operatorname)\s*\{(?P<tx>[^{}]*)\})
  | (?P<left>\\left\s*(?P<ld>\\\{|\\langle|\\lfloor|\\lceil|\\\||\\lbrace|[(\[|.〈⌊⌈]))
  | (?P<right>\\right\s*(?P<rd>\\\}|\\rangle|\\rfloor|\\rceil|\\\||\\rbrace|[)\]|.〉⌋⌉]))
  | (?P<rl>\\(?:lfloor|lceil)(?![A-Za-z])|[⌊⌈])
  | (?P<rr>\\(?:rfloor|rceil)(?![A-Za-z])|[⌋⌉])
  | (?P<setl>\\\{|\\lbrace(?![A-Za-z]))
  | (?P<setr>\\\}|\\rbrace(?![A-Za-z]))
  | (?P<cmd>\\[A-Za-z]+)
  | (?P<name>[A-Za-z][A-Za-z0-9]*(?:_(?!\{)[A-Za-z0-9]+)*)
  | (?P<ch>.)
    """,
    re.VERBOSE | re.DOTALL,
)

#: Brackets that round what stands between them, by the word for it.
_ROUND_OPEN = {r"\lfloor": "⌊", "⌊": "⌊", r"\lceil": "⌈", "⌈": "⌈"}
_ROUND_CLOSE = {r"\rfloor": "⌋", "⌋": "⌋", r"\rceil": "⌉", "⌉": "⌉"}
_OPEN = {"(": "(", "[": "[", r"\{": "{", r"\lbrace": "{", r"\langle": "<", "〈": "<"} | _ROUND_OPEN
_CLOSE = {
    ")": ")",
    "]": "]",
    r"\}": "}",
    r"\rbrace": "}",
    r"\rangle": ">",
    "〉": ">",
} | _ROUND_CLOSE
_MATCH = {"(": ")", "[": "]", "{": "}", "<": ">", "⌊": "⌋", "⌈": "⌉"}

_REL_CMDS: Final = {
    r"\le": "le",
    r"\leq": "le",
    r"\leqslant": "le",
    r"\ge": "ge",
    r"\geq": "ge",
    r"\geqslant": "ge",
}
_REL_OUT: Final = {"le": r"\le", "ge": r"\ge", "eq": "="}
_SET_WRAPPERS: Final = frozenset(
    {
        r"\mathcal",
        r"\mathbb",
        r"\mathbf",
        r"\mathfrak",
        r"\mathscr",
        r"\boldsymbol",
        r"\vec",
        r"\bm",
    }
)
_DOTS: Final = frozenset({r"\ldots", r"\cdots", r"\dots", r"\hdots", r"\dotsc", r"\dotsb"})
_TAIL_WORDS: Final = frozenset({"for", "forall", "where", "with", "if", "when", "and"})
_SPACERS: Final = frozenset({r"\quad", r"\qquad"})
_CONDITION_WORDS: Final = frozenset(
    {"if", "and", "or", "for", "all", "each", "every", "otherwise", "where", "when", "with"}
    | {"such", "that", "is", "in", "the", "of", "st", "else", "any", "not", "odd", "even"}
)


def _lex(text: str) -> list[_Tok]:
    return list(_lexed(text))


@lru_cache(maxsize=4096)
def _lexed(text: str) -> tuple[_Tok, ...]:
    """The tokens of ``text``; one row is read by several rules."""
    out: list[_Tok] = []
    for m in _LEX_RE.finditer(text):
        k = m.lastgroup
        s, e = m.start(), m.end()
        if k == "ws":
            continue
        if k == "num":
            out.append(_Tok("num", m.group(), s, e))
        elif k == "mathit":
            out.append(_Tok("name", m.group("mi").replace("\\_", "_"), s, e))
        elif k == "text":
            out.append(_Tok("text", " ".join(m.group("tx").split()), s, e))
        elif k == "left":
            d = m.group("ld")
            if d == ".":
                continue
            if d in ("|", r"\|"):
                out.append(_Tok("bar", "L", s, e))
            elif d in _OPEN:
                out.append(_Tok("open", _OPEN[d], s, e))
            else:
                out.append(_Tok("cmd", r"\left" + d, s, e))
        elif k == "right":
            d = m.group("rd")
            if d == ".":
                continue
            if d in ("|", r"\|"):
                out.append(_Tok("bar", "R", s, e))
            elif d in _CLOSE:
                out.append(_Tok("close", _CLOSE[d], s, e))
            else:
                out.append(_Tok("cmd", r"\right" + d, s, e))
        elif k == "rl":
            out.append(_Tok("open", _ROUND_OPEN[m.group()], s, e))
        elif k == "rr":
            out.append(_Tok("close", _ROUND_CLOSE[m.group()], s, e))
        elif k == "setl":
            out.append(_Tok("open", "{", s, e))
        elif k == "setr":
            out.append(_Tok("close", "}", s, e))
        elif k == "cmd":
            out.append(_Tok("cmd", m.group(), s, e))
        elif k == "name":
            out.append(_Tok("name", m.group(), s, e))
        else:
            ch = m.group()
            if ch in "([":
                out.append(_Tok("open", ch, s, e))
            elif ch in ")]":
                out.append(_Tok("close", ch, s, e))
            elif ch == "{":
                out.append(_Tok("lb", ch, s, e))
            elif ch == "}":
                out.append(_Tok("rb", ch, s, e))
            elif ch == "|":
                out.append(_Tok("bar", "?", s, e))
            elif ch in "∊":
                out.append(_Tok("cmd", r"\in", s, e))
            else:
                out.append(_Tok("op", ch, s, e))
    return tuple(out)


def _depths(toks: list[_Tok]) -> list[int]:
    """Nesting depth *before* each token (parens, sets and TeX groups)."""
    out: list[int] = []
    d = 0
    for t in toks:
        if t.kind in ("close", "rb"):
            d -= 1
        out.append(d)
        if t.kind in ("open", "lb"):
            d += 1
    if d != 0 or any(x < 0 for x in out):
        raise _Refuse("unbalanced delimiters")
    return out


def _group_end(toks: list[_Tok], i: int) -> int:
    """Index of the token closing the group opened at ``i``."""
    d = 0
    for j in range(i, len(toks)):
        if toks[j].kind in ("open", "lb"):
            d += 1
        elif toks[j].kind in ("close", "rb"):
            d -= 1
            if d == 0:
                return j
    raise _Refuse("unbalanced group")


def _src(text: str, toks: list[_Tok]) -> str:
    return text[toks[0].start : toks[-1].end] if toks else ""


@dataclass(frozen=True, slots=True)
class SymbolUse:
    """One identifier occurrence in a row, as the lexer reads it."""

    name: str
    pieces: tuple[str, ...]
    #: raw superscript group, if one is left on the occurrence
    sup: str | None
    #: the occurrence is followed by ``\cdot`` (it multiplies what follows)
    coefficient: bool
    #: the occurrence sits in the quantifier tail (after ``\forall``/``\qquad``)
    in_tail: bool
    #: the identifier this occurrence multiplies (the next factor), if any
    multiplies: str | None = None
    #: every identifier of the product that follows this occurrence, looking
    #: through a ``\sum`` and into a bracket: ``w \sum_{i} c_{i} x_{i}`` and
    #: ``M (1 - x_{i})`` both give ``w`` / ``M`` a product that holds ``x``
    product: tuple[str, ...] = ()


def denominator_names(row: str) -> list[str]:
    r"""Identifiers that divide: inside the second group of a ``\frac`` or
    right after a ``/``, in the algebra of the row (not in script groups,
    binders or the quantifier tail, where ``/`` is a set difference). A
    reading aid like :func:`scan_symbols`; in a linear model whatever divides
    is data."""
    toks = _lex(row)
    out: list[str] = []

    def end_of(j: int, hi: int) -> int:
        try:
            return min(_group_end(toks, j), hi)
        except _Refuse:
            return hi

    def names_in(lo: int, hi: int) -> None:
        m = lo
        while m < hi:
            tm = toks[m]
            if tm.kind == "op" and tm.val in "_^" and m + 1 < hi:
                m = end_of(m + 1, hi) + 1 if toks[m + 1].kind == "lb" else m + 2
                continue
            if tm.kind == "name":
                out.append(tm.val)
            m += 1

    def walk(lo: int, hi: int) -> None:
        k = lo
        while k < hi:
            tk = toks[k]
            if tk.kind == "cmd" and tk.val in (r"\forall", r"\qquad"):
                return  # the quantifier tail
            if tk.kind == "op" and tk.val in "_^" and k + 1 < hi:
                k = end_of(k + 1, hi) + 1 if toks[k + 1].kind == "lb" else k + 2
                continue
            if tk.kind == "cmd" and tk.val == r"\underset" and k + 1 < hi:
                k = end_of(k + 1, hi) + 1
                continue
            is_frac = tk.kind == "cmd" and tk.val in (r"\frac", r"\dfrac", r"\tfrac")
            if is_frac and k + 1 < hi and toks[k + 1].kind == "lb":
                num_end = end_of(k + 1, hi)
                walk(k + 2, num_end)
                if num_end + 1 < hi and toks[num_end + 1].kind == "lb":
                    den_end = end_of(num_end + 1, hi)
                    names_in(num_end + 2, den_end)
                    k = den_end + 1
                    continue
                k = num_end + 1
                continue
            if tk.kind == "op" and tk.val == "/" and k + 1 < hi:
                nxt = toks[k + 1]
                if nxt.kind == "name":
                    out.append(nxt.val)
                elif nxt.kind in ("open", "lb"):
                    names_in(k + 2, end_of(k + 1, hi))
            k += 1

    walk(0, len(toks))
    return out


def scan_symbols(row: str) -> list[SymbolUse]:
    r"""Every identifier of a row outside script groups and ``\sum`` binders.

    A plain reading aid for callers that audit vocabulary and shapes: nothing
    is interpreted, a name is whatever the lexer reads as one.
    """
    toks = _lex(row)
    out: list[SymbolUse] = []
    i = 0
    in_tail = False
    n = len(toks)

    def skip_group(j: int) -> int:
        if j < n and toks[j].kind == "lb":
            try:
                return _group_end(toks, j) + 1
            except _Refuse:
                return n
        return j + 1

    def product_names(j: int) -> list[str]:
        """Identifiers of the factors that follow position ``j`` in one product."""
        names: list[str] = []
        k = j
        while k < n:
            tk = toks[k]
            if tk.kind == "cmd" and tk.val == r"\cdot":
                k += 1
            elif tk.kind == "name":
                names.append(tk.val)
                k += 1
                while k < n and toks[k].kind == "op" and toks[k].val in "_^":
                    k = skip_group(k + 1)
            elif tk.kind == "num":
                k += 1
            elif tk.kind == "cmd" and tk.val == r"\sum":
                k += 1
                while k < n and toks[k].kind == "op" and toks[k].val in "_^":
                    k = skip_group(k + 1)
            elif tk.kind == "cmd" and tk.val == r"\underset":
                k = skip_group(skip_group(k + 1))
            elif tk.kind == "cmd" and tk.val in (r"\frac", r"\dfrac", r"\tfrac"):
                # w \frac{Z}{Z_nom}: the numerator is multiplied, the
                # denominator divides (see :func:`denominator_names`)
                if k + 1 >= n or toks[k + 1].kind != "lb":
                    break
                try:
                    end = _group_end(toks, k + 1)
                except _Refuse:
                    break
                m = k + 2
                while m < end:
                    tm = toks[m]
                    if tm.kind == "op" and tm.val in "_^":
                        m = skip_group(m + 1)
                        continue
                    if tm.kind == "name":
                        names.append(tm.val)
                    m += 1
                k = skip_group(end + 1)
            elif tk.kind in ("open", "lb"):
                try:
                    end = _group_end(toks, k)
                except _Refuse:
                    break
                d = 0
                m = k + 1
                while m < end:  # every name of the bracket, outside script groups
                    tm = toks[m]
                    if tm.kind == "op" and tm.val in "_^":
                        m = skip_group(m + 1)
                        continue
                    if tm.kind == "name":
                        names.append(tm.val)
                    m += 1
                del d
                k = end + 1
            else:
                break
        return names

    while i < n:
        t = toks[i]
        if t.kind == "cmd" and t.val in (r"\forall", r"\qquad"):
            in_tail = True
        if t.kind == "cmd" and t.val in (
            r"\sum",
            r"\prod",
            r"\max",
            r"\min",
            r"\bigcup",
            r"\bigcap",
        ):
            i += 1
            while i < n and toks[i].kind == "op" and toks[i].val in "_^":
                i = skip_group(i + 1)
            continue
        if t.kind == "cmd" and t.val == r"\underset":
            i = skip_group(i + 1)
            continue
        if t.kind == "cmd" and t.val in (r"\tag", r"\label"):
            i = skip_group(i + 1)
            continue
        if t.kind != "name":
            i += 1
            continue
        pieces: list[str] = []
        sup: str | None = None
        j = i + 1
        while j < n and toks[j].kind == "op" and toks[j].val in "_^":
            k = skip_group(j + 1)
            if j + 1 >= n:
                break
            first = toks[j + 1]
            if first.kind == "lb" and k - 1 < n:
                inner = row[first.end : toks[k - 1].start]
            else:
                inner = row[first.start : first.end]
            if toks[j].val == "_":
                pieces.extend(_sub_pieces(inner))
            else:
                sup = inner.strip()
            j = k
        coef = j < n and toks[j].kind == "cmd" and toks[j].val == r"\cdot"
        k = j + 1 if coef else j
        # what the occurrence multiplies may sit behind a \sum or inside a
        # bracket: c \sum_{i} x_{i}, M (1 - x_{i})
        hops = 0
        while k < n and hops < 6:
            tk = toks[k]
            if tk.kind == "cmd" and tk.val == r"\sum":
                k += 1
                while k < n and toks[k].kind == "op" and toks[k].val in "_^":
                    k = skip_group(k + 1)
            elif tk.kind == "cmd" and tk.val == r"\underset":
                k = skip_group(skip_group(k + 1))
            elif (
                tk.kind in ("open", "lb")
                or tk.kind == "num"
                or (tk.kind == "op" and tk.val in "+-")
            ):
                if tk.kind in ("num", "op") and hops == 0:
                    break  # a number or sign right after the name: not a product
                k += 1
            else:
                break
            hops += 1
        nxt = toks[k] if k < n else None
        out.append(
            SymbolUse(
                t.val,
                tuple(pieces),
                sup,
                coef,
                in_tail,
                nxt.val if nxt is not None and nxt.kind == "name" else None,
                tuple(product_names(j)),
            )
        )
        i = j
    return out


@dataclass(frozen=True, slots=True)
class RowOutline:
    """The skeleton of one row: its comparators and, per side, the
    identifiers of the algebra (the quantifier tail is left out)."""

    comparators: tuple[str, ...]
    sides: tuple[tuple[SymbolUse, ...], ...]
    #: per side: the side is exactly one identifier occurrence (``u_{i} = ...``)
    alone: tuple[bool, ...]


def outline_row(row: str, symbols: frozenset[str]) -> RowOutline | None:
    """Split a row's algebra at its top-level comparators; ``None`` when the
    row cannot be delimited. ``symbols`` are the names known to be symbols
    (they decide where a tail written without ``\\forall`` starts)."""
    ctx = RowContext(
        params=symbols, variables=frozenset(), indices=frozenset(), shapes={}, bound=frozenset()
    )
    text = _TRAILING_RE.sub("", row.strip().lstrip("&").strip())
    try:
        toks = _lex(text)
        if not toks:
            return None
        alg = toks[: _tail_start(toks, ctx)]
        rels = _relations(alg)
    except _Refuse:
        return None
    bounds = [0]
    for pos, _c, _s in rels:
        bounds.extend((pos, pos + 1))
    bounds.append(len(alg))
    sides: list[tuple[SymbolUse, ...]] = []
    alone: list[bool] = []
    for k in range(0, len(bounds), 2):
        seg = alg[bounds[k] : bounds[k + 1]]
        if not seg:
            sides.append(())
            alone.append(False)
            continue
        src = text[seg[0].start : seg[-1].end]
        uses = tuple(scan_symbols(src))
        sides.append(uses)
        alone.append(len(uses) == 1 and _is_label(seg) and seg[-1].kind != "close")
    return RowOutline(tuple(c for _p, c, _s in rels), tuple(sides), tuple(alone))


# ---------------------------------------------------------------------------
# Expression tree
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Sym:
    name: str
    subs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Mono:
    """``coef * prod(syms)`` under the ``sums`` binders."""

    coef: Fraction
    syms: tuple[_Sym, ...] = ()
    sums: tuple[tuple[str, str], ...] = ()
    #: Symbols that divide (parameter ratios); kept apart from ``syms``.
    dens: tuple[_Sym, ...] = ()
    #: Source text of the binders this term was summed under (widening guard).
    origin: tuple[str, ...] = ()
    #: The term is ``coef * pw``: an absolute value or an extremum of
    #: expressions. It has no canonical spelling of its own; a row may carry
    #: one only where it can be rewritten exactly, anything else is refused.
    pw: _Piecewise | None = None
    #: Restrictions of the sums relative to another index of the row:
    #: ``(letter, relation, other)`` for ``\\sum_{q \\in S, q \\leq s}``.
    where: tuple[tuple[str, str, str], ...] = ()
    #: One entry per binder the term was summed under: the letters the binder
    #: names as its own (``i`` in ``i : (i, j) \\in A``) and the letters only
    #: its condition names (``j``). The row settles what each sum runs over
    #: once its quantifiers are known (:func:`_settle_binders`).
    groups: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = ()
    #: Letters the printed restrictions of its binders name (``p`` in
    #: ``\\sum_{w \\in W_{p}}``): a value folded into one derived parameter
    #: depends on them even where the binder was widened to ``W``.
    named: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _Piecewise:
    r"""``|e|`` (kind ``abs``, one branch), ``max(e_1, ..)`` / ``min(e_1, ..)``,
    or an extremum over a binder (``max_{i \in I} e_i``: one branch, ``binders``)."""

    kind: str
    branches: tuple[tuple[_Mono, ...], ...]
    binders: tuple[tuple[str, str], ...] = ()
    #: As :attr:`_Mono.named`, for the binder of the extremum.
    named: tuple[str, ...] = ()


_IDX_ATOM = r"[A-Za-z]\w*"
#: An index given by a map, ``i_{r}``: its name and its own index.
_MAPPED_PIECE_RE = re.compile(r"([A-Za-z](?:\w*[A-Za-z0-9])?)_\{(.*)\}", re.DOTALL)
_IDX_EXPR_RE = re.compile(rf"^(?:{_IDX_ATOM}(?:\s*[+-]\s*(?:\d+|{_IDX_ATOM}))?|\d+)$")
_LETTERS_RUN_RE = re.compile(r"^[A-Za-z](?:\s+[A-Za-z]\w*)+$")


def _split_top(s: str, seps: str = ",") -> list[str]:
    out: list[str] = []
    depth = 0
    cur: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s) and s[i + 1] in "{}":
            cur.append(s[i : i + 2])
            i += 2
            continue
        if ch in "{([〈":
            depth += 1
        elif ch in "})]〉":
            depth -= 1
        if ch in seps and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    out.append("".join(cur))
    return [x.strip() for x in out]


class _Reader:
    """Recursive-descent reader of one row's algebra."""

    def __init__(self, text: str, toks: list[_Tok], ctx: RowContext, *, widen: bool) -> None:
        self.text = text
        self.toks = toks
        self.ctx = ctx
        self.widen = widen
        self.i = 0
        #: letter -> families seen at its subscript positions in this row
        self.usage: dict[str, set[str]] = {}
        #: letters this row binds (binders and tail); a declared symbol of the
        #: same name must not occur bare in the row (it would be the letter)
        self.shadowed: set[str] = set()
        #: index letters the tail of the row names (the row quantifies them)
        self.outer: set[str] = set()
        #: letters the row is stated for (its tail binds them by a membership): a
        #: set of that name is an element of the row (``a \\in C`` under
        #: ``\\forall C \\in \\mathcal{C}``)
        self.elements: frozenset[str] = frozenset()
        #: the row is an objective: a number, so every letter of it is summed
        self.objective = False
        #: index letters of the summand whose binder is read at the moment
        self.summand: frozenset[str] = frozenset()
        #: letters bound by the sums around the one that is read at the moment
        self.around: frozenset[str] = frozenset()
        #: letters of the row that the printed binder only names in a condition
        self.given: frozenset[str] = frozenset()
        self.widened = False
        #: names the row for derived symbols (shared by the row's sub-readers)
        self.row_id = "row"
        self.counter: list[int] = [0]

    def child(self, toks: list[_Tok]) -> _Reader:
        """A reader over part of this row, sharing what the row accumulates."""
        sub = _Reader(self.text, toks, self.ctx, widen=self.widen)
        sub.usage = self.usage
        sub.shadowed = self.shadowed
        sub.outer = self.outer
        sub.elements = self.elements
        sub.around = self.around
        sub.objective = self.objective
        sub.row_id = self.row_id
        sub.counter = self.counter
        return sub

    # -- token helpers ------------------------------------------------------

    def peek(self, k: int = 0) -> _Tok | None:
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else None

    def take(self) -> _Tok:
        t = self.toks[self.i]
        self.i += 1
        return t

    def at_op(self, val: str) -> bool:
        t = self.peek()
        return t is not None and t.kind == "op" and t.val == val

    def at_cmd(self, *vals: str) -> bool:
        t = self.peek()
        return t is not None and t.kind == "cmd" and t.val in vals

    def group_text(self) -> str:
        """Consume ``{...}`` (or one token) after ``_``/``^``; return the inner source."""
        t = self.peek()
        if t is None:
            raise _Refuse("dangling script")
        if t.kind == "lb":
            j = _group_end(self.toks, self.i)
            inner = self.text[t.end : self.toks[j].start]
            self.i = j + 1
            return inner.strip()
        self.i += 1
        return self.text[t.start : t.end]

    # -- grammar ------------------------------------------------------------

    def expr(self) -> list[_Mono]:
        monos: list[_Mono] = []
        sign = 1
        need = True
        while True:
            t = self.peek()
            if t is not None and t.kind == "op" and t.val in "+-":
                self.take()
                if t.val == "-":
                    sign = -sign
                need = True
                continue
            if t is None or not self.starts_factor(t):
                if need:
                    raise _Refuse("dangling operator")
                break
            if not need:
                break
            monos.extend(_scale(m, Fraction(sign)) for m in self.term())
            sign = 1
            need = False
        return monos

    def starts_factor(self, t: _Tok) -> bool:
        if t.kind in ("num", "name", "open", "lb"):
            return True
        if t.kind == "bar":
            return t.val == "L"
        if t.kind == "cmd":
            return t.val in (
                r"\sum",
                r"\frac",
                r"\dfrac",
                r"\tfrac",
                r"\underset",
                r"\max",
                r"\min",
                r"\casesof",
            )
        return False

    def term(self) -> list[_Mono]:
        acc = self.factor()
        prev_value = _is_index_value(acc)
        while True:
            t = self.peek()
            if t is None:
                break
            if t.kind == "cmd" and t.val == r"\cdot":
                self.take()
                nxt = self.peek()
                if nxt is None or not self.starts_factor(nxt):
                    raise _Refuse("dangling product")
                rhs = self.factor()
                prev_value = _is_index_value(rhs)
                acc = _mul(acc, rhs)
                continue
            if t.kind == "op" and t.val == "/":
                self.take()
                nxt = self.peek()
                if nxt is None or not self.starts_factor(nxt):
                    raise _Refuse("dangling division")
                acc = _div(acc, self.single_denominator(self.factor()))
                prev_value = False
                continue
            if self.starts_factor(t):
                juxtaposed_group = t.kind in ("open", "lb")
                if t.kind == "num" or (len(acc) == 1 and acc[0] == _Mono(Fraction(0))):
                    # "x = 0 or 1": nobody writes 0 x, or x 2 for 2 x
                    raise _Refuse("a number next to a symbol without an operator")
                rhs = self.factor()
                if (prev_value or _is_index_value(rhs)) and not juxtaposed_group:
                    # "P_{u} t" may be the call P(t) with its brackets lost: an
                    # index letter is read as a number only next to an operator,
                    # or next to a symbol that carries the letter already
                    # ("q_{f, l} l": no argument is missing there)
                    value, other = (acc, rhs) if prev_value else (rhs, acc)
                    if not _carries(other, value[0].syms[0].subs[0]):
                        raise _Refuse("index letter next to a symbol without an operator")
                prev_value = _is_index_value(rhs)
                acc = _mul(acc, rhs)
                continue
            break
        return acc

    def factor(self) -> list[_Mono]:
        t = self.take()
        if t.kind == "num":
            return [_Mono(Fraction(t.val))]
        if t.kind == "name" and t.val.lower() in ("max", "min") and not self.ctx.is_symbol(t.val):
            return self.extremum(t.val.lower(), None)
        if t.kind == "cmd" and t.val in (r"\max", r"\min"):
            return self.extremum(t.val[1:], None)
        if t.kind == "name":
            if not self.ctx.is_symbol(t.val) and t.val in self.ctx.bound:
                nxt = self.peek()
                if nxt is None or not (nxt.kind == "op" and nxt.val in "_^"):
                    # a bound index letter used as a number: its value is data
                    # (decided once the row's binders are known)
                    return [_Mono(Fraction(1), (_Sym(_INDEX_VALUE, (t.val,)),))]
            return [_Mono(Fraction(1), (self.symbol(t.val),))]
        if t.kind in ("open", "lb"):
            self.i -= 1
            j = _group_end(self.toks, self.i)
            inner = self.child(self.toks[self.i + 1 : j])
            # a group holding one bare name is that name: {c}_{a}, \left(c\right)_{a}
            only = self.toks[self.i + 1 : j]
            self.i = j + 1
            if len(only) == 1 and only[0].kind == "name" and t.val not in ("⌊", "⌈"):
                return [_Mono(Fraction(1), (self.symbol(only[0].val),))]
            monos = inner.expr()
            if inner.i != len(inner.toks):
                raise _Refuse("unread tokens in group")
            self.widened = self.widened or inner.widened
            if t.val in ("⌊", "⌈"):
                monos = [self.rounded(t.val, monos)]
            nxt = self.peek()
            if nxt is not None and nxt.kind == "op" and nxt.val in "^_":
                raise _Refuse("script on a parenthesised expression")
            return monos
        if t.kind == "bar" and t.val == "L":
            depth = 0
            for j in range(self.i, len(self.toks)):
                tj = self.toks[j]
                if tj.kind in ("open", "lb"):
                    depth += 1
                elif tj.kind in ("close", "rb"):
                    depth -= 1
                elif tj.kind == "bar" and tj.val == "R" and depth == 0:
                    break
            else:
                raise _Refuse("unclosed absolute value")
            card = self.cardinality(self.toks[self.i : j])
            if card is not None:
                self.i = j + 1
                return [_Mono(Fraction(1), (card,))]
            inner = self.child(self.toks[self.i : j])
            monos = inner.expr()
            if inner.i != len(inner.toks):
                raise _Refuse("unread tokens in absolute value")
            self.widened = self.widened or inner.widened
            self.i = j + 1
            return [_Mono(Fraction(1), pw=_Piecewise("abs", (tuple(monos),)))]
        if t.kind == "cmd" and t.val == r"\casesof":
            return self.cases_terms()
        if t.kind == "cmd" and t.val == r"\sum":
            return self.bigsum(None)
        if t.kind == "cmd" and t.val == r"\underset":
            nxt = self.peek()
            if nxt is None or nxt.kind != "lb":
                raise _Refuse("underset without argument")
            binder = self.group_text()
            op = re.sub(
                r"\\(?:text|mathrm|mathit|mathbf|operatorname)\s*\{([^{}]*)\}",
                r"\1",
                self.group_text(),
            )
            op = op.replace(" ", "").lstrip("\\").lower()
            if op == "sum":
                return self.bigsum(binder)
            if op in ("max", "min"):
                return self.extremum(op, binder)
            raise _Refuse(f"underset over {op!r}")
        if t.kind == "cmd" and t.val in (r"\frac", r"\dfrac", r"\tfrac"):
            num = self.braced_expr()
            den = self.braced_expr()
            return _div(num, self.single_denominator(den))
        raise _Refuse(f"no rule for token {t.val!r}")

    def single_denominator(self, den: list[_Mono]) -> list[_Mono]:
        """A denominator that is a sum of parameter terms is itself one
        (derived) parameter: ``(T_max - T_min)`` under a fraction bar."""
        if any(m.pw is not None for m in den):
            if _names_a_variable(den, self.ctx):
                raise _Refuse("division by a variable")
            den = _data_extrema([den], self)[0]
        if len(den) <= 1:
            return den
        ctx = self.ctx
        parts: list[str] = []
        define: list[str] = []
        exprs: list[str] = []
        shape: list[str] = []
        for m in den:
            if m.sums or m.dens or any(s.name in ctx.variables for s in m.syms) or m.coef == 0:
                raise _Refuse("division by a sum")
            sign = "m" if m.coef < 0 else "p"
            mag = abs(m.coef)
            names = ([_num_ident(mag)] if mag != 1 or not m.syms else []) + [s.name for s in m.syms]
            parts.append(sign + "_" + "_x_".join(names))
            define.append(
                ("- " if m.coef < 0 else "+ ")
                + " * ".join(
                    ([_num_text(mag)] if mag != 1 or not m.syms else []) + [s.name for s in m.syms]
                )
            )
            for s in m.syms:
                fshape = ctx.shape(s.name)
                if len(fshape) != len(s.subs):
                    raise _Refuse("division by a sum")
                for fam, e in zip(fshape, s.subs, strict=True):
                    if e not in exprs:
                        exprs.append(e)
                        shape.append(fam)
        name = "sum_" + "_".join(parts)
        if ctx.is_symbol(name) and name not in ctx.derived:
            if not (name in ctx.params and ctx.shape(name) == tuple(shape)):
                raise _Refuse("division by a sum")
        else:
            ctx.derived[name] = (tuple(shape), " ".join(define).lstrip("+ "))
        return [_Mono(Fraction(1), (_Sym(name, tuple(exprs)),))]

    def cases_terms(self) -> list[_Mono]:
        """``\\casesof{v_1}{c_1}{v_2}{c_2}..``: a value that depends on a
        condition over the indices. When every branch value is free of
        variables (``1``, ``-1``, ``0``; ``\\gamma``, ``-\\gamma``, ``0``)
        the whole distinction is data: one derived parameter over the index
        letters its conditions and values name. Branches that hold variables
        are summed, each term with a derived 0/1 parameter that is one exactly
        where the condition of its branch holds."""
        ctx = self.ctx
        branches: list[tuple[list[_Mono], str]] = []
        while True:
            t = self.peek()
            if t is None or t.kind != "lb":
                break
            j = _group_end(self.toks, self.i)
            value = self.child(self.toks[self.i + 1 : j])
            monos = value.expr() if value.toks else []
            if value.i != len(value.toks):
                raise _Refuse("unread tokens in a case value")
            self.widened = self.widened or value.widened
            self.i = j + 1
            t = self.peek()
            if t is None or t.kind != "lb":
                raise _Refuse("case without a condition")
            j = _group_end(self.toks, self.i)
            cond = self.text[t.end : self.toks[j].start]
            self.i = j + 1
            branches.append((monos, cond))
        if len(branches) < 2:
            raise _Refuse("case distinction with fewer than two branches")
        # the letters each condition tests; "otherwise" tests what the others do
        tested = [self.case_letters(cond) for _monos, cond in branches]
        if not any(_ELSE_RE.search(_case_text(c)) for _m, c in branches):
            # where no condition holds the print states nothing, the row does
            self.widened = True
        everywhere = list(dict.fromkeys(x for letters in tested for x in letters))
        constant = not any(
            m.sums or m.pw is not None or any(ctx.is_var(x.name) for x in (*m.syms, *m.dens))
            for monos, _cond in branches
            for m in monos
        )
        self.counter[0] += 1
        name = f"case_{self.row_id}_{self.counter[0]}"
        if constant:
            letters: dict[str, None] = {}
            for (monos, _cond), own in zip(branches, tested, strict=True):
                for sym in (x for m in monos for x in (*m.syms, *m.dens)):
                    if not ctx.is_symbol(sym.name):
                        raise _Refuse("case value holds an index letter")
                    for piece in sym.subs:
                        for atom in re.findall(_IDX_ATOM, piece):
                            if atom in ctx.bound and not ctx.is_symbol(atom):
                                letters.setdefault(atom)
                letters.update(dict.fromkeys(own))
            what = f"value by index condition, {len(branches)} cases, of the row {self.row_id}"
            return [_Mono(Fraction(1), (self.case_symbol(name, list(letters), what),))]
        out: list[_Mono] = []
        for k, (monos, cond) in enumerate(branches, start=1):
            if any(m.pw is not None for m in monos):
                raise _Refuse("case value holds an extremum")
            what = f"1 where {' '.join(cond.split())}, else 0 (case {k} of the row {self.row_id})"
            factor = self.case_symbol(f"{name}_is_{k}", tested[k - 1] or everywhere, what)
            for m in monos:
                if {letter for letter, _fam in m.sums} & set(factor.subs):
                    raise _Refuse("a case condition names a letter its value sums over")
                if m.coef != 0:
                    out.append(replace(m, syms=(factor, *m.syms)))
        return out

    def case_letters(self, cond: str) -> list[str]:
        """The index letters a case condition tests. It must be a test over
        the row's index letters and declared data. Prose ("if activity a is
        maintained") describes what a variable means; such a row is a
        definition in words, not a constraint, and is left alone."""
        ctx = self.ctx
        letters: list[str] = []
        cond = _case_text(cond)
        # an undeclared plain name an index letter is compared with for
        # equality is a fixed element of the letter's family (i = o)
        elements: set[str] = set()
        for em in _CASE_ELEMENT_RE.finditer(cond):
            for letter, other in ((em.group(1), em.group(2)), (em.group(2), em.group(1))):
                if letter in ctx.bound and not ctx.is_symbol(letter):
                    elements.add(other)
        member = False  # behind a membership sign the next name is a set
        names = 0  # names in a row with nothing between them: a sentence
        for tok in _lex(cond):
            if tok.val == r"\cdot":
                continue
            word = tok.kind == "name" and tok.val.lower() not in _CASE_WORDS
            names = names + 1 if word else 0
            if names > 2 or (word and _GLUED_CONDITION_RE.fullmatch(tok.val)):
                raise _Refuse("case condition in words")
            if tok.kind == "text":
                if set(re.findall(r"[A-Za-z]+", tok.val.lower())) - _CASE_WORDS:
                    raise _Refuse("case condition in words")
            elif tok.kind == "cmd" and tok.val in (r"\in", r"\notin"):
                member = True
            elif tok.kind == "name":
                if tok.val.lower() in _CASE_WORDS:
                    continue
                if member:
                    member = False
                    continue
                if ctx.is_var(tok.val):
                    raise _Refuse("case condition tests a variable")
                if tok.val in ctx.bound and not ctx.is_symbol(tok.val):
                    if tok.val not in letters:
                        letters.append(tok.val)
                elif not (ctx.is_symbol(tok.val) or tok.val in ctx.indices or tok.val in elements):
                    raise _Refuse(f"case condition names {tok.val!r}, which is not declared")
        return letters

    def rounded(self, bracket: str, monos: list[_Mono]) -> _Mono:
        """``\\lfloor e \\rfloor`` and ``\\lceil e \\rceil`` with ``e`` free of
        variables: a number the data fixes, one derived parameter over the
        letters of ``e``. The rounding of a variable is no linear term."""
        if _names_a_variable(monos, self.ctx):
            raise _Refuse("rounding of a variable")
        word = "down" if bracket == "⌊" else "up"
        return self.data_value(f"rounded_{word}", monos, f"an expression of data rounded {word}")

    def data_value(self, kind: str, monos: list[_Mono], what: str) -> _Mono:
        """One derived parameter for a value of ``monos``, which hold no
        variable, over the letters they leave free."""
        letters: dict[str, None] = {}
        for m in monos:
            letters.update(dict.fromkeys(_free_letters(m, self.ctx)))
            letters.update(dict.fromkeys(_named_letters(m)))
        self.counter[0] += 1
        name = f"{kind}_{self.row_id}_{self.counter[0]}"
        what = f"{what}, of the row {self.row_id}"
        return _Mono(Fraction(1), (self.case_symbol(name, list(letters), what),))

    def case_symbol(self, name: str, letters: list[str], what: str) -> _Sym:
        """The derived parameter ``name`` over the families of ``letters``."""
        ctx = self.ctx
        shape: list[str] = []
        for letter in letters:
            fams = self.usage.get(letter)
            fam = next(iter(fams)) if fams and len(fams) == 1 else ctx.letter_family.get(letter)
            if fam is None:
                raise _Refuse(f"no family for the letter {letter!r} of a case distinction")
            shape.append(fam)
        if ctx.is_symbol(name) and name not in ctx.derived:
            if not (name in ctx.params and ctx.shape(name) == tuple(shape)):
                raise _Refuse(f"derived name {name!r} collides with a declared symbol")
        else:
            ctx.derived[name] = (tuple(shape), what)
        return _Sym(name, tuple(letters))

    def cardinality(self, toks: list[_Tok]) -> _Sym | None:
        """``|S|`` with ``S`` an index family (or a labelled or indexed subset
        of one, ``|E^{stop}_{f}|``) is a number the data fixes: the derived
        parameter ``card_S``. ``None`` when the bars hold anything else."""
        ctx = self.ctx
        wrappers = 0
        i = 0
        while (
            i + 1 < len(toks)
            and toks[i].kind == "cmd"
            and toks[i].val in _SET_WRAPPERS
            and toks[i + 1].kind == "lb"
        ):
            i += 2
            wrappers += 1
        if i >= len(toks) or toks[i].kind != "name":
            return None
        name = toks[i].val
        base = re.sub(r"_.*$", "", name)
        # A family whose name is also a scalar parameter (the horizon T next
        # to the periods \mathcal{T}): between bars it is the set.
        homonym = name in ctx.indices and ctx.is_param(name) and not ctx.shape(name)
        if (ctx.is_symbol(name) and not homonym) or not (
            name in ctx.indices or base in ctx.indices
        ):
            return None
        i += 1 + wrappers
        if any(t.kind != "rb" for t in toks[i - wrappers : i]):
            return None
        pieces: list[str] = []
        while i < len(toks) and toks[i].kind == "op" and toks[i].val == "_":
            if i + 1 < len(toks) and toks[i + 1].kind == "lb":
                end = _group_end(toks, i + 1)
                pieces.extend(_sub_pieces(self.text[toks[i + 1].end : toks[end].start]))
                i = end + 1
            else:
                return None
        if i != len(toks):
            return None
        shape: list[str] = []
        for piece in pieces:
            fam = ctx.letter_family.get(piece)
            if fam is None:
                return None
            shape.append(fam)
        derived = "card_" + name
        if ctx.is_symbol(derived) and derived not in ctx.derived:
            if not (derived in ctx.params and ctx.shape(derived) == tuple(shape)):
                return None
        else:
            known = ctx.derived.get(derived)
            if known is not None and known[0] != tuple(shape):
                return None
            ctx.derived[derived] = (tuple(shape), f"number of elements of {name}")
        return _Sym(derived, tuple(pieces))

    def extremum(self, kind: str, binder: str | None) -> list[_Mono]:
        """``max \\{a, b\\}``, ``\\max_{i \\in I} e_i``, ``\\underset{i}{max} e_i``."""
        if binder is None and self.at_op("_"):
            self.take()
            binder = self.group_text()
        nxt = self.peek()
        if nxt is None:
            raise _Refuse("extremum without arguments")
        branches: list[list[_Mono]] | None = None
        if nxt.kind == "open":
            j = _group_end(self.toks, self.i)
            inner = self.toks[self.i + 1 : j]
            depths = _depths(inner)
            parts: list[list[_Tok]] = [[]]
            for tok, d in zip(inner, depths, strict=True):
                if d == 0 and tok.kind == "op" and tok.val == ",":
                    parts.append([])
                else:
                    parts[-1].append(tok)
            if len(parts) >= 2:
                branches = []
                for part in parts:
                    sub = self.child(part)
                    if not part:
                        raise _Refuse("empty argument of an extremum")
                    branches.append(sub.expr())
                    if sub.i != len(sub.toks):
                        raise _Refuse("unread tokens in an extremum")
                    self.widened = self.widened or sub.widened
                self.i = j + 1
        if branches is None:
            if binder is None:
                raise _Refuse("extremum of one expression without a binder")
            if not self.starts_factor(nxt):
                raise _Refuse("extremum without a body")
            branches = [self.term()]
        pairs: list[tuple[str, str]] = []
        named: tuple[str, ...] = ()
        if binder is not None:
            printed, binder = _kept_binder(binder)
            pairs, widened = _binder_clauses(binder, None, self, tail=False)
            self.widened = self.widened or widened
            named = self.restriction_letters(printed, pairs)
        pw = _Piecewise(kind, tuple(tuple(b) for b in branches), tuple(pairs), named)
        return [_Mono(Fraction(1), pw=pw)]

    def braced_expr(self) -> list[_Mono]:
        t = self.peek()
        if t is None or t.kind != "lb":
            raise _Refuse("fraction without braces")
        j = _group_end(self.toks, self.i)
        inner = self.child(self.toks[self.i + 1 : j])
        monos = inner.expr()
        if inner.i != len(inner.toks):
            raise _Refuse("unread tokens in fraction")
        self.widened = self.widened or inner.widened
        self.i = j + 1
        return monos

    def bigsum(self, binder: str | None) -> list[_Mono]:
        upper = None
        if binder is None:
            if not self.at_op("_"):
                raise _Refuse("sum without binder")
            self.take()
            binder = self.group_text()
        if self.at_op("^"):
            self.take()
            upper = self.group_text()
        nxt = self.peek()
        if nxt is None or not self.starts_factor(nxt):
            raise _Refuse("sum without body")
        # The body is read first so the binder letters can take their family
        # from the declared shapes of the symbols they index.
        known = self.around
        own = _membership_letters(binder, ranges=True)
        self.around = known | _membership_letters(binder)
        body = self.term()
        while sign := self.goes_on(own - known):
            # \sum_{i} T_{i} z_{i} + x_{i}: nothing else binds the i of x_{i}
            self.take()
            body = [*body, *(_scale(m, Fraction(sign)) for m in self.term())]
        self.around = known
        if _NAMED_PAIR_RE.search(binder) and all(m.pw is None for m in body):
            # \sum_{a = (i, j) \in A} w_{a} (p_{j} - p_{i}): each term is summed
            # over a and the members of the pair that it names itself
            return [out for m in body for out in self.summed([m], binder, upper)]
        return self.summed(body, binder, upper)

    def goes_on(self, letters: set[str]) -> int:
        """The sign of the next summand if it belongs to the sum that is read at
        the moment (else 0): it holds no sum, and it is indexed by every letter
        of this one although the row does not quantify them."""
        t = self.peek()
        if t is None or t.kind != "op" or t.val not in "+-" or not letters or letters & self.outer:
            return 0
        toks = self.toks[self.i + 1 :]
        ends = [
            k
            for k, (x, depth) in enumerate(zip(toks, _depths(toks), strict=True))
            if not depth and x.kind == "op" and x.val in "+-"
        ]
        summand = toks[: ends[0]] if ends else toks
        if any(x.kind == "cmd" and x.val in (r"\sum", r"\underset") for x in summand):
            return 0
        return (-1 if t.val == "-" else 1) if letters <= _script_letters(summand) else 0

    def summed(self, body: list[_Mono], binder: str, upper: str | None) -> list[_Mono]:
        """The terms of ``body`` under the sum that ``binder`` prints."""
        printed, binder = _kept_binder(binder)
        self.summand = _letters_of(body, self)
        self.given = _given_letters(printed, self)
        factors: list[_Sym] = []
        narrow: list[tuple[str, tuple[str, ...]]] | None = (
            [] if _NARROWING[0] and upper is None and _holds_variable(body, self.ctx) else None
        )
        shadowed, derived = set(self.shadowed), dict(self.ctx.derived)
        try:
            if narrow is None:
                raise _Refuse("no narrowing")
            pairs, widened = _binder_clauses(printed, upper, self, tail=False, narrow=narrow)
            factors = _indicators(narrow, pairs, self, body)
            binder = printed
        except _Refuse:
            # no factor: the binder as the normalizer widened it, read with the
            # reader's state of before the attempt, so exactly as before
            self.shadowed.clear()
            self.shadowed.update(shadowed)
            self.ctx.derived.clear()
            self.ctx.derived.update(derived)
            pairs, widened = _binder_clauses(binder, upper, self, tail=False)
            factors = []
        if factors:
            _NARROWED[0] += 1
            body = [replace(m, syms=(*factors, *m.syms)) for m in body]
        self.widened = self.widened or widened
        named = self.restriction_letters(printed, pairs)
        where = _sum_restrictions(binder, upper, pairs, self)
        letters = [p[0] for p in pairs]
        roles = _binder_groups(binder, letters) if upper is None else ((tuple(letters), ()),)
        out: list[_Mono] = []
        for m in body:
            again = [letter for letter in letters if letter in dict(m.sums)]
            if again:
                # an inner binder may name a letter of this sum in its
                # condition or in a tuple with letters of its own
                # (\sum_{i} \sum_{j : (i, j) \in A}, \sum_{i} \sum_{(i, j) \in A}):
                # it is this sum's letter there. Anything else rebinds a letter.
                for letter in again:
                    home = next(g for g in m.groups if letter in g[0] or letter in g[1])
                    if letter in home[0] and all(x in again for x in home[0]):
                        raise _Refuse("nested sums reuse a binder letter")
                m = _drop_letters(m, again)
            src = " ".join(binder.split()) + ("^" + " ".join(upper.split()) if upper else "")
            out.append(
                replace(
                    m,
                    sums=tuple(pairs) + m.sums,
                    origin=(src, *m.origin),
                    where=tuple(where) + m.where,
                    groups=(*roles, *m.groups),
                    named=(*named, *m.named),
                )
            )
        return out

    def script_at(self, i: int) -> bool:
        """Whether the token at ``i`` starts a subscript or superscript."""
        return i < len(self.toks) and self.toks[i].kind == "op" and self.toks[i].val in "_^"

    def restriction_letters(self, printed: str, pairs: list[tuple[str, str]]) -> tuple[str, ...]:
        """Index letters a printed binder names besides the ones it binds."""
        ctx = self.ctx
        own = {letter for letter, _fam in pairs}

        def names(x: str) -> bool:
            if x in own or ctx.is_symbol(x):
                return False
            # a set and a letter may share a name: the cycle C and its arcs C^{+}
            here = x in self.usage or x in self.outer
            return (x in ctx.bound and x not in ctx.indices) or here

        found: dict[str, None] = {}
        for x in re.findall(r"(?<![\\\w])[A-Za-z]\w*(?![\w{])(?!\s*_\s*\{)", printed):
            if names(x):
                found.setdefault(x)
            elif x not in ctx.indices:
                # C_plus: a set whose name has swallowed a letter of the row
                found.update(
                    (part, None) for part in x.split("_")[:-1] if part in self.usage and names(part)
                )
        return tuple(found)

    def symbol(self, name: str) -> _Sym:
        ctx = self.ctx
        if _REMAINDER_RE.fullmatch(name):
            raise _Refuse(f"{name!r} is an operation, not a factor")
        if not ctx.is_symbol(name):
            raise _Refuse(f"undeclared symbol {name!r}")
        subs: list[str] = []
        while True:
            t = self.peek()
            if t is None:
                break
            if t.kind == "op" and t.val == "_":
                self.take()
                subs.extend(_sub_pieces(self.group_text()))
                continue
            if t.kind == "op" and t.val == "^":
                self.take()
                sup = self.group_text()
                pieces = _sub_pieces(sup)
                if not pieces or not all(self.index_like(p, nested=True) for p in pieces):
                    raise _Refuse(f"superscript {sup!r} on {name!r}")
                if any(re.fullmatch(r"\d+", p) for p in pieces):
                    raise _Refuse(f"power {sup!r} on {name!r}")
                subs.extend(pieces)
                continue
            if t.kind == "open" and name.lower() in NONLINEAR_FUNCTIONS:
                raise _Refuse(f"{name!r} is a function that is not linear")
            if t.kind == "open" and t.val == "(":
                j = _group_end(self.toks, self.i)
                inner = self.text[t.end : self.toks[j].start].strip()
                if inner.isdigit() and not self.script_at(j + 1):
                    # z_{i} (1): the element 1, or the value at 1, never z times 1
                    if len(subs) + 1 != len(ctx.shape(name)):
                        raise _Refuse(f"{name!r} is read at {inner!r}, which it has no index for")
                    subs.append(inner)
                    self.i = j + 1
                    continue
                args = [_norm_piece(a) for a in _split_top(inner, ",;")]
                if args and all(self.index_like(a, nested=True) for a in args):
                    subs.extend(args)
                    self.i = j + 1
                    continue
                if _is_one_symbol(self.toks[self.i + 1 : j]) and not self.script_at(j + 1):
                    # F (x_{i}): a factor is not put in brackets of its own
                    raise _Refuse(f"{name!r} is a function of {inner!r}")
                if subs and len(subs) < len(ctx.shape(name)) and self.holds_letter(inner):
                    # x_{k} (t + a_{k}) with x declared over two families: the
                    # bracket is the missing index, never a factor
                    raise _Refuse(f"{name!r} is called with an argument that is no index")
            if (
                t.kind == "name"
                and t.val in ctx.bound
                and not ctx.is_symbol(t.val)
                and len(subs) < len(ctx.shape(name))
            ):
                # x_{i} t: a call argument whose parentheses an earlier rule removed
                subs.append(t.val)
                self.take()
                continue
            break
        subs = self.split_runs(subs)  # in the printed order, whatever is declared
        for piece in subs:
            if not _PIECE_OK_RE.fullmatch(piece):
                raise _Refuse(f"subscript {piece!r} on {name!r} is not an index expression")
        shape = ctx.shape(name)
        for pos, piece in enumerate(subs):
            m = re.match(_IDX_ATOM, piece)
            at = _MAPPED_PIECE_RE.match(piece)
            if at and ctx.is_var(at.group(1)) and re.search(r"[A-Za-z]", at.group(2)):
                # f (v_{b}): a function of a decision, not a value read at an
                # index; d_{1} next to a variable d is the first of the indices d
                raise _Refuse(f"{name!r} is read at the decision {at.group(1)!r}")
            if m and len(subs) == len(shape):
                # x_{i, j, t} of an x declared over two families: its places
                # say nothing about the letters
                self.usage.setdefault(m.group(), set()).add(shape[pos])
        return _Sym(name, tuple(subs))

    def holds_letter(self, source: str) -> bool:
        """Whether an index letter stands by itself in ``source``."""
        depth = 0
        for t in _lex(source):
            if t.kind == "lb":
                depth += 1
            elif t.kind == "rb":
                depth -= 1
            elif depth or t.kind != "name":
                continue
            elif t.val in self.ctx.bound and not self.ctx.is_symbol(t.val):
                return True
        return False

    def index_like(self, piece: str, *, nested: bool) -> bool:
        """A subscript-position expression: a bound letter (with an offset) or,
        when ``nested``, a declared symbol indexed by bound letters."""
        p = " ".join(piece.split())
        ctx = self.ctx
        m = re.fullmatch(rf"({_IDX_ATOM})(?:\s*[+-]\s*(\d+|{_IDX_ATOM}))?", p)
        if m:
            base = m.group(1)
            return base in ctx.bound and not ctx.is_symbol(base)
        if nested:
            m2 = re.fullmatch(rf"({_IDX_ATOM})_\{{([^{{}}]*)\}}", p)
            if m2 and (ctx.is_symbol(m2.group(1)) or m2.group(1) in ctx.bound):
                return all(
                    re.fullmatch(_IDX_ATOM, q.strip()) is not None for q in _split_top(m2.group(2))
                )
        return False

    def split_runs(self, subs: list[str]) -> list[str]:
        """Spaced or glued index letters are one index each: ``x_{i j, k}`` and
        ``x_{ij, k}`` (with i and j bound, ``ij`` itself not) are ``x_{i, j, k}``."""
        ctx = self.ctx
        out: list[str] = []
        for piece in subs:
            parts: list[str] | None = None
            if _LETTERS_RUN_RE.fullmatch(piece):
                parts = piece.split()
            elif (
                re.fullmatch(r"[A-Za-z]{2,}", piece)
                and piece not in ctx.bound
                and not ctx.is_symbol(piece)
                and piece.lower() not in SCRIPT_LABELS
                and not spells_greek(piece)
            ):
                parts = list(piece)
            if parts and all(q in ctx.bound and not ctx.is_symbol(q) for q in parts):
                out.extend(parts)
            else:
                out.append(piece)
        return out


_MATHIT_RE = re.compile(r"\\mathit\{([^{}]*)\}")
_PIECE_OK_RE = re.compile(
    r"^(?:[A-Za-z]\w*(?:_\{(?:[A-Za-z0-9_, +-]|\{[A-Za-z0-9_, +-]*\})*\})?|\d+"
    r"|\\left\|\s*[A-Za-z]\w*\s*\\right\|)"
    r"(?:\s*[+-]\s*(?:\d+|[A-Za-z]\w*))?$"
)


def _norm_piece(piece: str) -> str:
    r"""One subscript piece in plain spelling: ``\mathit{a}`` -> ``a``,
    redundant braces and a stray leading ``_`` removed."""
    p = " ".join(piece.split())
    p = _MATHIT_RE.sub(lambda m: m.group(1).replace("\\_", "_").replace(" ", ""), p)
    while True:
        m = re.fullmatch(r"_?\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", p)
        if m is None:
            break
        p = m.group(1).strip()
    # a prime the source wrote apart from its letter: "j '" and v^{^{' '}}
    pm = re.fullmatch(r"([A-Za-z]\w*)\s*(?:\^\{\s*\^?\{?)?((?:\s*')+)\s*\}?\}?", p)
    if pm is not None:
        p = pm.group(1) + "p" * pm.group(2).count("'")
    # an index given by a labelled map, s_{r}^{d} or i_{a}^{+}: the label is
    # part of the map's name (s_d_{r}, i_plus_{a}), as for any symbol
    lm = re.fullmatch(r"([A-Za-z]\w*)(_\{[^{}]*\})\^\{?\s*([A-Za-z]\w*|[+*-])\s*\}?", p)
    if lm is not None:
        word = {"+": "plus", "-": "minus", "*": "star"}.get(lm.group(3), lm.group(3))
        p = f"{lm.group(1)}_{word}{lm.group(2)}"
    return p


_TUPLE_PIECE_RE = re.compile(
    r"^(?:\\left\s*)?[(〈\[]\s*(.*?)\s*(?:\\right\s*)?[)〉\]]$|^\\left\\langle\s*(.*?)\s*\\right\\rangle$"
)
_CASE_WORDS = frozenset({"if", "otherwise", "for", "and", "or", "else", "when"})
_CASE_GAP = r"\s*(?:\\cdot\s*|\s)"
_SPACED_CASE_WORD_RE = re.compile(
    r"(?<![A-Za-z\\])("
    + "|".join(_CASE_GAP.join(w) for w in ("if", "otherwise"))
    + r")(?![A-Za-z])"
)
#: a sentence printed letter by letter that an earlier rule took for one name
_GLUED_CONDITION_RE = re.compile(r"(?:if|when|otherwise)[a-z]{4,}")
_ELSE_RE = re.compile(r"(?<![A-Za-z])(?:otherwise|else)(?![A-Za-z])", re.IGNORECASE)
_CASE_ELEMENT_RE = re.compile(
    r"(?<![\w\\{^])([A-Za-z]\w*)\s*(?:=|\\neq?(?![A-Za-z]))\s*([A-Za-z]\w*)(?!\s*[\w_^{(]|\s*\\left)"
)
#: One index of a run: a letter, a mapped index ``i_{r}`` (its name does not end
#: in the underscore of its own subscript), a number.
_RUN_MEMBER = r"(?:[A-Za-z](?:\w*[A-Za-z0-9])?(?:_\{[^{}]*\})?|\d+)"
_CALL_PIECE_RE = re.compile(
    r"^([A-Za-z]\w*(?:_\{[A-Za-z0-9_, +-]*\})?)\s*(?:\\left\s*)?\(\s*((?:[A-Za-z0-9_, +-]|\{[A-Za-z0-9_, +-]*\})*?)\s*(?:\\right\s*)?\)$"
)


def _sub_pieces(inner: str) -> list[str]:
    """The index expressions of one script group, in plain spelling.

    A tuple written inside a subscript groups indices (``d_{(v, s)}`` is
    ``d_{v, s}``); an index given by a map in function notation
    (``q_{i, t(\\delta)}``) is spelled like the subscripted form
    ``t_{\\delta}``; identifiers separated by spaces are separate indices
    (the MathML-derived spelling of ``x_{ij}``). A number and a capital between
    two commas are one element, ``d_{k, 2 N}`` the last station of a line that
    runs over ``S`` stations in each direction.
    """
    out: list[str] = []
    pieces = _split_top(inner)
    for raw in pieces:
        if not raw.strip():
            continue
        p = _norm_piece(raw)
        multiple = re.fullmatch(r"(\d+)\s+([A-Za-z])", p) if len(pieces) > 1 else None
        if multiple is not None:
            if multiple.group(2).islower():
                raise _Refuse("a multiple of an index letter in an index place")
            out.append(f"n{multiple.group(1)}_{multiple.group(2)}")
            continue
        tm = _TUPLE_PIECE_RE.fullmatch(p)
        if tm is not None and "," in (tm.group(1) or tm.group(2) or ""):
            out.extend(_sub_pieces(tm.group(1) or tm.group(2)))
            continue
        cm = _CALL_PIECE_RE.fullmatch(p)
        if cm is not None and cm.group(2):
            head = re.fullmatch(r"([A-Za-z]\w*)(?:_\{([^{}]*)\})?", cm.group(1))
            assert head is not None
            args = [a.strip() for a in ((head.group(2) or "") + "," + cm.group(2)).split(",")]
            p = head.group(1) + "_{" + ",".join(a for a in args if a) + "}"
        if "," in p and "{" not in p:
            out.extend(q.strip() for q in p.split(",") if q.strip())
        elif re.search(r"[A-Za-z]", p) and re.fullmatch(rf"{_RUN_MEMBER}(?:\s+{_RUN_MEMBER})+", p):
            # letters (and fixed elements) written apart: i j, 1 k f
            out.extend(re.findall(_RUN_MEMBER, p))
        else:
            out.append(p)
    return out


def _scale(m: _Mono, k: Fraction) -> _Mono:
    return replace(m, coef=m.coef * k)


def _mul(a: list[_Mono], b: list[_Mono]) -> list[_Mono]:
    out: list[_Mono] = []
    for x in a:
        for y in b:
            xl = {s[0] for s in x.sums}
            yl = {s[0] for s in y.sums}
            if xl & yl:
                raise _Refuse("product of sums over the same letter")
            # a factor outside a sum must not use the sum's bound letter
            for letters, other in ((yl, x), (xl, y)):
                for sym in other.syms + other.dens:
                    for piece in sym.subs:
                        if set(re.findall(_IDX_ATOM, piece)) & letters:
                            raise _Refuse("free letter captured by a sum binder")
            if x.pw is not None and y.pw is not None:
                raise _Refuse("product of piecewise terms")
            out.append(
                _Mono(
                    x.coef * y.coef,
                    x.syms + y.syms,
                    x.sums + y.sums,
                    x.dens + y.dens,
                    x.origin + y.origin,
                    x.pw or y.pw,
                    x.where + y.where,
                    x.groups + y.groups,
                    x.named + y.named,
                )
            )
    return out


def _div(a: list[_Mono], b: list[_Mono]) -> list[_Mono]:
    if len(b) != 1 or b[0].sums:
        raise _Refuse("division by a sum")
    d = b[0]
    if d.pw is not None:
        raise _Refuse("division by an extremum")
    if d.coef == 0:
        raise _Refuse("division by zero")
    if d.dens:
        raise _Refuse("nested division")
    out: list[_Mono] = []
    for x in a:
        xl = {s[0] for s in x.sums}
        above, below = list(x.syms), list(x.dens)
        for sym in d.syms:
            for piece in sym.subs:
                if set(re.findall(_IDX_ATOM, piece)) & xl:
                    raise _Refuse("free letter captured by a sum binder")
            if sym in above:
                above.remove(sym)  # T / T, a factor above and below the bar
            else:
                below.append(sym)
        out.append(replace(x, coef=x.coef / d.coef, syms=tuple(above), dens=tuple(below)))
    return out


# ---------------------------------------------------------------------------
# Binders and quantifier tails
# ---------------------------------------------------------------------------


def _power(toks: list[_Tok]) -> int | None:
    """The numeral a set name carries as its superscript (``R_{b}^{2}``: 2)."""
    for a, b, *rest in zip(toks, toks[1:], toks[2:], toks[3:], strict=False):
        if a.kind == "op" and a.val == "^" and b.kind == "lb" and rest[1].kind == "rb":
            return int(rest[0].val) if rest[0].val.isdigit() else None
    return None


def _family_name(toks: list[_Tok], text: str) -> tuple[str, int] | None:
    """``(family, tokens consumed)`` when ``toks`` starts with a set name:
    ``I``, ``\\mathcal{I}``, ``\\mathbf{\\mathcal{I}}``."""
    i = 0
    wrappers = 0
    while (
        i + 1 < len(toks)
        and toks[i].kind == "cmd"
        and toks[i].val in _SET_WRAPPERS
        and toks[i + 1].kind == "lb"
    ):
        i += 2
        wrappers += 1
    if i < len(toks) and toks[i].kind == "name":
        name = toks[i].val
        i += 1
        for _ in range(wrappers):
            if i < len(toks) and toks[i].kind == "rb":
                i += 1
            else:
                return None
        return name, i
    return None


#: Whether restrictions are kept as 0/1 factors in the current reading, and how
#: many were (``canonicalize_row`` reads a row again without them on refusal).
_NARROWING: list[bool] = [True]
_NARROWED: list[int] = [0]


#: ``a = (i, j)`` in a binder: an element and the pair it stands for.
_NAMED_PAIR_RE = re.compile(r"[A-Za-z]\w*\s*=\s*(?:\\left\s*)?\(")
_KEPT_BASE_RE = re.compile(r"(\\mathcal\{[^{}]*\}|\\mathit\{[^{}]*\}|[A-Za-z]\w*)\s*$")


def _kept_binder(binder: str) -> tuple[str, str]:
    """``(printed, widened)`` spellings of a sum binder that the normalizer
    widened with the printed set kept in a marker (``W\\keptset{W_{p}}``);
    both are ``binder`` when it has no marker."""
    mark = "\\keptset{"
    if mark not in binder:
        return binder, binder
    printed: list[str] = []
    widened: list[str] = []
    i = 0
    while True:
        j = binder.find(mark, i)
        if j < 0:
            printed.append(binder[i:])
            widened.append(binder[i:])
            return "".join(printed), "".join(widened)
        k, depth = j + len(mark) - 1, 0
        while k < len(binder):
            depth += {"{": 1, "}": -1}.get(binder[k], 0)
            if depth == 0:
                break
            k += 1
        head = binder[i:j]
        base = _KEPT_BASE_RE.search(head)
        widened.append(head)
        printed.append(head[: base.start()] if base else head)
        printed.append(binder[j + len(mark) : k])
        i = k + 1


def _letters_of(body: list[_Mono], rd: _Reader) -> frozenset[str]:
    """The index letters a summand names in the slots of its symbols."""
    if any(m.pw is not None for m in body):
        return frozenset(rd.usage)
    subs = [piece for m in body for s in (*m.syms, *m.dens) for piece in s.subs]
    return frozenset(x for piece in subs for x in re.findall(r"[A-Za-z]\w*", piece))


def _given_letters(printed: str, rd: _Reader) -> frozenset[str]:
    r"""The letters of the row that a sum binder names in a condition on the
    letter it sums over: ``i, j`` in ``\sum_{r' \in R, i, j \in B_{r} \cap
    B_{r'}}`` under ``\forall i, j``. The set they lie in depends on the
    letter the sum runs over, so the clause says which ``r'`` count; it does
    not sum over ``i`` and ``j`` again."""
    members = _membership_letters(printed, ranges=True)
    out: set[str] = set()
    for cl in _split_clause_toks(_lex(printed)):
        depths = _depths(cl)
        at = next((k for k, t in enumerate(cl) if depths[k] == 0 and _is_in(t)), None)
        if at is None:
            continue
        subject = {t.val for t in cl[:at] if t.kind == "name"}
        depends = {t.val for t in cl[at + 1 :] if t.kind == "name"} & (members - subject)
        if subject and depends and subject <= rd.outer and not depends & rd.outer:
            out |= subject
    return frozenset(out)


def _is_factor(name: str, ctx: RowContext) -> bool:
    """Whether ``name`` is a kept restriction (or a product with one) that
    this reading derived."""
    return _NARROWING[0] and name.startswith("in_") and name in ctx.derived


def _holds_variable(monos: list[_Mono], ctx: RowContext) -> bool:
    """Whether a term of ``monos`` references a variable (piecewise terms: no)."""
    if any(m.pw is not None for m in monos):
        return False
    return any(ctx.is_var(s.name) for m in monos for s in m.syms)


_INDICATOR_WORDS: Final = {
    r"\cup": "cup",
    r"\cap": "cap",
    r"\setminus": "minus",
    r"\backslash": "minus",
    "/": "minus",
    "=": "eq",
    "<": "lt",
    ">": "gt",
    r"\le": "le",
    r"\leq": "le",
    r"\ge": "ge",
    r"\geq": "ge",
    r"\ne": "ne",
    r"\neq": "ne",
    r"\in": "in",
    r"\notin": "notin",
    # S_{t - 1} and S_{t + 1}, A^{g +} and A^{g -} are different sets
    "+": "plus",
    "-": "less",
}


#: A script of three letters or more, set one by one: ``N^{P a t h}``.
_ONE_LETTER = r"(?:[A-Za-z]|\\mathit\s*\{[a-z]+\})"
_SPACED_LABEL_RE = re.compile(rf"(?<=[{{,])\s*({_ONE_LETTER}(?:\s+{_ONE_LETTER})+)\s*(?=[}},])")


def _joined_label(m: re.Match[str], letters: set[str], known: set[str]) -> str:
    r"""A run of letters that fills a script of a restriction: the indices it
    lists (``B_{j k}`` where the row uses both), or the word it spells
    (``B^{l o}``). Left as it is where the row uses only some of the letters, or
    where two letters it does not use are indices of the document."""
    run = [x for x in re.split(r"\s+|\\mathit\s*\{([a-z]+)\}", m.group(1)) if x]
    if set(run) <= letters:
        return " , ".join(run)
    if len(run) == 2 and (set(run) & letters or set(run) <= known or len("".join(run)) > 2):
        return m.group(0)
    return "".join(run)


def _indicators(
    specs: list[tuple[str, tuple[str, ...]]],
    pairs: list[tuple[str, str]],
    rd: _Reader,
    body: list[_Mono] | None = None,
) -> list[_Sym]:
    """The 0/1 factors that keep the restrictions of a sum over variables
    (ADR-0018 point 22).

    ``\\sum_{w \\in W_{p}} x_{w}`` read over the family ``W`` states a sum over
    more variables than the paper's; ``\\sum_{w \\in W} in_W_{w,p} x_{w}``,
    with the derived parameter ``in_W`` = 1 exactly where ``w`` is in
    ``W_{p}``, states the same sum. The factor is indexed by the letters the
    restriction binds and by every other bound letter it names (``p``); its
    name is spelled from the rest of the restriction (sets, data, relations),
    so the same restriction gets the same factor in every row. A restriction
    whose letters have no single family, or that names a symbol and a letter of
    one name where the print does not say which is meant (a set stands behind
    ``\\in``, a letter inside a script), has no factor: the caller then reads
    the sum as before (widened and recorded).
    """
    ctx = rd.ctx
    fam_of = dict(pairs)
    out: list[_Sym] = []
    new: dict[str, tuple[tuple[str, ...], str]] = {}
    new_reads: dict[str, tuple[str, ...]] = {}
    row_letters = set(rd.outer) | set(rd.usage)
    left = re.match(r"([^=]*?)=", rd.text.split(r"\sum")[0])
    defined = _script_letters(_lex(left.group(1))) if left else set()
    # a symbol without indices is a value: no rule quantifies the row over it, so
    # the factor can carry it only where every variable of the sum does
    refs = [y.subs for m in body or [] for y in m.syms if ctx.is_var(y.name)]
    defined = {x for x in defined if ctx.shape(x) or (refs and all(x in y for y in refs))}
    for printed, own in specs:
        text = _SPACED_LABEL_RE.sub(
            lambda m: _joined_label(m, row_letters | set(fam_of), set(ctx.letter_family)), printed
        )
        toks = _lex(text)
        for k, t in enumerate(toks):
            parts = t.val.split("_") if t.kind == "name" else []
            if own and not k and _set_of_the_row(t, rd) is not None:
                continue  # C_plus under \forall C: the reader knows which part is the letter
            if len(parts) > 1 and any(p in row_letters for p in parts):
                # S_l (S^{l} glued) under \forall l: the set
                # depends on a letter of the row that its name has swallowed
                raise _Refuse("a set name carries a letter of the row")
        if any(t.val in (r"\cup", r"\bigcup") for t in toks) and not (
            own and _parts_of_one_family(toks, {fam_of[x] for x in own if x in fam_of}, ctx)
        ):
            # the base of a union is one operand: a factor over it would drop
            # the other operand's elements
            raise _Refuse("a union is not kept as a factor")
        letters = list(own)
        words: list[str] = []
        depths = _depths(toks)
        for k, (t, after) in enumerate(zip(toks, [*toks[1:], None], strict=True)):
            if t.kind == "name":
                if after is not None and after.kind == "name":
                    # t r_{e}: a name in two letters, or a product; which
                    # letters it depends on cannot be told
                    raise _Refuse("a restriction with two names side by side")
                scripted = after is not None and after.val in ("_", "^")
                if k > 1 and toks[k - 2].val == r"\mathcal":
                    words.append(t.val)  # T' \in \mathcal{T}: the set, next to a letter T
                    continue
                named = toks[k - 1].val in _BEFORE_A_SET if k else bool(own)
                element = _set_of_the_row(t, rd) if named else None
                if element is not None and element not in own:
                    words.append(t.val)  # a \in C^{+}: which C the row says
                    letters.append(element)
                    continue
                if scripted and ctx.shape(t.val):
                    words.append(t.val)  # l_{i} = l: the symbol l, then the letter
                    continue
                if t.val in letters:
                    continue
                if t.val in fam_of and ctx.is_symbol(t.val) and not ctx.shape(t.val):
                    raise _Refuse("a restriction names a symbol and a letter alike")
                if t.val in fam_of:
                    letters.append(t.val)
                elif (
                    t.val in ctx.indices
                    and not ctx.is_symbol(t.val)
                    and re.fullmatch(r"[a-z]", t.val)
                    and t.val in ctx.letter_family
                ):
                    # the letter i of a header that also calls a family i
                    letters.append(t.val)
                elif _homonym_letter(t.val, ctx):
                    letters.append(t.val)  # bare, and a symbol is never bare
                elif t.val in ctx.indices and (
                    toks[k - 1].val in _BEFORE_A_SET if k else bool(own)
                ):
                    words.append(t.val)  # \tau \in T_{t}: the set, whatever else is called T
                elif depths[k] and t.val in rd.outer and _letter_family(t.val, rd) is not None:
                    letters.append(t.val)  # C_{+, C} under \forall C: a script names the letter
                elif (ctx.is_symbol(t.val) or t.val in ctx.indices) and (
                    t.val in rd.outer or t.val in ctx.bound or t.val in ctx.letter_family
                ):
                    # s_{e} = s: the symbol (or set) s and the letter s;
                    # which one the restriction names the reader cannot tell
                    raise _Refuse(f"a restriction names a symbol that is also a letter: {t.val!r}")
                elif depths[k] and t.val in defined and len(rd.usage.get(t.val, ())) == 1:
                    # u_{h} = \sum_{g \in G_{h}}: the document knows h as a
                    # symbol, but the row defines u for each h
                    letters.append(t.val)
                elif ctx.is_symbol(t.val) or t.val in ctx.indices:
                    words.append(t.val)
                elif t.val.lower() in _CONDITION_WORDS:
                    continue
                elif _letter_family(t.val, rd) is not None:
                    letters.append(t.val)  # an index of the row (p in W_{p})
                elif t.val in ctx.bound:
                    raise _Refuse(f"no family for the letter {t.val!r} of a restriction")
                else:
                    words.append(t.val)  # a label (station in A_{station})
            elif t.kind == "num":
                words.append(t.val.replace(".", "p"))
            elif t.val in _INDICATOR_WORDS:
                words.append(_INDICATOR_WORDS[t.val])
        shape: list[str] = []
        for letter in letters:
            fam = fam_of.get(letter) or _letter_family(letter, rd)
            if fam is None:
                raise _Refuse(f"no family for the letter {letter!r} of a restriction")
            if fam not in ctx.indices and re.sub(r"_.*$", "", fam) in ctx.indices:
                fam = re.sub(r"_.*$", "", fam)  # s \in \bar{S}: a part of the family S
            if fam not in ctx.indices:
                raise _Refuse(f"a restriction over the undeclared family {fam!r}")
            shape.append(fam)
        if any(t.val == r"\cap" for t in toks) and any(
            t.kind == "name" and t.val in shape and not _scripted(toks, k)
            for k, t in enumerate(toks)
        ):
            # A \cap A_l: an operand was widened to the whole family before
            # the reader saw it, so the printed intersection is not known
            raise _Refuse("an intersection with a whole family")
        _check_factor_scope(letters, shape, fam_of, rd, body or [])
        name = re.sub(r"\W+", "_", "in_" + "_".join(words or ["set"])).strip("_")
        stated = " ".join(text.split())
        if own:
            member = own[0] if len(own) == 1 else "(" + ", ".join(own) + ")"
            stated = f"{member} \\in {stated}"
        definition = "1 where " + stated + ", else 0"
        known = new.get(name) or ctx.derived.get(name)
        if known is not None and known[0] != tuple(shape):
            # (i, j) \in A and (j, i) \in A with i and j over two families
            name += "_idx_" + "_".join(shape)
            known = new.get(name) or ctx.derived.get(name)
        # what the restriction says, with its letters numbered
        reads = tuple(
            f"#{letters.index(t.val) + 1}" if t.kind == "name" and t.val in letters else t.val
            for t in toks
        )
        if known is not None and {**ctx.readings, **new_reads}.get(name, reads) != reads:
            # d_{i} = o_{j} and d_{j} = o_{i}: the same words, another set
            name += "_at_" + "_".join(r[1:] for r in reads if r.startswith("#"))
            known = new.get(name) or ctx.derived.get(name)
            if known is not None and {**ctx.readings, **new_reads}.get(name, reads) != reads:
                raise _Refuse(f"two restrictions would share the factor {name!r}")
        new_reads[name] = reads
        if ctx.is_symbol(name) and name not in ctx.derived and name not in new:
            if not (name in ctx.params and ctx.shape(name) == tuple(shape)):
                raise _Refuse(f"derived name {name!r} collides with a declared symbol")
        elif known is not None and known[0] != tuple(shape):
            raise _Refuse(f"derived parameter {name!r} would need two shapes")
        else:
            new[name] = (tuple(shape), definition)
        out.append(_Sym(name, tuple(letters)))
    ctx.derived.update(new)
    ctx.readings.update(new_reads)
    return out


def _parts_of_one_family(toks: list[_Tok], ranges: set[str], ctx: RowContext) -> bool:
    """Whether a union joins parts of one family and nothing else (``G^{a} \\cup
    G^{b}``): every element of it is in the family the sum runs over, so a factor
    over that family keeps the printed set. Not so for a whole family (``G \\cup
    G^{b}``: then the part lies outside), for listed elements, for a part that is
    a family of its own, or for a union inside another operation."""
    depths = _depths(toks)
    parts: list[list[int]] = [[]]
    for k, t in enumerate(toks):
        if t.val == r"\cup" and not depths[k]:
            parts.append([])
        elif not depths[k] and (
            t.kind == "rel" or t.val in (r"\cap", r"\setminus", r"\backslash", "/", "-", "+", ",")
        ):
            return False
        else:
            parts[-1].append(k)
    bases = set()
    for part in parts:
        names = [k for k in part if toks[k].kind == "name"]
        if not names or any(toks[k].kind == "open" for k in part if k < names[0]):
            return False
        k = names[0]
        name = toks[k].val
        head = toks[k + 1 : k + 2]
        after = toks[k + 2 : k + 3] if head and head[0].kind == "rb" else head  # \mathcal{G}_{a}
        labelled = "_" in name or bool(after and after[0].val in ("_", "^", "("))
        if not labelled or ("_" in name and name in ctx.indices):
            return False
        bases.add(name.split("_")[0])
    return len(bases) == 1 and (len(ranges) != 1 or ranges == bases or not ranges <= {*ctx.indices})


def _scripted(toks: list[_Tok], k: int) -> bool:
    """Whether the name at ``k`` carries a script or an argument (``V^{j}``,
    ``S (l)``): a part of the set of that name, not the set itself."""
    after = toks[k + 1] if k + 1 < len(toks) else None
    return after is not None and (
        (after.kind == "op" and after.val in "_^") or (after.kind == "open" and after.val == "(")
    )


def _check_factor_scope(
    letters: list[str],
    shape: list[str],
    fam_of: dict[str, str],
    rd: _Reader,
    body: list[_Mono],
) -> None:
    """A factor's indices must be readable from the term (ADR-0011's rule for
    coefficients): each is a binding of every referenced variable, or the one
    letter in scope over its family (the sum's letters and the row's tail)."""
    ctx = rd.ctx
    refs = [s for m in body for s in m.syms if ctx.is_var(s.name)]
    for s in refs:
        for fam_decl, expr in zip(ctx.shape(s.name), s.subs, strict=False):
            if expr in fam_of and fam_of[expr] != fam_decl:
                # the restriction's base is not the family the variable is
                # declared over at that slot: the factor would range wrongly
                raise _Refuse(
                    f"the sum would run over {fam_of[expr]!r}, the slot over {fam_decl!r}"
                )
    # in scope: the tail's letters, the letters the row uses outside this sum
    # (a row without a tail gets them quantified), and this sum's letters
    scope = {
        **{
            x: _letter_family(x, rd)
            for x in (*rd.outer, *sorted(rd.elements), *sorted(rd.around), *rd.usage)
            if x not in fam_of
        },
        **fam_of,
    }
    for letter, fam in zip(letters, shape, strict=True):
        if refs and all(letter in s.subs for s in refs):
            continue
        same = [x for x, f in scope.items() if f == fam]
        if same != [letter]:
            raise _Refuse(f"the index {letter!r} of a factor is not unique in scope")


_ACCENTED_RE = re.compile(r"([A-Za-z]+)_(?:bar|hat|tilde|check|breve|acute|grave|underline)$")


def fixed_element(name: str, members: Collection[str]) -> bool:
    r"""Whether a bare member of a tuple names one element and is no letter: an
    accented name next to plain letters (``(u, \bar{d}) \in A``, the sink).
    Next to its own plain letter (``(i, \bar{i})``) it is a second letter."""
    m = _ACCENTED_RE.fullmatch(name)
    plain = {x for x in members if x != name and _ACCENTED_RE.fullmatch(x) is None}
    return m is not None and bool(plain) and m.group(1) not in plain


def _homonym_letter(name: str, ctx: RowContext) -> bool:
    """An index letter that shares its name with a subscripted symbol (the
    time index ``t`` next to the times ``t_{e,a}``): written bare it is the
    letter, since the symbol never appears without its subscripts."""
    return bool(ctx.shape(name)) and name in ctx.letter_family


def _without_binders(toks: list[_Tok]) -> list[_Tok]:
    """``toks`` without what stands under and above its sums."""
    out: list[_Tok] = []
    i = 0
    while i < len(toks):
        out.append(toks[i])
        summed = toks[i].kind == "cmd" and toks[i].val == r"\sum"
        i += 1
        while summed and i + 1 < len(toks) and toks[i].val in "_^" and toks[i + 1].kind == "lb":
            i = _group_end(toks, i + 1) + 1
    return out


def _script_letters(toks: list[_Tok]) -> set[str]:
    """The names in the scripts of ``toks`` that are not the set of a binder."""
    return {
        t.val
        for k, (t, depth) in enumerate(zip(toks, _depths(toks), strict=True))
        if depth and t.kind == "name" and toks[k - 1].val not in _BEFORE_A_SET
    }


def _set_of_the_row(t: _Tok, rd: _Reader) -> str | None:
    r"""The letter of the row that a set printed as ``t`` is or is a part of:
    ``C`` for ``C`` and ``C^{+}`` under ``\forall C \in \mathcal{C}`` (the
    arcs of a clique or a cycle, not the family of the cliques)."""
    base = re.sub(r"_.*$", "", t.val)
    if t.kind != "name" or base not in rd.elements or _letter_family(base, rd) is None:
        return None
    return base


def _letter_family(letter: str, rd: _Reader) -> str | None:
    fams = rd.usage.get(letter)
    if fams and len(fams) == 1:
        return next(iter(fams))
    home = rd.ctx.letter_family.get(letter)
    if home is None and letter in rd.elements and letter[1:].endswith("p"):
        return _letter_family(letter[:-1], rd)  # (p, p') \in P: p' goes with p
    return home


#: Words of a tail that a publisher sets like symbols (``, for i \\in S``).
_CLAUSE_WORDS: Final = frozenset({"and", "for", "forall", "all", "each", "every"})


def _split_clause_toks(toks: list[_Tok]) -> list[list[_Tok]]:
    """Split a binder/tail token run at top-level separators."""
    depths = _depths(toks)
    out: list[list[_Tok]] = []
    cur: list[_Tok] = []
    for t, d in zip(toks, depths, strict=True):
        is_sep = d == 0 and (
            (t.kind == "op" and t.val in ",;:")
            or t.kind == "bar"
            or (t.kind == "cmd" and t.val in (r"\mid", r"\vert", r"\colon"))
            or (t.kind == "cmd" and t.val in (r"\forall", r"\land", r"\wedge", *_SPACERS))
            or (t.kind == "text" and t.val.lower() in ("and", "for all", "for", "for each", ""))
            or (t.kind == "name" and t.val in _CLAUSE_WORDS)
            or _is_or(t)
        )
        if is_sep:
            out.append(cur)
            cur = []
        else:
            cur.append(t)
    out.append(cur)
    return [part for c in out if c for part in _split_memberships(c)]


def _is_or(t: _Tok) -> bool:
    return t.kind in ("text", "name") and t.val.lower() == "or"


def _split_memberships(cl: list[_Tok]) -> list[list[_Tok]]:
    r"""The clauses of a run that states several: ``m \in M n \in B_{m}`` was
    printed without the comma, and ``(n \in A, m \in B)`` puts brackets around
    its memberships. Any other clause as it is."""
    depths = _depths(cl)
    if (
        cl[0].kind == "open"
        and cl[0].val == "("
        and _group_end(cl, 0) == len(cl) - 1
        and any(d == 1 and _is_in(t) for t, d in zip(cl, depths, strict=True))
    ):
        return _split_clause_toks(cl[1:-1])
    ins = [k for k, t in enumerate(cl) if depths[k] == 0 and _is_in(t)]
    cuts = [0]
    for k in ins[1:]:
        j = k - 1
        if cl[j].kind in ("close", "rb"):
            while j >= 0 and not (cl[j].kind in ("open", "lb") and depths[j] == 0):
                j -= 1
            if j >= 2 and cl[j - 1].kind == "op" and cl[j - 1].val in "_^":
                j -= 2  # the letter in front of its script
        if j <= cuts[-1] or cl[j].kind not in ("name", "open"):
            return [cl]
        cuts.append(j)
    parts = [cl[a:b] for a, b in zip(cuts, [*cuts[1:], len(cl)], strict=True)]
    out: list[list[_Tok]] = []
    for part, after in zip(parts, [*parts[1:], []], strict=True):
        if not _is_in(part[-1]):
            out.append(part)
        elif not after or [t.val for t in part[:-1]] != [t.val for t in after[: len(part) - 1]]:
            return [cl]
        # else "m \in m \in M": printed twice, the first time without its set
    return out


def _is_in(t: _Tok) -> bool:
    return t.kind == "cmd" and t.val in (r"\in", r"\ni")


def _is_dots(t: _Tok) -> bool:
    return (t.kind == "cmd" and t.val in _DOTS) or (t.kind == "op" and t.val in ".…")


#: ``q = lower`` as the whole binder of a range sum.
_RANGE_BINDER_RE = re.compile(r"^\s*([A-Za-z]\w*)\s*=\s*(.+?)\s*$")
#: A range end that is another index of the row: ``s``, ``s - 1``, ``s + 1``.
_RANGE_END_RE = re.compile(r"^\s*([A-Za-z]\w*)\s*(?:([+-])\s*1)?\s*$")
#: ``q \\le s`` as one clause of a binder.
_BINDER_RELATION_RE = re.compile(
    r"^\s*([A-Za-z]\w*)\s*(\\leq?|\\geq?|\\neq?|<|>)(?![A-Za-z])\s*([A-Za-z]\w*)\s*$"
)
#: ``i \\le j \\le n`` as one clause of a binder: the letter in the middle runs.
_BINDER_CHAIN_RE = re.compile(
    r"^\s*([A-Za-z]\w*|\d+)\s*(\\leq?|\\geq?|<|>)(?![A-Za-z])\s*([A-Za-z]\w*)\s*"
    r"(\\leq?|\\geq?|<|>)(?![A-Za-z])\s*(.+?)\s*$"
)
_RELATION_SPELLED = {
    r"\le": r"\leq",
    r"\leq": r"\leq",
    r"\ge": r"\geq",
    r"\geq": r"\geq",
    r"\ne": r"\neq",
    r"\neq": r"\neq",
}
_RELATION_FLIPPED = {"<": ">", ">": "<", r"\leq": r"\geq", r"\geq": r"\leq", r"\neq": r"\neq"}


_SUCH_THAT_CMDS: Final = frozenset({r"\mid", r"\colon", r"\vert"})


def _such_that(toks: list[_Tok]) -> int | None:
    r"""Position of the "such that" of a binder (``i : (i, j) \in A``,
    ``k \mid j \in N_{k}``), or ``None``. A pair of bars is a cardinality."""
    depths = _depths(toks)
    top = [k for k, d in enumerate(depths) if d == 0]
    plain = [k for k in top if toks[k].kind == "bar" and toks[k].val == "?"]
    closing = [k for k in top if toks[k].kind == "bar" and toks[k].val == "R"]
    for k in top:
        t = toks[k]
        if (t.kind == "op" and t.val == ":") or (t.kind == "cmd" and t.val in _SUCH_THAT_CMDS):
            return k
        if t.kind == "bar" and t.val == "L" and not any(c > k for c in closing):
            return k  # \left| \right. : a bar that nothing closes
        if t.kind == "bar" and t.val == "?" and len(plain) % 2 == 1:
            return k
    return None


def binder_has_condition(binder: str) -> bool:
    """Whether a sum binder states a condition after a "such that"."""
    try:
        return _such_that(_lex(binder)) is not None
    except _Refuse:
        return False


def _subjects(toks: list[_Tok]) -> set[str]:
    """The letters a binder names in front of its "such that": what it sums
    over, set names left out."""
    named: set[str] = set()
    for cl in _split_clause_toks(toks):
        depths = _depths(cl)
        at = next(
            (
                k
                for k, t in enumerate(cl)
                if depths[k] == 0 and t.kind == "cmd" and t.val in (r"\in", r"\ni")
            ),
            None,
        )
        named.update(t.val for t in (cl if at is None else cl[:at]) if t.kind == "name")
    return named


#: Signs with a set behind them: the name there is no index of the row.
_BEFORE_A_SET: Final = frozenset(
    {r"\in", r"\notin", r"\subseteq", r"\subset", r"\cup", r"\cap", r"\setminus", r"\backslash"}
)


def _binder_groups(
    binder: str, letters: list[str]
) -> tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]:
    r"""The letters a binder sums over, in groups, and the letters only its
    condition names.

    In ``i : (i, j) \in A`` and in ``k \in K : j \in N_{k}`` the sum runs
    over the letter before the "such that"; what follows is a condition on
    it, and a letter that only the condition names comes from outside the
    sum. A binder without a "such that" names all its letters as its own.

    Letters that a tuple names together form one group (``(i, j) \in A``, and
    ``i, j : (i, j) \in A``): they are summed together or one of them is the
    index of the row. Every other letter is a group of its own, as it would
    be under a sum of its own: ``\sum_{k \in K, a \in A}`` is
    ``\sum_{k \in K} \sum_{a \in A}``. Returns ``(summed letters, ())`` per
    group, then ``((), condition letters)`` when there are any.
    """
    toks = _lex(binder)
    cut = _such_that(toks)
    subject = list(letters)
    if cut is not None:
        named = _subjects(toks[:cut])
        subject = [x for x in letters if x in named] or list(letters)
    group = {x: k for k, x in enumerate(subject)}

    def tie(names: list[str]) -> None:
        mine = [x for x in names if x in group]
        for x in mine[1:]:
            old, new = group[x], group[mine[0]]
            for y, g in group.items():
                if g == old:
                    group[y] = new

    for k, t in enumerate(toks):
        if t.kind != "open":
            continue
        inner = toks[k + 1 : _group_end(toks, k)]
        if not all(x.kind == "name" or (x.kind == "op" and x.val == ",") for x in inner):
            continue
        names = [x.val for x in inner if x.kind == "name"]
        if k >= 2 and toks[k - 1].kind == "op" and toks[k - 1].val == "=":
            names.append(toks[k - 2].val)  # a = (e, f): the name and its tuple
        tie(names)
    # "i, j \in I : i < j" sums over the pairs in order, like a tuple
    for cl in _split_clause_toks(toks):
        if len(cl) == 3 and cl[0].kind == "name" and cl[2].kind == "name" and not _is_in(cl[1]):
            tie([cl[0].val, cl[2].val])
    order: list[int] = []
    for x in subject:
        if group[x] not in order:
            order.append(group[x])
    out: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
        (tuple(x for x in subject if group[x] == g), ()) for g in order
    ]
    cond = tuple(x for x in letters if x not in group)
    if cond:
        out.append(((), cond))
    return tuple(out)


def _drop_letters(m: _Mono, letters: Collection[str]) -> _Mono:
    """The term with ``letters`` taken out of its sums: they come from outside.
    A restriction between one of them and a letter that stays is that letter's."""
    gone = set(letters)
    stay = {p[0] for p in m.sums} - gone
    where = [
        (b, _RELATION_FLIPPED[rel], a)
        if a in gone and b in stay and rel in _RELATION_FLIPPED
        else w
        for w in m.where
        for a, rel, b in (w,)
    ]
    groups = tuple(
        (tuple(x for x in subject if x not in gone), tuple(x for x in cond if x not in gone))
        for subject, cond in m.groups
    )
    return replace(
        m,
        sums=tuple(p for p in m.sums if p[0] not in gone),
        where=tuple(dict.fromkeys(w for w in where if w[0] not in gone)),
        groups=tuple(g for g in groups if g[0] or g[1]),
    )


def _membership_letters(binder: str, *, ranges: bool = False) -> set[str]:
    r"""The letters a binder binds by a membership clause, with ``ranges`` also
    by the start of a range (``j = 1``).

    Read clause by clause: in ``i' \leq i, j \in S`` the letter ``i`` closes a
    relation and is no subject of the membership that follows it.
    """
    out: set[str] = set()
    pending: list[str] = []
    for cl in _split_clause_toks(_lex(binder)):
        depths = _depths(cl)
        at = next(
            (
                k
                for k, t in enumerate(cl)
                if depths[k] == 0 and t.kind == "cmd" and t.val in (r"\in", r"\ni")
            ),
            None,
        )
        if at is not None:
            subject = cl[:at]
            if all(t.kind in ("name", "open", "close") or t.val == "," for t in subject):
                out.update(pending)
                out.update(t.val for t in subject if t.kind == "name")
            pending = []
        elif all(t.kind == "name" or (t.kind == "op" and t.val == ",") for t in cl):
            pending.extend(t.val for t in cl if t.kind == "name")
        else:
            pending = []
            if ranges and len(cl) == 3 and cl[0].kind == "name" and cl[1].val == "=":
                out.add(cl[0].val)
    return out


#: ``\\left| \\right.``: a "such that" that the extraction wrote as an open bar.
_LONE_BAR_RE: Final = re.compile(r"\\left\s*(?:\||\\vert(?![A-Za-z]))\s*\\right\s*\.")
_BINDER_CLAUSE_RE: Final = re.compile(
    r"[,;:|]|\\(?:mid|colon|land|wedge)(?![A-Za-z])"
    r"|\\(?:text|textrm|mathrm)\s*\{\s*and\s*\}|(?<![\\A-Za-z0-9_])and(?![A-Za-z0-9_])"
)


def _sum_restrictions(
    binder: str, upper: str | None, pairs: list[tuple[str, str]], rd: _Reader
) -> list[tuple[str, str, str]]:
    r"""The restrictions of a sum relative to another index of the row.

    A sum that runs up to (or from) the index of the row is no sum over the
    family: ``\sum_{q = 1}^{s} D_{q}`` under ``\forall s`` is a running sum.
    The canonical model states it as ``\sum_{q \in S, q \leq s}``. Read here:

    - a range ``q = 1 .. s`` / ``q = 1 .. s - 1`` (``q <= s`` / ``q < s``) and
      ``q = t .. T`` / ``q = t + 1 .. T`` (``q >= t`` / ``q > t``);
    - a relation in the binder: ``q \le s``, ``q < s``, ``q \ge t``, ``q > t``,
      ``q \neq s``; written from the other index as well (``s < q`` next to
      ``q \in S``).

    The other index must be an index letter (no declared symbol) that the row
    binds over the same family as the summed letter, so that positions in that
    family compare; the row settles that once all its letters are read
    (:func:`_settle_restrictions`). Anything else (``s + 1`` as an upper end, a
    numeric lower end above the first element, an end over another family) is
    left to the widening the caller records: such a sum is taken over the
    whole family, as before.
    """
    ctx = rd.ctx
    families = dict(pairs)
    # a spelled-out letter (\mathit{tau}) is a letter like any other
    binder = _MATHIT_RE.sub(lambda m: m.group(1).replace("\\_", "_"), binder)
    binder = _LONE_BAR_RE.sub(r"\\mid ", binder)
    if upper is not None:
        upper = _MATHIT_RE.sub(lambda m: m.group(1).replace("\\_", "_"), upper)

    def other_index(name: str, letter: str) -> bool:
        # a candidate: the row decides once all its letters are known
        # (:func:`_settle_binders`, then :func:`_settle_restrictions`)
        return name != letter and not ctx.is_symbol(name)

    out: list[tuple[str, str, str]] = []
    clauses = _BINDER_CLAUSE_RE.split(binder)
    if upper is not None:
        # of two merged sums the range stands last: \sum_{r \in R, q = 1}^{s}
        ranges = [(n, m) for n, c in enumerate(clauses) if (m := _RANGE_BINDER_RE.match(c))]
        if not ranges or (len(ranges) > 1 and ranges[0][0] != 0):
            return []
        at, m = ranges[0]
        if m.group(1) not in families:
            return []
        letter = m.group(1)
        end = _RANGE_END_RE.match(upper)
        if end is not None and other_index(end.group(1), letter):
            if end.group(2) is None:
                out.append((letter, r"\leq", end.group(1)))
            elif end.group(2) == "-":
                out.append((letter, "<", end.group(1)))
        low = _RANGE_END_RE.match(m.group(2))
        if low is not None and other_index(low.group(1), letter):
            if low.group(2) is None:
                out.append((letter, r"\geq", low.group(1)))
            elif low.group(2) == "+":
                out.append((letter, ">", low.group(1)))
        del clauses[at]  # "m = 1 , m \neq n": what stands next to the range
    members = _membership_letters(binder, ranges=True)
    for clause in clauses:
        chain = _BINDER_CHAIN_RE.match(clause)
        if chain is not None and chain.group(3) in families:
            first, rel_first, running, rel_last, last = chain.groups()
            rel_first = _RELATION_SPELLED.get(rel_first, rel_first)
            rel_last = _RELATION_SPELLED.get(rel_last, rel_last)
            if not first.isdigit() and other_index(first, running):
                out.append((running, _RELATION_FLIPPED[rel_first], first))
            end = _RANGE_END_RE.match(last)
            if end is not None and other_index(end.group(1), running):
                if end.group(2) is None:
                    out.append((running, rel_last, end.group(1)))
                elif end.group(2) == "-" and rel_last == r"\leq":
                    out.append((running, "<", end.group(1)))
            continue
        m = _BINDER_RELATION_RE.match(clause)
        if m is None:
            continue
        left, rel, right = m.group(1), _RELATION_SPELLED.get(m.group(2), m.group(2)), m.group(3)
        if left in families and (left in members or right not in members):
            letter, other = left, right  # the summed letter stands first
        elif right in families and right in members:
            # i < j next to a membership of j: the sum runs over j
            letter, rel, other = right, _RELATION_FLIPPED[rel], left
        else:
            continue
        if other_index(other, letter):
            out.append((letter, rel, other))
    return out


def _binder_clauses(
    binder: str,
    upper: str | None,
    rd: _Reader,
    *,
    tail: bool,
    narrow: list[tuple[str, tuple[str, ...]]] | None = None,
) -> tuple[list[tuple[str, str]], bool]:
    """``(letter, family)`` pairs of a ``\\sum`` binder; second value says
    whether anything was widened. Raises :class:`_Refuse` otherwise.

    With ``narrow`` (a sum over variables, ADR-0018 point 22) a restriction
    of the summed letters is not widened: the binder runs over the base
    families and ``narrow`` receives ``(restriction source, letters)`` for
    each restriction, to be stated as a 0/1 factor (:func:`_indicators`)."""
    pairs, extras, widened = _clauses(
        binder, rd, tail=tail, narrow=narrow, bounded=upper is not None
    )
    if upper is not None:
        widened = True  # a range i = a .. b is read as the letter's family
    if extras:
        widened = True  # a sum has no field for a restriction
    if widened and not rd.widen:
        raise _Refuse("binder needs widening")
    if not pairs:
        raise _Refuse("binder binds nothing")
    return pairs, widened


def _clauses(
    src: str,
    rd: _Reader,
    *,
    tail: bool,
    narrow: list[tuple[str, tuple[str, ...]]] | None = None,
    bounded: bool = False,
) -> tuple[list[tuple[str, str]], list[str], bool]:
    """Read binder or tail clauses (``bounded``: of a sum with an upper limit).

    Returns ``(pairs, restrictions, widened)``: the ``(letter, family)`` pairs
    in order, the exact restrictions kept (``i \\neq j``), and whether a
    clause had to be widened or dropped.
    """
    ctx = rd.ctx
    toks = _lex(src)
    pairs: list[tuple[str, str]] = []
    restrictions: list[str] = []
    widened = False
    range_open = False  # inside "i = 1, 2, ..., n": the items after the first
    pending: list[str] = []  # lone letters waiting for a following ``\in``
    # "i, t : (i, j, t) \in A": what stands behind the "such that" of a sum is
    # a condition on the letters in front of it; any other letter in it is an
    # index of the row (an objective has none: there it is summed as well)
    cut = None if tail or rd.objective else _such_that(toks)
    summed = _subjects(toks[:cut]) if cut is not None else set()
    # letters this binder binds by a membership; a relation between an outer
    # index and one of them restricts that letter and binds nothing
    members = set() if tail else _membership_letters(src, ranges=True)
    # What a constraint is stated for and what a sum runs over cannot depend on
    # a decision of a linear model: behind a printed \forall and in a binder a
    # name nobody declared is data. A tail without the sign may be the next
    # relation of the row, so nothing is assumed there.
    said = next((t.start for t in toks if t.kind == "cmd" and t.val == r"\forall"), None)
    # "i \in A or i \in B": each alternative is wider than the print
    alternatives = any(_is_or(t) for t in toks)
    if alternatives and not tail:
        raise _Refuse("alternatives in a binder")

    # the letters this binder or tail states, and those the row uses anyway
    stated = _membership_letters(src) | set(rd.usage) | (set() if tail else set(rd.outer))

    def data_only(cl: list[_Tok]) -> bool:
        return not tail or (said is not None and cl[0].start > said)

    def check_data(cl: list[_Tok]) -> None:
        """Refuse a condition that may be a statement about a variable."""
        for t in cl:
            if t.kind != "name":
                continue
            known = (
                ctx.is_param(t.val)
                or t.val in ctx.indices
                or t.val in ctx.bound
                or t.val.lower() in _CONDITION_WORDS
            )
            decided = t.val in ctx.variables and not _homonym_letter(t.val, ctx)
            if decided or not (known or data_only(cl)):
                raise _Refuse(f"tail clause mentions {t.val!r}")

    def bind(letter: str, fam: str | None, *, exact: bool) -> None:
        nonlocal widened
        rd.shadowed.add(letter)
        if fam is None:
            fam = _letter_family(letter, rd)
            if fam is None:
                if letter in rd.usage or not tail:
                    raise _Refuse(f"no single family for binder letter {letter!r}")
                return  # an unused tail letter binds nothing in this row
        if not exact or alternatives:
            widened = True
        for k, (other, seen) in enumerate(pairs):
            if other == letter:
                if alternatives and seen != fam:
                    # k \in \bar{S} or k \in \underline{S}: parts of one family
                    base = re.sub(r"_.*$", "", fam)
                    if re.sub(r"_.*$", "", seen) != base or base not in ctx.indices:
                        raise _Refuse("alternatives over different families")
                    fam = base
                pairs[k] = (letter, fam)
                return
        pairs.append((letter, fam))

    def flush_pending() -> None:
        for letter in pending:
            bind(letter, None, exact=True)
        pending.clear()

    clauses = _split_clause_toks(toks)
    if tail:
        clauses = [part for cl in clauses for part in _set_builder(cl)]
    for cl in clauses:
        depths = _depths(cl)
        ins = [
            k
            for k, t in enumerate(cl)
            if depths[k] == 0 and t.kind == "cmd" and t.val in (r"\in", r"\ni")
        ]
        if len(ins) >= 1:
            k = ins[0]
            lhs, rhs = cl[:k], cl[k + 1 :]
            range_open = False
            if len(ins) > 1:
                raise _Refuse("several memberships in one clause")
            fam = _family_name(rhs, src)
            within = rhs[fam[1] if fam is not None else 0 :]
            if any(
                t.kind == "name" and t.val in ctx.variables and after.val in ("_", "^", "(")
                for t, after in pairwise(within)
            ):
                # \{ i, j \mid \sum_{k} O_{i, k} = 1 \}: which i, j is decided
                raise _Refuse("a set that depends on a decision")
            element = _set_of_the_row(rhs[0], rd) if rhs else None
            if element in {t.val for t in lhs}:
                element = None
            elif element is not None:
                fam = None  # a \in C under \forall C: a part of the family of a
            elif not tail and rd.outer and rhs and rhs[0].val in rd.elements:
                raise _Refuse(f"a sum over {rhs[0].val!r}, which the row quantifies")
            # --- left side: letters, a tuple, or name = tuple
            letters: list[str] = []
            tuple_letters: list[str] = []
            fixed = False  # a member of the tuple is data: (o_{f}, j) \in E_{f}
            named: str | None = None
            lt = list(lhs)
            if len(lt) >= 2 and lt[0].kind == "name" and lt[1].kind == "op" and lt[1].val == "=":
                named = lt[0].val
                lt = lt[2:]
            if (
                lt
                and lt[0].kind == "open"
                and lt[-1].kind == "close"
                and _group_end(lt, 0) == len(lt) - 1
            ):
                for member in _tuple_members(lt[1:-1]):
                    if len(member) == 1 and member[0].kind == "name":
                        letter = member[0].val
                        names = [t.val for t in lt if t.kind == "name"]
                        if fixed_element(letter, names) and letter not in ctx.letter_family:
                            fixed = True  # (u, d_bar) \in A: the node \bar{d}
                            continue
                        if not ctx.is_symbol(letter) or ctx.shape(letter):
                            # a subscripted symbol is never written bare: the letter
                            tuple_letters.append(letter)
                            continue
                        raise _Refuse("tuple binder with a non-letter member")
                    if member[0].kind not in ("name", "num"):
                        raise _Refuse("tuple binder with a non-letter member")
                    check_data(member)
                    fixed = True
                if not tuple_letters:
                    raise _Refuse("tuple binder with a non-letter member")
            elif lt and all(t.kind == "name" or (t.kind == "op" and t.val == ",") for t in lt):
                letters = [t.val for t in lt if t.kind == "name"]
            elif not lt and named is None:
                raise _Refuse("membership without a subject")
            else:
                # x_{i} \in \{0, 1\}: a domain statement about a declared symbol
                if lt and lt[0].kind == "name" and ctx.is_symbol(lt[0].val) and tail:
                    widened = True
                    continue
                # s + 1 \in S: the neighbour of a bound letter exists; a
                # condition on that letter, which the model has no field for
                offset = (
                    len(lt) >= 3
                    and lt[0].kind == "name"
                    and lt[1].kind == "op"
                    and lt[1].val in "+-"
                    and (len(lt) == 3 or lt[2].kind == "name")
                )
                of_neighbour = offset and not ctx.is_symbol(lt[0].val) and named is None
                if of_neighbour:
                    check_data(lt[2:])
                    widened = True
                    if lt[0].val not in pending:
                        continue
                    letters = [lt[0].val]  # k, k - 1 \in S: k lies in S like its neighbour
                    pending.remove(lt[0].val)
                # o_{g} \in N, f(v) \in L_{r}: data of a letter lies in a set
                of_letter = (
                    not of_neighbour
                    and named is None
                    and len(lt) > 1
                    and lt[0].kind == "name"
                    and (lt[1].kind == "open" or (lt[1].kind == "op" and lt[1].val in "_^"))
                    and any(t.kind == "name" and t.val in stated for t in lt[1:])
                )
                if of_letter and data_only(cl):
                    check_data(cl)
                    if narrow is not None:
                        narrow.append((src[cl[0].start : cl[-1].end], ()))
                    else:
                        widened = True
                    continue
                if not of_neighbour:
                    raise _Refuse("binder subject not understood")
            if not tail and letters and set(letters) | set(pending) <= rd.given:
                # i, j \in B_{r} \cap B_{r'}: a condition on r', stated for the row's i, j
                if narrow is not None:
                    for letter in dict.fromkeys([*pending, *letters]):
                        narrow.append((src[rhs[0].start : rhs[-1].end], (letter,)))
                else:
                    widened = True
                pending.clear()
                continue
            shared = list(pending)  # "h, i \in I": letters listed before the subject
            pending.clear()
            if fam is not None and fam[1] == len(rhs):
                family: str | None = fam[0]
                exact = True
                base = re.sub(r"_.*$", "", fam[0])
                if family not in ctx.indices and base in ctx.indices:
                    family = base  # a labelled subset E_de of a declared family E
                    exact = False
            elif fam is not None:
                family = fam[0]  # a restricted, scripted or combined set: its base family
                exact = False
                rest_toks = rhs[fam[1] :]
                if any(t.kind == "cmd" and t.val == r"\cup" for t in rest_toks):
                    others = {t.val for t in rest_toks if t.kind == "name"}
                    base = re.sub(r"_.*$", "", family)
                    if any(re.sub(r"_.*$", "", o) != base for o in others if o[:1].isupper()):
                        raise _Refuse("union of different families")
                    if family != base and any(o != family for o in others if o[:1].isupper()):
                        # \bar{N} \cup \underline{N}: neither part holds the other
                        if base not in ctx.indices:
                            raise _Refuse("union of different families")
                        family = base
                base = re.sub(r"_.*$", "", family)
                if family not in ctx.indices and base in ctx.indices:
                    family = base  # \tilde{A}_{c}: a restricted set of the family A
            else:
                family = None  # an enumerated set or interval: the letter's own family
                exact = False
            if named is not None and tuple_letters and not tail and named not in rd.summand:
                named = None  # only the members of the pair index the summand
            elif named is not None and tuple_letters and not tail and not fixed:
                # a = (i, j) \in A: the sum runs over a. A member the summand
                # names as well is summed under the relation between the two; a
                # member the row binds restricts a; any other member is a's own
                own = [x for x in tuple_letters if x in rd.summand and x not in rd.outer]
                if own or any(x in rd.outer for x in tuple_letters):
                    told = ", ".join(
                        x if x in own or x in rd.outer else r"\cdot" for x in tuple_letters
                    )
                    if narrow is not None:
                        narrow.append((f"{named} = ({told})", ()))
                    elif own:
                        raise _Refuse("a named pair and its members under one sum")
                    else:
                        widened = True
                for letter in own:
                    bind(letter, None, exact=True)
                letters, tuple_letters, named = [named], [], None
            if narrow is not None and family is not None and named is None:
                # A_plus, declared as a family of its own, holds elements of the
                # A the summed variable is declared over: a factor says which
                slots = {f for x in (tuple_letters or letters) for f in rd.usage.get(x, ())}
                if slots == {re.sub(r"_.*$", "", family)} != {family}:
                    (family,) = slots
                    exact = False
            if (
                family is not None
                and named is None
                and letters
                and fam is not None
                and fam[1] < len(rhs)
                and rhs[fam[1]].val in ("_", "^", "(")
            ):
                # a' \in \Phi_{a}: a set that depends on an index is a part of
                # the family its letter indexes, whatever its name; the set of
                # the letter's own name (s \in S_{a}) is a family by itself
                slots = {f for x in letters for f in rd.usage.get(x, ())}
                homes = {ctx.stated_family.get(x) for x in letters}
                own_names = {x.rstrip("p").upper() for x in letters}
                if len(slots) == 1 and slots == homes and family not in own_names | slots:
                    (family,) = slots
                    exact = False
            if (
                family is not None
                and named is None
                and letters
                and fam is not None
                and fam[1] == len(rhs)
                and fam[0] not in ctx.indices
            ):
                # a \in C^{+} (C_plus), the arcs of a cycle: no family of that
                # name, so the letter's own family says more than the word C
                # (another accent of the same name is another set, and a family
                # named by the letter itself says less)
                slots = {f for x in letters for f in rd.usage.get(x, ())}
                homes = {ctx.stated_family.get(x) for x in letters}
                kin = {re.sub(r"_.*$", "", fam[0]), *letters}
                if (
                    len(slots) == 1
                    and slots == homes
                    and not {re.sub(r"_.*$", "", f) for f in slots} & kin
                ):
                    (family,) = slots
                    exact = False
            if cut is not None and cl[0].start > toks[cut].start and named is None:
                subject = tuple_letters or letters
                mine = [x for x in subject if x in summed]
                if len(mine) < len(subject) and (tuple_letters or narrow is not None):
                    # a condition that names the row's own letters
                    for letter in dict.fromkeys([*shared, *mine]):
                        bind(letter, None, exact=True)
                    if narrow is None:
                        widened = True
                    elif fixed:
                        narrow.append((src[cl[0].start : cl[-1].end], ()))
                    else:
                        narrow.append((src[rhs[0].start : rhs[-1].end], tuple(subject)))
                    continue
                if narrow is not None:
                    # "i, j : j \in J_{i}": the letters without a set of their own
                    for letter in shared:
                        if letter not in subject:
                            bind(letter, None, exact=True)
                    shared = []
            restricted = element is not None or (family is not None and not exact)
            # (r, s) \in R_{b}^{2}: pairs of elements of R
            power = (
                family in ctx.indices
                and len(tuple_letters) > 1
                and _power(rhs) == len(tuple_letters)
            )
            if (
                narrow is not None
                and named is None
                and not shared
                and (restricted or tuple_letters)
                and (letters or tuple_letters)
            ):
                # a sum over variables: the restriction stays as a factor
                if fixed:  # the members that are data belong to what it says
                    narrow.append((src[cl[0].start : cl[-1].end], ()))
                else:
                    narrow.append(
                        (src[rhs[0].start : rhs[-1].end], tuple(tuple_letters or letters))
                    )
                for letter in tuple_letters:
                    bind(letter, family if power else None, exact=True)
                for letter in letters:
                    bind(letter, family, exact=True)
                continue
            for letter in shared:
                home = _letter_family(letter, rd)
                if home and family and re.sub(r"_.*$", "", home) == re.sub(r"_.*$", "", family):
                    home = family  # k, s \in S_low, k in a slot over S_up: the list is right
                if home is not None or family is None or named is not None or tuple_letters:
                    bind(letter, home, exact=True)
                else:
                    bind(letter, family, exact=exact)
            if named is not None:
                if family is not None and (named in rd.usage or not tuple_letters):
                    bind(named, family, exact=exact)
                for letter in tuple_letters:
                    if letter in rd.usage or named not in rd.usage:
                        bind(letter, None, exact=False)
            elif tuple_letters:
                for letter in tuple_letters:
                    bind(letter, family if power else None, exact=False)
            else:
                for letter in letters:
                    if family is not None:
                        bind(letter, family, exact=exact)
                    else:
                        bind(letter, None, exact=False)
            continue
        # --- no membership in this clause
        if all(t.kind == "name" or (t.kind == "op" and t.val == ",") for t in cl):
            names = [t.val for t in cl if t.kind == "name"]
            if range_open:
                widened = True  # the upper end of a range: i = 1, ..., n
                continue
            if any(ctx.is_symbol(n) and not _homonym_letter(n, ctx) for n in names):
                raise _Refuse("stray symbol in binder")
            pending.extend(names)
            continue
        if (
            cl[0].kind == "open"
            and cl[0].val == "("
            and _group_end(cl, 0) == len(cl) - 1
            and all(t.kind == "name" or (t.kind == "op" and t.val == ",") for t in cl[1:-1])
            and not any(ctx.is_symbol(t.val) for t in cl[1:-1])
        ):
            # "(i, j), (h, k) \in A": pairs listed before the membership
            pending.extend(t.val for t in cl[1:-1] if t.kind == "name")
            widened = True
            continue
        if (
            pending == []
            and len(cl) == 3
            and cl[0].kind == "name"
            and cl[0].val in ctx.bound
            and not ctx.is_symbol(cl[0].val)
            and cl[1].kind == "op"
            and cl[1].val in "+-"
            and cl[2].kind == "num"
            and not range_open
        ):
            # "t - 1, t \in T": the neighbour of a bound letter exists
            widened = True
            continue
        flush_pending()
        rels = [
            k
            for k, t in enumerate(cl)
            if depths[k] == 0
            and (
                (t.kind == "op" and t.val in "=<>")
                or (t.kind == "cmd" and (t.val in _REL_CMDS or t.val in (r"\ne", r"\neq")))
            )
        ]
        if cl[0].kind == "name" and len(cl) == 3 and cl[2].kind == "name" and tail:
            # a restriction between two bound letters is exact: i \ne j, i < j
            a, op, b = cl[0].val, cl[1], cl[2].val
            spelled = {
                r"\ne": r"\neq",
                r"\neq": r"\neq",
                "<": "<",
                ">": ">",
                r"\prec": r"\prec",
            }.get(op.val) or {"le": r"\leq", "ge": r"\geq"}.get(_REL_CMDS.get(op.val, ""), "")
            if spelled and all(not ctx.is_symbol(x) or _homonym_letter(x, ctx) for x in (a, b)):
                if alternatives:
                    widened = True
                else:
                    restrictions.append(f"{a} {spelled} {b}")
                continue
        if (
            tail
            and len(rels) == 1
            and cl[0].kind == "name"
            and ctx.is_param(cl[0].val)
            and cl[rels[0]].val == "="
        ):
            # a where-clause p_{i} = v on a quantified letter is exact
            src_cl = src[cl[0].start : cl[-1].end]
            wm = re.fullmatch(
                r"(?:\\mathit\{[^{}]*\}|[A-Za-z_]\w*)_\{\s*([A-Za-z]\w*)\s*\}\s*=\s*"
                r"(-?\d+(?:\.\d+)?|\\mathrm\{\w+\})",
                src_cl.strip(),
            )
            if wm and ctx.shape(cl[0].val) and len(ctx.shape(cl[0].val)) == 1:
                restrictions.append("WHERE " + wm.group(1) + " " + " ".join(src_cl.split()))
                continue
        # an index the row quantifies, compared with a letter this binder
        # binds by a membership: the sum runs over that letter, restricted
        # relative to the outer index. The clause binds nothing; the
        # restriction itself is read by _sum_restrictions. Where the row
        # names no such index, the letter stays a letter of the sum.
        if (
            not tail
            and len(cl) == 3
            and len(rels) == 1
            and rels[0] == 1
            and cl[1].val != "="
            and cl[0].kind == "name"
            and cl[2].kind == "name"
            and cl[2].val in members
            and cl[0].val not in members
            and cl[0].val in rd.outer
            and not ctx.is_symbol(cl[0].val)
        ):
            widened = True
            continue
        # "i \leq j \leq n" in a binder: the letter in the middle runs
        if not tail and len(rels) == 2 and rels[0] == 1 and rels[1] == 3 and len(cl) > 4:
            running = cl[2]
            if (
                cl[0].kind == "name"
                and running.kind == "name"
                and (not ctx.is_symbol(running.val) or _homonym_letter(running.val, ctx))
                and all(cl[k].val != "=" for k in rels)
            ):
                if any(t.kind == "name" and t.val in ctx.variables for t in cl):
                    raise _Refuse("condition mentions a variable")
                bind(running.val, None, exact=False)
                widened = True
                continue
        # "i \in I : i \ge 2" under a sum: a condition on a letter that has its
        # set. One that compares it with an index of the row is no factor but a
        # restriction of the sum (:func:`_sum_restrictions`).
        if (
            narrow is not None
            and len(rels) == 1
            and rels[0] == 1
            and cl[0].val in dict(pairs)
            and cl[1].val != "="
            and not any(t.kind == "name" and t.val in stated for t in cl[2:])
        ):
            check_data(cl)
            narrow.append((src[cl[0].start : cl[-1].end], ()))
            continue
        # "n \in T_{i}, s = s_{i, n}": the letter is the one element the equation
        # names; a sum over every s would count the summand once for each
        if (
            not (tail or bounded)
            and cl[0].kind == "name"
            and rels == [1]
            and cl[1].val == "="
            and len(cl) > 3
            and cl[2].kind == "name"
            and (cl[3].val in ("_", "^") or cl[3].kind == "open")
            and not any(_is_dots(t) for t in cl)
            and (not ctx.is_symbol(cl[0].val) or _homonym_letter(cl[0].val, ctx))
        ):
            if narrow is None:
                raise _Refuse(f"the equation for {cl[0].val!r} under a sum is not kept")
            check_data(cl[2:])
            bind(cl[0].val, None, exact=True)
            narrow.append((src[cl[0].start : cl[-1].end], ()))
            continue
        # a range or bound on a letter: i = 1, ..., n / i \ge 2 / i = 1
        if (
            cl[0].kind == "name"
            and rels
            and rels[0] == 1
            and (not ctx.is_symbol(cl[0].val) or _homonym_letter(cl[0].val, ctx))
        ):
            if any(t.kind == "name" and t.val in ctx.variables for t in cl[2:]):
                raise _Refuse("condition mentions a variable")
            bind(cl[0].val, None, exact=False)
            widened = True
            range_open = True
            continue
        # "1 \le i \le n": a range around a letter
        if len(rels) == 2:
            mid = cl[rels[0] + 1 : rels[1]]
            if (
                len(mid) == 1
                and mid[0].kind == "name"
                and (not ctx.is_symbol(mid[0].val) or _homonym_letter(mid[0].val, ctx))
            ):
                if any(t.kind == "name" and t.val in ctx.variables for t in cl):
                    raise _Refuse("condition mentions a variable")
                bind(mid[0].val, None, exact=False)
                widened = True
                continue
        if all(_is_dots(t) for t in cl) and not range_open and pairs:
            # numbered letters are written out before (i_{1}, \ldots, i_{4})
            raise _Refuse("dots between letters that are not counted")
        # dots or numbers continuing a range: "2, \ldots, n"
        if all(_is_dots(t) or t.kind in ("num",) for t in cl):
            widened = True
            continue
        # "\ldots T": the dots and the upper end of a range in one clause. The
        # end is a number whatever else carries its letter (a subscripted
        # symbol T_{w} is never written bare).
        ends = [t for t in cl if not (_is_dots(t) or t.kind == "num")]
        if (
            len(ends) == 1
            and len(ends) < len(cl)
            and any(_is_dots(t) for t in cl)
            and ends[0].kind == "name"
            and (ends[0].val not in ctx.variables or ctx.shape(ends[0].val))
        ):
            widened = True
            continue
        # the end of a range that dots or numbers continue: "..., N - 1"
        if range_open and not rels:
            check_data(cl)
            widened = True
            continue
        # anything else is a condition the model has no field for. It may be
        # dropped only when it is a filter on data: every name in it must be a
        # declared parameter, an index family, a bound letter, a plain word or
        # (behind a printed \forall, or in a binder) a name nobody declared.
        # A statement about a variable is algebra and is never dropped; a
        # trailing domain statement "x_{i} \ge 0" is the one exception.
        if not (tail and _is_domain_statement(cl, ctx)):
            check_data(cl)
        if narrow is not None and not tail:
            narrow.append((src[cl[0].start : cl[-1].end], ()))
            continue
        widened = True
    flush_pending()
    return pairs, restrictions, widened


def _tuple_members(inner: list[_Tok]) -> list[list[_Tok]]:
    """The members of a tuple, split at its own commas."""
    out: list[list[_Tok]] = [[]]
    for t, d in zip(inner, _depths(inner), strict=True):
        if d == 0 and t.kind == "op" and t.val == ",":
            out.append([])
        else:
            out[-1].append(t)
    return [member for member in out if member]


def _set_builder(cl: list[_Tok]) -> list[list[_Tok]]:
    r"""``\{ j \in N \mid j \neq o \}`` as a clause of a tail quantifies ``j``
    over ``N`` under a condition: its inner clauses. Any other clause as it is."""
    if len(cl) < 5 or cl[0].kind != "open" or cl[0].val != "{":
        return [cl]
    if _group_end(cl, 0) != len(cl) - 1:
        return [cl]
    inner = cl[1:-1]
    cut = _such_that(inner)
    if cut is None:
        return [cl]
    head = inner[:cut]
    depths = _depths(head)
    if not any(
        d == 0 and t.kind == "cmd" and t.val == r"\in" for t, d in zip(head, depths, strict=True)
    ):
        return [cl]
    return _split_clause_toks(inner)


def _is_domain_statement(cl: list[_Tok], ctx: RowContext) -> bool:
    """``x_{i} \\ge 0`` / ``x \\in \\{0, 1\\}`` — a statement about one variable only."""
    if not cl or cl[0].kind != "name" or cl[0].val not in ctx.variables:
        return False
    i = 1
    while i < len(cl) and cl[i].kind == "op" and cl[i].val in "_^":
        if i + 1 < len(cl) and cl[i + 1].kind == "lb":
            i = _group_end(cl, i + 1) + 1
        else:
            i += 2
    rest = cl[i:]
    if len(rest) == 2 and rest[0].kind == "cmd" and rest[0].val in (r"\ge", r"\geq", r"\geqslant"):
        return rest[1].kind == "num" and rest[1].val == "0"
    return False


# ---------------------------------------------------------------------------
# Row splitting
# ---------------------------------------------------------------------------


def _tail_start(toks: list[_Tok], ctx: RowContext) -> int:
    """Index of the first token of the quantifier tail (``len(toks)`` if none):
    the earliest of a ``\\forall``/spacer/"for" word, a top-level comma whose
    remainder is tail material, and the subject of a bare top-level membership."""
    depths = _depths(toks)
    n = len(toks)
    cands = [n]
    summed = _binder_names(toks)
    for k, t in enumerate(toks):
        if depths[k] != 0:
            continue
        if (
            (t.kind == "cmd" and t.val in (r"\forall", *_SPACERS))
            or (t.kind == "text" and t.val.lower().split(" ")[0] in _TAIL_WORDS)
            or (t.kind == "name" and t.val in ("for", "forall", "where"))
        ):
            cands.append(k)
            break
    # a top-level comma/semicolon whose remainder is all tail material
    for k, t in enumerate(toks):
        if depths[k] == 0 and t.kind == "op" and t.val in ",;":
            rest = toks[k + 1 :]
            if not rest:
                cands.append(k)
                break
            rd = depths[k + 1 :]
            has_in = any(
                d == 0 and x.kind == "cmd" and x.val == r"\in"
                for x, d in zip(rest, rd, strict=True)
            )
            first = rest[0]
            starts_letter = first.kind == "name" and not ctx.is_symbol(first.val)
            if has_in or starts_letter or first.kind == "open":
                cands.append(k if first.kind != "open" else _tuple_before(toks, k))
                break
    # a bare membership glued to the algebra: "... - d_{t} t \\in T, s \\in R"
    for k, t in enumerate(toks):
        if depths[k] == 0 and t.kind == "cmd" and t.val == r"\in":
            j = k - 1
            if j >= 0 and toks[j].kind == "close":
                d = 0
                while j >= 0:
                    if toks[j].kind in ("close", "rb"):
                        d += 1
                    elif toks[j].kind in ("open", "lb"):
                        d -= 1
                        if d == 0:
                            break
                    j -= 1
                if (
                    j >= 2
                    and toks[j - 1].kind == "op"
                    and toks[j - 1].val == "="
                    and toks[j - 2].kind == "name"
                ):
                    j -= 2
                cands.append(max(j, 0))
                break
            crossed = False
            while j >= 0 and toks[j].kind == "name":
                name = toks[j].val
                if crossed and ctx.is_symbol(name) and not _homonym_letter(name, ctx):
                    break  # "... \leq M, i \in I": the algebra ends in a symbol
                if j >= 1 and toks[j - 1].kind == "op" and toks[j - 1].val == ",":
                    j -= 2
                    crossed = True
                    continue
                # "... q_{f, l} l, f \in F": a letter of a sum of the row,
                # written after a factor and before the comma, is a factor of
                # the summand (the value of the index); the tail starts behind
                # it, and behind a name with a label ("(j - i) w_{max} , i \\in I")
                factor = (
                    crossed
                    and j >= 1
                    and (
                        toks[j].val in summed
                        or not SCRIPT_LABELS.isdisjoint(toks[j].val.split("_")[1:])
                    )
                    and not ctx.is_symbol(toks[j].val)
                    and toks[j - 1].kind in ("rb", "close", "name", "num")
                )
                if not factor:
                    j -= 1
                break
            cands.append(j + 1)
            break
    return min(cands)


def _tuple_before(toks: list[_Tok], comma: int) -> int:
    """Where the tail starts when ``toks[comma]`` separates two tuples: at the
    first one if it can be no argument. ``c_{i, k, j, l} (i, j) , (k, l) \\in A``
    is stated for the tuples ``(i, j)`` and ``(k, l)``, because the symbol has
    the indices ``i`` and ``j`` already; and a number is no function."""
    j = comma - 1
    if j < 1 or toks[j].kind != "close":
        return comma
    while j >= 0 and toks[j].kind != "open":
        j -= 1
    members = [t.val for t in toks[j + 1 : comma - 1] if t.kind == "name"]
    i = j - 1
    if i >= 0 and toks[i].kind == "num" and len(members) > 1:
        return j
    if i < 0 or toks[i].kind != "rb":
        return comma
    while i >= 0 and toks[i].kind != "lb":
        i -= 1
    script = {t.val for t in toks[i + 1 : j - 1] if t.kind == "name"}
    return j if len(members) > 1 and set(members) <= script else comma


def _binder_names(toks: list[_Tok]) -> set[str]:
    """The names inside the binders of the row's sums (their letters among them)."""
    out: set[str] = set()
    for k, t in enumerate(toks):
        if not (t.kind == "cmd" and t.val == r"\sum"):
            continue
        if k + 2 >= len(toks) or toks[k + 1].kind != "op" or toks[k + 1].val != "_":
            continue
        if toks[k + 2].kind == "lb":
            end = _group_end(toks, k + 2)
            out.update(x.val for x in toks[k + 3 : end] if x.kind == "name")
        elif toks[k + 2].kind == "name":
            out.add(toks[k + 2].val)
    return out


def _is_label(toks: list[_Tok]) -> bool:
    """One symbol with its scripts and an optional argument list: ``Z``,
    ``Z_{1}``, ``f \\left(x , y\\right)``."""
    if not toks:
        return False
    if toks[0].kind == "name":
        i = 1
    elif toks[0].kind == "cmd" and toks[0].val in _SET_WRAPPERS and len(toks) > 1:
        if toks[1].kind != "lb":
            return False
        i = _group_end(toks, 1) + 1
    else:
        return False
    while i < len(toks) and toks[i].kind == "op" and toks[i].val in "_^":
        if i + 1 < len(toks) and toks[i + 1].kind == "lb":
            i = _group_end(toks, i + 1) + 1
        else:
            i += 2
    if i < len(toks) and toks[i].kind == "open":
        i = _group_end(toks, i) + 1
    return i >= len(toks)


def _relations(toks: list[_Tok]) -> list[tuple[int, str, bool]]:
    """Top-level relation tokens as ``(position, comparator, strict)``."""
    depths = _depths(toks)
    out: list[tuple[int, str, bool]] = []
    for k, t in enumerate(toks):
        if depths[k] != 0:
            continue
        if t.kind == "op" and t.val == "=":
            out.append((k, "eq", False))
        elif t.kind == "op" and t.val in "<>":
            out.append((k, "le" if t.val == "<" else "ge", True))
        elif t.kind == "cmd" and t.val in _REL_CMDS:
            out.append((k, _REL_CMDS[t.val], False))
    return out


# ---------------------------------------------------------------------------
# Emission
# ---------------------------------------------------------------------------


def _num_text(x: Fraction) -> str:
    if x.denominator == 1:
        return str(x.numerator)
    rest = x.denominator
    for p in (2, 5):
        while rest % p == 0:
            rest //= p
    if rest != 1:
        raise _Refuse("coefficient has no terminating decimal")
    text = f"{float(x):.12f}".rstrip("0").rstrip(".")
    if Fraction(text) != x:
        raise _Refuse("coefficient does not print exactly")
    return text


def _sym_text(s: _Sym) -> str:
    base = s.name if len(s.name) == 1 else r"\mathit{" + s.name.replace("_", r"\_") + "}"
    if not s.subs:
        return base
    return base + "_{" + ",".join(s.subs) + "}"


def _set_text(family: str) -> str:
    return r"\mathcal{" + family.replace("_", r"\_") + "}"


def _num_ident(x: Fraction) -> str:
    text = _num_text(x)
    return "n" + text.replace(".", "p").replace("-", "m")


def derived_declaration(name: str, shape: tuple[str, ...], definition: str) -> str:
    """The header line a derived parameter (or auxiliary variable) needs."""
    shape_s = ",".join(shape) if shape else "-"
    if definition.startswith("var:"):
        _var, domain, what = definition.split(":", 2)
        return (
            f"%@ var {name} shape={shape_s} domain={domain} role=auxiliary "
            f"drole=auxiliary_linearization lo=- hi=- :: derived: {what}"
        )
    kind = "scalar" if not shape else "vector" if len(shape) == 1 else "matrix"
    if definition.startswith("big_m:"):
        kind, definition = "big_m", definition.removeprefix("big_m:")
    return f"%@ param {name} shape={shape_s} kind={kind} domain=- :: derived: {definition}"


def _slug(subs: Iterable[str]) -> str:
    """The index expressions of a symbol as a part of a name (``k, i - 1``: ``kim1``)."""
    return re.sub(r"[^A-Za-z0-9]", "", "_".join(subs).replace("-", "m").replace("+", "p"))


def _derive(mag: Fraction, nums: list[_Sym], dens: list[_Sym], ctx: RowContext) -> _Sym:
    """Fold ``mag * prod(nums) / prod(dens)`` (all parameters, ``mag > 0``)
    into one derived parameter and return it as a symbol."""
    # shape: the distinct index expressions of the factors, each with the
    # family its own declaration gives that position
    exprs: list[str] = []
    shape: list[str] = []
    for s in [*nums, *dens]:
        fshape = ctx.shape(s.name)
        if len(fshape) != len(s.subs):
            raise _Refuse(f"factor {s.name!r} is written with a different arity than declared")
        for fam, e in zip(fshape, s.subs, strict=True):
            if e in exprs:
                if shape[exprs.index(e)] != fam:
                    raise _Refuse("one index expression over two families")
                continue
            exprs.append(e)
            shape.append(fam)
    told = {s.name: s.name for s in [*nums, *dens]}
    defined = dict(told)
    kept = len(nums) > 1 and any(_is_factor(s.name, ctx) for s in nums)
    if kept and any(
        shape.count(fam) > 1
        for s in [*nums, *dens]
        if not _is_factor(s.name, ctx)
        for fam in ctx.shape(s.name)
    ):
        # in_L * c over (G, G): the name says at which G each value is read,
        # or two rows would share one parameter
        for s in [*nums, *dens]:
            if s.subs and told[s.name] != s.name:
                raise _Refuse("a factor's product reads one parameter twice")
            if s.subs:
                told[s.name] = f"{s.name}_{_slug(s.subs)}"
                defined[s.name] = f"{s.name}[{', '.join(s.subs)}]"
    parts = [told[s.name] for s in nums]
    define = [defined[s.name] for s in nums]
    if mag != 1:
        parts.insert(0, _num_ident(mag))
        define.insert(0, _num_text(mag))
    name = "_x_".join(parts) if parts else "n1"
    definition = " * ".join(define) if define else "1"
    if dens:
        name += "_over_" + "_x_".join(told[s.name] for s in dens)
        definition += " / " + (" / ".join(defined[s.name] for s in dens))
    if ctx.is_symbol(name) and name not in ctx.derived:
        # A document that already declares the derived parameter (a canonical
        # document read again) uses the declaration as it stands.
        if name in ctx.params and ctx.shape(name) == tuple(shape):
            return _Sym(name, tuple(exprs))
        raise _Refuse(f"derived name {name!r} collides with a declared symbol")
    known = ctx.derived.get(name)
    if known is not None and known[0] != tuple(shape):
        raise _Refuse(f"derived parameter {name!r} would need two shapes")
    ctx.derived[name] = (tuple(shape), definition)
    return _Sym(name, tuple(exprs))


def _coefficient(coef: _Sym, ref: _Sym, m: _Mono, ctx: RowContext, scope: dict[str, str]) -> _Sym:
    """The coefficient as the canonical term can carry it.

    A canonical coefficient is a bare parameter name; its indices are implied:
    the referent's own when the shapes agree, otherwise the one letter in
    scope per family. Two cases have no such reading and are resolved here.

    *Written against its declaration* (``v`` declared over ``R``, written
    ``v_{p}`` with ``p \\in P``; ``M`` declared with three indices, written
    ``M_{i,s}``): the row is the evidence at hand. When every index is a
    letter this row binds, the coefficient is the derived parameter
    ``v_idx_P`` over the families the row binds those letters over. The
    departure from the declaration is recorded and makes the row a widened
    one. A letter nothing binds (a label, ``f_{L}``) stays the parser's
    finding.

    *Not the unique letter of its family* (``t_{k-1} \\cdot x_{i,k}``,
    ``n_{p} \\cdot z_{p,q}`` with two letters of one family in scope): when
    every index of the coefficient is one of the referent's own (or an offset
    of one, or a fixed element), the parameter *as seen from the referent's
    position* is still data: a derived parameter over the referent's shape.
    An index from outside the referent (``d_{i,j} \\cdot y`` under
    ``\\forall i, j``) does not fit that shape and the term has no place for
    it: the derived parameter is still used, but as a recorded departure, so
    the row is a widened one.
    """
    if not coef.subs:
        return coef
    cshape, rshape = ctx.shape(coef.name), ctx.shape(ref.name)
    if len(rshape) != len(ref.subs):
        return coef  # the referent's own arity is off: the parser's finding
    bound = {**scope, **dict(m.sums)}
    in_scope: dict[str, set[str]] = {}
    for letter, fam in bound.items():
        in_scope.setdefault(fam, set()).add(letter)
    for fam, expr in zip(rshape, ref.subs, strict=True):
        if re.fullmatch(_IDX_ATOM, expr):
            in_scope.setdefault(fam, set()).add(expr)

    def native(shape: tuple[str, ...]) -> bool:
        if coef.subs == ref.subs and shape == rshape:
            return True
        return all(in_scope.get(fam) == {e} for fam, e in zip(shape, coef.subs, strict=True))

    def from_referent() -> bool:
        atoms = {a for expr in ref.subs for a in re.findall(_IDX_ATOM, expr)}
        for expr in coef.subs:
            if re.fullmatch(r"\d+", expr):
                continue  # a fixed element, t_{0}: the same number wherever it is read
            lm = re.match(_IDX_ATOM, expr)
            if lm is None or lm.group() not in atoms:
                return False
        return True

    def from_row() -> bool:
        atoms = {a for expr in ref.subs for a in re.findall(_IDX_ATOM, expr)} | set(bound)
        for expr in coef.subs:
            if re.fullmatch(r"\d+", expr):
                continue
            lm = re.match(_IDX_ATOM, expr)
            if lm is None or lm.group() not in atoms:
                return False
        return True

    declared = len(cshape) == len(coef.subs) and all(
        re.fullmatch(r"\d+", expr)
        or ((lm := re.match(_IDX_ATOM, expr)) and lm.group() in in_scope.get(fam, set()))
        for fam, expr in zip(cshape, coef.subs, strict=False)
    )
    base, shape, note = coef.name, cshape, ""
    if not declared:
        if not ctx.redeclare:
            return coef
        fams: list[str] = []
        for expr in coef.subs:
            lm = re.fullmatch(rf"({_IDX_ATOM})(?:\s*[+-]\s*\d+)?", expr)
            row_fam = bound.get(lm.group(1)) if lm else None
            if row_fam is None:
                return coef
            fams.append(row_fam)
        base, shape = f"{coef.name}_idx_{'_'.join(fams)}", tuple(fams)
        note = f"{coef.name} written over ({', '.join(fams)}); declared over ({', '.join(cshape)})"
    if native(shape):
        name, out_shape, out_subs, definition = base, shape, coef.subs, note
    elif from_referent() or from_row():
        name = f"{coef.name}_{_slug(coef.subs)}_on_{ref.name}"
        out_shape, out_subs = rshape, ref.subs
        definition = f"{coef.name}[{', '.join(coef.subs)}] at {ref.name}[{', '.join(ref.subs)}]"
        if not from_referent() and _is_factor(coef.name, ctx):
            # a kept restriction that depends on a letter the variable does
            # not carry cannot be re-indexed at the variable (ADR-0018 point 22)
            raise _Refuse("a factor would lose an index at its referent")
        if not from_referent():
            # an index the referent does not carry: the derived parameter's
            # shape cannot hold it, which is a departure and is recorded
            outside = f"{definition}: an index from outside the referent is not in its shape"
            ctx.departures.append(outside)
    else:
        return coef
    if name == coef.name:
        return coef
    if ctx.is_symbol(name) and name not in ctx.derived:
        if not (name in ctx.params and ctx.shape(name) == out_shape):
            raise _Refuse(f"derived name {name!r} collides with a declared symbol")
    else:
        ctx.derived[name] = (out_shape, definition)
    if not declared:
        ctx.departures.append(note)
    return _Sym(name, out_subs)


def _as_written(sym: _Sym, m: _Mono, ctx: RowContext, scope: dict[str, str]) -> _Sym:
    """A parameter standing alone as a term, written against its declaration
    (other families, another number of indices): the derived parameter over
    the families this row binds its letters over, as a recorded departure.
    The same reading as for a coefficient (:func:`_coefficient`); a variable
    is never re-declared, and a letter nothing binds leaves the term as it is
    for the validator to refuse."""
    if not sym.subs or ctx.is_var(sym.name) or not ctx.redeclare:
        return sym
    bound = {**scope, **dict(m.sums)}
    fams: list[str] = []
    for expr in sym.subs:
        lm = re.fullmatch(rf"({_IDX_ATOM})(?:\s*[+-]\s*\d+)?", expr)
        row_fam = bound.get(lm.group(1)) if lm else None
        if row_fam is None:
            return sym
        fams.append(row_fam)
    declared = ctx.shape(sym.name)
    if tuple(fams) == declared:
        return sym
    name = f"{sym.name}_idx_{'_'.join(fams)}"
    note = f"{sym.name} written over ({', '.join(fams)}); declared over ({', '.join(declared)})"
    if ctx.is_symbol(name) and name not in ctx.derived:
        if not (name in ctx.params and ctx.shape(name) == tuple(fams)):
            raise _Refuse(f"derived name {name!r} collides with a declared symbol")
    else:
        ctx.derived[name] = (tuple(fams), note)
    ctx.departures.append(note)
    return _Sym(name, sym.subs)


def _factors(
    syms: list[_Sym], m: _Mono, ctx: RowContext, scope: dict[str, str], *, of: list[_Sym]
) -> list[_Sym]:
    """The parameters of a product as they can be folded into one: a factor
    written against its declaration is read as it would be alone
    (:func:`_as_written`). Only a product that needs it is touched: one whose
    factors (``of``: all of them) fit their declarations keeps its names."""
    families: dict[str, str] = {}
    for s in of:
        shape = ctx.shape(s.name)
        if len(shape) != len(s.subs):
            break
        if any(families.setdefault(e, fam) != fam for fam, e in zip(shape, s.subs, strict=True)):
            break
    else:
        return syms
    return [_as_written(s, m, ctx, scope) for s in syms]


def _homonym_variable(sym: _Sym, m: _Mono, ctx: RowContext, scope: dict[str, str]) -> _Sym:
    """A variable written over other families than its declaration, when the
    header declares a second variable of that letter for exactly these
    families (``x_idx_E_E`` next to ``x``): the row means that one.

    Nothing is invented here: a paper that uses one letter for two variables
    says so in its header, and the reader only tells the two apart by the
    families the row binds the written indices over. Without the declared
    sibling the term stays as written and the validator refuses it."""
    if not sym.subs or sym.name not in ctx.variables:
        return sym
    bound = {**scope, **dict(m.sums)}
    fams: list[str] = []
    for expr in sym.subs:
        lm = re.fullmatch(rf"({_IDX_ATOM})(?:\s*[+-]\s*\d+)?", expr)
        row_fam = bound.get(lm.group(1)) if lm else None
        if row_fam is None:
            return sym
        fams.append(row_fam)
    if tuple(fams) == ctx.shape(sym.name):
        return sym
    sibling = f"{sym.name}_idx_{'_'.join(fams)}"
    if sibling in ctx.variables and ctx.shape(sibling) == tuple(fams):
        return _Sym(sibling, sym.subs)
    return sym


def _emit_mono(m: _Mono, ctx: RowContext, scope: dict[str, str] | None = None) -> tuple[int, str]:
    scope = scope or {}
    if m.pw is not None:
        # the canonical grammar has |coef * ref| as a term of its own
        if not _single_term_abs(m):
            raise _Refuse("piecewise term outside a bound")
        _inner_sign, inner = _emit_mono(m.pw.branches[0][0], ctx, scope)
        return (-1 if m.coef < 0 else 1), rf"\left| {inner} \right|"
    if any(s.name == _INDEX_VALUE for s in (*m.syms, *m.dens)):
        raise _Refuse("index letter used as a value where no binder is known")
    variables = [s for s in m.syms if ctx.is_var(s.name)]
    params = [s for s in m.syms if not ctx.is_var(s.name)]
    if len(variables) > 1:
        raise _Refuse("product of variables " + ", ".join(repr(s.name) for s in variables))
    if any(ctx.is_var(s.name) for s in m.dens):
        raise _Refuse("division by a variable")
    if m.coef == 0:
        raise _Refuse("zero term")
    sign = -1 if m.coef < 0 else 1
    mag = abs(m.coef)
    dens = list(m.dens)
    body: str
    if len(params) + len(dens) > 1:
        both = [*params, *dens]
        params = _factors(params, m, ctx, scope, of=both)
        dens = _factors(dens, m, ctx, scope, of=both)
    if variables:
        var = _homonym_variable(variables[0], m, ctx, scope)
        if not params and not dens:
            body = _sym_text(var) if mag == 1 else f"{_num_text(mag)} \\cdot {_sym_text(var)}"
        else:
            coef = (
                params[0]
                if len(params) == 1 and not dens and mag == 1
                else _derive(mag, params, dens, ctx)
            )
            body = _sym_text(_coefficient(coef, var, m, ctx, scope)) + r" \cdot " + _sym_text(var)
    elif not params and not dens:
        body = _num_text(mag)
    elif len(params) == 1 and not dens:
        alone = _as_written(params[0], m, ctx, scope)
        body = _sym_text(alone) if mag == 1 else f"{_num_text(mag)} \\cdot {_sym_text(alone)}"
    elif len(params) == 2 and not dens and mag == 1 and not (params[0].subs and params[1].subs):
        a, b = params
        if a.subs:
            a, b = b, a  # the scalar is the coefficient
        body = _sym_text(a) + r" \cdot " + _sym_text(b)
    else:
        body = _sym_text(_derive(mag, params, dens, ctx))
    if m.sums:
        parts = [letter + r" \in " + _set_text(fam) for letter, fam in m.sums]
        parts += [f"{letter} {rel} {other}" for letter, rel, other in m.where]
        body = rf"\sum_{{{', '.join(parts)}}} {body}"
    return sign, body


def _single_term_abs(m: _Mono) -> bool:
    """``|coef * ref|`` with nothing outside the bars but a sign."""
    if m.pw is None or m.pw.kind != "abs" or len(m.pw.branches[0]) != 1:
        return False
    if abs(m.coef) != 1 or m.syms or m.sums or m.dens:
        return False
    inner = m.pw.branches[0][0]
    return inner.coef > 0 and not inner.sums and inner.pw is None and len(inner.syms) >= 1


def _emit_side(monos: list[_Mono], ctx: RowContext, scope: dict[str, str] | None = None) -> str:
    monos = [m for m in monos if m.coef != 0]
    if not monos:
        return "0"
    parts: list[str] = []
    for k, m in enumerate(monos):
        # a restriction is written only where this row binds its other index
        m = _settle_restrictions(m, scope or {})
        sign, body = _emit_mono(m, ctx, scope)
        if k == 0:
            parts.append(("- " if sign < 0 else "") + body)
        else:
            parts.append(("- " if sign < 0 else "+ ") + body)
    return " ".join(parts)


_INDEX_VALUE: Final = "__index_value__"


def _carries(monos: list[_Mono], letter: str) -> bool:
    """Whether every term has a symbol with ``letter`` among its subscripts."""
    return bool(monos) and all(
        any(
            letter in re.findall(_IDX_ATOM, piece)
            for s in m.syms
            if s.name != _INDEX_VALUE
            for piece in s.subs
        )
        for m in monos
    )


def _is_index_value(monos: list[_Mono]) -> bool:
    return (
        len(monos) == 1
        and len(monos[0].syms) == 1
        and monos[0].syms[0].name == _INDEX_VALUE
        and not monos[0].sums
    )


def _index_values(
    sides: list[list[_Mono]], pairs: list[tuple[str, str]], rd: _Reader
) -> list[list[_Mono]]:
    """Resolve index-value placeholders: ``t`` used as a number, with ``t``
    bound in this row over the family ``T``, is the derived parameter
    ``val_T`` indexed by ``t`` (the numeric value of an index element is
    data). A letter this row does not bind is refused."""
    ctx = rd.ctx
    tail = dict(pairs)
    out: list[list[_Mono]] = []
    for monos in sides:
        new: list[_Mono] = []
        for m in monos:
            local = dict(m.sums)

            def fix(sym: _Sym, local: dict[str, str] = local) -> _Sym:
                if sym.name != _INDEX_VALUE:
                    return sym
                letter = sym.subs[0]
                fam = local.get(letter) or tail.get(letter)
                if fam is None:
                    raise _Refuse(f"letter {letter!r} is used as a value but not bound in this row")
                name = "val_" + fam
                if ctx.is_symbol(name) and name not in ctx.derived:
                    if not (name in ctx.params and ctx.shape(name) == (fam,)):
                        raise _Refuse(f"derived name {name!r} collides with a declared symbol")
                else:
                    ctx.derived[name] = ((fam,), f"numeric value of the index over {fam}")
                return _Sym(name, (letter,))

            new.append(
                replace(m, syms=tuple(fix(s) for s in m.syms), dens=tuple(fix(s) for s in m.dens))
            )
        out.append(new)
    return out


def _piecewise_bound(
    sides: list[list[_Mono]], cmps: list[str]
) -> tuple[list[list[_Mono]], list[str], list[tuple[str, str]]]:
    """A piecewise term bounding from the convex side is a conjunction.

    ``|e| \\le b`` is ``-b \\le e \\le b``; ``max(e_1, e_2) \\le b`` is
    ``e_1 \\le b`` and ``e_2 \\le b``; ``b \\le min(e_1, e_2)`` likewise;
    an extremum over a binder quantifies the one inequality over it. These are
    the places such a term has an exact linear spelling: alone on the smaller
    (max, abs) or larger (min) side of a single inequality whose other side
    holds none. Returns the new sides, comparators and quantifier pairs to
    add; every other occurrence stays in the terms and is refused at emission.
    """
    flat = [m for monos in sides for m in monos if m.pw is not None and not _single_term_abs(m)]
    if not flat:
        return sides, cmps, []
    if len(flat) != 1 or len(sides) != 2 or len(cmps) != 1:
        raise _Refuse("piecewise term outside a bound")
    k = 0 if any(m.pw is not None for m in sides[0]) else 1
    (mono,) = flat
    pw = mono.pw
    assert pw is not None
    alone = len([m for m in sides[k] if m.coef != 0]) == 1
    plain = mono.coef == 1 and not (mono.syms or mono.sums or mono.dens)
    smaller = (k == 0 and cmps[0] == "le") or (k == 1 and cmps[0] == "ge")
    larger = (k == 0 and cmps[0] == "ge") or (k == 1 and cmps[0] == "le")
    nested = any(m.pw is not None for b in pw.branches for m in b)
    if not (alone and plain) or nested or any(m.pw is not None for m in sides[1 - k]):
        raise _Refuse("piecewise term outside a bound")
    bound = sides[1 - k]
    branches = [list(b) for b in pw.branches]
    extra = list(pw.binders)
    if pw.kind == "abs" and smaller:
        return [[_scale(m, Fraction(-1)) for m in bound], branches[0], bound], ["le", "le"], extra
    if pw.kind == "max" and smaller:
        if len(branches) == 1:
            return [branches[0], bound], ["le"], extra
        if len(branches) == 2:
            return [branches[0], bound, branches[1]], ["le", "ge"], extra
    if pw.kind == "min" and larger:
        if len(branches) == 1:
            return [bound, branches[0]], ["le"], extra
        if len(branches) == 2:
            return [branches[0], bound, branches[1]], ["ge", "le"], extra
    raise _Refuse("piecewise term outside a bound")


def _compared_letters(
    sides: list[list[_Mono]], pairs: list[tuple[str, str]], restrictions: list[str], rd: _Reader
) -> list[tuple[str, str]]:
    """``pairs`` with the letters a restriction compares (``i \\neq j``) and
    the algebra leaves free. Both sides of a comparison are elements of one
    family: the one the slots of the row declare for either letter."""
    if not rd.ctx.redeclare:
        return pairs
    out = list(pairs)
    free = {x for monos in sides for m in monos for x in _free_letters(m, rd.ctx)}
    summed = {letter for monos in sides for m in monos for letter, _fam in m.sums}
    for r in restrictions:
        parts = r.split(" ")
        if r.startswith("WHERE ") or len(parts) != 3:
            continue
        known = dict(out)
        letters = (parts[0], parts[2])
        families = {
            fam
            for x in letters
            for fam in ([known[x]] if x in known else sorted(rd.usage.get(x, ())))
        }
        if len(families) != 1:
            continue
        (fam,) = families
        out += [(x, fam) for x in letters if x not in known and x in free and x not in summed]
    return out


def _names_a_variable(monos: Iterable[_Mono], ctx: RowContext) -> bool:
    return any(
        any(ctx.is_var(s.name) for s in (*m.syms, *m.dens))
        or (m.pw is not None and any(_names_a_variable(b, ctx) for b in m.pw.branches))
        for m in monos
    )


def _data_extrema(sides: list[list[_Mono]], rd: _Reader) -> list[list[_Mono]]:
    """Piecewise factors that hold no variable are data: the largest of some
    parameters is a parameter. Each becomes one derived parameter over the
    letters it leaves free; a factor with a variable stays as it is."""
    word = {"abs": "absolute value", "max": "maximum", "min": "minimum"}

    def fold(m: _Mono) -> _Mono:
        if m.pw is None or _names_a_variable([_Mono(Fraction(1), pw=m.pw)], rd.ctx):
            return m
        kind = m.pw.kind
        value = rd.data_value(kind, [_Mono(Fraction(1), pw=m.pw)], f"{word[kind]} of data")
        return replace(m, pw=None, syms=(*m.syms, *value.syms))

    return [[fold(m) for m in monos] for monos in sides]


def _free_letters(m: _Mono, ctx: RowContext) -> list[str]:
    """Index letters a term uses without binding them (its own sums and the
    binders of a piecewise factor bind theirs)."""
    out: list[str] = []
    bound_here = {letter for letter, _fam in m.sums}

    def visit(x: _Mono, bound: set[str]) -> None:
        local = bound | {letter for letter, _fam in x.sums}
        for sym in (*x.syms, *x.dens):
            for piece in sym.subs:
                for atom in re.findall(_IDX_ATOM, piece):
                    free = atom in ctx.bound and not ctx.is_symbol(atom) and atom not in local
                    if free and atom not in out:
                        out.append(atom)
        if x.pw is not None:
            inner = local | {letter for letter, _fam in x.pw.binders}
            for branch in x.pw.branches:
                for y in branch:
                    visit(y, inner)

    visit(m, bound_here)
    return out


def _is_one_symbol(toks: list[_Tok]) -> bool:
    """One name with its scripts and nothing else (``x_{i + 1}``)."""
    if not toks or toks[0].kind != "name":
        return False
    i = 1
    while i < len(toks):
        if toks[i].kind != "op" or toks[i].val not in "_^" or i + 1 >= len(toks):
            return False
        i = _group_end(toks, i + 1) + 1 if toks[i + 1].kind == "lb" else i + 2
    return True


def _named_letters(m: _Mono) -> list[str]:
    """Letters the printed restrictions inside a term name, without those a
    sum or an extremum around the restriction binds."""
    out = list(m.named)
    if m.pw is not None:
        inner = [x for branch in m.pw.branches for y in branch for x in _named_letters(y)]
        own = {letter for letter, _fam in m.pw.binders}
        out += [*m.pw.named, *(x for x in inner if x not in own)]
    summed = {letter for letter, _fam in m.sums}
    return [x for x in dict.fromkeys(out) if x not in summed]


def _case_text(cond: str) -> str:
    """A case condition with ``i f`` and ``o t h e r w i s e``, printed letter
    by letter (an earlier rule may have read products into them), as words."""
    return _SPACED_CASE_WORD_RE.sub(lambda m: " " + re.sub(_CASE_GAP, "", m.group(1)) + " ", cond)


def _loose_case_letters(
    sides: list[list[_Mono]], quantified: set[str], name: str, ctx: RowContext
) -> list[str]:
    """Letters only the conditions of a case distinction test (derived symbols
    called ``name...``): neither a quantifier nor another term of the row says
    what they are. ``c_{a} = d_{a} + p_{r}`` if ``a`` belongs to ``r``, else
    ``d_{a}``, would state both branches for one ``a``."""
    tested: list[str] = []
    elsewhere = set(quantified)
    for m in (m for monos in sides for m in monos):
        cases = [s for s in m.syms if s.name.startswith(name)]
        if not cases:
            elsewhere.update(_free_letters(m, ctx))
            continue
        summed = {letter for letter, _fam in m.sums}
        for atom in (a for s in cases for piece in s.subs for a in re.findall(_IDX_ATOM, piece)):
            if atom not in summed and atom not in tested:
                tested.append(atom)
    return [x for x in tested if x not in elsewhere]


def _objective_scope(monos: list[_Mono], ctx: RowContext) -> tuple[list[_Mono], bool]:
    """An objective is a number, so a term with a free index letter is summed.

    ``\\sum_{i, k} |a_{ik}| + |d_{ik}|`` means the sum over both terms: the
    author's ``\\sum`` reaches further than the grammar's. A free letter is
    bound by the nearest sum written before the term that binds that letter;
    with none, the row is refused. Returns the terms and whether any scope
    was extended (a reading of the notation, recorded as widening).
    """
    out: list[_Mono] = []
    extended = False
    for k, m in enumerate(monos):
        free = _free_letters(m, ctx)
        if not free:
            out.append(m)
            continue
        add: list[tuple[str, str]] = []
        for letter in free:
            fam = next(
                (f for prev in reversed(monos[:k]) for le, f in prev.sums if le == letter), None
            )
            if fam is None:
                raise _Refuse(f"letter {letter!r} of an objective term is not summed")
            add.append((letter, fam))
        out.append(replace(m, sums=(*add, *m.sums)))
        extended = True
    return out, extended


def _epigraph(
    monos: list[_Mono], sense: str, row_id: str, rd: _Reader
) -> tuple[list[_Mono], list[tuple[str, str]]]:
    """A piecewise term of an objective, moved into constraints.

    Minimising ``w |e|`` or ``w max(e_1, e_2)`` with ``w \\ge 0`` is
    minimising ``w u`` subject to ``u \\ge e`` and ``u \\ge -e`` (or
    ``u \\ge e_k``): the standard exact reformulation with an explicit
    auxiliary variable. The mirror cases (maximising ``-w |e|``, ``w min(..)``)
    are covered; the non-convex ones are refused. A symbolic weight is taken
    to be non-negative, which the derived variable's description states.

    Returns the objective's terms with each piecewise term replaced by its
    auxiliary variable, and the defining rows as ``(tag suffix, row text)``.
    """
    ctx = rd.ctx
    out: list[_Mono] = []
    rows: list[tuple[str, str]] = []
    n = 0
    for m in monos:
        pw = m.pw
        if pw is None or _single_term_abs(m):
            out.append(m)
            continue
        if any(ctx.is_var(s.name) for s in (*m.syms, *m.dens)):
            raise _Refuse("piecewise term multiplied by a variable")
        upper = pw.kind in ("abs", "max")  # the auxiliary variable bounds from above
        positive = m.coef > 0
        convex = (sense == "min") == (positive == upper)
        if not convex or any(x.pw is not None for b in pw.branches for x in b):
            raise _Refuse("piecewise term the objective cannot linearise")
        n += 1
        outer = dict(m.sums)
        inner_letters = {letter for letter, _fam in pw.binders}
        letters: list[str] = []
        for branch in pw.branches:
            for x in branch:
                local = {letter for letter, _fam in x.sums} | inner_letters
                for sym in (*x.syms, *x.dens):
                    for piece in sym.subs:
                        for atom in re.findall(_IDX_ATOM, piece):
                            if atom in local or ctx.is_symbol(atom):
                                continue
                            if atom in outer:
                                if atom not in letters:
                                    letters.append(atom)
                            elif atom in ctx.bound:
                                raise _Refuse(f"letter {atom!r} of a piecewise term is not summed")
        letters = [x for x in outer if x in letters]  # the order the sums bind them in
        name = f"aux_{row_id}_{n}"
        if ctx.is_symbol(name) and name not in ctx.derived:
            raise _Refuse(f"derived name {name!r} collides with a declared symbol")
        domain = "non_negative" if pw.kind == "abs" else "continuous"
        what = {"abs": "absolute value", "max": "maximum", "min": "minimum"}[pw.kind]
        ctx.derived[name] = (
            tuple(outer[x] for x in letters),
            f"var:{domain}:{what} term {n} of the objective {row_id}, weight taken as non-negative",
        )
        aux = _Sym(name, tuple(letters))
        out.append(replace(m, pw=None, syms=(*m.syms, aux)))
        quantified = [(x, outer[x]) for x in letters] + list(pw.binders)
        scope = dict(quantified)
        tail = ""
        if quantified:
            tail = r" \qquad " + r",\; ".join(
                r"\forall " + letter + r" \in " + _set_text(fam) for letter, fam in quantified
            )
        lhs = _emit_side([_Mono(Fraction(1), (aux,))], ctx, scope)
        branches = [list(b) for b in pw.branches]
        if pw.kind == "abs":
            branches = [branches[0], [_scale(x, Fraction(-1)) for x in branches[0]]]
        cmp = r"\ge" if upper else r"\le"
        for k, side in enumerate(branches, start=1):
            rows.append((f"aux{n}_{k}", f"{lhs} {cmp} {_emit_side(side, ctx, scope)}{tail}"))
    return out, rows


#: A subscript the variable of a product can take over: an index letter, with
#: or without a fixed offset, or a fixed element.
_CARRIED_PIECE_RE = re.compile(rf"({_IDX_ATOM})(?:\s*([+-])\s*(\d+))?|\d+")


def _linear_products(
    sides: list[list[_Mono]], rd: _Reader
) -> tuple[list[list[_Mono]], list[tuple[str, str]]]:
    r"""Products of variables with a binary factor, each replaced by a variable.

    With ``b`` binary, ``p = b v`` is linear in one more variable (ADR-0018
    point 24). For a binary ``v`` it holds exactly when ``p \le b``,
    ``p \le v`` and ``p \ge b + v - 1``. For any other ``v``, bounded by
    ``U`` in absolute value, it holds exactly when ``-U b \le p \le U b`` and
    ``v - U (1 - b) \le p \le v + U (1 - b)``. ``b b`` is ``b``.

    ``p`` is a derived variable over the letters of both factors and ``U`` a
    derived big-M parameter; the defining rows follow the row that introduces
    ``p`` and range over every element of its families. The same product in
    another row is the same variable, defined once. A product without a binary
    factor is not linear and is refused, as is one whose factors are not
    written with the indices they are declared with (``t a_{i}`` for a symbol
    ``ta``). Returns the sides and the defining rows, ``(tag suffix, text)``.
    """
    ctx = rd.ctx
    rows: list[tuple[str, str]] = []
    out: list[list[_Mono]] = []
    for monos in sides:
        new: list[_Mono] = []
        for m in monos:
            factors = [s for s in m.syms if ctx.is_var(s.name)]
            if len(factors) < 2 or m.pw is not None or m.coef == 0:
                new.append(m)
                continue
            names = ", ".join(repr(s.name) for s in factors)
            if not ctx.redeclare:
                raise _Refuse(f"product of variables {names}")
            factors.sort(key=lambda s: (ctx.domain(s.name) != "binary", s.name, s.subs))
            while len(factors) > 1:
                first, second, *rest = factors
                if ctx.domain(first.name) != "binary":
                    raise _Refuse(f"product of variables {names}")
                if first == second:
                    factors = [first, *rest]
                    continue
                made, defined = _product_variable(first, second, ctx, len(rows))
                rows.extend(defined)
                factors = [made, *rest]
                factors.sort(key=lambda s: (ctx.domain(s.name) != "binary", s.name, s.subs))
            data = tuple(s for s in m.syms if not ctx.is_var(s.name))
            new.append(replace(m, syms=(*data, *factors)))
        out.append(new)
    return out, rows


def _product_variable(
    b: _Sym, v: _Sym, ctx: RowContext, n: int
) -> tuple[_Sym, list[tuple[str, str]]]:
    """The variable of the product ``b v`` (``b`` binary) and the rows that
    define it, or no rows when an earlier row of the document did."""
    what = f"product of variables {b.name!r}, {v.name!r}"
    families: dict[str, str] = {}
    offsets: dict[str, set[str]] = {}
    for s in (b, v):
        shape = ctx.shape(s.name)
        if len(shape) != len(s.subs):
            raise _Refuse(f"{what}: {s.name!r} is written with another number of indices")
        for fam, piece in zip(shape, s.subs, strict=True):
            pm = _CARRIED_PIECE_RE.fullmatch(piece)
            if pm is None:
                raise _Refuse(f"{what}: the index {piece!r} is not a letter")
            letter = pm.group(1)
            if letter is None:
                continue
            if letter not in ctx.bound or ctx.is_symbol(letter):
                raise _Refuse(f"{what}: {letter!r} is no index letter")
            if families.setdefault(letter, fam) != fam:
                raise _Refuse(f"{what}: one letter over two families")
            offsets.setdefault(letter, set()).add((pm.group(2) or "+") + (pm.group(3) or "0"))
    # x_{i + 1} y_{i + 1} is the product variable at i + 1
    shift = {k: next(iter(o)) for k, o in offsets.items() if len(o) == 1 and o != {"+0"}}

    def plain(s: _Sym) -> _Sym:
        pieces = []
        for piece in s.subs:
            pm = _CARRIED_PIECE_RE.fullmatch(piece)
            assert pm is not None
            pieces.append(pm.group(1) if pm.group(1) in shift else piece)
        return _Sym(s.name, tuple(pieces))

    pb, pv = plain(b), plain(v)
    letters = list(families)
    name = f"prod_{b.name}_x_{v.name}"
    seen = dict(zip(ctx.shape(b.name), pb.subs, strict=True))
    joined = (
        len(seen) == len(pb.subs)
        and len(set(ctx.shape(v.name))) == len(pv.subs)
        and all(x in families for x in (*pb.subs, *pv.subs))
        and all(
            seen.get(fam, x) == x and (fam in seen or x not in pb.subs)
            for fam, x in zip(ctx.shape(v.name), pv.subs, strict=True)
        )
    )
    if not joined and (pb.subs or pv.subs):
        # the factors do not meet in the indices of their common families
        # alone (x_{i, k} x_{j, k}): the name says how they are indexed
        marks = [re.sub(r"\s*\+\s*", "p", x) for x in (*pb.subs, *pv.subs)]
        name += "_at_" + "_".join(re.sub(r"\s*-\s*", "m", x) for x in marks)
    both = ctx.domain(v.name) == "binary"
    domain = ctx.domain(v.name)
    made = _Sym(
        name,
        tuple(f"{x} {shift[x][0]} {shift[x][1:]}" if x in shift else x for x in letters),
    )
    declared = (tuple(families.values()), f"var:{domain}:product of {b.name} and {v.name}")
    if name in ctx.derived:
        if ctx.derived[name] != declared:
            raise _Refuse(f"derived variable {name!r} would need two shapes")
        return made, []
    if ctx.is_symbol(name):
        raise _Refuse(f"derived name {name!r} collides with a declared symbol")
    ctx.derived[name] = declared
    one = Fraction(1)
    p, bs, vs = _Mono(one, (_Sym(name, tuple(letters)),)), _Mono(one, (pb,)), _Mono(one, (pv,))
    lines: list[tuple[str, list[_Mono]]]
    if both:
        lines = [(r"\le", [bs]), (r"\le", [vs]), (r"\ge", [bs, vs, _Mono(-one)])]
    else:
        bound = f"bound_{v.name}"
        stated = ((), f"big_m:upper bound on the absolute value of {v.name}")
        if ctx.derived.setdefault(bound, stated) != stated or bound in ctx.params:
            raise _Refuse(f"derived name {bound!r} collides with a declared symbol")
        u, ub = _Mono(one, (_Sym(bound, ()),)), _Mono(one, (_Sym(bound, ()), pb))
        lines = [(r"\le", [ub]), (r"\ge", [vs, _scale(u, -one), ub])]
        if domain == "non_negative":
            lines.append((r"\le", [vs]))
        else:
            lines += [(r"\ge", [_scale(ub, -one)]), (r"\le", [vs, u, _scale(ub, -one)])]
    tail = ""
    if letters:
        tail = r" \qquad " + r",\; ".join(
            r"\forall " + x + r" \in " + _set_text(families[x]) for x in letters
        )
    lhs = _emit_side([p], ctx, families)
    rows = [
        (f"prod{n + k}", f"{lhs} {cmp} {_emit_side(side, ctx, families)}{tail}")
        for k, (cmp, side) in enumerate(lines, start=1)
    ]
    return made, rows


def _letters_used(m: _Mono) -> set[str]:
    """The identifiers in the subscripts of a term's symbols."""
    out: set[str] = set()
    for sym in (*m.syms, *m.dens):
        for piece in sym.subs:
            out.update(re.findall(_IDX_ATOM, piece))
    if m.pw is not None:
        for branch in m.pw.branches:
            for y in branch:
                out |= _letters_used(y)
    return out


def _rename_letter(m: _Mono, old: str, new: str) -> _Mono:
    """The term with the summed letter ``old`` written as ``new`` throughout."""
    pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(old)}(?![A-Za-z0-9_])")

    def sym(s: _Sym) -> _Sym:
        return _Sym(s.name, tuple(pat.sub(new, piece) for piece in s.subs))

    def swap(x: str) -> str:
        return new if x == old else x

    pw = m.pw
    if pw is not None:
        pw = replace(
            pw,
            branches=tuple(tuple(_rename_letter(y, old, new) for y in b) for b in pw.branches),
        )
    return replace(
        m,
        syms=tuple(sym(s) for s in m.syms),
        dens=tuple(sym(s) for s in m.dens),
        sums=tuple((swap(letter), fam) for letter, fam in m.sums),
        where=tuple((swap(a), rel, swap(b)) for a, rel, b in m.where),
        groups=tuple(
            (tuple(swap(x) for x in subject), tuple(swap(x) for x in cond))
            for subject, cond in m.groups
        ),
        pw=pw,
    )


_MOVABLE_RELATIONS: Final = frozenset({"<", ">", r"\leq", r"\geq", r"\neq"})


def _settle_binders(
    sides: list[list[_Mono]],
    pairs: list[tuple[str, str]],
    restrictions: list[str],
    ctx: RowContext,
    *,
    tail: bool,
    objective: bool = False,
) -> tuple[list[list[_Mono]], list[tuple[str, str]], list[str], bool]:
    r"""Decide what every sum of the row runs over, the sums first.

    The canonical model has no shadowing: a summed letter that carries the
    name of a quantified index *is* that index, and its sum then repeats one
    summand (mp2graph issue 68). Printed rows reach that form in three ways,
    and the binder says which:

    - *The index of the row inside a binder.* ``\sum_{i : (i, j) \in A}``
      and ``\sum_{(i, j) \in A}`` under ``\forall j``: the sum runs over the
      letters the row does not bind, and ``j`` is the index of the row. This
      holds within a group of letters that a tuple names together
      (:func:`_binder_groups`); a plain letter is a group of its own. A
      letter that only the condition of a binder names never belongs to the
      sum when the row binds it or the summand does not use it.
    - *The range of a summed letter in the tail.* ``\sum_{q < s} D_{q}``
      under ``\forall s, q \in S``: every letter of the group is named by
      the tail, so the sum has nothing else to run over. The letters are the
      sum's; where the row does not use one outside its sums, the tail only
      states its range and the quantifier goes.
    - *A letter used twice.* Where the row does use such a letter outside
      the sum (``\sum_{j} a_{i,j} \le y_{j}`` under ``\forall i, j``), the
      sum's letter is another one and gets a name of its own.

    A row without a tail binds its free letters implicitly; there only the
    first reading applies. In an objective only a condition letter the
    summand does not use is taken out. Returns the sides, the quantifier
    pairs, the tail restrictions and whether the reading widened the row.
    """
    flat = [(si, mi) for si, side in enumerate(sides) for mi in range(len(side))]
    out = [list(side) for side in sides]
    free = {key: set(_free_letters(out[key[0]][key[1]], ctx)) for key in flat}
    quantified = {letter for letter, _fam in pairs}
    widened = False
    dummies: dict[str, list[tuple[int, int]]] = {}
    for key in flat:
        m = out[key[0]][key[1]]
        if not m.groups:
            continue
        if objective:
            outer: set[str] = set()
        elif tail:
            outer = quantified
        else:
            outer = set().union(*(free[k] for k in flat if k != key))
            # a letter of this sum is an index, so its use in another term is
            # the index of the row even if no binder of the document names it
            summed = {letter for letter, _fam in m.sums}
            for si, mi in (k for k in flat if k != key):
                n = out[si][mi]
                outer |= (summed & _letters_used(n)) - {letter for letter, _fam in n.sums}
        used = _letters_used(m)
        in_where = {x for a, _rel, b in m.where for x in (a, b)}
        drop: list[str] = []
        for subject, cond in m.groups:
            for c in cond:
                implied = not tail and not objective  # the row's implicit quantifier
                if c in outer or implied or (c not in used and c not in in_where):
                    drop.append(c)
            if objective:
                continue
            hit = [x for x in subject if x in outer]
            if not hit:
                continue
            if any(x not in outer for x in subject):
                drop.extend(hit)  # the row's index inside the binder
            elif tail:
                for x in hit:
                    dummies.setdefault(x, []).append(key)
        if drop:
            out[key[0]][key[1]] = _drop_letters(m, drop)
            widened = True
    if dummies:
        monos = [out[si][mi] for si, mi in flat]
        used_free = set().union(*(set(_free_letters(m, ctx)) for m in monos))
        used_free |= {b for m in monos for _a, _rel, b in m.where}
        taken = (
            set(ctx.bound)
            | quantified
            | {letter for m in monos for letter, _fam in m.sums}
            | set().union(*(_letters_used(m) for m in monos))
        )
        kept = list(restrictions)
        for x in sorted(dummies):
            mine = [
                r
                for r in kept
                if not r.startswith("WHERE ") and x in (r.split(" ")[0], r.split(" ")[2])
            ]
            pinned = any(r.startswith("WHERE ") and r.split(" ", 2)[1] == x for r in kept)
            movable = all(r.split(" ")[1] in _MOVABLE_RELATIONS for r in mine)
            if x in used_free or pinned or not movable:
                # the row uses its own letter of that name: the sum's is another
                fresh = x + "p"
                while fresh in taken or ctx.is_symbol(fresh):
                    fresh += "p"
                taken.add(fresh)
                for si, mi in dummies[x]:
                    out[si][mi] = _rename_letter(out[si][mi], x, fresh)
                continue
            # the tail stated the range of the summed letter; a restriction it
            # states between that letter and an index of the row is the sum's
            for r in mine:
                a, rel, b = r.split(" ")
                rel, other = (rel, b) if a == x else (_RELATION_FLIPPED[rel], a)
                for si, mi in dummies[x]:
                    m = out[si][mi]
                    if (x, rel, other) not in m.where:  # the binder may say it too
                        out[si][mi] = replace(m, where=(*m.where, (x, rel, other)))
                kept.remove(r)
            pairs = [p for p in pairs if p[0] != x]
            widened = True
        restrictions = kept
    return out, pairs, restrictions, widened


def _settle_restrictions(m: _Mono, scope: dict[str, str]) -> _Mono:
    """Keep the restrictions of a sum that the row can state exactly.

    A restriction compares a summed letter with another index by position in
    one family. It holds only when the other index is bound in this row (a
    quantified letter, or another letter of the same sum) over the family of
    the summed letter. A candidate that fails is dropped, and the sum runs
    over the whole family: the widening the reader has always recorded.
    """
    if not m.where:
        return m
    summed = dict(m.sums)
    reach = {**scope, **summed}
    kept = tuple(
        (letter, rel, other)
        for letter, rel, other in m.where
        if letter in summed and reach.get(other) == summed[letter]
    )
    return m if kept == m.where else replace(m, where=kept)


def _merge_guard(sides: list[list[_Mono]], ctx: RowContext) -> None:
    """Widening must not merge terms the source keeps apart.

    A balance row sums the same variable over two different restricted sets
    (in-arcs minus out-arcs). Widened to the base family both sums become the
    same term and the row a tautology: such a row is refused, not promoted.
    """
    seen: dict[str, tuple[str, ...]] = {}
    for monos in sides:
        for m in monos:
            if m.coef == 0 or not m.sums or m.pw is not None:
                continue
            _sign, body = _emit_mono(replace(m, coef=abs(m.coef)), ctx)
            first = seen.setdefault(body, m.origin)
            if first != m.origin:
                raise _Refuse("widening would merge sums over different sets")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

_TRAILING_RE = re.compile(r"(?:[\s.,;:]|\\quad|\\qquad|\\;|\\,)+$")


def canonicalize_row(
    body: str,
    ctx: RowContext,
    *,
    objective: bool,
    widen: bool,
    sense: str = "min",
    row_id: str = "row",
) -> tuple[str, bool, list[tuple[str, str]]] | None:
    """Canonical spelling of one row body (the text between ``&`` and
    ``\\tag``), or ``None`` when the row is left to the parser.

    Returns ``(text, widened, extra rows)``. With ``widen=False`` only exact
    rewrites are produced; a row that needs a widened binder or a dropped tail
    condition returns ``None`` and is retried by the widening rule. The extra
    rows, ``(tag suffix, row text)``, define the auxiliary variables that an
    objective's piecewise terms (``sense`` says which way the objective runs,
    ``row_id`` names them) and products with a binary variable were replaced by.
    """
    snapshot = dict(ctx.derived)
    # First with the restrictions of sums over variables kept as 0/1 factors
    # (ADR-0018 point 22); a row whose factor cannot be written is read again
    # without factors, as before.
    # Off for callers that audit or repair declarations (redeclare=False): they
    # read the rows as printed, and a factor would change their evidence.
    for narrowing in (True, False) if ctx.redeclare else (False,):
        _NARROWING[0] = narrowing
        _NARROWED[0] = 0
        try:
            return _canonicalize(
                body, ctx, objective=objective, widen=widen, sense=sense, row_id=row_id
            )
        except (_Refuse, RecursionError, ZeroDivisionError, ValueError, IndexError):
            ctx.derived.clear()
            ctx.derived.update(snapshot)
            if not _NARROWED[0]:
                return None
        finally:
            _NARROWING[0] = True
    return None


def _canonicalize(
    body: str, ctx: RowContext, *, objective: bool, widen: bool, sense: str, row_id: str
) -> tuple[str, bool, list[tuple[str, str]]]:
    text = _TRAILING_RE.sub("", body.strip())
    ctx.departures.clear()
    toks = _lex(text)
    if not toks:
        raise _Refuse("empty row")
    cut = _tail_start(toks, ctx)
    alg, tail = toks[:cut], toks[cut:]
    while alg and alg[-1].kind == "op" and alg[-1].val in ",;.:":
        alg = alg[:-1]
    if not alg:
        raise _Refuse("no algebra")
    rels = _relations(alg)
    rd = _Reader(text, alg, ctx, widen=widen)
    rd.objective = objective
    rd.row_id = row_id
    rd.outer = {
        t.val
        for before, t in zip([None, *tail], tail, strict=False)
        if t.kind == "name"
        and not ctx.is_symbol(t.val)
        and not (before is not None and before.val in _BEFORE_A_SET)
    }
    # what the row is stated for; without a tail, what its symbols are indexed by
    rd.elements = frozenset(
        _membership_letters(text[tail[0].start : tail[-1].end])
        if tail
        else _script_letters(_without_binders(alg)) & ctx.bound
    )
    widened = False

    def side(lo: int, hi: int) -> list[_Mono]:
        sub = rd.child(alg[lo:hi])
        if lo == hi:
            raise _Refuse("empty side")
        monos = sub.expr()
        if sub.i != len(sub.toks):
            raise _Refuse(f"unread token {sub.toks[sub.i].val!r}")
        nonlocal widened
        widened = widened or sub.widened
        return monos

    if objective:
        if tail:
            raise _Refuse("objective with a tail")
        if rels:
            # "Z = expr" / "f(x) = expr" / "f = f_1 = expr": a leading segment
            # that is one bare symbol is a label and states no algebra; the
            # objective is the first segment that is an expression.
            if any(c != "eq" for _, c, _s in rels):
                raise _Refuse("relation in an objective")
            cuts = [-1, *[pos for pos, _c, _s in rels], len(alg)]
            segs = [(cuts[k] + 1, cuts[k + 1]) for k in range(len(cuts) - 1)]
            stated = [(lo, hi) for lo, hi in segs if lo < hi and not _is_label(alg[lo:hi])]
            if len(stated) > 1:
                # "Z = Z_1 + d Z_2 = \sum c x + d \sum e y": the paper states
                # the objective several times and every statement is the
                # objective. The first one that can be read is taken; a later
                # one only if it names a variable (not a value, "= 100").
                first: _Refuse | None = None
                for k, (lo, hi) in enumerate(stated):
                    if k and not any(t.kind == "name" and ctx.is_var(t.val) for t in alg[lo:hi]):
                        continue
                    derived_before = dict(ctx.derived)
                    try:
                        return _canonicalize(
                            text[alg[lo].start : alg[hi - 1].end],
                            ctx,
                            objective=True,
                            widen=widen,
                            sense=sense,
                            row_id=row_id,
                        )
                    except _Refuse as exc:
                        ctx.derived.clear()
                        ctx.derived.update(derived_before)
                        first = first or exc
                assert first is not None
                raise first
            monos = side(*(stated[0] if stated else segs[-1]))
        else:
            monos = side(0, len(alg))
        if widened and not widen:
            raise _Refuse("needs widening")
        monos, scoped = _objective_scope(monos, ctx)
        [monos], _pairs, _kept, settled = _settle_binders(
            [monos], [], [], ctx, tail=False, objective=True
        )
        if scoped or settled:
            widened = True
            if not widen:
                raise _Refuse("needs widening")
        (monos,) = _index_values([monos], [], rd)
        for m in monos:
            for sym in (*m.syms, *m.dens):
                if not sym.subs and sym.name in rd.shadowed:
                    raise _Refuse(f"bound letter {sym.name!r} used as a value")
        [monos] = _data_extrema([monos], rd)
        [monos], products = _linear_products([monos], rd)
        monos, extras = _epigraph(monos, sense, row_id, rd)
        extras = products + extras
        emitted = _emit_side(monos, ctx)
        if ctx.departures:
            widened = True
            if not widen:
                raise _Refuse("needs widening")
        return emitted, widened, extras

    if not rels:
        raise _Refuse("no relation")
    if any(strict for _, _c, strict in rels):
        widened = True
    bounds = [0]
    for pos, _c, _s in rels:
        bounds.extend((pos, pos + 1))
    bounds.append(len(alg))
    sides = [side(bounds[k], bounds[k + 1]) for k in range(0, len(bounds), 2)]
    cmps = [c for _, c, _s in rels]
    try:
        read = _piecewise_bound(sides, cmps)
    except _Refuse:
        # not a bound that splits exactly: an extremum of data is still data
        read = _piecewise_bound(_data_extrema(sides, rd), cmps)
    sides, cmps, quantified = read

    pairs: list[tuple[str, str]] = []
    restrictions: list[str] = []
    if tail:
        tail_src = text[tail[0].start : tail[-1].end]
        pairs, restrictions, tail_widened = _clauses(tail_src, rd, tail=True)
        widened = widened or tail_widened
    for q_letter, q_fam in quantified:  # the binder of an extremum quantifies its inequality
        if q_letter in {p[0] for p in pairs}:
            raise _Refuse("an extremum rebinds a quantified letter")
        pairs.append((q_letter, q_fam))
    if widened and not widen:
        raise _Refuse("needs widening")
    # every restriction must name two quantified letters; one the row leaves
    # free is quantified by it: "i \\neq j" is stated for every such i and j
    pairs = _compared_letters(sides, pairs, restrictions, rd)
    bound_letters = {p[0] for p in pairs}
    kept: list[str] = []
    for r in restrictions:
        if r.startswith("WHERE "):
            _w, letter, clause = r.split(" ", 2)
            fam = dict(pairs).get(letter)
            pname = re.match(r"\\mathit\{([^{}]*)\}|([A-Za-z_]\w*?)_\{", clause)
            name = (pname.group(1) or pname.group(2)) if pname else ""
            if fam is not None and ctx.shape(name.replace("\\_", "_")) == (fam,):
                kept.append(clause)
                continue
        else:
            a, _op, b = r.split(" ")
            if a in bound_letters and b in bound_letters:
                kept.append(r)
                continue
        widened = True  # a condition on a letter this row does not quantify
        if not widen:
            raise _Refuse("needs widening")
    restrictions = kept

    # what every sum runs over, now that the quantifiers of the row are known
    sides, pairs, restrictions, settled = _settle_binders(
        sides, pairs, restrictions, ctx, tail=bool(pairs)
    )
    if settled:
        widened = True
        if not widen:
            raise _Refuse("needs widening")
    bound_letters = {p[0] for p in pairs}

    sides = _index_values(sides, pairs, rd)
    for monos in sides:
        for m in monos:
            for sym in (*m.syms, *m.dens):
                if not sym.subs and sym.name in rd.shadowed:
                    raise _Refuse(f"bound letter {sym.name!r} used as a value")
    if loose := _loose_case_letters(sides, bound_letters, f"case_{row_id}_", ctx):
        raise _Refuse(f"a case condition tests {', '.join(loose)}, which the row does not bind")
    # the letters in scope of every term: the tail's, or (no tail) the free
    # letters the implicit quantifier will bind over their one usage family
    scope = dict(pairs)
    if not tail and not quantified:
        for monos in sides:
            for m in monos:
                bound_here = {letter for letter, _fam in m.sums}
                for sym in (*m.syms, *m.dens):
                    for piece in sym.subs:
                        lm = re.match(_IDX_ATOM, piece)
                        fams = rd.usage.get(lm.group()) if lm else None
                        if lm and lm.group() not in bound_here and fams and len(fams) == 1:
                            scope[lm.group()] = next(iter(fams))
    # A restriction may name an index of the row only. Without a tail the
    # implicit quantifier binds the free letters that no sum of the row binds:
    # a letter summed in one term and free in another is not an index of the row.
    summed_somewhere = {letter for monos in sides for m in monos for letter, _fam in m.sums}
    row_scope = {
        letter: fam
        for letter, fam in scope.items()
        if letter in bound_letters or letter not in summed_somewhere
    }
    sides = [[_settle_restrictions(m, row_scope) for m in monos] for monos in sides]
    if widened:
        _merge_guard(sides, ctx)
    sides, products = _linear_products(sides, rd)
    out = _emit_side(sides[0], ctx, scope)
    for k, cmp in enumerate(cmps):
        out += f" {_REL_OUT[cmp]} " + _emit_side(sides[k + 1], ctx, scope)
    if pairs or restrictions:
        clauses = [r"\forall " + letter + r" \in " + _set_text(fam) for letter, fam in pairs]
        out += r" \qquad " + r",\; ".join(clauses + restrictions)
    if ctx.departures:
        widened = True
        if not widen:
            raise _Refuse("needs widening")
    return out, widened, products
