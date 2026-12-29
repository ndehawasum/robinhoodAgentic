"""Phase 1 news: fill coverage gaps, then clean headlines into one table keyed by entity.

Gaps in the playbook downloads (PHASE1_DATA_INVENTORY.md section 5):
  * nothing from 2026-01-12 to 2026-02-25 for any stock;
  * ~300 universe stocks never fetched, mostly recovered delisted names. Leaving them out would
    bring survivorship back through the news features.
Jan-May 2022 is also empty, but that's holdout B, used for warm-up only, and dev starts in 2023.

Cleaning:
  * dedupe on (id, symbol); drop holdout A dates (2022 kept as warm-up);
  * known_session: the first session whose close comes at or after the publish time (16:00 New York,
    13:00 on half days). A feature at the close of T may use only headlines with known_session <= T;
  * entity_id: the entity trading that ticker on known_session (no entity -> dropped and counted);
  * is_recap: the playbook's "stock moved" patterns (a reaction to a move, not a cause).

    python -m fr.news fill --part k/3
    python -m fr.news clean          # writes data/news_clean.parquet and reports/phase1_news.md
"""
from __future__ import annotations

import argparse
import glob
import os
import re

import numpy as np
import pandas as pd

from fr import fetch, holdout
from fr.fetch import fa

FILL = os.path.join(fetch.OUT, "news_fill")
HALF_DAYS = {"2023-07-03", "2023-11-24", "2024-07-03", "2024-11-29", "2024-12-24",
             "2025-07-03", "2025-11-28", "2025-12-24"}
RECAP = [re.compile(p, re.IGNORECASE) for p in (
    r"\b(shares|stock)\b(\s+\S+){0,3}?\s+(rise|rises|rising|rose|jump|jumps|jumped|jumping|soar|soars|soared|"
    r"soaring|surge|surges|surged|surging|fall|falls|fell|falling)\b",
    r"\bpre-?market\s+movers?\b", r"\bstocks\s+moving\b", r"\bwhy\b.{0,40}\bstock\s+is\b", r"\btop\s+gainers?\b")]


def playbook_news_paths() -> list[str]:
    return sorted(glob.glob(os.path.join(fetch.PBT, "data", "news", "*.parquet")) +
                  glob.glob(os.path.join(fetch.PBT, "data_oos", "news", "*.parquet")))


def fill_tasks() -> list[tuple[str, list[str], str, str]]:
    u = pd.read_parquet(os.path.join(fetch.OUT, "universe_monthly.parquet"), columns=["month", "symbol"])
    gap_syms = sorted(u[u["month"].isin(["2026-01-01", "2026-02-01", "2026-03-01"])]["symbol"].unique())
    have = set(pd.concat(pd.read_parquet(p, columns=["symbol"]) for p in playbook_news_paths())["symbol"])
    plans = set()
    for lst in ("lists", "lists_oos"):
        plans |= set(pd.read_csv(os.path.join(fetch.PBT, lst, "minute_download_plan.csv"),
                                 keep_default_na=False)["symbol"])
    missing = sorted(set(u[u["month"] >= "2022-06-01"]["symbol"]) - plans - have)
    return [("gap2026", gap_syms, "2026-01-01T00:00:00Z", "2026-03-01T00:00:00Z"),
            ("missing", missing, "2022-06-01T00:00:00Z", "2026-10-01T04:00:00Z")]


def cmd_fill(c: fa.Client, part=(0, 1), batch: int = 50):
    jobs = [(name, syms[i:i + batch], a, b, i // batch)
            for name, syms, a, b in fill_tasks() for i in range(0, len(syms), batch)]
    for j, (name, syms, a, b, k) in enumerate(jobs):
        path = os.path.join(FILL, f"{name}_{k:05d}.parquet")
        if j % part[1] != part[0] or os.path.exists(path):
            continue
        params = {"symbols": ",".join(syms), "start": a, "end": b, "limit": 50, "sort": "asc",
                  "include_content": "false"}
        fa._write(fa.news_to_frame(c.paginate(f"{fa.DATA}/v1beta1/news", params, "news"), set(syms)), path)
        print(f"news {name} batch {k} ({j + 1}/{len(jobs)}, {c.n_requests} requests)", flush=True)


def session_closes(cal: pd.Index) -> pd.Series:
    """UTC close timestamp of every session."""
    t = [pd.Timestamp(f"{d} {'13:00' if d in HALF_DAYS else '16:00'}", tz="America/New_York") for d in cal]
    return pd.Series(pd.DatetimeIndex(t).tz_convert("UTC"), index=cal)


def clean(news: pd.DataFrame, cal: pd.Index, panel: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    stats = {"raw_rows": len(news)}
    n = news.drop_duplicates(["id", "symbol"]).reset_index(drop=True)
    stats["duplicates_dropped"] = len(news) - len(n)
    n["published_utc"] = pd.to_datetime(n["first_published_at"], utc=True)
    n = holdout.drop_locked(n, "published_utc", warmup=True)
    stats["holdout_rows_dropped"] = stats["raw_rows"] - stats["duplicates_dropped"] - len(n)
    closes = session_closes(cal)
    pos = closes.searchsorted(n["published_utc"].to_numpy(), side="left")
    stats["after_last_session_dropped"] = int((pos >= len(closes)).sum())
    n = n[pos < len(closes)].copy()
    n["known_session"] = pos[pos < len(closes)]
    n["known_date"] = cal[n["known_session"]]

    spans = panel.groupby("entity_id").agg(symbol=("symbol", "first"), first=("session", "min"),
                                           last=("session", "max")).reset_index()
    m = n.reset_index().merge(spans, on="symbol", how="inner")
    # an entity owns news from 5 sessions before its first bar (IPO/listing news) to its last bar
    m = m[(m["known_session"] >= m["first"] - 5) & (m["known_session"] <= m["last"])]
    m = m.sort_values("first").drop_duplicates("index", keep="last")
    stats["no_entity_dropped"] = len(n) - len(m)
    m["is_recap"] = [any(p.search(h or "") for p in RECAP) for h in m["headline"]]
    out = m[["entity_id", "symbol", "id", "published_utc", "known_session", "known_date", "headline",
             "source", "is_recap"]].sort_values(["entity_id", "published_utc"]).reset_index(drop=True)
    stats["rows"] = len(out)
    stats["recap_rows"] = int(out["is_recap"].sum())
    return out, stats


def weekly_counts(out: pd.DataFrame, start: str) -> pd.Series:
    """Headlines per week, with empty weeks as 0 (groupby alone would drop them)."""
    w = out.groupby(pd.to_datetime(out["known_date"]).dt.to_period("W"))["id"].size()
    full = pd.period_range(pd.Period(start, "W"), w.index.max(), freq="W")
    return w.reindex(full, fill_value=0)


def report(out: pd.DataFrame, stats: dict):
    u = pd.read_parquet(os.path.join(fetch.OUT, "universe_monthly.parquet"), columns=["month", "entity_id"])
    p = pd.read_parquet(os.path.join(fetch.OUT, "panel_daily.parquet"), columns=["entity_id", "date"])
    last = p.groupby("entity_id")["date"].max()
    u = u[u["month"] >= "2022-07-01"]
    out = out.assign(month=out["known_date"].str[:7] + "-01")
    has = out.groupby(["month", "entity_id"]).size().rename("n").reset_index()
    cov = u.merge(has, on=["month", "entity_id"], how="left").fillna({"n": 0})
    cov["died"] = cov["entity_id"].map(last) < "2026-09-01"
    by_year = cov.assign(year=cov["month"].str[:4]).groupby("year").agg(
        any_news=("n", lambda x: (x > 0).mean()), med=("n", "median"))
    by_fate = cov.groupby("died").agg(any_news=("n", lambda x: (x > 0).mean()), med=("n", "median"))
    weekly = weekly_counts(out, "2022-07-04")
    lines = ["# Phase 1 news report", "", "| Item | Count |", "|---|---|"]
    lines += [f"| {k} | {v:,} |" for k, v in stats.items()]
    lines += ["", "## Universe coverage (share of stock-months with at least one headline)", "",
              "| Year | Any news | Median headlines |", "|---|---|---|"]
    lines += [f"| {y} | {r.any_news:.1%} | {r.med:.0f} |" for y, r in by_year.iterrows()]
    lines += ["", "| Stock later stopped trading? | Any news | Median headlines |", "|---|---|---|"]
    lines += [f"| {'yes' if k else 'no'} | {r.any_news:.1%} | {r.med:.0f} |" for k, r in by_fate.iterrows()]
    lines += ["", f"Weeks since 2022-07 with fewer than 40% of the median weekly count: "
              f"{', '.join(str(w) for w in weekly[weekly < 0.4 * weekly.median()].index) or 'none'}", ""]
    open(os.path.join(fetch.ROOT, "reports", "phase1_news.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


def cmd_clean():
    from fr.clean import calendar
    paths = playbook_news_paths() + sorted(glob.glob(os.path.join(FILL, "*.parquet")))
    news = pd.concat(pd.read_parquet(p) for p in paths)
    panel = pd.read_parquet(os.path.join(fetch.OUT, "panel_daily.parquet"), columns=["entity_id", "symbol", "session"])
    out, stats = clean(news, calendar(), panel)
    out.to_parquet(os.path.join(fetch.OUT, "news_clean.parquet"), index=False)
    report(out, stats)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fill", "clean"])
    ap.add_argument("--part", default="0/1")
    args = ap.parse_args(argv)
    if args.cmd == "clean":
        return cmd_clean()
    k, n = map(int, args.part.split("/"))
    fa.load_env()
    cmd_fill(fa.Client(max_per_min=180 // n), part=(k, n))


if __name__ == "__main__":
    main()
