import { vi } from "vitest";
import type { ApiClient } from "./api";

const METHODS = [
  "getHealth",
  "listCorpora",
  "getCorpusStats",
  "listCorpusPairs",
  "listScenarios",
  "getScenario",
  "listRevisions",
  "getRevision",
  "getRevisionDiff",
  "validateRevision",
  "createRevision",
  "submitComparison",
  "getComparison",
  "submitExperiment",
  "listExperiments",
  "getExperiment",
  "cancelExperiment",
  "listExperimentComparisons",
  "getExperimentMetrics",
  "getExperimentMetricsFull",
  "getExperimentRuntime",
  "listExports",
  "createExport",
  "getExport",
  "exportDownloadUrl",
  "listManifests",
  "getManifest",
  "getRun",
  "getRunEvents",
  "getRunFindings",
  "getRunReplay",
] as const;

export function createMockClient(
  overrides: Partial<Record<(typeof METHODS)[number], unknown>> = {},
): ApiClient {
  const client: Record<string, unknown> = {};
  for (const method of METHODS) {
    client[method] = vi.fn();
  }
  for (const [name, value] of Object.entries(overrides)) {
    client[name] = value;
  }
  return client as unknown as ApiClient;
}
