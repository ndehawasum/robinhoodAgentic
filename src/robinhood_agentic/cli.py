import logging

import click

from .agent import TradingAgent
from .auth import login, logout
from .config import Config
from .strategies import MovingAverageCrossoverStrategy

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


@click.command()
@click.option("--symbols", "-s", multiple=True, required=True, help="Ticker symbol(s) to trade, e.g. -s AAPL -s MSFT")
@click.option("--short-window", default=5, show_default=True, help="Short moving-average window (days)")
@click.option("--long-window", default=20, show_default=True, help="Long moving-average window (days)")
@click.option("--dollars-per-trade", default=100.0, show_default=True, help="Dollar amount to buy per new position")
def main(symbols: tuple[str, ...], short_window: int, long_window: int, dollars_per_trade: float) -> None:
    """Run one cycle of the moving-average crossover agent over SYMBOLS.

    Defaults to dry-run (no real orders) unless ROBINHOOD_LIVE_TRADING=true is set.
    """
    config = Config.from_env()
    if not config.live_trading:
        click.secho("Running in DRY RUN mode - no real orders will be placed.", fg="yellow")
    else:
        click.secho("LIVE TRADING is enabled - real orders WILL be placed.", fg="red", bold=True)

    login(config)
    try:
        strategy = MovingAverageCrossoverStrategy(
            short_window=short_window, long_window=long_window, dollars_per_trade=dollars_per_trade
        )
        agent = TradingAgent(config, strategy)
        agent.run_once(list(symbols))
    finally:
        logout()


if __name__ == "__main__":
    main()
