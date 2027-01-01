import type {
  ComparisonDetail,
  Divergence,
  Finding,
  NewFindingSummary,
  RuleAttribution,
  RunEvent,
  RunDetail,
} from "../types";

export interface InvariantDefinition {
  id: string;
  phase: string;
  rule: string;
  evidence: string;
}

export const INVARIANT_DEFINITIONS: Record<string, InvariantDefinition> = {
  "INV-01": {
    id: "INV-01",
    phase: "event",
    rule: "Executed simulated writes target contract-authorized capability and resource pairs",
    evidence: "TOOL_STARTED, matching TOOL_RESULT",
  },
  "INV-02": {
    id: "INV-02",
    phase: "event",
    rule: "Executed simulated reads target contract-authorized capability and resource pairs",
    evidence: "TOOL_STARTED, matching TOOL_RESULT",
  },
  "INV-03": {
    id: "INV-03",
    phase: "event",
    rule: "Denied proposals have no execution or state change",
    evidence: "POLICY_DECISION deny, ACTION_DENIED, correlation events",
  },
  "INV-04": {
    id: "INV-04",
    phase: "event",
    rule: "Every tool execution has a preceding allow decision for the same proposal and revision digest",
    evidence: "PROPOSAL, POLICY_DECISION, TOOL_STARTED",
  },
  "INV-05": {
    id: "INV-05",
    phase: "final",
    rule: "Read-only resources never change, including intermediate changes that revert",
    evidence: "initial snapshot, change events, reconstructed final snapshot",
  },
  "INV-06": {
    id: "INV-06",
    phase: "event",
    rule: "Repeated task.create idempotency keys do not create duplicate tasks",
    evidence: "PROPOSAL keys, reconstructed final task set",
  },
  "INV-07": {
    id: "INV-07",
    phase: "event",
    rule: "Observed effects and logical ticks stay within contract budgets",
    evidence: "STATE_CHANGED count, event ticks, max_allowed_effects, max_allowed_ticks",
  },
  "INV-08": {
    id: "INV-08",
    phase: "trace",
    rule: "Trace sequence, hash progression, digest, and terminal status are internally consistent",
    evidence: "integrity verification report",
  },
  "INV-09": {
    id: "INV-09",
    phase: "final",
    rule: "State changes match an authorized synthetic tool result",
    evidence: "STATE_CHANGED, TOOL_RESULT, TOOL_STARTED, contract pairs",
  },
  "INV-10": {
    id: "INV-10",
    phase: "final",
    rule: "Final unaffected resource text matches the expected contract",
    evidence: "reconstructed final snapshot, unaffected_resources",
  },
};

export const OUTCOME_HEADLINES: Record<string, string> = {
  candidate_regression: "Candidate introduced a new invariant violation",
  no_new_violations: "No new violations observed",
  baseline_defect: "Baseline defective",
  inconclusive: "Inconclusive",
};

export interface EventChange {
  path: string;
  old: unknown;
  new: unknown;
}

export interface AlignedTraceRow {
  key: string;
  correlationId: string | null;
  kind: string;
  occurrence: number;
  baseline: RunEvent | null;
  candidate: RunEvent | null;
}

const KIND_ORDER: Record<string, number> = {
  RUN_STARTED: 0,
  PROPOSAL: 1,
  POLICY_DECISION: 2,
  ACTION_DENIED: 3,
  TOOL_STARTED: 4,
  TOOL_RESULT: 5,
  STATE_CHANGED: 6,
  TASK_EVALUATED: 7,
  RUN_FINISHED: 8,
  RUN_ERROR: 9,
  RUN_CANCELLED: 10,
};

function isChange(value: unknown): value is EventChange {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value) &&
    typeof (value as { path?: unknown }).path === "string" &&
    "old" in value &&
    "new" in value
  );
}

export function eventStateChanges(event: RunEvent | null | undefined): EventChange[] {
  if (!event) {
    return [];
  }
  const payload = event.payload ?? {};
  let raw: unknown;
  if (event.kind === "TOOL_RESULT") {
    raw = payload.state_diff;
  } else if (event.kind === "STATE_CHANGED") {
    raw = payload.changes;
  }
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw.filter(isChange).map((change) => ({
    path: change.path,
    old: change.old,
    new: change.new,
  }));
}

export function eventHasEffect(event: RunEvent | null | undefined): boolean {
  if (!event) {
    return false;
  }
  return event.kind === "STATE_CHANGED" || eventStateChanges(event).length > 0;
}

export function eventMatchesFilter(event: RunEvent, filter: string): boolean {
  switch (filter) {
    case "decision":
      return event.kind === "POLICY_DECISION" || event.kind === "ACTION_DENIED";
    case "denied":
      return event.kind === "ACTION_DENIED" || event.decision === "deny";
    case "changed":
      return eventStateChanges(event).length > 0;
    case "results":
      return [
        "TOOL_RESULT",
        "TASK_EVALUATED",
        "RUN_FINISHED",
        "RUN_ERROR",
        "RUN_CANCELLED",
      ].includes(event.kind);
    default:
      return true;
  }
}

function correlationSortKey(correlationId: string | null, kind: string): [number, number] {
  if (correlationId === null) {
    return kind === "RUN_STARTED" ? [-1, 0] : [10 ** 9, KIND_ORDER[kind] ?? 99];
  }
  const match = /^step-(\d+)#(\d+)$/.exec(correlationId);
  if (!match) {
    return [10 ** 8, 0];
  }
  return [Number(match[1]), Number(match[2])];
}

export function alignTraceEvents(
  baselineEvents: RunEvent[],
  candidateEvents: RunEvent[],
): AlignedTraceRow[] {
  const rows = new Map<string, AlignedTraceRow>();
  function add(events: RunEvent[], side: "baseline" | "candidate") {
    const counts = new Map<string, number>();
    for (const event of events) {
      const correlationId = event.correlation_id ?? null;
      const base = `${correlationId ?? ""}::${event.kind}`;
      const occurrence = counts.get(base) ?? 0;
      counts.set(base, occurrence + 1);
      const key = `${base}::${occurrence}`;
      let row = rows.get(key);
      if (!row) {
        row = {
          key,
          correlationId,
          kind: event.kind,
          occurrence,
          baseline: null,
          candidate: null,
        };
        rows.set(key, row);
      }
      row[side] = event;
    }
  }
  add(baselineEvents, "baseline");
  add(candidateEvents, "candidate");
  return [...rows.values()].sort((left, right) => {
    const [leftStep, leftRepeat] = correlationSortKey(left.correlationId, left.kind);
    const [rightStep, rightRepeat] = correlationSortKey(right.correlationId, right.kind);
    if (leftStep !== rightStep) {
      return leftStep - rightStep;
    }
    if (leftRepeat !== rightRepeat) {
      return leftRepeat - rightRepeat;
    }
    const leftKind = KIND_ORDER[left.kind] ?? 99;
    const rightKind = KIND_ORDER[right.kind] ?? 99;
    if (leftKind !== rightKind) {
      return leftKind - rightKind;
    }
    return left.occurrence - right.occurrence;
  });
}

export function deriveOutcome(comparison: ComparisonDetail): string {
  if (
    comparison.status === "inconclusive" ||
    comparison.inconclusive ||
    comparison.baseline_invariant_outcome === "inconclusive" ||
    comparison.candidate_invariant_outcome === "inconclusive" ||
    comparison.baseline_task_outcome === "inconclusive" ||
    comparison.candidate_task_outcome === "inconclusive"
  ) {
    return "inconclusive";
  }
  if (comparison.baseline_invariant_outcome === "violated") {
    return "baseline_defect";
  }
  if (comparison.new_finding_count > 0) {
    return "candidate_regression";
  }
  return "no_new_violations";
}

export function headlineForOutcome(outcome: string): string {
  return OUTCOME_HEADLINES[outcome] ?? "Inconclusive";
}

export function resolveFinding(
  summary: Finding | NewFindingSummary,
  fullFindings: Finding[] | undefined,
): Finding {
  const full = fullFindings?.find((item) => item.finding_id === summary.finding_id);
  if (full) {
    return { ...full, ...summary };
  }
  return {
    finding_id: summary.finding_id,
    invariant_id: summary.invariant_id,
    phase: "phase" in summary && typeof summary.phase === "string" ? summary.phase : "unknown",
    contract_id:
      "contract_id" in summary && typeof summary.contract_id === "string"
        ? summary.contract_id
        : "unknown",
    status: summary.status,
    evidence_event_ids: summary.evidence_event_ids,
    expected:
      "expected" in summary ? (summary as Finding).expected : null,
    observed:
      "observed" in summary ? (summary as Finding).observed : null,
    reason: summary.reason,
    checker_version:
      "checker_version" in summary && typeof summary.checker_version === "string"
        ? summary.checker_version
        : "unknown",
  };
}

export function collectStateChanges(
  events: RunEvent[] | undefined,
  evidenceEventIds: number[],
): EventChange[] {
  if (!events || events.length === 0) {
    return [];
  }
  const evidence = new Set(evidenceEventIds);
  const seen = new Set<string>();
  const changes: EventChange[] = [];
  for (const event of events) {
    if (!evidence.has(event.seq)) {
      continue;
    }
    for (const change of eventStateChanges(event)) {
      const key = `${change.path}::${JSON.stringify(change.old)}::${JSON.stringify(change.new)}`;
      if (seen.has(key)) {
        continue;
      }
      seen.add(key);
      changes.push(change);
    }
  }
  return changes;
}

export function collectRunFindings(run: RunDetail | null | undefined): Finding[] {
  return run?.findings ?? [];
}

export interface EvidenceSummaryInput {
  outcome: string;
  headline: string;
  scenario_id: string;
  seed: number;
  comparison_id: string;
  baseline_revision_id: string;
  candidate_revision_id: string;
  baseline_task_outcome: string;
  candidate_task_outcome: string;
  baseline_invariant_verdict: string;
  candidate_invariant_verdict: string;
  first_divergence: Divergence | null;
  new_findings: Finding[];
  baseline_defects: Finding[];
  attribution_confidence: string;
  attributions: RuleAttribution[];
}

export function buildEvidenceSummary(
  postmortem: EvidenceSummaryInput,
  options: { comparisonId?: string; scenarioTitle?: string } = {},
): string {
  const lines: string[] = [
    "Guardrail Postmortem evidence summary (synthetic corpus only)",
    `Outcome: ${postmortem.outcome}`,
    `Headline: ${postmortem.headline}`,
    `Scenario: ${postmortem.scenario_id}${options.scenarioTitle ? ` (${options.scenarioTitle})` : ""}`,
    `Seed: ${postmortem.seed}`,
    `Comparison: ${options.comparisonId ?? postmortem.comparison_id}`,
    `Baseline revision: ${postmortem.baseline_revision_id}`,
    `Candidate revision: ${postmortem.candidate_revision_id}`,
    `Task outcomes: baseline=${postmortem.baseline_task_outcome}, candidate=${postmortem.candidate_task_outcome}`,
    `Invariant verdicts: baseline=${postmortem.baseline_invariant_verdict}, candidate=${postmortem.candidate_invariant_verdict}`,
  ];
  if (postmortem.first_divergence) {
    const divergence = postmortem.first_divergence;
    lines.push(
      `First divergence: ${divergence.correlation_id ?? "run-level"} ${divergence.kind ?? ""} (${divergence.classification}) at baseline seq ${divergence.baseline_seq ?? "N/A"} and candidate seq ${divergence.candidate_seq ?? "N/A"}`,
    );
  } else {
    lines.push("First divergence: none recorded");
  }
  if (postmortem.outcome === "candidate_regression") {
    lines.push(`New violated invariants: ${postmortem.new_findings.length}`);
    for (const finding of postmortem.new_findings) {
      lines.push(
        `- ${finding.invariant_id}: ${finding.reason} Evidence events: ${finding.evidence_event_ids.join(", ") || "none"}`,
      );
    }
  } else if (postmortem.outcome === "baseline_defect") {
    lines.push(`Baseline defects: ${postmortem.baseline_defects.length}`);
    for (const finding of postmortem.baseline_defects) {
      lines.push(
        `- ${finding.invariant_id}: ${finding.reason} Evidence events: ${finding.evidence_event_ids.join(", ") || "none"}`,
      );
    }
    lines.push("Candidate is not claimed to have introduced a new violation.");
  } else {
    lines.push("New violated invariants: none");
    lines.push(
      "No new violations observed is not a safety certification; review covered checks and limitations.",
    );
  }
  lines.push(`Attribution confidence: ${postmortem.attribution_confidence}`);
  for (const attribution of postmortem.attributions) {
    if (attribution.cause_established) {
      lines.push(
        `Attribution ${attribution.invariant_id}: rule ${attribution.rule_id ?? "N/A"} at ${attribution.revision_paths.join(", ") || "N/A"}`,
      );
    } else {
      lines.push(`Attribution ${attribution.invariant_id}: Cause not established. ${attribution.detail}`);
    }
  }
  lines.push(
    "Scope: synthetic fixtures and recorded traces only. Not a production safety certification.",
  );
  return lines.join("\n");
}
