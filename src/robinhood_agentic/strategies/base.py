from abc import ABC, abstractmethod

from ..client import RobinhoodClient
from ..orders import OrderIntent


class Strategy(ABC):
    """A strategy inspects the market/account via the client and proposes order intents."""

    @abstractmethod
    def decide(self, client: RobinhoodClient, symbols: list[str]) -> list[OrderIntent]:
        ...
