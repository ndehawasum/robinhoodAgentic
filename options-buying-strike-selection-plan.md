# Options Buying Plan: Delta, Theta & Strike Selection Framework

**Purpose:** A methodology for selecting strikes and expirations when *buying* calls or puts (not selling premium). Intended to be handed to a coding assistant to build a screener/calculator that applies this logic to live option chains.

---

## 1. Core Principle

When buying options, the goal is different from selling: you need the underlying to move **beyond your breakeven** before expiration, not just stay inside a range. Strike selection should therefore answer:

> "How far does this need to move, does the expected-move math give it a realistic chance, and does my delta/DTE combo avoid excessive theta bleed?"

Breakeven:
- Call breakeven = strike + premium paid
- Put breakeven = strike − premium paid

---

## 2. Step 1 — Compute Expected Move (EM) for the target expiration

**Formula:**
```
EM = Spot Price × IV × sqrt(DTE / 365)
```
- `Spot Price`: current underlying price
- `IV`: implied volatility for that specific expiration (pull from the option chain for that expiration — not a blended index like VIX; term structure varies by DTE)
- `DTE`: days to expiration

**Cross-check with ATR:**
```
ATR-based Expected Range = ATR(14-day) × sqrt(DTE)
```
If the IV-based EM and ATR-based range diverge significantly, flag it — it usually means the market is pricing in a catalyst (earnings, macro event) that historical price action doesn't reflect.

**Tool requirement:** For a given ticker and expiration date, output:
- Spot price
- ATM IV for that expiration
- 14-day ATR
- EM (IV-based)
- Expected Range (ATR-based)
- Divergence % between the two

---

## 3. Step 2 — Map Target Delta to Strike Distance

Delta approximates probability of finishing beyond a point. Use the normal distribution to convert a target delta into a distance from spot, expressed as a multiple of EM:

| Target Delta | Distance from spot (× EM) | Direction |
|---|---|---|
| 0.50 | 0 (ATM) | — |
| 0.40 | ~0.25× EM | OTM |
| 0.30 | ~0.52× EM | OTM |
| 0.20 | ~0.84× EM | OTM |
| 0.16 | ~1.0× EM | OTM |
| 0.65 | ~0.39× EM | ITM |
| 0.75 | ~0.67× EM | ITM |

**Tool requirement:** Given an EM and a target delta, calculate the implied strike distance, then find the nearest available strike on the actual chain and pull its real (quoted) delta to confirm alignment — the table above is an approximation, not a substitute for the chain's actual Greeks.

---

## 4. Step 3 — Target Delta & DTE Bands by Timeframe (Buyer-Specific)

| Timeframe | DTE | Buyer Delta Target | Reasoning |
|---|---|---|---|
| 0DTE | 0–1 | 0.30–0.50 | Needs to already be close to the money; gamma dominates |
| 1–2DTE | 1–2 | 0.35–0.55 | Still gamma-dominated, slightly more room |
| Weekly | 5–10 | 0.40–0.60 (or 0.55–0.70 for less theta/IV-crush exposure) | Enough time for a thesis to develop |
| Monthly | 30–45 | 0.60–0.80 (stock-replacement) or 0.30–0.45 (leveraged) | Most theta-efficient zone; choose based on conviction vs. capital efficiency |
| LEAPS | 270–365+ | 0.70–0.85 (stock-replacement) or 0.30–0.50 (speculative) | Theta nearly irrelevant; strike choice driven by capital efficiency vs. leverage |

**Rule of thumb for DTE vs. thesis:** DTE should be at least 2–3× the amount of time you expect the move to take, so theta decay doesn't erase the move before it develops.

---

## 5. Step 4 — Buyer's Screening Checklist (per candidate trade)

| Check | Pass condition |
|---|---|
| Strike vs. EM | Strike distance ≤ 1× EM (avoid strikes beyond 1×EM unless a specific catalyst justifies it) |
| Delta | Falls within the target band for the chosen timeframe (Section 4) |
| DTE vs. thesis | DTE ≥ 2–3× expected time for the move to play out |
| IV level | Prefer lower/normal IV rank or percentile — avoid overpaying for the same EM |
| IV vs. ATR agreement | Flag if IV-implied EM is much larger than ATR-implied range (possible IV crush risk, e.g. pre-earnings) |
| Breakeven vs. EM | Breakeven should sit at or inside the expected move for the chosen DTE, not beyond it |

---

## 6. Suggested Screener Output Format

For a given ticker, expiration, and direction (call/put), the tool should output a ranked table:

| Strike | Delta | Premium | Breakeven | Distance from Spot | % of EM | IV | IV Rank/Percentile | Verdict |
|---|---|---|---|---|---|---|---|---|

"Verdict" = Pass/Flag based on the Section 5 checklist, with the specific failing condition noted (e.g., "Flag: breakeven exceeds 1.2× EM").

---

## 7. Data Inputs the Tool Will Need

- Live or delayed option chain (strikes, bid/ask/mid premium, delta, IV) per expiration
- Spot price
- 14-day ATR (from historical price data)
- IV rank or IV percentile (52-week) if available, for the overpaying check
- Optionally: upcoming earnings date, to flag IV crush risk automatically

---

## 8. Explicit Non-Goals

- This is not a signal generator — it does not predict direction. Direction/thesis comes from the trader.
- This does not currently cover credit spreads, iron condors, or other premium-selling structures (deferred until account size supports selling strategies).
- This is a screening/filtering framework, not a guarantee of profitability — expected move math describes market-implied probability, not certainty.

---

## 9. Worked Reference Example (SPY, illustrative)

Spot ≈ $770, IV proxy (VIX) ≈ 14.5%, ATR ≈ $7/day

| Timeframe | EM | Target Delta | Distance | Illustrative Call Strike |
|---|---|---|---|---|
| 0DTE | $5.85 | 0.40–0.50 | $0–1.5 | 770–772 |
| 1–2DTE | $8.30 | 0.35–0.45 | $1–3 | 771–773 |
| Weekly | $15.45 | 0.40–0.55 | $0–3 | 770–773 |
| Monthly | $32.00 | 0.60–0.70 (ITM) or 0.35–0.45 (leverage) | -$16 to -10 / $8–10 | 754–760 or 778–780 |
| LEAPS | $111.65 | 0.70–0.80 | -$85 to -65 | 685–705 |

Note: this example used VIX as a flat IV proxy across all expirations, which is a simplification — real term structure should be pulled per-expiration from the actual chain.
