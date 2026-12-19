"""Phase 1 - Authentication (JWT) and authorization (admin / member, owner-based edit rights)."""
import os, hashlib, hmac, secrets, time
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .db import db  # noqa: importing db also loads .env

SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me-please-use-32-bytes-min")
TOKEN_TTL = 60 * 60 * 24 * 7
bearer = HTTPBearer(auto_error=False)

def hash_password(pw: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 120_000).hex()
    return f"{salt}${h}"

def verify_password(pw: str, stored: str) -> bool:
    salt, h = stored.split("$")
    cand = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 120_000).hex()
    return hmac.compare_digest(cand, h)

def make_token(user_id: int) -> str:
    return jwt.encode({"sub": str(user_id), "exp": int(time.time()) + TOKEN_TTL}, SECRET, algorithm="HS256")

def current_user(cred: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    if not cred:
        raise HTTPException(401, "Not authenticated")
    try:
        uid = int(jwt.decode(cred.credentials, SECRET, algorithms=["HS256"])["sub"])
    except Exception:
        raise HTTPException(401, "Invalid or expired token")
    with db() as c:
        row = c.execute("SELECT id,email,name,role FROM users WHERE id=?", (uid,)).fetchone()
    if not row:
        raise HTTPException(401, "User no longer exists")
    return dict(row)

def require_admin(u: dict = Depends(current_user)) -> dict:
    if u["role"] != "admin":
        raise HTTPException(403, "Admin only")
    return u

def can_edit_task(user: dict, task: dict, meeting_creator_id: int | None) -> bool:
    """Admins edit anything. Members edit tasks they own, created, or from a meeting they created."""
    return (user["role"] == "admin" or task.get("owner_id") == user["id"]
            or task.get("created_by") == user["id"] or meeting_creator_id == user["id"])
