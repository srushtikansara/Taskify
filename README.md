# Tcules Meeting Action Tracker - Meeting Action Tracker

FastAPI + SQLite + vanilla-JS SPA (no build step). Paste meeting notes -> auto-extract tasks, owners, deadlines -> review -> track on a Kanban board with an activity feed. JWT auth with admin/member roles.

## System architecture

```mermaid
flowchart TD
    subgraph CLIENT["Frontend / Client (browser)"]
        L["Login / Register<br/>Tcules"] --> N["Meeting Notes<br/>paste or enter notes"]
        BOARD["Task Board<br/>To Do | In Progress | Completed<br/>shows task, owner, deadline"]
    end

    subgraph API["Backend - FastAPI (REST API + services)"]
        A["Authentication and Authorization<br/>JWT token, roles: admin / member<br/>checked on every request"]
        subgraph PROC["Processing - text extractor"]
            E1["1. Text extractor<br/>rules, or Gemini if key is set"]
            E2["2. Identify owner<br/>match name to a user"]
            E3["3. Identify task, deadline, priority"]
            E1 --> E2 --> E3
        end
        R["Review and confirm<br/>user edits extracted tasks"]
        A --> PROC
        PROC --> R
    end

    DB[("Database - SQLite<br/>users, meetings, tasks, activity log")]

    L -->|"credentials"| A
    N -->|"POST /api/extract"| A
    R -->|"POST /api/meetings"| DB
    BOARD <-->|"GET / PATCH /api/tasks"| A
    A <-->|"read / write"| DB
```

**Key decisions**
- **One FastAPI service** serves both the API and the web page, so there is a single thing to deploy.
- **Auth first:** every request carries a JWT, and the server checks the role. Members can edit only their own tasks, while admins can edit all of them.
- **Extractor is rule-based by default,** with an optional Gemini mode that falls back to rules on any error.
- **Human review before saving:** extracted tasks are shown as a preview, and nothing is stored until the user confirms.
- **Activity log:** every change is written to the database in the same transaction, giving a full audit trail.
- **Scales out:** the API is stateless (JWT), so it can run as multiple copies behind a load balancer with SQLite swapped for Postgres. More diagrams are in [ARCHITECTURE.md](ARCHITECTURE.md).

## Run locally
```bash
cp .env.example .env        # then edit .env (add GEMINI_API_KEY, JWT_SECRET)
pip install -r requirements.txt
uvicorn app.main:app --reload      # http://localhost:8000
pytest -q
```
Demo logins (password `demo1234`): `admin@tcules.com` (admin), `priya@tcules.com`, `rahul@tcules.com`, `meera@tcules.com` (members). The first user to register on an empty DB becomes admin.

## Env vars
| Var | Purpose |
|---|---|
| `JWT_SECRET` | **Set in production** (32+ chars) |
| `DB_PATH` | SQLite file path (default `tracker.db`) |
| `SEED_DEMO` | `1` seeds dummy data on an empty DB |
| `GEMINI_API_KEY` | Optional - enables "Extract with Gemini" (get one at aistudio.google.com). Falls back to rules on any error |
| `GEMINI_MODEL` | Optional, default `gemini-2.5-flash` |

## Deploy (Render, ~3 min)
1. Push this folder to a public GitHub repo.
2. Render -> New -> Blueprint -> pick the repo (uses `render.yaml`). Or New Web Service: build `pip install -r requirements.txt`, start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
3. Open the URL Render gives you. Docker works too: `docker build -t aft . && docker run -p 8000:8000 aft`.
Free-tier disks are ephemeral: data resets on redeploy and demo data is re-seeded, which is fine for an assessment.

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the architecture diagrams and [`DESIGN.md`](DESIGN.md) for the system-design canvas answers.
