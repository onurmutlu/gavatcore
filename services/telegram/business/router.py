"""
Telegram Business Router
Resolves routing, connection state, rights, and license eligibility for incoming events.
"""
import logging
from typing import Any, Dict, Optional, Tuple
from core.tenant_models import TenantDatabase

logger = logging.getLogger(__name__)


class RoutingResult:
    def __init__(
        self,
        can_proceed: bool,
        reason: str,
        account: Optional[Dict[str, Any]] = None,
        connection: Optional[Dict[str, Any]] = None,
        license_info: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.can_proceed = can_proceed
        self.reason = reason
        self.account = account
        self.connection = connection
        self.license_info = license_info


class BusinessRouter:
    """Validates if a business connection is eligible to automatically reply."""

    def __init__(self, db: TenantDatabase) -> None:
        self.db = db

    async def route_connection(self, connection_id: str) -> RoutingResult:
        conn = await self.db.get_business_connection(connection_id)
        if not conn:
            return RoutingResult(False, "connection_not_found")

        if not conn["is_active"]:
            return RoutingResult(False, "connection_disabled", connection=conn)

        if not conn["can_reply"]:
            return RoutingResult(False, "permission_cannot_reply", connection=conn)

        account = await self.db.get_account(conn["account_id"])
        if not account:
            return RoutingResult(False, "account_not_found", connection=conn)

        if account.get("dm_carrier") != "business":
            return RoutingResult(False, "dm_carrier_not_business", account=account, connection=conn)

        license_info = await self.db.get_account_license(account["id"])
        if not license_info.get("bot_sub_active"):
            return RoutingResult(False, "license_expired", account=account, connection=conn, license_info=license_info)

        return RoutingResult(True, "eligible", account=account, connection=conn, license_info=license_info)
