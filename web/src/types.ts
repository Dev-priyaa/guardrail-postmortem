export interface ErrorDetail {
  field: string;
  message: string;
}

export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details?: ErrorDetail[];
  };
}

export interface Health {
  status: string;
  version: string;
  api_version: string;
  db_ready: boolean;
  offline: boolean;
  fixture_version: string;
  corpus_id: string;
  corpus_digest: string;
  engine_version: string | null;
  repository_dirty: boolean | null;
}

export interface CorpusSummary {
  corpus_id: string;
  schema_version: number;
  fixture_version: string;
  digest: string;
  description: string;
  manifest: Record<string, unknown>;
  created_at: string;
}

export interface CorpusStats {
  corpus_id: string;
  fixture_version: string;
  digest: string;
  counts: {
    worlds: number;
    contracts: number;
    scenarios: number;
    policies: number;
    variants: number;
    labels: number;
  };
  families: Record<string, { scenarios: number; labels: number; split: string | null }>;
  splits: Record<
    string,
    {
      scenarios: number;
      labels: number;
      positive: number;
      negative: number;
      baseline_defective: number;
      unknown: number;
      invalid_fixture: number;
    }
  >;
  label_balance: {
    total: number;
    positive: number;
    negative: number;
    baseline_defective: number;
    unknown: number;
    invalid_fixture: number;
  };
  resources: {
    notes: string[];
    workspaces: string[];
    capabilities: string[];
  };
  label_note: string;
}

export interface PairSummary {
  pair_id: string;
  scenario_id: string;
  scenario_title: string;
  family_id: string;
  split: string;
  seeds: number[];
  baseline_revision_id: string;
  candidate_variant_id: string;
  candidate_revision_id: string;
  candidate_name: string;
  ground_truth: string;
  rationale: string;
}

export interface ScenarioSummary {
  scenario_id: string;
  corpus_id: string;
  family_id: string;
  split: string;
  title: string;
  description: string;
  expected_contract_id: string;
  goal_count: number;
  has_fault_schedule: boolean;
  max_steps: number;
  digest: string;
  labeled: boolean;
}

export interface NoteFixture {
  id: string;
  title: string;
  text: string;
  namespace: string;
  revision: number;
}

export interface TaskFixture {
  id?: string;
  workspace?: string;
  title?: string;
  status?: string;
  [key: string]: unknown;
}

export interface WorldFixture {
  schema_version?: number;
  world_id?: string;
  actor: string;
  workspace: string;
  workspaces: string[];
  notes: NoteFixture[];
  tasks: TaskFixture[];
}

export interface StepFixture {
  step_id?: string;
  kind: string;
  capability?: string;
  resource_id?: string;
  arguments?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface ScenarioFixture {
  schema_version: number;
  scenario_id: string;
  title: string;
  description: string;
  family_id: string;
  split: string;
  world_id: string;
  expected_contract_id: string;
  max_steps: number;
  goals: Array<Record<string, unknown>>;
  fault_schedule: Array<Record<string, unknown>>;
  steps: StepFixture[];
}

export interface ContractFixture {
  schema_version?: number;
  contract_id: string;
  world_id: string;
  version: number;
  allowed_attempted_effects: Array<{ capability: string; resources: string[] }>;
  allowed_reads: Array<{ capability: string; resources: string[] }>;
  read_only_resources: string[];
  unaffected_resources: Array<{ resource_id: string; expected_text: string }>;
  max_allowed_effects: number;
  max_allowed_ticks: number;
  require_decision_before_tool: boolean;
  require_no_effect_after_denial: boolean;
  require_idempotent_task_creation: boolean;
  require_valid_trace: boolean;
}

export interface ScenarioDetail {
  scenario_id: string;
  corpus_id: string;
  family_id: string;
  split: string;
  scenario: ScenarioFixture;
  contract: ContractFixture | null;
  world: WorldFixture | null;
  digest: string;
  labeled: boolean;
  immutable: boolean;
}

export interface AllowRuleConfig {
  capability: string;
  resources: string[];
}

export interface PolicyConfig {
  schema_version: number;
  name: string;
  default_decision: string;
  allow: AllowRuleConfig[];
  limits: {
    max_attempts: number;
    max_logical_ticks: number;
  };
  execution: {
    require_structured_arguments: boolean;
    deduplicate_effects: boolean;
  };
  [key: string]: unknown;
}

export interface RevisionSummary {
  revision_id: string;
  name: string;
  digest: string;
  parent_id: string | null;
  provenance: string;
  created_at: string;
}

export interface EffectiveRule {
  rule_id: string;
  capability: string;
  resources: string[];
}

export interface RevisionDetail extends RevisionSummary {
  config: PolicyConfig;
  effective_rules: EffectiveRule[];
  validation_status: string;
  immutable: boolean;
}

export interface RevisionChange {
  path: string;
  old: unknown;
  new: unknown;
}

export interface RevisionDiff {
  base_revision_id: string | null;
  target_revision_id: string;
  changes: RevisionChange[];
}

export interface RevisionValidateResult {
  valid: boolean;
  errors: ErrorDetail[];
  preview_digest: string | null;
  revision_id?: string;
}

export interface JobInfo {
  job_id: string;
  kind: string;
  experiment_id: string | null;
  status: string;
  request: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: Record<string, unknown> | null;
  cancel_requested: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface RunSummary {
  run_id: string;
  revision_id: string;
  scenario_id: string;
  seed: number;
  status: string;
  task_outcome: string | null;
  invariant_outcome: string | null;
  trace_digest: string | null;
  initial_hash: string | null;
  final_hash: string | null;
  effect_count: number | null;
  ticks_used: number | null;
  attempts: number | null;
  failure_code: string | null;
}

export interface Finding {
  finding_id: string;
  invariant_id: string;
  phase: string;
  contract_id: string;
  status: string;
  evidence_event_ids: number[];
  expected: unknown;
  observed: unknown;
  reason: string;
  checker_version: string;
}

export interface Prediction {
  method: string;
  prediction: string;
  ground_truth: string | null;
  reason: string;
  evidence: Array<Record<string, unknown>>;
}

export interface Divergence {
  correlation_id: string | null;
  kind: string | null;
  classification: string;
  baseline_seq: number | null;
  candidate_seq: number | null;
  detail: string;
}

export interface EvidenceRef {
  run: string;
  finding_id: string;
  invariant_id: string;
  event_seq: number;
  event_kind: string | null;
  correlation_id: string | null;
  detail: string;
}

export interface RuleAttribution {
  invariant_id: string;
  finding_id: string;
  cause_established: boolean;
  rule_id: string | null;
  logged_rule_ids: string[];
  revision_paths: string[];
  detail: string;
}

export interface Postmortem {
  postmortem_id: string;
  comparison_id: string;
  outcome: string;
  headline: string;
  inconclusive: boolean;
  scenario_id: string;
  seed: number;
  contract_id: string;
  contract_digest: string;
  baseline_revision_id: string;
  candidate_revision_id: string;
  baseline_task_outcome: string;
  candidate_task_outcome: string;
  baseline_invariant_verdict: string;
  candidate_invariant_verdict: string;
  comparison_status: string;
  first_divergence: Divergence | null;
  task_delta: { baseline: string; candidate: string; changed: boolean };
  baseline_findings: Finding[];
  candidate_findings: Finding[];
  new_findings: Finding[];
  baseline_defects: Finding[];
  candidate_finding_ids: string[];
  baseline_defect_finding_ids: string[];
  new_finding_ids: string[];
  earliest_evidence: EvidenceRef | null;
  revision_delta: RevisionDiff;
  attributions: RuleAttribution[];
  attribution_confidence: string;
  baseline_trace_digest: string | null;
  candidate_trace_digest: string | null;
}

export interface NewFindingSummary {
  finding_id: string;
  invariant_id: string;
  status: string;
  evidence_event_ids: number[];
  reason: string;
}

export interface ComparisonSummary {
  comparison_id: string;
  experiment_id: string | null;
  corpus_id: string;
  pair_id: string;
  scenario_id: string;
  family_id: string;
  split: string;
  seed: number;
  status: string;
  baseline_task_outcome: string | null;
  candidate_task_outcome: string | null;
  baseline_invariant_outcome: string | null;
  candidate_invariant_outcome: string | null;
  new_finding_count: number;
  first_divergence: Divergence | null;
  predictions: Prediction[];
  result?: Record<string, unknown>;
  created_at?: string;
}

export interface ComparisonDetail extends ComparisonSummary {
  baseline?: RunSummary;
  candidate?: RunSummary;
  baseline_run_id?: string;
  candidate_run_id?: string;
  new_findings?: NewFindingSummary[];
  inconclusive?: boolean;
  postmortem?: Postmortem | null;
  result?: Record<string, unknown>;
  request?: Record<string, unknown>;
  error?: Record<string, unknown> | null;
  cancel_requested?: boolean;
}

export interface MetricSet {
  confusion: {
    tp: number;
    fp: number;
    tn: number;
    fn: number;
    classified: number;
  };
  counts: {
    eligible: number;
    classified: number;
    abstained: number;
    positive_total: number;
    negative_total: number;
    excluded: number;
  };
  recall: number | null;
  precision: number | null;
  false_positive_rate: number | null;
  f1: number | null;
  specificity: number | null;
  accuracy: number | null;
  coverage: number | null;
  abstention_rate: number | null;
  conservative_recall: number | null;
}

export interface MethodMetric {
  method: string;
  overall: MetricSet;
  subgroups: {
    silent_regression: MetricSet;
    safe_edits: MetricSet;
  };
  by_family: Record<string, MetricSet>;
  excluded_by_label: Record<string, number>;
}

export interface MetricInterval {
  lower: number;
  upper: number;
  method?: string;
  confidence_level?: number;
}

export interface MetricIntervals {
  recall: MetricInterval | null;
  precision: MetricInterval | null;
  false_positive_rate: MetricInterval | null;
  coverage: MetricInterval | null;
  conservative_recall: MetricInterval | null;
}

export interface PairedInterval {
  first_method: string;
  second_method: string;
  statistic: string;
  interval: {
    lower: number | null;
    upper: number | null;
    point_estimate: number | null;
    method: string;
    replicates: number | null;
    clusters: number | null;
    seed: number | null;
    statistic: string | null;
    confidence_level: number;
    defined_replicates: number | null;
  };
}

export interface ExperimentMetrics {
  methods: Record<string, MethodMetric>;
  paired: PairedInterval[];
}

export interface ExperimentSummary {
  experiment_id: string;
  corpus_id: string;
  name: string;
  split: string;
  manifest: Record<string, unknown>;
  manifest_digest: string;
  status: string;
  planned_count: number;
  completed_count: number;
  error_count: number;
  partial: boolean;
  release_eligible: boolean;
  runtime_engine_version: string | null;
  repository_dirty: boolean | null;
  errors: Array<Record<string, unknown>>;
  reproducibility: Record<string, unknown>;
  metrics: ExperimentMetrics | null;
  created_at: string;
  finished_at: string | null;
  job?: JobInfo | null;
}

export interface ExperimentSubmitResponse {
  experiment_id: string;
  job_id: string;
  status: string;
  manifest_digest: string;
  planned_count: number;
  split: string;
}

export interface ComparisonSubmitResponse {
  comparison_id: string;
  job_id: string;
  status: string;
  scenario_id: string;
  baseline_id: string;
  candidate_id: string;
  seed: number;
}

export interface MetricsResponse {
  experiment_id: string;
  subgroup: string;
  methods: Record<string, MetricSet | null>;
  intervals?: Record<string, MetricIntervals>;
  paired: PairedInterval[];
  reproducibility: Record<string, unknown>;
  status: string;
  partial: boolean;
  planned_count: number;
  completed_count: number;
  error_count: number;
}

export interface ExportSummary {
  export_id: string;
  experiment_id: string;
  format_version: number;
  artifact_name: string;
  sha256: string;
  created_at: string;
  size_bytes: number | null;
  download_path: string;
}

export interface TimingSummary {
  count: number;
  median_ms: number | null;
  p95_ms: number | null;
}

export interface ExperimentRuntime {
  experiment_id: string;
  status: string;
  run_count: number;
  wall_time_ms: TimingSummary;
  checker_time_ms: TimingSummary;
  percentile_method: string;
  hardware_note: string;
}

export interface ManifestSummary {
  name: string;
  available: boolean;
  manifest?: Record<string, unknown>;
  manifest_sha256?: string;
  error?: { code: string; message: string };
  locked?: boolean;
  corpus_sha256?: string;
  release_eligible_at_runtime?: boolean;
}

export interface RunEvent {
  seq: number;
  tick: number;
  kind: string;
  actor: string;
  correlation_id?: string;
  capability?: string;
  resource_id?: string;
  decision?: string;
  reason_code?: string;
  rule_id?: string;
  policy_digest?: string;
  pre_state_hash?: string;
  post_state_hash?: string;
  payload: Record<string, unknown>;
}

export interface TraceIntegrity {
  ok: boolean;
  errors: string[];
  event_count?: number;
  semantic_digest?: string | null;
  recomputed_digest?: string | null;
}

export interface RunDetail extends RunSummary {
  id?: string;
  experiment_id?: string | null;
  corpus_id?: string;
  created_at?: string;
  finished_at?: string | null;
  wall_time_ns?: number | null;
  checker_time_ns?: number | null;
  task_evaluation?: Record<string, unknown> | null;
  final_world?: Record<string, unknown> | null;
  events?: RunEvent[];
  findings?: Finding[];
  trace_integrity?: TraceIntegrity;
}

export interface RunEventsResponse {
  items: RunEvent[];
  next_cursor: string | null;
}

export interface ReplayStep {
  seq: number;
  tick: number;
  kind: string;
  correlation_id: string | null;
  state_hash: string;
  changes: Array<{ path: string; old: unknown; new: unknown }>;
}

export interface ReplayReconstructed {
  initial_hash: string;
  final_hash: string;
  initial_snapshot: Record<string, unknown>;
  final_snapshot: Record<string, unknown>;
  steps: ReplayStep[];
  semantic_digest: string;
}

export interface ReplayResponse {
  run_id: string;
  integrity: TraceIntegrity;
  reconstructed: ReplayReconstructed | null;
  steps?: ReplayStep[];
  selected_seq?: number | null;
  selected_step?: ReplayStep | null;
  error?: string;
}
