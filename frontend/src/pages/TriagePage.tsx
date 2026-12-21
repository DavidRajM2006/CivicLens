import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { BandTag, DemoTag, Empty, ErrorNote, formatDate, Loading, Pager, percent, ScoreBreakdown, StatusTag } from "../components/ui";

const PAGE_SIZE = 25;

export default function TriagePage() {
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get("page")) || 1);
  const [includeDemo, setIncludeDemo] = useState(true);
  const request = { include_demo: includeDemo, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE };
  const queue = useQuery({ queryKey: ["triage", request], queryFn: () => api.triage(request) });
  return (
    <>
      <h1>Triage</h1>
      <p className="lead">
        Open incidents, ordered by a configurable score for sorting work. It does not measure human harm, so use your own judgement.
      </p>
      <label className="check">
        <input type="checkbox" checked={includeDemo} onChange={(e) => { setIncludeDemo(e.target.checked); setParams({}); }} />
        Include DEMO data
      </label>
      <ErrorNote error={queue.error} retry={() => queue.refetch()} />
      {queue.isLoading && <Loading what="Loading incidents" />}
      {queue.data?.items.length === 0 && <Empty title="No open incidents" />}
      <div className="stack">
        {queue.data?.items.map((row) => (
          <article key={`${row.kind}-${row.id}`} className="card triage-row">
            <div className="priority">
              <BandTag band={row.priority.effective_band} />
              <span className="meta">{row.priority.override ? "Set by analyst" : `Score ${Math.round(row.priority.score)}`}</span>
            </div>
            <div>
              <h2><Link to={`/${row.kind}s/${row.id}`}>{row.title}</Link></h2>
              <div className="tags">
                <span className="tag">{row.kind === "cluster" ? "Cluster" : "Single report"}</span>
                <StatusTag status={row.status} />
                {row.is_demo && <DemoTag />}
              </div>
              <dl className="inline-facts">
                <div><dt>Category</dt><dd>{row.category}</dd></div>
                <div><dt>Area</dt><dd>{row.area ?? "Not given"}</dd></div>
                <div><dt>Severity</dt><dd>{row.severity} of 5</dd></div>
                <div><dt>First seen</dt><dd>{formatDate(row.first_occurred_at)}</dd></div>
                <div><dt>Reports</dt><dd>{row.report_count}</dd></div>
                <div><dt>Reporters</dt><dd>{row.independent_reporters}</dd></div>
                <div><dt>Nearby repeats</dt><dd>{row.recurrence}</dd></div>
                <div><dt>Best match score</dt><dd>{row.match_confidence === null ? "None" : percent(row.match_confidence)}</dd></div>
              </dl>
              <details><summary>Why this priority</summary><ScoreBreakdown components={row.priority.components} scale={100} /></details>
            </div>
          </article>
        ))}
      </div>
      <Pager page={page} pages={Math.ceil((queue.data?.total ?? 0) / PAGE_SIZE)} onChange={(p) => setParams({ page: String(p) })} />
    </>
  );
}
