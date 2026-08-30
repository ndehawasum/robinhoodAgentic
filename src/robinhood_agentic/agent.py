import logging

from .client import RobinhoodClient
from .config import Config
from .orders import OrderExecutor
from .strategies.base import Strategy

logger = logging.getLogger(__name__)


class TradingAgent:
    def __init__(self, config: Config, strategy: Strategy):
        self._config = config
        self._client = RobinhoodClient()
        self._executor = OrderExecutor(config)
        self._strategy = strategy

    def run_once(self, symbols: list[str]) -> None:
        mode = "LIVE" if self._config.live_trading else "DRY RUN"
        logger.info("Running agent in %s mode over %s", mode, symbols)

        intents = self._strategy.decide(self._client, symbols)
        if not intents:
            logger.info("No trade intents this cycle")
            return

        for intent in intents:
            self._executor.execute(intent)
