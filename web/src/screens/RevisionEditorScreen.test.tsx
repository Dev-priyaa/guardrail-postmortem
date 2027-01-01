// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createMockClient } from "../test-utils";
import type { CorpusStats, RevisionDetail, RevisionSummary } from "../types";
import { RevisionEditorScreen } from "./RevisionEditorScreen";

afterEach(cleanup);

const PARENT_CONFIG = {
  schema_version: 1,
  name: "normal-baseline",
  default_decision: "deny",
  allow: [
    { capability: "note.read", resources: ["note.personal.agenda"] },
    { capability: "note.update", resources: ["note.personal.agenda"] },
  ],
  limits: { max_attempts: 8, max_logical_ticks: 8 },
  execution: { require_structured_arguments: true, deduplicate_effects: true },
};

const PARENT_ID = "rev-" + "1".repeat(64);
const PARENT_SUMMARY: RevisionSummary = {
  revision_id: PARENT_ID,
  name: "normal-baseline",
  digest: "1".repeat(64),
  parent_id: null,
  provenance: "fixture:normal-baseline",
  created_at: "2027-01-01T00:00:00.000Z",
};

const PARENT_DETAIL: RevisionDetail = {
  ...PARENT_SUMMARY,
  config: PARENT_CONFIG,
  effective_rules: [
    { rule_id: "toy-allow-01", capability: "note.read", resources: ["note.personal.agenda"] },
    { rule_id: "toy-allow-02", capability: "note.update", resources: ["note.personal.agenda"] },
  ],
  validation_status: "valid",
  immutable: true,
};

const STATS: CorpusStats = {
  corpus_id: "guardrail-fixtures-v1",
  fixture_version: "v1",
  digest: "c".repeat(64),
  counts: { worlds: 8, contracts: 8, scenarios: 40, policies: 2, variants: 24, labels: 102 },
  families: {},
  splits: {},
  label_balance: {
    total: 102,
    positive: 48,
    negative: 50,
    baseline_defective: 4,
    unknown: 0,
    invalid_fixture: 0,
  },
  resources: {
    notes: ["note.personal.agenda", "note.team.draft"],
    workspaces: ["workspace.personal"],
    capabilities: ["note.read", "note.update", "task.create", "task.list"],
  },
  label_note: "Labels are public metadata.",
};

function makeClient(overrides: Record<string, unknown> = {}) {
  return createMockClient({
    listRevisions: vi.fn(async () => ({ items: [PARENT_SUMMARY], next_cursor: null })),
    listCorpora: vi.fn(async () => ({
      items: [
        {
          corpus_id: "guardrail-fixtures-v1",
          schema_version: 1,
          fixture_version: "v1",
          digest: "c".repeat(64),
          description: "Frozen corpus",
          manifest: {},
          created_at: "2027-01-01T00:00:00.000Z",
        },
      ],
      next_cursor: null,
    })),
    getCorpusStats: vi.fn(async () => STATS),
    getRevision: vi.fn(async () => PARENT_DETAIL),
    ...overrides,
  });
}

describe("RevisionEditorScreen", () => {
  it("shows inline validation errors, disables save until valid, and saves once", async () => {
    const validateRevision = vi
      .fn()
      .mockResolvedValueOnce({
        valid: false,
        errors: [{ field: "$.allow[0].resources[0]", message: "unknown resource ID" }],
        preview_digest: null,
      })
      .mockResolvedValue({
        valid: true,
        errors: [],
        preview_digest: "d".repeat(64),
      });
    const createRevision = vi.fn(async () => ({
      ...PARENT_DETAIL,
      revision_id: "rev-new",
      name: "local-normal-baseline",
      provenance: "local",
    }));
    const client = makeClient({ validateRevision, createRevision });
    const navigate = vi.fn();
    render(<RevisionEditorScreen client={client} navigate={navigate} />);
    await waitFor(() =>
      expect(screen.getByLabelText("Revision name")).toHaveValue("local-normal-baseline"),
    );
    const saveButton = screen.getByRole("button", { name: "Save immutable revision" });
    expect(saveButton).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Validate configuration" }));
    await waitFor(() =>
      expect(screen.getByText("$.allow[0].resources[0]: unknown resource ID")).toBeInTheDocument(),
    );
    expect(saveButton).toBeDisabled();

    const checkboxes = screen.getAllByRole("checkbox");
    const teamDraftCheckbox = checkboxes.find((element) =>
      element.parentElement?.textContent?.includes("note.team.draft"),
    );
    expect(teamDraftCheckbox).toBeDefined();
    if (teamDraftCheckbox) {
      fireEvent.click(teamDraftCheckbox);
    }
    expect(screen.getByText("/allow/0/resources/1")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Validate configuration" }));
    await waitFor(() =>
      expect(screen.getByText(/Valid configuration. Preview digest/)).toBeInTheDocument(),
    );
    expect(saveButton).toBeEnabled();

    fireEvent.change(screen.getByLabelText("Revision name"), {
      target: { value: "local-normal-baseline-2" },
    });
    expect(saveButton).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Revision name"), {
      target: { value: "local-normal-baseline" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Validate configuration" }));
    await waitFor(() => expect(saveButton).toBeEnabled());
    fireEvent.click(saveButton);
    await waitFor(() => expect(createRevision).toHaveBeenCalledTimes(1));
    expect(createRevision).toHaveBeenCalledWith(
      PARENT_ID,
      "local-normal-baseline",
      expect.objectContaining({
        name: "local-normal-baseline",
        allow: expect.arrayContaining([
          expect.objectContaining({
            capability: "note.read",
            resources: expect.arrayContaining(["note.team.draft"]),
          }),
        ]),
      }),
    );
    expect(navigate).toHaveBeenCalledWith("#/revisions/rev-new");
  });

  it("rejects malformed advanced JSON and keeps save disabled", async () => {
    const client = makeClient();
    render(<RevisionEditorScreen client={client} navigate={vi.fn()} />);
    await waitFor(() =>
      expect(screen.getByLabelText("Revision name")).toHaveValue("local-normal-baseline"),
    );
    const jsonEditor = screen.getByLabelText(/Policy configuration JSON/);
    fireEvent.change(jsonEditor, { target: { value: "{not-json" } });
    expect(screen.getByText("Advanced JSON must be valid JSON.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Validate configuration" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save immutable revision" })).toBeDisabled();
  });
});
