"""Phase 1 - SQLite storage. Plain sqlite3 keeps the service dependency-light and easy to deploy."""
import os, sqlite3
from dotenv import load_dotenv
load_dotenv()  # reads a local .env file if present; real environment variables still win
from contextlib import contextmanager

DB_PATH = os.getenv("DB_PATH", "tracker.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'member',          -- 'admin' | 'member'
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS meetings(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  meeting_date TEXT NOT NULL,
  notes TEXT NOT NULL,
  created_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  meeting_id INTEGER REFERENCES meetings(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  description TEXT DEFAULT '',
  owner_id INTEGER REFERENCES users(id),
  owner_name TEXT DEFAULT '',                   -- raw name when owner isn't a registered user
  deadline TEXT,                                 -- ISO date
  priority TEXT NOT NULL DEFAULT 'medium',       -- low | medium | high
  status TEXT NOT NULL DEFAULT 'todo',           -- todo | in_progress | done
  source_text TEXT DEFAULT '',                   -- sentence the task was extracted from
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(id),
  meeting_id INTEGER,
  task_id INTEGER,
  action TEXT NOT NULL,
  detail TEXT DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_tasks_owner ON tasks(owner_id);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_meeting ON tasks(meeting_id);
"""

def connect():
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    return c

@contextmanager
def db():
    c = connect()
    try:
        yield c
        c.commit()
    finally:
        c.close()

def init_db():
    with db() as c:
        c.executescript(SCHEMA)

def log(c, user_id, action, detail="", meeting_id=None, task_id=None):
    c.execute("INSERT INTO activity(user_id,meeting_id,task_id,action,detail) VALUES(?,?,?,?,?)",
              (user_id, meeting_id, task_id, action, detail))
