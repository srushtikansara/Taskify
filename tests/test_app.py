import datetime as dt, os, tempfile
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")
from fastapi.testclient import TestClient
from app.main import app
from app.extractor import extract_rules, parse_date

TODAY = dt.date(2026, 12, 19)  # a Saturday

def test_dates():
    assert parse_date("by tomorrow", TODAY) == "2026-12-20"
    assert parse_date("by Friday", TODAY) == "2026-12-25"
    assert parse_date("due 2026-12-30", TODAY) == "2026-12-30"
    assert parse_date("by Dec 28", TODAY) == "2026-12-28"
    assert parse_date("by end of week", TODAY) == "2026-12-25"
    assert parse_date("no date here", TODAY) is None

def test_extractor():
    notes = """Decision: ship it.
Action: Priya to finalise wireframes by Friday
Rahul will fix the signup API timeout ASAP, due tomorrow
- Meera to prepare the deck by 2026-12-24
We discussed pricing at length.
Rahul - set up CI caching (due Wednesday)"""
    t = extract_rules(notes, ["Priya Sharma", "Rahul Verma", "Meera Iyer"], TODAY)
    assert len(t) == 4
    assert t[0]["owner_name"] == "Priya Sharma" and t[0]["deadline"] == "2026-12-25"
    assert t[1]["priority"] == "high" and t[1]["deadline"] == "2026-12-20"
    assert t[2]["deadline"] == "2026-12-24"
    assert all(x["title"] for x in t)

def test_flow_and_authz():
    with TestClient(app) as c:
        assert c.get("/api/tasks").status_code == 401
        tok = lambda e: {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": e, "password": "demo1234"}).json()["token"]}
        admin, priya, rahul = tok("admin@tcules.com"), tok("priya@tcules.com"), tok("rahul@tcules.com")
        assert c.post("/api/auth/login", json={"email": "admin@tcules.com", "password": "bad"}).status_code == 401
        tasks = c.get("/api/tasks", headers=priya).json()
        assert len(tasks) >= 10
        mine = [t for t in c.get("/api/tasks?mine=true", headers=priya).json()]
        assert mine and all(t["owner_display"] == "Priya Sharma" for t in mine)
        # member can edit own task, not someone else's
        other = next(t for t in tasks if t["owner_display"] == "Rahul Verma")
        assert c.patch(f"/api/tasks/{other['id']}", json={"status": "done"}, headers=priya).status_code == 403
        assert c.patch(f"/api/tasks/{mine[0]['id']}", json={"status": "in_progress"}, headers=priya).status_code == 200
        assert c.patch(f"/api/tasks/{other['id']}", json={"status": "in_progress"}, headers=admin).status_code == 200
        # extract preview then save
        ex = c.post("/api/extract", json={"notes": "Meera to send the report by Friday"}, headers=rahul).json()
        assert ex["tasks"][0]["owner_id"]
        r = c.post("/api/meetings", json={"title": "T", "notes": "n", "tasks": ex["tasks"]}, headers=rahul)
        assert r.json()["tasks_created"] == 1
        # activity trail records the change
        acts = c.get("/api/activity", headers=admin).json()
        assert any(a["action"] == "status_changed" for a in acts)
        s = c.get("/api/stats", headers=admin).json()
        assert s["total"] == s["todo"] + s["in_progress"] + s["done"]
        # register: members cannot change roles
        assert c.patch("/api/users/2/role?role=admin", headers=priya).status_code == 403

def test_llm_parse_and_fallback(monkeypatch):
    from app import extractor
    out = extractor.parse_llm_json('```json\n[{"title":"Send report","owner_name":"Meera","deadline":"2026-12-25","priority":"urgent"},{"title":""}]\n```')
    assert out == [{"title": "Send report", "owner_name": "Meera", "deadline": "2026-12-25", "priority": "medium", "status": "todo", "source_text": ""}]
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(extractor, "_call_gemini", lambda p: (_ for _ in ()).throw(RuntimeError("down")))
    tasks, engine = extractor.extract("Priya to ship it by Friday", ["Priya Sharma"], mode="llm")
    assert engine == "rules" and tasks            # graceful fallback
    monkeypatch.setattr(extractor, "_call_gemini", lambda p: '[{"title":"Ship it","owner_name":"Priya Sharma","deadline":null,"priority":"high"}]')
    tasks, engine = extractor.extract("anything", ["Priya Sharma"], mode="llm")
    assert engine == "llm" and tasks[0]["priority"] == "high"

def test_gemini_path_mocked(monkeypatch):
    import httpx, json
    from app import extractor
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    class R:
        def raise_for_status(self): pass
        def json(self): return {"candidates": [{"content": {"parts": [{"text": json.dumps([{"title": "Send report", "owner_name": "Priya", "deadline": "2026-12-25", "priority": "urgent"}])}]}}]}
    monkeypatch.setattr(httpx, "post", lambda *a, **k: R())
    tasks, engine = extractor.extract("anything", ["Priya Sharma"], mode="llm")
    assert engine == "llm" and tasks[0]["priority"] == "medium" and tasks[0]["deadline"] == "2026-12-25"
    monkeypatch.setattr(httpx, "post", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    assert extractor.extract("Priya to send the report by Friday", ["Priya Sharma"], mode="llm")[1] == "rules"
