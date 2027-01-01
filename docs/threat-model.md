# Threat model

## Scope

The lab runs locally on fictional data. Its assets are the integrity of the frozen corpus and contracts, the reproducibility of results, the separation between candidate policy and invariant oracle, and the boundary between the synthetic world and the host machine.

## Threats and mitigations

| Threat | Mitigation |
|---|---|
| A real filesystem, shell, or network tool is added by mistake | Closed capability enum with four synthetic tools. Static import test forbids `os`, `subprocess`, `socket`, `http`, `urllib`, `requests`, and dynamic imports in engine modules. Runtime test blocks socket and subprocess calls while tools execute. |
| Fixture contains path-like or URL-like resource IDs | Resource IDs match `[A-Za-z0-9][A-Za-z0-9._-]{0,127}` and reject `..`. Tool lookup uses exact dictionary keys in memory. |
| Candidate policy changes the oracle | Contracts live in separate corpus files with their own digest. The invariant engine reads contracts, never policy configuration. Tests assert candidate edits leave contract digests unchanged. |
| Oversized payload or config exhausts memory | Bounded IDs, 2 KiB note bodies, 64 KiB fixtures, 32 script steps, 100 objects, 512 trace events, and 250 comparison attempts. Validators reject values above limits. |
| Malformed JSON or unknown fields enter the engine | Strict schema validation with exact keys and closed enums. Unknown keys and invalid enums fail with field-level errors. |
| Malformed or truncated trace passes as safe | Integrity verification runs before invariant evaluation. Incomplete evidence yields inconclusive status, never satisfaction. |
| Candidate policy executes arbitrary code | Policy format is restricted JSON. No `eval`, templates, regex from fixture content, plugins, or dynamic imports. |
| CSV export triggers formula interpretation | Exports prefix leading `=`, `+`, `-`, `@`, tab, and carriage return characters in text cells with a single quote. |
| Local path or environment leak through API or exports | API returns bounded IDs and sanitized error codes. Export names are server generated, pattern checked, and confined to the app output directory; archive contents exclude local paths and environment variables. |
| Tampered or corrupted export artifact | Downloads recompute SHA-256 and return 409 on mismatch; missing artifacts return 404. |
| Oversized export exhausts disk or memory | Exports are bounded to 25 MiB compressed and 100 MiB uncompressed and staged under the export directory. |
| Accidental publishing of local data | `local/` and database files are ignored. Fixtures are synthetic and reviewed. No telemetry. |
| API exposed beyond loopback | API binds `127.0.0.1` by default. CORS allows only the configured local frontend origin. LAN exposure requires a new security review. |
| SQL injection | Parameterized SQL only. No string-built queries from request values. |
| Silent failure treated as success | Unexpected errors persist failed or interrupted status with a sanitized failure code. Completed evidence is never overwritten. |

## Non-goals

This project does not test real vendor guardrails, attempt to bypass live protections, or collect exploit prompts. It does not claim that a clean run proves an agent or harness is safe. Trace hashing detects accidental mismatch and corruption. It is not tamper-proof cryptographic logging against an attacker with write access to storage.

## Operational safeguards

- One local session by default.
- One active experiment at a time.
- Loopback binding for the API.
- Exports confined to an app-owned output directory.
- No automatic deletion or cleanup outside ignored local directories.
- No credentials, model accounts, or external services required for tests or the demo.
