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

    def get_option_expirations(self, symbol: str) -> list[str]:
        chain = rh.options.get_chains(symbol)
        return list(chain.get("expiration_dates", [])) if chain else []

    def get_option_strikes(self, symbol: str, expiration_date: str, option_type: str) -> list[float]:
        options = rh.options.find_tradable_options(
            symbol, expirationDate=expiration_date, optionType=option_type
        ) or []
        return sorted({float(o["strike_price"]) for o in options if o and o.get("strike_price")})

    def get_option_market_data(
        self, symbol: str, expiration_date: str, strike_price: float, option_type: str
    ) -> dict:
        """Delta, IV, mark price, etc. for one contract.

        robin_stocks nests the response as list[list[dict]] (outer per input symbol,
        inner per matched instrument) - unwrap to the single dict callers want.
        """
        data = rh.options.get_option_market_data(symbol, expiration_date, str(strike_price), option_type)
        if isinstance(data, list) and data:
            inner = data[0]
            if isinstance(inner, list) and inner:
                return inner[0] or {}
            if isinstance(inner, dict):
                return inner
        if isinstance(data, dict):
            return data
        return {}
