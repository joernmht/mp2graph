# ADR-0019: A sum may be restricted relative to another index

- **Status:** accepted (2026-12-06, Joern: "Obviously extend the grammar")
- **Date:** 2026-12-06

## Context

A canonical `Term` with `operator="sum"` ranges over whole index families
(`operator_over`). Models also sum up to, or from, the element a row is
quantified over: the total of a quantity over all stations up to the station
of the row, the load carried over all earlier periods. That is a running sum,
and it is no sum over the family.

The canonical model had no field for it. The structural row reader therefore
took such a sum over the whole family and recorded the row as widened
(ADR-0018). A widened row keeps the structure of its source and loosens the
instance, and here it loosens every instance: each row then holds the total
instead of its own partial sum.

The corpus lab made the cost visible by solving one translated model on the
worked examples its paper prints (lab ADR-0029). The model coded by hand gives
the optimum the paper reports. The translated model, with its running sums
taken over the family, gave a smaller one. On that corpus roughly thirty
translated rows in a dozen papers hold a sum of this kind.

## Decision

1. **`Term.operator_where`**: a tuple of `SumRestriction(index, restriction,
   other)`. `index` is a summed dummy as the term's bindings name it; `other`
   is an index a quantifier of the row binds, or another dummy of the same
   term; `restriction` is one of `ne_other`, `lt_other`, `le_other`,
   `gt_other`, `ge_other`, the comparison relations a quantifier may carry.
   Both sides are compared by their position in their index family. The field
   is empty for a sum over whole families, and only a `sum` may carry it.
   A sum may also count (`\sum_{m \in S, m \le i} 1` is the number of elements
   up to `i`): no binding names `m`, so the restriction states the summed
   family of its loop in `over`. `over` is absent for a dummy the bindings
   use. A restriction between a used dummy and a counting loop is stored on
   the counting loop (`q < r` as `r > q`).
2. **Canonical LaTeX**: the restriction is written in the binder, after the
   memberships: `\sum_{q \in \mathcal{S}, q \leq s} D_{q}`. The spellings are
   those of quantifier restrictions. A restriction on an index the binder does
   not sum over, or relative to an index nothing binds, is refused by name.
3. **One reading**: `mp2graph.core.scope.restrictions_hold` decides whether a
   combination of loop values is a summand. The solver back-end and the ground
   view both call it, next to `aggregation_loops` (ADR-0016).
4. **Views**: the operator node of a restricted sum carries the restrictions
   in its `data` (schema and hybrid view). Class, subtype, shape and edges are
   those of any sum: the topology of templates does not change, as it does not
   change for an offset `t - 1`.
5. **Reader** (`rewrite-2026.12.1`): a range `q = 1 .. s`, `q = 1 .. s - 1`,
   `q = t .. T`, `q = t + 1 .. T` and a binder relation `q \le s`, `q < s`,
   `q \ge s`, `q > s`, `q \neq s` are stated as restricted sums when the row
   binds the other index over the same family as the summed letter; the row
   settles that once all its letters are read. Without a tail, an index of
   the row is a free letter that no sum of the row binds. A relation written
   from an index the tail quantifies (`i < j` next to `j \in S`) restricts
   the letter the binder binds and no longer makes that index a letter of the
   sum; where the tail names no such index, the letter stays a letter of the
   sum and the restriction holds between the two letters. A candidate that
   fails is dropped, and the sum runs over the whole family: the widening
   recorded before this decision. A summed letter that the tail of the row
   names as well is settled before its restriction (ADR-0018 point 20,
   `rewrite-2026.12.2`): where the tail only states its range, the letter is
   the sum's and the restriction stands; where it is the index of the row,
   the sum does not run over it and the restriction goes with it. The
   canonical model has no shadowing (a binding that carries the name of a
   quantified index is that index), so validation refuses a restriction on a
   quantified index by name. A relation printed next to a range (`k = 1, k
   \neq i`) and one behind a "such that" (`k \in S : k > i`) restrict the sum
   in the same way (`rewrite-2026.12.5`, ADR-0018 point 29).

## Consequences

- Two running sums of one variable in one row (`\sum_{q \le s} - \sum_{q < s}`)
  are two terms. Taken over the family they were the same term, and the
  widening guard refused the row.
- A row with a running sum is still recorded as `row_widened` when it reads a
  numeric range as the family (`q = 1 ..`); what it no longer does is change
  the instance.
- A window that depends on data (`\sum_{k = t - h}^{t}` with a parameter `h`)
  is not covered: the restriction compares two indices, not an index with an
  expression.
- Consumers that only read `operator_over` see a restricted sum as a sum over
  the family. Code that grounds or evaluates a term must call
  `restrictions_hold`.
