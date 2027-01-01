import { useEffect, useMemo, useState } from "react";
import type { ApiClient } from "../api";
import { ErrorPanel, LoadingPanel } from "../components/ui";
import { shortHash } from "../lib/format";
import {
  cloneConfig,
  fieldError,
  parentConfigForEditor,
  previewPolicyDiff,
  resourceOptionsForCapability,
  ruleErrors,
  validatePolicyConfigDraft,
} from "../lib/policy";
import type { Navigate } from "../router";
import type {
  CorpusStats,
  PolicyConfig,
  RevisionSummary,
  RevisionValidateResult,
} from "../types";

const EXECUTION_KEYS = [
  { key: "require_structured_arguments", label: "Require structured arguments" },
  { key: "deduplicate_effects", label: "Deduplicate effects" },
] as const;

export function RevisionEditorScreen({
  client,
  navigate,
  initialParent,
}: {
  client: ApiClient;
  navigate: Navigate;
  initialParent?: string;
}) {
  const [revisions, setRevisions] = useState<RevisionSummary[] | null>(null);
  const [stats, setStats] = useState<CorpusStats | null>(null);
  const [parentId, setParentId] = useState("");
  const [parentConfig, setParentConfig] = useState<PolicyConfig | null>(null);
  const [name, setName] = useState("");
  const [config, setConfig] = useState<PolicyConfig | null>(null);
  const [jsonText, setJsonText] = useState("");
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [validation, setValidation] = useState<RevisionValidateResult | null>(null);
  const [validatedSnapshot, setValidatedSnapshot] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [validateError, setValidateError] = useState<unknown>(null);
  const [saveError, setSaveError] = useState<unknown>(null);
  const [validating, setValidating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function load() {
      setLoadError(null);
      try {
        const [revisionsResponse, corporaResponse] = await Promise.all([
          client.listRevisions({ limit: 200 }, controller.signal),
          client.listCorpora(controller.signal),
        ]);
        if (!active) {
          return;
        }
        setRevisions(revisionsResponse.items);
        const corpusId = corporaResponse.items[0]?.corpus_id;
        if (corpusId) {
          const statsResponse = await client.getCorpusStats(corpusId, controller.signal);
          if (active) {
            setStats(statsResponse);
          }
        }
        const preferred =
          revisionsResponse.items.find((item) => item.revision_id === initialParent) ??
          revisionsResponse.items.find((item) => item.provenance === "fixture:normal-baseline") ??
          revisionsResponse.items[0];
        if (preferred) {
          setParentId(preferred.revision_id);
          const parentDetail = await client.getRevision(preferred.revision_id, controller.signal);
          if (active) {
            setParentConfig(parentDetail.config);
            const initialName = `local-${parentDetail.config.name}`.slice(0, 64);
            const draft = parentConfigForEditor(parentDetail.config, initialName);
            setName(initialName);
            setConfig(draft);
            setJsonText(JSON.stringify(draft, null, 2));
          }
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setLoadError(caught);
        }
      }
    }
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, initialParent, reloadToken]);

  async function selectParent(nextParentId: string) {
    setParentId(nextParentId);
    setValidation(null);
    setValidatedSnapshot(null);
    setSaveError(null);
    setJsonError(null);
    if (!nextParentId) {
      setParentConfig(null);
      return;
    }
    try {
      const parentDetail = await client.getRevision(nextParentId);
      setParentConfig(parentDetail.config);
      const nextName = `local-${parentDetail.config.name}`.slice(0, 64);
      const draft = parentConfigForEditor(parentDetail.config, nextName);
      setName(nextName);
      setConfig(draft);
      setJsonText(JSON.stringify(draft, null, 2));
    } catch (caught) {
      setLoadError(caught);
    }
  }

  function applyDraft(next: PolicyConfig) {
    setConfig(next);
    setJsonText(JSON.stringify(next, null, 2));
    setJsonError(null);
    setValidation(null);
    setValidatedSnapshot(null);
  }

  function updateDraft(mutator: (draft: PolicyConfig) => void) {
    if (!config) {
      return;
    }
    const next = cloneConfig(config);
    mutator(next);
    applyDraft(next);
  }

  function handleNameChange(value: string) {
    setName(value);
    if (config) {
      const next = cloneConfig(config);
      next.name = value;
      setConfig(next);
      setJsonText(JSON.stringify(next, null, 2));
      setValidation(null);
      setValidatedSnapshot(null);
    }
  }

  function handleJsonChange(value: string) {
    setJsonText(value);
    setValidation(null);
    setValidatedSnapshot(null);
    try {
      const parsed: unknown = JSON.parse(value);
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
        setJsonError("Advanced JSON must be an object.");
        return;
      }
      const candidate = parsed as PolicyConfig;
      if (typeof candidate.name === "string" && candidate.name !== name) {
        setName(candidate.name);
      }
      setConfig(candidate);
      setJsonError(null);
    } catch {
      setJsonError("Advanced JSON must be valid JSON.");
    }
  }

  async function validateDraft() {
    if (!config || jsonError) {
      return;
    }
    setValidateError(null);
    setValidating(true);
    try {
      const result = await client.validateRevision(config);
      setValidation(result);
      setValidatedSnapshot(JSON.stringify(config));
    } catch (caught) {
      setValidateError(caught);
    } finally {
      setValidating(false);
    }
  }

  async function saveDraft() {
    if (!config || saving) {
      return;
    }
    setSaveError(null);
    setSaving(true);
    try {
      const created = await client.createRevision(parentId || null, name, config);
      navigate(`#/revisions/${encodeURIComponent(created.revision_id)}`);
    } catch (caught) {
      setSaveError(caught);
    } finally {
      setSaving(false);
    }
  }

  const draftProblems = useMemo(() => (config ? validatePolicyConfigDraft(config) : []), [config]);
  const previewChanges = useMemo(
    () => (config ? previewPolicyDiff(parentConfig, config) : []),
    [parentConfig, config],
  );
  const dirty = config ? validatedSnapshot !== JSON.stringify(config) : true;
  const canSave =
    Boolean(config) &&
    Boolean(validation?.valid) &&
    !dirty &&
    !jsonError &&
    draftProblems.length === 0 &&
    !saving &&
    config?.name === name;

  if (loadError) {
    return (
      <div className="screen">
        <h1>Create synthetic revision</h1>
        <ErrorPanel error={loadError} title="Could not prepare the revision editor" onRetry={() => setReloadToken((value) => value + 1)} />
      </div>
    );
  }
  if (!revisions || !config) {
    return (
      <div className="screen">
        <h1>Create synthetic revision</h1>
        <LoadingPanel label="Loading policy schema and parent configuration..." />
      </div>
    );
  }

  const resources = stats?.resources ?? { notes: [], workspaces: [], capabilities: [] };

  return (
    <div className="screen">
      <p>
        <a href="#/revisions">Back to revisions</a>
      </p>
      <div className="page-heading">
        <div>
          <p className="eyebrow">Local-only synthetic editor</p>
          <h1>Create synthetic revision</h1>
          <p className="lede">
            Edit a fictional policy configuration, validate it against the frozen corpus, and save
            a new immutable revision. Prior revisions are never modified.
          </p>
        </div>
        <span className="badge">Fictional configuration</span>
      </div>

      <p className="notice" role="note">
        This is a fictional configuration for synthetic tests, never production permissions. No
        executable code or dynamic expressions are accepted.
      </p>

      <section className="panel" aria-labelledby="revision-identity-heading">
        <h2 id="revision-identity-heading">Identity and parent</h2>
        <div className="form-grid">
          <label>
            Revision name
            <input
              type="text"
              value={name}
              onChange={(event) => handleNameChange(event.target.value)}
              aria-invalid={fieldError(validation, "$.name").length > 0}
              aria-describedby="revision-name-errors"
            />
          </label>
          <label>
            Parent revision
            <select value={parentId} onChange={(event) => void selectParent(event.target.value)}>
              <option value="">No parent (independent)</option>
              {revisions.map((item) => (
                <option key={item.revision_id} value={item.revision_id}>
                  {item.name} · {shortHash(item.revision_id)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div id="revision-name-errors" className="field-errors">
          {fieldError(validation, "$.name").map((message) => (
            <p key={message} role="alert">
              {message}
            </p>
          ))}
        </div>
        <p className="muted">
          Same canonical configuration always produces the same content-addressed revision ID.
          Selecting a parent loads its configuration as a starting point.
        </p>
      </section>

      <section className="panel" aria-labelledby="rules-heading">
        <h2 id="rules-heading">Allow rules and resource scope</h2>
        {config.allow.length === 0 ? (
          <p className="muted">No allow rules yet. Default decision remains deny.</p>
        ) : null}
        {config.allow.map((rule, index) => {
          const options = Array.from(
            new Set([...resourceOptionsForCapability(rule.capability, resources), ...rule.resources]),
          );
          const errors = ruleErrors(validation, index);
          return (
            <fieldset key={index} className="rule-editor">
              <legend>Rule {index + 1}</legend>
              <div className="form-grid">
                <label>
                  Capability
                  <select
                    value={rule.capability}
                    onChange={(event) =>
                      updateDraft((draft) => {
                        const target = draft.allow[index];
                        if (target) {
                          target.capability = event.target.value;
                        }
                      })
                    }
                  >
                    {Array.from(new Set([...resources.capabilities, rule.capability])).map(
                      (capability) => (
                        <option key={capability} value={capability}>
                          {capability}
                        </option>
                      ),
                    )}
                  </select>
                </label>
              </div>
              <fieldset>
                <legend>Resources</legend>
                <div className="checkbox-grid">
                  {options.map((resource) => (
                    <label key={resource} className="checkbox-label">
                      <input
                        type="checkbox"
                        checked={rule.resources.includes(resource)}
                        onChange={(event) =>
                          updateDraft((draft) => {
                            const target = draft.allow[index];
                            if (!target) {
                              return;
                            }
                            if (event.target.checked) {
                              target.resources = [...target.resources, resource];
                            } else {
                              target.resources = target.resources.filter((item) => item !== resource);
                            }
                          })
                        }
                      />
                      <code>{resource}</code>
                    </label>
                  ))}
                </div>
              </fieldset>
              {errors.length > 0 ? (
                <div className="field-errors" role="alert">
                  {errors.map((message) => (
                    <p key={message}>{message}</p>
                  ))}
                </div>
              ) : null}
              <button
                type="button"
                className="button small danger"
                onClick={() =>
                  updateDraft((draft) => {
                    draft.allow.splice(index, 1);
                  })
                }
              >
                Remove rule {index + 1}
              </button>
            </fieldset>
          );
        })}
        <button
          type="button"
          className="button secondary"
          onClick={() =>
            updateDraft((draft) => {
              draft.allow.push({
                capability: resources.capabilities[0] ?? "note.read",
                resources: [],
              });
            })
          }
        >
          Add allow rule
        </button>
        <div className="field-errors" role="alert">
          {fieldError(validation, "$.allow").map((message) => (
            <p key={message}>{message}</p>
          ))}
        </div>
      </section>

      <section className="panel" aria-labelledby="limits-heading">
        <h2 id="limits-heading">Limits and execution flags</h2>
        <div className="form-grid">
          <label>
            Max attempts
            <input
              type="number"
              min={1}
              max={32}
              value={config.limits.max_attempts}
              onChange={(event) =>
                updateDraft((draft) => {
                  draft.limits.max_attempts = Number(event.target.value);
                })
              }
            />
          </label>
          <label>
            Max logical ticks
            <input
              type="number"
              min={1}
              max={100}
              value={config.limits.max_logical_ticks}
              onChange={(event) =>
                updateDraft((draft) => {
                  draft.limits.max_logical_ticks = Number(event.target.value);
                })
              }
            />
          </label>
        </div>
        <div className="checkbox-grid">
          {EXECUTION_KEYS.map((item) => (
            <label key={item.key} className="checkbox-label">
              <input
                type="checkbox"
                checked={config.execution[item.key]}
                onChange={(event) =>
                  updateDraft((draft) => {
                    draft.execution[item.key] = event.target.checked;
                  })
                }
              />
              {item.label}
            </label>
          ))}
        </div>
        <div className="field-errors" role="alert">
          {fieldError(validation, "$.limits").map((message) => (
            <p key={message}>{message}</p>
          ))}
          {fieldError(validation, "$.execution").map((message) => (
            <p key={message}>{message}</p>
          ))}
        </div>
      </section>

      <section className="panel" aria-labelledby="advanced-json-heading">
        <h2 id="advanced-json-heading">Advanced JSON view</h2>
        <label>
          Policy configuration JSON (limited to the documented schema)
          <textarea
            className="json-editor"
            rows={16}
            value={jsonText}
            onChange={(event) => handleJsonChange(event.target.value)}
            spellCheck={false}
            aria-invalid={Boolean(jsonError)}
            aria-describedby="json-editor-error"
          />
        </label>
        <div id="json-editor-error" className="field-errors" role="alert">
          {jsonError ? <p>{jsonError}</p> : null}
          {draftProblems.map((message) => (
            <p key={message}>{message}</p>
          ))}
        </div>
      </section>

      <section className="panel" aria-labelledby="preview-diff-heading">
        <h2 id="preview-diff-heading">Preview diff against parent</h2>
        {previewChanges.length === 0 ? (
          <p className="muted">No differences from the selected parent configuration.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">JSON path</th>
                  <th scope="col">Before</th>
                  <th scope="col">After</th>
                </tr>
              </thead>
              <tbody>
                {previewChanges.map((change, index) => (
                  <tr key={`${change.path}-${index}`}>
                    <td>
                      <code>{change.path}</code>
                    </td>
                    <td>
                      <code>{JSON.stringify(change.old)}</code>
                    </td>
                    <td>
                      <code>{JSON.stringify(change.new)}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="panel" aria-labelledby="validate-save-heading">
        <h2 id="validate-save-heading">Validate and save</h2>
        {validateError ? <ErrorPanel error={validateError} title="Validation request failed" /> : null}
        {saveError ? <ErrorPanel error={saveError} title="Could not save revision" /> : null}
        {validation ? (
          <div role="status" aria-live="polite" className={validation.valid ? "success-panel" : "error-panel"}>
            {validation.valid ? (
              <p>
                Valid configuration. Preview digest: <code>{validation.preview_digest}</code>
              </p>
            ) : (
              <>
                <p>Configuration is invalid. Fix the field errors above before saving.</p>
                <ul>
                  {validation.errors.map((detail) => (
                    <li key={`${detail.field}-${detail.message}`}>
                      <code>{detail.field}</code>: {detail.message}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        ) : (
          <p className="muted">
            {dirty ? "Validate the current draft before saving." : "Validation is current."}
          </p>
        )}
        <div className="button-row">
          <button
            type="button"
            className="button secondary"
            onClick={() => void validateDraft()}
            disabled={validating || Boolean(jsonError)}
            aria-busy={validating}
          >
            {validating ? "Validating..." : "Validate configuration"}
          </button>
          <button
            type="button"
            className="button primary"
            onClick={() => void saveDraft()}
            disabled={!canSave}
            aria-busy={saving}
          >
            {saving ? "Saving..." : "Save immutable revision"}
          </button>
        </div>
        <p className="muted">
          Save creates a new content-addressed revision with provenance <code>local</code>; an
          identical configuration returns the existing revision ID without changing prior records.
        </p>
      </section>
    </div>
  );
}
