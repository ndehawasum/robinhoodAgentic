from datetime import date, timedelta

import pytest

from robinhood_agentic.client import Quote
from robinhood_agentic.strike_selection import (
    OptionType,
    Style,
    Timeframe,
    atr_expected_range,
    breakeven,
    compute_atr,
    expected_move,
    format_spread_table,
    format_table,
    nearest_expiration_for_timeframe,
    recommend_debit_spreads,
    recommend_options,
    screen_debit_spread,
    screen_debit_spread_chain,
    screen_option_chain,
    screen_strike,
    short_leg_target_delta_band,
    target_delta_band,
)


def test_expected_move_basic():
    # spot=100, iv=0.20, dte=30 -> 100 * 0.20 * sqrt(30/365)
    em = expected_move(100.0, 0.20, 30)
    assert em == pytest.approx(5.73, abs=0.01)


def test_expected_move_clamps_zero_dte():
    # 0DTE must not collapse to 0 - this account trades 0DTE most often.
    em = expected_move(100.0, 0.20, 0)
    assert em > 0


def test_atr_expected_range_clamps_zero_dte():
    assert atr_expected_range(2.0, 0) > 0


def test_atr_expected_range_scales_with_sqrt_dte():
    r1 = atr_expected_range(2.0, 1)
    r4 = atr_expected_range(2.0, 4)
    assert r4 == pytest.approx(r1 * 2, abs=0.01)


def test_compute_atr_needs_enough_history():
    bars = [{"high_price": "10", "low_price": "9", "close_price": "9.5"}] * 5
    assert compute_atr(bars, period=14) is None


def test_compute_atr_computes_true_range_average():
    bars = []
    close = 100.0
    for _ in range(20):
        bars.append({"high_price": str(close + 2), "low_price": str(close - 2), "close_price": str(close)})
        close += 1
    atr = compute_atr(bars, period=14)
    assert atr == pytest.approx(4.0, abs=0.5)


def test_target_delta_band_leveraged_vs_stock_replacement():
    leveraged = target_delta_band(Timeframe.MONTHLY, Style.LEVERAGED)
    stock_repl = target_delta_band(Timeframe.MONTHLY, Style.STOCK_REPLACEMENT)
    assert leveraged == (0.30, 0.45)
    assert stock_repl == (0.60, 0.80)


def test_breakeven_call_vs_put():
    assert breakeven(100.0, 2.0, OptionType.CALL) == 102.0
    assert breakeven(100.0, 2.0, OptionType.PUT) == 98.0


def test_nearest_expiration_prefers_closest_dte(monkeypatch):
    today = date(2026, 8, 30)
    expirations = ["2026-08-31", "2026-09-06", "2026-10-15"]
    chosen = nearest_expiration_for_timeframe(expirations, Timeframe.WEEKLY, as_of=today)
    assert chosen == "2026-09-06"  # 7 DTE, closest to the 5-10 DTE weekly band's midpoint


def test_nearest_expiration_ignores_past_dates():
    today = date(2026, 8, 30)
    expirations = ["2026-08-01", "2026-09-06"]
    chosen = nearest_expiration_for_timeframe(expirations, Timeframe.WEEKLY, as_of=today)
    assert chosen == "2026-09-06"


def test_screen_strike_passes_when_within_em_and_delta_band():
    candidate = screen_strike(
        strike=101.0,
        premium=1.5,
        delta=0.45,
        implied_volatility=0.25,
        spot_price=100.0,
        option_type=OptionType.CALL,
        em=5.0,
        delta_band=(0.30, 0.50),
    )
    assert candidate.verdict == "Pass"
    assert candidate.flags == ()


def test_screen_strike_flags_delta_outside_band():
    candidate = screen_strike(
        strike=110.0,
        premium=0.5,
        delta=0.10,
        implied_volatility=0.25,
        spot_price=100.0,
        option_type=OptionType.CALL,
        em=20.0,
        delta_band=(0.30, 0.50),
    )
    assert candidate.verdict.startswith("Flag")
    assert "Delta" in candidate.flags[0]


def test_screen_strike_flags_strike_beyond_expected_move():
    candidate = screen_strike(
        strike=130.0,
        premium=1.0,
        delta=0.40,
        implied_volatility=0.25,
        spot_price=100.0,
        option_type=OptionType.CALL,
        em=5.0,
        delta_band=(0.30, 0.50),
    )
    assert candidate.verdict.startswith("Flag")
    assert "expected move" in candidate.flags[0]


def test_screen_strike_flags_missing_delta():
    candidate = screen_strike(
        strike=101.0,
        premium=1.5,
        delta=None,
        implied_volatility=0.25,
        spot_price=100.0,
        option_type=OptionType.CALL,
        em=5.0,
        delta_band=(0.30, 0.50),
    )
    assert candidate.verdict.startswith("Flag")
    assert "Delta unavailable" in candidate.flags[0]


class _FakeClient:
    """Stands in for RobinhoodClient - recommend_options takes a client, not robin_stocks
    directly, so a small stub is simpler and clearer here than patching rh internals."""

    def __init__(self, spot: float, expirations: list[str], strikes: list[float], market_data: dict, historicals: list[dict]):
        self._spot = spot
        self._expirations = expirations
        self._strikes = strikes
        self._market_data = market_data  # keyed by strike
        self._historicals = historicals

    def get_quote(self, symbol: str) -> Quote:
        return Quote(symbol=symbol, price=self._spot)

    def get_option_expirations(self, symbol: str) -> list[str]:
        return self._expirations

    def get_option_strikes(self, symbol: str, expiration_date: str, option_type: str) -> list[float]:
        return self._strikes

    def get_option_market_data(self, symbol: str, expiration_date: str, strike_price: float, option_type: str) -> dict:
        return self._market_data[strike_price]

    def get_historicals(self, symbol: str, interval: str = "day", span: str = "month") -> list[dict]:
        return self._historicals


def _flat_historicals(count: int = 20, close: float = 100.0) -> list[dict]:
    return [
        {"high_price": str(close + 2), "low_price": str(close - 2), "close_price": str(close)}
        for _ in range(count)
    ]


def test_recommend_options_end_to_end():
    # 7 DTE (weekly) rather than 0DTE - gives a realistic (~$3.88) expected move
    # so premium/breakeven numbers in this fixture aren't dwarfed by the DTE=0 clamp.
    exp = (date.today() + timedelta(days=7)).isoformat()
    strikes = [95.0, 100.0, 105.0]
    market_data = {
        95.0: {"delta": "0.65", "implied_volatility": "0.28", "mark_price": "5.10"},
        100.0: {"delta": "0.45", "implied_volatility": "0.28", "mark_price": "2.00"},
        105.0: {"delta": "0.20", "implied_volatility": "0.28", "mark_price": "0.50"},
    }
    client = _FakeClient(
        spot=100.0,
        expirations=[exp],
        strikes=strikes,
        market_data=market_data,
        historicals=_flat_historicals(),
    )

    result = recommend_options(client, "AAPL", OptionType.CALL, timeframe=Timeframe.WEEKLY, expiration_date=exp)

    assert result.symbol == "AAPL"
    assert result.dte == 7
    assert result.expected_move is not None and result.expected_move > 0
    assert len(result.candidates) == 3
    # 100-strike call at delta 0.45 is inside the weekly band (0.40-0.60), near
    # spot, and its breakeven (102) sits inside the ~$3.88 expected move.
    atm = next(c for c in result.candidates if c.strike == 100.0)
    assert atm.verdict == "Pass"

    table = format_table(result)
    assert "AAPL CALL candidates" in table
    assert "100.00" in table


def test_recommend_options_zero_dte_does_not_crash_and_has_positive_em():
    exp = date.today().isoformat()
    strikes = [100.0]
    market_data = {100.0: {"delta": "0.45", "implied_volatility": "0.28", "mark_price": "0.30"}}
    client = _FakeClient(
        spot=100.0, expirations=[exp], strikes=strikes, market_data=market_data, historicals=_flat_historicals()
    )

    result = recommend_options(client, "AAPL", OptionType.CALL, timeframe=Timeframe.ZERO_DTE, expiration_date=exp)

    assert result.dte == 0
    assert result.expected_move is not None and result.expected_move > 0


def test_recommend_options_raises_when_no_expirations():
    client = _FakeClient(spot=100.0, expirations=[], strikes=[], market_data={}, historicals=[])
    with pytest.raises(ValueError):
        recommend_options(client, "AAPL", OptionType.CALL)


def test_screen_option_chain_is_pure_no_client_needed():
    """The MCP-sourced path: no RobinhoodClient/robin_stocks involved at all."""
    exp = (date.today() + timedelta(days=7)).isoformat()
    strikes_data = {
        95.0: {"delta": "0.65", "implied_volatility": "0.28", "mark_price": "5.10"},
        100.0: {"delta": "0.45", "implied_volatility": "0.28", "mark_price": "2.00"},
        105.0: {"delta": "0.20", "implied_volatility": "0.28", "mark_price": "0.50"},
    }

    result = screen_option_chain(
        symbol="aapl",
        option_type=OptionType.CALL,
        expiration_date=exp,
        spot_price=100.0,
        atm_iv=0.28,
        atr=2.0,
        strikes_data=strikes_data,
        timeframe=Timeframe.WEEKLY,
    )

    assert result.symbol == "AAPL"  # normalized to uppercase
    assert result.dte == 7
    assert result.em_atr_divergence_pct is not None
    atm = next(c for c in result.candidates if c.strike == 100.0)
    assert atm.verdict == "Pass"


def test_screen_option_chain_matches_recommend_options_for_same_inputs():
    """recommend_options() should just be a thin fetch-then-delegate wrapper -
    given equivalent inputs both paths must produce the same verdicts."""
    exp = (date.today() + timedelta(days=7)).isoformat()
    strikes_data = {
        95.0: {"delta": "0.65", "implied_volatility": "0.28", "mark_price": "5.10"},
        100.0: {"delta": "0.45", "implied_volatility": "0.28", "mark_price": "2.00"},
        105.0: {"delta": "0.20", "implied_volatility": "0.28", "mark_price": "0.50"},
    }
    client = _FakeClient(
        spot=100.0, expirations=[exp], strikes=list(strikes_data.keys()),
        market_data=strikes_data, historicals=_flat_historicals(),
    )

    via_client = recommend_options(client, "AAPL", OptionType.CALL, timeframe=Timeframe.WEEKLY, expiration_date=exp)
    via_pure = screen_option_chain(
        symbol="AAPL", option_type=OptionType.CALL, expiration_date=exp, spot_price=100.0,
        atm_iv=0.28, atr=2.0, strikes_data=strikes_data, timeframe=Timeframe.WEEKLY,
    )

    assert [c.verdict for c in via_client.candidates] == [c.verdict for c in via_pure.candidates]
    assert via_client.expected_move == pytest.approx(via_pure.expected_move)


# --- debit spreads -----------------------------------------------------------


def test_short_leg_band_sits_below_long_leg_band():
    long_band = target_delta_band(Timeframe.WEEKLY, Style.LEVERAGED)
    short_band = short_leg_target_delta_band(Timeframe.WEEKLY)
    assert short_band[1] <= long_band[0]  # short leg strictly further OTM than long leg


def test_screen_debit_spread_passes_when_well_formed():
    candidate = screen_debit_spread(
        long_strike=100.0,
        short_strike=105.0,
        long_premium=2.00,
        short_premium=0.50,
        long_delta=0.45,
        short_delta=0.20,
        spot_price=100.0,
        option_type=OptionType.CALL,
        em=5.0,
        long_delta_band=(0.30, 0.50),
        short_delta_band=(0.15, 0.30),
    )
    assert candidate.net_debit == pytest.approx(1.50)
    assert candidate.width == pytest.approx(5.0)
    assert candidate.max_profit == pytest.approx(3.50)
    assert candidate.max_loss == pytest.approx(1.50)
    assert candidate.reward_risk_ratio == pytest.approx(3.50 / 1.50)
    assert candidate.breakeven == pytest.approx(101.50)
    assert candidate.net_delta == pytest.approx(0.25)  # 0.45 - 0.20
    assert candidate.verdict == "Pass"


def test_screen_debit_spread_net_delta_is_none_when_a_leg_delta_is_missing():
    candidate = screen_debit_spread(
        long_strike=100.0,
        short_strike=105.0,
        long_premium=2.00,
        short_premium=0.50,
        long_delta=None,
        short_delta=0.20,
        spot_price=100.0,
        option_type=OptionType.CALL,
        em=5.0,
        long_delta_band=(0.30, 0.50),
        short_delta_band=(0.15, 0.30),
    )
    assert candidate.net_delta is None


def test_screen_debit_spread_flags_negative_net_debit():
    candidate = screen_debit_spread(
        long_strike=100.0,
        short_strike=105.0,
        long_premium=0.50,
        short_premium=2.00,  # stale/crossed quotes: short costs more than the long
        long_delta=0.45,
        short_delta=0.20,
        spot_price=100.0,
        option_type=OptionType.CALL,
        em=5.0,
        long_delta_band=(0.30, 0.50),
        short_delta_band=(0.15, 0.30),
    )
    assert candidate.verdict.startswith("Flag")
    assert "Net debit is zero or negative" in candidate.flags[0]


def test_screen_debit_spread_flags_low_reward_risk():
    candidate = screen_debit_spread(
        long_strike=100.0,
        short_strike=101.0,  # only $1 wide
        long_premium=1.60,
        short_premium=0.90,
        long_delta=0.45,
        short_delta=0.20,
        spot_price=100.0,
        option_type=OptionType.CALL,
        em=5.0,
        long_delta_band=(0.30, 0.50),
        short_delta_band=(0.15, 0.30),
    )
    # net_debit=0.70, width=1.00, max_profit=0.30 -> RR 0.43, below 1
    assert candidate.verdict.startswith("Flag")
    assert "Reward:risk" in candidate.flags[0]


def test_screen_debit_spread_flags_short_delta_outside_band():
    candidate = screen_debit_spread(
        long_strike=100.0,
        short_strike=105.0,
        long_premium=2.00,
        short_premium=0.50,
        long_delta=0.45,
        short_delta=0.05,  # too far OTM for the short band
        spot_price=100.0,
        option_type=OptionType.CALL,
        em=5.0,
        long_delta_band=(0.30, 0.50),
        short_delta_band=(0.15, 0.30),
    )
    assert candidate.verdict.startswith("Flag")
    assert "Short delta" in candidate.flags[0]


def _spread_strikes_data():
    return {
        95.0: {"delta": "0.65", "implied_volatility": "0.28", "mark_price": "5.10"},
        100.0: {"delta": "0.45", "implied_volatility": "0.28", "mark_price": "2.00"},
        105.0: {"delta": "0.20", "implied_volatility": "0.28", "mark_price": "0.50"},
        110.0: {"delta": "0.08", "implied_volatility": "0.28", "mark_price": "0.15"},
        115.0: {"delta": "0.03", "implied_volatility": "0.28", "mark_price": "0.05"},
    }


def test_screen_debit_spread_chain_pairs_only_higher_short_strikes_for_calls():
    exp = (date.today() + timedelta(days=7)).isoformat()
    result = screen_debit_spread_chain(
        symbol="aapl",
        option_type=OptionType.CALL,
        expiration_date=exp,
        spot_price=100.0,
        atm_iv=0.28,
        atr=2.0,
        strikes_data=_spread_strikes_data(),
        timeframe=Timeframe.WEEKLY,
    )

    assert result.symbol == "AAPL"
    assert all(c.short_strike > c.long_strike for c in result.candidates)
    # Selling a leg always shrinks net delta below the long leg's own delta -
    # that's the point of capping the payoff with a short leg.
    assert all(c.net_delta < c.long_delta for c in result.candidates if c.net_delta is not None)

    passes = [c for c in result.candidates if c.verdict == "Pass"]
    assert len(passes) == 1
    assert (passes[0].long_strike, passes[0].short_strike) == (100.0, 105.0)
    assert passes[0].net_delta == pytest.approx(passes[0].long_delta - passes[0].short_delta)
    # Pass-first sort
    assert result.candidates[0].verdict == "Pass"


def test_screen_debit_spread_chain_pairs_only_lower_short_strikes_for_puts():
    exp = (date.today() + timedelta(days=7)).isoformat()
    strikes_data = {
        85.0: {"delta": "0.05", "implied_volatility": "0.28", "mark_price": "0.10"},
        90.0: {"delta": "0.15", "implied_volatility": "0.28", "mark_price": "0.40"},
        95.0: {"delta": "0.35", "implied_volatility": "0.28", "mark_price": "1.20"},
        100.0: {"delta": "0.50", "implied_volatility": "0.28", "mark_price": "2.80"},
    }
    result = screen_debit_spread_chain(
        symbol="AAPL",
        option_type=OptionType.PUT,
        expiration_date=exp,
        spot_price=100.0,
        atm_iv=0.28,
        atr=2.0,
        strikes_data=strikes_data,
        timeframe=Timeframe.WEEKLY,
    )

    assert result.candidates  # non-empty
    assert all(c.short_strike < c.long_strike for c in result.candidates)


def test_recommend_debit_spreads_end_to_end():
    exp = (date.today() + timedelta(days=7)).isoformat()
    strikes_data = _spread_strikes_data()
    client = _FakeClient(
        spot=100.0, expirations=[exp], strikes=list(strikes_data.keys()),
        market_data=strikes_data, historicals=_flat_historicals(),
    )

    result = recommend_debit_spreads(client, "AAPL", OptionType.CALL, timeframe=Timeframe.WEEKLY, expiration_date=exp)

    passes = [c for c in result.candidates if c.verdict == "Pass"]
    assert len(passes) == 1
    assert (passes[0].long_strike, passes[0].short_strike) == (100.0, 105.0)

    table = format_spread_table(result)
    assert "AAPL call debit spread candidates" in table
    assert "100.00" in table and "105.00" in table
