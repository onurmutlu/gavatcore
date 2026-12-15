from infrastructure.config.logger import get_logger

#!/usr/bin/env python3
"""
Memory Context Tracker - Bellek ve bağlam takip sistemi
"""

import os
from datetime import datetime
from typing import Dict, List, Any, Optional
import structlog

logger = structlog.get_logger("gavatcore.memory_context_tracker")


class MemoryContextTracker:
    """Kullanıcı mesajlarını, konuşma hafızasını ve bağlamını yöneten takip sınıfı"""

    def __init__(self, storage_dir: Optional[str] = None, max_context_size: int = 30) -> None:
        self.storage_dir = storage_dir
        if self.storage_dir:
            os.makedirs(self.storage_dir, exist_ok=True)

        self.max_context_size: int = max_context_size
        self.active_memories: Dict[str, Dict[str, Any]] = {}
        self.memories: Dict[str, List[Dict[str, Any]]] = {}
        self.contexts: Dict[str, Dict[str, Any]] = {}
        logger.info("🧠 MemoryContextTracker başlatıldı")

    def _ensure_user_memory(self, user_id: str) -> Dict[str, Any]:
        """Kullanıcı için hafıza kaydı yoksa oluşturur"""
        if user_id not in self.active_memories:
            self.active_memories[user_id] = {
                "user_id": user_id,
                "messages": [],
                "stats": {
                    "total_messages": 0,
                    "emotion_scores": {},
                    "last_contact": None,
                    "karma_score": 50,
                },
                "topics": [],
                "created_at": datetime.now().isoformat(),
            }
        return self.active_memories[user_id]

    def _add_to_active(
        self,
        user_id: str,
        role: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        user_mem = self._ensure_user_memory(user_id)
        meta = metadata or {}
        timestamp = meta.get("timestamp") or datetime.now().isoformat()

        message_data: Dict[str, Any] = {
            "role": role,
            "content": content,
            "metadata": meta,
            "timestamp": timestamp,
        }

        user_mem["messages"].append(message_data)

        # Context sınırını koru
        if len(user_mem["messages"]) > self.max_context_size:
            user_mem["messages"] = user_mem["messages"][-self.max_context_size:]

        # İstatistikleri güncelle
        stats = user_mem["stats"]
        stats["total_messages"] = stats.get("total_messages", 0) + 1
        stats["last_contact"] = timestamp

        if "emotion" in meta:
            emo = str(meta["emotion"])
            stats["emotion_scores"][emo] = stats["emotion_scores"].get(emo, 0) + 1

        if "topic" in meta and meta["topic"] not in user_mem["topics"]:
            user_mem["topics"].append(meta["topic"])

        return message_data

    def add_message(
        self,
        user_id: str,
        role: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Kullanıcı için mesaj ekle ve hafızayı güncelle"""
        msg_data = self._add_to_active(user_id, role, content, metadata)

        if user_id not in self.memories:
            self.memories[user_id] = []
        self.memories[user_id].append(msg_data)
        logger.info(f"✅ Mesaj eklendi: {user_id} ({role})")

    def add_memory(self, user_id: str, memory: Dict[str, Any]) -> None:
        """Kullanıcı için bellek ekle (legacy support)"""
        if user_id not in self.memories:
            self.memories[user_id] = []
        self.memories[user_id].append(memory)

        role = memory.get("role", "user")
        content = memory.get("content", "")
        if content:
            self._add_to_active(user_id, role, content, metadata=memory)
        logger.info(f"✅ Bellek eklendi: {user_id}")

    def get_memories(self, user_id: str) -> List[Dict[str, Any]]:
        """Kullanıcının belleğini getir"""
        return self.memories.get(user_id, [])

    def set_context(self, user_id: str, context: Dict[str, Any]) -> None:
        """Kullanıcı için bağlam ayarla"""
        self.contexts[user_id] = context
        logger.info(f"✅ Bağlam ayarlandı: {user_id}")

    def get_context(self, user_id: str) -> List[Dict[str, Any]]:
        """Kullanıcının bağlam mesajlarını getir"""
        if user_id in self.active_memories:
            messages = self.active_memories[user_id].get("messages", [])
            if isinstance(messages, list):
                return messages
            return []
        if user_id in self.contexts:
            ctx = self.contexts[user_id]
            if isinstance(ctx, list):
                return ctx
        return []

    def _calculate_trust_index(self, stats: Dict[str, Any]) -> float:
        """Kullanıcı istatistiklerine göre güven indeksini hesaplar (0.0 - 1.0)"""
        base_trust = 0.5
        emotion_scores = stats.get("emotion_scores", {})
        karma = stats.get("karma_score", 50)
        karma_factor = (karma - 50) / 100.0

        if not emotion_scores:
            return float(max(0.0, min(1.0, round(base_trust + karma_factor, 4))))

        pos_emotions = {"happy", "flirty", "joy", "love", "grateful", "positive", "friendly", "warm"}
        neg_emotions = {"angry", "sad", "fear", "hate", "negative", "hostile", "disgust", "annoyed"}

        pos_count = sum(score for emo, score in emotion_scores.items() if emo.lower() in pos_emotions)
        neg_count = sum(score for emo, score in emotion_scores.items() if emo.lower() in neg_emotions)
        total_emo = sum(emotion_scores.values())

        if total_emo > 0:
            emo_factor = (pos_count - neg_count) / total_emo
        else:
            emo_factor = 0.0

        trust = base_trust + (0.35 * emo_factor) + (0.15 * karma_factor)
        return float(max(0.0, min(1.0, round(trust, 4))))

    def get_user_context(self, user_id: str) -> Dict[str, Any]:
        """Kullanıcının bağlam ve profil bilgilerini getir"""
        user_mem = self.active_memories.get(user_id)
        if not user_mem:
            return {
                "user_id": user_id,
                "message_count": 0,
                "trust_index": 0.5,
                "relationship_depth": "new",
                "last_contact": None,
                "topics": [],
            }

        messages = user_mem.get("messages", [])
        stats = user_mem.get("stats", {})
        msg_count = len(messages)
        trust_index = self._calculate_trust_index(stats)

        if msg_count < 5:
            relationship_depth = "new"
        elif msg_count < 20:
            relationship_depth = "developing"
        elif msg_count < 50:
            relationship_depth = "established"
        else:
            relationship_depth = "deep"

        return {
            "user_id": user_id,
            "message_count": msg_count,
            "trust_index": trust_index,
            "relationship_depth": relationship_depth,
            "last_contact": stats.get("last_contact"),
            "topics": user_mem.get("topics", []),
        }

    def clear_user_memory(self, user_id: str) -> None:
        """Kullanıcının hafızasını temizle"""
        if user_id in self.active_memories:
            self.active_memories[user_id]["messages"] = []
            self.active_memories[user_id]["stats"]["last_contact"] = None
        if user_id in self.memories:
            self.memories[user_id] = []
        if user_id in self.contexts:
            self.contexts[user_id] = {}
        logger.info(f"🗑️ Bellek temizlendi: {user_id}")

    def get_conversation_summary(self, user_id: str) -> str:
        """Kullanıcının konuşma özetini ve istatistiklerini döndürür"""
        user_mem = self.active_memories.get(user_id)
        if not user_mem or not user_mem.get("messages"):
            return "Kayıtlı konuşma geçmişi bulunmuyor."

        user_ctx = self.get_user_context(user_id)
        msg_count = user_ctx.get("message_count", 0)
        trust = user_ctx.get("trust_index", 0.5)
        rel_depth = user_ctx.get("relationship_depth", "yeni")
        last_contact = user_ctx.get("last_contact", "Bilinmiyor")

        return (
            f"Konuşma Özeti:\n"
            f"- Toplam Mesaj: {msg_count}\n"
            f"- Güven İndeksi: {trust:.2f}\n"
            f"- İlişki Seviyesi: {rel_depth}\n"
            f"- Son İletişim: {last_contact}"
        )

    def cleanup_old_memories(self, max_idle_days: int = 7) -> int:
        """Eski veya context sınırını aşan hafızaları temizler"""
        cleaned = 0
        for user_id in list(self.active_memories.keys()):
            user_data = self.active_memories[user_id]
            messages = user_data.get("messages", [])
            if len(messages) > self.max_context_size:
                user_data["messages"] = messages[-self.max_context_size:]
                cleaned += 1
        return cleaned


# Global instance
memory_context_tracker = MemoryContextTracker() 