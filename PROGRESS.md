# Progress

## Status (final delivery, 2026-11-28)

All four phases are implemented and were re-verified end to end in an audit. Every item below marked ✅ was
exercised by automated tests or by a browser run against the real backend; nothing is mocked except the AI provider.

| Area | Status | How it was verified |
|---|---|---|
| Auth, 4 roles, invitations, JWT refresh cookie, password change | ✅ | pytest (`apps/accounts`), browser (login, session restore, password change) |
| Institution isolation | ✅ | tenant-leak suite + API sweep: every route × admin/faculty/student/other-institution admin |
| Data management (all setup screens) | ✅ | browser: create/edit/delete, every edit form saved unchanged, refusal of in-use deletes |
| Scheduling policies, computed period times | ✅ | pytest (time grid, shift preview), browser (shift preview) |
| Shared validator, clock-minute clashes, unaligned shifts | ✅ | `timetable_core` tests incl. property tests; solver output always re-validated |
| CP-SAT generation, preflight, infeasibility diagnosis, locks | ✅ | pytest (core + API), browser (generate with progress) |
| Faculty unavailability and **room unavailability** | ✅ | pytest: solver never uses closed rooms/unavailable faculty; added-later rules detected and repaired |
| Faculty/room/batch clash rejection in the editor | ✅ | `test_scenarios.py` provokes each clash through the changeset API (422, nothing saved) |
| Drag-and-drop editing, swap, lock, undo/redo | ✅ | pytest (changesets) + browser (drag → saved → undo) |
| Draft → publish → rollback → clone → diff; publish refused with hard violations | ✅ | pytest (`test_editing.py`, `test_scenarios.py`) |
| Published versions immutable | ✅ | API returns 409; PostgreSQL triggers reject UPDATE/DELETE (pytest) |
| Emergency substitutions, effective timetable, notifications | ✅ | pytest (`apps/substitutions`), browser (absence → substitute → student notified) |
| Faculty and student portals | ✅ | pytest (`/me/*`), browser (all portal pages, leave, availability, ICS, calendar link) |
| AI setup assistant (confirm before save) | ✅ | pytest with a scripted provider; browser (paste JSON → review → confirm) |
| Chatbot read-only | ✅ | pytest against the real SELECT-only role: writes and `accounts_user` access denied, other institutions invisible |
| Reports, PDF/Excel/ICS exports | ✅ | pytest (file signatures, ICS line folding), browser downloads |
| Production serving (gunicorn, WhiteNoise, CSP) | ✅ | `DEBUG=0` run: SPA routes, static assets, CSP header, app works in a browser under the CSP |
| Docker image | ✅ in CI | built, booted against PostgreSQL + Redis and smoke-tested in GitHub Actions (not buildable in this container: Docker Hub HTTP 429) |
| Cloud deployment config (Render Blueprint, start script, health checks) | ✅ prepared | start script run here as an unprivileged user against a fresh database: migrations, read-only role, superuser, demo data, worker, gunicorn; smoke test passed including generation through the worker |
| Live cloud deployment | ⏳ needs owner action | requires a Render account sign-in and merging PR #1 (see README → Deploy); no live URL exists yet |

## Issues found and fixed in the audit

1. **Deleting a record still in use crashed with HTTP 500** (8 resources, e.g. a room used by a timetable).
   Now a 409 explaining what uses it (`apps/tenancy/api.py::safe_delete`), shown as an error toast.
2. **Sign-in was not rate limited** (`throttle_scope` had no throttle class). Now: per-account sign-in limit
   (10/min), per-IP sign-in/sign-up (120/min, campus NAT friendly), refresh (600/min), shared across workers via Redis.
3. **Editing any record with an empty optional text field failed** ("This field may not be null") because the form
   sent `null`. Fixed in `ResourcePage.tsx`, with a unit test; every edit form was then saved in the browser.
4. **Room unavailability was missing** (required "unavailable room constraints"): added model, API, validator rule,
   solver blocking, preflight explanation, free-room filtering (editor, substitutions, chatbot) and a Rooms-page editor.
5. **Phone layout overflowed** on every page (header) and badly on Substitutions (grid column min-width). Fixed;
   a crawl of every route for every role at 375 px and 1366 px now finds no overflow, runtime or API errors.
6. **No success feedback** on saves/deletes/publishing: added toasts for all mutations, error toasts for refusals.
7. **Change-password API had no screen**: added a Profile page.
8. **Hardening:** CSP on the app page (inline theme script moved to a file), faculty phone numbers admin-only,
   `seed_demo` refuses the default password when `DEBUG=0`.
9. **Tests depending on one particular generated timetable** (failed in CI once): rewritten; solver-dependent
   suites pass with 1, 2, 3, 4, 6 and 8 solver workers.

## Final delivery fixes

10. **Locking one elective option blocked regeneration** (preflight reported a false "options not synchronised"
    conflict; CI caught it intermittently). Fixed; the lock test now always covers an elective, and inconsistent
    elective locks get their own explanation.
11. **Creating a non-superuser without an institution in Django admin raised a 500**; now a form error.
12. **Production image could not queue generations** (HTTP 500): Celery's Redis transport needs `packaging`, which
    only the development tools had installed. Caught by the new CI container smoke test; reproduced with a clean
    production-only install, fixed in `pyproject.toml`, and re-verified there (generation through the worker passes).
13. **Deployment readiness:** `DATABASE_URL` support, health check that works behind platform proxies (200/503 with
    database and Redis status), JSON error responses for the API, automatic read-only role setup, recovery of
    generation jobs interrupted by restarts, superuser/demo creation from environment variables, gunicorn without a
    home-directory control socket, Docker `HEALTHCHECK`, Render Blueprint, `deploy/smoke_test.py` (also run in CI).

## Latest verification (executed in this container)

- Backend: `ruff` clean, `makemigrations --check` clean, `manage.py check` clean, **pytest 93 passed** on a freshly
  created database (all migrations applied from scratch), with CI's 2 solver workers.
- Frontend: typecheck ✅, vitest **4 passed**, production build ✅, `npm audit --omit=dev` 0 vulnerabilities.
- Browser (Playwright, real backend): route crawl for 3 roles × 2 viewports; CRUD + toasts; generate → drag move →
  undo; substitution desk → notifications; portals; reports; quick answers; setup assistant; PDF/ICS downloads;
  password change; production mode under CSP.
- Repository: no `.env`, keys or credentials committed (only `backend/.env.example` with development defaults).

## Remaining limitations

- **Not deployed to a live URL yet**: deploying needs the repository owner to sign in to Render and approve the
  Blueprint (and merge PR #1 so it is on `main`). This environment cannot reach render.com, so `render.yaml` could not
  be checked against Render's live documentation; it uses standard Blueprint fields and deploys the same image that
  CI boots and smoke-tests.
- **Free-tier hosting limits** (Render): service sleeps when idle, free PostgreSQL expires after 30 days, little CPU.
- **Live AI provider not exercised**: no API key is configured here. AI paths are tested with a scripted provider;
  set `AI_PROVIDER`/`AI_API_KEY` to use a real one. Everything works with AI disabled.
- Notifications are in-app only (no e-mail/SMS delivery).
- Room closures are weekly; a one-off closure on a single date is handled with a per-date room change (substitutions).
- Combined classes and electives require batches whose shift periods coincide (preflight explains when they don't).
- Solver scale: 40 batches / 764 sessions solve to a verified timetable in 60 s on 4 cores; larger institutions need a
  longer time limit or more worker CPU.
- No CSV import; bulk entry is via the setup assistant's JSON proposal (works without AI).
- Browser end-to-end checks were run here but are not part of CI.
- English-only UI.

## Next task

Merge PR #1, then deploy with the Render button in README → "Deploy to the cloud" and run `deploy/smoke_test.py`
against the new URL.
