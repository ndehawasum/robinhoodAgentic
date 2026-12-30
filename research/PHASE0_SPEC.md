# Phase 0: The question and the pass rules

**Status: APPROVED 2026-12-28.** This
file is frozen. Any later change gets a dated note at the bottom saying what changed and why,
before new results are run.

---

## 1. What we're predicting

**Primary target:** the stock's return over the next 10 trading days (about 2 weeks, matching your
debit spreads), measured the way you'd actually trade it:

- Signal computed from data available at the **close of day T**.
- Entry at the **open of T+1**.
- Exit at the **close of T+10**.
- `target_ret_10d = close[T+10] / open[T+1] - 1`

**Secondary targets** (reported, not used to pick models):
- `excess_ret_10d`: the same return minus SPY's over the same window. This separates "the stock"
  from "the market".
- `abs_move_10d`: |close[T+10] / close[T] − 1|, the size of the move in either direction.

**Options link (2024 onward only):** the market's expected move is the price of the at-the-money
straddle for the first expiry at least 10 trading days out, divided by the stock price. That needs
no volatility model, and it avoids comparing option and stock prices recorded at different moments.
A debit spread is worth considering when the model expects a move that is bigger than the straddle
price, in a known direction. **Approved 2026-12-28.** The expiry is rarely exactly 10 trading days
out, so the straddle is scaled by √(10 / trading days to expiry), and interpolated between the two
strikes nearest the stock price.

**Implied volatility is a secondary feature only.** It's computed only where both legs traded
within 30 minutes of the stock's close, so the timing mismatch is small. How often that holds is
logged as a data-quality metric. Phase 1 compares straddle and IV moves where both are clean.

## 2. Universe (point in time, no hindsight)

Rebuilt each month using only data from before that month:
- US common stocks (no ETFs, warrants, units or preferreds). ETFs are used as factors only.
- Prior close ≥ $5.
- **Top 1,000 by 20-day average dollar volume** (approved 2026-12-28). These names almost all have liquid options, and the
  survivorship and data problems found in Phase 1 are worst in small caps.
- Stocks that delisted later **must be included** while they were trading (see Phase 1, issue 1).
- ~~From 2024, a stock must also have listed options.~~ Dropped 2026-12-29 (see change log).

**Sub-study (suspended 2026-12-29, see change log):** the S1 news-and-gap names, your only lead so far, get reported separately in every
phase.

## 3. Time periods

| Use | Period | Why |
|---|---|---|
| Warm-up only (features, not targets) | before the first development date | moving averages, 12-month momentum |
| **Development** (walk-forward) | **2023-01-01 → 2026-09-30** (~940 trading days) | everything in Phases 2–4 |
| **Locked holdout A** | **2026-10-01 → 2026-12-31** | not downloaded yet, so untouched; recent market |
| **Locked holdout B** (approved 2026-12-28) | **2022-01-01 → 2022-12-31** | a bear market. So far it's only been used as indicator warm-up, never for trade results |
| Forward paper trading | from January 2027 | the final real-world check |

**On holdout B:** Oct–Dec 2026 alone is only about 60 trading days, which is one market regime and
about 6 non-overlapping 10-day windows. That's too little to trust by itself. Locking 2022 as well
gives a bear-market test. The cost is less development data (2023 onward only). Releasing a holdout
later costs nothing, but results can't be un-seen. I recommend locking both.

**Overlap note:** 2024–2025 and Apr–Sep 2026 were used to choose the playbook's v1.3 rules. Those
rules aren't reused here, so development can use those years. They still don't count as clean
out-of-sample data.

## 4. How models are tested (Phase 3, written now so it can't drift)

- **Walk-forward only.** Train on data up to month M, predict month M+1, then roll forward. PCA,
  scaling and feature choices are fit inside the training window.
- **Main metric:** the rank information coefficient (IC). Each day, it's the Spearman rank
  correlation between the model's scores and the realised `target_ret_10d` across the universe.
  It's averaged over **non-overlapping** 10-day windows, so overlapping returns can't inflate the
  t-statistic.
- **Pass, all required:**
  1. Mean IC > 0 with **t ≥ 3.0**.
  2. Top-fifth minus bottom-fifth 10-day return is positive **after 20 bp round-trip costs**, in at
     least 75% of half-years, and in every calendar year.
  3. Beats each baseline's IC: 12-1 month momentum, 1-month reversal, and random scores.
  4. The **deflated Sharpe ratio** (Bailey & López de Prado) is positive, using the trial count
     from `experiments_log.csv`.
- **Phase 4 charts** pass only if they raise the Phase 3 IC by a statistically significant amount
  on the same walk-forward setup. Working on their own isn't enough.
- **Phase 5 trades** pass on expectancy per trade after costs (including the assumed option spread
  costs, since no historical bid/ask data is available) versus random entries. Win rate is not a
  pass rule.

## 5. What we don't do

- Look at holdout dates, even "just to check".
- Drop big moves as "outliers". Only verified data errors are removed.
- Pick a result because it looks good and then explain it. If it isn't logged, it didn't happen.

---

## Change log

- **2026-12-29, approved by the user.** §2 rule "From 2024, a stock must also have listed options" is
  **dropped**. Phase 1 found Alpaca lists no option contracts for underlyings it no longer carries,
  so the rule would remove mainly stocks that later delisted and bring back survivorship bias. Nearly
  every top-1,000 stock has options anyway. No results had been run on it.
- **2026-12-29, approved by the user.** §2 sub-study "S1 news-and-gap names reported separately in
  every phase" is **suspended** while news is parked (Alpaca news history is survivor-biased; see
  PHASE1_DATA_INVENTORY.md section 5). It resumes if news returns through an unbiased source.
