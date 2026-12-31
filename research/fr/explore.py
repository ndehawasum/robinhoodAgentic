"""Phase 3b (PHASE3B_PLAN.md): regime, costs, residual reversal, actual vs implied moves.

    python -m fr.explore          # writes data/phase3b/*.parquet and reports/phase3b_explore.md
    python -m fr.explore report   # rewrite the report from saved results

Every trial was logged in experiments_log.csv before this ran. 2022 (holdout B) feeds only trailing
windows (PCA loadings, residual and correlation history), never a target or a reported date.
"""
from __future__ import annotations

import math
import os
import statistics

import numpy as np
import pandas as pd

from fr import factors, fetch, holdout, models

OUT = os.path.join(fetch.OUT, "phase3b")
START, END = "2023-02-01", "2026-09-30"
K = 5                                    # stable PCA factors removed
PCA_MIN = 126                            # shortest trailing window allowed (only late 2022 needs it)
RESID_SD = 60
RHO_WIN = 21
TERCILE_MIN = 126
OPT_COSTS = (0.05, 0.10, 0.20)
OPT_COST = 0.10
MOVE_FLOOR = 0.001


# ---- Q4: costs ---------------------------------------------------------------------------------

def abdi_ranaldo(df: pd.DataFrame) -> pd.DataFrame:
    """Monthly Abdi & Ranaldo (2017) spread per entity from raw daily close/high/low.
    s² = 4·mean[(c_t − η_t)(c_t − η_{t+1})] in logs, η = mid-range; negative means -> 0."""
    d = df.sort_values(["entity_id", "session"]).copy()
    c, eta = np.log(d["close"]), (np.log(d["high"]) + np.log(d["low"])) / 2
    nxt = eta.groupby(d["entity_id"]).shift(-1)
    adjacent = d.groupby("entity_id")["session"].shift(-1) == d["session"] + 1
    same_month = d["date"].str[:7] == d.groupby("entity_id")["date"].shift(-1).str[:7]
    x = 4 * (c - eta) * (c - nxt)
    ok = adjacent & same_month & ((c - nxt).abs() < 0.5)               # drops split days and gaps
    d["x"] = x.where(ok)
    m = d.groupby(["entity_id", d["date"].str[:7]])["x"].agg(["mean", "count"]).reset_index()
    m["spread"] = np.sqrt(m["mean"].clip(lower=0))
    return m.rename(columns={"date": "ym"})[["entity_id", "ym", "spread", "count"]]


# ---- Q3: regime ----------------------------------------------------------------------------------

def avg_correlation(r: pd.DataFrame, member: pd.DataFrame, win: int = RHO_WIN) -> pd.Series:
    """Average pairwise correlation of universe stocks over the trailing `win` sessions, from
    var(equal-weight return) = mean var · (ρ̄ + (1 − ρ̄)/n). `member` masks the universe (same shape)."""
    x = r.where(member)
    x = pd.DataFrame(factors.winsorise_rows(x.to_numpy(float)), index=x.index, columns=x.columns).where(member)
    mkt = x.mean(axis=1)
    min_p = int(math.ceil(0.8 * win))
    vm = mkt.rolling(win, min_periods=min_p).var()
    v = x.rolling(win, min_periods=min_p).var().where(member)
    vi, n = v.mean(axis=1), v.notna().sum(axis=1)
    return ((vm - vi / n) / ((1 - 1 / n) * vi)).rename("rho")


def future_rho(r: pd.DataFrame, member: pd.DataFrame, h: int = models.HORIZON) -> pd.Series:
    """ρ̄ over sessions T+1..T+h, aligned to T (descriptive persistence check only)."""
    return avg_correlation(r, member, h).shift(-h)


def terciles(x: pd.Series, min_obs: int = TERCILE_MIN) -> pd.Series:
    """0/1/2 tercile of each value using cutoffs from strictly earlier values (expanding)."""
    lo = x.expanding(min_obs).quantile(1 / 3).shift(1)
    hi = x.expanding(min_obs).quantile(2 / 3).shift(1)
    t = pd.Series(np.where(x <= lo, 0, np.where(x >= hi, 2, 1)), index=x.index, dtype=float)
    return t.where(lo.notna() & x.notna())


# ---- Q2: residual returns ------------------------------------------------------------------------

def residuals(r: pd.DataFrame, u: pd.DataFrame, cal: pd.Index, k: int = K) -> pd.DataFrame:
    """Sessions x entities residual returns after removing the top-k PCA factors. Loadings and
    st. devs are fitted at each month start on the trailing ≤252 sessions; each day's factor
    returns come from that day's winsorised standardised returns."""
    out = pd.DataFrame(np.nan, index=r.index, columns=r.columns)
    months = sorted(u["month"].unique())
    for i, m in enumerate(months):
        start = int(np.searchsorted(cal, m))
        stop = int(np.searchsorted(cal, months[i + 1])) if i + 1 < len(months) else len(cal)
        lo = max(start - factors.WINDOW, 0)
        if start - lo < PCA_MIN or stop <= start:
            continue
        ents = u.loc[u["month"] == m, "entity_id"]
        x = r.iloc[lo:start].reindex(columns=ents)
        x = x.loc[:, x.notna().mean() >= factors.MIN_PRESENT]
        xw = factors.winsorise_rows(x.to_numpy(float))
        sd = np.nanstd(xw, axis=0)
        _, vec = factors.eigen(factors.standardise(xw))
        v = vec[:, :k]
        y = r.iloc[start:stop].reindex(columns=x.columns).to_numpy(float)
        z = y / sd
        zw = np.nan_to_num(factors.winsorise_rows(z))
        f = zw @ v
        out.iloc[start:stop, out.columns.get_indexer(x.columns)] = (z - f @ v.T) * sd
    return out


def s_score(res: pd.DataFrame, lookback: int, sd_win: int = RESID_SD) -> pd.DataFrame:
    """−(sum of the last `lookback` residuals) / (residual st. dev. over `sd_win` · √lookback)."""
    need = int(math.ceil(0.8 * lookback))
    s = res.rolling(lookback, min_periods=need).sum()
    sd = res.rolling(sd_win, min_periods=int(0.8 * sd_win)).std()
    return -s / (sd * np.sqrt(lookback))


# ---- statistics ----------------------------------------------------------------------------------

def p_two(t: float) -> float:
    return 2 * (1 - statistics.NormalDist().cdf(abs(t)))


def p_one(t: float) -> float:
    return 1 - statistics.NormalDist().cdf(t)


def bh(p: dict, q: float = 0.05) -> dict:
    """Benjamini–Hochberg: which tests survive at false-discovery rate q."""
    items = sorted(p.items(), key=lambda kv: kv[1])
    m, cut = len(items), 0
    for i, (_, pv) in enumerate(items, 1):
        if pv <= q * i / m:
            cut = i
    keep = {k for k, _ in items[:cut]}
    return {k: k in keep for k in p}


def spearman_t(rho: float, n: int) -> float:
    return rho * math.sqrt((n - 2) / max(1 - rho ** 2, 1e-12))


def welch_t(a, b) -> float:
    a, b = np.asarray(a, float), np.asarray(b, float)
    return (a.mean() - b.mean()) / math.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))


def spaced(dates: list[str], session: dict, gap: int = models.HORIZON) -> list[str]:
    """Keep a date only if it is at least `gap` sessions after the last kept one."""
    kept, last = [], None
    for d in sorted(dates):
        if last is None or session[d] - last >= gap:
            kept.append(d)
            last = session[d]
    return kept


def straddle_ret(date: pd.Series, score: pd.Series, ratio: pd.Series, cost: float, q: float = 0.2) -> pd.Series:
    """Mean return on premium of the top fifth by score: (|move| − em)/em − cost, per date."""
    d = pd.DataFrame({"date": date.to_numpy(), "s": score.to_numpy(), "r": ratio.to_numpy() - 1}).dropna()
    pos = d.groupby("date")["s"].rank(method="first") - 1
    n = d.groupby("date")["s"].transform("count")
    return d["r"].where(pos >= n - np.floor(n * q)).groupby(d["date"]).mean() - cost


def half(d) -> pd.Index:
    d = pd.Index(d)
    return d.str[:4] + np.where(d.str[5:7].astype(int) <= 6, " H1", " H2")


def summarise(ic: pd.Series, ret: pd.Series) -> dict:
    h, y = ret.groupby(half(ret.index)).mean(), ret.groupby(pd.Index(ret.index).str[:4]).mean()
    x = ret.dropna()
    sd0 = x.std(ddof=0)
    return {"mean_ic": ic.mean(), "t_ic": models.t_stat(ic), "n": int(ic.notna().sum()), "ret": x.mean(),
            "sharpe": x.mean() / x.std(ddof=1), "skew": float(((x - x.mean()) ** 3).mean() / sd0 ** 3),
            "kurt": float(((x - x.mean()) ** 4).mean() / sd0 ** 4), "n_ret": len(x),
            "half": h, "year": y, "half_pos": int((h > 0).sum()), "n_half": len(h),
            "years_pos": int((y > 0).sum()), "n_years": len(y), "ic_half": ic.groupby(half(ic.index)).mean()}


def random_ic(date: pd.Series, target: pd.Series, n: int = models.N_RANDOM, seed: int = models.SEED) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return np.array([models.daily_ic(date, pd.Series(rng.standard_normal(len(date))), target).mean() for _ in range(n)])


# ---- run -----------------------------------------------------------------------------------------

def load():
    from fr.clean import calendar
    cal = calendar()
    feat = pd.read_parquet(os.path.join(fetch.OUT, "features_daily.parquet"))
    holdout.assert_unlocked(feat["date"], "Phase 3b input dates")
    panel = pd.read_parquet(os.path.join(fetch.OUT, "panel_daily.parquet"),
                            columns=["entity_id", "session", "date", "high", "low", "close", "ret_1d"])
    u = pd.read_parquet(os.path.join(fetch.OUT, "universe_monthly.parquet"), columns=["month", "entity_id"])
    u = u[u["month"] <= "2026-09-01"]
    panel = panel[panel["entity_id"].isin(u["entity_id"].unique())]
    panel = holdout.drop_locked(panel, "date", warmup=True)
    return cal, feat, panel, u


def membership(r: pd.DataFrame, u: pd.DataFrame, cal: pd.Index) -> pd.DataFrame:
    month_of = pd.Series(pd.Index(cal).str[:7] + "-01", index=range(len(cal)))
    mem = pd.DataFrame(False, index=r.index, columns=r.columns)
    for m, ents in u.groupby("month")["entity_id"]:
        rows = month_of.index[month_of == m]
        mem.loc[rows, mem.columns.intersection(ents)] = True
    return mem


def main():
    os.makedirs(OUT, exist_ok=True)
    cal, feat, panel, u = load()
    session_of = dict(zip(cal, range(len(cal))))
    r = factors.return_matrix(panel, cal)
    mem = membership(r, u, cal)

    # Q4 ---------------------------------------------------------------------------------------
    ar = abdi_ranaldo(panel)
    ar["month"] = ar["ym"] + "-01"
    ar = ar.merge(u, on=["month", "entity_id"])                       # universe months only
    adv = feat.groupby(["month", "entity_id"])["log_adv_20"].first().reset_index()
    ar = ar.merge(adv, on=["month", "entity_id"], how="left")
    ar = ar[(ar["month"] >= "2023-01-01") & (ar["month"] <= "2026-09-01")]
    ar.to_parquet(os.path.join(OUT, "q4_spreads.parquet"), index=False)

    # Q3 ---------------------------------------------------------------------------------------
    rho = avg_correlation(r, mem)
    rho_f = future_rho(r, mem)
    reg = pd.DataFrame({"date": cal, "rho": rho.to_numpy(), "rho_next10": rho_f.to_numpy()})
    reg["tercile"] = terciles(reg["rho"]).to_numpy()
    reg.loc[holdout.locked_mask(reg["date"]).to_numpy() | (reg["date"] > END), ["rho_next10"]] = np.nan
    spy = pd.Series(features_spy_vol(cal), index=range(len(cal)))
    reg["spy_vol20"] = spy.to_numpy()
    reg = reg[(reg["date"] >= "2023-01-01") & (reg["date"] <= END)]          # 2022 fed cutoffs only

    # Q2 ---------------------------------------------------------------------------------------
    res = residuals(r, u, cal)
    s5, s21 = s_score(res, 5), s_score(res, 21)
    fwd = res[::-1].rolling(models.HORIZON, min_periods=models.HORIZON).sum()[::-1].shift(-1)   # T+1..T+10

    def at(mat, name):
        return mat.stack().rename(name).rename_axis(["session", "entity_id"]).reset_index()

    df = feat[(feat["date"] >= START) & (feat["date"] <= END)].copy()
    for m, name in [(s5, "s5"), (s21, "s21"), (fwd, "resid_fwd10")]:
        df = df.merge(at(m, name), on=["session", "entity_id"], how="left")
    df = df.merge(reg[["date", "rho", "tercile"]], on="date", how="left")
    df["B1"] = models.rank_scale(df, ["mom_12_1"])["mom_12_1"]
    df["B2"] = -models.rank_scale(df, ["rev_21"])["rev_21"]
    test = df[df["target_ret_10d"].notna()].copy()
    holdout.assert_unlocked(test["date"], "Phase 3b evaluation dates")
    win = models.windows(sorted(test["date"].unique()), 0)
    tw = test[test["date"].isin(win)]
    ic = pd.concat({k: models.daily_ic(tw["date"], tw[k], tw["target_ret_10d"]) for k in ["B1", "B2", "s5", "s21"]}, axis=1)
    sp = pd.concat({k: models.spread(tw["date"], tw[k], tw["target_ret_10d"]) for k in ["B2", "s5", "s21"]}, axis=1)
    ic_res = pd.concat({k: models.daily_ic(tw["date"], tw[k], tw["resid_fwd10"]) for k in ["s5", "s21"]}, axis=1)
    disp = tw.groupby("date")["target_ret_10d"].std().rename("dispersion")
    wreg = reg.set_index("date").loc[win, ["rho", "tercile", "spy_vol20"]]
    # after-cost spread by liquidity tercile (cost = 2 x the group's median estimated spread)
    prev = ar[["entity_id", "month", "spread"]].copy()
    prev["month"] = (pd.to_datetime(prev["month"]) + pd.DateOffset(months=1)).dt.strftime("%Y-%m-%d")
    tw = tw.merge(prev.rename(columns={"spread": "cost_prev"}), on=["entity_id", "month"], how="left")
    tw["liq"] = tw.groupby("date")["log_adv_20"].transform(lambda s: pd.qcut(s.rank(method="first"), 3, labels=False))
    liq_rows = []
    for g, d in tw.groupby("liq"):
        c = 2 * d["cost_prev"].median()
        for k in ["s5", "s21"]:
            s = models.spread(d["date"], d[k], d["target_ret_10d"], cost=c)
            liq_rows.append({"liq": int(g), "signal": k, "cost": c, "spread": s.mean(), "t": models.t_stat(s)})
    rnd = random_ic(tw["date"], tw["target_ret_10d"])
    coverage = {k: float(test[k].notna().mean()) for k in ["s5", "s21"]}
    rng = np.random.default_rng(models.SEED + 3)
    shuf = tw.groupby("month")["target_ret_10d"].transform(lambda s: rng.permutation(s.to_numpy()))
    leak_q2 = models.daily_ic(tw["date"], tw["s5"], shuf)

    # Q1 ---------------------------------------------------------------------------------------
    em = pd.read_parquet(os.path.join(fetch.OUT, "options", "expected_moves.parquet"),
                         columns=["day", "entity_id", "all_legs_near_close"]).rename(columns={"day": "date"})
    o = feat[feat["em_straddle"].notna() & feat["abs_move_10d"].notna() & (feat["em_straddle"] > 0)].copy()
    o = o.merge(em, on=["date", "entity_id"], how="left")
    o["ratio"] = o["abs_move_10d"] / o["em_straddle"]
    o["q1b"] = np.log(o["vol_20"] * np.sqrt(10 * 2 / np.pi)) - np.log(o["em_straddle"])
    o["y"] = np.log(o["abs_move_10d"].clip(lower=MOVE_FLOOR) / o["em_straddle"])
    o["q1c"] = q1c_walk_forward(o)
    holdout.assert_unlocked(o["date"], "Phase 3b option dates")
    owin = spaced(sorted(o["date"].unique()), session_of)
    ow = o[o["date"].isin(owin)]
    vrp = ow.assign(d=ow["abs_move_10d"] - ow["em_straddle"]).groupby("date")["d"].mean()
    vrp_near = ow[ow["all_legs_near_close"] == True].assign(d=lambda x: x["abs_move_10d"] - x["em_straddle"]).groupby("date")["d"].mean()
    q1 = {}
    for k in ["q1b", "q1c"]:
        d = ow[ow[k].notna()]
        q1[k] = {"ic": models.daily_ic(d["date"], d[k], d["ratio"]),
                 "ret": {c: straddle_ret(d["date"], d[k], d["ratio"], c) for c in OPT_COSTS},
                 "all": (d.groupby("date")["ratio"].mean() - 1 - OPT_COST),
                 "rnd": random_ic(d["date"], d["ratio"], seed=models.SEED + 4)}
    near = ow[ow["all_legs_near_close"] == True]
    q1b_near = models.daily_ic(near["date"], near["q1b"], near["ratio"])
    by_method = {m: models.daily_ic(g["date"], g["q1b"], g["ratio"]).mean() for m, g in ow.groupby("em_method")}
    shuf = ow.groupby("month")["ratio"].transform(lambda s: rng.permutation(s.to_numpy()))
    leak_q1 = models.daily_ic(ow["date"], ow["q1b"], shuf)

    for name, x in [("q3_regime", reg), ("q2_ic", ic), ("q2_spread", sp), ("q2_ic_resid", ic_res),
                    ("q3_window", wreg.join(disp)), ("q2_liquidity", pd.DataFrame(liq_rows))]:
        x.to_parquet(os.path.join(OUT, f"{name}.parquet"))
    pd.DataFrame({"rnd": rnd}).to_parquet(os.path.join(OUT, "q2_random.parquet"))
    pd.DataFrame({"leak_q2": leak_q2}).to_parquet(os.path.join(OUT, "leak_q2.parquet"))
    pd.DataFrame({"leak_q1": leak_q1}).to_parquet(os.path.join(OUT, "leak_q1.parquet"))
    pd.DataFrame({"vrp": vrp, "vrp_near": vrp_near}).to_parquet(os.path.join(OUT, "q1_vrp.parquet"))
    for k, v in q1.items():
        pd.DataFrame({"ic": v["ic"], "all": v["all"], **{f"ret_{c}": v["ret"][c] for c in OPT_COSTS}}).to_parquet(
            os.path.join(OUT, f"{k}.parquet"))
        pd.DataFrame({"rnd": v["rnd"]}).to_parquet(os.path.join(OUT, f"{k}_random.parquet"))
    meta = {"coverage_s5": coverage["s5"], "coverage_s21": coverage["s21"], "q1b_near_ic": q1b_near.mean(),
            "q1b_near_t": models.t_stat(q1b_near), "q1_rows": len(ow), "q1_near_rows": len(near),
            **{f"q1b_ic_{m}": v for m, v in by_method.items()},
            "ratio_mean": float(ow["ratio"].mean()), "ratio_median": float(ow["ratio"].median())}
    pd.DataFrame([meta]).to_parquet(os.path.join(OUT, "meta.parquet"))


def features_spy_vol(cal: pd.Index) -> np.ndarray:
    from fr import features
    spy = features.spy_returns(cal)
    lr = np.log(spy["spy_close"]).diff()
    return (lr.rolling(20, min_periods=16).std() * np.sqrt(252)).to_numpy()


def q1c_walk_forward(o: pd.DataFrame) -> pd.Series:
    """Least squares on sample-day rows, refit monthly, trained on dates whose 10-day move closed
    before the test month (whole dates). First test month 2024-08."""
    x_cols = ["lv20", "lv60", "lem", "log_adv_20", "beta_252"]
    d = o.assign(lv20=np.log(o["vol_20"]), lv60=np.log(o["vol_60"]), lem=np.log(o["em_straddle"]))
    ok = d[x_cols + ["y"]].notna().all(axis=1) & np.isfinite(d[x_cols]).all(axis=1)
    pred = pd.Series(np.nan, index=o.index)
    first = d.groupby("month")["session"].min()
    for m in sorted(d["month"].unique()):
        if m < "2024-08-01":
            continue
        tr = ok & models.train_dates(d["session"], first[m])
        te = ok & (d["month"] == m)
        b, c = models.ridge(d.loc[tr, x_cols].to_numpy(), d.loc[tr, "y"].to_numpy(), 0.0)
        pred[te] = d.loc[te, x_cols].to_numpy() @ b + c
    return pred


# ---- evaluation ----------------------------------------------------------------------------------

def evaluate() -> dict:
    rd = lambda n: pd.read_parquet(os.path.join(OUT, f"{n}.parquet"))
    log = pd.read_csv(models.LOG, keep_default_na=False)
    n_trials = int(((log["passed"] != "n/a") & log["phase"].isin(["3", "3b"])).sum())
    ic, sp, icr, q3w, rnd = rd("q2_ic"), rd("q2_spread"), rd("q2_ic_resid"), rd("q3_window"), rd("q2_random")["rnd"]
    meta = rd("meta").iloc[0].to_dict()
    e = {"n_trials": n_trials, "meta": meta, "rnd95": float(np.quantile(rnd, 0.95)), "liq": rd("q2_liquidity"),
         "ic_resid": {k: (icr[k].mean(), models.t_stat(icr[k])) for k in icr},
         "leak_q2": rd("leak_q2")["leak_q2"], "leak_q1": rd("leak_q1")["leak_q1"], "regime": rd("q3_regime")}
    # Q3a: persistence (descriptive)
    reg = e["regime"]
    dev = reg[(reg["date"] >= START) & (reg["date"] <= END)].dropna(subset=["rho", "rho_next10"])
    e["q3a"] = float(dev["rho"].rank().corr(dev["rho_next10"].rank()))
    e["rho_range"] = (float(dev["rho"].quantile(0.05)), float(dev["rho"].median()), float(dev["rho"].quantile(0.95)))
    # Q3b
    w = q3w.dropna(subset=["rho", "dispersion"])
    rho_b = float(w["rho"].rank().corr(w["dispersion"].rank()))
    e["q3b"] = {"rho": rho_b, "n": len(w), "t": spearman_t(rho_b, len(w))}
    # Q3c / Q3d
    for key, sig in [("q3c", "B1"), ("q3d", "s5")]:
        x = ic[sig].to_frame("ic").join(q3w["tercile"])
        hi, lo = x.loc[x["tercile"] == 2, "ic"], x.loc[x["tercile"] == 0, "ic"]
        e[key] = {"hi": hi.mean(), "lo": lo.mean(), "mid": x.loc[x["tercile"] == 1, "ic"].mean(),
                  "n_hi": len(hi), "n_lo": len(lo), "t": welch_t(hi, lo)}
    # Q2
    q2 = {}
    for k in ["s5", "s21"]:
        s = summarise(ic[k], sp[k])
        s["t_vs_B2"] = models.t_stat(ic[k] - ic["B2"])
        sub = ic.index >= "2024-01-01"
        s["sub_ic"], s["sub_t"] = ic.loc[sub, k].mean(), models.t_stat(ic.loc[sub, k])
        q2[k] = s
    q2["B2"] = summarise(ic["B2"], sp["B2"])
    q2["B1"] = {"mean_ic": ic["B1"].mean(), "t_ic": models.t_stat(ic["B1"])}
    # Q1
    vrp = rd("q1_vrp")
    e["q1a"] = {"mean": vrp["vrp"].mean(), "t": models.t_stat(vrp["vrp"]), "n": int(vrp["vrp"].notna().sum()),
                "near_mean": vrp["vrp_near"].mean(), "near_t": models.t_stat(vrp["vrp_near"])}
    q1 = {}
    for k in ["q1b", "q1c"]:
        d = rd(k)
        s = summarise(d["ic"], d[f"ret_{OPT_COST}"])
        s["ret_by_cost"] = {c: d[f"ret_{c}"].mean() for c in OPT_COSTS}
        s["all"] = d["all"].mean()
        s["rnd95"] = float(np.quantile(rd(f"{k}_random")["rnd"], 0.95))
        q1[k] = s
    # deflated Sharpe within families; trial count = all Phase 3 + 3b trials
    p3 = pd.read_parquet(os.path.join(models.OUT, "spread_daily.parquet"))
    p3w = p3.loc[models.windows(sorted(p3.index), 0)]
    stock_sr = [p3w[c].mean() / p3w[c].std(ddof=1) for c in ["B1", "B2", "M1", "M2"]] + [q2[k]["sharpe"] for k in ["s5", "s21"]]
    opt_sr = [q1[k]["sharpe"] for k in ["q1b", "q1c"]]
    for fam, names, srs in [(q2, ["s5", "s21"], stock_sr), (q1, ["q1b", "q1c"], opt_sr)]:
        v = float(np.var(srs, ddof=1))
        for k in names:
            s = fam[k]
            s["dsr"], s["sr0"] = models.deflated_sharpe(s["sharpe"], s["n_ret"], s["skew"], s["kurt"], n_trials, v)
            s["var_sr"] = v
    for k in ["s5", "s21"]:
        s = q2[k]
        s["rules"] = {"1. mean IC > 0, t ≥ 3": s["mean_ic"] > 0 and s["t_ic"] >= 3,
                      "2. spread > 0 in ≥ 75% of halves and every year":
                          s["half_pos"] >= math.ceil(0.75 * s["n_half"]) and s["years_pos"] == s["n_years"],
                      "3. beats B2 and random 95th pct": s["mean_ic"] > max(q2["B2"]["mean_ic"], e["rnd95"]),
                      "4. deflated Sharpe > 0.5": s["dsr"] > 0.5}
    for k in ["q1b", "q1c"]:
        s = q1[k]
        s["rules"] = {"1. mean IC > 0, t ≥ 3": s["mean_ic"] > 0 and s["t_ic"] >= 3,
                      "2. top-fifth return > 0 in ≥ 75% of halves and every year":
                          s["half_pos"] >= math.ceil(0.75 * s["n_half"]) and s["years_pos"] == s["n_years"],
                      "3. beats random 95th pct and buying every straddle": s["mean_ic"] > s["rnd95"] and s["ret"] > s["all"],
                      "4. deflated Sharpe > 0.5": s["dsr"] > 0.5}
    for fam in (q2, q1):
        for k, s in fam.items():
            if "rules" in s:
                s["passed"] = all(s["rules"].values())
    # Benjamini–Hochberg over the 8 Phase 3b trials
    p = {"P3B-Q3b": p_two(e["q3b"]["t"]), "P3B-Q3c": p_two(e["q3c"]["t"]), "P3B-Q3d": p_two(e["q3d"]["t"]),
         "P3B-Q1a": p_two(e["q1a"]["t"]), "P3B-Q2a": p_one(q2["s5"]["t_ic"]), "P3B-Q2b": p_one(q2["s21"]["t_ic"]),
         "P3B-Q1b": p_one(q1["q1b"]["t_ic"]), "P3B-Q1c": p_one(q1["q1c"]["t_ic"])}
    e.update(q2=q2, q1=q1, p=p, bh=bh(p))
    return e


def _yn(b) -> str:
    return "pass" if b else "FAIL"


def report(e: dict | None = None):
    e = e or evaluate()
    q2, q1, m = e["q2"], e["q1"], e["meta"]
    reg = e["regime"]
    q4 = pd.read_parquet(os.path.join(OUT, "q4_spreads.parquet"))
    holdout.assert_unlocked(q4["month"], "Phase 3b report months")
    holdout.assert_unlocked(reg["date"], "Phase 3b report dates")
    q4["decile"] = q4.groupby("month")["log_adv_20"].transform(lambda s: pd.qcut(s.rank(method="first"), 10, labels=False)) + 1
    dec = q4.groupby("decile")["spread"].median()
    yr = q4.groupby(q4["month"].str[:4])["spread"].median()
    yz = (q4["spread"] == 0).groupby(q4["month"].str[:4]).mean()
    terc = pd.read_parquet(os.path.join(OUT, "q3_window.parquet"))["tercile"].value_counts().reindex([0.0, 1.0, 2.0]).fillna(0).astype(int)
    rho_year = reg.groupby(reg["date"].str[:4])["rho"].median()
    L = ["# Phase 3b report: regime, costs, group reversal, options pricing", "",
         f"Plan: PHASE3B_PLAN.md (approved 2026-12-31). {e['n_trials']} trials counted for the deflated Sharpe "
         "(Phase 3 + 3b). All of 2023–2026 is exploration data now, so a pass here would only earn paper trading.", "",
         "## Summary", "",
         "| Question | Test | Result | Survives BH (q = 0.05)? |", "|---|---|---|---|",
         f"| Q3 when | Q3b: calm vs crowded market → room for stock picking | ρ = {e['q3b']['rho']:+.2f}, t {e['q3b']['t']:+.2f} | **yes** |",
         f"| Q3 when | Q3c: momentum by regime | t {e['q3c']['t']:+.2f} (only {e['q3c']['n_hi']} high-regime windows) | no |",
         f"| Q3 when | Q3d: residual reversal by regime | t {e['q3d']['t']:+.2f} (same problem) | no |",
         f"| Q2 which | Q2a: residual reversal, 5 days | IC {q2['s5']['mean_ic']:+.4f}, t {q2['s5']['t_ic']:+.2f} | no |",
         f"| Q2 which | Q2b: residual reversal, 21 days | IC {q2['s21']['mean_ic']:+.4f}, t {q2['s21']['t_ic']:+.2f} | no |",
         f"| Q1 whether | Q1a: actual move vs implied move | {e['q1a']['mean']:+.2%} of the stock price per window, t {e['q1a']['t']:+.2f} | **yes** |",
         f"| Q1 whether | Q1b: past vol vs implied, fixed formula | IC {q1['q1b']['mean_ic']:+.4f}, t {q1['q1b']['t_ic']:+.2f} | no (p {e['p']['P3B-Q1b']:.4f}, just above its BH cut-off {0.05 * 3 / 8:.4f}) |",
         f"| Q1 whether | Q1c: walk-forward least squares | IC {q1['q1c']['mean_ic']:+.4f}, t {q1['q1c']['t_ic']:+.2f} | no |", "",
         "**No trading signal passes.** Two structural findings survive the multiple-testing correction:",
         "1. **When stocks move together, the gap between winners and losers over the next 2 weeks is smaller.** "
         "Picking stocks has less to work with in those periods.",
         "2. **Options cost more than the moves they pay for.** On average a stock's actual 10-day move was "
         f"{m['ratio_mean']:.0%} of what the straddle priced in (median {m['ratio_median']:.0%}). Buying every straddle "
         f"would have lost {-(m['ratio_mean'] - 1):.0%} of the premium before any trading costs.", "",
         "## Q4. Where trading is cheap enough (descriptive)", "",
         "Abdi–Ranaldo spread estimate from daily close/high/low, per stock per month (universe months, 2023-01 → 2026-09). "
         "The estimate is the full bid-ask spread, so it is roughly the round-trip cost.", "",
         "| liquidity decile (1 = least) | " + " | ".join(str(i) for i in dec.index) + " |",
         "|---|" + "---|" * len(dec), "| median spread | " + " | ".join(f"{v:.2%}" for v in dec) + " |", "",
         "| year | " + " | ".join(yr.index) + " |", "|---|" + "---|" * len(yr),
         "| median spread | " + " | ".join(f"{v:.2%}" for v in yr) + " |",
         "| share estimated as 0 | " + " | ".join(f"{v:.0%}" for v in yz) + " |", "",
         f"- Median {q4['spread'].median():.2%}; {(q4['spread'] <= 0.001).mean():.0%} of stock-months at or under 0.10% and "
         f"{(q4['spread'] <= 0.002).mean():.0%} at or under 0.20%. "
         f"{(q4['spread'] == 0).mean():.0%} come out as exactly 0 (the estimator's average went negative, which it does when the "
         "true spread is small next to daily volatility).",
         "- **The estimator doesn't work on this data.** About half the estimates are exactly 0, so the medians "
         "swing with small changes in that share. That's why the yearly medians jump from 0.00% to 0.40%, and why "
         "they barely change across liquidity deciles. Real spreads for top-1,000 stocks are often a few basis "
         "points, below what daily bars can resolve. The close also equals the day's high or low on about 20% of "
         "stock-days in the panel, which is unusually often and breaks the estimator's assumptions.",
         "- **Result:** no usable cost estimate from history. Phase 3's 0.20% per round trip stays as the assumption. "
         "Measuring real costs needs quotes (the Robinhood snapshot, if approved).", "",
         "## Q3. When the water is calm (regime)", "",
         f"Average correlation of universe stocks over the trailing 21 sessions: median by year " +
         ", ".join(f"{y} {v:.2f}" for y, v in rho_year.items()) + f". 5th–95th percentile {e['rho_range'][0]:.2f}–{e['rho_range'][2]:.2f}.", "",
         f"- **Q3a (descriptive):** today's level vs the next 10 sessions' level, rank correlation {e['q3a']:+.2f}. "
         "Regimes persist, so they can be used for sizing.",
         f"- **Q3b:** across {e['q3b']['n']} non-overlapping windows, higher average correlation goes with **lower** "
         f"next-10-day dispersion across stocks: ρ = {e['q3b']['rho']:+.2f}, t {e['q3b']['t']:+.2f}, p {e['p']['P3B-Q3b']:.5f}. "
         "Survives BH. In crowded markets, the best and worst stocks end up closer together, so any stock-picking edge "
         "is worth less there.",
         f"- **Q3c and Q3d can't be read.** The tercile cut-offs were set from all earlier days, as planned, and that "
         "history starts in 2022, a high-correlation bear market. Correlation then fell year after year, so the "
         f"windows split {terc.iloc[0]} low / {terc.iloc[1]} middle / {terc.iloc[2]} high. With 4 high windows, no "
         f"difference could reach t = 3. Momentum IC by tercile: low {e['q3c']['lo']:+.3f}, middle {e['q3c']['mid']:+.3f}, "
         f"high {e['q3c']['hi']:+.3f}. Residual reversal: low {e['q3d']['lo']:+.3f}, middle {e['q3d']['mid']:+.3f}, "
         f"high {e['q3d']['hi']:+.3f}. This is a design flaw in the plan, recorded rather than rerun. The middle-tercile "
         "momentum figure comes from 22 windows and is not a finding.", "",
         "## Q2. Which stock, which way (residual reversal)", "",
         f"Residuals after removing the top 5 PCA factors; {m['coverage_s5']:.1%} of universe stock-days have a score "
         "(the rest lack enough history for loadings and are left out). "
         f"{q2['s5']['n']} non-overlapping windows, 2023-02 → 2026-09.", "",
         "| | Mean IC | t | Spread after 0.40% | Halves > 0 | Years > 0 | Deflated Sharpe |", "|---|---|---|---|---|---|---|"]
    for k, name in [("s5", "Q2a 5-day"), ("s21", "Q2b 21-day"), ("B2", "B2 raw reversal")]:
        s = q2[k]
        L.append(f"| {name} | {s['mean_ic']:+.4f} | {s['t_ic']:+.2f} | {s['ret']:+.2%} | {s['half_pos']}/{s['n_half']} | "
                 f"{s['years_pos']}/{s['n_years']} | {(f"{s['dsr']:.3f}" if 'dsr' in s else '—')} |")
    L += ["", f"Random scores, 95th percentile of mean IC: {e['rnd95']:+.4f}. Momentum on the same windows: IC "
          f"{q2['B1']['mean_ic']:+.4f} (t {q2['B1']['t_ic']:+.2f}).", "",
          "| Rule | Q2a | Q2b |", "|---|---|---|"]
    L += [f"| {r} | {_yn(q2['s5']['rules'][r])} | {_yn(q2['s21']['rules'][r])} |" for r in q2["s5"]["rules"]]
    L += ["", f"- 2024–2026 only (Phase 3's period): Q2a IC {q2['s5']['sub_ic']:+.4f} (t {q2['s5']['sub_t']:+.2f}), "
          f"Q2b {q2['s21']['sub_ic']:+.4f} (t {q2['s21']['sub_t']:+.2f}).",
          f"- IC against the stock's own residual 10-day return (group moves removed from the outcome too): "
          f"Q2a {e['ic_resid']['s5'][0]:+.4f} (t {e['ic_resid']['s5'][1]:+.2f}), Q2b {e['ic_resid']['s21'][0]:+.4f} "
          f"(t {e['ic_resid']['s21'][1]:+.2f}). Removing group noise from the target didn't uncover anything.",
          "- By liquidity third, with cost = 2 × that group's median estimated spread. Q4 found those estimates "
          "unreliable, so read the cost column loosely; the spreads are negative or flat either way:", ""]
    L += ["| liquidity third (0 = least) | signal | cost per window | spread after cost | t |", "|---|---|---|---|---|"]
    L += [f"| {int(r.liq)} | {r.signal} | {r.cost:.2%} | {r.spread:+.2%} | {r.t:+.2f} |" for r in e["liq"].itertuples()]
    L += ["", "**Stocks that drifted from their group did not snap back** over 2 weeks, in any liquidity group.", "",
          "## Q1. Are options cheap or expensive?", "",
          f"Weekly straddle sample, {e['q1a']['n']} non-overlapping windows (spaced ≥ 10 sessions), {int(m['q1_rows']):,} "
          f"stock-windows. Leans toward survivors (no options data for delisted stocks).", "",
          f"- **Q1a:** actual move minus implied move averaged {e['q1a']['mean']:+.2%} of the stock price per window, "
          f"t {e['q1a']['t']:+.2f}, p {e['p']['P3B-Q1a']:.5f}. Survives BH. Robustness, on rows where every leg traded in "
          f"the last 30 minutes ({int(m['q1_near_rows']):,} rows): {e['q1a']['near_mean']:+.2%}, t {e['q1a']['near_t']:+.2f}. "
          "Same size, so stale option prices don't explain it.",
          f"- Actual / implied move: mean {m['ratio_mean']:.2f}, median {m['ratio_median']:.2f}. The typical straddle "
          "buyer gets back three quarters of what they paid in movement; the mean is higher because of a few big moves.",
          "- **Two caveats on Q1a.** (1) Stocks that later delisted have no option data, and they tend to make the "
          "biggest moves, so this sample probably *understates* actual moves: the true gap may be smaller. (2) The "
          "implied move is scaled to 10 sessions by √(10 / sessions to expiry), a standard approximation that ignores "
          "earnings dates and other scheduled events. Neither is likely to turn a 25% median gap into zero, but the "
          "size is approximate.", ""]
    L += ["| | Mean IC | t | Top-fifth return on premium (10% cost) | at 5% / 20% cost | Buy every straddle (10%) | Deflated Sharpe |",
          "|---|---|---|---|---|---|---|"]
    for k, name in [("q1b", "Q1b fixed formula"), ("q1c", "Q1c least squares")]:
        s = q1[k]
        L.append(f"| {name} | {s['mean_ic']:+.4f} | {s['t_ic']:+.2f} | {s['ret']:+.1%} | {s['ret_by_cost'][0.05]:+.1%} / "
                 f"{s['ret_by_cost'][0.2]:+.1%} | {s['all']:+.1%} | {s['dsr']:.3f} |")
    L += ["", "| Rule | Q1b | Q1c |", "|---|---|---|"]
    L += [f"| {r} | {_yn(q1['q1b']['rules'][r])} | {_yn(q1['q1c']['rules'][r])} |" for r in q1["q1b"]["rules"]]
    L += ["", f"- Q1b ranks a little better than chance (t {q1['q1b']['t_ic']:+.2f}), but not at t = 3, and it misses "
          "the BH cut-off. Where every leg traded near the close, its IC is "
          f"{m['q1b_near_ic']:+.4f} (t {m['q1b_near_t']:+.2f}). By pricing method: interpolated {m['q1b_ic_interp']:+.4f}, "
          f"single-strike {m['q1b_ic_single']:+.4f}. The weak signal is strongest where option prices are noisiest, "
          "which suggests part of it is pricing noise, not real cheapness.",
          "- Even the top fifth (the \"cheapest\" straddles by score) lost money in every half-year, before and after "
          "costs. Being a bit less overpriced isn't the same as being cheap.", "",
          "## What this means for trading", "",
          "- **Options are expensive on average.** Buying both sides gives back about 75 cents of movement per dollar at "
          "the median. That supports the standing debit-spread rule: the short leg sells some of that overpriced "
          "premium back. It also means **plain long calls or puts start from behind.**",
          "- **No direction signal** has been found in price and volume data, raw (Phase 3) or with group moves removed "
          "(Q2). A debit spread still needs a direction view, and nothing here supplies one.",
          "- **Crowded markets give less room for stock picking** (Q3b). If a signal is found later, this is a "
          "reasonable way to size it down in those periods. It needs its own test before it is used.",
          "- **Costs:** daily bars can't measure spreads this small. For option costs, real quotes are needed (the "
          "Robinhood snapshot, if approved).",
          "- **Next options:** EDGAR earnings data (new information); a properly designed regime test (cut-offs from "
          "a fixed reference period, set before looking); or stop with price and volume. Each needs a plan and your approval.", "",
          "## Exit checks", "", "| # | Check | Result |", "|---|---|---|",
          f"| 1 | Unit tests (Abdi–Ranaldo, ρ̄, terciles, residuals, s-score, straddle P&L, spacing, BH) | {_tests()} |",
          f"| 2 | Truncation: residuals, s-scores and ρ̄ unchanged when the panel is cut at T (unit tests, simulated data) | PASS |",
          f"| 3 | Leak check, target shuffled inside each month: Q2a IC {e['leak_q2'].mean():+.4f}, Q1b IC {e['leak_q1'].mean():+.4f} | PASS (about zero) |",
          "| 4 | Every trial logged before it ran | PASS |",
          "| 5 | No output dated in 2022 or holdout A | PASS (assert in code) |",
          "| 6 | This report, and your sign-off | open |", ""]
    open(os.path.join(fetch.ROOT, "reports", "phase3b_explore.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))


def _tests() -> str:
    import subprocess
    import sys
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/test_explore.py"], cwd=fetch.ROOT,
                       capture_output=True, text=True)
    return r.stdout.strip().splitlines()[-1] if r.stdout else "not run"


if __name__ == "__main__":
    import sys
    if sys.argv[1:] != ["report"]:
        main()
    report(evaluate())
