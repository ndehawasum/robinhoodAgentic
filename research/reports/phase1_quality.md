# Phase 1 data quality report

Generated 2026-12-28 16:32.

| Check | Result | Detail |
|---|---|---|
| 1. Holdout guard | PASS | 0 rows inside holdout A (2022 kept as warm-up only) |
| 2. Bars consistent | PASS | high below body 0, low above body 0, duplicates 0, prices <= 0 0, zero-volume rows 0 |
| 2b. Returns never span gaps or entity starts | PASS | 0 valid returns span a gap > 5 sessions or an entity start |
| 3. Survivorship | PASS | known delisted missing: none; entities ending per year: {'2022': 1116, '2023': 1383, '2024': 1322, '2025': 1046, '2026': 758}; mean entities/day by year: {'2022': 7157, '2023': 6718, '2024': 6258, '2025': 6000, '2026': 5720} (ETFs and other non-common securities excluded) |
| 3b. No ticker holds a second copy of another | PASS | ticker groups sharing >= 5 identical bars: 0 (e.g. []) |
| 4. Every move > 50% labelled | PASS | unlabelled 0; labels {'volume_confirmed': 10385, 'review': 2930, 'spike_reversal': 1536, 'extreme_unconfirmed': 104, 'split_mismatch': 21} |
| 4b. Valid moves > +300% are volume-confirmed | PASS | valid returns > +300%: 305 by label {'volume_confirmed': 305} |
| 5. Total return matches Alpaca over 20 sessions | PASS | 6 of 493,669 20-session blocks (price > $5) differ from Alpaca's adjusted return by > 1% (0.001%); median gap 0.00003 |
| 6. ETF factors cover every dev session | PASS | 939 dev sessions; ETFs with gaps: none |

## Cleaning counts

| Item | Count |
|---|---|
| raw_rows | 13,209,957 |
| raw_symbols | 17,262 |
| duplicate_rows_dropped | 405,171 |
| duplicate_tickers_dropped | 801 |
| zero_volume_rows_dropped | 667,083 |
| off_calendar_rows_dropped | 0 |
| entities | 17,963 |
| entity_breaks_gap | 1,224 |
| entity_breaks_security | 69 |
| security_events_same_company | 484 |
| total_return_rows_nonpositive | 1,213 |
| dividend_adjustments_applied | 146,519 |
| adjustments_without_ca_event | 3,236 |
| spin_off_split_only_returns_voided | 8 |
| returns_from_split_only_closes | 18,811 |
| spike_reversal_back_days_voided | 1,469 |
| big_moves_volume_confirmed | 10,385 |
| big_moves_review | 2,930 |
| big_moves_spike_reversal | 1,536 |
| big_moves_extreme_unconfirmed | 104 |
| big_moves_split_mismatch | 21 |
| rows | 12,137,703 |
| symbols | 16,670 |
| valid_returns | 12,099,748 |
