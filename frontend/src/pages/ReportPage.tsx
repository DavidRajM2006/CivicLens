import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import {
  DemoTag, ErrorNote, formatDateTime, History, labels, Loading, placeOf, ReportCard, StatusTag, Success,
} from "../components/ui";
import { useAuth } from "../hooks/useAuth";

export default function ReportPage() {
  const id = Number(useParams().id);
  const { isStaff } = useAuth();
  const client = useQueryClient();
  const navigate = useNavigate();
  const report = useQuery({ queryKey: ["report", id], queryFn: () => api.report(id) });
  const update = useMutation({
    mutationFn: (body: { status?: string; severity?: number; note?: string }) => api.updateReport(id, body),
    onSuccess: () => client.invalidateQueries(),
  });
  const group = useMutation({
    mutationFn: () => api.createCluster([id]),
    onSuccess: (cluster) => { client.invalidateQueries(); navigate(`/clusters/${cluster.id}`); },
  });

  if (report.isLoading) return <Loading what="Loading report" />;
  if (!report.data) return <ErrorNote error={report.error} retry={() => report.refetch()} />;
  const r = report.data;
  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    update.mutate({
      status: String(form.get("status")),
      severity: Number(form.get("severity")),
      note: String(form.get("note")).trim() || undefined,
    });
  };

  return (
    <>
      <div className="tags"><StatusTag status={r.status} />{r.is_demo && <DemoTag />}</div>
      <h1>#{r.id} {r.category.name}</h1>
      <div className="columns">
        <div>
          <section className="card">
            <h2>Original report</h2>
            <p className="prose">{r.description}</p>
            <dl className="facts">
              <dt>Location</dt><dd>{placeOf(r)}</dd>
              {r.latitude !== null && <><dt>Map point</dt><dd>{r.latitude.toFixed(5)}, {r.longitude!.toFixed(5)}</dd></>}
              <dt>Seen</dt><dd>{formatDateTime(r.occurred_at)}</dd>
              <dt>Reported</dt><dd>{formatDateTime(r.created_at)}</dd>
              <dt>Reporter</dt><dd>{r.reporter_label}</dd>
              <dt>Severity</dt><dd>{r.severity} of 5</dd>
            </dl>
            {r.image_ids.length > 0 && (
              <div className="photos">
                {r.image_ids.map((image, i) => (
                  <a key={image} href={`/api/reports/${r.id}/images/${image}`}>
                    <img src={`/api/reports/${r.id}/images/${image}`} alt={`Attached to report ${r.id}, ${i + 1} of ${r.image_ids.length}`} />
                  </a>
                ))}
              </div>
            )}
          </section>
          {r.import_info && (
            <section className="card">
              <h2>Imported record</h2>
              <dl className="facts">
                <dt>Source</dt>
                <dd>{r.import_info.source_url?.startsWith("https://")
                  ? <a href={r.import_info.source_url} rel="noreferrer">{r.import_info.source}</a> : r.import_info.source}</dd>
                <dt>Imported</dt><dd>{formatDateTime(r.import_info.created_at)}</dd>
                <dt>Licence</dt><dd>{r.import_info.licence}</dd>
                {r.import_info.attribution && <><dt>Attribution</dt><dd>{r.import_info.attribution}</dd></>}
              </dl>
            </section>
          )}
          {r.related.length > 0 && (
            <section>
              <h2>Related problems</h2>
              <p className="meta">An analyst linked these as the same kind of problem, but not the same incident.</p>
              <div className="grid">{r.related.map((x) => <ReportCard key={x.id} report={x} />)}</div>
            </section>
          )}
        </div>
        <div>
          <section className="card">
            <h2>Incident</h2>
            {r.incident ? (
              <p>
                Grouped with reports of the same incident: {isStaff
                  ? <Link to={`/clusters/${r.incident.id}`}>{r.incident.title}</Link> : r.incident.title}
                {" "}<StatusTag status={r.incident.status} />
              </p>
            ) : (
              <>
                <p>Not grouped with other reports.</p>
                {isStaff && (
                  <button type="button" disabled={group.isPending} onClick={() => group.mutate()}>Start a cluster from this report</button>
                )}
                <ErrorNote error={group.error} />
              </>
            )}
          </section>
          <section className="card"><h2>Status history</h2><History events={r.history} /></section>
          {isStaff && (
            <form className="card form" onSubmit={onSubmit} key={`${r.status}-${r.severity}-${r.history.length}`}>
              <h2>Update report</h2>
              <label>
                Status
                <select name="status" defaultValue={r.status}>
                  {["new", "under_review", "in_progress", "resolved"].map((s) => <option key={s} value={s}>{labels[s]}</option>)}
                </select>
              </label>
              <label>
                Severity
                <select name="severity" defaultValue={r.severity}>
                  {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}{n === 1 ? " (minor)" : n === 5 ? " (dangerous)" : ""}</option>)}
                </select>
              </label>
              <label>Note<textarea name="note" rows={2} maxLength={1000} /><small>With a status change, the reporter can read this.</small></label>
              <ErrorNote error={update.error} />
              {update.isSuccess && <Success>Changes saved.</Success>}
              <button className="primary" disabled={update.isPending}>{update.isPending ? "Saving…" : "Save changes"}</button>
            </form>
          )}
        </div>
      </div>
    </>
  );
}
