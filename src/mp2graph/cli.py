"""Command-line entry point: ``mp2graph``.

Subcommands:

- ``mp2graph validate <file>`` — end-to-end validation of a model file in
  any supported format (parse with fallbacks, semantic and structural
  checks, optional solve smoke check); exit 0 unless invalid.
- ``mp2graph view <file> --view {schema,hybrid,ground} [--card I=5 ...]``
  — derive a view and print a summary.
- ``mp2graph render <file> --view ... --output graph.svg`` — render to
  SVG.
- ``mp2graph metrics <file>`` — compute and print all metrics.
- ``mp2graph export <file> --format {networkx,pyg,dgl,latex,pyomo}`` —
  export.
- ``mp2graph convert <in> <out>`` — code ⇄ graph ⇄ code between modeling
  languages, routed by file extension (.json/.tex/.lp/.mps/.gms/.mod/.jl,
  plus .py output via ``--python-api``) through :mod:`mp2graph.formats`.

The command line is the library's only non-programmer interface, so it
follows one contract (ADR-0020): a typo or a bad file is a one-line message,
never a traceback, and the exit code says what kind of failure it was —

- ``0`` did what was asked;
- ``1`` the input model was rejected (unreadable, non-conformant, not
  groundable), or ``validate``/``solve`` ran and found it invalid/unsolved;
- ``2`` usage error (argparse's own code): a missing or malformed argument,
  a file that does not exist, an extension ``convert`` cannot route;
- ``3`` a precondition outside the input was missing — an optional extra is
  not installed, the output location is not writable — and nothing was
  written.

``--debug`` restores the full traceback for bug reports.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from mp2graph import __version__, load
from mp2graph import views as _views
from mp2graph.core.validate import ValidationError
from mp2graph.formats import format_for_extension
from mp2graph.metrics.flags import presence_flags
from mp2graph.metrics.structural import structural_summary
from mp2graph.render.svg import render_svg

if TYPE_CHECKING:
    from mp2graph.core.graph import Graph
    from mp2graph.core.model import Formulation

EXIT_OK = 0
EXIT_REJECTED = 1
EXIT_USAGE = 2
EXIT_PRECONDITION = 3

#: Solve statuses that carry a usable solution; anything else exits 1.
_SOLVED = frozenset({"optimal", "feasible"})

#: Format key -> interop reader for ``convert`` (``json``/``latex`` are
#: handled directly). Keys come from :data:`mp2graph.formats.FORMATS`.
_READERS: dict[str, str] = {
    "lp": "from_lp_string",
    "mps": "from_mps_string",
    "gams": "from_gams",
    "ampl": "from_ampl",
    "jump": "from_jump",
}
#: Format key -> interop writer for ``convert``.
_WRITERS: dict[str, str] = {
    "lp": "to_lp_string",
    "mps": "to_mps_string",
    "gams": "to_gams",
    "ampl": "to_ampl",
    "jump": "to_jump",
}
_PYTHON_WRITERS: dict[str, str] = {
    "gurobipy": "to_gurobipy_code",
    "pulp": "to_pulp_code",
    "pyomo": "to_pyomo_code",
}
_READABLE_EXTS = ".json .tex .lp .mps .gms .mod .jl"
_WRITABLE_EXTS = ".json .tex .lp .mps .gms .mod .jl .py"

_EPILOG = """\
exit codes:
  0  done
  1  the input model was rejected, or validate/solve found it invalid/unsolved
  2  usage error (bad argument, missing file, unroutable extension)
  3  missing precondition (optional extra not installed, output not writable);
     nothing was written

Optional features need extras: solve/validate's solve check -> mp2graph[solver],
export --format networkx -> mp2graph[networkx], pyg -> mp2graph[pyg],
dgl -> mp2graph[dgl]. Documentation: https://github.com/joernmht/mp2graph#readme
"""


class _UsageError(Exception):
    """A usage problem only detectable after parsing (reported as exit 2)."""


# ---------------------------------------------------------------------------
# argparse types — reject bad values at parse time, with usage text
# ---------------------------------------------------------------------------


def _existing_file(value: str) -> Path:
    path = Path(value)
    if not path.exists():
        raise argparse.ArgumentTypeError(f"no such file: {value!r}")
    if path.is_dir():
        raise argparse.ArgumentTypeError(f"is a directory, not a file: {value!r}")
    return path


def _cardinality(value: str) -> tuple[str, int]:
    name, sep, size = value.partition("=")
    name = name.strip()
    try:
        n = int(size)
    except ValueError:
        n = 0
    if not sep or not name or n <= 0:
        raise argparse.ArgumentTypeError(
            f"expected INDEX=N with N a positive integer (e.g. I=5), got {value!r}"
        )
    return name, n


def _positive_float(value: str) -> float:
    try:
        x = float(value)
    except ValueError:
        x = 0.0
    if not x > 0:
        raise argparse.ArgumentTypeError(f"expected a positive number, got {value!r}")
    return x


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------


def _add_model(p: argparse.ArgumentParser) -> None:
    p.add_argument("path", type=_existing_file, help="Canonical formulation JSON.")


def _add_card(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--card",
        action="append",
        default=[],
        type=_cardinality,
        metavar="INDEX=N",
        help="Size of an index family, repeatable (--card I=5 --card T=8); "
        "required for every index with --view ground, ignored otherwise.",
    )


def _add_output(p: argparse.ArgumentParser, *, required: bool = False) -> None:
    p.add_argument(
        "--output",
        type=Path,
        required=required,
        default=None,
        help="Write to this file" + ("." if required else " (default: print to stdout)."),
    )


def build_parser() -> argparse.ArgumentParser:
    """The ``mp2graph`` argument parser (separate from :func:`main` for tests)."""
    parser = argparse.ArgumentParser(
        prog="mp2graph",
        description="Typed-graph representation of LP/MIP/MILP formulations: validate, "
        "view, render, measure, export and convert models via the canonical formulation.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"mp2graph {__version__}")
    parser.add_argument("--debug", action="store_true", help="Show the full traceback on errors.")
    sub = parser.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    p_validate = sub.add_parser(
        "validate",
        help="Validate a model file end-to-end (any supported format): "
        "parse with fallbacks, semantic + structural checks, solve smoke check.",
    )
    # A missing path is reported *inside* the validation report (stage
    # "decode"), so `validate` keeps a plain Path: its report is the contract.
    p_validate.add_argument(
        "path",
        type=Path,
        help="Model file: .json (canonical), .tex, .lp, .mps, .gms, .mod, .jl; "
        "unknown extensions are format-sniffed.",
    )
    p_validate.add_argument(
        "--fmt",
        default=None,
        help="Explicit format override (json/latex/lp/mps/gams/ampl/jump).",
    )
    p_validate.add_argument("--json", action="store_true", help="Emit the report as JSON.")
    p_validate.add_argument(
        "--no-solve", action="store_true", help="Skip the grounding/solve smoke check."
    )
    p_validate.add_argument(
        "--instance",
        type=_existing_file,
        default=None,
        help="Instance JSON for the solve check (default: synthesized smoke data).",
    )
    p_validate.add_argument(
        "--solver",
        choices=("cbc", "highs", "gurobi"),
        default="cbc",
        help="Back-end for the solve check (default: cbc).",
    )
    p_validate.add_argument(
        "--time-limit",
        type=_positive_float,
        default=20.0,
        help="Solve-check time limit in seconds (default: 20).",
    )

    p_view = sub.add_parser("view", help="Derive a view and print its node/edge counts.")
    _add_model(p_view)
    p_view.add_argument(
        "--view", choices=("schema", "hybrid", "ground"), default="schema", help="(default: schema)"
    )
    _add_card(p_view)

    p_render = sub.add_parser("render", help="Render a view to SVG.")
    _add_model(p_render)
    p_render.add_argument(
        "--view", choices=("schema", "hybrid", "ground"), default="hybrid", help="(default: hybrid)"
    )
    _add_card(p_render)
    _add_output(p_render, required=True)

    p_metrics = sub.add_parser("metrics", help="Compute all metrics and print them as JSON.")
    _add_model(p_metrics)
    p_metrics.add_argument(
        "--view", choices=("schema", "hybrid"), default="schema", help="(default: schema)"
    )

    p_export = sub.add_parser("export", help="Export to a downstream format.")
    _add_model(p_export)
    p_export.add_argument(
        "--format",
        choices=("networkx", "pyg", "dgl", "latex", "pyomo"),
        required=True,
        help="latex/pyomo write text; networkx/pyg/dgl build the graph object "
        "and print its summary (use the Python API to keep the object).",
    )
    p_export.add_argument(
        "--view", choices=("schema", "hybrid", "ground"), default="hybrid", help="(default: hybrid)"
    )
    _add_card(p_export)
    _add_output(p_export)

    p_latex = sub.add_parser(
        "latex", help="Emit reversible, paper-style canonical LaTeX (graph -> text)."
    )
    _add_model(p_latex)
    _add_output(p_latex)

    p_parse = sub.add_parser(
        "parse", help="Parse a canonical-LaTeX document back to JSON (text -> graph)."
    )
    p_parse.add_argument(
        "path", type=_existing_file, help="A .tex file produced by `mp2graph latex`."
    )
    _add_output(p_parse)

    p_describe = sub.add_parser(
        "describe",
        help="Generate a natural-language problem description (graph -> text).",
    )
    _add_model(p_describe)
    p_describe.add_argument(
        "--instance",
        type=_existing_file,
        default=None,
        help="Instance JSON; its sizes and values are woven into the text.",
    )
    _add_output(p_describe)

    p_convert = sub.add_parser(
        "convert",
        help="Convert between modeling languages via the canonical graph "
        "(code -> graph -> code), routed by file extension.",
    )
    p_convert.add_argument(
        "input",
        type=_existing_file,
        help="Source model: .json (canonical), .tex (canonical LaTeX), "
        ".lp, .mps, .gms (GAMS), .mod (AMPL), .jl (JuMP).",
    )
    p_convert.add_argument(
        "output",
        type=Path,
        help="Target file: .json, .tex, .lp, .mps, .gms, .mod, .jl, or .py "
        "(solver-API script; pick the API with --python-api).",
    )
    p_convert.add_argument(
        "--instance",
        type=_existing_file,
        default=None,
        help="Instance JSON (cardinalities + parameter values); required to "
        "export a template-level formulation.",
    )
    p_convert.add_argument(
        "--python-api",
        choices=tuple(_PYTHON_WRITERS),
        default="pulp",
        help="Which solver API a .py output targets (default: pulp).",
    )

    p_solve = sub.add_parser(
        "solve",
        help="Ground with instance data and solve the MILP; exit 1 if no solution was found.",
    )
    _add_model(p_solve)
    p_solve.add_argument(
        "--instance",
        type=_existing_file,
        required=True,
        help='Instance JSON: {"cardinalities": {...}, "parameters": {...}}.',
    )
    p_solve.add_argument(
        "--solver",
        choices=("cbc", "highs", "gurobi"),
        default="cbc",
        help="(default: cbc)",
    )
    return parser


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    sub = f"{parser.prog} {args.cmd}"
    try:
        return _run(args)
    except _UsageError as e:
        if args.debug:
            raise
        print(f"usage: see `{sub} --help`", file=sys.stderr)
        print(f"{sub}: error: {e}", file=sys.stderr)
        return EXIT_USAGE
    except ImportError as e:
        if args.debug:
            raise
        print(f"{sub}: error: missing optional dependency: {e}", file=sys.stderr)
        return EXIT_PRECONDITION
    except (ValidationError, ValueError, KeyError, TypeError) as e:
        # Input-model problems: non-conformant JSON, bad instance data, a
        # document the codec cannot read back. One line, not a traceback.
        if args.debug:
            raise
        print(f"{sub}: error: input rejected: {_one_line(e)}", file=sys.stderr)
        return EXIT_REJECTED
    except OSError as e:
        if args.debug:
            raise
        where = f": {e.filename}" if getattr(e, "filename", None) else ""
        print(f"{sub}: error: {e.strerror or e}{where}", file=sys.stderr)
        return EXIT_PRECONDITION


def _one_line(e: BaseException) -> str:
    msg = str(e.args[0]) if isinstance(e, KeyError) and e.args else str(e)
    if isinstance(e, KeyError):
        msg = f"missing key {msg!r}"
    errors = getattr(e, "errors", None)
    if isinstance(errors, (list, tuple)) and errors:
        shown = "; ".join(str(x) for x in errors[:3])
        more = f" (+{len(errors) - 3} more)" if len(errors) > 3 else ""
        msg = f"{msg}: {shown}{more}"
    return " ".join(msg.split())


def _run(args: argparse.Namespace) -> int:
    if args.cmd == "validate":
        from mp2graph.validation import validate_path

        inst = None
        if args.instance is not None:
            from mp2graph.solve import Instance

            inst = Instance.load(args.instance)
        report = validate_path(
            args.path,
            fmt=args.fmt,
            solve_check=not args.no_solve,
            instance=inst,
            solver=args.solver,
            time_limit=args.time_limit,
        )
        print(report.to_json() if args.json else report.summary())
        return EXIT_OK if report.verdict != "invalid" else EXIT_REJECTED

    if args.cmd == "view":
        f = load(args.path)
        g = _derive(f, args.view, args.card)
        print(json.dumps({"nodes": len(g.nodes), "edges": len(g.edges), "view": g.view}, indent=2))
        return EXIT_OK

    if args.cmd == "render":
        f = load(args.path)
        g = _derive(f, args.view, args.card)
        svg = render_svg(g, title=f.name)
        args.output.write_text(svg, encoding="utf-8", newline="\n")
        print(f"wrote {args.output}")
        return EXIT_OK

    if args.cmd == "metrics":
        f = load(args.path)
        g = _derive(f, args.view, [])
        result: dict[str, object] = {}
        for name, m in structural_summary(g).items():
            result[name] = m.value
        for name, m in presence_flags(f).items():
            result[name] = m.value
        print(json.dumps(result, indent=2, default=str))
        return EXIT_OK

    if args.cmd == "export":
        return _export(args)

    if args.cmd == "latex":
        from mp2graph.codec import to_canonical_latex

        out = to_canonical_latex(load(args.path))
        _emit(out, args.output)
        return EXIT_OK

    if args.cmd == "parse":
        from mp2graph.codec import from_canonical_latex

        text = args.path.read_text(encoding="utf-8")
        f = from_canonical_latex(text)
        _emit(f.model_dump_json(indent=2, exclude_defaults=True), args.output)
        return EXIT_OK

    if args.cmd == "describe":
        from mp2graph.nl import describe

        inst = None
        if args.instance is not None:
            from mp2graph.solve import Instance

            inst = Instance.load(args.instance)
        out = describe(load(args.path), inst)
        _emit(out, args.output)
        return EXIT_OK

    if args.cmd == "convert":
        return _convert(args)

    if args.cmd == "solve":
        from mp2graph.solve import Instance, make_solver, solve

        solver = make_solver(args.solver, msg=False)
        res = solve(load(args.path), Instance.load(args.instance), solver=solver)
        print(
            json.dumps(
                {
                    "status": res.status,
                    "objective": res.objective,
                    "n_vars": res.n_vars,
                    "n_constraints": res.n_constraints,
                    "solver": res.solver,
                },
                indent=2,
            )
        )
        return EXIT_OK if res.status in _SOLVED else EXIT_REJECTED

    return EXIT_OK


def _export(args: argparse.Namespace) -> int:
    f = load(args.path)
    if args.format == "latex":
        from mp2graph.export.latex import to_latex

        out = to_latex(f)
    elif args.format == "pyomo":
        from mp2graph.export.pyomo_stub import to_pyomo_stub

        out = to_pyomo_stub(f)
    else:
        g = _derive(f, args.view, args.card)
        if args.format == "networkx":
            from mp2graph.export.networkx_adapter import to_networkx

            nxg = to_networkx(g)
            out = f"<NetworkX MultiDiGraph: {len(nxg)} nodes, {nxg.number_of_edges()} edges>"
        elif args.format == "pyg":
            from mp2graph.export.pyg import to_pyg

            out = repr(to_pyg(g))
        else:  # dgl
            from mp2graph.export.dgl import to_dgl

            out = repr(to_dgl(g))
    _emit(out, args.output)
    return EXIT_OK


def _convert(args: argparse.Namespace) -> int:
    """Route ``convert`` by file extension through the canonical Formulation.

    Both extensions are checked before anything is read or written, so an
    unroutable target never costs a parse and never leaves a file behind.
    """
    in_fmt = format_for_extension(args.input.suffix)
    if in_fmt not in ("json", "latex", *_READERS):
        raise _UsageError(
            f"cannot read {args.input.suffix.lower() or '(no extension)'!r} files; "
            f"supported: {_READABLE_EXTS}"
        )
    out_fmt = format_for_extension(args.output.suffix)
    if out_fmt not in ("json", "latex", "python", *_WRITERS):
        raise _UsageError(
            f"cannot write {args.output.suffix.lower() or '(no extension)'!r} files; "
            f"supported: {_WRITABLE_EXTS}"
        )
    f = _read_model(args.input, in_fmt)
    instance = None
    if args.instance is not None:
        from mp2graph.solve import Instance

        instance = Instance.load(args.instance)
    text = _write_model(f, out_fmt, instance, args.python_api)
    args.output.write_text(text, encoding="utf-8", newline="\n")
    print(
        f"wrote {args.output} ({f.id}: {len(f.variables)} variables, "
        f"{len(f.constraints)} constraints)"
    )
    return EXIT_OK


def _read_model(path: Path, fmt: str) -> Formulation:
    if fmt == "json":
        return load(path)
    text = path.read_text(encoding="utf-8")
    if fmt == "latex":
        from mp2graph.codec import from_canonical_latex

        return from_canonical_latex(text)
    import mp2graph.interop as interop

    reader = getattr(interop, _READERS[fmt])
    return reader(text)  # type: ignore[no-any-return]


def _write_model(f: Formulation, fmt: str, instance: object, python_api: str) -> str:
    if fmt == "json":
        return f.model_dump_json(indent=2, exclude_defaults=True)
    if fmt == "latex":
        from mp2graph.codec import to_canonical_latex

        return to_canonical_latex(f)
    import mp2graph.interop as interop

    name = _PYTHON_WRITERS[python_api] if fmt == "python" else _WRITERS[fmt]
    writer = getattr(interop, name)
    return writer(f, instance)  # type: ignore[no-any-return]


def _emit(text: str, output: Path | None) -> None:
    if output is not None:
        output.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {output}")
    else:
        print(text)


def _derive(f: Formulation, view: str, cards: list[tuple[str, int]]) -> Graph:
    if view != "ground":
        if cards:
            names = ", ".join(n for n, _ in cards)
            print(f"note: --card ({names}) only applies to --view ground; ignored", file=sys.stderr)
        return _views.schema(f) if view == "schema" else _views.hybrid(f)
    sizes = dict(cards)
    missing = [idx.name for idx in f.indices if idx.name not in sizes]
    if missing:
        hint = " ".join(f"--card {n}=N" for n in missing)
        raise _UsageError(f"--view ground needs a size for every index; add {hint}")
    return _views.ground(f, sizes)


if __name__ == "__main__":
    sys.exit(main())
