"""Phase 1 options check: the official straddle "expected move" vs model IV (PHASE0_SPEC.md section 1).

On one sample day a week (Wednesday, or the next session), for every top-1,000 stock that month:
  * pick the first standard expiry at least MIN_SESSIONS trading sessions after the sample day;
  * take the two strikes either side of the raw close, call and put (4 contracts);
  * price each leg at its last trade in the final 30 minutes (15:30-16:00), falling back to the
    day's last trade and flagging it;
  * straddle expected move = (call + put) / S, interpolated to S, scaled by sqrt(10 / sessions);
  * IV expected move = IV x sqrt(10/252) x sqrt(2/pi), from Black-Scholes IV of the same legs, only
    where all 4 legs traded in the final 30 minutes.

    python -m fr.options contracts --part k/3     # list contracts per underlying (active + expired)
    python -m fr.options picks                    # choose the 4 contracts per stock and sample day
    python -m fr.options bars --part k/3          # near-close minute bars + daily bars for those
    python -m fr.options build                    # expected moves + comparison report
"""
from __future__ import annotations

import argparse
import glob
import os

import numpy as np
import pandas as pd

from fr import fetch, holdout
from fr.fetch import fa

OPT = os.path.join(fetch.OUT, "options")
START = "2024-02-07"           # first Wednesday with Alpaca options history
END = "2026-09-30"
MIN_SESSIONS = 10
RATE = 0.045                   # flat risk-free rate; 2-6 week ATM IV barely depends on it
NEAR_CLOSE = ("15:30", "16:00")


def sample_days(cal: pd.Index) -> list[str]:
    d = pd.to_datetime(pd.Series(cal))
    d = d[(d >= START) & (d <= END)]
    wk = d.dt.to_period("W-SUN")
    pick = d.groupby(wk).apply(lambda s: s[s.dt.weekday >= 2].min() if (s.dt.weekday >= 2).any() else s.max())
    return sorted(pick.dt.strftime("%Y-%m-%d"))


def universe_symbols() -> pd.DataFrame:
    u = pd.read_parquet(os.path.join(fetch.OUT, "universe_monthly.parquet"), columns=["month", "entity_id", "symbol"])
    return u[u["month"] >= START[:7] + "-01"]


def cmd_contracts(c: fa.Client, part=(0, 1)):
    syms = sorted(universe_symbols()["symbol"].unique())
    for i, s in enumerate(syms):
        if i % part[1] != part[0]:
            continue
        path = os.path.join(OPT, "contracts", f"{s}.parquet")
        if os.path.exists(path):
            continue
        rows = []
        for status in ("active", "inactive"):
            params = {"underlying_symbols": s, "status": status, "expiration_date_gte": START,
                      "expiration_date_lte": "2026-12-31", "limit": 10000}
            base = os.environ.get("APCA_API_BASE_URL", fa.TRADING).rstrip("/")
            try:
                for page in c.paginate(f"{base}/v2/options/contracts", params, "option_contracts"):
                    rows += [(x["symbol"], x["root_symbol"], x["underlying_symbol"], x["type"],
                              float(x["strike_price"]), x["expiration_date"], x.get("size")) for x in page]
            except RuntimeError as e:
                # Alpaca rejects underlyings it no longer lists (delisted names); record them as empty
                if "invalid underlying symbols" not in str(e):
                    raise
        df = pd.DataFrame(rows, columns=["contract", "root", "underlying", "type", "strike", "expiration", "size"])
        fa._write(df.drop_duplicates("contract"), path)
        if i % 50 == part[0]:
            print(f"contracts {i + 1}/{len(syms)} ({c.n_requests} requests)", flush=True)


def _sessions_until(cal_ext: pd.Index, day: str, exp: pd.Series) -> np.ndarray:
    """Trading sessions after `day` up to and including each expiry."""
    a = cal_ext.searchsorted(day, side="right")
    return cal_ext.searchsorted(exp.to_numpy(), side="right") - a


def extended_calendar(cal: pd.Index) -> pd.Index:
    """Real sessions to END, then weekdays (enough to count sessions to October expiries)."""
    extra = pd.bdate_range(pd.Timestamp(cal[-1]) + pd.Timedelta(days=1), "2027-01-31").strftime("%Y-%m-%d")
    return pd.Index(list(cal) + list(extra))


def choose_legs(con: pd.DataFrame, s_raw: float, day: str, cal_ext: pd.Index) -> pd.DataFrame | None:
    """The 4 contracts for one stock and sample day, or None."""
    std = con[(con["root"] == con["underlying"]) & (con["size"].astype(str) == "100")]
    std = std[std["expiration"] > day]
    if std.empty:
        return None
    exps = pd.Series(sorted(std["expiration"].unique()))
    n = _sessions_until(cal_ext, day, exps)
    ok = exps[n >= MIN_SESSIONS]
    if ok.empty:
        return None
    exp = ok.iloc[0]
    sessions = int(n[exps.index[exps == exp][0]])
    e = std[std["expiration"] == exp]
    both = e.groupby("strike")["type"].nunique()
    strikes = np.array(sorted(both[both == 2].index))
    lo, hi = strikes[strikes <= s_raw], strikes[strikes >= s_raw]
    if not len(lo) or not len(hi):
        return None
    k = sorted({lo.max(), hi.min()})
    legs = e[e["strike"].isin(k)].copy()
    legs["day"], legs["s_raw"], legs["sessions"] = day, s_raw, sessions
    return legs


def cmd_picks():
    from fr.clean import calendar
    cal = calendar()
    cal_ext = extended_calendar(cal)
    days = sample_days(cal)
    u = universe_symbols()
    raw = pd.concat(pd.read_parquet(p, columns=["symbol", "date", "close"])
                    for p in glob.glob(os.path.join(fetch.OUT, "daily_raw", "*.parquet")))
    raw = raw[raw["date"].isin(days)].rename(columns={"close": "s_raw"})
    out, missing_con = [], 0
    cons = {}
    for day in days:
        names = u[u["month"] == day[:7] + "-01"][["entity_id", "symbol"]]
        px = names.merge(raw[raw["date"] == day], on="symbol")
        for r in px.itertuples(index=False):
            if r.symbol not in cons:
                path = os.path.join(OPT, "contracts", f"{r.symbol}.parquet")
                cons[r.symbol] = pd.read_parquet(path) if os.path.exists(path) else None
            con = cons[r.symbol]
            if con is None or con.empty:
                missing_con += 1
                continue
            legs = choose_legs(con, r.s_raw, day, cal_ext)
            if legs is not None:
                legs["entity_id"] = r.entity_id
                out.append(legs)
    picks = pd.concat(out, ignore_index=True)
    picks.to_parquet(os.path.join(OPT, "picks.parquet"), index=False)
    n = picks.groupby(["day", "entity_id"]).ngroups
    print(f"{len(days)} sample days, {n:,} stock-days with legs, {len(picks):,} legs, "
          f"{picks['contract'].nunique():,} contracts; stock-days with no contract list: {missing_con:,}")


def cmd_bars(c: fa.Client, part=(0, 1), batch: int = 100):
    picks = pd.read_parquet(os.path.join(OPT, "picks.parquet"), columns=["day", "contract"]).drop_duplicates()
    for j, (day, g) in enumerate(picks.groupby("day")):
        if j % part[1] != part[0]:
            continue
        path = os.path.join(OPT, "bars", f"{day}.parquet")
        if os.path.exists(path):
            continue
        cs = sorted(g["contract"])
        rows = []
        for i in range(0, len(cs), batch):
            syms = ",".join(cs[i:i + batch])
            for tf, a, b in (("1Min", f"{day}T{NEAR_CLOSE[0]}:00", f"{day}T{NEAR_CLOSE[1]}:00"), ("1Day", day, day)):
                start = pd.Timestamp(a, tz="America/New_York").isoformat() if tf == "1Min" else a
                end = pd.Timestamp(b, tz="America/New_York").isoformat() if tf == "1Min" else b
                params = {"symbols": syms, "timeframe": tf, "start": start, "end": end, "limit": 10000}
                for page in c.paginate(f"{fa.DATA}/v1beta1/options/bars", params, "bars"):
                    for sym, lst in page.items():
                        rows += [(sym, tf, x["t"], x["c"], x["v"]) for x in lst]
        df = pd.DataFrame(rows, columns=["contract", "tf", "t", "close", "volume"])
        fa._write(df, path)
        print(f"bars {day} ({c.n_requests} requests)", flush=True)


def _norm_cdf(x):
    from math import erf, sqrt
    return 0.5 * (1 + np.vectorize(erf)(x / sqrt(2)))


def bs_price(s, k, t, r, vol, is_call):
    vol = np.maximum(vol, 1e-6)
    d1 = (np.log(s / k) + (r + 0.5 * vol ** 2) * t) / (vol * np.sqrt(t))
    d2 = d1 - vol * np.sqrt(t)
    call = s * _norm_cdf(d1) - k * np.exp(-r * t) * _norm_cdf(d2)
    put = call - s + k * np.exp(-r * t)
    return np.where(is_call, call, put)


def implied_vol(price, s, k, t, r, is_call, lo=0.01, hi=5.0, iters=60):
    """Vectorised bisection. NaN where the price is outside the model's range."""
    price, s, k, t = map(np.asarray, (price, s, k, t))
    a, b = np.full(price.shape, lo), np.full(price.shape, hi)
    pa, pb = bs_price(s, k, t, r, a, is_call), bs_price(s, k, t, r, b, is_call)
    bad = (price < pa) | (price > pb)
    for _ in range(iters):
        m = 0.5 * (a + b)
        pm = bs_price(s, k, t, r, m, is_call)
        up = pm < price
        a, b = np.where(up, m, a), np.where(up, b, m)
    return np.where(bad, np.nan, 0.5 * (a + b))


def leg_prices(picks: pd.DataFrame) -> pd.DataFrame:
    bars = pd.concat(pd.read_parquet(p).assign(day=os.path.basename(p)[:10])
                     for p in glob.glob(os.path.join(OPT, "bars", "*.parquet")))
    m = bars[bars["tf"] == "1Min"].sort_values("t").groupby(["day", "contract"]).last()["close"].rename("px_close30")
    d = bars[bars["tf"] == "1Day"].groupby(["day", "contract"]).last()["close"].rename("px_day")
    p = picks.merge(m, on=["day", "contract"], how="left").merge(d, on=["day", "contract"], how="left")
    p["near_close"] = p["px_close30"].notna()
    p["px"] = p["px_close30"].fillna(p["px_day"])
    return p


def expected_moves(p: pd.DataFrame) -> pd.DataFrame:
    p = p.copy()
    p["t"] = p["sessions"] / 252
    p["iv"] = implied_vol(p["px"].to_numpy(float), p["s_raw"].to_numpy(float), p["strike"].to_numpy(float),
                          p["t"].to_numpy(float), RATE, (p["type"] == "call").to_numpy())
    rows = []
    for (day, ent), g in p.groupby(["day", "entity_id"]):
        s, n = g["s_raw"].iloc[0], g["sessions"].iloc[0]
        by_k = g.groupby("strike").agg(straddle=("px", lambda x: x.sum() if x.notna().sum() == 2 else np.nan),
                                       legs=("px", lambda x: x.notna().sum()),
                                       near=("near_close", "sum"), iv=("iv", "mean"))
        if len(by_k) in (1, 2) and by_k["legs"].min() < 2 and (by_k["legs"] == 2).any():
            # one strike missing a leg: fall back to the fully priced strike alone (within one strike of S)
            by_k = by_k[by_k["legs"] == 2]
            method = "single"
        else:
            method = "interp" if len(by_k) == 2 else "single"
        if len(by_k) not in (1, 2) or by_k["legs"].min() < 2:
            rows.append((day, ent, s, n, np.nan, np.nan, False, False, None))
            continue
        ks = by_k.index.to_numpy()
        w = 1.0 if len(ks) == 1 else (ks[1] - s) / (ks[1] - ks[0])
        strad = w * by_k["straddle"].iloc[0] + (1 - w) * by_k["straddle"].iloc[-1]
        iv = w * by_k["iv"].iloc[0] + (1 - w) * by_k["iv"].iloc[-1]
        all_near = bool(by_k["near"].sum() == 2 * len(ks))
        em_s = strad / s * np.sqrt(MIN_SESSIONS / n)
        em_iv = iv * np.sqrt(MIN_SESSIONS / 252) * np.sqrt(2 / np.pi) if all_near else np.nan
        rows.append((day, ent, s, n, em_s, em_iv, all_near, True, method))
    return pd.DataFrame(rows, columns=["day", "entity_id", "s_raw", "sessions", "em_straddle", "em_iv",
                                       "all_legs_near_close", "priced", "em_method"])


def cmd_build():
    picks = pd.read_parquet(os.path.join(OPT, "picks.parquet"))
    holdout.assert_unlocked(picks["day"], "option sample days")
    em = expected_moves(leg_prices(picks))
    em.to_parquet(os.path.join(OPT, "expected_moves.parquet"), index=False)
    write_report(em, picks)


def write_report(em: pd.DataFrame, picks: pd.DataFrame):
    u = universe_symbols()
    days = sorted(picks["day"].unique())
    wanted = sum(len(u[u["month"] == d[:7] + "-01"]) for d in days)
    priced = int(em["priced"].sum())
    interp, single = (int((em["em_method"] == m).sum()) for m in ("interp", "single"))
    fallback_gap = (em.loc[em["em_method"] == "single", "em_straddle"].median()
                    / em.loc[em["em_method"] == "interp", "em_straddle"].median())
    both = em.dropna(subset=["em_straddle", "em_iv"])
    ratio = both["em_iv"] / both["em_straddle"]
    rank_corr = both[["em_straddle", "em_iv"]].corr(method="spearman").iloc[0, 1]
    by_year = em.assign(year=em["day"].str[:4]).groupby("year").agg(
        stock_days=("priced", "size"), priced=("priced", "mean"), near_close=("all_legs_near_close", "mean"),
        median_em=("em_straddle", "median"))
    lines = [
        "# Phase 1 options check: straddle vs IV", "",
        f"Sample: {len(days)} weekly sample days, {days[0]} → {days[-1]}; {wanted:,} universe stock-days.", "",
        "| Item | Value |", "|---|---|",
        f"| Stock-days with 4 legs chosen | {len(em):,} ({len(em) / wanted:.1%} of universe) |",
        f"| … with a straddle expected move | {priced:,} ({priced / wanted:.1%}) |",
        f"|   … from both strikes, interpolated to the price | {interp:,} ({interp / wanted:.1%}) |",
        f"|   … from one fully priced strike only (fallback) | {single:,} ({single / wanted:.1%}) |",
        f"| … with every leg trading in the last 30 min (IV usable) | {len(both):,} ({len(both) / wanted:.1%}) |",
        f"| Median straddle expected move (10 sessions) | {em['em_straddle'].median():.2%} |",
        f"| IV move / straddle move, median (IQR) | {ratio.median():.3f} ({ratio.quantile(.25):.3f}–{ratio.quantile(.75):.3f}) |",
        f"| Share where they differ by > 10% | {((ratio - 1).abs() > 0.10).mean():.1%} |",
        f"| Rank correlation across stocks | {rank_corr:.3f} |",
        f"| Median move, fallback rows / interpolated rows | {fallback_gap:.2f} |",
        "",
        "The IV and straddle columns agree almost exactly because the IV is inverted from the same leg prices",
        "(an at-the-money straddle is about 0.8·σ·√T·S). That checks the pricing and time-scaling code; it is not",
        "independent evidence for either measure. The finding that matters is coverage: the IV needs every leg to",
        "trade in the last 30 minutes, which happens on far fewer stock-days than a daily price for each leg.",
        "", "## By year", "", "| Year | Stock-days | Priced | All legs near close | Median straddle move |",
        "|---|---|---|---|---|",
        *[f"| {y} | {int(r.stock_days):,} | {r.priced:.1%} | {r.near_close:.1%} | {r.median_em:.2%} |"
          for y, r in by_year.iterrows()], "",
    ]
    os.makedirs(os.path.join(fetch.ROOT, "reports"), exist_ok=True)
    open(os.path.join(fetch.ROOT, "reports", "phase1_options.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["contracts", "picks", "bars", "build"])
    ap.add_argument("--part", default="0/1")
    args = ap.parse_args(argv)
    k, n = map(int, args.part.split("/"))
    if args.cmd in ("picks", "build"):
        return {"picks": cmd_picks, "build": cmd_build}[args.cmd]()
    fa.load_env()
    c = fa.Client(max_per_min=180 // n)
    {"contracts": cmd_contracts, "bars": cmd_bars}[args.cmd](c, part=(k, n))


if __name__ == "__main__":
    main()
