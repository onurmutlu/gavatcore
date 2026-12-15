"""
Creator Catalog Service
Manages media items and pricing offers with strict tenant & creator isolation.
Lara's files and offers are never accessible or visible to Geisha, and vice-versa.
"""
import logging
from typing import Any, Dict, List, Optional
from core.tenant_models import TenantDatabase

logger = logging.getLogger(__name__)


class CreatorCatalogError(Exception):
    """Raised on invalid catalog operations or cross-tenant access attempts."""
    pass


class CreatorCatalogService:
    """Provides isolated media upload, catalog querying, and offer creation."""

    def __init__(self, db: TenantDatabase) -> None:
        self.db = db

    async def add_media(
        self,
        tenant_id: int,
        account_id: int,
        creator_name: str,
        media_type: str,
        title: str,
        description: str,
        storage_path: str
    ) -> int:
        """Add new media asset to creator's catalog."""
        if media_type not in ("photo", "video", "bundle"):
            raise CreatorCatalogError(f"Invalid media type: {media_type}")

        clean_creator = creator_name.strip()
        if not clean_creator:
            raise CreatorCatalogError("Creator name is required")

        media_id = await self.db.create_creator_media(
            tenant_id=tenant_id,
            account_id=account_id,
            creator_name=clean_creator,
            media_type=media_type,
            title=title.strip(),
            description=description.strip(),
            storage_path=storage_path.strip()
        )
        logger.info("📸 Added media %s for creator %s (tenant %s)", media_id, clean_creator, tenant_id)
        return media_id

    async def list_media(self, tenant_id: int, creator_name: str) -> List[Dict[str, Any]]:
        """List media strictly scoped to the requesting creator."""
        return await self.db.list_creator_media(tenant_id, creator_name.strip())

    async def create_offer(
        self,
        tenant_id: int,
        media_id: int,
        seller_name: str,
        revenue_channel_id: int,
        revenue_channel_title: str,
        stars_price: int
    ) -> int:
        """Create a locked-price offer for the seller's secretary bot."""
        if not 1 <= stars_price <= 25000:
            raise CreatorCatalogError("Price must be 1–25000 Telegram Stars")

        clean_seller = seller_name.strip()
        # Verify ownership of media
        media_items = await self.db.list_creator_media(tenant_id, clean_seller)
        owned = any(m["id"] == media_id for m in media_items)
        if not owned:
            raise CreatorCatalogError(f"Media {media_id} does not belong to creator {clean_seller}")

        offer_id = await self.db.create_creator_offer(
            media_id=media_id,
            seller_name=clean_seller,
            revenue_channel_id=revenue_channel_id,
            revenue_channel_title=revenue_channel_title.strip(),
            stars_price=stars_price
        )
        logger.info("Created secretary offer %s for creator %s (%s Stars)", offer_id, clean_seller, stars_price)
        return offer_id

    async def get_active_offers(self, tenant_id: int, seller_name: str) -> List[Dict[str, Any]]:
        """Fetch offers active for this seller."""
        return await self.db.get_creator_offers(tenant_id, seller_name.strip())
