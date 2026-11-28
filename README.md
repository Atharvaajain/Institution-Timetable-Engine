# Institution Timetable Engine

Multi-institution college timetable platform. Institutions enter departments, batches, faculty, rooms, courses and
scheduling policies; a **Google OR-Tools CP-SAT** solver generates a clash-free timetable that an independent
validator verifies before it is saved. Admins edit drafts by drag and drop, publish immutable versions, handle
emergency substitutions per date, and faculty/students use their own portals. AI is optional.

**Stack:** Django 5.2 + DRF · PostgreSQL 16 · Celery + Redis · OR-Tools CP-SAT · React 19 + TypeScript + Vite + Tailwind v4 + dnd-kit.

## Guarantees (enforced in code and in the database)

| Rule | Where |
|---|---|
| CP-SAT generates timetables; AI never does | `timetable_core/solver.py`; the AI schema has no timetable entities |
| One shared validator everywhere (solver output, editor, publish, substitutions, reports) | `timetable_core/validator.py` |
| Clash detection on overlapping clock minutes; shifts never assumed aligned | `timetable_core/timegrid.py` |
| Published versions immutable | PostgreSQL triggers (`timetables/migrations/0002_*`) |
| No double-booked room/faculty in any saved version | PostgreSQL exclusion constraints (`btree_gist`) |
| Institution isolation from authenticated identity | `apps/tenancy/api.py` + tenant-leak test suite |
| Substitutions never modify the original timetable | `apps/substitutions` (date-specific overrides) |
| Date-specific features use the effective timetable | `apps/substitutions/effective.py` |
| AI has no write access | chatbot tools run on a SELECT-only role with row-level security (`apps/ai`) |

## Features

- **Setup:** terms, shifts (period times computed, live preview), departments, programs, rooms, faculty and
  clock-minute availability, courses, batches with lab sub-groups, electives, assignments (combined classes, team
  teaching), academic calendar (holidays, "follows weekday"), invitations, users.
- **Generation:** preflight explanations, weight presets, time limit, base version with locked classes, live progress,
  cancel, infeasibility diagnosis naming the conflicting requirements.
- **Timetables:** batch/faculty/room/day views on a time axis, drag-and-drop with server-computed drop targets,
  swap, lock, room change, undo/redo, clash panel; draft → publish with effective date, rollback, clone, diff, history.
- **Emergencies:** absences and leave requests, affected classes, ranked substitutes with reasons, free rooms,
  clash-free reschedule slots, cancellations, notifications to students and faculty.
- **Portals:** faculty (today, weekly load, availability, leave, covering classes) and students (today, week,
  changes, electives, directory); ICS download and private calendar subscription.
- **AI (optional):** setup assistant (natural language → reviewed proposal → explicit confirm) and a chatbot with
  read-only tools. Quick answers give the same facts with AI switched off.
- **Reports & exports:** room utilisation, faculty workload, rule compliance (with published-data integrity check);
  PDF and Excel timetables, Excel reports, ICS.

## Develop (cloud container)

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

Demo login: `admin@demo.edu` with `DEMO_ADMIN_PASSWORD` (development default `demo-pass-2026`). Platform superusers
(`manage.py createsuperuser`) manage institutions in Django admin. With `CELERY_TASK_ALWAYS_EAGER=1` (dev default)
generation runs in-process; otherwise run `.venv/bin/celery -A config worker -l info`.

## Test

```bash
cd backend && .venv/bin/python -m pytest
```

```bash
cd frontend && npm run typecheck && npm test && npm run build
```

CI (`.github/workflows/ci.yml`) also runs ruff, pip-audit, npm audit, `check --deploy` and a Docker build.

## Deploy

1. Copy `deploy/env.example` to `.env` and fill in real secrets (never commit it).
2. Run:

```bash
docker compose up -d --build
```

The image serves the React app and API from one origin (gunicorn + WhiteNoise); `web` migrates on start; `worker`
runs generation jobs. `deploy/postgres/init-roles.sh` creates the app role and the SELECT-only `tt_readonly` role.
Put a TLS-terminating proxy in front and set `DJANGO_ALLOWED_HOSTS`/`DJANGO_CSRF_TRUSTED_ORIGINS`.
AI: set `AI_PROVIDER` (`openai`, `groq` or `gemini`), `AI_API_KEY` and optionally `AI_MODEL`.

API schema: `/api/schema/` · Swagger UI: `/api/docs/`. Status and next steps: [PROGRESS.md](PROGRESS.md).
