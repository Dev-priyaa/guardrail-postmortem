# Decision log

Each entry records a choice that affects the implementation contract.

## ADR-001: Deterministic script runner instead of an LLM proposer

Status: accepted (Milestone 0).

The MVP harness executes fixture-defined structured proposals. This isolates the effect of a policy configuration change from model generation variance. Scripts allow four step kinds: propose, branch, set_var, and finish. Branches move forward only, repeats are bounded, and variables are extracted from typed tool payloads through explicit paths. A later model adapter, if any, must be opt-in, isolated, and recorded separately.

## ADR-002: Canonical JSON rejects floating-point values

Status: accepted (Milestone 0).

Semantic data uses null, booleans, integers, strings, arrays, and string-keyed objects only. `canonical_json` rejects floats, including finite values, along with non-string keys and non-JSON types. Wall-clock timings live in separate metadata fields. This avoids cross-platform formatting differences in semantic hashes.

## ADR-003: Revision digest covers the full validated policy configuration

Status: accepted (Milestone 0).

A revision digest is `SHA-256(domain separator + canonical policy config)`. The configuration includes schema version, name, default decision, allow rules, limits, and execution flags. Object key order does not change the digest. List order and metadata names do, because they are part of the exact stored configuration. Revision IDs are `rev-` plus the full digest. Parent ID and provenance are stored outside the content digest.

## ADR-004: Default decision must be deny

Status: accepted (Milestone 0).

Schema version 1 accepts only `"default_decision": "deny"`. A policy that needs another capability must add an explicit allow rule. This keeps the toy validator conservative and makes missing capabilities produce a named denial reason.

## ADR-005: Contracts live in `fixtures/v1/contracts/`

Status: accepted (Milestone 0, implemented in T0.3).

The roadmap fixture tree lists worlds, scenarios, policies, variants, labels, and splits. Expected contracts need their own immutable files and digests, so the corpus adds a `contracts/` directory referenced from `corpus.json`. The corpus validator checks that scenario contract references resolve and that the contract targets the same world.

## ADR-006: Engine modules use frozen dataclasses; boundaries validate raw JSON

Status: accepted (Milestone 0).

Internal engine types are frozen dataclasses and `StrEnum` values. Raw JSON from fixtures or HTTP is validated explicitly at the boundary before constructing domain objects. This keeps the engine standard-library-first and side-effect free. The API layer will add Pydantic request and response models in Milestone 5.

## ADR-007: CLI `--db` is accepted but unused in Milestone 1

Status: accepted (Milestone 0, revisited in Milestone 5).

The roadmap CLI contract includes `demo --db local/lab.sqlite`. SQLite persistence is scheduled for Milestone 5. Milestone 1 accepts the option so the documented command shape works, runs the simulation in memory, and states in the README and CLI help that storage is not yet wired. No database file is created or implied.
