# Progress

## Status (audit of 2026-11-28)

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
| Docker image | ✅ in CI | builds in GitHub Actions; not buildable inside this container (Docker Hub HTTP 429) |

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

## Latest verification (executed in this container)

- Backend: `ruff` clean, `makemigrations --check` clean, `manage.py check` clean, **pytest 88 passed** on a freshly
  created database (all migrations applied from scratch), with CI's 2 solver workers.
- Frontend: typecheck ✅, vitest **4 passed**, production build ✅, `npm audit --omit=dev` 0 vulnerabilities.
- Browser (Playwright, real backend): route crawl for 3 roles × 2 viewports; CRUD + toasts; generate → drag move →
  undo; substitution desk → notifications; portals; reports; quick answers; setup assistant; PDF/ICS downloads;
  password change; production mode under CSP.
- Repository: no `.env`, keys or credentials committed (only `backend/.env.example` with development defaults).

## Remaining limitations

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

Review and merge PR #1, deploy with `docker compose` behind TLS (README → Deploy), and optionally configure an AI key.
