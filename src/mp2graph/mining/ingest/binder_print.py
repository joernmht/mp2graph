r"""How papers print binders and quantifier tails (M1b, ADR-0018 point 27).

The structural reader (:mod:`row_canon`) reads a binder or a tail clause by
clause: a membership ``i \in I``, a relation between two letters, a range.
Papers print the same clauses in more ways than that: "for all" in words, two
stacked lines under a sum, set braces around a binder, an arc ``u \to v \in A``
for a pair, ``m < n \in N`` for a pair in order, an interval for a range, an
index letter that carries a number (``r_{1}``). Every function here is the
replacement of one rewrite rule and returns the reader's spelling of the same
clause. None of them drops or adds a statement; what the model has no field
for is widened by the reader, which records it.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from itertools import combinations
from typing import Final

__all__ = [
    "AND_RE",
    "ARC_RE",
    "BARE_RANGE_RE",
    "BRACED_BINDER_RE",
    "CHAIN_RE",
    "FORALL_WORDS_RE",
    "INTERVAL_RE",
    "LETTER_SET_RE",
    "NESTED_TUPLE_RE",
    "POWER_TUPLE_RE",
    "PRIME_GAP_RE",
    "SCRIPT_GAP_RE",
    "SIGNED_LETTER_RE",
    "SPACED_DOTS_RE",
    "STACKED_LINES_RE",
    "STACKED_RE",
    "TUPLE_SEMICOLON_RE",
    "arc_repl",
    "chain_repl",
    "indexed_letters",
    "interval_repl",
    "nested_tuple_repl",
    "power_tuple_repl",
    "prime_gap_repl",
    "signed_letter_repl",
    "stacked_lines_repl",
    "stacked_repl",
    "tail_group_repl",
    "with_indexed_letters",
    "with_listed_letters",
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

# --- dots and ranges ---------------------------------------------------------

#: Three dots typed one by one (``1 , . . . , n``).
SPACED_DOTS_RE: Final = re.compile(r"(?<![.\d])\.(?:\s*\.){2}(?!\s*\.)")
#: ``i = 1 \ldots n``: the range without its commas (start, dots, what follows).
BARE_RANGE_RE: Final = re.compile(
    rf"(=\s*(?:-?\d+|{_MEMBER}))\s*(\\(?:ldots|cdots|dots|hdots)(?![A-Za-z]))\s*(?=[A-Za-z0-9\\|])"
)

# --- letters written as a set ------------------------------------------------

_SCRIPTS = r"(?:\s*[_^]\s*(?:\{(?:[^{}]|\{[^{}]*\})*\}|[A-Za-z0-9']))*"
_WRAPPED = r"(?:\\(?:mathcal|mathbb|mathbf|mathit|mathrm|mathscr|text)\s*\{[^{}]*\}|\\?[A-Za-z]\w*)"
_ONE_NAME = rf"{_WRAPPED}{_SCRIPTS}"

_BRACE_L = r"(?:\\left\s*)?\\\{"
_BRACE_R = r"(?:\\right\s*)?\\\}"
#: ``\{m , n\} \subseteq B`` and ``\{m , n\} \in Q``: letters between braces.
LETTER_SET_RE: Final = re.compile(
    rf"{_BRACE_L}\s*({_MEMBER}(?:\s*,\s*{_MEMBER})+)\s*{_BRACE_R}\s*"
    r"(\\subseteq|\\subset|\\in)(?![A-Za-z])"
    # the set, if it is one name that ends the clause
    rf"(\s*{_ONE_NAME}(?=\s*(?:[,;.:|)}}&]|\\(?:\\|\}}|right|tag|q?quad|forall|end)|$)))?"
)


def letter_set_repl(m: re.Match[str]) -> str:
    r"""A set of letters inside a family is a letter each, and the letters name
    different elements: ``i , j \in J , i \neq j``. A set of letters that is
    itself an element (``\{m , n\} \in Q``) is the pair ``\left(m , n\right)``."""
    family = m.group(3) or ""
    if m.group(2) == r"\in":
        return rf"\left({m.group(1)}\right) \in{family}"
    letters = [x.strip() for x in m.group(1).split(",")]
    apart = "".join(rf" , {a} \neq {b}" for a, b in combinations(letters, 2)) if family else ""
    return rf"{m.group(1)} \in{family}{apart}"


# --- a tail in parentheses ---------------------------------------------------

_LAST_GROUP_RE: Final = re.compile(
    r"\\left\(((?:(?!\\left|\\right|\\forall)[^&\n])*)\\right\)(\s*[.,;]?\s*(?:\\end\{\w+\}\s*)*)$"
)
_RANGE_END = (
    rf"(?:\d+|{_ONE_NAME}|\\left\s*\||\|\s*{_ONE_NAME}\s*\|)(?:\s*[+-]\s*(?:\d+|{_ONE_NAME}))?"
)
#: What one clause between two commas of such a group may be.
_RANGE_START_RE: Final = re.compile(rf"{_ONE_NAME}\s*=\s*{_RANGE_END}")
_MEMBERSHIP_RE: Final = re.compile(rf"{_ONE_NAME}\s*\\in(?![A-Za-z])\s*{_ONE_NAME}")
_DOTS_RE: Final = re.compile(r"\\(?:ldots|cdots|dots|hdots|dotsc|dotsb)")
_LONE_RE: Final = re.compile(_RANGE_END)
_RELATION_RE: Final = re.compile(r"[=<>]|\\(?:leq?|geq?|leqslant|geqslant)(?![A-Za-z])")


def _top_level_commas(text: str) -> list[str]:
    depth = 0
    clauses = [""]
    for ch in text:
        depth += (ch in "({") - (ch in ")}")
        if ch == "," and depth == 0:
            clauses.append("")
        else:
            clauses[-1] += ch
    return [c.strip() for c in clauses]


def _is_quantifier_list(text: str) -> bool:
    r"""``i = 1 , \ldots , n , s \in S``: ranges and memberships, nothing else.
    A range is a start with dots behind it; a lone name is a letter in front
    of a membership or the end of a range, never anything by itself."""
    clauses = _top_level_commas(text)
    found = False
    k = 0
    while k < len(clauses):
        clause = clauses[k]
        if _MEMBERSHIP_RE.fullmatch(clause):
            found = True
        elif _RANGE_START_RE.fullmatch(clause):
            # numbers, then the dots, then the end: "1 , 2 , \ldots , n"
            k += 1
            while k < len(clauses) and re.fullmatch(r"\d+", clauses[k]):
                k += 1
            if k + 1 >= len(clauses) or not _DOTS_RE.fullmatch(clauses[k]):
                return False
            k += 1
            if not _LONE_RE.fullmatch(clauses[k]):
                return False
            found = True
        elif not re.fullmatch(_ONE_NAME, clause):
            return False
        k += 1
    return found


def tail_group_repl(row: str) -> str:
    r"""``x_{i} \leq 1 \left(i = 1 , \ldots , n\right)`` -> ``..., \forall i = 1 ,
    \ldots , n``: a group behind the relation that only lists index ranges and
    memberships is the quantifier of the row."""
    m = _LAST_GROUP_RE.search(row)
    if m is None or _RELATION_RE.search(row[: m.start()]) is None:
        return row
    if not _is_quantifier_list(m.group(1)):
        return row
    return f"{row[: m.start()].rstrip(' ,')} , \\forall {m.group(1).strip()} {m.group(2).strip()}"


# --- letters with a sign -----------------------------------------------------

#: ``r^{+}`` as one index in a script (the next element, the one before).
SIGNED_LETTER_RE: Final = re.compile(
    r"(?<=[{,])(\s*)([a-z]|\\mathit\{[a-z]+\})\s*\^\s*\{\s*([+-])\s*\}(?=\s*[,}])"
)


def signed_letter_repl(m: re.Match[str]) -> str:
    r"""``x_{u, r^{+}}`` -> ``x_{u, r_plus}``: a letter with a sign is a letter
    of its own, spelled as everywhere else in the row."""
    name = re.sub(r"\\mathit\{([^{}]*)\}", r"\1", m.group(2))
    return m.group(1) + name + ("_plus" if m.group(3) == "+" else "_minus")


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


# --- letters listed in front of one set --------------------------------------

_LIST_RE: Final = re.compile(rf"({_TOK}(?:\s*,\s*{_TOK})+)\s*\\in(?![A-Za-z])\s*")
#: What stands in front of a clause; a name behind anything else ends one
#: (``t \in T , i , j \in O``: the set ``T``).
_LIST_START_RE: Final = re.compile(
    r"(?:^|[,;:{|&]|\\(?:forall|qquad|quad|mid|colon)(?![A-Za-z])|\\[,;:! ]"
    rf"|{_BOX}\{{[^{{}}]*\}})\s*$"
)
_SET_TOKEN_RE: Final = re.compile(r"\\[A-Za-z]+|\\.|.", re.DOTALL)
_SET_CLOSES: Final = frozenset(
    {",", ";", ":", "|", "&", r"\\", r"\forall", r"\qquad", r"\quad", r"\mid", r"\colon"}
    | {r"\tag", r"\text", r"\textrm", r"\end"}
)
_SCRIPTED_RE: Final = re.compile(rf"(?<![\\A-Za-z0-9_])({_TOK})((?:\s*[_^]\s*\{{{_N2}\}})+)")
_ONE_SCRIPT_RE: Final = re.compile(rf"([_^])\s*\{{({_N2})\}}")
_NAMED_RE: Final = re.compile(rf"(?<![\\A-Za-z0-9_]){_TOK}")


def _set_end(row: str, start: int) -> int:
    """Where the set that starts at ``start`` ends: the next separator outside
    of brackets."""
    depth = 0
    for m in _SET_TOKEN_RE.finditer(row, start):
        t = m.group()
        if depth == 0 and t in _SET_CLOSES:
            return m.start()
        if t in ("{", "(", "[", r"\{"):
            depth += 1
        elif t in ("}", ")", "]", r"\}"):
            depth -= 1
            if depth < 0:
                return m.start()
    return len(row)


def _places(row: str, listed: Collection[str]) -> list[set[str]]:
    """The letters that stand in the same place of one symbol of the row."""
    seen: dict[tuple[str, str, int, int], set[str]] = {}
    for m in _SCRIPTED_RE.finditer(row):
        for script in _ONE_SCRIPT_RE.finditer(m.group(2)):
            pieces: list[str] = []
            for part in script.group(2).split(","):
                run = part.split()
                if not re.fullmatch(rf"\s*{_TOK}(?:\s+{_TOK})*\s*", part):
                    offset = re.match(rf"\s*({_TOK})\s*[+-]", part)
                    run = [offset.group(1) if offset else ""]
                for piece in run:
                    word = re.sub(r"\\mathit\{(.*)\}", r"\1", piece)
                    glued = word.isalpha() and piece not in listed and set(word) & set(listed)
                    pieces.extend(word if glued else [piece])
            for at, piece in enumerate(pieces):
                key = (m.group(1), script.group(1), len(pieces), at)
                seen.setdefault(key, set()).add(piece)
    return list(seen.values())


def _plain_letter(name: str) -> str:
    """``k`` for its primed, accented and numbered versions (``kp``, ``k_hat``, ``k_1``)."""
    word = re.sub(r"\\mathit\{(.*)\}", r"\1", name).replace(r"\_", "_")
    m = re.fullmatch(r"([A-Za-z])(?:p{1,3}|_?(?:hat|bar|tilde|check|dot|vec)|_?\d+)", word)
    return m.group(1) if m else word


def with_listed_letters(row: str) -> str:
    r"""``i , j \in O`` -> ``i \in O , j \in O`` where the row uses ``i`` and ``j``
    in the same place of one symbol (``a_{i, k} \leq a_{j, k}``), and for a
    letter next to its own primed or accented version (``k , \bar{k} \in E``).

    A comma in front of a set is either a list (both letters are elements) or
    the end of another quantifier (``\forall d, m \in M``: every day, every
    machine). Letters that fill one place range over one set, so it is a list;
    without such a place nothing is decided here. A letter the set itself names
    (``i, j \in N_{i}``) is no element of it."""
    out: list[str] = []
    last = 0
    for m in _LIST_RE.finditer(row):
        names = re.split(r"\s*,\s*", m.group(1))
        lead = ""
        if not _LIST_START_RE.search(row, 0, m.start()):
            lead = names.pop(0) + " , "
        if len(names) < 2:
            continue
        end = _set_end(row, m.end())
        named = set(_NAMED_RE.findall(row, m.end(), end))
        if names[-1] in named:
            continue
        places = _places(row, names) + [
            {n for n in names if _plain_letter(n) == stem} for stem in map(_plain_letter, names)
        ]
        group = {names[-1]}
        while more := {
            n for n in names if n not in group | named and any(n in p and group & p for p in places)
        }:
            group |= more
        if len(group) == 1:
            continue
        home = row[m.end() : end].rstrip()
        clauses = [n for n in names if n not in group]
        clauses += [rf"{n} \in {home}" for n in names[:-1] if n in group]
        out.append(row[last : m.start()] + lead + " , ".join([*clauses, rf"{names[-1]} \in "]))
        last = m.end()
    return "".join(out) + row[last:]


# --- a tuple over a power of a set -------------------------------------------

#: ``(r, s) \in R_{b}^{2}``: the tuple, the set, its subscript, the power.
POWER_TUPLE_RE: Final = re.compile(
    rf"\\left\(\s*(?P<members>{_MEMBER}(?:\s*,\s*{_MEMBER})+)\s*\\right\)\s*\\in\s*"
    rf"(?P<set>(?:\\mathcal|\\mathbf)\{{\s*[A-Za-z]\w*\s*\}}|[A-Z]\w*)"
    rf"(?P<sub>\s*_\s*\{{{_N1}\}})?\s*\^\s*\{{\s*(?P<power>[2-9])\s*\}}"
)


def power_tuple_repl(m: re.Match[str], single: Collection[str]) -> str:
    r"""``(r, s) \in R_{b}^{2}`` -> ``r \in R_{b} , s \in R_{b}`` when the tuple
    has as many members as the power says and ``R`` is a set of single elements
    (``single``: the families some letter runs over by itself). For a set of
    pairs the numeral is a label (``A^{2}``: the arcs of the second kind), and
    a pair with a name of its own (``a = (i, j) \in A^{2}``) is one element."""
    if m.string[: m.start()].rstrip().endswith("="):
        return m.group(0)
    members = [x.strip() for x in m.group("members").split(",")]
    name = re.sub(r"\\math(?:cal|bf)\{\s*([^{}]*?)\s*\}", r"\1", m.group("set"))
    if len(members) != int(m.group("power")) or name not in single:
        return m.group(0)
    base = m.group("set") + (m.group("sub") or "")
    return " , ".join(rf"{x} \in {base}" for x in members)


#: ``(u, t ; v, s)``: a semicolon between the ends of an arc
TUPLE_SEMICOLON_RE: Final = re.compile(
    rf"\\left\(\s*({_MEMBER}(?:\s*[,;]\s*{_MEMBER})*)\s*\\right\)"
)

# --- relations and intervals -------------------------------------------------

_LESS: Final = r"(?:<|>|\\(?:leq?|geq?|leqslant|geqslant|prec|succ|neq?)(?![A-Za-z]))"
#: ``m < n \in N``: two letters of one set, in order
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

#: (a primed letter is written with a p: ``n_{1}'`` is ``np_{1}`` here)
_INDEXED: Final = r"(?<![A-Za-z0-9_\\])([A-Za-z]p{0,3})_\{\s*([A-Za-z]|\d{1,2})\s*\}(?!\s*[\^_(])"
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


#: ``i_{1} , \ldots , i_{4}``: numbered letters, the first and the last printed
_COUNTED_RE: Final = re.compile(
    r"(?<![A-Za-z0-9_\\])([A-Za-z]p{0,3})_(\d{1,2}|\{\s*\d{1,2}\s*\})\s*,\s*"
    rf"{_DOTS_RE.pattern}\s*,\s*\1_(\d{{1,2}}(?!\d)|\{{\s*\d{{1,2}}\s*\}})"
)


def with_indexed_letters(row: str, symbols: Collection[str]) -> str:
    """``row`` with the letters of :func:`indexed_letters` as plain names, and
    a counted list of them written out."""

    def written_out(m: re.Match[str]) -> str:
        first, last = (int(m.group(k).strip("{} ")) for k in (2, 3))
        counted = range(first, last + 1)
        if m.group(1) in symbols or not counted:
            return m.group(0)
        return " , ".join(f"{m.group(1)}_{{{k}}}" for k in counted)

    row = _COUNTED_RE.sub(written_out, row)
    names = indexed_letters(row, symbols)
    if not names:
        return row

    def rename(m: re.Match[str]) -> str:
        return names.get(f"{m.group(1)}_{{{m.group(2)}}}", m.group(0))

    return _INDEXED_RE.sub(rename, row)
