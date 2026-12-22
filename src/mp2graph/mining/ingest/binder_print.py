r"""How papers print binders and quantifier tails (M1b, ADR-0018 point 27).

The structural reader (:mod:`row_canon`) reads a binder or a tail clause by
clause: a membership ``i \in I``, a relation between two letters, a range.
Papers print the same clauses in more ways than that: "for all" in words, two
stacked lines under a sum, set braces around a binder, an arc ``u \to v \in A``
for a pair, ``k < s \in S`` for a pair in order, an interval for a range, an
index letter that carries a number (``r_{1}``). Every function here is the
replacement of one rewrite rule and returns the reader's spelling of the same
clause. None of them drops or adds a statement; what the model has no field
for is widened by the reader, which records it.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Final

__all__ = [
    "AND_RE",
    "ARC_RE",
    "BRACED_BINDER_RE",
    "CHAIN_RE",
    "FORALL_WORDS_RE",
    "INTERVAL_RE",
    "NESTED_TUPLE_RE",
    "PRIME_GAP_RE",
    "SCRIPT_GAP_RE",
    "STACKED_LINES_RE",
    "STACKED_RE",
    "TUPLE_SEMICOLON_RE",
    "arc_repl",
    "chain_repl",
    "indexed_letters",
    "interval_repl",
    "nested_tuple_repl",
    "prime_gap_repl",
    "stacked_lines_repl",
    "stacked_repl",
    "with_indexed_letters",
]

# Balanced TeX groups up to three levels deep. The quantifiers are possessive:
# an unbalanced formula fails at once instead of backtracking.
_N0: Final = r"[^{}]*+"
_N1: Final = rf"(?:[^{{}}]|\{{{_N0}\}})*+"
_N2: Final = rf"(?:[^{{}}]|\{{{_N1}\}})*+"
_N3: Final = rf"(?:[^{{}}]|\{{{_N2}\}})*+"

#: A letter or a plain name, with or without ``\mathit``.
_TOK: Final = r"(?:\\mathit\{[^{}]*\}|[A-Za-z]\w*)"
#: A name that may carry one flat subscript (``r_{1}``, ``o_{f}``).
_MEMBER: Final = rf"{_TOK}(?:_\{{[^{{}}]*\}})?"

# --- "for all" in words ------------------------------------------------------

_BOX: Final = r"\\(?:text|textrm|textit|mathrm)\s*"
_GAP: Final = rf"(?:\s|~|\\[,;:! ]|{_BOX}\{{\s*\}})*"


def _word(word: str) -> str:
    return rf"(?:{_BOX}\{{\s*{word}\s*\}}|{word})"


#: ``for all``, ``for each``, ``\text{for}\ \text{every}``, and ``for \forall``
FORALL_WORDS_RE: Final = re.compile(
    rf"(?<![\\A-Za-z0-9_{{]){_word('for')}{_GAP}"
    rf"(?:{_word('(?:all|each|every|any)')}(?![A-Za-z0-9_]){_GAP}(?:\\forall(?![A-Za-z])\s*)?"
    rf"|\\forall(?![A-Za-z])\s*)"
    rf"|{_BOX}\{{\s*for\s+(?:all|each|every|any)\s*\}}{_GAP}"
)

# --- lines stacked under a sum -----------------------------------------------

#: ``\genfrac{}{}{0pt}{}{A}{B}``: two lines without a bar
STACKED_RE: Final = re.compile(
    rf"\\genfrac\s*\{{\s*\}}\s*\{{\s*\}}\s*\{{\s*0pt\s*\}}\s*\{{\s*\d?\s*\}}"
    rf"\s*\{{({_N3})\}}\s*\{{({_N3})\}}"
)
#: a matrix or ``\substack`` as the whole binder of an operator
STACKED_LINES_RE: Final = re.compile(
    rf"(\\underset\s*|\\(?:sum|prod|max|min)_)\{{\s*"
    rf"(?:\\begin\{{matrix\}}((?:(?!\\end\{{matrix\}}).)*)\\end\{{matrix\}}"
    rf"|\\substack\s*\{{({_N2})\}})\s*\}}"
)
_CLAUSE_END_RE: Final = re.compile(r"(?:[,;:|]|\\mid|\\colon|\\land|\\wedge|\\text\{and\})\s*$")
_CLAUSE_START_RE: Final = re.compile(r"\s*(?:[,;:|]|\\mid|\\colon|\\land|\\wedge)")


def _join_lines(lines: list[str]) -> str:
    out = ""
    for line in (x.replace("&", " ").strip() for x in lines):
        if not line:
            continue
        if not out:
            out = line
        elif _CLAUSE_END_RE.search(out) or _CLAUSE_START_RE.match(line):
            out += " " + line
        else:
            out += " , " + line
    return out


def stacked_repl(m: re.Match[str]) -> str:
    return _join_lines([STACKED_RE.sub(stacked_repl, part) for part in m.groups()])


def stacked_lines_repl(m: re.Match[str]) -> str:
    body = m.group(2) if m.group(2) is not None else m.group(3)
    return m.group(1) + "{" + _join_lines(body.split(r"\\")) + "}"


#: ``\sum_{\{u : (u, v) \in A\}}``: the braces of a set around the whole binder
BRACED_BINDER_RE: Final = re.compile(
    r"(\\(?:sum|prod|max|min)_\{)\s*(?:\\left\s*)?\\\{((?:(?!\\[{}]).)*?)(?:\\right\s*)?\\\}\s*(\})"
)

# --- tuples ------------------------------------------------------------------

#: ``u \to v \in A``: an arc written as an arrow is the pair
ARC_RE: Final = re.compile(
    rf"({_MEMBER})\s*\\(?:rightarrow|longrightarrow|to)(?![A-Za-z])\s*({_MEMBER})\s*"
    r"(?=\\in(?![A-Za-z]))"
)


def arc_repl(m: re.Match[str]) -> str:
    return rf"\left({m.group(1)} , {m.group(2)}\right) "


#: ``((i, j), (h, k)) \in A``: a pair of pairs names its four letters
NESTED_TUPLE_RE: Final = re.compile(
    r"\\left\(\s*(\\left\([^()]*\\right\)(?:\s*,\s*\\left\([^()]*\\right\))+)\s*\\right\)"
    r"(?=\s*\\in(?![A-Za-z]))"
)


def nested_tuple_repl(m: re.Match[str]) -> str:
    return r"\left(" + re.sub(r"\\left\(|\\right\)", "", m.group(1)).strip() + r"\right)"


#: ``(u, t ; v, s)``: a semicolon between the ends of an arc
TUPLE_SEMICOLON_RE: Final = re.compile(
    rf"\\left\(\s*({_MEMBER}(?:\s*[,;]\s*{_MEMBER})*)\s*\\right\)"
)

# --- relations and intervals -------------------------------------------------

_LESS: Final = r"(?:<|>|\\(?:leq?|geq?|leqslant|geqslant|prec|succ|neq?)(?![A-Za-z]))"
#: ``k < s \in S``: two letters of one set, in order
CHAIN_RE: Final = re.compile(
    rf"(?<![A-Za-z0-9_}}\\+-])(?<![+-]\s)({_TOK})\s*({_LESS})\s*({_TOK})\s*(?=\\in(?![A-Za-z]))"
)


def chain_repl(m: re.Match[str]) -> str:
    """Both letters range over the set, in order. Under a sum the reader keeps
    the one that the row does not bind."""
    a, rel, b = m.groups()
    return f"{a} {rel} {b} , {a} , {b} "


#: ``\delta \in [1, n]``, also written with an inclusion sign
INTERVAL_RE: Final = re.compile(
    rf"(?<![A-Za-z0-9_}}\\])({_TOK})\s*\\(in|subseteq|subset)(?![A-Za-z])\s*"
    r"((?:\\left\s*)?([\[(])((?:(?!\\right|[\[\](),]).)*),((?:(?!\\right|[\[\](),]).)*)"
    r"(?:\\right\s*)?([\])]))"
)


def interval_repl(m: re.Match[str], in_script: bool) -> str:
    """Under a sum the two bounds, which say where a running sum ends; in a
    tail the membership, which quantifies the letter."""
    if not in_script:
        return rf"{m.group(1)} \in {m.group(3)}"
    low = r"\le" if m.group(4) == "[" else "<"
    high = r"\le" if m.group(7) == "]" else "<"
    return f"{m.group(5).strip()} {low} {m.group(1)} {high} {m.group(6).strip()}"


#: ``a n d`` between two memberships: the word, printed letter by letter
AND_RE: Final = re.compile(
    rf"(?<![A-Za-z0-9_\\])a\s+n\s+d(?=\s+{_MEMBER}(?:\s*,\s*{_MEMBER})*\s*\\in(?![A-Za-z]))"
)


# --- primes and scripts set apart from their letter ---------------------------

#: ``i '`` and ``i^{^{'}}`` are ``i'``
_PRIME: Final = "['\u2032]"
PRIME_GAP_RE: Final = re.compile(
    rf"(?<![A-Za-z0-9_\\])([A-Za-z])"
    rf"(?:\s+({_PRIME}+)(?![A-Za-z0-9])|\s*\^\{{\s*\^\{{\s*((?:{_PRIME}\s*)+)\}}\s*\}})"
)


def prime_gap_repl(m: re.Match[str]) -> str:
    marks = re.sub(r"\s", "", m.group(2) or m.group(3))
    return m.group(1) + "^{" + "'" * len(marks) + "}"


#: ``x _{i}``: a script never opens a term
SCRIPT_GAP_RE: Final = re.compile(r"(?<=[A-Za-z0-9}])[ \t]+(?=[_^]\{)")

# --- index letters that carry a number or a letter of their own ---------------

_INDEXED: Final = r"(?<![A-Za-z0-9_\\])([A-Za-z])_\{\s*([A-Za-z]|\d{1,2})\s*\}(?!\s*[\^_(])"
_INDEXED_RE: Final = re.compile(_INDEXED)
_ITEM: Final = rf"(?:{_TOK}(?:_\{{[^{{}}]*\}})?)"
_SUBJECT_RES: Final = (
    # i_{1}, i_{2} \in I and (i_{1}, i_{2}) \in A
    re.compile(rf"({_ITEM}(?:\s*,\s*{_ITEM})*)\s*(?:\\right\)\s*|\)\s*)?\\in(?![A-Za-z])"),
    # \forall r_{1}, r_{2}
    re.compile(rf"\\forall\s*(?:\\left\(\s*)?({_ITEM}(?:\s*,\s*{_ITEM})*)"),
    # \sum_{a_{q}} and \sum_{l_{1} = 0}
    re.compile(rf"\\(?:sum|prod|max|min)_\{{\s*({_ITEM}(?:\s*,\s*{_ITEM})*)\s*(?==|\}})"),
)


def indexed_letters(row: str, symbols: Collection[str]) -> dict[str, str]:
    r"""``r_{1}`` -> ``r_1`` for every letter the row binds together with its
    subscript (``\forall r_{1}, r_{2} \in R``, ``\sum_{a_{q}}``).

    The subscript must be no index of the row itself: in ``(o_{f}, j) \in E``
    under ``\forall f`` the origin ``o_{f}`` is data that belongs to ``f``. A
    declared symbol is no letter."""
    subjects = [m.group(1) for pattern in _SUBJECT_RES for m in pattern.finditer(row)]
    plain = {
        x.strip()
        for s in subjects
        for x in re.sub(r"_\{[^{}]*\}", "_", s).split(",")
        if re.fullmatch(r"\s*[A-Za-z]\s*", x)
    }
    out: dict[str, str] = {}
    for s in subjects:
        for m in _INDEXED_RE.finditer(s):
            letter, sub = m.groups()
            if letter in symbols or sub in plain:
                continue
            out[f"{letter}_{{{sub}}}"] = f"{letter}_{sub}"
    return out


def with_indexed_letters(row: str, symbols: Collection[str]) -> str:
    """``row`` with the letters of :func:`indexed_letters` as plain names."""
    names = indexed_letters(row, symbols)
    if not names:
        return row

    def rename(m: re.Match[str]) -> str:
        return names.get(f"{m.group(1)}_{{{m.group(2)}}}", m.group(0))

    return _INDEXED_RE.sub(rename, row)
