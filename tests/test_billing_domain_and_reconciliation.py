"""
Comprehensive tests for Billing Domain Models, State Machines,
Idempotency, Decoupled Entitlements, Refunds, Reconciliation, and Consent.
"""

import asyncio
import pytest
import sqlite3
import time

from services.billing.domain import (
    OrderStatus,
    PaymentStatus,
    EntitlementStatus,
    RefundStatus,
    InvalidStateTransitionError,
    OrderStateMachine,
    PaymentStateMachine,
    EntitlementStateMachine,
    RefundStateMachine,
    Order,
    PaymentTransaction,
    Entitlement,
    Refund,
    UserConsent,
)
from services.billing.stars_ledger import StarsLedger


# =============================================================================
# State Machine Unit Tests
# =============================================================================

def test_order_state_machine_valid_and_invalid():
    # Valid flow: PENDING -> PAID -> FULFILLED -> REFUNDED
    OrderStateMachine.validate_transition(OrderStatus.PENDING, OrderStatus.PAID)
    OrderStateMachine.validate_transition(OrderStatus.PAID, OrderStatus.FULFILLED)
    OrderStateMachine.validate_transition(OrderStatus.FULFILLED, OrderStatus.REFUNDED)

    # Illegal flow: CANCELLED -> PAID
    with pytest.raises(InvalidStateTransitionError):
        OrderStateMachine.validate_transition(OrderStatus.CANCELLED, OrderStatus.PAID)

    # Illegal flow: REFUNDED -> PAID
    with pytest.raises(InvalidStateTransitionError):
        OrderStateMachine.validate_transition(OrderStatus.REFUNDED, OrderStatus.PAID)


def test_payment_state_machine_valid_and_invalid():
    # Valid flow: PENDING -> PAID -> REFUNDED
    PaymentStateMachine.validate_transition(PaymentStatus.PENDING, PaymentStatus.PAID)
    PaymentStateMachine.validate_transition(PaymentStatus.PAID, PaymentStatus.REFUNDED)

    # Illegal flow: REFUNDED -> PAID
    with pytest.raises(InvalidStateTransitionError):
        PaymentStateMachine.validate_transition(PaymentStatus.REFUNDED, PaymentStatus.PAID)


def test_entitlement_state_machine_valid_and_invalid():
    # Valid flow: PENDING -> ACTIVE -> REVOKED
    EntitlementStateMachine.validate_transition(EntitlementStatus.PENDING, EntitlementStatus.ACTIVE)
    EntitlementStateMachine.validate_transition(EntitlementStatus.ACTIVE, EntitlementStatus.REVOKED)

    # Illegal flow: REVOKED -> ACTIVE
    with pytest.raises(InvalidStateTransitionError):
        EntitlementStateMachine.validate_transition(EntitlementStatus.REVOKED, EntitlementStatus.ACTIVE)


def test_refund_state_machine_valid_and_invalid():
    # Valid 4-stage lifecycle: REQUESTED -> APPROVED -> REFUNDED -> ENTITLEMENT_REVOKED
    RefundStateMachine.validate_transition(RefundStatus.REQUESTED, RefundStatus.APPROVED)
    RefundStateMachine.validate_transition(RefundStatus.APPROVED, RefundStatus.REFUNDED)
    RefundStateMachine.validate_transition(RefundStatus.REFUNDED, RefundStatus.ENTITLEMENT_REVOKED)

    # Illegal jump: REQUESTED -> ENTITLEMENT_REVOKED directly
    with pytest.raises(InvalidStateTransitionError):
        RefundStateMachine.validate_transition(RefundStatus.REQUESTED, RefundStatus.ENTITLEMENT_REVOKED)


# =============================================================================
# Domain Entities Unit Tests
# =============================================================================

def test_order_entity_lifecycle():
    order = Order(
        order_id="ord-101",
        workspace_id="ws-1",
        user_id=123,
        product_id="prod_vip",
        price=100,
        currency="XTR",
    )
    assert order.status == OrderStatus.PENDING
    assert order.paid_at is None

    order.mark_paid("charge-999")
    assert order.status == OrderStatus.PAID
    assert order.telegram_payment_charge_id == "charge-999"
    assert order.paid_at is not None

    order.mark_fulfilled()
    assert order.status == OrderStatus.FULFILLED

    order.mark_refunded()
    assert order.status == OrderStatus.REFUNDED
    assert order.refunded_at is not None


def test_entitlement_validity():
    now = time.time()
    ent = Entitlement(
        id=1,
        workspace_id="ws-1",
        user_id=123,
        product_id="prod_vip",
        order_id="ord-101",
        status=EntitlementStatus.ACTIVE,
        expires_at=now + 3600,
    )
    assert ent.is_currently_valid is True

    # Expired entitlement
    ent.expires_at = now - 10
    assert ent.is_currently_valid is False

    # Revoked entitlement
    ent.expires_at = now + 3600
    ent.revoke()
    assert ent.is_currently_valid is False
    assert ent.status == EntitlementStatus.REVOKED


def test_user_consent_model():
    consent = UserConsent(user_id=555, bot_started=False, marketing_opt_in=False)
    assert consent.is_eligible_for_dm is False

    # Started bot but hasn't opted in
    consent.bot_started = True
    assert consent.is_eligible_for_dm is False

    # Opted in
    consent.marketing_opt_in = True
    assert consent.is_eligible_for_dm is True

    # User explicitly opts out later
    consent.marketing_opt_out = True
    assert consent.is_eligible_for_dm is False


# =============================================================================
# Ledger End-to-End, Idempotency & Reconciliation Tests
# =============================================================================

def test_stars_ledger_idempotency_and_entitlement_grant(tmp_path):
    db_file = tmp_path / "test_ledger.sqlite"
    ledger = StarsLedger(db_file)

    user_id = 98765
    product = {"title": "VIP Access", "stars": 199, "sku": "vip_monthly"}
    order_id = ledger.create_order(user_id=user_id, product=product, campaign_id="camp_summer")

    # Pre-checkout validation
    valid_query = {"invoice_payload": order_id, "currency": "XTR", "total_amount": 199}
    assert ledger.validate_pre_checkout(valid_query, user_id=user_id) is not None
    assert ledger.validate_pre_checkout({"invoice_payload": order_id, "currency": "USD", "total_amount": 199}, user_id=user_id) is None
    assert ledger.validate_pre_checkout(valid_query, user_id=999) is None

    # Payment 1: successful
    payment_payload = {
        "invoice_payload": order_id,
        "telegram_payment_charge_id": "charge_abc_123",
        "currency": "XTR",
        "total_amount": 199,
    }
    res1 = ledger.apply_successful_payment(payment_payload, user_id=user_id, duration_days=30)
    assert res1["status"] == "success"
    assert res1["entitlement_granted"] is True

    # Verify active entitlement
    assert ledger.check_user_entitlement(user_id, "vip_monthly") is True

    # Payment 2: duplicate replay with same charge_id (Idempotency test)
    res2 = ledger.apply_successful_payment(payment_payload, user_id=user_id)
    assert res2["status"] == "already_processed"
    assert res2["entitlement_granted"] is False

    # Ensure only 1 entitlement was granted
    entitlements = ledger.list_user_entitlements(user_id)
    assert len(entitlements) == 1
    assert entitlements[0]["status"] == "active"

    ledger.close()


@pytest.mark.asyncio
async def test_stars_ledger_refund_and_entitlement_revocation(tmp_path):
    db_file = tmp_path / "test_refund.sqlite"
    ledger = StarsLedger(db_file)

    user_id = 112233
    product = {"title": "Special Pass", "stars": 99, "sku": "special_pass"}
    order_id = ledger.create_order(user_id=user_id, product=product)

    payment_payload = {
        "invoice_payload": order_id,
        "telegram_payment_charge_id": "charge_refund_test",
        "currency": "XTR",
        "total_amount": 99,
    }
    ledger.apply_successful_payment(payment_payload, user_id=user_id)
    assert ledger.check_user_entitlement(user_id, "special_pass") is True

    # Mock telegram refund API caller
    called_api = []
    async def mock_telegram_api(method, **kwargs):
        called_api.append((method, kwargs))
        return True

    refund_res = await ledger.process_refund(
        telegram_payment_charge_id="charge_refund_test",
        reason="customer_request",
        api_caller=mock_telegram_api,
    )

    assert refund_res["status"] == "refunded"
    assert len(called_api) == 1
    assert called_api[0][0] == "refundStarPayment"

    # Verify entitlement is revoked
    assert ledger.check_user_entitlement(user_id, "special_pass") is False
    ents = ledger.list_user_entitlements(user_id)
    assert len(ents) == 1
    assert ents[0]["status"] == "revoked"

    # Re-processing refund is idempotent
    second_refund = await ledger.process_refund(
        telegram_payment_charge_id="charge_refund_test",
        api_caller=mock_telegram_api,
    )
    assert second_refund["status"] == "already_refunded"

    ledger.close()


def test_stars_ledger_reconciliation(tmp_path):
    db_file = tmp_path / "test_reconciliation.sqlite"
    ledger = StarsLedger(db_file)

    # Setup internal payment
    user_id = 445566
    prod = {"title": "Pack", "stars": 50, "sku": "pack"}
    order_id = ledger.create_order(user_id=user_id, product=prod)
    ledger.apply_successful_payment({
        "invoice_payload": order_id,
        "telegram_payment_charge_id": "tx_matched_1",
        "currency": "XTR",
        "total_amount": 50,
    }, user_id=user_id)

    # Simulated transactions returned from Telegram getStarTransactions
    telegram_transactions = [
        {"id": "tx_matched_1", "amount": 50},  # Matched
        {"id": "tx_unknown_tele", "amount": 100},  # In Telegram but not in ledger
    ]

    report = ledger.reconcile_with_star_transactions(telegram_transactions)
    assert report["matched_count"] == 1
    assert report["unmatched_telegram_count"] == 1
    assert report["unmatched_ledger_count"] == 0
    assert report["is_fully_reconciled"] is False

    ledger.close()


def test_consent_and_revenue_per_eligible_user(tmp_path):
    db_file = tmp_path / "test_consent.sqlite"
    ledger = StarsLedger(db_file)

    # Add consented users
    ledger.record_user_consent(user_id=1, bot_started=True, marketing_opt_in=True)
    ledger.record_user_consent(user_id=2, bot_started=True, marketing_opt_in=True)
    ledger.record_user_consent(user_id=3, bot_started=True, marketing_opt_in=False)  # Not opted in

    assert ledger.is_user_eligible_for_marketing(1) is True
    assert ledger.is_user_eligible_for_marketing(2) is True
    assert ledger.is_user_eligible_for_marketing(3) is False
    assert ledger.count_eligible_marketing_users() == 2

    # User 1 buys a 199 Stars product
    order_id = ledger.create_order(user_id=1, product={"title": "Pro", "stars": 199, "sku": "pro"})
    ledger.apply_successful_payment({
        "invoice_payload": order_id,
        "telegram_payment_charge_id": "charge_econ_1",
        "currency": "XTR",
        "total_amount": 199,
    }, user_id=1)

    econ = ledger.calculate_revenue_per_eligible_user()
    assert econ["eligible_users_count"] == 2
    assert econ["net_revenue_xtr"] == 199
    # Revenue per eligible user = 199 / 2 = 99.5
    assert econ["revenue_per_eligible_user"] == 99.5
    assert econ["conversion_rate"] == 0.5  # 1 payer out of 2 eligible users

    ledger.close()
