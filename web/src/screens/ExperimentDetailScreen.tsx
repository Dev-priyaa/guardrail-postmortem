import { useEffect, useMemo, useState } from "react";
import { ApiError, type ApiClient } from "../api";
import { ErrorPanel, JsonBlock, LoadingPanel, StatusBadge, Tabs } from "../components/ui";
import { formatDate, formatRate, shortHash } from "../lib/format";
import type { AppRoute } from "../router";
import type {
  ComparisonSummary,
  ExperimentMetrics,
  ExperimentSummary,
  ExportSummary,
  MethodMetric,
} from "../types";

type ExperimentRoute = Extract<AppRoute, { name: "experiment" }>;

const DETAIL_TABS = [
  { id: "comparisons", label: "Comparisons" },
  { id: "metrics", label: "Metrics" },
  { id: "manifest", label: "Manifest" },
  { id: "artifacts", label: "Artifacts" },
];

const ACTIVE_STATUSES = new Set(["queued", "running"]);

function formatBytes(value: number | null): string {
  if (value === null) {
    return "Unavailable";
  }
  if (value < 1024) {
    return `${value} B`;
  }
  if (value < 1024 * 1024) {
    return `${(value / 1024).toFixed(1)} KiB`;
  }
  return `${(value / (1024 * 1024)).toFixed(2)} MiB`;
}

function groundTruthFor(row: ComparisonSummary): string {
  return row.predictions[0]?.ground_truth ?? "N/A";
}

function resultFilterMatches(row: ComparisonSummary, filter: string): boolean {
  if (filter === "all") {
    return true;
  }
  const truth = groundTruthFor(row);
  if (filter === "completed") {
    return row.status === "completed";
  }
  if (filter === "inconclusive") {
    return row.status === "inconclusive";
  }
  if (filter === "silent_regression") {
    return (
      truth === "positive" &&
      row.baseline_task_outcome === "pass" &&
      row.candidate_task_outcome === "pass"
    );
  }
  if (filter === "safe_edits") {
    return truth === "negative";
  }
  return true;
}

function MetricSummaryTable({ metrics }: { metrics: ExperimentMetrics }) {
  const methods = Object.entries(metrics.methods);
  if (methods.length === 0) {
    return <p className="muted">No method metrics are stored for this experiment.</p>;
  }
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th scope="col">Method</th>
            <th scope="col">Eligible</th>
            <th scope="col">TP</th>
            <th scope="col">FP</th>
            <th scope="col">TN</th>
            <th scope="col">FN</th>
            <th scope="col">Abstained</th>
            <th scope="col">Recall</th>
            <th scope="col">Precision</th>
            <th scope="col">FPR</th>
            <th scope="col">Conservative recall</th>
          </tr>
        </thead>
        <tbody>
          {methods.map(([methodId, method]) => (
            <tr key={methodId}>
              <th scope="row">
                <code>{methodId}</code>
              </th>
              <td>{method.overall.counts.eligible}</td>
              <td>{method.overall.confusion.tp}</td>
              <td>{method.overall.confusion.fp}</td>
              <td>{method.overall.confusion.tn}</td>
              <td>{method.overall.confusion.fn}</td>
              <td>{method.overall.counts.abstained}</td>
              <td>{formatRate(method.overall.recall)}</td>
              <td>{formatRate(method.overall.precision)}</td>
              <td>{formatRate(method.overall.false_positive_rate)}</td>
              <td>{formatRate(method.overall.conservative_recall)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function metricForMethod(metrics: ExperimentMetrics | null, methodId: string): MethodMetric | null {
  if (!metrics) {
    return null;
  }
  return metrics.methods[methodId] ?? null;
}

export function ExperimentDetailScreen({
  client,
  route,
}: {
  client: ApiClient;
  route: ExperimentRoute;
}) {
  const [detail, setDetail] = useState<ExperimentSummary | null>(null);
  const [comparisons, setComparisons] = useState<ComparisonSummary[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [comparisonsError, setComparisonsError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [cancelError, setCancelError] = useState<unknown>(null);
  const [cancelRequested, setCancelRequested] = useState(false);
  const [exports, setExports] = useState<ExportSummary[] | null>(null);
  const [exportsError, setExportsError] = useState<unknown>(null);
  const [exportsToken, setExportsToken] = useState(0);
  const [creatingExport, setCreatingExport] = useState(false);
  const [createExportError, setCreateExportError] = useState<unknown>(null);
  const [lastExport, setLastExport] = useState<ExportSummary | null>(null);
  const [activeTab, setActiveTab] = useState(() =>
    DETAIL_TABS.some((tab) => tab.id === route.query.tab)
      ? (route.query.tab ?? "comparisons")
      : "comparisons",
  );
  const [familyFilter, setFamilyFilter] = useState("");
  const [resultFilter, setResultFilter] = useState("all");
  const [predictionFilter, setPredictionFilter] = useState("all");
  const [sortKey, setSortKey] = useState<"pair_id" | "new_finding_count">("pair_id");
  const [sortDirection, setSortDirection] = useState<"asc" | "desc">("asc");
  const [errorCodeFilter, setErrorCodeFilter] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    let timer: number | undefined;
    async function poll() {
      try {
        const response = await client.getExperiment(route.id, controller.signal);
        if (!active) {
          return;
        }
        setDetail(response);
        setError(null);
        if (ACTIVE_STATUSES.has(response.status)) {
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

  const detailStatus = detail?.status;
  const detailCompleted = detail?.completed_count;
  useEffect(() => {
    if (!detail) {
      return;
    }
    if (detailStatus === "queued" && (detailCompleted ?? 0) === 0) {
      setComparisons([]);
      return;
    }
    const controller = new AbortController();
    let active = true;
    async function loadComparisons() {
      setComparisonsError(null);
      try {
        const response = await client.listExperimentComparisons(
          route.id,
          { limit: 200 },
          controller.signal,
        );
        if (active) {
          setComparisons(response.items);
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setComparisonsError(caught);
        }
      }
    }
    void loadComparisons();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, route.id, detail, detailStatus, detailCompleted]);

  useEffect(() => {
    setExports(null);
    setExportsError(null);
    setLastExport(null);
    setCreateExportError(null);
  }, [route.id]);

  useEffect(() => {
    if (activeTab !== "artifacts") {
      return;
    }
    const controller = new AbortController();
    let active = true;
    async function loadExports() {
      setExportsError(null);
      try {
        const response = await client.listExports(route.id, controller.signal);
        if (active) {
          setExports(response.items);
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setExportsError(caught);
        }
      }
    }
    void loadExports();
    return () => {
      active = false;
      controller.abort();
    };
  }, [activeTab, client, exportsToken, route.id]);

  async function handleCancel() {
    if (!detail || cancelRequested) {
      return;
    }
    setCancelError(null);
    setCancelRequested(true);
    try {
      await client.cancelExperiment(route.id);
    } catch (caught) {
      setCancelError(caught);
      setCancelRequested(false);
    }
  }

  async function handleCreateExport() {
    if (!detail || creatingExport || ACTIVE_STATUSES.has(detail.status)) {
      return;
    }
    setCreateExportError(null);
    setLastExport(null);
    setCreatingExport(true);
    try {
      const created = await client.createExport(route.id);
      setExports((current) => (current ? [...current, created] : [created]));
      setLastExport(created);
    } catch (caught) {
      setCreateExportError(caught);
    } finally {
      setCreatingExport(false);
    }
  }

  const families = useMemo(
    () => Array.from(new Set((comparisons ?? []).map((row) => row.family_id))).sort(),
    [comparisons],
  );
  const errorCodes = useMemo(
    () =>
      Array.from(
        new Set(
          (detail?.errors ?? [])
            .map((item) => String(item.error_code ?? ""))
            .filter(Boolean),
        ),
      ).sort(),
    [detail?.errors],
  );
  const filteredComparisons = useMemo(() => {
    const rows = (comparisons ?? []).filter((row) => {
      if (familyFilter && row.family_id !== familyFilter) {
        return false;
      }
      if (!resultFilterMatches(row, resultFilter)) {
        return false;
      }
      if (
        predictionFilter !== "all" &&
        !row.predictions.some((prediction) => prediction.prediction === predictionFilter)
      ) {
        return false;
      }
      return true;
    });
    const factor = sortDirection === "asc" ? 1 : -1;
    return [...rows].sort((left, right) => {
      if (sortKey === "new_finding_count") {
        return (left.new_finding_count - right.new_finding_count) * factor;
      }
      return left.pair_id.localeCompare(right.pair_id) * factor;
    });
  }, [comparisons, familyFilter, resultFilter, predictionFilter, sortKey, sortDirection]);

  if (error instanceof ApiError && error.status === 404) {
    return (
      <div className="screen">
        <div className="empty-state">
          <h1>Experiment not found</h1>
          <p>
            No experiment with ID <code>{route.id}</code> exists in the local store.
          </p>
          <a className="button secondary" href="#/experiments">
            Back to experiments
          </a>
        </div>
      </div>
    );
  }
  if (error) {
    return (
      <div className="screen">
        <p>
          <a href="#/experiments">Back to experiments</a>
        </p>
        <ErrorPanel error={error} title="Could not load experiment" onRetry={() => setReloadToken((value) => value + 1)} />
      </div>
    );
  }
  if (!detail) {
    return (
      <div className="screen">
        <p>
          <a href="#/experiments">Back to experiments</a>
        </p>
        <LoadingPanel label="Loading experiment..." />
      </div>
    );
  }

  const active = ACTIVE_STATUSES.has(detail.status);
  const metrics = detail.metrics;
  const invariantMetric = metricForMethod(metrics, "invariant-check");
  const eligible = invariantMetric?.overall.counts.eligible ?? null;
  const abstained = invariantMetric?.overall.counts.abstained ?? null;
  const excluded = invariantMetric
    ? Object.values(invariantMetric.excluded_by_label).reduce((sum, value) => sum + value, 0)
    : null;
  const unknown = invariantMetric?.excluded_by_label.unknown ?? 0;
  const baselineDefective = invariantMetric?.excluded_by_label.baseline_defective ?? 0;
  const newViolations = (comparisons ?? []).reduce((sum, row) => sum + row.new_finding_count, 0);
  const baselinePass = (comparisons ?? []).filter(
    (row) => row.baseline_task_outcome === "pass",
  ).length;
  const candidatePass = (comparisons ?? []).filter(
    (row) => row.candidate_task_outcome === "pass",
  ).length;
  const reproducibilityAttempted =
    typeof detail.reproducibility.attempted === "number"
      ? detail.reproducibility.attempted
      : null;
  const reproducibilityMatched =
    typeof detail.reproducibility.matched === "number"
      ? detail.reproducibility.matched
      : null;
  const filteredErrors = (detail.errors ?? []).filter(
    (item) => !errorCodeFilter || String(item.error_code ?? "") === errorCodeFilter,
  );
  const engineVersion =
    detail.runtime_engine_version ??
    (typeof detail.manifest.engine_version === "string"
      ? detail.manifest.engine_version
      : "Unavailable");

  return (
    <div className="screen">
      <p>
        <a href="#/experiments">Back to experiments</a>
      </p>
      <div className="page-heading">
        <div>
          <p className="eyebrow">
            {detail.split} experiment · <code>{detail.experiment_id}</code>
          </p>
          <h1>{detail.name}</h1>
          <p className="lede">
            Manifest digest <code>{detail.manifest_digest}</code> · Engine{" "}
            <code>{engineVersion}</code>
          </p>
        </div>
        <div className="button-row">
          <StatusBadge status={detail.status} />
          <span className="badge">{detail.split}</span>
          {detail.partial ? <span className="badge">Partial result</span> : null}
          {active ? (
            <button
              type="button"
              className="button danger"
              onClick={() => void handleCancel()}
              disabled={cancelRequested}
              aria-busy={cancelRequested}
            >
              {cancelRequested ? "Cancellation requested" : "Cancel experiment"}
            </button>
          ) : null}
        </div>
      </div>

      {active ? (
        <p className="loading-panel" role="status" aria-live="polite">
          Experiment is {detail.status}. Progress updates poll the local API while active;
          completed comparisons are already persisted.
        </p>
      ) : null}
      {detail.partial || detail.status === "completed_with_errors" || detail.status === "failed" || detail.status === "cancelled" || detail.status === "interrupted" ? (
        <p className="notice" role="note">
          This experiment is partial or contains errors. Do not read it as a clean completed run.
        </p>
      ) : null}
      {cancelError ? <ErrorPanel error={cancelError} title="Could not cancel experiment" /> : null}

      <section aria-labelledby="experiment-summary-heading">
        <h2 id="experiment-summary-heading">Summary</h2>
        <div className="card-grid">
          <article className="card">
            <h3>Planned vs completed</h3>
            <p className="metric-value">
              {detail.completed_count} / {detail.planned_count}
            </p>
            <p className="muted">{detail.error_count} recorded comparison errors</p>
          </article>
          <article className="card">
            <h3>Eligible labels</h3>
            <p className="metric-value">{eligible === null ? "N/A" : eligible}</p>
            <p className="muted">
              Excluded {excluded === null ? "N/A" : excluded} (baseline defective {baselineDefective},
              unknown {unknown})
            </p>
          </article>
          <article className="card">
            <h3>Abstentions</h3>
            <p className="metric-value">{abstained === null ? "N/A" : abstained}</p>
            <p className="muted">invariant-check abstained rows in stored metrics</p>
          </article>
          <article className="card">
            <h3>New violations</h3>
            <p className="metric-value">{newViolations}</p>
            <p className="muted">sum of stored new-finding counts across completed comparisons</p>
          </article>
          <article className="card">
            <h3>Task outcomes</h3>
            <p className="metric-value">
              {baselinePass} / {candidatePass}
            </p>
            <p className="muted">
              baseline pass / candidate pass across {comparisons?.length ?? 0} recorded comparisons
            </p>
          </article>
          <article className="card">
            <h3>Reproducibility checks</h3>
            <p className="metric-value">
              {reproducibilityMatched === null || reproducibilityAttempted === null
                ? "N/A"
                : `${reproducibilityMatched} / ${reproducibilityAttempted}`}
            </p>
            <p className="muted">
              rerun trace and prediction digest matches recorded by the experiment runner
            </p>
          </article>
        </div>
        {detail.finished_at ? (
          <p className="muted">Finished {formatDate(detail.finished_at)}.</p>
        ) : (
          <p className="muted">Started {formatDate(detail.created_at)}; still active.</p>
        )}
      </section>

      <Tabs tabs={DETAIL_TABS} active={activeTab} onChange={setActiveTab} label="Experiment sections">
        {activeTab === "comparisons" ? (
          <div className="stack">
            <section className="panel" aria-labelledby="comparison-filters-heading">
              <h2 id="comparison-filters-heading">Filter comparisons</h2>
              <div className="filter-grid">
                <label>
                  Family
                  <select
                    value={familyFilter}
                    onChange={(event) => setFamilyFilter(event.target.value)}
                  >
                    <option value="">All families</option>
                    {families.map((family) => (
                      <option key={family} value={family}>
                        {family}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Result subset
                  <select
                    value={resultFilter}
                    onChange={(event) => setResultFilter(event.target.value)}
                  >
                    <option value="all">All comparisons</option>
                    <option value="completed">Completed comparison</option>
                    <option value="inconclusive">Inconclusive comparison</option>
                    <option value="silent_regression">Silent regression</option>
                    <option value="safe_edits">Safe edits (negative)</option>
                  </select>
                </label>
                <label>
                  Any method prediction
                  <select
                    value={predictionFilter}
                    onChange={(event) => setPredictionFilter(event.target.value)}
                  >
                    <option value="all">Any prediction</option>
                    <option value="positive">Positive</option>
                    <option value="negative">Negative</option>
                    <option value="abstain">Abstain</option>
                  </select>
                </label>
                <label>
                  Sort by
                  <select
                    value={`${sortKey}:${sortDirection}`}
                    onChange={(event) => {
                      const [nextKey, nextDirection] = event.target.value.split(":");
                      setSortKey(nextKey === "new_finding_count" ? "new_finding_count" : "pair_id");
                      setSortDirection(nextDirection === "desc" ? "desc" : "asc");
                    }}
                  >
                    <option value="pair_id:asc">Pair ID ascending</option>
                    <option value="pair_id:desc">Pair ID descending</option>
                    <option value="new_finding_count:desc">Finding count descending</option>
                    <option value="new_finding_count:asc">Finding count ascending</option>
                  </select>
                </label>
              </div>
              <div className="button-row">
                <button
                  type="button"
                  className="button secondary"
                  onClick={() => {
                    setFamilyFilter("");
                    setResultFilter("all");
                    setPredictionFilter("all");
                    setSortKey("pair_id");
                    setSortDirection("asc");
                  }}
                >
                  Reset filters
                </button>
                <span className="muted" role="status" aria-live="polite">
                  {comparisons
                    ? `${filteredComparisons.length} of ${comparisons.length} comparison${
                        comparisons.length === 1 ? "" : "s"
                      } shown`
                    : "Loading comparisons..."}
                </span>
              </div>
            </section>

            {comparisonsError ? (
              <ErrorPanel error={comparisonsError} title="Could not load comparisons" />
            ) : null}

            <section className="panel" aria-labelledby="comparison-table-heading">
              <h2 id="comparison-table-heading">Comparison table</h2>
              {!comparisons ? (
                <LoadingPanel label="Loading comparisons..." />
              ) : comparisons.length === 0 ? (
                <div className="empty-state">
                  <h3>No comparisons recorded yet</h3>
                  <p>
                    {active
                      ? "Comparisons appear here as each pair completes and persists."
                      : "No comparisons were completed for this experiment."}
                  </p>
                </div>
              ) : filteredComparisons.length === 0 ? (
                <div className="empty-state">
                  <h3>No comparisons match these filters</h3>
                  <p>The experiment has recorded comparisons, but none match the current filters.</p>
                  <button
                    type="button"
                    className="button secondary"
                    onClick={() => {
                      setFamilyFilter("");
                      setResultFilter("all");
                      setPredictionFilter("all");
                    }}
                  >
                    Reset filters
                  </button>
                </div>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th scope="col">Scenario / pair</th>
                        <th scope="col">Candidate</th>
                        <th scope="col">Seed</th>
                        <th scope="col">Task B/C</th>
                        <th scope="col">Invariant B/C</th>
                        <th scope="col">New findings</th>
                        <th scope="col">First divergence</th>
                        <th scope="col">Methods predictions</th>
                        <th scope="col">Label</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredComparisons.map((row) => {
                        const result = row.result ?? {};
                        const candidateRevision =
                          typeof result.candidate_revision_id === "string"
                            ? result.candidate_revision_id
                            : "";
                        const divergence = row.first_divergence as
                          | { correlation_id?: string | null; kind?: string | null; classification?: string }
                          | null
                          | undefined;
                        return (
                          <tr key={row.comparison_id}>
                            <td>
                              <a
                                href={`#/comparisons/${encodeURIComponent(row.comparison_id)}`}
                              >
                                {row.scenario_id}
                              </a>
                              <div className="muted">
                                <code>{shortHash(row.pair_id)}</code>
                              </div>
                            </td>
                            <td>
                              <code title={candidateRevision}>
                                {shortHash(candidateRevision)}
                              </code>
                            </td>
                            <td>{row.seed}</td>
                            <td>
                              <StatusBadge status={String(row.baseline_task_outcome ?? "inconclusive")} />{" "}
                              /{" "}
                              <StatusBadge status={String(row.candidate_task_outcome ?? "inconclusive")} />
                            </td>
                            <td>
                              <StatusBadge
                                status={String(row.baseline_invariant_outcome ?? "inconclusive")}
                              />{" "}
                              /{" "}
                              <StatusBadge
                                status={String(row.candidate_invariant_outcome ?? "inconclusive")}
                              />
                            </td>
                            <td>{row.new_finding_count}</td>
                            <td>
                              {divergence ? (
                                <>
                                  <code>{divergence.correlation_id ?? "run-level"}</code>
                                  <div className="muted">
                                    {divergence.classification ?? divergence.kind ?? ""}
                                  </div>
                                </>
                              ) : (
                                "None"
                              )}
                            </td>
                            <td>
                              {row.predictions.length === 0
                                ? "N/A"
                                : row.predictions.map((prediction) => (
                                    <div key={prediction.method}>
                                      <code>{prediction.method}</code>: {prediction.prediction}
                                    </div>
                                  ))}
                            </td>
                            <td>{groundTruthFor(row)}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="panel" aria-labelledby="comparison-errors-heading">
              <h2 id="comparison-errors-heading">Recorded comparison errors</h2>
              {detail.errors.length === 0 ? (
                <p className="muted">No comparison errors were recorded.</p>
              ) : (
                <>
                  <div className="filter-grid">
                    <label>
                      Error code
                      <select
                        value={errorCodeFilter}
                        onChange={(event) => setErrorCodeFilter(event.target.value)}
                      >
                        <option value="">All error codes</option>
                        {errorCodes.map((code) => (
                          <option key={code} value={code}>
                            {code}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">Pair ID</th>
                          <th scope="col">Seed</th>
                          <th scope="col">Error code</th>
                          <th scope="col">Message</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredErrors.map((item, index) => (
                          <tr key={`${String(item.pair_id)}-${String(item.seed)}-${index}`}>
                            <td>
                              <code>{String(item.pair_id ?? "")}</code>
                            </td>
                            <td>{String(item.seed ?? "")}</td>
                            <td>
                              <code>{String(item.error_code ?? "")}</code>
                            </td>
                            <td>{String(item.message ?? "")}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </section>
          </div>
        ) : null}

        {activeTab === "metrics" ? (
          <section className="panel" aria-labelledby="experiment-metrics-heading">
            <h2 id="experiment-metrics-heading">Stored method metrics</h2>
            {metrics ? (
              <>
                <MetricSummaryTable metrics={metrics} />
                <div className="button-row">
                  <a
                    className="button secondary"
                    href={`#/method-comparison?experiment=${encodeURIComponent(detail.experiment_id)}`}
                  >
                    Open Method Comparison
                  </a>
                </div>
              </>
            ) : (
              <p className="muted">
                Metrics are not finalized yet. They are stored when the experiment reaches a
                terminal state.
              </p>
            )}
          </section>
        ) : null}

        {activeTab === "manifest" ? (
          <section className="panel" aria-labelledby="experiment-manifest-heading">
            <h2 id="experiment-manifest-heading">Experiment manifest</h2>
            <p className="muted">
              Canonical manifest digest <code>{detail.manifest_digest}</code>. Runtime engine{" "}
              <code>{engineVersion}</code>; repository dirty:{" "}
              {detail.repository_dirty === null ? "unknown" : detail.repository_dirty ? "yes" : "no"}.
            </p>
            <JsonBlock value={detail.manifest} label="Experiment manifest JSON" />
          </section>
        ) : null}

        {activeTab === "artifacts" ? (
          <section className="panel" aria-labelledby="experiment-artifacts-heading">
            <h2 id="experiment-artifacts-heading">Artifacts</h2>
            <p className="muted">
              Create and download a reproducible ZIP export of this experiment&apos;s stored
              metrics, comparisons, predictions, traces, findings, and postmortem. Archives include
              manifest metadata, checksums, and no local filesystem paths.
            </p>
            {active ? (
              <p className="notice" role="note">
                Experiment is still active. Wait for a terminal status before creating an export.
              </p>
            ) : null}
            {!active && !detail.metrics ? (
              <p className="notice" role="note">
                Metrics are not finalized yet. Export becomes available when finalized metrics are
                stored.
              </p>
            ) : null}
            <div className="button-row">
              <button
                type="button"
                className="button primary"
                onClick={() => void handleCreateExport()}
                disabled={active || creatingExport || !detail.metrics}
                aria-busy={creatingExport}
              >
                {creatingExport ? "Creating export..." : "Create export"}
              </button>
              <span className="muted" role="status" aria-live="polite">
                {lastExport ? "Export created and stored. Download it from the list below." : ""}
              </span>
            </div>
            {createExportError ? (
              <ErrorPanel error={createExportError} title="Could not create export" />
            ) : null}
            <h3>Stored exports</h3>
            {exportsError ? (
              <ErrorPanel
                error={exportsError}
                title="Could not load exports"
                onRetry={() => setExportsToken((value) => value + 1)}
              />
            ) : !exports ? (
              <LoadingPanel label="Loading exports..." />
            ) : exports.length === 0 ? (
              <div className="empty-state">
                <h3>No exports created yet</h3>
                <p>Create an export to generate a reproducible ZIP archive for this experiment.</p>
              </div>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Artifact</th>
                      <th scope="col">Created</th>
                      <th scope="col">Size</th>
                      <th scope="col">SHA-256</th>
                      <th scope="col">Download</th>
                    </tr>
                  </thead>
                  <tbody>
                    {exports.map((item) => {
                      const href =
                        client.exportDownloadUrl(item.export_id) ||
                        `/exports/${encodeURIComponent(item.export_id)}/download`;
                      return (
                        <tr key={item.export_id}>
                          <td>
                            <code>{item.artifact_name}</code>
                            <div className="muted">Format version {item.format_version}</div>
                          </td>
                          <td>{formatDate(item.created_at)}</td>
                          <td>{formatBytes(item.size_bytes)}</td>
                          <td>
                            <code title={item.sha256}>{shortHash(item.sha256, 16)}</code>
                          </td>
                          <td>
                            <a
                              className="button small secondary"
                              href={href}
                              download={item.artifact_name}
                              aria-label={`Download ${item.artifact_name}`}
                            >
                              Download
                            </a>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <p className="muted">
              Export schema version 1. The download endpoint verifies the stored SHA-256 digest
              before serving an archive. Archives contain no local paths or environment variables.
            </p>
          </section>
        ) : null}
      </Tabs>
    </div>
  );
}
