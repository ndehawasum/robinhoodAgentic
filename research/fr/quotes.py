"""Daily quote collector (PHASE3C_PLAN.md §C, approved 2026-12-31). Reads quotes only; never trades.

    python -m fr.quotes              # one snapshot now -> data/quotes/<date>_<HHMM>_{stocks,options}.parquet
    python -m fr.quotes --scheduled  # same, but only on a trading day within WINDOW of a SLOTS time
    python -m fr.quotes --check      # can the scheduler read the repo and reach Alpaca? collects nothing

Scheduled twice a day, 10:15 and 15:45 New York time (approved 2026-12-31), by the launchd agent
in research/scheduler/. A run the Mac missed while asleep fires on wake; --scheduled skips it if
it's outside the window, so every file is from the time it says. Source: Alpaca market data, the only
source here that runs unattended. Limits of the free plan, recorded with every row:
  * stock quotes are IEX's book (`feed=iex`), not the national best bid/offer, so spreads can be
    wider and sizes smaller than the real market;
  * option quotes are the `indicative` feed, which Alpaca derives from OPRA and delays ~15 minutes.
Universe: the latest universe month on file. Options: every contract expiring 10–30 calendar days
out with a strike within ±10% of the stock's last trade (where debit spreads would be built).
"""
from __future__ import annotations

import datetime as dt
import os
import sys
from zoneinfo import ZoneInfo

import pandas as pd

from fr import fetch, holdout
from fr.fetch import fa

OUT = os.path.join(fetch.OUT, "quotes")
STRIKE_BAND = 0.10
DTE = (10, 30)
SLOTS = ["10:15", "15:45"]       # New York time
WINDOW = 20                      # minutes either side of a slot


def universe_now() -> list[str]:
    u = pd.read_parquet(os.path.join(fetch.OUT, "universe_monthly.parquet"), columns=["month", "symbol"])
    return sorted(u.loc[u["month"] == u["month"].max(), "symbol"].unique())


def stock_snapshots(c, syms: list[str]) -> pd.DataFrame:
    rows = []
    for i in range(0, len(syms), 100):
        js = c.get(f"{fa.DATA}/v2/stocks/snapshots", {"symbols": ",".join(syms[i:i + 100]), "feed": "iex"})
        for s, v in js.items():
            q, t = v.get("latestQuote") or {}, v.get("latestTrade") or {}
            rows.append({"symbol": s, "bid": q.get("bp"), "ask": q.get("ap"), "bid_size": q.get("bs"),
                         "ask_size": q.get("as"), "quote_time": q.get("t"), "last": t.get("p"), "trade_time": t.get("t")})
    return pd.DataFrame(rows)


def option_snapshots(c, sym: str, last: float, today: dt.date) -> pd.DataFrame:
    p = {"feed": "indicative", "limit": 1000,
         "expiration_date_gte": str(today + dt.timedelta(days=DTE[0])),
         "expiration_date_lte": str(today + dt.timedelta(days=DTE[1])),
         "strike_price_gte": round(last * (1 - STRIKE_BAND), 2), "strike_price_lte": round(last * (1 + STRIKE_BAND), 2)}
    rows = []
    for page in c.paginate(f"{fa.DATA}/v1beta1/options/snapshots/{sym}", p, "snapshots"):
        for occ, v in (page or {}).items():
            q, g = v.get("latestQuote") or {}, v.get("greeks") or {}
            rows.append({"underlying": sym, "contract": occ, "bid": q.get("bp"), "ask": q.get("ap"),
                         "bid_size": q.get("bs"), "ask_size": q.get("as"), "quote_time": q.get("t"),
                         "iv": v.get("impliedVolatility"), "delta": g.get("delta")})
    return pd.DataFrame(rows)


def skip_reason(c, ny: dt.datetime) -> str | None:
    """Why a scheduled run shouldn't collect now (None = go): market closed today, outside every
    slot's window, or past an early close."""
    base = os.environ.get("APCA_API_BASE_URL", fa.TRADING).rstrip("/")
    day = str(ny.date())
    cal = c.get(f"{base}/v2/calendar", {"start": day, "end": day})
    if not cal or cal[0]["date"] != day:
        return f"{day} is not a trading day"
    mins = ny.hour * 60 + ny.minute
    near = [s for s in SLOTS if abs(mins - (int(s[:2]) * 60 + int(s[3:]))) <= WINDOW]
    if not near:
        return f"{ny:%H:%M} New York is outside the {WINDOW}-minute window of {SLOTS}"
    if ny.strftime("%H:%M") >= cal[0]["close"]:
        return f"market closed early at {cal[0]['close']}"
    return None


def main():
    fa.load_env()
    c = fa.Client()
    now = dt.datetime.now(dt.timezone.utc)
    ny = now.astimezone(ZoneInfo("America/New_York"))
    today, stamp = ny.date(), ny.strftime("%Y-%m-%d_%H%M")
    if "--check" in sys.argv:
        print(f"{now.isoformat()} check: {len(universe_now())} universe symbols; skip_reason now: {skip_reason(c, ny)}")
        return
    if "--scheduled" in sys.argv and (why := skip_reason(c, ny)):
        print(f"{now.isoformat()} skipped: {why}")
        return
    holdout.assert_unlocked([str(today)], "quote collection date")     # holdout A ends 2026-12-31
    os.makedirs(OUT, exist_ok=True)
    st = stock_snapshots(c, universe_now())
    st["collected_utc"], st["feed"] = now.isoformat(), "iex"
    st.to_parquet(os.path.join(OUT, f"{stamp}_stocks.parquet"), index=False)
    opts = []
    for r in st.dropna(subset=["last"]).itertuples():
        try:
            opts.append(option_snapshots(c, r.symbol, r.last, today))
        except RuntimeError as e:                     # a symbol with no options: skip, keep going
            print(r.symbol, str(e)[:120], file=sys.stderr)
    op = pd.concat(opts, ignore_index=True) if opts else pd.DataFrame()
    op["collected_utc"], op["feed"] = now.isoformat(), "indicative"
    op.to_parquet(os.path.join(OUT, f"{stamp}_options.parquet"), index=False)
    print(f"{now.isoformat()} {stamp}: {len(st)} stocks, {len(op)} option contracts")


if __name__ == "__main__":
    main()
