# Phase 3c report: why things move

Plan: PHASE3C_PLAN.md (approved 2026-12-31). 21 trials counted for the deflated Sharpe (Phases 3, 3b, 3c). All of 2023–2026 is exploration data, so a pass here would only earn paper trading.

## 1. New data

- **EDGAR earnings releases (8-K item 2.02).** Matched by current ticker 1758, by full-text search 170, by CUSIP 103; unmatched 32, conflicting matches dropped 14. Mapped: 99% of survivors, 88% of stocks that later stopped trading.
- **Coverage gate:** full universe stock-quarters with at least one release: survivors 88.1% (12,699 quarters), stopped trading 88.9% (449 quarters, 98 stocks). Ratio 1.01 against the 0.80 bar: **PASS, earnings tests run**.
- **Expected-earnings flag** (last release + 91 days, sessions T−3..T+13): flags 18% of option windows; 69% of flagged windows really had a release in T+1..T+10, and 6% of unflagged ones did (misses).
- **Caveat:** foreign issuers report earnings on Form 6-K, not 8-K item 2.02, so they count as "no earnings". That slightly dilutes D3 but can't explain a null.
- **Economic calendar:** 34 FOMC decisions, 50 CPI and 50 jobs reports (2022-07 → 2026-09), every date confirmed by a second official source.

## 2. Summary

| Test | Result | Survives BH (q = 0.05)? |
|---|---|---|
| D1 quiet-volume drift snaps back | IC -0.0180, t -1.74 | no (p 0.9590) |
| D2 post-earnings drift continues | IC +0.0020, t +0.09 | no (p 0.4637) |
| D3 no-news drift snaps back | IC -0.0121, t -1.43 | no (p 0.9242) |
| O1 cheap options outside earnings | IC +0.0171, t +1.70 | no (p 0.0442) |
| O2 overpricing around earnings | flagged -0.11% vs not -0.60%, t +1.67 | no (p 0.0952) |
| R1 momentum by regime (rolling cut-offs) | high +0.051 vs low +0.009, t +0.82 | no (p 0.4107) |
| E1 stocks move together more around macro events | with +0.171 vs none +0.169, t +0.05 | no (p 0.9580) |
| E2 options priced differently around FOMC/CPI | with -0.67% vs none -0.35%, t -1.06 | no (p 0.2872) |

## 3. Drift by cause

Residual drift `s5` (5 days, top 5 factors removed). Each test is scored only inside its own group of stocks.

| Test | Mean IC | t | Stocks per window | Spread before cost | after 0.40% | Halves > 0 | Years > 0 | Deflated Sharpe |
|---|---|---|---|---|---|---|---|---|
| D1 quiet volume | -0.0180 | -1.74 | 282 | -0.18% | -0.58% | 1/8 | 0/4 | 0.000 |
| D2 after earnings (score −s5) | +0.0020 | +0.09 | 68 | -0.51% | -0.91% | 2/8 | 2/4 | 0.000 |
| D3 no news, not heavy volume | -0.0121 | -1.43 | 562 | -0.14% | -0.54% | 1/8 | 0/4 | 0.000 |

**D1 rules:** 1. mean IC > 0, t ≥ 3 FAIL; 2. spread > 0 in ≥ 75% of halves and every year FAIL; 3. beats raw reversal and random 95th pct FAIL; 4. deflated Sharpe > 0.5 FAIL. Raw reversal in the same group: IC -0.0037; random 95th percentile +0.0105.

**D2 rules:** 1. mean IC > 0, t ≥ 3 FAIL; 2. spread > 0 in ≥ 75% of halves and every year FAIL; 3. beats raw reversal and random 95th pct FAIL; 4. deflated Sharpe > 0.5 FAIL. Raw reversal in the same group: IC +0.0214; random 95th percentile +0.0341.

**D3 rules:** 1. mean IC > 0, t ≥ 3 FAIL; 2. spread > 0 in ≥ 75% of halves and every year FAIL; 3. beats raw reversal and random 95th pct FAIL; 4. deflated Sharpe > 0.5 FAIL. Raw reversal in the same group: IC +0.0067; random 95th percentile +0.0069.

## 4. Options with earnings accounted for

- **O1** (windows with no expected earnings): IC +0.0171, t +1.70. By pricing method: interpolated +0.0063, single-strike +0.0316. Rows where every leg traded in the last 30 minutes (3,402): -0.0127 (t -0.63). Top-fifth straddle return on premium before costs -6.4%, after 5/10/20% costs -11.4% / -16.4% / -26.4%; buying every straddle -17.9%. Deflated Sharpe 0.000.
  1. mean IC > 0, t ≥ 3 FAIL; 2. top-fifth return > 0 in ≥ 75% of halves and every year FAIL; 3. beats random 95th pct and buying every straddle pass; 4. deflated Sharpe > 0.5 FAIL.
- **O2:** actual minus implied move, per window: expected-earnings windows -0.11% of the stock price, others -0.60% (t +1.67, 58 windows).

## 5. Regime, fixed

Cut-offs from the previous 252 sessions only. Windows: 49 low / 24 middle / 18 high (Phase 3b's expanding cut-offs gave 65 / 22 / 4). Momentum IC: low +0.009, middle +0.034, high +0.051; high vs low t +0.82. Peek caveat: the user had seen Phase 3b's tercile means.

## 6. US economic calendar

- **E1:** average stock correlation over the next 10 sessions, windows containing an FOMC, CPI or jobs release (72) vs none (19): 0.171 vs 0.169, t +0.05.
- **E2:** actual minus implied move, windows with an FOMC or CPI release (38) vs none (20): -0.67% vs -0.35%, t -1.06.

## 7. Cost stress test (descriptive)

Mean top-minus-bottom-fifth return per 10-day window for every stock signal tested so far, before costs, and after a round-trip cost charged on each side. Break-even = the per-side round-trip cost where the mean hits zero.

| Signal | Before cost | Break-even per side | at 0.1% | at 0.2% | at 0.5% | at 1.0% |
|---|---|---|---|---|---|---|
| P3-B1 | +0.75% | 0.38% | +0.55% | +0.35% | -0.25% | -1.25% |
| P3-B2 | -0.23% | none | -0.43% | -0.63% | -1.23% | -2.23% |
| P3-M1 | +0.03% | 0.02% | -0.17% | -0.37% | -0.97% | -1.97% |
| P3-M2 | -0.02% | none | -0.22% | -0.42% | -1.02% | -2.02% |
| P3B-Q2a | -0.10% | none | -0.30% | -0.50% | -1.10% | -2.10% |
| P3B-Q2b | +0.02% | 0.01% | -0.18% | -0.38% | -0.98% | -1.98% |
| P3C-D1 | -0.18% | none | -0.38% | -0.58% | -1.18% | -2.18% |
| P3C-D2 | -0.51% | none | -0.71% | -0.91% | -1.51% | -2.51% |
| P3C-D3 | -0.14% | none | -0.34% | -0.54% | -1.14% | -2.14% |

Options: no straddle portfolio tested so far makes money even at zero cost (sections 4 and Phase 3b Q1), so there is no break-even option cost to report.

## 8. What this means

- **No trading signal, and nothing survives the multiple-testing correction.** Splitting drift by its cause (quiet volume, earnings, no news) didn't uncover snap-back or follow-through. Phase 3b's overall null wasn't two effects cancelling out.
- **D1 and D3 point the wrong way.** Quiet-volume and no-news drifts kept going slightly instead of snapping back (t −1.74 and −1.43). That's not significant, and flipping the sign now, after seeing it, would be a new test chosen by looking. It is recorded, not used.
- **Earnings weren't the missing piece for options.** Removing expected-earnings windows made Q1b's weak signal weaker (t 2.07 → 1.70), not stronger, and it fades further on interpolated and near-close prices (section 4).
- **One hint, not a finding (O2):** options were close to fairly priced in expected-earnings windows (−0.11% of the stock price) and more overpriced outside them (−0.60%), t 1.67. If real, buying options makes the least sense in quiet periods. It would need its own test on fresh data.
- **Regime and macro calendar:** with the cut-offs fixed, momentum looks stronger in crowded markets, but not significantly (t 0.82). Macro event weeks didn't change how much stocks move together or how options were priced.
- **Costs:** only 12-1 momentum clearly makes money before costs (+0.75% per 2 weeks, break-even 0.38% per side); everything else is about zero before costs (at most +0.03%). Momentum is not a usable fallback: its t is 1.06 (Phase 3), and 0.38% per side is a small fraction of what a debit spread costs to open and close.

## 9. Exit checks

| # | Check | Result |
|---|---|---|
| 1 | Unit tests (filing timing, earnings windows, expected-date flag, rolling terciles, event windows, calendar) | 7 passed in 0.39s |
| 2 | EDGAR coverage gate reported and applied | PASS: ratio 1.01 |
| 3 | Calendar dates confirmed by a second source | PASS (all 134) |
| 4 | Leak check, target shuffled inside each month: D1 IC +0.0019, D2 IC -0.0305, D3 IC +0.0019, O1 IC -0.0056 | PASS (about zero; D2 has only ~68 stocks a window, and over 40 shuffles its mean is +0.0006, range −0.041 to +0.033) |
| 5 | Every trial logged before it ran | PASS |
| 6 | No output dated in 2022 or holdout A | PASS (assert in code) |
| 7 | This report, and your sign-off | open |

