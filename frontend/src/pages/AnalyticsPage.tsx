import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Tally } from "../api/types";
import { Empty, ErrorNote, formatDate, Loading } from "../components/ui";

/** A table whose incident column doubles as a bar, so every value is readable as text. */
function BarTable({ title, rows, label }: { title: string; rows: Tally[]; label: string }) {
  const max = Math.max(1, ...rows.map((r) => r.incidents));
  return (
    <section className="card">
      <h2>{title}</h2>
      <table className="bars">
        <thead><tr><th scope="col">{label}</th><th scope="col">Incidents</th><th scope="col" className="num">Reports</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.label} title={`${r.label}: ${r.incidents} incidents from ${r.reports} reports`}>
              <th scope="row">{r.label}</th>
              <td><div className="bar-cell"><span className="bar" style={{ width: `${(r.incidents / max) * 80}%` }} />{r.incidents}</div></td>
              <td className="num">{r.reports}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

const monthName = (month: string) =>
  new Date(`${month}-01T00:00:00Z`).toLocaleDateString(undefined, { month: "short", year: "numeric", timeZone: "UTC" });

export default function AnalyticsPage() {
  const [days, setDays] = useState(180);
  const [includeDemo, setIncludeDemo] = useState(true);
  const query = useQuery({
    queryKey: ["analytics", days, includeDemo],
    queryFn: () => api.analytics({ days, include_demo: includeDemo }),
  });
  const data = query.data;
  const t = data?.totals;
  return (
    <>
      <h1>Recurring problems</h1>
      <p className="lead">An incident is one cluster, or one report that is not grouped. Duplicates in a cluster do not count as recurrence.</p>
      <div className="filters">
        <label>
          Period
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option>
            <option value={180}>Last 180 days</option>
            <option value={365}>Last year</option>
            <option value={3650}>Last 10 years</option>
          </select>
        </label>
        <label className="check"><input type="checkbox" checked={includeDemo} onChange={(e) => setIncludeDemo(e.target.checked)} />Include DEMO data</label>
      </div>
      <ErrorNote error={query.error} retry={() => query.refetch()} />
      {query.isLoading && <Loading what="Loading analytics" />}
      {t && t.reports === 0 && <Empty title="No reports in this period">Choose a longer period or <Link to="/submit">add a report</Link>.</Empty>}
      {data && t && t.reports > 0 && (
        <>
          {t.demo_reports > 0 && (
            <div className="note">{t.demo_reports} of {t.reports} reports are synthetic DEMO data. These figures do not describe a real place.</div>
          )}
          {t.undecided_incidents > 0 && (
            <div className="note">
              {t.undecided_incidents} incidents may be duplicates of each other. Incident counts can be too high until they are{" "}
              <Link to="/review">reviewed</Link>.
            </div>
          )}
          <dl className="tiles">
            <div><dt>Open incidents</dt><dd>{t.open_incidents}</dd><small>of {t.incidents} incidents</small></div>
            <div><dt>Unresolved and recurring</dt><dd>{t.unresolved_recurring}</dd><small>open, with a separate incident nearby</small></div>
            <div><dt>Duplicates consolidated</dt><dd>{t.duplicates_consolidated}</dd><small>from {t.reports} reports</small></div>
            <div>
              <dt>Median time to triage</dt>
              <dd>{t.median_hours_to_triage === null ? "None yet" : `${t.median_hours_to_triage} h`}</dd>
              <small>{t.triaged_reports} of {t.triage_eligible_reports} reports triaged; imports excluded</small>
            </div>
          </dl>
          <section className="card">
            <h2>Areas with repeated problems</h2>
            {data.recurring.length === 0 ? <p className="meta">No area has two or more incidents of one category in this period.</p> : (
              <div className="scroll" tabIndex={0} role="region" aria-label="Areas with repeated problems">
                <table>
                  <thead><tr><th scope="col">Area</th><th scope="col">Category</th><th scope="col">Asset type</th>
                    <th scope="col" className="num">Incidents</th><th scope="col" className="num">Still open</th>
                    <th scope="col" className="num">Reports</th><th scope="col">Last seen</th></tr></thead>
                  <tbody>
                    {data.recurring.map((g) => (
                      <tr key={`${g.area}-${g.category}`}>
                        <th scope="row"><Link to={`/reports?area=${encodeURIComponent(g.area)}`}>{g.area}</Link></th>
                        <td>{g.category}</td><td>{g.asset_type}</td><td className="num">{g.incidents}</td>
                        <td className="num">{g.open_incidents}</td><td className="num">{g.reports}</td><td>{formatDate(g.last_seen)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
          <div className="pair">
            <BarTable title="By category" label="Category" rows={data.by_category} />
            <BarTable title="By area" label="Area" rows={data.by_area} />
            <BarTable title="By asset type" label="Asset type" rows={data.by_asset_type} />
            <section className="card">
              <h2>New incidents by month</h2>
              <table className="bars">
                <thead><tr><th scope="col">Month</th><th scope="col">Incidents</th></tr></thead>
                <tbody>
                  {data.by_month.map((m) => {
                    const max = Math.max(1, ...data.by_month.map((x) => x.incidents));
                    return (
                      <tr key={m.month} title={`${monthName(m.month)}: ${m.incidents} incidents`}>
                        <th scope="row">{monthName(m.month)}</th>
                        <td><div className="bar-cell">{m.incidents > 0 && <span className="bar" style={{ width: `${(m.incidents / max) * 80}%` }} />}{m.incidents}</div></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <p className="meta">The first and current months may be partial.</p>
            </section>
          </div>
        </>
      )}
    </>
  );
}
