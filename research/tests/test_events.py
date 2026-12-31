import numpy as np
import pandas as pd
import pytest

from fr import econ, edgar, events

CAL = pd.Index(pd.bdate_range("2024-01-02", periods=300).strftime("%Y-%m-%d"))


def test_filing_after_close_counts_next_session():
    t = pd.Series(["2024-01-03T20:30:00Z",      # 15:30 ET, before the close -> same day
                   "2024-01-03T21:30:00Z",      # 16:30 ET -> next session
                   "2024-01-06T15:00:00Z"])     # Saturday -> Monday
    s = edgar.effective_session(t, CAL)
    assert list(CAL[s.to_numpy()]) == ["2024-01-03", "2024-01-04", "2024-01-08"]


def test_recent_earnings_window():
    rows = pd.DataFrame({"entity_id": "A", "session": [9, 10, 14, 15]})
    ev = pd.DataFrame({"entity_id": ["A"], "session": [10]})
    assert list(events.recent_earnings(rows, ev)) == [False, True, True, False]     # T-4..T


def test_expected_flag_uses_only_past_releases():
    ev = pd.DataFrame({"entity_id": ["A", "A"], "session": [5, 70]})
    rows = pd.DataFrame({"entity_id": "A", "session": [40, 60, 66, 69, 70, 120, 200]})
    f = events.expected_flag(rows, ev, CAL)
    # release at 5 (2024-01-09) + 91 days ~ 2024-04-09 = session ~70: flagged from 57..73
    assert f.iloc[0] == 0 and f.iloc[1] == 1 and f.iloc[2] == 1
    early = events.expected_flag(pd.DataFrame({"entity_id": "A", "session": [3]}), ev, CAL)
    assert np.isnan(early.iloc[0])                                   # no release known yet
    # the release at session 70 isn't used before it happens
    cut = events.expected_flag(rows.iloc[:4], ev[ev["session"] <= 69], CAL)
    assert list(cut) == list(f.iloc[:4])


def test_rolling_terciles_past_only_and_adaptive():
    x = pd.Series(np.r_[np.linspace(1, 2, 300), np.linspace(0.1, 0.2, 300)])   # level falls
    t = events.rolling_terciles(x, 252, 100)
    assert (t.iloc[560:] == 2).mean() > 0.3          # expanding cut-offs would call these all 'low'
    for i in (150, 450):
        assert events.rolling_terciles(x.iloc[: i + 1], 252, 100).iloc[i] == t.iloc[i]


def test_event_in_window():
    s = pd.Series([0, 5, 20])
    assert list(events.event_in_window(s, np.array([6, 15]))) == [True, True, False]
    assert list(events.event_in_window(s, np.array([5]))) == [True, False, False]   # day T itself excluded


def test_calendar_dates_clean():
    c = pd.read_csv(f"{econ.DIR}/calendar.csv")
    assert not c.duplicated(["date", "event"]).any()
    assert (pd.to_datetime(c["date"]).dt.dayofweek < 5).all() and c["checked"].all()
    assert set(c["event"]) == {"fomc", "cpi", "jobs"}


def test_fomc_parser_skips_notation_votes():
    html = ('2025 FOMC Meetings <div class="fomc-meeting__month x"><strong>July</strong></div>'
            '<div class="fomc-meeting__date y">29-30</div>'
            '<div class="fomc-meeting__month x"><strong>August</strong></div>'
            '<div class="fomc-meeting__date y">22 (notation vote)</div>'
            '<div class="fomc-meeting__month x"><strong>Oct/Nov</strong></div>'
            '<div class="fomc-meeting__date y">31-1</div>')
    assert econ.fomc_dates(html) == ["2025-07-30", "2025-11-01"]
