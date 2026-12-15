"""
GavatCore Telegram Stars Sales & Entitlement Ledger
Complete end-to-end relational sales ledger for digital products and creator services.

Tables:
- orders: id (UUID PK), user_id, product_id, campaign_id, price_xtr, content, status, created_at
- payments: id (PK AUTOINCREMENT), order_id, telegram_payment_charge_id (UNIQUE), currency, amount, status, paid_at, raw_payload
- refunds: id (PK AUTOINCREMENT), payment_id, order_id, telegram_payment_charge_id, amount, reason, refunded_at
- entitlements: id (PK AUTOINCREMENT), user_id, product_id, order_id, status, granted_at, expires_at, revoked_at
- campaigns: id (PK), name, channel_or_group_id, status, created_at
- campaign_deliveries: id (PK AUTOINCREMENT), campaign_id, order_id, chat_id, status, error, delivered_at, created_at
- conversion_events: id (PK AUTOINCREMENT), user_id, campaign_id, event_name, metadata_json, created_at

P0 Rules:
1. pre_checkout_query is NOT a payment; it only validates.
2. Entitlements and licenses are granted ONLY upon receiving successful_payment.
3. telegram_payment_charge_id is UNIQUE; duplicate payments are handled idempotently.
4. Refunds reverse payments and revoke active entitlements automatically without manual DB intervention.
5. Funnel analytics calculates CTR, conversion stages, and Net Revenue per Qualified User.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union, cast

logger = logging.getLogger("gavatcore.stars_ledger")


class StarsLedger:
    """Manages the full lifecycle of Telegram Stars orders, payments, refunds, entitlements, and conversion events."""

    FUNNEL_EVENTS = (
        "campaign_impression",
        "bot_started",
        "offer_viewed",
        "checkout_started",
        "purchase_completed",
    )

    def __init__(self, db_or_path: Union[str, Path, sqlite3.Connection] = ":memory:") -> None:
        if isinstance(db_or_path, sqlite3.Connection):
            self.db = db_or_path
            self._owns_db = False
        else:
            self.db = sqlite3.connect(db_or_path, check_same_thread=False)
            self._owns_db = True
        self.db.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS orders (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    product_id TEXT NOT NULL,
                    campaign_id TEXT DEFAULT '',
                    price_xtr INTEGER NOT NULL,
                    content TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL,
                    user INTEGER,
                    stars INTEGER,
                    created REAL,
                    charge TEXT UNIQUE,
                    delivered INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    telegram_payment_charge_id TEXT UNIQUE NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'XTR',
                    amount INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'paid',
                    paid_at REAL NOT NULL,
                    raw_payload TEXT,
                    FOREIGN KEY(order_id) REFERENCES orders(id)
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_charge_id ON payments(telegram_payment_charge_id);
                CREATE INDEX IF NOT EXISTS idx_payments_order_id ON payments(order_id);

                CREATE TABLE IF NOT EXISTS refunds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    payment_id INTEGER,
                    order_id TEXT NOT NULL,
                    telegram_payment_charge_id TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    reason TEXT NOT NULL DEFAULT 'refund',
                    refunded_at REAL NOT NULL,
                    FOREIGN KEY(payment_id) REFERENCES payments(id),
                    FOREIGN KEY(order_id) REFERENCES orders(id)
                );
                CREATE INDEX IF NOT EXISTS idx_refunds_charge_id ON refunds(telegram_payment_charge_id);
                CREATE INDEX IF NOT EXISTS idx_refunds_order_id ON refunds(order_id);

                CREATE TABLE IF NOT EXISTS entitlements (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT,
                    user_id INTEGER,
                    product_id TEXT,
                    feature_key TEXT,
                    value_int INTEGER DEFAULT 1,
                    is_enabled BOOLEAN DEFAULT 1,
                    order_id TEXT,
                    status TEXT NOT NULL DEFAULT 'active',
                    granted_at REAL,
                    expires_at REAL,
                    revoked_at REAL
                );

                CREATE TABLE IF NOT EXISTS campaigns (
                    id TEXT PRIMARY KEY,
                    workspace_id TEXT,
                    channel_id INTEGER,
                    channel_or_group_id INTEGER,
                    name TEXT NOT NULL,
                    messages_json TEXT DEFAULT '[]',
                    interval_seconds INTEGER DEFAULT 3600,
                    status TEXT NOT NULL DEFAULT 'draft',
                    created_at REAL
                );

                CREATE TABLE IF NOT EXISTS campaign_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id TEXT NOT NULL,
                    workspace_id TEXT,
                    order_id TEXT,
                    channel_id INTEGER,
                    chat_id INTEGER,
                    message TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT,
                    delivered_at REAL,
                    created_at REAL
                );

                CREATE TABLE IF NOT EXISTS conversion_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT DEFAULT '',
                    user_id INTEGER,
                    campaign_id TEXT,
                    event_name TEXT NOT NULL,
                    metadata_json TEXT,
                    created_at REAL
                );

                CREATE TABLE IF NOT EXISTS user_consents (
                    user_id INTEGER PRIMARY KEY,
                    bot_started BOOLEAN DEFAULT 0,
                    marketing_opt_in BOOLEAN DEFAULT 0,
                    marketing_opt_out BOOLEAN DEFAULT 0,
                    last_interaction_at REAL,
                    created_at REAL
                );
            """)

            # Ensure columns exist before creating indexes on existing tables
            def _ensure_col(tbl: str, col: str, col_def: str) -> None:
                cols = {r["name"] for r in self.db.execute(f"PRAGMA table_info({tbl})").fetchall()}
                if col not in cols:
                    try:
                        self.db.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {col_def}")
                    except Exception:
                        pass

            _ensure_col("entitlements", "user_id", "INTEGER")
            _ensure_col("entitlements", "workspace_id", "TEXT")
            _ensure_col("entitlements", "product_id", "TEXT")
            _ensure_col("entitlements", "feature_key", "TEXT")
            _ensure_col("entitlements", "value_int", "INTEGER DEFAULT 1")
            _ensure_col("entitlements", "is_enabled", "BOOLEAN DEFAULT 1")
            _ensure_col("entitlements", "order_id", "TEXT")
            _ensure_col("entitlements", "status", "TEXT NOT NULL DEFAULT 'active'")
            _ensure_col("campaigns", "workspace_id", "TEXT")
            _ensure_col("campaign_deliveries", "workspace_id", "TEXT")
            _ensure_col("orders", "workspace_id", "TEXT DEFAULT ''")
            _ensure_col("orders", "paid_at", "REAL")
            _ensure_col("orders", "refunded_at", "REAL")
            _ensure_col("refunds", "status", "TEXT NOT NULL DEFAULT 'refunded'")
            _ensure_col("refunds", "requested_at", "REAL")

            self.db.executescript("""
                CREATE INDEX IF NOT EXISTS idx_entitlements_user ON entitlements(user_id);
                CREATE INDEX IF NOT EXISTS idx_entitlements_order ON entitlements(order_id);
                CREATE INDEX IF NOT EXISTS idx_entitlements_status ON entitlements(status);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_entitlements_ws_feature ON entitlements(workspace_id, feature_key);
                CREATE INDEX IF NOT EXISTS idx_camp_deliv_campaign ON campaign_deliveries(campaign_id);
                CREATE INDEX IF NOT EXISTS idx_conv_user ON conversion_events(user_id);
                CREATE INDEX IF NOT EXISTS idx_conv_campaign ON conversion_events(campaign_id);
                CREATE INDEX IF NOT EXISTS idx_user_consents_optin ON user_consents(marketing_opt_in);
            """)



            # Schema migration for existing orders table
            existing_cols = {
                row["name"] for row in self.db.execute("PRAGMA table_info(orders)").fetchall()
            }
            migrations = [
                ("user_id", "INTEGER"),
                ("product_id", "TEXT DEFAULT 'custom'"),
                ("campaign_id", "TEXT DEFAULT ''"),
                ("price_xtr", "INTEGER DEFAULT 0"),
                ("content", "TEXT DEFAULT ''"),
                ("status", "TEXT NOT NULL DEFAULT 'pending'"),
                ("created_at", "REAL DEFAULT 0"),
                ("user", "INTEGER"),
                ("stars", "INTEGER"),
                ("created", "REAL"),
                ("charge", "TEXT UNIQUE"),
                ("delivered", "INTEGER DEFAULT 0"),
            ]
            for col_name, col_type in migrations:
                if col_name not in existing_cols:
                    try:
                        self.db.execute(f"ALTER TABLE orders ADD COLUMN {col_name} {col_type}")
                    except Exception:
                        pass


    def close(self) -> None:
        if self._owns_db:
            self.db.close()

    # -------------------------------------------------------------------------
    # P0: Orders & Pre-Checkout Validation
    # -------------------------------------------------------------------------

    def create_order(
        self,
        user_id: Union[str, int],
        product: Dict[str, Any],
        campaign_id: str = "",
        product_id: Optional[str] = None,
        workspace_id: str = "",
    ) -> str:
        """Creates a pending order and tracks checkout_started event. Returns order ID (payload)."""
        order_id = uuid.uuid4().hex
        uid = int(user_id)
        sku = product_id or product.get("id") or product.get("sku") or product.get("title", "custom")
        price = int(product["stars"])
        content = product.get("content", "")
        now = time.time()

        with self.db:
            self.db.execute(
                """INSERT INTO orders(
                    id, user_id, product_id, campaign_id, price_xtr, content, status, created_at,
                    user, stars, created, workspace_id
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)""",
                (order_id, uid, sku, campaign_id, price, content, now, uid, price, now, workspace_id),
            )

        self.track_event(
            user_id=uid,
            event_name="checkout_started",
            campaign_id=campaign_id,
            metadata={"product_id": sku, "price_xtr": price, "order_id": order_id},
        )
        return order_id

    def get_order(self, order_id: str) -> Optional[Dict[str, Any]]:
        row = self.db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return dict(row) if row else None

    def validate_pre_checkout(
        self,
        query: Dict[str, Any],
        user_id: Union[str, int],
        max_age_seconds: int = 3600,
    ) -> Optional[Dict[str, Any]]:
        """
        Validates pre_checkout_query payload, user, currency, price and freshness.
        CRITICAL: Does NOT modify ledger, does NOT grant entitlement, does NOT deliver content!
        """
        payload = query.get("invoice_payload")
        if not payload:
            return None

        row = self.db.execute("SELECT * FROM orders WHERE id = ?", (payload,)).fetchone()
        if not row:
            return None

        order = dict(row)
        expected_user = order.get("user_id") or order.get("user")
        expected_price = order.get("price_xtr") or order.get("stars")

        if expected_user is None or expected_price is None:
            return None

        if int(expected_user) != int(user_id):
            return None

        if query.get("currency") != "XTR":
            return None

        if int(query.get("total_amount", 0)) != int(expected_price):
            return None

        # Cannot pre-checkout an already paid or refunded order
        if order.get("status") in ("paid", "refunded", "delivered") or order.get("charge"):
            return None

        created = order.get("created_at") or order.get("created", 0)
        if time.time() - float(created) > max_age_seconds:
            return None

        return order

    # -------------------------------------------------------------------------
    # P0: Successful Payment & Idempotent Entitlement Grant
    # -------------------------------------------------------------------------

    def apply_successful_payment(
        self,
        payment: Dict[str, Any],
        user_id: Union[str, int],
        duration_days: Optional[int] = None,
        on_license_grant: Optional[Callable[[int, str, str], Any]] = None,
    ) -> Dict[str, Any]:
        """
        Processes successful_payment event idempotently:
        1. Validates order match.
        2. Idempotency check: if telegram_payment_charge_id already exists, return existing record.
        3. Inserts payment into payments ledger with status='paid'.
        4. Updates order status='paid'.
        5. Grants entitlement into entitlements ledger with status='active'.
        6. Fires conversion event: purchase_completed.
        7. Calls optional license grant callback.
        """
        payload = payment.get("invoice_payload")
        charge_id = payment.get("telegram_payment_charge_id")
        amount = int(payment.get("total_amount", 0))
        currency = payment.get("currency", "XTR")

        if not payload or not charge_id:
            raise ValueError("Geçersiz ödeme bilgisi: invoice_payload veya charge_id eksik")

        # Idempotency check
        existing_payment = self.db.execute(
            "SELECT * FROM payments WHERE telegram_payment_charge_id = ?",
            (charge_id,),
        ).fetchone()

        if existing_payment:
            logger.info("Idempotent payment re-delivery detected for charge %s; skipping grant.", charge_id)
            return {
                "status": "already_processed",
                "payment_id": existing_payment["id"],
                "order_id": existing_payment["order_id"],
                "charge_id": charge_id,
                "entitlement_granted": False,
            }

        # Validate against order
        row = self.db.execute("SELECT * FROM orders WHERE id = ?", (payload,)).fetchone()
        if not row:
            raise ValueError(f"Ödeme sipariş ile eşleşmiyor: payload {payload} bulunamadı")

        order = dict(row)
        expected_user = order.get("user_id") or order.get("user")
        expected_price = order.get("price_xtr") or order.get("stars")

        if expected_user is None or expected_price is None:
            raise ValueError("Sipariş kullanıcı veya fiyat bilgisi eksik")

        if int(expected_user) != int(user_id):
            raise ValueError("Ödeme yapan kullanıcı sipariş sahibi ile uyuşmuyor")
        if currency != "XTR" or amount != int(expected_price):
            raise ValueError(f"Ödeme para birimi veya tutarı siparişle uyuşmuyor: {amount} {currency}")

        now = time.time()
        expires_at = (now + (duration_days * 86400)) if duration_days else None
        product_id = order.get("product_id") or "custom"
        raw_json = json.dumps(payment, ensure_ascii=False)

        with self.db:
            # Insert into payments
            cursor = self.db.execute(
                """INSERT INTO payments(
                    order_id, telegram_payment_charge_id, currency, amount, status, paid_at, raw_payload
                ) VALUES (?, ?, ?, ?, 'paid', ?, ?)""",
                (payload, charge_id, currency, amount, now, raw_json),
            )
            payment_id = cursor.lastrowid

            # Update order
            self.db.execute(
                "UPDATE orders SET status = 'paid', charge = ?, paid_at = ? WHERE id = ?",
                (charge_id, now, payload),
            )

            # Insert entitlement
            ws_id = order.get("workspace_id", "")
            ent_cursor = self.db.execute(
                """INSERT INTO entitlements(
                    workspace_id, user_id, product_id, order_id, status, granted_at, expires_at
                ) VALUES (?, ?, ?, ?, 'active', ?, ?)""",
                (ws_id, int(user_id), product_id, payload, now, expires_at),
            )
            entitlement_id = ent_cursor.lastrowid

        # Track conversion event
        self.track_event(
            user_id=int(user_id),
            event_name="purchase_completed",
            campaign_id=order.get("campaign_id", ""),
            metadata={"product_id": product_id, "amount_xtr": amount, "charge_id": charge_id, "order_id": payload},
        )

        # External license hook if provided
        if on_license_grant:
            try:
                on_license_grant(int(user_id), product_id, payload)
            except Exception as exc:
                logger.error("Error executing on_license_grant callback: %s", exc)

        logger.info("Payment applied successfully: charge=%s order=%s user=%s", charge_id, payload, user_id)
        return {
            "status": "success",
            "payment_id": payment_id,
            "order_id": payload,
            "charge_id": charge_id,
            "entitlement_id": entitlement_id,
            "entitlement_granted": True,
            "order": order,
        }

    def mark_delivered(self, order_id: str) -> None:
        """Marks order as delivered."""
        with self.db:
            self.db.execute(
                "UPDATE orders SET status = 'delivered', delivered = 1 WHERE id = ?",
                (order_id,),
            )

    # -------------------------------------------------------------------------
    # P0: Refund & Entitlement Revocation
    # -------------------------------------------------------------------------

    async def process_refund(
        self,
        telegram_payment_charge_id: str,
        reason: str = "refund",
        api_caller: Optional[Callable[..., Any]] = None,
        on_license_revoke: Optional[Callable[[int, str, str], Any]] = None,
    ) -> Dict[str, Any]:
        """
        Executes refund flow:
        1. Finds payment record by charge_id.
        2. Calls Telegram refundStarPayment API if api_caller provided.
        3. Inserts record into refunds table.
        4. Updates payment status='refunded'.
        5. Updates order status='refunded'.
        6. Revokes active entitlements for this order (status='revoked', revoked_at=now).
        7. Calls on_license_revoke callback if provided.
        """
        payment_row = self.db.execute(
            "SELECT * FROM payments WHERE telegram_payment_charge_id = ?",
            (telegram_payment_charge_id,),
        ).fetchone()

        if not payment_row:
            raise ValueError(f"İade edilecek ödeme kaydı bulunamadı: {telegram_payment_charge_id}")

        payment = dict(payment_row)
        if payment["status"] == "refunded":
            return {
                "status": "already_refunded",
                "charge_id": telegram_payment_charge_id,
                "message": "Ödeme zaten iade edilmiş.",
            }

        order_row = self.db.execute("SELECT * FROM orders WHERE id = ?", (payment["order_id"],)).fetchone()
        order = dict(order_row) if order_row else {}
        user_id = order.get("user_id") or order.get("user")

        # Telegram API call
        if api_caller and user_id:
            try:
                res = api_caller(
                    "refundStarPayment",
                    user_id=int(user_id),
                    telegram_payment_charge_id=telegram_payment_charge_id,
                )
                if hasattr(res, "__await__"):
                    await res
            except Exception as exc:
                logger.error("Telegram refundStarPayment API call failed: %s", exc)
                raise RuntimeError(f"Telegram Stars iade çağrısı başarısız oldu: {exc}") from exc

        now = time.time()
        with self.db:
            # Insert into refunds
            ref_cursor = self.db.execute(
                """INSERT INTO refunds(
                    payment_id, order_id, telegram_payment_charge_id, amount, reason, refunded_at
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (payment["id"], payment["order_id"], telegram_payment_charge_id, payment["amount"], reason, now),
            )
            refund_id = ref_cursor.lastrowid

            # Mark payment as refunded
            self.db.execute(
                "UPDATE payments SET status = 'refunded' WHERE id = ?",
                (payment["id"],),
            )

            # Mark order as refunded
            self.db.execute(
                "UPDATE orders SET status = 'refunded' WHERE id = ?",
                (payment["order_id"],),
            )

            # Revoke active entitlements
            self.db.execute(
                """UPDATE entitlements
                   SET status = 'revoked', revoked_at = ?
                   WHERE order_id = ? AND status = 'active'""",
                (now, payment["order_id"]),
            )

        # Revoke external license hook
        if on_license_revoke and user_id:
            try:
                prod = order.get("product_id", "")
                res = on_license_revoke(int(user_id), prod, payment["order_id"])
                if hasattr(res, "__await__"):
                    await res
            except Exception as exc:
                logger.error("Error executing on_license_revoke callback: %s", exc)

        logger.info("Refund and entitlement revocation completed for charge %s", telegram_payment_charge_id)
        return {
            "status": "refunded",
            "refund_id": refund_id,
            "charge_id": telegram_payment_charge_id,
            "order_id": payment["order_id"],
            "amount": payment["amount"],
            "entitlement_revoked": True,
        }

    # -------------------------------------------------------------------------
    # Entitlement Queries
    # -------------------------------------------------------------------------

    def check_user_entitlement(
        self,
        user_id: Union[str, int],
        product_id: Optional[str] = None,
    ) -> bool:
        """Checks whether the user has an active, non-expired, non-revoked entitlement."""
        uid = int(user_id)
        now = time.time()
        if product_id:
            row = self.db.execute(
                """SELECT id FROM entitlements
                   WHERE user_id = ? AND product_id = ? AND status = 'active'
                   AND (expires_at IS NULL OR expires_at > ?)""",
                (uid, product_id, now),
            ).fetchone()
        else:
            row = self.db.execute(
                """SELECT id FROM entitlements
                   WHERE user_id = ? AND status = 'active'
                   AND (expires_at IS NULL OR expires_at > ?)""",
                (uid, now),
            ).fetchone()
        return bool(row)

    def list_user_entitlements(self, user_id: Union[str, int]) -> List[Dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM entitlements WHERE user_id = ? ORDER BY granted_at DESC",
            (int(user_id),),
        ).fetchall()
        return [dict(r) for r in rows]

    # -------------------------------------------------------------------------
    # P1: Funnel Analytics & Conversion Events
    # -------------------------------------------------------------------------

    def track_event(
        self,
        event_name: str,
        user_id: Optional[Union[str, int]] = None,
        campaign_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Records one of the 5 core conversion events."""
        uid = int(user_id) if user_id is not None else None
        meta_str = json.dumps(metadata or {}, ensure_ascii=False)
        with self.db:
            self.db.execute(
                """INSERT INTO conversion_events(user_id, campaign_id, event_name, metadata_json, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (uid, campaign_id or "", event_name, meta_str, time.time()),
            )

    def get_funnel_analytics(self, campaign_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Computes the 5 core conversion stages and North Star revenue metrics:
        - campaign_impression
        - bot_started
        - offer_viewed
        - checkout_started
        - purchase_completed
        Metrics:
        - CTR = bot_started / campaign_impression
        - Offer → Checkout = checkout_started / offer_viewed
        - Checkout Conversion = purchase_completed / checkout_started
        - Total Conversion = purchase_completed / bot_started
        - Revenue per Started User = gross_revenue / bot_started
        - Net Revenue per Qualified User = (gross_revenue - refunds) / bot_started
        """
        where = "WHERE campaign_id = ?" if campaign_id else ""
        params: Tuple[Any, ...] = (campaign_id,) if campaign_id else ()

        # Events count
        counts = {ev: 0 for ev in self.FUNNEL_EVENTS}
        rows = self.db.execute(
            f"SELECT event_name, COUNT(*) as count FROM conversion_events {where} GROUP BY event_name",
            params,
        ).fetchall()
        for r in rows:
            if r["event_name"] in counts:
                counts[r["event_name"]] = int(r["count"])

        # Revenue
        rev_where = "WHERE o.campaign_id = ?" if campaign_id else ""
        rev_row = self.db.execute(
            f"""SELECT
                COALESCE(SUM(p.amount), 0) as gross_revenue,
                COALESCE(SUM(CASE WHEN p.status = 'paid' THEN p.amount ELSE 0 END), 0) as retained_revenue,
                COUNT(p.id) as payment_count
            FROM payments p
            JOIN orders o ON o.id = p.order_id
            {rev_where}""",
            params,
        ).fetchone()
        gross_revenue = int(rev_row["gross_revenue"] or 0) if rev_row else 0

        ref_where = "WHERE o.campaign_id = ?" if campaign_id else ""
        ref_row = self.db.execute(
            f"""SELECT
                COALESCE(SUM(r.amount), 0) as refund_revenue,
                COUNT(r.id) as refund_count
            FROM refunds r
            JOIN orders o ON o.id = r.order_id
            {ref_where}""",
            params,
        ).fetchone()
        refund_revenue = int(ref_row["refund_revenue"] or 0) if ref_row else 0
        net_revenue = gross_revenue - refund_revenue

        impressions = counts["campaign_impression"]
        bot_started = counts["bot_started"]
        offer_viewed = counts["offer_viewed"]
        checkout_started = counts["checkout_started"]
        purchases = counts["purchase_completed"]

        ctr = (bot_started / impressions) if impressions > 0 else 0.0
        offer_to_checkout = (checkout_started / offer_viewed) if offer_viewed > 0 else 0.0
        checkout_conv = (purchases / checkout_started) if checkout_started > 0 else 0.0
        total_conv = (purchases / bot_started) if bot_started > 0 else 0.0
        rev_per_started = (gross_revenue / bot_started) if bot_started > 0 else 0.0
        net_rev_per_qualified = (net_revenue / bot_started) if bot_started > 0 else 0.0

        return {
            "events": counts,
            "metrics": {
                "ctr": round(ctr, 4),
                "offer_to_checkout": round(offer_to_checkout, 4),
                "checkout_conversion": round(checkout_conv, 4),
                "total_conversion": round(total_conv, 4),
                "revenue_per_started_user": round(rev_per_started, 2),
                "net_revenue_per_qualified_user": round(net_rev_per_qualified, 2),
            },
            "financials": {
                "gross_revenue_xtr": gross_revenue,
                "refund_revenue_xtr": refund_revenue,
                "net_revenue_xtr": net_revenue,
                "total_payments": int(rev_row["payment_count"] or 0) if rev_row else 0,
                "total_refunds": int(ref_row["refund_count"] or 0) if ref_row else 0,
            },
        }

    # -------------------------------------------------------------------------
    # Price Testing Evaluator (P1 / P2)
    # -------------------------------------------------------------------------

    @staticmethod
    def evaluate_price_tiers(variants: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Evaluates pricing experiments (e.g. A: 299 Stars, B: 499 Stars, C: 799 Stars).
        Decision metric: Net Revenue per Qualified User / Visitor, then refund rate and retention.
        """
        results = []
        for v in variants:
            name = v.get("name", "Tier")
            price = int(v.get("price_xtr", 0))
            visitors = int(v.get("visitors", 0))
            purchases = int(v.get("purchases", 0))
            refunds = int(v.get("refunds", 0))

            conv_rate = (purchases / visitors) if visitors > 0 else 0.0
            gross = purchases * price
            refund_amount = refunds * price
            net_revenue = gross - refund_amount
            refund_rate = (refunds / purchases) if purchases > 0 else 0.0
            net_rev_per_visitor = (net_revenue / visitors) if visitors > 0 else 0.0

            results.append({
                "name": name,
                "price_xtr": price,
                "visitors": visitors,
                "purchases": purchases,
                "refunds": refunds,
                "conversion_rate": round(conv_rate, 4),
                "gross_revenue_xtr": gross,
                "refund_revenue_xtr": refund_amount,
                "net_revenue_xtr": net_revenue,
                "refund_rate": round(refund_rate, 4),
                "net_revenue_per_visitor": round(net_rev_per_visitor, 2),
            })

        # Rank by net_revenue_per_visitor descending
        results.sort(key=lambda x: x["net_revenue_per_visitor"], reverse=True)
        winner = results[0] if results else None

        return {
            "winner": winner["name"] if winner else None,
            "rankings": results,
            "analysis": f"Kazanan {winner['name']} ({winner['price_xtr']} ⭐), ziyaretçi başına {winner['net_revenue_per_visitor']} net XTR üretiyor." if winner else "Veri yok.",
        }

    # -------------------------------------------------------------------------
    # Ledger Summary & Inspection
    # -------------------------------------------------------------------------

    def get_ledger_summary(self) -> Dict[str, Any]:
        """Admin overview of sales, refunds, and entitlements."""
        order_counts = self.db.execute(
            """SELECT
                COUNT(*) as total,
                SUM(status = 'pending') as pending,
                SUM(status = 'paid') as paid,
                SUM(status = 'delivered') as delivered,
                SUM(status = 'refunded') as refunded
            FROM orders"""
        ).fetchone()

        payment_totals = self.db.execute(
            """SELECT
                COALESCE(SUM(amount), 0) as gross,
                COUNT(*) as count
            FROM payments"""
        ).fetchone()

        refund_totals = self.db.execute(
            """SELECT
                COALESCE(SUM(amount), 0) as total_refunded,
                COUNT(*) as count
            FROM refunds"""
        ).fetchone()

        entitlements_counts = self.db.execute(
            """SELECT
                COUNT(*) as total,
                SUM(status = 'active') as active,
                SUM(status = 'revoked') as revoked
            FROM entitlements"""
        ).fetchone()

        gross = int(payment_totals["gross"] or 0)
        ref = int(refund_totals["total_refunded"] or 0)

        recent_orders = self.db.execute(
            """SELECT o.id, o.user_id, o.product_id, o.price_xtr, o.status, o.created_at,
                      p.telegram_payment_charge_id, e.status as entitlement_status
               FROM orders o
               LEFT JOIN payments p ON p.order_id = o.id
               LEFT JOIN entitlements e ON e.order_id = o.id
               ORDER BY o.created_at DESC LIMIT 15"""
        ).fetchall()

        return {
            "orders": {
                "total": int(order_counts["total"] or 0),
                "pending": int(order_counts["pending"] or 0),
                "paid": int(order_counts["paid"] or 0),
                "delivered": int(order_counts["delivered"] or 0),
                "refunded": int(order_counts["refunded"] or 0),
            },
            "financials": {
                "gross_xtr": gross,
                "refunded_xtr": ref,
                "net_xtr": gross - ref,
                "payments_count": int(payment_totals["count"] or 0),
                "refunds_count": int(refund_totals["count"] or 0),
            },
            "entitlements": {
                "total": int(entitlements_counts["total"] or 0),
                "active": int(entitlements_counts["active"] or 0),
                "revoked": int(entitlements_counts["revoked"] or 0),
            },
            "recent_orders": [dict(r) for r in recent_orders],
        }

    # -------------------------------------------------------------------------
    # Reconciliation: Telegram StarTransactions vs Internal Sales Ledger
    # -------------------------------------------------------------------------

    def reconcile_with_star_transactions(
        self,
        telegram_transactions: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Reconciles internal sales ledger against Telegram getStarTransactions.
        In Telegram Stars, StarTransaction.id matches telegram_payment_charge_id for user payments.
        Negative amounts in Telegram transactions represent refunds.
        """
        matched: List[Dict[str, Any]] = []
        unmatched_telegram: List[Dict[str, Any]] = []
        unmatched_ledger: List[Dict[str, Any]] = []
        refunded_matches: List[Dict[str, Any]] = []

        rows = self.db.execute("SELECT * FROM payments").fetchall()
        ledger_by_charge = {r["telegram_payment_charge_id"]: dict(r) for r in rows}
        seen_charges: Set[str] = set()

        for tx in telegram_transactions:
            tx_id = str(tx.get("id", ""))
            amount = int(tx.get("amount", 0))
            if not tx_id:
                continue

            is_refund = amount < 0

            if tx_id in ledger_by_charge:
                seen_charges.add(tx_id)
                payment = ledger_by_charge[tx_id]
                if is_refund:
                    refunded_matches.append({
                        "charge_id": tx_id,
                        "order_id": payment["order_id"],
                        "amount_xtr": amount,
                        "ledger_status": payment["status"],
                    })
                else:
                    matched.append({
                        "charge_id": tx_id,
                        "order_id": payment["order_id"],
                        "amount_xtr": payment["amount"],
                        "telegram_amount_xtr": amount,
                        "is_amount_matched": payment["amount"] == amount,
                        "ledger_status": payment["status"],
                    })
            else:
                unmatched_telegram.append({
                    "charge_id": tx_id,
                    "amount_xtr": amount,
                    "raw_transaction": tx,
                })

        for charge_id, payment in ledger_by_charge.items():
            if charge_id not in seen_charges and payment["status"] == "paid":
                unmatched_ledger.append({
                    "charge_id": charge_id,
                    "order_id": payment["order_id"],
                    "amount_xtr": payment["amount"],
                    "paid_at": payment["paid_at"],
                })

        return {
            "total_telegram_transactions": len(telegram_transactions),
            "total_ledger_payments": len(ledger_by_charge),
            "matched_count": len(matched),
            "unmatched_telegram_count": len(unmatched_telegram),
            "unmatched_ledger_count": len(unmatched_ledger),
            "refunded_count": len(refunded_matches),
            "is_fully_reconciled": (len(unmatched_telegram) == 0 and len(unmatched_ledger) == 0),
            "matched": matched,
            "unmatched_telegram": unmatched_telegram,
            "unmatched_ledger": unmatched_ledger,
            "refunded_matches": refunded_matches,
        }

    # -------------------------------------------------------------------------
    # Consent-First Marketing Tracking
    # -------------------------------------------------------------------------

    def record_user_consent(
        self,
        user_id: int,
        bot_started: bool = True,
        marketing_opt_in: bool = True,
        marketing_opt_out: bool = False,
    ) -> None:
        """
        Records or updates consent for permissioned marketing.
        Ensures compliance: no group scraping; user must initiate interaction.
        """
        now = time.time()
        with self.db:
            self.db.execute(
                """INSERT INTO user_consents(
                    user_id, bot_started, marketing_opt_in, marketing_opt_out, last_interaction_at, created_at
                ) VALUES(?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    bot_started = excluded.bot_started,
                    marketing_opt_in = excluded.marketing_opt_in,
                    marketing_opt_out = excluded.marketing_opt_out,
                    last_interaction_at = excluded.last_interaction_at""",
                (user_id, int(bot_started), int(marketing_opt_in), int(marketing_opt_out), now, now),
            )

    def is_user_eligible_for_marketing(self, user_id: int) -> bool:
        """Checks if user has consented and is eligible for DM campaigns."""
        row = self.db.execute("SELECT * FROM user_consents WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            return False
        return bool(row["bot_started"] and row["marketing_opt_in"] and not row["marketing_opt_out"])

    def count_eligible_marketing_users(self) -> int:
        """Returns total count of permissioned users available for marketing."""
        row = self.db.execute(
            """SELECT COUNT(*) as count FROM user_consents
               WHERE bot_started = 1 AND marketing_opt_in = 1 AND marketing_opt_out = 0"""
        ).fetchone()
        return int(row["count"] or 0) if row else 0

    # -------------------------------------------------------------------------
    # Pre-Flight Channel Authorization
    # -------------------------------------------------------------------------

    async def verify_channel_authorization(
        self,
        channel_id: int,
        api_caller: Callable[..., Any],
    ) -> Dict[str, Any]:
        """
        Pre-flight check verifying bot still holds necessary admin rights in the channel
        before executing any broadcast campaigns.
        """
        try:
            res = api_caller("getChatMember", chat_id=channel_id, user_id="me")
            if hasattr(res, "__await__"):
                member = await res
            else:
                member = res

            status = member.get("status", "") if isinstance(member, dict) else getattr(member, "status", "")
            can_post = member.get("can_post_messages", False) if isinstance(member, dict) else getattr(member, "can_post_messages", False)
            is_admin = status in ("administrator", "creator")
            is_authorized = is_admin and (can_post or status == "creator")

            return {
                "channel_id": channel_id,
                "is_authorized": is_authorized,
                "status": status,
                "can_post_messages": can_post,
            }
        except Exception as exc:
            logger.warning("Channel authorization check failed for channel %s: %s", channel_id, exc)
            return {
                "channel_id": channel_id,
                "is_authorized": False,
                "status": "error",
                "error": str(exc),
            }

    # -------------------------------------------------------------------------
    # Economic Optimization & Product Analytics KPIs
    # -------------------------------------------------------------------------

    def calculate_revenue_per_eligible_user(
        self,
        campaign_id: Optional[str] = None,
        eligible_users_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Calculates Net Revenue per Eligible User:
        Net Revenue per Eligible User = net_revenue_xtr / eligible_users_count
        """
        summary = self.get_ledger_summary()
        financials = summary["financials"]
        gross_xtr = financials["gross_xtr"]
        refunded_xtr = financials["refunded_xtr"]
        net_xtr = financials["net_xtr"]

        eligible_count = eligible_users_count if eligible_users_count is not None else self.count_eligible_marketing_users()

        revenue_per_user = (net_xtr / eligible_count) if eligible_count > 0 else 0.0
        refund_rate = (refunded_xtr / gross_xtr) if gross_xtr > 0 else 0.0

        # Unique paying users
        distinct_payers_row = self.db.execute("SELECT COUNT(DISTINCT user_id) as count FROM orders WHERE status IN ('paid', 'delivered')").fetchone()
        distinct_payers = int(distinct_payers_row["count"] or 0) if distinct_payers_row else 0
        conversion_rate = (distinct_payers / eligible_count) if eligible_count > 0 else 0.0

        return {
            "eligible_users_count": eligible_count,
            "gross_revenue_xtr": gross_xtr,
            "refunded_xtr": refunded_xtr,
            "net_revenue_xtr": net_xtr,
            "distinct_payers": distinct_payers,
            "conversion_rate": round(conversion_rate, 4),
            "refund_rate": round(refund_rate, 4),
            "revenue_per_eligible_user": round(revenue_per_user, 4),
        }

