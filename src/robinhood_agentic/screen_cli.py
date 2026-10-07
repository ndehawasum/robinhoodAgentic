import logging

import click

from .auth import login, logout
from .client import RobinhoodClient
from .config import Config
from .strike_selection import (
    OptionType,
    Style,
    Timeframe,
    format_spread_table,
    format_table,
    recommend_debit_spreads,
    recommend_options,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


@click.command()
@click.argument("symbol")
@click.option(
    "--type",
    "option_type",
    type=click.Choice([t.value for t in OptionType]),
    required=True,
    help="Calls or puts (spread direction, with --spread).",
)
@click.option(
    "--timeframe",
    type=click.Choice([t.value for t in Timeframe]),
    default=Timeframe.ZERO_DTE.value,
    show_default=True,
    help="Target expiration bucket.",
)
@click.option(
    "--style",
    type=click.Choice([s.value for s in Style]),
    default=Style.LEVERAGED.value,
    show_default=True,
    help="Delta band style for monthly/LEAPS timeframes (leveraged vs stock-replacement).",
)
@click.option("--expiration", "expiration_date", default=None, help="Exact YYYY-MM-DD expiration, overrides --timeframe.")
@click.option(
    "--spread",
    is_flag=True,
    default=False,
    help="Screen defined-risk debit vertical spreads instead of single-leg buys.",
)
def main(symbol: str, option_type: str, timeframe: str, style: str, expiration_date: str | None, spread: bool) -> None:
    """Recommend option strikes to buy for SYMBOL, per options-buying-strike-selection-plan.md.

    This only screens strikes/expirations - it does not place orders and has no
    directional opinion of its own; you're telling it call or put.
    """
    config = Config.from_env()
    login(config)
    try:
        client = RobinhoodClient()
        if spread:
            result = recommend_debit_spreads(
                client,
                symbol,
                OptionType(option_type),
                timeframe=Timeframe(timeframe),
                style=Style(style),
                expiration_date=expiration_date,
            )
            click.echo(format_spread_table(result))
        else:
            result = recommend_options(
                client,
                symbol,
                OptionType(option_type),
                timeframe=Timeframe(timeframe),
                style=Style(style),
                expiration_date=expiration_date,
            )
            click.echo(format_table(result))
    finally:
        logout()


if __name__ == "__main__":
    main()
