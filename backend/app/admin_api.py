from __future__ import annotations

import asyncio
import hashlib
import re
import secrets
import shutil
import tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends, File, Form, Header, HTTPException, UploadFile

from . import database

router = APIRouter(prefix="/api/admin", tags=["administrator"])
PBKDF2_ITERATIONS = 310_000
SESSION_HOURS = 12


def initialize_admin_schema() -> None:
    with database.connect() as connection:
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS admin_credentials (
            id INTEGER PRIMARY KEY CHECK(id=1),
            salt TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS admin_sessions (
            token_hash TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS admin_login_guard (
            id INTEGER PRIMARY KEY CHECK(id=1),
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT NOT NULL DEFAULT ''
        );
        """)
        connection.execute("INSERT OR IGNORE INTO admin_login_guard(id) VALUES (1)")
        connection.commit()


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ITERATIONS
    ).hex()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def admin_is_configured() -> bool:
    return database.fetch_one("SELECT id FROM admin_credentials WHERE id=1") is not None


def require_admin(authorization: str = Header(default="")) -> dict:
    scheme, _, token = authorization.partition(" ")
    if scheme.casefold() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="Administrator login required")
    session = database.fetch_one(
        "SELECT * FROM admin_sessions WHERE token_hash=?",
        (hash_token(token.strip()),),
    )
    if not session:
        raise HTTPException(status_code=401, detail="Administrator session is invalid or expired")
    expires_at = datetime.fromisoformat(session["expires_at"])
    if expires_at <= datetime.now(timezone.utc):
        database.execute("DELETE FROM admin_sessions WHERE token_hash=?", (session["token_hash"],))
        raise HTTPException(status_code=401, detail="Administrator session expired. Sign in again.")
    return {"token_hash": session["token_hash"], "expires_at": session["expires_at"]}


@router.get("/status")
def get_admin_status(authorization: str = Header(default="")):
    authenticated = False
    if authorization:
        try:
            require_admin(authorization)
            authenticated = True
        except HTTPException:
            authenticated = False
    return {"configured": admin_is_configured(), "authenticated": authenticated}


@router.post("/setup", status_code=201)
def setup_admin(payload: dict = Body(...)):
    if admin_is_configured():
        raise HTTPException(status_code=409, detail="Administrator password has already been configured")
    password = str(payload.get("password", ""))
    if len(password) < 12:
        raise HTTPException(status_code=422, detail="Use an administrator password with at least 12 characters")
    if len(password) > 128:
        raise HTTPException(status_code=422, detail="Administrator password cannot exceed 128 characters")
    salt = secrets.token_bytes(32).hex()
    database.execute(
        "INSERT INTO admin_credentials(id, salt, password_hash) VALUES (1, ?, ?)",
        (salt, hash_password(password, salt)),
    )
    return {"success": True, "configured": True}


@router.post("/login")
def login_admin(payload: dict = Body(...)):
    if not admin_is_configured():
        raise HTTPException(status_code=409, detail="Set the administrator password first")
    now = datetime.now(timezone.utc)
    guard = database.fetch_one("SELECT * FROM admin_login_guard WHERE id=1")
    if guard and guard["locked_until"]:
        locked_until = datetime.fromisoformat(guard["locked_until"])
        if locked_until > now:
            remaining = max(1, int((locked_until - now).total_seconds()))
            raise HTTPException(status_code=429, detail=f"Too many attempts. Try again in {remaining} seconds.")

    credential = database.fetch_one("SELECT * FROM admin_credentials WHERE id=1")
    supplied = str(payload.get("password", ""))
    if not secrets.compare_digest(hash_password(supplied, credential["salt"]), credential["password_hash"]):
        attempts = (guard["failed_attempts"] if guard else 0) + 1
        delay = min(900, 2 ** min(attempts, 9)) if attempts >= 5 else 0
        locked_until = (now + timedelta(seconds=delay)).isoformat() if delay else ""
        database.execute(
            "UPDATE admin_login_guard SET failed_attempts=?, locked_until=? WHERE id=1",
            (attempts, locked_until),
        )
        raise HTTPException(status_code=401, detail="Incorrect administrator password")
    database.execute("UPDATE admin_login_guard SET failed_attempts=0, locked_until='' WHERE id=1")
    token = secrets.token_urlsafe(48)
    created = now.isoformat()
    expires = (now + timedelta(hours=SESSION_HOURS)).isoformat()
    database.execute(
        "INSERT INTO admin_sessions(token_hash, created_at, expires_at) VALUES (?, ?, ?)",
        (hash_token(token), created, expires),
    )
    return {"success": True, "token": token, "expires_at": expires, "expires_in_hours": SESSION_HOURS}


@router.post("/logout")
def logout_admin(session: dict = Depends(require_admin)):
    database.execute("DELETE FROM admin_sessions WHERE token_hash=?", (session["token_hash"],))
    return {"success": True}


@router.post("/change-password")
def change_admin_password(payload: dict = Body(...), session: dict = Depends(require_admin)):
    current = str(payload.get("current_password", ""))
    new = str(payload.get("new_password", ""))
    credential = database.fetch_one("SELECT * FROM admin_credentials WHERE id=1")
    if not secrets.compare_digest(hash_password(current, credential["salt"]), credential["password_hash"]):
        raise HTTPException(status_code=401, detail="Current administrator password is incorrect")
    if len(new) < 12 or len(new) > 128:
        raise HTTPException(status_code=422, detail="New password must contain 12–128 characters")
    salt = secrets.token_bytes(32).hex()
    database.execute(
        "UPDATE admin_credentials SET salt=?, password_hash=?, created_at=CURRENT_TIMESTAMP WHERE id=1",
        (salt, hash_password(new, salt)),
    )
    database.execute("DELETE FROM admin_sessions")
    return {"success": True, "relogin_required": True}


@router.post("/models/import-upload")
async def import_gguf_from_browser(
    model_tag: str = Form(...),
    file: UploadFile = File(...),
    session: dict = Depends(require_admin),
):
    filename = Path(file.filename or "").name
    if Path(filename).suffix.casefold() not in {".gguf", ".ggml"}:
        raise HTTPException(status_code=415, detail="Choose a GGUF or GGML model file")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{1,48}", model_tag.strip()):
        raise HTTPException(status_code=422, detail="Model tag must use 2–49 letters, numbers, dots, underscores or hyphens")

    data_dir = database.get_data_dir()
    upload_dir = Path(tempfile.mkdtemp(prefix=".lore_model_upload_", dir=str(data_dir)))
    uploaded_path = upload_dir / ("model" + Path(filename).suffix.lower())
    total = 0
    maximum_bytes = 12 * 1024 * 1024 * 1024
    try:
        with uploaded_path.open("wb") as target:
            while True:
                chunk = await file.read(4 * 1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > maximum_bytes:
                    raise HTTPException(status_code=413, detail="The model file exceeds the 12 GB upload limit")
                await asyncio.to_thread(target.write, chunk)
        if total == 0:
            raise HTTPException(status_code=400, detail="The selected model file is empty")

        from .main import import_ollama_model
        result = await import_ollama_model({
            "gguf_path": str(uploaded_path),
            "model_tag": model_tag.strip(),
        })
        return result
    finally:
        await file.close()
        shutil.rmtree(upload_dir, ignore_errors=True)
