import { useEffect, useState } from "react";
import type { ApiClient } from "../api";
import { ErrorPanel, LoadingPanel, StatusBadge } from "../components/ui";
import { formatDate } from "../lib/format";
import { routeToHash, withQuery, type AppRoute, type Navigate } from "../router";
import type { ExperimentSummary } from "../types";

type ExperimentsRoute = Extract<AppRoute, { name: "experiments" }>;

const STATUS_OPTIONS = [
  "queued",
  "running",
  "completed",
  "completed_with_errors",
  "failed",
  "cancelled",
  "interrupted",
];

export function ExperimentsScreen({
  client,
  route,
  navigate,
}: {
  client: ApiClient;
  route: ExperimentsRoute;
  navigate: Navigate;
}) {
  const [items, setItems] = useState<ExperimentSummary[] | null>(null);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const statusFilter = route.query.status ?? "";
  const cursor = route.query.cursor ?? "";

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function load() {
      setError(null);
      setItems(null);
      try {
        const response = await client.listExperiments(
          {
            status: statusFilter || undefined,
            cursor: cursor || undefined,
            limit: 50,
          },
          controller.signal,
        );
        if (active) {
          setItems(response.items);
          setNextCursor(response.next_cursor);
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
  }, [client, statusFilter, cursor, reloadToken]);

  function updateQuery(updates: Record<string, string>) {
    navigate(routeToHash(withQuery(route, updates)), { replace: true });
  }

  return (
    <div className="screen">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Persisted experiment runs</p>
          <h1>Experiments</h1>
          <p className="lede">
            Browse queued, active, completed, partial, and interrupted experiments. Completed
            results remain immutable in the local database.
          </p>
        </div>
        <a className="button primary" href="#/new-experiment">
          New Experiment
        </a>
      </div>

      <section className="panel" aria-labelledby="experiment-filters-heading">
        <h2 id="experiment-filters-heading">Filter experiments</h2>
        <div className="filter-grid">
          <label>
            Status
            <select
              value={statusFilter}
              onChange={(event) => updateQuery({ status: event.target.value, cursor: "" })}
            >
              <option value="">All statuses</option>
              {STATUS_OPTIONS.map((status) => (
                <option key={status} value={status}>
                  {status}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="button-row">
          <button
            type="button"
            className="button secondary"
            onClick={() => navigate("#/experiments", { replace: true })}
          >
            Reset filters
          </button>
          <span className="muted" role="status" aria-live="polite">
            {items ? `${items.length} experiment${items.length === 1 ? "" : "s"} shown` : "Loading..."}
          </span>
        </div>
      </section>

      {error ? (
        <ErrorPanel error={error} title="Could not load experiments" onRetry={() => setReloadToken((value) => value + 1)} />
      ) : null}

      <section className="panel" aria-labelledby="experiment-table-heading">
        <h2 id="experiment-table-heading">Experiment list</h2>
        {!items && !error ? (
          <LoadingPanel label="Loading experiments..." />
        ) : items && items.length === 0 ? (
          <div className="empty-state">
            <h3>{statusFilter ? "No experiments match this status" : "No experiments yet"}</h3>
            <p>
              {statusFilter
                ? "Reset the filter or start a new experiment."
                : "Run the worked example or open New Experiment to plan a bounded batch."}
            </p>
            <a className="button secondary" href="#/new-experiment">
              New Experiment
            </a>
          </div>
        ) : items ? (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Split</th>
                    <th scope="col">Status</th>
                    <th scope="col">Progress</th>
                    <th scope="col">Errors</th>
                    <th scope="col">Created</th>
                    <th scope="col">Open</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((experiment) => (
                    <tr key={experiment.experiment_id}>
                      <td>
                        {experiment.name}
                        <div className="muted">
                          <code>{experiment.experiment_id}</code>
                        </div>
                      </td>
                      <td>{experiment.split}</td>
                      <td>
                        <StatusBadge status={experiment.status} />
                        {experiment.partial ? <span className="muted"> partial</span> : null}
                      </td>
                      <td>
                        {experiment.completed_count} / {experiment.planned_count}
                      </td>
                      <td>{experiment.error_count}</td>
                      <td>{formatDate(experiment.created_at)}</td>
                      <td>
                        <a
                          href={`#/experiments/${encodeURIComponent(experiment.experiment_id)}`}
                        >
                          View
                        </a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {nextCursor ? (
              <div className="button-row">
                <button
                  type="button"
                  className="button secondary"
                  onClick={() => updateQuery({ cursor: nextCursor })}
                >
                  Next page
                </button>
              </div>
            ) : null}
          </>
        ) : null}
      </section>
    </div>
  );
}
