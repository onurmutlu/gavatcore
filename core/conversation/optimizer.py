#!/usr/bin/env python3
"""
🤖 GAVATCore AI Conversation Starter Optimizer (Phase 2 - Natural Conversation Edition)
======================================================================================
ONUR METODU - Phase 2 Advanced Architecture:
- Real-time Reply Tracking & Latency Measurement
- Multi-Armed Bandit & Auto-learning Reinforcement Feedback Loop
- Ban-Risk Suppressor & Dynamic Anti-Spam Tuning
- Advanced Category & Persona Analytics
- Automated Evolution of High-Performing Conversation Starters
"""

from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
import random
import sqlite3
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("gavatcore.conversation.optimizer")


class AIConversationOptimizer:
    """Production AI Conversation Starter Optimizer with Phase 2 auto-learning & reply tracking."""

    def __init__(
        self,
        db_path: Optional[str] = None,
        starters_path: Optional[str] = None,
        openai_api_key: Optional[str] = None,
    ) -> None:
        # Determine database path
        if db_path:
            self.db_path = db_path
        elif os.path.exists("data/conversation_optimizer.db"):
            self.db_path = "data/conversation_optimizer.db"
        elif os.path.exists("conversation_optimizer.db"):
            self.db_path = "conversation_optimizer.db"
        else:
            os.makedirs("data", exist_ok=True)
            self.db_path = "data/conversation_optimizer.db"

        # Determine starters file path
        if starters_path:
            self.starters_path = starters_path
        elif os.path.exists("data/conversation_starters.json"):
            self.starters_path = "data/conversation_starters.json"
        else:
            self.starters_path = "data/conversation_starters.json"

        # OpenAI Client setup
        self.api_key = openai_api_key or os.getenv("OPENAI_API_KEY")
        self.openai_client = None
        if self.api_key:
            try:
                import openai
                self.openai_client = openai.OpenAI(api_key=self.api_key)
            except Exception as e:
                logger.warning(f"⚠️ OpenAI client could not be initialized: {e}")

        self.conversation_data = self.load_conversation_starters()
        self.init_database()

    def _get_connection(self) -> sqlite3.Connection:
        """Create and configure a SQLite connection with WAL mode."""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("PRAGMA journal_mode = WAL")
        cursor.execute("PRAGMA synchronous = NORMAL")
        cursor.execute("PRAGMA foreign_keys = ON")
        return conn

    def load_conversation_starters(self) -> dict:
        """Load conversation starter dataset from disk with safe fallback."""
        try:
            if os.path.exists(self.starters_path):
                with open(self.starters_path, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception as e:
            logger.error(f"❌ Error loading conversation starters from {self.starters_path}: {e}")

        # Fallback default seed if file not present
        return {
            "conversation_starters": {
                "samimi_sohbet": [
                    "Bugün nasıl geçiyor gününüz? 😊",
                    "Bu grupta güzel insanlar varmış, tanışalım mı? 🤗",
                    "Herkese günaydın! Kahve içen var mı? ☕",
                ],
                "merak_uyandiran": [
                    "Bu grupta ilginç konular konuşuluyor mu? 🤔",
                    "Sizce en güzel hobiler neler? 🎨",
                    "Hangi konularda sohbet etmeyi seviyorsunuz? 💭",
                ],
                "grup_aktivitesi": [
                    "Bu grupta etkinlik yapıyor muyuz? 🎉",
                    "Grup oyunu oynayan var mı? 🎮",
                    "Birlikte film izleme etkinliği olsa katılır mıydınız? 🍿",
                ],
                "pozitif_enerji": [
                    "Herkese güzel bir gün dilerim! ✨",
                    "Bu grupta çok güzel enerji var! 🌟",
                    "Pozitif düşünceleri paylaşalım 💫",
                ],
                "arayisvips_soft_mention": [
                    "Bu tür sohbetleri @arayisonlyvips'te de yapıyoruz, orası da güzel 💬",
                    "Benzer konuları @arayisonlyvips grubunda da konuşuyoruz 🗣️",
                ],
            },
            "persona_mapping": {
                "yayincilara": {
                    "character": "Samimi, arkadaş canlısı, pozitif enerji",
                    "primary_categories": ["samimi_sohbet", "pozitif_enerji"],
                },
                "xxxgeisha": {
                    "character": "Çekici, gizemli, zarif ve ilgi çekici",
                    "primary_categories": ["merak_uyandiran", "grup_aktivitesi"],
                },
                "babagavat": {
                    "character": "Güçlü, otoriter, lider karakterli",
                    "primary_categories": ["grup_aktivitesi", "pozitif_enerji"],
                },
            },
        }

    def init_database(self) -> None:
        """Initialize and migrate database tables for Phase 2 reply tracking & auto-learning."""
        conn = self._get_connection()
        cursor = conn.cursor()

        # 1. Main conversation performance table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS conversation_performance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id TEXT UNIQUE,
                content TEXT,
                category TEXT,
                persona TEXT,
                group_name TEXT,
                sent_time TIMESTAMP,
                reply_count INTEGER DEFAULT 0,
                engagement_score REAL DEFAULT 0.0,
                dm_conversions INTEGER DEFAULT 0,
                ban_risk_score REAL DEFAULT 0.0,
                last_used TIMESTAMP,
                usage_count INTEGER DEFAULT 0
            )
        """)

        # 2. Phase 2: Detailed reply tracking table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS conversation_replies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reply_id TEXT UNIQUE,
                message_id TEXT,
                user_id TEXT,
                user_name TEXT,
                reply_text TEXT,
                group_name TEXT,
                persona TEXT,
                latency_seconds REAL DEFAULT 0.0,
                sentiment TEXT DEFAULT 'neutral',
                created_at TIMESTAMP,
                FOREIGN KEY (message_id) REFERENCES conversation_performance(message_id)
            )
        """)

        # 3. Group context table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS group_context (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_name TEXT UNIQUE,
                last_conversation_time TIMESTAMP,
                conversation_count INTEGER DEFAULT 0,
                engagement_level TEXT DEFAULT 'medium',
                preferred_categories TEXT,
                ban_risk_level TEXT DEFAULT 'low'
            )
        """)

        # 4. AI-generated messages pool
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ai_generated_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT,
                persona TEXT,
                content TEXT,
                generation_time TIMESTAMP,
                performance_score REAL DEFAULT 0.0,
                usage_count INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1
            )
        """)

        # 5. Phase 2: Auto-learning bandit metrics table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS auto_learning_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT,
                persona TEXT,
                weight REAL DEFAULT 1.0,
                success_rate REAL DEFAULT 0.0,
                total_sent INTEGER DEFAULT 0,
                total_replies INTEGER DEFAULT 0,
                last_adapted TIMESTAMP,
                UNIQUE(category, persona)
            )
        """)

        # Create useful indexes
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_conv_perf_cat_per ON conversation_performance (category, persona)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_conv_perf_msg_id ON conversation_performance (message_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_conv_replies_msg ON conversation_replies (message_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ai_gen_active ON ai_generated_messages (category, persona, is_active)")

        conn.commit()
        conn.close()

    # ==================== SELECTION & OPTIMIZATION ====================

    def get_optimal_conversation_starter(
        self,
        category: str,
        persona: str,
        group_name: Optional[str] = None,
        epsilon: float = 0.15,
    ) -> Optional[Dict[str, Any]]:
        """
        Multi-Armed Bandit / Epsilon-Greedy message selection:
        - (1 - epsilon): Exploit top-performing messages (high engagement, low ban risk, minimal recent repetition).
        - epsilon: Explore newer AI-generated or untested starter candidates.
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        # Exploration: Pick a recently generated or low-usage AI message
        if random.random() < epsilon:
            cursor.execute("""
                SELECT content, category, persona, performance_score
                FROM ai_generated_messages
                WHERE category = ? AND persona = ? AND is_active = 1
                ORDER BY usage_count ASC, generation_time DESC
                LIMIT 1
            """, (category, persona))
            ai_cand = cursor.fetchone()
            if ai_cand:
                msg_id = f"ai_opt_{category}_{persona}_{int(time.time())}_{random.randint(100, 999)}"
                conn.close()
                return {
                    "message_id": msg_id,
                    "content": ai_cand["content"],
                    "engagement_score": ai_cand["performance_score"],
                    "ban_risk_score": 0.05,
                    "source": "ai_generated",
                }

        # Exploitation: Select highest engagement message from performance table
        cursor.execute("""
            SELECT message_id, content, engagement_score, ban_risk_score, reply_count, usage_count
            FROM conversation_performance
            WHERE category = ? AND persona = ?
              AND ban_risk_score < 0.3
            ORDER BY engagement_score DESC, usage_count ASC
            LIMIT 5
        """, (category, persona))
        results = cursor.fetchall()
        conn.close()

        if results:
            best_message = results[0]
            return {
                "message_id": best_message["message_id"],
                "content": best_message["content"],
                "engagement_score": float(best_message["engagement_score"]),
                "ban_risk_score": float(best_message["ban_risk_score"]),
                "source": "database_optimal",
            }

        # Fallback to starters dataset
        return self.get_conversation_from_json(category, persona)

    def get_conversation_from_json(self, category: str, persona: str) -> Optional[Dict[str, Any]]:
        """Get random conversation starter from JSON seed dataset."""
        categories = self.conversation_data.get("conversation_starters", {})
        if category not in categories:
            return None

        messages = categories[category]
        if not messages:
            return None

        message = random.choice(messages)
        message_id = f"json_{category}_{persona}_{int(time.time())}_{random.randint(100, 999)}"

        return {
            "message_id": message_id,
            "content": message,
            "engagement_score": 0.0,
            "ban_risk_score": 0.05,
            "source": "json_seed",
        }

    # ==================== AI GENERATION & EVOLUTION ====================

    def generate_ai_conversation_starter(
        self,
        category: str,
        persona: str,
        context: str = "",
        top_examples: Optional[List[str]] = None,
    ) -> str:
        """
        Generate a natural conversation starter via GPT-4o with persona tone adaptation.
        Uses few-shot top performing exemplars if provided for auto-learning.
        """
        persona_prompts = {
            "yayincilara": "Samimi, arkadaş canlısı, pozitif enerji yayan, sıcakkanlı bir kadın",
            "xxxgeisha": "Çekici, gizemli, zarif, flörtöz ve ilgi çekici bir kadın",
            "babagavat": "Güçlü, otoriter, mizahı kuvvetli, lider ve babacan bir erkek",
        }

        category_prompts = {
            "samimi_sohbet": "samimi ve doğal sohbet açıcı, güncel hayat veya arkadaşça tanışma",
            "merak_uyandiran": "merak uyandıran, düşündüren ve yanıt verme isteği doğuran soru",
            "grup_aktivitesi": "grup içi etkileşim, oyun, etkinlik veya ortak sohbet konusu",
            "pozitif_enerji": "pozitif enerji veren, motivasyon ve günün neşesini artıran",
            "arayisvips_soft_mention": "@arayisonlyvips grubundan organik ve doğal biçimde bahseden",
        }

        persona_desc = persona_prompts.get(persona, "samimi ve doğal")
        category_desc = category_prompts.get(category, "sohbet açıcı")

        exemplars_text = ""
        if top_examples:
            exemplars_text = "EN ÇOK YANIT ALAN BAŞARILI ÖRNEKLERİMİZ:\n" + "\n".join(f"- {ex}" for ex in top_examples[:3])

        prompt = f"""Sen {persona_desc} bir Telegram kullanıcısısın.
Telegram grubunda {category_desc} niteliğinde doğal bir ilk mesaj yazacaksın.

KURALLAR:
1. Son derece samimi, doğal ve konuşma dilinde ol (kesinlikle bot veya reklam gibi durmasın).
2. Grup üyelerini soru veya sıcak bir yorumla sohbete çek.
3. Maksimum 90 karakter olsun.
4. Fazla abartmadan 1-2 uygun emoji kullan.
5. Ban riski oluşturacak kelimelerden ve spam kalıplarından kaçın.
{exemplars_text}
{context}

Yalnızca tek satırlık mesaj metnini üret:"""

        if self.openai_client:
            try:
                response = self.openai_client.chat.completions.create(
                    model="gpt-4o",
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=80,
                    temperature=0.85,
                )
                message = response.choices[0].message.content.strip().replace('"', '')
                self.save_ai_generated_message(category, persona, message)
                return message
            except Exception as e:
                logger.error(f"❌ GPT-4o generation error: {e}")

        # High-quality dynamic fallback when OpenAI is offline
        dynamic_fallbacks = {
            "samimi_sohbet": [
                "Selam herkese, gününüz nasıl geçiyor bakalım? 😊",
                "Bu grupta güzel bir muhabbet havası var, ben de geldim 🤗",
                "Akşam için kahveler hazır mı ahali? ☕",
            ],
            "merak_uyandiran": [
                "Bugün aklıma takıldı, sizce insanı en çok ne motive eder? 💭",
                "Bu grubun en keyifli huyu nedir sizce? Merak ettim 🤔",
                "Hafta sonu için sürpriz planı olan var mı aramızda? ✨",
            ],
            "grup_aktivitesi": [
                "Birlikte mini bir soru-cevap yapsak kimler katılır? 🎮",
                "Bu grupta en son ne zaman etkinlik yapıldı acaba? 🎉",
            ],
            "pozitif_enerji": [
                "Gününüz harika geçsin canlar, pozitif enerji saçıyoruz! 🌟",
                "Herkese benden kucak dolusu selam ve enerji! 💫",
            ],
            "arayisvips_soft_mention": [
                "Bu muhabbeti görünce @arayisonlyvips aklıma geldi, tam oranın kafası 💬",
                "Geçen gün @arayisonlyvips grubunda da konuşmuştuk, çok sarmıştı 🗣️",
            ],
        }
        chosen = random.choice(dynamic_fallbacks.get(category, ["Selam herkese! Nasılsınız? 😊"]))
        self.save_ai_generated_message(category, persona, chosen)
        return chosen

    def save_ai_generated_message(self, category: str, persona: str, content: str) -> None:
        """Save newly generated AI message to the candidate pool."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO ai_generated_messages (category, persona, content, generation_time)
            VALUES (?, ?, ?, ?)
        """, (category, persona, content, datetime.now()))
        conn.commit()
        conn.close()

    # ==================== TRACKING & REPLY RECORDING ====================

    def record_conversation_sent(
        self,
        message_id: str,
        content: str,
        category: str,
        persona: str,
        group_name: str,
    ) -> None:
        """Record an outbound conversation starter message."""
        conn = self._get_connection()
        cursor = conn.cursor()

        now = datetime.now()
        cursor.execute("""
            INSERT INTO conversation_performance 
            (message_id, content, category, persona, group_name, sent_time, last_used, usage_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(message_id) DO UPDATE SET
                usage_count = usage_count + 1,
                last_used = excluded.last_used
        """, (message_id, content, category, persona, group_name, now, now))

        # Update auto_learning_metrics sent count
        cursor.execute("""
            INSERT INTO auto_learning_metrics (category, persona, total_sent, last_adapted)
            VALUES (?, ?, 1, ?)
            ON CONFLICT(category, persona) DO UPDATE SET
                total_sent = total_sent + 1,
                last_adapted = excluded.last_adapted
        """, (category, persona, now))

        conn.commit()
        conn.close()

    def record_reply(
        self,
        message_id: str,
        reply_text: str,
        user_id: str = "",
        user_name: str = "",
        latency_seconds: float = 0.0,
        group_name: str = "",
        persona: str = "",
        reply_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Phase 2 Core: Record an inbound reply to an existing conversation starter message.
        Calculates engagement scoring based on latency and text depth.
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        rid = reply_id or f"rep_{int(time.time())}_{random.randint(1000, 9999)}"
        now = datetime.now()

        # Engagement score booster algorithm:
        # Base: +1.5 points
        # Speed bonus: < 60s -> +1.0; < 300s -> +0.5
        # Depth bonus: text length > 15 chars -> +0.5
        engagement_boost = 1.5
        if latency_seconds > 0:
            if latency_seconds <= 60.0:
                engagement_boost += 1.0
            elif latency_seconds <= 300.0:
                engagement_boost += 0.5
        if len(reply_text.strip()) > 15:
            engagement_boost += 0.5

        # 1. Insert into conversation_replies
        cursor.execute("""
            INSERT OR IGNORE INTO conversation_replies
            (reply_id, message_id, user_id, user_name, reply_text, group_name, persona, latency_seconds, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (rid, message_id, str(user_id), user_name, reply_text, group_name, persona, latency_seconds, now))

        # 2. Update conversation_performance
        cursor.execute("""
            UPDATE conversation_performance
            SET reply_count = reply_count + 1,
                engagement_score = engagement_score + ?
            WHERE message_id = ?
        """, (engagement_boost, message_id))

        # 3. Retrieve category to update auto-learning table
        cursor.execute("SELECT category, persona FROM conversation_performance WHERE message_id = ?", (message_id,))
        row = cursor.fetchone()
        if row:
            cat = row["category"]
            per = row["persona"]
            cursor.execute("""
                INSERT INTO auto_learning_metrics (category, persona, total_replies, last_adapted)
                VALUES (?, ?, 1, ?)
                ON CONFLICT(category, persona) DO UPDATE SET
                    total_replies = total_replies + 1,
                    success_rate = CAST(total_replies + 1 AS REAL) / CAST(MAX(1, total_sent) AS REAL),
                    weight = 0.5 + (CAST(total_replies + 1 AS REAL) / CAST(MAX(1, total_sent) AS REAL)) * 2.0,
                    last_adapted = excluded.last_adapted
            """, (cat, per, now))

        conn.commit()
        conn.close()

        logger.info(f"🎯 [REPLY SAVED] Message: {message_id} | User: {user_name} | Latency: {latency_seconds:.1f}s | Score +{engagement_boost}")
        return {
            "reply_id": rid,
            "message_id": message_id,
            "engagement_boost": engagement_boost,
            "latency_seconds": latency_seconds,
        }

    def record_conversation_engagement(self, message_id: str, engagement_type: str, value: int = 1) -> None:
        """Record other types of engagement (DM conversions, ban risk, general)."""
        conn = self._get_connection()
        cursor = conn.cursor()

        if engagement_type == "reply":
            cursor.execute("""
                UPDATE conversation_performance 
                SET reply_count = reply_count + ?, 
                    engagement_score = engagement_score + ?
                WHERE message_id = ?
            """, (value, value * 1.5, message_id))

        elif engagement_type == "dm":
            cursor.execute("""
                UPDATE conversation_performance 
                SET dm_conversions = dm_conversions + ?, 
                    engagement_score = engagement_score + ?
                WHERE message_id = ?
            """, (value, value * 3.0, message_id))

        elif engagement_type == "ban_risk":
            cursor.execute("""
                UPDATE conversation_performance 
                SET ban_risk_score = ban_risk_score + ?
                WHERE message_id = ?
            """, (value * 0.15, message_id))

        conn.commit()
        conn.close()

    def update_group_context(self, group_name: str, engagement_level: str = "medium") -> None:
        """Update group context with conversation timestamps."""
        conn = self._get_connection()
        cursor = conn.cursor()
        now = datetime.now()
        cursor.execute("""
            INSERT INTO group_context (group_name, last_conversation_time, conversation_count, engagement_level)
            VALUES (?, ?, 1, ?)
            ON CONFLICT(group_name) DO UPDATE SET
                last_conversation_time = excluded.last_conversation_time,
                conversation_count = conversation_count + 1,
                engagement_level = excluded.engagement_level
        """, (group_name, now, engagement_level))
        conn.commit()
        conn.close()

    # ==================== AUTO-LEARNING & SELF-EVOLUTION ====================

    def auto_learn_and_evolve(self, min_replies_for_evolution: int = 1) -> Dict[str, Any]:
        """
        Phase 2 Self-Optimization Loop:
        1. Recalculates category/persona weights from empirical reply rates.
        2. Identifies top-performing conversation messages.
        3. Generates evolved variations using top exemplars.
        4. Suppresses ineffective or high ban-risk messages.
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        # Step 1: Update success rates & weights in auto_learning_metrics
        cursor.execute("""
            UPDATE auto_learning_metrics
            SET success_rate = CAST(total_replies AS REAL) / CAST(MAX(1, total_sent) AS REAL),
                weight = 0.5 + (CAST(total_replies AS REAL) / CAST(MAX(1, total_sent) AS REAL)) * 2.5
        """)

        # Step 2: Fetch top-performing messages with at least min_replies_for_evolution
        cursor.execute("""
            SELECT content, category, persona, reply_count, engagement_score
            FROM conversation_performance
            WHERE reply_count >= ? AND ban_risk_score < 0.25
            ORDER BY engagement_score DESC, reply_count DESC
            LIMIT 5
        """, (min_replies_for_evolution,))
        top_messages = [dict(r) for r in cursor.fetchall()]

        conn.commit()
        conn.close()

        evolved_count = 0
        newly_created = []

        if top_messages:
            # Group top performers by category & persona
            grouped: Dict[Tuple[str, str], List[str]] = {}
            for row in top_messages:
                key = (row["category"], row["persona"])
                grouped.setdefault(key, []).append(row["content"])

            for (cat, per), exemplars in grouped.items():
                try:
                    new_msg = self.generate_ai_conversation_starter(
                        category=cat,
                        persona=per,
                        context="Bu varyasyon, grupta en çok ilgi çeken sohbet açıcı mesajlarımızdan esinlenerek oluşturulmuştur.",
                        top_examples=exemplars,
                    )
                    evolved_count += 1
                    newly_created.append({"category": cat, "persona": per, "content": new_msg})
                except Exception as e:
                    logger.warning(f"⚠️ Auto-evolution synthesis failed for {cat}-{per}: {e}")

        # Step 3: Suppress losing messages (e.g. usage >= 5 and 0 replies, or ban risk >= 0.3)
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE ai_generated_messages
            SET is_active = 0
            WHERE id IN (
                SELECT m.id FROM ai_generated_messages m
                JOIN conversation_performance p ON m.content = p.content
                WHERE p.ban_risk_score >= 0.3 OR (p.usage_count >= 5 AND p.reply_count = 0)
            )
        """)
        conn.commit()
        conn.close()

        logger.info(f"🧠 [AUTO-LEARN] Auto-evolution cycle completed: {evolved_count} new variations created.")
        return {
            "status": "success",
            "evolved_count": evolved_count,
            "new_variations": newly_created,
            "timestamp": datetime.now().isoformat(),
        }

    # ==================== ADVANCED ANALYTICS & REPORTING ====================

    def get_best_category_for_persona(self, persona: str) -> str:
        """Select best category for a persona, balancing persona preference and auto-learning weights."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT category, weight, success_rate
            FROM auto_learning_metrics
            WHERE persona = ?
            ORDER BY weight DESC
        """, (persona,))
        learned = cursor.fetchall()
        conn.close()

        # If we have learned weights with positive replies, sample weighted
        if learned and any(r["success_rate"] > 0 for r in learned):
            weights = [max(0.1, float(r["weight"])) for r in learned]
            choices = [r["category"] for r in learned]
            return random.choices(choices, weights=weights, k=1)[0]

        # Fallback to configured primary categories
        mapping = self.conversation_data.get("persona_mapping", {})
        if persona in mapping:
            primary = mapping[persona].get("primary_categories", [])
            if primary:
                return random.choice(primary)

        return random.choice(["samimi_sohbet", "pozitif_enerji"])

    def should_mention_arayisvips(self, persona: str, last_mention_time: Optional[datetime] = None) -> bool:
        """Check if @arayisonlyvips should be softly mentioned (rate-limited to max 1 per 2 hours)."""
        if last_mention_time and datetime.now() - last_mention_time < timedelta(hours=2):
            return False
        return random.random() < 0.25

    def is_peak_hours(self) -> bool:
        """Check if current time is within peak engagement hours (19:00 - 22:00)."""
        hour = datetime.now().hour
        return 19 <= hour <= 22

    def is_avoid_hours(self) -> bool:
        """Check if current time is within nighttime low-engagement hours (02:00 - 07:00)."""
        hour = datetime.now().hour
        return 2 <= hour <= 7

    def get_advanced_analytics(self) -> Dict[str, Any]:
        """
        Phase 2 Comprehensive Analytics:
        Computes overall metrics, reply rates, average latency, category breakdown,
        persona comparison, and top performing messages.
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        # 1. Overall stats
        cursor.execute("""
            SELECT 
                COUNT(*) as total_conversations,
                COALESCE(SUM(usage_count), 0) as total_sent,
                COALESCE(SUM(reply_count), 0) as total_replies,
                COALESCE(SUM(dm_conversions), 0) as total_dm_conversions,
                COALESCE(AVG(engagement_score), 0.0) as avg_engagement,
                COALESCE(AVG(ban_risk_score), 0.0) as avg_ban_risk
            FROM conversation_performance
        """)
        overall_row = cursor.fetchone()

        total_sent = overall_row["total_sent"]
        total_replies = overall_row["total_replies"]
        reply_rate = (total_replies / max(1, total_sent)) * 100.0

        # Latency calculation from conversation_replies
        cursor.execute("""
            SELECT COALESCE(AVG(latency_seconds), 0.0) as avg_latency
            FROM conversation_replies
            WHERE latency_seconds > 0
        """)
        avg_latency = cursor.fetchone()["avg_latency"]

        # 2. Category breakdown
        cursor.execute("""
            SELECT 
                category,
                COUNT(*) as unique_messages,
                COALESCE(SUM(usage_count), 0) as sent_count,
                COALESCE(SUM(reply_count), 0) as replies,
                COALESCE(SUM(dm_conversions), 0) as dm_count,
                COALESCE(AVG(engagement_score), 0.0) as avg_score,
                COALESCE(AVG(ban_risk_score), 0.0) as avg_ban_risk
            FROM conversation_performance
            GROUP BY category
            ORDER BY replies DESC, avg_score DESC
        """)
        category_rows = cursor.fetchall()
        categories_data = []
        for cr in category_rows:
            c_sent = cr["sent_count"]
            c_rep = cr["replies"]
            categories_data.append({
                "category": cr["category"],
                "sent_count": c_sent,
                "replies": c_rep,
                "reply_rate": round((c_rep / max(1, c_sent)) * 100.0, 1),
                "dm_conversions": cr["dm_count"],
                "avg_engagement": round(cr["avg_score"], 2),
                "ban_risk": round(cr["avg_ban_risk"], 2),
            })

        # 3. Persona breakdown
        cursor.execute("""
            SELECT 
                persona,
                COUNT(*) as unique_messages,
                COALESCE(SUM(usage_count), 0) as sent_count,
                COALESCE(SUM(reply_count), 0) as replies,
                COALESCE(SUM(dm_conversions), 0) as dm_count,
                COALESCE(AVG(engagement_score), 0.0) as avg_score
            FROM conversation_performance
            GROUP BY persona
            ORDER BY replies DESC
        """)
        persona_rows = cursor.fetchall()
        personas_data = []
        for pr in persona_rows:
            p_sent = pr["sent_count"]
            p_rep = pr["replies"]
            personas_data.append({
                "persona": pr["persona"],
                "sent_count": p_sent,
                "replies": p_rep,
                "reply_rate": round((p_rep / max(1, p_sent)) * 100.0, 1),
                "dm_conversions": pr["dm_count"],
                "avg_engagement": round(pr["avg_score"], 2),
            })

        # 4. Top performing conversation starters
        cursor.execute("""
            SELECT content, category, persona, reply_count, dm_conversions, engagement_score
            FROM conversation_performance
            ORDER BY reply_count DESC, engagement_score DESC
            LIMIT 5
        """)
        top_starters = [dict(r) for r in cursor.fetchall()]

        # 5. Top active groups
        cursor.execute("""
            SELECT group_name, conversation_count, engagement_level
            FROM group_context
            ORDER BY conversation_count DESC
            LIMIT 5
        """)
        top_groups = [dict(r) for r in cursor.fetchall()]

        conn.close()

        return {
            "overall": {
                "total_conversations": overall_row["total_conversations"],
                "total_sent": total_sent,
                "total_replies": total_replies,
                "reply_rate_percent": round(reply_rate, 2),
                "avg_latency_seconds": round(avg_latency, 1),
                "total_dm_conversions": overall_row["total_dm_conversions"],
                "avg_engagement_score": round(overall_row["avg_engagement"], 2),
                "avg_ban_risk_score": round(overall_row["avg_ban_risk"], 2),
                "is_peak_hours": self.is_peak_hours(),
                "is_avoid_hours": self.is_avoid_hours(),
            },
            "category_performance": categories_data,
            "persona_performance": personas_data,
            "top_starters": top_starters,
            "top_groups": top_groups,
            "timestamp": datetime.now().isoformat(),
        }

    def generate_performance_report(self) -> str:
        """Generate human-readable performance summary string."""
        data = self.get_advanced_analytics()
        ov = data["overall"]

        lines = [
            "🤖 AI CONVERSATION STARTER PERFORMANCE RAPORU (Phase 2)",
            "=" * 60,
            "📊 GENEL İSTATİSTİKLER:",
            f"• Toplam Gönderilen Mesaj: {ov['total_sent']}",
            f"• Toplam Alınan Yanıt (Replies): {ov['total_replies']} (%{ov['reply_rate_percent']} Reply Rate)",
            f"• Ortalama Yanıt Süresi (Latency): {ov['avg_latency_seconds']} saniye",
            f"• Toplam DM Conversion: {ov['total_dm_conversions']}",
            f"• Ortalama Engagement Skoru: {ov['avg_engagement_score']}",
            f"• Ortalama Ban Risk İndeksi: {ov['avg_ban_risk_score']}",
            f"• Peak Hours Durumu: {'🔥 AKTİF (19:00-22:00)' if ov['is_peak_hours'] else 'Normal Saatler'}",
            "",
            "📈 KATEGORİ PERFORMANSLARI:",
        ]

        for cat in data["category_performance"]:
            lines.append(
                f"• {cat['category']}: {cat['sent_count']} gönderim, {cat['replies']} yanıt (%{cat['reply_rate']}), Skoru: {cat['avg_engagement']}"
            )

        lines.extend([
            "",
            "🤖 PERSONA PERFORMANSLARI:",
        ])
        for per in data["persona_performance"]:
            lines.append(
                f"• {per['persona']}: {per['sent_count']} gönderim, {per['replies']} yanıt (%{per['reply_rate']})"
            )

        return "\n".join(lines)

    def generate_advanced_markdown_report(self) -> str:
        """Generate detailed Markdown report compliant with CONVERSATION_SYSTEM_REPORT.md structure."""
        data = self.get_advanced_analytics()
        ov = data["overall"]
        now_str = datetime.now().strftime("%d %B %Y, %H:%M")

        category_table = "| Kategori | Gönderilen | Yanıt | Reply Rate | DM | Engagement |\n|---|---|---|---|---|---|\n"
        for c in data["category_performance"]:
            category_table += f"| `{c['category']}` | {c['sent_count']} | {c['replies']} | **%{c['reply_rate']}** | {c['dm_conversions']} | {c['avg_engagement']} |\n"

        persona_table = "| Persona | Gönderilen | Yanıt | Reply Rate | DM | Engagement |\n|---|---|---|---|---|---|\n"
        for p in data["persona_performance"]:
            persona_table += f"| **{p['persona']}** | {p['sent_count']} | {p['replies']} | **%{p['reply_rate']}** | {p['dm_conversions']} | {p['avg_engagement']} |\n"

        top_table = "| Mesaj | Kategori | Persona | Yanıt | Skor |\n|---|---|---|---|---|\n"
        for t in data["top_starters"]:
            short_content = t['content'][:50] + ("..." if len(t['content']) > 50 else "")
            top_table += f"| {short_content} | `{t['category']}` | {t['persona']} | {t['reply_count']} | **{t['engagement_score']}** |\n"

        return f"""# 🤖 AI-POWERED CONVERSATION SYSTEM RAPORU (Phase 2)
## ONUR METODU - Natural Conversation & Real-Time Tracking Edition

### 📅 Tarih: {now_str}
### 🚀 Sistem Durumu: PRODUCTION READY (Phase 2 Active)

---

## 🎯 SİSTEM ÖZETİ

**AI-Powered Conversation System v2.0**, Telegram üzerinde bot hesaplarının gruplarda ve özel mesajlarda organik sohbet açmasını, gelen yanıtları (`reply tracking`) gerçek zamanlı ölçmesini ve makine öğrenimi takviyeli geri bildirim döngüsü (`auto-learning AI`) ile en başarılı mesajları evrimleştirmesini sağlayan sistemdir.

### 🔥 FAZ 2 YENİLİKLERİ
- 🔄 **Real-Time Reply Tracker**: Gönderilen sohbet başlatıcı mesajlara gelen tüm Telegram yanıtlarını ve yanıt gecikmesini (latency) anlık takip eder.
- 🤖 **Auto-Learning AI**: En yüksek yanıt alan mesajları analiz ederek GPT-4o ile yeni varyasyonlar üretir ve düşük performanslı mesajları otomatik eler.
- 🛡️ **Military-Grade Anti-Spam & Dynamic Rate Limiting**: Peak hours (19:00 - 22:00) ve off-peak periyotlarına göre otomatik tempo ayarı yapar.

---

## 📊 GENEL METRİKLER

- **Toplam Gönderilen Sohbet Başlatıcı**: {ov['total_sent']}
- **Toplam Alınan Yanıt (Replies)**: {ov['total_replies']}
- **Genel Yanıt Oranı (Reply Rate)**: **%{ov['reply_rate_percent']}**
- **Ortalama Yanıt Alma Hızı (Latency)**: {ov['avg_latency_seconds']} saniye
- **Toplam DM Dönüşümü**: {ov['total_dm_conversions']}
- **Ortalama Engagement Skoru**: {ov['avg_engagement_score']}
- **Ortalama Ban Risk İndeksi**: {ov['avg_ban_risk_score']} (Eşik: < 0.30 - Güvenli)

---

## 📈 KATEGORİ BAZLI PERFORMANS

{category_table}

---

## 🤖 PERSONA ANALİZİ

{persona_table}

---

## 🏆 EN İYİ PERFORMANS GÖSTEREN MESAJLAR

{top_table}

---

## 🛡️ GELİŞMİŞ RATE LIMITING & GÜVENLİK STANDARTLARI
- **Bot Başına Saatlik Limit**: 5 conversation/saat
- **Grup Başına Günlük Limit**: 2 conversation/grup/gün
- **Grup Arası Minimum Bekleme**: En az 60 dakika
- **Oturum Başına Maksimum DM**: 3 DM
- **Peak Hours Pacing**: 19:00 - 22:00 arası 45-90 sn, diğer saatlerde 90-180 sn bekleme

---

*Rapor Oluşturulma Zamanı: {now_str}*
"""

    def export_report_json(self, output_path: Optional[str] = None) -> str:
        """Export analytics metrics to a standardized JSON report in docs/reports/."""
        if not output_path:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            os.makedirs("docs/reports", exist_ok=True)
            output_path = f"docs/reports/conversation_report_{timestamp}.json"

        data = self.get_advanced_analytics()
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        logger.info(f"💾 Conversation report saved to: {output_path}")
        return output_path

    def optimize_conversation_rotation(self) -> Dict[str, List[str]]:
        """Pre-generate / optimize candidate starters for each category and persona."""
        optimized = {}
        categories = list(self.conversation_data.get("conversation_starters", {}).keys())
        personas = ["yayincilara", "xxxgeisha", "babagavat"]

        for cat in categories:
            for per in personas:
                key = f"{cat}_{per}"
                items = []
                for _ in range(2):
                    starter = self.get_optimal_conversation_starter(cat, per)
                    if starter:
                        items.append(starter["content"])
                optimized[key] = items

        return optimized
