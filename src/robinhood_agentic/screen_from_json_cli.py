import json

import click

from .strike_selection import (
    OptionType,
    Style,
    Timeframe,
    format_spread_table,
    format_table,
    screen_debit_spread_chain,
    screen_option_chain,
)


@click.command()
@click.argument("json_path", type=click.Path(exists=True))
@click.option(
    "--spread",
    is_flag=True,
    default=False,
    help="Screen defined-risk debit vertical spreads instead of single-leg buys.",
)
def main(json_path: str, spread: bool) -> None:
    """Run the strike screener against pre-fetched market data instead of a live
    robin_stocks session - e.g. data pulled via the Robinhood MCP tools in a
    Claude session that has no robin_stocks login.

    JSON_PATH shape:
    \b
    {
      "symbol": "AAPL",
      "option_type": "call",
      "expiration_date": "2026-09-05",
      "spot_price": 227.50,
      "atm_iv": 0.28,
      "atr": 3.2,
      "timeframe": "weekly",
      "style": "leveraged",
      "strikes": {
        "225.0": {"delta": "0.55", "implied_volatility": "0.27", "mark_price": "4.20"},
        "230.0": {"delta": "0.40", "implied_volatility": "0.29", "mark_price": "2.10"}
      }
    }

    atr, timeframe, and style are optional (atr enables the EM/ATR divergence
    check; timeframe defaults to 0dte, style to leveraged). With --spread, the
    same "strikes" data is paired long/short into debit verticals instead of
    screened as single-leg buys - more strikes in "strikes" means more pairs to
    consider, so include a few strikes further OTM than you would for a
    single-leg screen.
    """
    with open(json_path) as f:
        payload = json.load(f)

    option_type = OptionType(payload["option_type"])
    expiration_date = payload["expiration_date"]
    spot_price = float(payload["spot_price"])
    atm_iv = float(payload["atm_iv"]) if payload.get("atm_iv") is not None else None
    atr = float(payload["atr"]) if payload.get("atr") is not None else None
    strikes_data = {float(k): v for k, v in payload["strikes"].items()}
    timeframe = Timeframe(payload.get("timeframe", Timeframe.ZERO_DTE.value))
    style = Style(payload.get("style", Style.LEVERAGED.value))

    if spread:
        result = screen_debit_spread_chain(
            symbol=payload["symbol"],
            option_type=option_type,
            expiration_date=expiration_date,
            spot_price=spot_price,
            atm_iv=atm_iv,
            atr=atr,
            strikes_data=strikes_data,
            timeframe=timeframe,
            style=style,
        )
        click.echo(format_spread_table(result))
    else:
        result = screen_option_chain(
            symbol=payload["symbol"],
            option_type=option_type,
            expiration_date=expiration_date,
            spot_price=spot_price,
            atm_iv=atm_iv,
            atr=atr,
            strikes_data=strikes_data,
            timeframe=timeframe,
            style=style,
        )
        click.echo(format_table(result))


if __name__ == "__main__":
    main()
