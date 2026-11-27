"""Verify the network clients against the real public APIs.

Needs no Telegram token. Run:  python test_clients.py

- Stellar: fetches real payments for a known public Stellar address.
- BNB Chain: scans recent blocks on free public RPC nodes for a busy
  address (PancakeSwap router) — no API key needed.
- Also smoke-tests network detection and the SQLite storage (in-memory).
"""
import os
import sys

from db import Database
from trackers import bsc, stellar
from trackers.common import detect_network

STELLAR_TEST_ADDRESS = "GBRPYHIL2CI3FNQ4BXLFMNDLFJUNPU2HY3ZMFSHONUCEOASW7QC7OX2H"
# PancakeSwap v2 router — one of the busiest addresses on BSC, so a
# recent-block scan should always find transactions for it.
BSC_TEST_ADDRESS = "0x10ED43C718714eb63d5aA57B78B54704E256024E"


def main() -> int:
    failures = []

    # --- network detection ------------------------------------------------
    checks = [
        (STELLAR_TEST_ADDRESS, "stellar"),
        (BSC_TEST_ADDRESS, "bsc"),
        ("not-an-address", None),
        ("0xZZZ", None),
    ]
    for address, expected in checks:
        got = detect_network(address)
        status = "OK " if got == expected else "FAIL"
        print(f"[{status}] detect_network({address[:12]}...) -> {got} (want {expected})")
        if got != expected:
            failures.append(f"detect_network({address})")

    # --- Stellar (public Horizon, no key) ---------------------------------
    try:
        txs = stellar.get_transactions(STELLAR_TEST_ADDRESS, limit=5)
        print(f"[OK ] Stellar: {len(txs)} transaction(s) for {STELLAR_TEST_ADDRESS[:8]}...")
        for tx in txs[:2]:
            print(f"      {tx.amount} {tx.asset}  {tx.timestamp}  {tx.tx_hash[:12]}...")
        if not txs:
            failures.append("Stellar returned no transactions for a known-active address")
    except Exception as exc:  # noqa: BLE001 - report and keep going
        print(f"[FAIL] Stellar: {exc}")
        failures.append(f"Stellar: {exc}")

    # --- BNB Chain (no key needed — free public RPC) --------------------
    try:
        txs = bsc.get_transactions(BSC_TEST_ADDRESS, limit=5)
        print(f"[OK ] BSC: {len(txs)} transaction(s) for {BSC_TEST_ADDRESS[:8]}...")
        for tx in txs[:2]:
            print(f"      {tx.amount} {tx.asset}  {tx.timestamp}  {tx.tx_hash[:12]}...")
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] BSC: {exc}")
        failures.append(f"BSC: {exc}")

    # --- SQLite storage (in-memory) ---------------------------------------
    try:
        db = Database(":memory:")
        assert db.add_wallet(123, STELLAR_TEST_ADDRESS, "stellar") is True
        assert db.add_wallet(123, STELLAR_TEST_ADDRESS, "stellar") is False  # dup
        assert len(db.list_wallets(123)) == 1
        db.log_event(123, "command", "/track test")
        db.mark_seen(1, "abc123")
        assert db.is_seen(1, "abc123") is True
        assert db.is_seen(1, "nope") is False
        assert len(db.recent_audit()) == 1
        # New: meta (last scanned BSC block) and stored BSC transactions.
        db.set_meta("bsc_last_block", "12345")
        assert db.get_meta("bsc_last_block") == "12345"
        assert db.get_meta("nope") is None
        from trackers.common import Tx as _Tx
        db.save_bsc_tx(
            1,
            _Tx("bsc", "0xabc", "0x1111111111111111111111111111111111111111",
                "0x2222222222222222222222222222222222222222", "1.5", "BNB",
                "2026-11-27T08:00:00Z", "https://bscscan.com/tx/0xabc"),
        )
        rows = db.bsc_history(1, "2026-11-27", "2026-11-27")
        assert len(rows) == 1 and rows[0][0] == "0xabc"
        assert len(db.bsc_history(1, "2026-11-26", "2026-11-26")) == 0
        assert db.remove_wallet(123, STELLAR_TEST_ADDRESS) is True
        print("[OK ] SQLite: wallets, seen-tx dedupe and audit log work")
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] SQLite: {exc}")
        failures.append(f"SQLite: {exc}")

    print()
    if failures:
        print(f"RESULT: {len(failures)} check(s) failed:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("RESULT: all checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
