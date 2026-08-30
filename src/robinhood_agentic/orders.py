import logging
from dataclasses import dataclass
from enum import Enum

import robin_stocks.robinhood as rh

from .config import Config

logger = logging.getLogger(__name__)


class Side(str, Enum):
    BUY = "buy"
    SELL = "sell"


@dataclass(frozen=True)
class OrderIntent:
    symbol: str
    side: Side
    quantity: float


class OrderExecutor:
    """Places orders, refusing to touch real money unless live_trading is explicitly enabled."""

    def __init__(self, config: Config):
        self._config = config

    def execute(self, intent: OrderIntent) -> dict | None:
        if not self._config.live_trading:
            logger.info(
                "[DRY RUN] Would %s %s shares of %s (set ROBINHOOD_LIVE_TRADING=true to place real orders)",
                intent.side.value,
                intent.quantity,
                intent.symbol,
            )
            return None

        logger.warning(
            "[LIVE] Placing %s order: %s shares of %s",
            intent.side.value,
            intent.quantity,
            intent.symbol,
        )
        if intent.side is Side.BUY:
            result = rh.orders.order_buy_market(intent.symbol, intent.quantity)
        else:
            result = rh.orders.order_sell_market(intent.symbol, intent.quantity)

        if result.get("id") is None:
            logger.error("Order failed: %s", result)
        else:
            logger.info("Order placed: id=%s", result.get("id"))
        return result
