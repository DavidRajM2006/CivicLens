# API

Interactive documentation with full request and response schemas runs at <http://localhost:8000/api/docs>. The OpenAPI file is at `/api/openapi.json`.

All paths start with `/api`. Sign in with `POST /auth/login`; the session is an httpOnly cookie that lasts 12 hours. Errors return `{"detail": ...}`. State-changing requests from other websites are refused with 403.

| Method and path | Role | Purpose |
|---|---|---|
| `POST /auth/register` | public | Create a citizen account |
| `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` | public | Session |
| `GET /health` | public | API and database check |
| `GET /categories` | signed in | List categories |
| `POST /categories`, `PATCH /categories/{id}` | admin | Add, edit or retire a category |
| `POST /reports` | signed in | Submit a report, then look for possible duplicates |
| `GET /reports` | signed in | Search and filter. Citizens see only their own |
| `GET /reports/{id}` | owner, analyst | Detail, status history and import source |
| `PATCH /reports/{id}` | analyst | Change status or severity. Original text cannot be edited |
| `POST /reports/{id}/images` | owner | Add a photo, up to 3 per report |
| `GET /reports/{id}/images/{image_id}` | owner, analyst | View a photo |
| `GET /suggestions` | analyst | Suggested pairs with score and reasons |
| `POST /suggestions/{id}/decision` | analyst | `same_incident`, `related` or `rejected` |
| `POST /suggestions/{id}/reopen` | analyst | Return a decided pair to the queue |
| `POST /suggestions/rescan` | analyst | Re-score the newest 1,000 reports with current settings |
| `GET /clusters`, `POST /clusters`, `GET /clusters/{id}` | analyst | List, create or view clusters |
| `PATCH /clusters/{id}` | analyst | Title, status or priority override. Resolving and reopening need a note |
| `POST /clusters/{id}/members` | analyst | Add a report |
| `DELETE /clusters/{id}/members/{report_id}` | analyst | Remove a report from the cluster. The report is kept |
| `POST /clusters/{id}/merge` | analyst | Merge another cluster into this one |
| `GET /triage` | analyst | Open incidents by priority, with reasons |
| `GET /analytics` | analyst | Recurrence and operational figures |
| `GET /settings` | analyst | Matching and priority settings |
| `PUT /settings/{matching or priority}` | admin | Replace one settings group |
| `GET /admin/users`, `POST /admin/users`, `PATCH /admin/users/{id}` | admin | Manage accounts |
| `GET /admin/audit` | admin | Audit log |

"Analyst" includes admins.

```
curl -c cookies.txt -H "Content-Type: application/json" -d '{"email":"demo-analyst@example.org","password":"YOUR_DEMO_PASSWORD"}' http://localhost:8000/api/auth/login
curl -b cookies.txt http://localhost:8000/api/suggestions
```
