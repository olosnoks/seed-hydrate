import json
import os

from psycopg import connect
from psycopg.rows import dict_row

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
    sql = """
    CREATE TABLE IF NOT EXISTS business_enrichments (
        business_id BIGINT PRIMARY KEY REFERENCES businesses(business_id),
        status TEXT NOT NULL DEFAULT 'pending',
        attempts INTEGER NOT NULL DEFAULT 0,
        enriched_at TIMESTAMPTZ,
        error_message TEXT,
        phone TEXT,
        email TEXT,
        address TEXT,
        city TEXT,
        state TEXT,
        zip TEXT,
        website TEXT,
        owner_name TEXT,
        owner_phone TEXT,
        owner_email TEXT,
        raw_json JSONB
    );

    CREATE INDEX IF NOT EXISTS idx_enrichments_status
        ON business_enrichments(status);

    INSERT INTO business_enrichments (business_id, status)
    SELECT b.business_id, 'pending'
    FROM businesses b
    LEFT JOIN business_enrichments e ON e.business_id = b.business_id
    WHERE e.business_id IS NULL;

    UPDATE business_enrichments
    SET status = 'pending'
    WHERE status = 'processing';
    """
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(sql)
        conn.commit()


def claim_batch(batch_size: int, worker_id: str):
    sql = """
    WITH claimed AS (
        SELECT e.business_id
        FROM business_enrichments e
        WHERE e.status IN ('pending', 'failed')
        ORDER BY e.business_id
        LIMIT %s
        FOR UPDATE SKIP LOCKED
    )
    UPDATE business_enrichments e
    SET status = 'processing', attempts = attempts + 1, error_message = NULL
    FROM claimed
    WHERE e.business_id = claimed.business_id
    RETURNING e.business_id, e.attempts,
      (SELECT b.name FROM businesses b WHERE b.business_id = e.business_id) AS name,
      (SELECT b.type FROM businesses b WHERE b.business_id = e.business_id) AS type,
      (SELECT b.status FROM businesses b WHERE b.business_id = e.business_id) AS status_text,
      (SELECT b.create_date FROM businesses b WHERE b.business_id = e.business_id) AS create_date
    """
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(sql, (batch_size,))
        rows = cur.fetchall()
        conn.commit()
        return rows


def mark_done(business_id: int, result_dict: dict):
    payload = dict(result_dict)
    payload["business_id"] = business_id
    payload["raw_json"] = json.dumps(payload.get("raw_json")) if payload.get("raw_json") is not None else None
    sql = """
    UPDATE business_enrichments
    SET status = 'done',
        enriched_at = NOW(),
        error_message = NULL,
        phone = %(phone)s,
        email = %(email)s,
        address = %(address)s,
        city = %(city)s,
        state = %(state)s,
        zip = %(zip)s,
        website = %(website)s,
        owner_name = %(owner_name)s,
        owner_phone = %(owner_phone)s,
        owner_email = %(owner_email)s,
        raw_json = %(raw_json)s::jsonb
    WHERE business_id = %(business_id)s
    """
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(sql, payload)
        conn.commit()


def mark_failed(business_id: int, error_message: str):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE business_enrichments SET status = 'failed', error_message = %s WHERE business_id = %s",
            (error_message[:1000], business_id),
        )
        conn.commit()


def mark_skipped(business_id: int, reason: str):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE business_enrichments SET status = 'skipped', error_message = %s WHERE business_id = %s",
            (reason[:1000], business_id),
        )
        conn.commit()


def release_for_retry(business_id: int, error_message: str):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE business_enrichments SET status = 'pending', error_message = %s WHERE business_id = %s",
            (error_message[:1000], business_id),
        )
        conn.commit()
