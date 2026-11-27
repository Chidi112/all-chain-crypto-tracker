# All-Chain Crypto Tracker (@AllChainTrackerBot) — v1

A Telegram bot that tracks crypto transactions across multiple networks
and alerts you when money moves. Built for the **Concordium Trusted
Agents Hackathon** (Encode Club) — entry: *Make your Agents Accountable
with Concordium*.

v1 networks: **Stellar** and **BNB Chain**. More networks later.

## What it does

- `/track <address>` — watch a wallet. The network is auto-detected:
  Stellar addresses start with `G` (56 chars), BNB Chain addresses
  start with `0x` (42 chars).
- Background polling (every 60 seconds) checks each tracked wallet for
  new transactions and sends a Telegram alert with amount, asset,
  from/to (shortened), network, time, and an explorer link
  (stellar.expert for Stellar, bscscan.com for BNB Chain).
- `/history <address>` — transactions from the last 7 days.
  `/history <address> <days>` — last N days.
  `/history <address> <start YYYY-MM-DD> <end YYYY-MM-DD>` —
  transactions between two dates.
- `/untrack <address>` and `/list` manage the wallets you watch.
- Every alert sent and every command used is recorded in a local
  SQLite `audit_log` table — the seed of the Concordium audit trail.

## Install

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Run locally

```bash
cp .env.example .env   # then fill in the values (see below)
python bot.py
```

## Secrets — read this

- **Telegram bot token:** comes ONLY from the `TELEGRAM_BOT_TOKEN`
  environment variable (or a local `.env` file). It is never stored in
  this repo, never logged, and never hard-coded. The bot owner holds
  the real (regenerated) token and supplies it at deploy time.
  Get/make a token from [@BotFather](https://t.me/BotFather) on
  Telegram (`/mybots` → your bot → API Token).
- **BNB Chain tracking needs no API key.** It reads BSC directly
  from free public nodes (LlamaRPC, with the official BSC seed node
  as fallback) by scanning new blocks for transfers touching a
  tracked wallet. No key, no signup, no cost.
  
  (Background: BscScan no longer issues free keys, and Etherscan API
  V2's free plan does not cover BNB Chain — chain 56 is paid-only
  from $49/mo. A free Etherscan key returns "Free API access is not
  supported for this chain", so the bot does not use it.)

## Commands

| Command | What it does |
|---|---|
| `/start` | Welcome + command list |
| `/help` | Command list |
| `/track <address>` | Watch a wallet (auto-detects Stellar / BNB Chain) |
| `/untrack <address>` | Stop watching a wallet |
| `/list` | Show the wallets you watch |
| `/history <address>` | Last 7 days of transactions |
| `/history <address> <days>` | Last N days |
| `/history <address> <start> <end>` | Between two dates (YYYY-MM-DD) |

## Tests

```bash
python test_clients.py
```

Verifies the Stellar client against the real Horizon API, the BSC
client against free public RPC nodes (no key), network detection,
and the SQLite storage. Needs no Telegram token.

## Project layout

```
bot.py              entry point (commands + polling loop)
db.py               SQLite: wallets, seen transactions, audit log
trackers/
  common.py         shared Tx type, network detection, address shortening
  stellar.py        Stellar via public Horizon API (no key)
  bsc.py            BNB Chain via free public RPC (no key)
test_clients.py     live API checks + storage smoke test
requirements.txt
.env.example        placeholders only — never real secrets
```

## Concordium accountability — done (27 Nov 2026)

- **Agent Registry:** registered on Concordium testnet as **Agent #1529**
  (Agent ID / badge `JyP9YaxLtenvRygAvGQj4`, status Active, owner
  `3jrcJeoWrE1jjTyNvc4b6oHCfQAVsxBB3h9mL4Qm8Sctm463Fu`).
- **ERC-8004 Agent Card:** [`agent-card.json`](agent-card.json) carries the
  Concordium badge extension and the registration. Its on-chain link
  was pinned with `CIS-8004.setAgentURI` on contract `12802,0`
  (tx `23197a1ef38e3ed24dabb322ae0ae38966f2afa80dc1fedd41fd130b517ae351`).
- **Badge verified:** the registry check reports `badge_valid: true`
  with no issues — the card fetched from this repo matches the
  on-chain metadata hash exactly.
- **Sign page:** [`sign-page.html`](sign-page.html) lets the owner pin
  the card link from their own wallet (WalletConnect, testnet).

## Deploy (hosted, so the bot stays on 24/7)

The bot is a long-running worker — it must run on a server, not a phone.
Free option: **Koyeb** (free instance, no card needed).

1. In Koyeb: Create a service → Worker → connect this repo
   (`Chidi112/all-chain-crypto-tracker`), branch `main`.
2. Build command `pip install -r requirements.txt`, run command
   `python bot.py` (Python).
3. Set these environment variables in the Koyeb dashboard:
   - `TELEGRAM_BOT_TOKEN` — a fresh token from [@BotFather](https://t.me/BotFather)
     (`/mybots` → @AllChainTrackerBot → API Token). The old token was
     revoked on 22 Nov 2026, so a new one is required — never commit it.
   - `POLL_SECONDS` — `60` (already the default).
   No API key is needed for BNB Chain tracking (free public RPC).
4. Deploy. The worker runs `bot.py` continuously; the SQLite database
   (`tracker.db`) lives on the worker's disk.

Note: Render was tried first (27 Nov 2026) but its free worker tier
does not exist — the cheapest Background Worker is $7/month and
creating a Blueprint service requires a credit card for identity
verification, so Render is not used. `render.yaml` is kept only as a
reference for a paid setup.

## What is NOT built yet (next steps)

- **Audit trail on-chain:** the local `audit_log` is the seed; later
  it is anchored/published so anyone can verify what the bot did.
- **x402 payments** for APIs/data, and sponsored transactions.
- More networks (Ethereum next) and BEP-20 token transfers.
