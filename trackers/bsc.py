"""BNB Chain tracker — BscScan API (free key required)."""
import os
from datetime import datetime, timezone

import requests

from .common import Tx

BSCSCAN = "https://api.bscscan.com/api"
TIMEOUT = 20


class BscError(Exception):
    """Raised when BscScan cannot be read."""


class BscApiKeyMissing(BscError):
    """Raised when BSCSCAN_API_KEY is not set."""


def _api_key() -> str:
    key = os.environ.get("BSCSCAN_API_KEY", "").strip()
    if not key:
        raise BscApiKeyMissing(
            "BNB Chain tracking needs a free BscScan API key. "
            "Get one at https://bscscan.com/myapikey and set BSCSCAN_API_KEY."
        )
    return key


def get_transactions(address: str, limit: int = 10) -> list[Tx]:
    """Newest-first native BNB transactions for an address."""
    params = {
        "module": "account",
        "action": "txlist",
        "address": address,
        "startblock": 0,
        "endblock": 99999999,
        "page": 1,
        "offset": limit,
        "sort": "desc",
        "apikey": _api_key(),
    }
    try:
        r = requests.get(BSCSCAN, params=params, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise BscError(f"Could not reach BscScan: {exc}")
    try:
        data = r.json()
    except ValueError:
        raise BscError(
            "BscScan did not return JSON (the API may be blocking this "
            "request). Check that BSCSCAN_API_KEY is valid."
        )
    if data.get("status") == "0":
        result = data.get("result", "")
        if "No transactions found" in str(result):
            return []
        raise BscError(f"BscScan error: {result} ({data.get('message', '')})")
    out: list[Tx] = []
    for rec in data.get("result", []):
        if rec.get("isError") == "1":
            continue  # failed on-chain transactions are not money moved
        try:
            value_bnb = int(rec.get("value", "0")) / 10**18
        except ValueError:
            value_bnb = 0
        ts = rec.get("timeStamp", "")
        if ts.isdigit():
            iso = datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat().replace("+00:00", "Z")
        else:
            iso = ts
        tx_hash = rec.get("hash", "")
        out.append(
            Tx(
                network="bsc",
                tx_hash=tx_hash,
                from_address=rec.get("from", ""),
                to_address=rec.get("to", ""),
                amount=f"{value_bnb:.6f}".rstrip("0").rstrip(".") or "0",
                asset="BNB",
                timestamp=iso,
                explorer_url=f"https://bscscan.com/tx/{tx_hash}",
            )
        )
    return out
