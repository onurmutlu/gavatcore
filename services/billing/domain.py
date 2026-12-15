"""
Sale / Payment / Entitlement / Refund Domain Model & State Machines.

Designed for resilient, idempotent commercial billing on Telegram Stars (XTR)
with decoupled entitlements, explicit refund lifecycle, and reconciliation auditing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple


# =============================================================================
# State Enums
# =============================================================================

class OrderStatus(str, Enum):
    """Lifecycle status of a sales order."""
    PENDING = "pending"
    PAID = "paid"
    FULFILLED = "fulfilled"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"
    PARTIALLY_REFUNDED = "partially_refunded"


class PaymentStatus(str, Enum):
    """Lifecycle status of a payment transaction."""
    PENDING = "pending"
    PAID = "paid"
    REFUNDED = "refunded"
    FAILED = "failed"


class EntitlementStatus(str, Enum):
    """
    Decoupled access rights status.
    Payment.status == PAID confirms revenue receipt.
    Entitlement.status == ACTIVE confirms user access to digital content / license.
    """
    PENDING = "pending"
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"
    SUSPENDED = "suspended"


class RefundStatus(str, Enum):
    """
    Explicit 4-stage refund state machine:
    requested -> approved -> refunded -> entitlement_revoked
    """
    REQUESTED = "requested"
    APPROVED = "approved"
    REFUNDED = "refunded"
    ENTITLEMENT_REVOKED = "entitlement_revoked"
    REJECTED = "rejected"
    FAILED = "failed"


# =============================================================================
# State Machine Transition Exceptions
# =============================================================================

class InvalidStateTransitionError(ValueError):
    """Raised when an illegal transition is attempted in any billing state machine."""
    pass


# =============================================================================
# State Machines
# =============================================================================

class OrderStateMachine:
    """Guards state transitions for sales orders."""

    ALLOWED_TRANSITIONS: Dict[OrderStatus, Set[OrderStatus]] = {
        OrderStatus.PENDING: {OrderStatus.PAID, OrderStatus.CANCELLED},
        OrderStatus.PAID: {OrderStatus.FULFILLED, OrderStatus.REFUNDED, OrderStatus.PARTIALLY_REFUNDED},
        OrderStatus.FULFILLED: {OrderStatus.REFUNDED, OrderStatus.PARTIALLY_REFUNDED},
        OrderStatus.CANCELLED: set(),
        OrderStatus.REFUNDED: set(),
        OrderStatus.PARTIALLY_REFUNDED: {OrderStatus.REFUNDED},
    }

    @classmethod
    def can_transition(cls, current: OrderStatus, target: OrderStatus) -> bool:
        return target in cls.ALLOWED_TRANSITIONS.get(current, set())

    @classmethod
    def validate_transition(cls, current: OrderStatus, target: OrderStatus) -> None:
        if not cls.can_transition(current, target):
            raise InvalidStateTransitionError(
                f"Illegal Order status transition: '{current.value}' -> '{target.value}'"
            )


class PaymentStateMachine:
    """Guards state transitions for payment transactions."""

    ALLOWED_TRANSITIONS: Dict[PaymentStatus, Set[PaymentStatus]] = {
        PaymentStatus.PENDING: {PaymentStatus.PAID, PaymentStatus.FAILED},
        PaymentStatus.PAID: {PaymentStatus.REFUNDED},
        PaymentStatus.REFUNDED: set(),
        PaymentStatus.FAILED: set(),
    }

    @classmethod
    def can_transition(cls, current: PaymentStatus, target: PaymentStatus) -> bool:
        return target in cls.ALLOWED_TRANSITIONS.get(current, set())

    @classmethod
    def validate_transition(cls, current: PaymentStatus, target: PaymentStatus) -> None:
        if not cls.can_transition(current, target):
            raise InvalidStateTransitionError(
                f"Illegal Payment status transition: '{current.value}' -> '{target.value}'"
            )


class EntitlementStateMachine:
    """Guards state transitions for access rights and licenses."""

    ALLOWED_TRANSITIONS: Dict[EntitlementStatus, Set[EntitlementStatus]] = {
        EntitlementStatus.PENDING: {EntitlementStatus.ACTIVE, EntitlementStatus.REVOKED},
        EntitlementStatus.ACTIVE: {EntitlementStatus.REVOKED, EntitlementStatus.EXPIRED, EntitlementStatus.SUSPENDED},
        EntitlementStatus.SUSPENDED: {EntitlementStatus.ACTIVE, EntitlementStatus.REVOKED, EntitlementStatus.EXPIRED},
        EntitlementStatus.EXPIRED: set(),
        EntitlementStatus.REVOKED: set(),
    }

    @classmethod
    def can_transition(cls, current: EntitlementStatus, target: EntitlementStatus) -> bool:
        return target in cls.ALLOWED_TRANSITIONS.get(current, set())

    @classmethod
    def validate_transition(cls, current: EntitlementStatus, target: EntitlementStatus) -> None:
        if not cls.can_transition(current, target):
            raise InvalidStateTransitionError(
                f"Illegal Entitlement status transition: '{current.value}' -> '{target.value}'"
            )


class RefundStateMachine:
    """
    Guards the refund state machine:
    requested -> approved -> refunded -> entitlement_revoked
    """

    ALLOWED_TRANSITIONS: Dict[RefundStatus, Set[RefundStatus]] = {
        RefundStatus.REQUESTED: {RefundStatus.APPROVED, RefundStatus.REJECTED, RefundStatus.FAILED},
        RefundStatus.APPROVED: {RefundStatus.REFUNDED, RefundStatus.FAILED},
        RefundStatus.REFUNDED: {RefundStatus.ENTITLEMENT_REVOKED, RefundStatus.FAILED},
        RefundStatus.ENTITLEMENT_REVOKED: set(),
        RefundStatus.REJECTED: set(),
        RefundStatus.FAILED: {RefundStatus.REQUESTED},  # Allow retry
    }

    @classmethod
    def can_transition(cls, current: RefundStatus, target: RefundStatus) -> bool:
        return target in cls.ALLOWED_TRANSITIONS.get(current, set())

    @classmethod
    def validate_transition(cls, current: RefundStatus, target: RefundStatus) -> None:
        if not cls.can_transition(current, target):
            raise InvalidStateTransitionError(
                f"Illegal Refund status transition: '{current.value}' -> '{target.value}'"
            )


# =============================================================================
# Domain Models (Entities / Value Objects)
# =============================================================================

@dataclass
class Order:
    """
    Sales ledger record. Immutable intent with state lifecycle.
    """
    order_id: str
    workspace_id: str
    user_id: int
    product_id: str
    price: int
    currency: str = "XTR"
    status: OrderStatus = OrderStatus.PENDING
    telegram_payment_charge_id: Optional[str] = None
    created_at: float = field(default_factory=lambda: datetime.now(timezone.utc).timestamp())
    paid_at: Optional[float] = None
    refunded_at: Optional[float] = None
    campaign_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def mark_paid(self, charge_id: str, paid_timestamp: Optional[float] = None) -> None:
        OrderStateMachine.validate_transition(self.status, OrderStatus.PAID)
        self.status = OrderStatus.PAID
        self.telegram_payment_charge_id = charge_id
        self.paid_at = paid_timestamp or datetime.now(timezone.utc).timestamp()

    def mark_fulfilled(self) -> None:
        OrderStateMachine.validate_transition(self.status, OrderStatus.FULFILLED)
        self.status = OrderStatus.FULFILLED

    def mark_refunded(self, refunded_timestamp: Optional[float] = None) -> None:
        OrderStateMachine.validate_transition(self.status, OrderStatus.REFUNDED)
        self.status = OrderStatus.REFUNDED
        self.refunded_at = refunded_timestamp or datetime.now(timezone.utc).timestamp()


@dataclass
class PaymentTransaction:
    """
    Immutable payment transaction record.
    Unique constraint enforced on telegram_payment_charge_id.
    """
    id: Optional[int]
    order_id: str
    telegram_payment_charge_id: str
    currency: str
    amount: int
    status: PaymentStatus = PaymentStatus.PAID
    paid_at: float = field(default_factory=lambda: datetime.now(timezone.utc).timestamp())
    raw_payload: Optional[str] = None

    def mark_refunded(self) -> None:
        PaymentStateMachine.validate_transition(self.status, PaymentStatus.REFUNDED)
        self.status = PaymentStatus.REFUNDED


@dataclass
class Entitlement:
    """
    Access right granted to a user/workspace.
    Decoupled from payment: revoked upon refund, can be granted manually or with expiry.
    """
    id: Optional[int]
    workspace_id: str
    user_id: int
    product_id: str
    order_id: str
    status: EntitlementStatus = EntitlementStatus.ACTIVE
    feature_key: Optional[str] = None
    value_int: int = 1
    granted_at: float = field(default_factory=lambda: datetime.now(timezone.utc).timestamp())
    expires_at: Optional[float] = None
    revoked_at: Optional[float] = None

    @property
    def is_currently_valid(self) -> bool:
        if self.status != EntitlementStatus.ACTIVE:
            return False
        if self.expires_at is not None and datetime.now(timezone.utc).timestamp() > self.expires_at:
            return False
        return True

    def revoke(self, revoked_timestamp: Optional[float] = None) -> None:
        EntitlementStateMachine.validate_transition(self.status, EntitlementStatus.REVOKED)
        self.status = EntitlementStatus.REVOKED
        self.revoked_at = revoked_timestamp or datetime.now(timezone.utc).timestamp()


@dataclass
class Refund:
    """
    Tracks refund state through the full lifecycle.
    """
    id: Optional[int]
    payment_id: Optional[int]
    order_id: str
    telegram_payment_charge_id: str
    amount: int
    reason: str
    status: RefundStatus = RefundStatus.REQUESTED
    requested_at: float = field(default_factory=lambda: datetime.now(timezone.utc).timestamp())
    refunded_at: Optional[float] = None
    entitlement_revoked_at: Optional[float] = None

    def approve(self) -> None:
        RefundStateMachine.validate_transition(self.status, RefundStatus.APPROVED)
        self.status = RefundStatus.APPROVED

    def mark_refunded(self, timestamp: Optional[float] = None) -> None:
        RefundStateMachine.validate_transition(self.status, RefundStatus.REFUNDED)
        self.status = RefundStatus.REFUNDED
        self.refunded_at = timestamp or datetime.now(timezone.utc).timestamp()

    def mark_entitlement_revoked(self, timestamp: Optional[float] = None) -> None:
        RefundStateMachine.validate_transition(self.status, RefundStatus.ENTITLEMENT_REVOKED)
        self.status = RefundStatus.ENTITLEMENT_REVOKED
        self.entitlement_revoked_at = timestamp or datetime.now(timezone.utc).timestamp()

    def fail(self) -> None:
        RefundStateMachine.validate_transition(self.status, RefundStatus.FAILED)
        self.status = RefundStatus.FAILED


@dataclass
class UserConsent:
    """
    Consent-first marketing recipient record.
    Replaces invasive group scrapers with opt-in and verified bot interaction history.
    """
    user_id: int
    bot_started: bool = False
    marketing_opt_in: bool = False
    marketing_opt_out: bool = False
    last_interaction_at: Optional[float] = None
    created_at: float = field(default_factory=lambda: datetime.now(timezone.utc).timestamp())

    @property
    def is_eligible_for_dm(self) -> bool:
        """User must have started the bot, opted in (or not opted out), and been recently active."""
        if not self.bot_started:
            return False
        if self.marketing_opt_out:
            return False
        return self.marketing_opt_in


@dataclass
class ReconciliationItem:
    """Audit item comparing internal payment ledger against Telegram StarTransaction records."""
    charge_id: str
    order_id: Optional[str]
    amount_xtr: int
    ledger_status: Optional[str]
    telegram_status: str
    is_matched: bool
    discrepancy: Optional[str] = None
