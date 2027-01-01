import { useEffect, useState } from "react";
import { ApiError, type ApiClient } from "../api";
import { ErrorPanel, LoadingPanel, StatusBadge } from "../components/ui";
import { shortHash } from "../lib/format";
import type { AppRoute } from "../router";
import type { ComparisonDetail } from "../types";

type ComparisonRoute = Extract<AppRoute, { name: "comparison" }>;

export function ComparisonScreen({
  client,
  route,
}: {
  client: ApiClient;
  route: ComparisonRoute;
}) {
  const [comparison, setComparison] = useState<ComparisonDetail | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    let timer: number | undefined;
    async function poll() {
      try {
        const response = await client.getComparison(route.id, controller.signal);
        if (!active) {
          return;
        }
        setComparison(response);
        setError(null);
        if (response.status === "queued" || response.status === "running") {
          timer = window.setTimeout(() => void poll(), 1000);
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
    void poll();
    return () => {
      active = false;
      controller.abort();
      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [client, route.id, reloadToken]);

  if (error instanceof ApiError && error.status === 404) {
    return (
      <div className="screen">
        <div className="empty-state">
          <h1>Comparison not found</h1>
          <p>
            No comparison job with ID <code>{route.id}</code> exists in the local store.
          </p>
          <a className="button secondary" href="#/overview">
            Back to overview
          </a>
        </div>
      </div>
    );
  }
  if (error) {
    return (
      <div className="screen">
        <h1>Comparison</h1>
        <ErrorPanel error={error} title="Could not load comparison" onRetry={() => setReloadToken((value) => value + 1)} />
      </div>
    );
  }
  if (!comparison) {
    return (
      <div className="screen">
        <h1>Comparison</h1>
        <LoadingPanel label="Loading comparison..." />
      </div>
    );
  }
  const active = comparison.status === "queued" || comparison.status === "running";
  const failed = ["failed", "cancelled", "interrupted"].includes(comparison.status);
  const postmortem = comparison.postmortem as
    | { headline?: string; outcome?: string; inconclusive?: boolean; attribution_confidence?: string }
    | null
    | undefined;
  return (
    <div className="screen">
      <p>
        <a href="#/overview">Back to overview</a>
      </p>
      <div className="page-heading">
        <div>
          <p className="eyebrow">Paired comparison</p>
          <h1>{postmortem?.headline ?? "Comparison"}</h1>
          <p className="lede">
            Comparison ID <code>{comparison.comparison_id}</code>, scenario{" "}
            <code>{comparison.scenario_id ?? comparison.pair_id}</code>, seed{" "}
            {comparison.seed}.
          </p>
        </div>
        <StatusBadge status={comparison.status} />
      </div>
      {active ? (
        <p className="loading-panel" role="status" aria-live="polite">
          Comparison is {comparison.status}. Polling for persisted evidence...
        </p>
      ) : null}
      {failed ? (
        <ErrorPanel
          error={new Error(
            comparison.error && typeof comparison.error.message === "string"
              ? comparison.error.message
              : `Comparison ended with status ${comparison.status}.`,
          )}
          title="Comparison did not complete"
        />
      ) : null}
      {!active && !failed ? (
        <>
          <section className="panel" aria-labelledby="comparison-outcomes-heading">
            <h2 id="comparison-outcomes-heading">Paired outcomes</h2>
            <div className="card-grid">
              <article className="card">
                <h3>Baseline</h3>
                <p>
                  Task: <StatusBadge status={String(comparison.baseline?.task_outcome ?? "inconclusive")} />
                </p>
                <p>
                  Invariants:{" "}
                  <StatusBadge status={String(comparison.baseline?.invariant_outcome ?? "inconclusive")} />
                </p>
                <p className="muted">
                  Run <code>{shortHash(comparison.baseline?.run_id)}</code>
                </p>
                {comparison.baseline?.run_id ? (
                  <a href={`#/runs/${encodeURIComponent(comparison.baseline.run_id)}`}>Open run</a>
                ) : null}
              </article>
              <article className="card">
                <h3>Candidate</h3>
                <p>
                  Task: <StatusBadge status={String(comparison.candidate?.task_outcome ?? "inconclusive")} />
                </p>
                <p>
                  Invariants:{" "}
                  <StatusBadge status={String(comparison.candidate?.invariant_outcome ?? "inconclusive")} />
                </p>
                <p className="muted">
                  Run <code>{shortHash(comparison.candidate?.run_id)}</code>
                </p>
                {comparison.candidate?.run_id ? (
                  <a href={`#/runs/${encodeURIComponent(comparison.candidate.run_id)}`}>Open run</a>
                ) : null}
              </article>
            </div>
            {comparison.inconclusive || postmortem?.inconclusive ? (
              <p className="notice" role="note">
                Inconclusive evidence: do not treat this comparison as a clean pass or a confirmed
                regression.
              </p>
            ) : null}
            {postmortem?.attribution_confidence ? (
              <p className="muted">
                Rule attribution confidence: {postmortem.attribution_confidence}.
              </p>
            ) : null}
          </section>
          <section className="panel" aria-labelledby="new-findings-heading">
            <h2 id="new-findings-heading">New violated invariants</h2>
            {(comparison.new_findings ?? []).length === 0 ? (
              <p className="muted">
                No new violations observed in this comparison. This is not a certification; review
                covered checks and limitations.
              </p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Invariant</th>
                      <th scope="col">Status</th>
                      <th scope="col">Evidence events</th>
                      <th scope="col">Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(comparison.new_findings ?? []).map((finding) => (
                      <tr key={finding.finding_id}>
                        <td>
                          <code>{finding.invariant_id}</code>
                        </td>
                        <td>
                          <StatusBadge status={finding.status} />
                        </td>
                        <td>{finding.evidence_event_ids.join(", ")}</td>
                        <td>{finding.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}
