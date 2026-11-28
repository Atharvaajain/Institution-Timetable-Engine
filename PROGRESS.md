# Progress

## Phase 1 — Foundation + Backend + Solver ✅

- Monorepo: `backend/` (Django 5.2, DRF, Celery), `frontend/` (React 19, TS, Vite 8, Tailwind 4), CI workflow, `scripts/dev_setup.sh`.
- PostgreSQL 16 with roles `tt_app` (app) and `tt_readonly` (SELECT-only, read-only transactions, 5 s timeout; used in Phase 4).
- Auth: email login, JWT access token (memory) + rotating, blacklisted refresh token in httpOnly SameSite=Strict cookie,
  `token_version` revocation, invitation-code sign-up (role/batch/faculty bound, hashed, expiring, use-limited).
  Roles: SUPERUSER (Django admin only), ADMIN, FACULTY, STUDENT.
- Tenancy: `TenantModel` (institution_id on every row), `TenantViewSet` / `TenantSerializer` (scoped querysets and FKs).
- Models + CRUD APIs: departments (hierarchy), programs, rooms (type/features), faculty (limits, qualifications),
  availability (clock minutes: UNAVAILABLE/AVOID/PREFERRED), courses, terms, shifts, batches + lab sub-batches,
  elective groups, teaching assignments (combined classes, team teaching), calendar exceptions.
- Scheduling policies: shift start, period length, periods/day, per-day overrides, breaks; computed period times
  (`GET /shifts/{id}` → `slots`, live `POST /shifts/preview/`).
- `timetable_core` (pure Python): time grid, shared validator, preflight, CP-SAT solver (hard + soft constraints,
  locks, electives, sub-batches, hints), infeasibility diagnosis via assumption cores, verification gate.
- Timetables: versions/entries/publications/generation jobs; Celery task with progress + cancel; DB exclusion
  constraints (room/faculty overlap) and triggers (published versions immutable).
- APIs: `/preflight/`, `/generation-jobs/` (+`cancel`), `/timetables/`, `/versions/` (+`entries`, `validate`).
- Frontend: login/register (invite code), app shell (sidebar, dark mode, responsive), admin dashboard.
- `manage.py seed_demo`: demo institution (2 unaligned shifts, lab groups, cross-shift faculty, open elective).

### Test results (executed in the cloud container, 2026-11-28)
- Backend: `pytest` → **56 passed** (core engine incl. property tests, auth, tenant-leak suite, generation, DB guards).
- Frontend: `npm run typecheck` ✅, `npm test` → 1 passed, `npm run build` ✅.
- Benchmark (4 workers): 20 batches/384 sessions optimal in 27 s; 40 batches/764 sessions feasible + verified in 60 s.

## Phase 2 — Admin dashboard + timetable management ✅
- API: changesets (move/swap/room/lock/faculty/add/remove; optimistic revision; rejects any *new* hard violation),
  drop-targets, free-rooms, diff, history, publish (effective date), rollback (re-publish), clone, archive, publications.
- UI: config-driven CRUD for all institution data, shift editor with live period preview, availability editor,
  invitations (code shown once), users; Generate page (preflight, progress, cancel, diagnosis); version list;
  time-axis grid (batch/faculty/room/day) with dnd-kit editing, swap, lock, room change, undo/redo, clash panel.

## Phase 3 — Emergency system + portals ✅
- `apps.substitutions`: effective timetable resolver (publications × calendar × overrides), leave requests and
  emergency absences, affected classes, ranked substitutes, free rooms/slots per date, overrides validated by the
  shared validator on the effective day (base timetable untouched; DB triggers still guard published data).
- `apps.notifications`: in-app notifications (publish, override, revoke, leave decisions), unread count.
- Portals: `/me/summary`, `/me/schedule`, `/me/electives`; faculty self-service availability.
- UI: Substitutions desk (absence → affected classes → substitute/room/reschedule/cancel, day overview, revoke),
  faculty & student home, weekly effective timetable, leave, availability, electives, directory, notifications.

## Phase 4 — AI, reports, exports, finalisation ✅
- `apps.ai`: provider-independent adapter (OpenAI-compatible; OpenAI/Groq/Gemini), optional. Setup assistant:
  prompt or pasted JSON → dry-run validation with the manual-entry serializers → explicit `{"confirm": true}`.
  Chatbot: whitelisted read-only tools on the `readonly` DB alias (SELECT-only role, RLS by `app.institution_id`,
  read-only transactions, 5 s timeout); `/ai/tools/<name>/` quick answers work without AI.
- `apps.reports`: room utilisation, faculty workload, compliance (+ published hash integrity); PDF/Excel timetable
  exports, Excel reports, ICS export and private calendar feed.
- Deployment: Dockerfile (single origin, WhiteNoise, gunicorn), docker-compose (db roles init, redis, web, worker),
  `deploy/env.example`; CI adds read-only role, pip-audit, npm audit, `check --deploy`, Docker build.
- UI: AI setup assistant, Ask (chat + quick answers), Reports, PDF/Excel/ICS buttons, calendar subscription.

## Latest verification (2026-11-28, executed in the cloud container)
- Backend `pytest`: **68 passed** (core engine + property tests, auth, tenant-leak suite, generation, editing/publishing,
  DB immutability/exclusion guards, substitutions/effective timetable, AI with real SELECT-only role, reports/exports).
- Frontend: typecheck ✅, vitest **3 passed**, production build ✅.
- Security: `pip-audit` and `npm audit --omit=dev` → 0 known vulnerabilities; `check --deploy` → only HSTS
  subdomain/preload notices (opt-in via `DJANGO_HSTS_SUBDOMAINS`/`DJANGO_HSTS_PRELOAD`).
- Browser (Playwright) runs: login/session restore, generate → drag-and-drop move → undo, publish, absence →
  ranked substitute → student notification, faculty leave, reports, quick answers, setup assistant confirm,
  PDF and ICS downloads.
- Production path: built SPA + `collectstatic` + gunicorn with `DEBUG=0` serves SPA routes, assets and API.
- GitHub Actions CI (run 7, commit 159db82): backend (read-only role, pip-audit, `check --deploy`, pytest),
  frontend (npm audit, typecheck, tests, build) and **Docker image build** all green. A day-swap test that depended
  on the solver's particular timetable failed once in CI and was made solver-independent (commit 7ca3370).
- Not verified: live AI provider calls (no API key configured; covered by tests with a scripted provider).

## Remaining / suggested next steps
- Configure an AI key (`AI_PROVIDER`, `AI_API_KEY`) and try the assistant/chatbot against a real provider.
- Choose hosting, then deploy with `docker compose` behind TLS.
- Optional: e-mail delivery for notifications, CSV bulk import, per-batch gap report, optional CSP header.

## Next task
Merge PR #1 after review, then deploy (see README → Deploy) and set the AI provider key if AI features are wanted.
