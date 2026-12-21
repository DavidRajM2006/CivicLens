import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { BandTag, DemoTag, Empty, ErrorNote, formatDate, labels, Loading, Pager, StatusTag } from "../components/ui";

const TABS = ["", "open", "investigating", "resolved"];
const PAGE_SIZE = 30;

export default function ClustersPage() {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const page = Math.max(1, Number(params.get("page")) || 1);
  // One extra row tells us whether another page exists.
  const request = { status, limit: PAGE_SIZE + 1, offset: (page - 1) * PAGE_SIZE };
  const list = useQuery({ queryKey: ["clusters", request], queryFn: () => api.clusters(request) });
  const more = (list.data?.length ?? 0) > PAGE_SIZE;
  return (
    <>
      <h1>Incident clusters</h1>
      <p className="lead">Each cluster groups reports that an analyst confirmed as the same incident.</p>
      <div className="segmented" role="group" aria-label="Status">
        {TABS.map((t) => (
          <button key={t} type="button" aria-pressed={t === status} onClick={() => setParams(t ? { status: t } : {})}>{t ? labels[t] : "All"}</button>
        ))}
      </div>
      <ErrorNote error={list.error} retry={() => list.refetch()} />
      {list.isLoading && <Loading what="Loading clusters" />}
      {list.data?.length === 0 && (
        <Empty title="No clusters here">Confirm a suggestion on the <Link to="/review">Duplicates</Link> page to create one.</Empty>
      )}
      <div className="grid">
        {list.data?.slice(0, PAGE_SIZE).map((c) => (
          <article key={c.id} className="card">
            <div className="tags">
              <StatusTag status={c.status} />
              {c.priority_override && <BandTag band={c.priority_override} />}
              {c.is_demo && <DemoTag />}
            </div>
            <h2><Link to={`/clusters/${c.id}`}>{c.title}</Link></h2>
            <p className="meta">Cluster {c.id} · {c.report_count} report{c.report_count === 1 ? "" : "s"} · Created {formatDate(c.created_at)}</p>
          </article>
        ))}
      </div>
      <Pager page={page} pages={more ? page + 1 : page} onChange={(p) => setParams({ ...(status && { status }), page: String(p) })} />
    </>
  );
}
