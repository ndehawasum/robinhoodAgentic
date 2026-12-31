# Phase 3 report: walk-forward models of the 10-day move

Test period 2024-01-02 → 2026-09-16, 68 non-overlapping 10-day windows (every 10th test session from the first). Models refit monthly on an expanding window, purged so no training target closes inside the test month. Rules from PHASE0_SPEC.md §4 as filled in by PHASE3_PLAN.md.

## 1. Result

**No model passes.** Neither model has a positive mean IC, and both do worse than plain 12-1 momentum.

| | Mean IC | t | Spread after 0.40% (per 10 days) | Sharpe per window | Deflated Sharpe | Spread > 0: halves | years |
|---|---|---|---|---|---|---|---|
| B1 momentum | +0.0233 | +1.06 | +0.35% | +0.078 | 0.313 | 4/6 | 3/3 |
| B2 reversal | -0.0006 | -0.03 | -0.63% | -0.187 | 0.003 | 0/6 | 0/3 |
| M1 equal-weight composite | -0.0027 | -0.13 | -0.37% | -0.090 | 0.032 | 2/6 | 1/3 |
| M2 ridge | -0.0070 | -0.42 | -0.42% | -0.140 | 0.014 | 2/6 | 0/3 |

B3 random scores (200 draws): mean IC -0.0003, 95th percentile +0.0066.

## 2. Pass rules

| Rule | M1 | M2 |
|---|---|---|
| 1. mean IC > 0, t ≥ 3 | FAIL | FAIL |
| 2. spread > 0 in ≥ 5 of 6 halves and every year | FAIL | FAIL |
| 3. beats B1, B2 and random 95th pct | FAIL | FAIL |
| 4. deflated Sharpe > 0.5 | FAIL | FAIL |

- Paired t of the IC difference vs momentum: M1 -1.12, M2 -2.04; vs reversal: M1 -0.07, M2 -0.26.
- Deflated Sharpe inputs: 5 trials (the Phase 3 rows in experiments_log.csv, baselines included), variance of trial Sharpe ratios 0.0133 across B1, B2, M1 and M2, so the luck benchmark SR0 is 0.137 per window. B3 is left out of the variance: its mean Sharpe (-0.494) is only the cost charged on a zero-mean spread. M1 and M2 have negative Sharpe ratios, so no choice of inputs changes the verdict.

## 3. By half-year

Mean IC:

| | 2024 H1 | 2024 H2 | 2025 H1 | 2025 H2 | 2026 H1 | 2026 H2 |
|---|---|---|---|---|---|---|
| B1 momentum | +0.070 | +0.029 | -0.027 | +0.028 | +0.041 | -0.049 |
| B2 reversal | -0.033 | +0.013 | +0.012 | +0.020 | -0.006 | -0.022 |
| M1 equal-weight composite | -0.010 | -0.030 | -0.019 | +0.040 | -0.006 | +0.024 |
| M2 ridge | +0.008 | +0.014 | -0.059 | +0.005 | +0.010 | -0.050 |

Spread after costs (mean per 10-day window):

| | 2024 H1 | 2024 H2 | 2025 H1 | 2025 H2 | 2026 H1 | 2026 H2 |
|---|---|---|---|---|---|---|
| B1 momentum | +1.01% | +0.11% | -0.54% | +1.04% | +1.14% | -2.26% |
| B2 reversal | -0.55% | -0.58% | -0.13% | -0.38% | -1.40% | -1.03% |
| M1 equal-weight composite | -0.39% | -1.58% | -1.18% | +1.04% | +0.23% | -0.31% |
| M2 ridge | +0.01% | -0.20% | -1.63% | -0.17% | +0.21% | -1.38% |

"2026 H2" is July–September only (counted as a half, per the plan).

## 4. Robustness: the other 9 window offsets (not used for pass/fail)

t-statistic of mean IC for each starting offset 0–9:

- B1 momentum: +1.06, +1.18, +0.70, +1.41, +1.16, +1.28, +1.24, +1.16, +1.54, +1.12
- B2 reversal: -0.03, +0.64, +0.54, +0.60, +0.52, +0.07, +0.08, +0.03, +0.05, -0.02
- M1 equal-weight composite: -0.13, +0.01, -0.06, -0.13, +0.08, +0.19, +0.51, -0.36, +0.40, +0.22
- M2 ridge: -0.42, -0.01, -0.21, +0.14, +0.11, +0.44, +0.43, +0.28, +0.70, +0.07

No offset brings either model anywhere near t = 3, so the result doesn't depend on which windows were picked. Momentum is positive on every offset but never above t = 1.6.

## 5. What the models learned

Share of the 33 monthly fits in which each feature got a positive sign in M1 (from its training-window IC):

- `mom_12_1`: 97%
- `rev_21`: 55%
- `rev_5`: 9%
- `vol_20`: 61%
- `vol_60`: 52%
- `beta_252`: 94%
- `max_21`: 61%
- `skew_60`: 0%
- `amihud_21`: 0%
- `log_adv_20`: 100%
- `vol_surge`: 100%
- `hi_52w`: 91%
- `overnight_21`: 24%
- `intraday_21`: 88%

M2's ridge penalty choices: 0.1 ×15, 1000 ×12, 10 ×3, 1 ×2, 100 ×1. The choice jumps between the smallest and largest values. That's a weakness of the planned grid, not a finding: with 240,000–906,000 training rows of ranked features (variance 1/12), X'X is about 20,000–75,000 per feature, so even a penalty of 1,000 barely shrinks the weights, and every penalty gives almost the same model. M2 is close to plain least squares.

Ridge weights, first and last fit:

| feature | 2024-01-01 | 2026-09-01 |
|---|---|---|
| `mom_12_1` | +0.0385 | +0.0095 |
| `rev_21` | +0.0086 | -0.0257 |
| `rev_5` | +0.0106 | -0.0093 |
| `vol_20` | +0.0425 | +0.0070 |
| `vol_60` | -0.0467 | +0.0006 |
| `beta_252` | +0.0725 | +0.0234 |
| `max_21` | +0.0013 | +0.0042 |
| `skew_60` | -0.0035 | -0.0058 |
| `amihud_21` | -0.0847 | -0.0540 |
| `log_adv_20` | -0.0546 | -0.0324 |
| `vol_surge` | +0.0156 | +0.0095 |
| `hi_52w` | -0.0631 | +0.0020 |
| `overnight_21` | +0.0155 | -0.0002 |
| `intraday_21` | +0.0132 | +0.0315 |

Some signs are steady across fits (`log_adv_20`, `vol_surge`, `skew_60`, `amihud_21`, `mom_12_1`), but steady signs in training didn't turn into a positive IC the next month: what had worked over the past year didn't keep working.

## 6. Secondary targets (reported, not used to choose anything)

| | IC on `excess_ret_10d` (t) | IC on `abs_move_10d` (t) |
|---|---|---|
| M1 equal-weight composite | -0.0028 (-0.13) | +0.0125 (+0.45) |
| M2 ridge | -0.0070 (-0.42) | +0.0272 (+1.90) |

`abs_move_10d` is the size of the move, not its direction; the models were not trained for it, and a weak positive value is expected because they lean on volatility-related features.

## 7. What this means

- **Signing off this report signs off a fail.** By PHASE0_SPEC.md, nothing goes to trading on these features.
- **It is not proof that no signal exists.** With 68 windows, passing needed a mean IC of at least 0.36 times its standard deviation. A small real signal could be missed. What the test shows is that there is **no evidence of a tradable signal at the Phase 0 bar**, and the models' mean IC is below zero.
- **Momentum is not a fallback.** Its t is 1.06, its spread lost 2.26% per window in 2026 H2, and it barely clears 0.40% stock costs. Debit-spread costs are several times that. None of this supports a live trade.
- **Every follow-up is a new trial:** a different ridge grid, a nonlinear model, PCA residual returns, another horizon. Each needs a plan change approved first, and each raises the deflated-Sharpe bar for all of them.
- **Phase 4 is defined as an improvement on the Phase 3 IC.** With a base near zero, whether to run it as written is a decision for the user.
- Per-feature ICs on the test period are deliberately **not** reported: picking features by how they did in 2024–2026 would spend the test data and contaminate every follow-up.

## 8. Exit checks

| # | Check | Result |
|---|---|---|
| 1 | Unit tests (purge, IC, spread, ridge, deflated Sharpe, random seed) | 9 passed in 0.99s |
| 2 | Leak check: target shuffled inside each test month, M2 IC | -0.0071 (t -1.68): about zero, PASS |
| 2b | Purge on real data: latest training exit < test start, all 33 months | PASS |
| 3 | Every model logged in experiments_log.csv before it ran | PASS (rows written before the run) |
| 4 | No output dated in 2022 or holdout A | PASS (assert in code) |
| 5 | This report, and your sign-off | open |

