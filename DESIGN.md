# System Design Canvas - Meeting Action Tracker (Tcules)

## Page 1 - Understand & Design

**Problem.** Decisions made in meetings die because action items, owners and deadlines live in free-form notes.
**Users.** Team members (own and update tasks), meeting organisers (capture notes), admins/managers (see everything, fix ownership).
**Core workflow (the thing that must work).** Paste notes -> extract tasks -> human review/edit -> save -> track on a To Do / In Progress / Completed board -> audit trail.

**Key decisions**
| Decision | Choice | Why |
|---|---|---|
| Extraction | Rule-based first (regex + date parser), optional LLM (Gemini) behind the same function, rules as fallback | Deterministic, free, testable and explainable; LLM adds recall on messy notes without making the product depend on an API key |
| Human-in-the-loop | Extraction returns a *preview*; nothing is saved until the user confirms | AI extraction is never 100% accurate; review is cheap, wrong tasks are costly |
| Auth | JWT bearer tokens, PBKDF2-SHA256 salted password hashes | Stateless, simple to scale horizontally |
| Authorization | Roles `admin`/`member`; a task is editable by its owner, its creator, the meeting creator or an admin; everyone can read | Matches "identify owner" requirement; enforced server-side, UI only mirrors it (`can_edit`) |
| Storage | SQLite (WAL) with indexed tasks table, behind a thin `db.py` | Zero-ops for a 45-min build; schema is portable to Postgres unchanged |
| Auditability | Append-only `activity` table written in the same transaction as every change | "Track activity of every meeting" - answers who changed what, when |
| Delivery | One FastAPI service serving API + static SPA | One deploy target, no CORS, no build step |

**Data model.** `users` 1-n `meetings` 1-n `tasks`; `activity` references user/meeting/task. Task = title, owner_id (+raw owner_name when the person is not a user), deadline, priority, status, source_text (the sentence it came from, for trust).

**API surface.** `POST /auth/register|login`, `POST /extract` (preview), `POST /meetings` (notes + confirmed tasks), `GET/PATCH/DELETE /tasks`, `GET /stats`, `GET /activity`.

## Page 2 - Scale, Risks & Next Steps

**Scaling path.** SQLite -> Postgres (swap connection, add pgbouncer); run N stateless API replicas behind a load balancer (JWT means no sticky sessions); move extraction to a background queue (Celery/RQ) when LLM calls get slow; cache `/stats`; add pagination on `/tasks` and `/activity`; per-team workspaces via a `team_id` column + row filtering.
**Risks & mitigations.** Wrong extraction -> preview + edit + source sentence shown. Name ambiguity (two Priyas) -> match to users, otherwise keep raw name and let the reviewer pick. LLM cost/leakage -> opt-in button, env-key only, no notes sent unless clicked. Free-tier ephemeral disk -> documented; use a persistent volume or Postgres for production. Secrets -> `JWT_SECRET` from env.
**Evaluation.** Unit tests for date parsing and extraction; API tests for authn/authz and the activity trail. Extraction quality measured as precision/recall on a labelled set of notes (next step).
**Next steps.** Email/Slack reminders for overdue tasks, calendar import (ICS) and transcript upload, recurring tasks, comments on tasks, team workspaces, an extraction eval harness.
