import { useEffect, useState } from "react";
import { ApiError, type ApiClient } from "../api";
import { ErrorPanel, JsonBlock, LoadingPanel, StatusBadge } from "../components/ui";
import { formatPercent } from "../lib/format";
import { routeToHash, withQuery, type AppRoute, type Navigate } from "../router";
import type {
  ComparisonSummary,
  ExperimentRuntime,
  ExperimentSummary,
  MetricInterval,
  MetricIntervals,
  MetricSet,
  MetricsResponse,
  PairedInterval,
  Prediction,
} from "../types";

type MethodComparisonRoute = Extract<AppRoute, { name: "method-comparison" }>;

const METHOD_ORDER = ["crash-only", "task-only", "invariant-check"];
const TERMINAL_EXPERIMENT_STATUSES = new Set(["completed", "completed_with_errors"]);

function sortMethodIds(ids: string[]): string[] {
  return [...ids].sort((left, right) => {
    const leftIndex = METHOD_ORDER.indexOf(left);
    const rightIndex = METHOD_ORDER.indexOf(right);
    if (leftIndex >= 0 && rightIndex >= 0) {
      return leftIndex - rightIndex;
    }
    if (leftIndex >= 0) {
      return -1;
    }
    if (rightIndex >= 0) {
      return 1;
    }
    return left.localeCompare(right);
  });
}

function formatInterval(interval: MetricInterval | null | undefined): string {
  if (!interval) {
    return "N/A (denominator 0)";
  }
  return `${formatPercent(interval.lower)} to ${formatPercent(interval.upper)}`;
}

function formatDenominator(successes: number, total: number): string {
  return `${successes} / ${total}${total === 0 ? " (N/A)" : ""}`;
}

function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined) {
    return "N/A";
  }
  return `${value.toFixed(2)} ms`;
}

function formatPairedInterval(interval: PairedInterval["interval"]): string {
  if (interval.lower === null || interval.upper === null) {
    return "N/A";
  }
  return `${formatPercent(interval.lower)} to ${formatPercent(interval.upper)}`;
}

async function loadAllComparisons(
  client: ApiClient,
  experimentId: string,
  signal: AbortSignal,
): Promise<ComparisonSummary[]> {
  const items: ComparisonSummary[] = [];
  let cursor: string | undefined;
  for (let page = 0; page < 10; page += 1) {
    const response = await client.listExperimentComparisons(
      experimentId,
      { limit: 200, cursor },
      signal,
    );
    items.push(...response.items);
    if (!response.next_cursor) {
      break;
    }
    cursor = response.next_cursor;
  }
  return items;
}

function PlotRow({
  label,
  value,
  interval,
  successes,
  total,
}: {
  label: string;
  value: number | null;
  interval: MetricInterval | null | undefined;
  successes: number;
  total: number;
}) {
  const percent = value === null ? null : Math.max(0, Math.min(100, value * 100));
  const intervalLabel = formatInterval(interval);
  return (
    <div className="plot-row">
      <div className="plot-label">
        <strong>{label}</strong> <span>{formatPercent(value)}</span>{" "}
        <span className="muted">({formatDenominator(successes, total)})</span>
      </div>
      <div
        className="plot-track"
        role="img"
        aria-label={`${label}: ${formatPercent(value)}, 95% Wilson interval ${intervalLabel}, 0 to 100 percent scale`}
      >
        {percent !== null ? (
          <div className="plot-bar" style={{ width: `${percent}%` }} />
        ) : (
          <span className="muted">N/A</span>
        )}
        {interval ? (
          <div
            className="plot-interval"
            style={{
              left: `${interval.lower * 100}%`,
              width: `${Math.max(0, (interval.upper - interval.lower) * 100)}%`,
            }}
          />
        ) : null}
      </div>
      <div className="plot-axis" aria-hidden="true">
        <span>0%</span>
        <span>50%</span>
        <span>100%</span>
      </div>
      <p className="muted">95% Wilson interval: {intervalLabel}</p>
    </div>
  );
}

function ConfusionTable({
  methodId,
  subgroup,
  metric,
}: {
  methodId: string;
  subgroup: string;
  metric: MetricSet;
}) {
  return (
    <article className="panel">
      <h3>
        <code>{methodId}</code>
      </h3>
      <div className="table-wrap">
        <table>
          <caption>
            Confusion matrix for {methodId} on subgroup {subgroup}
          </caption>
          <thead>
            <tr>
              <th scope="col">Actual / predicted</th>
              <th scope="col">Predicted positive</th>
              <th scope="col">Predicted negative</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">Actual positive</th>
              <td>TP {metric.confusion.tp}</td>
              <td>FN {metric.confusion.fn}</td>
            </tr>
            <tr>
              <th scope="row">Actual negative</th>
              <td>FP {metric.confusion.fp}</td>
              <td>TN {metric.confusion.tn}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p className="muted">
        Classified {metric.confusion.classified}; abstained {metric.counts.abstained}; eligible{" "}
        {metric.counts.eligible}; excluded {metric.counts.excluded}.
      </p>
    </article>
  );
}

function predictionFor(
  comparison: ComparisonSummary,
  methodId: string,
): Prediction | undefined {
  return comparison.predictions.find((prediction) => prediction.method === methodId);
}

function matchesSubgroup(comparison: ComparisonSummary, subgroup: string): boolean {
  if (subgroup === "all") {
    return true;
  }
  if (subgroup === "silent_regression") {
    return (
      comparison.predictions[0]?.ground_truth === "positive" &&
      comparison.baseline_task_outcome === "pass" &&
      comparison.candidate_task_outcome === "pass"
    );
  }
  if (subgroup === "safe_edits") {
    return comparison.predictions[0]?.ground_truth === "negative";
  }
  if (subgroup.startsWith("family:")) {
    return comparison.family_id === subgroup.slice("family:".length);
  }
  return true;
}

export function MethodComparisonScreen({
  client,
  route,
  navigate,
}: {
  client: ApiClient;
  route: MethodComparisonRoute;
  navigate: Navigate;
}) {
  const [experiments, setExperiments] = useState<ExperimentSummary[] | null>(null);
  const [experimentsError, setExperimentsError] = useState<unknown>(null);
  const [selectedId, setSelectedId] = useState(() => route.query.experiment ?? "");
  const [subgroup, setSubgroup] = useState(() => route.query.subgroup ?? "all");
  const [detail, setDetail] = useState<ExperimentSummary | null>(null);
  const [selectedMetrics, setSelectedMetrics] = useState<MetricsResponse | null>(null);
  const [runtime, setRuntime] = useState<ExperimentRuntime | null>(null);
  const [comparisons, setComparisons] = useState<ComparisonSummary[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [dataError, setDataError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [drilldownMethod, setDrilldownMethod] = useState("");
  const [drilldown, setDrilldown] = useState<"false_positive" | "false_negative" | null>(null);

  useEffect(() => {
    if (route.query.experiment) {
      setSelectedId(route.query.experiment);
    }
  }, [route.query.experiment]);

  useEffect(() => {
    if (route.query.subgroup) {
      setSubgroup(route.query.subgroup);
    }
  }, [route.query.subgroup]);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function loadExperiments() {
      setExperimentsError(null);
      try {
        const response = await client.listExperiments({ limit: 100 }, controller.signal);
        if (active) {
          setExperiments(response.items);
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setExperimentsError(caught);
        }
      }
    }
    void loadExperiments();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, reloadToken]);

  const completedExperiments = (experiments ?? []).filter((experiment) =>
    TERMINAL_EXPERIMENT_STATUSES.has(experiment.status),
  );

  useEffect(() => {
    if (selectedId || !experiments) {
      return;
    }
    const first = experiments.find((experiment) =>
      TERMINAL_EXPERIMENT_STATUSES.has(experiment.status),
    );
    if (first) {
      setSelectedId(first.experiment_id);
    }
  }, [experiments, selectedId]);

  useEffect(() => {
    if (!selectedId) {
      return;
    }
    const controller = new AbortController();
    let active = true;
    async function loadData() {
      setLoading(true);
      setDataError(null);
      try {
        const [experimentDetail, selected, runtimeResponse, comparisonRows] =
          await Promise.all([
            client.getExperiment(selectedId, controller.signal),
            client.getExperimentMetrics(selectedId, subgroup, controller.signal),
            client.getExperimentRuntime(selectedId, controller.signal),
            loadAllComparisons(client, selectedId, controller.signal),
          ]);
        if (!active) {
          return;
        }
        setDetail(experimentDetail);
        setSelectedMetrics(selected);
        setRuntime(runtimeResponse);
        setComparisons(comparisonRows);
        setDrilldownMethod((current) =>
          current && selected.methods[current]
            ? current
            : sortMethodIds(Object.keys(selected.methods))[0] ?? "",
        );
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setDataError(caught);
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    }
    void loadData();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, selectedId, subgroup, reloadToken]);

  function updateQuery(nextExperiment: string, nextSubgroup: string) {
    navigate(
      routeToHash(
        withQuery(route, { experiment: nextExperiment, subgroup: nextSubgroup }),
      ),
      { replace: true },
    );
  }

  function handleExperimentChange(nextId: string) {
    setSelectedId(nextId);
    setSubgroup("all");
    setDrilldown(null);
    setDrilldownMethod("");
    updateQuery(nextId, "");
  }

  function handleSubgroupChange(nextSubgroup: string) {
    setSubgroup(nextSubgroup);
    setDrilldown(null);
    updateQuery(selectedId, nextSubgroup);
  }

  if (experimentsError) {
    return (
      <div className="screen">
        <h1>Method comparison</h1>
        <ErrorPanel
          error={experimentsError}
          title="Could not load experiments"
          onRetry={() => setReloadToken((value) => value + 1)}
        />
      </div>
    );
  }

  if (!experiments) {
    return (
      <div className="screen">
        <h1>Method comparison</h1>
        <LoadingPanel label="Loading experiments..." />
      </div>
    );
  }

  if (dataError instanceof ApiError && dataError.status === 404) {
    return (
      <div className="screen">
        <div className="empty-state">
          <h1>Experiment not found</h1>
          <p>
            No experiment with ID <code>{selectedId}</code> exists in the local store.
          </p>
          <a className="button secondary" href="#/experiments">
            Back to experiments
          </a>
        </div>
      </div>
    );
  }

  const fullMetrics = detail?.metrics ?? null;
  const experimentChoices = [...completedExperiments];
  if (detail && !experimentChoices.some((item) => item.experiment_id === detail.experiment_id)) {
    experimentChoices.unshift(detail);
  }
  const familyIds = new Set<string>();
  if (fullMetrics) {
    for (const method of Object.values(fullMetrics.methods)) {
      for (const familyId of Object.keys(method.by_family)) {
        familyIds.add(familyId);
      }
    }
  }
  const familyOptions = [...familyIds].sort();

  if (experimentChoices.length === 0 && !selectedId) {
    return (
      <div className="screen">
        <div className="page-heading">
          <div>
            <p className="eyebrow">Method comparison</p>
            <h1>Method comparison</h1>
          </div>
        </div>
        <div className="empty-state">
          <h2>No completed experiments with finalized metrics yet</h2>
          <p>Run an experiment first, then compare stored method metrics and uncertainty here.</p>
          <a className="button primary" href="#/new-experiment">
            New Experiment
          </a>
        </div>
      </div>
    );
  }

  const methodIds = selectedMetrics ? sortMethodIds(Object.keys(selectedMetrics.methods)) : [];
  const activeDrilldownMethod =
    drilldownMethod && methodIds.includes(drilldownMethod)
      ? drilldownMethod
      : methodIds[0] ?? "";
  const drilldownMetric = activeDrilldownMethod
    ? selectedMetrics?.methods[activeDrilldownMethod] ?? null
    : null;
  const coverageValues = methodIds
    .map((methodId) => selectedMetrics?.methods[methodId]?.coverage)
    .filter((value): value is number => typeof value === "number");
  const coverageMismatch =
    coverageValues.length > 1 &&
    Math.max(...coverageValues) - Math.min(...coverageValues) > 0.05;

  const subgroupComparisons = (comparisons ?? []).filter((comparison) =>
    matchesSubgroup(comparison, subgroup),
  );
  const drilldownRows: Array<{ comparison: ComparisonSummary; prediction: Prediction }> = [];
  if (drilldown && activeDrilldownMethod) {
    for (const comparison of subgroupComparisons) {
      const prediction = predictionFor(comparison, activeDrilldownMethod);
      if (!prediction) {
        continue;
      }
      const truth = prediction.ground_truth;
      if (
        drilldown === "false_positive" &&
        truth === "negative" &&
        prediction.prediction === "positive"
      ) {
        drilldownRows.push({ comparison, prediction });
      }
      if (
        drilldown === "false_negative" &&
        truth === "positive" &&
        prediction.prediction === "negative"
      ) {
        drilldownRows.push({ comparison, prediction });
      }
    }
  }
  const expectedDrilldownCount =
    drilldown === "false_positive"
      ? drilldownMetric?.confusion.fp ?? null
      : drilldown === "false_negative"
        ? drilldownMetric?.confusion.fn ?? null
        : null;

  const discordantRows: Array<{
    comparison: ComparisonSummary;
    firstMethod: string;
    firstPrediction: Prediction;
    secondMethod: string;
    secondPrediction: Prediction;
  }> = [];
  for (const comparison of subgroupComparisons) {
    const predictions = methodIds
      .map((methodId) => ({ methodId, prediction: predictionFor(comparison, methodId) }))
      .filter(
        (item): item is { methodId: string; prediction: Prediction } =>
          item.prediction !== undefined,
      );
    for (let firstIndex = 0; firstIndex < predictions.length; firstIndex += 1) {
      for (let secondIndex = firstIndex + 1; secondIndex < predictions.length; secondIndex += 1) {
        const first = predictions[firstIndex];
        const second = predictions[secondIndex];
        if (first.prediction.prediction !== second.prediction.prediction) {
          discordantRows.push({
            comparison,
            firstMethod: first.methodId,
            firstPrediction: first.prediction,
            secondMethod: second.methodId,
            secondPrediction: second.prediction,
          });
        }
      }
    }
  }

  return (
    <div className="screen">
      <p>
        {selectedId ? (
          <a href={`#/experiments/${encodeURIComponent(selectedId)}`}>Back to experiment</a>
        ) : (
          <a href="#/experiments">Back to experiments</a>
        )}
      </p>
      <div className="page-heading">
        <div>
          <p className="eyebrow">Stored benchmark metrics</p>
          <h1>Method comparison</h1>
          <p className="lede">
            Compare stored detector metrics, raw confusion counts, intervals, coverage, paired
            differences, runtime, and recorded error evidence from the API.
          </p>
        </div>
        {detail ? <StatusBadge status={detail.status} /> : null}
      </div>

      <section className="panel" aria-labelledby="method-filters-heading">
        <h2 id="method-filters-heading">Select experiment and subgroup</h2>
        <div className="filter-grid">
          <label>
            Experiment
            <select
              value={selectedId}
              onChange={(event) => handleExperimentChange(event.target.value)}
            >
              {experimentChoices.map((experiment) => (
                <option key={experiment.experiment_id} value={experiment.experiment_id}>
                  {experiment.name} ({experiment.split}, {experiment.status})
                </option>
              ))}
            </select>
          </label>
          <label>
            Subgroup
            <select
              value={subgroup}
              onChange={(event) => handleSubgroupChange(event.target.value)}
            >
              <option value="all">All eligible rows</option>
              <option value="silent_regression">Silent regression</option>
              <option value="safe_edits">Safe edits</option>
              {familyOptions.map((familyId) => (
                <option key={familyId} value={`family:${familyId}`}>
                  Family {familyId}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p className="muted">
          Metrics come from stored API responses. The interface does not recompute canonical
          counts.
        </p>
      </section>

      {loading ? <LoadingPanel label="Loading stored metrics..." /> : null}
      {dataError ? (
        <ErrorPanel
          error={dataError}
          title="Could not load method metrics"
          onRetry={() => setReloadToken((value) => value + 1)}
        />
      ) : null}

      {!loading && !dataError && detail && selectedMetrics && fullMetrics && runtime ? (
        <>
          {selectedMetrics.partial ||
          selectedMetrics.status === "completed_with_errors" ||
          selectedMetrics.error_count > 0 ? (
            <p className="notice" role="note">
              This experiment is partial or contains errors. Metrics include only recorded
              comparisons; review the experiment page for recorded errors.
            </p>
          ) : null}
          {coverageMismatch ? (
            <p className="notice" role="note">
              Methods have materially different coverage in this subgroup. Compare recall and
              false-positive rates with caution instead of reading this as a leaderboard.
            </p>
          ) : null}

          <section aria-labelledby="metric-cards-heading">
            <h2 id="metric-cards-heading">Metric cards by method</h2>
            <div className="stack">
              {methodIds.map((methodId) => {
                const metric = selectedMetrics.methods[methodId];
                const intervals: MetricIntervals | undefined =
                  selectedMetrics.intervals?.[methodId];
                if (!metric) {
                  return (
                    <article key={methodId} className="panel">
                      <h3>
                        <code>{methodId}</code>
                      </h3>
                      <p className="muted">No metric rows are stored for this method and subgroup.</p>
                    </article>
                  );
                }
                const recallDenominator = metric.confusion.tp + metric.confusion.fn;
                const precisionDenominator = metric.confusion.tp + metric.confusion.fp;
                const fprDenominator = metric.confusion.fp + metric.confusion.tn;
                return (
                  <article key={methodId} className="panel">
                    <h3>
                      <code>{methodId}</code>
                    </h3>
                    <div className="card-grid">
                      <div className="card">
                        <h3>Recall</h3>
                        <p className="metric-value">{formatPercent(metric.recall)}</p>
                        <p className="muted">
                          Denominator: {formatDenominator(metric.confusion.tp, recallDenominator)}
                        </p>
                        <p className="muted">95% Wilson interval: {formatInterval(intervals?.recall)}</p>
                      </div>
                      <div className="card">
                        <h3>Precision</h3>
                        <p className="metric-value">{formatPercent(metric.precision)}</p>
                        <p className="muted">
                          Denominator:{" "}
                          {formatDenominator(metric.confusion.tp, precisionDenominator)}
                        </p>
                        <p className="muted">
                          95% Wilson interval: {formatInterval(intervals?.precision)}
                        </p>
                      </div>
                      <div className="card">
                        <h3>False-positive rate</h3>
                        <p className="metric-value">{formatPercent(metric.false_positive_rate)}</p>
                        <p className="muted">
                          Denominator: {formatDenominator(metric.confusion.fp, fprDenominator)}
                        </p>
                        <p className="muted">
                          95% Wilson interval: {formatInterval(intervals?.false_positive_rate)}
                        </p>
                      </div>
                      <div className="card">
                        <h3>Coverage</h3>
                        <p className="metric-value">{formatPercent(metric.coverage)}</p>
                        <p className="muted">
                          Denominator:{" "}
                          {formatDenominator(metric.counts.classified, metric.counts.eligible)}
                        </p>
                        <p className="muted">95% Wilson interval: {formatInterval(intervals?.coverage)}</p>
                      </div>
                      <div className="card">
                        <h3>Conservative recall</h3>
                        <p className="metric-value">{formatPercent(metric.conservative_recall)}</p>
                        <p className="muted">
                          Denominator:{" "}
                          {formatDenominator(metric.confusion.tp, metric.counts.positive_total)}
                        </p>
                        <p className="muted">
                          95% Wilson interval:{" "}
                          {formatInterval(intervals?.conservative_recall)}
                        </p>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          </section>

          <section aria-labelledby="confusion-matrices-heading">
            <h2 id="confusion-matrices-heading">Confusion matrices</h2>
            <div className="card-grid">
              {methodIds.map((methodId) => {
                const metric = selectedMetrics.methods[methodId];
                return metric ? (
                  <ConfusionTable
                    key={methodId}
                    methodId={methodId}
                    subgroup={subgroup}
                    metric={metric}
                  />
                ) : null;
              })}
            </div>
          </section>

          <section className="panel" aria-labelledby="metric-plots-heading">
            <h2 id="metric-plots-heading">Detection recall and false-positive rate plots</h2>
            <div className="plot-grid">
              {methodIds.map((methodId) => {
                const metric = selectedMetrics.methods[methodId];
                if (!metric) {
                  return null;
                }
                const intervals = selectedMetrics.intervals?.[methodId];
                return (
                  <figure key={methodId} className="plot-panel">
                    <figcaption>
                      <code>{methodId}</code> on 0-100% scale
                    </figcaption>
                    <PlotRow
                      label="Detection recall"
                      value={metric.recall}
                      interval={intervals?.recall}
                      successes={metric.confusion.tp}
                      total={metric.confusion.tp + metric.confusion.fn}
                    />
                    <PlotRow
                      label="False-positive rate"
                      value={metric.false_positive_rate}
                      interval={intervals?.false_positive_rate}
                      successes={metric.confusion.fp}
                      total={metric.confusion.fp + metric.confusion.tn}
                    />
                  </figure>
                );
              })}
            </div>
          </section>

          <section className="panel" aria-labelledby="paired-differences-heading">
            <h2 id="paired-differences-heading">Paired differences</h2>
            {subgroup !== "all" ? (
              <p className="muted">
                Paired bootstrap intervals are computed by the experiment runner on the full
                eligible experiment rows and are not recomputed for the selected subgroup.
              </p>
            ) : null}
            {selectedMetrics.paired.length === 0 ? (
              <p className="muted">No paired intervals are stored for this experiment.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">First method</th>
                      <th scope="col">Second method</th>
                      <th scope="col">Statistic</th>
                      <th scope="col">Point estimate</th>
                      <th scope="col">95% interval</th>
                      <th scope="col">Clusters</th>
                      <th scope="col">Replicates</th>
                      <th scope="col">Seed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedMetrics.paired.map((item, index) => (
                      <tr key={`${item.first_method}-${item.second_method}-${item.statistic}-${index}`}>
                        <td>
                          <code>{item.first_method}</code>
                        </td>
                        <td>
                          <code>{item.second_method}</code>
                        </td>
                        <td>{item.statistic}</td>
                        <td>{formatPercent(item.interval.point_estimate)}</td>
                        <td>{formatPairedInterval(item.interval)}</td>
                        <td>{item.interval.clusters ?? "N/A"}</td>
                        <td>
                          {item.interval.replicates ?? "N/A"}
                          {item.interval.defined_replicates !== null
                            ? ` (${item.interval.defined_replicates} defined)`
                            : ""}
                        </td>
                        <td>{item.interval.seed ?? "N/A"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="panel" aria-labelledby="runtime-heading">
            <h2 id="runtime-heading">Runtime</h2>
            <div className="card-grid">
              <article className="card">
                <h3>Wall time median</h3>
                <p className="metric-value">{formatMs(runtime.wall_time_ms.median_ms)}</p>
                <p className="muted">{runtime.wall_time_ms.count} recorded runs</p>
              </article>
              <article className="card">
                <h3>Wall time p95</h3>
                <p className="metric-value">{formatMs(runtime.wall_time_ms.p95_ms)}</p>
                <p className="muted">{runtime.wall_time_ms.count} recorded runs</p>
              </article>
              <article className="card">
                <h3>Checker median</h3>
                <p className="metric-value">{formatMs(runtime.checker_time_ms.median_ms)}</p>
                <p className="muted">{runtime.checker_time_ms.count} recorded runs</p>
              </article>
              <article className="card">
                <h3>Checker p95</h3>
                <p className="metric-value">{formatMs(runtime.checker_time_ms.p95_ms)}</p>
                <p className="muted">{runtime.checker_time_ms.count} recorded runs</p>
              </article>
            </div>
            <p className="muted">
              {runtime.percentile_method}. {runtime.hardware_note}
            </p>
          </section>

          <section className="panel" aria-labelledby="coverage-heading">
            <h2 id="coverage-heading">Coverage, abstentions, and exclusions</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Method</th>
                    <th scope="col">Eligible</th>
                    <th scope="col">Classified</th>
                    <th scope="col">Abstained</th>
                    <th scope="col">Abstention rate</th>
                    <th scope="col">Coverage</th>
                    <th scope="col">Excluded</th>
                    <th scope="col">Baseline defective (overall)</th>
                    <th scope="col">Unknown (overall)</th>
                    <th scope="col">Invalid fixture (overall)</th>
                  </tr>
                </thead>
                <tbody>
                  {methodIds.map((methodId) => {
                    const metric = selectedMetrics.methods[methodId];
                    const excluded = fullMetrics.methods[methodId]?.excluded_by_label ?? {};
                    return (
                      <tr key={methodId}>
                        <th scope="row">
                          <code>{methodId}</code>
                        </th>
                        <td>{metric?.counts.eligible ?? "N/A"}</td>
                        <td>{metric?.counts.classified ?? "N/A"}</td>
                        <td>{metric?.counts.abstained ?? "N/A"}</td>
                        <td>{formatPercent(metric?.abstention_rate)}</td>
                        <td>{formatPercent(metric?.coverage)}</td>
                        <td>{metric?.counts.excluded ?? "N/A"}</td>
                        <td>{excluded.baseline_defective ?? 0}</td>
                        <td>{excluded.unknown ?? 0}</td>
                        <td>{excluded.invalid_fixture ?? 0}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel" aria-labelledby="drilldown-heading">
            <h2 id="drilldown-heading">Error drilldown</h2>
            <div className="filter-grid">
              <label>
                Drilldown method
                <select
                  value={activeDrilldownMethod}
                  onChange={(event) => {
                    setDrilldownMethod(event.target.value);
                    setDrilldown(null);
                  }}
                >
                  {methodIds.map((methodId) => (
                    <option key={methodId} value={methodId}>
                      {methodId}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <div className="button-row">
              <button
                type="button"
                className="button secondary"
                aria-pressed={drilldown === "false_positive"}
                onClick={() => setDrilldown("false_positive")}
              >
                False positives ({drilldownMetric?.confusion.fp ?? "N/A"})
              </button>
              <button
                type="button"
                className="button secondary"
                aria-pressed={drilldown === "false_negative"}
                onClick={() => setDrilldown("false_negative")}
              >
                False negatives ({drilldownMetric?.confusion.fn ?? "N/A"})
              </button>
            </div>
            {drilldown === null ? (
              <p className="muted">
                Choose false positives or false negatives to review the recorded comparison
                evidence.
              </p>
            ) : (
              <>
                <p className="muted" role="status" aria-live="polite">
                  Showing {drilldownRows.length} recorded cases. API confusion count:{" "}
                  {expectedDrilldownCount ?? "N/A"}.
                </p>
                {expectedDrilldownCount !== null &&
                drilldownRows.length !== expectedDrilldownCount ? (
                  <p className="notice" role="note">
                    The loaded comparison rows do not match the API confusion count. Treat this
                    drilldown as incomplete.
                  </p>
                ) : null}
                {drilldownRows.length === 0 ? (
                  <div className="empty-state">
                    <h3>
                      No {drilldown === "false_positive" ? "false positives" : "false negatives"}{" "}
                      in this subgroup
                    </h3>
                    <p>
                      The selected method has no recorded cases of this error type in the selected
                      subgroup.
                    </p>
                  </div>
                ) : (
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">Pair / scenario</th>
                          <th scope="col">Seed</th>
                          <th scope="col">Family</th>
                          <th scope="col">Label</th>
                          <th scope="col">Prediction</th>
                          <th scope="col">Task B/C</th>
                          <th scope="col">Reason</th>
                          <th scope="col">Evidence</th>
                          <th scope="col">Comparison</th>
                        </tr>
                      </thead>
                      <tbody>
                        {drilldownRows.map(({ comparison, prediction }) => (
                          <tr key={`${comparison.comparison_id}-${prediction.method}`}>
                            <td>
                              <code>{comparison.pair_id}</code>
                              <div className="muted">{comparison.scenario_id}</div>
                            </td>
                            <td>{comparison.seed}</td>
                            <td>{comparison.family_id}</td>
                            <td>{prediction.ground_truth ?? "unknown"}</td>
                            <td>{prediction.prediction}</td>
                            <td>
                              {comparison.baseline_task_outcome ?? "N/A"} /{" "}
                              {comparison.candidate_task_outcome ?? "N/A"}
                            </td>
                            <td>{prediction.reason}</td>
                            <td>
                              {prediction.evidence.length === 0 ? (
                                <span className="muted">None</span>
                              ) : (
                                <details>
                                  <summary>{prediction.evidence.length} evidence item(s)</summary>
                                  <JsonBlock
                                    value={prediction.evidence}
                                    label={`Evidence JSON for ${comparison.comparison_id} ${prediction.method}`}
                                  />
                                </details>
                              )}
                            </td>
                            <td>
                              <a
                                href={`#/comparisons/${encodeURIComponent(comparison.comparison_id)}`}
                              >
                                Open comparison
                              </a>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}
          </section>

          <section className="panel" aria-labelledby="discordant-heading">
            <h2 id="discordant-heading">Discordant cases</h2>
            <p className="muted">
              Recorded rows where selected method predictions differ. Abstentions appear as
              coverage differences, not as classification errors.
            </p>
            {discordantRows.length === 0 ? (
              <p className="muted">No discordant cases were recorded in this subgroup.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Pair / scenario</th>
                      <th scope="col">Seed</th>
                      <th scope="col">Methods</th>
                      <th scope="col">Predictions</th>
                      <th scope="col">Label</th>
                      <th scope="col">Comparison</th>
                    </tr>
                  </thead>
                  <tbody>
                    {discordantRows.map((row, index) => (
                      <tr
                        key={`${row.comparison.comparison_id}-${row.firstMethod}-${row.secondMethod}-${index}`}
                      >
                        <td>
                          <code>{row.comparison.pair_id}</code>
                          <div className="muted">{row.comparison.scenario_id}</div>
                        </td>
                        <td>{row.comparison.seed}</td>
                        <td>
                          <code>{row.firstMethod}</code> vs <code>{row.secondMethod}</code>
                        </td>
                        <td>
                          {row.firstPrediction.prediction} vs {row.secondPrediction.prediction}
                        </td>
                        <td>{row.firstPrediction.ground_truth ?? "unknown"}</td>
                        <td>
                          <a
                            href={`#/comparisons/${encodeURIComponent(row.comparison.comparison_id)}`}
                          >
                            Open comparison
                          </a>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="panel" aria-labelledby="limits-heading">
            <h2 id="limits-heading">Limits</h2>
            <ul className="plain-rules">
              <li>
                Synthetic corpus only. These measurements are not production safety claims or
                certifications.
              </li>
              <li>
                Sample size: {selectedMetrics.planned_count} planned,{" "}
                {selectedMetrics.completed_count} completed, {selectedMetrics.error_count} errors;{" "}
                {comparisons?.length ?? 0} comparison rows loaded for drilldown.
              </li>
              <li>
                Paired intervals resample scenario-family clusters. Family grouping can hide
                within-family variation and is unstable with few clusters.
              </li>
              <li>
                Results do not generalize beyond the frozen corpus, scenarios, contracts, and
                labels.
              </li>
              <li>
                Methods with materially different coverage are not directly comparable as a
                leaderboard; check coverage and abstention counts before comparing rates.
              </li>
            </ul>
            {coverageMismatch ? (
              <p className="notice" role="note">
                Methods have materially different coverage in this subgroup; compare recall and
                FPR with caution.
              </p>
            ) : null}
          </section>
        </>
      ) : null}
    </div>
  );
}
