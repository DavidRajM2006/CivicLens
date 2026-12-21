import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { Decision, Suggestion, SuggestionStatus } from "../api/types";
import { Empty, ErrorNote, labels, Loading, Pager, percent, ReportCard, ScoreBreakdown, Success } from "../components/ui";

const PAGE_SIZE = 10;
const TABS: SuggestionStatus[] = ["pending", "same_incident", "related", "rejected"];

function SuggestionCard({ item, onDone }: { item: Suggestion; onDone: (message: string, clusterId?: number | null) => void }) {
  const client = useQueryClient();
  const [note, setNote] = useState("");
  const refresh = () => client.invalidateQueries();
  const pair = `Reports #${item.report_a.id} and #${item.report_b.id}`;
  const decide = useMutation({
    mutationFn: (decision: Decision) => api.decide(item.id, decision, note.trim()),
    onSuccess: (result) => {
      onDone(`${pair}: ${labels[result.status].toLowerCase()}.`, result.cluster_id);
      return refresh();
    },
  });
  const reopen = useMutation({
    mutationFn: () => api.reopenSuggestion(item.id),
    onSuccess: () => { onDone(`${pair}: back in the pending list.`); return refresh(); },
  });
  const busy = decide.isPending || reopen.isPending;
  return (
    <section className="card suggestion" aria-label={pair}>
      <div className="title-row">
        <h2>Match score {percent(item.score)}</h2>
        <span className="meta">
          {item.status === "pending"
            ? `Suggestion: ${item.hint === "same_incident" ? "likely the same incident" : "possibly related"}`
            : `Decision: ${labels[item.status]}`}
        </span>
      </div>
      <div className="pair"><ReportCard report={item.report_a} /><ReportCard report={item.report_b} /></div>
      <details open={item.status === "pending"}>
        <summary>Why these were matched</summary>
        <ScoreBreakdown components={item.components} scale={1} />
        <p className="meta">Text method: {item.provider}. The score ranks pairs for review; it is not a probability.</p>
      </details>
      <ErrorNote error={decide.error ?? reopen.error} />
      {item.status === "pending" ? (
        <>
          <label className="inline-note">Note (optional)<input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} /></label>
          <div className="actions">
            <button type="button" className="primary" disabled={busy} onClick={() => decide.mutate("same_incident")}>Same incident</button>
            <button type="button" disabled={busy} onClick={() => decide.mutate("related")}>Related problem</button>
            <button type="button" disabled={busy} onClick={() => decide.mutate("rejected")}>Not a match</button>
          </div>
        </>
      ) : (
        <div className="actions">
          <button type="button" disabled={busy} onClick={() => reopen.mutate()}>Reopen decision</button>
          {item.status === "same_incident" && <span className="meta">Reopening does not remove reports from their cluster.</span>}
        </div>
      )}
    </section>
  );
}

export default function ReviewPage() {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const status = (TABS.find((t) => t === params.get("status")) ?? "pending") as SuggestionStatus;
  const page = Math.max(1, Number(params.get("page")) || 1);
  const [done, setDone] = useState<{ message: string; clusterId?: number | null } | null>(null);
  const request = { status, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE };
  const list = useQuery({ queryKey: ["suggestions", request], queryFn: () => api.suggestions(request) });
  const rescan = useMutation({
    mutationFn: api.rescan,
    onSuccess: (r) => {
      setDone({ message: `Scanned ${r.reports_scanned} reports. ${r.pending_suggestions} suggestions are waiting.` });
      return client.invalidateQueries({ queryKey: ["suggestions"] });
    },
  });
  const pages = Math.max(1, Math.ceil((list.data?.total ?? 0) / PAGE_SIZE));
  return (
    <>
      <div className="title-row">
        <h1>Possible duplicates</h1>
        <button type="button" disabled={rescan.isPending} onClick={() => rescan.mutate()}>{rescan.isPending ? "Scanning…" : "Scan again"}</button>
      </div>
      <p className="lead">
        “Same incident” groups the reports. “Related problem” links two separate incidents. Original reports are always kept.
      </p>
      <div className="segmented" role="group" aria-label="Decision">
        {TABS.map((t) => (
          <button key={t} type="button" aria-pressed={t === status} onClick={() => { setDone(null); setParams({ status: t }); }}>{labels[t]}</button>
        ))}
      </div>
      {done && <Success>{done.message} {done.clusterId && <Link to={`/clusters/${done.clusterId}`}>Open cluster {done.clusterId}</Link>}</Success>}
      <ErrorNote error={rescan.error ?? list.error} retry={list.error ? () => list.refetch() : undefined} />
      {list.isLoading && <Loading what="Loading suggestions" />}
      {list.data?.items.length === 0 && (
        page > 1
          ? <Empty title="This page is now empty"><button type="button" onClick={() => setParams({ status })}>Back to the first page</button></Empty>
          : <Empty title={status === "pending" ? "Nothing to review" : "No decisions of this kind yet"}>
              {status === "pending" && "New suggestions appear when a report resembles an earlier one."}
            </Empty>
      )}
      {list.data?.items.map((s) => (
        <SuggestionCard key={`${s.id}-${s.status}`} item={s} onDone={(message, clusterId) => setDone({ message, clusterId })} />
      ))}
      <Pager page={page} pages={pages} onChange={(p) => setParams({ status, page: String(p) })} />
    </>
  );
}
