"""All-Chain Crypto Tracker — Telegram bot (v1).

Tracks Stellar and BNB Chain wallets and alerts on new transactions.

SECURITY: the Telegram bot token comes ONLY from the TELEGRAM_BOT_TOKEN
environment variable (or a local .env file). It is never stored in this
repo, never logged, and never hard-coded. The bot owner supplies the
(real, regenerated) token at deploy time.
"""
import logging
import os
from datetime import date, datetime, timedelta, timezone

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from db import Database
from trackers import bsc, stellar
from trackers.common import Tx, detect_network, shorten

load_dotenv()

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
log = logging.getLogger("allchain")

DB = Database(os.environ.get("TRACKER_DB", "tracker.db"))
POLL_SECONDS = int(os.environ.get("POLL_SECONDS", "60"))
HISTORY_LIMIT = 20
HISTORY_FETCH = 50

HELP_TEXT = (
    "👋 Welcome to All-Chain Crypto Tracker!\n\n"
    "I watch crypto wallets across networks and alert you when money moves.\n\n"
    "Commands:\n"
    "/track <address> — watch a wallet (Stellar G... or BNB Chain 0x...)\n"
    "/untrack <address> — stop watching a wallet\n"
    "/list — show the wallets you are watching\n"
    "/history <address> — transactions from the last 7 days\n"
    "/history <address> <days> — transactions from the last N days\n"
    "/history <address> <start YYYY-MM-DD> <end YYYY-MM-DD> — "
    "transactions between two dates\n"
    "/help — show this list again\n\n"
    "Networks in v1: Stellar and BNB Chain. "
    "More networks coming later."
)


def _audit(update: Update, detail: str) -> None:
    DB.log_event(update.effective_chat.id if update.effective_chat else None,
                 "command", detail)


def _tx_date(tx: Tx) -> date | None:
    try:
        return datetime.fromisoformat(
            tx.timestamp.replace("Z", "+00:00")
        ).date()
    except ValueError:
        return None


def _format_tx(tx: Tx) -> str:
    return (
        f"💰 {tx.amount} {tx.asset}  ({tx.network})\n"
        f"From: {shorten(tx.from_address)}\n"
        f"To: {shorten(tx.to_address)}\n"
        f"🕒 {tx.timestamp}\n"
        f"🔗 {tx.explorer_url}"
    )


def _fetch(network: str, address: str, limit: int) -> list[Tx]:
    if network == "stellar":
        return stellar.get_transactions(address, limit=limit)
    if network == "bsc":
        return bsc.get_transactions(address, limit=limit)
    raise ValueError(f"Unknown network: {network}")


# --- commands ---------------------------------------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _audit(update, "/start")
    await update.message.reply_text(HELP_TEXT)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _audit(update, "/help")
    await update.message.reply_text(HELP_TEXT)


async def track(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _audit(update, f"/track {' '.join(context.args)}")
    if not context.args:
        await update.message.reply_text(
            "Usage: /track <address>\n"
            "Stellar addresses start with G (56 chars), "
            "BNB Chain addresses start with 0x (42 chars)."
        )
        return
    address = context.args[0].strip()
    network = detect_network(address)
    if network is None:
        await update.message.reply_text(
            "I don't recognise that address format.\n"
            "Stellar: G followed by 55 letters/numbers (56 total).\n"
            "BNB Chain: 0x followed by 40 hex characters."
        )
        return
    if network == "stellar":
        try:
            if not stellar.account_exists(address):
                await update.message.reply_text(
                    "That Stellar account doesn't exist yet (it has never "
                    "been funded). I can't track an unfunded account — "
                    "check the address and try again."
                )
                return
        except stellar.StellarError as exc:
            await update.message.reply_text(f"Stellar check failed: {exc}")
            return
    warning = ""
    added = DB.add_wallet(update.effective_chat.id, address, network)
    if not added:
        await update.message.reply_text(
            f"Already watching {shorten(address)} ({network})."
        )
        return
    await update.message.reply_text(
        f"✅ Now watching {shorten(address)} on {network}. "
        f"I'll alert you here when it moves.{warning}"
    )


async def untrack(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _audit(update, f"/untrack {' '.join(context.args)}")
    if not context.args:
        await update.message.reply_text("Usage: /untrack <address>")
        return
    address = context.args[0].strip()
    removed = DB.remove_wallet(update.effective_chat.id, address)
    if removed:
        await update.message.reply_text(
            f"🛑 Stopped watching {shorten(address)}."
        )
    else:
        await update.message.reply_text(
            f"I wasn't watching {shorten(address)}."
        )


async def list_wallets(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _audit(update, "/list")
    wallets = DB.list_wallets(update.effective_chat.id)
    if not wallets:
        await update.message.reply_text(
            "You're not watching any wallets yet.\n"
            "Add one with /track <address>."
        )
        return
    lines = ["📋 Wallets you are watching:\n"]
    for _wid, _chat, address, network, added_at in wallets:
        lines.append(f"• {shorten(address)} — {network} (since {added_at[:10]})")
    await update.message.reply_text("\n".join(lines))


async def history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _audit(update, f"/history {' '.join(context.args)}")
    args = context.args
    if not args:
        await update.message.reply_text(
            "Usage:\n"
            "/history <address>\n"
            "/history <address> <days>\n"
            "/history <address> <start YYYY-MM-DD> <end YYYY-MM-DD>"
        )
        return
    address = args[0].strip()
    network = detect_network(address)
    if network is None:
        await update.message.reply_text(
            "I don't recognise that address format. "
            "Stellar starts with G, BNB Chain starts with 0x."
        )
        return
    # Work out the date range.
    today = date.today()
    start = end = None
    try:
        if len(args) == 1:
            start, end = today - timedelta(days=7), today
        elif len(args) == 2:
            days = int(args[1])
            if days < 1 or days > 365:
                raise ValueError("days must be 1–365")
            start, end = today - timedelta(days=days), today
        elif len(args) == 3:
            start = datetime.strptime(args[1], "%Y-%m-%d").date()
            end = datetime.strptime(args[2], "%Y-%m-%d").date()
            if start > end:
                raise ValueError("start date is after end date")
        else:
            raise ValueError("too many arguments")
    except ValueError as exc:
        await update.message.reply_text(
            f"Couldn't read those dates: {exc}\n"
            "Use /history <address> <start YYYY-MM-DD> <end YYYY-MM-DD>."
        )
        return
    wallet_row = None
    if network == "bsc":
        # BSC history = what the bot has stored since it started watching
        # this wallet, topped up with a live scan of recent blocks.
        txs: list[Tx] = []
        seen_hashes: set[str] = set()
        wallet_row = next(
            (w for w in DB.list_wallets(update.effective_chat.id)
             if w[2].lower() == address.lower()),
            None,
        )
        if wallet_row is not None:
            for row in DB.bsc_history(
                wallet_row[0], start.isoformat(), end.isoformat(), HISTORY_FETCH
            ):
                tx_hash, frm, to, amount, asset, ts, url = row
                txs.append(Tx("bsc", tx_hash, frm, to, amount, asset, ts, url))
                seen_hashes.add(tx_hash)
        try:
            for tx in bsc.get_transactions(address, limit=HISTORY_FETCH):
                if tx.tx_hash not in seen_hashes:
                    txs.append(tx)
                    seen_hashes.add(tx.tx_hash)
        except bsc.BscError as exc:
            if not txs:
                await update.message.reply_text(f"Couldn't fetch transactions: {exc}")
                return
    else:
        try:
            txs = _fetch(network, address, HISTORY_FETCH)
        except (stellar.StellarError, bsc.BscError) as exc:
            await update.message.reply_text(f"Couldn't fetch transactions: {exc}")
            return
    in_range = [t for t in txs if (d := _tx_date(t)) and start <= d <= end]
    if network == "bsc" and wallet_row is None and not in_range:
        await update.message.reply_text(
            f"No {network} transactions for {shorten(address)} "
            f"between {start} and {end}.\n"
            "Note: this wallet is not tracked yet, so I could only scan "
            "recent blocks. Use /track to watch it and I will build a "
            "full history from then on."
        )
        return
    if not in_range:
        await update.message.reply_text(
            f"No {network} transactions for {shorten(address)} "
            f"between {start} and {end}."
        )
        return
    lines = [
        f"📜 {network} transactions for {shorten(address)} "
        f"({start} to {end}):\n"
    ]
    for tx in in_range[:HISTORY_LIMIT]:
        lines.append(_format_tx(tx))
        lines.append("")
    if len(in_range) > HISTORY_LIMIT:
        lines.append(f"...and {len(in_range) - HISTORY_LIMIT} more.")
    await update.message.reply_text("\n".join(lines))


# --- background polling -------------------------------------------------

async def poll_wallets(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Every POLL_SECONDS: alert each chat about new transactions.

    Stellar wallets are checked one by one (Horizon API). BSC wallets
    share one block scan per cycle: new blocks since the last scan are
    read once from a free public node, and every matching transfer is
    stored (so /history grows) and alerted.
    """
    wallets = DB.list_wallets()

    # --- BSC: one shared block scan for every BSC wallet --------------
    bsc_wallets = [w for w in wallets if w[3] == "bsc"]
    if bsc_wallets:
        try:
            latest = bsc.latest_block()
        except bsc.BscError as exc:
            log.warning("BSC latest-block check failed: %s", exc)
            latest = None
        if latest is not None:
            last = DB.get_meta("bsc_last_block")
            from_block = int(last) + 1 if last else latest
            # Bound the catch-up window after downtime (~1 hour of blocks).
            from_block = max(from_block, latest - 1200 + 1)
            if from_block <= latest:
                try:
                    found, head = bsc.scan_blocks(
                        [w[2] for w in bsc_wallets], from_block, latest
                    )
                except bsc.BscError as exc:
                    log.warning("BSC block scan failed: %s", exc)
                    found, head = {}, from_block - 1
                for wallet_id, chat_id, address, _network, _added in bsc_wallets:
                    txs = found.get(address.lower(), [])
                    if not txs:
                        continue
                    # First ever poll for this wallet: save silently so
                    # the user is not spammed with old transactions.
                    seeding = not DB.has_any_seen(wallet_id)
                    for tx in txs:  # already oldest first
                        DB.save_bsc_tx(wallet_id, tx)
                        DB.mark_seen(wallet_id, tx.tx_hash)
                        if seeding:
                            continue
                        text = f"🔔 New bsc transaction\n\n" + _format_tx(tx)
                        try:
                            await context.bot.send_message(chat_id=chat_id, text=text)
                            DB.log_event(
                                chat_id, "alert",
                                f"bsc {tx.tx_hash} {tx.amount} {tx.asset}",
                            )
                        except Exception as exc:  # noqa: BLE001
                            log.warning("Alert send failed for chat %s: %s", chat_id, exc)
                # Advance the bookmark only to the head the scan actually
                # covered — never backwards, never past an unscanned block.
                last_int = int(last) if last else 0
                if head > last_int:
                    DB.set_meta("bsc_last_block", str(head))

    # --- Stellar (and any other per-wallet network): one by one -------
    for wallet_id, chat_id, address, network, _added in wallets:
        if network == "bsc":
            continue
        try:
            txs = _fetch(network, address, 10)
        except (stellar.StellarError, bsc.BscError) as exc:
            log.warning("Poll failed for %s (%s): %s", address, network, exc)
            continue
        # First ever poll for this wallet: seed the seen list silently so
        # the user is not spammed with old transactions.
        if not DB.has_any_seen(wallet_id):
            for tx in txs:
                DB.mark_seen(wallet_id, tx.tx_hash)
            continue
        new_txs = [t for t in txs if not DB.is_seen(wallet_id, t.tx_hash)]
        for tx in reversed(new_txs):  # oldest first, so alerts read in order
            DB.mark_seen(wallet_id, tx.tx_hash)
            text = (
                f"🔔 New {network} transaction\n\n" + _format_tx(tx)
            )
            try:
                await context.bot.send_message(chat_id=chat_id, text=text)
                DB.log_event(chat_id, "alert",
                             f"{network} {tx.tx_hash} {tx.amount} {tx.asset}")
            except Exception as exc:  # noqa: BLE001 - keep polling other wallets
                log.warning("Alert send failed for chat %s: %s", chat_id, exc)


def main() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print(
            "ERROR: TELEGRAM_BOT_TOKEN is not set.\n"
            "Set it in your environment (or a local .env file) to run the bot.\n"
            "The token is never stored in this repo — the owner supplies it "
            "at deploy time."
        )
        raise SystemExit(1)
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("track", track))
    app.add_handler(CommandHandler("untrack", untrack))
    app.add_handler(CommandHandler("list", list_wallets))
    app.add_handler(CommandHandler("history", history))
    app.job_queue.run_repeating(poll_wallets, interval=POLL_SECONDS, first=10)
    log.info("All-Chain Crypto Tracker started (poll every %ss).", POLL_SECONDS)
    app.run_polling()


if __name__ == "__main__":
    main()
