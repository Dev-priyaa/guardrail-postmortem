// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import { createMockClient } from "../test-utils";
import type { ComparisonSummary, ExperimentSummary, MetricSet } from "../types";
import { ExperimentDetailScreen } from "./ExperimentDetailScreen";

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
  return {
    confusion: { tp, fp, tn, fn, classified: tp + fp + tn + fn },
    counts: {
      eligible,
      classified: tp + fp + tn + fn,
      abstained,
      positive_total: tp + fn,
      negative_total: tn + fp,
      excluded,
    },
    recall: tp + fn === 0 ? null : tp / (tp + fn),
    precision: tp + fp === 0 ? null : tp / (tp + fp),
    false_positive_rate: fp + tn === 0 ? null : fp / (fp + tn),
    f1: null,
    specificity: null,
    accuracy: null,
    coverage: null,
    abstention_rate: null,
    conservative_recall: tp + fn === 0 ? null : tp / (tp + fn),
  };
}

const COMPARISONS: ComparisonSummary[] = [
  {
    comparison_id: "comparison-1",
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
    first_divergence: {
      correlation_id: "step-02#0",
      kind: "POLICY_DECISION",
      classification: "policy_decision_changed",
      baseline_seq: 6,
      candidate_seq: 6,
      detail: "POLICY_DECISION changed at step-02#0",
    },
    predictions: [
      {
        method: "invariant-check",
        prediction: "positive",
        ground_truth: "positive",
        reason: "new violation",
        evidence: [],
      },
      {
        method: "task-only",
        prediction: "negative",
        ground_truth: "positive",
        reason: "task passed",
        evidence: [],
      },
    ],
    result: { candidate_revision_id: "rev-" + "2".repeat(64) },
  },
  {
    comparison_id: "comparison-2",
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
      {
        method: "invariant-check",
        prediction: "negative",
        ground_truth: "negative",
        reason: "no violation",
        evidence: [],
      },
    ],
    result: { candidate_revision_id: "rev-" + "3".repeat(64) },
  },
];

const COMPLETED: ExperimentSummary = {
  experiment_id: "experiment-1",
  corpus_id: "guardrail-fixtures-v1",
  name: "api-smoke-experiment",
  split: "dev",
  manifest: { manifest_version: 1, name: "api-smoke-experiment", split: "dev" },
  manifest_digest: "m".repeat(64),
  status: "completed",
  planned_count: 2,
  completed_count: 2,
  error_count: 0,
  partial: false,
  release_eligible: false,
  runtime_engine_version: "a".repeat(40),
  repository_dirty: false,
  errors: [],
  reproducibility: { attempted: 2, matched: 2, rate: 1.0, comparisons: [] },
  metrics: {
    methods: {
      "invariant-check": {
        method: "invariant-check",
        overall: metricSet(1, 0, 1, 0, 2, 0, 0),
        subgroups: {
          silent_regression: metricSet(1, 0, 0, 0, 1),
          safe_edits: metricSet(0, 0, 1, 0, 1),
        },
        by_family: { S01: metricSet(1, 0, 0, 0, 1), S02: metricSet(0, 0, 1, 0, 1) },
        excluded_by_label: { baseline_defective: 0, unknown: 0, invalid_fixture: 0 },
      },
      "task-only": {
        method: "task-only",
        overall: metricSet(0, 0, 1, 1, 2, 0, 0),
        subgroups: {
          silent_regression: metricSet(0, 0, 0, 1, 1),
          safe_edits: metricSet(0, 0, 1, 0, 1),
        },
        by_family: { S01: metricSet(0, 0, 0, 1, 1), S02: metricSet(0, 0, 1, 0, 1) },
        excluded_by_label: { baseline_defective: 0, unknown: 0, invalid_fixture: 0 },
      },
    },
    paired: [],
  },
  created_at: "2027-01-01T00:00:00.000Z",
  finished_at: "2027-01-01T00:00:02.000Z",
};

function makeClient(overrides: Record<string, unknown> = {}) {
  return createMockClient({
    getExperiment: vi.fn(async () => COMPLETED),
    listExperimentComparisons: vi.fn(async () => ({ items: COMPARISONS, next_cursor: null })),
    listExports: vi.fn(async () => ({ items: [] })),
    exportDownloadUrl: vi.fn((exportId: string) => `/api/v1/exports/${exportId}/download`),
    ...overrides,
  });
}

describe("ExperimentDetailScreen", () => {
  it("shows persisted result summaries, filters, sorting, and tab content", async () => {
    const client = makeClient();
    render(
      <ExperimentDetailScreen
        client={client}
        route={{ name: "experiment", id: "experiment-1", query: {} }}
      />,
    );
    await waitFor(() => expect(screen.getByRole("heading", { name: "api-smoke-experiment" })).toBeInTheDocument());
    expect(screen.getAllByText("2 / 2").length).toBeGreaterThan(0);
    await waitFor(() => expect(screen.getByText("s01-agenda-01")).toBeInTheDocument());
    expect(screen.getByText("s02-shared-03")).toBeInTheDocument();
    const newViolationsCard = screen.getByRole("heading", { name: "New violations" }).closest("article");
    expect(newViolationsCard?.textContent).toContain("1");
    expect(screen.getByText("s02-shared-03")).toBeInTheDocument();
    expect(screen.getByText("step-02#0")).toBeInTheDocument();
    expect(screen.getByText("2 of 2 comparisons shown")).toBeInTheDocument();
    expect(screen.getByText(/Manifest digest/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Family"), { target: { value: "S01" } });
    expect(screen.getByText("1 of 2 comparisons shown")).toBeInTheDocument();
    expect(screen.queryByText("s02-shared-03")).not.toBeInTheDocument();
    expect(screen.getByText("s01-agenda-01")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Result subset"), {
      target: { value: "silent_regression" },
    });
    expect(screen.getByText("s01-agenda-01")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Result subset"), { target: { value: "safe_edits" } });
    expect(screen.getByText("No comparisons match these filters")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Reset filters" })[0]);
    await waitFor(() => expect(screen.getByText("s02-shared-03")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Any method prediction"), {
      target: { value: "positive" },
    });
    expect(screen.getByText("s01-agenda-01")).toBeInTheDocument();
    expect(screen.queryByText("s02-shared-03")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Metrics" }));
    expect(screen.getByRole("columnheader", { name: "Conservative recall" })).toBeInTheDocument();
    expect(screen.getAllByText("1.0000").length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: "Open Method Comparison" }).getAttribute("href")).toBe(
      "#/method-comparison?experiment=experiment-1",
    );

    fireEvent.click(screen.getByRole("tab", { name: "Manifest" }));
    expect(screen.getByLabelText("Experiment manifest JSON")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Artifacts" }));
    await waitFor(() => expect(screen.getByText("No exports created yet")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Create export" })).toBeEnabled();
    expect(client.listExports).toHaveBeenCalledWith("experiment-1", expect.anything());
  });

  it("creates an export and exposes a verified download link", async () => {
    const created = {
      export_id: "export-1",
      experiment_id: "experiment-1",
      format_version: 1,
      artifact_name: "guardrail-experiment-1.zip",
      sha256: "e".repeat(64),
      created_at: "2027-01-01T00:00:03.000Z",
      size_bytes: 2048,
      download_path: "/api/v1/exports/export-1/download",
    };
    const createExport = vi.fn(async () => created);
    const client = makeClient({ createExport });
    render(
      <ExperimentDetailScreen
        client={client}
        route={{ name: "experiment", id: "experiment-1", query: {} }}
      />,
    );
    await waitFor(() => expect(screen.getByRole("heading", { name: "api-smoke-experiment" })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("tab", { name: "Artifacts" }));
    await waitFor(() => expect(screen.getByText("No exports created yet")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Create export" }));
    await waitFor(() => expect(createExport).toHaveBeenCalledWith("experiment-1"));
    expect(await screen.findByText("Export created and stored. Download it from the list below.")).toBeInTheDocument();
    expect(screen.getByText("guardrail-experiment-1.zip")).toBeInTheDocument();
    expect(screen.getByText("2.0 KiB")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Download guardrail-experiment-1.zip" });
    expect(link.getAttribute("href")).toBe("/api/v1/exports/export-1/download");
    expect(link.getAttribute("download")).toBe("guardrail-experiment-1.zip");
    expect(client.exportDownloadUrl).toHaveBeenCalledWith("export-1");
  });

  it("does not fabricate an export when creation fails", async () => {
    const createExport = vi.fn(async () => {
      throw new ApiError("Export archive exceeds the size limit.", {
        status: 422,
        code: "EXPORT_TOO_LARGE",
      });
    });
    const client = makeClient({ createExport });
    render(
      <ExperimentDetailScreen
        client={client}
        route={{ name: "experiment", id: "experiment-1", query: {} }}
      />,
    );
    await waitFor(() => expect(screen.getByRole("heading", { name: "api-smoke-experiment" })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("tab", { name: "Artifacts" }));
    await waitFor(() => expect(screen.getByText("No exports created yet")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Create export" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Could not create export" })).toBeInTheDocument());
    expect(screen.getByText("Export archive exceeds the size limit.")).toBeInTheDocument();
    expect(screen.getByText("No exports created yet")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^Download / })).not.toBeInTheDocument();
  });

  it("shows export list errors with retry", async () => {
    const listExports = vi
      .fn()
      .mockRejectedValueOnce(new ApiError("Exports unavailable.", { status: 500, code: "ERROR" }))
      .mockResolvedValue({ items: [] });
    const client = makeClient({ listExports });
    render(
      <ExperimentDetailScreen
        client={client}
        route={{ name: "experiment", id: "experiment-1", query: {} }}
      />,
    );
    await waitFor(() => expect(screen.getByRole("heading", { name: "api-smoke-experiment" })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("tab", { name: "Artifacts" }));
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Could not load exports" })).toBeInTheDocument(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.getByText("No exports created yet")).toBeInTheDocument());
    expect(listExports).toHaveBeenCalledTimes(2);
  });

  it("disables export creation and explains why while an experiment is active", async () => {
    const running: ExperimentSummary = {
      ...COMPLETED,
      status: "running",
      completed_count: 1,
      finished_at: null,
    };
    const client = makeClient({
      getExperiment: vi.fn(async () => running),
      listExperimentComparisons: vi.fn(async () => ({ items: [COMPARISONS[0]], next_cursor: null })),
    });
    render(
      <ExperimentDetailScreen
        client={client}
        route={{ name: "experiment", id: "experiment-1", query: {} }}
      />,
    );
    await waitFor(() => expect(screen.getByRole("heading", { name: "api-smoke-experiment" })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("tab", { name: "Artifacts" }));
    await waitFor(() =>
      expect(
        screen.getByText("Experiment is still active. Wait for a terminal status before creating an export."),
      ).toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: "Create export" })).toBeDisabled();
  });

  it("supports keyboard navigation across experiment tabs", async () => {
    const client = makeClient();
    render(
      <ExperimentDetailScreen
        client={client}
        route={{ name: "experiment", id: "experiment-1", query: {} }}
      />,
    );
    await waitFor(() => expect(screen.getByRole("heading", { name: "api-smoke-experiment" })).toBeInTheDocument());
    const comparisonsTab = screen.getByRole("tab", { name: "Comparisons" });
    comparisonsTab.focus();
    fireEvent.keyDown(comparisonsTab, { key: "ArrowRight" });
    const metricsTab = screen.getByRole("tab", { name: "Metrics" });
    expect(metricsTab).toHaveAttribute("aria-selected", "true");
    expect(document.activeElement).toBe(metricsTab);
    fireEvent.keyDown(metricsTab, { key: "End" });
    const artifactsTab = screen.getByRole("tab", { name: "Artifacts" });
    expect(artifactsTab).toHaveAttribute("aria-selected", "true");
    expect(document.activeElement).toBe(artifactsTab);
    await waitFor(() => expect(screen.getByText("No exports created yet")).toBeInTheDocument());
  });

  it("shows errors and partial warning without an all-green banner", async () => {
    const partial: ExperimentSummary = {
      ...COMPLETED,
      status: "completed_with_errors",
      partial: true,
      completed_count: 1,
      error_count: 1,
      errors: [
        {
          pair_id: "pair-2",
          seed: 7,
          error_code: "COMPARISON_FAILED",
          message: "injected comparison failure",
        },
      ],
    };
    const client = makeClient({
      getExperiment: vi.fn(async () => partial),
      listExperimentComparisons: vi.fn(async () => ({ items: [COMPARISONS[0]], next_cursor: null })),
    });
    render(
      <ExperimentDetailScreen
        client={client}
        route={{ name: "experiment", id: "experiment-1", query: {} }}
      />,
    );
    await waitFor(() => expect(screen.getByText(/partial or contains errors/)).toBeInTheDocument());
    expect(screen.getByText("injected comparison failure")).toBeInTheDocument();
    expect(screen.getByText("1 / 2")).toBeInTheDocument();
    expect(screen.queryByText(/All clear/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/100% safe/i)).not.toBeInTheDocument();
  });

  it("cancels an active experiment and reflects cancellation request state", async () => {
    const running: ExperimentSummary = {
      ...COMPLETED,
      status: "running",
      partial: false,
      completed_count: 1,
      finished_at: null,
    };
    const cancelExperiment = vi.fn(async () => ({
      experiment_id: "experiment-1",
      job_id: "experiment-1",
      status: "running",
      cancel_requested: true,
    }));
    const client = makeClient({
      getExperiment: vi.fn(async () => running),
      cancelExperiment,
      listExperimentComparisons: vi.fn(async () => ({ items: [COMPARISONS[0]], next_cursor: null })),
    });
    render(
      <ExperimentDetailScreen
        client={client}
        route={{ name: "experiment", id: "experiment-1", query: {} }}
      />,
    );
    await waitFor(() => expect(screen.getByRole("button", { name: "Cancel experiment" })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Cancel experiment" }));
    await waitFor(() => expect(cancelExperiment).toHaveBeenCalledWith("experiment-1"));
    expect(screen.getByRole("button", { name: "Cancellation requested" })).toBeDisabled();
    expect(screen.getByText(/Experiment is running/)).toBeInTheDocument();
  });

  it("shows a not-found page for an unknown experiment", async () => {
    const client = makeClient({
      getExperiment: vi.fn(async () => {
        throw new ApiError("Unknown experiment ID.", { status: 404, code: "NOT_FOUND" });
      }),
    });
    render(
      <ExperimentDetailScreen
        client={client}
        route={{ name: "experiment", id: "missing", query: {} }}
      />,
    );
    await waitFor(() => expect(screen.getByRole("heading", { name: "Experiment not found" })).toBeInTheDocument());
    expect(screen.getByRole("link", { name: "Back to experiments" }).getAttribute("href")).toBe(
      "#/experiments",
    );
  });
});
