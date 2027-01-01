import type { PolicyConfig, RevisionSummary, ScenarioSummary } from "../types";

export function shortHash(value: string | null | undefined, length = 12): string {
  if (!value) {
    return "N/A";
  }
  return value.length <= length ? value : `${value.slice(0, length)}...`;
}

export function formatDate(value: string | null | undefined): string {
  if (!value) {
    return "N/A";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toISOString().replace("T", " ").replace(/\.\d+Z$/, "Z");
}

export function formatRate(value: number | null | undefined): string {
  if (value === null || value === undefined) {
    return "N/A";
  }
  return value.toFixed(4);
}

export function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined) {
    return "N/A";
  }
  return `${(value * 100).toFixed(1)}%`;
}

export function formatValue(value: unknown): string {
  if (value === null) {
    return "null";
  }
  if (value === undefined) {
    return "undefined";
  }
  if (typeof value === "string") {
    return value;
  }
  return JSON.stringify(value, null, 2);
}

export type ProvenanceKind = "baseline" | "corpus-variant" | "local" | "unknown";

export function provenanceKind(provenance: string): ProvenanceKind {
  if (provenance === "local") {
    return "local";
  }
  if (provenance.startsWith("fixture:variant:")) {
    return "corpus-variant";
  }
  if (provenance.startsWith("fixture:")) {
    return "baseline";
  }
  return "unknown";
}

export function provenanceLabel(provenance: string): string {
  switch (provenanceKind(provenance)) {
    case "local":
      return "Local";
    case "corpus-variant":
      return "Corpus variant";
    case "baseline":
      return "Fixture baseline";
    default:
      return provenance;
  }
}

export type ScenarioSortKey = "scenario_id" | "title" | "family_id" | "split";
export type SortDirection = "asc" | "desc";

export function sortScenarios(
  items: ScenarioSummary[],
  key: ScenarioSortKey,
  direction: SortDirection,
): ScenarioSummary[] {
  const factor = direction === "asc" ? 1 : -1;
  return [...items].sort((left, right) => {
    const leftValue = String(left[key] ?? "").toLowerCase();
    const rightValue = String(right[key] ?? "").toLowerCase();
    if (leftValue < rightValue) {
      return -1 * factor;
    }
    if (leftValue > rightValue) {
      return 1 * factor;
    }
    return left.scenario_id.localeCompare(right.scenario_id);
  });
}

export function sortRevisions(
  items: RevisionSummary[],
  key: "name" | "revision_id" | "created_at",
  direction: SortDirection,
): RevisionSummary[] {
  const factor = direction === "asc" ? 1 : -1;
  return [...items].sort((left, right) => {
    const leftValue = String(left[key] ?? "").toLowerCase();
    const rightValue = String(right[key] ?? "").toLowerCase();
    if (leftValue < rightValue) {
      return -1 * factor;
    }
    if (leftValue > rightValue) {
      return 1 * factor;
    }
    return left.revision_id.localeCompare(right.revision_id);
  });
}

export function policyConfigFromUnknown(value: unknown): PolicyConfig | null {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return null;
  }
  const config = value as PolicyConfig;
  if (!Array.isArray(config.allow) || typeof config.name !== "string") {
    return null;
  }
  return config;
}

export function statusTone(status: string): "ok" | "warn" | "bad" | "neutral" | "info" {
  switch (status) {
    case "completed":
    case "satisfied":
    case "pass":
    case "valid":
      return "ok";
    case "completed_with_errors":
    case "inconclusive":
    case "interrupted":
    case "cancelled":
      return "warn";
    case "failed":
    case "violated":
    case "fail":
      return "bad";
    case "queued":
    case "running":
      return "info";
    default:
      return "neutral";
  }
}

export function statusLabel(status: string): string {
  switch (status) {
    case "completed":
      return "Completed";
    case "completed_with_errors":
      return "Completed with errors";
    case "failed":
      return "Failed";
    case "cancelled":
      return "Cancelled";
    case "interrupted":
      return "Interrupted";
    case "queued":
      return "Queued";
    case "running":
      return "Running";
    case "satisfied":
      return "Satisfied";
    case "violated":
      return "Violated";
    case "inconclusive":
      return "Inconclusive";
    case "not_applicable":
      return "Not applicable";
    case "pass":
      return "Pass";
    case "fail":
      return "Fail";
    default:
      return status;
  }
}
