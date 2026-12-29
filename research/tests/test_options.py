import numpy as np
import pandas as pd
import pytest

from fr import options

CAL = pd.Index(pd.bdate_range("2024-03-01", "2024-06-28").strftime("%Y-%m-%d"))


def test_implied_vol_recovers_black_scholes_vol():
    s, k, t = np.array([100.0, 100.0, 50.0]), np.array([100.0, 105.0, 45.0]), np.array([0.05, 0.1, 0.08])
    is_call = np.array([True, False, True])
    px = options.bs_price(s, k, t, 0.045, np.array([0.3, 0.55, 0.9]), is_call)
    iv = options.implied_vol(px, s, k, t, 0.045, is_call)
    assert iv == pytest.approx([0.3, 0.55, 0.9], abs=1e-4)


def test_implied_vol_is_nan_below_intrinsic():
    iv = options.implied_vol(np.array([1.0]), np.array([100.0]), np.array([90.0]), np.array([0.05]), 0.045,
                             np.array([True]))
    assert np.isnan(iv[0])


def contracts(exps, strikes):
    rows = [(f"X{e}{t[0]}{k}", "X", "X", t, float(k), e, "100") for e in exps for k in strikes for t in ("call", "put")]
    rows.append(("X1ADJ", "X1", "X", "call", 100.0, exps[0], "100"))          # adjusted contract: ignored
    return pd.DataFrame(rows, columns=["contract", "root", "underlying", "type", "strike", "expiration", "size"])


def test_choose_legs_first_expiry_at_least_ten_sessions_and_bracketing_strikes():
    con = contracts(["2024-03-08", "2024-03-15", "2024-03-22"], [95, 100, 105])
    legs = options.choose_legs(con, 101.3, "2024-03-04", CAL)
    assert set(legs["expiration"]) == {"2024-03-22"}            # 03-15 is only 9 sessions away
    assert sorted(legs["strike"].unique()) == [100.0, 105.0] and len(legs) == 4
    assert legs["sessions"].iloc[0] == 14


def test_straddle_move_interpolates_and_scales_to_ten_sessions():
    picks = pd.DataFrame({
        "day": "2024-03-04", "entity_id": "X#1", "s_raw": 102.0, "sessions": 20,
        "strike": [100.0, 100.0, 105.0, 105.0], "type": ["call", "put", "call", "put"],
        "px": [4.0, 2.0, 1.5, 4.5], "near_close": True})
    em = options.expected_moves(picks).iloc[0]
    strad = 0.6 * 6.0 + 0.4 * 6.0
    assert em["em_straddle"] == pytest.approx(strad / 102 * np.sqrt(10 / 20))
    assert em["all_legs_near_close"] and np.isfinite(em["em_iv"])


def test_iv_move_only_when_every_leg_traded_near_close():
    picks = pd.DataFrame({
        "day": "2024-03-04", "entity_id": "X#1", "s_raw": 100.0, "sessions": 10,
        "strike": [100.0, 100.0], "type": ["call", "put"], "px": [3.0, 2.8], "near_close": [True, False]})
    em = options.expected_moves(picks).iloc[0]
    assert np.isfinite(em["em_straddle"]) and np.isnan(em["em_iv"])


def test_one_strike_missing_a_leg_falls_back_to_the_other_strike():
    picks = pd.DataFrame({
        "day": "2024-03-04", "entity_id": "X#1", "s_raw": 102.0, "sessions": 10,
        "strike": [100.0, 100.0, 105.0, 105.0], "type": ["call", "put", "call", "put"],
        "px": [4.0, 2.0, np.nan, 4.5], "near_close": True})
    em = options.expected_moves(picks).iloc[0]
    assert em["em_method"] == "single" and em["em_straddle"] == pytest.approx(6.0 / 102)
