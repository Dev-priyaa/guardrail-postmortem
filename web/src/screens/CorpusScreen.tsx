import { useEffect, useMemo, useState } from "react";
import type { ApiClient } from "../api";
import { ErrorPanel, LoadingPanel } from "../components/ui";
import {
  formatDate,
  shortHash,
  sortScenarios,
  type ScenarioSortKey,
  type SortDirection,
} from "../lib/format";
import { routeToHash, withQuery, type AppRoute, type Navigate } from "../router";
import type { CorpusStats, CorpusSummary, ScenarioSummary } from "../types";

type CorpusRoute = Extract<AppRoute, { name: "corpus" }>;

const SPLIT_OPTIONS = ["dev", "validation", "holdout"];
const SORT_OPTIONS: Array<{ value: ScenarioSortKey; label: string }> = [
  { value: "scenario_id", label: "Scenario ID" },
  { value: "title", label: "Title" },
  { value: "family_id", label: "Family" },
  { value: "split", label: "Split" },
];

export function CorpusScreen({
  client,
  route,
  navigate,
}: {
  client: ApiClient;
  route: CorpusRoute;
  navigate: Navigate;
}) {
  const [corpora, setCorpora] = useState<CorpusSummary[] | null>(null);
  const [corporaError, setCorporaError] = useState<unknown>(null);
  const [stats, setStats] = useState<CorpusStats | null>(null);
  const [scenarios, setScenarios] = useState<ScenarioSummary[] | null>(null);
  const [listError, setListError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const family = route.query.family ?? "";
  const split = route.query.split ?? "";
  const search = route.query.query ?? "";
  const onlyLabeled = route.query.labeled === "1";
  const sortKey = (route.query.sort as ScenarioSortKey | undefined) ?? "scenario_id";
  const sortDirection: SortDirection = route.query.dir === "desc" ? "desc" : "asc";
  const requestedCorpus = route.query.corpus ?? "";

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function loadCorpora() {
      setCorporaError(null);
      try {
        const response = await client.listCorpora(controller.signal);
        if (active) {
          setCorpora(response.items);
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setCorporaError(caught);
        }
      }
    }
    void loadCorpora();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, reloadToken]);

  const selectedCorpus = useMemo(() => {
    if (!corpora || corpora.length === 0) {
      return null;
    }
    return corpora.find((item) => item.corpus_id === requestedCorpus) ?? corpora[0];
  }, [corpora, requestedCorpus]);

  useEffect(() => {
    if (!selectedCorpus) {
      return;
    }
    const selectedCorpusId = selectedCorpus.corpus_id;
    const controller = new AbortController();
    let active = true;
    async function loadData() {
      setListError(null);
      try {
        const [statsResponse, scenariosResponse] = await Promise.all([
          client.getCorpusStats(selectedCorpusId, controller.signal),
          client.listScenarios(
            selectedCorpusId,
            {
              family,
              split,
              query: search,
              onlyLabeled,
              limit: 200,
            },
            controller.signal,
          ),
        ]);
        if (active) {
          setStats(statsResponse);
          setScenarios(scenariosResponse.items);
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setListError(caught);
        }
      }
    }
    void loadData();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, selectedCorpus, family, split, search, onlyLabeled, reloadToken]);

  function updateFilters(updates: Record<string, string>) {
    const corpusId = selectedCorpus?.corpus_id ?? requestedCorpus;
    const next = withQuery(route, { corpus: corpusId, ...updates });
    navigate(routeToHash(next), { replace: true });
  }

  function updateSort(nextKey: ScenarioSortKey) {
    if (nextKey === sortKey) {
      updateFilters({ sort: nextKey, dir: sortDirection === "asc" ? "desc" : "asc" });
    } else {
      updateFilters({ sort: nextKey, dir: "asc" });
    }
  }

  function resetFilters() {
    const corpusId = selectedCorpus?.corpus_id ?? requestedCorpus;
    navigate(
      routeToHash({
        name: "corpus",
        query: corpusId ? { corpus: corpusId } : {},
      }),
      { replace: true },
    );
  }

  function downloadManifest() {
    if (!selectedCorpus) {
      return;
    }
    const blob = new Blob([JSON.stringify(selectedCorpus.manifest, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `corpus-${selectedCorpus.fixture_version}-manifest.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  if (corporaError) {
    return (
      <div className="screen">
        <h1>Corpus</h1>
        <ErrorPanel error={corporaError} title="Could not load corpora" onRetry={() => setReloadToken((value) => value + 1)} />
      </div>
    );
  }
  if (!corpora) {
    return (
      <div className="screen">
        <h1>Corpus</h1>
        <LoadingPanel />
      </div>
    );
  }
  if (corpora.length === 0) {
    return (
      <div className="screen">
        <h1>Corpus</h1>
        <div className="empty-state">
          <h2>No corpus versions available</h2>
          <p>Initialize the local database with a frozen corpus directory first.</p>
        </div>
      </div>
    );
  }
  if (!selectedCorpus) {
    return (
      <div className="screen">
        <h1>Corpus</h1>
        <LoadingPanel label="Loading corpus selection..." />
      </div>
    );
  }

  const sorted = sortScenarios(scenarios ?? [], sortKey, sortDirection);
  const hasFilters = Boolean(family || split || search || onlyLabeled);
  const returnQuery = routeToHash(route).slice(1);
  const familyOptions = Object.keys(stats?.families ?? {}).sort();

  return (
    <div className="screen">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Read-only fixture browser</p>
          <h1>Corpus</h1>
          <p className="lede">
            Browse the frozen synthetic worlds, scenarios, expected contracts, and public label
            metadata. Fixture content is immutable; no control on this page can alter the corpus.
          </p>
        </div>
        <span className="badge">Frozen corpus</span>
      </div>

      <section className="panel" aria-labelledby="corpus-selection-heading">
        <h2 id="corpus-selection-heading">Corpus version</h2>
        <div className="form-grid">
          <label>
            Corpus version
            <select
              value={selectedCorpus.corpus_id}
              onChange={(event) => updateFilters({ corpus: event.target.value })}
            >
              {corpora.map((item) => (
                <option key={item.corpus_id} value={item.corpus_id}>
                  {item.fixture_version} ({item.corpus_id})
                </option>
              ))}
            </select>
          </label>
          <div className="inline-detail">
            <span className="muted">Digest</span>
            <code>{shortHash(selectedCorpus.digest, 16)}</code>
            <span className="muted">Schema {selectedCorpus.schema_version}</span>
          </div>
        </div>
        <p>{selectedCorpus.description}</p>
        <div className="button-row">
          <button type="button" className="button secondary" onClick={downloadManifest}>
            Download corpus manifest JSON
          </button>
          <a className="button secondary" href="#/about">
            Documentation and reproducibility
          </a>
        </div>
      </section>

      {stats ? (
        <section className="panel" aria-labelledby="dataset-stats-heading">
          <h2 id="dataset-stats-heading">Dataset stats</h2>
          <p className="muted">
            Corpus {stats.fixture_version}, digest <code>{shortHash(stats.digest, 16)}</code>.
            Counts below come from the loaded corpus metadata.
          </p>
          <div className="stat-grid">
            <div>
              <span className="stat-label">Scenarios</span>
              <strong>{stats.counts.scenarios}</strong>
            </div>
            <div>
              <span className="stat-label">Worlds</span>
              <strong>{stats.counts.worlds}</strong>
            </div>
            <div>
              <span className="stat-label">Contracts</span>
              <strong>{stats.counts.contracts}</strong>
            </div>
            <div>
              <span className="stat-label">Policies</span>
              <strong>{stats.counts.policies}</strong>
            </div>
            <div>
              <span className="stat-label">Variants</span>
              <strong>{stats.counts.variants}</strong>
            </div>
            <div>
              <span className="stat-label">Labels</span>
              <strong>{stats.counts.labels}</strong>
            </div>
          </div>
          <div className="two-column">
            <div>
              <h3>Split distribution</h3>
              <table>
                <thead>
                  <tr>
                    <th scope="col">Split</th>
                    <th scope="col">Scenarios</th>
                    <th scope="col">Labels</th>
                    <th scope="col">Positive</th>
                    <th scope="col">Negative</th>
                    <th scope="col">Baseline defective</th>
                  </tr>
                </thead>
                <tbody>
                  {SPLIT_OPTIONS.map((splitName) => {
                    const item = stats.splits[splitName];
                    if (!item) {
                      return null;
                    }
                    return (
                      <tr key={splitName}>
                        <th scope="row">{splitName}</th>
                        <td>{item.scenarios}</td>
                        <td>{item.labels}</td>
                        <td>{item.positive}</td>
                        <td>{item.negative}</td>
                        <td>{item.baseline_defective}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div>
              <h3>Label balance</h3>
              <p>
                Total {stats.label_balance.total}: {stats.label_balance.positive} positive,{" "}
                {stats.label_balance.negative} negative,{" "}
                {stats.label_balance.baseline_defective} baseline_defective,{" "}
                {stats.label_balance.unknown} unknown, {stats.label_balance.invalid_fixture} invalid
                fixture.
              </p>
              <p className="muted">{stats.label_note}</p>
              <h3>Families</h3>
              <ul className="chip-list">
                {Object.entries(stats.families).map(([familyId, familyStats]) => (
                  <li key={familyId}>
                    <span className="chip">
                      {familyId}: {familyStats.scenarios} scenarios, {familyStats.labels} labels,{" "}
                      {familyStats.split ?? "mixed"}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </section>
      ) : null}

      <section className="panel" aria-labelledby="scenario-filters-heading">
        <h2 id="scenario-filters-heading">Filter scenarios</h2>
        <div className="filter-grid">
          <label>
            Family
            <select value={family} onChange={(event) => updateFilters({ family: event.target.value })}>
              <option value="">All families</option>
              {familyOptions.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </label>
          <label>
            Split
            <select value={split} onChange={(event) => updateFilters({ split: event.target.value })}>
              <option value="">All splits</option>
              {SPLIT_OPTIONS.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </label>
          <label>
            Search ID or description
            <input
              type="search"
              value={search}
              onChange={(event) => updateFilters({ query: event.target.value })}
              placeholder="agenda, tasks, shared..."
            />
          </label>
          <label className="checkbox-label">
            <input
              type="checkbox"
              checked={onlyLabeled}
              onChange={(event) => updateFilters({ labeled: event.target.checked ? "1" : "" })}
            />
            Only labeled fixtures
          </label>
        </div>
        <div className="button-row">
          <button type="button" className="button secondary" onClick={resetFilters}>
            Reset filters
          </button>
          <span className="muted" role="status" aria-live="polite">
            {scenarios ? `${sorted.length} scenario${sorted.length === 1 ? "" : "s"} shown` : "Loading..."}
          </span>
        </div>
      </section>

      {listError ? (
        <ErrorPanel error={listError} title="Could not load scenarios" onRetry={() => setReloadToken((value) => value + 1)} />
      ) : null}

      <section className="panel" aria-labelledby="scenario-table-heading">
        <h2 id="scenario-table-heading">Scenarios</h2>
        {!scenarios ? (
          <LoadingPanel label="Loading scenarios..." />
        ) : sorted.length === 0 ? (
          <div className="empty-state">
            {hasFilters ? (
              <>
                <h3>No scenarios match these filters</h3>
                <p>Reset the filters to see the full corpus.</p>
                <button type="button" className="button secondary" onClick={resetFilters}>
                  Reset filters
                </button>
              </>
            ) : (
              <>
                <h3>No scenarios in this corpus</h3>
                <p>Choose another corpus version or initialize a corpus.</p>
              </>
            )}
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  {SORT_OPTIONS.map((option) => {
                    const active = option.value === sortKey;
                    return (
                      <th
                        key={option.value}
                        scope="col"
                        aria-sort={
                          active ? (sortDirection === "asc" ? "ascending" : "descending") : "none"
                        }
                      >
                        <button
                          type="button"
                          className="sort-button"
                          onClick={() => updateSort(option.value)}
                        >
                          {option.label}
                          {active ? (sortDirection === "asc" ? " ↑" : " ↓") : ""}
                        </button>
                      </th>
                    );
                  })}
                  <th scope="col">Expected contract</th>
                  <th scope="col">Goals</th>
                  <th scope="col">Fault schedule</th>
                  <th scope="col">Labeled</th>
                </tr>
              </thead>
              <tbody>
                {sorted.map((scenario) => (
                  <tr key={scenario.scenario_id}>
                    <td>
                      <a
                        href={`#/corpus/scenarios/${encodeURIComponent(
                          scenario.scenario_id,
                        )}?return=${encodeURIComponent(returnQuery)}`}
                      >
                        {scenario.scenario_id}
                      </a>
                      <div className="muted">{scenario.title}</div>
                    </td>
                    <td>{scenario.family_id}</td>
                    <td>{scenario.split}</td>
                    <td>
                      <code>{scenario.expected_contract_id}</code>
                    </td>
                    <td>{scenario.goal_count}</td>
                    <td>{scenario.has_fault_schedule ? "Present" : "Absent"}</td>
                    <td>{scenario.labeled ? "Yes" : "No"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="muted">
          Last synchronized {formatDate(selectedCorpus.created_at)}. Scenario rows open read-only
          details; the corpus cannot be modified from the interface.
        </p>
      </section>
    </div>
  );
}
