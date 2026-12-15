"""
Creator Revenue Service
Provides tenant-scoped ledger reporting for verified secretary-bot sales.
"""
import logging
from typing import Any, Dict, Optional
from core.tenant_models import TenantDatabase

logger = logging.getLogger(__name__)


class CreatorRevenueService:
    """Manages financial records and revenue visibility for creators."""

    def __init__(self, db: TenantDatabase) -> None:
        self.db = db

    async def get_seller_summary(
        self, seller_name: str, tenant_id: Optional[int] = None, account_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Fetch total verified transactions, stars, and buyers for a seller."""
        clean_seller = seller_name.strip()
        summary = await self.db.get_creator_revenue_summary(clean_seller, tenant_id, account_id)
        return {
            "seller_name": clean_seller,
            "total_sales": summary.get("total_sales", 0),
            "total_stars": summary.get("total_stars", 0),
            "total_refunds": summary.get("total_refunds", 0),
            "unique_buyers": summary.get("unique_buyers", 0),
            "last_sale_at": summary.get("last_sale_at"),
            "revenue_channel_note": "Satış Stars bakiyesi satıcının kendi sekreter botuna aittir; bu ekran yalnızca doğrulanmış satışları gösterir.",
            "is_independent_from_gavatcore_licenses": True
        }

    async def record_refund(
        self,
        original_transaction_id: str,
        refund_transaction_id: str,
        reason: str = "refund",
        raw_event: Optional[Dict[str, Any]] = None
    ) -> bool:
        """Process a reverse bookkeeping entry (ters kayıt) for a refunded sale."""
        return await self.db.record_creator_refund(
            original_transaction_id=original_transaction_id,
            refund_transaction_id=refund_transaction_id,
            reason=reason,
            raw_event=raw_event
        )
