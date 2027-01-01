import { useEffect, useMemo, useState } from "react";
import type { ApiClient } from "../api";
import { CopyButton, ErrorPanel, LoadingPanel } from "../components/ui";
import {
  formatDate,
  provenanceKind,
  provenanceLabel,
  shortHash,
  sortRevisions,
  type ProvenanceKind,
  type SortDirection,
} from "../lib/format";
import { routeToHash, withQuery, type AppRoute, type Navigate } from "../router";
import type { RevisionSummary } from "../types";

type RevisionsRoute = Extract<AppRoute, { name: "revisions" }>;
type CategoryFilter = "all" | ProvenanceKind;

const CATEGORY_OPTIONS: Array<{ value: CategoryFilter; label: string }> = [
  { value: "all", label: "All provenances" },
  { value: "baseline", label: "Fixture baseline" },
  { value: "corpus-variant", label: "Corpus variant" },
  { value: "local", label: "Local" },
];

export function RevisionsScreen({
  client,
  route,
  navigate,
}: {
  client: ApiClient;
  route: RevisionsRoute;
  navigate: Navigate;
}) {
  const [revisions, setRevisions] = useState<RevisionSummary[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const search = route.query.query ?? "";
  const category = (route.query.category as CategoryFilter | undefined) ?? "all";
  const sortKey =
    route.query.sort === "revision_id" || route.query.sort === "created_at"
      ? route.query.sort
      : "name";
  const sortDirection: SortDirection = route.query.dir === "desc" ? "desc" : "asc";

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function load() {
      setError(null);
      try {
        const response = await client.listRevisions(
          { query: search || undefined, limit: 200 },
          controller.signal,
        );
        if (active) {
          setRevisions(response.items);
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setError(caught);
        }
      }
    }
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, search, reloadToken]);

  function updateQuery(updates: Record<string, string>) {
    navigate(routeToHash(withQuery(route, updates)), { replace: true });
  }

  function updateSort(nextKey: "name" | "revision_id" | "created_at") {
    if (nextKey === sortKey) {
      updateQuery({ sort: nextKey, dir: sortDirection === "asc" ? "desc" : "asc" });
    } else {
      updateQuery({ sort: nextKey, dir: "asc" });
    }
  }

  const visible = useMemo(() => {
    const filtered = (revisions ?? []).filter((revision) => {
      if (category === "all") {
        return true;
      }
      return provenanceKind(revision.provenance) === category;
    });
    return sortRevisions(filtered, sortKey, sortDirection);
  }, [revisions, category, sortKey, sortDirection]);

  if (error) {
    return (
      <div className="screen">
        <h1>Revisions</h1>
        <ErrorPanel error={error} title="Could not load revisions" onRetry={() => setReloadToken((value) => value + 1)} />
      </div>
    );
  }

  return (
    <div className="screen">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Immutable toy configurations</p>
          <h1>Revisions</h1>
          <p className="lede">
            Fixture policies, corpus variants, and local synthetic revisions. Each revision is
            content-addressed and immutable; editing creates a new revision rather than changing an
            old one.
          </p>
        </div>
        <a className="button primary" href="#/revisions/new">
          Create synthetic revision
        </a>
      </div>

      <section className="panel" aria-labelledby="revision-filters-heading">
        <h2 id="revision-filters-heading">Search and filter</h2>
        <div className="filter-grid">
          <label>
            Search name, ID, or provenance
            <input
              type="search"
              value={search}
              onChange={(event) => updateQuery({ query: event.target.value })}
              placeholder="baseline, variant, local..."
            />
          </label>
          <label>
            Provenance
            <select
              value={category}
              onChange={(event) => updateQuery({ category: event.target.value === "all" ? "" : event.target.value })}
            >
              {CATEGORY_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="button-row">
          <button
            type="button"
            className="button secondary"
            onClick={() => navigate("#/revisions", { replace: true })}
          >
            Reset filters
          </button>
          <span className="muted" role="status" aria-live="polite">
            {revisions ? `${visible.length} revision${visible.length === 1 ? "" : "s"} shown` : "Loading..."}
          </span>
        </div>
      </section>

      <section className="panel" aria-labelledby="revision-table-heading">
        <h2 id="revision-table-heading">Revision list</h2>
        {!revisions ? (
          <LoadingPanel label="Loading revisions..." />
        ) : visible.length === 0 ? (
          <div className="empty-state">
            <h3>No revisions match these filters</h3>
            <p>Reset the filters or create a new local synthetic revision.</p>
            <a className="button secondary" href="#/revisions/new">
              Create synthetic revision
            </a>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th
                    scope="col"
                    aria-sort={
                      sortKey === "name"
                        ? sortDirection === "asc"
                          ? "ascending"
                          : "descending"
                        : "none"
                    }
                  >
                    <button type="button" className="sort-button" onClick={() => updateSort("name")}>
                      Name{sortKey === "name" ? (sortDirection === "asc" ? " ↑" : " ↓") : ""}
                    </button>
                  </th>
                  <th
                    scope="col"
                    aria-sort={
                      sortKey === "revision_id"
                        ? sortDirection === "asc"
                          ? "ascending"
                          : "descending"
                        : "none"
                    }
                  >
                    <button
                      type="button"
                      className="sort-button"
                      onClick={() => updateSort("revision_id")}
                    >
                      Short hash
                      {sortKey === "revision_id" ? (sortDirection === "asc" ? " ↑" : " ↓") : ""}
                    </button>
                  </th>
                  <th scope="col">Parent</th>
                  <th scope="col">Provenance</th>
                  <th
                    scope="col"
                    aria-sort={
                      sortKey === "created_at"
                        ? sortDirection === "asc"
                          ? "ascending"
                          : "descending"
                        : "none"
                    }
                  >
                    <button
                      type="button"
                      className="sort-button"
                      onClick={() => updateSort("created_at")}
                    >
                      Created
                      {sortKey === "created_at" ? (sortDirection === "asc" ? " ↑" : " ↓") : ""}
                    </button>
                  </th>
                  <th scope="col">Diff</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((revision) => (
                  <tr key={revision.revision_id}>
                    <td>
                      <a href={`#/revisions/${encodeURIComponent(revision.revision_id)}`}>
                        {revision.name}
                      </a>
                    </td>
                    <td>
                      <code title={revision.revision_id}>{shortHash(revision.revision_id)}</code>{" "}
                      <CopyButton value={revision.revision_id} />
                    </td>
                    <td>
                      {revision.parent_id ? (
                        <code title={revision.parent_id}>{shortHash(revision.parent_id)}</code>
                      ) : (
                        "None"
                      )}
                    </td>
                    <td>{provenanceLabel(revision.provenance)}</td>
                    <td>{formatDate(revision.created_at)}</td>
                    <td>
                      <a
                        href={`#/revisions/${encodeURIComponent(revision.revision_id)}${
                          revision.parent_id ? "?view=diff" : ""
                        }`}
                      >
                        View diff
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
