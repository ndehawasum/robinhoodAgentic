"""Point-in-time monthly universe (PHASE0_SPEC.md section 2).

For each month, using only sessions before the month starts:
  * the entity traded on the last session before the month, on at least MIN_DAYS of the last 20;
  * raw (unadjusted) close on that session >= MIN_PRICE;
  * not an ETF/ETP or other non-common security in Alpaca's asset list;
  * ranked by mean dollar volume over the last 20 sessions; the top TOP_N are kept.

Symbols found only by the ticker scan have no asset record. They're kept but marked
classified=False, and the report shows how many reach the top 1,000.

    python -m fr.universe        # writes data/universe_monthly.parquet
"""
from __future__ import annotations

import glob
import os

import pandas as pd

from fr import fetch

TOP_N = 1000
MIN_PRICE = 5.0
LOOKBACK = 20
MIN_DAYS = 15


def build(panel: pd.DataFrame, raw_close: pd.DataFrame, cal: pd.Index, non_common: set[str],
          classified: set[str], months: list[str]) -> pd.DataFrame:
    """panel: entity_id, symbol, date, session, close, volume (split-adjusted; close*volume is the
    raw dollar volume). raw_close: symbol, date, raw_close."""
    p = panel[~panel["symbol"].isin(non_common)].merge(raw_close, on=["symbol", "date"], how="left")
    p["dollar_vol"] = p["close"] * p["volume"]
    out = []
    for m in months:
        first = cal.searchsorted(m)                 # first session of the month
        if first < LOOKBACK:
            continue
        last = first - 1
        w = p[(p["session"] > last - LOOKBACK) & (p["session"] <= last)]
        agg = w.groupby("entity_id").agg(symbol=("symbol", "last"), days=("session", "size"),
                                         last_session=("session", "max"), adv=("dollar_vol", "mean"))
        lastp = w[w["session"] == last].set_index("entity_id")["raw_close"]
        agg["raw_close"] = lastp.reindex(agg.index)
        alive = (agg["last_session"] == last) & (agg["days"] >= MIN_DAYS)
        ok = alive & (agg["raw_close"] >= MIN_PRICE)
        # an entity with no raw bar can't pass the price filter; count the ones that would rank
        no_raw = agg[alive & agg["raw_close"].isna()].nlargest(TOP_N, "adv")
        top = agg[ok].nlargest(TOP_N, "adv").reset_index()
        top["rank"] = range(1, len(top) + 1)
        top["month"] = m
        top["classified"] = top["symbol"].isin(classified)
        top["no_raw_above_cutoff"] = int((no_raw["adv"] >= top["adv"].min()).sum()) if len(top) else 0
        out.append(top[["month", "entity_id", "symbol", "rank", "adv", "raw_close", "classified",
                        "no_raw_above_cutoff"]])
    return pd.concat(out, ignore_index=True)


def main():
    from fr.clean import calendar
    cal = calendar()
    panel = pd.read_parquet(os.path.join(fetch.OUT, "panel_daily.parquet"),
                            columns=["entity_id", "symbol", "date", "session", "close", "volume"])
    raw = pd.concat(pd.read_parquet(p, columns=["symbol", "date", "close"])
                    for p in glob.glob(os.path.join(fetch.OUT, "daily_raw", "*.parquet")))
    raw = raw.rename(columns={"close": "raw_close"})
    assets = pd.read_csv(os.path.join(fetch.PBT, "data", "assets.csv"), keep_default_na=False)
    non_common = set(assets.loc[assets["security_type"] != "CS", "symbol"])
    # scan-only symbols have no asset record; overrides/non_common.csv lists the reviewed non-stocks
    non_common |= set(pd.read_csv(os.path.join(fetch.ROOT, "overrides", "non_common.csv"))["symbol"])
    classified = set(assets["symbol"])
    months = pd.date_range("2022-02-01", "2026-09-01", freq="MS").strftime("%Y-%m-%d").tolist()
    u = build(panel, raw, cal, non_common, classified, months)
    u.to_parquet(os.path.join(fetch.OUT, "universe_monthly.parquet"), index=False)
    s = u.groupby("month").agg(n=("entity_id", "size"), unclassified=("classified", lambda c: (~c).sum()),
                               min_adv=("adv", "min"), no_raw_above_cutoff=("no_raw_above_cutoff", "first"))
    print(s.to_string())


if __name__ == "__main__":
    main()
