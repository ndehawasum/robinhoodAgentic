# Phase 3b report: regime, costs, group reversal, options pricing

Plan: PHASE3B_PLAN.md (approved 2026-12-31). 13 trials counted for the deflated Sharpe (Phase 3 + 3b). All of 2023–2026 is exploration data now, so a pass here would only earn paper trading.

## Summary

| Question | Test | Result | Survives BH (q = 0.05)? |
|---|---|---|---|
| Q3 when | Q3b: calm vs crowded market → room for stock picking | ρ = -0.38, t -3.86 | **yes** |
| Q3 when | Q3c: momentum by regime | t -0.36 (only 4 high-regime windows) | no |
| Q3 when | Q3d: residual reversal by regime | t +0.53 (same problem) | no |
| Q2 which | Q2a: residual reversal, 5 days | IC -0.0067, t -0.86 | no |
| Q2 which | Q2b: residual reversal, 21 days | IC +0.0014, t +0.13 | no |
| Q1 whether | Q1a: actual move vs implied move | -0.56% of the stock price per window, t -3.50 | **yes** |
| Q1 whether | Q1b: past vol vs implied, fixed formula | IC +0.0196, t +2.07 | no (p 0.0191, just above its BH cut-off 0.0188) |
| Q1 whether | Q1c: walk-forward least squares | IC +0.0131, t +1.12 | no |

**No trading signal passes.** Two structural findings survive the multiple-testing correction:
1. **When stocks move together, the gap between winners and losers over the next 2 weeks is smaller.** Picking stocks has less to work with in those periods.
2. **Options cost more than the moves they pay for.** On average a stock's actual 10-day move was 93% of what the straddle priced in (median 75%). Buying every straddle would have lost 7% of the premium before any trading costs.

## Q4. Where trading is cheap enough (descriptive)

Abdi–Ranaldo spread estimate from daily close/high/low, per stock per month (universe months, 2023-01 → 2026-09). The estimate is the full bid-ask spread, so it is roughly the round-trip cost.

| liquidity decile (1 = least) | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| median spread | 0.22% | 0.17% | 0.17% | 0.16% | 0.23% | 0.18% | 0.14% | 0.20% | 0.18% | 0.10% |

| year | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|
| median spread | 0.00% | 0.13% | 0.34% | 0.40% |
| share estimated as 0 | 54% | 49% | 44% | 44% |

- Median 0.18%; 49% of stock-months at or under 0.10% and 50% at or under 0.20%. 48% come out as exactly 0 (the estimator's average went negative, which it does when the true spread is small next to daily volatility).
- **The estimator doesn't work on this data.** About half the estimates are exactly 0, so the medians swing with small changes in that share. That's why the yearly medians jump from 0.00% to 0.40%, and why they barely change across liquidity deciles. Real spreads for top-1,000 stocks are often a few basis points, below what daily bars can resolve. The close also equals the day's high or low on about 20% of stock-days in the panel, which is unusually often and breaks the estimator's assumptions.
- **Result:** no usable cost estimate from history. Phase 3's 0.20% per round trip stays as the assumption. Measuring real costs needs quotes (the Robinhood snapshot, if approved).

## Q3. When the water is calm (regime)

Average correlation of universe stocks over the trailing 21 sessions: median by year 2023 0.22, 2024 0.15, 2025 0.15, 2026 0.10. 5th–95th percentile 0.08–0.30.

- **Q3a (descriptive):** today's level vs the next 10 sessions' level, rank correlation +0.43. Regimes persist, so they can be used for sizing.
- **Q3b:** across 91 non-overlapping windows, higher average correlation goes with **lower** next-10-day dispersion across stocks: ρ = -0.38, t -3.86, p 0.00011. Survives BH. In crowded markets, the best and worst stocks end up closer together, so any stock-picking edge is worth less there.
- **Q3c and Q3d can't be read.** The tercile cut-offs were set from all earlier days, as planned, and that history starts in 2022, a high-correlation bear market. Correlation then fell year after year, so the windows split 65 low / 22 middle / 4 high. With 4 high windows, no difference could reach t = 3. Momentum IC by tercile: low +0.006, middle +0.080, high -0.021. Residual reversal: low -0.013, middle +0.008, high +0.020. This is a design flaw in the plan, recorded rather than rerun. The middle-tercile momentum figure comes from 22 windows and is not a finding.

## Q2. Which stock, which way (residual reversal)

Residuals after removing the top 5 PCA factors; 86.5% of universe stock-days have a score (the rest lack enough history for loadings and are left out). 91 non-overlapping windows, 2023-02 → 2026-09.

| | Mean IC | t | Spread after 0.40% | Halves > 0 | Years > 0 | Deflated Sharpe |
|---|---|---|---|---|---|---|
| Q2a 5-day | -0.0067 | -0.86 | -0.50% | 1/8 | 0/4 | 0.000 |
| Q2b 21-day | +0.0014 | +0.13 | -0.38% | 3/8 | 0/4 | 0.000 |
| B2 raw reversal | +0.0061 | +0.42 | -0.47% | 1/8 | 1/4 | — |

Random scores, 95th percentile of mean IC: +0.0049. Momentum on the same windows: IC +0.0223 (t +1.20).

| Rule | Q2a | Q2b |
|---|---|---|
| 1. mean IC > 0, t ≥ 3 | FAIL | FAIL |
| 2. spread > 0 in ≥ 75% of halves and every year | FAIL | FAIL |
| 3. beats B2 and random 95th pct | FAIL | FAIL |
| 4. deflated Sharpe > 0.5 | FAIL | FAIL |

- 2024–2026 only (Phase 3's period): Q2a IC -0.0084 (t -0.84), Q2b -0.0030 (t -0.22).
- IC against the stock's own residual 10-day return (group moves removed from the outcome too): Q2a -0.0033 (t -0.38), Q2b +0.0046 (t +0.40). Removing group noise from the target didn't uncover anything.
- By liquidity third, with cost = 2 × that group's median estimated spread. Q4 found those estimates unreliable, so read the cost column loosely; the spreads are negative or flat either way:

| liquidity third (0 = least) | signal | cost per window | spread after cost | t |
|---|---|---|---|---|
| 0 | s5 | 0.45% | -0.71% | -3.55 |
| 0 | s21 | 0.45% | -0.49% | -2.20 |
| 1 | s5 | 0.36% | -0.59% | -2.91 |
| 1 | s21 | 0.36% | -0.24% | -1.01 |
| 2 | s5 | 0.15% | -0.04% | -0.15 |
| 2 | s21 | 0.15% | -0.28% | -1.00 |

**Stocks that drifted from their group did not snap back** over 2 weeks, in any liquidity group.

## Q1. Are options cheap or expensive?

Weekly straddle sample, 58 non-overlapping windows (spaced ≥ 10 sessions), 38,762 stock-windows. Leans toward survivors (no options data for delisted stocks).

- **Q1a:** actual move minus implied move averaged -0.56% of the stock price per window, t -3.50, p 0.00046. Survives BH. Robustness, on rows where every leg traded in the last 30 minutes (4,795 rows): -0.51%, t -2.29. Same size, so stale option prices don't explain it.
- Actual / implied move: mean 0.93, median 0.75. The typical straddle buyer gets back three quarters of what they paid in movement; the mean is higher because of a few big moves.
- **Two caveats on Q1a.** (1) Stocks that later delisted have no option data, and they tend to make the biggest moves, so this sample probably *understates* actual moves: the true gap may be smaller. (2) The implied move is scaled to 10 sessions by √(10 / sessions to expiry), a standard approximation that ignores earnings dates and other scheduled events. Neither is likely to turn a 25% median gap into zero, but the size is approximate.

| | Mean IC | t | Top-fifth return on premium (10% cost) | at 5% / 20% cost | Buy every straddle (10%) | Deflated Sharpe |
|---|---|---|---|---|---|---|
| Q1b fixed formula | +0.0196 | +2.07 | -15.2% | -10.2% / -25.2% | -17.3% | 0.000 |
| Q1c least squares | +0.0131 | +1.12 | -17.5% | -12.5% / -27.5% | -18.1% | 0.000 |

| Rule | Q1b | Q1c |
|---|---|---|
| 1. mean IC > 0, t ≥ 3 | FAIL | FAIL |
| 2. top-fifth return > 0 in ≥ 75% of halves and every year | FAIL | FAIL |
| 3. beats random 95th pct and buying every straddle | pass | pass |
| 4. deflated Sharpe > 0.5 | FAIL | FAIL |

- Q1b ranks a little better than chance (t +2.07), but not at t = 3, and it misses the BH cut-off. Where every leg traded near the close, its IC is -0.0119 (t -0.84). By pricing method: interpolated +0.0105, single-strike +0.0301. The weak signal is strongest where option prices are noisiest, which suggests part of it is pricing noise, not real cheapness.
- Even the top fifth (the "cheapest" straddles by score) lost money in every half-year, before and after costs. Being a bit less overpriced isn't the same as being cheap.

## What this means for trading

- **Options are expensive on average.** Buying both sides gives back about 75 cents of movement per dollar at the median. That supports the standing debit-spread rule: the short leg sells some of that overpriced premium back. It also means **plain long calls or puts start from behind.**
- **No direction signal** has been found in price and volume data, raw (Phase 3) or with group moves removed (Q2). A debit spread still needs a direction view, and nothing here supplies one.
- **Crowded markets give less room for stock picking** (Q3b). If a signal is found later, this is a reasonable way to size it down in those periods. It needs its own test before it is used.
- **Costs:** daily bars can't measure spreads this small. For option costs, real quotes are needed (the Robinhood snapshot, if approved).
- **Next options:** EDGAR earnings data (new information); a properly designed regime test (cut-offs from a fixed reference period, set before looking); or stop with price and volume. Each needs a plan and your approval.

## Exit checks

| # | Check | Result |
|---|---|---|
| 1 | Unit tests (Abdi–Ranaldo, ρ̄, terciles, residuals, s-score, straddle P&L, spacing, BH) | 13 passed, 16 warnings in 1.24s |
| 2 | Truncation: residuals, s-scores and ρ̄ unchanged when the panel is cut at T (unit tests, simulated data) | PASS |
| 3 | Leak check, target shuffled inside each month: Q2a IC -0.0027, Q1b IC +0.0013 | PASS (about zero) |
| 4 | Every trial logged before it ran | PASS |
| 5 | No output dated in 2022 or holdout A | PASS (assert in code) |
| 6 | This report, and your sign-off | open |

