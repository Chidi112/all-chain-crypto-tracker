"""SQLite storage: tracked wallets, seen transactions, audit log.

The audit_log table is the seed of the Concordium audit-trail requirement:
every alert the bot sends and every command a user runs is recorded here
with a timestamp, so the bot's actions can later be proven on-chain.
"""
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS wallets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    address TEXT NOT NULL,
    network TEXT NOT NULL,
    added_at TEXT NOT NULL,
    UNIQUE (chat_id, address)
);
CREATE TABLE IF NOT EXISTS seen_tx (
    wallet_id INTEGER NOT NULL,
    tx_hash TEXT NOT NULL,
    seen_at TEXT NOT NULL,
    PRIMARY KEY (wallet_id, tx_hash)
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    chat_id INTEGER,
    event_type TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bsc_tx (
    wallet_id INTEGER NOT NULL,
    tx_hash TEXT NOT NULL,
    from_address TEXT NOT NULL,
    to_address TEXT NOT NULL,
    amount TEXT NOT NULL,
    asset TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    explorer_url TEXT NOT NULL,
    block_number INTEGER,
    seen_at TEXT NOT NULL,
    PRIMARY KEY (wallet_id, tx_hash)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: str = "tracker.db"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # --- wallets -----------------------------------------------------
    def add_wallet(self, chat_id: int, address: str, network: str) -> bool:
        """Add a wallet to watch. Returns False if it was already tracked."""
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO wallets (chat_id, address, network, added_at)"
            " VALUES (?, ?, ?, ?)",
            (chat_id, address, network, _now()),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def remove_wallet(self, chat_id: int, address: str) -> bool:
        cur = self.conn.execute(
            "DELETE FROM wallets WHERE chat_id = ? AND address = ?",
            (chat_id, address),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def list_wallets(self, chat_id: int | None = None):
        if chat_id is None:
            rows = self.conn.execute(
                "SELECT id, chat_id, address, network, added_at FROM wallets"
                " ORDER BY added_at"
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT id, chat_id, address, network, added_at FROM wallets"
                " WHERE chat_id = ? ORDER BY added_at",
                (chat_id,),
            ).fetchall()
        return rows

    # --- seen transactions (alert de-duplication) --------------------
    def is_seen(self, wallet_id: int, tx_hash: str) -> bool:
        return (
            self.conn.execute(
                "SELECT 1 FROM seen_tx WHERE wallet_id = ? AND tx_hash = ?",
                (wallet_id, tx_hash),
            ).fetchone()
            is not None
        )

    def has_any_seen(self, wallet_id: int) -> bool:
        return (
            self.conn.execute(
                "SELECT 1 FROM seen_tx WHERE wallet_id = ? LIMIT 1",
                (wallet_id,),
            ).fetchone()
            is not None
        )

    def mark_seen(self, wallet_id: int, tx_hash: str) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO seen_tx (wallet_id, tx_hash, seen_at)"
            " VALUES (?, ?, ?)",
            (wallet_id, tx_hash, _now()),
        )
        self.conn.commit()

    # --- key/value meta (e.g. last scanned BSC block) -----------------
    def get_meta(self, key: str):
        row = self.conn.execute(
            "SELECT value FROM meta WHERE key = ?", (key,)
        ).fetchone()
        return row[0] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self.conn.commit()

    # --- stored BSC transactions (history the bot builds itself) -----
    def save_bsc_tx(self, wallet_id: int, tx, block_number: int | None = None) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO bsc_tx (wallet_id, tx_hash, from_address,"
            " to_address, amount, asset, timestamp, explorer_url,"
            " block_number, seen_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                wallet_id,
                tx.tx_hash,
                tx.from_address,
                tx.to_address,
                tx.amount,
                tx.asset,
                tx.timestamp,
                tx.explorer_url,
                block_number,
                _now(),
            ),
        )
        self.conn.commit()

    def bsc_history(self, wallet_id: int, start: str, end: str, limit: int = 50):
        """Stored BSC transactions for a wallet between two dates
        (YYYY-MM-DD), newest first. `start`/`end` compare against the
        date part of the ISO timestamp."""
        rows = self.conn.execute(
            "SELECT tx_hash, from_address, to_address, amount, asset,"
            " timestamp, explorer_url FROM bsc_tx"
            " WHERE wallet_id = ? AND substr(timestamp, 1, 10) >= ?"
            " AND substr(timestamp, 1, 10) <= ?"
            " ORDER BY timestamp DESC LIMIT ?",
            (wallet_id, start, end, limit),
        ).fetchall()
        return rows

    # --- audit log ----------------------------------------------------
    def log_event(self, chat_id: int | None, event_type: str, detail: str) -> None:
        self.conn.execute(
            "INSERT INTO audit_log (ts, chat_id, event_type, detail)"
            " VALUES (?, ?, ?, ?)",
            (_now(), chat_id, event_type, detail),
        )
        self.conn.commit()

    def recent_audit(self, limit: int = 20):
        return self.conn.execute(
            "SELECT ts, chat_id, event_type, detail FROM audit_log"
            " ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
