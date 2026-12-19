"""Dummy data: 4 users, 4 meetings, ~16 tasks and an activity trail."""
import datetime as dt
from .db import db, log
from .auth import hash_password
from .extractor import extract_rules

USERS = [("admin@tcules.com", "Aarav Admin", "admin"), ("priya@tcules.com", "Priya Sharma", "member"),
         ("rahul@tcules.com", "Rahul Verma", "member"), ("meera@tcules.com", "Meera Iyer", "member")]
PASSWORD = "demo1234"

MEETINGS = [
 ("Q1 Product Roadmap Sync", -9, """Attendees: Aarav, Priya, Rahul, Meera
Decision: ship the onboarding revamp before the pricing change.
Action: Priya to finalise the onboarding wireframes by Friday
Rahul will fix the signup API timeout ASAP, due tomorrow
Meera to prepare the competitor analysis deck by 2026-12-24
- Aarav to share the roadmap with leadership next Monday
Nice to have: Priya can look at dark mode whenever there is time"""),
 ("Sprint 42 Retrospective", -5, """What went well: faster reviews.
Action item: Rahul - set up CI caching (due Wednesday)
Action item: Meera - document the release checklist by end of week
Aarav will book a vendor call for next week
Priya to update the bug triage rota tomorrow"""),
 ("Customer Feedback Review", -2, """Customers want exports and better search.
TODO: Priya to draft the CSV export spec by Dec 28
Rahul needs to investigate the slow search queries urgently, by Monday
Meera will schedule five customer interviews by next Friday
Decision: postpone the mobile app to Q2."""),
 ("AI Features Kickoff", 0, """We agreed to prototype meeting summarisation.
Aarav to approve the LLM vendor budget by end of month
Rahul will build the extraction prototype by 2026-12-30
Priya to define evaluation metrics for extraction accuracy by next week
Meera to run a privacy review with legal before launch"""),
]

def seed():
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            return False
        ids = {}
        for email, name, role in USERS:
            cur = c.execute("INSERT INTO users(email,name,password_hash,role) VALUES(?,?,?,?)",
                            (email, name, hash_password(PASSWORD), role))
            ids[name] = cur.lastrowid
        names = list(ids)
        today = dt.date.today()
        statuses = ["done", "done", "in_progress", "todo", "todo", "in_progress", "todo"]
        n = 0
        for title, offset, notes in MEETINGS:
            mdate = (today + dt.timedelta(days=offset)).isoformat()
            creator = ids["Aarav Admin"]
            mid = c.execute("INSERT INTO meetings(title,meeting_date,notes,created_by) VALUES(?,?,?,?)",
                            (title, mdate, notes, creator)).lastrowid
            log(c, creator, "meeting_created", title, mid)
            for t in extract_rules(notes, names, today + dt.timedelta(days=offset)):
                owner_id = ids.get(t["owner_name"])
                status = statuses[n % len(statuses)] if offset < 0 else "todo"
                tid = c.execute("""INSERT INTO tasks(meeting_id,title,owner_id,owner_name,deadline,priority,status,source_text,created_by)
                    VALUES(?,?,?,?,?,?,?,?,?)""", (mid, t["title"], owner_id, t["owner_name"], t["deadline"],
                    t["priority"], status, t["source_text"], creator)).lastrowid
                log(c, creator, "task_extracted", t["title"], mid, tid)
                if status != "todo":
                    log(c, owner_id or creator, "status_changed", f"{t['title']}: todo → {status}", mid, tid)
                n += 1
        return True
