# ADR 0001: SolutionManifest is the single source of truth

## Status

Accepted for v1.

## Context

The product exposes natural-language editing, graph review, graph correction,
evaluation, approval, and LangGraph execution. Allowing those views to own
independent workflow definitions would make review evidence non-reproducible.

## Decision

Every build owns an append-only sequence of `ManifestRevision` records.
Natural-language changes and graph changes create typed edit proposals against
an explicit base revision. Applying a valid proposal creates a new revision and
invalidates evaluation and approval records tied to the previous revision.

The console DAG is a projection of the selected manifest revision. Runtime
graphs are compiled only from immutable published manifests and their matching
solution locks. Neither the browser nor Runtime may submit executable Python or
unregistered capability names.

## Consequences

All serializers, graph renderers, validators, evaluators, and runtime compilers
must round-trip the same manifest contract. Published history is immutable and
can be replayed using the recorded runtime and capability compatibility data.
