import type {
  ApiErrorBody,
  ComparisonDetail,
  ComparisonSubmitResponse,
  ComparisonSummary,
  CorpusStats,
  CorpusSummary,
  ErrorDetail,
  ExperimentMetrics,
  ExperimentRuntime,
  ExperimentSubmitResponse,
  ExperimentSummary,
  ExportSummary,
  Health,
  JobInfo,
  ManifestSummary,
  MetricsResponse,
  PairSummary,
  PolicyConfig,
  ReplayResponse,
  RevisionDetail,
  RevisionDiff,
  RevisionSummary,
  RevisionValidateResult,
  RunDetail,
  RunEventsResponse,
  ScenarioDetail,
  ScenarioSummary,
} from "./types";

const DEFAULT_BASE_URL = "http://127.0.0.1:8765/api/v1";

export class ApiError extends Error {
  status: number;
  code: string;
  details: ErrorDetail[];

  constructor(
    message: string,
    options: { status?: number; code?: string; details?: ErrorDetail[] } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = options.status ?? 0;
    this.code = options.code ?? "API_ERROR";
    this.details = options.details ?? [];
  }
}

export function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "" || value === false) {
      continue;
    }
    search.set(key, String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

export class ApiClient {
  private readonly baseUrl: string;

  constructor(baseUrl: string = import.meta.env.VITE_API_BASE_URL ?? DEFAULT_BASE_URL) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
  }

  private async request<T>(
    path: string,
    options: { method?: string; body?: unknown; signal?: AbortSignal } = {},
  ): Promise<T> {
    const method = options.method ?? "GET";
    const headers: Record<string, string> = { Accept: "application/json" };
    let body: string | undefined;
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(options.body);
    }
    let response: Response;
    try {
      response = await fetch(`${this.baseUrl}${path}`, {
        method,
        headers,
        body,
        signal: options.signal,
      });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        throw error;
      }
      throw new ApiError(
        "Could not reach the local API. Start it with `python -m guardrail_postmortem.cli serve --port 8765` and retry.",
        { code: "NETWORK_ERROR" },
      );
    }
    const text = await response.text();
    let payload: unknown = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = null;
      }
    }
    if (!response.ok) {
      const errorBody = payload as ApiErrorBody | null;
      const error = errorBody?.error;
      throw new ApiError(error?.message ?? `Request failed with status ${response.status}.`, {
        status: response.status,
        code: error?.code ?? "API_ERROR",
        details: error?.details ?? [],
      });
    }
    if (response.status === 204) {
      return undefined as T;
    }
    return payload as T;
  }

  getHealth(signal?: AbortSignal): Promise<Health> {
    return this.request<Health>("/health", { signal });
  }

  listCorpora(signal?: AbortSignal): Promise<{ items: CorpusSummary[]; next_cursor: string | null }> {
    return this.request("/corpora", { signal });
  }

  getCorpusStats(corpusId: string, signal?: AbortSignal): Promise<CorpusStats> {
    return this.request(`/corpora/${encodeURIComponent(corpusId)}/stats`, { signal });
  }

  listCorpusPairs(
    corpusId: string,
    split?: string,
    signal?: AbortSignal,
  ): Promise<{ items: PairSummary[]; next_cursor: string | null }> {
    const query = buildQuery({ split });
    return this.request(`/corpora/${encodeURIComponent(corpusId)}/pairs${query}`, { signal });
  }

  listScenarios(
    corpusId: string,
    filters: {
      family?: string;
      split?: string;
      query?: string;
      onlyLabeled?: boolean;
      limit?: number;
    } = {},
    signal?: AbortSignal,
  ): Promise<{ items: ScenarioSummary[]; next_cursor: string | null }> {
    const query = buildQuery({
      family: filters.family,
      split: filters.split,
      query: filters.query,
      only_labeled: filters.onlyLabeled ? "true" : undefined,
      limit: filters.limit ?? 200,
    });
    return this.request(`/corpora/${encodeURIComponent(corpusId)}/scenarios${query}`, { signal });
  }

  getScenario(scenarioId: string, signal?: AbortSignal): Promise<ScenarioDetail> {
    return this.request(`/scenarios/${encodeURIComponent(scenarioId)}`, { signal });
  }

  listRevisions(
    filters: { parent?: string; provenance?: string; query?: string; limit?: number } = {},
    signal?: AbortSignal,
  ): Promise<{ items: RevisionSummary[]; next_cursor: string | null }> {
    const query = buildQuery({
      parent: filters.parent,
      provenance: filters.provenance,
      query: filters.query,
      limit: filters.limit ?? 200,
    });
    return this.request(`/revisions${query}`, { signal });
  }

  getRevision(revisionId: string, signal?: AbortSignal): Promise<RevisionDetail> {
    return this.request(`/revisions/${encodeURIComponent(revisionId)}`, { signal });
  }

  getRevisionDiff(
    revisionId: string,
    baseRevisionId?: string,
    signal?: AbortSignal,
  ): Promise<RevisionDiff> {
    const query = buildQuery({ base_revision_id: baseRevisionId });
    return this.request(`/revisions/${encodeURIComponent(revisionId)}/diff${query}`, { signal });
  }

  validateRevision(config: PolicyConfig, signal?: AbortSignal): Promise<RevisionValidateResult> {
    return this.request("/revisions/validate", { method: "POST", body: { config }, signal });
  }

  createRevision(
    parentId: string | null,
    name: string,
    config: PolicyConfig,
    signal?: AbortSignal,
  ): Promise<RevisionDetail> {
    return this.request("/revisions", {
      method: "POST",
      body: { parent_id: parentId, name, config },
      signal,
    });
  }

  submitComparison(
    request: { scenario_id: string; baseline_id: string; candidate_id: string; seed: number },
    signal?: AbortSignal,
  ): Promise<ComparisonSubmitResponse> {
    return this.request("/comparisons", { method: "POST", body: request, signal });
  }

  getComparison(comparisonId: string, signal?: AbortSignal): Promise<ComparisonDetail> {
    return this.request(`/comparisons/${encodeURIComponent(comparisonId)}`, { signal });
  }

  submitExperiment(
    request:
      | { manifest: Record<string, unknown> }
      | { exploratory: Record<string, unknown> }
      | { manifest_name: string },
    signal?: AbortSignal,
  ): Promise<ExperimentSubmitResponse> {
    return this.request("/experiments", { method: "POST", body: request, signal });
  }

  listExperiments(
    filters: { status?: string; limit?: number; cursor?: string } = {},
    signal?: AbortSignal,
  ): Promise<{ items: ExperimentSummary[]; next_cursor: string | null }> {
    const query = buildQuery({
      status: filters.status,
      limit: filters.limit ?? 50,
      cursor: filters.cursor,
    });
    return this.request(`/experiments${query}`, { signal });
  }

  getExperiment(experimentId: string, signal?: AbortSignal): Promise<ExperimentSummary> {
    return this.request(`/experiments/${encodeURIComponent(experimentId)}`, { signal });
  }

  cancelExperiment(
    experimentId: string,
    signal?: AbortSignal,
  ): Promise<{ experiment_id: string; job_id: string; status: string; cancel_requested: boolean }> {
    return this.request(`/experiments/${encodeURIComponent(experimentId)}/cancel`, {
      method: "POST",
      signal,
    });
  }

  listExperimentComparisons(
    experimentId: string,
    filters: {
      prediction?: string;
      family?: string;
      scenario?: string;
      split?: string;
      limit?: number;
      cursor?: string;
    } = {},
    signal?: AbortSignal,
  ): Promise<{ items: ComparisonSummary[]; next_cursor: string | null }> {
    const query = buildQuery({
      prediction: filters.prediction,
      family: filters.family,
      scenario: filters.scenario,
      split: filters.split,
      limit: filters.limit ?? 50,
      cursor: filters.cursor,
    });
    return this.request(
      `/experiments/${encodeURIComponent(experimentId)}/comparisons${query}`,
      { signal },
    );
  }

  getExperimentMetrics(
    experimentId: string,
    subgroup = "all",
    signal?: AbortSignal,
  ): Promise<MetricsResponse> {
    const query = buildQuery({ subgroup });
    return this.request(`/experiments/${encodeURIComponent(experimentId)}/metrics${query}`, {
      signal,
    });
  }

  getExperimentMetricsFull(
    experimentId: string,
    signal?: AbortSignal,
  ): Promise<ExperimentMetrics> {
    return this.request(`/experiments/${encodeURIComponent(experimentId)}/metrics`, { signal });
  }

  getExperimentRuntime(
    experimentId: string,
    signal?: AbortSignal,
  ): Promise<ExperimentRuntime> {
    return this.request(`/experiments/${encodeURIComponent(experimentId)}/runtime`, { signal });
  }

  listExports(
    experimentId: string,
    signal?: AbortSignal,
  ): Promise<{ items: ExportSummary[] }> {
    return this.request(`/experiments/${encodeURIComponent(experimentId)}/exports`, { signal });
  }

  createExport(experimentId: string, signal?: AbortSignal): Promise<ExportSummary> {
    return this.request(`/experiments/${encodeURIComponent(experimentId)}/exports`, {
      method: "POST",
      signal,
    });
  }

  getExport(exportId: string, signal?: AbortSignal): Promise<ExportSummary> {
    return this.request(`/exports/${encodeURIComponent(exportId)}`, { signal });
  }

  exportDownloadUrl(exportId: string): string {
    return `${this.baseUrl}/exports/${encodeURIComponent(exportId)}/download`;
  }

  listManifests(signal?: AbortSignal): Promise<{ items: ManifestSummary[] }> {
    return this.request("/manifests", { signal });
  }

  getManifest(name: string, signal?: AbortSignal): Promise<ManifestSummary> {
    return this.request(`/manifests/${encodeURIComponent(name)}`, { signal });
  }

  getRun(runId: string, signal?: AbortSignal): Promise<RunDetail> {
    return this.request(`/runs/${encodeURIComponent(runId)}`, { signal });
  }

  getRunEvents(
    runId: string,
    options: { afterSeq?: number; limit?: number } = {},
    signal?: AbortSignal,
  ): Promise<RunEventsResponse> {
    const query = buildQuery({
      after_seq: options.afterSeq,
      limit: options.limit ?? 50,
    });
    return this.request(`/runs/${encodeURIComponent(runId)}/events${query}`, { signal });
  }

  getRunFindings(
    runId: string,
    status?: string,
    signal?: AbortSignal,
  ): Promise<{ items: RunDetail["findings"] }> {
    const query = buildQuery({ status });
    return this.request(`/runs/${encodeURIComponent(runId)}/findings${query}`, { signal });
  }

  getRunReplay(runId: string, seq?: number, signal?: AbortSignal): Promise<ReplayResponse> {
    const query = buildQuery({ seq });
    return this.request(`/runs/${encodeURIComponent(runId)}/replay${query}`, { signal });
  }
}

export const defaultApiClient = new ApiClient();

export type { JobInfo };
