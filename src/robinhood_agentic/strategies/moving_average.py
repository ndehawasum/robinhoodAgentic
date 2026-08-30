import logging

import pandas as pd

from ..client import RobinhoodClient
from ..orders import OrderIntent, Side
from .base import Strategy

logger = logging.getLogger(__name__)


class MovingAverageCrossoverStrategy(Strategy):
    """Buys when the short-window moving average crosses above the long-window one, sells on the reverse.

    This is an illustrative example, not investment advice - tune windows and
    position sizing before pointing it at real money.
    """

    def __init__(self, short_window: int = 5, long_window: int = 20, dollars_per_trade: float = 100.0):
        self.short_window = short_window
        self.long_window = long_window
        self.dollars_per_trade = dollars_per_trade

    def decide(self, client: RobinhoodClient, symbols: list[str]) -> list[OrderIntent]:
        intents = []
        positions = {p["symbol"]: p for p in client.get_positions()}

        for symbol in symbols:
            historicals = client.get_historicals(symbol, interval="day", span="month")
            closes = pd.Series([float(h["close_price"]) for h in historicals])
            if len(closes) < self.long_window:
                logger.debug("Not enough history for %s to compute long MA, skipping", symbol)
                continue

            short_ma = closes.rolling(self.short_window).mean().iloc[-1]
            long_ma = closes.rolling(self.long_window).mean().iloc[-1]
            holding = symbol in positions

            if short_ma > long_ma and not holding:
                price = client.get_quote(symbol).price
                quantity = round(self.dollars_per_trade / price, 6)
                intents.append(OrderIntent(symbol=symbol, side=Side.BUY, quantity=quantity))
            elif short_ma < long_ma and holding:
                quantity = float(positions[symbol]["quantity"])
                intents.append(OrderIntent(symbol=symbol, side=Side.SELL, quantity=quantity))

        return intents
