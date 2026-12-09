export type Outcome = 'APPROVED' | 'APPROVED_WITH_CAVEATS' | 'FALLBACK';
export type Persona = 'farmer' | 'municipal_officer' | 'reservoir_operator' | 'student_researcher';
export type Freshness = {
  status: 'current' | 'provisional' | 'stale' | 'unavailable';
  observed_at: string | null;
};
export type District = { id: string; name: string; state: string };
export type StateGroup = { id: string; name: string; districts: District[] };
export type Regions = { states: StateGroup[] };
export type ForecastDay = {
  district_id: string;
  issue_date: string;
  valid_date: string;
  lead: number;
  model: string;
  point_mm: number;
  low_mm: number;
  median_mm: number;
  high_mm: number;
  heavy_probability: number;
  median_category: string;
};
export type Criterion = {
  name: string;
  threshold: string;
  observed: number | string | null;
  met: boolean | null;
};
export type PhaseResult = {
  region: string;
  date: string;
  phase: string;
  rule_phase: string;
  mode: 'RAINFALL_ONLY' | 'FULL_CRITERIA';
  confidence: number;
  criteria: Criterion[];
  caveats: string[];
};
export type Check = { name: string; passed: boolean; severity: string; reason: string; retry_agent: string | null };
export type Citation = {
  chunk_id: string;
  doc_id: string;
  title: string;
  publisher: string;
  url: string;
  section: string;
  page: number | null;
};
export type Advisory = {
  headline: string;
  persona: Persona;
  confidence: number | null;
  guidance_status: 'grounded' | 'no_verified_guidance' | 'insufficient_guidance';
  recommendations: { text: string; citations: string[]; rationale: string }[];
  facts: { name: string; value: number | string; unit: string; valid_date: string | null }[];
  citations: Citation[];
  caveats: string[];
};
export type RunResult = {
  run_id: string;
  created_at: string;
  outcome: Outcome;
  region: string | null;
  requested_issue_date: string | null;
  source_issue_date: string | null;
  source: string | null;
  historical: boolean;
  data_freshness: Freshness;
  notices: string[];
  forecasts: ForecastDay[];
  phase: PhaseResult | null;
  observations?: { district_id: string; date: string; rainfall_mm: number; high_c: number | null; low_c: number | null }[];
  advisory: Advisory | null;
  assessment: { checks: Check[]; confidence: number | null; components: Record<string, number | null> };
};
export type Alerts = {
  requested_issue_date: string;
  historical: boolean;
  alert_threshold: number;
  districts: AlertRow[];
  notices: string[];
  scopes: { region: string; source_issue_date: string | null; data_freshness: Freshness; eligible: boolean; outcome: Outcome; run_id: string }[];
};
export type AlertRow = Pick<ForecastDay, 'district_id' | 'valid_date' | 'lead' | 'heavy_probability' | 'median_mm' | 'median_category'> & {
  meets_alert_threshold: boolean;
  run_id: string;
};
export type AuditRecord = {
  request: { region: string | null; issue_date: string | null; persona: Persona; query: string };
  events: { agent: string; attempt: number; details: Record<string, unknown> }[];
  result: RunResult;
};
export type ForecastMetric = {
  region: string;
  lead: number;
  model: string;
  n: number;
  mae: number;
  rmse: number;
  r2: number | null;
  coverage_80: number;
  width_mm: number;
  heavy_pod: number | null;
  heavy_far: number | null;
  heavy_csi: number | null;
  heavy_brier: number;
  skill_vs_climatology: number | null;
  skill_vs_persistence: number | null;
};
export type PhaseMetrics = {
  phase_labels: string[];
  test_years: number[];
  source_for_phase_metrics: string;
  hybrid: {
    confusion_matrix: number[][];
    per_phase: Record<string, { precision: number | null; recall: number | null; f1: number | null; support: number }>;
  } | null;
};
export type AblationRow = {
  variant: string;
  n: number;
  numeric_faithfulness: number | null;
  citation_validity: number | null;
  internal_consistency: number | null;
  actionability: number | null;
  latency_ms: number | null;
};
type Latency = {
  issue_date: string;
  workload: string;
  target_ms: number;
  endpoints: Record<string, { n: number; median_ms: number; p95_ms: number }>;
};
export type Evaluation = {
  prediction: {
    run_id: string;
    test_years: [number, number];
    score_months: number[];
    alert_probability: number;
    candidates: string[];
    selected_test_metrics: ForecastMetric[];
    test_metrics: ForecastMetric[];
  } | null;
  detection: { run_id: string; regions: Record<string, PhaseMetrics> } | null;
  latency: Latency | null;
  ablation?: { rows: AblationRow[]; baseline_model: string | null; manual_reviewer: string | null } | null;
};
