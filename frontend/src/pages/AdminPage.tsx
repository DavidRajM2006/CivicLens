import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { AppSettings, Role } from "../api/types";
import { DemoTag, Empty, ErrorNote, formatDateTime, Loading, Success } from "../components/ui";
import { useAuth } from "../hooks/useAuth";

function Users() {
  const { user: me } = useAuth();
  const client = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: api.users });
  const update = useMutation({
    mutationFn: ({ id, ...body }: { id: number; role?: Role; is_active?: boolean }) => api.updateUser(id, body),
    onSettled: () => client.invalidateQueries({ queryKey: ["users"] }),
  });
  if (users.isLoading) return <Loading />;
  return (
    <>
      <ErrorNote error={update.error ?? users.error} />
      <div className="scroll" tabIndex={0} role="region" aria-label="Users">
        <table>
          <thead><tr><th scope="col">User</th><th scope="col">Email</th><th scope="col">Role</th><th scope="col">Access</th></tr></thead>
          <tbody>
            {users.data?.map((u) => (
              <tr key={u.id}>
                <th scope="row">{u.display_name} {u.is_demo && <DemoTag />}</th>
                <td>{u.email}</td>
                <td>
                  <select aria-label={`Role for ${u.display_name}`} value={u.role} disabled={update.isPending || u.id === me?.id}
                    onChange={(e) => update.mutate({ id: u.id, role: e.target.value as Role })}>
                    <option value="citizen">Citizen</option><option value="analyst">Analyst</option><option value="admin">Admin</option>
                  </select>
                </td>
                <td>
                  <button type="button" className="small" disabled={update.isPending || u.id === me?.id}
                    aria-label={`${u.is_active ? "Deactivate" : "Activate"} ${u.display_name}`}
                    onClick={() => update.mutate({ id: u.id, is_active: !u.is_active })}>{u.is_active ? "Deactivate" : "Activate"}</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Categories() {
  const client = useQueryClient();
  const list = useQuery({ queryKey: ["categories", "all"], queryFn: () => api.categories(true) });
  const refresh = () => client.invalidateQueries({ queryKey: ["categories"] });
  const toggle = useMutation({
    mutationFn: ({ id, is_active }: { id: number; is_active: boolean }) => api.updateCategory(id, { is_active }),
    onSuccess: refresh,
  });
  const create = useMutation({ mutationFn: api.createCategory, onSuccess: refresh });
  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const name = String(data.get("name")).trim();
    create.mutate({
      name,
      slug: name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""),
      asset_type: String(data.get("asset_type")).trim(),
      compat_group: String(data.get("compat_group")).trim() || null,
      default_severity: Number(data.get("default_severity")),
    }, { onSuccess: () => form.reset() });
  };
  if (list.isLoading) return <Loading />;
  return (
    <>
      <ErrorNote error={list.error ?? toggle.error} />
      <div className="scroll" tabIndex={0} role="region" aria-label="Categories">
        <table>
          <thead><tr><th scope="col">Category</th><th scope="col">Asset type</th><th scope="col">Matching group</th>
            <th scope="col" className="num">Default severity</th><th scope="col">Use</th></tr></thead>
          <tbody>
            {list.data?.map((c) => (
              <tr key={c.id}>
                <th scope="row">{c.name}</th><td>{c.asset_type}</td><td>{c.compat_group ?? "None"}</td><td className="num">{c.default_severity}</td>
                <td><button type="button" className="small" disabled={toggle.isPending} aria-label={`${c.is_active ? "Retire" : "Restore"} ${c.name}`}
                  onClick={() => toggle.mutate({ id: c.id, is_active: !c.is_active })}>{c.is_active ? "Retire" : "Restore"}</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <form className="card form narrow" onSubmit={onSubmit}>
        <h2>Add a category</h2>
        <label>Name<input name="name" required maxLength={50} pattern=".*[A-Za-z0-9].*" /></label>
        <label>Asset type<input name="asset_type" required maxLength={50} /></label>
        <label>
          Matching group (optional)
          <input name="compat_group" maxLength={50} pattern="[a-z0-9]+(-[a-z0-9]+)*" />
          <small>Lowercase, such as water-drainage. Categories in one group can match each other.</small>
        </label>
        <label>Default severity<input name="default_severity" type="number" min={1} max={5} defaultValue={3} required /></label>
        <ErrorNote error={create.error} />
        {create.isSuccess && <Success>Category added.</Success>}
        <button className="primary" disabled={create.isPending}>Add category</button>
      </form>
    </>
  );
}

const SETTING_LABELS: Record<string, string> = {
  max_distance_m: "Maximum distance (metres)",
  max_time_days: "Maximum time apart (days)",
  weight_text: "Weight: text",
  weight_distance: "Weight: distance",
  weight_time: "Weight: time",
  weight_category: "Weight: category",
  suggest_threshold: "Lowest score to suggest",
  same_incident_threshold: "Lowest score for “likely the same incident”",
  weight_severity: "Weight: severity",
  weight_age: "Weight: age",
  weight_reporters: "Weight: independent reporters",
  weight_recurrence: "Weight: recurrence",
  age_cap_days: "Age that scores the maximum (days)",
  reporters_cap: "Reporters that score the maximum",
  recurrence_cap: "Repeats that score the maximum",
  recurrence_radius_m: "Recurrence radius (metres)",
  recurrence_window_days: "Recurrence window (days)",
};

function SettingsForm({ group, title, values }: { group: keyof AppSettings; title: string; values: Record<string, number> }) {
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (body: Record<string, number>) => api.saveSettings(group, body),
    onSuccess: () => client.invalidateQueries(),
  });
  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    save.mutate(Object.fromEntries(Object.keys(values).map((k) => [k, Number(form.get(k))])));
  };
  return (
    <form className="card form" onSubmit={onSubmit}>
      <h2>{title}</h2>
      {Object.entries(values).map(([key, value]) => (
        <label key={key}>{SETTING_LABELS[key] ?? key}
          <input name={key} type="number" step="any" min={0} defaultValue={value} required /></label>
      ))}
      <ErrorNote error={save.error} />
      {save.isSuccess && (
        <Success>Settings saved.{group === "matching" && <> Use “Scan again” on the <Link to="/review">Duplicates</Link> page to re-score pending pairs.</>}</Success>
      )}
      <button className="primary" disabled={save.isPending}>Save</button>
    </form>
  );
}

function Settings() {
  const settings = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  if (settings.isLoading) return <Loading />;
  if (!settings.data) return <ErrorNote error={settings.error} retry={() => settings.refetch()} />;
  return (
    <>
      <p className="meta">Weights are relative: each is divided by the total.</p>
      <div className="pair">
        <SettingsForm group="matching" title="Duplicate matching" values={settings.data.matching} />
        <SettingsForm group="priority" title="Priority score" values={settings.data.priority} />
      </div>
    </>
  );
}

function Audit() {
  const [limit, setLimit] = useState(50);
  const [action, setAction] = useState("");
  const log = useQuery({ queryKey: ["audit", action, limit], queryFn: () => api.audit({ action, limit }) });
  return (
    <>
      <div className="filters">
        <label>Show
          <select value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="">Everything</option><option value="suggestion">Duplicate decisions</option><option value="cluster">Clusters</option>
            <option value="report">Reports</option><option value="user">Users</option><option value="settings">Settings</option>
            <option value="category">Categories</option><option value="import">Imports</option>
          </select>
        </label>
      </div>
      <ErrorNote error={log.error} retry={() => log.refetch()} />
      {log.isLoading && <Loading />}
      {log.data?.length === 0 && <Empty title="No entries" />}
      {!!log.data?.length && (
        <div className="scroll" tabIndex={0} role="region" aria-label="Audit log">
          <table>
            <thead><tr><th scope="col">Time</th><th scope="col">Who</th><th scope="col">Action</th><th scope="col">Record</th><th scope="col">Details</th></tr></thead>
            <tbody>
              {log.data.map((e) => (
                <tr key={e.id}>
                  <td>{formatDateTime(e.created_at)}</td><td>{e.actor}</td><td>{e.action}</td><td>{e.entity_type} {e.entity_id}</td>
                  <td><code>{Object.keys(e.details).length ? JSON.stringify(e.details) : ""}</code></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {log.data?.length === limit && limit < 200 && <button type="button" onClick={() => setLimit(200)}>Show up to 200</button>}
    </>
  );
}

const TABS = { Users, Categories, Settings, "Audit log": Audit };

export default function AdminPage() {
  const [tab, setTab] = useState<keyof typeof TABS>("Users");
  const Panel = TABS[tab];
  return (
    <>
      <h1>Admin</h1>
      <div className="segmented" role="group" aria-label="Section">
        {(Object.keys(TABS) as (keyof typeof TABS)[]).map((t) => (
          <button key={t} type="button" aria-pressed={t === tab} onClick={() => setTab(t)}>{t}</button>
        ))}
      </div>
      <Panel />
    </>
  );
}
