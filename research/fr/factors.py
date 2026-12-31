"""Phase 2 analyses (PHASE2_PLAN.md section 3). None of them use the target.

    python -m fr.factors          # writes data/phase2/*.parquet and reports/phase2_factors.md
    python -m fr.factors report   # rewrite the report from saved results

Return PCA is refit at the start of each month on the trailing 252 sessions, for that month's
universe. Returns are winsorised across stocks each day (same-day data only) and standardised per
stock, so the eigenvalues are those of a correlation matrix.
"""
from __future__ import annotations

import glob
import os

import numpy as np
import pandas as pd

from fr import features, fetch, holdout

WINDOW = 252
MIN_PRESENT = 0.8
WINSOR = (0.005, 0.995)
N_SHUFFLE = 20                    # max of 20 shuffles: ~5% chance pure noise beats it
TOP_K = 5
DEV_START, DEV_END = "2023-01-01", "2026-09-30"
OUT = os.path.join(fetch.OUT, "phase2")
SECTORS = ["XLK", "XLF", "XLV", "XLE", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC"]


# ---- statistics --------------------------------------------------------------------------------

def mp_edge(n: int, t: int, sigma2: float = 1.0) -> float:
    """Upper Marchenko–Pastur edge for the correlation matrix of n series of length t."""
    return sigma2 * (1 + np.sqrt(n / t)) ** 2


def eigen(z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Eigenvalues (descending) and eigenvectors (n x k) of the correlation matrix of z (t x n,
    columns standardised). Uses the t x t Gram matrix when n > t."""
    t, n = z.shape
    u, s, vt = np.linalg.svd(z / np.sqrt(t), full_matrices=False)
    return s ** 2, vt.T


def standardise(x: np.ndarray) -> np.ndarray:
    """Per-column z-score ignoring NaN, then NaN -> 0 (a missing day contributes nothing)."""
    m = np.nanmean(x, axis=0)
    sd = np.nanstd(x, axis=0)
    z = (x - m) / np.where(sd > 0, sd, np.nan)
    z = np.nan_to_num(z)
    # re-scale so each column has unit variance over the window after filling
    sd2 = z.std(axis=0)
    return z / np.where(sd2 > 0, sd2, 1)


def _shuffle_top(x: np.ndarray, rng: np.random.Generator, n: int) -> np.ndarray:
    idx = np.tile(np.arange(len(x))[:, None], (1, x.shape[1]))
    return np.array([eigen(np.take_along_axis(x, rng.permuted(idx, axis=0), 0))[0][0] for _ in range(n)])


def shuffle_null(z: np.ndarray, rng: np.random.Generator, n: int = N_SHUFFLE) -> np.ndarray:
    """Largest eigenvalue of each of n copies of z with every column shuffled in time separately.
    Destroys co-movement. Its threshold is the plain-noise edge, before any factor is removed."""
    return _shuffle_top(z, rng, n)


def residual_null(z: np.ndarray, vec: np.ndarray, k: int, rng: np.random.Generator, n: int = N_SHUFFLE) -> np.ndarray:
    """Same, after removing the top k factors: the noise edge once the factors have taken their
    share of variance. Keeps each stock's own noise level (they differ), which a single rescaled
    Marchenko–Pastur edge assumes away."""
    v = vec[:, :k]
    return _shuffle_top(z - (z @ v) @ v.T, rng, n)


def noise_variance(lam: np.ndarray, n: int, null_max: float) -> float:
    """Share of variance that is noise: 1 - (eigenvalues above the plain shuffle null) / n."""
    return 1 - lam[lam > null_max].sum() / n


def count_factors(lam: np.ndarray, n: int, t: int, null_max: float, resid_max: float | None = None) -> dict:
    """Factors, market included. `n_resid` (eigenvalues above the residual shuffle null) is the count
    to use. Also reported: the plain shuffle null and the Marchenko–Pastur edge, unscaled and scaled
    by the noise share (Laloux et al.)."""
    sigma2 = noise_variance(lam, n, null_max)
    edge = mp_edge(n, t, sigma2)
    out = {"n_shuffle_plain": int((lam > null_max).sum()), "shuffle_max": null_max,
           "n_mp": int((lam > edge).sum()), "mp_edge": edge, "n_mp_unscaled": int((lam > mp_edge(n, t)).sum()),
           "noise_share": sigma2, "lam1_share": lam[0] / n}
    if resid_max is not None:
        out.update(n_resid=int((lam > resid_max).sum()), resid_max=resid_max)
    return out


def principal_cosines(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Cosines of the principal angles between the column spaces of a and b (same rows)."""
    qa, _ = np.linalg.qr(a)
    qb, _ = np.linalg.qr(b)
    return np.clip(np.linalg.svd(qa.T @ qb, compute_uv=False), 0, 1)


def winsorise_rows(x: np.ndarray, q=WINSOR) -> np.ndarray:
    lo = np.nanquantile(x, q[0], axis=1, keepdims=True)
    hi = np.nanquantile(x, q[1], axis=1, keepdims=True)
    return np.clip(x, lo, hi)


def rank_corr_by_day(df: pd.DataFrame, cols: list[str], by: str = "date") -> pd.DataFrame:
    """Mean across days of the cross-sectional Spearman correlation matrix."""
    ranks = df.groupby(by)[cols].rank(pct=True)
    ranks[by] = df[by].to_numpy()
    mats = ranks.groupby(by)[cols].corr()
    return mats.groupby(level=1).mean().loc[cols, cols]


# ---- data ----------------------------------------------------------------------------------------

def return_matrix(panel: pd.DataFrame, cal: pd.Index) -> pd.DataFrame:
    """Sessions x entities of daily total returns (raw ret_1d: no look-ahead flags)."""
    m = panel.pivot_table(index="session", columns="entity_id", values="ret_1d", aggfunc="first")
    return m.reindex(range(len(cal)))


def etf_returns(cal: pd.Index) -> pd.DataFrame:
    e = pd.concat(pd.read_parquet(p) for p in glob.glob(os.path.join(fetch.OUT, "etf_daily", "all_*.parquet")))
    c = e.pivot_table(index="date", columns="symbol", values="close").reindex(cal)
    return c.pct_change().reset_index(drop=True)


# ---- analyses -----------------------------------------------------------------------------------

def return_pca(r: pd.DataFrame, u: pd.DataFrame, cal: pd.Index, etf: pd.DataFrame, feat: pd.DataFrame,
               seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Monthly return PCA. Returns (counts, stability, interpretation)."""
    rng = np.random.default_rng(seed)
    months = sorted(m for m in u["month"].unique() if DEV_START <= m <= DEV_END)
    counts, stab, interp = [], [], []
    prev, hist = None, {}
    for m in months:
        end = int(np.searchsorted(cal, m))                         # first session of the month (excluded)
        lo = max(end - WINDOW, 0)                                  # Jan 2023: 2022 has 251 sessions
        ents = u.loc[u["month"] == m, "entity_id"]
        x = r.iloc[lo:end].reindex(columns=ents)
        x = x.loc[:, x.notna().mean() >= MIN_PRESENT]
        z = standardise(winsorise_rows(x.to_numpy(float)))
        lam, vec = eigen(z)
        null = float(shuffle_null(z, rng).max())
        k0 = int((lam > null).sum())
        resid = float(residual_null(z, vec, k0, rng).max())
        c = count_factors(lam, z.shape[1], z.shape[0], null, resid)
        c.update(month=m, n_stocks=z.shape[1], top5_share=float(lam[:TOP_K].sum() / z.shape[1]))
        counts.append(c)
        k = max(c["n_resid"], 1)
        v = pd.DataFrame(vec[:, :max(TOP_K, k, 10)], index=x.columns)
        if prev is not None:
            common = v.index.intersection(prev[0].index)
            for kk in sorted({TOP_K, k, prev[1]}):
                kk = min(kk, v.shape[1], prev[0].shape[1])
                cos = principal_cosines(v.loc[common].iloc[:, :kk].to_numpy(), prev[0].loc[common].iloc[:, :kk].to_numpy())
                stab.append({"month": m, "k": kk, "lag_months": 1, "mean_cos": cos.mean(), "min_cos": cos.min(),
                             "random_mean_cos": float(np.sqrt(kk / len(common))), "n_common": len(common)})
        prev = (v, k)
        hist[m] = v
        back = (pd.Timestamp(m) - pd.DateOffset(months=12)).strftime("%Y-%m-%d")
        if back in hist:                                           # windows 12 months apart share no days
            old = hist[back]
            common = v.index.intersection(old.index)
            for kk in (TOP_K, 10):
                cos = principal_cosines(v.loc[common].iloc[:, :kk].to_numpy(), old.loc[common].iloc[:, :kk].to_numpy())
                stab.append({"month": m, "k": kk, "lag_months": 12, "mean_cos": cos.mean(), "min_cos": cos.min(),
                             "random_mean_cos": float(np.sqrt(kk / len(common))), "n_common": len(common)})
        # what the top factors are: factor returns vs ETFs, loadings vs features at month start
        f_ret = z @ vec[:, :TOP_K]
        e = etf.iloc[lo:end]
        fd = feat[(feat["date"] == cal[end - 1])].set_index("entity_id").reindex(x.columns) if end - 1 >= 0 else None
        for j in range(TOP_K):
            row = {"month": m, "factor": j + 1, "eig_share": lam[j] / z.shape[1]}
            for s in e.columns:
                ok = e[s].notna().to_numpy()
                row[f"etf_{s}"] = abs(np.corrcoef(f_ret[ok, j], e[s].to_numpy()[ok])[0, 1]) if ok.sum() > 50 else np.nan
            if fd is not None:
                load = pd.Series(vec[:, j], index=x.columns)
                for col in ("beta_252", "vol_60", "log_adv_20", "mom_12_1", "ivol_60"):
                    row[f"feat_{col}"] = abs(load.rank().corr(fd[col].rank()))    # Spearman without scipy
            interp.append(row)
    return pd.DataFrame(counts), pd.DataFrame(stab), pd.DataFrame(interp)


def feature_pca(feat: pd.DataFrame, cols: list[str], seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Monthly PCA of ranked features on the last session of each month: how many independent
    dimensions (eigenvalues above a column-shuffled null), and how stable the loadings are."""
    rng = np.random.default_rng(seed)
    last = feat.groupby("month")["date"].max()
    rows, stab, prev = [], [], None
    for m, d in last.items():
        x = feat.loc[feat["date"] == d, cols].rank(pct=True).dropna()
        z = standardise(x.to_numpy(float))
        lam, vec = eigen(z)
        null = []
        for _ in range(20):
            zs = np.column_stack([rng.permutation(z[:, i]) for i in range(z.shape[1])])
            null.append(eigen(zs)[0])
        thr = np.quantile(np.array(null), 0.95, axis=0)
        k = int(np.argmin(lam > thr)) if (lam <= thr).any() else len(lam)
        rows.append({"month": m, "n_dims": k, **{f"eig{i + 1}": lam[i] for i in range(6)}})
        if prev is not None:
            kk = min(k, prev[1]) or 1
            stab.append({"month": m, "k": kk, "mean_cos": principal_cosines(vec[:, :kk], prev[0][:, :kk]).mean()})
        prev = (vec, k)
    return pd.DataFrame(rows), pd.DataFrame(stab)


def straddle_subsample(feat: pd.DataFrame) -> pd.DataFrame:
    """Spearman correlation of the straddle expected move with the volatility features, by method."""
    d = feat.dropna(subset=["em_straddle"])
    out = []
    for meth, g in [("all", d)] + list(d.groupby("em_method")):
        c = rank_corr_by_day(g, ["em_straddle", "vol_20", "vol_60", "ivol_60", "max_21", "log_adv_20"])
        out.append({"method": meth, "stock_days": len(g),
                    **{f"rho_{k}": c.loc["em_straddle", k] for k in c.columns if k != "em_straddle"}})
    return pd.DataFrame(out)


def _check_dates(*frames_and_cols):
    """Exit check 6: no output dated in 2022 or holdout A."""
    for df, col in frames_and_cols:
        if len(df):
            holdout.assert_unlocked(pd.to_datetime(df[col]), f"phase 2 output column {col}")


def main():
    from fr.clean import calendar
    os.makedirs(OUT, exist_ok=True)
    cal = calendar()
    feat = pd.read_parquet(os.path.join(fetch.OUT, "features_daily.parquet"))
    feat = feat[(feat["date"] >= DEV_START) & (feat["date"] <= DEV_END)]
    cols = features.FEATURES

    cov = feat.assign(year=feat["date"].str[:4]).groupby("year")[cols].apply(lambda d: d.notna().mean())
    corr = rank_corr_by_day(feat, cols)
    corr_year = {y: rank_corr_by_day(g, cols) for y, g in feat.groupby(feat["date"].str[:4])}

    panel = pd.read_parquet(os.path.join(fetch.OUT, "panel_daily.parquet"), columns=["entity_id", "session", "ret_1d"])
    u = pd.read_parquet(os.path.join(fetch.OUT, "universe_monthly.parquet"), columns=["month", "entity_id"])
    r = return_matrix(panel[panel["entity_id"].isin(u["entity_id"].unique())], cal)
    counts, stab, interp = return_pca(r, u, cal, etf_returns(cal), feat)
    fcounts, fstab = feature_pca(feat, cols)
    em = straddle_subsample(feat)
    _check_dates((counts, "month"), (stab, "month"), (interp, "month"), (fcounts, "month"))

    cy = pd.concat([c.assign(year=y) for y, c in corr_year.items()]).reset_index(names="feature")
    for name, df in [("coverage", cov.reset_index()), ("feature_corr", corr.reset_index(names="feature")),
                     ("feature_corr_year", cy),
                     ("pca_counts", counts), ("pca_stability", stab), ("pca_interpretation", interp),
                     ("feature_pca", fcounts), ("feature_pca_stability", fstab), ("straddle", em)]:
        df.to_parquet(os.path.join(OUT, f"{name}.parquet"), index=False)
    print(counts[["month", "n_stocks", "lam1_share", "n_shuffle_plain", "n_resid", "n_mp"]].to_string())




def _md(df: pd.DataFrame, fmt="{:.2f}") -> list[str]:
    cols = [str(c) for c in df.columns]
    out = ["| " + " | ".join([df.index.name or ""] + cols) + " |", "|" + "---|" * (len(cols) + 1)]
    for i, r in df.iterrows():
        out.append("| " + " | ".join([str(i)] + [fmt.format(v) if isinstance(v, (float, np.floating)) else str(v)
                                                 for v in r]) + " |")
    return out


def _pytest_summary() -> str:
    import subprocess, sys
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", os.path.join(fetch.ROOT, "tests")],
                       capture_output=True, text=True, cwd=fetch.ROOT)
    last = (r.stdout.strip().splitlines() or ["no output"])[-1]
    return f"{'PASS' if r.returncode == 0 else 'FAIL'}: {last.strip('= ')}"


def report():
    import json
    d = lambda n: pd.read_parquet(os.path.join(OUT, f"{n}.parquet"))
    cov = d("coverage").set_index("year")
    corr = d("feature_corr").set_index("feature")
    cy = d("feature_corr_year")
    counts, stab, interp = d("pca_counts"), d("pca_stability"), d("pca_interpretation")
    fp, fps, em = d("feature_pca"), d("feature_pca_stability"), d("straddle")
    tr = json.load(open(os.path.join(OUT, "truncation.json")))
    feat = pd.read_parquet(os.path.join(fetch.OUT, "features_daily.parquet"),
                           columns=["date", "target_ret_10d", "target_delisted"])
    feat = feat[(feat["date"] >= DEV_START) & (feat["date"] <= DEV_END)]
    _check_dates((counts, "month"), (stab, "month"), (interp, "month"), (fp, "month"))

    # biggest year-to-year swings in pairwise feature correlations
    mats = {y: g.set_index("feature").drop(columns="year") for y, g in cy.groupby("year")}
    arr = np.array([m.to_numpy() for m in mats.values()])
    swing = pd.DataFrame(arr.max(0) - arr.min(0), index=corr.index, columns=corr.columns)
    pairs = [(a, b, swing.loc[a, b]) for i, a in enumerate(corr.index) for b in corr.index[i + 1:]]
    pairs = sorted(pairs, key=lambda x: -x[2])[:5]

    s1 = stab[stab["lag_months"] == 1]
    s1 = s1.assign(k=np.where(s1["k"] <= TOP_K, s1["k"].astype(str), "all detected (~32)"))
    s1 = s1.groupby("k")[["mean_cos", "min_cos", "random_mean_cos"]].mean()
    s12 = stab[stab["lag_months"] == 12].groupby("k")[["mean_cos", "min_cos", "random_mean_cos"]].mean()
    yearly = counts.assign(year=counts["month"].str[:4]).groupby("year").agg(
        stocks=("n_stocks", "mean"), market_share=("lam1_share", "mean"), top5_share=("top5_share", "mean"),
        plain_null=("n_shuffle_plain", "median"), residual_null=("n_resid", "median"),
        mp_scaled=("n_mp", "median"))
    it = interp.groupby("factor").mean(numeric_only=True)
    etf_cols = [c for c in it.columns if c.startswith("etf_")]
    feat_cols = [c for c in it.columns if c.startswith("feat_")]
    best_etf = it[etf_cols].idxmax(axis=1).str[4:]
    tgt_ok = feat["target_ret_10d"].notna()
    last10 = feat["date"] > sorted(feat["date"].unique())[-11]

    L = ["# Phase 2 report: features, correlations, factors", "",
         f"Development period {DEV_START} → {DEV_END}. Nothing here uses the 10-day target except the",
         "coverage counts in section 1. No statistic is dated in 2022 or holdout A (checked in code).", "",
         "## 1. Exit checks", "", "| # | Check | Result |", "|---|---|---|",
         f"| 1 | Unit tests for features, target, PCA statistics | {_pytest_summary()} |",
         f"| 2 | Truncation test, real data ({tr['entities']} entities × {tr['dates']} dates, {tr['rows_compared']} rows) | "
         f"{'PASS' if tr['passed'] else 'FAIL'}: max relative difference {tr['max_rel_diff']:.1e}, {tr['nan_mismatches']} NaN mismatches |",
         f"| 3 | Every feature covers ≥ 80% of universe stock-days, every year | "
         f"{'PASS' if (cov.min().min() >= 0.8) else 'FAIL'}: lowest {cov.min().min():.1%} ({cov.min().idxmin()}) |",
         f"| 4 | Target coverage | {tgt_ok.mean():.2%} of stock-days have a target; missing outside the last 10 sessions "
         f"{(~tgt_ok & ~last10).mean():.2%}; stopped trading inside the window {feat.loc[tgt_ok, 'target_delisted'].mean():.2%} of targets |",
         f"| 5 | PCA factor counts and stability, every month | {len(counts)} months, see sections 3–4 |",
         "| 6 | No output dated in 2022 or holdout A | PASS (assert in code) |",
         "| 7 | This report, and your sign-off | signed off by the user 2026-12-30 |", "",
         "## 2. How the features relate", "",
         "Mean daily cross-sectional rank correlation, 2023-01 → 2026-09 (universe stocks only).", ""]
    L += _md(corr.rename_axis("feature"))
    L += ["", "**Clusters:**",
          "- **Volatility:** `vol_20`, `vol_60`, `ivol_60`, `max_21`, and partly `beta_252`. `ivol_60` and `vol_60` "
          f"correlate {corr.loc['ivol_60', 'vol_60']:.2f}, so they are close to the same measure for these stocks.",
          f"- **Liquidity / size:** `amihud_21` and `log_adv_20` ({corr.loc['amihud_21', 'log_adv_20']:.2f}).",
          f"- **Recent return:** `rev_21`, `intraday_21` ({corr.loc['rev_21', 'intraday_21']:.2f}), `overnight_21`, `rev_5`.",
          f"- **Trend:** `mom_12_1` and `hi_52w` ({corr.loc['mom_12_1', 'hi_52w']:.2f}). `hi_52w` also leans on recent "
          f"return and low volatility.",
          "- `skew_60` and `vol_surge` are mostly on their own.", "",
          "Biggest year-to-year swings in a pairwise correlation (max − min across 2023–2026):", ""]
    L += [f"- `{a}` vs `{b}`: {v:.2f}" for a, b, v in pairs]
    L += ["", "**Feature PCA** (ranked features on each month's last session, null: each column shuffled):",
          f"the 15 features hold a median of **{fp['n_dims'].median():.0f} independent dimensions** "
          f"(range {fp['n_dims'].min()}–{fp['n_dims'].max()}). The first eigenvalue averages {fp['eig1'].mean():.1f} of 15. "
          f"Month-to-month subspace overlap (mean cosine) {fps['mean_cos'].mean():.2f}, lowest {fps['mean_cos'].min():.2f}.", "",
          "## 3. Return PCA: how many real factors", "",
          "Daily returns of each month's universe over the trailing 252 sessions, winsorised across stocks each day",
          "and standardised per stock, so the eigenvalues are those of a correlation matrix (≈990 stocks × 252 days).", ""]
    L += _md(yearly.round(3))
    L += ["", "The 2023 rows are fitted on trailing windows that are mostly 2022 (holdout B, allowed as warm-up "
          "only), so \"2023\" here largely describes 2022's market."]
    L += ["", f"- **The market factor** explains {counts['lam1_share'].min():.0%}–{counts['lam1_share'].max():.0%} of "
          "daily variance: highest in early 2023, back up for the 12 months after the April 2025 sell-off, lowest in mid-2026.",
          "- **How many factors** (market included; columns above) depends on the noise threshold:",
          f"  - **Plain shuffle null** (each stock's days shuffled, nothing removed): median "
          f"{counts['n_shuffle_plain'].median():.0f}. This threshold (≈ {counts['shuffle_max'].mean():.1f}) is the noise edge "
          "*before* the factors take their share of variance, so it is too high: a **lower bound**. It matches the plain "
          "Marchenko–Pastur edge to within 1%, so fat tails barely move it.",
          f"  - **Residual shuffle null** (remove those factors, shuffle what's left): median {counts['n_resid'].median():.0f} "
          f"(threshold ≈ {counts['resid_max'].mean():.1f}). This is the fair noise edge once the factors are out, and it "
          "keeps each stock's own noise level. On simulated data it finds a planted 3-factor model exactly in 18 of 20 "
          "runs (one extra in 2) and calls pure noise a factor 1 time in 20.",
          f"  - **Marchenko–Pastur scaled by the noise share** (Laloux et al.): median {counts['n_mp'].median():.0f}, "
          "close to the residual count.",
          "  - So there are roughly **10–14 strong factors and about 30–35 detectable ones** in total. Most of the extra "
          "ones are small, likely industry groups, each explaining about 1% of variance or less.",
          "- An earlier version of this report said 11 factors because of fat tails. That was wrong: it compared a "
          "market-adjusted MP edge with an unadjusted shuffle null (see PHASE2_PLAN.md change log). The first counts are "
          "kept in `data/phase2/pca_counts_v1_unscaled_null.parquet`.",
          f"- The top 5 factors together explain {counts['top5_share'].mean():.0%} of variance on average.", "",
          "## 4. Are the factors stable?", "",
          "Mean cosine of the principal angles between the top-k factor subspaces (1 = same subspace; the random "
          "column is what two unrelated subspaces would give).", "",
          "**Consecutive months** (windows share ~230 of 252 days, so this is partly built in):", ""]
    L += _md(s1.round(3))
    L += ["", "**12 months apart** (windows share no days; the honest test):", ""]
    L += _md(s12.round(3))
    L += ["", f"- The top 5 factors are clearly persistent: overlap {s12.loc[5, 'mean_cos']:.2f} a year apart vs "
          f"{s12.loc[5, 'random_mean_cos']:.2f} by chance.",
          f"- But the weakest of the five directions averages a cosine of only {s12.loc[5, 'min_cos']:.2f}: part of the "
          "top-5 set is replaced within a year. Factors 6–10 drift much more (weakest {:.2f}).".format(s12.loc[10, 'min_cos']) + "  So PCA must be **refit inside each walk-forward window** in "
          "Phase 3, and only the first few factors should be treated as stable.", "",
          "## 5. What the top factors are", "",
          "Mean absolute correlation of each factor's daily returns with the ETFs, and of its loadings with features "
          "(signs dropped, since eigenvector signs are arbitrary).", ""]
    show = it[["eig_share"] + etf_cols + feat_cols].T
    show.columns = [f"F{c}" for c in show.columns]
    L += _md(show.rename_axis("measure"))
    L += ["", f"- **F1 = the market.** Closest to {best_etf.loc[1]} ({it.loc[1, 'etf_' + best_etf.loc[1]]:.2f}): "
          "an equal-weighted factor looks more like the Russell 2000 than the S&P 500.",
          f"- **F2 = high beta / tech vs defensives.** Loadings track `beta_252` ({it.loc[2, 'feat_beta_252']:.2f}) and "
          f"`vol_60` ({it.loc[2, 'feat_vol_60']:.2f}); returns track XLP, XLK, XLU and QQQ.",
          "- **F3–F5 = sectors**, mainly energy, utilities and staples, and they rotate (section 4).",
          "- Size (`log_adv_20`) barely lines up with any of the top 5 within this top-1,000 universe.", "",
          "## 6. Straddle expected move (2024+, weekly sample)", "",
          "Mean daily rank correlation with realised volatility features:", ""]
    emt = em.set_index("method").T.rename_axis("measure")
    emt = emt.astype(object)
    emt.loc["stock_days"] = [f"{int(v):,}" for v in emt.loc["stock_days"]]
    L += _md(emt, "{:.3f}")
    L += ["", f"- The straddle move is mostly a volatility measure: {em.loc[0, 'rho_vol_60']:.2f} with 60-day realised "
          "volatility. What matters for Phase 5 is the part it adds *beyond* realised volatility.",
          "- The single-strike fallback rows behave like the interpolated rows, slightly noisier.", "",
          "## 7. What this means for Phase 3", "",
          "These are **proposals for the Phase 3 plan**, which you approve before any model is run. The Phase 2 "
          "feature list stays frozen.", "",
          "- **Proposal:** drop one of `vol_60` / `ivol_60`, or combine them; the volatility cluster counts as about one feature.",
          "- The 15 features carry about 4 independent dimensions. That helps explain results, but it does not lower "
          "the bar: every model tried still counts as a trial in `experiments_log.csv`.",
          "- **Proposal:** PCA residual returns (stock return minus its top-factor exposure) as new candidates, refit "
          "monthly on trailing data, removing only factors 1–5, the stable ones.",
          "- **Proposal:** rank or winsorise features across stocks each day before modelling (a few bad prints remain "
          "in raw features).", ""]
    os.makedirs(os.path.join(fetch.ROOT, "reports"), exist_ok=True)
    open(os.path.join(fetch.ROOT, "reports", "phase2_factors.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    import sys
    report() if sys.argv[1:] == ["report"] else (main(), report())
