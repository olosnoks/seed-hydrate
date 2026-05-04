import os
import shutil
import time
from pathlib import Path

from psycopg import connect
from psycopg.rows import dict_row

SESSION_DIR = Path(os.getenv("SESSION_DIR") or "/app/sessions")
DATABASE_URL = os.getenv("DATABASE_URL")
DB_HOST = os.getenv("DB_HOST") or "postgres"
DB_PORT = os.getenv("DB_PORT") or "5432"
DB_NAME = os.getenv("DB_NAME") or "businesses"
DB_USER = os.getenv("DB_USER") or "admin"
DB_PASSWORD = os.getenv("DB_PASSWORD")


def get_conn():
    if DATABASE_URL:
        return connect(DATABASE_URL, row_factory=dict_row)
    if not DB_PASSWORD:
        raise RuntimeError("DB_PASSWORD is required when DATABASE_URL is not set")
    dsn = f"host={DB_HOST} port={DB_PORT} dbname={DB_NAME} user={DB_USER} password={DB_PASSWORD}"
    return connect(dsn, row_factory=dict_row)


def init_db():
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    sql = """
    CREATE TABLE IF NOT EXISTS businesses (
        business_id BIGINT PRIMARY KEY,
        name TEXT,
        type TEXT,
        status TEXT,
        create_date TEXT,
        prefix TEXT,
        fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS sessions (
        id BIGSERIAL PRIMARY KEY,
        profile_dir TEXT NOT NULL UNIQUE,
        status TEXT NOT NULL DEFAULT 'warm',
        success_count INTEGER NOT NULL DEFAULT 0,
        blocked_count INTEGER NOT NULL DEFAULT 0,
        failure_count INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        last_used_at TIMESTAMPTZ,
        cooldown_until TIMESTAMPTZ,
        notes TEXT
    );

    CREATE TABLE IF NOT EXISTS session_runs (
        id BIGSERIAL PRIMARY KEY,
        session_id BIGINT NOT NULL REFERENCES sessions(id),
        prefix TEXT NOT NULL,
        status TEXT NOT NULL,
        url TEXT,
        page_title TEXT,
        message TEXT,
        html_snippet TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );

    CREATE INDEX IF NOT EXISTS idx_sessions_status_cooldown
        ON sessions(status, cooldown_until, last_used_at);
    CREATE INDEX IF NOT EXISTS idx_session_runs_session_id_created_at
        ON session_runs(session_id, created_at);
    """
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(sql)
        conn.commit()


def reset_session_cooldowns():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE sessions SET cooldown_until = NULL, status = 'warm' WHERE status <> 'in_use' OR cooldown_until IS NOT NULL")
        conn.commit()


def get_or_create_sessions(n: int):
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) AS count FROM sessions")
        existing = cur.fetchone()["count"]
        for index in range(existing, n):
            profile_dir = str(SESSION_DIR / f"session_{index+1}")
            Path(profile_dir).mkdir(parents=True, exist_ok=True)
            cur.execute(
                "INSERT INTO sessions (profile_dir) VALUES (%s) ON CONFLICT (profile_dir) DO NOTHING",
                (profile_dir,),
            )
        conn.commit()


def acquire_session(timeout_seconds: int = 300):
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT * FROM sessions
                WHERE status = 'warm' AND (cooldown_until IS NULL OR cooldown_until <= NOW())
                ORDER BY last_used_at NULLS FIRST, id
                LIMIT 1
                FOR UPDATE SKIP LOCKED
                """
            )
            session = cur.fetchone()
            if session:
                cur.execute("UPDATE sessions SET status = 'in_use', last_used_at = NOW() WHERE id = %s", (session["id"],))
                conn.commit()
                session["status"] = "in_use"
                return session
        time.sleep(1)
    return None


def release_session(session_id: int):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE sessions SET status = 'warm' WHERE id = %s", (session_id,))
        conn.commit()


def mark_session_success(session_id: int):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE sessions SET success_count = success_count + 1, last_used_at = NOW(), status = 'warm' WHERE id = %s",
            (session_id,),
        )
        conn.commit()


def mark_session_blocked(session_id: int, message: str, cooldown_minutes: int):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE sessions
            SET blocked_count = blocked_count + 1,
                cooldown_until = NOW() + (%s || ' minutes')::interval,
                status = 'warm',
                notes = %s
            WHERE id = %s
            """,
            (cooldown_minutes, message[:1000], session_id),
        )
        conn.commit()


def mark_session_failure(session_id: int, message: str):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE sessions SET failure_count = failure_count + 1, status = 'warm', notes = %s WHERE id = %s",
            (message[:1000], session_id),
        )
        conn.commit()


def wipe_session_profile(profile_dir: str):
    shutil.rmtree(profile_dir, ignore_errors=True)
    os.makedirs(profile_dir, exist_ok=True)


def upsert_businesses(rows: list[dict]):
    if not rows:
        return 0
    sql = """
    INSERT INTO businesses (business_id, name, type, status, create_date, prefix)
    VALUES (%(business_id)s, %(name)s, %(type)s, %(status)s, %(create_date)s, %(prefix)s)
    ON CONFLICT (business_id) DO UPDATE SET
        name = EXCLUDED.name,
        type = EXCLUDED.type,
        status = EXCLUDED.status,
        create_date = EXCLUDED.create_date,
        prefix = EXCLUDED.prefix,
        fetched_at = NOW()
    """
    with get_conn() as conn, conn.cursor() as cur:
        cur.executemany(sql, rows)
        conn.commit()
    return len(rows)


def log_session_run(session_id: int, prefix: str, status: str, url: str, page_title: str, message: str, html_snippet: str):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO session_runs (session_id, prefix, status, url, page_title, message, html_snippet)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (session_id, prefix, status, url, page_title, message[:1000], html_snippet[:4000]),
        )
        conn.commit()
