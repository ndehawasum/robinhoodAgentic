import logging
from dataclasses import dataclass

import robin_stocks.robinhood as rh

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Quote:
    symbol: str
    price: float


class RobinhoodClient:
    """Thin read-oriented wrapper around robin_stocks for market/account data."""

    def get_quote(self, symbol: str) -> Quote:
        price = rh.stocks.get_latest_price(symbol)[0]
        return Quote(symbol=symbol.upper(), price=float(price))

    def get_buying_power(self) -> float:
        profile = rh.profiles.load_account_profile()
        return float(profile["buying_power"])

    def get_positions(self) -> list[dict]:
        holdings = rh.account.build_holdings()
        return [{"symbol": symbol, **info} for symbol, info in holdings.items()]

    def get_historicals(self, symbol: str, interval: str = "day", span: str = "month") -> list[dict]:
        return rh.stocks.get_stock_historicals(symbol, interval=interval, span=span)
