// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import { CANDIDATE_RUN, REPLAY } from "../test-evidence";
import { createMockClient } from "../test-utils";
import { RunDetailScreen } from "./RunDetailScreen";

afterEach(cleanup);

function renderRun(overrides: Parameters<typeof createMockClient>[0] = {}) {
  const getRun = vi.fn(async () => CANDIDATE_RUN);
  const getRunReplay = vi.fn(async () => REPLAY);
  const client = createMockClient({
    getRun,
    getRunReplay,
    ...overrides,
  });
  render(
    <RunDetailScreen
      client={client}
      route={{ name: "run", id: "run-candidate-1", query: {} }}
    />,
  );
  return { client, getRun, getRunReplay };
}

describe("RunDetailScreen", () => {
  it("renders summary, trace timeline, event details, findings, snapshots, and read-only replay controls", async () => {
    const { getRun, getRunReplay } = renderRun();
    await waitFor(() => expect(screen.getByRole("heading", { name: "Run detail" })).toBeInTheDocument());
    expect(screen.getByText(CANDIDATE_RUN.revision_id)).toBeInTheDocument();
    expect(screen.getAllByText("s01-agenda-01").length).toBeGreaterThan(0);
    expect(screen.getAllByText(CANDIDATE_RUN.final_hash ?? "").length).toBeGreaterThan(0);
    expect(screen.getByText("Verified")).toBeInTheDocument();
    expect(screen.getByText(/Showing 12 of 12 events/)).toBeInTheDocument();
    expect(screen.getByLabelText("Initial world snapshot JSON")).toBeInTheDocument();
    expect(screen.getByLabelText("Final world snapshot JSON")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Select event 8: TOOL_RESULT" }));
    expect(screen.getByRole("heading", { name: "Event 8: TOOL_RESULT" })).toBeInTheDocument();
    expect(screen.getAllByText("step-02#0").length).toBeGreaterThan(0);
    expect(screen.getByLabelText("Expected values for INV-01")).toBeInTheDocument();
    expect(screen.getByLabelText("Observed values for INV-01")).toBeInTheDocument();
    expect(screen.getByLabelText("Expected values for INV-05")).toBeInTheDocument();
    expect(screen.getAllByText("/notes/note.team.draft/text").length).toBeGreaterThan(0);
    expect(screen.getByLabelText("Event payload JSON")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next event" }));
    expect(screen.getByRole("heading", { name: "Event 9: STATE_CHANGED" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Previous event" }));
    expect(screen.getByRole("heading", { name: "Event 8: TOOL_RESULT" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Jump to first finding" }));
    expect(screen.getByRole("heading", { name: "Event 7: TOOL_STARTED" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open event 9 for INV-05" }));
    expect(screen.getByRole("heading", { name: "Event 9: STATE_CHANGED" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Select event 7: TOOL_STARTED" }));
    const event7 = document.getElementById("event-select-7");
    expect(event7).not.toBeNull();
    event7?.focus();
    fireEvent.keyDown(event7 as HTMLElement, { key: "ArrowDown" });
    expect(screen.getByRole("heading", { name: "Event 8: TOOL_RESULT" })).toBeInTheDocument();
    expect(document.activeElement?.id).toBe("event-select-8");

    fireEvent.change(screen.getByLabelText("Filter events"), { target: { value: "denied" } });
    expect(screen.getByText(/Showing 0 of 12 events/)).toBeInTheDocument();
    expect(screen.getByText("No events match this filter")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Reset event filter" })[0]);
    expect(screen.getByText(/Showing 12 of 12 events/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Verify trace integrity" }));
    await waitFor(() => expect(getRun).toHaveBeenCalledTimes(2));
    await waitFor(() =>
      expect(screen.getByText(/Trace integrity verified from the stored trace bundle/)).toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole("button", { name: "Rerun recorded replay" }));
    await waitFor(() => expect(getRunReplay).toHaveBeenCalledTimes(2));
    await waitFor(() =>
      expect(screen.getByText(/Recorded replay reconstructed 1 steps/)).toBeInTheDocument(),
    );
    expect(screen.getByText(/It does not invoke the harness/)).toBeInTheDocument();
  });

  it("shows a corrupted trace warning without reconstructed snapshots", async () => {
    const corruptedRun = {
      ...CANDIDATE_RUN,
      trace_integrity: { ok: false, errors: ["trace digest mismatch"] },
    };
    const corruptedReplay = {
      ...REPLAY,
      integrity: {
        ok: false,
        errors: ["trace digest mismatch"],
        event_count: 12,
        semantic_digest: null,
        recomputed_digest: null,
      },
      reconstructed: null,
      steps: [],
    };
    const client = createMockClient({
      getRun: vi.fn(async () => corruptedRun),
      getRunReplay: vi.fn(async () => corruptedReplay),
    });
    render(
      <RunDetailScreen
        client={client}
        route={{ name: "run", id: "run-candidate-1", query: {} }}
      />,
    );
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Trace integrity verification failed" })).toBeInTheDocument(),
    );
    expect(screen.getAllByText("trace digest mismatch").length).toBeGreaterThan(0);
    expect(screen.getByText(/Inconclusive evidence/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Initial world snapshot JSON")).not.toBeInTheDocument();
  });

  it("shows a not-found page for an unknown run", async () => {
    const client = createMockClient({
      getRun: vi.fn(async () => {
        throw new ApiError("Unknown run ID.", { status: 404, code: "NOT_FOUND" });
      }),
      getRunReplay: vi.fn(async () => REPLAY),
    });
    render(
      <RunDetailScreen client={client} route={{ name: "run", id: "run-missing", query: {} }} />,
    );
    await waitFor(() => expect(screen.getByRole("heading", { name: "Run not found" })).toBeInTheDocument());
    expect(screen.getByText("run-missing")).toBeInTheDocument();
  });
});
