"""BNB Chain tracker — free public JSON-RPC (no API key needed).

Why RPC and not an explorer API: BscScan no longer issues free keys,
and Etherscan API V2's free plan does not cover BNB Chain (chain 56 is
paid-only from $49/mo — a free key returns "Free API access is not
supported for this chain"). So this tracker reads BSC directly from
free public nodes: it scans new blocks and picks out the transactions
that touch a tracked wallet. No key, no signup, no cost.

How it works:
- Live alerts: `scan_blocks` reads a range of blocks once per poll
  cycle (shared across all tracked BSC wallets) and returns the
  matching native BNB transfers, oldest first.
- History: `get_transactions` scans backwards from the latest block
  (bounded — see MAX_SCAN_BLOCKS) for the recent window; the bot also
  stores every BSC transaction it sees in SQLite, so history grows
  the longer a wallet is tracked.
"""
import requests

from .common import Tx

RPC_ENDPOINTS = [
    "https://binance.llamarpc.com",
    "https://bsc-dataseed.binance.org/",
]
TIMEOUT = 25
# Blocks per history scan (~3s per BSC block: 720 blocks ≈ 36 minutes).
MAX_SCAN_BLOCKS = 720
# Blocks fetched per JSON-RPC batch request.
BATCH_SIZE = 100


class BscError(Exception):
    """Raised when BSC cannot be read."""


def _post(endpoint: str, payload):
    try:
        r = requests.post(endpoint, json=payload, timeout=TIMEOUT)
        r.raise_for_status()
    except requests.RequestException as exc:
        raise BscError(f"Could not reach BSC node {endpoint}: {exc}")
    try:
        return r.json()
    except ValueError:
        raise BscError(f"BSC node {endpoint} did not return JSON.")


def _rpc_any(method: str, params):
    """One JSON-RPC call, trying each public endpoint in turn."""
    last_exc: Exception | None = None
    for endpoint in RPC_ENDPOINTS:
        try:
            data = _post(endpoint, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        except BscError as exc:
            last_exc = exc
            continue
        if isinstance(data, dict) and "error" in data:
            last_exc = BscError(f"BSC node error: {data['error']}")
            continue
        return data.get("result")
    raise BscError(f"All BSC RPC endpoints failed: {last_exc}")


def _best_endpoint() -> tuple[str, int]:
    """The public node reporting the highest block number, with that
    number. Public nodes can lag behind the chain head by minutes, so
    asking every node and taking the furthest-ahead one keeps the poll
    loop from stalling on a stale reading."""
    best: tuple[str, int] | None = None
    for endpoint in RPC_ENDPOINTS:
        try:
            data = _post(endpoint, {"jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber", "params": []})
            if isinstance(data, dict) and "result" in data:
                height = int(data["result"], 16)
                if best is None or height > best[1]:
                    best = (endpoint, height)
        except (BscError, ValueError, TypeError):
            continue
    if best is None:
        raise BscError("All BSC RPC endpoints failed: no block number.")
    return best


def _rpc_batch_any(calls, endpoint: str | None = None):
    """A batch of JSON-RPC calls in one request; returns results in order.
    With `endpoint` set, that node is used (so a whole scan reads from
    one node); otherwise endpoints are tried in turn."""
    order = [endpoint] if endpoint else RPC_ENDPOINTS
    last_exc: Exception | None = None
    for ep in order:
        try:
            data = _post(ep, calls)
        except BscError as exc:
            last_exc = exc
            continue
        if isinstance(data, dict) and "error" in data:
            last_exc = BscError(f"BSC node error: {data['error']}")
            continue
        if not isinstance(data, list):
            last_exc = BscError("BSC node did not return a batch response.")
            continue
        out = []
        for item in data:
            if isinstance(item, dict) and "error" in item:
                raise BscError(f"BSC node error: {item['error']}")
            out.append(item.get("result") if isinstance(item, dict) else None)
        return out
    raise BscError(f"All BSC RPC endpoints failed: {last_exc}")


def latest_block() -> int:
    """Current BSC block height (from the furthest-ahead public node)."""
    return _best_endpoint()[1]


def _tx_from_record(block: dict, rec: dict) -> Tx | None:
    """One native BNB transfer from a block's transaction record."""
    try:
        value_bnb = int(rec.get("value", "0x0"), 16) / 10**18
    except (ValueError, TypeError):
        return None
    ts_hex = block.get("timestamp", "0x0")
    try:
        ts = int(ts_hex, 16)
    except (ValueError, TypeError):
        ts = 0
    from datetime import datetime, timezone

    iso = (
        datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        if ts
        else ""
    )
    tx_hash = rec.get("hash", "")
    return Tx(
        network="bsc",
        tx_hash=tx_hash,
        from_address=rec.get("from", ""),
        to_address=rec.get("to", ""),
        amount=f"{value_bnb:.6f}".rstrip("0").rstrip(".") or "0",
        asset="BNB",
        timestamp=iso,
        explorer_url=f"https://bscscan.com/tx/{tx_hash}",
    )


def scan_blocks(addresses, from_block: int, to_block: int) -> tuple[dict, int]:
    """Scan blocks from_block..to_block (inclusive) for native BNB
    transfers touching any of `addresses`. Returns
    ({address_lower: [Tx, ...]}, scanned_up_to) — transactions in
    block order (oldest first) and the highest block that was actually
    read. Only transfers with value > 0 are returned.

    The whole scan reads from the single furthest-ahead node. Public
    nodes sit behind load balancers, so a block can come back empty
    from one backend even though it exists — empty blocks are retried
    one by one before giving up, and `scanned_up_to` only advances
    over blocks that were really read, so the caller's bookmark never
    skips an unscanned block."""
    wanted = {a.lower() for a in addresses}
    found: dict = {a: [] for a in wanted}
    endpoint, head = _best_endpoint()
    to_block = min(to_block, head)
    if to_block < from_block or not wanted:
        return found, from_block - 1
    scanned_up_to = from_block - 1
    for chunk_start in range(from_block, to_block + 1, BATCH_SIZE):
        chunk_end = min(chunk_start + BATCH_SIZE - 1, to_block)
        calls = [
            {
                "jsonrpc": "2.0",
                "id": n,
                "method": "eth_getBlockByNumber",
                "params": [hex(n), True],
            }
            for n in range(chunk_start, chunk_end + 1)
        ]
        blocks = _rpc_batch_any(calls, endpoint=endpoint)
        for i, block in enumerate(blocks):
            n = chunk_start + i
            if block is None:
                # One backend may not have this block yet — retry it
                # directly (tries every endpoint) before giving up.
                try:
                    block = _rpc_any("eth_getBlockByNumber", [hex(n), True])
                except BscError:
                    block = None
            if block is None:
                # Genuinely unavailable for now: stop the contiguous
                # run here; the caller will retry from this block.
                return found, scanned_up_to
            scanned_up_to = n
            if not block.get("transactions"):
                continue
            for rec in block["transactions"]:
                frm = (rec.get("from") or "").lower()
                to = (rec.get("to") or "").lower()
                hit = frm if frm in wanted else (to if to in wanted else None)
                if hit is None:
                    continue
                tx = _tx_from_record(block, rec)
                if tx is None:
                    continue
                try:
                    if float(tx.amount) <= 0:
                        continue
                except ValueError:
                    continue
                found[hit].append(tx)
    return found, scanned_up_to


def get_transactions(address: str, limit: int = 10, max_blocks: int = MAX_SCAN_BLOCKS) -> list[Tx]:
    """Newest-first native BNB transactions for an address, from a
    bounded backward scan of recent blocks (no key needed). For deeper
    history, the bot stores every transaction it sees while tracking.
    """
    latest = latest_block()
    start = max(0, latest - max_blocks + 1)
    found, _head = scan_blocks([address], start, latest)
    txs = found[address.lower()]
    txs.sort(key=lambda t: t.timestamp, reverse=True)
    return txs[:limit]
