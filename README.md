# robinhood-agentic

An agentic trading bot for Robinhood: pluggable strategies decide what to trade, an executor places
the orders. **Defaults to dry-run** - it will not place a real order unless you explicitly opt in.

Uses the unofficial [`robin_stocks`](https://github.com/jmfernandes/robin_stocks) library, since
Robinhood has no public retail trading API. Review Robinhood's Terms of Service before running this
against a live account, and use at your own risk - this is example/starter code, not financial advice.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env  # then fill in your credentials
```

Robinhood will likely prompt for an SMS/authenticator MFA code on first login; `robin_stocks` will ask
for it interactively in the terminal.

## Usage

```bash
# Dry run (default) - logs what it would do, places no orders
robinhood-agentic -s AAPL -s MSFT

# Live trading - set in .env: ROBINHOOD_LIVE_TRADING=true
robinhood-agentic -s AAPL --short-window 5 --long-window 20 --dollars-per-trade 100
```

## Project layout

- `src/robinhood_agentic/client.py` - read-only wrapper over `robin_stocks` (quotes, positions, history)
- `src/robinhood_agentic/orders.py` - order execution with the dry-run/live-trading safety gate
- `src/robinhood_agentic/strategies/` - pluggable `Strategy` implementations (see `base.py`)
- `src/robinhood_agentic/agent.py` - orchestrates strategy -> order intents -> execution
- `src/robinhood_agentic/cli.py` - command-line entry point

To add a strategy, subclass `Strategy` in `strategies/`, implement `decide()`, and wire it up in `cli.py`.

## Tests

```bash
pytest
```
