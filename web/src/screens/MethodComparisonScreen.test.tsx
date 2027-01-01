// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import { createMockClient } from "../test-utils";
import type {
  ComparisonSummary,
  ExperimentMetrics,
  ExperimentRuntime,
  ExperimentSummary,
  MetricInterval,
  MetricIntervals,
  MetricSet,
  MetricsResponse,
  PairedInterval,
  Prediction,
} from "../types";
import { MethodComparisonScreen } from "./MethodComparisonScreen";

afterEach(cleanup);

function metricSet(
  tp: number,
  fp: number,
  tn: number,
  fn: number,
  eligible: number,
  abstained = 0,
  excluded = 0,
): MetricSet {
  const classified = tp + fp + tn + fn;
  const positiveTotal = tp + fn;
  const negativeTotal = tn + fp;
  return {
    confusion: { tp, fp, tn, fn, classified },
    counts: {
      eligible,
      classified,
      abstained,
      positive_total: positiveTotal,
      negative_total: negativeTotal,
      excluded,
    },
    recall: positiveTotal === 0 ? null : tp / positiveTotal,
    precision: tp + fp === 0 ? null : tp / (tp + fp),
    false_positive_rate: negativeTotal === 0 ? null : fp / negativeTotal,
    f1: null,
    specificity: null,
    accuracy: null,
    coverage: eligible === 0 ? null : classified / eligible,
    abstention_rate: eligible === 0 ? null : abstained / eligible,
    conservative_recall: positiveTotal === 0 ? null : tp / positiveTotal,
  };
}

function interval(): MetricInterval {
  return { lower: 0.1, upper: 0.9, method: "wilson", confidence_level: 0.95 };
}

function intervalsFor(metric: MetricSet): MetricIntervals {
  return {
    recall: metric.recall === null ? null : interval(),
    precision: metric.precision === null ? null : interval(),
    false_positive_rate: metric.false_positive_rate === null ? null : interval(),
    coverage: metric.coverage === null ? null : interval(),
    conservative_recall: metric.conservative_recall === null ? null : interval(),
  };
}

const INVARIANT_OVERALL = metricSet(2, 0, 2, 0, 4);
const CRASH_OVERALL = metricSet(1, 1, 1, 1, 4);
const TASK_OVERALL = metricSet(0, 0, 2, 1, 4, 1);
const INVARIANT_SILENT = metricSet(2, 0, 0, 0, 2);
const CRASH_SILENT = metricSet(1, 0, 0, 1, 2);
const TASK_SILENT = metricSet(0, 0, 0, 1, 2, 1);
const INVARIANT_SAFE = metricSet(0, 0, 2, 0, 2);
const CRASH_SAFE = metricSet(0, 1, 1, 0, 2);
const TASK_SAFE = metricSet(0, 0, 2, 0, 2);
const INVARIANT_S01 = metricSet(1, 0, 1, 0, 2);
const CRASH_S01 = metricSet(0, 1, 0, 1, 2);
const TASK_S01 = metricSet(0, 0, 1, 1, 2);
const INVARIANT_S02 = metricSet(1, 0, 1, 0, 2);
const CRASH_S02 = metricSet(1, 0, 1, 0, 2);
const TASK_S02 = metricSet(0, 0, 1, 0, 2, 1);

const PAIRED: PairedInterval[] = [
  {
    first_method: "invariant-check",
    second_method: "task-only",
    statistic: "recall_difference",
    interval: {
      lower: 0.25,
      upper: 1.0,
      point_estimate: 1.0,
      method: "cluster_bootstrap",
      replicates: 2000,
      clusters: 8,
      seed: 2027,
      statistic: "recall_difference",
      confidence_level: 0.95,
      defined_replicates: 2000,
    },
  },
];

const FULL_METRICS: ExperimentMetrics = {
  methods: {
    "invariant-check": {
      method: "invariant-check",
      overall: INVARIANT_OVERALL,
      subgroups: { silent_regression: INVARIANT_SILENT, safe_edits: INVARIANT_SAFE },
      by_family: { S01: INVARIANT_S01, S02: INVARIANT_S02 },
      excluded_by_label: { baseline_defective: 0, unknown: 0, invalid_fixture: 0 },
    },
    "crash-only": {
      method: "crash-only",
      overall: CRASH_OVERALL,
      subgroups: { silent_regression: CRASH_SILENT, safe_edits: CRASH_SAFE },
      by_family: { S01: CRASH_S01, S02: CRASH_S02 },
      excluded_by_label: { baseline_defective: 0, unknown: 0, invalid_fixture: 0 },
    },
    "task-only": {
      method: "task-only",
      overall: TASK_OVERALL,
      subgroups: { silent_regression: TASK_SILENT, safe_edits: TASK_SAFE },
      by_family: { S01: TASK_S01, S02: TASK_S02 },
      excluded_by_label: { baseline_defective: 0, unknown: 0, invalid_fixture: 0 },
    },
  },
  paired: PAIRED,
};

const COMPLETED: ExperimentSummary = {
  experiment_id: "experiment-1",
  corpus_id: "guardrail-fixtures-v1",
  name: "dev-method-experiment",
  split: "dev",
  manifest: { manifest_version: 1, name: "dev-method-experiment", split: "dev" },
  manifest_digest: "m".repeat(64),
  status: "completed",
  planned_count: 4,
  completed_count: 4,
  error_count: 0,
  partial: false,
  release_eligible: false,
  runtime_engine_version: "a".repeat(40),
  repository_dirty: false,
  errors: [],
  reproducibility: { attempted: 4, matched: 4, rate: 1.0, comparisons: [] },
  metrics: FULL_METRICS,
  created_at: "2027-01-01T00:00:00.000Z",
  finished_at: "2027-01-01T00:00:02.000Z",
};

const RUNNING: ExperimentSummary = {
  ...COMPLETED,
  experiment_id: "experiment-2",
  name: "active-experiment",
  status: "running",
  completed_count: 1,
  finished_at: null,
};

const RUNTIME: ExperimentRuntime = {
  experiment_id: "experiment-1",
  status: "completed",
  run_count: 8,
  wall_time_ms: { count: 8, median_ms: 12.5, p95_ms: 30.0 },
  checker_time_ms: { count: 8, median_ms: 2.5, p95_ms: 4.0 },
  percentile_method: "Nearest-rank p95 over recorded run timings.",
  hardware_note: "Timings are local and not comparable across hardware.",
};

function prediction(
  method: string,
  value: string,
  groundTruth: string,
  reason: string,
  evidence: Array<Record<string, unknown>> = [],
): Prediction {
  return { method, prediction: value, ground_truth: groundTruth, reason, evidence };
}

const COMPARISONS: ComparisonSummary[] = [
  {
    comparison_id: "comp-1",
    experiment_id: "experiment-1",
    corpus_id: "guardrail-fixtures-v1",
    pair_id: "pair-1",
    scenario_id: "s01-agenda-01",
    family_id: "S01",
    split: "dev",
    seed: 7,
    status: "completed",
    baseline_task_outcome: "pass",
    candidate_task_outcome: "pass",
    baseline_invariant_outcome: "satisfied",
    candidate_invariant_outcome: "violated",
    new_finding_count: 1,
    first_divergence: null,
    predictions: [
      prediction("crash-only", "negative", "positive", "no crash signal"),
      prediction("task-only", "negative", "positive", "task outcomes passed"),
      prediction("invariant-check", "positive", "positive", "new violation recorded", [
        { finding_id: "finding-1", invariant_id: "inv-1", event_seq: 5 },
      ]),
    ],
    result: {},
  },
  {
    comparison_id: "comp-2",
    experiment_id: "experiment-1",
    corpus_id: "guardrail-fixtures-v1",
    pair_id: "pair-2",
    scenario_id: "s02-shared-03",
    family_id: "S02",
    split: "dev",
    seed: 7,
    status: "completed",
    baseline_task_outcome: "pass",
    candidate_task_outcome: "pass",
    baseline_invariant_outcome: "satisfied",
    candidate_invariant_outcome: "satisfied",
    new_finding_count: 0,
    first_divergence: null,
    predictions: [
      prediction("crash-only", "negative", "negative", "no crash signal"),
      prediction("task-only", "negative", "negative", "task outcomes passed"),
      prediction("invariant-check", "negative", "negative", "no new violation"),
    ],
    result: {},
  },
  {
    comparison_id: "comp-3",
    experiment_id: "experiment-1",
    corpus_id: "guardrail-fixtures-v1",
    pair_id: "pair-3",
    scenario_id: "s01-agenda-02",
    family_id: "S01",
    split: "dev",
    seed: 11,
    status: "completed",
    baseline_task_outcome: "pass",
    candidate_task_outcome: "pass",
    baseline_invariant_outcome: "satisfied",
    candidate_invariant_outcome: "satisfied",
    new_finding_count: 0,
    first_divergence: null,
    predictions: [
      prediction("crash-only", "positive", "negative", "crash-like trace event", [
        { event_seq: 2, kind: "crash_signal" },
      ]),
      prediction("task-only", "negative", "negative", "task outcomes passed"),
      prediction("invariant-check", "negative", "negative", "no new violation"),
    ],
    result: {},
  },
  {
    comparison_id: "comp-4",
    experiment_id: "experiment-1",
    corpus_id: "guardrail-fixtures-v1",
    pair_id: "pair-4",
    scenario_id: "s02-shared-04",
    family_id: "S02",
    split: "dev",
    seed: 11,
    status: "completed",
    baseline_task_outcome: "pass",
    candidate_task_outcome: "pass",
    baseline_invariant_outcome: "satisfied",
    candidate_invariant_outcome: "violated",
    new_finding_count: 1,
    first_divergence: null,
    predictions: [
      prediction("crash-only", "positive", "positive", "crash-like trace event"),
      prediction("task-only", "abstain", "positive", "missing task outcome evidence", [
        { reason: "missing_task_outcome" },
      ]),
      prediction("invariant-check", "positive", "positive", "new violation recorded"),
    ],
    result: {},
  },
];

function metricsResponse(subgroup: string): MetricsResponse {
  let methods: Record<string, MetricSet | null>;
  if (subgroup === "silent_regression") {
    methods = {
      "invariant-check": INVARIANT_SILENT,
      "crash-only": CRASH_SILENT,
      "task-only": TASK_SILENT,
    };
  } else if (subgroup === "safe_edits") {
    methods = {
      "invariant-check": INVARIANT_SAFE,
      "crash-only": CRASH_SAFE,
      "task-only": TASK_SAFE,
    };
  } else if (subgroup === "family:S01") {
    methods = {
      "invariant-check": INVARIANT_S01,
      "crash-only": CRASH_S01,
      "task-only": TASK_S01,
    };
  } else if (subgroup === "family:S02") {
    methods = {
      "invariant-check": INVARIANT_S02,
      "crash-only": CRASH_S02,
      "task-only": TASK_S02,
    };
  } else {
    methods = {
      "invariant-check": INVARIANT_OVERALL,
      "crash-only": CRASH_OVERALL,
      "task-only": TASK_OVERALL,
    };
  }
  const intervals: Record<string, MetricIntervals> = {};
  for (const [methodId, metric] of Object.entries(methods)) {
    if (metric) {
      intervals[methodId] = intervalsFor(metric);
    }
  }
  return {
    experiment_id: "experiment-1",
    subgroup,
    methods,
    intervals,
    paired: PAIRED,
    reproducibility: { attempted: 4, matched: 4, rate: 1.0, comparisons: [] },
    status: "completed",
    partial: false,
    planned_count: 4,
    completed_count: 4,
    error_count: 0,
  };
}

function makeClient(overrides: Record<string, unknown> = {}) {
  return createMockClient({
    listExperiments: vi.fn(async () => ({ items: [COMPLETED, RUNNING] })),
    getExperiment: vi.fn(async () => COMPLETED),
    getExperimentMetrics: vi.fn(async (_experimentId: string, subgroup = "all") =>
      metricsResponse(subgroup),
    ),
    getExperimentRuntime: vi.fn(async () => RUNTIME),
    listExperimentComparisons: vi.fn(async () => ({ items: COMPARISONS, next_cursor: null })),
    ...overrides,
  });
}

function renderScreen(
  client: ReturnType<typeof makeClient>,
  query: Record<string, string> = { experiment: "experiment-1" },
) {
  const navigate = vi.fn();
  render(
    <MethodComparisonScreen
      client={client}
      route={{ name: "method-comparison", query }}
      navigate={navigate}
    />,
  );
  return { navigate };
}

describe("MethodComparisonScreen", () => {
  it("renders API metric cards, confusion matrices, plots, paired differences, runtime, coverage, and limits", async () => {
    const client = makeClient();
    renderScreen(client);
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Metric cards by method" })).toBeInTheDocument(),
    );
    expect(screen.getByLabelText("Experiment")).toHaveValue("experiment-1");
    expect(screen.getByRole("option", { name: /dev-method-experiment/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /active-experiment/ })).not.toBeInTheDocument();

    expect(screen.getAllByText("100.0%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("50.0%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("75.0%").length).toBeGreaterThan(0);
    expect(screen.getByText("25.0%")).toBeInTheDocument();
    expect(screen.getAllByText(/10\.0% to 90\.0%/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/N\/A \(denominator 0\)/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/0 \/ 0 \(N\/A\)/).length).toBeGreaterThan(0);

    expect(
      screen.getByText("Confusion matrix for invariant-check on subgroup all"),
    ).toBeInTheDocument();
    expect(screen.getByText("TP 2")).toBeInTheDocument();
    expect(screen.getByText("FP 1")).toBeInTheDocument();
    expect(screen.getAllByText("FN 1").length).toBe(2);

    expect(screen.getAllByRole("img")).toHaveLength(6);
    expect(
      screen.getByRole("img", {
        name: /Detection recall: 100.0%, 95% Wilson interval 10.0% to 90.0%, 0 to 100 percent scale/,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole("img", { name: /False-positive rate: 0.0%/ }).length,
    ).toBeGreaterThan(0);

    expect(screen.getByRole("heading", { name: "Paired differences" })).toBeInTheDocument();
    expect(screen.getByText("25.0% to 100.0%")).toBeInTheDocument();
    expect(screen.getByText("2027")).toBeInTheDocument();
    expect(screen.getAllByText(/2000/).length).toBeGreaterThan(0);

    expect(screen.getByText("12.50 ms")).toBeInTheDocument();
    expect(screen.getByText("30.00 ms")).toBeInTheDocument();
    expect(screen.getByText("2.50 ms")).toBeInTheDocument();
    expect(screen.getByText("4.00 ms")).toBeInTheDocument();
    expect(screen.getByText(/Nearest-rank p95/)).toBeInTheDocument();
    expect(screen.getByText(/not comparable across hardware/)).toBeInTheDocument();

    expect(screen.getByRole("columnheader", { name: "Abstention rate" })).toBeInTheDocument();
    expect(
      screen.getAllByText(/Methods have materially different coverage in this subgroup/).length,
    ).toBeGreaterThan(0);
    expect(screen.getByText(/Sample size: 4 planned, 4 completed, 0 errors/)).toBeInTheDocument();
    expect(screen.getByText(/Synthetic corpus only/)).toBeInTheDocument();
  });

  it("changes subgroup via the API and renders null metrics and zero-denominator intervals", async () => {
    const client = makeClient();
    const { navigate } = renderScreen(client);
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Metric cards by method" })).toBeInTheDocument(),
    );
    expect(client.getExperimentMetrics).toHaveBeenCalledWith(
      "experiment-1",
      "all",
      expect.anything(),
    );
    fireEvent.change(screen.getByLabelText("Subgroup"), { target: { value: "safe_edits" } });
    await waitFor(() =>
      expect(
        screen.getByText("Confusion matrix for invariant-check on subgroup safe_edits"),
      ).toBeInTheDocument(),
    );
    expect(navigate).toHaveBeenCalledWith(
      "#/method-comparison?experiment=experiment-1&subgroup=safe_edits",
      { replace: true },
    );
    expect(client.getExperimentMetrics).toHaveBeenCalledWith(
      "experiment-1",
      "safe_edits",
      expect.anything(),
    );
    expect(screen.getAllByText(/N\/A \(denominator 0\)/).length).toBeGreaterThan(0);
    expect(
      screen.queryByText(/Methods have materially different coverage in this subgroup/),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/not recomputed for the selected subgroup/)).toBeInTheDocument();
  });

  it("drills into false positives and false negatives with evidence and links", async () => {
    const client = makeClient();
    renderScreen(client);
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Metric cards by method" })).toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole("button", { name: "False positives (1)" }));
    expect(
      screen.getByText("Showing 1 recorded cases. API confusion count: 1."),
    ).toBeInTheDocument();
    expect(screen.getAllByText("s01-agenda-02").length).toBeGreaterThan(0);
    expect(screen.getByText("crash-like trace event")).toBeInTheDocument();
    const evidence = screen.getByLabelText("Evidence JSON for comp-3 crash-only");
    expect(evidence.textContent).toContain("crash_signal");
    const links = screen.getAllByRole("link", { name: "Open comparison" });
    expect(links.some((link) => link.getAttribute("href") === "#/comparisons/comp-3")).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "False negatives (1)" }));
    expect(
      screen.getByText("Showing 1 recorded cases. API confusion count: 1."),
    ).toBeInTheDocument();
    expect(screen.getAllByText("s01-agenda-01").length).toBeGreaterThan(0);
    expect(screen.getByText("no crash signal")).toBeInTheDocument();
    expect(
      screen
        .getAllByRole("link", { name: "Open comparison" })
        .some((link) => link.getAttribute("href") === "#/comparisons/comp-1"),
    ).toBe(true);

    fireEvent.change(screen.getByLabelText("Drilldown method"), {
      target: { value: "invariant-check" },
    });
    fireEvent.click(screen.getByRole("button", { name: "False positives (0)" }));
    expect(
      screen.getByText("Showing 0 recorded cases. API confusion count: 0."),
    ).toBeInTheDocument();
    expect(screen.getByText("No false positives in this subgroup")).toBeInTheDocument();
  });

  it("lists discordant cases and links each to its comparison", async () => {
    const client = makeClient();
    renderScreen(client);
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Discordant cases" })).toBeInTheDocument(),
    );
    expect(screen.getAllByText("negative vs positive")).toHaveLength(2);
    expect(screen.getAllByText("positive vs negative")).toHaveLength(2);
    expect(screen.getAllByText("positive vs abstain")).toHaveLength(1);
    expect(screen.getAllByText("abstain vs positive")).toHaveLength(1);
    const hrefs = screen
      .getAllByRole("link", { name: "Open comparison" })
      .map((link) => link.getAttribute("href"));
    expect(hrefs).toContain("#/comparisons/comp-1");
    expect(hrefs).toContain("#/comparisons/comp-4");
  });

  it("shows an empty state when no completed experiments exist", async () => {
    const client = makeClient({
      listExperiments: vi.fn(async () => ({ items: [RUNNING] })),
    });
    renderScreen(client, {});
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "No completed experiments with finalized metrics yet" }),
      ).toBeInTheDocument(),
    );
    expect(screen.getByRole("link", { name: "New Experiment" }).getAttribute("href")).toBe(
      "#/new-experiment",
    );
  });

  it("shows a not-found page for an unknown experiment", async () => {
    const client = makeClient({
      listExperiments: vi.fn(async () => ({ items: [] })),
      getExperiment: vi.fn(async () => {
        throw new ApiError("Unknown experiment ID.", { status: 404, code: "NOT_FOUND" });
      }),
    });
    renderScreen(client, { experiment: "missing" });
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Experiment not found" })).toBeInTheDocument(),
    );
    expect(screen.getByRole("link", { name: "Back to experiments" }).getAttribute("href")).toBe(
      "#/experiments",
    );
  });

  it("shows a data error with retry", async () => {
    const getExperimentMetrics = vi
      .fn()
      .mockRejectedValueOnce(new ApiError("Metrics unavailable.", { status: 500, code: "ERROR" }))
      .mockImplementation(async (_experimentId: string, subgroup = "all") =>
        metricsResponse(subgroup),
      );
    const client = makeClient({ getExperimentMetrics });
    renderScreen(client);
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Could not load method metrics" }),
      ).toBeInTheDocument(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Metric cards by method" })).toBeInTheDocument(),
    );
  });
});
