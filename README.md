# Institution Timetable Engine

Multi-institution college timetable platform. Institutions enter departments, batches, faculty, rooms, courses and
scheduling policies; a **Google OR-Tools CP-SAT** solver generates a clash-free timetable that an independent
validator verifies before it is saved. Admins edit drafts by drag and drop, publish immutable versions and handle
emergency substitutions per date; faculty and students use their own portals. AI is optional.

**Stack:** Django 5.2 + DRF · PostgreSQL 16 · Celery + Redis · OR-Tools CP-SAT · React 19 + TypeScript + Vite + Tailwind v4 + dnd-kit.

## Guarantees (enforced in code and in the database)

| Rule | Where |
|---|---|
| CP-SAT generates timetables; AI never does | `timetable_core/solver.py`; the AI setup schema has no timetable entities |
| One shared validator (solver output, editor, publish, substitutions, reports) | `timetable_core/validator.py` |
| Clash detection on overlapping clock minutes; shifts never assumed aligned | `timetable_core/timegrid.py` |
| Published versions immutable | PostgreSQL triggers (`timetables/migrations/0002_*`) |
| No double-booked room/faculty in any saved version | PostgreSQL exclusion constraints (`btree_gist`) |
| Institution isolation from the authenticated identity | `apps/tenancy/api.py` + tenant-leak and API-sweep test suites |
| Substitutions never modify the original timetable | `apps/substitutions` (date-specific overrides) |
| Date-specific features use the effective timetable | `apps/substitutions/effective.py` |
| AI has no write access | chatbot tools run on a SELECT-only role with row-level security (`apps/ai`) |

## Architecture

```
Browser ── React SPA (admin console · editor · faculty portal · student portal)
   │  HTTPS · JSON · JWT (access token in memory, rotating refresh token in an httpOnly cookie) · one origin
   ▼
Django + DRF ──── enqueue/progress ──── Celery worker (CP-SAT generation)
   │  apps/: tenancy · accounts · academics · timetables · substitutions · notifications · ai · reports
   │  timetable_core/ (pure Python): time grid · validator · preflight · solver
   ├─ DB "default"  → PostgreSQL role tt_app (read/write; owns tables; triggers + exclusion constraints)
   ├─ DB "readonly" → PostgreSQL role tt_readonly (SELECT only, row-level security) — chatbot tools only
   ├─ Redis → Celery broker + shared rate-limit cache
   └─ Optional LLM provider (OpenAI / Groq / Gemini via an OpenAI-compatible adapter)
```

| Path | Contents |
|---|---|
| `backend/timetable_core/` | Clock-minute time grid, shared validator, preflight explanations, CP-SAT model, synthetic data generator |
| `backend/apps/tenancy` | Institution model, tenant-scoped viewset/serializer, role permissions, safe deletes |
| `backend/apps/accounts` | User (SUPERUSER/ADMIN/FACULTY/STUDENT), JWT cookie flow, invitations, rate limits |
| `backend/apps/academics` | Departments, programs, rooms (+ weekly closures), faculty (+ availability), courses, terms, shifts, batches, electives, assignments, calendar |
| `backend/apps/timetables` | Versions, entries, publications, generation jobs, changeset editor, drop targets, diff, publishing |
| `backend/apps/substitutions` | Effective timetable resolver, leave/absences, substitute ranking, date-specific overrides, portal endpoints |
| `backend/apps/notifications` | In-app notifications |
| `backend/apps/ai` | Provider adapter, setup assistant (confirm before save), read-only chatbot tools |
| `backend/apps/reports` | Utilisation/workload/compliance reports, PDF/Excel/ICS exports, calendar feed |
| `frontend/src` | Pages, time-axis timetable grid, generic CRUD screens, API client |
| `deploy/`, `Dockerfile`, `docker-compose.yml` | Production image and stack |

## Develop (cloud container or any Linux machine with PostgreSQL 16, Redis, Python 3.13, Node 22)

```bash
./scripts/dev_setup.sh
```

```bash
cd backend && .venv/bin/python manage.py migrate && .venv/bin/python manage.py seed_demo
```

```bash
cd backend && .venv/bin/python manage.py runserver
```

```bash
cd frontend && npm run dev
```

Open http://127.0.0.1:5173. Demo login: `admin@demo.edu` with `DEMO_ADMIN_PASSWORD` (development default
`demo-pass-2026`; refused when `DJANGO_DEBUG=0`). Faculty and student accounts are created through invitation
codes (Invitations page). Platform superusers (`manage.py createsuperuser`) manage institutions in Django admin.
With `CELERY_TASK_ALWAYS_EAGER=1` (development default) generation runs in-process; otherwise run
`.venv/bin/celery -A config worker -l info`.

## Environment variables

Backend variables are read from the environment or `backend/.env` (development only; never commit it).

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_DEBUG` | `0` | `1` only for development |
| `DJANGO_SECRET_KEY` | — (required in production) | Django and JWT signing key |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated host names |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | — | e.g. `https://timetable.example.edu` |
| `DJANGO_ADMIN_URL` | `admin/` | Path of the platform admin |
| `DJANGO_SSL_REDIRECT` | `1` | Redirect HTTP to HTTPS when `DEBUG=0` |
| `DJANGO_HSTS_SECONDS` / `DJANGO_HSTS_SUBDOMAINS` / `DJANGO_HSTS_PRELOAD` | `31536000` / `0` / `0` | HSTS policy |
| `CONTENT_SECURITY_POLICY` | strict `'self'` policy | CSP header for the app page |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | `timetable`, `tt_app`, —, `127.0.0.1`, `5432` | Application database role |
| `READONLY_DB_USER`, `READONLY_DB_PASSWORD` | `tt_readonly`, — | SELECT-only role used by chatbot tools |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Celery broker and rate-limit cache |
| `USE_REDIS_CACHE` | `1` when `DEBUG=0` | Share rate limits across workers |
| `CELERY_TASK_ALWAYS_EAGER` | `0` | Run generation in-process (development/tests) |
| `SOLVER_WORKERS`, `SOLVER_MAX_SECONDS` | CPU count (max 8), `600` | CP-SAT threads and maximum time limit |
| `AUTH_THROTTLE`, `LOGIN_THROTTLE`, `REFRESH_THROTTLE`, `AI_THROTTLE` | `120/min`, `10/min`, `600/min`, `20/min` | Per-IP sign-in, per-account sign-in, token refresh, per-user AI |
| `AI_PROVIDER`, `AI_API_KEY`, `AI_MODEL`, `AI_BASE_URL`, `AI_TIMEOUT` | disabled | Optional AI (`openai`, `groq`, `gemini`) |
| `FRONTEND_DIST` | `backend/frontend_dist` | Built SPA served by Django in production |
| `DEMO_ADMIN_PASSWORD` | — | Password for `seed_demo` (required when `DEBUG=0`) |
| `LOG_LEVEL` | `INFO` | Logging level |

Frontend build-time: `VITE_BASE` (`/static/` for the production image).

## Test

```bash
cd backend && .venv/bin/python -m pytest
```

```bash
cd frontend && npm run typecheck && npm test && npm run build
```

CI (`.github/workflows/ci.yml`) runs ruff, pip-audit, `check --deploy`, migrations check and pytest on PostgreSQL with
the SELECT-only role, npm audit, typecheck, vitest and the build, and builds the Docker image.

## Deploy

1. Copy `deploy/env.example` to `.env` next to `docker-compose.yml` and fill in real secrets (never commit it).
2. Start the stack:

```bash
docker compose up -d --build
```

3. Create a platform superuser, then an institution and its first admin in Django admin:

```bash
docker compose exec web python manage.py createsuperuser
```

The image serves the React app and API from one origin (gunicorn + WhiteNoise, CSP and security headers); `web`
applies migrations on start; `worker` runs generation jobs; `deploy/postgres/init-roles.sh` creates the application
role and the SELECT-only `tt_readonly` role on first start. Put a TLS-terminating reverse proxy in front and set
`DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`. The solver benefits from several CPU cores on the worker.

API schema: `/api/schema/` · Swagger UI: `/api/docs/`. Status and limitations: [PROGRESS.md](PROGRESS.md).
