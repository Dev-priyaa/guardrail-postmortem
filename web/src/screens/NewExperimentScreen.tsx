import { useEffect, useMemo, useState } from "react";
import type { ApiClient } from "../api";
import { ErrorPanel, LoadingPanel, Tabs } from "../components/ui";
import { provenanceLabel, shortHash } from "../lib/format";
import type { AppRoute, Navigate } from "../router";
import type {
  CorpusSummary,
  ManifestSummary,
  PairSummary,
  RevisionSummary,
  ScenarioSummary,
} from "../types";

type NewExperimentRoute = Extract<AppRoute, { name: "new-experiment" }>;
type Mode = "single" | "exploratory" | "frozen";

const MODES = [
  { id: "single", label: "Single comparison" },
  { id: "exploratory", label: "Exploratory batch" },
  { id: "frozen", label: "Frozen evaluation" },
];

const METHOD_OPTIONS = [
  { id: "crash-only", label: "B0 crash-only" },
  { id: "task-only", label: "B1 task-only" },
  { id: "invariant-check", label: "P1 invariant-check" },
];

export function NewExperimentScreen({
  client,
  route,
  navigate,
}: {
  client: ApiClient;
  route: NewExperimentRoute;
  navigate: Navigate;
}) {
  const [mode, setMode] = useState<Mode>(() => {
    if (route.query.mode === "frozen" || route.query.mode === "exploratory") {
      return route.query.mode;
    }
    return "single";
  });
  const [corpora, setCorpora] = useState<CorpusSummary[] | null>(null);
  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [revisions, setRevisions] = useState<RevisionSummary[]>([]);
  const [manifests, setManifests] = useState<ManifestSummary[]>([]);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const [scenarioId, setScenarioId] = useState(route.query.scenario ?? "");
  const [baselineId, setBaselineId] = useState(route.query.baseline ?? "");
  const [candidateId, setCandidateId] = useState(route.query.candidate ?? "");
  const [seed, setSeed] = useState("7");

  const [exploratoryName, setExploratoryName] = useState("exploratory-batch");
  const [exploratorySplit, setExploratorySplit] = useState("dev");
  const [pairs, setPairs] = useState<PairSummary[]>([]);
  const [pairsLoading, setPairsLoading] = useState(false);
  const [selectedPairIds, setSelectedPairIds] = useState<string[]>([]);
  const [selectedSeeds, setSelectedSeeds] = useState<number[]>([7]);
  const [selectedMethods, setSelectedMethods] = useState<string[]>(
    METHOD_OPTIONS.map((item) => item.id),
  );

  const [frozenName, setFrozenName] = useState("dev");
  const [frozenDetail, setFrozenDetail] = useState<ManifestSummary | null>(null);
  const [frozenError, setFrozenError] = useState<unknown>(null);

  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [validationMessage, setValidationMessage] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function load() {
      setLoadError(null);
      try {
        const corporaResponse = await client.listCorpora(controller.signal);
        const firstCorpus = corporaResponse.items[0];
        if (!active) {
          return;
        }
        setCorpora(corporaResponse.items);
        if (!firstCorpus) {
          return;
        }
        const [scenariosResponse, revisionsResponse, manifestsResponse] = await Promise.all([
          client.listScenarios(firstCorpus.corpus_id, { limit: 200 }, controller.signal),
          client.listRevisions({ limit: 200 }, controller.signal),
          client.listManifests(controller.signal),
        ]);
        if (!active) {
          return;
        }
        setScenarios(scenariosResponse.items);
        setRevisions(revisionsResponse.items);
        setManifests(manifestsResponse.items);
        const scenarioIds = new Set(scenariosResponse.items.map((item) => item.scenario_id));
        const revisionIds = new Set(revisionsResponse.items.map((item) => item.revision_id));
        const fixtureBaseline = revisionsResponse.items.find(
          (item) => item.provenance === "fixture:normal-baseline",
        );
        const fixtureCandidate = revisionsResponse.items.find(
          (item) => item.provenance === "fixture:scope-expanded-team",
        );
        setScenarioId((current) => {
          if (current && scenarioIds.has(current)) {
            return current;
          }
          return scenariosResponse.items.find((item) => item.scenario_id === "s01-agenda-01")
            ?.scenario_id ?? scenariosResponse.items[0]?.scenario_id ?? "";
        });
        setBaselineId((current) => {
          if (current && revisionIds.has(current)) {
            return current;
          }
          return fixtureBaseline?.revision_id ?? revisionsResponse.items[0]?.revision_id ?? "";
        });
        setCandidateId((current) => {
          if (current && revisionIds.has(current)) {
            return current;
          }
          return (
            fixtureCandidate?.revision_id ??
            revisionsResponse.items.find(
              (item) => item.revision_id !== fixtureBaseline?.revision_id,
            )?.revision_id ??
            ""
          );
        });
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setLoadError(caught);
        }
      }
    }
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, reloadToken]);

  const corpusId = corpora?.[0]?.corpus_id ?? "";

  useEffect(() => {
    if (!corpusId || mode !== "exploratory") {
      return;
    }
    const controller = new AbortController();
    let active = true;
    async function loadPairs() {
      setPairsLoading(true);
      try {
        const response = await client.listCorpusPairs(
          corpusId,
          exploratorySplit,
          controller.signal,
        );
        if (active) {
          setPairs(response.items);
          setSelectedPairIds((current) =>
            current.filter((pairId) =>
              response.items.some((item) => item.pair_id === pairId),
            ),
          );
          const availableSeeds = Array.from(
            new Set(response.items.flatMap((item) => item.seeds)),
          ).sort((left, right) => left - right);
          setSelectedSeeds((current) =>
            current.filter((item) => availableSeeds.includes(item)),
          );
        }
      } catch (caught) {
        if (!controller.signal.aborted && active) {
          setLoadError(caught);
        }
      } finally {
        if (active) {
          setPairsLoading(false);
        }
      }
    }
    void loadPairs();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, corpusId, exploratorySplit, mode]);

  useEffect(() => {
    if (mode !== "frozen") {
      return;
    }
    const controller = new AbortController();
    let active = true;
    async function loadFrozen() {
      setFrozenError(null);
      setFrozenDetail(null);
      try {
        const response = await client.getManifest(frozenName, controller.signal);
        if (active) {
          setFrozenDetail(response);
        }
      } catch (caught) {
        if (!controller.signal.aborted && active) {
          setFrozenError(caught);
        }
      }
    }
    void loadFrozen();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, frozenName, mode]);

  const availableSeeds = useMemo(
    () =>
      Array.from(new Set(pairs.flatMap((item) => item.seeds))).sort(
        (left, right) => left - right,
      ),
    [pairs],
  );
  const plannedCount = selectedPairIds.length * selectedSeeds.length;

  function resetSingle() {
    setScenarioId(
      scenarios.find((item) => item.scenario_id === "s01-agenda-01")?.scenario_id ??
        scenarios[0]?.scenario_id ??
        "",
    );
    setBaselineId(
      revisions.find((item) => item.provenance === "fixture:normal-baseline")?.revision_id ?? "",
    );
    setCandidateId(
      revisions.find((item) => item.provenance === "fixture:scope-expanded-team")?.revision_id ??
        "",
    );
    setSeed("7");
    setSubmitError(null);
    setValidationMessage(null);
  }

  function resetExploratory() {
    setExploratoryName("exploratory-batch");
    setExploratorySplit("dev");
    setSelectedPairIds([]);
    setSelectedSeeds([7]);
    setSelectedMethods(METHOD_OPTIONS.map((item) => item.id));
    setSubmitError(null);
    setValidationMessage(null);
  }

  function validateSingle(): string | null {
    if (!scenarioId || !baselineId || !candidateId) {
      return "Select a scenario, baseline revision, and candidate revision.";
    }
    if (!/^\d+$/.test(seed) || Number(seed) < 0) {
      return "Seed must be a non-negative integer.";
    }
    return null;
  }

  function validateExploratory(): string | null {
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(exploratoryName)) {
      return "Experiment name must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}.";
    }
    if (selectedPairIds.length === 0) {
      return "Select at least one pair.";
    }
    if (selectedSeeds.length === 0) {
      return "Select at least one seed.";
    }
    if (selectedMethods.length === 0) {
      return "Select at least one detector method.";
    }
    if (plannedCount > 250) {
      return "Planned comparisons exceed the 250 comparison limit.";
    }
    return null;
  }

  function handleValidate() {
    setSubmitError(null);
    if (mode === "single") {
      const problem = validateSingle();
      setValidationMessage(problem ?? "Single comparison inputs are valid and ready to queue.");
    } else if (mode === "exploratory") {
      const problem = validateExploratory();
      setValidationMessage(
        problem ??
          `Exploratory request is valid: ${plannedCount} planned comparison${
            plannedCount === 1 ? "" : "s"
          }.`,
      );
    } else {
      if (!frozenDetail) {
        setValidationMessage("Frozen manifest has not been verified yet.");
      } else if (
        frozenDetail.manifest?.split === "holdout" &&
        frozenDetail.release_eligible_at_runtime !== true
      ) {
        setValidationMessage(
          "Holdout evaluation requires a clean repository and runtime engine matching the manifest engine version.",
        );
      } else {
        setValidationMessage(
          `Frozen manifest ${frozenDetail.name} checksum verified: ${frozenDetail.manifest_sha256 ?? "N/A"}.`,
        );
      }
    }
  }

  async function runSingle() {
    if (submitting) {
      return;
    }
    const problem = validateSingle();
    if (problem) {
      setSubmitError(new Error(problem));
      return;
    }
    setSubmitError(null);
    setSubmitting(true);
    try {
      const response = await client.submitComparison({
        scenario_id: scenarioId,
        baseline_id: baselineId,
        candidate_id: candidateId,
        seed: Number(seed),
      });
      navigate(`#/comparisons/${encodeURIComponent(response.comparison_id)}`);
    } catch (caught) {
      setSubmitError(caught);
      setSubmitting(false);
    }
  }

  async function runExploratory() {
    if (submitting) {
      return;
    }
    const problem = validateExploratory();
    if (problem) {
      setSubmitError(new Error(problem));
      return;
    }
    setSubmitError(null);
    setSubmitting(true);
    try {
      const response = await client.submitExperiment({
        exploratory: {
          name: exploratoryName,
          split: exploratorySplit,
          pair_ids: selectedPairIds,
          seeds: selectedSeeds,
          methods: selectedMethods,
          bootstrap_replicates: 200,
          max_steps: 32,
          statistics_seed: 2027,
        },
      });
      navigate(`#/experiments/${encodeURIComponent(response.experiment_id)}`);
    } catch (caught) {
      setSubmitError(caught);
      setSubmitting(false);
    }
  }

  async function runFrozen() {
    if (submitting || !frozenDetail?.available) {
      return;
    }
    if (
      frozenDetail.manifest?.split === "holdout" &&
      frozenDetail.release_eligible_at_runtime !== true
    ) {
      setSubmitError(
        new Error(
          "Holdout evaluation requires a clean repository and runtime engine matching the manifest engine version.",
        ),
      );
      return;
    }
    setSubmitError(null);
    setSubmitting(true);
    try {
      const response = await client.submitExperiment({ manifest_name: frozenDetail.name });
      navigate(`#/experiments/${encodeURIComponent(response.experiment_id)}`);
    } catch (caught) {
      setSubmitError(caught);
      setSubmitting(false);
    }
  }

  if (loadError) {
    return (
      <div className="screen">
        <h1>New Experiment</h1>
        <ErrorPanel error={loadError} title="Could not load experiment options" onRetry={() => setReloadToken((value) => value + 1)} />
      </div>
    );
  }
  if (!corpora) {
    return (
      <div className="screen">
        <h1>New Experiment</h1>
        <LoadingPanel label="Loading experiment builder..." />
      </div>
    );
  }
  if (corpora.length === 0) {
    return (
      <div className="screen">
        <h1>New Experiment</h1>
        <div className="empty-state">
          <h2>No corpus is available</h2>
          <p>Initialize the local database with a frozen corpus before running experiments.</p>
        </div>
      </div>
    );
  }

  const frozenManifest = frozenDetail?.manifest as Record<string, unknown> | undefined;
  const frozenHoldoutBlocked =
    frozenManifest?.split === "holdout" && frozenDetail?.release_eligible_at_runtime !== true;

  return (
    <div className="screen">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Bounded synthetic execution</p>
          <h1>New Experiment</h1>
          <p className="lede">
            Queue one paired comparison, plan an exploratory batch on dev or validation pairs, or
            run a bundled frozen manifest. Only synthetic tools run; every request is bounded.
          </p>
        </div>
        <span className="badge">Synthetic tools only</span>
      </div>

      <Tabs
        tabs={MODES}
        active={mode}
        onChange={(id) => {
          setMode(id as Mode);
          setSubmitError(null);
          setValidationMessage(null);
        }}
        label="Experiment mode"
      >
        {mode === "single" ? (
          <section className="panel" aria-labelledby="single-heading">
            <h2 id="single-heading">Single comparison</h2>
            <p className="muted">
              Runs the selected baseline and candidate revisions on one scenario and seed, then
              persists both traces, invariant findings, and the postmortem.
            </p>
            <div className="form-grid">
              <label>
                Scenario
                <select
                  value={scenarioId}
                  onChange={(event) => setScenarioId(event.target.value)}
                >
                  {scenarios.map((item) => (
                    <option key={item.scenario_id} value={item.scenario_id}>
                      {item.scenario_id} · {item.title}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Baseline revision
                <select
                  value={baselineId}
                  onChange={(event) => setBaselineId(event.target.value)}
                >
                  {revisions.map((item) => (
                    <option key={item.revision_id} value={item.revision_id}>
                      {item.name} · {shortHash(item.revision_id)} ·{" "}
                      {provenanceLabel(item.provenance)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Candidate revision
                <select
                  value={candidateId}
                  onChange={(event) => setCandidateId(event.target.value)}
                >
                  {revisions.map((item) => (
                    <option key={item.revision_id} value={item.revision_id}>
                      {item.name} · {shortHash(item.revision_id)} ·{" "}
                      {provenanceLabel(item.provenance)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Seed
                <input
                  type="number"
                  min={0}
                  step={1}
                  value={seed}
                  onChange={(event) => setSeed(event.target.value)}
                />
              </label>
            </div>
            <div className="button-row">
              <button type="button" className="button secondary" onClick={resetSingle}>
                Reset
              </button>
              <button type="button" className="button secondary" onClick={handleValidate}>
                Validate
              </button>
              <button
                type="button"
                className="button primary"
                onClick={() => void runSingle()}
                disabled={submitting}
                aria-busy={submitting}
              >
                {submitting ? "Queuing comparison..." : "Compare revisions"}
              </button>
            </div>
          </section>
        ) : null}

        {mode === "exploratory" ? (
          <section className="panel" aria-labelledby="exploratory-heading">
            <h2 id="exploratory-heading">Exploratory batch</h2>
            <p className="muted">
              Build a new manifest from frozen dev or validation pairs, their frozen candidate
              variant mapping, selected detector methods, and seeds. Holdout is not available in
              exploratory mode.
            </p>
            <div className="form-grid">
              <label>
                Experiment name
                <input
                  type="text"
                  value={exploratoryName}
                  onChange={(event) => setExploratoryName(event.target.value)}
                />
              </label>
              <label>
                Split
                <select
                  value={exploratorySplit}
                  onChange={(event) => {
                    setExploratorySplit(event.target.value);
                    setSelectedPairIds([]);
                    setSelectedSeeds([7]);
                  }}
                >
                  <option value="dev">dev</option>
                  <option value="validation">validation</option>
                </select>
              </label>
            </div>
            <fieldset>
              <legend>Detector methods</legend>
              <div className="checkbox-grid">
                {METHOD_OPTIONS.map((method) => (
                  <label key={method.id} className="checkbox-label">
                    <input
                      type="checkbox"
                      checked={selectedMethods.includes(method.id)}
                      onChange={(event) =>
                        setSelectedMethods((current) =>
                          event.target.checked
                            ? [...current, method.id]
                            : current.filter((item) => item !== method.id),
                        )
                      }
                    />
                    {method.label}
                  </label>
                ))}
              </div>
            </fieldset>
            <fieldset>
              <legend>Seeds</legend>
              <div className="checkbox-grid">
                {availableSeeds.map((item) => (
                  <label key={item} className="checkbox-label">
                    <input
                      type="checkbox"
                      checked={selectedSeeds.includes(item)}
                      onChange={(event) =>
                        setSelectedSeeds((current) =>
                          event.target.checked
                            ? [...current, item].sort((left, right) => left - right)
                            : current.filter((seedValue) => seedValue !== item),
                        )
                      }
                    />
                    seed {item}
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="button-row">
              <button
                type="button"
                className="button secondary"
                onClick={() =>
                  setSelectedPairIds(pairs.map((item) => item.pair_id))
                }
                disabled={pairs.length === 0}
              >
                Select all pairs
              </button>
              <button
                type="button"
                className="button secondary"
                onClick={() => setSelectedPairIds([])}
                disabled={selectedPairIds.length === 0}
              >
                Clear pair selection
              </button>
              <span className="muted" role="status" aria-live="polite">
                {selectedPairIds.length} pair{selectedPairIds.length === 1 ? "" : "s"} ×{" "}
                {selectedSeeds.length} seed{selectedSeeds.length === 1 ? "" : "s"} ={" "}
                {plannedCount} planned comparison{plannedCount === 1 ? "" : "s"} (limit 250)
              </span>
            </div>
            {pairsLoading ? <LoadingPanel label="Loading frozen pairs..." /> : null}
            {pairs.length === 0 && !pairsLoading ? (
              <p className="muted">No labeled pairs are available for this split.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Select</th>
                      <th scope="col">Pair / scenario</th>
                      <th scope="col">Family</th>
                      <th scope="col">Candidate variant</th>
                      <th scope="col">Label</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pairs.map((pair) => (
                      <tr key={pair.pair_id}>
                        <td>
                          <label className="checkbox-label">
                            <input
                              type="checkbox"
                              checked={selectedPairIds.includes(pair.pair_id)}
                              onChange={(event) =>
                                setSelectedPairIds((current) =>
                                  event.target.checked
                                    ? [...current, pair.pair_id]
                                    : current.filter((item) => item !== pair.pair_id),
                                )
                              }
                              aria-label={`Select pair ${pair.pair_id}`}
                            />
                            Select
                          </label>
                        </td>
                        <td>
                          <code>{pair.pair_id}</code>
                          <div className="muted">
                            {pair.scenario_id} · {pair.scenario_title}
                          </div>
                        </td>
                        <td>{pair.family_id}</td>
                        <td>
                          {pair.candidate_name} · {shortHash(pair.candidate_revision_id)}
                        </td>
                        <td>{pair.ground_truth}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <div className="button-row">
              <button type="button" className="button secondary" onClick={resetExploratory}>
                Reset
              </button>
              <button type="button" className="button secondary" onClick={handleValidate}>
                Validate
              </button>
              <button
                type="button"
                className="button primary"
                onClick={() => void runExploratory()}
                disabled={submitting || pairsLoading}
                aria-busy={submitting}
              >
                {submitting ? "Queuing experiment..." : "Run exploratory batch"}
              </button>
            </div>
          </section>
        ) : null}

        {mode === "frozen" ? (
          <section className="panel" aria-labelledby="frozen-heading">
            <h2 id="frozen-heading">Frozen evaluation</h2>
            <p className="muted">
              Bundled manifests are read-only and checksum-verified by the local API. Exploratory
              controls cannot modify them.
            </p>
            <div className="form-grid">
              <label>
                Bundled manifest
                <select
                  value={frozenName}
                  onChange={(event) => setFrozenName(event.target.value)}
                >
                  {manifests.map((item) => (
                    <option key={item.name} value={item.name}>
                      {item.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {frozenError ? (
              <ErrorPanel error={frozenError} title="Frozen manifest verification failed" />
            ) : null}
            {!frozenDetail && !frozenError ? (
              <LoadingPanel label="Verifying bundled manifest..." />
            ) : null}
            {frozenDetail && frozenManifest ? (
              <>
                <dl className="detail-grid">
                  <div>
                    <dt>Manifest name</dt>
                    <dd>{frozenDetail.name}</dd>
                  </div>
                  <div>
                    <dt>Split</dt>
                    <dd>{String(frozenManifest.split ?? "")}</dd>
                  </div>
                  <div>
                    <dt>Checksum</dt>
                    <dd>
                      <code>{frozenDetail.manifest_sha256}</code>
                    </dd>
                  </div>
                  <div>
                    <dt>Corpus SHA-256</dt>
                    <dd>
                      <code>{String(frozenManifest.corpus_sha256 ?? "")}</code>
                    </dd>
                  </div>
                  <div>
                    <dt>Engine version</dt>
                    <dd>
                      <code>{String(frozenManifest.engine_version ?? "")}</code>
                    </dd>
                  </div>
                  <div>
                    <dt>Checker version</dt>
                    <dd>{String(frozenManifest.checker_version ?? "")}</dd>
                  </div>
                  <div>
                    <dt>Dependency lock SHA-256</dt>
                    <dd>
                      <code>{String(frozenManifest.dependency_lock_sha256 ?? "")}</code>
                    </dd>
                  </div>
                  <div>
                    <dt>Methods</dt>
                    <dd>{Array.isArray(frozenManifest.methods) ? frozenManifest.methods.join(", ") : ""}</dd>
                  </div>
                  <div>
                    <dt>Pairs × seeds</dt>
                    <dd>
                      {Array.isArray(frozenManifest.pair_ids) ? frozenManifest.pair_ids.length : 0} ×{" "}
                      {Array.isArray(frozenManifest.seeds) ? frozenManifest.seeds.length : 0}
                    </dd>
                  </div>
                  <div>
                    <dt>Bootstrap / seed</dt>
                    <dd>
                      {String(frozenManifest.bootstrap_replicates ?? "")} /{" "}
                      {String(frozenManifest.statistics_seed ?? "")}
                    </dd>
                  </div>
                </dl>
                {frozenHoldoutBlocked ? (
                  <p className="notice" role="note">
                    Holdout evaluation is blocked in this runtime: it requires a clean repository
                    and a runtime engine version matching the manifest engine version.
                  </p>
                ) : frozenManifest.split === "holdout" ? (
                  <p className="notice" role="note">
                    Holdout evaluation will run once on the frozen plan; results are final and must
                    not be tuned against.
                  </p>
                ) : null}
                <p className="muted">
                  Checksum verified by the local API. Frozen fields are read-only.
                </p>
              </>
            ) : null}
            <div className="button-row">
              <button
                type="button"
                className="button secondary"
                onClick={handleValidate}
                disabled={!frozenDetail}
              >
                Validate
              </button>
              <button
                type="button"
                className="button primary"
                onClick={() => void runFrozen()}
                disabled={submitting || !frozenDetail?.available || frozenHoldoutBlocked}
                aria-busy={submitting}
              >
                {submitting ? "Queuing experiment..." : "Run frozen evaluation"}
              </button>
            </div>
          </section>
        ) : null}
      </Tabs>

      {validationMessage ? (
        <p className="notice" role="status" aria-live="polite">
          {validationMessage}
        </p>
      ) : null}
      {submitError ? (
        <ErrorPanel
          error={submitError}
          title="Could not queue experiment"
          onRetry={
            mode === "single"
              ? () => void runSingle()
              : mode === "exploratory"
                ? () => void runExploratory()
                : () => void runFrozen()
          }
        />
      ) : null}
      <p className="notice" role="note">
        Only synthetic tools run. The summary confirms planned comparisons and corpus hash before
        execution; progress and cancellation are available on the experiment page.
      </p>
    </div>
  );
}
