"""LP mining extensions for mp2graph.

This subpackage implements the modules the *LP Mining with MP2Graph*
method needs on top of the deterministic core library:

- :mod:`mp2graph.mining.ingest` (M1) — heterogeneous ingestion front-end
  turning solver code and non-canonical LaTeX into validated
  ``Formulation`` objects, with source-span provenance.
- :mod:`mp2graph.mining.homologize` (M2) — lexical homologizer and
  TF-IDF concept vectorizer.
- :mod:`mp2graph.mining.cluster` (M3) — the cluster-and-name operator
  ``CN`` and the bottom-up multi-level taxonomy induction.
- :mod:`mp2graph.mining.label` (M4) — the two-stage labeling service with
  a versioned, self-growing closed-loop store.
- :mod:`mp2graph.mining.corpusmgr` (M5) — corpus & provenance manager.
- :mod:`mp2graph.mining.isomorphism` (M6) — intra-cluster schema-graph
  isomorphism reporting.

Every module is deterministic: frozen resources are versioned in
:mod:`mp2graph.mining.versions` and stamped into emitted records.
"""

from __future__ import annotations

from mp2graph.mining.provenance import ProvenanceMap, Rewrite, SourceSpan
from mp2graph.mining.versions import (
    CLUSTERING_VERSION,
    LABEL_LEXICON_VERSION,
    LEXICON_VERSION,
    REWRITE_RULES_VERSION,
    THESAURUS_VERSION,
    VOCABULARY_VERSION,
    WORDNET_VERSION,
)

__all__ = [
    "CLUSTERING_VERSION",
    "LABEL_LEXICON_VERSION",
    "LEXICON_VERSION",
    "REWRITE_RULES_VERSION",
    "THESAURUS_VERSION",
    "VOCABULARY_VERSION",
    "WORDNET_VERSION",
    "ProvenanceMap",
    "Rewrite",
    "SourceSpan",
]
