"""
GavatCore Multi-Tenant SaaS Domain Models
=========================================

This module defines the core domain models used by GavatCore's
multi-tenant SaaS architecture.

The primary architectural rule of this module is tenant isolation:

    Every operational SaaS resource MUST be associated with a workspace_id.

A Workspace represents the tenant boundary of the system. Telegram bots,
channels, campaigns, subscriptions, entitlements, usage records, and audit
events must never cross workspace boundaries.

The models in this file are intentionally framework-agnostic dataclasses.
They describe the application's domain layer and can later be mapped to
database models, ORM entities, API schemas, or persistence adapters.


DOMAIN OVERVIEW
---------------

User
    Represents a platform-level GavatCore user.

    A user may own or participate in one or more workspaces.

    Platform roles:
        - user
        - superadmin


Workspace
    Represents an isolated SaaS tenant.

    All operational resources belonging to a customer are grouped under
    a workspace.

    Examples:
        - Telegram bots
        - Telegram channels
        - campaigns
        - subscriptions
        - entitlements
        - usage events
        - audit logs


WorkspaceMember
    Connects users to workspaces and defines workspace-level permissions.

    Supported roles:
        - owner
        - admin
        - member
        - viewer


TelegramBotConnection
    Represents a Telegram bot connected to a workspace.

    Stores:
        - bot token
        - Telegram bot ID
        - bot identity
        - verification state
        - connection status

    The bot must be verified against Telegram before it can be used for
    production operations.


TelegramChannelConnection
    Represents a Telegram channel connected to a workspace through a bot.

    Tracks whether the bot:
        - is an administrator
        - can publish messages
        - can currently reach the channel

    Campaign publishing should only be allowed when the required Telegram
    permissions have been verified.


Plan
    Defines a commercial SaaS plan.

    A plan controls limits such as:
        - number of Telegram bots
        - number of Telegram channels
        - number of campaigns
        - monthly message quota
        - AI feature access

    price_xtr represents the subscription price in Telegram Stars (XTR).


Subscription
    Represents the active commercial relationship between a workspace
    and a SaaS plan.

    Tracks:
        - selected plan
        - subscription status
        - billing period
        - cancellation state
        - Telegram payment/charge reference

    Typical states:
        - active
        - past_due
        - canceled
        - expired


Entitlement
    Represents a concrete permission, feature flag, or quota granted to
    a workspace.

    Entitlements allow the system to separate commercial plan definitions
    from runtime authorization.

    Examples:
        - ai_enabled
        - max_campaigns
        - max_monthly_messages
        - premium_analytics
        - custom_campaign_limits


Campaign
    Represents a Telegram publishing campaign owned by a workspace.

    Contains:
        - target channel
        - campaign messages
        - execution interval
        - campaign lifecycle state

    Typical states:
        - draft
        - active
        - paused
        - completed


CampaignDelivery
    Represents an individual campaign delivery attempt.

    Used for:
        - delivery history
        - failure tracking
        - retry logic
        - campaign analytics
        - operational debugging


UsageEvent
    Records metered SaaS usage for a workspace.

    Example metrics:
        - messages_sent
        - campaigns_run
        - ai_tokens_consumed

    Usage events can later be aggregated for:
        - quota enforcement
        - billing
        - analytics
        - abuse detection


AuditLog
    Records security-sensitive and operational actions performed inside
    a workspace.

    Examples:
        - bot connected
        - channel verified
        - campaign started
        - subscription changed
        - entitlement granted
        - payment refunded
        - resource access denied

    Audit records should be append-only whenever possible.


MULTI-TENANCY RULES
-------------------

1. Operational resources must include workspace_id.

2. Database queries must always be scoped by workspace_id.

3. Workspace ownership must be validated before mutations.

4. Resource IDs alone must never be trusted for authorization.

5. Cross-workspace access must be rejected even when the resource ID exists.

6. Platform-level objects such as User and Plan may exist outside an
   individual workspace.

7. Secrets such as Telegram bot tokens must be encrypted before persistent
   storage in production.


SAAS FLOW
---------

A typical GavatCore SaaS lifecycle is:

    User
      |
      v
    Workspace
      |
      +--> Subscription --> Plan
      |
      +--> Entitlements
      |
      +--> TelegramBotConnection
      |         |
      |         v
      |    TelegramChannelConnection
      |         |
      |         v
      |      Campaign
      |         |
      |         v
      |   CampaignDelivery
      |
      +--> UsageEvent
      |
      +--> AuditLog


DESIGN INTENT
-------------

These dataclasses represent domain concepts, not persistence logic.

They should remain independent from:

    - SQLAlchemy
    - FastAPI
    - Telegram SDK implementations
    - payment providers
    - Redis
    - background workers

Persistence, validation, Telegram API calls, payment verification,
authorization, and business rules should be implemented in dedicated
service/repository layers.

This separation keeps the GavatCore domain portable, testable, and easier
to evolve as the product grows from a Telegram tool into a full
multi-tenant SaaS platform.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


@dataclass
class User:
    id: int
    telegram_id: int
    username: Optional[str] = None
    email: Optional[str] = None
    full_name: Optional[str] = None
    role: str = "user"  # 'user', 'superadmin'
    created_at: Optional[str] = None


@dataclass
class Workspace:
    id: str
    owner_id: int
    name: str
    slug: str
    status: str = "active"  # 'active', 'suspended', 'archived'
    created_at: Optional[str] = None


@dataclass
class WorkspaceMember:
    id: int
    workspace_id: str
    user_id: int
    role: str = "member"  # 'owner', 'admin', 'member', 'viewer'
    joined_at: Optional[str] = None


@dataclass
class TelegramBotConnection:
    id: int
    workspace_id: str
    bot_token: str
    bot_id: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    is_verified: bool = False
    status: str = "active"  # 'active', 'inactive', 'revoked'
    last_checked_at: Optional[str] = None
    created_at: Optional[str] = None


@dataclass
class TelegramChannelConnection:
    id: int
    workspace_id: str
    bot_id: int
    channel_id: int
    title: Optional[str] = None
    username: Optional[str] = None
    is_admin: bool = False
    can_post_messages: bool = False
    status: str = "connected"  # 'connected', 'permission_denied', 'unreachable'
    verified_at: Optional[str] = None
    created_at: Optional[str] = None


@dataclass
class Plan:
    id: str
    name: str
    slug: str
    price_xtr: int
    billing_interval_days: int = 30
    max_bots: int = 1
    max_channels: int = 1
    max_campaigns: int = 2
    max_monthly_messages: int = 500
    can_use_ai: bool = False
    features: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Subscription:
    id: int
    workspace_id: str
    plan_id: str
    status: str = "active"  # 'active', 'past_due', 'canceled', 'expired'
    started_at: Optional[str] = None
    current_period_end: Optional[str] = None
    cancel_at_period_end: bool = False
    charge_id: Optional[str] = None


@dataclass
class Entitlement:
    id: int
    workspace_id: str
    feature_key: str
    value_int: int = 1
    is_enabled: bool = True
    granted_at: Optional[str] = None
    expires_at: Optional[str] = None


@dataclass
class Campaign:
    id: str
    workspace_id: str
    channel_id: int
    name: str
    messages: List[str] = field(default_factory=list)
    status: str = "draft"  # 'draft', 'active', 'paused', 'completed'
    interval_seconds: int = 3600
    created_at: Optional[str] = None


@dataclass
class CampaignDelivery:
    id: int
    campaign_id: str
    workspace_id: str
    channel_id: int
    message: str
    status: str = "sent"  # 'sent', 'failed'
    error: Optional[str] = None
    delivered_at: Optional[str] = None


@dataclass
class UsageEvent:
    id: int
    workspace_id: str
    metric_name: str  # 'messages_sent', 'campaigns_run', 'ai_tokens_consumed'
    quantity: int = 1
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: Optional[str] = None


@dataclass
class AuditLog:
    id: int
    workspace_id: str
    actor_id: Optional[int]
    action: str
    resource_type: str
    resource_id: str
    outcome: str = "success"  # 'success', 'failure'
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: Optional[str] = None
