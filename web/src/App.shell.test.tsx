// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { ApiError } from "./api";
import { createMockClient } from "./test-utils";

beforeEach(() => {
  window.location.hash = "#/overview";
});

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

const STATS = {
  corpus_id: "guardrail-fixtures-v1",
  fixture_version: "v1",
  digest: "c".repeat(64),
  counts: { worlds: 8, contracts: 8, scenarios: 40, policies: 2, variants: 24, labels: 102 },
  families: { S01: { scenarios: 5, labels: 8, split: "dev" } },
  splits: {},
  label_balance: {
    total: 102,
    positive: 48,
    negative: 50,
    baseline_defective: 4,
    unknown: 0,
    invalid_fixture: 0,
  },
  resources: { notes: [], workspaces: [], capabilities: [] },
  label_note: "Public label metadata.",
};

function makeClient() {
  return createMockClient({
    getHealth: vi.fn(async () => ({
      status: "ok",
      version: "0.1.0",
      api_version: "v1",
      db_ready: true,
      offline: true,
      fixture_version: "v1",
      corpus_id: "guardrail-fixtures-v1",
      corpus_digest: "c".repeat(64),
      engine_version: "a".repeat(40),
      repository_dirty: false,
    })),
    listCorpora: vi.fn(async () => ({ items: [CORPUS], next_cursor: null })),
    getCorpusStats: vi.fn(async () => STATS),
    listScenarios: vi.fn(async () => ({ items: [], next_cursor: null })),
    listRevisions: vi.fn(async () => ({ items: [], next_cursor: null })),
    listExperiments: vi.fn(async () => ({ items: [], next_cursor: null })),
  });
}

describe("App shell", () => {
  it("shows corpus, engine, offline status and moves keyboard focus on route changes", async () => {
    const client = makeClient();
    render(<App client={client} />);
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Guardrail Postmortem", level: 1 })).toBeInTheDocument(),
    );
    expect(screen.getAllByText("Local and offline").length).toBeGreaterThan(0);
    expect(screen.getByText(/Corpus v1 · cccccccccccc/)).toBeInTheDocument();
    expect(screen.getByText(/Engine aaaaaaaaaa/)).toBeInTheDocument();
    expect(screen.getByText("Synthetic laboratory. No real agent or tool access.")).toBeInTheDocument();
    expect(screen.getByText(/No experiments yet/)).toBeInTheDocument();
    const main = document.getElementById("main-content");
    expect(document.activeElement).toBe(main);

    window.location.hash = "#/revisions";
    fireEvent(window, new HashChangeEvent("hashchange"));
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Revisions", level: 1 })).toBeInTheDocument(),
    );
    expect(document.activeElement).toBe(main);
    expect(screen.getByRole("link", { name: "Revisions" })).toHaveAttribute(
      "aria-current",
      "page",
    );

    const skipLink = screen.getByRole("link", { name: "Skip to main content" });
    skipLink.focus();
    fireEvent.click(skipLink);
    expect(document.activeElement).toBe(main);
  });

  it("shows an actionable API-unavailable state without fabricating data", async () => {
    const networkError = new ApiError(
      "Could not reach the local API. Start it with `python -m guardrail_postmortem.cli serve --port 8765` and retry.",
      { code: "NETWORK_ERROR" },
    );
    const client = createMockClient({
      getHealth: vi.fn(async () => {
        throw networkError;
      }),
      listCorpora: vi.fn(async () => {
        throw networkError;
      }),
    });
    render(<App client={client} />);
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Local API is unavailable" })).toBeInTheDocument(),
    );
    expect(screen.getAllByText(/Start it with/).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: "Retry" }).length).toBeGreaterThan(0);
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();
  });
});
