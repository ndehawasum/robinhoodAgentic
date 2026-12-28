"""Phase 1 downloads from Alpaca, written to research/data/ (git-ignored).

    python -m fr.fetch corporate_actions   # splits, dividends, mergers, name changes 2021-2026
    python -m fr.fetch delisted            # bars for acquired/removed stocks missing from the panel
    python -m fr.fetch etfs                # SPY, QQQ, IWM and the 11 sector ETFs
    python -m fr.fetch total_return        # adjustment=all and raw bars for every symbol (run after scan)
    python -m fr.fetch scan                # every 1-4 letter ticker, to catch delistings with no event

Run from research/. Reuses the rate-limited client in Setup-PlayBook/playbook_backtest/fetch_alpaca.py.
Downloads end on 2026-09-30, so the locked holdout A is never fetched.
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PBT = os.path.join(ROOT, "..", "Setup-PlayBook", "playbook_backtest")
sys.path.insert(0, PBT)
import fetch_alpaca as fa  # noqa: E402

OUT = os.path.join(ROOT, "data")
START, END = "2022-01-01", "2026-09-30"
CA_START = "2021-07-01"          # a little before the panel, to catch events that end a symbol early
ETFS = ["SPY", "QQQ", "IWM", "XLK", "XLF", "XLV", "XLE", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC"]
CA_TYPES = ("forward_split,reverse_split,unit_split,cash_dividend,stock_dividend,spin_off,"
            "cash_merger,stock_merger,stock_and_cash_merger,redemption,name_change,worthless_removal")


def panel_daily_paths() -> list[str]:
    return sorted(glob.glob(os.path.join(PBT, "data", "daily", "*.parquet")) +
                  glob.glob(os.path.join(PBT, "data_oos", "daily", "*.parquet")))


def panel_symbols() -> set[str]:
    return set(pd.concat([pd.read_parquet(p, columns=["symbol"]) for p in panel_daily_paths()])["symbol"])


def _quarters(start: str, end: str):
    s = pd.Timestamp(start)
    while s <= pd.Timestamp(end):
        e = min(s + pd.offsets.QuarterEnd(0), pd.Timestamp(end))
        yield s.strftime("%Y-%m-%d"), e.strftime("%Y-%m-%d")
        s = e + pd.Timedelta(days=1)


def cmd_corporate_actions(c: fa.Client):
    rows = []
    for a, b in _quarters(CA_START, END):
        params = {"types": CA_TYPES, "start": a, "end": b, "limit": 1000}
        for page in c.paginate(f"{fa.DATA}/v1/corporate-actions", params, "corporate_actions"):
            for kind, items in (page or {}).items():
                rows += [{"type": kind, **it} for it in items]
        print(f"corporate actions {a}..{b}: {len(rows)} so far", flush=True)
    df = pd.DataFrame(rows).drop_duplicates("id")
    df = df.astype({col: "string" for col in df.columns if df[col].dtype == object})
    fa._write(df, os.path.join(OUT, "corporate_actions.parquet"))
    print(df["type"].value_counts().to_string())


def delisted_candidates(ca: pd.DataFrame, have: set[str]) -> pd.DataFrame:
    """Symbols that a corporate action says stopped trading, and that the panel lacks.

    Alpaca files a renamed stock's history under its new symbol, so a name change only adds the
    old symbol when the new one is missing too. Asking for an old symbol that has been reused by
    another security would return the wrong company's bars."""
    out = []
    for kind, col in (("cash_mergers", "acquiree_symbol"), ("stock_mergers", "acquiree_symbol"),
                      ("stock_and_cash_mergers", "acquiree_symbol"), ("worthless_removals", "symbol"),
                      ("redemptions", "symbol")):
        if col in ca:
            sub = ca[(ca["type"] == kind) & ca[col].notna()]
            date = sub.get("effective_date", sub.get("process_date"))
            out.append(pd.DataFrame({"symbol": sub[col], "event": kind, "event_date": date}))
    nc = ca[ca["type"] == "name_changes"]
    nc = nc[~nc["new_symbol"].isin(have)]
    out.append(pd.DataFrame({"symbol": nc["old_symbol"], "event": "name_changes", "event_date": nc["process_date"]}))
    df = pd.concat(out)
    df = df[df["symbol"].astype(str).str.match(fa.TICKER) & ~df["symbol"].isin(have)]
    return df.sort_values("event_date").drop_duplicates("symbol", keep="last").reset_index(drop=True)


def _fetch_daily(c: fa.Client, syms: list[str], path_fmt: str, adjustment: str, batch: int = 100,
                 part: tuple[int, int] = (0, 1)):
    for i in range(0, len(syms), batch):
        path = path_fmt.format(i // batch)
        if (i // batch) % part[1] != part[0] or os.path.exists(path):
            continue
        params = {"timeframe": "1Day", "start": START, "end": END, "adjustment": adjustment,
                  "feed": "sip", "limit": 10000}
        fa._write(fa.fetch_bars(c, syms[i:i + batch], params, daily=True), path)
        print(f"{os.path.basename(path)} {i // batch + 1}/{(len(syms) + batch - 1) // batch}", flush=True)


def cmd_delisted(c: fa.Client):
    ca = pd.read_parquet(os.path.join(OUT, "corporate_actions.parquet"))
    cand = delisted_candidates(ca, panel_symbols())
    cand.to_csv(os.path.join(OUT, "delisted_candidates.csv"), index=False)
    print(f"{len(cand)} candidate symbols: {cand['event'].value_counts().to_dict()}")
    _fetch_daily(c, sorted(cand["symbol"]), os.path.join(OUT, "delisted_daily", "daily_{:05d}.parquet"), "split")


def cmd_etfs(c: fa.Client):
    _fetch_daily(c, ETFS, os.path.join(OUT, "etf_daily", "split_{:05d}.parquet"), "split")
    _fetch_daily(c, ETFS, os.path.join(OUT, "etf_daily", "all_{:05d}.parquet"), "all")


def cmd_total_return(c: fa.Client, part: tuple[int, int] = (0, 1)):
    syms = sorted(panel_symbols() | set(pd.read_csv(os.path.join(OUT, "delisted_candidates.csv"),
                                                     keep_default_na=False)["symbol"]))
    scanned = glob.glob(os.path.join(OUT, "scan_daily", "*.parquet"))
    if scanned:
        syms = sorted(set(syms) | set(pd.concat(pd.read_parquet(p, columns=["symbol"]) for p in scanned)["symbol"]))
    # "all" adds dividends (total-return check); "raw" gives the price actually quoted that day,
    # needed for point-in-time price filters such as prior close >= $5
    _fetch_daily(c, syms, os.path.join(OUT, "daily_all", "daily_{:05d}.parquet"), "all", part=part)
    _fetch_daily(c, syms, os.path.join(OUT, "daily_raw", "daily_{:05d}.parquet"), "raw", part=part)


def cmd_scan(c: fa.Client, batch: int = 100, per_file: int = 50, part: tuple[int, int] = (0, 1)):
    """Ask for every 1-4 letter ticker. Delistings with no corporate action (bank failures,
    exchange delistings to OTC) are missing from both the asset list and the corporate actions,
    and SIP data only covers exchange-listed trading, so this finds every listed symbol."""
    import itertools
    import string
    known = panel_symbols() | set(pd.read_csv(os.path.join(OUT, "delisted_candidates.csv"),
                                              keep_default_na=False)["symbol"])
    syms = [s for n in range(1, 5) for s in map("".join, itertools.product(string.ascii_uppercase, repeat=n))
            if s not in known]
    step = batch * per_file
    for i in range(0, len(syms), step):
        path = os.path.join(OUT, "scan_daily", f"scan_{i // step:05d}.parquet")
        if (i // step) % part[1] != part[0] or os.path.exists(path):
            continue
        params = {"timeframe": "1Day", "start": START, "end": END, "adjustment": "split",
                  "feed": "sip", "limit": 10000}
        chunk = syms[i:i + step]
        parts = [fa.fetch_bars(c, chunk[j:j + batch], params, daily=True) for j in range(0, len(chunk), batch)]
        fa._write(pd.concat(parts), path)
        print(f"scan {i + len(chunk)}/{len(syms)} ({c.n_requests} requests)", flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["corporate_actions", "delisted", "etfs", "total_return", "scan"])
    ap.add_argument("--part", default="0/1", help="scan/total_return: worker k of n, e.g. 1/3 (each at 60 req/min)")
    args = ap.parse_args(argv)
    fa.load_env()
    k, n = map(int, args.part.split("/"))
    c = fa.Client(max_per_min=180 // n)
    {"corporate_actions": cmd_corporate_actions, "delisted": cmd_delisted,
     "etfs": cmd_etfs, "total_return": lambda c: cmd_total_return(c, part=(k, n)),
     "scan": lambda c: cmd_scan(c, part=(k, n))}[args.cmd](c)
    print(f"done ({c.n_requests} requests)")


if __name__ == "__main__":
    main()
