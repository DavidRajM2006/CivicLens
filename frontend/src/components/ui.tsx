import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Band, Report, ScoreComponent, StatusEvent } from "../api/types";

export const labels: Record<string, string> = {
  new: "New",
  under_review: "Under review",
  in_progress: "In progress",
  open: "Open",
  investigating: "Investigating",
  resolved: "Resolved",
  pending: "Pending",
  same_incident: "Same incident",
  related: "Related problem",
  rejected: "Not a match",
};

export const formatDate = (iso: string) =>
  new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
export const formatDateTime = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
export const percent = (value: number) => `${Math.round(value * 100)}%`;
export const placeOf = (r: Pick<Report, "location_text" | "area">) =>
  [r.location_text, r.area].filter(Boolean).join(", ") || "Map point only";

export function Loading({ what = "Loading" }: { what?: string }) {
  return <p className="state" role="status">{what}…</p>;
}

export function ErrorNote({ error, retry }: { error: unknown; retry?: () => void }) {
  if (!error) return null;
  return (
    <div className="note error" role="alert">
      <span>{error instanceof Error ? error.message : "Something went wrong."}</span>
      {retry && <button type="button" className="small" onClick={retry}>Try again</button>}
    </div>
  );
}

export function Success({ children }: { children: ReactNode }) {
  return <div className="note success" role="status">{children}</div>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state empty">
      <strong>{title}</strong>
      {children && <p>{children}</p>}
    </div>
  );
}

export const DemoTag = () => <span className="tag demo" title="Synthetic demonstration data">DEMO</span>;
export const StatusTag = ({ status }: { status: string }) => (
  <span className={`tag status-${status}`}>{labels[status] ?? status}</span>
);
export const BandTag = ({ band }: { band: Band }) => (
  <span className={`tag band-${band}`}>{band[0].toUpperCase() + band.slice(1)}</span>
);

/** Lists every factor behind a score, so no number appears without its reasons. */
export function ScoreBreakdown({ components, scale }: { components: ScoreComponent[]; scale: 1 | 100 }) {
  return (
    <ul className="breakdown">
      {components.map((c) => (
        <li key={c.name}>
          <span className="factor">{c.name}</span>
          <span>{c.reason}</span>
          <span className="points">
            {c.value === null ? "not used" : `+${Math.round(c.contribution * (100 / scale))} of ${Math.round(c.weight * 100)}`}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function ReportCard({ report, children }: { report: Report; children?: ReactNode }) {
  return (
    <article className="card report-card">
      <div className="tags">
        <StatusTag status={report.status} />
        {report.is_demo && <DemoTag />}
        {report.source && <span className="tag">Imported</span>}
      </div>
      <h3><Link to={`/reports/${report.id}`}>#{report.id} {report.category.name}</Link></h3>
      <p className="clamp">{report.description}</p>
      <p className="meta">
        {placeOf(report)} · {formatDate(report.occurred_at)} · Severity {report.severity} · {report.reporter_label}
        {report.cluster_id && ` · Cluster ${report.cluster_id}`}
      </p>
      {children}
    </article>
  );
}

export function History({ events }: { events: StatusEvent[] }) {
  return (
    <ol className="history">
      {events.map((e, i) => (
        <li key={i}>
          <strong>{labels[e.to_status] ?? e.to_status}</strong>
          <span className="meta"> {formatDateTime(e.created_at)} · {e.actor}</span>
          {e.note && <p>{e.note}</p>}
        </li>
      ))}
    </ol>
  );
}

export function Pager({ page, pages, onChange }: { page: number; pages: number; onChange: (p: number) => void }) {
  if (pages <= 1) return null;
  return (
    <nav className="pager" aria-label="Pages">
      <button type="button" disabled={page <= 1} onClick={() => onChange(page - 1)}>Previous</button>
      <span>Page {page} of {pages}</span>
      <button type="button" disabled={page >= pages} onClick={() => onChange(page + 1)}>Next</button>
    </nav>
  );
}
