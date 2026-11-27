"""Stellar tracker — reads the public Horizon API (no key needed)."""
import requests

from .common import Tx

HORIZON = "https://horizon.stellar.org"
TIMEOUT = 20

# Payment operation types we can describe with amount/from/to.
TRACKED_TYPES = {
    "payment",
    "path_payment_strict_send",
    "path_payment_strict_receive",
    "create_account",
}


class StellarError(Exception):
    """Raised when Horizon cannot be read or the account is unusable."""


def account_exists(address: str) -> bool:
    """True if the account exists (is funded) on Stellar."""
    try:
        r = requests.get(f"{HORIZON}/accounts/{address}", timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise StellarError(f"Could not reach Horizon: {exc}")
    if r.status_code == 404:
        return False
    r.raise_for_status()
    return True


def _asset_name(rec: dict) -> str:
    asset_type = rec.get("asset_type")
    if asset_type == "native":
        return "XLM"
    if asset_type in ("credit_alphanum4", "credit_alphanum12"):
        return rec.get("asset_code", "UNKNOWN")
    if asset_type == "liquidity_pool_shares":
        return "LP"
    return asset_type or "UNKNOWN"


def get_transactions(address: str, limit: int = 10) -> list[Tx]:
    """Newest-first payments for a Stellar account."""
    url = (
        f"{HORIZON}/accounts/{address}/payments"
        f"?order=desc&limit={limit}&include_failed=false"
    )
    try:
        r = requests.get(url, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise StellarError(f"Could not reach Horizon: {exc}")
    if r.status_code == 404:
        raise StellarError(
            "Account not found on Stellar (it may be unfunded — "
            "a Stellar account only exists after it receives its first payment)."
        )
    r.raise_for_status()
    out: list[Tx] = []
    records = r.json().get("_embedded", {}).get("records", [])
    for rec in records:
        if rec.get("type") not in TRACKED_TYPES:
            continue
        tx_hash = rec.get("transaction_hash", "")
        amount = rec.get("amount") or rec.get("starting_balance") or "?"
        out.append(
            Tx(
                network="stellar",
                tx_hash=tx_hash,
                from_address=rec.get("from", ""),
                to_address=rec.get("to", rec.get("account", "")),
                amount=str(amount),
                asset=_asset_name(rec),
                timestamp=rec.get("created_at", ""),
                explorer_url=f"https://stellar.expert/explorer/public/tx/{tx_hash}",
            )
        )
    return out
