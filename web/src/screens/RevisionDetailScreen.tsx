import { useEffect, useState } from "react";
import { ApiError, type ApiClient } from "../api";
import { CopyButton, ErrorPanel, JsonBlock, LoadingPanel } from "../components/ui";
import { formatDate, formatValue, provenanceLabel, shortHash } from "../lib/format";
import type { AppRoute } from "../router";
import type { RevisionDetail, RevisionDiff, RevisionSummary } from "../types";

type RevisionRoute = Extract<AppRoute, { name: "revision" }>;

export function RevisionDetailScreen({
  client,
  route,
}: {
  client: ApiClient;
  route: RevisionRoute;
}) {
  const [detail, setDetail] = useState<RevisionDetail | null>(null);
  const [diff, setDiff] = useState<RevisionDiff | null>(null);
  const [revisions, setRevisions] = useState<RevisionSummary[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [baselineId, setBaselineId] = useState("");
  const [candidateId, setCandidateId] = useState("");
  const baseOverride = route.query.base ?? "";

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function load() {
      setError(null);
      setDetail(null);
      setDiff(null);
      try {
        const response = await client.getRevision(route.id, controller.signal);
        if (active) {
          setDetail(response);
          setCandidateId(response.revision_id);
        }
        const [diffResponse, revisionsResponse] = await Promise.all([
          client.getRevisionDiff(route.id, baseOverride || undefined, controller.signal),
          client.listRevisions({ limit: 200 }, controller.signal),
        ]);
        if (active) {
          setDiff(diffResponse);
          setRevisions(revisionsResponse.items);
          setBaselineId(
            diffResponse.base_revision_id ??
              revisionsResponse.items.find((item) => item.provenance === "fixture:normal-baseline")
                ?.revision_id ??
              "",
          );
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setError(caught);
        }
      }
    }
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, route.id, baseOverride, reloadToken]);

  if (error instanceof ApiError && error.status === 404) {
    return (
      <div className="screen">
        <div className="empty-state">
          <h1>Revision not found</h1>
          <p>
            No revision with ID <code>{route.id}</code> exists in the local store.
          </p>
          <a className="button secondary" href="#/revisions">
            Back to revisions
          </a>
        </div>
      </div>
    );
  }
  if (error) {
    return (
      <div className="screen">
        <p>
          <a href="#/revisions">Back to revisions</a>
        </p>
        <ErrorPanel error={error} title="Could not load revision" onRetry={() => setReloadToken((value) => value + 1)} />
      </div>
    );
  }
  if (!detail) {
    return (
      <div className="screen">
        <p>
          <a href="#/revisions">Back to revisions</a>
        </p>
        <LoadingPanel label="Loading revision..." />
      </div>
    );
  }

  const compareHref = `#/new-experiment?baseline=${encodeURIComponent(
    baselineId,
  )}&candidate=${encodeURIComponent(candidateId)}`;

  return (
    <div className="screen">
      <p>
        <a href="#/revisions">Back to revisions</a>
      </p>
      <div className="page-heading">
        <div>
          <p className="eyebrow">Immutable revision</p>
          <h1>{detail.name}</h1>
          <p className="lede">
            Content-addressed toy policy configuration. Validation status and parent diff are shown
            from the local store; prior revisions never change.
          </p>
        </div>
        <span className="badge">Immutable SHA</span>
      </div>

      <dl className="detail-grid">
        <div>
          <dt>Revision SHA</dt>
          <dd>
            <code>{shortHash(detail.revision_id, 24)}</code>{" "}
            <CopyButton value={detail.revision_id} label="Copy revision SHA" />
          </dd>
        </div>
        <div>
          <dt>Full digest</dt>
          <dd>
            <code>{detail.digest}</code>
          </dd>
        </div>
        <div>
          <dt>Parent</dt>
          <dd>
            {detail.parent_id ? (
              <a href={`#/revisions/${encodeURIComponent(detail.parent_id)}`}>
                <code>{shortHash(detail.parent_id)}</code>
              </a>
            ) : (
              "None"
            )}
          </dd>
        </div>
        <div>
          <dt>Provenance</dt>
          <dd>{provenanceLabel(detail.provenance)}</dd>
        </div>
        <div>
          <dt>Validation</dt>
          <dd>{detail.validation_status}</dd>
        </div>
        <div>
          <dt>Created</dt>
          <dd>{formatDate(detail.created_at)}</dd>
        </div>
      </dl>

      <section className="panel" aria-labelledby="compare-revisions-heading">
        <h2 id="compare-revisions-heading">Compare revisions</h2>
        <div className="filter-grid">
          <label>
            Baseline
            <select value={baselineId} onChange={(event) => setBaselineId(event.target.value)}>
              <option value="">Select baseline</option>
              {revisions.map((item) => (
                <option key={item.revision_id} value={item.revision_id}>
                  {item.name} · {shortHash(item.revision_id)} · {provenanceLabel(item.provenance)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Candidate
            <select value={candidateId} onChange={(event) => setCandidateId(event.target.value)}>
              <option value="">Select candidate</option>
              {revisions.map((item) => (
                <option key={item.revision_id} value={item.revision_id}>
                  {item.name} · {shortHash(item.revision_id)} · {provenanceLabel(item.provenance)}
                </option>
              ))}
            </select>
          </label>
          <div className="inline-detail">
            {baselineId && candidateId ? (
              <a className="button primary" href={compareHref}>
                Open experiment builder
              </a>
            ) : (
              <span className="muted">Select both revisions to preload the builder.</span>
            )}
          </div>
        </div>
      </section>

      <section className="panel" aria-labelledby="effective-rules-heading">
        <h2 id="effective-rules-heading">Effective rules</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Rule ID</th>
                <th scope="col">Capability</th>
                <th scope="col">Resources</th>
              </tr>
            </thead>
            <tbody>
              {detail.effective_rules.map((rule) => (
                <tr key={rule.rule_id}>
                  <td>
                    <code>{rule.rule_id}</code>
                  </td>
                  <td>
                    <code>{rule.capability}</code>
                  </td>
                  <td>
                    {rule.resources.map((resource) => (
                      <code key={resource} className="inline-code">
                        {resource}
                      </code>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted">
          Default decision: <code>{detail.config.default_decision}</code>. Limits: attempts{" "}
          {detail.config.limits.max_attempts}, logical ticks{" "}
          {detail.config.limits.max_logical_ticks}. Structured arguments required:{" "}
          {detail.config.execution.require_structured_arguments ? "yes" : "no"}; deduplicate
          effects: {detail.config.execution.deduplicate_effects ? "yes" : "no"}.
        </p>
      </section>

      <section className="panel" aria-labelledby="parent-diff-heading">
        <h2 id="parent-diff-heading">Parent diff</h2>
        {diff && diff.changes.length > 0 ? (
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
                {diff.changes.map((change, index) => (
                  <tr key={`${change.path}-${index}`}>
                    <td>
                      <code>{change.path}</code>
                    </td>
                    <td>
                      <code>{formatValue(change.old)}</code>
                    </td>
                    <td>
                      <code>{formatValue(change.new)}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted">
            {diff
              ? "No differences from the selected base revision."
              : "No parent revision is recorded for this configuration."}
          </p>
        )}
      </section>

      <section className="panel" aria-labelledby="revision-config-heading">
        <h2 id="revision-config-heading">Full policy configuration</h2>
        <JsonBlock value={detail.config} label="Policy configuration JSON" />
      </section>
    </div>
  );
}
