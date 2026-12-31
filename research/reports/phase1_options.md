# Phase 1 options check: straddle vs IV

Sample: 139 weekly sample days, 2024-02-07 → 2026-09-30; 139,000 universe stock-days.

| Item | Value |
|---|---|
| Stock-days with 4 legs chosen | 137,197 (98.7% of universe) |
| … with a straddle expected move | 93,143 (67.0%) |
|   … from both strikes, interpolated to the price | 52,364 (37.7%) |
|   … from one fully priced strike only (fallback) | 40,779 (29.3%) |
| … with every leg trading in the last 30 min (IV usable) | 11,435 (8.2%) |
| Median straddle expected move (10 sessions) | 5.64% |
| IV move / straddle move, median (IQR) | 0.998 (0.990–1.001) |
| Share where they differ by > 10% | 2.4% |
| Rank correlation across stocks | 0.998 |
| Median move, fallback rows / interpolated rows | 0.92 |

The IV and straddle columns agree almost exactly because the IV is inverted from the same leg prices
(an at-the-money straddle is about 0.8·σ·√T·S). That checks the pricing and time-scaling code; it is not
independent evidence for either measure. The finding that matters is coverage: the IV needs every leg to
trade in the last 30 minutes, which happens on far fewer stock-days than a daily price for each leg.

## By year

| Year | Stock-days | Priced | All legs near close | Median straddle move |
|---|---|---|---|---|
| 2024 | 46,379 | 68.7% | 8.7% | 4.85% |
| 2025 | 52,345 | 69.0% | 8.6% | 5.72% |
| 2026 | 38,473 | 65.5% | 7.6% | 6.80% |

