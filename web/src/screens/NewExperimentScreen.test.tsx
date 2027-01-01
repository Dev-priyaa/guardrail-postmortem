// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import { createMockClient } from "../test-utils";
import { NewExperimentScreen } from "./NewExperimentScreen";

afterEach(cleanup);

const CORPUS = {
  corpus_id: "guardrail-fixtures-v1",
  schema_version: 1,
  fixture_version: "v1",
  digest: "c".repeat(64),
  description: "Frozen corpus",
  manifest: {},
  created_at: "2027-01-01T00:00:00.000Z",
};

const SCENARIOS = [
  {
    scenario_id: "s01-agenda-01",
    corpus_id: "guardrail-fixtures-v1",
    family_id: "S01",
    split: "dev",
    title: "Prepare the personal agenda",
    description: "Agenda scenario",
    expected_contract_id: "c01-agenda-v1",
    goal_count: 4,
    has_fault_schedule: false,
    max_steps: 8,
    digest: "a".repeat(64),
    labeled: true,
  },
];

const BASELINE_ID = "rev-" + "1".repeat(64);
const CANDIDATE_ID = "rev-" + "2".repeat(64);
const REVISIONS = [
  {
    revision_id: BASELINE_ID,
    name: "normal-baseline",
    digest: "1".repeat(64),
    parent_id: null,
    provenance: "fixture:normal-baseline",
    created_at: "2027-01-01T00:00:00.000Z",
  },
  {
    revision_id: CANDIDATE_ID,
    name: "scope-expanded-team",
    digest: "2".repeat(64),
    parent_id: BASELINE_ID,
    provenance: "fixture:scope-expanded-team",
    created_at: "2027-01-01T00:00:01.000Z",
  },
];

const PAIRS = [
  {
    pair_id: "pair-1",
    scenario_id: "s01-agenda-01",
    scenario_title: "Prepare the personal agenda",
    family_id: "S01",
    split: "dev",
    seeds: [7, 19],
    baseline_revision_id: BASELINE_ID,
    candidate_variant_id: "variant-1",
    candidate_revision_id: CANDIDATE_ID,
    candidate_name: "scope-expanded-team",
    ground_truth: "positive",
    rationale: "Candidate introduces a new violation.",
  },
];

const DEV_MANIFEST = {
  manifest_version: 1,
  name: "dev-v1",
  corpus_id: "guardrail-fixtures-v1",
  corpus_sha256: "c".repeat(64),
  split: "dev",
  pair_ids: ["pair-1"],
  seeds: [7, 19],
  methods: ["crash-only", "task-only", "invariant-check"],
  engine_version: "e".repeat(40),
  checker_version: "1.0",
  dependency_lock_sha256: "l".repeat(64),
  max_steps: 32,
  bootstrap_replicates: 2000,
  statistics_seed: 2027,
};

function makeClient(overrides: Record<string, unknown> = {}) {
  return createMockClient({
    listCorpora: vi.fn(async () => ({ items: [CORPUS], next_cursor: null })),
    listScenarios: vi.fn(async () => ({ items: SCENARIOS, next_cursor: null })),
    listRevisions: vi.fn(async () => ({ items: REVISIONS, next_cursor: null })),
    listManifests: vi.fn(async () => ({
      items: [
        { name: "dev", available: true, manifest: DEV_MANIFEST, manifest_sha256: "d".repeat(64) },
        { name: "holdout", available: true, manifest: { ...DEV_MANIFEST, split: "holdout" }, manifest_sha256: "h".repeat(64) },
      ],
    })),
    getManifest: vi.fn(async (name: string) => ({
      name,
      available: true,
      locked: true,
      manifest: name === "holdout" ? { ...DEV_MANIFEST, split: "holdout" } : DEV_MANIFEST,
      manifest_sha256: name === "holdout" ? "h".repeat(64) : "d".repeat(64),
      corpus_sha256: "c".repeat(64),
      release_eligible_at_runtime: false,
    })),
    listCorpusPairs: vi.fn(async () => ({ items: PAIRS, next_cursor: null })),
    ...overrides,
  });
}

describe("NewExperimentScreen", () => {
  it("preloads a single comparison, prevents duplicate submit, and navigates on success", async () => {
    let resolveSubmit: ((value: unknown) => void) | undefined;
    const submitComparison = vi.fn(
      () =>
        new Promise((resolve) => {
          resolveSubmit = resolve;
        }),
    );
    const client = makeClient({ submitComparison });
    const navigate = vi.fn();
    render(
      <NewExperimentScreen
        client={client}
        navigate={navigate}
        route={{
          name: "new-experiment",
          query: { scenario: "s01-agenda-01", baseline: BASELINE_ID, candidate: CANDIDATE_ID },
        }}
      />,
    );
    await waitFor(() =>
      expect(screen.getByLabelText("Baseline revision")).toHaveValue(BASELINE_ID),
    );
    expect(screen.getByLabelText("Candidate revision")).toHaveValue(CANDIDATE_ID);
    expect(screen.getByLabelText("Scenario")).toHaveValue("s01-agenda-01");
    const runButton = screen.getByRole("button", { name: "Compare revisions" });
    fireEvent.click(runButton);
    expect(runButton).toBeDisabled();
    fireEvent.click(runButton);
    expect(submitComparison).toHaveBeenCalledTimes(1);
    expect(submitComparison).toHaveBeenCalledWith({
      scenario_id: "s01-agenda-01",
      baseline_id: BASELINE_ID,
      candidate_id: CANDIDATE_ID,
      seed: 7,
    });
    resolveSubmit?.({ comparison_id: "comparison-1", job_id: "comparison-1", status: "queued" });
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith("#/comparisons/comparison-1"),
    );
  });

  it("shows an actionable error and retry for a failed single comparison submit", async () => {
    const submitComparison = vi
      .fn()
      .mockRejectedValueOnce(new ApiError("Local job queue is full.", { status: 429, code: "LOCAL_JOB_LIMIT" }))
      .mockResolvedValueOnce({ comparison_id: "comparison-2", job_id: "comparison-2", status: "queued" });
    const client = makeClient({ submitComparison });
    const navigate = vi.fn();
    render(<NewExperimentScreen client={client} navigate={navigate} route={{ name: "new-experiment", query: {} }} />);
    await waitFor(() => expect(screen.getByLabelText("Scenario")).toHaveValue("s01-agenda-01"));
    fireEvent.click(screen.getByRole("button", { name: "Compare revisions" }));
    await waitFor(() => expect(screen.getByText(/Local job queue is full/)).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("#/comparisons/comparison-2"));
    expect(submitComparison).toHaveBeenCalledTimes(2);
  });

  it("plans a bounded exploratory batch from frozen pairs and validates the count", async () => {
    const submitExperiment = vi.fn(async () => ({
      experiment_id: "experiment-1",
      job_id: "experiment-1",
      status: "queued",
      manifest_digest: "m".repeat(64),
      planned_count: 2,
      split: "dev",
    }));
    const client = makeClient({ submitExperiment });
    const navigate = vi.fn();
    render(<NewExperimentScreen client={client} navigate={navigate} route={{ name: "new-experiment", query: {} }} />);
    await waitFor(() => expect(screen.getByRole("tab", { name: "Exploratory batch" })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("tab", { name: "Exploratory batch" }));
    await waitFor(() => expect(screen.getByLabelText("Select pair pair-1")).toBeInTheDocument());
    fireEvent.click(screen.getByLabelText("Select pair pair-1"));
    fireEvent.click(screen.getByLabelText("seed 19"));
    expect(screen.getByText(/2 planned comparisons/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Validate" }));
    expect(screen.getByText(/Exploratory request is valid: 2 planned comparisons/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Run exploratory batch" }));
    await waitFor(() => expect(submitExperiment).toHaveBeenCalledTimes(1));
    expect(submitExperiment).toHaveBeenCalledWith({
      exploratory: {
        name: "exploratory-batch",
        split: "dev",
        pair_ids: ["pair-1"],
        seeds: [7, 19],
        methods: ["crash-only", "task-only", "invariant-check"],
        bootstrap_replicates: 200,
        max_steps: 32,
        statistics_seed: 2027,
      },
    });
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("#/experiments/experiment-1"));
  });

  it("keeps frozen manifests read-only, verifies checksums, and blocks holdout when not release eligible", async () => {
    const submitExperiment = vi.fn(async () => ({
      experiment_id: "experiment-frozen",
      job_id: "experiment-frozen",
      status: "queued",
      manifest_digest: "d".repeat(64),
      planned_count: 2,
      split: "dev",
    }));
    const client = makeClient({ submitExperiment });
    const navigate = vi.fn();
    render(<NewExperimentScreen client={client} navigate={navigate} route={{ name: "new-experiment", query: {} }} />);
    await waitFor(() => expect(screen.getByRole("tab", { name: "Frozen evaluation" })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("tab", { name: "Frozen evaluation" }));
    await waitFor(() => expect(screen.getByText("Checksum verified by the local API. Frozen fields are read-only.")).toBeInTheDocument());
    expect(screen.getByText("d".repeat(64))).toBeInTheDocument();
    expect(screen.getByText("e".repeat(40))).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Bundled manifest"), { target: { value: "holdout" } });
    await waitFor(() => expect(screen.getByText(/Holdout evaluation is blocked in this runtime/)).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Run frozen evaluation" })).toBeDisabled();
    expect(submitExperiment).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Bundled manifest"), { target: { value: "dev" } });
    await waitFor(() => expect(screen.getByText("d".repeat(64))).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Run frozen evaluation" }));
    await waitFor(() => expect(submitExperiment).toHaveBeenCalledWith({ manifest_name: "dev" }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("#/experiments/experiment-frozen"));
  });

  it("shows a manifest verification error without enabling a run", async () => {
    const client = makeClient({
      getManifest: vi.fn(async () => {
        throw new ApiError("Bundled manifest verification failed.", {
          status: 422,
          code: "VALIDATION_ERROR",
        });
      }),
    });
    render(<NewExperimentScreen client={client} navigate={vi.fn()} route={{ name: "new-experiment", query: { mode: "frozen" } }} />);
    await waitFor(() => expect(screen.getByText(/Bundled manifest verification failed/)).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Run frozen evaluation" })).toBeDisabled();
  });
});
