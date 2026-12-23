# ADR-0018: Rows are read structurally; derived parameters and widening are recorded, never silent

- **Status:** accepted
- **Date:** 2026-11-26

## Context

M1b turned author LaTeX into the canonical grammar with an ordered table of 46
rewrite rules, almost all of them regular expressions over the row text. Regexes
map spellings; they cannot restructure algebra. Measured on the lab corpus
(228 papers, 6,284 candidate rows) the table left 91 % of the rows outside the
grammar, and the residue was structural: a parenthesised sum under a
coefficient, a product three levels deep, a `\sum` whose body is a sum, a
quantifier tail that names a tuple or a range, a term whose coefficient is a
product of two parameters. Each needs the row's tree, not its characters.

Two of those are not spelling at all. The canonical `Term` carries one
coefficient (a number or one parameter name), and the canonical `Quantifier`
binds one letter over one declared family. `\lambda C_k z_k`, `d_k / T`,
`(i, j) \in A` and `i \in I \setminus \{1\}` have no exact spelling in the
grammar. Extending the term schema was decided against; the codec's own error
messages already name the way out ("introduce a scaled parameter", "declare a
ratio parameter", "bind each index over its own family").

## Decision

1. **A structural reader (`mining.ingest.row_canon`) joins the rule table as
   two rules, `row_exact` and `row_widened`.** It lexes one `align` row, parses
   the algebra by recursive descent, proves the row is a *linear* relation over
   the document's declared symbols, and re-emits it in the canonical spelling.
   Every step of `row_exact` is an algebraic identity (distribution, a sum of a
   sum, nested sums merged, a factor moved under a sum, a numeric denominator).
   A row it cannot prove (an undeclared symbol, two variables multiplied, a
   power, any token it has no rule for) is returned unchanged, so the parser
   refuses it by name exactly as before.

2. **A product or ratio of parameters is a derived parameter.** It is data, not
   structure. The reader names it deterministically (`lambda_x_C`, `n2_x_M`,
   `d_over_T`, `sum_p_M_m_H` for a parameter sum under a fraction bar,
   `val_T` for the numeric value of an index over `T`), uses it as the
   coefficient, and the normalizer appends its `%@ param ... :: derived: ...`
   line to the header. Each is one recorded rewrite (`derived_parameter`).
   The header stays opaque to every other rule.

3. **Widening is a rule of its own.** A binder over a restricted, scripted or
   combined set, a tuple, a range, and a tail condition the model has no field
   for are widened to the base families of the letters. This is the
   approximation `restricted_set_widen` already recorded; it is applied only by
   `row_widened`, so the provenance separates exact rows from widened ones.
   Three guards keep widening from producing a different statement:
   - a tail clause is dropped only when every name in it is a declared
     parameter, an index family, a bound letter or a plain word; a statement
     about a variable, or about a symbol nobody declared, is algebra and is
     never dropped;
   - widening that would make two sums over *different* source sets the same
     term is refused (a flow balance would become a tautology);
   - a letter is read as a number (`\sum_t t x_t`) only next to an explicit
     operator and only when this row binds it.

4. **The header may state index letters.** `%@ letter i over=I` is read by M1b
   and ignored by the codec. It tells the script rules which letters are
   indices when no binder in the row says so; a caller feeds it from whatever
   it knows about the paper (the lab: its deterministic index reader).

5. **A mixed chain is a conjunction.** `a = b \le c` and `a \le b \ge c` split
   into consecutive pairs, each with its own comparator, as same-direction
   chains already did. The codec refused them before; nothing about them is
   ambiguous.

6. **A coefficient the term cannot index is read from the referent's
   position.** A canonical coefficient is a bare parameter name whose indices
   are implied (the referent's, or the one letter in scope per family).
   `t_{k-1} x_{i,k}`, `n_{p} z_{p,q}` with two letters of one family in scope
   and a fixed element `t_{0} y_{i,k}` have no such reading. The parameter as
   seen from the referent is still data: it becomes a derived parameter over
   the referent's shape (`t_km1_on_x`). This is exact only while every index
   of the coefficient is one of the referent's own; see point 15 for the two
   cases that are not (amended `rewrite-2026.11.2`).

7. **Piecewise terms are rewritten where, and only where, that is exact.**
   `|e|`, `max(e_1, e_2)`, `min(..)` and an extremum over a binder have no
   canonical spelling beyond the single-term `|c x|`.
   - In a constraint, alone on the convex side of one inequality, they are a
     conjunction: `|e| \le b` is `-b \le e \le b`, `max(e_1, e_2) \le b` is
     the mixed chain `e_1 \le b \ge e_2`, `\max_{i} e_i \le b` quantifies
     the inequality over `i`. An equation with an extremum, or the non-convex
     side, is refused.
   - In an objective that is minimised (or the mirror cases), the term is
     replaced by an explicit auxiliary variable with its defining
     inequalities (`u \ge e`, `u \ge -e`): the standard exact reformulation.
     The variable is a *derived variable* (`aux_<row>_<n>`, role `auxiliary`,
     `derived_variable` rewrite) and its rows follow the objective row under
     tags `<row>_aux<n>_<k>`. A symbolic weight is taken to be non-negative,
     and the variable's description says so. The model that results is
     equivalent to the paper's, not identical to it: it has variables and rows
     the paper does not write, each marked as derived.

8. **Cardinalities and index values are data.** `|S|` over an index family
   (or a labelled or indexed subset) is the derived parameter `card_S`; an
   index letter used as a number next to an explicit operator, in a row that
   binds it, is `val_T`.

9. **In an objective, a `\sum` reaches the terms that need it.** An objective
   is a number, so a term with a free index letter is summed; it is bound by
   the nearest preceding sum that binds that letter
   (`\sum_{i,k} |a_{ik}| + |d_{ik}|`). This is a reading of the notation and
   is recorded as widening.

10. **`distribute_param` no longer fires behind a sign or a factor** (issue
   lp2graph#67): `- M (1 - x)` became `- M - M x`. The structural reader handles those
   rows exactly.

11. **A case distinction of constants is data** (`rewrite-2026.11.1`). The
   rule `cases_groups` regroups `\begin{cases}` and brace-matrix blocks as
   `\casesof{value}{condition}...` before line breaks are dropped. The reader
   turns the block into one derived parameter `case_<row>_<n>` over the index
   letters its conditions name, when every branch value is free of variables
   and every condition tests index letters and declared data only (the node
   balance `= 1 if i = o, -1 if i = d, 0 otherwise`). A branch that holds a
   variable is a second constraint under another condition, and a condition
   in words (`0 if activity a is maintained`) defines what a variable means:
   both are left to the parser, which refuses them. (Since point 30 a
   branch that holds a variable is read with a 0/1 factor.)

12. **A family and a symbol may share a name.** Papers write the periods
   `\mathcal{T}` and the horizon `T`, the time index `t` and the times
   `t_{e,a}`. The canonical model keeps families and symbols in separate
   name spaces, so M1b now does too (`DocContext.families`): in a binder the
   name is the set, between bars its size, as a term the symbol. A letter that
   names a *subscripted* symbol still binds when written bare.

13. **Two restrictions of one set are never widened into one.** The older
   rule `restricted_set_widen` rewrote `\delta^{-}(v)` and `\delta^{+}(v)`
   both to `\delta` before the reader saw them, so the reader's guard
   (point 5) had nothing to compare and a flow balance came out as
   `\sum x - \sum x = 0`. The rule now declines when the same summand is
   summed over two restrictions of one base; the reader then keeps the sets
   apart as their own families (`delta_minus`, `delta_plus`). Found by
   scanning promoted models for cancelling sums (lab
   `scripts/checks/cancelling_sums_check.py`): the hole dated from
   `rewrite-2026.09`.

14. **A sign above a symbol is part of its name.** `overset_base` dropped
   whatever stood above a base, which read `\overset{\leftarrow}{S}` and a
   tilde written as U+02DC as the plain letter. It now drops only annotations
   (words, a brace, an equation reference, anything above a relation). Left
   arrows, dots and breves are accents with their own suffix (`S_lvec`,
   `v_dot`); a sign the table does not know stays in place, so the row is
   refused instead of renamed.

15. **A coefficient that departs from its declaration, or from the referent,
   is a recorded departure** (`rewrite-2026.11.2`; amends point 6).
   - *Written against its declaration*: `v` is declared over `R` and the row
     writes `\sum_{p \in P} v_p x_p`, or `M` is declared with three indices
     and written `M_{i,s}`. Until now such a row was refused by name. The row
     is the evidence at hand: when every index is a letter the row binds, the
     coefficient becomes the derived parameter `v_idx_P` over the families
     the row binds those letters over. A letter nothing binds (a label,
     `f_{L}`) is still refused.
   - *An index from outside the referent*: `d_{i,j} \cdot y` under
     `\forall i, j` with `i` and `j` of one family. The term has no place for
     the two indices and the derived parameter over the referent's shape
     cannot hold them. `2026.11.0` produced it all the same and called the
     row exact, which it is not. The reading is kept, as a departure.

   Both make the row a `row_widened` one and are spelled out in the derived
   parameter's description, so a consumer can drop exactly these rows. The
   same reading applies to a parameter that stands alone as a term. A
   *variable* written against its declaration is never re-declared: two
   variables of one letter would be two unconnected nodes of the model, which
   is a statement about the model and not about its data.

   Callers that audit or repair declarations must see the mismatch, not the
   repair: `normalize_latex(..., redeclare=False)` leaves such symbols as
   written (the lab's declaration rules read shapes off those uses).

16. **An objective stated several times is read from the first statement
   that can be read.** `min Z = Z_1 + d Z_2 = \sum c x + d \sum e y` states
   one objective twice; when the first statement names undeclared parts, the
   next one that holds a variable is taken (never a trailing value).

17. **One letter for two variables is read from the header, never invented**
   (`rewrite-2026.11.3`). Papers reuse a letter (`x_{i,j}` chooses an arc,
   `x_{f,t}` a departure time). A variable is never re-declared by the reader
   (point 15), so the header must say that there are two: next to `x` it
   declares `x_idx_<families>`, and a use of `x` whose written indices the
   row binds over exactly these families is read as that variable. The
   reading is exact, because the declaration is the caller's statement and
   the reader only tells the two apart. Whether two forms of a letter are two
   variables or one variable with an index left out is evidence the caller
   weighs (lab ADR-0026, rule R9); without the declared sibling the row is
   refused as before.

18. **A product set as one name is read as the product, when the name names
   nothing** (`rewrite-2026.12.0`, rule `glued_product`). Publisher markup can
   set two symbols in one `<mi>`: `\mathit{My}_{p}` for `M y_p`. Read as one
   name, the run is refused as undeclared, or worse, a symbol table declares
   it as a parameter, and then the row parses with its variable gone. The
   rule reads the run as `M \cdot y_{p}` when all of this holds: the run is
   not declared and not bound and is not the base of a declared label variant;
   it is no Greek letter; exactly one split gives a declared *scalar parameter*
   followed by a declared *variable* that is not called `p` (the spelling of a
   prime: `W'` is `Wp`); the run stands in the algebra of a row, outside
   scripts, sets and quantifier tails. The rule runs before the rules that make
   names (Greek commands, primes, accents). Two parameters, a shaped parameter or two variables
   set together are left for the parser to refuse. Found by solving a
   translated model against the worked example of its paper (lab ADR-0029).

19. **A running sum is stated, not widened** (`rewrite-2026.12.1`, ADR-0019).
   A sum whose range ends or starts at another index of the row
   (`\sum_{q = 1}^{s}`, `\sum_{q = t + 1}^{T}`, `\sum_{q \le s}`) is written as
   a restricted sum, `\sum_{q \in \mathcal{S}, q \leq s}`, when the other index
   is an index letter over the same family. Before, it was taken over the
   whole family: a widening that changed every instance.

20. **The binder says what a sum runs over** (`rewrite-2026.12.2`, issue 68).
   The canonical model has no shadowing: a summed letter that carries the
   name of a quantified index *is* that index, and its sum then repeats one
   summand (`|S|` times `D_q`). Nothing refused such a row and nothing logged
   it. A printed row that names a letter both in a binder and in its tail is
   therefore read from the binder first, and the row settles each sum once
   its quantifiers are known (`_settle_binders`):

   - *Roles.* Before a "such that" (`:`, `\mid`, a bar that nothing closes)
     a binder names the letters it sums over; after it stands a condition. A
     letter that only the condition names is no letter of the sum when the
     row binds it or the summand does not use it (`\sum_{k \in K : j \in
     N_{k}}` under `\forall j` runs over `k`).
   - *Groups.* Letters that a tuple names together form one group
     (`(i, j) \in A`, and `i, j : (i, j) \in A`); every other letter is a
     group of its own, as it would be under a sum of its own
     (`\sum_{k \in K, a \in A}` is `\sum_{k \in K} \sum_{a \in A}`).
   - *The index of the row inside a group.* Where a group holds a letter the
     row does not bind, a letter of it that the row does bind is the index
     of the row: `\sum_{(i, j) \in A}` under `\forall j` runs over `i`. A row
     without a tail binds its free letters implicitly, and the same holds
     for a letter it uses outside the sum.
   - *The range of a summed letter.* Where the tail names every letter of a
     group, the sum has nothing else to run over and the letters are its
     own. A letter the row does not use outside its sums loses its
     quantifier: the tail only stated its range. A restriction the tail
     states between that letter and an index of the row moves into the sum
     (ADR-0019).
   - *A letter used twice.* A letter the row does use outside the sum keeps
     its quantifier, and the letter of the sum gets a name of its own (`i`
     becomes `ip`, or the next free name). This reading is exact; the others
     are recorded as widening.

   Further readings changed with it. Consecutive sums are no longer joined into
   one binder (`sum_merge`) when a binder other than the last states a
   condition: joined by a comma, the next binder read as part of that
   condition. The reader reads such sums nested, and an inner condition may
   name a letter of an outer sum. A chain in a binder (`i \le j \le n`) sums
   over the letter in the middle, restricted relative to the outer one;
   before, the first letter was bound. A set-builder clause in a tail
   (`\{ j \in N \mid j \neq o \}`) quantifies its letter; before, it was
   dropped as a condition and the letter stayed summed. A letter of a sum
   that follows a factor directly and precedes the comma of the tail
   (`q_{f, l} l, f \in F`) is a factor, the value of the index; an index
   letter next to a symbol is read as a value when the symbol carries that
   letter already. The codec refuses a binder letter that the row
   quantifies, so the ambiguous spelling cannot come back.

21. **A letter a row leaves free is bound over the family of its slots**
    (`rewrite-2026.12.3`, `free_letter_bound`). A printed row may use an
    index letter that neither its tail nor a sum binds: `d_{f, n, w} \le T
    \forall f \in F, n \in N` says nothing about `w`. Such a row parses, and
    its typed graph is intact, because every slot records its family. A model
    grounded from it is not: the grounder cannot say which elements `w` stands
    for and leaves the row out without a word, and inside a sum it sums over
    the letter, which the print does not say. Before, only a row without any
    tail got its quantifiers (`implicit_quantifier`), and only when every
    free letter had one family. The new rule runs after it and takes the rest:
    a tail that names some letters and not others, and a letter whose slots
    declare two families.

    - *What counts as a letter.* A name the header states as an index letter
      (`%@ letter w over=W`) or a binder of the document binds. A name that
      stands for one element is no letter: a declared parameter (`x_{i, n}`),
      the name of a family (`a_{k, S + 1}`, the last station), a name known
      only from index arithmetic (`d_{j, m + 1}`).
    - *The family.* The one the slots of the row declare for the letter.
      Where they declare two, the family the document itself states for the
      letter decides if it is one of them. A letter that stays undecided
      stays free.
    - *A coefficient keeps a letter free.* The canonical model keeps no
      indices on a coefficient: `c_{k} \cdot x_{w, i}` is read through the one
      index of the row that ranges over the family of `k`. A letter that
      would be a second index over the family of a subscripted coefficient
      is not bound, because the row would no longer parse.
    - *A letter a sum runs over stays with the sum.* The canonical model
      stores the families of a binder and not its letters, and pairs each
      family with the first free letter of that family in the summand
      (ADR-0016). In `\sum_{g \in F} y_{h, n}` the sum therefore runs over
      `h`. A quantifier for `h` would take the letter from the sum and leave
      a factor, the class of point 20. The first version of the rule did
      that in two rows of one paper; the lab's scan for such sums refused
      the corpus.
    - *No evidence for declarations.* The family comes from the declared
      shapes, so the quantifier says nothing about them. A caller that
      repairs declarations (`normalize_latex(redeclare=False)`) reads the
      binders of the normalized rows as evidence for shapes, and gets the
      row as printed. With the rule on in that mode, the lab's declaration
      rules took the new quantifiers for statements of the papers and
      moved families in a dozen symbol tables.
    - *Recorded.* The print states no range for the letter, so the row is
      stated for all elements where the paper may have meant some. Each
      firing is a rewrite of its own with the row before and after, and a
      caller counts it with the widenings.

    The rule cannot tell an index from a label that carries the name of an
    index letter (`t^{d}` for a departure time in a document that also sums
    over depots `d`). The symbol table decides that before a row is read, and
    a row misread there is completed in its misreading.

    Two readings changed with it. A spaced label word (`m i n`: MathML spaces
    the letters of a word) is a label even when `m`, `i` and `n` are index
    letters of the document; before, it was split into three indices. The
    implicit quantifier leaves a row with a tail of memberships (`x_{i, k}
    \le u, i \in I`) to the new rule: its `\qquad \forall` after such a tail
    turned the tail into algebra, and the row was lost.

22. **A restriction that widening would turn into another statement is kept
    as a 0/1 factor** (`rewrite-2026.12.4`). Point 3 widens a binder over a
    restricted, scripted or combined set, a tuple or a tail condition to the
    base families, and records it. For a sum over variables that is not an
    approximation but another row: `v_{h} \le \sum_{g \in G_{h}} u_{g}` read
    over all of `G` counts the gates of every hub, and a cover row read over
    the whole family can be met by an element the paper leaves out. In rule
    mining by competition (lab ADR-0035: an independent translator competes
    with the rules row by row) a model wrote such rows with an indicator
    parameter, and a reading of the disagreements found the model right.

    - *Sums over variables.* The binder runs over the base families, and every
      term of the summand gets the factor `in_<S>`, a derived parameter equal
      to 1 exactly where the summed letters are in the printed set:
      `\sum_{g \in G} in\_G_{g,h} \cdot u_{g}`. The factor is indexed by the
      letters the restriction binds and by every other index letter it names
      (`h`), and spelled from the rest of the restriction (sets, labels,
      relations: `in_G_cap_G_open`, `in_L` for a tuple set `(g, e) \in L`), so
      the same restriction is the same parameter in every row. A data
      condition dropped from a binder that has no "such that" is kept the same
      way. `restricted_set_widen` still widens such a binder, but keeps the
      printed set in a marker (`G\keptset{G_{h}}`) that only the structural
      reader reads; the marker is dropped after the last rule, and the
      document context (which letters the body binds, over which family) is
      built from the text without markers. A row the reader cannot narrow
      therefore reads exactly as before, and its provenance is unchanged. On
      a narrowed row `restricted_set_widen` is still recorded; the derived
      parameter (`:: derived: 1 where ...`) says the widening was undone. A
      "such that" binder (`f : g \in A_{f}`) is read as before (point 29
      extends the rule to it).
    - *When there is no factor.* A sum over data only (a cardinality written
      as a sum), a range or an enumerated set, and every restriction whose
      factor would state something else than the print. The reading of every
      changed row of the lab corpus against its print (see below) turned the
      first version's misreadings into these refusals:
      - a union (`G \cup G_{0}`): the base family is one operand, so a factor
        over it drops the elements of the other (two parts of one family have
        a factor since point 41);
      - an intersection with a whole family (`G \cap G_{h}`): an operand was
        widened before the reader saw it, so the printed set is not known;
      - a base family other than the one the variable's slot declares
        (`\sum_{g \in K_{h}} u_{g}` with `u` over `G`; since point 29 only
        where the header does not state that `g` ranges over `G`);
      - a set name that has swallowed a letter of the row (`S_l` under
        `\forall l`);
      - a factor that, re-indexed at its variable (the coefficient rule of
        points 6 and 15), would lose a letter the set depends on;
      - a factor multiplied with a coefficient into one derived parameter when
        that product cannot say at which index the coefficient is read
        (`in_L * c` over `(G, G)`): two rows would share one parameter with two
        meanings;
      - a letter with no single family, a name that is a symbol or a set and a
        letter at once (`s_{e} = s`), a family the header does not declare,
        an index the term cannot be read through, a summand that already
        carries a factor, a factor name another shape already holds.
      The row is then read again without factors (the reader's state of
      before the attempt restored), widened and recorded.
    - *Quantifiers are not narrowed.* The first version also read a
      quantifier over a labelled subset (`\forall g \in G_{open}`) as the base
      family with a where-clause `in_G_open_{g} = 1`. A second reading of the
      row undid it and took the letter's family from elsewhere; no row of the
      lab corpus kept such a clause. The path was removed: a restricted
      quantifier is widened and recorded as before.
    - *Off with `redeclare=False`.* A caller that audits or repairs
      declarations reads the rows as printed. With factors in that mode the
      lab's declaration repair read the narrowed rows as evidence and moved
      the shapes of a few parameters (one family came out named after a
      letter): the same lesson as point 21.
    - *Data, not invention.* The factor's values are fixed by the printed
      set; its declaration says which (`:: derived: 1 where g \in G_{h}, else
      0`). A solver model needs them as data, as it needs the set.

23. **A primed letter is a letter** (`rewrite-2026.12.4`). Primes are spelled
    as a trailing `p` (`prime_ident`: `t' -> tp`; the lab folds them the same
    way before it normalizes), so `y_{h h'}` arrives as `y_{h hp}`. A glued
    `pp` (`p'`) was read as the two bound letters `p, p` (`y_{p,p,p}`), and a
    lone `ip` (`i'`) as a label. `DocContext` now binds the primed spellings
    (`pp`, `ppp`) of an index letter that the body writes over the family of
    their stem, unless the spelling is declared or bound already. `ip` with
    both `i` and `p` bound stays the two letters `i, p`. The lab's critic
    sample had three rows of one paper read wrongly this way.

    *Measured (lab corpus, exhaustive declarations and promotion before and
    after, every changed row read against its print, 2026-12-09):*
    - *Yield.* 2,917 of 6,284 candidate rows (46.4 %) before, 2,925
      (46.5 %) after, 193 of 228 papers promoted in both. Point 23 gains 6
      rows and loses none; point 22 gains 3 and loses 1 (the old reading had
      made an index of a label).
    - *Rows read.* 207 rows differ (197 read differently, 9 gained, 1 lost);
      all were read against the print: 200 better, 3 the same (spelling), 4
      worse. The four: two gained rows (point 23) where the print rebinds an
      outer letter in an inner sum with an order condition on its primed
      partner, and the reader sums over a letter the summand does not carry;
      one row whose factor follows a declaration the lab's repair had got
      wrong; one row whose two printed-identical sums now read over two
      families (the family name is garbled in both readings).
    - *First version.* Without the refusals of point 22 the change gained 15
      rows and lost 4 (46.6 %), and the reading of its 336 changed rows found
      34 of 295 factor rows worse and several rows changed by the marker
      alone (an index order swapped, a quantifier family replaced, a tuple
      binder left unsplit). Each refusal above answers one of these classes;
      a corpus run after each step confirmed it.
    - *Competition* (lab ADR-0035; the 13 open papers, majority of three runs
      of a frontier model; shape = sideless typed star, index =
      slot-order-invariant index structure): before 69 of 121 and 63 of 111,
      after 74 of 123 and 68 of 113 with both points and the lab's
      arity rule (lab ADR-0026, R1 arity). Point 22 alone: 73 of 121 and 64 of 111; the
      three rows that now disagree keep a printed subset the model widened.
      Point 23 alone: 70 of 123 and 67 of 113.

24. **A product with a binary variable is a variable**
    (`rewrite-2026.12.5`). Point 7 rewrites a piecewise term where that is
    exact. A product `x_{i} y_{i}` with `x` binary is of the same kind: it is
    linear in one more variable, `p = x y`, and the rows that say so are exact.

    - *The rows.* For a binary `y`: `p \le x`, `p \le y`, `p \ge x + y - 1`.
      For any other `y`, bounded by `U` in absolute value: `-U x \le p \le
      U x` and `y - U (1 - x) \le p \le y + U (1 - x)` (with `y \ge 0` the
      lower two are `p \ge 0` and `p \le y`). `p` is a derived variable
      `prod_x_x_y` over the letters of both factors, `U` a derived big-M
      parameter `bound_y`; the defining rows (tags `_prod1`, `_prod2`, ...)
      follow the row that introduces `p`. `x x` is `x`. The same product in
      another row is the same variable, defined once.
    - *Refused.* A product without a binary factor; a factor written with
      another number of indices than it is declared with (`t a_{i}` for a
      symbol `ta`); one letter over two families.
    - *Counted by the caller.* The defining rows are not printed. They carry
      tags of their own, so that a caller counts printed rows only.
    - *Off with `redeclare=False`*, for the reason of point 21.

25. **A name the header records as a run is one name** (`recorded_run`).
    Papers write `t d_{i}` or `T C` for one symbol and the extraction keeps
    the letters apart. The rows cannot tell a run from a product; the paper
    can (its notation table, the sentence that defines the symbol). A line
    `%@ run td` in the header states it, and the rule joins the letters
    wherever they are printed one by one, in scripts too. The same holds for
    an element named by the small letters of its set (`b s \in B S`): one
    index letter, no pair of indices.

26. **A symbol in front of a bracket is called, not multiplied.** `f
    \left(x_{i}\right)` with one symbol inside is a function of that symbol.
    The first reader took it as the product `f x_{i}` when both were
    declared.

    - *Refused*: a function of one variable or of one parameter, and a
      function word (`sgn`, `sin`, `log`; before, `sgn` was read as a factor).
    - *Read as an index*: a call with index letters (`x_{i} \left(t\right)`
      is `x_{i,t}`), a list of them, and a number: `x_{i} \left(1\right)` is
      the element 1 when the declared shape has a place for it. A number that
      has no place is refused, never a factor.
    - *A product as before*: a bracket that holds more than one symbol (`M
      \left(1 - x\right)`, `c_{i} \left(y_{i} + z\right)`).

27. **Lists, ranges and quantifiers are read as they are printed.** The rules
    of the module `binder_print` bring the spellings of publishers to the one
    the grammar knows, before any other rule sees the row:

    - three dots typed one by one, a range without its commas (`i = 1 \ldots
      n`), a tail in parentheses behind the relation (`(i = 1, \ldots, n)`),
      `for all` in words, a spaced `a n d` (`spaced_dots`, `bare_range`,
      `tail_group`, `forall_words`, `and_word`);
    - a prime or a script set apart from its letter, a letter with a sign
      (`t^{+}` in a slot) or with a subscript of its own (`r_{1}`), which is
      one letter where the row binds it as such (`prime_gap`, `script_gap`,
      `signed_letter`, `indexed_letter`);
    - a binder on two lines, in a matrix or in braces (`stacked_binder`,
      `stacked_binder_lines`, `braced_binder`);
    - tuples: a pair of pairs, a semicolon between the members, an arc written
      with an arrow, a tuple over a power of one set (`nested_tuple`,
      `tuple_semicolon`, `arc_tuple`, `power_tuple`);
    - two letters in order in front of their set (`k < i \in I`) and a
      membership in an interval (`chain_membership`, `interval_membership`);
    - letters written as a set, `\{i, k\} \subseteq I` (`letter_set`): a set
      holds different elements, so the row gets `i \neq k`.

    A tail without `\forall` is a list of memberships and comparisons behind
    the comma that ends the algebra. Its set names are no letters of the row.
    A comma between two terms of one side is refused by the codec: `x \le a ,
    - x \le b` holds two relations, and was read as one with the term `a -
    x`. A value with an alternative (`= 0 or 1`) states a domain and is
    refused; it was read as `= 0`.

28. **What a script says is an index, a label or an element.**

    - *Two letters without a comma* are a pair of indices when each is bound
      in the document or stands alone in a slot of the same row (`x_{ij}`
      next to `y_{i} - u_{j}`); otherwise they are a label.
    - *A label word* (`min`, `max`; new in the lexicon: `up`, `dn`) and a
      letter that nothing binds and that never shares a slot with an index
      letter name another symbol.
    - *A capital* in a slot (`x_{i, N}`) is one element, the last.
    - *A mapped index* (`y_{o_{j}}`) is read through its table when `o` is
      data. An index that is a decision (`y_{x_{i}}` with a variable `x`) is
      refused by the validator: which row is meant is decided by the model.
    - *A set that depends on an index* and is no family of the slots (`k \in
      \Phi_{i}`, the neighbours of `i`, with `k` stated over `I`) is a part
      of the family its letter is stated over. Two exceptions, both
      found by reading rows: the set of the letter's own name (`s \in S_{a}`)
      is a family by itself, and two sets over which one summand is summed
      (arcs into a node, arcs out of it) stay apart, or their sums would
      cancel.
    - *Two names side by side* in a restriction are no condition the reader
      understands; no factor is written from them, and the set is widened.

29. **What stands behind the "such that" of a sum is a condition** (extends
    points 20 and 22). `\sum_{k \in K : j \in N_{k}}`, `\sum_{j : (i, j) \in
    A}` and `\sum_{i \in I : c_{i} = r_{k}}` were read over the whole family.

    - The letters in front of the sign are summed. Any other letter behind it
      is an index of the row (in an objective, which binds nothing, it is
      summed as well).
    - A sum over variables keeps the condition as a 0/1 factor, as in point
      22: a membership (`in_N`), a relation of data (`in_c_eq_r`), a bound on
      the letter itself (`in_ge_H_plus_1`). The factor lists its letters in
      the order they are printed, so that the arcs out of `i` and into `i` are
      two factors over one parameter.
    - A sum may keep several restrictions; they are one factor
      (`in_I_x_in_J`). A range with a condition (`k = 1, k \neq i`) keeps the
      condition as a restriction of the sum (ADR-0019).
    - A set of another name than the family of the slot (`\sum_{g \in K_{h}}
      u_{g}`, `u` over `G`) is kept as a factor over `G` when the header
      states that `g` ranges over `G`. Point 22 refused it always, because
      without that statement the factor would range over other elements.
    - An undeclared name in a condition behind a printed `\forall` or in a
      binder is data. A declared variable there is refused. Without a printed
      `\forall` nothing is assumed.

30. **Data that is not printed as one symbol is one derived parameter**
    (extends point 11).

    - *Rounding and extrema of data.* `\lceil d_{i} / H \rceil`, `\max
      \{a_{i}, H\}` and an absolute value without a variable are numbers the
      data fixes: `rounded_up_`, `rounded_down_`, `max_`, `min_`, `abs_` with
      the name of the row, over the letters the expression leaves free. A
      variable inside a rounding is refused; one inside an extremum is read
      by point 7 or refused.
    - *Case distinctions with variables.* A branch that holds a variable is
      multiplied with a derived 0/1 parameter that is 1 exactly where the
      condition of the branch holds (`case_<row>_<k>_is_<n>`); the branches
      are summed. Before, only distinctions of constants were read. A
      distinction without an "otherwise" is recorded as widened: where no
      condition holds, the print states nothing and the row does.
    - *What a condition may say.* It tests index letters and declared data.
      A condition in words, on a variable, or on a letter the row does not
      bind refuses the row.
    - *A factor above and below the bar* cancels (`(H - n) / H` times `y` is
      `y - n/H y`); a single denominator divides every term of the numerator.

31. **A number behind a symbol without an operator is refused** (`2 x` is
    read, `x 2` is not): it is a script or a footnote the extraction set on
    the line as often as a factor.

32. **A script is read from the inside out, and a label that is recorded is
    a label** (extends points 5 and 28). Points 32 to 38 (`rewrite-2026.12.6`)
    come from reading accepted rows against their print.

    - *A script inside a script* is read first: `y_{v_{i}^{t}}` is `y` at the
      element that the table `v` names for `i` and `t`.
    - *An index letter and an offset in brackets* (`x_{i (t + 1)}`) are two
      indices. Only a declared function, or a letter that is also written with
      a plain letter in brackets (`k (s)`), takes the bracket as its argument.
    - *A letter and a digit* (`x_{i 1}`) are two indices where the declared
      shape has a place for both, otherwise a label as before.
    - *A word is a word* although each of its letters is an index somewhere:
      three letters or more set as text (`\phi^{\text{pri}}`), a longer run
      that repeats a letter, and the words of the label lexicon.
    - *`%@ label NAME`* in a header states that the script letter of `NAME`
      belongs to the name (`t_a`, `t_d`: arrival, departure), also where the
      document uses the same letter as an index. Which letters are labels is
      a question about the whole document; the caller answers it, the reader
      only applies the answer.

33. **A named pair is one letter** (`\sum_{a = (i, j) \in A}`). What a term
    is summed over depends on what the term names: `a` alone, the sum runs
    over `a`; the ends alone, over the pairs in `A`; `a` and an end, over both
    under a 0/1 factor "`a` starts at `i`". An end that the row binds is a
    restriction of `a` (the arcs out of node `i`). In a tail, the ends are
    quantified only if the row uses them. Before, each term was summed over
    the arc and both ends, which counts it once for every pair of nodes.

34. **A binder may state something about other letters than its own.**

    - A restriction may name the letter of a sum around it
      (`\sum_{t} \sum_{i \in I_{t}}`), and the restriction of the outer one of
      two nested sums is kept like that of the inner one; so is the upper limit
      of the inner one (`\sum_{i \in I} \sum_{s = 1}^{t}`).
    - A membership of an index of the row, in a set that depends on the summed
      letter (`\sum_{k \in I, i \in I_{k}}` for every `i`), is a condition on
      `k` and binds nothing.
    - An equation (`\sum_{j \in J, i = o_{j}}`) fixes a letter. It is kept as a
      0/1 factor or the row is refused: a sum over every `i` would be another
      statement.
    - A union, or alternatives, of two accents of one name
      (`\bar{N} \cup \underline{N}`) is widened to the family `N`, never to
      one of the two. An intersection of two restricted sets is kept.
    - A set under the name of another family (`\sum_{a \in C^{+}}`, the arcs of
      a cycle) holds elements of the family its letter is stated over.

35. **A capital in the place of an index names one element** (`a_{1, L}`, the
    last station; `x_{i, D}`, the depot) unless the header or a binder of the
    document states it as an index letter (`q_{C}` for a cycle `C`). Before, a
    row without quantifiers was stated for every element of the family.

36. **`%@ label t^a` records a label above the indices only** (extends point
    32): `t_{d}^{a}` is `t_a` at `d`, while `t_{a}` in the same document stays
    `t` at the index `a`.

37. **What is printed in front of a set decides over the place of a letter.**

    - A letter and its neighbour (`k, k - 1 \in S`) both lie in the set, and so
      do the letters of a list (`k, s \in \bar{S}`), also where the declared
      shape has another part of the set in the place of one of them.
    - A symbol printed with another number of indices than it is declared with
      says nothing about the families of its letters. Such a row is refused
      anyway; its letters used to take the families of the wrong places, which
      a caller that repairs declarations from the rows would then record.

38. **A set that the row quantifies is an element of the row.** In
    `\sum_{a \in C^{+}} x_{a} - \sum_{a \in C^{-}} x_{a} = T q_{C}` for all
    `C \in \mathcal{C}` the arcs `a` do not range over the cycles. The sum runs
    over the family of `a`, and a 0/1 factor indexed by `a` and `C` says which
    arcs belong to `C`; the same holds for a clique (`\sum_{a \in C} x_{a}
    \leq 1`). Before, `a` was bound over the family of the cycles, or the factor
    did not name `C`. Printed in calligraphic letters the name is the family,
    also next to a letter of the same name. Where the family of the quantified
    set is not known (pairs of sets `(U, V) \in O`) the row is refused: it used to
    be read with two fixed sets, its quantifier gone without a record.

    - The indices of a symbol stay in the printed order. The reader sorted them
      into the declared order where the families of the letters allowed it; in
      the lab corpus that changed nine rows of four papers, each against its
      print, and no row needs it.
    - An index letter of several characters (`\mathit{od} \in \mathcal{OD}`)
      gives its set to the rows like any other letter, so a restriction by it
      (`P_{od}`) is kept. In a row that binds each of its letters and not the
      word (`\sum_{o, d} q_{od}`) it stays a pair of indices.
    - What stands in the place of an index and is bound nowhere names one
      element: a capital (point 35), a word of three or more small letters
      (`q_{\mathit{bus}, i}`; Greek names are letters) and a multiple of a
      capital (`x_{k, 2 N}`, the last of `2N` places). The row used to be stated
      for every element of the family. A multiple of a small letter
      (`x_{2 i}`) is refused.
    - A word that opens a clause of a tail (`for i \in I`, `for all`, `each`)
      is no index, and a name with a label in front of the first letter of a
      tail (`b_{ij} w_{\max}, i, j \in S`) is a factor of the algebra, not a
      member of the list.
    - In a row without a tail only the letters that index its symbols are in
      scope for a 0/1 factor. A letter that nothing but the binder of a sum names
      (`g \in G_{k}` in an objective that has no `k` elsewhere) has no value there:
      the factor would hold a free index, the row is read as printed instead.
    - Letters listed in front of one set are all elements of it where the row
      uses them in the same place of one symbol (`a_{i, k} \leq a_{j, k}`,
      `i, j \in O`) or where one is the primed or accented version of the
      other (`k, \bar{k} \in E`). The comma may also end another quantifier
      (`\forall d, m \in M`: every day, every machine), so without such
      evidence only the letter in front of the sign takes the set. A letter that
      the set itself names (`i, j \in N_{i}`) is no element of it. A set of pairs
      printed without its brackets (`u, v \in A`) looks the same to a reader of
      one row; the rule fires on it only if the row also swaps the two letters.
    - A number next to an index letter (`b_{m 2}`, the second cost of `m`) is the
      element 2 where the shape has a place for it and the label of `b_2` where
      the header declares that name. It used to become the label `b_m2`, which
      hides the index and states the row once for all `m`.
    - `mod` is an operation, no factor. A set or a range whose bounds or
      condition hold a decision (`t \in [y_{i}, y_{i} + n)`) is refused.
    - A relation between two index letters is kept behind the word "and", at the
      end of the sentence (`i < k.`) and where a symbol with indices has the name
      of one of them (`m \neq t`).
    - The product of a kept restriction and a coefficient names the indices the
      coefficient is read at (`in_A_ij_x_c_ij`), so that `c_{i, j}` and `c_{j, i}`
      under one set do not become one parameter. Before, such a sum lost its
      restriction: the costs of the arcs in an objective were summed over every
      pair of nodes, on record.
    - A summand behind a sum belongs to it when it carries every letter of the
      sum, holds no sum itself and the row does not quantify those letters
      (`\sum_{i} T_{i} z_{i} + x_{i}`): nothing else says what `i` is. It used
      to stay outside, its letter bound by nothing.
    - Numbered letters with dots between them are written out
      (`\sum_{i_{1}, \ldots, i_{4}}` sums over four letters; the first and the
      last were bound). Dots between letters that carry no numbers are refused.
    - A primed letter may carry a number (`n_{1}, n_{1}^{'}`). The quantifier
      and the index used to spell it in two ways, so it was bound by nothing.
    - The variable that stands for a product (point 24) takes the letters of its
      factors, and a letter the row leaves free is bound for it as for any other
      symbol (`x_{k, i} x_{k, j} = 0` holds for every `k`, `i` and `j`). Such a row
      used to have no instance in a grounded model.
    - A letter that shares its name with a symbol that has indices (`c` next to
      `c_{f}`) is the letter wherever it stands alone in a slot, and is bound
      like one.
    - The name of a Greek letter is not split into index letters: `e_{n}^{\mu}`
      has one index and a label, also in a document with the letters `m` and `u`.

39. **An index that a row binds never ends up in the name of a symbol**
    (`rewrite-2026.12.7`, extends points 5 and 32). A name with an index in it
    states the row once for all values of the index. The rows it happened in
    read as canonical and looked sound: nothing refused them.

    - *An index next to a label in one script* (`u_{i}^{m, z}` for all `m`): the
      index joins the subscript (`u_z_{i, m}`) and the label the name. Before,
      a script with one label in it was a label as a whole (`u_m_z`). A run of
      letters counts as indices here only where the row binds each of them:
      next to a number, `m o x` is a word.
    - *A letter and its primed form* (`a_{jj'}`) are two indices where the row
      binds both, and so is every letter of a run that holds such a pair.
    - *A binder binds something.* Where the row binds a letter and uses it
      nowhere but inside a run (`\sum_{j} p_{ij} = 1`), the run is no word. Its
      capitals are a label (`B_{Qjk}` is `B_Q_{j, k}`), its small letters
      indices. One small letter may be unknown to the document: an index the
      row leaves free, or a label where the row prints the same symbol with
      another letter in that place (`v_{gj}` next to `v_{hj}`). With two
      unknown small letters, or a letter that repeats, the run stays a word.
    - *No index stands twice on one symbol.* `G_{i, n}^{in}` is what goes in, not
      `G` at `i, n, i, n`. The same holds where the row binds the letter below
      and not the rest of the run (`A_{p, q}^{pz}`), and then for the same run on
      every symbol of the row.
    - *Where a symbol carries words, a letter is a label.* `L^{max, m}` in a
      document that prints `L^{max, lo}` has a label `m`, although the document
      has an index `m`. Not so where the row binds the letter or states
      something about it (`m = lo`): then the words are its values.

40. **A set without an index of the row is the set and a relation.**
    `k' \in K \setminus \{k\}` is `k' \in K, k' \neq k` where the row binds
    `k`, in a sum and in a quantifier. The canonical model states that exactly.
    Before, the set was widened to `K`: the sum counted the element it leaves
    out, and `\forall i \in I, j \in I \setminus \{i\}` stated the row for
    `i = j` as well.

    - An element that no quantifier binds (a depot `o`, the first station) is
      no index. Such a set stays a restriction, stated as a 0/1 factor in a sum.
    - After a list (`i, j \in N \setminus \{k\}`) the exception belongs to both
      letters; such a binder is left as it was.
    - `\left| \right.` is a "such that" whose bar the extraction left open. The
      conditions behind it (`K \left| \right. k' \neq k`, `v > u`) are read.

41. **More restrictions are kept as a factor** (`rewrite-2026.12.8`, extends
    point 22). A sum over variables whose set has no factor is read over the
    whole family, so it says more than its print. Three cases have one now:

    - *A script set letter by letter.* `\mathcal{G}^{l o}` is the part `lo`,
      and `\mathcal{G}_{h m}` depends on `h` and `m` where the row uses both.
      With one letter the row uses and one it does not, nothing is decided.
    - *A union of parts of one family.* Every element of `G^{up} \cup G^{dn}` is
      in `G`, so the factor over `G` is exact. A union with the whole family,
      with listed elements or with another family still has none: its elements
      may lie outside the family the sum runs over.
    - *A letter the document knows as a symbol.* In `v_{k} = \sum_{g \in G_{k}}
      u_{g}` the row defines `v` for each `k`, so the factor has the index `k`.
      Before, `k` became a word of its name (`in_G_k`), the same set for every
      `k`. Where the letter stands in the set only, it stays a label; so does
      a symbol without indices, unless every variable of the sum carries it (no
      rule quantifies a row over a value, and the row would be lost).

**Measured on the lab corpus (2026-12-22).** With points 24 to 31 frozen
(`rewrite-2026.12.5`) and the lab's declaration rules, 3,485 of 6,284 candidate
rows are canonical (55.5 %), against 2,925 (46.5 %) with `rewrite-2026.12.4`. The
papers were split into two halves before the rules were written (lab ADR-0036):
the half they were written on gained 10.0 points, the half that was only counted
7.8. Points 32 to 38 correct readings that samples of accepted rows, read
against their print, showed to be wrong. With them, and with the lab's
correction of wrongly declared kinds, 3,582 rows are canonical (57.0 %; 3,520 or
56.0 % without the rows that need a linearized product). In the last sample,
drawn before the last corrections, 7 of 150 rows state something else than
their print (95 % interval 2 to 9 %).

## Consequences

- Rule table `rewrite-2026.12.8` (80 rules: points 39 to 41, `2026.12.7` without 41; `2026.12.6` had 79, points 24 to 38; `2026.12.5` had 76, points 24 to 31; `2026.12.4` had 56 with two readings changed, points 22 and 23; `2026.12.3` had 56, `2026.12.2` had 55, `2026.11.3` had 54, `2026.11.0` had 52). On the lab corpus the rows that
  parse with their header rose from 9 % to 37 % with the lab's deterministic
  declarations (lab ADR-0026); the reader alone accounts for the first step,
  9 % to 18 %.
- A canonical document is a fixed point: the structural rules compare a row's
  spelling with the emitter's free choices removed and leave an equal row
  alone, and a document that already declares a derived parameter reuses it.
- Derived parameters appear in a model's parameter list. A consumer that counts
  or clusters parameters sees them; their description starts with `derived:`.
- Widened rows are weaker statements than their source, by construction of the
  guard never stronger in a way that merges terms. Whether a widened row counts
  as canonical for a given analysis is the caller's decision; the rewrite log
  carries what it needs to tell them apart.
- Label words (`min`, `max`, `arr`, ...) are a frozen lexicon inside the rule
  resource: with index letters declared in the header, `h_{min}` must not
  split into `m`, `i`, `n`.
