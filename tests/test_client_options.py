from robinhood_agentic.client import RobinhoodClient


def test_get_option_expirations(mocker):
    mocker.patch(
        "robin_stocks.robinhood.options.get_chains",
        return_value={"expiration_dates": ["2026-09-05", "2026-09-12"]},
    )
    client = RobinhoodClient()
    assert client.get_option_expirations("AAPL") == ["2026-09-05", "2026-09-12"]


def test_get_option_expirations_handles_missing_chain(mocker):
    mocker.patch("robin_stocks.robinhood.options.get_chains", return_value=None)
    client = RobinhoodClient()
    assert client.get_option_expirations("AAPL") == []


def test_get_option_strikes_dedupes_and_sorts(mocker):
    mocker.patch(
        "robin_stocks.robinhood.options.find_tradable_options",
        return_value=[
            {"strike_price": "105.0000"},
            {"strike_price": "100.0000"},
            {"strike_price": "100.0000"},
        ],
    )
    client = RobinhoodClient()
    assert client.get_option_strikes("AAPL", "2026-09-05", "call") == [100.0, 105.0]


def test_get_option_market_data_unwraps_nested_list(mocker):
    # robin_stocks' real shape: list[list[dict]] (outer per input symbol, inner per match).
    mocker.patch(
        "robin_stocks.robinhood.options.get_option_market_data",
        return_value=[[{"delta": "0.45", "implied_volatility": "0.28", "mark_price": "2.00"}]],
    )
    client = RobinhoodClient()
    data = client.get_option_market_data("AAPL", "2026-09-05", 100.0, "call")
    assert data["delta"] == "0.45"


def test_get_option_market_data_handles_empty_response(mocker):
    mocker.patch("robin_stocks.robinhood.options.get_option_market_data", return_value=[None])
    client = RobinhoodClient()
    data = client.get_option_market_data("AAPL", "2026-09-05", 100.0, "call")
    assert data == {}
