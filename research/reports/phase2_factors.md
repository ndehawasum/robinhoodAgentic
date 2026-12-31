# Phase 2 report: features, correlations, factors

Development period 2023-01-01 → 2026-09-30. Nothing here uses the 10-day target except the
coverage counts in section 1. No statistic is dated in 2022 or holdout A (checked in code).

## 1. Exit checks

| # | Check | Result |
|---|---|---|
| 1 | Unit tests for features, target, PCA statistics | PASS: 59 passed in 2.21s |
| 2 | Truncation test, real data (20 entities × 20 dates, 359 rows) | PASS: max relative difference 3.8e-08, 0 NaN mismatches |
| 3 | Every feature covers ≥ 80% of universe stock-days, every year | PASS: lowest 98.8% (mom_12_1) |
| 4 | Target coverage | 98.91% of stock-days have a target; missing outside the last 10 sessions 0.02%; stopped trading inside the window 0.13% of targets |
| 5 | PCA factor counts and stability, every month | 45 months, see sections 3–4 |
| 6 | No output dated in 2022 or holdout A | PASS (assert in code) |
| 7 | This report, and your sign-off | signed off by the user 2026-12-30 |

## 2. How the features relate

Mean daily cross-sectional rank correlation, 2023-01 → 2026-09 (universe stocks only).

| feature | mom_12_1 | rev_21 | rev_5 | vol_20 | vol_60 | beta_252 | ivol_60 | max_21 | skew_60 | amihud_21 | log_adv_20 | vol_surge | hi_52w | overnight_21 | intraday_21 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| mom_12_1 | 1.00 | 0.01 | 0.02 | 0.03 | 0.02 | 0.10 | 0.00 | 0.00 | 0.09 | -0.06 | 0.07 | 0.04 | 0.52 | 0.06 | -0.02 |
| rev_21 | 0.01 | 1.00 | 0.43 | -0.03 | -0.00 | 0.03 | -0.01 | 0.28 | 0.25 | -0.04 | 0.06 | 0.17 | 0.45 | 0.47 | 0.78 |
| rev_5 | 0.02 | 0.43 | 1.00 | -0.01 | -0.00 | 0.01 | -0.01 | 0.12 | 0.07 | -0.02 | 0.02 | 0.08 | 0.26 | 0.20 | 0.36 |
| vol_20 | 0.03 | -0.03 | -0.01 | 1.00 | 0.86 | 0.61 | 0.83 | 0.82 | 0.03 | 0.44 | -0.02 | 0.05 | -0.43 | 0.04 | -0.05 |
| vol_60 | 0.02 | -0.00 | -0.00 | 0.86 | 1.00 | 0.68 | 0.97 | 0.73 | 0.06 | 0.45 | -0.08 | -0.09 | -0.45 | 0.05 | -0.02 |
| beta_252 | 0.10 | 0.03 | 0.01 | 0.61 | 0.68 | 1.00 | 0.55 | 0.53 | 0.09 | 0.28 | 0.00 | -0.04 | -0.25 | 0.07 | -0.01 |
| ivol_60 | 0.00 | -0.01 | -0.01 | 0.83 | 0.97 | 0.55 | 1.00 | 0.70 | 0.05 | 0.45 | -0.09 | -0.09 | -0.46 | 0.04 | -0.03 |
| max_21 | 0.00 | 0.28 | 0.12 | 0.82 | 0.73 | 0.53 | 0.70 | 1.00 | 0.23 | 0.37 | -0.01 | 0.06 | -0.23 | 0.23 | 0.18 |
| skew_60 | 0.09 | 0.25 | 0.07 | 0.03 | 0.06 | 0.09 | 0.05 | 0.23 | 1.00 | 0.04 | -0.02 | 0.04 | 0.23 | 0.21 | 0.13 |
| amihud_21 | -0.06 | -0.04 | -0.02 | 0.44 | 0.45 | 0.28 | 0.45 | 0.37 | 0.04 | 1.00 | -0.86 | -0.09 | -0.28 | 0.01 | -0.05 |
| log_adv_20 | 0.07 | 0.06 | 0.02 | -0.02 | -0.08 | 0.00 | -0.09 | -0.01 | -0.02 | -0.86 | 1.00 | 0.15 | 0.09 | 0.03 | 0.05 |
| vol_surge | 0.04 | 0.17 | 0.08 | 0.05 | -0.09 | -0.04 | -0.09 | 0.06 | 0.04 | -0.09 | 0.15 | 1.00 | 0.18 | 0.10 | 0.14 |
| hi_52w | 0.52 | 0.45 | 0.26 | -0.43 | -0.45 | -0.25 | -0.46 | -0.23 | 0.23 | -0.28 | 0.09 | 0.18 | 1.00 | 0.21 | 0.36 |
| overnight_21 | 0.06 | 0.47 | 0.20 | 0.04 | 0.05 | 0.07 | 0.04 | 0.23 | 0.21 | 0.01 | 0.03 | 0.10 | 0.21 | 1.00 | -0.07 |
| intraday_21 | -0.02 | 0.78 | 0.36 | -0.05 | -0.02 | -0.01 | -0.03 | 0.18 | 0.13 | -0.05 | 0.05 | 0.14 | 0.36 | -0.07 | 1.00 |

**Clusters:**
- **Volatility:** `vol_20`, `vol_60`, `ivol_60`, `max_21`, and partly `beta_252`. `ivol_60` and `vol_60` correlate 0.97, so they are close to the same measure for these stocks.
- **Liquidity / size:** `amihud_21` and `log_adv_20` (-0.86).
- **Recent return:** `rev_21`, `intraday_21` (0.78), `overnight_21`, `rev_5`.
- **Trend:** `mom_12_1` and `hi_52w` (0.52). `hi_52w` also leans on recent return and low volatility.
- `skew_60` and `vol_surge` are mostly on their own.

Biggest year-to-year swings in a pairwise correlation (max − min across 2023–2026):

- `mom_12_1` vs `beta_252`: 0.38
- `mom_12_1` vs `vol_60`: 0.34
- `mom_12_1` vs `vol_20`: 0.31
- `mom_12_1` vs `max_21`: 0.30
- `mom_12_1` vs `ivol_60`: 0.27

**Feature PCA** (ranked features on each month's last session, null: each column shuffled):
the 15 features hold a median of **4 independent dimensions** (range 3–5). The first eigenvalue averages 4.9 of 15. Month-to-month subspace overlap (mean cosine) 0.89, lowest 0.70.

## 3. Return PCA: how many real factors

Daily returns of each month's universe over the trailing 252 sessions, winsorised across stocks each day
and standardised per stock, so the eigenvalues are those of a correlation matrix (≈990 stocks × 252 days).

| year | stocks | market_share | top5_share | plain_null | residual_null | mp_scaled |
|---|---|---|---|---|---|---|
| 2023 | 994.42 | 0.38 | 0.52 | 10.00 | 31.00 | 34.00 |
| 2024 | 990.17 | 0.24 | 0.38 | 12.00 | 33.00 | 35.00 |
| 2025 | 988.50 | 0.27 | 0.43 | 11.00 | 32.00 | 36.00 |
| 2026 | 986.89 | 0.23 | 0.41 | 13.00 | 35.00 | 38.00 |

The 2023 rows are fitted on trailing windows that are mostly 2022 (holdout B, allowed as warm-up only), so "2023" here largely describes 2022's market.

- **The market factor** explains 16%–43% of daily variance: highest in early 2023, back up for the 12 months after the April 2025 sell-off, lowest in mid-2026.
- **How many factors** (market included; columns above) depends on the noise threshold:
  - **Plain shuffle null** (each stock's days shuffled, nothing removed): median 11. This threshold (≈ 9.0) is the noise edge *before* the factors take their share of variance, so it is too high: a **lower bound**. It matches the plain Marchenko–Pastur edge to within 1%, so fat tails barely move it.
  - **Residual shuffle null** (remove those factors, shuffle what's left): median 32 (threshold ≈ 4.6). This is the fair noise edge once the factors are out, and it keeps each stock's own noise level. On simulated data it finds a planted 3-factor model exactly in 18 of 20 runs (one extra in 2) and calls pure noise a factor 1 time in 20.
  - **Marchenko–Pastur scaled by the noise share** (Laloux et al.): median 35, close to the residual count.
  - So there are roughly **10–14 strong factors and about 30–35 detectable ones** in total. Most of the extra ones are small, likely industry groups, each explaining about 1% of variance or less.
- An earlier version of this report said 11 factors because of fat tails. That was wrong: it compared a market-adjusted MP edge with an unadjusted shuffle null (see PHASE2_PLAN.md change log). The first counts are kept in `data/phase2/pca_counts_v1_unscaled_null.parquet`.
- The top 5 factors together explain 44% of variance on average.

## 4. Are the factors stable?

Mean cosine of the principal angles between the top-k factor subspaces (1 = same subspace; the random column is what two unrelated subspaces would give).

**Consecutive months** (windows share ~230 of 252 days, so this is partly built in):

| k | mean_cos | min_cos | random_mean_cos |
|---|---|---|---|
| 5 | 0.97 | 0.90 | 0.07 |
| all detected (~32) | 0.90 | 0.14 | 0.19 |

**12 months apart** (windows share no days; the honest test):

| k | mean_cos | min_cos | random_mean_cos |
|---|---|---|---|
| 5 | 0.77 | 0.42 | 0.08 |
| 10 | 0.69 | 0.13 | 0.11 |

- The top 5 factors are clearly persistent: overlap 0.77 a year apart vs 0.08 by chance.
- But the weakest of the five directions averages a cosine of only 0.42: part of the top-5 set is replaced within a year. Factors 6–10 drift much more (weakest 0.13).  So PCA must be **refit inside each walk-forward window** in Phase 3, and only the first few factors should be treated as stable.

## 5. What the top factors are

Mean absolute correlation of each factor's daily returns with the ETFs, and of its loadings with features (signs dropped, since eigenvector signs are arbitrary).

| measure | F1 | F2 | F3 | F4 | F5 |
|---|---|---|---|---|---|
| eig_share | 0.28 | 0.06 | 0.04 | 0.03 | 0.02 |
| etf_IWM | 0.95 | 0.05 | 0.06 | 0.07 | 0.05 |
| etf_QQQ | 0.79 | 0.37 | 0.12 | 0.13 | 0.10 |
| etf_SPY | 0.90 | 0.15 | 0.10 | 0.11 | 0.08 |
| etf_XLB | 0.86 | 0.18 | 0.08 | 0.11 | 0.07 |
| etf_XLC | 0.72 | 0.20 | 0.10 | 0.09 | 0.09 |
| etf_XLE | 0.51 | 0.26 | 0.35 | 0.30 | 0.30 |
| etf_XLF | 0.84 | 0.20 | 0.16 | 0.20 | 0.08 |
| etf_XLI | 0.92 | 0.09 | 0.08 | 0.10 | 0.07 |
| etf_XLK | 0.75 | 0.41 | 0.12 | 0.14 | 0.10 |
| etf_XLP | 0.47 | 0.52 | 0.30 | 0.11 | 0.12 |
| etf_XLRE | 0.71 | 0.33 | 0.24 | 0.14 | 0.13 |
| etf_XLU | 0.49 | 0.41 | 0.38 | 0.15 | 0.21 |
| etf_XLV | 0.62 | 0.33 | 0.24 | 0.16 | 0.13 |
| etf_XLY | 0.82 | 0.20 | 0.08 | 0.06 | 0.07 |
| feat_beta_252 | 0.59 | 0.77 | 0.23 | 0.17 | 0.09 |
| feat_vol_60 | 0.10 | 0.59 | 0.26 | 0.20 | 0.13 |
| feat_log_adv_20 | 0.08 | 0.10 | 0.11 | 0.11 | 0.11 |
| feat_mom_12_1 | 0.12 | 0.30 | 0.25 | 0.23 | 0.17 |
| feat_ivol_60 | 0.12 | 0.48 | 0.26 | 0.23 | 0.14 |

- **F1 = the market.** Closest to IWM (0.95): an equal-weighted factor looks more like the Russell 2000 than the S&P 500.
- **F2 = high beta / tech vs defensives.** Loadings track `beta_252` (0.77) and `vol_60` (0.59); returns track XLP, XLK, XLU and QQQ.
- **F3–F5 = sectors**, mainly energy, utilities and staples, and they rotate (section 4).
- Size (`log_adv_20`) barely lines up with any of the top 5 within this top-1,000 universe.

## 6. Straddle expected move (2024+, weekly sample)

Mean daily rank correlation with realised volatility features:

| measure | all | interp | single |
|---|---|---|---|
| stock_days | 93,143 | 52,364 | 40,779 |
| rho_vol_20 | 0.778 | 0.794 | 0.748 |
| rho_vol_60 | 0.856 | 0.871 | 0.829 |
| rho_ivol_60 | 0.827 | 0.845 | 0.796 |
| rho_max_21 | 0.663 | 0.683 | 0.625 |
| rho_log_adv_20 | -0.137 | -0.172 | -0.148 |

- The straddle move is mostly a volatility measure: 0.86 with 60-day realised volatility. What matters for Phase 5 is the part it adds *beyond* realised volatility.
- The single-strike fallback rows behave like the interpolated rows, slightly noisier.

## 7. What this means for Phase 3

These are **proposals for the Phase 3 plan**, which you approve before any model is run. The Phase 2 feature list stays frozen.

- **Proposal:** drop one of `vol_60` / `ivol_60`, or combine them; the volatility cluster counts as about one feature.
- The 15 features carry about 4 independent dimensions. That helps explain results, but it does not lower the bar: every model tried still counts as a trial in `experiments_log.csv`.
- **Proposal:** PCA residual returns (stock return minus its top-factor exposure) as new candidates, refit monthly on trailing data, removing only factors 1–5, the stable ones.
- **Proposal:** rank or winsorise features across stocks each day before modelling (a few bad prints remain in raw features).

