# Phase 2: Features, correlations, factor analysis

**Status: APPROVED by the user 2026-12-29** (section 5 decided the same day). **Signed off by the user 2026-12-30.** Like Phase 0, this is written before any results.
Features are fixed here. Adding one later gets a dated note at the bottom.

**Goal:** build a clean, leak-free set of price and volume features and the 10-day target. Then
learn how features and returns are structured (how many real factors there are, what they look
like, how stable they are), **without looking at whether anything predicts the target.** That
question is Phase 3, where every look counts against the t ≥ 3 bar.

News and the economic calendar are parked (README). Only price, volume and the straddle expected
move are used.

## 1. Target (built, not studied)

`target_ret_10d = close[T+10] / open[T+1] × Π div_factor[T+2..T+10] − 1`, as in PHASE0_SPEC.md.

- **Stock stops trading inside the window:** the exit is its last close, with the dividend factors
  up to that bar, and `target_delisted = True`. Dropping these rows would bring back survivorship
  bias, because the stocks that collapsed are the ones that vanish.
- **Gap inside the window** (the entity trades again later, but a session is missing): NaN.
- **Untrusted return inside the window** (`ret_valid` False because of a data error label): NaN.
  Targets may use future-looking cleaning flags. Features may not.
- `holdout.assert_unlocked` on the exit date. `excess_ret_10d` uses SPY total return over the same
  window.

## 2. Features (fixed list)

All are known at the **close of T**. They're built from `ret_1d` and prices **without** `ret_valid`
or `move_label`, because those flags look up to 3 sessions ahead. A truncation test enforces this:
features computed on the full panel must equal features computed on the panel cut at T.

| # | Name | Formula (trailing sessions) | Source |
|---|---|---|---|
| 1 | `mom_12_1` | return T−252 → T−21 | Jegadeesh & Titman 1993 (baseline) |
| 2 | `rev_21` | return T−21 → T | Jegadeesh 1990 (baseline) |
| 3 | `rev_5` | return T−5 → T | short-term reversal |
| 4 | `vol_20` | st. dev. of daily returns, 20 | low-volatility anomaly |
| 5 | `vol_60` | same, 60 | |
| 6 | `beta_252` | slope of returns on SPY, 252 | Frazzini & Pedersen 2014 |
| 7 | `ivol_60` | st. dev. of residual after SPY, 60 | Ang et al. 2006 |
| 8 | `max_21` | largest daily return, 21 | Bali, Cakici & Whitelaw 2011 |
| 9 | `skew_60` | skewness of daily returns, 60 | |
| 10 | `amihud_21` | mean of \|ret\| / dollar volume, 21 (log) | Amihud 2002 |
| 11 | `log_adv_20` | log mean dollar volume, 20 (size proxy; no market cap in the data) | |
| 12 | `vol_surge` | mean dollar volume 5 / 60 (log) | abnormal attention |
| 13 | `hi_52w` | close / highest close, 252 | George & Hwang 2004 |
| 14 | `overnight_21` | sum of close→open returns, 21 | Lou, Polk & Skouras 2019 |
| 15 | `intraday_21` | sum of open→close returns, 21 | same |
| 16 | `em_straddle` | straddle expected move (weekly, 2024+, with `em_method`) | Phase 1 |

Rules: a feature needs at least 80% of its window present, otherwise NaN. Returns with gaps over 5
sessions are already empty in `ret_1d`. 2022 is used only to fill trailing windows. No statistic or
report row is dated in 2022 or in holdout A.

`em_straddle` covers 67% of stock-days and leans toward survivors (no contracts for delisted names),
so it is kept **out of the main PCA** and studied only on the 2024+ subsample, split by `em_method`.

## 3. Analyses (none use the target)

1. **Coverage and distributions.** Share of universe stock-days each feature covers, by year;
   percentiles; extreme values traced back to their source rows.
2. **Feature correlations.** Average daily cross-sectional Spearman correlation between features,
   plus how much it moves from year to year. This flags features that measure the same thing
   (e.g. `vol_20` and `ivol_60`).
3. **Return PCA.** Daily returns of universe stocks over trailing 252-session windows, refit monthly.
   Standardise each stock's returns first.
   - **How many real factors:** eigenvalues above the Marchenko–Pastur edge (after removing the
     market eigenvalue), checked against a null that shuffles each stock's returns in time
     separately. That null keeps fat tails, which MP doesn't.
   - **Stability:** principal angles between the top-k subspaces of consecutive months (signs
     and order of single eigenvectors aren't stable, so they aren't compared one by one).
   - **What the factors are:** correlation of factor returns with SPY, QQQ, IWM and the 11 sector
     ETFs, and of loadings with the features above (beta, volatility, size).
4. **Feature factor analysis.** PCA of the standardised feature cross-section each month: how many
   independent dimensions the 15 features really have, and whether that's stable.

## 4. Exit checks

1. Unit tests for every feature and the target, including stops-trading and gap cases.
2. The truncation test passes for every feature on real data (20 random entities × 20 dates).
3. Every feature covers ≥ 80% of universe stock-days in the dev period (except `em_straddle`
   and `mom_12_1` in early 2023, which are reported instead).
4. Target: share of rows with `target_delisted`, and NaN share by cause, reported.
5. PCA: factor count from MP and from the shuffle null, each month, and the stability series.
6. No output is dated in 2022 or holdout A (a check in the report code).
7. The report `reports/phase2_factors.md`, and your sign-off.

## 5. Two changes to PHASE0_SPEC.md (approved by the user 2026-12-29: rule 1 dropped, sub-study 2 suspended)

1. **"From 2024, a stock must also have listed options."** Recommend **dropping** this rule. Alpaca
   returns no contracts for delisted stocks, so the filter would remove exactly the stocks that
   later died, which brings back survivorship bias. Almost every top-1,000 stock has options anyway.
2. **"S1 news-and-gap names reported separately in every phase."** S1 needs news, which is parked.
   Recommend **suspending** it until news comes back.

## Change log

- **2026-12-29, method correction (no feature or check changed).** Section 3.3 said the shuffle null
  "keeps fat tails, which MP doesn't". On the real data, the plain shuffle threshold matches the plain
  MP edge to within 1%, so tails barely matter. The first run also compared a market-adjusted MP edge
  with an unadjusted shuffle null, giving 11 factors for the wrong reason. Added a **residual shuffle
  null** (remove the factors above the plain null, then shuffle the rest), tested on simulated data,
  and report all three counts. First-run numbers are kept in `data/phase2/pca_counts_v1_unscaled_null.parquet`.
- **Trial counting:** rows in `experiments_log.csv` with `passed = n/a` are descriptive, not
  predictive trials, and are excluded from the Phase 3 deflated-Sharpe trial count.
- **2026-12-30, decision for Phase 3 (approved by the user).** Drop `ivol_60` and keep `vol_60`. They
  correlate 0.97, and `vol_60` tracks the straddle move (ρ 0.856 vs 0.827) and F2 loadings (0.59 vs
  0.48) more closely. Decided on redundancy, without the target, so it is not a trial. `ivol_60` stays
  in `features_daily.parquet` so Phase 2 reproduces; Phase 3 uses 14 features.
