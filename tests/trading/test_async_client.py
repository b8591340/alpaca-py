import pytest
from alpaca.trading.requests import OrderRequest
from alpaca.trading.models import Order

@pytest.mark.asyncio
async def test_async_submit_order(httpx_mock, async_trading_client):
    # Mock response
    mock_order = {
        "id": "904837e3-3b76-47ec-b432-046db621571b",
        "client_order_id": "client_order_id",
        "symbol": "AAPL",
        "side": "buy",
        "type": "market",
        "qty": "10"
    }
    httpx_mock.post("/v2/orders").respond(json=mock_order)

    # Test async call
    order = await async_trading_client.submit_order(
        OrderRequest(symbol="AAPL", qty=10, side="buy")
    )

    # Verify
    assert isinstance(order, Order)
    assert order.id == "904837e3-3b76-47ec-b432-046db621571b"
    assert order.symbol == "AAPL"
