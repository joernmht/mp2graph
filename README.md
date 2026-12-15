# mp2graph

[![ci](https://github.com/joernmht/mp2graph/actions/workflows/ci.yml/badge.svg)](https://github.com/joernmht/mp2graph/actions/workflows/ci.yml)
[![docs](https://github.com/joernmht/mp2graph/actions/workflows/docs.yml/badge.svg)](https://github.com/joernmht/mp2graph/actions/workflows/docs.yml)
[![PyPI](https://img.shields.io/pypi/v/mp2graph.svg)](https://pypi.org/project/mp2graph/)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**MP2Graph** (*mathematical program to graph*) translates optimization models,
as printed in papers or written as code, into one canonical model and typed
graphs derived from it, deterministically: the same input gives byte-identical
output, with no language model anywhere in the procedure. It is the method of
*Optimization Mining and Genealogy with MP2Graph: A Use Case for Railway
Rescheduling* (Maurischat, Bešinović and Färber; arXiv:2607.11980).

`mp2graph` ships:

- A version-stable JSON schema and a frozen pydantic model for formulations.
- Three view derivations (schema, hybrid, ground) that turn a formulation into a typed graph.
- A deterministic LaTeX codec, and a reader for printed (non-canonical) LaTeX whose
  rewrite rules are versioned and recorded with every model they touch.
- Mining extensions (M1 to M6): ingestion, homologization, clustering, labeling,
  corpus management, isomorphism reports.
- Validation, grounding and solving (PuLP/HiGHS/CBC), interop with LP, MPS, GAMS,
  AMPL, JuMP, Pyomo, PuLP and gurobipy, structural metrics, and graph exports to
  NetworkX, PyG and DGL.

The core needs only pydantic and jsonschema; everything heavier is an optional
extra.

> **Formerly `lp2graph`.** This library was published as
> [`lp2graph`](https://pypi.org/project/lp2graph/) up to version 0.6 and moved
> here, with its full history, in version 0.7.0. Replace `import lp2graph` by
> `import mp2graph` and `lp2graph[...]` by `mp2graph[...]`; nothing else changes.
> The [`lp2graph`](https://github.com/joernmht/lp2graph) repository now holds
> LP2Graph as used in the raiLPminer study (an LLM fills a fixed record of a
> model), a different, earlier approach.

## Install

```bash
pip install mp2graph                       # core only
pip install "mp2graph[networkx]"           # NetworkX export
pip install "mp2graph[pyg]"                # PyG export
pip install "mp2graph[all]"                # everything
```

## 60-second tour

```python
from mp2graph import load
from mp2graph.views import schema, hybrid, ground
from mp2graph.metrics.structural import structural_summary
from mp2graph.metrics.flags import presence_flags
from mp2graph.render.svg import render_svg

f = load("formulations/constraints/mip_2_1_big_m.json")

# Three views from one canonical model.
g_schema  = schema(f)                       # templates and indices
g_hybrid  = hybrid(f)                       # + offset-labeled edges
g_ground  = ground(f, {"I": 4})             # + degeneracy filters

# Metrics, deterministic.
print(structural_summary(g_schema)["graph_diameter"].value)
print(presence_flags(f)["has_big_m"].value)

# Render with the deliberate visual identity.
open("graph.svg", "w").write(render_svg(g_hybrid, title=f.name))
```

Or from the command line:

```bash
mp2graph validate formulations/constraints/lp_1_1_fixed_sequence.json
mp2graph render   formulations/constraints/mip_2_1_big_m.json --view hybrid --output mip_2_1.svg
mp2graph metrics  formulations/constraints/mip_2_4_time_indexed.json
mp2graph export   formulations/constraints/mip_2_8_pesp.json --format latex
```

## Text ⇄ graph, and solving (deterministic, no LLM)

Beyond the views, mp2graph offers a **bidirectional, deterministic**
interface between a formulation's *text* and its *graph*, plus a real
solver back-end:

```bash
# graph -> paper-style LaTeX (\mathcal sets, \sum, \forall, big-M) and back
mp2graph latex   formulations/constraints/pesp_solvable.json --output pesp.tex
mp2graph parse   pesp.tex                         # LaTeX -> canonical JSON

# ground with instance data and solve the MILP (CBC / HiGHS / Gurobi)
mp2graph solve   formulations/constraints/assignment.json \
                 --instance benchmarks/codec_pipeline/instances/assignment_4x4.json

# graph -> natural-language problem description (+ data tables)
mp2graph describe formulations/constraints/pesp_solvable.json --instance ...
```

```python
from mp2graph import load, to_canonical_latex, from_canonical_latex, describe
from mp2graph.solve import Instance, solve

f = load("formulations/constraints/assignment.json")
g = from_canonical_latex(to_canonical_latex(f))   # text round-trips the graph
print(solve(g, Instance(cardinalities={"W": 4, "J": 4},
                        parameters={"c": [[9, 2, 7, 8], ...]})).objective)
```

The codec is a tested fixed point and the solvable content round-trips
exactly; an [end-to-end suite](benchmarks/codec_pipeline/) confirms
the JSON→LaTeX→parse→ground→solve loop reproduces independently-known
optima across CBC/HiGHS/Gurobi. See
[`docs/text-graph-interface.md`](docs/text-graph-interface.md).

## What goes in, what comes out

A **formulation** is a JSON document validated against
[`schema/canonical.schema.json`](schema/canonical.schema.json). It declares
*index families* (e.g. `I`, `T`), *parameters*, *variable templates*,
*constraint templates* with quantifiers and bindings, and an optional
*objective* with first-class terms.

`load()`/`loads()` enforce that schema on every document before the typed
model sees it, so a file that violates the published contract is refused with
spec-grounded messages naming the source. The schema ships inside the package;
read it with the accessor rather than by path, since its location differs
between a wheel and a source checkout:

```python
import mp2graph
schema = mp2graph.canonical_schema()        # parsed dict, cached
path = mp2graph.canonical_schema_path()     # on-disk location
```

The **schema view** exposes templates and indices — the topology of the
problem. The **hybrid view** adds per-term offset, sign, and modulo
labels. The **ground view** materializes every instance at given index
cardinalities and applies degeneracy filters.

See [`docs/data-model.md`](docs/data-model.md) and
[`docs/views.md`](docs/views.md) for the long form.

## Status

Alpha (0.x): the schema and the canonical model are stable; the reader of
printed LaTeX grows rule by rule, each rule set versioned
(`mp2graph.mining.versions`). Open questions are tracked as issues.

## Documentation

- [Data model](docs/data-model.md)
- [Views](docs/views.md)
- [Metrics](docs/metrics.md)
- [Add a formulation](docs/add-a-formulation.md)
- [Design context](docs/design-context.md) (the seed document)
- [Extraction report](docs/extraction-report.md) (provenance from the source repo)
- ADRs in [`docs/adr/`](docs/adr/)

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). Bugs, new formulations, design
decisions, and good-first-issues all have dedicated templates.

## AI disclaimer

This repository was developed with substantial assistance from AI coding tools
(primarily Anthropic's Claude). Code, documentation and results have been
reviewed by the author, who takes full responsibility for the content.

## License

Apache 2.0. Portions adapted from
[`joernmht/raiLPminerExperimentation`](https://github.com/joernmht/raiLPminerExperimentation)
under MIT — see [`docs/extraction-report.md`](docs/extraction-report.md).
