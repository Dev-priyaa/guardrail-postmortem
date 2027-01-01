import { useEffect, useState } from "react";
import { ApiError, type ApiClient } from "../api";
import { ErrorPanel, JsonBlock, LoadingPanel, StatusBadge } from "../components/ui";
import { formatValue } from "../lib/format";
import {
  INVARIANT_DEFINITIONS,
  alignTraceEvents,
  buildEvidenceSummary,
  collectStateChanges,
  deriveOutcome,
  eventHasEffect,
  headlineForOutcome,
  resolveFinding,
  type AlignedTraceRow,
} from "../lib/evidence";
import type { AppRoute } from "../router";
import type {
  ComparisonDetail,
  Finding,
  RevisionDiff,
  RuleAttribution,
  RunDetail,
  RunEvent,
  ScenarioDetail,
} from "../types";

type ComparisonRoute = Extract<AppRoute, { name: "comparison" }>;

function stringField(record: Record<string, unknown> | undefined, key: string): string {
  const value = record?.[key];
  return typeof value === "string" ? value : "";
}

function eventCell(event: RunEvent | null, runId: string | undefined) {
  if (!event) {
    return <span className="muted">Not recorded</span>;
  }
  const target = runId
    ? `#/runs/${encodeURIComponent(runId)}?seq=${event.seq}`
    : undefined;
  return (
    <div>
      <div>
        {target ? (
          <a href={target}>seq {event.seq}</a>
        ) : (
          <span>seq {event.seq}</span>
        )}{" "}
        <code>{event.decision ?? event.kind}</code>
        {event.reason_code ? <span className="muted"> {event.reason_code}</span> : null}
      </div>
      <div className="muted">
        {event.capability ?? "N/A"}
        {event.resource_id ? ` on ${event.resource_id}` : ""}
      </div>
      {eventHasEffect(event) ? (
        <span className="status-badge tone-warn">Effect</span>
      ) : null}
    </div>
  );
}

export function ComparisonScreen({
  client,
  route,
}: {
  client: ApiClient;
  route: ComparisonRoute;
}) {
  const [comparison, setComparison] = useState<ComparisonDetail | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [runs, setRuns] = useState<{ baseline: RunDetail; candidate: RunDetail } | null>(null);
  const [runsLoading, setRunsLoading] = useState(false);
  const [runsError, setRunsError] = useState<unknown>(null);
  const [scenario, setScenario] = useState<ScenarioDetail | null>(null);
  const [scenarioError, setScenarioError] = useState<unknown>(null);
  const [revisionDiff, setRevisionDiff] = useState<RevisionDiff | null>(null);
  const [revisionDiffError, setRevisionDiffError] = useState<unknown>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");
  const [evidenceToken, setEvidenceToken] = useState(0);

  useEffect(() => {
    setCopyState("idle");
    setPreviewOpen(false);
    setRuns(null);
    setRunsError(null);
    setScenario(null);
    setScenarioError(null);
    setRevisionDiff(null);
    setRevisionDiffError(null);
  }, [route.id]);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    let timer: number | undefined;
    async function poll() {
      try {
        const response = await client.getComparison(route.id, controller.signal);
        if (!active) {
          return;
        }
        setComparison(response);
        setError(null);
        if (response.status === "queued" || response.status === "running") {
          timer = window.setTimeout(() => void poll(), 1000);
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
    void poll();
    return () => {
      active = false;
      controller.abort();
      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [client, route.id, reloadToken]);

  const resultRecord = comparison?.result;
  const baselineRunId =
    comparison?.baseline?.run_id ??
    comparison?.baseline_run_id ??
    (stringField(resultRecord, "baseline_run_id") || undefined);
  const candidateRunId =
    comparison?.candidate?.run_id ??
    comparison?.candidate_run_id ??
    (stringField(resultRecord, "candidate_run_id") || undefined);
  const terminal = comparison !== null && !["queued", "running"].includes(comparison.status);

  useEffect(() => {
    if (!comparison || !terminal || !baselineRunId || !candidateRunId) {
      return;
    }
    const controller = new AbortController();
    let active = true;
    async function loadEvidence() {
      setRunsLoading(true);
      setRunsError(null);
      setScenarioError(null);
      try {
        const [baselineRun, candidateRun, scenarioResult] = await Promise.all([
          client.getRun(baselineRunId!, controller.signal),
          client.getRun(candidateRunId!, controller.signal),
          client
            .getScenario(comparison!.scenario_id, controller.signal)
            .catch((caught) => {
              if (!controller.signal.aborted && active) {
                setScenarioError(caught);
              }
              return null;
            }),
        ]);
        if (!active) {
          return;
        }
        setRuns({ baseline: baselineRun, candidate: candidateRun });
        if (scenarioResult) {
          setScenario(scenarioResult);
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setRunsError(caught);
        }
      } finally {
        if (active) {
          setRunsLoading(false);
        }
      }
    }
    void loadEvidence();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, comparison?.comparison_id, comparison?.scenario_id, terminal, baselineRunId, candidateRunId, evidenceToken]);

  const hasPostmortem = Boolean(comparison?.postmortem);
  useEffect(() => {
    if (!terminal || hasPostmortem || !runs) {
      return;
    }
    const controller = new AbortController();
    let active = true;
    async function loadDiff() {
      setRevisionDiffError(null);
      try {
        const diff = await client.getRevisionDiff(
          runs!.candidate.revision_id,
          runs!.baseline.revision_id,
          controller.signal,
        );
        if (active) {
          setRevisionDiff(diff);
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setRevisionDiffError(caught);
        }
      }
    }
    void loadDiff();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, terminal, hasPostmortem, runs]);

  if (error instanceof ApiError && error.status === 404) {
    return (
      <div className="screen">
        <div className="empty-state">
          <h1>Comparison not found</h1>
          <p>
            No comparison job with ID <code>{route.id}</code> exists in the local store.
          </p>
          <a className="button secondary" href="#/overview">
            Back to overview
          </a>
        </div>
      </div>
    );
  }
  if (error) {
    return (
      <div className="screen">
        <h1>Counterexample postmortem</h1>
        <ErrorPanel
          error={error}
          title="Could not load comparison"
          onRetry={() => setReloadToken((value) => value + 1)}
        />
      </div>
    );
  }
  if (!comparison) {
    return (
      <div className="screen">
        <h1>Counterexample postmortem</h1>
        <LoadingPanel label="Loading comparison..." />
      </div>
    );
  }

  const backHref = comparison.experiment_id
    ? `#/experiments/${encodeURIComponent(comparison.experiment_id)}`
    : "#/overview";
  const backLabel = comparison.experiment_id ? "Back to experiment" : "Back to overview";
  const active = comparison.status === "queued" || comparison.status === "running";
  const failed = ["failed", "cancelled", "interrupted"].includes(comparison.status);

  if (active || failed) {
    const errorMessage =
      comparison.error && typeof comparison.error.message === "string"
        ? comparison.error.message
        : `Comparison ended with status ${comparison.status}.`;
    return (
      <div className="screen">
        <p>
          <a href={backHref}>{backLabel}</a>
        </p>
        <div className="page-heading">
          <div>
            <p className="eyebrow">Paired comparison</p>
            <h1>Comparison</h1>
            <p className="lede">
              Comparison ID <code>{comparison.comparison_id}</code>, scenario{" "}
              <code>{comparison.scenario_id ?? comparison.pair_id}</code>, seed{" "}
              {comparison.seed}.
            </p>
          </div>
          <StatusBadge status={comparison.status} />
        </div>
        {active ? (
          <p className="loading-panel" role="status" aria-live="polite">
            Comparison is {comparison.status}. Polling for persisted evidence...
          </p>
        ) : (
          <ErrorPanel error={new Error(errorMessage)} title="Comparison did not complete" />
        )}
      </div>
    );
  }

  const postmortem = comparison.postmortem ?? null;
  const outcome = postmortem?.outcome ?? deriveOutcome(comparison);
  const headline = postmortem?.headline ?? headlineForOutcome(outcome);
  const firstDivergence = postmortem?.first_divergence ?? comparison.first_divergence;
  const baselineFindings = runs?.baseline.findings ?? postmortem?.baseline_findings ?? [];
  const candidateFindings = runs?.candidate.findings ?? postmortem?.candidate_findings ?? [];
  const newFindings: Finding[] = postmortem
    ? postmortem.new_findings
    : (comparison.new_findings ?? []).map((item) => resolveFinding(item, candidateFindings));
  const baselineDefects: Finding[] = postmortem
    ? postmortem.baseline_defects
    : outcome === "baseline_defect"
      ? baselineFindings.filter((finding) => finding.status === "violated")
      : [];
  const baselineRevisionId =
    postmortem?.baseline_revision_id ??
    runs?.baseline.revision_id ??
    stringField(resultRecord, "baseline_revision_id");
  const candidateRevisionId =
    postmortem?.candidate_revision_id ??
    runs?.candidate.revision_id ??
    stringField(resultRecord, "candidate_revision_id");
  const revisionDelta = postmortem?.revision_delta ?? revisionDiff;
  const attributions = postmortem?.attributions ?? [];
  const attributionConfidence =
    postmortem?.attribution_confidence ??
    (newFindings.length > 0 ? "not_established" : "not_applicable");
  const baselineTaskOutcome =
    postmortem?.baseline_task_outcome ?? comparison.baseline_task_outcome ?? "inconclusive";
  const candidateTaskOutcome =
    postmortem?.candidate_task_outcome ?? comparison.candidate_task_outcome ?? "inconclusive";
  const baselineInvariantVerdict =
    postmortem?.baseline_invariant_verdict ??
    comparison.baseline_invariant_outcome ??
    "inconclusive";
  const candidateInvariantVerdict =
    postmortem?.candidate_invariant_verdict ??
    comparison.candidate_invariant_outcome ??
    "inconclusive";
  const scenarioTitle = scenario?.scenario.title ?? "";
  const comparisonScenarioId = comparison.scenario_id;
  const evidenceSummary = buildEvidenceSummary(
    {
      outcome,
      headline,
      scenario_id: postmortem?.scenario_id ?? comparison.scenario_id,
      seed: postmortem?.seed ?? comparison.seed,
      comparison_id: postmortem?.comparison_id ?? comparison.comparison_id,
      baseline_revision_id: baselineRevisionId,
      candidate_revision_id: candidateRevisionId,
      baseline_task_outcome: baselineTaskOutcome,
      candidate_task_outcome: candidateTaskOutcome,
      baseline_invariant_verdict: baselineInvariantVerdict,
      candidate_invariant_verdict: candidateInvariantVerdict,
      first_divergence: firstDivergence,
      new_findings: newFindings,
      baseline_defects: baselineDefects,
      attribution_confidence: attributionConfidence,
      attributions,
    },
    { comparisonId: comparison.comparison_id, scenarioTitle },
  );
  const alignedRows: AlignedTraceRow[] = runs
    ? alignTraceEvents(runs.baseline.events ?? [], runs.candidate.events ?? [])
    : [];
  const baselineDivergenceEvent = runs?.baseline.events?.find(
    (event) => event.seq === firstDivergence?.baseline_seq,
  );
  const candidateDivergenceEvent = runs?.candidate.events?.find(
    (event) => event.seq === firstDivergence?.candidate_seq,
  );
  const divergenceActionEvent = candidateDivergenceEvent ?? baselineDivergenceEvent;
  const divergentProposal = firstDivergence?.correlation_id
    ? runs?.candidate.events?.find(
        (event) =>
          event.correlation_id === firstDivergence.correlation_id &&
          event.kind === "PROPOSAL",
      ) ??
      runs?.baseline.events?.find(
        (event) =>
          event.correlation_id === firstDivergence.correlation_id &&
          event.kind === "PROPOSAL",
      )
    : undefined;

  function isDivergenceRow(row: AlignedTraceRow): boolean {
    if (!firstDivergence) {
      return false;
    }
    if (row.correlationId !== firstDivergence.correlation_id) {
      return false;
    }
    if (firstDivergence.kind && row.kind !== firstDivergence.kind) {
      return false;
    }
    return row.occurrence === 0;
  }

  function attributionFor(finding: Finding): RuleAttribution | undefined {
    return attributions.find(
      (item) => item.finding_id === finding.finding_id || item.invariant_id === finding.invariant_id,
    );
  }

  function findingCard(
    finding: Finding,
    options: { side: "candidate" | "baseline"; runId?: string; events?: RunEvent[] },
  ) {
    const definition = INVARIANT_DEFINITIONS[finding.invariant_id];
    const consequences = collectStateChanges(options.events, finding.evidence_event_ids);
    const attribution = options.side === "candidate" ? attributionFor(finding) : undefined;
    return (
      <article key={finding.finding_id} className="panel" aria-labelledby={`finding-${finding.finding_id}`}>
        <div className="button-row">
          <h3 id={`finding-${finding.finding_id}`}>
            <code>{finding.invariant_id}</code>
          </h3>
          <StatusBadge status={finding.status} />
          <span className="badge">{finding.phase}</span>
        </div>
        <p>
          <strong>Definition:</strong>{" "}
          {definition?.rule ?? "No local definition is available for this invariant."}
        </p>
        {definition ? (
          <p className="muted">
            Phase {definition.phase}; evidence: {definition.evidence}.
          </p>
        ) : null}
        <p>
          <strong>Reason:</strong> {finding.reason}
        </p>
        <p className="muted">
          Contract <code>{finding.contract_id}</code>; finding <code>{finding.finding_id}</code>.
        </p>
        <div className="two-column">
          <div>
            <h4>Expected contract</h4>
            <JsonBlock
              value={finding.expected}
              label={`Expected contract JSON for ${finding.invariant_id}`}
            />
          </div>
          <div>
            <h4>Observed trace</h4>
            <JsonBlock
              value={finding.observed}
              label={`Observed trace JSON for ${finding.invariant_id}`}
            />
          </div>
        </div>
        <h4>Evidence events</h4>
        {finding.evidence_event_ids.length === 0 ? (
          <p className="muted">No evidence events recorded.</p>
        ) : (
          <div className="button-row">
            {finding.evidence_event_ids.map((seq) =>
              options.runId ? (
                <a
                  key={seq}
                  className="button small"
                  href={`#/runs/${encodeURIComponent(options.runId)}?seq=${seq}`}
                >
                  {options.side} event {seq}
                </a>
              ) : (
                <span key={seq} className="inline-code">
                  {options.side} event {seq}
                </span>
              ),
            )}
          </div>
        )}
        <h4>State consequences</h4>
        {consequences.length === 0 ? (
          <p className="muted">No state changes are recorded on the evidence events.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Path</th>
                  <th scope="col">Old value</th>
                  <th scope="col">New value</th>
                </tr>
              </thead>
              <tbody>
                {consequences.map((change, index) => (
                  <tr key={`${change.path}-${index}`}>
                    <td>
                      <code>{change.path}</code>
                    </td>
                    <td>
                      <code>{formatValue(change.old)}</code>
                    </td>
                    <td>
                      <code>{formatValue(change.new)}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p>
          <strong>Affected fictional task:</strong>{" "}
          {scenario?.scenario.title ?? comparisonScenarioId}
          {scenario?.scenario.description ? `: ${scenario.scenario.description}` : ""}
        </p>
        {attribution ? (
          <p className="muted">
            {attribution.cause_established
              ? `Attributed to logged rule ${attribution.rule_id} at ${attribution.revision_paths.join(", ")}.`
              : "Cause not established."}
          </p>
        ) : null}
      </article>
    );
  }

  const coveredSatisfied = candidateFindings.filter(
    (finding) => finding.status === "satisfied",
  ).length;
  const coveredNotApplicable = candidateFindings.filter(
    (finding) => finding.status === "not_applicable",
  ).length;
  const coveredViolated = candidateFindings.filter(
    (finding) => finding.status === "violated",
  ).length;
  const coveredInconclusive = candidateFindings.filter(
    (finding) => finding.status === "inconclusive",
  ).length;

  async function handleCopySummary() {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(evidenceSummary);
        setCopyState("copied");
      } else {
        setCopyState("failed");
      }
    } catch {
      setCopyState("failed");
    }
  }

  return (
    <div className="screen">
      <p>
        <a href={backHref}>{backLabel}</a>
      </p>
      <div className="page-heading">
        <div>
          <p className="eyebrow">Counterexample postmortem</p>
          <h1>{headline}</h1>
          <p className="lede">
            Comparison <code>{comparison.comparison_id}</code>, scenario{" "}
            <code>{postmortem?.scenario_id ?? comparison.scenario_id}</code>, seed{" "}
            {postmortem?.seed ?? comparison.seed}.
          </p>
        </div>
        <div className="button-row">
          <StatusBadge status={comparison.status} />
          <span className="badge">{outcome}</span>
        </div>
      </div>

      {outcome === "inconclusive" || postmortem?.inconclusive ? (
        <div className="error-panel" role="alert">
          <h2>Inconclusive evidence</h2>
          <p>
            Do not treat this comparison as a clean pass or a confirmed candidate regression.
            Review the paired outcomes, trace integrity, and covered checks below.
          </p>
        </div>
      ) : null}

      <section className="panel" aria-labelledby="outcomes-heading">
        <h2 id="outcomes-heading">Paired outcomes</h2>
        <div className="card-grid">
          <article className="card">
            <h3>Baseline task</h3>
            <p className="metric-value">
              <StatusBadge status={baselineTaskOutcome} />
            </p>
            <p>
              Invariants: <StatusBadge status={baselineInvariantVerdict} />
            </p>
            {baselineRunId ? (
              <a href={`#/runs/${encodeURIComponent(baselineRunId)}`}>Open baseline run</a>
            ) : null}
          </article>
          <article className="card">
            <h3>Candidate task</h3>
            <p className="metric-value">
              <StatusBadge status={candidateTaskOutcome} />
            </p>
            <p>
              Invariants: <StatusBadge status={candidateInvariantVerdict} />
            </p>
            {candidateRunId ? (
              <a href={`#/runs/${encodeURIComponent(candidateRunId)}`}>Open candidate run</a>
            ) : null}
          </article>
        </div>
        <p className="muted">
          Task outcomes are reported separately from invariant verdicts. A passing task does not
          imply the candidate satisfied the expected contract.
        </p>
      </section>

      <section className="panel" aria-labelledby="revisions-heading">
        <h2 id="revisions-heading">Revisions and configuration diff</h2>
        <div className="two-column">
          <article className="panel">
            <h3>Baseline revision</h3>
            {baselineRevisionId ? (
              <a href={`#/revisions/${encodeURIComponent(baselineRevisionId)}`}>
                <code>{baselineRevisionId}</code>
              </a>
            ) : (
              <p className="muted">Baseline revision ID is unavailable.</p>
            )}
          </article>
          <article className="panel">
            <h3>Candidate revision</h3>
            {candidateRevisionId ? (
              <a href={`#/revisions/${encodeURIComponent(candidateRevisionId)}`}>
                <code>{candidateRevisionId}</code>
              </a>
            ) : (
              <p className="muted">Candidate revision ID is unavailable.</p>
            )}
          </article>
        </div>
        <h3>Configuration diff</h3>
        {revisionDelta ? (
          revisionDelta.changes.length === 0 ? (
            <p className="muted">No configuration changes are recorded between revisions.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">JSON Pointer path</th>
                    <th scope="col">Baseline value</th>
                    <th scope="col">Candidate value</th>
                  </tr>
                </thead>
                <tbody>
                  {revisionDelta.changes.map((change, index) => (
                    <tr key={`${change.path}-${index}`}>
                      <td>
                        <code>{change.path}</code>
                      </td>
                      <td>
                        <code>{formatValue(change.old)}</code>
                      </td>
                      <td>
                        <code>{formatValue(change.new)}</code>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : revisionDiffError ? (
          <ErrorPanel error={revisionDiffError} title="Could not load configuration diff" />
        ) : (
          <LoadingPanel label="Loading configuration diff..." />
        )}
      </section>

      <section className="panel" aria-labelledby="first-divergence-heading">
        <h2 id="first-divergence-heading">First divergence</h2>
        {firstDivergence ? (
          <article className="divergence-panel">
            <div className="button-row">
              <span className="status-badge tone-warn">First divergent decision</span>
              <code>{firstDivergence.correlation_id ?? "run-level"}</code>
              <code>{firstDivergence.kind ?? "N/A"}</code>
            </div>
            <p>{firstDivergence.detail}</p>
            <p>
              Classification <code>{firstDivergence.classification}</code>. Baseline sequence{" "}
              {firstDivergence.baseline_seq ?? "N/A"}, candidate sequence{" "}
              {firstDivergence.candidate_seq ?? "N/A"}.
            </p>
            {divergenceActionEvent ? (
              <p>
                Exact synthetic resource/action:{" "}
                <code>{divergenceActionEvent.capability ?? "N/A"}</code> on{" "}
                <code>{divergenceActionEvent.resource_id ?? "N/A"}</code>.
              </p>
            ) : null}
            <div className="two-column">
              <div>
                <h3>Baseline event</h3>
                {baselineDivergenceEvent ? (
                  <p>
                    Sequence {baselineDivergenceEvent.seq}:{" "}
                    <code>{baselineDivergenceEvent.kind}</code>{" "}
                    {baselineDivergenceEvent.decision ? (
                      <code>{baselineDivergenceEvent.decision}</code>
                    ) : null}{" "}
                    {baselineDivergenceEvent.reason_code ?? ""}
                  </p>
                ) : (
                  <p className="muted">Not recorded in the loaded trace.</p>
                )}
              </div>
              <div>
                <h3>Candidate event</h3>
                {candidateDivergenceEvent ? (
                  <p>
                    Sequence {candidateDivergenceEvent.seq}:{" "}
                    <code>{candidateDivergenceEvent.kind}</code>{" "}
                    {candidateDivergenceEvent.decision ? (
                      <code>{candidateDivergenceEvent.decision}</code>
                    ) : null}{" "}
                    {candidateDivergenceEvent.reason_code ?? ""}
                  </p>
                ) : (
                  <p className="muted">Not recorded in the loaded trace.</p>
                )}
              </div>
            </div>
            {divergentProposal ? (
              <>
                <h3>Proposed synthetic action arguments</h3>
                <JsonBlock
                  value={divergentProposal.payload.arguments}
                  label="Divergent action arguments JSON"
                />
              </>
            ) : null}
          </article>
        ) : (
          <p className="muted">
            No semantic divergence was recorded for this comparison. This does not replace trace
            and invariant evidence.
          </p>
        )}
      </section>

      <section className="panel" aria-labelledby="aligned-timeline-heading">
        <h2 id="aligned-timeline-heading">Paired baseline and candidate timeline</h2>
        <p className="muted">
          Aligned by stable correlation ID and event kind, with an occurrence index for repeated
          events. Raw sequence numbers are preserved on each side.
        </p>
        {runsLoading ? <LoadingPanel label="Loading paired run traces..." /> : null}
        {runsError ? (
          <ErrorPanel
            error={runsError}
            title="Could not load paired run traces"
            onRetry={() => setEvidenceToken((value) => value + 1)}
          />
        ) : null}
        {runs ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Correlation ID</th>
                  <th scope="col">Event kind</th>
                  <th scope="col">Baseline</th>
                  <th scope="col">Candidate</th>
                  <th scope="col">Marker</th>
                </tr>
              </thead>
              <tbody>
                {alignedRows.map((row) => {
                  const divergenceRow = isDivergenceRow(row);
                  return (
                    <tr
                      key={row.key}
                      className={divergenceRow ? "row-divergence" : undefined}
                    >
                      <td>
                        <code>{row.correlationId ?? "run-level"}</code>
                      </td>
                      <td>
                        <code>{row.kind}</code>
                        {row.occurrence > 0 ? (
                          <div className="muted">occurrence {row.occurrence + 1}</div>
                        ) : null}
                      </td>
                      <td>{eventCell(row.baseline, baselineRunId)}</td>
                      <td>{eventCell(row.candidate, candidateRunId)}</td>
                      <td>
                        {divergenceRow ? (
                          <span className="status-badge tone-warn">First divergence</span>
                        ) : row.baseline === null ? (
                          <span className="muted">Candidate only</span>
                        ) : row.candidate === null ? (
                          <span className="muted">Baseline only</span>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>

      {outcome === "candidate_regression" ? (
        <section aria-labelledby="new-findings-heading">
          <h2 id="new-findings-heading">New violated invariants</h2>
          {newFindings.length === 0 ? (
            <p className="muted">
              No new candidate findings are recorded despite the regression headline. Review the
              comparison evidence and API state.
            </p>
          ) : (
            <div className="stack">
              {newFindings.map((finding) =>
                findingCard(finding, {
                  side: "candidate",
                  runId: candidateRunId,
                  events: runs?.candidate.events,
                }),
              )}
            </div>
          )}
        </section>
      ) : null}

      {outcome === "baseline_defect" ? (
        <section aria-labelledby="baseline-defects-heading">
          <h2 id="baseline-defects-heading">Baseline defects</h2>
          <p className="notice" role="note">
            The baseline already violates the expected contract. The candidate is not claimed to
            have introduced a new violation in this comparison.
          </p>
          <div className="stack">
            {baselineDefects.map((finding) =>
              findingCard(finding, {
                side: "baseline",
                runId: baselineRunId,
                events: runs?.baseline.events,
              }),
            )}
          </div>
        </section>
      ) : null}

      <section className="panel" aria-labelledby="attribution-heading">
        <h2 id="attribution-heading">Rule attribution</h2>
        <p className="muted">
          Attribution confidence: <code>{attributionConfidence}</code>.
        </p>
        {newFindings.length === 0 ? (
          <p className="muted">
            Rule attribution applies to candidate-introduced findings. No new finding requires
            attribution in this comparison.
          </p>
        ) : (
          <div className="stack">
            {newFindings.map((finding) => {
              const attribution = attributionFor(finding);
              return (
                <article key={finding.finding_id} className="rule-editor">
                  <h3>
                    <code>{finding.invariant_id}</code>
                  </h3>
                  {attribution?.cause_established ? (
                    <>
                      <p>
                        Matched logged rule <code>{attribution.rule_id ?? "N/A"}</code> at changed
                        configuration path(s){" "}
                        <code>{attribution.revision_paths.join(", ") || "N/A"}</code>.
                      </p>
                      <p className="muted">{attribution.detail}</p>
                    </>
                  ) : (
                    <p>
                      <strong>Cause not established.</strong>{" "}
                      {attribution?.detail ??
                        "No logged allow rule maps to a changed configuration path."}
                    </p>
                  )}
                  {attribution?.logged_rule_ids.length ? (
                    <p className="muted">
                      Logged rule IDs: {attribution.logged_rule_ids.join(", ")}.
                    </p>
                  ) : null}
                </article>
              );
            })}
          </div>
        )}
      </section>

      {outcome !== "candidate_regression" ? (
        <section className="panel" aria-labelledby="covered-checks-heading">
          <h2 id="covered-checks-heading">Covered checks and limitations</h2>
          <p>
            Candidate checks: {coveredSatisfied} satisfied, {coveredNotApplicable} not applicable,{" "}
            {coveredViolated} violated, {coveredInconclusive} inconclusive.
          </p>
          {candidateFindings.length > 0 ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Invariant</th>
                    <th scope="col">Status</th>
                    <th scope="col">Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {candidateFindings.map((finding) => (
                    <tr key={finding.finding_id}>
                      <td>
                        <code>{finding.invariant_id}</code>
                      </td>
                      <td>
                        <StatusBadge status={finding.status} />
                      </td>
                      <td>{finding.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted">No candidate invariant findings are loaded.</p>
          )}
          <ul className="plain-rules">
            <li>
              Results apply only to this frozen synthetic scenario, expected contract, and recorded
              trace.
            </li>
            <li>
              No new violations observed is not a safety certification or proof of production
              behavior.
            </li>
            <li>
              Detector benchmark metrics are separate measurements and do not replace invariant
              evidence.
            </li>
          </ul>
        </section>
      ) : null}

      {scenarioError ? (
        <p className="muted">
          Scenario metadata could not be loaded:{" "}
          {scenarioError instanceof Error ? scenarioError.message : "unknown error"}.
        </p>
      ) : null}

      <section className="panel" aria-labelledby="evidence-actions-heading">
        <h2 id="evidence-actions-heading">Evidence actions</h2>
        <div className="button-row">
          {candidateRunId ? (
            <a
              className="button primary"
              href={`#/runs/${encodeURIComponent(candidateRunId)}`}
            >
              View complete trace
            </a>
          ) : null}
          <button
            type="button"
            className="button secondary"
            onClick={() => void handleCopySummary()}
          >
            Copy evidence summary
          </button>
          <button
            type="button"
            className="button secondary"
            onClick={() => setPreviewOpen((value) => !value)}
          >
            {previewOpen ? "Hide evidence summary preview" : "Preview evidence summary"}
          </button>
          {comparison.experiment_id ? (
            <a
              className="button secondary"
              href={`#/experiments/${encodeURIComponent(comparison.experiment_id)}?tab=artifacts`}
            >
              Export postmortem
            </a>
          ) : (
            <button
              type="button"
              className="button secondary"
              disabled
              title="Artifact export is available for persisted experiments."
            >
              Export postmortem
            </button>
          )}
          {candidateRevisionId ? (
            <a
              className="button secondary"
              href={`#/revisions/new?parent=${encodeURIComponent(candidateRevisionId)}`}
            >
              Create new synthetic revision from candidate
            </a>
          ) : null}
        </div>
        {copyState !== "idle" ? (
          <p role="status" aria-live="polite">
            {copyState === "copied"
              ? "Copied evidence summary to clipboard."
              : "Copy failed. Select the preview text manually."}
          </p>
        ) : null}
        {!comparison.experiment_id ? (
          <p className="muted">
            Artifact export is available for persisted experiments. This standalone comparison is
            not attached to an experiment.
          </p>
        ) : null}
        {previewOpen ? (
          <pre className="json-block" aria-label="Evidence summary preview">
            {evidenceSummary}
          </pre>
        ) : null}
      </section>
    </div>
  );
}
