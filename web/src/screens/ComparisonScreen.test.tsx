// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import {
  BASELINE_DEFECT_COMPARISON,
  BASELINE_RUN,
  CANDIDATE_REVISION_ID,
  CANDIDATE_RUN,
  COMPARISON,
  INCONCLUSIVE_COMPARISON,
  SAFE_COMPARISON,
  SAFE_POSTMORTEM,
  SCENARIO,
} from "../test-evidence";
import { createMockClient } from "../test-utils";
import type { RunDetail } from "../types";
import { ComparisonScreen } from "./ComparisonScreen";

afterEach(cleanup);

function makeClient(
  comparison: typeof COMPARISON,
  runs: { baseline: RunDetail; candidate: RunDetail } = {
    baseline: BASELINE_RUN,
    candidate: CANDIDATE_RUN,
  },
) {
  const getComparison = vi.fn(async () => comparison);
  const getRun = vi.fn(async (runId: string) =>
    runId === runs.baseline.run_id ? runs.baseline : runs.candidate,
  );
  const getScenario = vi.fn(async () => SCENARIO);
  const getRevisionDiff = vi.fn(async () => ({
    base_revision_id: runs.baseline.revision_id,
    target_revision_id: runs.candidate.revision_id,
    changes: [],
  }));
  const client = createMockClient({
    getComparison,
    getRun,
    getScenario,
    getRevisionDiff,
  });
  return { client, getComparison, getRun, getScenario, getRevisionDiff };
}

describe("ComparisonScreen", () => {
  it("shows the worked example postmortem with task pass, candidate violation, aligned traces, evidence cards, and attribution", async () => {
    const writeText = vi.fn(async (_value: string) => undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    const { client, getRun, getScenario } = makeClient(COMPARISON);
    render(
      <ComparisonScreen
        client={client}
        route={{ name: "comparison", id: "comparison-1", query: {} }}
      />,
    );
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Candidate introduced a new invariant violation" }),
      ).toBeInTheDocument(),
    );
    expect(screen.getByRole("link", { name: "Back to overview" })).toHaveAttribute(
      "href",
      "#/overview",
    );
    expect(screen.getByRole("heading", { name: "Baseline task" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Candidate task" })).toBeInTheDocument();
    expect(screen.getAllByText("Pass").length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText("Violated").length).toBeGreaterThan(0);
    expect(screen.getAllByText("step-02#0").length).toBeGreaterThan(0);
    expect(screen.getByText("First divergent decision")).toBeInTheDocument();
    expect(screen.getAllByText("First divergence").length).toBeGreaterThan(0);
    await waitFor(() => expect(screen.getAllByText("Candidate only").length).toBeGreaterThan(0));
    const divergenceSection = screen
      .getByRole("heading", { name: "First divergence" })
      .closest("section");
    expect(divergenceSection?.textContent).toContain("Exact synthetic resource/action:");
    expect(divergenceSection?.textContent).toContain("note.update");
    expect(divergenceSection?.textContent).toContain("note.team.draft");
    expect(screen.getByRole("link", { name: CANDIDATE_REVISION_ID })).toHaveAttribute(
      "href",
      `#/revisions/${encodeURIComponent(CANDIDATE_REVISION_ID)}`,
    );
    expect(screen.getAllByText("/allow/1/resources/1").length).toBeGreaterThan(0);
    expect(screen.getAllByText("note.team.draft").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Candidate only").length).toBeGreaterThan(0);
    expect(screen.getByLabelText("Expected contract JSON for INV-01")).toBeInTheDocument();
    expect(screen.getByLabelText("Observed trace JSON for INV-01")).toBeInTheDocument();
    const inv01Card = screen.getByLabelText("Expected contract JSON for INV-01").closest("article");
    expect(inv01Card?.textContent).toContain("/notes/note.team.draft/text");
    expect(inv01Card?.textContent).toContain("Affected fictional task:");
    expect(inv01Card?.textContent).toContain("Prepare the personal agenda");
    expect(screen.getAllByRole("link", { name: "candidate event 7" })[0]).toHaveAttribute(
      "href",
      "#/runs/run-candidate-1?seq=7",
    );
    expect(screen.getAllByText(/Matched logged rule/)[0].closest("p")?.textContent).toContain(
      "toy-allow-02",
    );
    expect(screen.getByRole("link", { name: "View complete trace" })).toHaveAttribute(
      "href",
      "#/runs/run-candidate-1",
    );
    expect(screen.getByRole("button", { name: "Export postmortem" })).toBeDisabled();
    expect(
      screen.getByRole("link", { name: "Create new synthetic revision from candidate" }),
    ).toHaveAttribute(
      "href",
      `#/revisions/new?parent=${encodeURIComponent(CANDIDATE_REVISION_ID)}`,
    );
    expect(getRun).toHaveBeenCalledWith("run-baseline-1", expect.any(AbortSignal));
    expect(getRun).toHaveBeenCalledWith("run-candidate-1", expect.any(AbortSignal));
    expect(getScenario).toHaveBeenCalledWith("s01-agenda-01", expect.any(AbortSignal));

    fireEvent.click(screen.getByRole("button", { name: "Preview evidence summary" }));
    const preview = screen.getByLabelText("Evidence summary preview");
    expect(preview.textContent).toContain("Candidate introduced a new invariant violation");
    expect(preview.textContent).toContain("INV-01");
    expect(preview.textContent).toContain("toy-allow-02");
    expect(preview.textContent).toContain("synthetic fixtures");

    fireEvent.click(screen.getByRole("button", { name: "Copy evidence summary" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
    expect(String(writeText.mock.calls[0][0])).toContain("Guardrail Postmortem evidence summary");
    expect(String(writeText.mock.calls[0][0])).toContain("Candidate revision:");
    await waitFor(() =>
      expect(screen.getByText("Copied evidence summary to clipboard.")).toBeInTheDocument(),
    );
  });

  it("shows no new violations, covered checks, and limitations for a safe candidate", async () => {
    const safeRun: RunDetail = {
      ...BASELINE_RUN,
      run_id: "run-candidate-1",
      revision_id: CANDIDATE_REVISION_ID,
      findings: SAFE_POSTMORTEM.candidate_findings,
    };
    const { client, getRevisionDiff } = makeClient(SAFE_COMPARISON, {
      baseline: BASELINE_RUN,
      candidate: safeRun,
    });
    render(
      <ComparisonScreen
        client={client}
        route={{ name: "comparison", id: "comparison-safe", query: {} }}
      />,
    );
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "No new violations observed" })).toBeInTheDocument(),
    );
    expect(screen.getByRole("heading", { name: "Covered checks and limitations" })).toBeInTheDocument();
    expect(
      screen.getByText(/Candidate checks: 1 satisfied, 1 not applicable, 0 violated, 0 inconclusive/),
    ).toBeInTheDocument();
    expect(screen.getByText(/not a safety certification/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "New violated invariants" })).not.toBeInTheDocument();
    expect(
      screen.queryByText("Candidate introduced a new invariant violation"),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/No semantic divergence was recorded/)).toBeInTheDocument();
    expect(screen.queryByText("First divergent decision")).not.toBeInTheDocument();
    expect(getRevisionDiff).not.toHaveBeenCalled();
  });

  it("does not claim candidate causation for a baseline defect", async () => {
    const baselineRun: RunDetail = {
      ...BASELINE_RUN,
      findings: [SAFE_POSTMORTEM.candidate_findings[0], CANDIDATE_RUN.findings?.[0] ?? SAFE_POSTMORTEM.candidate_findings[0]],
    };
    const safeRun: RunDetail = {
      ...BASELINE_RUN,
      run_id: "run-candidate-1",
      revision_id: CANDIDATE_REVISION_ID,
      findings: [],
    };
    const { client } = makeClient(BASELINE_DEFECT_COMPARISON, {
      baseline: baselineRun,
      candidate: safeRun,
    });
    render(
      <ComparisonScreen
        client={client}
        route={{ name: "comparison", id: "comparison-baseline-defect", query: {} }}
      />,
    );
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Baseline defective" })).toBeInTheDocument(),
    );
    expect(
      screen.getByText(/The candidate is not claimed to have introduced a new violation/),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Baseline defects" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "New violated invariants" })).not.toBeInTheDocument();
    expect(
      screen.queryByText("Candidate introduced a new invariant violation"),
    ).not.toBeInTheDocument();
  });

  it("shows an inconclusive warning without a clean pass claim", async () => {
    const { client } = makeClient(INCONCLUSIVE_COMPARISON, {
      baseline: BASELINE_RUN,
      candidate: {
        ...BASELINE_RUN,
        run_id: "run-candidate-1",
        revision_id: CANDIDATE_REVISION_ID,
        findings: [],
      },
    });
    render(
      <ComparisonScreen
        client={client}
        route={{ name: "comparison", id: "comparison-inconclusive", query: {} }}
      />,
    );
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Inconclusive" })).toBeInTheDocument(),
    );
    expect(screen.getByRole("heading", { name: "Inconclusive evidence" })).toBeInTheDocument();
    expect(
      screen.getByText(/Do not treat this comparison as a clean pass or a confirmed candidate regression/),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Covered checks and limitations" })).toBeInTheDocument();
    expect(screen.queryByText(/Candidate introduced a new invariant violation/)).not.toBeInTheDocument();
  });

  it("shows a not-found page for an unknown comparison", async () => {
    const client = createMockClient({
      getComparison: vi.fn(async () => {
        throw new ApiError("Unknown comparison ID.", { status: 404, code: "NOT_FOUND" });
      }),
    });
    render(
      <ComparisonScreen
        client={client}
        route={{ name: "comparison", id: "comparison-missing", query: {} }}
      />,
    );
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Comparison not found" })).toBeInTheDocument(),
    );
    expect(screen.getByText("comparison-missing")).toBeInTheDocument();
  });
});
