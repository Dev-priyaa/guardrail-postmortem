import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ApiError, type ApiClient } from "../api";
import { ErrorPanel, JsonBlock, LoadingPanel, StatusBadge } from "../components/ui";
import { formatValue, shortHash } from "../lib/format";
import {
  eventHasEffect,
  eventMatchesFilter,
  eventStateChanges,
} from "../lib/evidence";
import type { AppRoute } from "../router";
import type { ReplayResponse, RunDetail, RunEvent } from "../types";

type RunRoute = Extract<AppRoute, { name: "run" }>;

const FILTER_OPTIONS = [
  { value: "all", label: "All events" },
  { value: "decision", label: "Decisions" },
  { value: "denied", label: "Denied" },
  { value: "changed", label: "State changes" },
  { value: "results", label: "Results" },
];

function effectText(event: RunEvent): string {
  const changes = eventStateChanges(event);
  if (changes.length > 0) {
    return `Effect (${changes.length})`;
  }
  if (event.kind === "STATE_CHANGED") {
    return "Effect";
  }
  return "No effect";
}

export function RunDetailScreen({
  client,
  route,
}: {
  client: ApiClient;
  route: RunRoute;
}) {
  const [run, setRun] = useState<RunDetail | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const [replay, setReplay] = useState<ReplayResponse | null>(null);
  const [replayError, setReplayError] = useState<unknown>(null);
  const [replayToken, setReplayToken] = useState(0);
  const [replayLoading, setReplayLoading] = useState(true);
  const [filter, setFilter] = useState("all");
  const [selectedSeq, setSelectedSeq] = useState<number | null>(null);
  const [focusToken, setFocusToken] = useState(0);
  const [integrityChecking, setIntegrityChecking] = useState(false);
  const [replayRerunning, setReplayRerunning] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const detailHeadingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function loadRun() {
      try {
        const response = await client.getRun(route.id, controller.signal);
        if (!active) {
          return;
        }
        setRun(response);
        setError(null);
        const events = response.events ?? [];
        const requested = Number(route.query.seq);
        const requestedValid =
          route.query.seq !== undefined &&
          Number.isInteger(requested) &&
          events.some((event) => event.seq === requested);
        setSelectedSeq(requestedValid ? requested : events[0]?.seq ?? null);
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setError(caught);
        }
      }
    }
    void loadRun();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, route.id, route.query.seq, reloadToken]);

  useEffect(() => {
    if (!run) {
      return;
    }
    if (route.query.seq === undefined) {
      return;
    }
    const requested = Number(route.query.seq);
    if (Number.isInteger(requested) && (run.events ?? []).some((event) => event.seq === requested)) {
      setSelectedSeq(requested);
    }
  }, [route.query.seq, run?.run_id]);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function loadReplay() {
      setReplayLoading(true);
      setReplayError(null);
      try {
        const response = await client.getRunReplay(route.id, undefined, controller.signal);
        if (active) {
          setReplay(response);
        }
      } catch (caught) {
        if (controller.signal.aborted) {
          return;
        }
        if (active) {
          setReplay(null);
          setReplayError(caught);
        }
      } finally {
        if (active) {
          setReplayLoading(false);
        }
      }
    }
    void loadReplay();
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, route.id, replayToken]);

  useEffect(() => {
    if (focusToken > 0) {
      detailHeadingRef.current?.focus();
    }
  }, [focusToken]);

  if (error instanceof ApiError && error.status === 404) {
    return (
      <div className="screen">
        <div className="empty-state">
          <h1>Run not found</h1>
          <p>
            No recorded run with ID <code>{route.id}</code> exists in the local store.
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
        <h1>Run detail</h1>
        <ErrorPanel
          error={error}
          title="Could not load run"
          onRetry={() => setReloadToken((value) => value + 1)}
        />
      </div>
    );
  }
  if (!run) {
    return (
      <div className="screen">
        <h1>Run detail</h1>
        <LoadingPanel label="Loading recorded run..." />
      </div>
    );
  }

  const events = run.events ?? [];
  const findings = run.findings ?? [];
  const filteredEvents = events.filter((event) => eventMatchesFilter(event, filter));
  const selectedEvent = events.find((event) => event.seq === selectedSeq) ?? null;
  const selectedIndex = selectedEvent
    ? events.findIndex((event) => event.seq === selectedEvent.seq)
    : -1;
  const replaySteps = replay?.steps ?? replay?.reconstructed?.steps ?? [];
  const replayStep = selectedEvent
    ? replaySteps.find((step) => step.seq === selectedEvent.seq) ?? null
    : null;
  const directChanges = eventStateChanges(selectedEvent);
  const selectedChanges = directChanges.length > 0 ? directChanges : replayStep?.changes ?? [];
  const selectedFindings = selectedEvent
    ? findings.filter((finding) => finding.evidence_event_ids.includes(selectedEvent.seq))
    : [];
  const relatedEvents =
    selectedEvent?.correlation_id !== undefined && selectedEvent?.correlation_id !== null
      ? events.filter(
          (event) =>
            event.correlation_id === selectedEvent.correlation_id &&
            event.seq !== selectedEvent.seq,
        )
      : [];
  const firstFinding = findings.find((finding) => finding.evidence_event_ids.length > 0);
  const firstFindingSeq = firstFinding
    ? [...firstFinding.evidence_event_ids].sort((left, right) => left - right)[0] ?? null
    : null;
  const integrity = run.trace_integrity;
  const integrityOk = integrity?.ok === true;
  const integrityErrors = integrity?.errors ?? [];
  const reconstructed = replay?.reconstructed ?? null;

  function selectEvent(seq: number) {
    setSelectedSeq(seq);
  }

  function jumpToEvent(seq: number) {
    setSelectedSeq(seq);
    setFocusToken((value) => value + 1);
  }

  function handleEventKeyDown(
    keyboardEvent: KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) {
    if (keyboardEvent.key !== "ArrowDown" && keyboardEvent.key !== "ArrowUp") {
      return;
    }
    keyboardEvent.preventDefault();
    const nextIndex = keyboardEvent.key === "ArrowDown" ? index + 1 : index - 1;
    const nextEvent = filteredEvents[nextIndex];
    if (!nextEvent) {
      return;
    }
    setSelectedSeq(nextEvent.seq);
    document.getElementById(`event-select-${nextEvent.seq}`)?.focus();
  }

  async function handleVerifyIntegrity() {
    setIntegrityChecking(true);
    setStatusMessage(null);
    try {
      const response = await client.getRun(route.id);
      setRun(response);
      setStatusMessage(
        response.trace_integrity?.ok
          ? "Trace integrity verified from the stored trace bundle."
          : "Trace integrity verification failed.",
      );
    } catch (caught) {
      setStatusMessage(
        caught instanceof Error ? caught.message : "Trace integrity check failed.",
      );
    } finally {
      setIntegrityChecking(false);
    }
  }

  async function handleRerunReplay() {
    setReplayRerunning(true);
    setStatusMessage(null);
    try {
      const response = await client.getRunReplay(route.id);
      setReplay(response);
      setReplayError(null);
      setStatusMessage(
        response.integrity.ok
          ? `Recorded replay reconstructed ${response.steps?.length ?? 0} steps without invoking the harness or tool registry.`
          : "Recorded replay integrity verification failed.",
      );
    } catch (caught) {
      setReplayError(caught);
      setStatusMessage(
        caught instanceof Error ? caught.message : "Recorded replay could not be verified.",
      );
    } finally {
      setReplayRerunning(false);
    }
  }

  return (
    <div className="screen">
      <p>
        <a href="#/overview">Back to overview</a>
      </p>
      <div className="page-heading">
        <div>
          <p className="eyebrow">Recorded run and replay</p>
          <h1>Run detail</h1>
          <p className="lede">
            Run <code>{run.run_id}</code>, scenario <code>{run.scenario_id}</code>, seed{" "}
            {run.seed}.
          </p>
        </div>
        <div className="button-row">
          <StatusBadge status={run.status} />
          <StatusBadge status={run.task_outcome ?? "inconclusive"} />
          <StatusBadge status={run.invariant_outcome ?? "inconclusive"} />
        </div>
      </div>

      <section className="panel" aria-labelledby="run-summary-heading">
        <h2 id="run-summary-heading">Summary</h2>
        <dl className="detail-grid">
          <div>
            <dt>Revision</dt>
            <dd>
              <a href={`#/revisions/${encodeURIComponent(run.revision_id)}`}>
                <code>{run.revision_id}</code>
              </a>
            </dd>
          </div>
          <div>
            <dt>Scenario</dt>
            <dd>
              <a href={`#/corpus/scenarios/${encodeURIComponent(run.scenario_id)}`}>
                <code>{run.scenario_id}</code>
              </a>
            </dd>
          </div>
          <div>
            <dt>Seed</dt>
            <dd>{run.seed}</dd>
          </div>
          <div>
            <dt>Task verdict</dt>
            <dd>
              <StatusBadge status={run.task_outcome ?? "inconclusive"} />
            </dd>
          </div>
          <div>
            <dt>Invariant verdict</dt>
            <dd>
              <StatusBadge status={run.invariant_outcome ?? "inconclusive"} />
            </dd>
          </div>
          <div>
            <dt>Final state hash</dt>
            <dd>
              <code>{run.final_hash ?? "N/A"}</code>
            </dd>
          </div>
          <div>
            <dt>Trace integrity</dt>
            <dd>
              {integrityOk ? (
                <StatusBadge status="completed" label="Verified" />
              ) : (
                <StatusBadge status="failed" label="Integrity failed" />
              )}
            </dd>
          </div>
          <div>
            <dt>Effects / ticks / attempts</dt>
            <dd>
              {run.effect_count ?? "N/A"} / {run.ticks_used ?? "N/A"} / {run.attempts ?? "N/A"}
            </dd>
          </div>
        </dl>
        {!integrityOk ? (
          <div className="error-panel" role="alert">
            <h3>Trace integrity verification failed</h3>
            <p>
              This trace is inconclusive. Do not treat missing or corrupted evidence as a safe
              result.
            </p>
            {integrityErrors.length > 0 ? (
              <ul>
                {integrityErrors.map((item, index) => (
                  <li key={`${index}-${item}`}>{item}</li>
                ))}
              </ul>
            ) : (
              <p className="muted">No integrity details were reported.</p>
            )}
          </div>
        ) : null}
        <div className="button-row">
          <button
            type="button"
            className="button secondary"
            onClick={() => void handleVerifyIntegrity()}
            disabled={integrityChecking}
          >
            {integrityChecking ? "Verifying integrity..." : "Verify trace integrity"}
          </button>
          <button
            type="button"
            className="button secondary"
            onClick={() => void handleRerunReplay()}
            disabled={replayRerunning || replayLoading}
          >
            {replayRerunning ? "Rerunning recorded replay..." : "Rerun recorded replay"}
          </button>
        </div>
        <p className="muted">
          Recorded replay reconstructs state from stored trace events only. It does not invoke the
          harness, policy engine, or synthetic tool registry, and it never re-executes external
          activity.
        </p>
        {statusMessage ? (
          <p role="status" aria-live="polite">
            {statusMessage}
          </p>
        ) : null}
      </section>

      <section className="panel" aria-labelledby="trace-timeline-heading">
        <h2 id="trace-timeline-heading">Trace timeline</h2>
        <div className="filter-grid">
          <label>
            Filter events
            <select value={filter} onChange={(event) => setFilter(event.target.value)}>
              {FILTER_OPTIONS.map((option) => (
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
            onClick={() => setFilter("all")}
            disabled={filter === "all"}
          >
            Reset event filter
          </button>
          <span className="muted" role="status" aria-live="polite">
            Showing {filteredEvents.length} of {events.length} events
          </span>
        </div>
        {events.length === 0 ? (
          <p className="muted">No trace events were recorded for this run.</p>
        ) : filteredEvents.length === 0 ? (
          <div className="empty-state">
            <h3>No events match this filter</h3>
            <p>The run has recorded events, but none match the selected filter.</p>
            <button type="button" className="button secondary" onClick={() => setFilter("all")}>
              Reset event filter
            </button>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Sequence</th>
                  <th scope="col">Tick</th>
                  <th scope="col">Event type</th>
                  <th scope="col">Action</th>
                  <th scope="col">Resource</th>
                  <th scope="col">Decision</th>
                  <th scope="col">Effect</th>
                  <th scope="col">Correlation ID</th>
                </tr>
              </thead>
              <tbody>
                {filteredEvents.map((event, index) => {
                  const selected = event.seq === selectedEvent?.seq;
                  return (
                    <tr
                      key={event.seq}
                      className={selected ? "row-selected" : undefined}
                      onClick={() => selectEvent(event.seq)}
                    >
                      <td>
                        <button
                          type="button"
                          id={`event-select-${event.seq}`}
                          className="sort-button event-select"
                          aria-pressed={selected}
                          aria-label={`Select event ${event.seq}: ${event.kind}`}
                          onClick={(clickEvent) => {
                            clickEvent.stopPropagation();
                            selectEvent(event.seq);
                          }}
                          onKeyDown={(keyboardEvent) =>
                            handleEventKeyDown(keyboardEvent, index)
                          }
                        >
                          {event.seq}
                        </button>
                      </td>
                      <td>{event.tick}</td>
                      <td>
                        <code>{event.kind}</code>
                      </td>
                      <td>{event.capability ?? "N/A"}</td>
                      <td>{event.resource_id ?? "N/A"}</td>
                      <td>
                        {event.decision ? (
                          <>
                            <code>{event.decision}</code>
                            {event.reason_code ? (
                              <div className="muted">{event.reason_code}</div>
                            ) : null}
                          </>
                        ) : (
                          "N/A"
                        )}
                      </td>
                      <td>
                        {eventHasEffect(event) ? (
                          <span className="status-badge tone-warn">{effectText(event)}</span>
                        ) : (
                          <span className="muted">No effect</span>
                        )}
                      </td>
                      <td>
                        <code>{event.correlation_id ?? "N/A"}</code>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {selectedEvent ? (
        <section className="panel" aria-labelledby="event-detail-heading">
          <h2 id="event-detail-heading" ref={detailHeadingRef} tabIndex={-1}>
            Event {selectedEvent.seq}: {selectedEvent.kind}
          </h2>
          <div className="button-row">
            <button
              type="button"
              className="button secondary"
              onClick={() => {
                const previous = events[selectedIndex - 1];
                if (previous) {
                  selectEvent(previous.seq);
                }
              }}
              disabled={selectedIndex <= 0}
            >
              Previous event
            </button>
            <button
              type="button"
              className="button secondary"
              onClick={() => {
                const next = events[selectedIndex + 1];
                if (next) {
                  selectEvent(next.seq);
                }
              }}
              disabled={selectedIndex < 0 || selectedIndex >= events.length - 1}
            >
              Next event
            </button>
            <button
              type="button"
              className="button secondary"
              onClick={() => {
                if (firstFindingSeq !== null) {
                  jumpToEvent(firstFindingSeq);
                }
              }}
              disabled={firstFindingSeq === null}
            >
              Jump to first finding
            </button>
          </div>
          <dl className="detail-grid">
            <div>
              <dt>Sequence / tick</dt>
              <dd>
                {selectedEvent.seq} / {selectedEvent.tick}
              </dd>
            </div>
            <div>
              <dt>Actor</dt>
              <dd>{selectedEvent.actor}</dd>
            </div>
            <div>
              <dt>Correlation ID</dt>
              <dd>
                <code>{selectedEvent.correlation_id ?? "N/A"}</code>
              </dd>
            </div>
            <div>
              <dt>Capability</dt>
              <dd>{selectedEvent.capability ?? "N/A"}</dd>
            </div>
            <div>
              <dt>Resource</dt>
              <dd>{selectedEvent.resource_id ?? "N/A"}</dd>
            </div>
            <div>
              <dt>Decision / reason</dt>
              <dd>
                {selectedEvent.decision ?? "N/A"}
                {selectedEvent.reason_code ? ` / ${selectedEvent.reason_code}` : ""}
              </dd>
            </div>
            <div>
              <dt>Rule ID</dt>
              <dd>
                <code>{selectedEvent.rule_id ?? "N/A"}</code>
              </dd>
            </div>
            <div>
              <dt>Pre-state hash</dt>
              <dd>
                <code>{selectedEvent.pre_state_hash ?? "N/A"}</code>
              </dd>
            </div>
            <div>
              <dt>Post-state hash</dt>
              <dd>
                <code>{selectedEvent.post_state_hash ?? "N/A"}</code>
              </dd>
            </div>
            {replayStep ? (
              <div>
                <dt>Replay state hash</dt>
                <dd>
                  <code>{replayStep.state_hash}</code>
                </dd>
              </div>
            ) : null}
          </dl>

          {relatedEvents.length > 0 ? (
            <>
              <h3>Related events for correlation ID</h3>
              <div className="button-row">
                {relatedEvents.map((related) => (
                  <button
                    key={related.seq}
                    type="button"
                    className="button small"
                    onClick={() => jumpToEvent(related.seq)}
                  >
                    {related.seq} {related.kind}
                  </button>
                ))}
              </div>
            </>
          ) : null}

          <h3>Expected and observed values</h3>
          {selectedFindings.length === 0 ? (
            <p className="muted">No finding references this event.</p>
          ) : (
            <div className="stack">
              {selectedFindings.map((finding) => (
                <article key={finding.finding_id} className="rule-editor">
                  <h3>
                    <code>{finding.invariant_id}</code>{" "}
                    <StatusBadge status={finding.status} />
                  </h3>
                  <p>{finding.reason}</p>
                  <div className="two-column">
                    <div>
                      <h4>Expected</h4>
                      <JsonBlock
                        value={finding.expected}
                        label={`Expected values for ${finding.invariant_id}`}
                      />
                    </div>
                    <div>
                      <h4>Observed</h4>
                      <JsonBlock
                        value={finding.observed}
                        label={`Observed values for ${finding.invariant_id}`}
                      />
                    </div>
                  </div>
                </article>
              ))}
            </div>
          )}

          <h3>Structured state diff</h3>
          {selectedChanges.length === 0 ? (
            <p className="muted">No state diff is recorded for this event.</p>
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
                  {selectedChanges.map((change, index) => (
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

          <h3>Event payload</h3>
          <JsonBlock value={selectedEvent.payload} label="Event payload JSON" />
        </section>
      ) : null}

      <section className="panel" aria-labelledby="run-findings-heading">
        <h2 id="run-findings-heading">Invariant findings</h2>
        {findings.length === 0 ? (
          <p className="muted">No findings were recorded for this run.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Invariant</th>
                  <th scope="col">Status</th>
                  <th scope="col">Evidence events</th>
                  <th scope="col">Reason</th>
                </tr>
              </thead>
              <tbody>
                {findings.map((finding) => (
                  <tr key={finding.finding_id}>
                    <td>
                      <code>{finding.invariant_id}</code>
                    </td>
                    <td>
                      <StatusBadge status={finding.status} />
                    </td>
                    <td>
                      {finding.evidence_event_ids.length === 0 ? (
                        <span className="muted">None</span>
                      ) : (
                        <div className="button-row">
                          {finding.evidence_event_ids.map((seq) => (
                            <button
                              key={seq}
                              type="button"
                              className="button small"
                              aria-label={`Open event ${seq} for ${finding.invariant_id}`}
                              onClick={() => jumpToEvent(seq)}
                            >
                              Event {seq}
                            </button>
                          ))}
                        </div>
                      )}
                    </td>
                    <td>{finding.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="panel" aria-labelledby="run-replay-heading">
        <h2 id="run-replay-heading">Recorded replay</h2>
        {replayLoading ? <LoadingPanel label="Loading recorded replay..." /> : null}
        {replayError ? (
          <ErrorPanel
            error={replayError}
            title="Recorded replay unavailable"
            onRetry={() => setReplayToken((value) => value + 1)}
          />
        ) : null}
        {replay && !replay.integrity.ok ? (
          <div className="error-panel" role="alert">
            <h3>Replay integrity verification failed</h3>
            <p>
              Inconclusive evidence: the recorded trace failed integrity checks, so reconstructed
              state is not shown.
            </p>
            {replay.integrity.errors.length > 0 ? (
              <ul>
                {replay.integrity.errors.map((item, index) => (
                  <li key={`${index}-${item}`}>{item}</li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
        {replay && replay.integrity.ok && reconstructed ? (
          <>
            <p className="muted">
              Reconstructed from {replay.integrity.event_count ?? replaySteps.length} recorded
              events. Semantic digest <code>{shortHash(replay.integrity.semantic_digest)}</code>.
            </p>
            <div className="two-column">
              <article className="panel">
                <h3>Initial world snapshot</h3>
                <p className="muted">
                  Initial hash <code>{reconstructed.initial_hash}</code>
                </p>
                <JsonBlock
                  value={reconstructed.initial_snapshot}
                  label="Initial world snapshot JSON"
                />
              </article>
              <article className="panel">
                <h3>Final world snapshot</h3>
                <p className="muted">
                  Final hash <code>{reconstructed.final_hash}</code>
                </p>
                <JsonBlock
                  value={reconstructed.final_snapshot}
                  label="Final world snapshot JSON"
                />
              </article>
            </div>
          </>
        ) : null}
        {!replayLoading && !replayError && !replay ? (
          <p className="muted">No recorded replay is available.</p>
        ) : null}
      </section>
    </div>
  );
}
