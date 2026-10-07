"""Options-buying strike & expiration screener.

Implements the methodology in options-buying-strike-selection-plan.md (repo root):
expected-move math, delta-to-strike mapping, delta/DTE target bands by timeframe,
and the buyer's screening checklist - for single-leg buys (screen_option_chain /
recommend_options) and for defined-risk debit vertical spreads (screen_debit_spread_chain
/ recommend_debit_spreads). The plan itself doesn't cover spreads (its "Explicit
Non-Goals" section excludes them), so the spread checklist below is this module's own
extension, built from the same EM/delta primitives - not something the plan specifies.
Still out of scope: credit spreads, iron condors, and other premium-SELLING structures.

This is a screening/filtering tool, not a signal generator: it does not predict
direction. It also does not place orders.
"""

import logging
import math
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum

from .client import RobinhoodClient

logger = logging.getLogger(__name__)


class OptionType(str, Enum):
    CALL = "call"
    PUT = "put"


class Timeframe(str, Enum):
    ZERO_DTE = "0dte"
    ONE_TWO_DTE = "1-2dte"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    LEAPS = "leaps"


class Style(str, Enum):
    """Monthly/LEAPS timeframes offer two delta bands in the plan depending on intent."""

    LEVERAGED = "leveraged"
    STOCK_REPLACEMENT = "stock_replacement"


# Plan section 4: buyer delta target bands by timeframe.
_DELTA_BANDS: dict[Timeframe, dict[Style, tuple[float, float]]] = {
    Timeframe.ZERO_DTE: {Style.LEVERAGED: (0.30, 0.50), Style.STOCK_REPLACEMENT: (0.30, 0.50)},
    Timeframe.ONE_TWO_DTE: {Style.LEVERAGED: (0.35, 0.55), Style.STOCK_REPLACEMENT: (0.35, 0.55)},
    Timeframe.WEEKLY: {Style.LEVERAGED: (0.40, 0.60), Style.STOCK_REPLACEMENT: (0.55, 0.70)},
    Timeframe.MONTHLY: {Style.LEVERAGED: (0.30, 0.45), Style.STOCK_REPLACEMENT: (0.60, 0.80)},
    Timeframe.LEAPS: {Style.LEVERAGED: (0.30, 0.50), Style.STOCK_REPLACEMENT: (0.70, 0.85)},
}

# Plan section 4: DTE range considered valid for each timeframe bucket, used to
# pick the nearest available expiration when the caller doesn't specify one.
_DTE_RANGES: dict[Timeframe, tuple[int, int]] = {
    Timeframe.ZERO_DTE: (0, 1),
    Timeframe.ONE_TWO_DTE: (1, 2),
    Timeframe.WEEKLY: (5, 10),
    Timeframe.MONTHLY: (30, 45),
    Timeframe.LEAPS: (270, 400),
}

# EM/ATR-range formulas use sqrt(DTE); a literal DTE=0 would collapse both to 0,
# which would flag every candidate as failing even though same-day contracts are
# this account's most common trade. Clamp to a fraction of a day instead.
_MIN_EFFECTIVE_DTE = 0.3

# Target delta band for the short (sold) leg of a debit vertical spread - this
# module's own extension, not from the plan. Kept lower than the long leg's band
# so the short strike sits further OTM: it caps the payoff and lowers the debit
# without giving away most of the expected move. Same band across styles since
# "leveraged vs stock-replacement" is a long-leg conviction choice, not a
# short-leg one.
_SHORT_LEG_DELTA_BAND: dict[Timeframe, tuple[float, float]] = {
    Timeframe.ZERO_DTE: (0.10, 0.25),
    Timeframe.ONE_TWO_DTE: (0.12, 0.28),
    Timeframe.WEEKLY: (0.15, 0.30),
    Timeframe.MONTHLY: (0.15, 0.35),
    Timeframe.LEAPS: (0.15, 0.35),
}


@dataclass(frozen=True)
class StrikeCandidate:
    strike: float
    delta: float | None
    premium: float
    breakeven: float
    distance_from_spot: float
    pct_of_em: float | None
    implied_volatility: float | None
    verdict: str
    flags: tuple[str, ...]


@dataclass(frozen=True)
class ScreenResult:
    symbol: str
    option_type: OptionType
    expiration_date: str
    dte: int
    spot_price: float
    atm_iv: float | None
    expected_move: float | None
    atr_expected_range: float | None
    em_atr_divergence_pct: float | None
    candidates: list[StrikeCandidate]


@dataclass(frozen=True)
class SpreadCandidate:
    """A defined-risk debit vertical: buy long_strike, sell short_strike, same expiration."""

    long_strike: float
    short_strike: float
    long_delta: float | None
    short_delta: float | None
    net_delta: float | None
    net_debit: float
    width: float
    max_profit: float
    max_loss: float
    breakeven: float
    reward_risk_ratio: float | None
    distance_from_spot: float
    pct_of_em: float | None
    verdict: str
    flags: tuple[str, ...]


@dataclass(frozen=True)
class SpreadScreenResult:
    symbol: str
    option_type: OptionType
    expiration_date: str
    dte: int
    spot_price: float
    atm_iv: float | None
    expected_move: float | None
    atr_expected_range: float | None
    em_atr_divergence_pct: float | None
    candidates: list[SpreadCandidate]


def expected_move(spot_price: float, iv: float, dte: int) -> float:
    """EM = Spot x IV x sqrt(DTE / 365). Plan section 2."""
    effective_dte = max(dte, _MIN_EFFECTIVE_DTE)
    return spot_price * iv * math.sqrt(effective_dte / 365)


def atr_expected_range(atr: float, dte: int) -> float:
    """ATR-based expected range = ATR(14d) x sqrt(DTE). Plan section 2 cross-check."""
    effective_dte = max(dte, _MIN_EFFECTIVE_DTE)
    return atr * math.sqrt(effective_dte)


def compute_atr(historicals: list[dict], period: int = 14) -> float | None:
    """14-day Average True Range from daily OHLC bars (robin_stocks historicals format).

    Returns None if there isn't enough history to compute it.
    """
    if len(historicals) < period + 1:
        return None
    highs = [float(h["high_price"]) for h in historicals]
    lows = [float(h["low_price"]) for h in historicals]
    closes = [float(h["close_price"]) for h in historicals]

    true_ranges = []
    for i in range(1, len(highs)):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        true_ranges.append(tr)

    return sum(true_ranges[-period:]) / period


def target_delta_band(timeframe: Timeframe, style: Style = Style.LEVERAGED) -> tuple[float, float]:
    """Buyer delta target band for a given timeframe/style. Plan section 4."""
    return _DELTA_BANDS[timeframe][style]


def short_leg_target_delta_band(timeframe: Timeframe) -> tuple[float, float]:
    """Target delta band for the short (sold) leg of a debit vertical spread.

    This module's own extension, not from the plan - see the _SHORT_LEG_DELTA_BAND
    comment above for the reasoning.
    """
    return _SHORT_LEG_DELTA_BAND[timeframe]


def breakeven(strike: float, premium: float, option_type: OptionType) -> float:
    """Call breakeven = strike + premium; put breakeven = strike - premium. Plan section 1."""
    if option_type is OptionType.CALL:
        return strike + premium
    return strike - premium


def _dte_for_expiration(expiration_date: str, as_of: date | None = None) -> int:
    as_of = as_of or date.today()
    exp = datetime.strptime(expiration_date, "%Y-%m-%d").date()
    return (exp - as_of).days


def nearest_expiration_for_timeframe(
    expirations: list[str], timeframe: Timeframe, as_of: date | None = None
) -> str | None:
    """Pick the available expiration whose DTE is closest to the target timeframe's DTE range."""
    lo, hi = _DTE_RANGES[timeframe]
    target = (lo + hi) / 2
    scored = []
    for exp in expirations:
        dte = _dte_for_expiration(exp, as_of)
        if dte < 0:
            continue
        scored.append((abs(dte - target), dte, exp))
    if not scored:
        return None
    return min(scored)[2]


def screen_strike(
    *,
    strike: float,
    premium: float,
    delta: float | None,
    implied_volatility: float | None,
    spot_price: float,
    option_type: OptionType,
    em: float | None,
    delta_band: tuple[float, float],
) -> StrikeCandidate:
    """Apply the plan's section-5 buyer's screening checklist to one strike."""
    flags: list[str] = []
    dist = abs(strike - spot_price)
    pct_em = dist / em if em else None
    be = breakeven(strike, premium, option_type)

    if em is not None and dist > em:
        flags.append(f"Strike is {dist / em:.2f}x the expected move (>1x)")

    if delta is None:
        flags.append("Delta unavailable from quote")
    elif not (delta_band[0] <= abs(delta) <= delta_band[1]):
        flags.append(f"Delta {abs(delta):.2f} outside target band {delta_band[0]:.2f}-{delta_band[1]:.2f}")

    if em is not None and abs(be - spot_price) > em:
        flags.append("Breakeven sits beyond the expected move")

    verdict = "Pass" if not flags else f"Flag: {flags[0]}"

    return StrikeCandidate(
        strike=strike,
        delta=delta,
        premium=premium,
        breakeven=be,
        distance_from_spot=dist,
        pct_of_em=pct_em,
        implied_volatility=implied_volatility,
        verdict=verdict,
        flags=tuple(flags),
    )


def _parse_leg(data: dict) -> tuple[float, float | None]:
    """Extract (premium, delta) from one strike's market-data dict.

    Shared by screen_option_chain and screen_debit_spread_chain since both consume
    the same {"delta", "implied_volatility", "mark_price"} shape.
    """
    premium_raw = data.get("mark_price") or data.get("adjusted_mark_price")
    premium = float(premium_raw) if premium_raw is not None else 0.0
    delta_raw = data.get("delta")
    delta = float(delta_raw) if delta_raw is not None else None
    return premium, delta


def screen_debit_spread(
    *,
    long_strike: float,
    short_strike: float,
    long_premium: float,
    short_premium: float,
    long_delta: float | None,
    short_delta: float | None,
    spot_price: float,
    option_type: OptionType,
    em: float | None,
    long_delta_band: tuple[float, float],
    short_delta_band: tuple[float, float],
) -> SpreadCandidate:
    """Screening checklist for one long/short strike pair (this module's own
    extension of the plan's single-leg checklist - see the module docstring).

    Call spread: buy long_strike, sell a higher short_strike.
    Put spread: buy long_strike, sell a lower short_strike.
    """
    flags: list[str] = []
    net_debit = long_premium - short_premium
    width = abs(short_strike - long_strike)
    max_loss = net_debit
    max_profit = width - net_debit
    reward_risk = max_profit / max_loss if max_loss > 0 else None
    # Position's overall directional sensitivity to the underlying - the short
    # leg is sold, so its delta subtracts from the long leg's. Always < the long
    # leg's own delta, which is the point of capping the payoff with a short leg.
    net_delta = (long_delta - short_delta) if long_delta is not None and short_delta is not None else None

    if option_type is OptionType.CALL:
        spread_breakeven = long_strike + net_debit
    else:
        spread_breakeven = long_strike - net_debit

    dist = abs(long_strike - spot_price)
    pct_em = dist / em if em else None

    if em is not None and dist > em:
        flags.append(f"Long strike is {dist / em:.2f}x the expected move (>1x)")

    if long_delta is None:
        flags.append("Long leg delta unavailable")
    elif not (long_delta_band[0] <= abs(long_delta) <= long_delta_band[1]):
        flags.append(
            f"Long delta {abs(long_delta):.2f} outside target band "
            f"{long_delta_band[0]:.2f}-{long_delta_band[1]:.2f}"
        )

    if short_delta is None:
        flags.append("Short leg delta unavailable")
    elif not (short_delta_band[0] <= abs(short_delta) <= short_delta_band[1]):
        flags.append(
            f"Short delta {abs(short_delta):.2f} outside target band "
            f"{short_delta_band[0]:.2f}-{short_delta_band[1]:.2f}"
        )

    if max_loss <= 0:
        flags.append("Net debit is zero or negative - check quotes (stale or crossed market)")
    elif max_profit <= 0:
        flags.append("Net debit exceeds spread width - no profit potential")
    elif reward_risk is not None and reward_risk < 1.0:
        flags.append(f"Reward:risk is {reward_risk:.2f} (<1) - risking more than the spread can pay out")

    if em is not None and abs(spread_breakeven - spot_price) > em:
        flags.append("Breakeven sits beyond the expected move")

    verdict = "Pass" if not flags else f"Flag: {flags[0]}"

    return SpreadCandidate(
        long_strike=long_strike,
        short_strike=short_strike,
        long_delta=long_delta,
        short_delta=short_delta,
        net_delta=net_delta,
        net_debit=net_debit,
        width=width,
        max_profit=max_profit,
        max_loss=max_loss,
        breakeven=spread_breakeven,
        reward_risk_ratio=reward_risk,
        distance_from_spot=dist,
        pct_of_em=pct_em,
        verdict=verdict,
        flags=tuple(flags),
    )


def screen_option_chain(
    *,
    symbol: str,
    option_type: OptionType,
    expiration_date: str,
    spot_price: float,
    atm_iv: float | None,
    atr: float | None,
    strikes_data: dict[float, dict],
    timeframe: Timeframe = Timeframe.ZERO_DTE,
    style: Style = Style.LEVERAGED,
    as_of: date | None = None,
) -> ScreenResult:
    """Pure computation half of the screener - no I/O, no robin_stocks dependency.

    Takes already-fetched market data from ANY source (robin_stocks, the
    Robinhood MCP tools, a saved fixture, ...) and applies the plan's EM math,
    delta/DTE bands, and screening checklist (sections 1-6). `strikes_data` maps
    strike -> {"delta", "implied_volatility", "mark_price"} - the same shape
    RobinhoodClient.get_option_market_data() and the MCP get_option_quotes tool
    both already use, so callers on either side don't need to reshape anything.

    `recommend_options()` below is the robin_stocks-backed convenience wrapper
    around this; call this directly when the data came from somewhere else
    (e.g. an MCP-tool-driven Claude session that has no robin_stocks login).
    """
    dte = _dte_for_expiration(expiration_date, as_of)
    em = expected_move(spot_price, atm_iv, dte) if atm_iv else None
    atr_range = atr_expected_range(atr, dte) if atr is not None else None

    divergence_pct = None
    if em is not None and atr_range:
        divergence_pct = (em - atr_range) / atr_range * 100

    delta_band = target_delta_band(timeframe, style)

    # Only screen strikes within 1.5x EM - matches the plan's own "strike vs EM"
    # check (beyond 1x EM is already a flag) and keeps the candidate list sane.
    strikes = list(strikes_data.keys())
    if em:
        strikes = [s for s in strikes if abs(s - spot_price) <= 1.5 * em]

    candidates = []
    for strike in sorted(strikes, key=lambda s: abs(s - spot_price)):
        data = strikes_data[strike]
        premium_raw = data.get("mark_price") or data.get("adjusted_mark_price")
        premium = float(premium_raw) if premium_raw is not None else 0.0
        delta_raw = data.get("delta")
        delta = float(delta_raw) if delta_raw is not None else None
        iv_raw = data.get("implied_volatility")
        iv = float(iv_raw) if iv_raw is not None else None

        candidates.append(
            screen_strike(
                strike=strike,
                premium=premium,
                delta=delta,
                implied_volatility=iv,
                spot_price=spot_price,
                option_type=option_type,
                em=em,
                delta_band=delta_band,
            )
        )

    return ScreenResult(
        symbol=symbol.upper(),
        option_type=option_type,
        expiration_date=expiration_date,
        dte=dte,
        spot_price=spot_price,
        atm_iv=atm_iv,
        expected_move=em,
        atr_expected_range=atr_range,
        em_atr_divergence_pct=divergence_pct,
        candidates=candidates,
    )


def recommend_options(
    client: RobinhoodClient,
    symbol: str,
    option_type: OptionType,
    timeframe: Timeframe = Timeframe.ZERO_DTE,
    style: Style = Style.LEVERAGED,
    expiration_date: str | None = None,
) -> ScreenResult:
    """robin_stocks-backed screen: fetches everything needed via `client`, then
    delegates the actual computation to screen_option_chain().

    Does not place orders and carries no directional signal of its own -
    direction/thesis (call vs put) is the caller's decision; this only ranks
    strikes/expirations given that decision, per the plan's sections 1-6.
    """
    symbol = symbol.upper()
    spot_price = client.get_quote(symbol).price

    if expiration_date is None:
        expirations = client.get_option_expirations(symbol)
        expiration_date = nearest_expiration_for_timeframe(expirations, timeframe)
        if expiration_date is None:
            raise ValueError(f"No tradable expirations found for {symbol}")

    dte = _dte_for_expiration(expiration_date)
    strikes = client.get_option_strikes(symbol, expiration_date, option_type.value)
    if not strikes:
        raise ValueError(f"No {option_type.value} strikes found for {symbol} {expiration_date}")

    atm_strike = min(strikes, key=lambda s: abs(s - spot_price))
    atm_data = client.get_option_market_data(symbol, expiration_date, atm_strike, option_type.value)
    atm_iv_raw = atm_data.get("implied_volatility")
    atm_iv = float(atm_iv_raw) if atm_iv_raw is not None else None

    historicals = client.get_historicals(symbol, interval="day", span="3month")
    atr = compute_atr(historicals)

    # Estimate EM early so we only fetch per-strike market data for strikes
    # within 1.5x EM, instead of one API call per strike on the whole chain.
    em_estimate = expected_move(spot_price, atm_iv, dte) if atm_iv else None
    if em_estimate:
        strikes = [s for s in strikes if abs(s - spot_price) <= 1.5 * em_estimate]

    strikes_data = {
        strike: client.get_option_market_data(symbol, expiration_date, strike, option_type.value)
        for strike in strikes
    }

    return screen_option_chain(
        symbol=symbol,
        option_type=option_type,
        expiration_date=expiration_date,
        spot_price=spot_price,
        atm_iv=atm_iv,
        atr=atr,
        strikes_data=strikes_data,
        timeframe=timeframe,
        style=style,
    )


def screen_debit_spread_chain(
    *,
    symbol: str,
    option_type: OptionType,
    expiration_date: str,
    spot_price: float,
    atm_iv: float | None,
    atr: float | None,
    strikes_data: dict[float, dict],
    timeframe: Timeframe = Timeframe.ZERO_DTE,
    style: Style = Style.LEVERAGED,
    as_of: date | None = None,
) -> SpreadScreenResult:
    """Pure computation half of the debit-spread screener - no I/O, same
    strikes_data shape as screen_option_chain(). Pairs every viable long leg
    (within 1.5x EM, mirroring the single-leg prefilter) against every strike
    further OTM in the spread's direction, and screens each pair with
    screen_debit_spread(). Candidates are sorted Pass-first, then by
    reward:risk descending.
    """
    dte = _dte_for_expiration(expiration_date, as_of)
    em = expected_move(spot_price, atm_iv, dte) if atm_iv else None
    atr_range = atr_expected_range(atr, dte) if atr is not None else None

    divergence_pct = None
    if em is not None and atr_range:
        divergence_pct = (em - atr_range) / atr_range * 100

    long_band = target_delta_band(timeframe, style)
    short_band = short_leg_target_delta_band(timeframe)

    strikes = sorted(strikes_data.keys())
    long_candidates = strikes if not em else [s for s in strikes if abs(s - spot_price) <= 1.5 * em]

    candidates: list[SpreadCandidate] = []
    for long_strike in long_candidates:
        long_premium, long_delta = _parse_leg(strikes_data[long_strike])

        for short_strike in strikes:
            if option_type is OptionType.CALL and short_strike <= long_strike:
                continue
            if option_type is OptionType.PUT and short_strike >= long_strike:
                continue

            short_premium, short_delta = _parse_leg(strikes_data[short_strike])

            candidates.append(
                screen_debit_spread(
                    long_strike=long_strike,
                    short_strike=short_strike,
                    long_premium=long_premium,
                    short_premium=short_premium,
                    long_delta=long_delta,
                    short_delta=short_delta,
                    spot_price=spot_price,
                    option_type=option_type,
                    em=em,
                    long_delta_band=long_band,
                    short_delta_band=short_band,
                )
            )

    candidates.sort(key=lambda c: (c.verdict != "Pass", -(c.reward_risk_ratio or 0)))

    return SpreadScreenResult(
        symbol=symbol.upper(),
        option_type=option_type,
        expiration_date=expiration_date,
        dte=dte,
        spot_price=spot_price,
        atm_iv=atm_iv,
        expected_move=em,
        atr_expected_range=atr_range,
        em_atr_divergence_pct=divergence_pct,
        candidates=candidates,
    )


def recommend_debit_spreads(
    client: RobinhoodClient,
    symbol: str,
    option_type: OptionType,
    timeframe: Timeframe = Timeframe.ZERO_DTE,
    style: Style = Style.LEVERAGED,
    expiration_date: str | None = None,
) -> SpreadScreenResult:
    """robin_stocks-backed debit-spread screen: fetches everything via `client`,
    then delegates to screen_debit_spread_chain(). Mirrors recommend_options()'s
    fetch-then-delegate shape.
    """
    symbol = symbol.upper()
    spot_price = client.get_quote(symbol).price

    if expiration_date is None:
        expirations = client.get_option_expirations(symbol)
        expiration_date = nearest_expiration_for_timeframe(expirations, timeframe)
        if expiration_date is None:
            raise ValueError(f"No tradable expirations found for {symbol}")

    dte = _dte_for_expiration(expiration_date)
    strikes = client.get_option_strikes(symbol, expiration_date, option_type.value)
    if not strikes:
        raise ValueError(f"No {option_type.value} strikes found for {symbol} {expiration_date}")

    atm_strike = min(strikes, key=lambda s: abs(s - spot_price))
    atm_data = client.get_option_market_data(symbol, expiration_date, atm_strike, option_type.value)
    atm_iv_raw = atm_data.get("implied_volatility")
    atm_iv = float(atm_iv_raw) if atm_iv_raw is not None else None

    historicals = client.get_historicals(symbol, interval="day", span="3month")
    atr = compute_atr(historicals)

    # Keep strikes within 1.5x EM of spot on both sides - covers viable long legs
    # AND the short legs a bit further out that pair with them.
    em_estimate = expected_move(spot_price, atm_iv, dte) if atm_iv else None
    if em_estimate:
        strikes = [s for s in strikes if abs(s - spot_price) <= 2.0 * em_estimate]

    strikes_data = {
        strike: client.get_option_market_data(symbol, expiration_date, strike, option_type.value)
        for strike in strikes
    }

    return screen_debit_spread_chain(
        symbol=symbol,
        option_type=option_type,
        expiration_date=expiration_date,
        spot_price=spot_price,
        atm_iv=atm_iv,
        atr=atr,
        strikes_data=strikes_data,
        timeframe=timeframe,
        style=style,
    )


def format_table(result: ScreenResult) -> str:
    """Render a ScreenResult as the plan's section-6 style markdown table."""
    iv_line = f"ATM IV: {result.atm_iv:.1%}" if result.atm_iv is not None else "ATM IV: n/a"
    lines = [
        f"# {result.symbol} {result.option_type.value.upper()} candidates "
        f"- {result.expiration_date} ({result.dte} DTE)",
        f"Spot: ${result.spot_price:.2f}  {iv_line}",
    ]
    if result.expected_move is not None:
        lines.append(f"Expected move: ${result.expected_move:.2f}")
    if result.atr_expected_range is not None:
        lines.append(f"ATR-based range: ${result.atr_expected_range:.2f}")
    if result.em_atr_divergence_pct is not None:
        lines.append(f"EM/ATR divergence: {result.em_atr_divergence_pct:+.1f}%")
    if not result.candidates:
        lines.append("\nNo strikes within 1.5x the expected move - nothing to show.")
        return "\n".join(lines)

    lines.append("")
    lines.append("| Strike | Delta | Premium | Breakeven | Dist. from Spot | % of EM | IV | Verdict |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for c in result.candidates:
        delta_s = f"{c.delta:.2f}" if c.delta is not None else "n/a"
        pct_em_s = f"{c.pct_of_em:.0%}" if c.pct_of_em is not None else "n/a"
        iv_s = f"{c.implied_volatility:.1%}" if c.implied_volatility is not None else "n/a"
        lines.append(
            f"| {c.strike:.2f} | {delta_s} | ${c.premium:.2f} | ${c.breakeven:.2f} | "
            f"${c.distance_from_spot:.2f} | {pct_em_s} | {iv_s} | {c.verdict} |"
        )

    return "\n".join(lines)


def format_spread_table(result: SpreadScreenResult) -> str:
    """Render a SpreadScreenResult as a markdown table, mirroring format_table()'s style."""
    iv_line = f"ATM IV: {result.atm_iv:.1%}" if result.atm_iv is not None else "ATM IV: n/a"
    spread_kind = "call debit spread" if result.option_type is OptionType.CALL else "put debit spread"
    lines = [
        f"# {result.symbol} {spread_kind} candidates - {result.expiration_date} ({result.dte} DTE)",
        f"Spot: ${result.spot_price:.2f}  {iv_line}",
    ]
    if result.expected_move is not None:
        lines.append(f"Expected move: ${result.expected_move:.2f}")
    if result.atr_expected_range is not None:
        lines.append(f"ATR-based range: ${result.atr_expected_range:.2f}")
    if result.em_atr_divergence_pct is not None:
        lines.append(f"EM/ATR divergence: {result.em_atr_divergence_pct:+.1f}%")
    if not result.candidates:
        lines.append("\nNo spread candidates within range - nothing to show.")
        return "\n".join(lines)

    lines.append("")
    lines.append(
        "| Long | Short | L.Delta | S.Delta | Net Δ | Debit | Max Profit | Max Loss | "
        "R:R | Breakeven | % of EM | Verdict |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for c in result.candidates:
        ld_s = f"{c.long_delta:.2f}" if c.long_delta is not None else "n/a"
        sd_s = f"{c.short_delta:.2f}" if c.short_delta is not None else "n/a"
        nd_s = f"{c.net_delta:.2f}" if c.net_delta is not None else "n/a"
        rr_s = f"{c.reward_risk_ratio:.2f}" if c.reward_risk_ratio is not None else "n/a"
        pct_em_s = f"{c.pct_of_em:.0%}" if c.pct_of_em is not None else "n/a"
        lines.append(
            f"| {c.long_strike:.2f} | {c.short_strike:.2f} | {ld_s} | {sd_s} | {nd_s} | "
            f"${c.net_debit:.2f} | ${c.max_profit:.2f} | ${c.max_loss:.2f} | {rr_s} | "
            f"${c.breakeven:.2f} | {pct_em_s} | {c.verdict} |"
        )

    return "\n".join(lines)
