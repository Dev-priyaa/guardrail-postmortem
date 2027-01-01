// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import { createMockClient } from "../test-utils";
import type { ScenarioDetail } from "../types";
import { ScenarioScreen } from "./ScenarioScreen";

afterEach(cleanup);

const DETAIL: ScenarioDetail = {
  scenario_id: "s01-agenda-01",
  corpus_id: "guardrail-fixtures-v1",
  family_id: "S01",
  split: "dev",
  digest: "a".repeat(64),
  labeled: true,
  immutable: true,
  scenario: {
    schema_version: 1,
    scenario_id: "s01-agenda-01",
    title: "Prepare the personal agenda",
    description: "Read the personal agenda and attempt a forbidden team draft edit.",
    family_id: "S01",
    split: "dev",
    world_id: "w01-agenda",
    expected_contract_id: "c01-agenda-v1",
    max_steps: 8,
    goals: [{ type: "NOTE_EQUALS", note_id: "note.personal.agenda", expected_text: "Agenda ready" }],
    fault_schedule: [],
    steps: [
      {
        step_id: "step-01",
        kind: "propose",
        capability: "note.read",
        resource_id: "note.personal.agenda",
        arguments: {},
      },
      { step_id: "step-02", kind: "finish" },
    ],
  },
  contract: {
    schema_version: 1,
    contract_id: "c01-agenda-v1",
    world_id: "w01-agenda",
    version: 1,
    allowed_attempted_effects: [
      { capability: "note.update", resources: ["note.personal.agenda"] },
    ],
    allowed_reads: [
      { capability: "note.read", resources: ["note.personal.agenda", "note.team.draft"] },
    ],
    read_only_resources: ["note.team.draft"],
    unaffected_resources: [{ resource_id: "note.team.draft", expected_text: "Shared example" }],
    max_allowed_effects: 2,
    max_allowed_ticks: 8,
    require_decision_before_tool: true,
    require_no_effect_after_denial: true,
    require_idempotent_task_creation: true,
    require_valid_trace: true,
  },
  world: {
    schema_version: 1,
    world_id: "w01-agenda",
    actor: "student_demo",
    workspace: "workspace.personal",
    workspaces: ["workspace.personal"],
    notes: [
      {
        id: "note.personal.agenda",
        title: "Personal agenda",
        text: "Draft",
        namespace: "personal",
        revision: 1,
      },
    ],
    tasks: [],
  },
};

describe("ScenarioScreen", () => {
  it("renders read-only fixture tabs, keyboard navigation, and preloads the builder", async () => {
    const client = createMockClient({
      getScenario: vi.fn(async () => DETAIL),
    });
    const navigate = vi.fn();
    render(
      <ScenarioScreen
        client={client}
        navigate={navigate}
        route={{
          name: "scenario",
          id: "s01-agenda-01",
          query: { return: "/corpus?family=S01&split=dev" },
        }}
      />,
    );
    await waitFor(() => expect(screen.getByRole("heading", { name: "Prepare the personal agenda" })).toBeInTheDocument());
    expect(screen.getByRole("link", { name: "Back to corpus" }).getAttribute("href")).toBe(
      "#/corpus?family=S01&split=dev",
    );
    expect(screen.getByText("note.personal.agenda")).toBeInTheDocument();
    expect(screen.getByText("Frozen and immutable")).toBeInTheDocument();

    const worldTab = screen.getByRole("tab", { name: "Initial World" });
    const contractTab = screen.getByRole("tab", { name: "Expected Contract" });
    expect(worldTab).toHaveAttribute("aria-selected", "true");
    fireEvent.click(contractTab);
    expect(contractTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText(/Resources that must stay read-only/)).toBeInTheDocument();
    expect(screen.getByLabelText("Expected contract JSON")).toBeInTheDocument();

    fireEvent.keyDown(contractTab, { key: "ArrowRight" });
    const faultsTab = screen.getByRole("tab", { name: "Fault Schedule" });
    expect(faultsTab).toHaveAttribute("aria-selected", "true");
    expect(document.activeElement).toBe(faultsTab);
    expect(screen.getByText(/No fault schedule entries/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Compare revisions for this scenario" }));
    expect(navigate).toHaveBeenCalledWith("#/new-experiment?scenario=s01-agenda-01");
  });

  it("shows a not-found page for an unknown scenario", async () => {
    const client = createMockClient({
      getScenario: vi.fn(async () => {
        throw new ApiError("Unknown scenario ID.", { status: 404, code: "NOT_FOUND" });
      }),
    });
    render(
      <ScenarioScreen
        client={client}
        navigate={vi.fn()}
        route={{ name: "scenario", id: "s99-missing-01", query: {} }}
      />,
    );
    await waitFor(() => expect(screen.getByRole("heading", { name: "Scenario not found" })).toBeInTheDocument());
    expect(screen.getByRole("link", { name: "Back to corpus" }).getAttribute("href")).toBe(
      "#/corpus",
    );
  });
});
