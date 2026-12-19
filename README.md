# Tcules Meeting Action Tracker - Meeting Action Tracker

FastAPI + SQLite + vanilla-JS SPA (no build step). Paste meeting notes -> auto-extract tasks, owners, deadlines -> review -> track on a Kanban board with an activity feed. JWT auth with admin/member roles.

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
