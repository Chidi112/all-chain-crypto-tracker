"""Shared types and helpers for the network trackers."""
import re
from dataclasses import dataclass


@dataclass
class Tx:
    """One normalised transaction, the same shape for every network."""
    network: str        # 'stellar' or 'bsc'
    tx_hash: str
    from_address: str
    to_address: str
    amount: str         # human-readable amount, e.g. "12.5"
    asset: str          # e.g. "XLM", "BNB", "USDC"
    timestamp: str      # ISO-8601 string as returned by the network
    explorer_url: str


STELLAR_RE = re.compile(r"^G[A-Z0-9]{55}$")
BSC_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


def detect_network(address: str) -> str | None:
    """Return 'stellar' or 'bsc' from the address format, else None."""
    address = address.strip()
    if STELLAR_RE.match(address):
        return "stellar"
    if BSC_RE.match(address):
        return "bsc"
    return None


def shorten(address: str, keep: int = 6) -> str:
    """Shorten an address for display, e.g. GBRPYH...OX2H."""
    if len(address) <= keep + 4 + 3:
        return address
    return f"{address[:keep]}...{address[-4:]}"
