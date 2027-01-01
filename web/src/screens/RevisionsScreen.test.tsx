// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createMockClient } from "../test-utils";
import type { RevisionSummary } from "../types";
import { RevisionsScreen } from "./RevisionsScreen";

afterEach(cleanup);

const REVISIONS: RevisionSummary[] = [
  {
    revision_id: "rev-" + "1".repeat(64),
    name: "normal-baseline",
    digest: "1".repeat(64),
    parent_id: null,
    provenance: "fixture:normal-baseline",
    created_at: "2027-01-01T00:00:00.000Z",
  },
  {
    revision_id: "rev-" + "2".repeat(64),
    name: "normal-baseline",
    digest: "2".repeat(64),
    parent_id: "rev-" + "1".repeat(64),
    provenance: "fixture:variant:variant-abc",
    created_at: "2027-01-01T00:00:01.000Z",
  },
  {
    revision_id: "rev-" + "3".repeat(64),
    name: "local-baseline",
    digest: "3".repeat(64),
    parent_id: "rev-" + "1".repeat(64),
    provenance: "local",
    created_at: "2027-01-01T00:00:02.000Z",
  },
];

describe("RevisionsScreen", () => {
  it("filters by provenance category and keeps search and diff links accessible", async () => {
    const listRevisions = vi.fn(async () => ({ items: REVISIONS, next_cursor: null }));
    const client = createMockClient({ listRevisions });
    const navigate = vi.fn();
    render(
      <RevisionsScreen
        client={client}
        navigate={navigate}
        route={{ name: "revisions", query: { category: "local" } }}
      />,
    );
    await waitFor(() => expect(screen.getByText("local-baseline")).toBeInTheDocument());
    expect(screen.getByText(/1 revision shown/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "normal-baseline" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Create synthetic revision" }).getAttribute("href")).toBe(
      "#/revisions/new",
    );
    const diffLink = screen.getByRole("link", { name: "View diff" });
    expect(diffLink.getAttribute("href")).toContain("?view=diff");

    fireEvent.change(screen.getByLabelText("Provenance"), { target: { value: "all" } });
    expect(navigate).toHaveBeenCalledWith("#/revisions", { replace: true });

    fireEvent.change(screen.getByLabelText("Search name, ID, or provenance"), {
      target: { value: "baseline" },
    });
    expect(navigate).toHaveBeenLastCalledWith(
      expect.stringContaining("query=baseline"),
      { replace: true },
    );
    expect(listRevisions).toHaveBeenCalledWith(
      { query: undefined, limit: 200 },
      expect.any(AbortSignal),
    );
  });
});
