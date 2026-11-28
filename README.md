# Institution Timetable Engine

Multi-institution college timetable platform: institutions enter departments, batches, faculty, rooms, courses and
scheduling policies, and a **Google OR-Tools CP-SAT** solver generates a clash-free timetable that is verified by an
independent validator before it is saved.

**Stack:** Django 5.2 + DRF · PostgreSQL 16 · Celery + Redis · OR-Tools CP-SAT · React 19 + TypeScript + Vite + Tailwind v4.

## Guarantees (enforced in code and in the database)

| Rule | Where |
|---|---|
| CP-SAT generates timetables; AI never does | `backend/timetable_core/solver.py` |
| One shared validator everywhere | `backend/timetable_core/validator.py` (no solver imports) |
| Clash detection on overlapping clock minutes, shifts never assumed aligned | `timetable_core/timegrid.py`, validator, solver |
| Published versions immutable | PostgreSQL triggers (`timetables/migrations/0002_*`) |
| No double-booked room/faculty in any saved version | PostgreSQL exclusion constraints (`btree_gist`) |
| Institution isolation from authenticated identity | `apps/tenancy/api.py` + tenant-leak test suite |

## Layout

```
backend/
  timetable_core/   pure Python: time grid, validator, preflight, CP-SAT solver, synthetic data (no Django)
  apps/tenancy      Institution, tenant-scoped base viewset/serializer, role permissions
  apps/accounts     User (4 roles), JWT (in-memory access + httpOnly rotating refresh cookie), invitations
  apps/academics    departments, programs, rooms, faculty + availability, courses, terms, shifts, batches, electives, assignments
  apps/timetables   versions, entries, publications, generation jobs (Celery), DB adapters to the core
frontend/           React SPA (Vite dev server proxies /api to Django)
scripts/dev_setup.sh  idempotent bootstrap for the cloud container (Postgres roles, venv, npm)
```

## Run (cloud container)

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

Demo login: `admin@demo.edu` with the password in `DEMO_ADMIN_PASSWORD` (development default: `demo-pass-2026`).
Platform superusers (`manage.py createsuperuser`) manage institutions in Django admin at `/admin/`.
For background generation run a worker: `.venv/bin/celery -A config worker -l info` (or set `CELERY_TASK_ALWAYS_EAGER=1`).

## Tests

```bash
cd backend && .venv/bin/python -m pytest
```

```bash
cd frontend && npm test && npm run build
```

API schema: `/api/schema/` · Swagger UI: `/api/docs/`. Progress and next steps: [PROGRESS.md](PROGRESS.md).
