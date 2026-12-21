export type Role = "citizen" | "analyst" | "admin";
export type ReportStatus = "new" | "under_review" | "in_progress" | "resolved";
export type ClusterStatus = "open" | "investigating" | "resolved";
export type SuggestionStatus = "pending" | "same_incident" | "related" | "rejected";
export type Decision = Exclude<SuggestionStatus, "pending">;
export type Band = "low" | "medium" | "high" | "urgent";

export type User = {
  id: number;
  email: string;
  display_name: string;
  role: Role;
  is_active: boolean;
  is_demo: boolean;
};

export type Category = {
  id: number;
  slug: string;
  name: string;
  asset_type: string;
  compat_group: string | null;
  default_severity: number;
  is_active: boolean;
};

export type Report = {
  id: number;
  description: string;
  category: Category;
  location_text: string | null;
  area: string | null;
  latitude: number | null;
  longitude: number | null;
  occurred_at: string;
  created_at: string;
  severity: number;
  status: ReportStatus;
  is_demo: boolean;
  source: string | null;
  reporter_label: string;
  is_mine: boolean;
  cluster_id: number | null;
  image_ids: number[];
};

export type StatusEvent = {
  from_status: string | null;
  to_status: string;
  note: string | null;
  created_at: string;
  actor: string;
};

export type ReportDetail = Report & {
  history: StatusEvent[];
  incident: { id: number; title: string; status: ClusterStatus } | null;
  related: Report[];
  import_info: {
    source: string;
    source_url: string | null;
    licence: string;
    attribution: string | null;
    created_at: string;
  } | null;
};

export type ReportPage = { items: Report[]; total: number; page: number; page_size: number };

export type ScoreComponent = {
  name: string;
  value: number | null;
  weight: number;
  contribution: number;
  reason: string;
};

export type Suggestion = {
  id: number;
  score: number;
  hint: "same_incident" | "related";
  components: ScoreComponent[];
  provider: string;
  status: SuggestionStatus;
  decided_at: string | null;
  report_a: Report;
  report_b: Report;
};

export type Priority = {
  score: number;
  band: Band;
  effective_band: Band;
  override: Band | null;
  components: ScoreComponent[];
};

export type ClusterSummary = {
  id: number;
  title: string;
  category: Category;
  status: ClusterStatus;
  priority_override: Band | null;
  report_count: number;
  created_at: string;
  resolved_at: string | null;
  merged_into_id: number | null;
  is_demo: boolean;
};

export type AuditEntry = {
  id: number;
  created_at: string;
  actor: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  details: Record<string, unknown>;
};

export type ClusterDetail = ClusterSummary & {
  reports: Report[];
  history: StatusEvent[];
  audit: AuditEntry[];
  priority: Priority | null;
};

export type TriageRow = {
  kind: "cluster" | "report";
  id: number;
  title: string;
  category: string;
  area: string | null;
  status: string;
  severity: number;
  first_occurred_at: string;
  report_count: number;
  independent_reporters: number;
  recurrence: number;
  match_confidence: number | null;
  is_demo: boolean;
  priority: Priority;
};

export type Tally = { label: string; incidents: number; reports: number };

export type Analytics = {
  days: number;
  totals: {
    reports: number;
    demo_reports: number;
    imported_reports: number;
    incidents: number;
    open_incidents: number;
    duplicates_consolidated: number;
    undecided_incidents: number;
    unresolved_recurring: number;
    median_hours_to_triage: number | null;
    triaged_reports: number;
    triage_eligible_reports: number;
  };
  recurring: {
    area: string;
    category: string;
    asset_type: string;
    incidents: number;
    reports: number;
    open_incidents: number;
    last_seen: string;
  }[];
  by_category: Tally[];
  by_asset_type: Tally[];
  by_area: Tally[];
  by_month: { month: string; incidents: number }[];
};

export type AppSettings = { matching: Record<string, number>; priority: Record<string, number> };
