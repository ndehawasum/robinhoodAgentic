import logging

import robin_stocks.robinhood as rh

from .config import Config

logger = logging.getLogger(__name__)


def login(config: Config) -> None:
    """Log in to Robinhood, prompting for MFA/2FA interactively if required."""
    rh.login(username=config.username, password=config.password, store_session=True)
    logger.info("Logged in to Robinhood as %s", config.username)


def logout() -> None:
    rh.logout()
    logger.info("Logged out of Robinhood")
