import psycopg2
from psycopg2 import pool as pg_pool
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any, List
from dotenv import load_dotenv
from app.graph.state import ClaimState

load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=True)

DB_URL = os.getenv("DATABASE_URL")

_pool_lock = threading.Lock()
_connection_pool: Optional[pg_pool.ThreadedConnectionPool] = None
_conn_last_used: Dict[int, float] = {}


class _PooledConnection:
    """Thin wrapper around a psycopg2 connection so .close() returns it to the pool."""

    def __init__(self, conn, pool_ref: pg_pool.ThreadedConnectionPool):
        self._conn = conn
        self._pool = pool_ref
        self._returned = False

    def __getattr__(self, item):
        return getattr(self._conn, item)

    def close(self):
        if not self._returned:
            self._returned = True
            try:
                if not self._conn.closed:
                    self._conn.rollback()
                    _conn_last_used[id(self._conn)] = time.monotonic()
                    self._pool.putconn(self._conn)
                else:
                    _conn_last_used.pop(id(self._conn), None)
                    self._pool.putconn(self._conn, close=True)
            except Exception:
                pass


def _get_pool() -> pg_pool.ThreadedConnectionPool:
    global _connection_pool
    if _connection_pool is None:
        with _pool_lock:
            if _connection_pool is None:
                if not DB_URL:
                    raise ValueError("DATABASE_URL environment variable is not set")
                for attempt in range(5):
                    try:
                        _connection_pool = pg_pool.ThreadedConnectionPool(1, 10, DB_URL)
                        break
                    except psycopg2.OperationalError as e:
                        if attempt < 4:
                            time.sleep(2)
                            continue
                        raise e
    return _connection_pool


def get_connection():
    pool_ref = _get_pool()
    for attempt in range(3):
        conn = pool_ref.getconn()
        try:
            if conn.closed:
                _conn_last_used.pop(id(conn), None)
                pool_ref.putconn(conn, close=True)
                continue
            last_used = _conn_last_used.get(id(conn), 0.0)
            if time.monotonic() - last_used > 30.0:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                conn.rollback()
            return _PooledConnection(conn, pool_ref)
        except psycopg2.Error:
            try:
                _conn_last_used.pop(id(conn), None)
                pool_ref.putconn(conn, close=True)
            except Exception:
                pass
            if attempt == 2:
                raise
    return _PooledConnection(pool_ref.getconn(), pool_ref)


def init_db():
    conn = get_connection()
    cursor = conn.cursor()

    # Create tables, migrate columns, constraints, and indexes in batched DDL calls
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            hashed_password TEXT NOT NULL,
            name TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        ALTER TABLE users ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        CREATE TABLE IF NOT EXISTS claims (
            claim_id TEXT PRIMARY KEY,
            claim_number TEXT UNIQUE,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            policyholder_name TEXT,
            policyholder_email TEXT,
            policyholder_phone TEXT,
            policy_number TEXT,
            claim_type TEXT,
            incident_date TEXT,
            incident_location TEXT,
            incident_description TEXT,
            reported_cause TEXT,
            claimed_amount DOUBLE PRECISION CHECK (claimed_amount IS NULL OR claimed_amount >= 0),
            workflow_status TEXT NOT NULL DEFAULT 'CREATED',
            current_agent TEXT NOT NULL DEFAULT 'none',
            risk_score INTEGER CHECK (risk_score IS NULL OR (risk_score >= 0 AND risk_score <= 100)),
            risk_level TEXT,
            preliminary_payable DOUBLE PRECISION,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            state JSONB
        );

        ALTER TABLE claims ADD COLUMN IF NOT EXISTS claim_number TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS user_id TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS policyholder_name TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS policyholder_email TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS policyholder_phone TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS policy_number TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS claim_type TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS incident_date TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS incident_location TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS incident_description TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS reported_cause TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS claimed_amount DOUBLE PRECISION;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS workflow_status TEXT NOT NULL DEFAULT 'CREATED';
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS current_agent TEXT NOT NULL DEFAULT 'none';
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS risk_score INTEGER;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS risk_level TEXT;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS preliminary_payable DOUBLE PRECISION;
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
        ALTER TABLE claims ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        CREATE UNIQUE INDEX IF NOT EXISTS uq_claims_claim_number ON claims(claim_number) WHERE claim_number IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_claims_user_id ON claims(user_id);
        CREATE INDEX IF NOT EXISTS idx_claims_workflow_status ON claims(workflow_status);
        CREATE INDEX IF NOT EXISTS idx_claims_created_at ON claims(created_at DESC);

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'fk_claims_user_id'
            ) THEN
                ALTER TABLE claims
                ADD CONSTRAINT fk_claims_user_id
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE NOT VALID;
            END IF;
        END $$;

        CREATE TABLE IF NOT EXISTS claim_documents (
            document_id TEXT PRIMARY KEY,
            claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
            filename TEXT NOT NULL,
            document_type TEXT NOT NULL,
            storage_path TEXT,
            extracted_text TEXT,
            uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_claim_documents_claim_id ON claim_documents(claim_id);

        CREATE TABLE IF NOT EXISTS claim_agent_results (
            id SERIAL PRIMARY KEY,
            claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
            agent_name TEXT NOT NULL,
            result_data JSONB NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE(claim_id, agent_name)
        );
        CREATE INDEX IF NOT EXISTS idx_claim_agent_results_claim_id ON claim_agent_results(claim_id);

        CREATE TABLE IF NOT EXISTS claim_reviews (
            id SERIAL PRIMARY KEY,
            claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
            reviewer_id TEXT REFERENCES users(id) ON DELETE SET NULL,
            action TEXT NOT NULL CHECK (action IN ('APPROVE', 'REJECT', 'REQUEST_DOCUMENTS', 'ESCALATE')),
            comment TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_claim_reviews_claim_id ON claim_reviews(claim_id);
    ''')
    conn.commit()

    # Seed default user
    cursor.execute("SELECT id FROM users WHERE email = %s", ("admin@claimguard.com",))
    if not cursor.fetchone():
        try:
            import bcrypt
            hashed = bcrypt.hashpw("password123".encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
            cursor.execute(
                "INSERT INTO users (id, email, hashed_password, name) VALUES (%s, %s, %s, %s)",
                ("usr_1", "admin@claimguard.com", hashed, "David Vance")
            )
        except ImportError:
            pass  # ignore if bcrypt not ready during first boot

    conn.commit()
    conn.close()


def get_user_by_email(email: str):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, email, hashed_password, name FROM users WHERE email = %s", (email,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return {"id": row[0], "email": row[1], "hashed_password": row[2], "name": row[3]}
    return None


def create_user(user_id: str, email: str, hashed_password: str, name: str):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO users (id, email, hashed_password, name) VALUES (%s, %s, %s, %s)",
        (user_id, email, hashed_password, name)
    )
    conn.commit()
    conn.close()


def _serialize_state(state: Dict[str, Any]) -> Dict[str, Any]:
    state_dict: Dict[str, Any] = {}
    for k, v in state.items():
        if hasattr(v, "model_dump"):
            state_dict[k] = v.model_dump()
        elif isinstance(v, list):
            state_dict[k] = [item.model_dump() if hasattr(item, "model_dump") else item for item in v]
        else:
            state_dict[k] = v
    return state_dict


def _extracted_value(extracted_data: Any, field: str) -> Any:
    if not isinstance(extracted_data, dict):
        return None
    val = extracted_data.get(field)
    if isinstance(val, dict):
        return val.get("value")
    return val


def _parse_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value >= 0 else None
    cleaned = re.sub(r'[^\d.]', '', str(value))
    if not cleaned:
        return None
    try:
        parsed = float(cleaned)
        return parsed if parsed >= 0 else None
    except ValueError:
        return None


def _parse_timestamp(value: Optional[str]) -> datetime:
    if value:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def claim_number_exists(claim_number: str, exclude_claim_id: Optional[str] = None) -> bool:
    conn = get_connection()
    cursor = conn.cursor()
    if exclude_claim_id:
        cursor.execute(
            "SELECT 1 FROM claims WHERE claim_number = %s AND claim_id <> %s LIMIT 1",
            (claim_number, exclude_claim_id),
        )
    else:
        cursor.execute("SELECT 1 FROM claims WHERE claim_number = %s LIMIT 1", (claim_number,))
    exists = cursor.fetchone() is not None
    conn.close()
    return exists


def save_claim(claim_id: str, state: ClaimState):
    conn = get_connection()
    cursor = conn.cursor()

    now_dt = datetime.now(timezone.utc)
    if not state.get("created_at"):
        state["created_at"] = now_dt.replace(tzinfo=None).isoformat()
    state["updated_at"] = now_dt.replace(tzinfo=None).isoformat()

    state_dict = _serialize_state(state)
    user_id = state_dict.get("user_id")
    claim_details = state_dict.get("claim_details") or {}
    extracted = state_dict.get("extracted_data") or {}
    classification = state_dict.get("classification") or {}
    fraud = state_dict.get("fraud_assessment") or {}
    settlement = state_dict.get("settlement") or {}

    claim_number = state_dict.get("claim_number") or claim_details.get("claim_number")
    policyholder_name = claim_details.get("policyholder_name") or _extracted_value(extracted, "policyholder_name")
    policyholder_email = claim_details.get("policyholder_email")
    policyholder_phone = claim_details.get("policyholder_phone")
    policy_number = claim_details.get("policy_number") or _extracted_value(extracted, "policy_number")
    claim_type = claim_details.get("claim_type") or (classification.get("claim_type") if isinstance(classification, dict) else None) or _extracted_value(extracted, "claim_type")
    incident_date = claim_details.get("incident_date") or _extracted_value(extracted, "incident_date")
    incident_location = claim_details.get("incident_location") or _extracted_value(extracted, "incident_location")
    incident_description = claim_details.get("incident_description") or _extracted_value(extracted, "incident_description")
    reported_cause = claim_details.get("reported_cause") or _extracted_value(extracted, "reported_cause")
    claimed_amount = _parse_float(
        claim_details.get("claimed_amount")
        if claim_details.get("claimed_amount") is not None
        else _extracted_value(extracted, "claimed_amount")
    )

    workflow_status = state_dict.get("workflow_status") or "CREATED"
    current_agent = state_dict.get("current_agent") or "none"

    risk_score = None
    risk_level = None
    if isinstance(fraud, dict):
        raw_score = fraud.get("risk_score")
        if isinstance(raw_score, (int, float)) and 0 <= int(raw_score) <= 100:
            risk_score = int(raw_score)
        risk_level = fraud.get("risk_level")

    preliminary_payable = None
    if isinstance(settlement, dict):
        preliminary_payable = _parse_float(settlement.get("preliminary_payable"))

    created_at_dt = _parse_timestamp(state_dict.get("created_at"))
    updated_at_dt = _parse_timestamp(state_dict.get("updated_at"))

    try:
        cursor.execute('''
            INSERT INTO claims (
                claim_id, claim_number, user_id,
                policyholder_name, policyholder_email, policyholder_phone, policy_number,
                claim_type, incident_date, incident_location, incident_description, reported_cause, claimed_amount,
                workflow_status, current_agent, risk_score, risk_level, preliminary_payable,
                created_at, updated_at, state
            )
            VALUES (
                %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, %s
            )
            ON CONFLICT(claim_id) DO UPDATE SET
                claim_number = COALESCE(EXCLUDED.claim_number, claims.claim_number),
                user_id = EXCLUDED.user_id,
                policyholder_name = EXCLUDED.policyholder_name,
                policyholder_email = EXCLUDED.policyholder_email,
                policyholder_phone = EXCLUDED.policyholder_phone,
                policy_number = EXCLUDED.policy_number,
                claim_type = EXCLUDED.claim_type,
                incident_date = EXCLUDED.incident_date,
                incident_location = EXCLUDED.incident_location,
                incident_description = EXCLUDED.incident_description,
                reported_cause = EXCLUDED.reported_cause,
                claimed_amount = EXCLUDED.claimed_amount,
                workflow_status = EXCLUDED.workflow_status,
                current_agent = EXCLUDED.current_agent,
                risk_score = EXCLUDED.risk_score,
                risk_level = EXCLUDED.risk_level,
                preliminary_payable = EXCLUDED.preliminary_payable,
                updated_at = EXCLUDED.updated_at,
                state = EXCLUDED.state
        ''', (
            claim_id, claim_number, user_id,
            policyholder_name, policyholder_email, policyholder_phone, policy_number,
            claim_type, incident_date, incident_location, incident_description, reported_cause, claimed_amount,
            workflow_status, current_agent, risk_score, risk_level, preliminary_payable,
            created_at_dt, updated_at_dt, json.dumps(state_dict, default=str),
        ))

        # Sync submitted documents to claim_documents
        for doc in state_dict.get("documents") or []:
            if not isinstance(doc, dict) or not doc.get("document_id"):
                continue
            meta = doc.get("metadata") or {}
            cursor.execute('''
                INSERT INTO claim_documents (document_id, claim_id, filename, document_type, storage_path, extracted_text)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT(document_id) DO UPDATE SET
                    filename = EXCLUDED.filename,
                    document_type = EXCLUDED.document_type,
                    storage_path = EXCLUDED.storage_path,
                    extracted_text = EXCLUDED.extracted_text
            ''', (
                doc["document_id"],
                claim_id,
                doc.get("filename", "unknown"),
                doc.get("document_type", "UNKNOWN"),
                meta.get("filepath"),
                doc.get("text", ""),
            ))

        # Sync AI agent results to claim_agent_results
        agent_payloads = {
            "extracted_data": state_dict.get("extracted_data"),
            "classification": state_dict.get("classification"),
            "coverage_assessment": state_dict.get("coverage_assessment"),
            "fraud_assessment": state_dict.get("fraud_assessment"),
            "settlement": state_dict.get("settlement"),
            "reviewer_feedback": state_dict.get("reviewer_feedback"),
            "triage_report": state_dict.get("triage_report"),
            "customer_communication": state_dict.get("customer_communication"),
        }
        for agent_name, payload in agent_payloads.items():
            if payload is None:
                continue
            serialized = payload if isinstance(payload, dict) else {"value": payload}
            cursor.execute('''
                INSERT INTO claim_agent_results (claim_id, agent_name, result_data, updated_at)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT(claim_id, agent_name) DO UPDATE SET
                    result_data = EXCLUDED.result_data,
                    updated_at = EXCLUDED.updated_at
            ''', (claim_id, agent_name, json.dumps(serialized, default=str), updated_at_dt))

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def save_claim_review(claim_id: str, reviewer_id: Optional[str], action: str, comment: str) -> Dict[str, Any]:
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute('''
            INSERT INTO claim_reviews (claim_id, reviewer_id, action, comment)
            VALUES (%s, %s, %s, %s)
            RETURNING id, claim_id, reviewer_id, action, comment, created_at
        ''', (claim_id, reviewer_id, action, comment))
        row = cursor.fetchone()
        conn.commit()
        return {
            "id": row[0],
            "claim_id": row[1],
            "reviewer_id": row[2],
            "action": row[3],
            "comment": row[4],
            "created_at": row[5].isoformat() if row[5] else None,
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_claim_reviews(claim_id: str) -> List[Dict[str, Any]]:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT r.id, r.claim_id, r.reviewer_id, u.name, r.action, r.comment, r.created_at
        FROM claim_reviews r
        LEFT JOIN users u ON u.id = r.reviewer_id
        WHERE r.claim_id = %s
        ORDER BY r.created_at DESC, r.id DESC
    ''', (claim_id,))
    rows = cursor.fetchall()
    conn.close()
    return [
        {
            "id": row[0],
            "claim_id": row[1],
            "reviewer_id": row[2],
            "reviewer_name": row[3],
            "action": row[4],
            "comment": row[5],
            "created_at": row[6].isoformat() if row[6] else None,
        }
        for row in rows
    ]


def load_claim(claim_id: str):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT state FROM claims WHERE claim_id = %s', (claim_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        state = row[0] if isinstance(row[0], dict) else json.loads(row[0])
        return state
    return None


def get_all_claims(user_id: str = None):
    conn = get_connection()
    cursor = conn.cursor()
    if user_id:
        cursor.execute(
            'SELECT claim_id, state FROM claims WHERE user_id = %s ORDER BY created_at DESC, claim_id DESC',
            (user_id,),
        )
    else:
        cursor.execute('SELECT claim_id, state FROM claims ORDER BY created_at DESC, claim_id DESC')
    rows = cursor.fetchall()
    conn.close()
    return [{"claim_id": row[0], "state": row[1] if isinstance(row[1], dict) else json.loads(row[1])} for row in rows]


def delete_claim(claim_id: str) -> bool:
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute('DELETE FROM claims WHERE claim_id = %s', (claim_id,))
        deleted = cursor.rowcount > 0
        conn.commit()
        return deleted
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()