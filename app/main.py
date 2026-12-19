"""Phase 2 - REST API. One FastAPI service also serves the SPA from /static."""
import datetime as dt, os
from typing import Literal, Optional
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from .db import db, init_db, log
from .auth import current_user, require_admin, hash_password, verify_password, make_token, can_edit_task
from .extractor import extract, llm_available
from .seed import seed

from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(_):
    init_db()
    if os.getenv("SEED_DEMO", "1") == "1":
        seed()
    yield

app = FastAPI(title="Meeting Action Tracker", version="1.0", lifespan=lifespan)

# ---------- schemas ----------
class Register(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: str = Field(min_length=2, max_length=60)
    password: str = Field(min_length=6, max_length=100)
class Login(BaseModel):
    email: str
    password: str
class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    owner_id: Optional[int] = None
    owner_name: str = ""
    deadline: Optional[str] = None
    priority: Literal["low", "medium", "high"] = "medium"
    status: Literal["todo", "in_progress", "done"] = "todo"
    source_text: str = ""
class TaskPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    description: Optional[str] = None
    owner_id: Optional[int] = None
    owner_name: Optional[str] = None
    deadline: Optional[str] = None
    priority: Optional[Literal["low", "medium", "high"]] = None
    status: Optional[Literal["todo", "in_progress", "done"]] = None
class ExtractIn(BaseModel):
    notes: str = Field(min_length=3, max_length=20000)
    mode: Literal["rules", "llm"] = "rules"
class MeetingIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    meeting_date: str = Field(default_factory=lambda: dt.date.today().isoformat())
    notes: str = Field(min_length=1, max_length=20000)
    tasks: list[TaskIn] = []

# ---------- helpers ----------
def _users(c): return [dict(r) for r in c.execute("SELECT id,name,email,role FROM users ORDER BY name")]
def _resolve_owner(c, owner_id, owner_name):
    if owner_id:
        r = c.execute("SELECT id,name FROM users WHERE id=?", (owner_id,)).fetchone()
        if not r: raise HTTPException(400, "Unknown owner_id")
        return r["id"], r["name"]
    if owner_name:
        r = c.execute("SELECT id,name FROM users WHERE lower(name)=lower(?) OR lower(name) LIKE lower(?)",
                      (owner_name, owner_name.split()[0] + " %")).fetchone()
        if r: return r["id"], r["name"]
    return None, owner_name or ""
def _task_row(r, today):
    d = dict(r)
    d["overdue"] = bool(d["deadline"] and d["status"] != "done" and d["deadline"] < today)
    return d
TASK_SQL = """SELECT t.*, m.title AS meeting_title, m.created_by AS meeting_creator, u.name AS owner_display
              FROM tasks t LEFT JOIN meetings m ON m.id=t.meeting_id LEFT JOIN users u ON u.id=t.owner_id"""

# ---------- auth ----------
@app.post("/api/auth/register")
def register(b: Register):
    with db() as c:
        if c.execute("SELECT 1 FROM users WHERE email=?", (b.email.lower(),)).fetchone():
            raise HTTPException(409, "Email already registered")
        first = c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        uid = c.execute("INSERT INTO users(email,name,password_hash,role) VALUES(?,?,?,?)",
                        (b.email.lower(), b.name.strip(), hash_password(b.password), "admin" if first else "member")).lastrowid
        log(c, uid, "user_registered", b.name)
    return {"token": make_token(uid)}

@app.post("/api/auth/login")
def login(b: Login):
    with db() as c:
        r = c.execute("SELECT * FROM users WHERE email=?", (b.email.lower(),)).fetchone()
    if not r or not verify_password(b.password, r["password_hash"]):
        raise HTTPException(401, "Invalid email or password")
    return {"token": make_token(r["id"])}

@app.get("/api/me")
def me(u=Depends(current_user)): return u

@app.get("/api/users")
def users(u=Depends(current_user)):
    with db() as c: return _users(c)

@app.patch("/api/users/{uid}/role")
def set_role(uid: int, role: Literal["admin", "member"], a=Depends(require_admin)):
    with db() as c:
        if not c.execute("UPDATE users SET role=? WHERE id=?", (role, uid)).rowcount: raise HTTPException(404, "No such user")
        log(c, a["id"], "role_changed", f"user {uid} → {role}")
    return {"ok": True}

# ---------- extraction ----------
@app.post("/api/extract")
def extract_preview(b: ExtractIn, u=Depends(current_user)):
    """Preview only - nothing is saved until the user reviews and confirms."""
    with db() as c: names = [x["name"] for x in _users(c)]
    tasks, used = extract(b.notes, names, b.mode)
    for t in tasks:
        t["owner_id"] = None
        with db() as c: t["owner_id"], t["owner_name"] = _resolve_owner(c, None, t["owner_name"])
    return {"tasks": tasks, "engine": used, "llm_available": llm_available()}

# ---------- meetings ----------
@app.post("/api/meetings")
def create_meeting(b: MeetingIn, u=Depends(current_user)):
    with db() as c:
        mid = c.execute("INSERT INTO meetings(title,meeting_date,notes,created_by) VALUES(?,?,?,?)",
                        (b.title, b.meeting_date, b.notes, u["id"])).lastrowid
        log(c, u["id"], "meeting_created", b.title, mid)
        for t in b.tasks:
            oid, oname = _resolve_owner(c, t.owner_id, t.owner_name)
            tid = c.execute("""INSERT INTO tasks(meeting_id,title,description,owner_id,owner_name,deadline,priority,status,source_text,created_by)
                VALUES(?,?,?,?,?,?,?,?,?,?)""", (mid, t.title, t.description, oid, oname, t.deadline, t.priority,
                t.status, t.source_text, u["id"])).lastrowid
            log(c, u["id"], "task_created", t.title, mid, tid)
    return {"id": mid, "tasks_created": len(b.tasks)}

@app.get("/api/meetings")
def meetings(u=Depends(current_user)):
    with db() as c:
        rows = c.execute("""SELECT m.*, u.name AS creator,
              (SELECT COUNT(*) FROM tasks WHERE meeting_id=m.id) AS total,
              (SELECT COUNT(*) FROM tasks WHERE meeting_id=m.id AND status='done') AS done
              FROM meetings m JOIN users u ON u.id=m.created_by ORDER BY m.meeting_date DESC, m.id DESC""").fetchall()
    return [dict(r) for r in rows]

@app.delete("/api/meetings/{mid}")
def del_meeting(mid: int, u=Depends(current_user)):
    with db() as c:
        m = c.execute("SELECT * FROM meetings WHERE id=?", (mid,)).fetchone()
        if not m: raise HTTPException(404, "Not found")
        if u["role"] != "admin" and m["created_by"] != u["id"]: raise HTTPException(403, "Only the meeting creator or an admin can delete it")
        c.execute("DELETE FROM meetings WHERE id=?", (mid,))
        log(c, u["id"], "meeting_deleted", m["title"])
    return {"ok": True}

# ---------- tasks ----------
@app.get("/api/tasks")
def list_tasks(mine: bool = False, status: Optional[str] = None, owner_id: Optional[int] = None,
               meeting_id: Optional[int] = None, q: Optional[str] = None, priority: Optional[str] = None,
               overdue: bool = False, u=Depends(current_user)):
    sql, args = TASK_SQL + " WHERE 1=1", []
    if mine: sql += " AND t.owner_id=?"; args.append(u["id"])
    if owner_id: sql += " AND t.owner_id=?"; args.append(owner_id)
    if status: sql += " AND t.status=?"; args.append(status)
    if meeting_id: sql += " AND t.meeting_id=?"; args.append(meeting_id)
    if priority: sql += " AND t.priority=?"; args.append(priority)
    if q: sql += " AND (t.title LIKE ? OR t.owner_name LIKE ?)"; args += [f"%{q}%"] * 2
    sql += " ORDER BY CASE t.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, t.deadline IS NULL, t.deadline"
    today = dt.date.today().isoformat()
    with db() as c: rows = [_task_row(r, today) for r in c.execute(sql, args)]
    for r in rows:
        r["can_edit"] = can_edit_task(u, r, r["meeting_creator"])
    return [r for r in rows if r["overdue"]] if overdue else rows

@app.post("/api/tasks")
def add_task(b: TaskIn, meeting_id: Optional[int] = None, u=Depends(current_user)):
    with db() as c:
        oid, oname = _resolve_owner(c, b.owner_id, b.owner_name)
        tid = c.execute("""INSERT INTO tasks(meeting_id,title,description,owner_id,owner_name,deadline,priority,status,source_text,created_by)
            VALUES(?,?,?,?,?,?,?,?,?,?)""", (meeting_id, b.title, b.description, oid, oname, b.deadline, b.priority,
            b.status, b.source_text, u["id"])).lastrowid
        log(c, u["id"], "task_created", b.title, meeting_id, tid)
    return {"id": tid}

@app.patch("/api/tasks/{tid}")
def patch_task(tid: int, b: TaskPatch, u=Depends(current_user)):
    with db() as c:
        row = c.execute(TASK_SQL + " WHERE t.id=?", (tid,)).fetchone()
        if not row: raise HTTPException(404, "Task not found")
        if not can_edit_task(u, dict(row), row["meeting_creator"]):
            raise HTTPException(403, "Only the task owner, its creator, the meeting creator or an admin can edit this task")
        data = b.model_dump(exclude_unset=True)
        if "owner_id" in data or "owner_name" in data:
            data["owner_id"], data["owner_name"] = _resolve_owner(c, data.get("owner_id"), data.get("owner_name", ""))
        if not data: return {"ok": True}
        changes = [f"{k}: {row[k] or '—'} → {v or '—'}" for k, v in data.items() if k != "owner_id" and row[k] != v]
        sets = ", ".join(f"{k}=?" for k in data) + ", updated_at=CURRENT_TIMESTAMP"
        c.execute(f"UPDATE tasks SET {sets} WHERE id=?", [*data.values(), tid])
        if changes:
            action = "status_changed" if "status" in data and row["status"] != data["status"] else "task_updated"
            log(c, u["id"], action, f"{row['title']} — " + "; ".join(changes), row["meeting_id"], tid)
    return {"ok": True}

@app.delete("/api/tasks/{tid}")
def del_task(tid: int, u=Depends(current_user)):
    with db() as c:
        row = c.execute(TASK_SQL + " WHERE t.id=?", (tid,)).fetchone()
        if not row: raise HTTPException(404, "Task not found")
        if not can_edit_task(u, dict(row), row["meeting_creator"]): raise HTTPException(403, "Not allowed")
        c.execute("DELETE FROM tasks WHERE id=?", (tid,))
        log(c, u["id"], "task_deleted", row["title"], row["meeting_id"])
    return {"ok": True}

# ---------- dashboard / activity ----------
@app.get("/api/stats")
def stats(u=Depends(current_user)):
    today = dt.date.today().isoformat()
    with db() as c:
        by = {r["status"]: r["n"] for r in c.execute("SELECT status,COUNT(*) n FROM tasks GROUP BY status")}
        overdue = c.execute("SELECT COUNT(*) FROM tasks WHERE status!='done' AND deadline<?", (today,)).fetchone()[0]
        mine = c.execute("SELECT COUNT(*) FROM tasks WHERE owner_id=? AND status!='done'", (u["id"],)).fetchone()[0]
        unassigned = c.execute("SELECT COUNT(*) FROM tasks WHERE owner_id IS NULL AND status!='done'").fetchone()[0]
        workload = [dict(r) for r in c.execute("""SELECT COALESCE(u.name, NULLIF(t.owner_name,''), 'Unassigned') AS owner,
            SUM(t.status='todo') todo, SUM(t.status='in_progress') in_progress, SUM(t.status='done') done
            FROM tasks t LEFT JOIN users u ON u.id=t.owner_id GROUP BY 1 ORDER BY (todo+in_progress) DESC""")]
    total = sum(by.values())
    return {"todo": by.get("todo", 0), "in_progress": by.get("in_progress", 0), "done": by.get("done", 0), "total": total,
            "completion": round(100 * by.get("done", 0) / total) if total else 0, "overdue": overdue,
            "mine_open": mine, "unassigned": unassigned, "workload": workload}

@app.get("/api/activity")
def activity(limit: int = Query(40, le=200), task_id: Optional[int] = None, meeting_id: Optional[int] = None, u=Depends(current_user)):
    sql = "SELECT a.*, u.name AS user_name FROM activity a LEFT JOIN users u ON u.id=a.user_id WHERE 1=1"
    args = []
    if task_id: sql += " AND a.task_id=?"; args.append(task_id)
    if meeting_id: sql += " AND a.meeting_id=?"; args.append(meeting_id)
    with db() as c: return [dict(r) for r in c.execute(sql + " ORDER BY a.id DESC LIMIT ?", [*args, limit])]

@app.get("/api/health")
def health(): return {"status": "ok"}

STATIC = os.path.join(os.path.dirname(__file__), "..", "static")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
@app.get("/")
def index(): return FileResponse(os.path.join(STATIC, "index.html"))
