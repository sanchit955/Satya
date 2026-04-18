# models.py — User data models and simple SQLite storage
import sqlite3
import hashlib
import os
import uuid
from datetime import datetime
from typing import Optional, Dict, Any

DB_PATH = "satya_users.db"


# ─────────────────────────────────────────────────────────────
#  DATABASE INIT
# ─────────────────────────────────────────────────────────────
def init_db():
    """Create tables if they don't exist."""
    conn = sqlite3.connect(DB_PATH)
    cur  = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id         TEXT PRIMARY KEY,
            name       TEXT NOT NULL,
            email      TEXT NOT NULL UNIQUE,
            password   TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    # Optional: seed a demo account
    demo_pw = hash_password("demo1234")
    cur.execute("""
        INSERT OR IGNORE INTO users (id, name, email, password, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (str(uuid.uuid4()), "Demo User", "demo@satya.ai", demo_pw,
          datetime.utcnow().isoformat()))

    conn.commit()
    conn.close()
    print("[DB] Database initialized at:", DB_PATH)


# ─────────────────────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────────────────────
def hash_password(password: str) -> str:
    """Simple SHA-256 hash with a static salt.
    For production: use bcrypt or argon2.
    """
    salt   = "satya_secret_salt_v1"
    combo  = f"{salt}:{password}"
    return hashlib.sha256(combo.encode()).hexdigest()


def verify_password(plain: str, hashed: str) -> bool:
    return hash_password(plain) == hashed


# ─────────────────────────────────────────────────────────────
#  USER CRUD
# ─────────────────────────────────────────────────────────────
def create_user(name: str, email: str, password: str) -> Optional[Dict[str, Any]]:
    """
    Create a new user. Returns user dict or None if email exists.
    """
    user_id = str(uuid.uuid4())
    pw_hash = hash_password(password)
    now     = datetime.utcnow().isoformat()

    try:
        conn = sqlite3.connect(DB_PATH)
        cur  = conn.cursor()
        cur.execute(
            "INSERT INTO users (id, name, email, password, created_at) VALUES (?,?,?,?,?)",
            (user_id, name, email.lower().strip(), pw_hash, now)
        )
        conn.commit()
        conn.close()
        return {"id": user_id, "name": name, "email": email.lower().strip()}
    except sqlite3.IntegrityError:
        # Email already exists
        return None
    except Exception as exc:
        print(f"[DB ERROR] create_user: {exc}")
        return None


def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    """Fetch user row by email."""
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cur  = conn.cursor()
        cur.execute("SELECT * FROM users WHERE email = ?", (email.lower().strip(),))
        row  = cur.fetchone()
        conn.close()
        if row:
            return dict(row)
        return None
    except Exception as exc:
        print(f"[DB ERROR] get_user_by_email: {exc}")
        return None


def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    """Fetch user row by ID."""
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cur  = conn.cursor()
        cur.execute("SELECT * FROM users WHERE id = ?", (user_id,))
        row  = cur.fetchone()
        conn.close()
        if row:
            return dict(row)
        return None
    except Exception as exc:
        print(f"[DB ERROR] get_user_by_id: {exc}")
        return None