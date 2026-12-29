# Phase 1: Data inventory and cleaning (2026-12-28)

What we have, what's wrong with it, and what has to be fixed before any factor work. The numbers
come from profiling the existing Setup Playbook downloads. No data has been changed yet.

## 1. What exists

| Data | Source | Coverage | Notes |
|---|---|---|---|
| Daily stock bars | Alpaca SIP, split-adjusted | 2022-01-03 → 2026-09-30, 1,190 trading days, **5,836 symbols, 5.78M rows** | two downloads (`data/`, `data_oos/`) that agree exactly where they overlap (2.58M rows, 0 close mismatches > 0.5%) |
| Minute bars | Alpaca SIP | 24,423 files, gap days and setup days only | not a full panel, so it's not used for cross-sectional factors |
| News headlines | Alpaca (Benzinga) | 760,598 headlines, 4,187 symbols, 2012 → **2026-10-05** | the last 5 days fall in locked holdout A and must be filtered out |
| Asset list | Alpaca `/v2/assets` | 13,235 active + 2,631 inactive | inactive list is incomplete (see issue 1) |
| Options bars | Alpaca `/v1beta1/options/bars` | **from Feb 2024 only**. A 2022 request returned nothing | OHLC + volume + VWAP. Trade prices, not bid/ask |
| Options quotes (bid/ask) | Alpaca | **not available** on the current plan (historical quotes endpoint returned 404) | spread costs will have to be assumed |
| Options bars | Robinhood MCP `get_option_historicals` | expired contracts back to at least 2022 | no volume, junk prints (lows of $0.01 on normal days), MCP-only so it can't be scripted. Use only as a cross-check |
| Corporate actions | Alpaca `/v1/corporate-actions` | dividends, splits, mergers, name changes | works; not downloaded yet |
| Fundamentals | SEC EDGAR (free API) / Robinhood MCP | not downloaded | needed for value/quality factors; EDGAR filing dates make it point-in-time |

## 2. Problems found

### Issue 1: Survivorship bias (severity: blocks everything)
The panel is **mostly survivors.** Symbols per day rise steadily from ~4,500 (2022) to ~5,600
(2026), but only ~200 symbols ever stop trading. Real US listings lose hundreds of names a year.

Proof: **Twitter (TWTR), SVB (SIVB), First Republic (FRC), Activision (ATVI), Splunk (SPLK),
US Steel (X) and Hess (HES) are all missing**, yet Alpaca returns full bar histories for every one
of them when asked by symbol. They're missing because Alpaca's asset list drops many delisted
tickers, and the downloader only fetched symbols on that list. In a random sample of 30 of the
806 inactive common stocks with no bars, none had bars in 2022–2026. So the inactive list doesn't
cover the delistings that matter.

Impact: the stocks that collapsed or got acquired vanish from the data. That makes every
backtest, including the old playbook ones, look better than reality. The playbook already showed
no edge, so this only makes that conclusion stronger.

**Fix:** build the list of delisted tickers from Alpaca corporate actions (cash mergers, stock
mergers, worthless removals, name changes; 2022–2026), fetch their bars by symbol, and check the
result against a list of known delistings. Test: symbols per day should no longer drift steadily
upward, and the known names must be present.

### Issue 2: Ticker reuse and stale bars (blocks return calculations)
138,938 rows have **zero volume**, 112,901 of them are flat bars (open = high = low = close), across
1,322 symbols. These are placeholder bars, not trades. They hide ticker reuse:

| Symbol | What the data shows | Fake return |
|---|---|---|
| LINE | flat $0.18 on zero volume → $80.78 on 14M shares (2024-07-25 IPO of a new company) | +44,778% |
| DXF | flat $0.088 → $29.00 | +32,705% |
| WW | flat $0.25 → $40.00 (relisting after bankruptcy) | +15,926% |
| AKTS | → $22.40 | +60,115% |

**Fix:** zero-volume bars become "no trade" (no price observation). A symbol's history is split
into separate **entities** where a long stale run or a gap ends with a price jump. Tests: no return
spans a stale run, and no one-day return above +300% without a corporate action.

### Issue 3: Bad prints and adjustment errors
5,037 daily moves above ±50%. Most are real (biotech readouts, squeezes), but some aren't. Example:
**ZDAI 168 → 1,717 → 26** in two days, a spike that reverses the next day. There's no splits file
in the existing downloads to check against.

**Fix:** cross-check every move above ±50% against corporate actions (reverse splits especially).
Flag spikes that fully reverse the next day as suspect, and **keep real moves.** Test: every
remaining move above 50% is either matched to a corporate action, confirmed by heavy volume, or
listed in a review file.

### Issue 4: No ETFs (blocks the market and sector factors)
SPY, QQQ and IWM aren't in the data because the downloader keeps common stocks only.

**Fix:** fetch SPY, QQQ, IWM and the 11 sector ETFs (XLK, XLF, XLV, XLE, XLI, XLY, XLP, XLU, XLB,
XLRE, XLC).

### Smaller items
- **Prices aren't adjusted for dividends.** That's small over 10 days, but it matters for
  high-yield stocks. Fix: add dividends from corporate actions to make total returns.
- **43 symbols have gaps over 10 calendar days** (halts, or coverage holes). Flag them and don't
  compute returns across a gap.
- **Holdout leakage risk:** the news data runs to 2026-10-05. The loader guard must cut it off at
  2026-09-30.

## 3. Phase 1 exit checks (all must pass)

1. Holdout guard: no loader returns dates inside a locked period (`tests/test_holdout.py`).
2. Price bars are consistent (each bar's high is the highest price in it, its low the lowest), no
   duplicates, no prices ≤ 0, no returns spanning stale or gap rows.
3. Survivorship: the known delisted names are present, and the share of names that die each year
   is plausible.
4. Every one-day move above ±50% is explained or listed for review. Nothing is silently dropped.
5. Total-return series agree with split-only series except on dividend dates.
6. ETF factors are present for every development date.
7. A data dictionary covers every column and the time each becomes known.
8. You've read the quality report and signed off.

---

## 4. Results after cleaning (2026-12-28)

All automated exit checks pass (`reports/phase1_quality.md`, rebuilt by `python -m fr.clean && python -m fr.validate`).
26 unit tests pass (`python -m pytest research/tests -q`).

| | Before | After |
|---|---|---|
| Symbols | 5,836 (survivors only) | 16,670 symbols / 17,963 entities |
| Rows | 5.78M | 12.14M (12.10M valid returns) |
| Known delisted names (TWTR, SIVB, FRC, SBNY, ATVI, SPLK, X, HES, PXD, VMW, WE) | 0 of 11 | 11 of 11 |
| Top-1,000 members that later stopped trading | n/a | 334 of 2,148 |
| Common stocks trading per day, 2022 → 2026 | ~4,500 → ~5,600 (rising: survivors only) | 7,157 → 5,720 (falling, as real US listings did) |
| Net symbols added (after removing renamed copies; ETFs excluded) | — | 4,476 (3,010 from corporate actions, 1,466 from the scan) |

**How the gaps were closed**
1. **Survivorship:** delisted tickers taken from corporate actions, plus a scan of every 1–4 letter
   ticker on the SIP feed, which found SVB and Signature Bank. After duplicates and ETFs are
   removed, that's 4,476 net new symbols.
2. **Renamed companies** fetched twice (FB = META, SQ = XYZ): 405,171 duplicate rows under 801 old
   tickers removed.
3. **Ticker reuse:** 1,224 entity breaks after more than 20 silent sessions, plus 69 where a CUSIP
   change came with a price jump. 484 CUSIP changes with a continuous price stay one company.
4. **Returns are total returns,** so dividends and spin-offs (HON, DD) no longer show as crashes.
   Alpaca's adjusted prices are rounded to the cent, which makes the adjustment ratio jitter on half
   of all days. So the adjustment is applied only on 146,519 dividend/spin-off ex-dates, plus 3,236
   days where the ratio moved more than 0.5%. Compounded over 20 sessions, the result matches
   Alpaca's adjusted return to within 1% in all but 6 of 493,669 blocks. 0.15% of returns fall back
   to split-only closes, and 1,213 negative adjusted closes from Alpaca (JTAI, LDTC) are ignored.
5. **Big moves:** of 14,975 moves above ±50%, 1,536 spike reversals (plus 1,469 reversal days),
   104 unconfirmed moves above +300% and 21 unadjusted splits are voided. Every other move is kept.
   **Inside the top-1,000 universe there are only 82 such moves** (75 volume-confirmed, 6 review,
   1 spike), so most of the mess sits in micro-caps we don't trade.
6. **Unclassified symbols:** 292 universe names came only from the scan. On review, nearly all are
   real stocks that were later acquired or delisted (EA, JNPR, WBA, K ...). Six funds (RSX, XXXX,
   FNGA, ZVV, ZZK, FLZH) are excluded through `overrides/non_common.csv`.

An independent review (a separate agent reading the code against the real data) found the
duplicate, spin-off, split-direction, reversal-day and CUSIP problems. All were fixed, and each
fix has a test.

## 5. Options and news (done 2026-12-28)

### Options: straddle vs IV ([reports/phase1_options.md](reports/phase1_options.md))

- 139 weekly sample days, 2024-02-07 → 2026-09-30. Legs were chosen for 98.7% of universe stock-days.
- A straddle expected move exists on **67%** of universe stock-days: 38% interpolated from both
  strikes, plus 29% from a fallback that uses the one fully priced strike when the other is missing a
  leg (`em_method = "single"`). Fallback rows have a median move 0.92× the interpolated rows. That's
  partly a different mix of stocks, so Phase 2 keeps `em_method` as a column and checks results both
  ways. The IV version needs every leg to trade in the last 30 minutes, which happens on only **8%**.
  That's the main reason the straddle is the primary measure.
- The IV and straddle values agree almost perfectly (ratio ≈ 1.00). That's expected, because the IV is
  inverted from the same prices. It checks the code; it is not independent support for either measure.
- **Limitation:** Alpaca won't list option contracts for underlyings it no longer carries (delisted
  names), so options coverage leans toward survivors. Phase 2 must treat a missing expected move as
  missing, not as "low", and Phase 5 may need OCC symbols built by hand for delisted names.

### News ([reports/phase1_news.md](reports/phase1_news.md))

- 1.18M headlines matched to an entity. `known_session` is the first close at or after publish time,
  so a feature at the close of T uses only headlines with `known_session <= T`. About 10% of headlines
  are recaps ("shares jump…").
- **Alpaca's news API now only serves news from about 2026-04-29 onward.** Earlier dates return
  nothing. So two gaps can't be filled from Alpaca:
  - 2026-01-12 → 2026-02-22: no headlines for any stock (6 weeks).
  - Stocks that later stopped trading: news in **5%** of their stock-months vs **92%** for survivors.
    They were never downloaded while the history was available.
- **Consequence:** any news-based feature (count, presence, recap share) would effectively tell a
  model which stocks survive. News is **not usable** in Phase 2–3 until this is fixed, either with
  another source or by restricting it to a documented sensitivity check. Price and volume features
  are unaffected.

### Still open

- Decide what to do about news (see above).
- **Target builder** for Phase 2/3 must call `holdout.assert_unlocked` on the target **end** date
  (T+10), not only on T.
- ~~Your sign-off on this report (exit check 8).~~ **Signed off by the user on 2026-12-28.**
