# Phase 3: Walk-forward models of the 10-day move

**Status: APPROVED by the user 2026-12-30** ("go ahead"), with the defaults in section 9 as written. **Signed off by the user 2026-12-31.** Nothing was run before approval.
PHASE0_SPEC.md §4 (the test method and pass rules) is frozen; this plan only fills
in the details §4 leaves open. Changes after approval get a dated note at the bottom.

**Goal:** find out whether the 14 price and volume features rank stocks by their next 10-day return
well enough to pass the Phase 0 rules. A clear "no" is a valid result.

## 1. Data

- `data/features_daily.parquet` (Phase 2), universe stock-days only, 2023-01-03 → 2026-09-30.
- **Target:** `target_ret_10d` (entry at the open of T+1, exit at the close of T+10). Rows where the
  stock stopped trading (`target_delisted`) stay in, for training and testing; dropping them would
  bring back survivorship bias.
- **Expected gap:** 2026 target coverage is 94.6%, because entries in the last 10 sessions of
  September exit inside locked holdout A and are NaN by design. That isn't a bug to fix. The last test
  date with a target is 2026-09-16.
- **Features (14):** the Phase 2 list without `ivol_60` (decided 2026-12-30). `em_straddle` is not
  used: it covers 67% of stock-days and leans toward survivors. It comes back in Phase 5 for options.
- **Secondary targets** (`excess_ret_10d`, `abs_move_10d`) are reported for the final models only and
  are never used to choose anything.

## 2. Walk-forward setup

- **Expanding window, refit monthly.** To predict month M+1, train on every row whose **exit date is
  before the first session of M+1**. This purge matters: rows from the last 10 sessions of month M
  have targets that end inside M+1, and training on them would leak the test month. A test checks it.
- **First test month: 2024-01.** The first model trains on 2023 only (about 240 sessions, all with
  full 12-month momentum thanks to the 2022 warm-up). Starting earlier gives too little training data;
  starting later leaves too few test windows.
- **Test period:** 2024-01-02 → 2026-09-16, 679 sessions.
- **Everything is fit inside the training window:** ranks, model weights, the ridge penalty, the
  feature signs. Nothing is fit on test data.

## 3. Preparation (same for every model)

- **Features:** each day, rank each feature across universe stocks and scale to −0.5…+0.5. This
  removes the last bad prints and makes features comparable (Phase 2 proposal). A missing feature is
  set to 0, the middle rank.
- **Training target:** each day, the cross-sectional rank of `target_ret_10d`, scaled the same way.
  The pass metric is a rank correlation, so the model learns ranks, not raw returns, and a few huge
  moves can't dominate the fit.

## 4. Models (closed list)

Each gets one row in `experiments_log.csv`, written **before** it runs. Every row counts as a trial
for the deflated Sharpe ratio.

| ID | Model | Why |
|---|---|---|
| P3-B1 | **Momentum baseline:** score = `mom_12_1` | Phase 0 baseline |
| P3-B2 | **Reversal baseline:** score = −`rev_21` | Phase 0 baseline (low past month return → buy) |
| P3-B3 | **Random baseline:** random scores, 200 draws, seed 20261230 | Phase 0 baseline; shows what luck alone gives |
| P3-M1 | **Signed equal-weight composite:** each feature's sign is set by its mean training-window IC; score = the average of the signed ranks | The simplest real model; hard to overfit |
| P3-M2 | **Ridge regression** on the 14 ranked features; penalty picked from {0.1, 1, 10, 100, 1000} on the last 6 months of each training window (purged the same way) | Learns weights; still linear and stable |

Not included, to keep the trial count low:
- **Nonlinear models** (e.g. gradient-boosted trees) need a new package (LightGBM), and their extra
  settings add hidden trials. They are worth adding only if M1 or M2 shows something.
- **PCA residual returns** (Phase 2 proposal) would be new features, so they need a dated change to
  the frozen Phase 2 list and count as extra trials. They're deferred unless a base model passes.

The code uses numpy and pandas only. Ridge has a closed form, and the normal CDF for the deflated
Sharpe comes from Python's `statistics.NormalDist`.

## 5. How each model is scored

- **IC:** on each test date, the Spearman rank correlation between the scores and the realised
  `target_ret_10d` across universe stocks.
- **Pass/fail series:** every 10th test session starting 2024-01-02, giving **68 non-overlapping
  windows**. Only this series decides pass or fail. The other 9 offsets are reported as a robustness
  check only.
- **What t ≥ 3 means here:** with 68 windows, the mean IC must be at least **0.36 times its standard
  deviation**. Published price-based signals usually come in well under that, so it's a high bar.
- **Top-minus-bottom spread:** each test window, the equal-weighted 10-day return of the top fifth by
  score minus the bottom fifth. Costs: 20 bp round trip **on each side**, so 0.40% is subtracted per
  window. That assumes the whole portfolio is replaced every window, which is the conservative case.

## 6. Pass rules (Phase 0 §4, with the open details filled in)

A model passes only if all four hold:

1. Mean IC > 0 with **t ≥ 3.0** on the 68-window series.
2. The spread after costs is positive:
   - in **at least 5 of the 6 half-years** (2024 H1, 2024 H2, 2025 H1, 2025 H2, 2026 H1, and 2026 Jul–Sep
     counted as one half; 75% of 6 rounds up to 5), **and**
   - in **every calendar year**: 2024, 2025 and 2026 (Jan–Sep counts as the year).
3. Its mean IC is higher than each of B1 and B2 on the same windows, and higher than the 95th
   percentile of the 200 random draws' mean ICs. The paired t-statistic of the difference with B1 and
   B2 is also reported.
4. **Deflated Sharpe ratio positive** (Bailey & López de Prado 2014). This is read as: the Sharpe
   beats the best Sharpe you'd expect from that many trials by luck alone, i.e. DSR > 0.5. (The
   stricter, common reading is DSR ≥ 0.95; see open question 2.)
   - The numbers going in:
     - Sharpe = mean / standard deviation of the 68 per-window spreads after costs, not annualised.
     - Trial count = every predictive row in `experiments_log.csv` (rows with `passed = n/a`
       excluded), including baselines.
     - The spread of Sharpe ratios across trials is the observed variance over the Phase 3 trials.

The baselines are scored the same way, but they are reference points and don't "pass" anything.

## 7. What gets reported

`reports/phase3_models.md`:
- For each model, the mean IC, its t-statistic, IC by half-year, and the spread after costs by
  half-year and year.
- The 9 other offsets.
- The deflated Sharpe.
- For the final models only: IC on `excess_ret_10d` and on `abs_move_10d`.
- For M1 and M2, the feature signs and weights over time, to show which features drive the score and
  whether they're stable.
- A pass/fail table against section 6.

## 8. Exit checks

1. **Unit tests:**
   - the purge: no training row exits on or after the first test session;
   - IC and spread code on hand-built data;
   - ridge against a direct solve;
   - the deflated Sharpe against a worked example;
   - the random baseline is reproducible from its seed.
2. **Leak check on real data.** Shuffle the target inside each test month, and the IC must fall to
   about zero. That's a code check, not a trial.
3. Every model row is logged in `experiments_log.csv` before it runs.
4. No output is dated in 2022 or holdout A.
5. The report, and the user's sign-off.

## 9. Open questions for the user

1. **"Beats random"** (rule 3): this plan reads it as "above the 95th percentile of 200 random draws".
   Phase 0 doesn't say how to compare against random.
2. **Deflated Sharpe threshold** (rule 4): Phase 0 says "positive". This plan reads that as DSR > 0.5.
   DSR ≥ 0.95 is stricter and more common in the literature.
3. **Costs:** 20 bp round trip on each side of the long-short spread (0.40% per window), assuming full
   turnover. Phase 0 says "20 bp round-trip costs" without saying per side.

**If no model passes,** Phase 4 (charts) can still be tested as an addition, but nothing goes to
trading on these features. The holdout stays locked either way until Phase 5.

## Change log

- **2026-12-30, before any model ran: purge applied to whole dates (stricter, no rule changed).**
  Section 2 says "every row whose exit date is before the first session of M+1". The code trains on
  whole dates T with T + 10 sessions before the test month instead. The training target is ranked
  across stocks each day, so one stock's rank depends on every other stock's return that day.
  Keeping a stock that stopped trading early, from a date whose other stocks exit inside the test
  month, would leak through that rank. This drops a few such rows; it can't add any.
- **2026-12-30, after the run (verdict unchanged): two fixes to the deflated-Sharpe inputs.**
  1. The code counted the two Phase 1 rows (a code check and a coverage check) as trials. Section 6
     says *predictive* rows, so the count is now the 5 Phase 3 rows.
  2. The random baseline is left out of the variance of trial Sharpe ratios. Its mean Sharpe is
     only the 0.40% cost charged on a zero-mean spread, so it inflated the luck benchmark.
  Both models have negative Sharpe ratios, so neither fix can change the result. They matter for
  later phases that reuse this code.
