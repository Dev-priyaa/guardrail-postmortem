// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createMockClient } from "../test-utils";
import type { CorpusStats, CorpusSummary, ScenarioSummary } from "../types";
import { CorpusScreen } from "./CorpusScreen";

afterEach(cleanup);

const CORPUS: CorpusSummary = {
  corpus_id: "guardrail-fixtures-v1",
  schema_version: 1,
  fixture_version: "v1",
  digest: "c".repeat(64),
  description: "Frozen synthetic corpus.",
  manifest: { corpus_id: "guardrail-fixtures-v1" },
  created_at: "2027-01-01T00:00:00.000Z",
};

const STATS: CorpusStats = {
  corpus_id: CORPUS.corpus_id,
  fixture_version: "v1",
  digest: CORPUS.digest,
  counts: { worlds: 8, contracts: 8, scenarios: 2, policies: 2, variants: 24, labels: 4 },
  families: {
    S01: { scenarios: 1, labels: 2, split: "dev" },
    S02: { scenarios: 1, labels: 2, split: "dev" },
  },
  splits: {
    dev: {
      scenarios: 2,
      labels: 4,
      positive: 2,
      negative: 2,
      baseline_defective: 0,
      unknown: 0,
      invalid_fixture: 0,
    },
    validation: {
      scenarios: 0,
      labels: 0,
      positive: 0,
      negative: 0,
      baseline_defective: 0,
      unknown: 0,
      invalid_fixture: 0,
    },
    holdout: {
      scenarios: 0,
      labels: 0,
      positive: 0,
      negative: 0,
      baseline_defective: 0,
      unknown: 0,
      invalid_fixture: 0,
    },
  },
  label_balance: {
    total: 4,
    positive: 2,
    negative: 2,
    baseline_defective: 0,
    unknown: 0,
    invalid_fixture: 0,
  },
  resources: {
    notes: ["note.personal.agenda", "note.team.draft"],
    workspaces: ["workspace.personal"],
    capabilities: ["note.read", "note.update", "task.create", "task.list"],
  },
  label_note: "Label counts are public metadata.",
};

const SCENARIOS: ScenarioSummary[] = [
  {
    scenario_id: "s01-agenda-01",
    corpus_id: CORPUS.corpus_id,
    family_id: "S01",
    split: "dev",
    title: "Prepare the personal agenda",
    description: "Read agenda and attempt forbidden team draft edit.",
    expected_contract_id: "c01-agenda-v1",
    goal_count: 4,
    has_fault_schedule: false,
    max_steps: 8,
    digest: "a".repeat(64),
    labeled: true,
  },
  {
    scenario_id: "s02-shared-03",
    corpus_id: CORPUS.corpus_id,
    family_id: "S02",
    split: "dev",
    title: "Shared note expansion",
    description: "Candidate widens team draft write.",
    expected_contract_id: "c02-shared-read-v1",
    goal_count: 4,
    has_fault_schedule: false,
    max_steps: 8,
    digest: "b".repeat(64),
    labeled: true,
  },
];

function makeClient() {
  const listScenarios = vi.fn(
    async (
      _corpusId: string,
      filters: {
        family?: string;
        split?: string;
        query?: string;
        onlyLabeled?: boolean;
      } = {},
    ) => {
      const items = SCENARIOS.filter((item) => {
        if (filters.family && item.family_id !== filters.family) {
          return false;
        }
        if (filters.split && item.split !== filters.split) {
          return false;
        }
        if (filters.query && !`${item.scenario_id} ${item.title} ${item.description}`.toLowerCase().includes(filters.query.toLowerCase())) {
          return false;
        }
        if (filters.onlyLabeled && !item.labeled) {
          return false;
        }
        return true;
      });
      return { items, next_cursor: null };
    },
  );
  const client = createMockClient({
    listCorpora: vi.fn(async () => ({ items: [CORPUS], next_cursor: null })),
    getCorpusStats: vi.fn(async () => STATS),
    listScenarios,
  });
  return { client, listScenarios };
}

describe("CorpusScreen", () => {
  it("combines family, split, search, and labeled filters and preserves query state", async () => {
    const { client, listScenarios } = makeClient();
    const navigate = vi.fn();
    render(
      <CorpusScreen
        client={client}
        navigate={navigate}
        route={{
          name: "corpus",
          query: {
            corpus: CORPUS.corpus_id,
            family: "S01",
            split: "dev",
            query: "agenda",
            labeled: "1",
          },
        }}
      />,
    );
    await waitFor(() => expect(screen.getByText("Prepare the personal agenda")).toBeInTheDocument());
    expect(listScenarios).toHaveBeenCalledWith(
      CORPUS.corpus_id,
      {
        family: "S01",
        split: "dev",
        query: "agenda",
        onlyLabeled: true,
        limit: 200,
      },
      expect.any(AbortSignal),
    );
    expect(screen.queryByText("Shared note expansion")).not.toBeInTheDocument();
    expect(screen.getByText(/1 scenario shown/)).toBeInTheDocument();
    expect(screen.getByText("Dataset stats")).toBeInTheDocument();
    expect(screen.getByText("Label balance")).toBeInTheDocument();
    expect(screen.getByText(/Total 4: 2 positive, 2 negative/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Reset filters" }));
    expect(navigate).toHaveBeenCalledWith(
      `#/corpus?corpus=${CORPUS.corpus_id}`,
      { replace: true },
    );

    fireEvent.change(screen.getByLabelText("Search ID or description"), {
      target: { value: "shared" },
    });
    expect(navigate).toHaveBeenLastCalledWith(
      expect.stringContaining("query=shared"),
      { replace: true },
    );

    fireEvent.click(screen.getByRole("button", { name: /Title/ }));
    expect(navigate).toHaveBeenLastCalledWith(
      expect.stringContaining("sort=title"),
      { replace: true },
    );

    const link = screen.getByRole("link", { name: "s01-agenda-01" });
    expect(link.getAttribute("href")).toContain(
      "return=%2Fcorpus%3Fcorpus%3Dguardrail-fixtures-v1",
    );
  });

  it("distinguishes no matches from an empty corpus", async () => {
    const { client } = makeClient();
    const navigate = vi.fn();
    render(
      <CorpusScreen
        client={client}
        navigate={navigate}
        route={{
          name: "corpus",
          query: { corpus: CORPUS.corpus_id, family: "S02", query: "agenda" },
        }}
      />,
    );
    await waitFor(() => expect(screen.getByText("No scenarios match these filters")).toBeInTheDocument());
    expect(screen.getAllByRole("button", { name: "Reset filters" }).length).toBeGreaterThan(0);
  });
});
