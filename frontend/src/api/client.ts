import type {
  Analytics, AppSettings, AuditEntry, Category, ClusterDetail, ClusterSummary, Decision, Report,
  ReportDetail, ReportPage, Suggestion, SuggestionStatus, TriageRow, User,
} from "./types";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

type ValidationItem = { loc: (string | number)[]; msg: string };

function describe(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return (detail as ValidationItem[])
      .map((d) => {
        const field = d.loc.filter((p) => p !== "body").join(" ").replaceAll("_", " ");
        const message = d.msg.replace(/^Value error, /, "");
        return field ? `${field}: ${message}` : message;
      })
      .join(". ");
  }
  return status >= 500 ? "The server had a problem. Please try again." : "The request could not be completed.";
}

async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const isForm = body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      credentials: "same-origin",
      headers: body !== undefined && !isForm ? { "Content-Type": "application/json" } : undefined,
      body: isForm ? body : body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("Cannot reach the server. Check your connection and try again.", 0);
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new ApiError(describe(payload?.detail, response.status), response.status);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export type Params = Record<string, string | number | boolean | undefined>;

function query(params: Params): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export type NewReport = {
  category_id: number;
  description: string;
  area?: string;
  location_text?: string;
  latitude?: number;
  longitude?: number;
  occurred_at?: string;
};

export type ClusterChange = {
  title?: string;
  status?: ClusterSummary["status"];
  priority_override?: string | null;
  note?: string;
  apply_to_reports?: boolean;
};

export const api = {
  me: () => request<User>("/auth/me"),
  login: (body: { email: string; password: string }) => request<User>("/auth/login", "POST", body),
  register: (body: { email: string; password: string; display_name: string }) =>
    request<User>("/auth/register", "POST", body),
  logout: () => request<void>("/auth/logout", "POST"),

  categories: (all = false) => request<Category[]>(`/categories${query({ include_inactive: all || undefined })}`),
  createCategory: (body: Omit<Category, "id" | "is_active">) => request<Category>("/categories", "POST", body),
  updateCategory: (id: number, body: Partial<Category>) => request<Category>(`/categories/${id}`, "PATCH", body),

  reports: (params: Params) => request<ReportPage>(`/reports${query(params)}`),
  report: (id: number) => request<ReportDetail>(`/reports/${id}`),
  createReport: (body: NewReport) => request<Report>("/reports", "POST", body),
  updateReport: (id: number, body: { status?: string; severity?: number; note?: string }) =>
    request<ReportDetail>(`/reports/${id}`, "PATCH", body),
  addImage: (id: number, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Report>(`/reports/${id}/images`, "POST", form);
  },

  suggestions: (params: Params) => request<{ items: Suggestion[]; total: number }>(`/suggestions${query(params)}`),
  decide: (id: number, decision: Decision, note?: string) =>
    request<{ status: SuggestionStatus; cluster_id: number | null }>(
      `/suggestions/${id}/decision`, "POST", { decision, note: note || undefined }),
  reopenSuggestion: (id: number) => request<unknown>(`/suggestions/${id}/reopen`, "POST"),
  rescan: () => request<{ reports_scanned: number; pending_suggestions: number }>("/suggestions/rescan", "POST"),

  clusters: (params: Params) => request<ClusterSummary[]>(`/clusters${query(params)}`),
  cluster: (id: number) => request<ClusterDetail>(`/clusters/${id}`),
  createCluster: (report_ids: number[]) => request<ClusterDetail>("/clusters", "POST", { report_ids }),
  updateCluster: (id: number, body: ClusterChange) => request<ClusterDetail>(`/clusters/${id}`, "PATCH", body),
  addMember: (id: number, report_id: number) =>
    request<ClusterDetail>(`/clusters/${id}/members`, "POST", { report_id }),
  removeMember: (id: number, reportId: number) =>
    request<ClusterDetail>(`/clusters/${id}/members/${reportId}`, "DELETE"),
  mergeCluster: (id: number, source_cluster_id: number) =>
    request<ClusterDetail>(`/clusters/${id}/merge`, "POST", { source_cluster_id }),

  triage: (params: Params) => request<{ total: number; items: TriageRow[] }>(`/triage${query(params)}`),
  analytics: (params: Params) => request<Analytics>(`/analytics${query(params)}`),

  settings: () => request<AppSettings>("/settings"),
  saveSettings: (key: keyof AppSettings, body: Record<string, number>) =>
    request<Record<string, number>>(`/settings/${key}`, "PUT", body),
  users: () => request<User[]>("/admin/users"),
  updateUser: (id: number, body: { role?: string; is_active?: boolean }) =>
    request<User>(`/admin/users/${id}`, "PATCH", body),
  audit: (params: Params) => request<AuditEntry[]>(`/admin/audit${query(params)}`),
};
