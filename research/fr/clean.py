"""Phase 1 cleaning: one daily panel with entity IDs, valid-return flags and big-move labels.

Rules (PHASE1_DATA_INVENTORY.md, section 2):
  * Zero-volume bars are not trades. They're dropped from the panel and counted.
  * Renamed companies are kept once. Alpaca files a renamed stock's history under its new ticker,
    so fetching the old ticker as well gives a second copy (FB = META, SQ = XYZ). Rows with
    identical date and OHLCV under two tickers (at least MIN_DUP_ROWS of them for the pair) are
    kept only under the ticker with the longer history.
  * A symbol's history is split into entities where trading stops for more than ENTITY_GAP
    sessions, or where a corporate action replaces the security (CUSIP change, worthless removal)
    *and* the price jumps by more than BREAK_JUMP. A CUSIP change with a continuous price is the
    same company (reorganisation, redomicile), so it isn't split.
  * ret_1d is the close-to-close total return within an entity, across gaps of at most RET_MAX_GAP
    sessions: the split-adjusted return times div_factor. div_factor is the day's change in
    close_tr/close (Alpaca adjustment=all), applied only on dividend/spin-off ex-dates or when it moves
    more than DIV_NOISE, because Alpaca rounds adjusted prices to the cent. So dividends and spin-offs
    don't show as crashes. Where adjusted closes are missing it's the split-only return
    (ret_source="split"), voided on spin-off ex-dates.
  * Every move above BIG_MOVE is labelled, never silently dropped:
      split_mismatch     within CA_WINDOW of a split, and the move matches its ratio in either direction
      spike_reversal     the next bar (within RET_MAX_GAP) gives back at least half of it, on normal
                         volume, or any reversing move above EXTREME_MOVE; the reversal day is voided too
      extreme_unconfirmed above EXTREME_MOVE with no heavy volume and no corporate action
      volume_confirmed   heavy volume on the day (likely real)
      review             none of the above; kept and listed for a human look
    split_mismatch, spike_reversal and extreme_unconfirmed set ret_valid = False.

    python -m fr.clean            # writes data/panel_daily.parquet and data/big_moves.csv
"""
from __future__ import annotations

import glob
import os

import numpy as np
import pandas as pd

from fr import fetch, holdout

ENTITY_GAP = 20          # sessions without a trade that end an entity
RET_MAX_GAP = 5          # longest gap (sessions) a 1-day return may span
BIG_MOVE = 0.5           # |ret_1d| above this is labelled
EXTREME_MOVE = 3.0       # +300%: volume alone doesn't confirm a reversing move this big
BREAK_JUMP = np.log(1.5) # a CUSIP change splits the entity only if the price jumps more than 50%
SPLIT_TOL = 0.25         # move within 25% (in log terms) of a split ratio counts as a mismatch
VOL_CONFIRM = 3.0        # volume >= 3x the entity's prior 20-session median volume
CA_WINDOW = 3            # sessions either side of a corporate action date
MIN_DUP_ROWS = 5         # identical rows a ticker pair must share to count as one company
DIV_NOISE = 0.005        # adjusted/split ratio moves smaller than this are cent rounding
OHLCV = ["date", "open", "high", "low", "close", "volume"]


def raw_paths() -> list[tuple[int, str]]:
    """(priority, path): playbook panel first, then delisted fetch, then the ticker scan."""
    out = [(0, p) for p in fetch.panel_daily_paths()]
    out += [(1, p) for p in sorted(glob.glob(os.path.join(fetch.OUT, "delisted_daily", "*.parquet")))]
    out += [(2, p) for p in sorted(glob.glob(os.path.join(fetch.OUT, "scan_daily", "*.parquet")))]
    return out


def load_raw() -> pd.DataFrame:
    df = pd.concat([pd.read_parquet(p).assign(src=k) for k, p in raw_paths()], ignore_index=True)
    df = df.sort_values("src").drop_duplicates(["symbol", "date"], keep="first")
    return holdout.drop_locked(df, "date", warmup=True)


def drop_cross_symbol_duplicates(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Remove the second copy of a renamed company. Returns (df, dropped pairs summary)."""
    traded = df[df["volume"] > 0]
    d = traded[traded.duplicated(OHLCV, keep=False)]
    if d.empty:
        return df, pd.DataFrame(columns=["symbol", "symbol_keep", "rows"])
    n = df.groupby("symbol").size()
    d = d.assign(n=d["symbol"].map(n)).sort_values(OHLCV + ["n", "symbol"],
                                                   ascending=[True] * 6 + [False, True])
    keep = d.drop_duplicates(OHLCV)[OHLCV + ["symbol"]].rename(columns={"symbol": "symbol_keep"})
    pairs = d.reset_index().merge(keep, on=OHLCV)
    pairs = pairs[pairs["symbol"] != pairs["symbol_keep"]]
    cnt = pairs.groupby(["symbol", "symbol_keep"]).size().rename("rows")
    real = cnt[cnt >= MIN_DUP_ROWS].reset_index()
    drop_idx = pairs.merge(real[["symbol", "symbol_keep"]], on=["symbol", "symbol_keep"])["index"]
    return df.drop(index=drop_idx), real


def calendar() -> pd.Index:
    """Trading sessions = days SPY traded."""
    etf = pd.concat(pd.read_parquet(p) for p in glob.glob(os.path.join(fetch.OUT, "etf_daily", "split_*.parquet")))
    return pd.Index(sorted(etf.loc[etf["symbol"] == "SPY", "date"].unique()))


def total_return_closes() -> pd.DataFrame:
    paths = glob.glob(os.path.join(fetch.OUT, "daily_all", "*.parquet"))
    if not paths:
        return pd.DataFrame(columns=["symbol", "date", "close_tr", "open_tr"])
    a = pd.concat(pd.read_parquet(p, columns=["symbol", "date", "open", "close"]) for p in paths)
    return a.rename(columns={"close": "close_tr", "open": "open_tr"}).drop_duplicates(["symbol", "date"])


def security_breaks(ca: pd.DataFrame) -> pd.DataFrame:
    """(symbol, date) where the security under a ticker may change."""
    nc = ca[(ca["type"] == "name_changes") & (ca["old_cusip"] != ca["new_cusip"])]
    rows = [nc[["old_symbol", "process_date"]].set_axis(["symbol", "date"], axis=1),
            nc[["new_symbol", "process_date"]].set_axis(["symbol", "date"], axis=1)]
    wr = ca[ca["type"] == "worthless_removals"]
    rows.append(wr[["symbol", "process_date"]].set_axis(["symbol", "date"], axis=1))
    return pd.concat(rows).dropna().drop_duplicates()


def split_events(ca: pd.DataFrame) -> pd.DataFrame:
    sp = ca[ca["type"].isin(["forward_splits", "reverse_splits", "unit_splits"])].copy()
    sp["ratio"] = sp["new_rate"].astype(float) / sp["old_rate"].astype(float)   # shares after / before
    return sp[["symbol", "ex_date", "ratio"]].dropna().rename(columns={"ex_date": "date"})


def _event_rows(df, events, cal, window):
    """Index of df rows within `window` sessions of an event (symbol, date) -> merged frame."""
    ev = events.assign(symbol=events["symbol"].astype(str), session_e=cal.get_indexer(events["date"]))
    m = df[["symbol", "session"]].reset_index().merge(ev[ev["session_e"] >= 0], on="symbol")
    return m[(m["session"] - m["session_e"]).abs() <= window]


def clean(raw: pd.DataFrame, cal: pd.Index, ca: pd.DataFrame,
          tr: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict]:
    stats = {"raw_rows": len(raw), "raw_symbols": raw["symbol"].nunique()}
    raw, dup_pairs = drop_cross_symbol_duplicates(raw)
    stats["duplicate_rows_dropped"] = int(dup_pairs["rows"].sum()) if len(dup_pairs) else 0
    stats["duplicate_tickers_dropped"] = int(dup_pairs["symbol"].nunique()) if len(dup_pairs) else 0
    df = raw[raw["volume"] > 0].copy()
    stats["zero_volume_rows_dropped"] = len(raw) - len(df)
    off = ~df["date"].isin(cal)
    stats["off_calendar_rows_dropped"] = int(off.sum())
    df = df[~off].sort_values(["symbol", "date"]).reset_index(drop=True)
    df["session"] = cal.get_indexer(df["date"])

    # entities
    gap = df.groupby("symbol")["session"].diff()
    jump = np.log(df["close"] / df.groupby("symbol")["close"].shift(1)).abs()
    brk = pd.Series(False, index=df.index)
    sb = security_breaks(ca).astype({"symbol": str})
    if len(sb):
        # a break dated on a non-session applies to the next session the symbol trades
        sb = sb.assign(session_b=np.searchsorted(cal.to_numpy(), sb["date"].to_numpy()))
        x = df[["symbol", "session"]].reset_index().merge(sb[["symbol", "session_b"]], on="symbol")
        x = x[x["session"] >= x["session_b"]]
        brk.loc[x.loc[x.groupby(["symbol", "session_b"])["session"].idxmin(), "index"]] = True
    sec_break = brk & (jump > BREAK_JUMP)
    new_entity = gap.isna() | (gap > ENTITY_GAP) | sec_break
    df["entity_id"] = df["symbol"] + "#" + new_entity.groupby(df["symbol"]).cumsum().astype(int).astype(str)
    stats["entities"] = df["entity_id"].nunique()
    stats["entity_breaks_gap"] = int((gap > ENTITY_GAP).sum())
    stats["entity_breaks_security"] = int((sec_break & ~(gap > ENTITY_GAP)).sum())
    stats["security_events_same_company"] = int((brk & ~sec_break).sum())

    # returns (total-return closes where available)
    if tr is not None and len(tr):
        df = df.merge(tr[["symbol", "date", "close_tr", "open_tr"]], on=["symbol", "date"], how="left")
        # Alpaca's adjustment=all can push a tiny stock's early prices below zero (JTAI, LDTC)
        bad_tr = df["close_tr"].le(0) | df["open_tr"].le(0)
        stats["total_return_rows_nonpositive"] = int(bad_tr.sum())
        df.loc[bad_tr, ["close_tr", "open_tr"]] = np.nan
    else:
        df["close_tr"] = np.nan
        df["open_tr"] = np.nan
    g = df.groupby("entity_id")
    ret_split = g["close"].pct_change()
    # Alpaca's adjustment=all is multiplicative but rounded to the cent, so close_tr/close jitters
    # every day. Take the adjustment only where it's real: on dividend / spin-off ex-dates, or where
    # the ratio moves by more than rounding could explain.
    ratio = df["close_tr"] / df["close"]
    factor = ratio / ratio.groupby(df["entity_id"]).shift(1)
    cax = ca.reindex(columns=list(dict.fromkeys([*ca.columns, "source_symbol", "ex_date"])))
    ev = pd.concat([cax.loc[cax["type"].isin(["cash_dividends", "stock_dividends"]), ["symbol", "ex_date"]],
                    cax.loc[cax["type"] == "spin_offs", ["source_symbol", "ex_date"]].set_axis(["symbol", "ex_date"], axis=1)])
    ev = ev.dropna().set_axis(["symbol", "date"], axis=1).drop_duplicates()
    event = df.index.isin(_event_rows(df, ev, cal, 0)["index"]) if len(ev) else np.zeros(len(df), bool)
    apply = factor.notna() & (event | ((factor - 1).abs() > DIV_NOISE))
    df["div_factor"] = factor.where(apply, 1.0)
    df["ret_1d"] = (1 + ret_split) * df["div_factor"] - 1
    df["ret_source"] = np.where(factor.notna(), "all", "split")
    stats["dividend_adjustments_applied"] = int((apply & event).sum())
    stats["adjustments_without_ca_event"] = int((apply & ~event).sum())
    span = g["session"].diff()
    df.loc[span > RET_MAX_GAP, "ret_1d"] = np.nan
    df["ret_valid"] = df["ret_1d"].notna()
    spin = ca[ca["type"] == "spin_offs"]
    if len(spin) and "source_symbol" in spin:
        ev = spin[["source_symbol", "ex_date"]].dropna().set_axis(["symbol", "date"], axis=1)
        hit = _event_rows(df, ev, cal, 0)["index"]
        void = df.index.isin(hit) & (df["ret_source"] == "split")
        df.loc[void, "ret_valid"] = False
        stats["spin_off_split_only_returns_voided"] = int(void.sum())
    stats["returns_from_split_only_closes"] = int((df["ret_valid"] & (df["ret_source"] == "split")).sum())

    # big-move labels
    g = df.groupby("entity_id")
    big = df["ret_1d"].abs() > BIG_MOVE
    lr = np.log1p(df["ret_1d"])
    lr_next = g["ret_1d"].shift(-1).pipe(np.log1p)        # already NaN across gaps > RET_MAX_GAP
    reversal = (np.sign(lr_next) == -np.sign(lr)) & (lr_next.abs() >= 0.5 * lr.abs())
    medvol = g["volume"].transform(lambda v: v.shift(1).rolling(20, min_periods=5).median())
    vol_ok = df["volume"] >= VOL_CONFIRM * medvol
    extreme = df["ret_1d"].abs() > EXTREME_MOVE

    sp = split_events(ca)
    m = _event_rows(df.loc[big], sp, cal, CA_WINDOW)
    # an unadjusted split moves the price by the split ratio; the first bars drop by it, the fix-up jumps back
    gap_to_ratio = lr.loc[m["index"]].abs().to_numpy() - np.abs(np.log(m["ratio"].to_numpy()))
    m = m[np.abs(gap_to_ratio) < SPLIT_TOL]
    split_bad = df.index.isin(m["index"])
    ca_near = df.index.isin(_event_rows(df.loc[big], sp[["symbol", "date"]], cal, CA_WINDOW)["index"])

    label = pd.Series(pd.NA, index=df.index, dtype="string")
    label[big & vol_ok] = "volume_confirmed"
    label[big & label.isna()] = "review"
    label[big & extreme & ~vol_ok & ~ca_near] = "extreme_unconfirmed"
    spike = big & reversal & (~vol_ok | extreme)
    label[spike] = "spike_reversal"
    label[big & split_bad] = "split_mismatch"
    df["move_label"] = label
    bad = df["move_label"].isin(["spike_reversal", "split_mismatch", "extreme_unconfirmed"])
    df.loc[bad, "ret_valid"] = False
    # the day a spike reverses is as untrustworthy as the spike itself
    back = spike.groupby(df["entity_id"]).shift(1, fill_value=False).astype(bool) & ~spike
    df.loc[back, "ret_valid"] = False
    stats["spike_reversal_back_days_voided"] = int(back.sum())
    stats.update({f"big_moves_{k}": int(v) for k, v in df["move_label"].value_counts().items()})
    stats["rows"] = len(df)
    stats["symbols"] = df["symbol"].nunique()
    stats["valid_returns"] = int(df["ret_valid"].sum())
    return df.drop(columns=["src"], errors="ignore"), stats


def main():
    raw = load_raw()
    ca = pd.read_parquet(os.path.join(fetch.OUT, "corporate_actions.parquet"))
    df, stats = clean(raw, calendar(), ca, total_return_closes())
    df.to_parquet(os.path.join(fetch.OUT, "panel_daily.parquet"), index=False)
    df[df["move_label"].notna()].to_csv(os.path.join(fetch.OUT, "big_moves.csv"), index=False)
    pd.Series(stats).to_json(os.path.join(fetch.OUT, "clean_stats.json"), indent=1)
    for k, v in stats.items():
        print(f"{k:36s} {v:,}")


if __name__ == "__main__":
    main()
