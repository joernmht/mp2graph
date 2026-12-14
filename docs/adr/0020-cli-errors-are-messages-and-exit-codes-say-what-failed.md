# ADR-0020: CLI errors are one-line messages, and the exit code says what failed

- **Status:** proposed (quality loop, 2026-12-14 — Interaction capability night)
- **Date:** 2026-12-14

## Context

`mp2graph` is on PyPI and its console script is the only interface a
non-programmer meets. Probing it on 2026-12-14 (every subcommand, bad inputs)
showed that almost every ordinary mistake ended in a raw Python traceback with
exit 1:

| Mistake | Before |
|---|---|
| a missing input file (`view`, `solve --instance`, `convert`) | `FileNotFoundError` traceback, exit 1 |
| `--card I` / `--card I=x` | `ValueError: not enough values to unpack` / `invalid literal for int()` traceback |
| `--view ground` without `--card` | `ValueError: missing cardinality for index 'I'` traceback |
| non-canonical `.tex` to `parse` | `KeyError: 'meta'` traceback |
| instance JSON that is a list | `AttributeError` traceback |
| `export --format pyg` without torch | `ImportError` traceback (message good, buried) |
| `render --output` into a missing directory | `FileNotFoundError` traceback |
| `--time-limit -1` | accepted silently |
| `--card` with `--view schema` | silently ignored |
| `solve` on an infeasible model | printed `"status": "infeasible"`, **exit 0** |

There was no `--version`, the top-level `--help` had no description, and
positional `path` arguments had no help text. A wrapping script could not tell
"you typed it wrong" from "the model is bad" from "install an extra", and read
an infeasible solve as success — the defect STYLE.md §3 ("a command that exits
0 after failing … is a defect") names.

Separately, `convert` still routed by its own private extension tables, the
drift ADR-0012 was written to remove (`formats.py`'s docstring already claimed
the CLI read from it).

## Decision

1. **One exit-code contract**, shared with the other research repos (STYLE.md
   §3, railOperationKG ADR-0008): `0` done · `1` the input model was rejected,
   or `validate`/`solve` ran and found it invalid/unsolved · `2` usage
   (argparse's own) · `3` a precondition outside the input is missing (optional
   extra, unwritable output) and nothing was written.
2. **Check at parse time** what can be checked there: input paths
   (`_existing_file`; `validate` keeps a plain path because its report already
   records an unreadable file as stage `decode`), `--card INDEX=N` with `N ≥ 1`,
   `--time-limit > 0`. `convert` checks both extensions before reading anything.
3. **One error boundary in `main`**: `ImportError` → 3, `OSError` → 3,
   `ValidationError`/`ValueError`/`KeyError`/`TypeError` → 1, each as a single
   `mp2graph <cmd>: error: …` line on stderr. `--debug` re-raises.
4. **`solve` exits 1 unless the status is `optimal` or `feasible`**; the JSON
   result is printed either way.
5. `--version`, a description, and an epilog listing exit codes and which
   feature needs which extra. `--card` outside `--view ground` prints a note.
6. `convert` resolves formats with `mp2graph.formats.format_for_extension`
   (ADR-0012); the CLI keeps only format-key → function maps.

Library code is unchanged except two error paths that raised the wrong thing:
`from_canonical_latex` now raises `ValueError` naming the missing `%@ meta`
annotation, and `Instance.from_dict` rejects non-object data with
`ValueError`. Success-path output is byte-identical (determinism, ADR-0006).

## Consequences

- A script can branch on the exit code; `mp2graph solve … && next-step` no
  longer proceeds on an infeasible model. **Behaviour change** for anyone who
  relied on exit 0 there (no caller found in the sibling repos).
- `convert m.lp m.xyz` now exits 2 with usage text instead of `SystemExit`
  with code 1.
- Catching `ValueError`/`KeyError`/`TypeError` broadly can mask a genuine bug
  as "input rejected"; `--debug` is the escape hatch and is named in `--help`.
- Pinned by `tests/test_cli_interaction.py`.
