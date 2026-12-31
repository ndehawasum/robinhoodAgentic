# Phase 3c: Why things move (earnings, volume, macro events, regime fix, costs)

**Status: APPROVED by the user 2026-12-31** ("I approve the plan"). **Signed off by the user 2026-12-31.** SEC requests may carry the user's email as the contact. The daily quote collector is approved, from whichever source gives the data most easily and in the most detail; that's Alpaca (it's scriptable and gives stock and option bid/ask, sizes and greeks in one call), not Robinhood, whose quotes come only through the chat tools. Written 2026-12-31
after Phase 3b (`reports/phase3b_explore.md`), from the user's follow-up questions:
- why some drifts snap back and others don't;
- what Q1 was missing;
- how to fix the regime test;
- how to handle costs without quotes;
- whether the US economic calendar matters.

The ground rules are the same as PHASE3B_PLAN.md §0:
- every test that uses a future return is a trial, logged before it runs;
- trading signals need the full Phase 0 bar, and structural tests need BH at q = 0.05 across this
  phase;
- all of 2023–2026 is exploration data, so a pass earns paper trading only;
- no idea is adjusted and rerun after its result is seen.

This phase adds **8 trials, 21 in total** for the deflated Sharpe.

## 1. New data (step 1, before any test)

### 1a. Earnings dates from SEC EDGAR

- **Source:** each company's filing history (`data.sec.gov` submissions). An earnings release is an
  8-K with **item 2.02** ("Results of Operations").
- **Timing:**
  - The filing's acceptance time sets the date the market could react: before 16:00 New York time
    counts as that session, otherwise the next one.
  - Only filings known by the close of T are used for anything dated T.
- **Ticker → company mapping:** match on SEC's ticker list plus its full company list, by symbol and
  name, using the corporate-action renames from Phase 1. Stocks that later delisted must be matched
  too.
- **Coverage gate (descriptive, decides whether 1a can be used):**
  - Measure the share of universe stock-quarters with at least one 2.02 filing, for survivors vs
    stocks that later stopped trading.
  - **If the delisted rate is under 80% of the survivor rate, every test that needs earnings (D2, D3,
    O1, O2) is suspended**, as news was in Phase 1.
- **SEC access rule:** SEC requires automated requests to identify the requester with a contact email
  in the User-Agent and to stay under 10 requests a second. That needs the user's OK to use their
  email for this (or another contact they choose).

### 1b. US economic calendar

- **Dates:**
  - FOMC decisions;
  - CPI;
  - the jobs report (Employment Situation);
  - PCE;
  - GDP (advance estimate).
- **Sources:** the official release archives (Federal Reserve, BLS, BEA), 2022-07 → 2026-09.
  Each date is checked against a second source.
- **No look-ahead:** these are scheduled and published in advance, so knowing a date at T is
  legitimate.
- **Sample size:** about 30 FOMC meetings, 45 CPI releases and 45 jobs reports in the dev period.

### 1c. Expected earnings date, known at T (for the options tests)

- An actual filing date is only known after the fact, so the options tests can't use it to sort
  windows.
- **Rule:** the expected next earnings date = the last 2.02 date + 91 days.
- **Flag:** a window is flagged "earnings expected" if that date falls between T−3 and T+13 sessions.
- **Accuracy check (descriptive):** how often an actual 2.02 filing lands inside a flagged window.

## 2. Tests

### D. Drift by cause (follows up Q2)

Signal `s5` is as in Phase 3b: 5-day residual drift, with the top 5 factors removed. It is split by
what was known at T about **why** the stock drifted.

| ID | Hypothesis | Sign (one-sided) |
|---|---|---|
| P3C-D1 | Drift on **light volume** (`vol_surge` in the bottom third that day) snaps back | IC of `s5` > 0 |
| P3C-D2 | Drift with an **earnings release in the last 5 sessions** keeps going (post-earnings drift) | IC of `s5` < 0, so −`s5` is the signal |
| P3C-D3 | Drift with **no earnings and not heavy volume** snaps back | IC of `s5` > 0 |

- Each is scored only on its own subset of stocks, with the Phase 0 rules: IC t ≥ 3, top-minus-bottom
  fifth positive after 0.40% in ≥ 75% of halves and every year, beats raw reversal and random, and a
  positive deflated Sharpe.
- **Subset size warning:** D2 covers only about 1 in 12 stock-days (one earnings week a quarter), so
  each window holds about 80 stocks. Fifths are about 16 stocks.
- **Test period:** 2023-02 → 2026-09, about 91 windows, as in Phase 3b.

### O. Options with earnings accounted for (follows up Q1)

| ID | Hypothesis | Test |
|---|---|---|
| P3C-O1 | Outside expected-earnings windows, past volatility vs implied (Q1b's formula) ranks which options are cheap | IC t ≥ 3, plus the Q1 economic rules (straddle return as a measuring device only) |
| P3C-O2 | The actual/implied gap is different in expected-earnings windows than outside them | Welch t on per-window mean gaps (two-sided; BH) |

- **Also reported, not scored:** O1 on near-close prices only, and split by `em_method`. In Phase
  3b, those splits are where Q1b's weak signal disappeared.

### R. Regime, fixed (follows up Q3c)

- **The fix:** each day's average-correlation level is ranked against the **previous 252 sessions
  only**. The cutoffs then move with the market, which repairs the 2022-anchoring flaw.
- **Peek note:** the user has seen Q3c's rough tercile results, so this rerun is less clean than a
  first test.

| ID | Hypothesis | Test |
|---|---|---|
| P3C-R1 | Momentum IC differs between the high and low co-movement terciles | Welch t on window ICs (two-sided; BH). About 30 windows per tercile, so only a large difference can show. |

### E. US economic calendar

These events are the same for every stock. So they mainly affect how stocks move **together** and
how options are priced, not which stock beats which.

| ID | Hypothesis | Test |
|---|---|---|
| P3C-E1 | 10-day windows that contain an FOMC, CPI or jobs release have higher average stock correlation over the window than windows with none | Welch t, window level (two-sided; BH) |
| P3C-E2 | The actual/implied gap differs in windows with an FOMC or CPI release vs none | Welch t on per-window mean gaps (two-sided; BH) |

- **Caveat:** almost every 10-day window contains *some* release (jobs and CPI are monthly). The
  "none" group may be small. Its size is reported before the test is read; if it's under 15
  windows, E1 and E2 are reported as unreadable rather than as fails.

### C. Costs (descriptive, no new trials)

- **Stress test:** take every return stream already computed (Phase 3 B1, B2, M1, M2; Phase 3b Q2a,
  Q2b; Phase 3c D1–D3), charge round-trip costs of 0.1%, 0.2%, 0.5% and 1.0% per side, and report the
  **break-even cost**, where the mean return reaches zero.
- **Options:** for Q1b and O1, report the break-even cost as a % of premium.
- Invented costs can't tell us what costs *are*; this only shows how much room each idea has.
- **Optional, needs a separate OK: a daily quote collector.** Once a day near the close, save bid
  and ask for each universe stock and its near-the-money options for 2–4 week expiries. It reads
  quotes only, never places orders, and comes from the user's Alpaca or Robinhood account (their
  choice). This builds a real cost history from now on, for Phase 5.

## 3. Report and exit checks

- **Report:** `reports/phase3c_events.md`, with one section each for data coverage, D, O, R, E and C,
  then a summary.
- **Code:** `fr/edgar.py` (fetch and parse), `fr/econ.py` (calendar), `fr/events.py` (tests).
- **Exit checks:**
  1. Unit tests:
     - the timing rule for filings after the close;
     - expected-date flags use only past filings;
     - subsets are built only from information known at T;
     - rolling terciles use only past values;
     - the calendar has no duplicate or weekend dates.
  2. The EDGAR coverage gate, reported, and the gate decision applied.
  3. Calendar dates are checked against a second source.
  4. Leak check: with the target shuffled inside each month, every IC falls to about zero.
  5. Every trial is logged before it runs.
  6. No output dated in 2022 or holdout A.
  7. The report, and the user's sign-off.

## 4. Decisions needed before anything runs

1. **Approve this plan.**
2. **SEC User-Agent contact:** may the EDGAR requests carry your email (SEC policy), or another
   contact you choose?
3. **Daily quote collector (optional):** yes or no, and from Alpaca or Robinhood.

## Change log

- **2026-12-31, during the run (no test changed; all set before the gate result or any test result was seen):**
  1. **PCE and GDP dates weren't collected.** No Phase 3c test uses them.
  2. **"Stopped trading" in the gate** means the stock's last bar came before the final week of the
     dev period. The first draft of the code used "left the top 1,000", which also counts stocks that
     simply shrank; that was fixed before the gate ran.
  3. **Quote collector source: Alpaca.** On the free plan, stock quotes are IEX's book only and option
     quotes are the delayed "indicative" feed. Files carry the time of day (two runs a day), and the
     collector refuses to run on a locked holdout date, so the first run is 2027-01-04.
  4. **SEC contact** is read from `SEC_USER_AGENT` in the git-ignored `.env`, so it isn't in the public code.
- **2026-12-31, after the run: collector schedule approved by the user** ("yes set up the collector for both
  times"). A launchd agent (`scheduler/install_collector.sh`) runs `fr.quotes --scheduled` on weekdays at
  10:15 and 15:45 New York time. A run collects only on a trading day, within 20 minutes of a slot and
  before the close (early closes included); anything else is logged as skipped in
  `data/quotes/collector.log`. First collecting run: 2027-01-04 10:15.
