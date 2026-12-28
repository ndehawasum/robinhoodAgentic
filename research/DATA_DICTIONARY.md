# Data dictionary

Each column lists **when it becomes known**. A feature computed for the close of day T may only use
columns known by then. All files live in `research/data/` (git-ignored) and are rebuilt by the
commands shown.

## `panel_daily.parquet` (`python -m fr.clean`)

One row per entity per session it traded. Zero-volume placeholder bars are removed, and so is the
second copy of a renamed company: rows with the same date and OHLCV under two tickers (at least 5
for the pair) are kept only under the ticker with the longer history (FB → META, SQ → XYZ).

| Column | Meaning | Known |
|---|---|---|
| `entity_id` | `SYMBOL#k`: the k-th distinct security to trade under this ticker. A new entity starts after more than 20 sessions with no trade, or when a CUSIP change or worthless removal comes with a price jump above 50%. A CUSIP change with a continuous price stays the same entity | at the entity's first bar |
| `symbol` | ticker as Alpaca files it today. A renamed company's earlier history sits under its new ticker (e.g. META before 2022-06-09) | always |
| `date` | session date, New York | — |
| `session` | index of the date in the trading calendar (days SPY traded) | — |
| `open, high, low, close` | split-adjusted prices, SIP feed. **Not dividend-adjusted.** Use them for price-based features | open: 09:30 of `date`; the rest at 16:00 |
| `volume` | split-adjusted shares, so `close × volume` equals the raw dollar volume (checked on 2,337 splits) | 16:00 |
| `close_tr, open_tr` | Alpaca adjustment=all prices (splits + dividends + spin-offs). **Rounded to the cent and re-based at download time, so don't compute returns from them directly.** Negative values (JTAI, LDTC) are set to empty | 16:00 / 09:30 |
| `div_factor` | the day's change in `close_tr / close` on a dividend/spin-off ex-date (or a change > 0.5%); 1.0 on other days | 09:30 of `date` (ex-date known in advance) |
| `ret_1d` | total return: `(close / prev close) × div_factor − 1` within the entity; empty after a gap of more than 5 sessions | 16:00 |
| `ret_source` | `all` when adjusted closes exist for both days, else `split` (0.15% of valid returns) | — |
| `ret_valid` | False when `ret_1d` is empty, when it's a split-only return on a spin-off date, when labelled `split_mismatch`, `spike_reversal` or `extreme_unconfirmed`, or on the day after a `spike_reversal` | see the note below |
| `move_label` | for moves above ±50% only: `volume_confirmed`, `review`, `spike_reversal`, `extreme_unconfirmed`, `split_mismatch` | see the note below |

**Phase 2/3 targets** must be total returns built the same way. For entry at open T+1 and exit at
close T+10: `close[T+10] / open[T+1] × Π div_factor[T+2..T+10] − 1`. A dividend going ex on T+1 is
already out of the T+1 open price, so it's excluded. Call `fr.holdout.assert_unlocked` on the
**exit** date.

**Cleaning-only rules that use the future.** These decide which returns are trusted as targets.
They must never be inputs, because a model couldn't have known them on day T:
- `spike_reversal` and the voided day after it use the next session.
- `split_mismatch` looks up to 3 sessions either side of the split.
- `extreme_unconfirmed` uses corporate actions within 3 sessions either side.
- The duplicate rule keeps the ticker with the longer history, which is known only after the fact.

## `universe_monthly.parquet` (`python -m fr.universe`)

| Column | Meaning | Known |
|---|---|---|
| `month` | first day of the month the list applies to | — |
| `entity_id, symbol` | as above | — |
| `rank` | 1 = highest mean dollar volume over the 20 sessions before the month | close of the last session before the month |
| `adv` | that mean dollar volume | same |
| `raw_close` | unadjusted close on the last session before the month (the ≥ $5 filter) | same |
| `classified` | False when the symbol came only from the ticker scan and has no Alpaca asset record. Reviewed funds among them are excluded through `overrides/non_common.csv` | — |
| `no_raw_above_cutoff` | entities that would have ranked but had no raw price that day (0–4 per month) | — |

## Other files

| File | Source | Notes |
|---|---|---|
| `corporate_actions.parquet` | Alpaca `/v1/corporate-actions`, 2021-07 → 2026-09 | dividends, splits, mergers, name changes, worthless removals. Use `ex_date` / `process_date` as the known date |
| `delisted_candidates.csv` | derived from corporate actions | tickers the asset list lacked |
| `delisted_daily/`, `scan_daily/` | Alpaca daily bars | the missing delisted stocks, merged into the panel by `fr.clean` |
| `etf_daily/split_*`, `etf_daily/all_*` | Alpaca | SPY, QQQ, IWM and 11 sector ETFs; `all` includes dividends |
| `daily_all/` | Alpaca, adjustment=all | source of `close_tr`/`open_tr` and `div_factor` |
| `daily_raw/` | Alpaca, adjustment=raw | prices as quoted that day, for price filters |
| `big_moves.csv` | `fr.clean` | every labelled move, for review |
| News (in `Setup-PlayBook/.../news/`) | Alpaca/Benzinga | `first_published_at` (UTC) is the known time. Rows after 2026-09-30 must go through `fr.holdout.drop_locked` |

## Known limitations

- **Scan-only symbols aren't classified.** ETFs and stocks that delisted without a corporate action
  are found by the scan, but nothing says which are ETFs. The universe report counts how many reach
  the top 1,000.
- **Survivorship is closed only for exchange-listed trading.** After a stock moves to OTC (e.g.
  SIVB → SIVBQ), its later prices aren't in SIP data. The last listed price is the last
  observation, and the remaining loss to zero isn't captured.
- **No point-in-time options list before 2024.** The "must have listed options" rule can only be
  applied from Feb 2024, when Alpaca's options data starts.
