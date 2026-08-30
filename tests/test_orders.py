from robinhood_agentic.config import Config
from robinhood_agentic.orders import OrderExecutor, OrderIntent, Side


def _config(live_trading: bool) -> Config:
    return Config(username="user@example.com", password="pw", live_trading=live_trading)


def test_dry_run_does_not_place_order(mocker):
    order_buy = mocker.patch("robin_stocks.robinhood.orders.order_buy_market")

    executor = OrderExecutor(_config(live_trading=False))
    result = executor.execute(OrderIntent(symbol="AAPL", side=Side.BUY, quantity=1))

    order_buy.assert_not_called()
    assert result is None


def test_live_trading_places_order(mocker):
    order_buy = mocker.patch(
        "robin_stocks.robinhood.orders.order_buy_market", return_value={"id": "abc123"}
    )

    executor = OrderExecutor(_config(live_trading=True))
    result = executor.execute(OrderIntent(symbol="AAPL", side=Side.BUY, quantity=1))

    order_buy.assert_called_once_with("AAPL", 1)
    assert result == {"id": "abc123"}
