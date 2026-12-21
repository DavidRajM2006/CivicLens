import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type ClusterChange } from "../api/client";
import type { ClusterDetail, ClusterStatus } from "../api/types";
import {
  BandTag, DemoTag, ErrorNote, formatDateTime, History, labels, Loading, ReportCard, ScoreBreakdown, StatusTag, Success,
} from "../components/ui";

export default function ClusterPage() {
  const id = Number(useParams().id);
  const client = useQueryClient();
  const query = useQuery({ queryKey: ["cluster", id], queryFn: () => api.cluster(id) });
  const saved = (cluster: ClusterDetail) => {
    client.setQueryData(["cluster", id], cluster);
    return client.invalidateQueries();
  };
  const update = useMutation({ mutationFn: (body: ClusterChange) => api.updateCluster(id, body), onSuccess: saved });
  const membership = useMutation({
    mutationFn: ({ action, target }: { action: "add" | "remove" | "merge"; target: number }) =>
      ({ add: api.addMember, remove: api.removeMember, merge: api.mergeCluster })[action](id, target),
    onSuccess: saved,
  });

  if (query.isLoading) return <Loading what="Loading cluster" />;
  if (!query.data) return <ErrorNote error={query.error} retry={() => query.refetch()} />;
  const c = query.data;
  const locked = c.merged_into_id !== null || c.status === "resolved";

  const onStatus = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    update.mutate({
      status: form.get("status") as ClusterStatus,
      note: String(form.get("note")).trim() || undefined,
      apply_to_reports: form.get("apply") === "on",
    });
  };
  const onDetails = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    update.mutate({ title: String(form.get("title")).trim(), priority_override: String(form.get("priority")) || null });
  };
  const onTarget = (action: "add" | "merge") => (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    const target = Number(new FormData(form).get("target"));
    if (action === "merge" && !window.confirm(`Move every report from cluster ${target} into this one?`)) return;
    membership.mutate({ action, target }, { onSuccess: () => form.reset() });
  };

  return (
    <>
      <div className="tags">
        <StatusTag status={c.status} />
        {c.priority && <BandTag band={c.priority.effective_band} />}
        {c.is_demo && <DemoTag />}
      </div>
      <h1>{c.title}</h1>
      <p className="meta">Cluster {c.id} · {c.category.name} · Created {formatDateTime(c.created_at)}</p>
      {c.merged_into_id && (
        <div className="note">This cluster was merged into <Link to={`/clusters/${c.merged_into_id}`}>cluster {c.merged_into_id}</Link>. It is kept as a record.</div>
      )}
      <div className="columns">
        <div>
          <section>
            <h2>Original reports ({c.reports.length})</h2>
            <ErrorNote error={membership.error} />
            {c.reports.length === 0 && <p className="meta">No reports are in this cluster now.</p>}
            <div className="stack">
              {c.reports.map((r) => (
                <ReportCard key={r.id} report={r}>
                  {!locked && (
                    <button type="button" className="small" disabled={membership.isPending}
                      aria-label={`Remove report ${r.id} from this cluster`}
                      onClick={() => membership.mutate({ action: "remove", target: r.id })}>Remove from cluster</button>
                  )}
                </ReportCard>
              ))}
            </div>
          </section>
          {locked ? (!c.merged_into_id && <p className="meta">Reopen this cluster to change its reports.</p>) : (
            <div className="pair">
              <form className="card form" onSubmit={onTarget("add")}>
                <label>Add report number<input name="target" type="number" min={1} required /></label>
                <button disabled={membership.isPending}>Add report</button>
              </form>
              <form className="card form" onSubmit={onTarget("merge")}>
                <label>Merge in cluster number<input name="target" type="number" min={1} required /></label>
                <button disabled={membership.isPending}>Merge clusters</button>
              </form>
            </div>
          )}
          <section className="card">
            <h2>Audit log</h2>
            <ul className="audit">
              {c.audit.map((a) => (
                <li key={a.id}>
                  <strong>{a.action.replace(/[._]/g, " ")}</strong>
                  <span className="meta"> {formatDateTime(a.created_at)} · {a.actor}</span>
                  {typeof a.details.to_status === "string" && <span> · {labels[a.details.to_status]}</span>}
                  {typeof a.details.report_id === "number" && <span> · Report #{a.details.report_id}</span>}
                </li>
              ))}
            </ul>
          </section>
        </div>
        <div>
          {!c.merged_into_id && (
            <form className="card form" onSubmit={onStatus} key={`s-${c.status}-${c.history.length}`}>
              <h2>Status</h2>
              <label>
                Status
                <select name="status" defaultValue={c.status}>
                  {["open", "investigating", "resolved"].map((s) => <option key={s} value={s}>{labels[s]}</option>)}
                </select>
              </label>
              <label>Note<textarea name="note" rows={2} maxLength={1000} /><small>Required to resolve or reopen. If you also update the reports, reporters can read it.</small></label>
              <label className="check"><input type="checkbox" name="apply" /> Also update the status of every report here</label>
              <ErrorNote error={update.error} />
              {update.isSuccess && <Success>Changes saved.</Success>}
              <button className="primary" disabled={update.isPending}>Save status</button>
            </form>
          )}
          {c.priority && (
            <section className="card">
              <h2>Priority score {Math.round(c.priority.score)}</h2>
              <ScoreBreakdown components={c.priority.components} scale={100} />
              <p className="meta">A configurable sorting aid, not a measure of human harm.</p>
            </section>
          )}
          {!c.merged_into_id && (
            <form className="card form" onSubmit={onDetails} key={`d-${c.title}-${c.priority_override}`}>
              <h2>Details</h2>
              <label>Title<input name="title" defaultValue={c.title} required minLength={3} maxLength={160} /></label>
              <label>
                Priority
                <select name="priority" defaultValue={c.priority_override ?? ""}>
                  <option value="">Use score</option>
                  {["low", "medium", "high", "urgent"].map((b) => <option key={b} value={b}>{b[0].toUpperCase() + b.slice(1)}</option>)}
                </select>
              </label>
              <button disabled={update.isPending}>Save details</button>
            </form>
          )}
          <section className="card"><h2>Status history</h2><History events={c.history} /></section>
        </div>
      </div>
    </>
  );
}
