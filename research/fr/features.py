"""Phase 2 features (PHASE2_PLAN.md section 2) and the 10-day target (section 1).

Features use only data up to the close of T, and never `ret_valid` / `move_label` (those look ahead).
Each entity is laid on a full session grid between its first and last bar, so windows count
sessions, not rows, and a missing session is a gap rather than being skipped over.

    python -m fr.features        # writes data/features_daily.parquet (universe stock-days only)
    python -m fr.features check  # exit check 2: truncation test on real data
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

from fr import fetch, holdout

COVER = 0.8                       # a window needs this share of its sessions present
HORIZON = 10
FEATURES = ["mom_12_1", "rev_21", "rev_5", "vol_20", "vol_60", "beta_252", "ivol_60", "max_21",
            "skew_60", "amihud_21", "log_adv_20", "vol_surge", "hi_52w", "overnight_21", "intraday_21"]


def grid(panel: pd.DataFrame) -> pd.DataFrame:
    """One row per entity per session from its first to its last bar; missing sessions are NaN."""
    span = panel.groupby("entity_id")["session"].agg(["min", "max"])
    n = (span["max"] - span["min"] + 1).to_numpy()
    ent = np.repeat(span.index.to_numpy(), n)
    start = np.repeat(span["min"].to_numpy(), n)
    sess = start + (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n))
    g = pd.DataFrame({"entity_id": ent, "session": sess})
    g = g.merge(panel, on=["entity_id", "session"], how="left")
    g["present"] = g["close"].notna()
    g["pos"] = g["session"] - np.repeat(span["min"].to_numpy(), n)     # sessions since entity start
    return g


class Roll:
    """Trailing-window sums within each entity via cumulative sums (the grid is contiguous)."""

    def __init__(self, g: pd.DataFrame):
        self.pos = g["pos"].to_numpy()
        self.start = (np.arange(len(g)) - self.pos)                     # row index of entity start

    def sum(self, x: np.ndarray, w: int, lag: int = 0):
        """Sum and count of non-NaN x over sessions [T-lag-w+1, T-lag] within the entity."""
        v = np.nan_to_num(x)
        ok = (~np.isnan(x)).astype(float)
        cs = np.concatenate([[0.0], np.cumsum(v)])
        cc = np.concatenate([[0.0], np.cumsum(ok)])
        i = np.arange(len(x))
        hi = i - lag + 1                                                # exclusive end in cs
        lo = np.maximum(hi - w, self.start)
        valid = hi > self.start
        s = np.where(valid, cs[np.clip(hi, 0, None)] - cs[lo], np.nan)
        c = np.where(valid, cc[np.clip(hi, 0, None)] - cc[lo], 0.0)
        return s, c

    def mean(self, x, w, lag=0):
        s, c = self.sum(x, w, lag)
        return np.where(c >= COVER * w, s / np.maximum(c, 1), np.nan)


def _roll_max(g: pd.DataFrame, col: str, w: int) -> np.ndarray:
    r = g.groupby("entity_id", sort=False)[col].rolling(w, min_periods=int(np.ceil(COVER * w))).max()
    return r.reset_index(level=0, drop=True).sort_index().to_numpy()


def spy_returns(cal: pd.Index) -> pd.DataFrame:
    """SPY total-return close and open per session (adjustment=all)."""
    import glob
    e = pd.concat(pd.read_parquet(p) for p in glob.glob(os.path.join(fetch.OUT, "etf_daily", "all_*.parquet")))
    s = e[e["symbol"] == "SPY"].set_index("date").reindex(cal)
    return pd.DataFrame({"session": np.arange(len(cal)), "spy_open": s["open"].to_numpy(),
                         "spy_close": s["close"].to_numpy()})


def compute(panel: pd.DataFrame, spy: pd.DataFrame) -> pd.DataFrame:
    """Features for every present stock-day of `panel`. Uses nothing after each row's close."""
    g = grid(panel).merge(spy[["session", "spy_close"]], on="session", how="left")
    g = g.sort_values(["entity_id", "session"]).reset_index(drop=True)
    r = Roll(g)
    lr = np.log1p(g["ret_1d"].to_numpy(float))
    spy_lr = np.log(g["spy_close"] / g.groupby("entity_id")["spy_close"].shift()).to_numpy(float)
    spy_lr = np.where(np.isnan(lr), np.nan, spy_lr)                    # pair the two series
    prev_close = g.groupby("entity_id")["close"].shift().to_numpy(float)
    close, open_ = g["close"].to_numpy(float), g["open"].to_numpy(float)
    dv = close * g["volume"].to_numpy(float)

    f = pd.DataFrame({"entity_id": g["entity_id"], "session": g["session"]})
    f["mom_12_1"] = r.mean(lr, 231, lag=21) * 231
    f["rev_21"] = r.mean(lr, 21) * 21
    f["rev_5"] = r.mean(lr, 5) * 5
    for w in (20, 60):
        m1, m2 = r.mean(lr, w), r.mean(lr ** 2, w)
        f[f"vol_{w}"] = np.sqrt(np.maximum(m2 - m1 ** 2, 0))
    x, y = lr, spy_lr
    mx, my, mxy, myy = r.mean(x, 252), r.mean(y, 252), r.mean(x * y, 252), r.mean(y * y, 252)
    f["beta_252"] = (mxy - mx * my) / (myy - my ** 2)
    mx, my, mxy, myy, mxx = (r.mean(v, 60) for v in (x, y, x * y, y * y, x * x))
    vx, vy, cxy = mxx - mx ** 2, myy - my ** 2, mxy - mx * my
    f["ivol_60"] = np.sqrt(np.maximum(vx - cxy ** 2 / vy, 0))
    g["_lr"] = lr
    f["max_21"] = _roll_max(g, "_lr", 21)
    m1, m2, m3 = r.mean(lr, 60), r.mean(lr ** 2, 60), r.mean(lr ** 3, 60)
    sd = np.sqrt(np.maximum(m2 - m1 ** 2, 0))
    f["skew_60"] = (m3 - 3 * m1 * m2 + 2 * m1 ** 3) / np.where(sd > 0, sd ** 3, np.nan)
    f["amihud_21"] = np.log(r.mean(np.abs(g["ret_1d"].to_numpy(float)) / dv * 1e9, 21) + 1e-12)
    adv20 = r.mean(dv, 20)
    f["log_adv_20"] = np.log(adv20)
    f["vol_surge"] = np.log(r.mean(dv, 5) / r.mean(dv, 60))
    f["hi_52w"] = close / _roll_max(g, "close", 252)
    on = np.log(open_ * g["div_factor"].to_numpy(float) / prev_close)
    on = np.where(np.isnan(lr), np.nan, on)                            # same gap rule as ret_1d
    f["overnight_21"] = r.mean(on, 21) * 21
    f["intraday_21"] = r.mean(np.where(np.isnan(on), np.nan, np.log(close / open_)), 21) * 21
    return f[g["present"].to_numpy()].reset_index(drop=True)


def targets(panel: pd.DataFrame, spy: pd.DataFrame, cal: pd.Index) -> pd.DataFrame:
    """10-day target for every present stock-day (PHASE2_PLAN.md section 1).

    Exit = close of T+10, or the entity's last close if it stops trading first (target_delisted).
    NaN when T+1 doesn't trade, a session inside the window is missing, a return inside the
    window was voided as a data error, or T+10 runs past the end of the calendar.
    """
    g = grid(panel).sort_values(["entity_id", "session"]).reset_index(drop=True)
    last = g.groupby("entity_id")["session"].transform("max").to_numpy()
    sess = g["session"].to_numpy()
    n_cal = len(cal)
    ent_start = np.arange(len(g)) - g["pos"].to_numpy()
    ent_end = ent_start + (last - (sess - g["pos"].to_numpy()))          # row index of last bar

    present = g["present"].to_numpy()
    bad = (g["ret_1d"].notna() & ~g["ret_valid"].fillna(False).astype(bool)).to_numpy()
    lf = np.log(g["div_factor"].fillna(1.0).to_numpy(float))
    cs_bad = np.concatenate([[0], np.cumsum(bad | ~present)])
    cs_lf = np.concatenate([[0.0], np.cumsum(lf)])
    i = np.arange(len(g))
    entry = i + 1
    exit_full = i + HORIZON
    delisted = (sess + HORIZON <= n_cal - 1) & (exit_full > ent_end) & (entry <= ent_end)
    exit_ = np.where(exit_full > ent_end, ent_end, exit_full)
    locked = np.asarray(holdout.locked_mask(pd.Index(cal)))           # 2022 counts as locked for targets
    ok = present & (entry <= ent_end) & (sess + HORIZON <= n_cal - 1)
    ok &= ~locked[np.minimum(sess + 1, n_cal - 1)] & ~locked[np.minimum(sess + HORIZON, n_cal - 1)]
    ok &= (cs_bad[np.minimum(exit_, len(g) - 1) + 1] - cs_bad[np.minimum(entry, len(g) - 1)]) == 0
    e1, ex = np.minimum(entry, len(g) - 1), np.minimum(exit_, len(g) - 1)
    divs = np.exp(cs_lf[ex + 1] - cs_lf[np.minimum(e1 + 1, len(g))])  # div factors T+2 .. exit
    close, open_ = g["close"].to_numpy(float), g["open"].to_numpy(float)
    tgt = close[ex] / open_[e1] * divs - 1

    exit_sess = sess[ex]
    sp = spy.set_index("session")
    spy_ret = (sp["spy_close"].reindex(exit_sess).to_numpy() /
               sp["spy_open"].reindex(np.minimum(sess + 1, n_cal - 1)).to_numpy() - 1)
    out = pd.DataFrame({"entity_id": g["entity_id"], "session": sess,
                        "target_ret_10d": np.where(ok, tgt, np.nan),
                        "target_delisted": ok & delisted,
                        "exit_session": np.where(ok, exit_sess, -1)})
    out["excess_ret_10d"] = out["target_ret_10d"] - np.where(ok, spy_ret, np.nan)
    out["abs_move_10d"] = np.abs(np.where(ok, close[ex] * divs / close * np.exp(lf[e1]) - 1, np.nan))
    out = out[present].reset_index(drop=True)
    good = out["exit_session"] >= 0
    holdout.assert_unlocked(pd.Index(cal[out.loc[good, "exit_session"].to_numpy()]), "target exit dates")
    return out


def main():
    from fr.clean import calendar
    cal = calendar()
    panel = pd.read_parquet(os.path.join(fetch.OUT, "panel_daily.parquet"))
    spy = spy_returns(cal)
    f = compute(panel, spy)
    t = targets(panel, spy, cal)
    u = pd.read_parquet(os.path.join(fetch.OUT, "universe_monthly.parquet"), columns=["month", "entity_id"])
    f["date"] = cal[f["session"].to_numpy()]
    f["month"] = f["date"].str[:7] + "-01"
    out = f.merge(u, on=["month", "entity_id"], how="inner").merge(t, on=["entity_id", "session"], how="left")
    out = holdout.drop_locked(out, "date")
    em = pd.read_parquet(os.path.join(fetch.OUT, "options", "expected_moves.parquet"),
                         columns=["day", "entity_id", "em_straddle", "em_method"])
    out = out.merge(em.rename(columns={"day": "date"}), on=["date", "entity_id"], how="left")
    out.to_parquet(os.path.join(fetch.OUT, "features_daily.parquet"), index=False)
    print(f"{len(out):,} universe stock-days, {out['entity_id'].nunique():,} entities, "
          f"{out['date'].min()} → {out['date'].max()}")




def truncation_check(n_ent: int = 20, n_dates: int = 20, seed: int = 1) -> dict:
    """Exit check 2: features on the real panel cut at T equal the full-panel features at T."""
    from fr.clean import calendar
    cal = calendar()
    panel = pd.read_parquet(os.path.join(fetch.OUT, "panel_daily.parquet"))
    u = pd.read_parquet(os.path.join(fetch.OUT, "universe_monthly.parquet"), columns=["entity_id"])
    rng = np.random.default_rng(seed)
    p = panel[panel["entity_id"].isin(rng.choice(u["entity_id"].unique(), n_ent, replace=False))]
    spy = spy_returns(cal)
    full = compute(p, spy).set_index(["entity_id", "session"])
    worst, nan_mismatch, rows = 0.0, 0, 0
    for t in rng.choice(np.arange(300, len(cal)), n_dates, replace=False):
        a = full.xs(t, level="session")
        b = compute(p[p["session"] <= t], spy).set_index(["entity_id", "session"]).xs(t, level="session").reindex(a.index)
        nan_mismatch += int((a.isna() != b.isna()).to_numpy().sum())
        # relative: running sums of dollar volume (~1e11) leave float rounding of ~1e-9 in absolute terms
        d = np.nanmax(np.abs((a - b).to_numpy()) / (np.abs(a.to_numpy()) + 1e-6)) if a.notna().any().any() else 0.0
        worst, rows = max(worst, float(d)), rows + len(a)
    out = {"entities": n_ent, "dates": n_dates, "rows_compared": rows, "max_rel_diff": worst,
           "nan_mismatches": nan_mismatch, "passed": bool(worst < 1e-6 and nan_mismatch == 0)}
    import json
    os.makedirs(os.path.join(fetch.OUT, "phase2"), exist_ok=True)
    json.dump(out, open(os.path.join(fetch.OUT, "phase2", "truncation.json"), "w"), indent=1)
    return out


if __name__ == "__main__":
    import sys
    print(truncation_check()) if sys.argv[1:] == ["check"] else main()
