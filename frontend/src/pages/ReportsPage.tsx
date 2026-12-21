import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { type FormEvent, lazy, Suspense } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { Empty, ErrorNote, labels, Loading, Pager, ReportCard } from "../components/ui";
import { useAuth } from "../hooks/useAuth";

const ReportMap = lazy(() => import("../components/ReportMap"));
const PAGE_SIZE = 20;
const MAP_LIMIT = 500;
const FILTERS = ["q", "category_id", "status", "area", "date_from", "date_to", "min_severity", "clustered"];

export default function ReportsPage() {
  const { isStaff } = useAuth();
  // Filters live in the URL, so a view can be bookmarked and survives Back.
  const [params, setParams] = useSearchParams();
  const view = params.get("view") === "map" ? "map" : "list";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const get = (name: string) => params.get(name) ?? "";
  const filtered = FILTERS.some((f) => params.get(f));

  const categories = useQuery({ queryKey: ["categories"], queryFn: () => api.categories() });
  const request = {
    ...Object.fromEntries(FILTERS.map((f) => [f, get(f) || undefined])),
    date_from: get("date_from") ? new Date(`${get("date_from")}T00:00:00`).toISOString() : undefined,
    date_to: get("date_to") ? new Date(`${get("date_to")}T23:59:59.999`).toISOString() : undefined,
    ...(view === "map" ? { has_coordinates: true, page_size: MAP_LIMIT } : { page, page_size: PAGE_SIZE }),
  };
  const reports = useQuery({
    queryKey: ["reports", request],
    queryFn: () => api.reports(request),
    placeholderData: keepPreviousData,
  });

  const change = (updates: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(updates)) value ? next.set(key, value) : next.delete(key);
    setParams(next);
  };
  const onFilter = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    change({ ...Object.fromEntries(FILTERS.map((f) => [f, String(form.get(f) ?? "").trim()])), page: "" });
  };
  const data = reports.data;

  return (
    <>
      <div className="title-row">
        <h1>{isStaff ? "Reports" : "My reports"}</h1>
        <div className="segmented" role="group" aria-label="View">
          <button type="button" aria-pressed={view === "list"} onClick={() => change({ view: "" })}>List</button>
          <button type="button" aria-pressed={view === "map"} onClick={() => change({ view: "map" })}>Map</button>
        </div>
      </div>
      <form className="filters" onSubmit={onFilter} key={params.toString()}>
        <label>Search<input name="q" type="search" defaultValue={get("q")} maxLength={100} /></label>
        <label>
          Category
          <select name="category_id" defaultValue={get("category_id")} key={categories.data ? "ready" : "loading"}>
            <option value="">All</option>
            {categories.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
        <label>
          Status
          <select name="status" defaultValue={get("status")}>
            <option value="">All</option>
            {["new", "under_review", "in_progress", "resolved"].map((s) => <option key={s} value={s}>{labels[s]}</option>)}
          </select>
        </label>
        <label>Area<input name="area" defaultValue={get("area")} maxLength={100} /></label>
        <label>From<input name="date_from" type="date" defaultValue={get("date_from")} /></label>
        <label>To<input name="date_to" type="date" defaultValue={get("date_to")} /></label>
        {isStaff && (
          <>
            <label>
              Severity
              <select name="min_severity" defaultValue={get("min_severity")}>
                <option value="">Any</option>
                {[2, 3, 4, 5].map((n) => <option key={n} value={n}>{n === 5 ? "5" : `${n} or more`}</option>)}
              </select>
            </label>
            <label>
              Grouping
              <select name="clustered" defaultValue={get("clustered")}>
                <option value="">All</option>
                <option value="true">In a cluster</option>
                <option value="false">Not in a cluster</option>
              </select>
            </label>
          </>
        )}
        <div className="actions">
          <button className="primary">Apply</button>
          {filtered && <button type="button" onClick={() => setParams(view === "map" ? { view } : {})}>Clear</button>}
        </div>
      </form>

      <ErrorNote error={reports.error} retry={() => reports.refetch()} />
      {reports.isLoading && <Loading what="Loading reports" />}
      {data?.total === 0 && (
        filtered || view === "map"
          ? <Empty title="No reports match">{view === "map" ? "Only reports with a map point appear here." : "Try fewer filters."}</Empty>
          : <Empty title="No reports yet"><Link to="/submit">Make the first report</Link></Empty>
      )}
      {data && data.total > 0 && (
        <>
          <p className="meta" role="status">
            {data.total} report{data.total === 1 ? "" : "s"}{view === "map" && " with a map point"}
            {view === "map" && data.total > MAP_LIMIT && `. Showing the newest ${MAP_LIMIT}; use filters to narrow`}
          </p>
          {view === "map" ? (
            <Suspense fallback={<Loading what="Loading map" />}><ReportMap reports={data.items} /></Suspense>
          ) : (
            <>
              <div className="grid">{data.items.map((r) => <ReportCard key={r.id} report={r} />)}</div>
              <Pager page={page} pages={Math.ceil(data.total / PAGE_SIZE)} onChange={(p) => change({ page: String(p) })} />
            </>
          )}
        </>
      )}
    </>
  );
}
