"""Explicit, single-use userbot trial. Reservations are durable and fail closed."""
from datetime import datetime, timedelta
import aiosqlite

DAYS = 7
AI_CALLS = 200
TOKEN_BUDGET = 1_000_000
GROUPS = 3
SCHEMA = """
CREATE TABLE IF NOT EXISTS tenant_trials (
 tenant_id INTEGER PRIMARY KEY, owner_telegram_id INTEGER NOT NULL UNIQUE,
 telegram_user_id INTEGER NOT NULL UNIQUE, bot_id INTEGER NOT NULL UNIQUE,
 started_at TEXT NOT NULL, expires_at TEXT NOT NULL,
 calls_used INTEGER NOT NULL DEFAULT 0, tokens_reserved INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS trial_ai_reservations (
 request_id TEXT PRIMARY KEY, bot_id INTEGER NOT NULL, tokens INTEGER NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class TrialAccess:
    def __init__(self, db_path):
        self.db_path = db_path

    async def status(self, bot_id, tenant_id):
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute(
                "SELECT * FROM tenant_trials WHERE tenant_id=? AND bot_id=?", (tenant_id, bot_id)
            )).fetchone()
            used = await (await db.execute("SELECT 1 FROM tenant_trials WHERE tenant_id=?", (tenant_id,))).fetchone()
        result = dict(row) if row else {}
        result.update(active=bool(row and row['expires_at'] > datetime.utcnow().isoformat()),
                      used=bool(used), days=DAYS, calls_limit=AI_CALLS,
                      token_budget=TOKEN_BUDGET, group_limit=GROUPS)
        return result

    async def start(self, bot_id, tenant_id, actor):
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute('BEGIN IMMEDIATE')
            bot = await (await db.execute(
                """SELECT b.*, t.telegram_id AS owner, t.role AS tenant_role,
                   a.dm_carrier FROM tenant_bots b JOIN tenants t ON t.id=b.tenant_id
                   LEFT JOIN tenant_accounts a ON a.id=b.account_id
                   WHERE b.id=? AND b.tenant_id=?""", (bot_id, tenant_id)
            )).fetchone()
            if not bot or not bot['session_string'] or not bot['telegram_user_id']:
                raise ValueError('Önce seçili hesabın Telegram oturumunu bağlayın')
            if bot['dm_carrier'] == 'business':
                raise ValueError('Business hesaplarında ücretsiz giriş denemesi yoktur')
            previous = await (await db.execute(
                'SELECT bot_id FROM tenant_trials WHERE tenant_id=?', (tenant_id,)
            )).fetchone()
            if previous:
                if previous[0] != bot_id:
                    raise ValueError('Bu çalışma alanının denemesi başka hesapta kullanıldı')
                return await self.status(bot_id, tenant_id)
            now = datetime.utcnow()
            if bot['bot_sub_expires_at'] and bot['bot_sub_expires_at'] > now.isoformat():
                raise ValueError('Mevcut lisansınız korunuyor; deneme yalnızca aktif lisansı olmayan hesapta açılır')
            if await (await db.execute(
                'SELECT 1 FROM tenant_trials WHERE owner_telegram_id=? OR telegram_user_id=?',
                (bot['owner'], bot['telegram_user_id'])
            )).fetchone():
                raise ValueError('Bu müşteri veya Telegram hesabı deneme hakkını kullandı')
            expires = (now + timedelta(days=DAYS)).isoformat()
            await db.execute(
                'INSERT INTO tenant_trials(tenant_id,owner_telegram_id,telegram_user_id,bot_id,started_at,expires_at) VALUES(?,?,?,?,?,?)',
                (tenant_id, bot['owner'], bot['telegram_user_id'], bot_id, now.isoformat(), expires)
            )
            # Trial AI is separate from paid AI expiry; paid entitlements are never overwritten.
            await db.execute('UPDATE tenant_bots SET bot_sub_expires_at=?,is_active=1 WHERE id=?', (expires, bot_id))
            from core.tenant_models import TenantDatabase
            await TenantDatabase(self.db_path)._insert_audit_event(
                db, tenant_id, 'billing', 'trial.started', '7 günlük sınırlı deneme başlatıldı',
                actor_telegram_id=actor, target_type='bot', target_id=bot_id,
                metadata={'days': DAYS, 'ai_calls': AI_CALLS, 'group_limit': GROUPS})
            await db.commit()
        return await self.status(bot_id, tenant_id)

    async def reserve_ai(self, bot_id, request_id, prompt, user_text, max_output=220):
        # UTF-8 bytes conservatively bound text tokens; envelope reserve covers chat framing.
        tokens = len(prompt.encode('utf-8')) + len(user_text.encode('utf-8')) + max_output + 256
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute('BEGIN IMMEDIATE')
            if await (await db.execute('SELECT 1 FROM trial_ai_reservations WHERE request_id=?', (request_id,))).fetchone():
                return False  # Duplicate work must not invoke the provider twice.
            changed = await db.execute(
                '''UPDATE tenant_trials SET calls_used=calls_used+1,tokens_reserved=tokens_reserved+?
                   WHERE bot_id=? AND expires_at>? AND calls_used<? AND tokens_reserved+?<=?''',
                (tokens, bot_id, datetime.utcnow().isoformat(), AI_CALLS, tokens, TOKEN_BUDGET))
            if changed.rowcount != 1:
                return False
            await db.execute('INSERT INTO trial_ai_reservations(request_id,bot_id,tokens) VALUES(?,?,?)',
                             (request_id, bot_id, tokens))
            await db.commit()
            return True

    async def group_allowed(self, bot_id, group_id):
        async with aiosqlite.connect(self.db_path) as db:
            limited = await trial_limits_groups(db, bot_id)
            if not limited:
                return True
            rows = await (await db.execute(
                'SELECT id FROM tenant_bot_groups WHERE bot_id=? AND is_active=1 AND can_send_messages=1 ORDER BY id LIMIT ?',
                (bot_id, GROUPS))).fetchall()
            return group_id in [row[0] for row in rows]


async def trial_limits_groups(db, bot_id):
    # A paid/manual extension beyond the trial end removes the trial group limit.
    return bool(await (await db.execute(
        '''SELECT 1 FROM tenant_trials t JOIN tenant_bots b ON b.id=t.bot_id
           WHERE t.bot_id=? AND b.bot_sub_expires_at<=t.expires_at''', (bot_id,)
    )).fetchone())
