# CivicLens

CivicLens helps a civic operations team turn many citizen reports into incident clusters, spot likely duplicates and find problems that keep coming back. It suggests; a person decides.

> **CivicLens is not an official government complaint channel.** Nothing submitted here is sent to a municipality.

## Screenshots

All data shown is synthetic DEMO data.

| Triage queue with priority scores | Duplicate review with match reasons |
|---|---|
| <img src="docs/screenshots/04-triage.png" alt="Triage queue with priority scores" width="420"> | <img src="docs/screenshots/05-duplicate-review.png" alt="Duplicate review with match reasons" width="420"> |

| Incident cluster | Recurring problems |
|---|---|
| <img src="docs/screenshots/07-cluster-detail.png" alt="Incident cluster" width="420"> | <img src="docs/screenshots/11-analytics.png" alt="Recurring problems" width="420"> |

<details>
<summary>More screens</summary>

| Map view | All clusters |
|---|---|
| <img src="docs/screenshots/09-map.png" alt="Map view" width="420"> | <img src="docs/screenshots/06-clusters.png" alt="All clusters" width="420"> |

| Report search and filters | Report detail |
|---|---|
| <img src="docs/screenshots/08-reports.png" alt="Report search and filters" width="420"> | <img src="docs/screenshots/10-report-detail.png" alt="Report detail" width="420"> |

| Sign in | Submit a report |
|---|---|
| <img src="docs/screenshots/01-sign-in.png" alt="Sign in" width="420"> | <img src="docs/screenshots/02-submit-report.png" alt="Submit a report" width="420"> |

| A citizen's own reports | Admin: users |
|---|---|
| <img src="docs/screenshots/03-my-reports.png" alt="A citizen's own reports" width="420"> | <img src="docs/screenshots/12-admin-users.png" alt="Admin: users" width="420"> |

| Admin: matching and priority settings | Admin: audit log |
|---|---|
| <img src="docs/screenshots/13-admin-settings.png" alt="Admin: matching and priority settings" width="420"> | <img src="docs/screenshots/14-admin-audit-log.png" alt="Admin: audit log" width="420"> |

| Mobile: submit a report | Mobile: triage in dark mode |
|---|---|
| <img src="docs/screenshots/15-mobile-submit.png" alt="Mobile: submit a report" width="240"> | <img src="docs/screenshots/16-mobile-dark-triage.png" alt="Mobile: triage in dark mode" width="240"> |

</details>

**Built with** React, TypeScript, Vite, FastAPI, SQLAlchemy, PostgreSQL, scikit-learn and Docker.

## Quick start

You need Docker Desktop, running.

1. Copy the settings file:

   ```
   cp .env.example .env
   ```

2. Open `.env`. Replace both `CHANGE_ME` values and set `DEMO_PASSWORD` (at least 10 characters). To generate a value for `SECRET_KEY`:

   ```
   docker run --rm python:3.13-slim python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

3. Build, start and load the DEMO data. Database migrations run automatically.

   ```
   docker compose up -d --build --wait
   docker compose exec api python -m scripts.seed_demo
   ```

4. Open <http://localhost:5173>. API documentation is at <http://localhost:8000/api/docs>.

| DEMO account | Role |
|---|---|
| `demo-citizen1@example.org` to `demo-citizen9@example.org` | Citizen |
| `demo-analyst@example.org` | Operations analyst |
| `demo-admin@example.org` | Admin |

All use the `DEMO_PASSWORD` from your `.env`. To stop, run `docker compose down`; your data is kept.

## Everyday commands

| Task | Command |
|---|---|
| Apply migrations | `docker compose exec api alembic upgrade head` |
| Reset DEMO data | `docker compose exec api python -m scripts.reset_demo` |
| Remove DEMO data and deactivate its accounts | `docker compose exec api python -m scripts.reset_demo --clear` |
| Create a real admin | `docker compose exec api python -m scripts.create_admin you@example.com "Your name"` |
| Check an import | `docker compose exec api python -m scripts.import_csv /srv/data/sample_reports.csv --mapping /srv/data/mappings/sample.json --dry-run` |
| Import and look for duplicates | the same command with `--match` in place of `--dry-run` |
| Read logs (JSON) | `docker compose logs -f api` |

Resetting removes only DEMO rows, including anything a DEMO account submitted. DEMO and real reports are never matched or grouped together. See [docs/import-schema.md](docs/import-schema.md) for importing other CSV files.

## Development

You need Python 3.13 and Node 26. Keep the database in Docker and run the rest locally.

Backend, from `backend/` (on macOS or Linux use `.venv/bin/` in place of `.venv\Scripts\`):

```
docker compose up -d --wait db
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m uvicorn app.main:app --reload
```

Frontend, from `frontend/`:

```
npm ci
npm run dev
```

Stop the containers that use the same ports first: `docker compose stop api web`.

### Tests

```
cd backend
.venv\Scripts\python -m pytest -n 4
.venv\Scripts\ruff check .

cd frontend
npm test
npm run build
```

Backend tests need the `db` container. Each worker creates and drops its own `civiclens_test_*` database, so your data is not touched.

To add a migration after changing `app/models`: `.venv\Scripts\alembic revision --autogenerate -m "what changed"`.

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    UI[React app]
  end
  UI -->|/api| Web[nginx or Vite proxy]
  Web --> API[FastAPI: login, roles, validation]
  API --> Reports[Reports and photos]
  API --> Ops[Clusters, triage, analytics]
  Reports -->|after saving| Match[Matching pipeline]
  Match --> Rules[1. Category, time and distance rules]
  Rules --> Text[2. Text similarity: TF-IDF or local model]
  Text --> Score[3. Weighted score with reasons]
  Score --> Queue[Suggestion queue]
  Queue -->|analyst decides| Ops
  Reports --> DB[(PostgreSQL)]
  Ops --> DB
  Queue --> DB
  Reports --> Files[(Photo volume)]
  CSV[CSV and mapping file] --> Import[Import script] --> DB
  UI -.->|map images, only when a map is opened| OSM[OpenStreetMap]
```

```
backend/app/api        HTTP routes and role checks
backend/app/services   clusters, matching, priority, analytics, photos, audit
backend/app/matching   pure scoring rules and text providers
backend/app/models     database tables
backend/scripts        seed, reset, import, evaluation
frontend/src           pages, components, API client
data/                  labelled data, import template, mappings
docs/                  API, import and pilot guides
```

The main tables are `users`, `reports`, `categories`, `incident_clusters`, `cluster_memberships`, `duplicate_suggestions`, `status_events`, `analyst_actions` and `audit_logs`. Alongside them, `report_links` holds related problems, `report_images` photos, `import_batches` sources and licences, and `app_settings` thresholds and weights.

## How matching works

1. **Rules pick candidates.** Same or compatible category, within 14 days, within 300 m. If a report has no coordinates, both must name the same area.
2. **Text is compared.** TF-IDF is the default: deterministic and offline, but it compares wording rather than meaning.
3. **A weighted score is built** from text 45%, distance 30%, time 15% and category 10%. If distance is missing, its weight is shared among the others. Every factor's reason and points are stored and shown.

An analyst then chooses **same incident** (joins a cluster), **related problem** (links two separate incidents) or **not a match**. Nothing is deleted, hidden or closed automatically. If the two reports are already in different clusters, the clusters must be merged first. An admin can change weights and thresholds under Admin, Settings.

**Priority** combines severity 40%, independent reporters 25%, recurrence 20% and age 15%. It is a configurable way to sort work, not a measure of human harm, and an analyst can override it. Several reports from one account count as one reporter. Likely duplicates that nobody has reviewed yet do not count as recurrence.

### Optional embedding model

This runs `all-MiniLM-L6-v2` on your machine. It needs no paid API, but downloads the model from Hugging Face on first use. In `.env`:

```
INSTALL_EMBEDDINGS=true
EMBEDDING_PROVIDER=fastembed
```

Run `docker compose up -d --build --wait`. In Admin, Settings, set the score for "likely the same incident" to about 0.61, then use "Scan again" on the Duplicates page. The default of 0.47 suits TF-IDF only. To add another provider, implement `EmbeddingProvider` in `backend/app/matching/embeddings.py`.

## Evaluation

```
docker compose exec api python -m scripts.evaluate_matching
docker compose exec api python -m scripts.evaluate_triage
```

Results on 21 December 2026, on 109 test pairs (35 duplicates). Thresholds were chosen on a separate set of 84 pairs. "Rules" is the baseline: category, time and distance, ignoring the text.

| Method | Threshold | Precision | Recall | F1 | Cluster pairwise F1 | Adjusted Rand |
|---|---|---|---|---|---|---|
| Rules (baseline) | 0.77 | 0.90 | 1.00 | **0.95** | 0.81 | 0.81 |
| TF-IDF (app default) | 0.47 | 0.80 | 1.00 | 0.89 | 0.70 | 0.69 |
| Embedding model | 0.61 | 0.84 | 0.91 | 0.88 | 0.74 | 0.73 |

**Text matching did not beat the baseline here.** The pairs are synthetic, and duplicates were placed within about 40 m of each other while separate incidents were usually over 100 m apart, so distance alone nearly solves the task. Real location errors are larger. These figures say nothing reliable about real complaints, and they are not evidence that text matching helps. Settling that needs real, labelled reports.

**A check on real data.** Using Chicago's public duplicate flags, the rules alone scored precision 0.75, recall 0.85 and F1 0.79 on 135 test pairs. That data has no free text, so it cannot test text matching. The non-duplicates are only presumed, since the city may not flag every duplicate, and the mix of pairs was chosen by the script. To repeat it, from `backend/`:

```
.venv\Scripts\python -m scripts.fetch_chicago_pairs
.venv\Scripts\python -m scripts.evaluate_matching --rules-only --pairs ..\data\external\chicago_pairs.csv
```

The live dataset changes, so results may differ. To score your own labelled pairs, use the columns in `data/labelled_pairs.csv` and pass `--pairs FILE`.

**Triage.** `evaluate_triage` compares the priority order with a severity-then-age baseline. That shows only how the two differ. Operator agreement has not been measured, because it needs ratings from real people: have two or more people fill in `rater` and `band` in copies of an exported sheet, then combine the sheets into one file. Run these from `backend/`, because the container cannot write to your project folder:

```
.venv\Scripts\python -m scripts.evaluate_triage --export-template ratings.csv
.venv\Scripts\python -m scripts.evaluate_triage --ratings ratings.csv
```

## Privacy and safety

- Citizens see only their own reports. Analysts see "Reporter #12", never a name or email. Admins see names and emails under Admin, Users.
- Passwords are hashed with Argon2. Sessions are httpOnly cookies, and role changes apply at once.
- Photos are limited to JPEG, PNG or WebP up to 5 MB, re-encoded to remove metadata such as GPS position, stored under random names, and served only to permitted users.
- Location is used only if the reporter shares it, and addresses are never looked up. Opening a map loads images from OpenStreetMap, which can see the area being viewed.
- Before serving beyond your own machine, use HTTPS and set `COOKIE_SECURE=true`.

## Troubleshooting

| Problem | Fix |
|---|---|
| `failed to connect to the docker API` | Start Docker Desktop and wait until it says it is running. |
| `set SECRET_KEY in .env` or `copy .env.example to .env` | Create `.env` in the project folder. |
| The API keeps restarting | Run `docker compose logs api`. `SECRET_KEY` must be at least 32 characters. |
| `port is already allocated` | Change `WEB_PORT`, `API_PORT` or `DB_PORT` in `.env`. |
| `password authentication failed` after editing `.env` | The database keeps its first password. Put the old one back, or run `docker compose down -v`, which **deletes all data**. |
| `DEMO data is already loaded` | Run `reset_demo` instead of `seed_demo`. |
| DEMO sign-in fails | `DEMO_PASSWORD` is read when data is loaded. After changing it, run `docker compose up -d --wait`, then `reset_demo`. |
| No suggestions appear | Check the reports are within 14 days and 300 m, then use "Scan again". |
| Map is blank | Map images need internet access. The list view does not. |

## Known limitations and next steps

**Limitations**

- Matching quality on real complaints is unknown, as explained above.
- Location errors, vague descriptions and coordinated accounts can still create false matches. Counting one account once stops simple spam only.
- TF-IDF removes English filler words and compares wording, so mixed-language and non-English reports will match poorly.
- Names or phone numbers typed into a description are shown to analysts. There is no automatic redaction.
- Notes on a report's status can be read by its reporter.
- Triage, analytics and cluster pages load all reports on each request, which suits thousands rather than hundreds of thousands. "Scan again" covers the newest 1,000.
- Failed sign-ins are counted in memory by one API process, and restarting clears the count. There is no email verification or password reset.
- Imported reports have no known reporter, so together they count as one.

**Next steps**

1. Run a small, consent-based pilot and label real pairs, following [docs/pilot.md](docs/pilot.md). Then revisit the weights and whether text matching earns its place.
2. Measure operator agreement on priorities with two or more analysts.
3. Test a multilingual embedding model on local-language reports.
4. Add redaction of personal details, password reset and shared rate limiting.
5. Move matching to a background queue, and use PostGIS if volumes grow.
6. Image recognition is not included. Consider it only with its own evaluation.

## Licence

Released under the [MIT License](LICENSE). Data you import keeps its own licence, and map images are © OpenStreetMap contributors.
