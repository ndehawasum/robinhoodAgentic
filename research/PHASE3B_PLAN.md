# Phase 3b: Reading the river (regime, costs, group reversal, options pricing)

**Status: APPROVED by the user 2026-12-31** ("I approve"). **Signed off by the user 2026-12-31.** The optional Robinhood quote snapshot in Q4 was not approved and is not run. Written after Phase 3
failed (no model beat momentum; see `reports/phase3_models.md`), at the user's request to explore the
relationships Phase 2 found instead of forcing a direction call.

**Goal:** find out what the market actually offers, then decide what kind of trade (if any) fits:
- **when** to trade (regime);
- **where** it's cheap enough to trade (costs);
- **which stock, which way** (group reversal);
- **whether options are worth buying** (actual move vs the move the straddle implies).

## 0. Ground rules

- **Order:** Q4 → Q3 → Q2 → Q1. Q4 and Q3 describe conditions and feed the later questions.
- **Two kinds of test:**
  - **Descriptive** tests don't use the 10-day target. They are logged `n/a` and aren't trials.
  - **Every test that uses a future return is a trial.** It's logged in `experiments_log.csv`
    before it runs and adds to the deflated-Sharpe count, which also includes the 5 Phase 3 rows.
- **The bar for a trading signal is unchanged** (PHASE0_SPEC §4): IC t ≥ 3 on non-overlapping
  windows, positive after costs in ≥ 75% of half-years and every year, beats its baselines, positive
  deflated Sharpe.
- **Many tests at once:** p-values for all Phase 3b trials are also put through Benjamini–Hochberg
  at q = 0.05. Anything that survives BH but misses t ≥ 3 is reported as a *lead*, never as a
  signal.
- **No fresh confirmation data.** The user declined to check 2016–2021, so all of 2023–2026 is
  exploration data now. Passing here means "worth paper trading", not "tradable". Real confirmation
  is forward paper trading from January 2027, then holdout A at the end of Phase 5.
- **Decision rule for each trial:**
  - **Trading signals** (Q2a, Q2b, Q1b, Q1c) are one-sided, with the sign fixed by the hypothesis.
    They must clear the full Phase 0 bar.
  - **Structural tests** (Q3b, Q3c, Q3d, Q1a) aren't trading signals. They count as a *finding* if
    they survive BH at q = 0.05, using two-sided p-values from the t-statistic (normal approximation).
    Q3b and Q1a have a direction in their hypothesis, but they are still tested two-sided, because
    either answer changes how we trade.
- **Deflated Sharpe:**
  - **Trial count:** all 13 trials (Phase 3 plus Phase 3b), the conservative choice.
  - **Variance of trial Sharpe ratios:** computed *within a family*, so very different return
    streams don't inflate each other's luck benchmark. Stock signals: Phase 3 B1, B2, M1, M2 plus
    Q2a and Q2b. Options: Q1b and Q1c.
  - **Tests with no strategy return** (Q3b, Q3c, Q3d, Q1a) count as trials but add nothing to the
    variance.
- **Only pre-written variants run.** No idea is adjusted and rerun after its result is seen. A new
  idea needs a dated change below and the user's approval before it runs.
- **Same machinery as Phase 3:**
  - universe stock-days only;
  - features known at the close of T;
  - holdout locks and the leak and truncation checks;
  - no output dated in 2022 or holdout A.

## Q4. Where is trading cheap enough? (descriptive, no target)

**Why:** Phase 3 assumed 20 bp per round trip for every stock. If costs vary a lot, the right trades
depend on them.

- **Stock spread estimate:** Abdi & Ranaldo (2017), from daily close, high and low, computed per
  stock per month. No quote data exists in the dataset; this is the standard estimator from bars.
- **Report:**
  - estimated round-trip cost by `log_adv_20` decile and by year;
  - the share of universe stock-days under 10 bp and under 20 bp;
  - how it compares with Phase 3's 20 bp assumption.
- **Output:** a cost column (known at T, from the trailing month) used to judge Q2's after-cost
  results by liquidity group.
- **Optional, needs a separate OK:** a one-off snapshot of today's option bid-ask spreads from
  Robinhood (read-only quotes, about 50 stocks across liquidity deciles). It would give a realistic
  option cost for Q1. History doesn't have option quotes.
- Log: `P3B-Q4` (n/a).

## Q3. When is the water calm? (regime)

**Why:** the market factor's share of variance ran from 16% to 43% in Phase 2. When everything moves
together, stock picking matters less and risk piles up. Phase 3's models fell apart in 2025 H1.

**Regime measure** (known at T, built from returns only, so the 2022 warm-up may feed it):
- **average correlation:** `ρ̄ = (var(equal-weight universe return) − mean var / n) / ((1 − 1/n) · mean var)`
  over the trailing 21 sessions;
- **SPY 20-day realised volatility,** reported alongside.

Each day is put in a tercile using cutoffs from **past days only**, on an expanding window.

| ID | Test | Uses target? |
|---|---|---|
| P3B-Q3a | How persistent ρ̄ is: its correlation with the next 10 sessions' ρ̄ | no (n/a) |
| P3B-Q3b | When ρ̄ is high, next-10-day cross-sectional dispersion (st. dev. of `target_ret_10d` across stocks) is lower: rank correlation over the windows | yes |
| P3B-Q3c | Momentum (B1) IC differs between the high and low ρ̄ terciles (Daniel & Moskowitz 2016: momentum crashes in stressed markets): Welch t on window ICs | yes |
| P3B-Q3d | Same split for the Q2 residual-reversal signal (5-day) | yes |

Power warning: about 31 windows per tercile, so only a large difference can reach t ≥ 3.

## Q2. Which stock, which way? (residual reversal)

**Why:** raw 1-month reversal failed in Phase 3. Most of a stock's move is its group (market,
sector, beta), which buries a stock's own overreaction. Stripping the group out first is the
statistical-arbitrage idea (Avellaneda & Lee 2010).

**Residual returns** (no target used, no training):
- At the start of each month, fit PCA on the trailing 252 sessions, the same way as Phase 2
  (returns winsorised across stocks each day at 0.5%/99.5%, then standardised per stock, with at
  least 80% of the window present).
- Keep the **top 5 factors**, the stable ones.
- Each day t of that month:
  - z = each stock's return divided by its trailing st. dev.;
  - factor returns f = V′z;
  - residual = (z − Vf) × st. dev.
- Loadings come only from the past.

**Signal:** `s_L = −(sum of residuals over the last L sessions) / (residual st. dev. over 60 sessions × √L)`.
Buy stocks that fell behind their group; short stocks that ran ahead of it.

| ID | Variant |
|---|---|
| P3B-Q2a | L = 5 |
| P3B-Q2b | L = 21 |

- **Fixed formula, no fitting,** so there's no walk-forward training. The sign is set by the
  hypothesis.
- **Test period:** 2023-02 → 2026-09, about **93 non-overlapping windows**. Using all of 2023 is
  fine because nothing is trained. The 2024–2026 sub-period (Phase 3's 68 windows) is reported as
  well.
- **Baseline to beat:** raw reversal (B2) on the same windows, plus 200 random draws.
- **Also reported:** the share of universe stock-days with no residual, because the stock has too
  little history for loadings. Those stock-days are left out, not filled.
- **Also reported, not scored:** IC on the stock's 10-day residual return (the stock-specific part
  only); after-cost results by Q4 liquidity group; results by Q3 regime.
- **Pass:** the Phase 0 rules on `target_ret_10d`.

## Q1. Are options cheap or expensive? (actual move vs implied move)

**Why:** move size is much more predictable than direction. In Phase 2 the straddle move tracked
60-day volatility at 0.86, and Phase 3's model was weakly linked to move size (t 1.9). That last
number is a small peek we already took, and it is noted here as such. A debit spread pays best when
the stock moves more than the options priced in.

**Data:**
- **Expected move:** `em_straddle` from Phase 1. That's the weekly sample, 139 days from 2024-02 to
  2026-09, priced at the close of T. Fallback rows are split out by `em_method`.
- **Actual move:** `abs_move_10d = |close[T+10] / close[T] − 1|`.
- **Windows:** walk through the sample days in order and keep one only if it is at least 10 sessions
  after the last one kept. Around holidays a Wednesday can slip to Thursday, so this rule, rather than
  "every other one", guarantees no overlap. That's about **65–69 windows**.
- **Stale prices (robustness, not a trial):** about 92% of straddles use the option's daily close,
  which may be stale relative to the stock's close. Q1a and Q1b are also reported for the 8% where
  every leg traded in the last 30 minutes (`all_legs_near_close`).
- **Zero moves:** Q1c's target is log(max(`abs_move_10d`, 0.1%) / `em_straddle`), floored so a
  stock that ends exactly flat doesn't give −∞.
- **Survivor caveat:** delisted stocks have no option data, so these results lean toward survivors.

| ID | Test |
|---|---|
| P3B-Q1a | **On average, is the actual move smaller than the implied move?** This is the volatility risk premium. Per window: mean(`abs_move_10d` − `em_straddle`), with a t-test across windows. If it's clearly negative, buying options loses on average and spreads that sell some premium make more sense. |
| P3B-Q1b | **Fixed forecast:** score = log(`vol_20` · √10 · √(2/π)) − log(`em_straddle`), i.e. past volatility vs implied. IC with `abs_move_10d / em_straddle`. |
| P3B-Q1c | **Walk-forward least squares**, refit monthly on an expanding window and purged like Phase 3. It predicts log(`abs_move_10d` / `em_straddle`) from log `vol_20`, log `vol_60`, log `em_straddle`, `log_adv_20` and `beta_252`. First test month 2024-08, after 6 months of training. |

**Economic check for Q1b/Q1c (a measuring device only; nothing here means trading straddles):**
- "Buy the top-fifth straddles." The return per window is (`abs_move_10d` − `em_straddle`) /
  `em_straddle`, averaged over the top fifth by score.
- That approximation ignores time value left at T+10, which understates the result.
- Option cost: **10% of the straddle price round trip**, with 5% and 20% also reported. If the Q4
  snapshot is approved, its measured spreads are reported next to these.

**Pass:** IC t ≥ 3; top-fifth straddle return after cost > 0 in ≥ 75% of half-years and every year;
beats 200 random draws and the plain "buy every straddle" average; positive deflated Sharpe.

## Trials and reporting

- **Trials:** 8 (Q3b, Q3c, Q3d, Q2a, Q2b, Q1a, Q1b, Q1c). The deflated-Sharpe count becomes 13 with
  Phase 3.
- **Report:** `reports/phase3b_explore.md`, one section per question, then a summary that maps the
  results onto when / where / which / whether.
- **Code:** `fr/explore.py`, numpy and pandas only.

## Exit checks

1. **Unit tests:**
   - Abdi–Ranaldo on simulated bars with a known spread;
   - ρ̄ formula on data with a planted correlation;
   - tercile cutoffs use past days only;
   - residuals recover a planted factor model and leave pure noise alone;
   - the s-score formula;
   - straddle P&L arithmetic;
   - the windows don't overlap.
2. **Truncation test:** for residuals, `s_L` and ρ̄, values on the panel cut at T equal the
   full-panel values.
3. **Leak check:** with the target shuffled inside each month, the ICs fall to about zero.
4. Every trial row is logged before it runs.
5. No output is dated in 2022 or holdout A.
6. The report, and the user's sign-off.

## What happens next

- **A Q2 variant passes:** a Phase 5 plan to paper trade that signal with debit spreads, sized by the
  Q3 regime and filtered by Q4 costs.
- **A Q1 variant passes:** it tells us *when* options are cheap. It feeds the debit-spread design in
  Phase 5: which stocks, how wide, which expiry. Naked straddles are never traded (standing
  debit-spreads-only rule).
- **Only leads (BH but not t ≥ 3):** written up. Nothing trades. Whether to pursue them, or EDGAR
  earnings, is the user's decision.
- **Nothing:** these four questions are closed with the price and volume data we have.
