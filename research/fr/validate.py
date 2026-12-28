"""Phase 1 exit checks on the cleaned panel. Writes reports/phase1_quality.md.

    python -m fr.validate
"""
from __future__ import annotations

import glob
import json
import os

import numpy as np
import pandas as pd

from fr import fetch, holdout

REPORTS = os.path.join(fetch.ROOT, "reports")
# Delistings 2022-2026 that a survivor-only panel would miss (mergers, failures, bankruptcies).
KNOWN_DELISTED = ["TWTR", "SIVB", "FRC", "SBNY", "ATVI", "SPLK", "X", "HES", "PXD", "VMW", "WE"]
DEV_START, DEV_END = "2023-01-01", "2026-09-30"


def check_holdout(df):
    n = int(holdout.locked_mask(df["date"], warmup=True).sum())
    return n == 0, f"{n} rows inside holdout A (2022 kept as warm-up only)"


def check_bars(df):
    hi_bad = df["high"] < df[["open", "close", "low"]].max(axis=1) - 1e-9
    lo_bad = df["low"] > df[["open", "close", "high"]].min(axis=1) + 1e-9
    dups = df.duplicated(["symbol", "date"]).sum()
    nonpos = (df[["open", "high", "low", "close"]] <= 0).any(axis=1).sum()
    zero_vol = (df["volume"] <= 0).sum()
    ok = not (hi_bad.sum() or lo_bad.sum() or dups or nonpos or zero_vol)
    return ok, (f"high below body {hi_bad.sum()}, low above body {lo_bad.sum()}, duplicates {dups}, "
                f"prices <= 0 {nonpos}, zero-volume rows {zero_vol}")


def check_returns(df):
    span = df.groupby("entity_id")["session"].diff()
    bad = df["ret_valid"] & ~(span <= 5)
    return bad.sum() == 0, f"{bad.sum()} valid returns span a gap > 5 sessions or an entity start"


def check_survivorship(df):
    have = set(df["symbol"])
    missing = [s for s in KNOWN_DELISTED if s not in have]
    # trend numbers on common stocks only: the scan also pulled in thousands of active ETFs
    assets = pd.read_csv(os.path.join(fetch.PBT, "data", "assets.csv"), keep_default_na=False)
    non_common = set(assets.loc[assets["security_type"] != "CS", "symbol"])
    non_common |= set(pd.read_csv(os.path.join(fetch.ROOT, "overrides", "non_common.csv"))["symbol"])
    df = df[~df["symbol"].isin(non_common)]
    last = df.groupby("entity_id")["date"].max()
    ended = last[last < "2026-09-01"]
    per_year = ended.str[:4].value_counts().sort_index().to_dict()
    daily = df.groupby("date")["entity_id"].nunique()
    yr = daily.groupby(daily.index.str[:4]).mean().round().astype(int).to_dict()
    return not missing, (f"known delisted missing: {missing or 'none'}; entities ending per year: {per_year}; "
                         f"mean entities/day by year: {yr} (ETFs and other non-common securities excluded)")


def check_big_moves(df):
    big = df["ret_1d"].abs() > 0.5
    unlabelled = (big & df["move_label"].isna()).sum()
    counts = df.loc[big, "move_label"].value_counts().to_dict()
    return unlabelled == 0, f"unlabelled {unlabelled}; labels {counts}"


def check_etfs(cal):
    etf = pd.concat(pd.read_parquet(p) for p in glob.glob(os.path.join(fetch.OUT, "etf_daily", "split_*.parquet")))
    dev = [d for d in cal if DEV_START <= d <= DEV_END]
    have = etf[etf["date"].isin(dev)].groupby("symbol")["date"].nunique()
    short = {s: int(have.get(s, 0)) for s in fetch.ETFS if have.get(s, 0) < len(dev)}
    return not short, f"{len(dev)} dev sessions; ETFs with gaps: {short or 'none'}"


def check_total_return(df):
    """Our total returns (split return x event-day dividend factor) vs Alpaca's adjusted closes,
    compounded over 20 sessions. Rounding noise averages out; a missed or wrong dividend doesn't."""
    if df["close_tr"].isna().all():
        return None, "adjustment=all bars not downloaded yet (python -m fr.fetch total_return)"
    d = df[["entity_id", "session", "ret_1d", "ret_valid", "close_tr", "close"]].copy()
    d["block"] = d["session"] // 20
    d["lr"] = np.log1p(d["ret_1d"].where(d["ret_valid"]))
    g = d.groupby(["entity_id", "block"])
    ours = g["lr"].sum()
    ok = g["ret_valid"].all() & (g.size() >= 15) & g["close_tr"].apply(lambda c: c.notna().all())
    first = g["close_tr"].first()
    last = g["close_tr"].last()
    cl_first = g["close"].first()
    cl_last = g["close"].last()
    # Alpaca's adjusted 20-session return, from the block's first close to its last close
    alp = np.log(last / first)
    ours_from_first = ours - np.log1p(g["ret_1d"].first())        # drop the return into the block
    diff = (ours_from_first - alp)[ok & (cl_first > 5) & (cl_last > 5)].abs()
    bad = (diff > 0.01).mean()
    return bad < 0.005, (f"{(diff > 0.01).sum():,} of {len(diff):,} 20-session blocks (price > $5) differ from "
                         f"Alpaca's adjusted return by > 1% ({bad:.3%}); median gap {diff.median():.5f}")


def check_duplicates(df):
    traded = df[["symbol", "date", "open", "high", "low", "close", "volume"]]
    d = traded[traded.duplicated(["date", "open", "high", "low", "close", "volume"], keep=False)]
    pairs = d.groupby(["date", "open", "high", "low", "close", "volume"])["symbol"].agg(lambda s: tuple(sorted(s)))
    cnt = pairs.value_counts()
    bad = cnt[cnt >= 5]
    return bad.empty, f"ticker groups sharing >= 5 identical bars: {len(bad)} (e.g. {list(bad.index[:3])})"


def check_extreme(df):
    x = df[df["ret_valid"] & (df["ret_1d"] > 3)]
    by = x["move_label"].value_counts().to_dict()
    unconfirmed = int((x["move_label"] != "volume_confirmed").sum())
    return unconfirmed == 0, f"valid returns > +300%: {len(x)} by label {by}"


def main():
    df = pd.read_parquet(os.path.join(fetch.OUT, "panel_daily.parquet"))
    from fr.clean import calendar
    cal = calendar()
    stats = json.load(open(os.path.join(fetch.OUT, "clean_stats.json")))
    ca = pd.read_parquet(os.path.join(fetch.OUT, "corporate_actions.parquet"))
    checks = [
        ("1. Holdout guard", check_holdout(df)),
        ("2. Bars consistent", check_bars(df)),
        ("2b. Returns never span gaps or entity starts", check_returns(df)),
        ("3. Survivorship", check_survivorship(df)),
        ("3b. No ticker holds a second copy of another", check_duplicates(df)),
        ("4. Every move > 50% labelled", check_big_moves(df)),
        ("4b. Valid moves > +300% are volume-confirmed", check_extreme(df)),
        ("5. Total return matches Alpaca over 20 sessions", check_total_return(df)),
        ("6. ETF factors cover every dev session", check_etfs(cal)),
    ]
    os.makedirs(REPORTS, exist_ok=True)
    lines = ["# Phase 1 data quality report", "", f"Generated {pd.Timestamp.now():%Y-%m-%d %H:%M}.", "",
             "| Check | Result | Detail |", "|---|---|---|"]
    for name, (ok, detail) in checks:
        res = "PASS" if ok else ("PENDING" if ok is None else "**FAIL**")
        lines.append(f"| {name} | {res} | {detail} |")
    lines += ["", "## Cleaning counts", "", "| Item | Count |", "|---|---|"]
    lines += [f"| {k} | {v:,} |" for k, v in stats.items()]
    open(os.path.join(REPORTS, "phase1_quality.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
