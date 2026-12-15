"""
Tests for TelegramStarsPaymentHandler.
Verifies end-to-end payment lifecycle:
- Invoice dispatch
- Pre-checkout query validation (no entitlement grant)
- Successful payment processing (idempotent entitlement grant & delivery)
- Refund execution with entitlement revocation
- Consent recording on /start
"""

from typing import Generator

import pytest
from services.billing.stars_ledger import StarsLedger
from services.telegram.stars_payment_handler import TelegramStarsPaymentHandler


@pytest.fixture
def mock_api():
    calls = []

    async def _api(method, **kwargs):
        calls.append((method, kwargs))
        if method == "sendInvoice":
            return {"message_id": 1001}
        elif method == "answerPreCheckoutQuery":
            return True
        elif method == "sendMessage":
            return {"message_id": 1002}
        elif method == "refundStarPayment":
            return True
        return True

    _api.calls = calls
    return _api


@pytest.fixture
def catalog():
    return {
        "vip_monthly": {
            "title": "VIP Club Monthly",
            "description": "Exclusive content access",
            "stars": 150,
            "content": "SECRET_VIP_INVITE_LINK",
        },
        "starter_pack": {
            "title": "Starter Pack",
            "description": "Starter credits",
            "stars": 50,
            "content": "STARTER_PROMO_CODE",
        },
    }


@pytest.fixture
def handler(tmp_path, mock_api, catalog) -> Generator[TelegramStarsPaymentHandler, None, None]:
    db_path = tmp_path / "test_handler.sqlite"
    ledger = StarsLedger(db_path)
    h = TelegramStarsPaymentHandler(
        ledger=ledger,
        api_caller=mock_api,
        catalog=catalog,
    )
    yield h
    ledger.close()


@pytest.mark.asyncio
async def test_send_invoice_success_and_ledger_order_creation(handler, mock_api) -> None:
    order_id = await handler.send_invoice(
        chat_id=12345,
        user_id=12345,
        product_sku_or_dict="vip_monthly",
        campaign_id="spring_launch",
    )
    assert order_id is not None
    assert len(mock_api.calls) == 1

    method, kwargs = mock_api.calls[0]
    assert method == "sendInvoice"
    assert kwargs["currency"] == "XTR"
    assert kwargs["provider_token"] == ""
    assert kwargs["payload"] == order_id
    assert kwargs["prices"][0]["amount"] == 150

    # Verify order in ledger
    order = handler.ledger.get_order(order_id)
    assert order["status"] == "pending"
    assert order["product_id"] == "vip_monthly"
    assert order["price_xtr"] == 150


@pytest.mark.asyncio
async def test_pre_checkout_query_approves_without_granting_entitlement(handler, mock_api) -> None:
    user_id = 999
    order_id = await handler.send_invoice(
        chat_id=user_id,
        user_id=user_id,
        product_sku_or_dict="vip_monthly",
    )

    query = {
        "id": "query_test_123",
        "from": {"id": user_id},
        "currency": "XTR",
        "total_amount": 150,
        "invoice_payload": order_id,
    }

    approved = await handler.handle_pre_checkout_query(query)
    assert approved is True

    # Check Telegram API call
    answer_call = [c for c in mock_api.calls if c[0] == "answerPreCheckoutQuery"]
    assert len(answer_call) == 1
    assert answer_call[0][1]["ok"] is True

    # P0 RULE: Entitlement must NOT be granted yet
    assert handler.ledger.check_user_entitlement(user_id, "vip_monthly") is False
    order = handler.ledger.get_order(order_id)
    assert order["status"] == "pending"


@pytest.mark.asyncio
async def test_pre_checkout_query_rejects_amount_mismatch(handler, mock_api) -> None:
    user_id = 888
    order_id = await handler.send_invoice(
        chat_id=user_id,
        user_id=user_id,
        product_sku_or_dict="vip_monthly",
    )

    tampered_query = {
        "id": "query_tampered",
        "from": {"id": user_id},
        "currency": "XTR",
        "total_amount": 1,  # User tried paying 1 star instead of 150
        "invoice_payload": order_id,
    }

    approved = await handler.handle_pre_checkout_query(tampered_query)
    assert approved is False

    answer_call = [c for c in mock_api.calls if c[0] == "answerPreCheckoutQuery"]
    assert len(answer_call) == 1
    assert answer_call[0][1]["ok"] is False


@pytest.mark.asyncio
async def test_successful_payment_grants_entitlement_and_delivers_idempotently(handler, mock_api) -> None:
    user_id = 777
    order_id = await handler.send_invoice(
        chat_id=user_id,
        user_id=user_id,
        product_sku_or_dict="vip_monthly",
    )

    payment_message = {
        "message_id": 501,
        "from": {"id": user_id},
        "chat": {"id": user_id},
        "successful_payment": {
            "currency": "XTR",
            "total_amount": 150,
            "invoice_payload": order_id,
            "telegram_payment_charge_id": "charge_stars_777",
        },
    }

    # 1. First execution
    res1 = await handler.handle_successful_payment(payment_message)
    assert res1["status"] == "success"
    assert res1["entitlement_granted"] is True

    # Verify active entitlement and order status
    assert handler.ledger.check_user_entitlement(user_id, "vip_monthly") is True
    order = handler.ledger.get_order(order_id)
    assert order["status"] == "delivered"

    # Delivery messages sent (content + receipt)
    sent_msgs = [c for c in mock_api.calls if c[0] == "sendMessage"]
    assert len(sent_msgs) == 2  # Content + Receipt

    # 2. Duplicate update arrives (re-delivery test)
    res2 = await handler.handle_successful_payment(payment_message)
    assert res2["status"] == "already_processed"
    assert res2["entitlement_granted"] is False

    # Entitlement count still exactly 1
    ents = handler.ledger.list_user_entitlements(user_id)
    assert len(ents) == 1


@pytest.mark.asyncio
async def test_refund_revokes_entitlement_and_notifies(handler, mock_api) -> None:
    user_id = 666
    order_id = await handler.send_invoice(
        chat_id=user_id,
        user_id=user_id,
        product_sku_or_dict="starter_pack",
    )

    await handler.handle_successful_payment({
        "message_id": 601,
        "from": {"id": user_id},
        "chat": {"id": user_id},
        "successful_payment": {
            "currency": "XTR",
            "total_amount": 50,
            "invoice_payload": order_id,
            "telegram_payment_charge_id": "charge_refund_666",
        },
    })
    assert handler.ledger.check_user_entitlement(user_id, "starter_pack") is True

    # Execute refund
    refund_res = await handler.process_refund("charge_refund_666", reason="dissatisfied")
    assert refund_res["status"] == "refunded"

    # Verify Telegram refundStarPayment API was called
    refund_calls = [c for c in mock_api.calls if c[0] == "refundStarPayment"]
    assert len(refund_calls) == 1
    assert refund_calls[0][1]["telegram_payment_charge_id"] == "charge_refund_666"

    # Entitlement must be revoked
    assert handler.ledger.check_user_entitlement(user_id, "starter_pack") is False


@pytest.mark.asyncio
async def test_handle_update_routes_correctly(handler, mock_api) -> None:
    user_id = 555

    # Test /start records consent
    start_update = {
        "message": {
            "from": {"id": user_id},
            "chat": {"id": user_id},
            "text": "/start ref_campaign",
        }
    }
    routed_start = await handler.handle_update(start_update)
    assert routed_start["type"] == "bot_started"
    assert handler.ledger.is_user_eligible_for_marketing(user_id) is True

    # Test /buy starter_pack routes to sendInvoice
    buy_update = {
        "message": {
            "from": {"id": user_id},
            "chat": {"id": user_id},
            "text": "/buy starter_pack",
        }
    }
    routed_buy = await handler.handle_update(buy_update)
    assert routed_buy["type"] == "invoice_sent"
    assert routed_buy["sku"] == "starter_pack"
