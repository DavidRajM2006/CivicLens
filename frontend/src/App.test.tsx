import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";

type Reply = { status?: number; body?: unknown };
type Handler = Reply | ((init: RequestInit, url: string) => Reply);
let routes: Record<string, Handler>;
let calls: { key: string; url: string; body: unknown }[];

const category = { id: 1, slug: "pothole", name: "Pothole", asset_type: "Road", compat_group: null, default_severity: 3, is_active: true };
const report = (id: number, extra = {}) => ({
  id, description: `Pothole number ${id}`, category, location_text: null, area: "Test Nagar", latitude: null, longitude: null,
  occurred_at: "2026-01-01T10:00:00Z", created_at: "2026-01-01T10:00:00Z", severity: 3, status: "new", is_demo: false,
  source: null, reporter_label: "Reporter #9", is_mine: false, cluster_id: null, image_ids: [], ...extra,
});
const user = (role: string) => ({ id: 1, email: "a@example.com", display_name: "Asha", role, is_active: true, is_demo: false });
const suggestion = {
  id: 7, score: 0.82, hint: "same_incident", provider: "tfidf", status: "pending", decided_at: null,
  components: [{ name: "distance", value: 0.9, weight: 0.3, contribution: 0.27, reason: "30 m apart (limit 300 m)" }],
  report_a: report(1), report_b: report(2, { is_demo: true }),
};

beforeEach(() => {
  calls = [];
  routes = { "GET /categories": { body: [category] } };
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${url.replace("/api", "").split("?")[0]}`;
    calls.push({ key, url, body: typeof init.body === "string" ? JSON.parse(init.body) : init.body });
    const handler = routes[key];
    if (!handler) throw new Error(`Unexpected request: ${key}`);
    const { status = 200, body } = typeof handler === "function" ? handler(init, url) : handler;
    return new Response(status === 204 ? null : JSON.stringify(body), { status });
  });
});
afterEach(cleanup);

function open(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[path]}><App /></MemoryRouter></QueryClientProvider>);
}

test("signed-out visitors reach the login page, and a failed login is explained", async () => {
  routes["GET /auth/me"] = { status: 401, body: { detail: "Please sign in" } };
  routes["POST /auth/login"] = { status: 401, body: { detail: "Email or password is incorrect" } };
  open("/triage");
  await userEvent.type(await screen.findByLabelText("Email"), "a@example.com");
  await userEvent.type(screen.getByLabelText("Password"), "wrong");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect");
  expect(screen.getByText(/not an official government complaint channel/)).toBeInTheDocument();
});

test("citizens cannot open analyst pages", async () => {
  routes["GET /auth/me"] = { body: user("citizen") };
  routes["GET /reports"] = { body: { items: [], total: 0, page: 1, page_size: 20 } };
  open("/triage");
  expect(await screen.findByRole("heading", { name: "My reports" })).toBeInTheDocument();
  expect(await screen.findByText("No reports yet")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Triage" })).not.toBeInTheDocument();
});

test("a report needs a location, and success says it was not sent to government", async () => {
  routes["GET /auth/me"] = { body: user("citizen") };
  routes["POST /reports"] = { status: 201, body: report(5) };
  open("/submit");
  await userEvent.selectOptions(await screen.findByLabelText(/What kind of problem/), "1");
  await userEvent.type(screen.getByLabelText(/What did you see/), "Deep pothole near the school");
  await userEvent.click(screen.getByRole("button", { name: "Save report" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("approximate location");
  expect(calls.some((c) => c.key === "POST /reports")).toBe(false);
  await userEvent.type(screen.getByLabelText(/Area or neighbourhood/), "Test Nagar");
  await userEvent.click(screen.getByRole("button", { name: "Save report" }));
  expect(await screen.findByText(/has not been sent to any government body/)).toBeInTheDocument();
  expect(calls.find((c) => c.key === "POST /reports")?.body).toEqual({
    category_id: 1, description: "Deep pothole near the school", area: "Test Nagar",
  });
});

test("the list shows an error with retry, then recovers and sends filters", async () => {
  routes["GET /auth/me"] = { body: user("analyst") };
  routes["GET /reports"] = { status: 500, body: {} };
  open("/reports");
  expect(await screen.findByRole("alert")).toHaveTextContent("The server had a problem");
  routes["GET /reports"] = { body: { items: [report(1, { is_demo: true })], total: 1, page: 1, page_size: 20 } };
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("DEMO")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Search"), "drain");
  await userEvent.click(screen.getByRole("button", { name: "Apply" }));
  await waitFor(() => expect(calls.at(-1)?.url).toContain("q=drain"));
});

test("analysts see the reasons for a match and can record a decision", async () => {
  let decided = false;
  routes["GET /auth/me"] = { body: user("analyst") };
  routes["GET /suggestions"] = () => ({ body: decided ? { items: [], total: 0 } : { items: [suggestion], total: 1 } });
  routes["POST /suggestions/7/decision"] = () => { decided = true; return { body: { status: "related", cluster_id: null } }; };
  open("/review");
  const card = await screen.findByRole("region", { name: "Reports #1 and #2" });
  expect(within(card).getByText("Match score 82%")).toBeInTheDocument();
  expect(within(card).getByText("30 m apart (limit 300 m)")).toBeInTheDocument();
  expect(within(card).getByText("+27 of 30")).toBeInTheDocument();
  await userEvent.click(within(card).getByRole("button", { name: "Related problem" }));
  expect(await screen.findByText("Nothing to review")).toBeInTheDocument();
  expect(screen.getByText(/Reports #1 and #2: related problem/)).toBeInTheDocument();
  expect(calls.find((c) => c.key.endsWith("/decision"))?.body).toEqual({ decision: "related" });
});

test("a conflicting decision shows the server's explanation", async () => {
  routes["GET /auth/me"] = { body: user("analyst") };
  routes["GET /suggestions"] = { body: { items: [suggestion], total: 1 } };
  routes["POST /suggestions/7/decision"] = { status: 409, body: { detail: "Merge the clusters first, then confirm" } };
  open("/review");
  const card = await screen.findByRole("region", { name: "Reports #1 and #2" });
  await userEvent.click(within(card).getByRole("button", { name: "Same incident" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Merge the clusters first");
});
