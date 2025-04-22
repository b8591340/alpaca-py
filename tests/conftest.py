import pytest
import respx

from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.historical.corporate_actions import CorporateActionsClient
from alpaca.data.historical.crypto import CryptoHistoricalDataClient
from alpaca.data.historical.news import NewsClient
from alpaca.data.historical.option import OptionHistoricalDataClient
from alpaca.data.historical.screener import ScreenerClient
from alpaca.trading.client import TradingClient, AsyncTradingClient

pytest_plugins = ("pytest_asyncio",)


@pytest.fixture
def httpx_mock():
    with respx.mock(base_url="https://paper-api.alpaca.markets") as m:
        yield m


@pytest.fixture
def trading_client():
    client = TradingClient("key-id", "secret-key")
    return client


@pytest.fixture
def async_trading_client():
    return AsyncTradingClient("key-id", "secret-key", paper=True)


@pytest.fixture
def stock_client():
    client = StockHistoricalDataClient("key-id", "secret-key")
    return client


@pytest.fixture
def news_client():
    client = NewsClient("key-id", "secret-key")
    return client


@pytest.fixture
def corporate_actions_client():
    client = CorporateActionsClient("key-id", "secret-key")
    return client


@pytest.fixture
def raw_stock_client():
    raw_client = StockHistoricalDataClient("key-id", "secret-key", raw_data=True)
    return raw_client


@pytest.fixture
def crypto_client():
    client = CryptoHistoricalDataClient("key-id", "secret-key")
    return client


@pytest.fixture
def option_client() -> OptionHistoricalDataClient:
    client = OptionHistoricalDataClient("key-id", "secret-key")
    return client


@pytest.fixture
def screener_client():
    return ScreenerClient("key-id", "secret-key")


@pytest.fixture
def raw_screener_client():
    return ScreenerClient("key-id", "secret-key", raw_data=True)


@pytest.fixture
def raw_crypto_client():
    raw_client = CryptoHistoricalDataClient("key-id", "secret-key", raw_data=True)
    return raw_client
