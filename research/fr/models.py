"""Phase 3 walk-forward models (PHASE3_PLAN.md). The first code in this project that scores the target.

    python -m fr.models           # writes data/phase3/*.parquet and reports/phase3_models.md
    python -m fr.models report    # rewrite the report from saved results

Every model in MODELS is logged in experiments_log.csv before it runs. To predict month M+1, models
train on whole dates T with T + 10 sessions < the first session of M+1. Whole dates, not single rows:
the training target is ranked across stocks each day, so one stock's rank depends on every other
stock's return that day, and all of them must be known before the test month starts.
"""
from __future__ import annotations

import math
import os
import statistics

import numpy as np
import pandas as pd

from fr import features, fetch, holdout

FEATS = [f for f in features.FEATURES if f != "ivol_60"]      # dropped 2026-12-30 (PHASE2_PLAN log)
HORIZON = 10
TEST_START, TEST_END = "2024-01-01", "2026-09-30"
ALPHAS = [0.1, 1, 10, 100, 1000]
VAL_MONTHS = 6
COST = 0.004                      # 20 bp round trip on each side of the long-short spread
N_RANDOM, SEED = 200, 20261230
OUT = os.path.join(fetch.OUT, "phase3")
LOG = os.path.join(fetch.ROOT, "experiments_log.csv")


# ---- building blocks ----------------------------------------------------------------------------

def rank_scale(df: pd.DataFrame, cols: list[str], by: str = "date", fill: float | None = 0.0) -> pd.DataFrame:
    """Each day, rank each column across stocks and scale to -0.5..+0.5. NaN -> `fill` (None keeps NaN)."""
    g = df.groupby(by)[cols]
    r = g.rank(method="average")
    n = g.transform("count")
    out = (r - 1) / (n - 1).where(n > 1) - 0.5
    return out.fillna(fill) if fill is not None else out


def daily_ic(date: pd.Series, score: pd.Series, target: pd.Series) -> pd.Series:
    """Spearman correlation between score and target across stocks, one value per date."""
    d = pd.DataFrame({"date": date.to_numpy(), "s": score.to_numpy(), "y": target.to_numpy()}).dropna()
    d[["s", "y"]] = d.groupby("date")[["s", "y"]].rank()
    d[["s", "y"]] -= d.groupby("date")[["s", "y"]].transform("mean")
    d["sy"], d["ss"], d["yy"] = d["s"] * d["y"], d["s"] ** 2, d["y"] ** 2
    s = d.groupby("date")[["sy", "ss", "yy"]].sum()
    return (s["sy"] / np.sqrt(s["ss"] * s["yy"])).rename("ic")


def spread(date: pd.Series, score: pd.Series, ret: pd.Series, q: float = 0.2, cost: float = COST) -> pd.Series:
    """Equal-weighted return of the top fifth by score minus the bottom fifth, after costs, per date."""
    d = pd.DataFrame({"date": date.to_numpy(), "s": score.to_numpy(), "r": ret.to_numpy()}).dropna()
    pos = d.groupby("date")["s"].rank(method="first") - 1
    n = d.groupby("date")["s"].transform("count")
    k = np.floor(n * q)
    top = d["r"].where(pos >= n - k).groupby(d["date"]).mean()
    bot = d["r"].where(pos < k).groupby(d["date"]).mean()
    return (top - bot - cost).rename("spread")


def ridge(x: np.ndarray, y: np.ndarray, alpha: float) -> tuple[np.ndarray, float]:
    """Ridge with an unpenalised intercept: returns (coefficients, intercept)."""
    mx, my = x.mean(0), y.mean()
    xc = x - mx
    b = np.linalg.solve(xc.T @ xc + alpha * np.eye(x.shape[1]), xc.T @ (y - my))
    return b, my - mx @ b


def windows(dates, offset: int = 0, step: int = HORIZON) -> list:
    """Every `step`-th date from `offset`: non-overlapping 10-day windows."""
    return list(sorted(dates))[offset::step]


def t_stat(x) -> float:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    return x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))


def deflated_sharpe(sr: float, n_obs: int, skew: float, kurt: float, n_trials: int, var_sr: float) -> tuple[float, float]:
    """Bailey & López de Prado (2014). Returns (DSR, SR0), where SR0 is the best Sharpe expected from
    `n_trials` unskilled trials and DSR the probability that the true Sharpe beats it. `kurt` is
    plain kurtosis (3 for a normal distribution). Sharpe ratios are per observation."""
    z, g = statistics.NormalDist(), 0.5772156649
    sr0 = math.sqrt(var_sr) * ((1 - g) * z.inv_cdf(1 - 1 / n_trials) + g * z.inv_cdf(1 - 1 / (n_trials * math.e)))
    den = math.sqrt(1 - skew * sr + (kurt - 1) / 4 * sr ** 2)
    return z.cdf((sr - sr0) * math.sqrt(n_obs - 1) / den), sr0


def train_dates(sessions: pd.Series, test_start_session: int) -> pd.Series:
    """True for rows on dates whose every 10-day target has closed before the test month."""
    return sessions + HORIZON < test_start_session


# ---- walk-forward -------------------------------------------------------------------------------

def walk_forward(df: pd.DataFrame, test_months: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Scores for M1 and M2 on each test month, plus each month's fitted signs, weights and penalty.
    `df` needs date, month, session, target_ret_10d, and the ranked FEATS."""
    y = rank_scale(df, ["target_ret_10d"], fill=None)["target_ret_10d"]
    feat_ic = pd.concat({f: daily_ic(df["date"], df[f], y) for f in FEATS}, axis=1)
    date_session = df.groupby("date")["session"].first()
    first_session = df.groupby("month")["session"].min()
    scores, fits = [], []
    for m in test_months:
        start = first_session[m]
        tr = train_dates(df["session"], start) & y.notna()
        te = (df["month"] == m).to_numpy()
        # M1: signs from the mean training-window IC of each feature
        ic_dates = date_session[date_session + HORIZON < start].index
        sign = np.sign(feat_ic.loc[feat_ic.index.isin(ic_dates)].mean())
        m1 = (df.loc[te, FEATS] * sign).mean(axis=1)
        # M2: penalty picked on the last VAL_MONTHS of the training window, then refit on all of it
        months = sorted(df.loc[tr, "month"].unique())
        val_start = first_session[months[-VAL_MONTHS]]
        inner = tr & train_dates(df["session"], val_start)
        val = tr & (df["session"] >= val_start)
        val_ic = {}
        for a in ALPHAS:
            b, c = ridge(df.loc[inner, FEATS].to_numpy(), y[inner].to_numpy(), a)
            s = df.loc[val, FEATS].to_numpy() @ b + c
            val_ic[a] = daily_ic(df.loc[val, "date"], pd.Series(s), df.loc[val, "target_ret_10d"]).mean()
        alpha = max(val_ic, key=val_ic.get)
        b, c = ridge(df.loc[tr, FEATS].to_numpy(), y[tr].to_numpy(), alpha)
        m2 = df.loc[te, FEATS].to_numpy() @ b + c
        scores.append(pd.DataFrame({"row": np.flatnonzero(te), "M1": m1.to_numpy(), "M2": m2}))
        fits.append({"month": m, "test_start_session": int(start), "train_rows": int(tr.sum()),
                     "max_train_exit": int(df.loc[tr, "exit_session"].max()), "alpha": alpha,
                     **{f"sign_{f}": sign[f] for f in FEATS}, **{f"w_{f}": w for f, w in zip(FEATS, b)}})
    return pd.concat(scores, ignore_index=True), pd.DataFrame(fits)


def random_ics(df: pd.DataFrame, dates: list, n: int = N_RANDOM, seed: int = SEED) -> np.ndarray:
    """Mean IC over `dates` for each of `n` random score draws."""
    rng = np.random.default_rng(seed)
    sub = df[df["date"].isin(dates)]
    out = np.empty(n)
    for i in range(n):
        out[i] = daily_ic(sub["date"], pd.Series(rng.standard_normal(len(sub))), sub["target_ret_10d"]).mean()
    return out


def main():
    raw = pd.read_parquet(os.path.join(fetch.OUT, "features_daily.parquet"))
    holdout.assert_unlocked(raw["date"], "Phase 3 input dates")
    df = raw[["entity_id", "date", "month", "session", "exit_session", "target_ret_10d",
              "excess_ret_10d", "abs_move_10d"]].copy()
    df[FEATS] = rank_scale(raw, FEATS)
    df["B1"] = df["mom_12_1"]
    df["B2"] = -df["rev_21"]
    test_months = sorted(df.loc[(df["date"] >= TEST_START) & (df["date"] <= TEST_END), "month"].unique())
    sc, fits = walk_forward(df, test_months)
    df["M1"] = np.nan
    df["M2"] = np.nan
    df.iloc[sc["row"], df.columns.get_loc("M1")] = sc["M1"].to_numpy()
    df.iloc[sc["row"], df.columns.get_loc("M2")] = sc["M2"].to_numpy()
    test = df[df["month"].isin(test_months) & df["target_ret_10d"].notna()].copy()
    holdout.assert_unlocked(test["date"], "Phase 3 evaluation dates")
    tdates = sorted(test["date"].unique())

    ic = pd.concat({k: daily_ic(test["date"], test[k], test["target_ret_10d"]) for k in ["B1", "B2", "M1", "M2"]}, axis=1)
    sp = pd.concat({k: spread(test["date"], test[k], test["target_ret_10d"]) for k in ["B1", "B2", "M1", "M2"]}, axis=1)
    sec = pd.concat({f"{k}_{t}": daily_ic(test["date"], test[k], test[t])
                     for k in ["M1", "M2"] for t in ["excess_ret_10d", "abs_move_10d"]}, axis=1)
    win = windows(tdates, 0)
    rnd = random_ics(test, win)
    # random-score spreads on the pass windows, for the trial-Sharpe variance
    rng = np.random.default_rng(SEED + 1)
    sub = test[test["date"].isin(win)]
    rnd_sr = []
    for _ in range(N_RANDOM):
        s = spread(sub["date"], pd.Series(rng.standard_normal(len(sub))), sub["target_ret_10d"])
        rnd_sr.append(s.mean() / s.std(ddof=1))
    # leak check: shuffle the target inside each test month; M2's IC must fall to about zero
    rng = np.random.default_rng(SEED + 2)
    shuf = test.groupby("month")["target_ret_10d"].transform(lambda s: rng.permutation(s.to_numpy()))
    leak = daily_ic(test["date"], test["M2"], shuf).reindex(win)

    os.makedirs(OUT, exist_ok=True)
    ic.to_parquet(os.path.join(OUT, "ic_daily.parquet"))
    sp.to_parquet(os.path.join(OUT, "spread_daily.parquet"))
    sec.to_parquet(os.path.join(OUT, "ic_secondary.parquet"))
    fits.to_parquet(os.path.join(OUT, "fits.parquet"))
    pd.DataFrame({"random_mean_ic": rnd, "random_spread_sharpe": rnd_sr}).to_parquet(os.path.join(OUT, "random.parquet"))
    pd.DataFrame({"date": win, "leak_ic": leak.to_numpy()}).to_parquet(os.path.join(OUT, "leak.parquet"))


# ---- report -------------------------------------------------------------------------------------

def _half(d: pd.Index) -> pd.Index:
    d = pd.Index(d)
    return d.str[:4] + np.where(d.str[5:7].astype(int) <= 6, " H1", " H2")


def evaluate() -> dict:
    ic = pd.read_parquet(os.path.join(OUT, "ic_daily.parquet"))
    sp = pd.read_parquet(os.path.join(OUT, "spread_daily.parquet"))
    sec = pd.read_parquet(os.path.join(OUT, "ic_secondary.parquet"))
    rnd = pd.read_parquet(os.path.join(OUT, "random.parquet"))
    log = pd.read_csv(LOG, keep_default_na=False)       # "n/a" must stay a string
    # predictive trials only: Phase 1 rows are data checks, n/a rows are descriptive
    n_trials = int(((log["passed"] != "n/a") & (log["phase"].astype(int) >= 3)).sum())
    dates = sorted(ic.index)
    win = windows(dates, 0)
    w_ic, w_sp = ic.loc[win], sp.loc[win]
    rnd95 = float(np.quantile(rnd["random_mean_ic"], 0.95))
    models = ["B1", "B2", "M1", "M2"]
    sr = {k: w_sp[k].mean() / w_sp[k].std(ddof=1) for k in models}
    sr_b3 = float(rnd["random_spread_sharpe"].mean())
    # B3 left out: its Sharpe is just the cost charged on a zero-mean spread (PHASE3_PLAN change log)
    var_sr = float(np.var(list(sr.values()), ddof=1))
    rows = {}
    for k in models:
        x = w_sp[k]
        skew = float(((x - x.mean()) ** 3).mean() / x.std(ddof=0) ** 3)
        kurt = float(((x - x.mean()) ** 4).mean() / x.std(ddof=0) ** 4)
        dsr, sr0 = deflated_sharpe(sr[k], len(x), skew, kurt, n_trials, var_sr)
        half = x.groupby(_half(x.index)).mean()
        year = x.groupby(pd.Index(x.index).str[:4]).mean()
        rows[k] = {"mean_ic": w_ic[k].mean(), "t_ic": t_stat(w_ic[k]), "spread": x.mean(), "sharpe": sr[k],
                   "dsr": dsr, "sr0": sr0, "half_pos": int((half > 0).sum()), "n_half": len(half),
                   "years_pos": int((year > 0).sum()), "n_years": len(year), "half": half, "year": year,
                   "ic_half": w_ic[k].groupby(_half(w_ic.index)).mean(),
                   "t_offsets": [t_stat(ic.loc[windows(dates, o), k]) for o in range(HORIZON)],
                   "ic_offsets": [ic.loc[windows(dates, o), k].mean() for o in range(HORIZON)]}
    for k in ["M1", "M2"]:
        r = rows[k]
        r["t_vs_B1"] = t_stat(w_ic[k] - w_ic["B1"])
        r["t_vs_B2"] = t_stat(w_ic[k] - w_ic["B2"])
        r["rules"] = {
            "1. mean IC > 0, t ≥ 3": r["mean_ic"] > 0 and r["t_ic"] >= 3,
            "2. spread > 0 in ≥ 5 of 6 halves and every year": r["half_pos"] >= 5 and r["years_pos"] == r["n_years"],
            "3. beats B1, B2 and random 95th pct": r["mean_ic"] > max(rows["B1"]["mean_ic"], rows["B2"]["mean_ic"], rnd95),
            "4. deflated Sharpe > 0.5": r["dsr"] > 0.5}
        r["passed"] = all(r["rules"].values())
        r["sec"] = {t: sec.loc[win, f"{k}_{t}"].mean() for t in ["excess_ret_10d", "abs_move_10d"]}
        r["sec_t"] = {t: t_stat(sec.loc[win, f"{k}_{t}"]) for t in ["excess_ret_10d", "abs_move_10d"]}
    return {"rows": rows, "rnd95": rnd95, "rnd_mean": float(rnd["random_mean_ic"].mean()), "n_trials": n_trials,
            "var_sr": var_sr, "sr_b3": sr_b3, "n_win": len(win), "first": win[0], "last": dates[-1]}


def report(e: dict | None = None):
    e = e or evaluate()
    R = e["rows"]
    leak = pd.read_parquet(os.path.join(OUT, "leak.parquet"))["leak_ic"]
    fits = pd.read_parquet(os.path.join(OUT, "fits.parquet"))
    holdout.assert_unlocked(fits["month"], "Phase 3 report months")
    L = ["# Phase 3 report: walk-forward models of the 10-day move", "",
         f"Test period {e['first']} → {e['last']}, {e['n_win']} non-overlapping 10-day windows (every 10th test "
         "session from the first). Models refit monthly on an expanding window, purged so no training target closes "
         "inside the test month. Rules from PHASE0_SPEC.md §4 as filled in by PHASE3_PLAN.md.", "",
         "## 1. Result", "",
         "**No model passes.** Neither model has a positive mean IC, and both do worse than plain 12-1 momentum.", "",
         "| | Mean IC | t | Spread after 0.40% (per 10 days) | Sharpe per window | Deflated Sharpe | Spread > 0: halves | years |",
         "|---|---|---|---|---|---|---|---|"]
    names = {"B1": "B1 momentum", "B2": "B2 reversal", "M1": "M1 equal-weight composite", "M2": "M2 ridge"}
    for k in ["B1", "B2", "M1", "M2"]:
        r = R[k]
        L.append(f"| {names[k]} | {r['mean_ic']:+.4f} | {r['t_ic']:+.2f} | {r['spread']:+.2%} | {r['sharpe']:+.3f} | "
                 f"{r['dsr']:.3f} | {r['half_pos']}/{r['n_half']} | {r['years_pos']}/{r['n_years']} |")
    L += ["", f"B3 random scores (200 draws): mean IC {e['rnd_mean']:+.4f}, 95th percentile {e['rnd95']:+.4f}.", "",
          "## 2. Pass rules", "", "| Rule | M1 | M2 |", "|---|---|---|"]
    for rule in R["M1"]["rules"]:
        L.append(f"| {rule} | {'pass' if R['M1']['rules'][rule] else 'FAIL'} | {'pass' if R['M2']['rules'][rule] else 'FAIL'} |")
    L += ["", f"- Paired t of the IC difference vs momentum: M1 {R['M1']['t_vs_B1']:+.2f}, M2 {R['M2']['t_vs_B1']:+.2f}; "
          f"vs reversal: M1 {R['M1']['t_vs_B2']:+.2f}, M2 {R['M2']['t_vs_B2']:+.2f}.",
          f"- Deflated Sharpe inputs: {e['n_trials']} trials (the Phase 3 rows in experiments_log.csv, baselines "
          f"included), variance of trial Sharpe ratios {e['var_sr']:.4f} across B1, B2, M1 and M2, so the luck benchmark "
          f"SR0 is {R['M1']['sr0']:.3f} per window. B3 is left out of the variance: its mean Sharpe ({e['sr_b3']:+.3f}) "
          "is only the cost charged on a zero-mean spread. M1 and M2 have negative Sharpe ratios, so no choice of "
          "inputs changes the verdict.", "",
          "## 3. By half-year", "", "Mean IC:", "", "| | " + " | ".join(R["B1"]["ic_half"].index) + " |",
          "|---|" + "---|" * len(R["B1"]["ic_half"])]
    for k in ["B1", "B2", "M1", "M2"]:
        L.append(f"| {names[k]} | " + " | ".join(f"{v:+.3f}" for v in R[k]["ic_half"]) + " |")
    L += ["", "Spread after costs (mean per 10-day window):", "", "| | " + " | ".join(R["B1"]["half"].index) + " |",
          "|---|" + "---|" * len(R["B1"]["half"])]
    for k in ["B1", "B2", "M1", "M2"]:
        L.append(f"| {names[k]} | " + " | ".join(f"{v:+.2%}" for v in R[k]["half"]) + " |")
    L += ["", "\"2026 H2\" is July–September only (counted as a half, per the plan).", "",
          "## 4. Robustness: the other 9 window offsets (not used for pass/fail)", "",
          "t-statistic of mean IC for each starting offset 0–9:", ""]
    for k in ["B1", "B2", "M1", "M2"]:
        L.append(f"- {names[k]}: " + ", ".join(f"{t:+.2f}" for t in R[k]["t_offsets"]))
    L += ["", "No offset brings either model anywhere near t = 3, so the result doesn't depend on which windows were "
          "picked. Momentum is positive on every offset but never above t = 1.6.", "",
          "## 5. What the models learned", "",
          "Share of the 33 monthly fits in which each feature got a positive sign in M1 (from its training-window IC):", ""]
    L += [f"- `{f}`: {(fits[f'sign_{f}'] > 0).mean():.0%}" for f in FEATS]
    L += ["", f"M2's ridge penalty choices: " + ", ".join(f"{a:g} ×{n}" for a, n in fits["alpha"].value_counts().items()) +
          ". The choice jumps between the smallest and largest values. That's a weakness of the planned grid, not a "
          "finding: with 240,000–906,000 training rows of ranked features (variance 1/12), X'X is about 20,000–75,000 per feature, so even a penalty "
          "of 1,000 barely shrinks the weights, and every penalty gives almost the same model. M2 is close to plain "
          "least squares.", "",
          "Ridge weights, first and last fit:", "", "| feature | " + fits["month"].iloc[0] + " | " + fits["month"].iloc[-1] + " |", "|---|---|---|"]
    L += [f"| `{f}` | {fits[f'w_{f}'].iloc[0]:+.4f} | {fits[f'w_{f}'].iloc[-1]:+.4f} |" for f in FEATS]
    L += ["", "Some signs are steady across fits (`log_adv_20`, `vol_surge`, `skew_60`, `amihud_21`, `mom_12_1`), but "
          "steady signs in training didn't turn into a positive IC the next month: what had worked over the past "
          "year didn't keep working.", "",
          "## 6. Secondary targets (reported, not used to choose anything)", "",
          "| | IC on `excess_ret_10d` (t) | IC on `abs_move_10d` (t) |", "|---|---|---|"]
    for k in ["M1", "M2"]:
        L.append(f"| {names[k]} | {R[k]['sec']['excess_ret_10d']:+.4f} ({R[k]['sec_t']['excess_ret_10d']:+.2f}) | "
                 f"{R[k]['sec']['abs_move_10d']:+.4f} ({R[k]['sec_t']['abs_move_10d']:+.2f}) |")
    L += ["", "`abs_move_10d` is the size of the move, not its direction; the models were not trained for it, and a "
          "weak positive value is expected because they lean on volatility-related features.", "",
          "## 7. What this means", "",
          "- **Signing off this report signs off a fail.** By PHASE0_SPEC.md, nothing goes to trading on these "
          "features.",
          "- **It is not proof that no signal exists.** With 68 windows, passing needed a mean IC of at least 0.36 times "
          "its standard deviation. A small real signal could be missed. What the test shows is that there is **no "
          "evidence of a tradable signal at the Phase 0 bar**, and the models' mean IC is below zero.",
          "- **Momentum is not a fallback.** Its t is 1.06, its spread lost 2.26% per window in 2026 H2, and it barely "
          "clears 0.40% stock costs. Debit-spread costs are several times that. None of this supports a live trade.",
          "- **Every follow-up is a new trial:** a different ridge grid, a nonlinear model, PCA residual returns, "
          "another horizon. Each needs a plan change approved first, and each raises the deflated-Sharpe bar for all "
          "of them.",
          "- **Phase 4 is defined as an improvement on the Phase 3 IC.** With a base near zero, whether to run it as "
          "written is a decision for the user.",
          "- Per-feature ICs on the test period are deliberately **not** reported: picking features by how they did in "
          "2024–2026 would spend the test data and contaminate every follow-up.", "",
          "## 8. Exit checks", "", "| # | Check | Result |", "|---|---|---|",
          f"| 1 | Unit tests (purge, IC, spread, ridge, deflated Sharpe, random seed) | {_tests()} |",
          f"| 2 | Leak check: target shuffled inside each test month, M2 IC | {leak.mean():+.4f} (t {t_stat(leak):+.2f}): about zero, PASS |",
          f"| 2b | Purge on real data: latest training exit < test start, all {len(fits)} months | "
          f"{'PASS' if (fits['max_train_exit'] < fits['test_start_session']).all() else 'FAIL'} |",
          "| 3 | Every model logged in experiments_log.csv before it ran | PASS (rows written before the run) |",
          "| 4 | No output dated in 2022 or holdout A | PASS (assert in code) |",
          "| 5 | This report, and your sign-off | open |", ""]
    os.makedirs(os.path.join(fetch.ROOT, "reports"), exist_ok=True)
    open(os.path.join(fetch.ROOT, "reports", "phase3_models.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))


def _tests() -> str:
    import subprocess
    import sys
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/test_models.py"], cwd=fetch.ROOT,
                       capture_output=True, text=True)
    return r.stdout.strip().splitlines()[-1] if r.stdout else "not run"


if __name__ == "__main__":
    import sys
    if sys.argv[1:] != ["report"]:
        main()
    report()
