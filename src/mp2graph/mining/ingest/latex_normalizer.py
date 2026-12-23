r"""Non-canonical LaTeX normalizer (M1b).

Authors do not write the *canonical* LaTeX grammar that
:func:`mp2graph.codec.from_canonical_latex` parses. They write unicode
operators (U+2264/U+2265 ``<=``/``>=``, U+2200 for-all, U+2208 element-of,
U+00D7 times, U+2212 minus), ascii shorthands
(``<= >= !=``), use ``*`` for multiplication, wrap index sets in
``\mathbb`` or ``\mathrm`` rather than ``\mathcal``, and sprinkle
redundant whitespace. This module turns such author LaTeX into canonical
LaTeX by applying a **versioned, ordered rewrite-rule table**, recording
one :class:`~mp2graph.mining.provenance.Rewrite` per firing with a
:class:`~mp2graph.mining.provenance.SourceSpan` into the *original* text,
then parses and validates the result.

The exact target spellings are derived from
:mod:`mp2graph.codec.latex` -- the parser accepts ``\le``/``\ge``/``=``
comparators, ``\forall``/``\in``/``\mathcal{...}`` quantifiers and
binders, ``\cdot`` between a coefficient and a referent, and ``\sum_{...}``
aggregations. Rules only ever rewrite *toward* those spellings.

The ``%@`` annotation header carries the symbol table and is treated as
opaque: rewrites are confined to the algebraic ``align`` body so the
header is never corrupted. A few rules *read* the header (declared names
and shapes) and the body's binders to resolve scripts deterministically:
see :class:`DocContext` and the ``superscript_*`` / ``label_subscript``
rules (issue lp2graph#63).
"""

# This module's whole job is mapping unicode Greek and look-alike codepoints
# to canonical ASCII names, so the "ambiguous character" lint fires on every
# table entry by design. A file-level directive keeps the tables free to be
# reformatted; the per-line `noqa: RUF001` comments this replaces were
# orphaned whenever `ruff format` exploded the dict literals, which left the
# CI format gate and the lint gate unable to pass at the same time.
# ruff: noqa: RUF001

from __future__ import annotations

import re
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from functools import lru_cache
from typing import NamedTuple

from mp2graph.codec import from_canonical_latex
from mp2graph.core.validate import ValidationError, validate
from mp2graph.mining.ingest import binder_print
from mp2graph.mining.ingest.result import IngestionResult
from mp2graph.mining.ingest.row_canon import (
    GREEK_NAMES,
    NONLINEAR_FUNCTIONS,
    SCRIPT_LABELS,
    RowContext,
    binder_has_condition,
    body_letter_families,
    canonicalize_row,
    derived_declaration,
    fixed_element,
    spells_greek,
)
from mp2graph.mining.provenance import ProvenanceMap, Rewrite, SourceSpan
from mp2graph.mining.versions import REWRITE_RULES_VERSION

# ---------------------------------------------------------------------------
# Rewrite-rule table (ordered, versioned)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RewriteRule:
    """One named rewrite rule.

    ``pattern`` is a compiled regex; ``replacement`` is either a literal
    replacement string (``re.sub`` semantics) or a callable
    ``match -> str``. ``rule_id`` is stamped into every emitted
    :class:`Rewrite` together with :data:`REWRITE_RULES_VERSION`.
    """

    rule_id: str
    pattern: re.Pattern[str]
    replacement: str | Callable[[re.Match[str]], str]
    note: str = ""
    #: A replacement that also sees the document context (declared names,
    #: bound letters). When set, ``replacement`` is ignored. Returning the
    #: match unchanged means "this rule does not apply here" and records
    #: no rewrite.
    ctx_replacement: Callable[[re.Match[str], DocContext], str] | None = None


def _rule(
    rule_id: str, regex: str, repl: str | Callable[[re.Match[str]], str], note: str = ""
) -> RewriteRule:
    return RewriteRule(rule_id=rule_id, pattern=re.compile(regex), replacement=repl, note=note)


def _ctx_rule(
    rule_id: str,
    pattern: re.Pattern[str],
    repl: Callable[[re.Match[str], DocContext], str],
    note: str = "",
) -> RewriteRule:
    return RewriteRule(
        rule_id=rule_id, pattern=pattern, replacement="", note=note, ctx_replacement=repl
    )


# Index-set wrapper normalization: the parser only resolves binder/quantifier
# sets spelled ``\mathcal{...}``. Authors often write ``\mathbb`` or
# ``\mathrm``. Rewrite the wrapper macro, preserving the set name.
def _to_mathcal(m: re.Match[str]) -> str:
    return r"\mathcal{" + m.group(1) + "}"


def _pad(m: re.Match[str], repl: str) -> str:
    """Space-guard a plain-identifier replacement so it never glues onto an
    adjacent letter or digit (``x\\bar{t}`` must not become ``xt_bar``)."""
    s = m.string
    left = " " if m.start() > 0 and s[m.start() - 1].isalnum() else ""
    right = " " if m.end() < len(s) and s[m.end()].isalnum() else ""
    return left + repl + right


def _plain_name(s: str) -> str:
    """The plain ``\\w+`` spelling of an identifier: ``\\mathit`` unwrapped,
    escaped underscores restored, MathML letter-spacing collapsed."""
    s = s.strip()
    mm = re.fullmatch(r"\\mathit\{([^{}]*)\}", s)
    if mm:
        s = mm.group(1)
    return s.replace("\\_", "_").replace(" ", "")


#: Accent spellings seen as the FIRST ``\overset``/``\underset`` argument in
#: Tier-2 MathML-derived corpus formulas (combining characters included) →
#: the standard accent command the pair collapses to. Only mapped arguments
#: rewrite; ``\overset{def}{=}``-style annotations fall through to
#: ``overset_base`` unchanged.
_OVERSET_ACCENTS: dict[str, str] = {
    "~": "tilde",
    "\\sim": "tilde",
    "\\tilde": "tilde",
    "\u0303": "tilde",
    "\u02dc": "tilde",
    "^": "hat",
    "\\wedge": "hat",
    "\\hat": "hat",
    "\u0302": "hat",
    "-": "bar",
    "\\bar": "bar",
    "\\overline": "bar",
    "\u0304": "bar",
    "¯": "bar",
    "⃗": "vec",
    "→": "vec",
    "\\rightarrow": "vec",
    "\\vec": "vec",
    # A left arrow marks the opposite direction of the same letter (inbound
    # and outbound trains): its own name, never the plain letter. ``\lvec``
    # and ``\lrvec`` are internal spellings only accent_ident reads.
    "\\leftarrow": "lvec",
    "\u20d6": "lvec",
    "←": "lvec",
    "\\leftrightarrow": "lrvec",
    "\u0307": "dot",
    "\\cdot": "dot",
    "\\cdot\\cdot": "ddot",
    "\u0308": "ddot",
    "\u0306": "breve",
    "\u030c": "check",
}

_UNDERSET_ACCENTS: dict[str, str] = {
    "\\underline": "underline",
    "_": "underline",
    "-": "underline",
    "\u0332": "underline",
}


def _accent_alts(table: dict[str, str]) -> str:
    return "|".join(re.escape(k) for k in sorted(table, key=len, reverse=True))


def _overset_accent_repl(m: re.Match[str]) -> str:
    return "\\" + _OVERSET_ACCENTS[m.group(1).strip()] + "{" + m.group(2) + "}"


_RELATION_BASE_RE = re.compile(
    r"\s*(?:=|<|>|\\(?:leq?|geq?|leqslant|geqslant|neq?|approx|equiv|sim|triangleq)(?![A-Za-z]))\s*"
)
_ANNOTATION_RE = re.compile(
    r"\s*(?:|︷|⏞|\\(?:text|mathrm|textrm|mathit)\s*\{[^{}]*\}|[A-Za-z]{2,}\.?|\(\w+\))\s*"
)


def _overset_base_repl(m: re.Match[str]) -> str:
    """Drop what is written above a base only when it is an annotation: words
    (``def``), a brace, an equation reference, or anything above a relation.
    A single sign above a symbol is part of its name (an arrow, a dot, a
    label): one that overset_accent does not know is left in place, so the
    row stays outside the grammar instead of being read as the plain symbol."""
    note, base = m.group(1), m.group(2)
    if _ANNOTATION_RE.fullmatch(note) or _RELATION_BASE_RE.fullmatch(base):
        return "{" + base + "}"
    return m.group(0)


def _underset_accent_repl(m: re.Match[str]) -> str:
    return "\\" + _UNDERSET_ACCENTS[m.group(1).strip()] + "{" + m.group(2) + "}"


def _accent_ident_repl(m: re.Match[str]) -> str:
    inner = m.group(2) if m.group(2) is not None else m.group(3)
    inner = re.sub(r"\\(?:text|textrm|mathrm)\{\s*([A-Za-z])\s*\}", r"\1", inner)
    return _pad(m, _plain_name(inner) + "_" + m.group(1))


def _prime_ident_repl(m: re.Match[str]) -> str:
    deco = m.group(2)
    n = deco.count("'") + deco.count("′") + deco.count("\\prime")
    return _pad(m, _plain_name(m.group(1)) + "p" * n)


_SUM_GROUP = re.compile(r"\\sum_\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}\s*")


def _sum_merge_repl(m: re.Match[str]) -> str:
    binders = [g.strip() for g in _SUM_GROUP.findall(m.group(0))]
    if any(binder_has_condition(b) for b in binders[:-1]):
        # "c \in C : a \in A_{c}" before another sum: joined by a comma, the
        # next binder would read as part of that condition. The structural
        # row rule reads nested sums as they stand.
        return m.group(0)
    return r"\sum_{" + ", ".join(binders) + "} "


#: An accent's operand: a ``\mathit`` name or a (possibly MathML-spaced)
#: letter run — never a compound expression, which stays untouched.
_ACCENT_INNER = (
    r"(?:\\mathit\{[^{}]*\}|\\(?:text|textrm|mathrm)\{\s*[A-Za-z]\s*\}|[A-Za-z](?:\s?[A-Za-z0-9])*)"
)


#: Unicode Greek codepoint -> canonical spelled-out name (final sigma folds
#: into sigma: the positional variant is typography, not identity).
_GREEK_UNICODE: dict[str, str] = {
    "α": "alpha",
    "β": "beta",
    "γ": "gamma",
    "δ": "delta",
    "ε": "epsilon",
    "ζ": "zeta",
    "η": "eta",
    "θ": "theta",
    "ι": "iota",
    "κ": "kappa",
    "λ": "lambda",
    "μ": "mu",
    "ν": "nu",
    "ξ": "xi",
    "ο": "omicron",
    "π": "pi",
    "ρ": "rho",
    "ς": "sigma",
    "σ": "sigma",
    "τ": "tau",
    "υ": "upsilon",
    "φ": "phi",
    "χ": "chi",
    "ψ": "psi",
    "ω": "omega",
    "Γ": "Gamma",
    "Δ": "Delta",
    "Θ": "Theta",
    "Λ": "Lambda",
    "Ξ": "Xi",
    "Π": "Pi",
    "Σ": "Sigma",
    "Υ": "Upsilon",
    "Φ": "Phi",
    "Ψ": "Psi",
    "Ω": "Omega",
    "ℓ": "ell",
    "ϑ": "vartheta",
    "ϕ": "varphi",
    "ϵ": "varepsilon",
    "ϖ": "varpi",
    "ϱ": "varrho",
    "℘": "wp",
}


# ---------------------------------------------------------------------------
# Declaration-driven script resolution (issue lp2graph#63)
# ---------------------------------------------------------------------------
#
# The canonical grammar has no superscripts, and every subscript position is
# an index. Authors use scripts for two unrelated things: INDICES
# (``x_{i}^{k}`` with ``k`` bound by a binder or quantifier) and LABELS
# (``t_{i}^{arr}``, ``v_{i}^{c}``, ``h_{min}``, ``Z_{1}``). Which one a
# script is, is decidable from the document itself: the ``%@`` header says
# which names exist and which carry a shape, and the ``align`` body says
# which letters are bound. So these rules resolve scripts deterministically
# and bijectively: an index script moves into the subscript, a label script
# folds into a plain ``\w+`` name (the same convention as ``accent_ident``:
# ``t_arr``, ``v_c``, ``tau_de``, ``h_min``), and anything else is left
# untouched for the parser to refuse by name. The declaration sidecar has
# to declare the folded spellings; that is the lab's vocabulary step.


@dataclass(frozen=True, slots=True)
class DocContext:
    r"""What a document declares and binds, read once per context rule.

    ``declared`` holds every ``%@ index``/``param``/``var`` name,
    ``shaped`` the param/var names declared with a non-empty shape, and
    ``bound`` every letter the body binds through ``\in`` binders and
    quantifiers, tuple binders ``(i, j) \in``, ``\forall i, j`` lists and
    big-operator ranges ``\sum_{i = 1}^{n}``.
    """

    declared: frozenset[str]
    shaped: frozenset[str]
    bound: frozenset[str]
    #: ``%@ param`` names and ``%@ var`` names (for the product rule).
    params: frozenset[str] = frozenset()
    variables: frozenset[str] = frozenset()
    #: ``%@ index`` names. A family and a symbol may share a name (the periods
    #: \mathcal{T} and the horizon T), so this is not ``declared`` minus the
    #: symbols.
    families: frozenset[str] = frozenset()
    #: Declared shape (index families per subscript position) of params/vars.
    shapes: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: Whether the document carries any ``%@`` declaration at all. Without
    #: one there is nothing to resolve scripts against, so every context
    #: rule leaves a bare snippet untouched (the repo converter normalizes
    #: header-less rows and applies its own symbol table afterwards).
    has_header: bool = False
    #: Derived parameters the structural row rules created (name -> (shape,
    #: definition)). One dict per normalization run, shared by every context
    #: of that run, so the declarations can be appended to the header.
    derived: dict[str, tuple[tuple[str, ...], str]] = field(default_factory=dict, compare=False)
    #: What the restriction behind every derived 0/1 factor says.
    readings: dict[str, tuple[str, ...]] = field(default_factory=dict, compare=False)
    #: letter -> the single family the body binds it over (exact binders).
    letter_family: dict[str, str] = field(default_factory=dict, compare=False)
    #: letter -> the family the header states for it (``%@ letter k over=I``).
    stated_family: dict[str, str] = field(default_factory=dict, compare=False)
    #: Letters the header states or a binder of the body binds. ``bound`` holds
    #: more: a letter that only takes an offset in a script (``x_{m + 1}``) is
    #: index arithmetic, and may still stand for one fixed element.
    index_letters: frozenset[str] = frozenset()
    #: ``False``: symbols written against their declaration are left as written.
    redeclare: bool = True
    #: Declared domain of every ``%@ var``.
    domains: dict[str, str] = field(default_factory=dict, compare=False)
    #: ``%@ run`` names: runs of letters the source defines as one symbol.
    runs: frozenset[str] = frozenset()
    #: ``%@ label`` names: a symbol with a script letter that is no index
    #: (``t_a``), or none above the symbol (``t^a``).
    labels: frozenset[str] = frozenset()

    @classmethod
    def build(
        cls,
        text: str,
        body: str,
        derived: dict[str, tuple[tuple[str, ...], str]] | None = None,
        *,
        redeclare: bool = True,
        readings: dict[str, tuple[str, ...]] | None = None,
    ) -> DocContext:
        header = _header_facts(tuple(ln for ln in text.splitlines() if "%@" in ln))
        # Index letters the header states (``%@ letter i over=I``) are bound in
        # every row, whether or not a binder in the body names them.
        # the markers of kept sets are not part of what the body binds
        body = strip_kept_sets(body)
        stated = set(header.letters) | binder_letters(body)
        bound = stated | bound_letters(body)
        letter_family = {**header.letters, **body_letter_families(body)}
        # A primed letter (p', spelled pp) runs over the family of its stem.
        primed = primed_letters(body, letter_family, bound, header.declared | header.families)
        stated |= set(primed)
        bound |= set(primed)
        letter_family = {**primed, **letter_family}
        return cls(
            declared=header.declared,
            shaped=header.shaped,
            bound=frozenset(bound),
            params=header.params,
            variables=header.variables,
            families=header.families,
            shapes=dict(header.shapes),
            has_header=bool(header.declared),
            derived=derived if derived is not None else {},
            readings=readings if readings is not None else {},
            letter_family=letter_family,
            stated_family=dict(header.letters),
            index_letters=frozenset(stated),
            redeclare=redeclare,
            domains=header.domains,
            runs=header.runs,
            labels=header.labels,
        )

    def row_context(self) -> RowContext:
        """The same facts in the shape the structural row reader takes."""
        return RowContext(
            params=self.params,
            variables=self.variables,
            indices=self.families,
            shapes=self.shapes,
            bound=self.bound,
            letter_family=self.letter_family,
            stated_family=self.stated_family,
            derived=self.derived,
            readings=self.readings,
            redeclare=self.redeclare,
            domains=self.domains,
        )


@dataclass(frozen=True, slots=True)
class _Header:
    """What the ``%@`` lines of a document state. Shared by every row that is
    normalized under them: callers copy the dicts before they change them."""

    declared: frozenset[str]
    shaped: frozenset[str]
    params: frozenset[str]
    variables: frozenset[str]
    families: frozenset[str]
    shapes: dict[str, tuple[str, ...]]
    letters: dict[str, str]
    domains: dict[str, str]
    runs: frozenset[str]
    labels: frozenset[str]


@lru_cache(maxsize=32)
def _header_facts(lines: tuple[str, ...]) -> _Header:
    """The declarations, index letters and runs of letters of a header, read
    once per header (every row of a paper is normalized under the same one)."""
    declared: set[str] = set()
    shaped: set[str] = set()
    params: set[str] = set()
    variables: set[str] = set()
    families: set[str] = set()
    shapes: dict[str, tuple[str, ...]] = {}
    letters: dict[str, str] = {}
    domains: dict[str, str] = {}
    runs: set[str] = set()
    labels: set[str] = set()
    for line in lines:
        lm = _LETTER_DECL_RE.match(line)
        if lm is not None:
            letters[lm.group(1)] = lm.group(2)
            continue
        rm = _RUN_DECL_RE.match(line)
        if rm is not None:
            runs.add(rm.group(1))
            continue
        nm = _LABEL_DECL_RE.match(line)
        if nm is not None:
            labels.add(nm.group(1))
            continue
        dm = _DECL_RE.match(line)
        if dm is None:
            continue
        kind, name, rest = dm.groups()
        declared.add(name)
        if kind == "param":
            params.add(name)
        elif kind == "var":
            variables.add(name)
            vm = re.search(r"\bdomain=(\S+)", rest)
            if vm is not None:
                domains[name] = vm.group(1)
        else:
            families.add(name)
        if kind != "index":
            sm = re.search(r"\bshape=(\S+)", rest)
            if sm is not None and sm.group(1) != "-":
                shaped.add(name)
                shapes[name] = tuple(f for f in sm.group(1).split(",") if f)
    return _Header(
        declared=frozenset(declared),
        shaped=frozenset(shaped),
        params=frozenset(params),
        variables=frozenset(variables),
        families=frozenset(families),
        shapes=shapes,
        letters=letters,
        domains=domains,
        runs=frozenset(runs),
        labels=frozenset(labels),
    )


#: Every name a body writes (a maximal word run that is no command).
_WRITTEN_NAME_RE = re.compile(r"(?<![\\A-Za-z0-9_])[A-Za-z0-9_]+")


def primed_letters(
    body: str, letter_family: dict[str, str], bound: set[str], taken: Collection[str]
) -> dict[str, str]:
    r"""Primed spellings of index letters that ``body`` writes, with the family
    of their stem: ``pp`` (``p'``) and ``ppp`` (``p''``) run over the family of
    ``p``.

    A prime is spelled as a trailing ``p`` (``prime_ident``: ``t' -> tp``), and
    callers fold primes the same way before they normalize. Without this
    reading a glued ``pp`` next to the bound letter ``p`` is split into two
    letters (``y_{p p'}`` became ``y_{p, p, p}``) and ``ip`` (``i'``) is a
    label. A run that is also two bound letters (``ip`` with ``i`` and ``p``
    both bound) stays two letters; a spelling the document declares or binds
    keeps that meaning, and a word such as ``up`` is a label.
    """
    out: dict[str, str] = {}
    written = set(_WRITTEN_NAME_RE.findall(body))
    for stem, family in sorted(letter_family.items()):
        if not re.fullmatch(r"[A-Za-z]+", stem):
            continue
        for k in (1, 2):
            name = stem + "p" * k
            if name in taken or name in bound or name in letter_family:
                continue
            if name in SCRIPT_LABELS:
                continue  # up: a direction, unless the header states the letter
            if stem != "p" and "p" in bound:
                continue  # ip: the bound letters i and p
            if name in written:
                out[name] = family
    return out


def binder_letters(body: str) -> set[str]:
    r"""Every letter a binder or a quantifier of ``body`` binds: ``\in``
    binders and their lists, tuple binders ``(i, j) \in``, ``\forall i, j``
    lists and big-operator ranges ``\sum_{i = 1}^{n}``."""
    return set(_binder_letters(body))


@lru_cache(maxsize=16)
def _binder_letters(body: str) -> frozenset[str]:
    bound: set[str] = set()
    for bm in _BOUND_IN_RE.finditer(body):
        listed = _split_top_commas(bm.group(1))
        if _OPERAND_BEFORE_RE.search(body, max(0, bm.start() - 24), bm.start()):
            listed = listed[1:]  # i \in I , j \in J: the set I ends the first clause
        bound.update(_plain_name(t) for t in listed)
    for bm in _BOUND_TUPLE_RE.finditer(body):
        inner = bm.group(1) if bm.group(1) is not None else bm.group(2)
        names = [_plain_name(t) for t in _split_top_commas(inner) if re.fullmatch(_TOK, t.strip())]
        bound.update(name for name in names if not fixed_element(name, names))
    for bm in _BOUND_NAMED_RE.finditer(body):
        bound.add(_plain_name(bm.group(1)))  # a = (i, j) \in A binds a as well
    for bm in _BOUND_FORALL_RE.finditer(body):
        bound.update(_plain_name(t) for t in _split_top_commas(bm.group(1)))
    for bm in _BIGOP_SUB_RE.finditer(body):
        for rm in _RANGE_BINDER_RE.finditer(bm.group(1)):
            bound.add(_plain_name(rm.group(1)))
        for rm in _CHAIN_BINDER_RE.finditer(bm.group(1)):
            bound.add(_plain_name(rm.group(1)))
    return frozenset(bound)


def bound_letters(body: str) -> set[str]:
    r"""Every letter ``body`` uses as an index: the letters its binders bind
    (:func:`binder_letters`) and letters that take an offset inside a script."""
    bound = binder_letters(body)
    # A letter that takes an offset inside a script (x^{t + 1}, d_{k - 1})
    # is index arithmetic: labels have no successor.
    for om in _OFFSET_SCRIPT_RE.finditer(body):
        bound.add(om.group(1))
    return bound


_DECL_RE = re.compile(r"^\s*%@\s*(index|param|var)\s+([A-Za-z_]\w*)(.*)$")
#: ``%@ letter i over=I``: an index letter and the family it ranges over. Not
#: part of the canonical header (the codec ignores the record); it tells the
#: script and row rules which letters are indices when no binder says so.
_LETTER_DECL_RE = re.compile(r"^\s*%@\s*letter\s+([A-Za-z_]\w*)\s+over=([A-Za-z_]\w*)")
#: ``%@ run td``: a run of letters that is one symbol, declared or not. Like
#: ``letter`` no part of the canonical header; no rule takes such a name apart.
_RUN_DECL_RE = re.compile(r"^\s*%@\s*run\s+([A-Za-z_]\w*)")
#: ``%@ label t_a``: the script ``a`` of ``t`` is part of the symbol's name and
#: no index, whatever the letter stands for elsewhere; ``%@ label t^a`` says so
#: of the superscript alone (``t_{d}^{a}`` next to ``t_{a}``). No part of the
#: canonical header either.
_LABEL_DECL_RE = re.compile(r"^\s*%@\s*label\s+([A-Za-z_]\w*(?:\^\w+)?)")
_TOK = r"(?:\\mathit\{[^{}]*\}|[A-Za-z]\w*)"
_BOUND_IN_RE = re.compile(r"(" + _TOK + r"(?:\s*,\s*" + _TOK + r")*)\s*\\in(?![A-Za-z])")
#: What stands in front of the last operand of a clause.
_OPERAND_BEFORE_RE = re.compile(
    r"(?:\\(?:in|notin|ni|subseteq|subset|cup|cap|setminus|backslash|neq?|leq?|geq?|lt|gt)"
    r"(?![A-Za-z])|[=<>/+-])\s*$"
)
_BOUND_TUPLE_RE = re.compile(
    r"\\left\(\s*([^()]*?)\s*\\right\)\s*\\in(?![A-Za-z])|\(\s*([^()]*?)\s*\)\s*\\in(?![A-Za-z])"
)
_BOUND_NAMED_RE = re.compile(
    r"(" + _TOK + r")\s*=\s*(?:\\left)?\(\s*[^()]*?\s*(?:\\right)?\)\s*\\in(?![A-Za-z])"
)
_OFFSET_SCRIPT_RE = re.compile(r"[_^]\{(?:[^{}]*,)?\s*([A-Za-z])\s*[+-]\s*\d+\s*(?:,[^{}]*)?\}")
_BOUND_FORALL_RE = re.compile(r"\\forall\s*(" + _TOK + r"(?:\s*,\s*" + _TOK + r")*)")
_BIGOP_SUB_RE = re.compile(
    r"\\(?:sum|prod|max|min|bigcup|bigcap)_\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}"
)
_RANGE_BINDER_RE = re.compile(r"(" + _TOK + r")\s*=")
#: ``1 \\le t \\le T`` in a binder: the letter in the middle runs
_CHAIN_BINDER_RE = re.compile(
    r"(?:<|\\leq?(?![A-Za-z]))\s*(" + _TOK + r")\s*(?:<|\\leq?(?![A-Za-z]))"
)
_SCRIPT_GRP = r"\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}"
_BASE = r"(?<![\\A-Za-z0-9_])(\\mathit\{[^{}]*\}|[A-Za-z]\w*)"
_BARE_SUB_RE = re.compile(
    r"(?<![\\A-Za-z0-9_])(\\mathit\{[^{}]*\}|[A-Za-z][A-Za-z0-9]*)_([A-Za-z0-9])(?![A-Za-z0-9_])"
)
_BARE_SUP_RE = re.compile(
    r"(?<![\\A-Za-z0-9_])(\\mathit\{[^{}]*\}|[A-Za-z]\w*(?:_\{[^{}]*\})?)\^([A-Za-z0-9*+-])"
    r"(?![A-Za-z0-9_{])"
)
_SUP_RULE_RE = re.compile(
    _BASE + r"(?:_" + _SCRIPT_GRP + r")?\^" + _SCRIPT_GRP + r"(?:_" + _SCRIPT_GRP + r")?"
)
_SUB_RULE_RE = re.compile(_BASE + r"_" + _SCRIPT_GRP + r"(?!\s*\^)")
_WRAP_RE = re.compile(
    r"\\(?:text|textrm|mathit|mathrm|mathtt|mathsf|mathbf|operatorname)\s*\{([^{}]*)\}"
)
_OFFSET_RE = re.compile(r"(" + _TOK + r")\s*([+-])\s*(\d+)")


def _split_top_commas(s: str) -> list[str]:
    """Split on commas outside braces/parentheses (``a, b_{c,d}`` -> 2)."""
    out: list[str] = []
    depth = 0
    cur: list[str] = []
    for ch in s:
        if ch in "{(":
            depth += 1
        elif ch in "})":
            depth -= 1
        if ch == "," and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


def _piece_word(piece: str) -> str | None:
    """The plain word a simple script piece spells, or ``None`` when the
    piece is not a simple token (nested scripts, delimiters, sums ...)."""
    q = piece.strip()
    wm = _WRAP_RE.fullmatch(q)
    if wm is not None:
        q = wm.group(1).strip()
    if q in ("*", r"\star", r"\ast"):
        return "star"
    if q in ("+", "-"):
        return "plus" if q == "+" else "minus"  # positive/negative parts: d^{+}, d^{-}
    if q in (r"\max", r"\min"):
        return q[1:]
    if re.fullmatch(r"[A-Za-z0-9](?:\s+[A-Za-z0-9])+", q):
        q = q.replace(" ", "")  # MathML letter spacing: d e p -> dep
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*|[0-9]+", q):
        return q
    return None


_FLAT_SUBSCRIPT_RE = re.compile(r"_\{([^{}]*)\}")
_LONE_INDEX_RE = re.compile(r"\s*([a-z])\s*(?:[+-]\s*\d+\s*)?")


@lru_cache(maxsize=512)
def _lone_indices(row: str) -> frozenset[str]:
    """The letters a row prints alone in a slot of a subscript."""
    pieces = (q for m in _FLAT_SUBSCRIPT_RE.finditer(row) for q in m.group(1).split(","))
    return frozenset(m.group(1) for q in pieces if (m := _LONE_INDEX_RE.fullmatch(q)))


class _Row(NamedTuple):
    """The row a script stands in: its text, and :func:`_lone_indices` of it."""

    text: str = ""
    lone: frozenset[str] = frozenset()


def _row_of(m: re.Match[str]) -> _Row:
    """The row a rewrite rule has matched in."""
    end = m.string.find("\n", m.start())
    start = m.string.rfind("\n", 0, m.start()) + 1
    text = m.string[start : len(m.string) if end < 0 else end]
    return _Row(text, _lone_indices(text))


def _bound_apart(word: str, ctx: DocContext, row: _Row) -> bool:
    r"""Whether the row binds each letter of an index word and not the word:
    ``\sum_{o \in S, d \in S} q_{od}`` in a paper that also has a letter ``od``.
    A letter that repeats is a prime (``pp`` is ``p^{'}``)."""
    if len(word) < 2 or not word.isalpha():
        return False
    if len(set(word)) < len(word):
        return False
    bound = binder_letters(row.text)
    return word not in bound and set(word) <= bound


def _indices_of_run(run: str, ctx: DocContext, row: _Row, *, by_name: bool) -> bool:
    """Whether a run of letters in a script is one index per letter: every
    letter is bound in the document or stands alone in a slot of the same row.
    With ``by_name`` two different small letters that the header declares as
    indices under their own names do as well. Known label words and longer
    runs that repeat a letter (``add``) are words."""
    if run.lower() in SCRIPT_LABELS or (len(run) > 2 and len(set(run)) < len(run)):
        return False
    named = by_name and len(set(run)) == len(run) == 2 and run.islower()
    return all(ch in ctx.bound or ch in row.lone or (named and ch in ctx.families) for ch in run)


def _primed_run(word: str, row: _Row) -> list[str] | None:
    """``jjp`` is ``j, j^{'}`` and ``qkkp`` is ``q, k, k^{'}`` where the row
    binds each of them: a letter next to its primed form is no word."""
    if "p" not in word[2:]:
        return None
    bound = binder_letters(row.text)
    run: list[str] = []
    i = 0
    while i < len(word):
        size = 2 if word[i : i + 2] in bound and word[i + 1 : i + 2] == "p" else 1
        run.append(word[i : i + size])
        i += size
    paired = any(len(x) == 2 and x[0] in run for x in run)
    return run if paired and set(run) <= bound and len(set(run)) == len(run) else None


@lru_cache(maxsize=512)
def _doubled_runs(row: str) -> frozenset[str]:
    """Runs of letters that are a word because an index would stand twice on one
    symbol: ``G_{i, n}^{in}``, or ``A_{p, q}^{pz}`` in a row that binds ``p`` and
    not ``z``. In ``b_{q}^{pz}`` beside it ``pz`` is the same word."""
    bound = binder_letters(row)
    words: set[str] = set()
    for m in _SUP_RULE_RE.finditer(row):
        below = _slot_letters(m.group(2)) | _slot_letters(m.group(4))
        for q in _split_top_commas(m.group(3)):
            w = _piece_word(q)
            if w is None or not w.isalpha() or re.fullmatch(r"[A-Za-z]p*", w):
                continue  # kp is k^{'}
            if w in bound or spells_greek(w):
                continue  # an index of its own
            twice = below & set(w) & bound
            if set(w) <= below or (twice and not set(w) <= bound):
                words.add(w)
    return frozenset(words)


#: A letter that stands alone: no command, no part of a name, no scripted symbol.
_LONE_TOKEN_RE = re.compile(r"(?<![\\A-Za-z0-9_])[A-Za-z](?![A-Za-z0-9_^])")
#: A run of two letters or more in a script slot, glued or letter by letter.
_LETTER_RUN_RE = re.compile(
    r"(?<=[{,])\s*(?:\\mathit\{\s*)?([A-Za-z]{2,5}|[A-Za-z](?:\s+[A-Za-z]){1,4})\s*\}?\s*(?=[,}])"
)


@lru_cache(maxsize=512)
def _placed_letters(row: str) -> frozenset[str]:
    """The letters a row uses outside its binders: alone in a script or as a
    value, in a run of letters that the row binds one by one, or on the set of
    a binder."""
    bound = binder_letters(row)
    start, tail = _row_algebra_span(row, 0)
    algebra, clauses = (row[start:tail], row[tail:]) if tail > start else (row, "")
    clauses += " ".join(m.group(1) for m in _BIGOP_SUB_RE.finditer(algebra))
    algebra = _BOUND_IN_RE.sub(" ", _BOUND_TUPLE_RE.sub(" ", _BIGOP_SUB_RE.sub(" ", algebra)))
    sets = " , ".join("{" + m.group(2) + "}" for m in _SCRIPT_GROUP_RE.finditer(clauses))
    text = f"{algebra} , {sets}"
    placed: set[str] = set()
    for m in _LETTER_RUN_RE.finditer(text):
        run = "".join(m.group(1).split())
        if set(run) <= bound:
            placed.update(run)
    placed.update(_LONE_TOKEN_RE.findall(_LETTER_RUN_RE.sub(" ", text)))
    return frozenset(placed)


def _hidden_indices(
    run: str, base: str, ctx: DocContext, row: _Row
) -> tuple[str, list[str]] | None:
    r"""``(label, indices)`` of a run of letters that hides an index: the row
    binds a letter of the run and uses it nowhere else, as in
    ``\sum_{j} p_{ij} = 1``. A binder binds something, so the run is no word.

    Its capitals are a label (``B_{Qjk}``: a kind ``Q`` of ``j, k``), its
    small letters indices. One small letter may be unknown to the paper: it is
    an index the row leaves free, or a label where the row prints the symbol
    with another letter in the same place (``v_{gj}`` next to ``v_{hj}``).
    Two unknown small letters or a letter that repeats make a word."""
    if not re.fullmatch(r"[A-Za-z]{2,6}", run) or run.lower() in SCRIPT_LABELS:
        return None
    if spells_greek(run) or len(set(run)) < len(run):
        return None
    in_row = binder_letters(row.text)
    if run in in_row or re.search(rf"(?<![A-Za-z]){' '.join(run)}\s*\\in(?![A-Za-z])", row.text):
        return None  # one index with a name of two letters
    if not {b for b in in_row if len(b) == 1 and b in run} - _placed_letters(row.text):
        return None
    known = in_row | ctx.bound
    unknown = [ch for ch in run if ch not in known]
    small = [ch for ch in unknown if ch.islower()]
    if len(small) > 1 or (small and len(unknown) > 1):
        return None
    label = [ch for ch in unknown if ch.isupper()]
    if small:
        spelled = r"\s*".join("([a-z])" if ch == small[0] else ch for ch in run)
        twin = re.compile(
            rf"(?<![A-Za-z0-9_]){re.escape(base)}_\{{\s*(?:\\mathit\{{)?{spelled}\s*[,}}]"
        )
        if set(twin.findall(row.text)) - {small[0]}:
            label = small
    return "".join(label), [ch for ch in run if ch not in label]


def _slot_letters(script: str | None) -> set[str]:
    """The letters that stand alone between the commas of a script."""
    pieces = (q.strip() for q in _split_top_commas(script or ""))
    return {q for q in pieces if re.fullmatch(r"[A-Za-z]", q)}


#: A word of three letters or more set as text: no run of index letters.
_TEXT_WORD_RE = re.compile(r"\\(?:text|textrm|mathrm)\s*\{\s*([A-Za-z]{3,})\s*\}")


def _index_pieces(
    piece: str, ctx: DocContext, row: _Row = _Row(), *, by_name: bool = False
) -> list[str] | None:
    """The index expressions a script piece denotes, or ``None`` if the
    piece is not made of index letters (a label, or something else)."""
    q = piece.strip()
    if _TEXT_WORD_RE.fullmatch(q):
        return None  # a word set as text, kept as such by text_ident_script
    w = _piece_word(q)
    if w is not None and w in ctx.bound:
        return list(w) if _bound_apart(w, ctx, row) else [w]
    om = _OFFSET_RE.fullmatch(q)
    if om is not None and _plain_name(om.group(1)) in ctx.bound:
        return [f"{_plain_name(om.group(1))} {om.group(2)} {om.group(3)}"]
    if re.fullmatch(r"[A-Za-z](?:\s+[A-Za-z])+", q) and _indices_of_run(
        "".join(q.split()), ctx, row, by_name=by_name
    ):
        return q.split()  # MathML spaces the letters of a word too: m i n is the label min
    glued = w is not None and re.fullmatch(r"[A-Za-z]{2,}", w) is not None
    if w is not None and glued and spells_greek(w):
        return None
    if w is not None and (run := _primed_run(w, row)) is not None:
        return run
    if w is not None and glued and _indices_of_run(w, ctx, row, by_name=by_name):
        # Glued single-letter indices (x_{ij} with i and j bound): the
        # dominant hand-written spelling. A word is a label only when at
        # least one of its letters is not bound (h_{min} with i bound).
        return list(w)
    return None


_SCRIPT_GROUP_RE = re.compile(r"([_^])\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}")
_TEXT_IDENT_RE = re.compile(r"\\(?:text|textrm|mathrm)\s*\{\s*([A-Za-z][A-Za-z0-9]*)\s*\}")
#: Two symbol tokens separated by whitespace only (no operator between them).
_PRODUCT_TOK = (
    r"(?:\\mathit\{[^{}]*\}|[A-Za-z][A-Za-z0-9]*(?:_(?!\{)[A-Za-z0-9]+)*)"
    r"(?:_\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})?"
)
_DECLARED_PRODUCT_RE = re.compile(
    r"(?<![\\A-Za-z0-9_])(" + _PRODUCT_TOK + r")([ \t]+)(" + _PRODUCT_TOK + r")(?![A-Za-z0-9_{])"
)


_ENV_WRAPPER_RE = re.compile(
    r"\\(?:begin|end)\{(?:matrix|aligned|gathered|split|array)\}(?:\{[^{}]*\})?"
)
_MATHBF_SET_RE = re.compile(r"\\mathbf\s*\{\s*(\\mathcal\{[^{}]*\}|[A-Za-z][A-Za-z0-9]*)\s*\}")
_TEXT_SYMBOL_RE = re.compile(r"\\(?:text|textrm|mathrm)\s*\{\s*([A-Za-z][A-Za-z0-9]*)\s*\}")
_FORALL_TAIL_RE = re.compile(r"\\forall\s*([^\n]*?)(?=\s*\\tag\{)")
_PAREN_SYMBOL_RE = re.compile(
    r"\\left\(\s*(\\mathit\{[^{}]*\}|[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*)\s*\\right\)"
)
_STRICT_RE = re.compile(r"(?<![<>=\\])([<>])(?![<>=])")
_ROW_RE = re.compile(r"^([ \t]*&)([^\n]*?)([ \t]*\\tag\{[^{}]*\}[ \t]*\\\\)[ \t]*$", re.MULTILINE)
_SYMBOL_SUB_RE = re.compile(
    r"(?<![\\A-Za-z0-9_])(\\mathit\{[^{}]*\}|[A-Za-z][A-Za-z0-9]*(?:_(?!\{)[A-Za-z0-9]+)*)"
    r"_\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}"
)
_ROW_BINDER_RE = re.compile(r"(\\mathit\{[^{}]*\}|[A-Za-z]\w*)\s*(?:\\in|=)")


def _row_algebra_span(text: str, pos: int) -> tuple[int, int]:
    """(row start, tail start) of the row containing ``pos``: the tail begins
    at the first top-level ``\\forall``/``\\qquad`` after the row's ``&``."""
    start = text.rfind("\n", 0, pos) + 1
    amp = text.find("&", start, pos)
    start = amp + 1 if amp >= 0 else start
    depth = 0
    i = start
    end = text.find("\n", pos)
    end = len(text) if end < 0 else end
    while i < end:
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif (
            depth == 0
            and ch == "\\"
            and (text.startswith(r"\forall", i) or text.startswith(r"\qquad", i))
        ):
            return start, i
        i += 1
    return start, end


_SCRIPT_NEXT_RE = re.compile(r"\s*[_^]")
_CALLED_RE = re.compile(r"(\\[A-Za-z]+|[A-Za-z0-9}])\s*$")


def _called(before: str) -> bool:
    """Whether a bracket behind ``before`` is the argument of a symbol."""
    m = _CALLED_RE.search(before)
    return m is not None and not m.group(1).startswith("\\")


def _paren_symbol_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    prefix = m.string[: m.start()]
    if prefix.count("{") != prefix.count("}"):
        return m.group(0)  # inside a script, (u) is a function argument, not a symbol
    if _called(prefix) and not _SCRIPT_NEXT_RE.match(m.string, m.end()):
        return m.group(0)  # F (x): a function of x; a factor needs no brackets
    return m.group(1)


def _mathbf_set_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    inner = m.group(1)
    before = m.string[max(0, m.start() - 12) : m.start()]
    # bold calligraphic is a set anywhere; a bold identifier only in set
    # position (after \in): a bold vector x is not the scalar x
    if inner.startswith(r"\mathcal") or re.search(r"\\in\s*$", before):
        return inner
    return m.group(0)


def _text_symbol_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    ident = m.group(1)
    after = m.string[m.end() : m.end() + 6]
    before = m.string[max(0, m.start() - 12) : m.start()]
    row = m.string[m.string.rfind("\n", 0, m.start()) + 1 : m.start()]
    in_script = row.count("{") > row.count("}")  # text_ident_script reads those
    if (
        ident in ctx.declared
        or (len(ident) == 1 and ident in ctx.bound and not in_script)
        or re.match(r"\s*(?:\\in|\\neq?(?![A-Za-z])|_\{|\^\{)", after)
        or re.search(r"\\in\s*$", before)
    ):
        return _pad(m, ident)
    return m.group(0)


def _shape_of(name: str, ctx: DocContext) -> tuple[str, ...] | None:
    """The shape a symbol is declared with, or the one the reader gave it in
    this run (the variable that stands for a product, a 0/1 factor)."""
    derived = ctx.derived.get(name)
    return ctx.shapes.get(name, derived[0] if derived is not None else None)


def _stands_alone(name: str, ctx: DocContext) -> bool:
    """Whether ``name`` alone in a slot is a declared symbol: one without
    indices. The letter ``t`` next to a declared ``t_{e}`` is the letter."""
    return name in ctx.params | ctx.variables and name not in ctx.shaped


def _bare_letter_families(body: str, ctx: DocContext) -> dict[str, str] | None:
    """Family of every free index letter of a row's algebra, from the declared
    shapes; ``None`` when a letter is undecidable (two families, or a
    position past the declared shape)."""
    bound = {_plain_name(b) for b in _ROW_BINDER_RE.findall(body)}
    families: dict[str, str] = {}
    for sm in _SYMBOL_SUB_RE.finditer(body):
        prefix = body[: sm.start()]
        if prefix.count("{") != prefix.count("}"):
            continue
        shape = _shape_of(_plain_name(sm.group(1)), ctx)
        if shape is None:
            continue
        for k, piece in enumerate(_script_pieces(sm.group(2), ctx)):
            om = _OFFSET_RE.fullmatch(piece.strip())
            letter = _plain_name(om.group(1) if om else piece.strip())
            if not re.fullmatch(r"[A-Za-z]\w*", letter):
                continue
            if letter in bound or _stands_alone(letter, ctx):
                continue
            if letter in SCRIPT_LABELS and letter not in ctx.index_letters:
                continue  # h_{p, min}: the smallest h, no index
            if k >= len(shape):
                return None
            if families.setdefault(letter, shape[k]) != shape[k]:
                return None
    return families


def _listed_with_other_part(rest: list[str], family: str) -> bool:
    """Whether the list a lone letter stands in (``k, k - 1 \\in S_low``) names
    another part of the family its slot has (``S_up``): then the list is right."""
    for clause in rest:
        if re.fullmatch(r"[A-Za-z]\w*", clause):
            continue
        hit = re.match(
            r"[A-Za-z]\w*(?:\s*[+-]\s*\w+)?\s*\\in\s*(?:\\mathcal\{)?\s*([A-Za-z]\w*)", clause
        )
        part = _plain_name(hit.group(1)) if hit else family
        return part != family and part.split("_")[0] == family.split("_")[0]
    return False


def _forall_lone_letters_repl(m: re.Match[str], ctx: DocContext) -> str:
    """``\\forall i, j \\in J`` / ``\\forall f``: a lone letter in the tail gets
    the family the declared shapes give it in this row's algebra."""
    if not ctx.has_header:
        return m.group(0)
    tail = m.group(1)
    clauses = [c.strip() for c in _split_top_commas(tail)]
    if not any(re.fullmatch(r"[A-Za-z]\w*", c) for c in clauses):
        return m.group(0)
    row_start = m.string.rfind("\n", 0, m.start()) + 1
    families = _bare_letter_families(m.string[row_start : m.start()], ctx)
    if families is None:
        return m.group(0)
    out: list[str] = []
    for i, cl in enumerate(clauses):
        if re.fullmatch(r"[A-Za-z]\w*", cl):
            if cl in families and not _listed_with_other_part(clauses[i + 1 :], families[cl]):
                out.append(rf"{cl} \in \mathcal{{{families[cl]}}}")
                continue
            nxt = clauses[i + 1] if i + 1 < len(clauses) else ""
            if re.match(r"[A-Za-z]\w*(?:\s*[+-]\s*\w+)?\s*\\in\b", nxt):
                out.append(cl)  # ``i, j \in J``: i shares j's set, handled downstream
                continue
            return m.group(0)
        else:
            out.append(cl)
    return r"\forall " + ", ".join(out)


_LONE_BINDER_RE = re.compile(r"(\\(?:sum|prod)_\{)\s*([A-Za-z]\w*(?:\s*,\s*[A-Za-z]\w*)*)\s*\}")
_TERM_PIECE = r"(?:\\mathit\{[^{}]*\}|[A-Za-z][A-Za-z0-9]*(?:_(?!\{)[A-Za-z0-9]+)*|\d+(?:\.\d+)?)(?:_\{[^{}]*\})?"
_DISTRIBUTE_RE = re.compile(
    r"(?<![\\A-Za-z0-9_])(" + _PRODUCT_TOK + r")\s*(?:\\cdot\s*)?"
    r"\\left\(\s*([-+]?\s*" + _TERM_PIECE + r"(?:\s*(?:\\cdot\s*)?" + _TERM_PIECE + r")?"
    r"(?:\s*[-+]\s*" + _TERM_PIECE + r"(?:\s*(?:\\cdot\s*)?" + _TERM_PIECE + r")?)*)\s*\\right\)"
)


def _lone_binder_repl(m: re.Match[str], ctx: DocContext) -> str:
    """``\\sum_{n} x_{n}``: a binder letter without a set gets the family the
    declared shapes give it in this row."""
    if not ctx.has_header:
        return m.group(0)
    letters = [x.strip() for x in m.group(2).split(",")]
    row_start = m.string.rfind("\n", 0, m.start()) + 1
    row_end = m.string.find("\n", m.end())
    row = m.string[row_start : row_end if row_end >= 0 else len(m.string)]
    families = _bare_letter_families(row, ctx)
    if not families or any(letter not in families for letter in letters):
        return m.group(0)
    return m.group(1) + ", ".join(rf"{x} \in \mathcal{{{families[x]}}}" for x in letters) + "}"


#: What ends a product: a sign, a relation, a comma, a tail, a closing brace.
_PRODUCT_END_RE = re.compile(
    r"\s*(?:$|[-+=<>,;:.}&\n]|\\[,;:!]|\\\\"
    r"|\\(?:leq?|geq?|neq?|leqslant|geqslant|lt|gt|qquad|quad|forall|tag|right|end)(?![A-Za-z]))"
)


_ONE_SYMBOL_RE = re.compile(r"(?:\\mathit\{[^{}]*\}|[A-Za-z]\w*)(?:\s*[_^]" + _SCRIPT_GRP + r")*")


def _distribute_repl(m: re.Match[str], ctx: DocContext) -> str:
    """``M \\left(1 - x_{i}\\right)`` with M a declared parameter is exactly
    ``M - M \\cdot x_{i}``: the coefficient distributes over the sum."""
    if not ctx.has_header:
        return m.group(0)
    prefix = m.string[: m.start()]
    if prefix.count("{") != prefix.count("}"):
        return m.group(0)
    start, tail = _row_algebra_span(m.string, m.start())
    if not (start <= m.start() < tail):
        return m.group(0)
    coef = m.group(1)
    cname = _plain_name(re.split(r"_\{", coef, maxsplit=1)[0])
    if cname not in ctx.params or cname.lower() in NONLINEAR_FUNCTIONS:
        return m.group(0)
    before = m.string[start : m.start()].rstrip()
    last = re.search(r"(\\[A-Za-z]+|[A-Za-z0-9}])$", before)
    if before.endswith(("-", "/")) or (
        last is not None and (not last.group(1).startswith("\\") or last.group(1) == r"\cdot")
    ):
        # - M (1 - x), a M (1 - x): the sign or factor in front applies to the
        # whole product; distributing here would leave it on the first term
        # only (issue lp2graph#67). The structural row rule handles these exactly.
        return m.group(0)
    if _PRODUCT_END_RE.match(m.string, m.end()) is None:
        # a (d - t) x: the factor behind the bracket belongs to every term too
        return m.group(0)
    inner = m.group(2).strip()
    if _ONE_SYMBOL_RE.fullmatch(inner):
        return m.group(0)  # E (f), F (x_{i}): a function; a factor needs no brackets
    # split the parenthesised sum at top-level +/- keeping signs
    pieces: list[tuple[str, str]] = []
    sign = "+"
    cur: list[str] = []
    depth = 0
    for ch in inner:
        if ch in "{":
            depth += 1
        elif ch in "}":
            depth -= 1
        if ch in "+-" and depth == 0:
            if "".join(cur).strip():
                pieces.append((sign, "".join(cur).strip()))
            sign = ch
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        pieces.append((sign, "".join(cur).strip()))
    out: list[str] = []
    for k, (sg, term) in enumerate(pieces):
        if re.fullmatch(r"\d+(?:\.\d+)?", term):
            prod = coef if term in ("1", "1.0") else f"{term} \\cdot {coef}"
        else:
            prod = f"{coef} \\cdot {term}"
        out.append((sg if (k or sg == "-") else "") + (" " if k else "") + prod)
    return " ".join(out).replace("  ", " ")


def _strict_relaxed_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    start, tail = _row_algebra_span(m.string, m.start())
    if not (start <= m.start() < tail):
        return m.group(0)  # a restriction in the quantifier tail keeps its <
    prefix = m.string[start : m.start()]
    if prefix.count("{") != prefix.count("}"):
        return m.group(0)  # inside a binder or set: not a row relation
    left = re.search(r"(?:^|[,;:\s])([A-Za-z]\w*)\s*$", m.string[start : m.start()])
    right = re.match(r"\s*([A-Za-z]\w*)\s*(?:$|[,;:.\\])", m.string[m.end() : tail + 1])
    if left and right:
        names = {left.group(1), right.group(1)}
        if names <= ctx.bound and not names & (ctx.params | ctx.variables):
            return m.group(0)  # i < j between two bound index letters is a restriction
    return r"\le" if m.group(1) == "<" else r"\ge"


def _implicit_quantifier_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    body = m.group(2)
    if r"\forall" in body or r"\qquad" in body or r"\min" in m.group(1) or r"\max" in m.group(1):
        return m.group(0)
    if _MEMBERSHIP_TAIL_RE.search(_TAIL_PUNCT_RE.sub("", body)):
        # x_{i, k} \le u , i \in I: the row has a tail, written without \forall.
        # A \qquad \forall after it would turn that tail into algebra; the rule
        # for free letters completes such a tail in its own spelling.
        return m.group(0)
    families = {
        letter: fam
        for letter, fam in (_bare_letter_families(body, ctx) or {}).items()
        if not _names_an_element(letter, ctx)
    }
    if not families:
        return m.group(0)
    tail = ", ".join(rf"{letter} \in \mathcal{{{fam}}}" for letter, fam in families.items())
    return m.group(1) + body.rstrip() + r" \qquad \forall " + tail + m.group(3)


def _names_an_element(letter: str, ctx: DocContext) -> bool:
    """Whether a capital or a word in a slot stands for one element or is part
    of a name (``a_{1, L}``, the last station; ``N^{T}``, through trains;
    ``t_{bus, i}``; ``n2_S``, the element 2 S): neither the header nor a binder of
    the document states it as an index. Greek letters and their primes are no
    words."""
    if letter in ctx.index_letters:
        return False
    if re.fullmatch(r"n\d+_[A-Z]", letter):
        return True
    greek = GREEK_NAMES & {letter, letter.removesuffix("p"), letter.removesuffix("pp")}
    return letter[0].isupper() or (re.fullmatch(r"[a-z]{3,}", letter) is not None and not greek)


def _row_binder_letters(row: str) -> set[str]:
    r"""Every letter a binder or a quantifier of ``row`` binds, a range in its
    tail included (``k = 1, \ldots, K``)."""
    return binder_letters(row) | {_plain_name(b) for b in _ROW_BINDER_RE.findall(row)}


_MAPPED_INDEX_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]\w*_\{([^{}]*)\}")


def _free_letter_families(body: str, ctx: DocContext) -> dict[str, str]:
    """Index letters the row leaves free, each with the family it is bound
    over, in order of first use.

    A letter is free when a slot of a declared symbol in the algebra names it
    and no binder or quantifier of the row binds it. Only a letter the
    document states as an index counts (the header names it, or a binder
    binds it somewhere). A name that stands for one element is no letter:
    the parameter ``n`` in ``x_{i, n}``, the number of stations ``S`` in
    ``a_{k, S + 1}``, a station ``m`` known only from ``d_{j, m + 1}``. The
    family is the one the slots of the row declare. Where they declare two,
    the family the document binds the letter over decides if it is one of
    them; a letter that stays undecided is left free.
    """
    start, tail = _row_algebra_span(body, 0)
    algebra = body[start:tail] if tail > start else body
    bound = _row_binder_letters(body)
    slots: dict[str, list[str]] = {}
    for sm in _SYMBOL_SUB_RE.finditer(algebra):
        prefix = algebra[: sm.start()]
        if prefix.count("{") != prefix.count("}"):
            continue
        shape = _shape_of(_plain_name(sm.group(1)), ctx)
        pieces = _script_pieces(sm.group(2), ctx)
        if shape is None or len(pieces) != len(shape):
            continue
        for k, piece in enumerate(pieces):
            om = _OFFSET_RE.fullmatch(piece.strip())
            letter = _plain_name(om.group(1) if om else piece.strip())
            if (
                not re.fullmatch(r"[A-Za-z]\w*", letter)
                or letter not in ctx.index_letters
                or letter in bound
                or _stands_alone(letter, ctx)
            ):
                continue
            seen = slots.setdefault(letter, [])
            if shape[k] not in seen:
                seen.append(shape[k])
    # a letter inside an index map, i_{k} ("the train at position k"): its slot
    # says what i ranges over, the header what k does
    nested = {
        x
        for sm in _SYMBOL_SUB_RE.finditer(algebra)
        for mm in _MAPPED_INDEX_RE.finditer(sm.group(2))
        for piece in _split_top_commas(mm.group(1))
        # one letter per place; "a d d" is the word add
        for x in re.findall(r"^\s*([A-Za-z]\w*)(?:\s*[+-]\s*\d+)?\s*$", piece)
        if x in ctx.index_letters
        and x in ctx.letter_family
        and x not in bound
        and x not in slots
        and not _stands_alone(x, ctx)
    }
    out: dict[str, str] = {}
    for letter, families in slots.items():
        if len(families) == 1:
            out[letter] = families[0]
        elif ctx.letter_family.get(letter) in families:
            out[letter] = ctx.letter_family[letter]
    out.update((x, ctx.letter_family[x]) for x in sorted(nested))
    # The canonical model keeps no indices on a coefficient: c_{k} \cdot x_{w, i}
    # is read through the one index of the row that ranges over the family of
    # k. A second index over that family would make the coefficient ambiguous
    # and the row unreadable, so such a letter stays free.
    crowded = _coefficient_families(algebra, ctx)
    if crowded:
        bound_over = body_letter_families(body.replace("\\_", "_"))
        in_scope = [*bound_over.values(), *out.values()]
        out = {x: f for x, f in out.items() if not (f in crowded and in_scope.count(f) > 1)}
    # A sum whose own letter its summand does not use runs over the free letter
    # of its family (see _letters_a_sum_takes): that letter belongs to the sum.
    taken = _letters_a_sum_takes(algebra, bound, ctx)
    return {x: f for x, f in out.items() if x not in taken}


_TERM_END_RE = re.compile(r"\\(?:leqslant|geqslant|leq|geq|neq|le|ge|ne|qquad|forall)(?![A-Za-z])")


def _term_end(algebra: str, pos: int) -> int:
    """End of the term that starts at ``pos``: the next sign, comparator or
    tail outside every brace and parenthesis."""
    depth = 0
    i = pos
    while i < len(algebra):
        ch = algebra[i]
        if ch == "\\":
            if algebra[i + 1 : i + 2] in ("{", "}"):
                i += 2  # \{ and \} are delimiters, not groups
                continue
            if depth == 0 and _TERM_END_RE.match(algebra, i):
                return i
        elif ch in "{([":
            depth += 1
        elif ch in "})]":
            depth -= 1
        elif depth == 0 and ch in "+-=<>":
            return i
        i += 1
    return len(algebra)


def _script_pieces(script: str, ctx: DocContext) -> list[str]:
    """The index expressions of a subscript, glued letters apart (``l lp, b, j``:
    four). Next to a comma only index letters are: ``e, m i n`` ends in a word."""
    pieces = _split_top_commas(script)
    out: list[str] = []
    for piece in pieces:
        run = piece.split()
        letters = len(run) > 1 and all(re.fullmatch(r"[A-Za-z]p*", x) for x in run)
        apart = letters and (len(pieces) == 1 or all(x in ctx.bound for x in run))
        out.extend(run if apart else [piece])
    return out


def _letters_a_sum_takes(algebra: str, bound: set[str], ctx: DocContext) -> set[str]:
    r"""Free letters that a sum of the row runs over although its binder names
    another letter (``\sum_{g \in F} y_{h, n}``).

    The canonical model stores the families of a binder and not its letters,
    and pairs each family with the first free letter of that family in the
    summand (:mod:`mp2graph.core.scope`). Such a sum runs over ``h``. A
    quantifier for ``h`` would take the letter from it, and the sum would
    repeat one summand."""
    taken: set[str] = set()
    for bm in _BIGOP_SUB_RE.finditer(algebra):
        if not algebra.startswith(("\\sum", "\\prod"), bm.start()):
            continue
        summand = algebra[bm.end() : _term_end(algebra, bm.end())]
        slots: list[tuple[str, str | None]] = []
        for sm in _SYMBOL_SUB_RE.finditer(summand):
            shape = ctx.shapes.get(_plain_name(sm.group(1)), ())
            for k, piece in enumerate(_script_pieces(sm.group(2), ctx)):
                om = _OFFSET_RE.fullmatch(piece.strip())
                letter = _plain_name(om.group(1) if om else piece.strip())
                slots.append((letter, shape[k] if k < len(shape) else None))
        used = {x for x, _ in slots}
        mine: set[str] = set()
        for letter, family in body_letter_families(bm.group(1).replace("\\_", "_")).items():
            if letter in used:
                continue
            pick = next(
                (x for x, f in slots if f == family and x not in bound and x not in mine), None
            )
            if pick is not None:
                mine.add(pick)
        taken |= mine
    return taken


def _coefficient_families(algebra: str, ctx: DocContext) -> set[str]:
    r"""Families in the shapes of the subscripted parameters ``algebra`` uses as
    coefficients (``c_{k} \cdot x_{w, i}``)."""
    out: set[str] = set()
    for sm in _SYMBOL_SUB_RE.finditer(algebra):
        name = _plain_name(sm.group(1))
        if name in ctx.params and re.match(r"\s*\\cdot(?![A-Za-z])", algebra[sm.end() :]):
            out.update(ctx.shapes.get(name, ()))
    return out


def _free_letter_bound_repl(m: re.Match[str], ctx: DocContext) -> str:
    r"""A row that leaves an index letter free is stated for every element of
    the letter's family: ``x_{i, j} \le y_{i} \forall i \in I`` binds ``j``
    as well. The print gives no range for such a letter, so the quantifier is
    a recorded reading, not a restatement.

    The family comes from the declared shapes. A caller that audits or
    repairs declarations (``redeclare=False``) reads binders as evidence for
    those shapes, so the rule stays out of its way: a quantifier made from
    the declarations is no evidence for them."""
    if not ctx.has_header or not ctx.redeclare:
        return m.group(0)
    body = m.group(2)
    families = _free_letter_families(body, ctx)
    if not families:
        return m.group(0)
    stem = _TAIL_PUNCT_RE.sub("", body)
    _, tail = _row_algebra_span(body, 0)
    if tail < len(body):  # a tail after \forall or \qquad
        added = "".join(rf",\; \forall {x} \in \mathcal{{{f}}}" for x, f in families.items())
    elif _MEMBERSHIP_TAIL_RE.search(stem):  # a tail of memberships without \forall
        added = "".join(rf", {x} \in \mathcal{{{f}}}" for x, f in families.items())
    else:
        added = r" \qquad \forall " + ", ".join(
            rf"{x} \in \mathcal{{{f}}}" for x, f in families.items()
        )
    return m.group(1) + stem + added + m.group(3)


#: Punctuation and spacing an author leaves at the end of a row.
_TAIL_PUNCT_RE = re.compile(r"(?:\s|[,.;:]|\\[,;:!])+$")
#: ``..., i \in I`` at the end of a row: the last clause of a membership tail.
_MEMBERSHIP_TAIL_RE = re.compile(
    r",\s*" + _TOK + r"(?:\s*,\s*" + _TOK + r")*\s*\\in\s*"
    r"(?:\\mathcal\{[\w\\]+\}|\\mathit\{\w+\}|[A-Za-z_]\w*)$"
)

_ANY_ROW_RE = re.compile(
    r"^([ \t]*(?:\\(?:min|max)\\quad[ \t]*)?&)([^\n]*?)([ \t]*\\tag\{[^{}]*\}[ \t]*\\\\)[ \t]*$",
    re.MULTILINE,
)
_KEY_DROP_RE = re.compile(r"\s+|\\forall|\\qquad|\\quad|\\;|\\,|&")


def _row_key(s: str) -> str:
    """A row's spelling with the canonical emitter's free choices removed
    (spacing, ``\\mathit`` wrappers, ``\\leq``/``\\le``): two rows with the
    same key are the same canonical row, and the structural rules leave them
    alone."""
    s = re.sub(r"\\mathit\{([^{}]*)\}", lambda m: m.group(1).replace("\\_", "_"), s)
    s = re.sub(r"\\mathcal\{([^{}]*)\}", lambda m: m.group(1).replace("\\_", "_"), s)
    s = s.replace("\\leq", "\\le").replace("\\geq", "\\ge").replace("\\neq", "\\ne")
    return _KEY_DROP_RE.sub("", s)


def _row_structural_repl(m: re.Match[str], ctx: DocContext, *, widen: bool) -> str:
    if not ctx.has_header:
        return m.group(0)
    head, body, tail = m.group(1), m.group(2), m.group(3)
    objective = "\\min" in head or "\\max" in head
    tag = re.search(r"\\tag\{([^{}]*)\}", tail)
    row_id = tag.group(1).replace("\\_", "_") if tag else "row"
    done = canonicalize_row(
        body,
        ctx.row_context(),
        objective=objective,
        widen=widen,
        sense="max" if "\\max" in head else "min",
        row_id=re.sub(r"\W", "_", row_id),
    )
    if done is None:
        return m.group(0)
    text, _widened, extras = done
    printed = strip_kept_sets(body)
    quantified = ("\\forall" in text) == ("\\forall" in printed)
    if quantified and _row_key(text) == _row_key(printed) and not extras:
        return m.group(0)  # a marker the reader did not use is dropped at the end
    out = head + " " + text + tail
    for suffix, row in extras:
        # the rows that define an auxiliary variable follow the row that uses it
        out += "\n  & " + row + " \\tag{" + (row_id + "_" + suffix).replace("_", "\\_") + "} \\\\"
    return out


def _row_exact_repl(m: re.Match[str], ctx: DocContext) -> str:
    return _row_structural_repl(m, ctx, widen=False)


def _row_widened_repl(m: re.Match[str], ctx: DocContext) -> str:
    return _row_structural_repl(m, ctx, widen=True)


_CASES_RE = re.compile(
    r"(?:\\left\s*\\\{\s*(?:\\right\s*\.)?\s*\\begin\{(?:matrix|array)\}(?:\{[^{}]*\})?(?P<a>.*?)"
    r"\\end\{(?:matrix|array)\}(?:\s*\\right\s*\.?)?"
    r"|\\begin\{cases\}(?P<b>.*?)\\end\{cases\}"
    # the conditions set as a block of their own beside the values
    r"(?:\s*\\begin\{matrix\}(?P<c>(?:(?!\\begin\{).)*?)\\end\{matrix\})?)",
    re.DOTALL,
)
_CASE_SPLIT_RE = re.compile(
    r"\s*,?\s*&+\s*|\s*,\s*(?=\\text\{\s*(?:if|for|otherwise|else)|(?:if|for|otherwise)\b|\\forall)"
    r"|\s+(?=\\text\{\s*(?:if|otherwise|else)\b|(?:if|i\s+f|otherwise|o\s+t\s+h\s+e\s+r\s+w\s+i\s+s\s+e)\b)"
)


_CASE_RELATION_RE = re.compile(r"[=<>]|\\(?:in|notin|neq?|leq?|geq?|leqslant|geqslant)(?![A-Za-z])")
#: The left side of the relation a case condition starts with: ``i``, ``t^{'}``.
_CASE_SUBJECT_RE = re.compile(
    r"(?:^|(?<=[\s,}]))(?:\\mathit\{[^{}]*\}|[A-Za-z]\w*)(?:\s*[_^]\s*\{[^{}]*\})*\s*$"
)


def _split_case(branch: str) -> tuple[str, str] | None:
    """``(value, condition)`` of one line of a case distinction. A value holds
    no relation, so without a separator the condition starts at the left side
    of the first relation (``x_{i} - x_{i - 1} i \\geq 2``)."""
    parts = _CASE_SPLIT_RE.split(branch, maxsplit=1)
    if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
        depth = 0
        relation = None
        for tok in re.finditer(r"[{}]|" + _CASE_RELATION_RE.pattern, branch):
            if tok.group() in "{}":
                depth += 1 if tok.group() == "{" else -1
            elif depth == 0:
                relation = tok
                break
        subject = _CASE_SUBJECT_RE.search(branch, 0, relation.start()) if relation else None
        if subject is None:
            return None
        parts = [branch[: subject.start()], branch[subject.start() :]]
    value = parts[0].strip().rstrip(",").strip()
    cond = parts[1].replace("&", " ").strip()
    if not value or value.count("{") != value.count("}") or cond.count("{") != cond.count("}"):
        return None
    return value, cond


def _cases_repl(m: re.Match[str]) -> str:
    body = m.group("a") if m.group("a") is not None else m.group("b")
    after = m.string[m.end() :]
    if m.group("a") is not None and not re.match(r"\s*(?:,|\.|;|\\forall|\\tag|\\qquad|$)", after):
        return m.group(0)  # an opening brace that is not a case distinction
    branches = [b.strip() for b in re.split(r"\\\\", body) if b.strip()]
    if len(branches) < 2:
        return m.group(0)
    conditions = [c.strip() for c in re.split(r"\\\\", m.group("c") or "") if c.strip()]
    if conditions and len(conditions) != len(branches):
        return m.group(0)
    out: list[str] = []
    for k, branch in enumerate(branches):
        branch = re.sub(r"^&+\s*", "", branch)
        parts = (branch, conditions[k]) if conditions else _split_case(branch)
        if parts is None or any(p.count("{") != p.count("}") for p in parts):
            return m.group(0)
        out.append("{" + parts[0] + "}{" + parts[1] + "}")
    return "\\casesof" + "".join(out)


_INNER_BREAK_RE = re.compile(r"\\\\(?=[^\n]*\\tag\{)")
_CALL_ARGS_RE = re.compile(
    r"(?<![\\A-Za-z0-9_])(\\mathit\{[^{}]*\}|[A-Za-z][A-Za-z0-9]*(?:_(?!\{)[A-Za-z0-9]+)*)"
    r"(_\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})?(\^\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})?"
    r"\s*\\left\(\s*([^()]*?)\s*\\right\)"
)


#: ``m \left(d + 1\right)``: an index letter and a bracketed neighbour of another one
_LETTER_OFFSET_RE = re.compile(
    r"(?<![A-Za-z0-9_\\])([a-z]p{0,2})\s*\\left\(\s*([a-z]p{0,2})\s*([+-])\s*(\d+)\s*\\right\)"
)


def _bracketed_offset_repl(m: re.Match[str], ctx: DocContext) -> str:
    """Inside a script an index letter in front of a bracketed offset is an
    index of its own: ``y_{j m (d + 1)}`` is ``y_{j, m, d + 1}``. A letter the
    header declares as a function of an index (``k(s + 1)``) stays a call."""
    if not ctx.has_header or not _in_script(m):
        return m.group(0)
    letter, other, sign, step = m.groups()
    row = _row_of(m)
    if letter in ctx.params | ctx.variables or not all(
        x in ctx.bound or x in row.lone for x in (letter, other)
    ):
        return m.group(0)
    if re.search(rf"(?<![A-Za-z0-9_\\]){letter}\s*\\left\(\s*[a-z]p{{0,2}}\s*\\right\)", m.string):
        return m.group(0)  # k(s) is written as well: a function of the index
    before = m.string[m.string.rfind("{", 0, m.start()) + 1 : m.start()]
    lead = ", " if re.search(r"[A-Za-z0-9]\s+$", before) else ""
    return f"{lead}{letter}, {other} {sign} {step}"


_MEMBER_BEFORE_RE = re.compile(r"\\in\s*$")
_MEMBER_AFTER_RE = re.compile(r"\s*\\in(?![A-Za-z])")
_TUPLES_IN_AFTER_RE = re.compile(r"(?:\s*,\s*\\left\([^()]*\\right\))+\s*\\in(?![A-Za-z])")


def _call_args_repl(m: re.Match[str], ctx: DocContext) -> str:
    """``x_{f} \\left(i , j\\right)`` with x declared and i, j bound letters is
    the indexed symbol ``x_{f, i, j}`` written in function notation."""
    if not ctx.has_header:
        return m.group(0)
    name = _plain_name(m.group(1))
    if name not in ctx.params and name not in ctx.variables:
        return m.group(0)
    before = m.string[max(0, m.start() - 16) : m.start()]
    if _MEMBER_BEFORE_RE.search(before) and _MEMBER_AFTER_RE.match(m.string, m.end()):
        return m.group(0)  # r \in R (i, j) \in A: two memberships, R is no call
    if _TUPLES_IN_AFTER_RE.match(m.string, m.end()):
        return m.group(0)  # c_{i} (i, j) , (k, l) \in A: the row is stated for the tuples
    args = [a.strip() for a in _split_top_commas(m.group(4))]
    if not args:
        return m.group(0)
    for a in args:
        om = _OFFSET_RE.fullmatch(a)
        letter = _plain_name(om.group(1) if om else a)
        if not re.fullmatch(r"[A-Za-z]\w*", letter):
            return m.group(0)
        if letter not in ctx.bound or letter in ctx.params or letter in ctx.variables:
            return m.group(0)
    sub = m.group(2)[2:-1].strip() if m.group(2) else ""
    pieces = ([sub] if sub else []) + args
    return m.group(1) + "_{" + ", ".join(pieces) + "}" + (m.group(3) or "")


_RESTRICTED_SET_RE = re.compile(
    # P_tilde and K_bar are names, S_i is the set S of i
    r"(\\in\s*)((?:\\mathcal\{[^{}]*\}|\\mathit\{[^{}]*\}"
    r"|[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]{2,}(?![A-Za-z0-9]))*))"
    r"("
    r"(?:\s*[_^](?:\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}|[A-Za-z0-9](?![A-Za-z0-9])))+"  # S_{i}, S^{+}
    # H \left(e\right): the set H of e; not "r \in R (i, j) \in A", two memberships
    r"|\s*\\left\((?:(?!\\right\)).)*\\right\)(?!\s*\\in(?![A-Za-z]))"
    r"|\s*(?:\\backslash|\\setminus|\\cap)\s*(?:\{(?:[^{}]|\{[^{}]*\})*\}|[^,;:\n&{}])*?"
    r"(?=\s*(?:,|;|:|\}|\\tag|\\qquad|\\forall|$))"
    r")"
)


_SUMMAND_END_RE = re.compile(
    r"[+=<>-]|\\(?:leq?|geq?|neq?|forall|tag|qquad|quad|sum|underset)(?![A-Za-z])|,"
)


#: Marker of a widened sum binder that keeps the printed set (``W\\keptset{W_{p}}``).
KEPT_SET = "\\keptset"


def strip_kept_sets(text: str) -> str:
    """``text`` without the markers of :data:`KEPT_SET` (and their contents)."""
    out: list[str] = []
    i = 0
    while True:
        j = text.find(KEPT_SET + "{", i)
        if j < 0:
            out.append(text[i:])
            return "".join(out)
        out.append(text[i:j])
        k, depth = j + len(KEPT_SET), 0
        while k < len(text):
            if text[k] == "{":
                depth += 1
            elif text[k] == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        i = k + 1


def _names_variable(summand: str, ctx: DocContext) -> bool:
    """Whether a summand (as :func:`_summand_after` returns it, without
    whitespace) names a declared variable."""
    summand = re.sub(r"\\(?:cdot|times|left|right|frac|dfrac|tfrac|sum)", " ", summand)
    for m in re.finditer(
        r"\\mathit\{([^{}]*)\}|(?<![\\A-Za-z0-9_])([A-Za-z][A-Za-z0-9]*)", summand
    ):
        name = (m.group(1) or m.group(2) or "").replace("\\_", "_")
        if name in ctx.variables:
            return True
    return False


#: A sum that follows another one without anything in between.
_NEXT_SUM_RE = re.compile(
    r"\s*(?:\\sum\s*_\s*\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}"
    r"|\\underset\s*\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}\s*\{\s*\\sum\s*\})"
    r"(?:\s*\^\s*(?:\{(?:[^{}]|\{[^{}]*\})*\}|[A-Za-z0-9]))?"
)


def _summand_after(text: str, pos: int, lo: int, hi: int) -> tuple[str, str] | None:
    """``(binder, summand)`` of the ``\\sum_{...}`` whose subscript holds
    ``pos``, compared without whitespace; ``None`` when ``pos`` is not inside
    a sum's subscript (a quantifier, for instance)."""
    # the sum is written \sum_{binder} or \underset{binder}{\sum}
    spelled = max(
        ((text.rfind(head, lo, pos), head) for head in ("\\sum_{", "\\underset{")),
        key=lambda found: found[0],
    )
    start, head = spelled
    if start < 0:
        return None
    depth, i = 0, start + len(head) - 1
    while i < hi:
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                break
        i += 1
    if i >= hi or i < pos:
        return None  # the subscript closed before ``pos``: not this sum's binder
    binder = "".join(text[start + len(head) : pos].split())
    if head == "\\underset{":
        operator = re.compile(r"\s*\{\s*\\sum\s*\}").match(text, i + 1)
        if operator is None:
            return None
        i = operator.end() - 1
    # \sum_{p \in P_{l}} \sum_{r \in R} z_{p,r}: the summand of both is z
    while (inner := _NEXT_SUM_RE.match(text, i + 1, hi)) is not None:
        i = inner.end() - 1
    depth, j = 0, i + 1
    while j < hi:
        ch = text[j]
        if ch in "{([":
            depth += 1
        elif ch in "})]":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and _SUMMAND_END_RE.match(text, j):
            break
        j += 1
    summand = re.sub(r"\\(?:left|right)(?![A-Za-z])", "", text[i + 1 : j])
    return binder, "".join(summand.split())


#: Operators whose value, over data, becomes one derived parameter.
_VALUE_RE = re.compile(
    r"\\(?:lfloor|lceil)(?![A-Za-z])|[⌊⌈]|(?<![A-Za-z])(?:max|min)(?![A-Za-z]|\s*\\quad)"
)
_EXTREMUM_RE = re.compile(r"\}\s*\{\s*\\?(?:max|min)\s*\}")
_EXTREMUM_SUB_RE = re.compile(r"\\(?:max|min)_\{")


def _in_extremum_binder(text: str, lo: int, pos: int, hi: int) -> bool:
    """Whether ``pos`` stands in the binder of ``\\underset{..}{max}`` or
    ``\\max_{..}``."""
    depth, i = 0, pos
    while i > lo:  # the brace that opens the group pos stands in
        i -= 1
        if text[i] == "}":
            depth += 1
        elif text[i] == "{":
            if depth == 0:
                break
            depth -= 1
    else:
        return False
    if _EXTREMUM_SUB_RE.match(text, i - 5):
        return True
    if not text.endswith("\\underset", lo, i):
        return False
    depth, j = 0, i
    while j < hi:
        depth += {"{": 1, "}": -1}.get(text[j], 0)
        if depth == 0:
            break
        j += 1
    return _EXTREMUM_RE.match(text, j) is not None


def _in_case_condition(text: str, lo: int, pos: int) -> bool:
    """Whether ``pos`` stands in a condition group of the case distinction
    before it on its row (``\\casesof{value}{condition}{value}{condition}``)."""
    start = text.rfind("\\casesof", lo, pos)
    if start < 0:
        return False
    depth = 0
    group = 0
    for ch in text[start + len("\\casesof") : pos]:
        if ch == "{":
            depth += 1
            group += depth == 1
        elif ch == "}":
            depth -= 1
        elif depth == 0:
            return False  # behind the last group
    return depth > 0 and group % 2 == 0


_LETTER = r"(?:\\mathit\{[^{}]*\}|[A-Za-z]\w*)"
#: ``k' \in K \setminus \{k\}``: a membership without some elements.
_EXCLUDED_RE = re.compile(
    rf"(?<![\\\w])({_LETTER})(\s*\\in\s*)"
    r"((?:\\mathcal\{[^{}]*\}|\\mathit\{[^{}]*\}|[A-Za-z]\w*)"
    r"(?:\s*[_^]\s*(?:\{(?:[^{}]|\{[^{}]*\})*\}|[A-Za-z0-9](?!\w)))*)"
    r"\s*\\(?:backslash|setminus)(?![A-Za-z])\s*(?:\\left\s*)?\\\{"
    rf"(\s*{_LETTER}(?:\s*,\s*{_LETTER})*\s*)(?:\\right\s*)?\\\}}"
    r"(?=\s*(?:[,;:}&|.]|\\(?:tag|q?quad|forall|text|right|end)(?![A-Za-z])|$))"
)
#: a lone letter in front of a membership: ``i , j \in N``.
_LISTED_BEFORE_RE = re.compile(rf"(?:^|[{{,;:]|\\forall(?![A-Za-z]))\s*{_LETTER}\s*,\s*$")


def _excluded_element_repl(m: re.Match[str], ctx: DocContext) -> str:
    r"""``k' \in K \setminus \{k\}`` is ``k' \in K, k' \neq k`` where the row
    binds ``k``. An element the row does not bind (a depot ``o``, the first
    station) is no index: such a set stays a restriction."""
    if not ctx.has_header or _LISTED_BEFORE_RE.search(m.string, 0, m.start()):
        return m.group(0)
    row = _row_of(m).text
    letter = _plain_name(m.group(1))
    out = [_plain_name(x) for x in _split_top_commas(m.group(4))]
    known = binder_letters(row)
    symbols = ctx.params | ctx.variables
    if letter in out or any(x not in known or x in symbols for x in out):
        return m.group(0)
    apart = "".join(rf", {m.group(1)} \neq {x.strip()}" for x in _split_top_commas(m.group(4)))
    return m.group(1) + m.group(2) + m.group(3) + apart


_LEADING_LETTER_RE = re.compile(r"(\\mathit\{[^{}]*\}|[A-Za-z]\w*)\s*$")
_LEADING_NAME_RE = re.compile(r"\s*(\\mathit\{[^{}]*\}|[A-Za-z]\w*)")
_WRAPPED_SET_RE = re.compile(r"\\(?:mathcal|mathit)\{([^{}]*)\}")


def _set_name(printed: str) -> str:
    return _WRAPPED_SET_RE.sub(r"\1", printed).replace("\\_", "_").strip()


def _home_set(m: re.Match[str], ctx: DocContext, lo: int, hi: int) -> str:
    r"""The set a restricted set is widened to: its base name, or, where the
    set depends on an index, the family the header states for the letter in
    front of it if the letter takes only slots of that family in the row
    (``a' \in \Phi_{a}``: neighbours of ``a``, a part of ``A``). The set of
    the letter's own name (``s \in S_{a}``) is a family by itself, and two sets
    over which one summand is summed (arcs into a node, arcs out of it) stay
    apart."""
    lead = _LEADING_LETTER_RE.search(m.string, lo, m.start())
    if lead is None or not m.group(3).lstrip().startswith(("_", "^", r"\left(")):
        return m.group(2)
    letter = _plain_name(lead.group(1))
    home = ctx.stated_family.get(letter)
    base = _set_name(m.group(2))
    if home is None or base in (home, letter.rstrip("p").upper()):
        return m.group(2)
    mine = _summand_after(m.string, m.start(), lo, hi)
    for o in _RESTRICTED_SET_RE.finditer(m.string, lo, hi) if mine is not None else ():
        if _set_name(o.group(2)) != base and _summand_after(m.string, o.start(), lo, hi) == mine:
            return m.group(2)
    slots: set[str] = set()
    for sm in _SYMBOL_SUB_RE.finditer(m.string, lo, hi):
        shape = ctx.shapes.get(_plain_name(sm.group(1)), ())
        for piece, family in zip(_split_top_commas(sm.group(2)), shape, strict=False):
            first = _LEADING_NAME_RE.match(piece)
            if first and _plain_name(first.group(1)) == letter:
                slots.add(family)
    return rf"\mathcal{{{home}}}" if slots == {home} else m.group(2)


def _restricted_set_widen_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    # A balance row sums the same summand over two restrictions of one base
    # set (in-arcs \delta^{-}(v) minus out-arcs \delta^{+}(v)). Widened here,
    # both sums would name the same terms and cancel to nothing: such a pair
    # is left to the structural reader, which tracks where each sum came from.
    lo = m.string.rfind("\n", 0, m.start()) + 1
    hi = m.string.find("\n", m.end())
    hi = hi if hi >= 0 else len(m.string)
    if _in_case_condition(m.string, lo, m.start()):
        return m.group(0)  # which case holds depends on the set as it is printed
    mine = _summand_after(m.string, m.start(), lo, hi)
    if mine is not None:
        for o in _RESTRICTED_SET_RE.finditer(m.string, lo, hi):
            if o.start() == m.start() or o.group(2) != m.group(2):
                continue
            if "".join(o.group(3).split()) == "".join(m.group(3).split()):
                continue
            if _summand_after(m.string, o.start(), lo, hi) == mine:
                return m.group(0)
    in_binder = mine is not None or _in_extremum_binder(m.string, lo, m.start(), hi)
    if in_binder and (
        (mine is not None and _names_variable(mine[1], ctx)) or _VALUE_RE.search(m.string, lo, hi)
    ):
        # A sum over variables: widened, it would sum over variables the
        # paper's sum leaves out; a rounded sum of data would forget what it
        # depends on. The printed set rides along in a marker; the
        # structural reader keeps it as a 0/1 factor where it can (ADR-0018
        # point 22), and the marker is dropped after the last rule, so a row
        # the reader cannot narrow reads exactly as before.
        base = _home_set(m, ctx, lo, hi)
        return m.group(1) + base + KEPT_SET + "{" + m.group(2) + m.group(3) + "}"
    return m.group(1) + _home_set(m, ctx, lo, hi)


def _text_ident_script_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)

    def unwrap(mm: re.Match[str]) -> str:
        word = mm.group(1)
        if len(word) > 2 and word not in ctx.bound and all(ch in ctx.bound for ch in word):
            return mm.group(0)  # \text{pri}: a word, although p, r and i are indices
        return word

    return m.group(1) + "{" + _TEXT_IDENT_RE.sub(unwrap, m.group(2)) + "}"


def _declared_product_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    prefix = m.string[: m.start()]
    if prefix.count("{") != prefix.count("}"):
        return m.group(0)  # inside a script or set: never a product
    start, tail = _row_algebra_span(m.string, m.start())
    if not (start <= m.start() < tail):
        return m.group(0)  # a quantifier tail lists sets, never products
    left, right = m.group(1), m.group(3)
    lname = _plain_name(re.split(r"_\{", left, maxsplit=1)[0])
    rname = _plain_name(re.split(r"_\{", right, maxsplit=1)[0])
    if lname in ctx.params and (rname in ctx.params or rname in ctx.variables):
        return f"{left} \\cdot {right}"
    if lname in ctx.variables and rname in ctx.params:
        return f"{right} \\cdot {left}"  # commutative: the coefficient goes first
    return m.group(0)


#: A run of two or more letters, bare or in ``\\mathit``: one name, or two
#: names set without a space (publisher markup puts ``M y`` into one ``<mi>``;
#: a corrected row may write ``Mx_{t, r}``).
_GLUED_PRODUCT_RE = re.compile(
    r"\\mathit\s*\{([A-Za-z]{2,})\}|(?<![\\A-Za-z0-9_{])([A-Za-z]{2,})(?![A-Za-z0-9])"
)


def _spell(name: str) -> str:
    return name if len(name) == 1 else "\\mathit{" + name + "}"


def _glued_product_repl(m: re.Match[str], ctx: DocContext) -> str:
    """``\\mathit{My}_{p}`` (or a bare ``My_{p}``) with ``My`` undeclared, ``M`` a
    declared scalar parameter and ``y`` a declared variable is the product
    ``M \\cdot y_{p}``.

    The reading needs all of: the run itself names nothing the document
    declares or binds and is the base of no declared label variant
    (``MY_max``); it is no Greek letter; exactly one split gives a scalar
    parameter followed by a variable that is not called ``p`` (the spelling of
    a prime); the run stands in the algebra of a row, outside scripts, sets
    and quantifier tails. Anything else is left for the parser to refuse by
    name.
    """
    if not ctx.has_header:
        return m.group(0)
    name = m.group(1) or m.group(2)
    if name in ctx.declared or name in ctx.bound or name in ctx.runs:
        return m.group(0)
    if any(d.startswith(name + "_") for d in ctx.declared):
        return m.group(0)  # the base of a declared plain name such as MY_max
    prefix = m.string[: m.start()]
    if prefix.count("{") != prefix.count("}"):
        return m.group(0)  # inside a script or set: never a product
    start, tail = _row_algebra_span(m.string, m.start())
    if not (start <= m.start() < tail):
        return m.group(0)  # a quantifier tail lists sets, never products
    if name.lower() in GREEK_NAMES:
        return m.group(0)
    splits = [
        (name[:k], name[k:])
        for k in range(1, len(name))
        if name[:k] in ctx.params
        and name[:k] not in ctx.shaped
        and name[k:] in ctx.variables
        # a trailing p is the spelling of a prime (W' is Wp), here and in callers
        # that fold primes before they normalize
        and name[k:] not in ("p", "pp")
    ]
    if len(splits) != 1:
        return m.group(0)
    left, right = splits[0]
    return _pad(m, f"{_spell(left)} \\cdot {_spell(right)}")


_RUN_PIECE = r"(?:\\mathit\{[A-Za-z]+\}|[A-Za-z]+)"
#: Letters (or words) printed side by side with nothing but spaces between.
_SPACED_RUN_RE = re.compile(
    rf"(?<![\\A-Za-z0-9_]){_RUN_PIECE}(?:[ \t]+{_RUN_PIECE})+(?![A-Za-z0-9])"
)


def _recorded_run_repl(m: re.Match[str], ctx: DocContext) -> str:
    """A run of letters the header records as one name (``%@ run td``) is that
    name wherever it is printed letter by letter, in scripts too: ``t d_{i}``
    is ``\\mathit{td}_{i}``. The longest run wins, the leftmost of equally long
    ones."""
    if not ctx.runs:
        return m.group(0)
    pieces = m.group(0).split()
    plain = [re.sub(r"\\mathit\{([A-Za-z]+)\}", r"\1", q) for q in pieces]
    for size in range(len(pieces), 1, -1):
        k = 0
        while k + size <= len(pieces):
            name = "".join(plain[k : k + size])
            if name in ctx.runs:
                pieces[k : k + size] = [_spell(name)]
                plain[k : k + size] = [name]
            k += 1
    return " ".join(pieces)


#: A symbol with at least one script, in any order of the two kinds.
_LABELLED_RE = re.compile(
    r"(?<![\\A-Za-z0-9_])(\\mathit\{[^{}]*\}|[A-Za-z][A-Za-z0-9]*(?:_(?!\{)[A-Za-z0-9]+)*)"
    r"(?=\s*[_^]\{)"
    r"(?:\s*_" + _SCRIPT_GRP + r")?(?:\s*\^" + _SCRIPT_GRP + r")?(?:\s*_" + _SCRIPT_GRP + r")?"
)


def _recorded_label_repl(m: re.Match[str], ctx: DocContext) -> str:
    """A script letter the header records as part of a symbol's name
    (``%@ label t_a``, ``%@ label t^a``) joins the name: ``t_{v}^{a}`` is
    ``t_a_{v}``, also where ``a`` is an index letter of the paper."""
    if not ctx.labels:
        return m.group(0)

    def inner(script: str) -> str:
        return _LABELLED_RE.sub(lambda mm: _recorded_label_repl(mm, ctx), script)

    name = _plain_name(m.group(1))
    base = m.group(1)
    scripts: list[tuple[str, str]] = []
    for mark, group in (("_", 2), ("^", 3), ("_", 4)):
        printed = m.group(group)
        if printed is None:
            continue
        kept: list[str] = []
        for q in _split_top_commas(printed):
            w = _piece_word(q)
            recorded = {f"{name}_{w}", f"{name}{mark}{w}"} & ctx.labels
            if w is not None and recorded:
                name = base = f"{name}_{w}"
            else:
                kept.append(inner(q))
        if kept:
            scripts.append((mark, ",".join(kept)))
    text = base + "".join(f"{mark}{{{body.strip()}}}" for mark, body in scripts)
    return text if scripts or base == m.group(1) else _pad(m, text)


def _bare_sub_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    base, suffix = m.group(1), m.group(2)
    name = _plain_name(base)
    if f"{name}_{suffix}" in ctx.declared:
        return m.group(0)  # a declared plain name such as Z_1 or tc_hat
    if f"{name}_{suffix}" in ctx.bound:
        return m.group(0)  # an index letter that carries a number or letter: r_1
    if name in ctx.shaped or suffix in ctx.bound:
        return base + "_{" + suffix + "}"
    return m.group(0)


def _bare_sup_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    return m.group(1) + "^{" + m.group(2) + "}"


_WHOLE_SCRIPT_RE = re.compile(r"[_^]\s*\{(?:[^{}]|\{[^{}]*\})*\}")


def _word_stands(letter: str, base: str, labels: list[str], ctx: DocContext, row: _Row) -> bool:
    r"""Whether the document prints a word behind these labels of the symbol
    (``L^{max, lo}``): the letter in ``L^{max, m}`` is then a label as well,
    although the document has an index ``m``. Not so where the row says
    something about the letter (``m = lo``): the words are its values."""
    if not labels or re.search(
        rf"(?<![A-Za-z0-9_\\]){re.escape(letter)}(?![A-Za-z0-9_])",
        _WHOLE_SCRIPT_RE.sub(" ", row.text),
    ):
        return False
    head = "_".join([_plain_name(base), *labels]) + "_"
    return any(
        name.startswith(head)
        and re.fullmatch(r"[A-Za-z]{2,}", name[len(head) :])
        and not spells_greek(name[len(head) :])  # u_max_gamma: a letter as well
        for name in ctx.declared
    )


def _superscript_repl(
    m: re.Match[str], ctx: DocContext, *, want: str, row: _Row | None = None
) -> str:
    if not ctx.has_header:
        return m.group(0)
    row = _row_of(m) if row is None else row

    def inner(script: str | None) -> str | None:
        """A script that holds a scripted symbol of its own: that one first."""
        if script is None or "^" not in script:
            return script
        return _SUP_RULE_RE.sub(lambda mm: _superscript_repl(mm, ctx, want=want, row=row), script)

    base = m.group(1)
    sub_a, sup, sub_b = inner(m.group(2)), inner(m.group(3)) or "", inner(m.group(4))
    unchanged = (
        base
        + ("" if sub_a is None else "_{" + sub_a + "}")
        + "^{"
        + sup
        + "}"
        + ("" if sub_b is None else "_{" + sub_b + "}")
    )
    if sub_a is not None and sub_b is not None:
        return unchanged  # two subscripts: not a plain scripted symbol
    sub = sub_a if sub_a is not None else sub_b
    pieces = _split_top_commas(sup)
    labels = [_piece_word(q) for q in pieces]
    # G_{i, k}^{in} is what goes in, not i and n
    below, doubled = _slot_letters(sub), _doubled_runs(row.text)
    idx = [
        None if lb in doubled else _index_pieces(q, ctx, row)
        for q, lb in zip(pieces, labels, strict=True)
    ]
    if all(ip is not None for ip in idx):
        if want != "index":
            return unchanged
        new_sub = [q.strip() for q in _split_top_commas(sub)] if sub and sub.strip() else []
        for ip in idx:
            new_sub.extend(ip or [])
        return _pad(m, base + "_{" + ", ".join(new_sub) + "}")
    if want != "label" or any(lb is None for lb in labels):
        return unchanged
    # ``u_{i}^{m, z}`` with an index m next to a label z: the index joins the
    # subscript and the label the name. A run counts as indices only where the
    # row binds its letters: m o x is a word next to a number.
    in_row = binder_letters(row.text)
    words: list[str] = []
    slots = [sub.strip()] if sub and sub.strip() else []
    for q, lb, ip in zip(pieces, labels, idx, strict=True):
        if ip and (
            set(ip) <= in_row or (len(ip) == 1 and not _word_stands(ip[0], base, words, ctx, row))
        ):
            slots.extend(ip)
            continue
        apart = None
        if lb and lb == "".join(re.findall(r"[A-Za-z]+", _WRAP_RE.sub(r"\1", q))):
            apart = _hidden_indices(lb, base, ctx, row)
        if apart is not None and not below & set(apart[1]):
            slots.extend(apart[1])
            words.extend([apart[0]] if apart[0] else [])
        else:
            words.append(lb or "")
    name = "_".join([_plain_name(base), *words]) if words else base
    return _pad(m, name + ("_{" + ", ".join(slots) + "}" if slots else ""))


def _superscript_index_repl(m: re.Match[str], ctx: DocContext) -> str:
    return _superscript_repl(m, ctx, want="index")


def _superscript_label_repl(m: re.Match[str], ctx: DocContext) -> str:
    return _superscript_repl(m, ctx, want="label")


#: ``j 1``: an index letter and a number printed side by side.
_LETTER_DIGIT_RE = re.compile(r"([A-Za-z])\s+(\d+)")
#: ``\forall m , n``: the letters behind a quantifier, up to its first set.
_QUANTIFIED_RE = re.compile(r"\\forall(?![A-Za-z])\s*([A-Za-z]\w*(?:\s*,\s*[A-Za-z]\w*)*)")


def numbered_index(piece: str, row: str) -> bool:
    r"""Whether a run of letters and numbers (``q 2``, ``r 1 f``) holds the index
    letters of its row. As a label (``b_m2``) it would hide the index."""
    parts = piece.split()
    letters = [x for x in parts if not x.isdigit()]
    if len(parts) < 2 or len(letters) == len(parts) or not letters:
        return False
    quantified = {
        x for m in _QUANTIFIED_RE.finditer(row) for x in re.findall(r"[A-Za-z]\w*", m.group(1))
    }
    known = quantified | _lone_indices(row)
    return all(re.fullmatch(r"[a-z]", x) and x in known for x in letters)


def _label_subscript_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    base, sub = m.group(1), m.group(2)
    bname = _plain_name(base)
    row = _row_of(m)
    keep: list[str] = []
    labels: list[str] = []
    expanded = False
    for q in _split_top_commas(sub):
        qs = q.strip()
        if not qs:
            return m.group(0)
        idx = _index_pieces(qs, ctx, row, by_name=True)
        if idx is not None:
            # Spaced or glued bound letters (i j, ij) become one index each.
            expanded = expanded or len(idx) > 1
            keep.extend(idx if len(idx) > 1 else [qs])
            continue
        numbered = _LETTER_DIGIT_RE.fullmatch(qs)
        if (
            numbered is not None
            and (numbered.group(1) in ctx.bound or numbered.group(1) in row.lone)
            and len(_split_top_commas(sub)) + 1 == len(ctx.shapes.get(bname, ()))
        ):
            keep.extend(numbered.groups())  # a_{j 1} of a declared a_{i, k}: train j, station 1
            expanded = True
            continue
        w = _piece_word(qs)
        if w is not None and numbered_index(qs, row.text):
            number = "".join(re.findall(r"\d+", qs))
            if f"{bname}_{number}" in ctx.params | ctx.variables:
                keep.extend(x for x in qs.split() if not x.isdigit())
                labels.append(number)  # b_{m 2} next to a declared b_2: the second cost of m
                continue
            w = None
        if w is None:
            return m.group(0)  # unresolvable piece: the parser refuses it by name
        if w.isdigit():
            # a digit is a fixed element only where the declared shape has a
            # place for it: w_{1} next to a declared w_{f,i} is another symbol
            arity = len(_split_top_commas(sub))
            if bname in ctx.shaped and arity == len(ctx.shapes.get(bname, ())):
                keep.append(qs)  # fixed-element reference against a declared shape
            else:
                labels.append(w)
            continue
        if len(w) == 1:
            keep.append(qs)  # a lone letter is an index by convention
            continue
        apart = None if qs in ("+", "-") else _hidden_indices(w, base, ctx, row)
        if apart is not None and not _slot_letters(sub) & set(apart[1]):
            keep.extend(apart[1])
            labels.extend([apart[0]] if apart[0] else [])
            expanded = True
            continue
        labels.append(w)
    if not labels:
        if not expanded:
            return m.group(0)
        return base + "_{" + ", ".join(keep) + "}"
    name = bname + "_" + "_".join(labels)
    return _pad(m, name + ("_{" + ", ".join(keep) + "}" if keep else ""))


def _indexed_letter_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    symbols = ctx.params | ctx.variables
    return m.group(1) + binder_print.with_indexed_letters(m.group(2), symbols) + m.group(3)


def _listed_letters_repl(m: re.Match[str], ctx: DocContext) -> str:
    return m.group(1) + binder_print.with_listed_letters(m.group(2)) + m.group(3)


def _tail_group_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    return m.group(1) + binder_print.tail_group_repl(m.group(2)) + m.group(3)


def _power_tuple_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header:
        return m.group(0)
    return binder_print.power_tuple_repl(m, ctx.families & set(ctx.letter_family.values()))


def _in_script(m: re.Match[str]) -> bool:
    """Whether a match stands inside a TeX group of its row (a binder)."""
    row = m.string[m.string.rfind("\n", 0, m.start()) + 1 : m.start()]
    row = re.sub(r"\\[{}]", "", row)
    return row.count("{") > row.count("}")


def _chain_membership_repl(m: re.Match[str], ctx: DocContext) -> str:
    symbols = ctx.params | ctx.variables
    if not ctx.has_header or {_plain_name(m.group(1)), _plain_name(m.group(3))} & symbols:
        return m.group(0)
    return binder_print.chain_repl(m)


def _interval_membership_repl(m: re.Match[str], ctx: DocContext) -> str:
    if not ctx.has_header or _plain_name(m.group(1)) in ctx.params | ctx.variables:
        return m.group(0)  # a statement about a quantity, not about an index
    return binder_print.interval_repl(m, _in_script(m))


#: The ordered rule table. Order matters: unicode/ascii operators are mapped
#: to macros first, then ``*`` multiplication, then structural wrappers, then
#: whitespace is collapsed last so spans of earlier rules stay meaningful.
REWRITE_RULES: tuple[RewriteRule, ...] = (
    # --- unicode comparison / membership / quantifier operators -----------
    _rule("u2264_le", "≤", r"\le", "U+2264 <= to \\le"),
    _rule("u2265_ge", "≥", r"\ge", "U+2265 >= to \\ge"),
    _rule("u2260_neq", "≠", r"\neq", "U+2260 != to \\neq"),
    _rule("u2200_forall", "∀", r"\forall", "U+2200 for-all to \\forall"),
    _rule("u2208_in", "∈", r"\in", "U+2208 element-of to \\in"),
    _rule("u00d7_cdot", "×", r"\cdot", "U+00D7 times to \\cdot"),
    _rule("u22c5_cdot", "⋅", r"\cdot", "U+22C5 dot operator to \\cdot"),
    _rule("u2212_minus", "−", "-", "U+2212 minus sign to '-'"),
    _rule("u2211_sum", "∑", r"\sum", "U+2211 n-ary sum to \\sum"),
    # --- ascii comparison shorthands (before bare '<'/'>') ----------------
    _rule("ascii_le", r"<=", r"\le", "ascii <= to \\le"),
    _rule("ascii_ge", r">=", r"\ge", "ascii >= to \\ge"),
    _rule("ascii_ne", r"!=", r"\neq", "ascii != to \\neq"),
    _rule("ascii_eqeq", r"==", "=", "ascii == to ="),
    # --- how papers print binders and tails (binder_print, ADR-0018 point 27):
    # the same clauses in the spelling the reader knows. These run on the
    # print itself, before any rule looks at a binder -----------------------
    _rule(
        "spaced_dots",
        binder_print.SPACED_DOTS_RE.pattern,
        r"\ldots ",
        "three dots typed one by one to \\ldots",
    ),
    _rule(
        "bare_range",
        binder_print.BARE_RANGE_RE.pattern,
        lambda m: f"{m.group(1)} , {m.group(2)} , ",
        "range without commas (i = 1 \\ldots n) to i = 1, \\ldots, n",
    ),
    _rule(
        "letter_set",
        binder_print.LETTER_SET_RE.pattern,
        binder_print.letter_set_repl,
        "letters written as a set ({m, n} \\subseteq B) to a membership of each",
    ),
    _rule(
        "forall_words",
        binder_print.FORALL_WORDS_RE.pattern,
        r"\forall ",
        '"for all", "for each" in words to \\forall',
    ),
    _rule(
        "and_word",
        binder_print.AND_RE.pattern,
        r"\text{and}",
        '"a n d" between two memberships to the word',
    ),
    _rule(
        "script_gap",
        binder_print.SCRIPT_GAP_RE.pattern,
        "",
        "blank between a symbol and its script dropped (x _{i} -> x_{i})",
    ),
    _rule(
        "prime_gap",
        binder_print.PRIME_GAP_RE.pattern,
        binder_print.prime_gap_repl,
        "prime set apart from its letter joined (i ' and i^{^{'}} -> i^{'})",
    ),
    _rule(
        "stacked_binder",
        binder_print.STACKED_RE.pattern,
        binder_print.stacked_repl,
        "two lines stacked without a bar to one line of clauses",
    ),
    _rule(
        "stacked_binder_lines",
        binder_print.STACKED_LINES_RE.pattern,
        binder_print.stacked_lines_repl,
        "matrix or \\substack as a binder to one line of clauses",
    ),
    # --- multiplication: '*' between operands becomes \cdot ---------------
    # A '*' that is itself a script (x^*, q^{*}) is a label, not a product;
    # the script rules below fold it into the name (q_star).
    _rule(
        "star_cdot",
        r"\s*(?<![\^_]\{)(?<!\^)\*(?!\})\s*",
        r" \cdot ",
        "'*' multiplication to \\cdot",
    ),
    # \times the COMMAND (the unicode char is mapped above); corpus evidence:
    # weighted objectives write w_1 \times f_1.
    _rule("times_cdot", r"\\times(?![a-zA-Z])", r"\cdot", "\\times to \\cdot"),
    # --- index-set wrapper macros to \mathcal -----------------------------
    _rule(
        "mathbb_mathcal",
        r"\\mathbb\s*\{([A-Za-z][\w\\]*)\}",
        _to_mathcal,
        "\\mathbb index set to \\mathcal",
    ),
    _rule(
        "mathrm_set_mathcal",
        r"\\mathrm\s*\{([A-Z][A-Za-z]*)\}",
        _to_mathcal,
        "\\mathrm upper-case set to \\mathcal",
    ),
    # --- big-operator wrapper forms (corpus evidence: 3,668/8,957 Tier-2
    # MathML-derived formulas write aggregations via \underset/\mathop/
    # \overset instead of the canonical \sum_{...} spelling) ----------------
    _rule(
        "underset_bigop",
        # three levels of braces: pp \in P_{f_{p}}^{seg}
        r"\\underset\s*\{([^{}]*(?:\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}[^{}]*)*)\}\s*"
        r"\{\s*(\\sum|\\prod|\\min|\\max|\\int|\\bigcup|\\bigcap)\s*\}",
        lambda m: m.group(2) + "_{" + m.group(1) + "}",
        "\\underset{X}{\\sum} to \\sum_{X} (canonical aggregation spelling)",
    ),
    _rule(
        "braced_binder",
        binder_print.BRACED_BINDER_RE.pattern,
        lambda m: m.group(1) + m.group(2).strip() + m.group(3),
        "set braces around a whole binder dropped (\\sum_{\\{i \\in I : ..\\}})",
    ),
    # An \underset whose SECOND argument is an accented base (the first is
    # the accent) is a decoration, not a big operator; collapse it to the
    # standard accent command so accent_ident (below) can rename it.
    _rule(
        "underset_accent",
        r"\\underset\s*\{\s*(" + _accent_alts(_UNDERSET_ACCENTS) + r")\s*\}\s*"
        r"\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}",
        _underset_accent_repl,
        "\\underset{\\underline}{X} to \\underline{X}",
    ),
    _rule(
        "mathop_unwrap",
        r"\\mathop\s*\{\s*(\\[a-zA-Z]+|[a-zA-Z]+)\s*\}",
        lambda m: m.group(1),
        "\\mathop{\\sum} to \\sum",
    ),
    _rule(
        "underbrace_unwrap",
        r"\\underbrace\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}",
        lambda m: "{" + m.group(1) + "}",
        "\\underbrace{X} to {X} (drop annotation brace)",
    ),
    # An \overset carrying an ACCENT (tilde/hat/bar/vec spellings incl.
    # combining characters) is a decorated identifier: collapse to the
    # standard accent command BEFORE overset_base can drop the accent and
    # silently merge \overset{~}{\beta} with a plain \beta.
    _rule(
        "overset_accent",
        r"\\overset\s*\{\s*(" + _accent_alts(_OVERSET_ACCENTS) + r")\s*\}\s*"
        r"\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}",
        _overset_accent_repl,
        "\\overset{~}{X} to \\tilde{X} (accent argument)",
    ),
    _rule(
        "overset_base",
        r"\\overset\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}",
        _overset_base_repl,
        "\\overset{note}{b} to {b} (an annotation in words, or one on a relation, is dropped)",
    ),
    # Consecutive big operators do not parse; the canonical spelling is ONE
    # \sum with a comma-joined multi-binder (order preserved: the second
    # binder set may reference the first index, \sum_{j \in T, a \in A^{j}}).
    # Corpus evidence: 60 of 168 grammar-failing papers (2026-08 sprint).
    _rule(
        "sum_merge",
        r"(?:\\sum_\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}\s*){2,}",
        _sum_merge_repl,
        "consecutive \\sum operators merge into one multi-binder \\sum",
    ),
    # --- Greek identifiers (corpus evidence: Tier-2 formulas name symbols
    # \lambda, \pi, \tau, ...; the canonical identifier grammar is
    # [A-Za-z_]\w*, so a Greek command can never be a ref or binder index.
    # The canonical spelling of a multi-character name is \mathit{name}, so
    # the bijective rewrite \lambda -> \mathit{lambda} makes Greek-named
    # models expressible without touching their meaning) -------------------
    # Two declared names set as ONE run are a product, when the run itself
    # names nothing: a scalar parameter followed by a variable
    # (\\mathit{My}_{p} -> M \\cdot y_{p}; the big-M idiom printed without a
    # sign). Found by solving a translated model against the worked example of
    # its paper (lab ADR-0029): with the run read as one parameter the variable
    # was gone from the row, and the parser accepted it. Runs BEFORE the rules
    # that make names (Greek commands, primes, accents): only a run the source
    # writes is a candidate, never a spelling of this normalizer (W' is Wp).
    _ctx_rule(
        "glued_product",
        _GLUED_PRODUCT_RE,
        _glued_product_repl,
        "a scalar parameter and a variable set as one name are their product "
        "(\\mathit{My}_{p} -> M \\cdot y_{p})",
    ),
    _rule(
        "greek_ident",
        r"\\(alpha|beta|gamma|delta|epsilon|zeta|eta|theta|iota|kappa|lambda"
        r"|mu|nu|xi|omicron|pi|rho|sigma|tau|upsilon|phi|chi|psi|omega"
        r"|Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega"
        r"|varepsilon|vartheta|varpi|varrho|varsigma|varphi|ell|wp|hbar|imath|jmath|aleph)"
        r"(?![a-zA-Z])",
        lambda m: r"\mathit{" + m.group(1) + "}",
        "Greek/\\ell command identifier to \\mathit{name}",
    ),
    _rule(
        "greek_unicode_ident",
        "[αβγδεζηθικλμνξοπρςστυφχψωΓΔΘΛΞΠΣΥΦΨΩℓϑϕϵϖϱ℘]",
        lambda m: r"\mathit{" + _GREEK_UNICODE[m.group(0)] + "}",
        "unicode Greek identifier to \\mathit{name}",
    ),
    _ctx_rule(
        "recorded_run",
        _SPACED_RUN_RE,
        _recorded_run_repl,
        "a run of letters the header records as one name is joined (t d_{i} -> \\mathit{td}_{i})",
    ),
    # --- decorated identifiers (corpus evidence: 130 of 168 grammar-failing
    # papers in the 2026-08 sprint decorate names with accents or primes;
    # decorations are outside the identifier grammar but bijectively
    # renameable. Targets are PLAIN \w+ names (tc_hat, kp) — the spelling
    # the lab's repair convention already uses — because a plain name is
    # valid in EVERY position (binder, quantifier index, subscript expr,
    # referent), where \mathit{...} is not. Runs AFTER the Greek rules so
    # \tilde{\beta} arrives here as \tilde{\mathit{beta}} -> beta_tilde) --
    # An accent drawn over a symbol together with its scripts decorates the
    # symbol: \bar{a_{j,k}} is \bar{a}_{j,k}. Runs before accent_ident, which
    # then names it a_bar.
    _rule(
        "accent_over_scripts",
        r"\\(widehat|widetilde|overline|underline|tilde|bar|hat|vec)(?![a-zA-Z])\s*\{\s*"
        r"(\\mathit\{[^{}]*\}|[A-Za-z][A-Za-z0-9]*)\s*"
        r"((?:[_^]\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})+)\s*\}",
        lambda m: "\\" + m.group(1) + "{" + m.group(2) + "}" + m.group(3),
        "accent over a scripted symbol moves onto the symbol (\\bar{a_{i}} -> \\bar{a}_{i})",
    ),
    _rule(
        "accent_ident",
        r"\\(widehat|widetilde|overline|underline|mathring|tilde|check|breve"
        r"|acute|grave|ddot|dot|bar|hat|lrvec|lvec|vec)(?![a-zA-Z])"
        r"\s*(?:\{\s*(" + _ACCENT_INNER + r")\s*\}|\s+([A-Za-z])(?![a-zA-Z]))",
        _accent_ident_repl,
        "accented identifier to plain name_accent (\\hat{tc} -> tc_hat)",
    ),
    # A superscript written in brackets is the same script: x^{(t)}, Z^{(1)}.
    _rule(
        "paren_superscript",
        r"\^\{\s*(?:\\left)?\(\s*(\\mathit\{[^{}]*\}|[A-Za-z0-9]+(?:\s*[+-]\s*\d+)?)\s*(?:\\right)?\)\s*\}",
        lambda m: "^{" + m.group(1) + "}",
        "bracketed superscript unwrapped (x^{(t)} -> x^{t})",
    ),
    _rule(
        "prime_ident",
        r"(?<![A-Za-z0-9_\\])((?:\\mathit\{[^{}]*\})|[A-Za-z]\w*)"
        r"((?:['′])+|\^\{\s*(?:(?:\\prime|['′])\s*)+\}|\^\\prime(?![a-zA-Z]))",
        _prime_ident_repl,
        "primed identifier to plain p-suffixed name (t' -> tp, k^{'} -> kp)",
    ),
    # A prime written after the subscript belongs to the name all the same:
    # x_{l}^{'} is x'_{l}.
    _rule(
        "prime_after_subscript",
        r"(?<![A-Za-z0-9_\\])([A-Za-z][A-Za-z0-9]*)(_\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})"
        r"\^\{\s*((?:(?:\\prime|['′])\s*)+)\}",
        lambda m: (
            m.group(1)
            + "p" * (m.group(3).count("'") + m.group(3).count("′") + m.group(3).count("\\prime"))
            + m.group(2)
        ),
        "prime after a subscript folds into the name (x_{l}^{'} -> xp_{l})",
    ),
    # Binder spellings that need the names settled (Greek, accents, primes).
    _rule(
        "nested_tuple",
        binder_print.NESTED_TUPLE_RE.pattern,
        binder_print.nested_tuple_repl,
        "pair of pairs in a membership to one tuple (((i, j), (h, k)) \\in A)",
    ),
    _ctx_rule(
        "power_tuple",
        binder_print.POWER_TUPLE_RE,
        _power_tuple_repl,
        "tuple over a power of a set to its members over the set ((r, s) \\in R^{2})",
    ),
    _rule(
        "tuple_semicolon",
        binder_print.TUPLE_SEMICOLON_RE.pattern,
        lambda m: m.group(0).replace(";", ","),
        "semicolon between the members of a tuple to a comma",
    ),
    _rule(
        "arc_tuple",
        binder_print.ARC_RE.pattern,
        binder_print.arc_repl,
        "arc written with an arrow to the pair (u \\to v \\in A -> (u, v) \\in A)",
    ),
    _ctx_rule(
        "indexed_letter",
        _ANY_ROW_RE,
        _indexed_letter_repl,
        "index letter bound together with its subscript is one letter (r_{1} -> r_1)",
    ),
    _ctx_rule(
        "chain_membership",
        binder_print.CHAIN_RE,
        _chain_membership_repl,
        "two letters of one set in order: k < s \\in S -> k < s, k, s \\in S",
    ),
    _ctx_rule(
        "listed_letters",
        _ANY_ROW_RE,
        _listed_letters_repl,
        "letters listed in front of one set that fill the same place of one symbol: i, j \\in O -> i \\in O, j \\in O",
    ),
    _ctx_rule(
        "interval_membership",
        binder_print.INTERVAL_RE,
        _interval_membership_repl,
        "membership in an interval to its two bounds (t \\in [a, b] -> a \\le t \\le b)",
    ),
    # A parenthesised single symbol is that symbol: (\bar{a})_{ik} arrives here
    # as \left(a_bar\right)_{i k} after accent_ident and becomes a_bar_{i k}.
    # Display-environment wrappers the extraction left inside one row
    # (\begin{matrix} ... \end{matrix}) carry no algebra.
    # A case distinction keeps its branches as groups, \casesof{value}{condition}..,
    # before the line breaks and environment wrappers that delimit them are
    # dropped; the structural reader decides what it can be.
    _rule(
        "cases_groups",
        _CASES_RE.pattern,
        _cases_repl,
        "case distinction regrouped as \\casesof{value}{condition}...",
    ),
    # A line break inside one row is typography (the lab assembles one row
    # per line, so a \\\\ before the row's own \\tag never ends a row).
    _rule(
        "inner_linebreak",
        _INNER_BREAK_RE.pattern,
        " ",
        "line break inside one row dropped",
    ),
    _rule(
        "env_wrapper_strip",
        _ENV_WRAPPER_RE.pattern,
        " ",
        "\\begin/\\end of matrix, aligned, gathered, split, array dropped",
    ),
    _ctx_rule(
        "mathbf_set_unwrap",
        _MATHBF_SET_RE,
        _mathbf_set_repl,
        "\\mathbf{\\mathcal{E}} / \\in \\mathbf{I} is the set itself",
    ),
    _ctx_rule(
        "tail_group",
        _ANY_ROW_RE,
        _tail_group_repl,
        "index ranges in parentheses behind the relation are the row's quantifier",
    ),
    _ctx_rule(
        "text_ident_symbol",
        _TEXT_SYMBOL_RE,
        _text_symbol_repl,
        "\\text{u} that names a declared or bound symbol is the identifier u",
    ),
    _ctx_rule(
        "excluded_element",
        _EXCLUDED_RE,
        _excluded_element_repl,
        "a set without an index of the row is the set and a relation "
        "(k' \\in K \\setminus \\{k\\} -> k' \\in K, k' \\neq k)",
    ),
    # A binder or quantifier over a RESTRICTED set (S_{i}: the stations of
    # train i; \mathcal{E}^{+}) is widened to its base family. The canonical
    # model binds an index over one declared family; the restriction is kept
    # here, in the recorded rewrite, never in the model — a reader of the
    # provenance sees exactly which binders were widened (the repo converter
    # records the same approximation as a remark, ADR-0015).
    _ctx_rule(
        "restricted_set_widen",
        _RESTRICTED_SET_RE,
        _restricted_set_widen_repl,
        "binder/quantifier over a subscripted or superscripted set widened to the base family",
    ),
    # Function notation for an indexed symbol: x_{f}(i, j, s) is x_{f, i, j, s}
    # when x is declared and every argument is a bound index letter. Runs
    # before paren_symbol_unwrap, which would strip a one-argument call.
    _ctx_rule(
        "bracketed_offset",
        _LETTER_OFFSET_RE,
        _bracketed_offset_repl,
        "an index letter and a bracketed offset in a script are two indices "
        "(x_{s (t + 1)} -> x_{s, t + 1})",
    ),
    _ctx_rule(
        "call_args_subscript",
        _CALL_ARGS_RE,
        _call_args_repl,
        "declared symbol called with bound index letters: x_{f}(i, j) -> x_{f, i, j}",
    ),
    _ctx_rule(
        "paren_symbol_unwrap",
        _PAREN_SYMBOL_RE,
        _paren_symbol_repl,
        "\\left(SYM\\right) to SYM (a parenthesised single symbol, outside scripts)",
    ),
    # --- declaration-driven script resolution (issue lp2graph#63; corpus evidence:
    # 49 + 21 of 220 grammar-failing papers in the 2026-09 re-run stall on
    # superscripts and label subscripts, and unbraced scripts B_u \cdot w_u
    # read as plain identifiers, issue lp2graph#62). Order: brace bare scripts,
    # move index superscripts into the subscript, fold label superscripts
    # and label subscripts into plain names ----------------------------------
    _ctx_rule(
        "text_ident_script",
        _SCRIPT_GROUP_RE,
        _text_ident_script_repl,
        "\\text{l} / \\mathrm{l} inside a script is the identifier l",
    ),
    _ctx_rule(
        "bare_sub_brace",
        _BARE_SUB_RE,
        _bare_sub_repl,
        "unbraced subscript on a shaped or bound symbol to the braced form (B_u -> B_{u})",
    ),
    _ctx_rule(
        "bare_sup_brace",
        _BARE_SUP_RE,
        _bare_sup_repl,
        "unbraced single-character superscript to the braced form (x^k -> x^{k})",
    ),
    _rule(
        "signed_letter",
        binder_print.SIGNED_LETTER_RE.pattern,
        binder_print.signed_letter_repl,
        "index letter with a sign in a script to a plain letter (x_{r^{+}} -> x_{r_plus})",
    ),
    _ctx_rule(
        "recorded_label",
        _LABELLED_RE,
        _recorded_label_repl,
        "a script letter the header records as part of a name joins it (t_{v}^{a} -> t_a_{v})",
    ),
    _ctx_rule(
        "superscript_index",
        _SUP_RULE_RE,
        _superscript_index_repl,
        "superscript made of bound letters moves into the subscript (x_{i}^{k} -> x_{i, k})",
    ),
    _ctx_rule(
        "superscript_label",
        _SUP_RULE_RE,
        _superscript_label_repl,
        "label superscript folds into a plain name (t_{i}^{arr} -> t_arr_{i})",
    ),
    _ctx_rule(
        "label_subscript",
        _SUB_RULE_RE,
        _label_subscript_repl,
        "label subscript folds into a plain name (h_{min} -> h_min, Z_{1} -> Z_1); "
        "glued bound letters split into indices (x_{ij} -> x_{i, j})",
    ),
    # A declared parameter written next to a declared symbol with no operator
    # between them is a product: the canonical spelling carries \cdot, and the
    # coefficient goes first (corpus evidence: ~84% of rows write products by
    # juxtaposition). Undeclared names are left alone for the parser to refuse.
    # A declared parameter times a parenthesised sum distributes exactly
    # (M (1 - x) -> M - M x); the canonical Term carries one coefficient.
    _ctx_rule(
        "distribute_param",
        _DISTRIBUTE_RE,
        _distribute_repl,
        "declared parameter distributed over a parenthesised sum (M \\left(1 - x\\right) -> M - M \\cdot x)",
    ),
    _ctx_rule(
        "declared_product",
        _DECLARED_PRODUCT_RE,
        _declared_product_repl,
        "juxtaposed declared symbols get \\cdot (c_{i} x_{i} -> c_{i} \\cdot x_{i})",
    ),
    # A strict inequality has no exact linear counterpart; the model keeps the
    # direction and drops the strictness. RECORDED here as a rewrite so the
    # provenance says which rows were relaxed (restrictions in a quantifier
    # tail, i < j, are untouched: they are exact there).
    _ctx_rule(
        "strict_relaxed",
        _STRICT_RE,
        _strict_relaxed_repl,
        "strict < / > relation relaxed to \\le / \\ge (recorded approximation)",
    ),
    # A row without any quantifier binds its free index letters implicitly;
    # the declared shapes say which family each subscript position ranges
    # over, so the quantifier is synthesized from the declarations and
    # recorded. Rows where a letter would get two families, or sits past the
    # declared shape, are left alone for the parser to refuse.
    _ctx_rule(
        "bigop_lone_binder",
        _LONE_BINDER_RE,
        _lone_binder_repl,
        "\\sum_{n} without a set binds n over the family the declared shapes give it",
    ),
    _ctx_rule(
        "forall_lone_letters",
        _FORALL_TAIL_RE,
        _forall_lone_letters_repl,
        "\\forall f without a set gets the family the declared shapes give f in the row",
    ),
    # Structural rules (see row_canon): a row is read into an expression tree
    # and re-emitted in the canonical spelling when it is provably a linear
    # relation over declared symbols. row_exact applies algebraic identities
    # only; row_widened additionally widens binders and drops tail conditions
    # the model has no field for, and is the rule the provenance shows for
    # every row that is not exact.
    _ctx_rule(
        "row_exact",
        _ANY_ROW_RE,
        _row_exact_repl,
        "row restructured by algebraic identities into the canonical spelling",
    ),
    _ctx_rule(
        "row_widened",
        _ANY_ROW_RE,
        _row_widened_repl,
        "row restructured with binders widened to base families (recorded approximation)",
    ),
    _ctx_rule(
        "implicit_quantifier",
        _ROW_RE,
        _implicit_quantifier_repl,
        "row without a quantifier gets \\forall over the declared families of its free letters",
    ),
    # What the rule above does not settle: a tail that names some letters and
    # leaves others free, and a letter whose slots declare two families. Such
    # a row parses, and a model built from it has no instance of the row at
    # all, because nothing says which elements the free letter stands for.
    # The letter is bound over the family of its slots; the print states no
    # range for it, so the firing is recorded as a reading of its own.
    _ctx_rule(
        "free_letter_bound",
        _ROW_RE,
        _free_letter_bound_repl,
        "index letter a row leaves free gets \\forall over the family of its slots "
        "(recorded approximation)",
    ),
    # --- whitespace hygiene (last) ----------------------------------------
    _rule("collapse_ws", r"[ \t]{2,}", " ", "collapse runs of spaces/tabs"),
)


# ---------------------------------------------------------------------------
# Body isolation
# ---------------------------------------------------------------------------

_BODY_RE = re.compile(r"\\begin\{align\}.*?\\end\{align\}", re.DOTALL)


def _body_span(text: str) -> tuple[int, int]:
    """Return the half-open span of the ``align`` body, or whole text.

    Rewrites must not touch the ``%@`` header (the symbol table). When an
    ``align`` block is present we confine rewriting to it; otherwise we
    rewrite the whole text (a parse failure downstream is then reported).
    """
    m = _BODY_RE.search(text)
    if m is None:
        return 0, len(text)
    return m.start(), m.end()


# ---------------------------------------------------------------------------
# Normalizer
# ---------------------------------------------------------------------------


def normalize_latex(text: str, *, source: str, redeclare: bool = True) -> tuple[str, ProvenanceMap]:
    """Apply the rewrite-rule table in order, recording provenance.

    ``redeclare=False`` is for callers that audit or repair declarations: a
    parameter written against its declared shape is then left as written
    (and its row for the parser to refuse) instead of being read as a derived
    parameter ``name_idx_<families>``, so the mismatch stays visible.

    Returns the rewritten text and a :class:`ProvenanceMap` whose
    ``rewrites`` list has one :class:`Rewrite` per rule firing. Each
    rewrite's :class:`SourceSpan` indexes into the *original* ``text``.

    Determinism: rules are a frozen, ordered tuple and ``re`` scans
    left-to-right, so the same input yields the same output and the same
    rewrite list.
    """
    prov = ProvenanceMap(source=source)
    lo, hi = _body_span(text)
    head, body, tail = text[:lo], text[lo:hi], text[hi:]

    # ``offset`` maps a position in the *current* body back to the original
    # body so recorded spans always point into the untouched input.
    cur = body
    offset_map = list(range(len(body) + 1))
    derived: dict[str, tuple[tuple[str, ...], str]] = {}
    readings: dict[str, tuple[str, ...]] = {}
    built: tuple[str, DocContext] | None = None  # the last context and its body

    for rule in REWRITE_RULES:
        new_chars: list[str] = []
        new_offsets: list[int] = []
        pos = 0
        rewritten = False
        for m in rule.pattern.finditer(cur):
            before = m.group(0)
            if rule.ctx_replacement is not None:
                # Context rules read the header and the CURRENT body (earlier
                # rules may have renamed a bound letter, t' -> tp): the context
                # is built when a rule first matches a body, and kept while the
                # body stays the same.
                if built is None or built[0] != cur:
                    ctx = DocContext.build(
                        text,
                        cur,
                        derived,
                        redeclare=redeclare,
                        readings=readings,
                    )
                    built = (cur, ctx)
                after = rule.ctx_replacement(m, built[1])
            elif callable(rule.replacement):
                after = rule.replacement(m)
            else:
                after = rule.replacement
            if after == before:
                continue  # the rule declined: no text change, no rewrite record
            rewritten = True
            new_chars.append(cur[pos : m.start()])
            new_offsets.extend(offset_map[pos : m.start()])

            orig_start = lo + offset_map[m.start()]
            orig_end = lo + offset_map[m.end()]
            prov = prov.with_rewrite(
                Rewrite(
                    rule=rule.rule_id,
                    before=before,
                    after=after,
                    span=SourceSpan(
                        source=source,
                        start=orig_start,
                        end=orig_end,
                        line=text.count("\n", 0, orig_start) + 1,
                    ),
                    rules_version=REWRITE_RULES_VERSION,
                )
            )
            new_chars.append(after)
            # The whole replacement is anchored at the match start in the
            # original; intra-replacement character spans are not tracked.
            new_offsets.extend([offset_map[m.start()]] * len(after))
            pos = m.end()
        if not rewritten:
            continue
        new_chars.append(cur[pos:])
        new_offsets.extend(offset_map[pos:])
        cur = "".join(new_chars)
        new_offsets.append(offset_map[-1])
        offset_map = new_offsets[: len(cur) + 1]

    cur = strip_kept_sets(cur)  # what the structural reader did not use
    if derived:
        # Declarations of the derived parameters go to the end of the header;
        # each is one recorded rewrite anchored where the body starts.
        lines = [
            derived_declaration(n, shape, definition) for n, (shape, definition) in derived.items()
        ]
        for line in lines:
            prov = prov.with_rewrite(
                Rewrite(
                    rule="derived_variable" if line.startswith("%@ var ") else "derived_parameter",
                    before="",
                    after=line,
                    span=SourceSpan(
                        source=source, start=lo, end=lo, line=text.count("\n", 0, lo) + 1
                    ),
                    rules_version=REWRITE_RULES_VERSION,
                )
            )
        if lines:
            sep = "" if head.endswith("\n") or not head else "\n"
            head = head + sep + "\n".join(lines) + "\n"
    return head + cur + tail, prov


def ingest_latex(text: str, *, source: str) -> IngestionResult:
    """Normalize, parse, and validate non-canonical author LaTeX.

    Pipeline: :func:`normalize_latex` (stage ``"normalize"``) ->
    :func:`from_canonical_latex` (stage ``"parse"``) ->
    :func:`validate` (stage ``"validate"``). A failure at any stage is
    captured and returned as a reported :class:`IngestionResult`, never an
    uncaught exception.
    """
    try:
        normalized, prov = normalize_latex(text, source=source)
    except Exception as exc:
        return IngestionResult.single_failure(
            source=source,
            stage="normalize",
            message=f"rewrite-rule normalization failed: {exc}",
            detail=type(exc).__name__,
        )

    try:
        formulation = from_canonical_latex(normalized)
    except Exception as exc:
        return IngestionResult.single_failure(
            source=source,
            stage="parse",
            message=f"normalized LaTeX is not in the canonical grammar: {exc}",
            detail=type(exc).__name__,
        )

    try:
        validate(formulation)
    except ValidationError as exc:
        return IngestionResult.single_failure(
            source=source,
            stage="validate",
            message=f"parsed formulation failed semantic validation: {exc}",
            detail=" | ".join(exc.errors),
        )

    return IngestionResult.success(source=source, formulation=formulation, provenance=prov)


__all__ = [
    "REWRITE_RULES",
    "DocContext",
    "RewriteRule",
    "ingest_latex",
    "normalize_latex",
]
