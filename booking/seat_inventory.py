"""Seat inventory of one shard: protection against double-booking (task 3).

Three layers:
1. Atomic conditional UPDATE with a version column (optimistic locking): a seat
   moves AVAILABLE -> HELD only if nobody changed it since it was read.
   Expired holds count as AVAILABLE (lazy release).
2. Idempotency keys on hold and confirm: a retried request returns the
   original result instead of creating a second hold or a second ticket.
3. UNIQUE (session_id, seat_id) on tickets: the database itself refuses a
   second ticket for the same seat, even if application code has a bug.

SQLite is used so the demo runs anywhere; the SQL is the same as for
PostgreSQL shards (`UPDATE ... WHERE ... RETURNING`).
"""
import sqlite3
import time
import uuid
from typing import Callable, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS seats (
    session_id  TEXT NOT NULL,
    seat_id     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'AVAILABLE',   -- AVAILABLE | HELD | SOLD
    hold_id     TEXT,
    held_by     TEXT,
    hold_expires_at REAL,
    version     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (session_id, seat_id)
);
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id   TEXT PRIMARY KEY,
    session_id  TEXT NOT NULL,
    seat_id     TEXT NOT NULL,
    user_id     TEXT NOT NULL,
    UNIQUE (session_id, seat_id)
);
CREATE TABLE IF NOT EXISTS idempotency (
    key         TEXT PRIMARY KEY,
    result      TEXT NOT NULL
);
"""

HOLD_TTL_S = 7 * 60


class SeatUnavailable(Exception):
    pass


class SeatInventory:
    def __init__(self, path: str, clock: Callable[[], float] = time.time):
        self.path = path
        self.clock = clock
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def add_session(self, session_id: str, rows: str, per_row: int) -> None:
        with self._conn() as c:
            c.executemany("INSERT INTO seats(session_id, seat_id) VALUES (?, ?)",
                          [(session_id, f"{r}{n}") for r in rows for n in range(1, per_row + 1)])

    # ----------------------------------------------------------------- hold
    def hold(self, session_id: str, seat_id: str, user_id: str, idempotency_key: str) -> str:
        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            done = conn.execute("SELECT result FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
            if done:
                conn.execute("COMMIT")
                return done[0]
            now = self.clock()
            row = conn.execute("SELECT status, hold_expires_at, version FROM seats "
                               "WHERE session_id = ? AND seat_id = ?", (session_id, seat_id)).fetchone()
            if row is None:
                raise SeatUnavailable("no such seat")
            status, expires, version = row
            free = status == "AVAILABLE" or (status == "HELD" and expires < now)
            if not free:
                raise SeatUnavailable(f"{seat_id} is {status}")
            hold_id = "hold_" + uuid.uuid4().hex[:12]
            cur = conn.execute(
                "UPDATE seats SET status='HELD', hold_id=?, held_by=?, hold_expires_at=?, version=version+1 "
                "WHERE session_id=? AND seat_id=? AND version=?",          # optimistic check
                (hold_id, user_id, now + HOLD_TTL_S, session_id, seat_id, version))
            if cur.rowcount != 1:
                raise SeatUnavailable(f"{seat_id} changed concurrently")
            conn.execute("INSERT INTO idempotency(key, result) VALUES (?, ?)", (idempotency_key, hold_id))
            conn.execute("COMMIT")
            return hold_id
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    # -------------------------------------------------------------- confirm
    def confirm(self, hold_id: str, idempotency_key: str) -> str:
        """Called after the payment is captured. Returns the ticket id."""
        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            done = conn.execute("SELECT result FROM idempotency WHERE key = ?", (idempotency_key,)).fetchone()
            if done:
                conn.execute("COMMIT")
                return done[0]
            row = conn.execute("SELECT session_id, seat_id, held_by, hold_expires_at FROM seats "
                               "WHERE hold_id = ? AND status = 'HELD'", (hold_id,)).fetchone()
            if row is None or row[3] < self.clock():
                raise SeatUnavailable("hold expired or unknown")   # -> refund in the payment saga
            session_id, seat_id, user_id, _ = row
            conn.execute("UPDATE seats SET status='SOLD', version=version+1 WHERE hold_id=?", (hold_id,))
            ticket_id = "tkt_" + uuid.uuid4().hex[:12]
            conn.execute("INSERT INTO tickets VALUES (?, ?, ?, ?)", (ticket_id, session_id, seat_id, user_id))
            conn.execute("INSERT INTO idempotency(key, result) VALUES (?, ?)", (idempotency_key, ticket_id))
            conn.execute("COMMIT")
            return ticket_id
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def tickets_for(self, session_id: str, seat_id: str) -> int:
        with self._conn() as c:
            return c.execute("SELECT COUNT(*) FROM tickets WHERE session_id=? AND seat_id=?",
                             (session_id, seat_id)).fetchone()[0]

    def raw_insert_ticket(self, session_id: str, seat_id: str, user_id: str) -> Optional[str]:
        """Bypasses the state machine, to show the UNIQUE constraint as the last line of defense."""
        with self._conn() as c:
            c.execute("INSERT INTO tickets VALUES (?, ?, ?, ?)",
                      ("tkt_" + uuid.uuid4().hex[:12], session_id, seat_id, user_id))
        return None
