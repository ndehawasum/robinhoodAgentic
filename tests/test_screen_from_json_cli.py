import json
from datetime import date, timedelta

from click.testing import CliRunner

from robinhood_agentic.screen_from_json_cli import main


def _write_payload(tmp_path, **overrides):
    payload = {
        "symbol": "AAPL",
        "option_type": "call",
        "expiration_date": (date.today() + timedelta(days=7)).isoformat(),
        "spot_price": 100.0,
        "atm_iv": 0.28,
        "atr": 2.0,
        "timeframe": "weekly",
        "strikes": {
            "95.0": {"delta": "0.65", "implied_volatility": "0.28", "mark_price": "5.10"},
            "100.0": {"delta": "0.45", "implied_volatility": "0.28", "mark_price": "2.00"},
            "105.0": {"delta": "0.20", "implied_volatility": "0.28", "mark_price": "0.50"},
        },
    }
    payload.update(overrides)
    path = tmp_path / "screen_input.json"
    path.write_text(json.dumps(payload))
    return path


def test_screen_from_json_prints_table(tmp_path):
    path = _write_payload(tmp_path)
    runner = CliRunner()
    result = runner.invoke(main, [str(path)])

    assert result.exit_code == 0
    assert "AAPL CALL candidates" in result.output
    assert "100.00" in result.output


def test_screen_from_json_defaults_timeframe_and_style(tmp_path):
    payload = {
        "symbol": "AAPL",
        "option_type": "put",
        "expiration_date": date.today().isoformat(),
        "spot_price": 100.0,
        "strikes": {"100.0": {"delta": "-0.45", "implied_volatility": "0.28", "mark_price": "0.30"}},
    }
    path = tmp_path / "minimal.json"
    path.write_text(json.dumps(payload))

    runner = CliRunner()
    result = runner.invoke(main, [str(path)])

    assert result.exit_code == 0
    assert "AAPL PUT candidates" in result.output


def test_screen_from_json_missing_file_errors():
    runner = CliRunner()
    result = runner.invoke(main, ["/nonexistent/path.json"])
    assert result.exit_code != 0


def test_screen_from_json_spread_flag_prints_spread_table(tmp_path):
    payload = {
        "symbol": "AAPL",
        "option_type": "call",
        "expiration_date": (date.today() + timedelta(days=7)).isoformat(),
        "spot_price": 100.0,
        "atm_iv": 0.28,
        "atr": 2.0,
        "timeframe": "weekly",
        "strikes": {
            "100.0": {"delta": "0.45", "implied_volatility": "0.28", "mark_price": "2.00"},
            "105.0": {"delta": "0.20", "implied_volatility": "0.28", "mark_price": "0.50"},
        },
    }
    path = tmp_path / "spread_input.json"
    path.write_text(json.dumps(payload))

    runner = CliRunner()
    result = runner.invoke(main, [str(path), "--spread"])

    assert result.exit_code == 0
    assert "call debit spread candidates" in result.output
    assert "100.00" in result.output and "105.00" in result.output
    assert "Net Δ" in result.output
    assert "0.25" in result.output  # net delta: 0.45 - 0.20
