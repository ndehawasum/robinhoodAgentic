import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    username: str
    password: str
    live_trading: bool

    @classmethod
    def from_env(cls) -> "Config":
        username = os.environ.get("ROBINHOOD_USERNAME", "")
        password = os.environ.get("ROBINHOOD_PASSWORD", "")
        if not username or not password:
            raise ValueError(
                "ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD must be set (see .env.example)."
            )
        live_trading = os.environ.get("ROBINHOOD_LIVE_TRADING", "false").strip().lower() == "true"
        return cls(username=username, password=password, live_trading=live_trading)
