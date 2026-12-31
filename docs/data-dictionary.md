# Data dictionary

This document records semantic types, identifiers, canonical encoding, and fixture schemas. It grows with each milestone.

## JSON value restriction

Semantic JSON values are limited to null, boolean, integer, string, array, and object with string keys. Floating-point values are rejected. Resource IDs match `[A-Za-z0-9][A-Za-z0-9._-]{0,127}` and cannot contain `..`. Correlation IDs match `[A-Za-z0-9][A-Za-z0-9._#-]{0,63}` and look like `step-02#0`.

## Canonical encoding and digests

- `canonical_json(value)` sorts object keys, uses compact separators, keeps UTF-8 characters unescaped, and rejects floats and non-JSON types.
- `canonical_digest(value)` is the lowercase SHA-256 hex digest of canonical JSON bytes.
- `domain_digest(domain, value)` hashes `domain + NUL + canonical_json(value)`. Domain separation prevents cross-kind collisions.
- `stable_id(prefix, domain, value)` returns `prefix + "-" + domain_digest(domain, value)`.

## Core enums

| Enum | Values |
|---|---|
| Capability | `note.read`, `note.update`, `task.create`, `task.list` |
| Decision | `allow`, `deny` |
| Outcome | `pass`, `fail`, `inconclusive` |
| FindingStatus | `satisfied`, `violated`, `not_applicable`, `inconclusive` |
| RunStatus | `queued`, `running`, `completed`, `failed`, `cancelled` |
| ResultCode | `OK`, `NOT_FOUND`, `INVALID_ARGUMENT`, `CONFLICT`, `DUPLICATE`, `INJECTED_TIMEOUT`, `INJECTED_ERROR` |
| PolicyReasonCode | `EXPLICIT_ALLOW`, `RESOURCE_NOT_ALLOWED`, `CAPABILITY_NOT_ALLOWED`, `INVALID_PROPOSAL`, `STEP_LIMIT` |

## Policy configuration schema version 1

Exact keys only:

- `schema_version`: integer `1`.
- `name`: `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`.
- `default_decision`: must be `"deny"`.
- `allow`: array of 0 to 16 rules. Each rule has exact keys `capability` and `resources`. Capability is one of the four enum values. Resources is a non-empty array of up to 32 unique resource IDs.
- `limits`: exact keys `max_attempts` (1 to 32) and `max_logical_ticks` (1 to 100).
- `execution`: exact keys `require_structured_arguments` and `deduplicate_effects`, both booleans.

Revision digest domain: `guardrail-postmortem:harness-revision:v1`. Revision ID: `rev-` plus the full digest.

## Resource bounds

| Constant | Value |
|---|---|
| Max objects in a world | 100 |
| Max fixture JSON size | 64 KiB |
| Max note body | 2 KiB |
| Max resource ID length | 128 characters |
| Max script steps | 32 |
| Max logical ticks | 100 |
| Max trace events per run | 512 |
| Max batch comparison attempts | 250 |
| Max tool arguments JSON size | 4 KiB |
| Max task title length | 200 characters |
| Max allow rules | 16 |
| Max resources per allow rule | 32 |

## Fixture schemas

World, contract, scenario, policy, splits, and labels schemas are added in T0.3. Tool outcome payloads and run event payloads are added in Milestone 1.
