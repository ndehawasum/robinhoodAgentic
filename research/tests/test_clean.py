import numpy as np
import pandas as pd
import pytest

from fr import clean

CAL = pd.Index(pd.bdate_range("2024-01-01", periods=120).strftime("%Y-%m-%d"))
NO_CA = pd.DataFrame(columns=["type", "symbol", "ex_date", "process_date", "old_symbol", "new_symbol",
                              "old_cusip", "new_cusip", "old_rate", "new_rate"])


def bars(symbol, closes, start=0, volume=1_000_000):
    closes = np.asarray(closes, float)
    vol = np.broadcast_to(volume, closes.shape)
    return pd.DataFrame({"symbol": symbol, "date": CAL[start:start + len(closes)], "open": closes,
                         "high": closes, "low": closes, "close": closes, "volume": vol})


def run(raw, ca=NO_CA):
    df, stats = clean.clean(raw, CAL, ca)
    return df.set_index("date"), stats


def test_zero_volume_bars_are_dropped():
    raw = bars("AAA", [10, 10, 10, 11], volume=[100, 0, 0, 100])
    df, stats = run(raw)
    assert stats["zero_volume_rows_dropped"] == 2
    assert len(df) == 2


def test_ticker_reuse_after_long_silence_is_a_new_entity_with_no_return():
    # LINE-style: old company stops trading (stale zero-volume bars), new company appears at $80
    old = bars("LINE", [0.2] * 10)
    stale = bars("LINE", [0.18] * 30, start=10, volume=0)
    new = bars("LINE", [80, 82, 81], start=40)
    df, _ = run(pd.concat([old, stale, new]))
    assert df["entity_id"].nunique() == 2
    first_new = df.loc[CAL[40]]
    assert np.isnan(first_new["ret_1d"]) and not first_new["ret_valid"]
    assert (df["ret_1d"].dropna().abs() < 1).all()


def test_short_gap_keeps_entity_but_long_gap_voids_return():
    a = bars("BBB", [10, 10.5])
    b = bars("BBB", [11], start=2 + 7)          # 8 sessions later: same entity, return too stale
    c = bars("BBB", [11.2], start=10)
    df, _ = run(pd.concat([a, b, c]))
    assert df["entity_id"].nunique() == 1
    assert np.isnan(df.loc[CAL[9], "ret_1d"])
    assert df.loc[CAL[10], "ret_1d"] == pytest.approx(11.2 / 11 - 1)


def test_cusip_change_starts_new_entity():
    # WW-style: bankrupt equity replaced by new shares under the same ticker
    raw = pd.concat([bars("WW", [0.3, 0.25, 0.25]), bars("WW", [40, 41], start=3)])
    ca = pd.DataFrame([{"type": "name_changes", "old_symbol": "WGHW", "new_symbol": "WW",
                        "old_cusip": "X200", "new_cusip": "X200", "process_date": CAL[3]},
                       {"type": "name_changes", "old_symbol": "WW", "new_symbol": "WGHTQ",
                        "old_cusip": "X101", "new_cusip": "X102", "process_date": CAL[3]}])
    df, stats = run(raw, ca.reindex(columns=NO_CA.columns))
    assert df["entity_id"].nunique() == 2 and stats["entity_breaks_security"] == 1
    assert np.isnan(df.loc[CAL[3], "ret_1d"])


def test_unadjusted_reverse_split_is_flagged_invalid():
    raw = bars("CCC", [1.0] * 25 + [10.0, 10.1])          # 1-for-10 reverse split left in the prices
    ca = pd.DataFrame([{"type": "reverse_splits", "symbol": "CCC", "ex_date": CAL[25],
                        "old_rate": 10.0, "new_rate": 1.0}]).reindex(columns=NO_CA.columns)
    df, _ = run(raw, ca)
    row = df.loc[CAL[25]]
    assert row["move_label"] == "split_mismatch" and not row["ret_valid"]


def test_one_day_spike_that_reverses_on_normal_volume_is_invalid():
    raw = bars("DDD", [10] * 25 + [30, 10.5, 10.4])
    df, _ = run(raw)
    assert df.loc[CAL[25], "move_label"] == "spike_reversal"
    assert not df.loc[CAL[25], "ret_valid"]


def test_real_move_on_heavy_volume_is_kept():
    vol = [1_000_000] * 25 + [20_000_000, 8_000_000]
    raw = bars("EEE", [10] * 25 + [18, 18.5], volume=vol)
    df, _ = run(raw)
    row = df.loc[CAL[25]]
    assert row["move_label"] == "volume_confirmed" and row["ret_valid"]
    assert row["ret_1d"] == pytest.approx(0.8)


def test_unexplained_big_move_is_kept_for_review():
    raw = bars("FFF", [10] * 25 + [16, 16.2])
    df, _ = run(raw)
    assert df.loc[CAL[25], "move_label"] == "review" and df.loc[CAL[25], "ret_valid"]


def test_renamed_company_copy_is_dropped():
    # Alpaca files META's pre-rename history under META; fetching FB too gives a duplicate copy
    meta = bars("META", np.linspace(300, 320, 30))
    fb = bars("FB", np.linspace(300, 320, 30)[:10])
    df, stats = run(pd.concat([meta, fb]))
    assert set(df["symbol"]) == {"META"} and stats["duplicate_rows_dropped"] == 10


def test_cusip_change_with_continuous_price_keeps_one_entity():
    raw = bars("SMC", [20, 20.2, 20.1, 20.3, 20.4])
    ca = pd.DataFrame([{"type": "name_changes", "old_symbol": "SMC", "new_symbol": "SMC",
                        "old_cusip": "A1", "new_cusip": "A2", "process_date": CAL[2]}]).reindex(columns=NO_CA.columns)
    df, stats = run(raw, ca)
    assert df["entity_id"].nunique() == 1 and stats["security_events_same_company"] == 1
    assert df["ret_valid"].iloc[1:].all()


def test_unadjusted_split_drop_is_flagged_too():
    # AIFU-style: the first bars after a 1-for-20 reverse split are left at the old scale
    raw = bars("GGG", [20.0] * 25 + [1.0, 1.02, 20.5, 20.4])
    ca = pd.DataFrame([{"type": "reverse_splits", "symbol": "GGG", "ex_date": CAL[24],
                        "old_rate": 20.0, "new_rate": 1.0}]).reindex(columns=NO_CA.columns)
    df, _ = run(raw, ca)
    assert df.loc[CAL[25], "move_label"] == "split_mismatch" and not df.loc[CAL[25], "ret_valid"]
    assert df.loc[CAL[27], "move_label"] == "split_mismatch" and not df.loc[CAL[27], "ret_valid"]


def test_spike_reversal_voids_the_reversal_day_as_well():
    raw = bars("HHH", [10] * 25 + [30, 10.5, 10.4])
    df, _ = run(raw)
    assert not df.loc[CAL[26], "ret_valid"]
    assert df.loc[CAL[27], "ret_valid"]


def test_extreme_reversal_on_heavy_volume_is_still_a_spike():
    # ZDAI-style: +900% then -98%, both on heavy volume
    vol = [10_000] * 25 + [200_000, 2_000_000, 50_000]
    raw = bars("ZZZ", [170] * 25 + [1700, 26, 38], volume=vol)
    df, _ = run(raw)
    assert df.loc[CAL[25], "move_label"] == "spike_reversal" and not df.loc[CAL[25], "ret_valid"]


def test_total_return_closes_replace_spin_off_crash():
    # HON-style: split-only close halves on the spin-off date; adjustment=all shows about -6%
    raw = bars("HON", [240.0] * 25 + [120.0, 121.0])
    tr = raw[["symbol", "date"]].assign(close_tr=[226.0] * 25 + [212.4, 214.2], open_tr=np.nan)
    df, _ = clean.clean(raw, CAL, NO_CA, tr)
    row = df.set_index("date").loc[CAL[25]]
    assert row["ret_source"] == "all" and row["ret_1d"] == pytest.approx(212.4 / 226 - 1)
    assert pd.isna(row["move_label"])


def test_spin_off_day_voided_when_only_split_closes_exist():
    raw = bars("SPN", [50.0] * 25 + [30.0, 30.5])
    ca = pd.DataFrame([{"type": "spin_offs", "source_symbol": "SPN", "ex_date": CAL[25]}]).reindex(
        columns=list(NO_CA.columns) + ["source_symbol"])
    df, _ = run(raw, ca)
    assert not df.loc[CAL[25], "ret_valid"]


def test_nonpositive_total_return_closes_fall_back_to_split():
    raw = bars("JTAI", [3.0, 3.1, 3.2])
    tr = raw[["symbol", "date"]].assign(close_tr=[-1.0, 3.1, 3.2], open_tr=np.nan)
    df, stats = clean.clean(raw, CAL, NO_CA, tr)
    assert stats["total_return_rows_nonpositive"] == 1
    assert df["ret_1d"].iloc[1] == pytest.approx(3.1 / 3.0 - 1) and df["ret_source"].iloc[1] == "split"


def test_cent_rounding_in_adjusted_closes_is_ignored_but_dividends_apply():
    raw = bars("MO", [45.15, 42.97, 41.76, 42.01])
    # multiplicative factor ~0.709, rounded to the cent; a 1.6% dividend goes ex on the 3rd day
    tr = raw[["symbol", "date"]].assign(close_tr=[32.03, 30.48, 30.29, 30.47], open_tr=np.nan)
    ca = pd.DataFrame([{"type": "cash_dividends", "symbol": "MO", "ex_date": CAL[2]}]).reindex(columns=NO_CA.columns)
    df, _ = clean.clean(raw, CAL, ca, tr)
    assert df["ret_1d"].iloc[1] == pytest.approx(42.97 / 45.15 - 1)            # rounding jitter ignored
    assert df["ret_1d"].iloc[2] == pytest.approx(30.29 / 30.48 - 1, abs=1e-4)   # dividend applied
    assert df["ret_1d"].iloc[3] == pytest.approx(42.01 / 41.76 - 1)
