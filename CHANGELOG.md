# Changelog

All notable changes to this project will be documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed

- **An index no longer ends up in the name of a symbol** (rule set
  `rewrite-2026.12.7`, ADR-0018 point 39). `u_{i}^{m, z}` with an index `m` and a
  label `z` is `u_z_{i, m}` (it was `u_m_z_{i}`: the row then said the same
  thing for every `m`), `a_{jj'}` has two indices, `B_{Qjk}` next to a sum over
  `j` is `B_Q_{j, k}`, and `G_{i, n}^{in}` is a label again.
- **A sum keeps the element it leaves out** (ADR-0018 point 40, new rule
  `excluded_element`). `\sum_{k' \in K \setminus \{k\}}` is read as
  `\sum_{k' \in K, k' \neq k}`; it was widened to the whole set. The same holds
  for a quantifier (`j \in I \setminus \{i\}`) and for conditions behind an open
  bar (`\left| \right.`).
- **Restrictions that were widened are kept** (`rewrite-2026.12.8`, ADR-0018
  point 41): `\mathcal{G}^{l o}` and `\mathcal{G}_{h m}` (scripts set letter by
  letter), a union of two parts of one family (`G^{up} \cup G^{dn}`), and a set
  that depends on the symbol its row defines (`v_{k} = \sum_{g \in G_{k}} u_{g}`).

## [0.8.0] - 2026-12-22

### Changed

- **CLI errors are one-line messages with meaningful exit codes** (ADR-0020).
  A missing file, a malformed `--card`, `--view ground` without sizes, a
  non-canonical `.tex` to `parse`, a missing optional extra or an unwritable
  `--output` used to end in a Python traceback with exit 1. Exit codes are now
  `0` done · `1` input rejected / not solved · `2` usage · `3` precondition
  missing (nothing written); `--debug` shows the traceback. **`solve` now exits
  1 when no solution was found** (it exited 0 on an infeasible model).
  New `--version`; `convert` routes through `mp2graph.formats` (ADR-0012).
- **Readings that were wrong are refused or corrected** (rule set
  `rewrite-2026.12.6`, ADR-0018 points 24 to 38). A function of one symbol
  (`f(x)`), a function word (`sgn`), a number in brackets behind a symbol
  (`x_{i}(1)`: the element 1 where the shape has a place for it), two
  relations separated by a comma, `= 0 or 1`, and a number next to a symbol
  without an operator are no products or sums any more. The validator refuses
  an index that is a decision (`y_{x_{i}}` with a variable `x`). A set that
  depends on an index (`k \in \Phi_{i}`) is read over the family its letter is
  stated over; two sets of one letter (arcs in, arcs out) stay apart.
  A sum over a named pair (`a = (i, j) \in A`) runs over what each term
  names, not over the pair and both of its ends; the restriction of the outer
  one of two nested sums and the upper limit of the inner one are no longer
  dropped; a letter that an equation in the
  binder fixes is not summed over its whole family. A capital in the place of an
  index (`a_{1, L}`, the last station) names one element: the row is not stated
  for every element of the family any more, unless the header or a binder makes
  the capital an index letter; the same holds for a word (`q_{\mathit{bus}, i}`)
  and for a multiple of a capital (`x_{k, 2 N}`). In the rows of cycles and cliques
  (`\sum_{a \in C} x_{a} \leq 1` for all `C`) the sum runs over the arcs, with a
  0/1 factor for the ones in `C`, not over the family of the cliques. The indices
  of a symbol are never sorted into the declared order. The word `for` in front
  of a quantifier is no index, and a labelled factor in front of the comma that
  opens a tail is no longer lost. Letters listed in front of one set (`i, j \in O`)
  all range over it where the row shows that they are alike. `mod` is no factor,
  a set that depends on a decision is refused, and a number next to an index
  (`b_{m 2}`) does not hide the index. A summand behind a sum that only the sum
  can index (`\sum_{i} a_{i} x_{i} + y_{i}`) belongs to it, and a counted list
  (`\sum_{i_{1}, \ldots, i_{4}}`) binds all of its letters. A letter that has the
  name of a symbol with indices (`c` next to `c_{f}`) is bound like any other, and
  the name of a Greek letter (`e_{n}^{\mu}`) is not split into index letters.
- A sum over a restricted set keeps the restriction also where its variable has
  a coefficient over the same family twice: the product names the indices
  (`\sum_{(i, j) \in A} c_{ij} x_{ij}` with `in_A_ij_x_c_ij`).
- Case distinctions whose branches hold variables are read (before, only
  distinctions of constants): each branch is multiplied with a derived 0/1
  parameter.
- The header and the tokens of a body are read once per document: with 23 more
  rules, normalizing documents of 37 to 98 rows takes a fifth less time.

### Added

- **Products with a binary variable are linearized** (ADR-0018 point 24). `x y`
  with `x` binary becomes the derived variable `prod_x_x_y` and the rows that
  define it (tags `_prod1`, `_prod2`, ...); the bound of a continuous factor is
  the derived big-M parameter `bound_y`. Rows with these tags are not in the
  source: a caller that counts rows counts the printed ones.
- **A condition behind the "such that" of a sum over variables is kept as a 0/1
  factor** (point 29), as are several restrictions of one sum and a range with
  a condition.
- **`%@ label <name>` in a header** (points 32 and 36): the script letter of the
  name is part of it (`t_a`, `t_d`: arrival, departure) although the document
  also uses the letter as an index; `%@ label t^a` says so of the superscript
  alone.
- **`%@ run <name>` in a header** (point 25): a run of letters the paper uses as
  one symbol (`t d_{i}`) is joined wherever it is printed letter by letter.
- **19 rules for printed forms** (point 27, module
  `mp2graph.mining.ingest.binder_print`): dots, ranges, quantifiers in words or
  parentheses, primes and scripts set apart, binders on two lines, tuples over
  a power or with an arrow, letters written as a set, intervals.
- Rounding, extrema and absolute values of data are one derived parameter
  (point 30); factors above and below a fraction bar cancel.

## [0.7.0] - 2026-12-10

### Changed

- **BREAKING: the library is renamed MP2Graph** and moves to
  github.com/joernmht/mp2graph with its full history; the PyPI project is
  `mp2graph`. The import package is `mp2graph` (`import lp2graph` ->
  `import mp2graph`), the console script `mp2graph`, the extras are the same
  (`mp2graph[mining,solver]`). There is no `lp2graph` shim. Behaviour and
  output are unchanged except for the name in emitted headers
  (`* mp2graph model <id>`); the interop readers still accept files with the
  old `lp2graph model <id>` header. The canonical `schema_version` stays
  `0.1.0`; the schema's `$id` moves to the new repository. Entries below this
  one describe `lp2graph` releases and keep the names of their time.
- The codec round-trip suite moves from `corpus/validation/codec_pipeline` to
  `benchmarks/codec_pipeline`.

### Removed

- `legacy/` (the first-pass copy of the 2025 raiLPminer code) and the
  exploratory 2026-05 extraction corpus (`corpus/`: 17 code repositories,
  their categorization and write-up) stay in the lp2graph repository; neither
  was part of the package.

The changes made in lp2graph after 0.6.0 ship with this release:

### Added

- **A restriction of a sum over variables is kept as a 0/1 factor** (rule set
  `rewrite-2026.12.4`, ADR-0018 point 22). `v_{h} \le \sum_{g \in G_{h}} u_{g}`
  used to be widened to a sum over all of `G`, a sum over more variables than
  the print's. It now reads `\sum_{g \in G} in_G_{g,h} \cdot u_{g}`, where the
  derived parameter `in_G` is 1 exactly where `g \in G_{h}` (its declaration
  says which set). Restricted, scripted and combined sets, tuple sets and data
  conditions of a binder without a "such that" are kept this way. No factor is
  written, and the row reads exactly as before, for a sum over data, a range,
  a union, an intersection with a whole family, a base family other than the
  variable's slot, a set name that has swallowed a letter of the row, a factor
  that would lose a letter at its variable, and a product with a coefficient
  that cannot say at which index the coefficient is read.
- **A primed letter is a letter** (ADR-0018 point 23). `y_{p p'}` (spelled
  `y_{p pp}`) was read as `y_{p,p,p}`; `pp` and `ppp` now run over the family
  of their stem `p` where the body writes them and nothing declares or binds
  them otherwise.

- **A letter a row leaves free is bound over the family of its slots**
  (`free_letter_bound`, rule set `rewrite-2026.12.3`, ADR-0018 point 21).
  `d_{f, n, w} \le T \forall f \in F, n \in N` says nothing about `w`. Such a
  row parsed, and a model grounded from it had no instance of the row: the
  grounder cannot say which elements the letter stands for and leaves the row
  out without a word. The row is now stated for every element of the family
  that the slots of the letter declare. A letter is a name the header states
  as an index letter or a binder of the document binds; a declared parameter,
  the name of a family and a name known only from index arithmetic stand for
  one element and stay as they are. Where the slots declare two families, the
  family the document states for the letter decides if it is one of them. A
  letter that would be a second index over the family of a subscripted
  coefficient stays free, because the model keeps no indices on a coefficient.
  A letter that a sum runs over stays with the sum (`\sum_{g \in F} y_{h, n}`
  runs over `h`: the model pairs a summed family with the free letter of that
  family in the summand). The firing is recorded as a rewrite of its own: the
  print states no range for the letter. With `redeclare=False` the rule is
  off: a quantifier made from the declared shapes is no evidence for them.
- `DocContext.index_letters`: the letters the header states or a binder
  binds, without the letters known only from index arithmetic.

### Fixed

- A spaced label word (`h^{m i n}`, as MathML spaces the letters of a word) is
  a label even when `m`, `i` and `n` are index letters of the document. It was
  split into three indices.
- `implicit_quantifier` leaves a row with a tail of memberships
  (`x_{i, k} \le u, i \in I`) alone. Its `\qquad \forall` after such a tail
  turned the tail into algebra, and the row was lost; `free_letter_bound`
  completes the tail in its own spelling.

## [0.6.0] - 2026-12-07

Tagged (`v0.6.0`) but **never released**: the PyPI release run was cancelled on
2026-12-08 when the library moved to mp2graph. Its changes ship in 0.7.0.

### Fixed

- **A sum whose letter the row names as well no longer reads as a factor**
  (issue 68, `rewrite-2026.12.2`, ADR-0018 point 20). The canonical model has
  no shadowing, so `\sum_{q \in S} D_{q}` under `\forall q` was `|S|` times
  `D_q`: accepted, and logged nowhere. The row reader now decides from the
  binder what the sum runs over. Letters that a tuple names together form one
  group, every other letter a group of its own. The index of the row inside a
  group is not summed (`\sum_{i : (i, j) \in A}` and `\sum_{(i, j) \in A}`
  under `\forall j` run over `i`); a tail that names every letter of a group
  states their range, and a letter the row does not use elsewhere loses its
  quantifier; a letter the row does use elsewhere keeps it, and the letter of
  the sum gets a name of its own. A letter that only the condition of a binder
  names (`k \in K : j \in N_{k}`) is no letter of the sum when the row binds
  it or the summand does not use it.
- Consecutive sums are not joined into one binder when a binder other than
  the last states a condition (`sum_merge`); the reader reads them nested.
- A chain in a binder (`\sum_{i \le j \le n}`) sums over the letter in the
  middle; the first letter used to be bound.
- A set-builder clause in a quantifier tail (`\{ j \in N \mid j \neq o \}`)
  quantifies its letter; it used to be dropped as a condition.
- A letter of a sum written after a factor and before the comma of the tail
  (`q_{f, l} l, f \in F`) is a factor, not the first letter of the tail.

### Changed

- **The codec refuses a binder letter that the row quantifies**
  (`\sum_{q \in S} D_{q} \le c \qquad \forall q \in S`). The emitter never
  wrote that spelling; a hand-written document that uses it has to name the
  summed index differently or leave it out of the quantifiers.

### Added

- **A sum may be restricted relative to another index** (ADR-0019). New
  optional field `Term.operator_where`: `\sum_{q \in \mathcal{S}, q \leq s}
  D_{q}` under `\forall s` is the running sum up to the element of the row.
  Read and written by the canonical LaTeX codec, grounded by the solver
  back-end and the ground view through one shared reading
  (`core.scope.restrictions_hold`), carried in the data of the operator node,
  described by `nl.describe`, and in `schema/canonical.schema.json`. The
  schema version stays `0.1.0`; a document that uses the field needs this
  version of the library.
  A sum may also count (`\sum_{m \in S, m \le i} 1`): the restriction then
  states the family of its loop (`SumRestriction.over`).
- **The reader states a running sum as a restricted sum** (`rewrite-2026.12.1`):
  `\sum_{q = 1}^{s}`, `\sum_{q = 1}^{s - 1}`, `\sum_{q = t}^{T}`,
  `\sum_{q = t + 1}^{T}` and a binder relation (`q \le s`, `q < s`, `q \ge s`,
  `q > s`, `q \neq s`, also written from the other index: `s < q` next to
  `q \in S`), with the other index bound by the row over the same family.
  Such a sum used to be taken over the whole family (a recorded widening that
  changed every instance), two running sums of one variable in one row were
  refused, and a relation written from the index of the row made that index
  a letter of the sum.
- **A product set as one name** (`rewrite-2026.12.0`, ADR-0018 point 18). New
  M1b rule `glued_product`: an undeclared `\mathit` run that is exactly one
  declared scalar parameter followed by one declared variable is their product
  (`\mathit{My}_{p}` -> `M \cdot y_{p}`, the big-M idiom printed without a
  sign). Before, such a run was refused as an undeclared name, or parsed as a
  parameter when a symbol table declared it, with the variable gone from the
  row.

## [0.5.0] - 2026-11-27

### Added

- **Rows are read structurally** (`rewrite-2026.11.0`, ADR-0018). Two new M1b
  rules, `row_exact` and `row_widened`, parse one `align` row into an
  expression tree, prove it a linear relation over the declared symbols and
  re-emit it canonically: products distribute over parenthesised sums, nested
  and split sums merge, factors move under a sum, numeric denominators scale.
  A row the reader cannot prove is left untouched for the parser to refuse by
  name. `row_widened` additionally widens tuple, range and restricted binders
  to base families and drops tail conditions that are pure data filters; it is
  a separate rule so the provenance tells exact rows from widened ones.
- **Derived parameters.** A product or ratio of parameters on a term
  (`\lambda C_k z_k`, `2 M x`, `d_k / T`, a parameter sum under a fraction
  bar, an index letter used as a number) becomes one deterministically named
  parameter whose `%@ param ... :: derived: ...` line is appended to the
  header and recorded as a `derived_parameter` rewrite.
- **`%@ letter i over=I`** header record (read by M1b, ignored by the codec):
  index letters known without a binder in the row.
- **Case distinctions of constants** (`rewrite-2026.11.1`): rule
  `cases_groups` plus the reader turn `= 1 if i = o, -1 if i = d, 0 otherwise`
  into one derived parameter `case_<row>_<n>`; a branch with a variable or a
  condition in words is refused. Rule `paren_superscript` (`x^{(t)}` is
  `x^{t}`).
- **Coefficients written against their declaration** (`v` over `R` written
  `v_p`, `p \in P`; another number of indices) become a derived parameter
  `v_idx_P` over the families the row binds, as a recorded departure
  (`rewrite-2026.11.2`). A coefficient indexed by an unbound letter is still
  refused by name.
  The same holds for a parameter standing alone as a term; a variable is
  never re-declared. `normalize_latex(..., redeclare=False)` switches the
  reading off for callers that audit declarations.
- **One letter for two variables** (`rewrite-2026.11.3`, ADR-0018 point 17):
  when the header declares `x_idx_I_T` next to `x`, a use of `x` written over
  exactly the families `(I, T)` is read as that variable. The reader never
  declares the second variable itself.
- An objective stated several times (`Z = Z_1 + d Z_2 = \sum ...`) is read
  from the first statement that can be read.
- **Homonyms.** An index family and a parameter or variable may share a name
  (`\mathcal{T}` and `T`); `DocContext.families` keeps the two apart.
  `latex_normalizer.bound_letters(body)` is public.
- New rules `call_args_subscript` (`x_{f}(i, j)` is `x_{f, i, j}`),
  `prime_after_subscript` (`x_{l}^{'}` is `xp_{l}`) and `inner_linebreak`.
- `mining.ingest.row_canon.scan_symbols` / `outline_row`: plain reading aids
  for callers that audit vocabulary, shapes and kinds.
  `scan_symbols` follows a product through a fraction's numerator;
  `denominator_names(row)` lists what divides (not the `/` of a set
  difference in a binder or the quantifier tail).
- A mixed comparator chain (`a = b \le c`) splits into consecutive pairs.
- **Piecewise terms** (ADR-0018 §7). In a constraint, `|e| \le b`,
  `max(e_1, e_2) \le b`, `b \le min(..)` and an extremum over a binder become
  the exact conjunction; in a minimised objective `w |e|` / `w max(..)` become
  an explicit auxiliary variable with its defining rows (`derived_variable`).
  Non-convex occurrences are refused.
- **Coefficient broadcast.** `t_{k-1} x_{i,k}`, a coefficient indexed by one of
  two in-scope letters of a family, and a fixed-element coefficient `t_{0} y`
  become a derived parameter over the referent's shape.
- `|S|` over an index family is the derived parameter `card_S`; an index
  letter used as a number is `val_T`; a parameter sum under a fraction bar is
  one derived parameter.
- New rule `accent_over_scripts` (`\bar{a_{i}}` is `\bar{a}_{i}`).

### Fixed

- **Widening could cancel a balance row** (since `rewrite-2026.09`):
  `restricted_set_widen` rewrote in-arc and out-arc sets to the same family,
  so `\sum_{a \in \delta^{-}(v)} x_a - \sum_{a \in \delta^{+}(v)} x_a = 0`
  parsed as `0 = 0`. The rule now declines for one summand under two
  restrictions of one set; the reader keeps the sets apart.
- **A coefficient with an index from outside its referent was called exact**
  (`d_{i,j} \cdot y` read as a derived parameter over `y`'s shape, since
  `rewrite-2026.11.0`). The reading is kept but is a recorded departure now
  (`row_widened`, `rewrite-2026.11.2`, ADR-0018 point 15).
- **Unknown decorations were dropped**: `overset_base` read
  `\overset{\leftarrow}{S}` (and a tilde spelled U+02DC) as plain `S`. Left
  arrows, dots and breves are accents now; an unknown sign is left in place.

- **`distribute_param` ignored a preceding minus** (#67): `- M (1 - x)` was
  rewritten to `- M - M x`. The rule no longer fires behind a sign or a
  factor; the structural reader distributes those rows exactly.
- **A fixed or computed slot is not a binder dummy.** `\sum_{i \in S} z_{l,
  2N+1-m, i}` was emitted as `\sum_{2 \in S}` and could not be read back.
- A digit subscript is a fixed element only where the declared shape has a
  place for it: `w_{1}` next to a declared `w_{f,i}` is the symbol `w_1`.
- Glued label words are never split into index letters (`h_{min}` with `m`,
  `i`, `n` all bound stayed three indices); the label lexicon is part of the
  rule resource.

### Fixed

- **A solve cut short at a limit is `feasible`, not `optimal`.** PuLP reports
  `Optimal` whenever a back-end stops *with* an incumbent (CBC on its time
  limit, HiGHS on a time, iteration or objective limit), and only `sol_status`
  records that optimality was never proven. `solve()` and
  `solve_lexicographic()` passed that on as `"optimal"`, so `lp2graph validate`
  reported "solved to optimality" for runs cut off by its time limit, and a
  lexicographic ladder could hold an unproven value as the next stage's bound.
  Such solves now report `status == "feasible"`; `validate` emits the warning
  `solve-not-proven-optimal`, and the ladder stops at that stage.
- **`lp2graph validate` enforces the published schema on JSON input.** Its
  JSON path went straight to pydantic, whose in-Python defaults accept an
  unversioned or constraint-less document, so `validate` called such a file
  `valid` while `lp2graph.loads()` rejected it, contrary to ADR-0013 ("enforced
  on every document that enters the library"). The JSON Schema now runs first,
  as in `loads()`, and a non-conforming document is a `parse-failed` error
  naming the schema violations.
- **The PuLP floor is `3.3.1`, not `2.8`.** The grounder and the scripts
  `interop` generates create variables with `LpProblem.add_variable`, which
  first shipped in PuLP 3.3.1; on 2.8–3.3.0 every solve raised
  `AttributeError`. CI always resolved the newest PuLP, so the floor never ran.
  The `solver` and `all` extras now require `pulp>=3.3.1,<4`, and a new CI job
  (`oldest supported PuLP`) installs exactly the declared floor and runs the
  solver paths (ADR-0008 addendum).
- **`ingest()` and `validate_path()` report an unopenable path instead of
  raising.** A path with an embedded NUL byte makes `open` raise `ValueError`,
  which neither entry point caught (they handled `OSError`), although both are
  documented to report read failures rather than raise. It is now a
  read-stage failure / an `unreadable` check like any other unreadable file.
- **`graph_diameter` reports the same path in every process.** Its BFS walked
  `set[str]` neighbour sets, whose order follows the per-process string hash
  seed, so `MetricResult.data["path"]` (one diameter-realizing path) changed
  from run to run -- a breach of the determinism rule. Neighbours are now
  insertion-ordered lists. The diameter *value* was always right and is
  unchanged; the path reported may differ from earlier releases.
- **Instance parameters given as JSON objects can be read.** `lookup()` tried a
  `list(key)` candidate before the string key `"0,1"`; lists are unhashable, so
  every mapping-valued parameter loaded from an instance file raised
  `TypeError` instead of resolving.

### Changed

- **`graph_diameter` is exact without a BFS from every node.** It bounds every
  node's eccentricity from each BFS (Takes & Kosters 2011) and stops once the
  bounds pin the diameter. On ground views this is a handful of searches
  instead of one per node: 36 s → 0.35 s on a 4k-node `mip_2_1_big_m` ground
  graph, 5.5 s → 23 ms on `assignment` at 40×40.
- **Flat imports scale linearly.** `from_mps_string` collected each row by
  scanning every column (O(rows × columns)), `validate()` rebuilt the shape
  maps per constraint (O(C × V)), and `validate`'s duplicate-name check used
  `list.count` (O(N²)) -- all quadratic for a flat model with one template per
  column. MPS read of a 2,000-row sparse model: 1.86 s → 0.37 s; LP read
  1.09 s → 0.36 s. The grounder no longer rebuilds `parameter_map()` /
  `index_map()` for every summand. Outputs are unchanged.

## [0.4.0] - 2026-10-04

### Fixed

- **`pulp<4` until the back-end is ported** (issue #65). PuLP 4.0.0 rebuilt its
  model classes on a Rust core (no Python-constructible `LpAffineExpression` /
  `LpVariable`, no `PULP_CBC_CMD`, renamed constraints), so a fresh install of
  the `solver` or `all` extra resolved a PuLP the back-end cannot drive. Both
  extras now cap it at `<4` (ADR-0008 addendum).
- **Summed families the referent does not vary with are summed** (issue #60).
  The grounder looped only over the dummies a term's bindings use and never
  read `Term.operator_over`, so `\\sum_{i \\in I, r \\in R} dur_r` grounded
  to `\\sum_r dur_r` and a summed constant `\\sum_{i \\in I} 5` to `5`: the
  solved value was wrong while text and schema graph were right. Emitter,
  ground view and grounder now share one reading of an aggregation's loops,
  `lp2graph.core.scope` (ADR-0016); a binder whose family disagrees with the
  referent's declared shape (a sum over a subset family, `\\sum_{r \\in
  \\mathcal{R_k}} x_r` with `x` over `R`) is refused (`UnsupportedModel`)
  instead of being summed over the whole slot family.
- **Ground view: summed terms have edges, pair variables are not the
  diagonal.** The ground view keyed its sum scope by family but resolved
  bindings by dummy, so every aggregated term contributed no edge (the
  `assignment` and `mip_2_4_time_indexed` fixtures grounded to graphs with no
  edges at all), and it resolved bindings into a dict keyed by family, so
  `y_{i,j}` over `I x I` was wired to `y[j,j]`. Bindings now resolve by slot
  position, `abs` aggregates over its free indices as in the grounder, and a
  recurring summand is one edge with a `multiplicity`.
- **Emitter: binders print what the model says.** `\\sum_{t \\in T}
  x_{t-1}` was emitted as the unparseable `\\sum_{t-1 \\in T} x_{t-1}`; a
  summed constant lost its binder (the round trip changed the model);
  `\\sum_{j \\in I} y_{i,j}` under `\\forall i \\in I` was printed as
  `\\sum_{i \\in I} y_{i,j}`; a sum over a subset family printed a dummy
  the summand does not use (`\\sum_{r_k \\in \\mathcal{R_k}} x_r`); and a
  counting loop re-bound the row's own dummy. The model round trip was intact
  for the last three, the text was not.
- **Hybrid view keeps both bindings of a same-family pair.** `offsets` was
  keyed by family, so `y_{i,j}` kept only `j`; repeated families are now
  numbered (`I.1`, `I.2`).
- **A dumped model loads again.** Since the loader began enforcing the JSON
  Schema (ADR-0013), `loads(f.model_dump_json())` failed for every model with
  an untagged domain facet, no provenance or no objective: the model dumps
  those as `null`, which the schema did not admit for `domain_class`,
  `domain_role`, `provenance` and `objective` (it already did for `lower`,
  `upper`, `indicator` and `where`). The schema now admits `null` for them
  (absent or `null` = unset); every previously valid document stays valid.

### Changed

- **A `where`-predicate is a graph edge** (issue #61). The schema and hybrid
  views add `uses_parameter` (role `where`) from a constraint to the
  parameter its quantifier predicate reads; the hybrid edge carries the
  compared value. Formulations that select rows by attribute get different
  schema graphs, M6 isomorphism results and WL hashes than before (edges are
  matched on `type|role`); formulations without predicates are unchanged.

- **M3 clustering 50x faster, bit-identical results.** `distance_matrix`
  reduces every pair to the non-zero coordinates of the row vector (a zero
  product adds exactly 0.0, so the dense sum is reproduced coordinate for
  coordinate), and `agglomerative` caches every group pair's average linkage
  by group id, recomputes only the merged group's distances with the exact
  member order of the from-scratch loop, and keeps each row's first-minimum
  column, so a merge costs O(g) instead of a full O(n^2 x members)
  rescan. Ties still resolve to the first pair in (row, column) order; a
  property test with forced ties locks the equivalence to the naive
  definition. One taxonomy induction over the lab corpus went from 84 s to
  1.5 s.

### Added

- **Binder letters, big-M products, set algebra in binders**
  (`rewrite-2026.09.4`): `bigop_lone_binder` gives `\\sum_{n}` the family the
  declared shapes assign to `n` in the row; `distribute_param` distributes a
  declared parameter over a parenthesised sum exactly (`M \\left(1 -
  x\\right)` -> `M - M \\cdot x`, numeric pieces become `2 \\cdot M`);
  `restricted_set_widen` handles set differences/intersections inside binder
  groups (brace-aware); `declared_product` and `distribute_param` never fire
  inside a quantifier tail.
- **Implicit structure the corpus leaves unsaid** (`rewrite-2026.09.3`,
  measured against the lab corpus after `rewrite-2026.09.2`): a row without
  any quantifier gets `\\forall` over the families the declared shapes give
  its free index letters (`implicit_quantifier`, recorded; a letter that would
  get two families leaves the row untouched); `\\forall f` / `\\forall i, j
  \\in J` resolve lone letters the same way (`forall_lone_letters`);
  memberships listed after the algebra without `\\forall` are the
  quantifier tail (codec); an equality chain `a = b = c` and a same-direction
  chain with three or more comparators split into consecutive rows, and an
  interval membership `t \\in [a, b]` into its two bounds (codec, exact);
  strict `<`/`>` in the algebra relax to `\\le`/`\\ge` as a recorded
  approximation (restrictions in a tail keep `<`); a parenthesised single
  symbol `(\\bar{a})_{ik}` is that symbol (`paren_symbol_unwrap`);
  `\\begin{matrix}`-style wrappers inside a row are dropped
  (`env_wrapper_strip`); `\\mathbf{\\mathcal{E}}` and `\\in \\mathbf{I}`
  are the set (`mathbf_set_unwrap`); `\\text{u}` naming a declared or bound
  symbol is the identifier (`text_ident_symbol`); `restricted_set_widen` also
  widens function-style sets `H(e)` and set differences/intersections
  (`S \\setminus T`, `S \\cap T`) to the base family, recorded; unions are
  refused.
- **Row conventions the corpus writes** (`rewrite-2026.09.2`, issue #64;
  lab measurement: 55 of 6,207 accepted rows parsed before this). Codec: the
  quantifier tail starts at `\qquad` OR the first top-level `\forall`
  (a dangling comma before it is dropped); trailing `,` `.` `;` `:` on a
  row, a term or a tail are typography; binder and quantifier clauses accept
  `i \in \mathcal{I}`, `i \in \mathit{I}`, `i \in I` and `i, j \in I`,
  and REFUSE by name what used to bind silently or vanish (a subscripted set,
  a tuple binder, a range, any clause that is neither a set membership, a
  where-clause nor a restriction). M1b: `text_ident_script` unwraps
  `\text{l}`/`\mathrm{l}` inside a script; `declared_product` inserts the
  `\cdot` between a declared parameter and a declared symbol written side by
  side (coefficient first, `x_{i} c_{i}` -> `c_{i} \cdot x_{i}`), leaving
  undeclared names for the parser to refuse. `restricted_set_widen` widens a
  binder or quantifier over a subscripted/superscripted set (`\\mathcal{S}_{i}`)
  to its base family and records the widening as a rewrite (the same recorded
  approximation the repository converter makes); Greek index letters
  (`\\mathit{delta} \\in T`) bind, and a `:` in a quantifier tail separates a
  restriction clause.
- **M1b declaration-driven script resolution** (`rewrite-2026.09.1`,
  issue #63; corpus evidence: 49 + 21 of the 220 papers still failing the
  Paper-1 promotion after the #52–#57 batch stall on superscripts and
  label subscripts). The canonical grammar has no superscripts and every
  subscript position is an index, so the normalizer now decides what a
  script is from the document itself — the `%@` header (declared names,
  shapes) and the body's binders/quantifiers — and rewrites bijectively:
  `bare_sub_brace`/`bare_sup_brace` brace unbraced scripts against the
  declarations (`B_u \cdot w_u` -> `B_{u} \cdot w_{u}`, a declared plain
  name such as `Z_1` stays); `superscript_index` moves bound-letter
  superscripts into the subscript (`x_{i}^{k}` -> `x_{i, k}`,
  `p_{n}^{t + 1}` -> `p_{n, t + 1}`, MathML-spaced `^{i j}` -> two
  indices); `superscript_label` folds label superscripts into plain names
  (`t_{i}^{arr}` -> `t_arr_{i}`, `v_{i}^{c}` -> `v_c_{i}`,
  `\mathit{tau}_{k}^{de}` -> `tau_de_{k}`, `Y_{i,s}^{1}` -> `Y_1_{i,s}`,
  `q^{*}` -> `q_star`, `d^{+}`/`d^{-}` -> `d_plus`/`d_minus`); `label_subscript` folds label subscripts
  (`h_{min}` -> `h_min`, `Z_{1}` -> `Z_1` when `Z` has no declared shape;
  a numeric subscript on a shaped symbol stays a fixed-element reference).
  Nested or delimited scripts are left untouched for the parser to refuse
  by name, glued bound letters split into indices (`x_{ij}` -> `x_{i, j}`),
  and a document without any `%@` declaration is left untouched by all
  five rules (nothing to resolve against). `RewriteRule` gained `ctx_replacement` (rules that read a
  `DocContext`), and a rule that declines records no rewrite. The
  declaration sidecar must declare the folded spellings.

### Fixed

- **Codec accepted undeclared identifiers silently** (issue #62): an
  undeclared referent fell through `_SymTab.kind()` as a `literal` term
  and a bare coefficient name was returned without checking it is a
  declared parameter, so unbraced subscripts (`B_u \cdot w_u`) ingested
  `ok=True` with `ref="w_u"`, `coefficient="B_u"` and did not round-trip
  (surfaced by the lab's re-promoted `trc.2014.06.003`). Both paths now
  refuse by name, pointing at the declaration and the braced form.

- **Grammar holes #52–#57 closed deterministically** (issues filed from the
  Paper-1 corpus promotion sprint; every fix is exact-or-refused-by-name,
  nothing is dropped silently):
  - *Codec parser* (`codec.latex`): `\leq`/`\geq`/`\leqslant`/`\geqslant`
    accepted as row comparators with token guards (previously `\leq` was read
    as `\le` plus a stray `q`, and `\left|` on a constraint LHS was read as
    `\le` — both silently corrupted the relation split); chained
    same-direction inequality rows `l \le e \le u` split into two constraints
    `<name>_lo`/`<name>_up` inheriting the row's quantifiers (#53;
    mixed-direction, equality, and 3+-comparator chains refused by name);
    subscripted coefficients `w_{e} \cdot x_{e}` resolve to the bare
    parameter exactly when the written indices match what grounding uses —
    the referent's bindings, or the unique in-scope binder/quantifier index
    per declared shape slot (#52); numeric `\frac{a}{b}` with a terminating
    decimal folds into the numeric coefficient, every other `\frac` is
    refused by name (#57); constant subscripts (`t_{0}`) get a named
    diagnostic pointing at the missing shape declaration — with the family
    declared they were already legal element references (#54); trailing
    `^{...}` or juxtaposed factors after a referent's subscript are refused
    by name instead of being **silently dropped** (previously
    `p_{e} x_{e}` parsed with `x` discarded and `x_{e}^{k}` lost its
    superscript index).
  - *M1b normalizer* (`mining.ingest.latex_normalizer`): `sum_merge`
    (consecutive `\sum` operators merge into one multi-binder `\sum`,
    order-preserving, #56); `overset_accent`/`underset_accent` (accent-shaped
    `\overset`/`\underset` pairs collapse to the standard accent command
    before `overset_base` can drop the accent); `accent_ident` and
    `prime_ident` (decorated identifiers rename bijectively to plain `\w+`
    names — `\hat{tc}` → `tc_hat`, `t'`/`k^{'}` → `tp`/`kp` — valid in every
    grammar position, #55). Rule-table version bumped to `rewrite-2026.08.1`.

- **`lp2graph.validation`** — end-to-end validation of (LLM-)generated
  LP/MILP artifacts. `validate_text` / `validate_path` / `validate_formulation`
  accept raw text, bytes, files, or parsed models in any supported format
  (canonical JSON, LaTeX, LP, MPS, GAMS, AMPL, JuMP) and return a structured
  `ValidationReport` instead of raising: faulty-input detectors and repairs
  (markdown fences, unicode look-alikes, truncation, NUL/encoding damage),
  format sniffing with parse fallbacks, the semantic invariants, structural
  detectors (completeness, coherence, duplicate/unused symbols, constant
  constraints, bound conflicts), and an optional grounding smoke check on a
  synthesized all-ones instance (CBC/HiGHS/Gurobi; skipped gracefully without
  pulp). Reports are deterministic and stamped with a `pipeline_version`.
- **`lp2graph validate` CLI** upgraded to run that pipeline on any supported
  model file (previously canonical JSON only): `--fmt`, `--json`, `--no-solve`,
  `--instance`, `--solver`, `--time-limit`; exit code 0 unless the verdict is
  `invalid`. New docs page `docs/validation.md`.

- **M1b big-operator wrapper rules** (`mining.ingest.latex_normalizer`) — four
  new rewrite rules driven by Paper-1 corpus evidence (3,668 of 8,957 Tier-2
  MathML-derived formulas): `underset_bigop` (`\underset{X}{\sum}` →
  `\sum_{X}`, likewise `\prod`/`\min`/`\max`/`\int`/`\bigcup`/`\bigcap`),
  `mathop_unwrap`, `underbrace_unwrap`, and `overset_base`. Rule-table version
  bumped to `rewrite-2026.07.0`.
- **`lp2graph.interop`** — functional code ⇄ graph interfaces for the common
  modeling languages, replacing the historic stubs. Importers build
  coefficient-faithful flat `Formulation`s from **gurobipy** models
  (`from_gurobipy`), **PuLP** problems (`from_pulp`), **Pyomo** concrete
  models (`from_pyomo`, full linear term recovery via `standard_repn`;
  ranged constraints split), and **LP / MPS / GAMS / AMPL / JuMP** text
  (`from_lp_string` / `from_mps_string` / `from_gams` / `from_ampl` /
  `from_jump`). Exporters emit every one of those targets from any
  formulation (`to_gurobipy[_code]`, `to_pulp[_code]`, `to_pyomo[_code]`,
  `to_lp_string`, `to_mps_string`, `to_gams`, `to_ampl`, `to_jump`) — flat
  models directly, template-level models through the PuLP grounder with an
  `Instance`. All emitters are deterministic fixpoints; unsupported
  constructs raise `InteropError` instead of being dropped. Verified by a
  `code → graph → code` round-trip matrix (`tests/interop/`, 100 tests)
  that solves every path against hand-verified optima with CBC, HiGHS, and
  Gurobi, including cross-reads of Gurobi-written `.lp`/`.mps` files.
- **`lp2graph convert IN OUT`** — CLI conversion between modeling languages
  through the canonical graph, routed by file extension
  (`.json/.tex/.lp/.mps/.gms/.mod/.jl`, plus `.py` solver scripts via
  `--python-api {gurobipy,pulp,pyomo}`).
- **`mining.ingest`** now routes `.gms/.mod/.jl` to the real interop parsers
  (previously honest stubs) and gained `.lp`/`.mps` support (`import_lp`,
  `import_mps`); parse problems surface as structured `stage="parse"`
  failures.

- **`metrics.model_completeness`** — the second model-level well-formedness
  indicator described in *LP Mining with LP2Graph* (objective declared together
  with ≥1 variable and ≥1 constraint), companion to `model_coherence`. Now
  computed and wired into the Level-M structural feature document
  (`mining.cluster.taxonomy.model_feature_document`) as a `complete:{0,1}`
  feature, closing a paper↔code gap where the paper named both indicators but
  only coherence was implemented.
- **LP mining extensions** (`lp2graph.mining`, issues #38–#43) — six
  deterministic modules implementing the *LP Mining with LP2Graph* method on
  top of the core library. Every frozen resource is versioned in
  `lp2graph.mining.versions` and stamped into emitted records.
  - **M1 `mining.ingest`** — heterogeneous ingestion front-end: a Pyomo
    importer (`from_pyomo`), a versioned non-canonical LaTeX normalizer with
    source-span provenance (`normalize_latex` / `ingest_latex`), and an
    extension dispatcher (`ingest`) that reports failures as structured
    `IngestionResult`s rather than dropping them.
  - **M2 `mining.homologize`** — lexical homologizer (tokenize / lemmatize /
    versioned stop-list / frozen domain thesaurus + optional WordNet) and a
    TF-IDF `ConceptVectorizer` over a sorted, diffable `Vocabulary`, plus the
    type signature `τ(s)` and the `Entity` model for levels V/C/M.
  - **M3 `mining.cluster`** — the cluster-and-name operator `CN` (deterministic
    average-linkage default, `fixed_k`+silhouette, optional HDBSCAN), the
    bottom-up Level V→C→M taxonomy `induce`, and `stability_report`
    (silhouette + bootstrap ARI + sensitivity).
  - **M4 `mining.label`** — two-stage labeling service: rule layer + calibrated
    one-vs-rest `LinearSVM`, a confidence-gated closed loop with a versioned,
    replayable `LabelStore`, rule promotion, retraining, and gold-set
    guardrails (drift, per-class P/R, Cohen's κ, rollback flag).
  - **M5 `mining.corpusmgr`** — provenance records, a regeneration `CorpusManifest`
    (frozen search date + queries), deterministic dedup (schema-graph hash or
    bibliographic key), and reproducible representative selection.
  - **M6 `mining.isomorphism`** — per-cluster schema-graph isomorphism rate via
    the NetworkX export (`isomorphism_report`).

### Fixed

- **`interop.from_pulp` crashed on unnamed constraints** (`prob += expr <= rhs`
  without a name label): the constraint's ``name`` is ``None`` and the
  name-sanitizer raised ``TypeError``. Anonymous constraints now take the
  deterministic ``c1``/``c2``/... fallback names.

### Changed

- **PuLP 4.0 forward-compatibility** (`lp2graph.solve` + `lp2graph.interop`):
  migrated off the APIs PuLP 4.0 removes — variables are built with
  `prob.add_variable(...)`, constraints counted with `prob.numConstraints()`,
  and the default CBC solver is created by the new `solve.default_solver()`
  (`COIN_CMD` with a bundled-CBC fallback) instead of the deprecated
  `PULP_CBC_CMD`. `interop.grounded_from_pulp` lists constraints
  version-agnostically, `to_pulp_code` emits scripts using the sanctioned
  APIs, and the M1 ingest reader reports non-UTF-8 source files as
  structured read-stage failures (ADR-0009) instead of raising.

- **CI now gates formatting:** added a `ruff format --check src tests` step to
  `ci.yml` (previously only `ruff check` ran, so format drift could land
  undetected). Bumped the `ruff-pre-commit` pin v0.4.10 → v0.15.12 and the
  `dev` extra to `ruff>=0.15.12,<0.16` so local, pre-commit, and CI agree;
  reformatted 21 pre-existing files to the current ruff style.

### Docs

- Added `docs/STACK.md` (software-stack reference) and ADR-0006 (determinism as
  a hard requirement) and ADR-0007 (optional dependencies are lazily imported),
  wired into the MkDocs nav.

## [0.3.0] - 2026-06-01

### Added

- **Deterministic LaTeX ⇄ graph codec** (`lp2graph.codec`): paper-style
  LaTeX (`\mathcal` index sets, `\sum`, `\forall`, big-M) round-trips with
  the canonical model with no LLM in the loop.
  `to_canonical_latex` / `from_canonical_latex`, plus
  `canonical_normal_form` for round-trip comparison. The LaTeX
  serialization is a tested fixed point (`to(from(to(f))) == to(f)`); the
  solvable content round-trips exactly.
- **Real grounding solver back-end** (`lp2graph.solve`): replaces the v0.1
  Pyomo stub. Grounds a formulation with an `Instance` (cardinalities +
  parameter values) into a concrete `pulp.LpProblem` and solves it
  (CBC / HiGHS / Gurobi). Covers the linear core including big-M and PESP
  modulo; boundary-degenerate constraint instances are correctly omitted.
- **Deterministic graph → natural-language describer** (`lp2graph.nl`):
  generates a Markdown problem description (sets, data, decisions,
  per-constraint sentences, objective) with parameter **data tables** when
  an instance is supplied.
- **End-to-end validation suite** (`corpus/validation/codec_pipeline/`):
  runs the full JSON→LaTeX→parse→ground→solve loop and checks codec
  round-trip, pipeline-vs-direct equality, cross-solver agreement, and
  match to independently established optima (assignment 13, big-M ordering
  30, fixed-sequence 18, PESP 1, time-indexed 4). Records paper anchors
  (timtab1 = 764772, marcotallone = 3913.47).
- New formulations: `assignment.json`, `pesp_solvable.json`.
- CLI: `lp2graph latex | parse | describe | solve`.
- New tests: `test_codec.py`, `test_solve.py`, `test_describe.py`.
- Optional `solver` extra (`pulp`, `highspy`).

## [0.2.0] - 2026-05-20

### Changed

- **BREAKING:** the import package is renamed `optgraph` → `lp2graph`, so it
  now matches the distribution name. Update imports
  (`from optgraph import …` → `from lp2graph import …`) and the console
  script (`optgraph …` → `lp2graph …`). No behaviour changed; this is a
  pure rename. The canonical `schema_version` is unaffected (still `0.1.0`).

## [0.1.0] - 2026-05-03

### Added

- Canonical JSON schema (`schema/canonical.schema.json`) with index
  families, parameters, variable templates, constraint templates,
  first-class objectives, and term-level refs/bindings/role/sign
  semantics.
- Pydantic v2 model (`lp2graph.core.model`) mirroring the schema.
- Two-phase validator (JSON Schema + semantic invariants).
- Three view derivations: `lp2graph.views.schema`, `.hybrid`, `.ground`.
- Internal typed graph (`lp2graph.core.graph`) — library-agnostic.
- Structural metrics: `node_counts_by_class`, `edge_density`,
  `constraint_variable_ratio`, `minimal_size`, `model_coherence`,
  `graph_diameter`.
- Presence flags: `has_big_m`, `has_integer_vars`,
  `has_modulo_offset`, `has_soft_slack`,
  `has_aggregation_operator`.
- Constraint classification (heuristic, regex-based; ported from the
  source repo with attribution).
- SVG renderer with the design-context palette and typography.
- Static interactive viewer (`viewer/index.html`).
- Export adapters: NetworkX (full), PyG (HeteroData), DGL, LaTeX,
  Pyomo (skeleton; bodies are stubs in v0.1).
- CLI: `lp2graph validate | view | render | metrics | export`.
- Initial catalog: 5 constraint-focused and 3 objective-focused
  formulations across LP and MILP families.
- 36 tests covering schema validation, view derivations, metrics,
  rendering, and exports.
- CI for Linux + macOS, Python 3.11/3.12/3.13.
- Docs: data-model, views, metrics, add-a-formulation, design context,
  extraction report; ADRs 0001-0005.

### Origin

Bootstrapped from
[`joernmht/raiLPminerExperimentation`](https://github.com/joernmht/raiLPminerExperimentation)
(MIT). See `docs/extraction-report.md` for the manifest.
