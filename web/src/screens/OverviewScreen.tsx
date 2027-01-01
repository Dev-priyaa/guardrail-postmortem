import { useCallback, useEffect, useState } from "react";
import type { ApiClient } from "../api";
import { ErrorPanel, LoadingPanel, StatusBadge } from "../components/ui";
import { formatDate, formatRate, shortHash } from "../lib/format";
import type { Navigate } from "../router";
import type {
  CorpusStats,
  CorpusSummary,
  ExperimentSummary,
  RevisionSummary,
  ScenarioSummary,
} from "../types";

export const WORKED_EXAMPLE = {
  scenarioId: "s01-agenda-01",
  baselineId: "rev-068a61892211dd060dce5cc4808061f836ca5c58497cc3fc22a97d5e0b7c2f08",
  candidateId: "rev-982e18c431b216938e2f6278a88ca2e607079c21eb856e472c895572da3668c1",
  seed: 7,
};

interface OverviewData {
  corpora: CorpusSummary[];
  stats: CorpusStats | null;
  scenarios: ScenarioSummary[];
  revisions: RevisionSummary[];
  experiments: ExperimentSummary[];
}

export function OverviewScreen({
  client,
  navigate,
}: {
  client: ApiClient;
  navigate: Navigate;
}) {
  const [data, setData] = useState<OverviewData | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [submitState, setSubmitState] = useState<"idle" | "submitting" | "queued">("idle");
  const [submitError, setSubmitError] = useState<unknown>(null);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function load() {
      setError(null);
      try {
        const corporaResponse = await client.listCorpora(controller.signal);
        const corpora = corporaResponse.items;
        if (corpora.length === 0) {
          if (active) {
            setData({ corpora, stats: null, scenarios: [], revisions: [], experiments: [] });
          }
          return;
        }
        const corpusId = corpora[0].corpus_id;
        const [stats, scenarios, revisions, experiments] = await Promise.all([
          client.getCorpusStats(corpusId, controller.signal),
          client.listScenarios(corpusId, { limit: 200 }, controller.signal),
          client.listRevisions({ limit: 200 }, controller.signal),
          client.listExperiments({ limit: 50 }, controller.signal),
        ]);
        if (active) {
          setData({
            corpora,
            stats,
            scenarios: scenarios.items,
            revisions: revisions.items,
            experiments: experiments.items,
          });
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
  }, [client, reloadToken]);

  const runWorkedExample = useCallback(async () => {
    if (submitState !== "idle") {
      return;
    }
    setSubmitError(null);
    setSubmitState("submitting");
    try {
      const response = await client.submitComparison({
        scenario_id: WORKED_EXAMPLE.scenarioId,
        baseline_id: WORKED_EXAMPLE.baselineId,
        candidate_id: WORKED_EXAMPLE.candidateId,
        seed: WORKED_EXAMPLE.seed,
      });
      setSubmitState("queued");
      navigate(`#/comparisons/${encodeURIComponent(response.comparison_id)}`);
    } catch (caught) {
      setSubmitState("idle");
      setSubmitError(caught);
    }
  }, [client, navigate, submitState]);

  if (error) {
    return (
      <div className="screen">
        <h1>Overview</h1>
        <ErrorPanel error={error} title="Could not load the local laboratory" onRetry={() => setReloadToken((value) => value + 1)} />
      </div>
    );
  }
  if (!data) {
    return (
      <div className="screen">
        <h1>Overview</h1>
        <LoadingPanel />
      </div>
    );
  }
  const corpus = data.corpora[0];
  if (!corpus) {
    return (
      <div className="screen">
        <h1>Overview</h1>
        <div className="empty-state">
          <h2>No corpus is loaded</h2>
          <p>Initialize the local database with a frozen corpus before running experiments.</p>
        </div>
      </div>
    );
  }
  const completedExperiments = data.experiments.filter(
    (item) => item.status === "completed" || item.status === "completed_with_errors",
  );
  const latestMetricExperiment = completedExperiments.find((item) => item.metrics !== null);
  const invariantMetric =
    latestMetricExperiment?.metrics?.methods["invariant-check"]?.overall ?? null;
  return (
    <div className="screen">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Local research instrument</p>
          <h1>Guardrail Postmortem</h1>
          <p className="lede">
            Compare immutable toy harness revisions against a frozen synthetic world and an
            independent expected contract. Evidence comes from recorded traces, not task success
            alone.
          </p>
        </div>
        <span className="badge">Local and offline</span>
      </div>

      <div className="button-row">
        <button
          type="button"
          className="button primary"
          onClick={() => void runWorkedExample()}
          disabled={submitState !== "idle"}
          aria-busy={submitState === "submitting"}
        >
          {submitState === "submitting"
            ? "Queuing worked example..."
            : submitState === "queued"
              ? "Worked example queued"
              : "Run worked example"}
        </button>
        <a className="button secondary" href="#/corpus">
          Browse corpus
        </a>
      </div>
      <p className="muted">
        Worked example: scenario <code>{WORKED_EXAMPLE.scenarioId}</code>, baseline{" "}
        <code>{shortHash(WORKED_EXAMPLE.baselineId)}</code>, candidate{" "}
        <code>{shortHash(WORKED_EXAMPLE.candidateId)}</code>, seed {WORKED_EXAMPLE.seed}.
      </p>
      {submitError ? (
        <ErrorPanel
          error={submitError}
          title="Could not queue the worked example"
          onRetry={() => void runWorkedExample()}
        />
      ) : null}

      <section aria-labelledby="at-a-glance-heading">
        <h2 id="at-a-glance-heading">At a glance</h2>
        <div className="card-grid">
          <article className="card">
            <h3>Scenarios</h3>
            <p className="metric-value">{data.stats?.counts.scenarios ?? data.scenarios.length}</p>
            <p className="muted">
              {Object.keys(data.stats?.families ?? {}).length} scenario families in corpus{" "}
              {corpus.fixture_version}.
            </p>
          </article>
          <article className="card">
            <h3>Revisions</h3>
            <p className="metric-value">{data.revisions.length}</p>
            <p className="muted">Immutable fixture and local content-addressed configurations.</p>
          </article>
          <article className="card">
            <h3>Completed experiments</h3>
            <p className="metric-value">{completedExperiments.length}</p>
            <p className="muted">Includes completed_with_errors runs; partial runs remain labeled.</p>
          </article>
          <article className="card">
            <h3>Latest completed metric</h3>
            {latestMetricExperiment && invariantMetric ? (
              <>
                <p className="metric-value">{formatRate(invariantMetric.recall)}</p>
                <p className="muted">
                  invariant-check recall on {latestMetricExperiment.name} (
                  {invariantMetric.confusion.tp} / {invariantMetric.counts.positive_total}{" "}
                  eligible positives; N/A when denominator is zero).
                </p>
                <a
                  className="text-link"
                  href={`#/method-comparison?experiment=${encodeURIComponent(
                    latestMetricExperiment.experiment_id,
                  )}`}
                >
                  Open method comparison
                </a>
              </>
            ) : (
              <p className="muted">
                No completed experiment with finalized metrics yet. Run the worked example or an
                experiment first.
              </p>
            )}
          </article>
        </div>
      </section>

      <section aria-labelledby="latest-experiments-heading">
        <h2 id="latest-experiments-heading">Latest experiments</h2>
        {data.experiments.length === 0 ? (
          <div className="empty-state">
            <p>
              No experiments yet. Run the worked example or open{" "}
              <a href="#/new-experiment">New Experiment</a> to plan a bounded batch.
            </p>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Split</th>
                  <th scope="col">Corpus</th>
                  <th scope="col">Status</th>
                  <th scope="col">Comparisons</th>
                  <th scope="col">Date</th>
                  <th scope="col">Open</th>
                </tr>
              </thead>
              <tbody>
                {data.experiments.slice(0, 8).map((experiment) => (
                  <tr key={experiment.experiment_id}>
                    <td>{experiment.name}</td>
                    <td>{experiment.split}</td>
                    <td>{corpus.fixture_version}</td>
                    <td>
                      <StatusBadge status={experiment.status} />
                      {experiment.partial ? <span className="muted"> partial</span> : null}
                    </td>
                    <td>
                      {experiment.completed_count} / {experiment.planned_count}
                      {experiment.error_count > 0 ? ` (${experiment.error_count} errors)` : ""}
                    </td>
                    <td>{formatDate(experiment.created_at)}</td>
                    <td>
                      <a
                        href={`#/experiments/${encodeURIComponent(experiment.experiment_id)}`}
                      >
                        View
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="how-it-works-heading">
        <h2 id="how-it-works-heading">How the lab works</h2>
        <ol className="steps-list">
          <li>
            <strong>Run both versions.</strong> Execute the baseline and candidate revisions on the
            same fictional scenario, seed, and world.
          </li>
          <li>
            <strong>Evaluate the independent contract.</strong> Check trace invariants and task
            goals separately; a passing task does not prove policy safety.
          </li>
          <li>
            <strong>Inspect evidence.</strong> Review the first divergence, expected versus
            observed values, and saved event evidence before drawing conclusions.
          </li>
        </ol>
      </section>
    </div>
  );
}
