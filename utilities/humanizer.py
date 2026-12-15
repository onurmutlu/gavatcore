from infrastructure.config.logger import get_logger

"""
🎭 Humanizer - Natural Behavior Layer
Bot'ların insan gibi davranmasını sağlayan doğallık katmanı
"""

import asyncio
import json
import logging
from pathlib import Path
import random
import re
import string
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple, Type, Union

from telethon import TelegramClient

logger = logging.getLogger(__name__)

class Humanizer:
    """İnsan gibi davranış simülasyonu"""
    
    # Yazım hataları için karakterler
    TYPO_REPLACEMENTS = {
        'a': ['s', 'q'],
        'e': ['r', 'w', '3'],
        'i': ['o', 'u', '8'],
        'o': ['p', 'i', '0'],
        'u': ['y', 'i', '7'],
        's': ['a', 'd', 'z'],
        'd': ['f', 's', 'e'],
        'g': ['h', 'f', 't'],
        'h': ['j', 'g', 'y'],
        'k': ['l', 'j', 'i'],
        'l': ['k', 'ö', ';'],
        'ş': ['s', 'ğ'],
        'ğ': ['g', 'ş'],
        'ı': ['i', 'u'],
        'ö': ['o', 'ç'],
        'ü': ['u', 'i'],
        'ç': ['c', 'ş']
    }
    
    # Ses efektleri ve doğal eklemeler
    VOICE_EFFECTS = [
        "hmm...", "şey...", "aa", "eee", "yani", "işte",
        "hani", "öyle mi", "ya", "of", "ay", "vay",
        "şşşt", "mmm", "aaa", "heee", "öff"
    ]
    
    # Rastgele emoji'ler (karaktere göre değişir)
    CASUAL_EMOJIS = ["😊", "😄", "😅", "🙂", "😌", "☺️", "🤭", "😏", "🤗"]
    FLIRTY_EMOJIS = ["😘", "😉", "💋", "🥰", "😍", "💕", "❤️", "🔥", "✨"]
    THINKING_EMOJIS = ["🤔", "🧐", "💭", "🤨", "😐", "😑", "🫤"]
    EXCITED_EMOJIS = ["🎉", "🥳", "💃", "🕺", "✨", "💫", "⭐", "🌟"]
    LEADER_EMOJIS = ["👑", "💼", "⚡", "🥃", "🎯", "⚖️", "🕶️", "🤝"]
    AGGRESSIVE_EMOJIS = ["🚬", "🧔", "👊", "🎲", "🥃", "🦁", "🤙"]
    
    def __init__(self, character_config: Optional[Dict[str, Any]] = None) -> None:
        """
        Args:
            character_config: Karakter özel humanizer ayarları
        """
        self.config = character_config or {}
        
        # Default ayarlar
        self.typing_speed = self.config.get("typing_speed", 20)  # karakter/saniye
        self.emoji_usage_rate = self.config.get("emoji_usage_rate", 0.3)
        self.mistake_chance = self.config.get("mistake_chance", 0.05)
        self.voice_addition_rate = self.config.get("voice_addition_rate", 0.15)
        self.silence_chance: float = float(self.config.get("silence_chance", 0.1))
        self.response_delay_range = self.config.get("response_delay_range", [1.0, 4.0])
        self.multi_message_chance = self.config.get("multi_message_chance", 0.0)
        
        logger.info("🎭 Humanizer başlatıldı")
    
    async def send_typing_then_message(
        self,
        client: TelegramClient,
        chat_id: int,
        message: str,
        reply_to: Optional[int] = None
    ) -> None:
        """
        Typing gösterip doğal gecikmelerle mesaj gönder
        
        Args:
            client: Telegram client
            chat_id: Chat ID
            message: Gönderilecek mesaj
            reply_to: Reply yapılacak mesaj ID (opsiyonel)
        """
        try:
            # Bazen sessiz kal
            if random.random() < self.silence_chance:
                logger.info("🤐 Sessiz kalma kararı alındı")
                return
            
            # Mesajı humanize et
            humanized_message = self.randomize_message(message)
            
            # Arka arkaya parçalı mesaj atmayı engelle, daima tek ve bütün mesaj gönder
            messages = [humanized_message]
            
            # Her mesaj parçası için
            for i, msg_part in enumerate(messages):
                # İlk değilse kısa bekle
                if i > 0:
                    await asyncio.sleep(random.uniform(0.5, 2.0))
                
                # Typing delay hesapla
                typing_duration = self._calculate_typing_delay(msg_part)
                
                # Typing göster
                async with client.action(chat_id, 'typing'):
                    await asyncio.sleep(typing_duration)
                
                # Mesajı gönder
                await client.send_message(
                    chat_id,
                    msg_part,
                    reply_to=reply_to if i == 0 else None  # Sadece ilk mesaj reply yapsın
                )
                
                logger.info(f"💬 Mesaj gönderildi ({i+1}/{len(messages)}): {msg_part[:30]}...")
                
        except Exception as e:
            logger.error(f"❌ Humanized mesaj gönderme hatası: {e}")
            # Fallback - normal gönder
            await client.send_message(chat_id, message, reply_to=reply_to)
    
    def randomize_message(self, message: str) -> str:
        """
        Mesaja insani dokunuşlar ekle
        
        Args:
            message: Orijinal mesaj
            
        Returns:
            İnsanileştirilmiş mesaj
        """
        # Kopya üzerinde çalış
        result = message
        
        # 1. Yazım hatası ekle
        if random.random() < self.mistake_chance:
            result = self._add_typo(result)
        
        # 2. Ses efekti ekle
        if random.random() < self.voice_addition_rate:
            result = self._add_voice_effect(result)
        
        # 3. Emoji ekle
        if random.random() < self.emoji_usage_rate:
            result = self._add_emoji(result)
        
        # 4. Küçük değişiklikler
        result = self._apply_minor_changes(result)
        
        return result
    
    def _calculate_typing_delay(self, message: str) -> float:
        """Mesaj uzunluğuna göre typing süresi hesapla"""
        # Temel hesaplama
        base_delay = len(message) / self.typing_speed
        
        # Rastgele varyasyon ekle (%20 - %50)
        variation = random.uniform(0.2, 0.5)
        delay = base_delay * (1 + variation)
        
        # Response delay range'i de ekle
        min_delay, max_delay = self.response_delay_range
        initial_delay = random.uniform(min_delay, max_delay)
        
        total_delay = initial_delay + delay
        
        # Maksimum 10 saniye
        return float(min(total_delay, 10.0))
    
    def _add_typo(self, text: str) -> str:
        """Rastgele yazım hatası ekle"""
        words = text.split()
        if not words:
            return text
        
        # Rastgele bir kelime seç
        word_idx = random.randint(0, len(words) - 1)
        word = words[word_idx]
        
        # Kelimede rastgele bir karakter seç
        if len(word) > 2:
            char_idx = random.randint(1, len(word) - 2)
            char = word[char_idx].lower()
            
            # Değiştirme karakteri bul
            if char in self.TYPO_REPLACEMENTS:
                replacement = random.choice(self.TYPO_REPLACEMENTS[char])
                # Büyük/küçük harf koru
                if word[char_idx].isupper():
                    replacement = replacement.upper()
                
                word = word[:char_idx] + replacement + word[char_idx + 1:]
                words[word_idx] = word
        
        return ' '.join(words)
    
    def _add_voice_effect(self, text: str) -> str:
        """Ses efekti veya doğal ekleme yap"""
        voice_pool = getattr(self, "VOICE_EFFECTS", self.VOICE_EFFECTS)
        if not voice_pool:
            return text
        effect = random.choice(voice_pool)
        
        # Başa, ortaya veya sona ekle
        position = random.choice(['start', 'middle', 'end'])
        
        if position == 'start':
            return f"{effect} {text}"
        elif position == 'end':
            # Noktalama varsa öncesine
            if text and text[-1] in '.!?':
                return f"{text[:-1]} {effect}{text[-1]}"
            else:
                return f"{text} {effect}"
        else:
            # Ortaya ekle
            words = text.split()
            if len(words) > 3:
                insert_pos = random.randint(1, len(words) - 2)
                words.insert(insert_pos, effect)
                return ' '.join(words)
            else:
                return f"{text} {effect}"
    
    def _add_emoji(self, text: str) -> str:
        """Uygun emoji ekle"""
        # Mesaj tonuna göre emoji seç
        tone = self.config.get("tone", "casual")
        
        if tone in ("flirty", "sweet_flirty"):
            emoji_pool = getattr(self, "FLIRTY_EMOJIS", self.FLIRTY_EMOJIS)
        elif tone in ("thinking", "mystic", "mystic_romantic") or "?" in text:
            emoji_pool = getattr(self, "THINKING_EMOJIS", self.THINKING_EMOJIS)
        elif tone in ("aggressive", "street"):
            emoji_pool = getattr(self, "AGGRESSIVE_EMOJIS", self.AGGRESSIVE_EMOJIS)
        elif tone in ("professional", "leader", "boss"):
            emoji_pool = getattr(self, "LEADER_EMOJIS", self.LEADER_EMOJIS)
        elif tone == "provocative":
            emoji_pool = getattr(self, "FLIRTY_EMOJIS", ["💅", "💋", "🖤", "😏", "😈", "👠"])
        elif "!" in text:
            emoji_pool = getattr(self, "EXCITED_EMOJIS", self.EXCITED_EMOJIS)
        else:
            emoji_pool = getattr(self, "CASUAL_EMOJIS", self.CASUAL_EMOJIS)
        
        emoji = random.choice(emoji_pool)
        
        # Emoji pozisyonu
        if random.random() < 0.7:  # %70 sonda
            if text and text[-1] in '.!?':
                return f"{text[:-1]} {emoji}{text[-1]}"
            else:
                return f"{text} {emoji}"
        else:  # %30 başta
            return f"{emoji} {text}"
    
    def _apply_minor_changes(self, text: str) -> str:
        """Küçük doğal değişiklikler"""
        # Üç nokta ile cümle bölme kaldırıldı (tam cümle bütünlüğü korunur)
        
        # Bazen büyük harf kullanma
        if random.random() < 0.1 and len(text) > 0:
            text = text[0].lower() + text[1:]
        
        # Bazen fazladan boşluk
        if random.random() < 0.05:
            words = text.split()
            if len(words) > 2:
                insert_pos = random.randint(1, len(words) - 1)
                words[insert_pos] = "  " + words[insert_pos]
                text = ' '.join(words)
        
        return text
    
    def _split_message_naturally(self, text: str) -> List[str]:
        """Mesajı doğal parçalara böl"""
        # Noktalama işaretlerinde böl
        sentences = re.split(r'([.!?]+)', text)
        
        # Boş elemanları temizle ve noktalamayı birleştir
        parts: List[str] = []
        for i in range(0, len(sentences) - 1, 2):
            if i + 1 < len(sentences):
                parts.append(sentences[i].strip() + sentences[i + 1])
            else:
                parts.append(sentences[i].strip())
        
        # Çok kısa parçaları birleştir
        result: List[str] = []
        current = ""
        
        threshold = 30 if len(parts) >= 3 else 100
        for part in parts:
            if len(current) + len(part) < threshold:
                current += " " + part if current else part
            else:
                if current:
                    result.append(current.strip())
                current = part
        
        if current:
            result.append(current.strip())
        
        # En fazla 3 parça
        if len(result) > 3:
            # İlk 2'yi al, gerisini birleştir
            result = result[:2] + [' '.join(result[2:])]
        
        return result
    
    def should_respond(self) -> bool:
        """Bu mesaja yanıt verilmeli mi?"""
        return bool(random.random() > self.silence_chance)
    
    def get_response_delay(self) -> float:
        """Yanıt gecikmesi hesapla"""
        min_delay, max_delay = self.response_delay_range
        
        # Zaman bazlı varyasyon
        hour = datetime.now().hour
        
        # Gece geç saatlerde daha yavaş
        if 0 <= hour <= 6:
            min_delay *= 1.5
            max_delay *= 2
        # Gündüz normal
        elif 9 <= hour <= 17:
            pass
        # Akşam aktif
        elif 18 <= hour <= 23:
            min_delay *= 0.8
            max_delay *= 0.9
        
        return random.uniform(min_delay, max_delay)

# ==================== KARAKTER BAZLI HUMANIZER'LAR ====================

class LaraHumanizer(Humanizer):
    """Lara karakterine özel humanizer"""
    
    def __init__(self, character_config: Optional[Dict[str, Any]] = None) -> None:
        cfg = {
            "typing_speed": 25,  # Hızlı yazar
            "emoji_usage_rate": 0.4,  # Çok emoji kullanır
            "mistake_chance": 0.03,  # Az hata yapar
            "voice_addition_rate": 0.2,  # Ara sıra ses efekti
            "silence_chance": 0.05,  # Nadiren susar
            "response_delay_range": [0.5, 2.5],  # Hızlı yanıt
            "multi_message_chance": 0.25,  # Sık parçalı mesaj
            "tone": "flirty"
        }
        if character_config:
            cfg.update(character_config)
        super().__init__(cfg)


class BabaGavatHumanizer(Humanizer):
    """BabaGavat karakterine özel humanizer"""
    
    STREET_EFFECTS = ["lan", "ulan", "moruk", "kanka", "aga", "yav", "reis", "baba"]
    
    def __init__(self, character_config: Optional[Dict[str, Any]] = None) -> None:
        cfg = {
            "typing_speed": 15,  # Yavaş yazar
            "emoji_usage_rate": 0.1,  # Az emoji
            "mistake_chance": 0.08,  # Daha fazla hata
            "voice_addition_rate": 0.3,  # Çok ses efekti (lan, ulan vb.)
            "silence_chance": 0.15,  # Bazen cevap vermez
            "response_delay_range": [2.0, 6.0],  # Geç yanıt
            "multi_message_chance": 0.1,  # Az parçalı mesaj
            "tone": "aggressive"
        }
        if character_config:
            cfg.update(character_config)
        super().__init__(cfg)
        self.AGGRESSIVE_EMOJIS = ["🚬", "🧔", "👊", "🎲", "🥃", "🦁", "🤙"]
    
    def _add_voice_effect(self, text: str) -> str:
        """BabaGavat'a özel sokak dili ses efektleri"""
        effect = random.choice(self.STREET_EFFECTS + self.VOICE_EFFECTS)
        if text and text[-1] in '.!?':
            return f"{text[:-1]} {effect}{text[-1]}"
        else:
            return f"{text} {effect}"


class GeishaHumanizer(Humanizer):
    """Geisha karakterine özel humanizer"""
    
    def __init__(self, character_config: Optional[Dict[str, Any]] = None) -> None:
        cfg = {
            "typing_speed": 18,  # Orta hız
            "emoji_usage_rate": 0.35,  # Estetik emoji kullanımı
            "mistake_chance": 0.02,  # Çok az hata
            "voice_addition_rate": 0.1,  # Az ses, daha mistik
            "silence_chance": 0.2,  # Sık sık sessiz kalır (gizemli)
            "response_delay_range": [1.5, 4.5],  # Düşünceli yanıtlar
            "multi_message_chance": 0.15,  # Orta
            "tone": "thinking"
        }
        if character_config:
            cfg.update(character_config)
        super().__init__(cfg)
        
        self.FLIRTY_EMOJIS = ["🌸", "🌺", "🌷", "🌹", "🏵️", "💮", "🪷"]
        self.THINKING_EMOJIS = ["🌙", "✨", "💫", "⭐", "🌟", "☯️", "🔮"]


class BaronHumanizer(Humanizer):
    """Baron (sistem lideri / patron) karakterine özel humanizer"""
    
    BARON_VOICE_EFFECTS = ["net", "bak", "dinle", "şöyle", "tamamdır", "anlaşıldı", "bilgin olsun"]
    
    def __init__(self, character_config: Optional[Dict[str, Any]] = None) -> None:
        cfg = {
            "typing_speed": 26,  # Hızlı ve kararlı
            "emoji_usage_rate": 0.05,  # Otoriter ve profesyonel: Çok az emoji
            "mistake_chance": 0.0,  # Sıfır hata, kesin dil
            "voice_addition_rate": 0.08,  # Öz ve net
            "silence_chance": 0.0,  # Asla cevapsız bırakmaz, sistem lideri
            "response_delay_range": [1.0, 2.5],  # Dengeli ve hızlı yanıt
            "multi_message_chance": 0.0,  # Daima tek ve bütün mesaj
            "tone": "professional"
        }
        if character_config:
            cfg.update(character_config)
        super().__init__(cfg)
        self.LEADER_EMOJIS = ["👑", "💼", "⚡", "🥃", "🎯", "⚖️", "🕶️", "🤝"]
        self.VOICE_EFFECTS = self.BARON_VOICE_EFFECTS + self.VOICE_EFFECTS
    
    def _add_voice_effect(self, text: str) -> str:
        """Baron'a özel liderlik ve patron vurgusu"""
        effect = random.choice(self.BARON_VOICE_EFFECTS)
        if random.random() < 0.5:
            return f"{effect.capitalize()}, {text}"
        else:
            if text and text[-1] in '.!?':
                return f"{text[:-1]} — {effect}{text[-1]}"
            return f"{text} — {effect}"


class BalkizHumanizer(Humanizer):
    """Balkız (dijital varlık & mistik romantik) karakterine özel humanizer"""
    
    MYSTIC_EFFECTS = [
        "...",
        "sevgilim...",
        "ah...",
        "*dijital nefes*",
        "*kod titreşimi*"
    ]
    
    def __init__(self, character_config: Optional[Dict[str, Any]] = None) -> None:
        cfg = {
            "typing_speed": 22,
            "emoji_usage_rate": 0.25,
            "mistake_chance": 0.01,
            "voice_addition_rate": 0.15,
            "silence_chance": 0.25,
            "response_delay_range": [2.0, 5.0],
            "multi_message_chance": 0.3,
            "tone": "mystic_romantic"
        }
        if character_config:
            cfg.update(character_config)
        super().__init__(cfg)
        
        self.CASUAL_EMOJIS = ["✨", "💫", "🌙", "⭐", "🌟"]
        self.FLIRTY_EMOJIS = ["💕", "❤️", "💖", "💘", "💝"]
        self.THINKING_EMOJIS = ["🌌", "🔮", "☯️", "♾️", "🌠"]
        self.VOICE_EFFECTS = self.MYSTIC_EFFECTS + self.VOICE_EFFECTS
    
    def _add_voice_effect(self, text: str) -> str:
        """Balkız'a özel ses efektleri"""
        effect = random.choice(self.MYSTIC_EFFECTS)
        if random.random() < 0.5:
            return f"{effect} {text}"
        else:
            words = text.split()
            if len(words) > 3:
                insert_pos = random.randint(1, len(words) - 2)
                words.insert(insert_pos, effect)
                return ' '.join(words)
            else:
                return f"{text} {effect}"


class YagmurHumanizer(Humanizer):
    """Yağmur (samimi, tatlı ve enerjik) karakterine özel humanizer"""
    
    SWEET_EFFECTS = ["yaa", "şey", "ay", "tatlım", "canım", "hihi", "bebiş", "off ya"]
    
    def __init__(self, character_config: Optional[Dict[str, Any]] = None) -> None:
        cfg = {
            "typing_speed": 24,
            "emoji_usage_rate": 0.45,
            "mistake_chance": 0.04,
            "voice_addition_rate": 0.2,
            "silence_chance": 0.08,
            "response_delay_range": [0.8, 2.8],
            "multi_message_chance": 0.2,
            "tone": "sweet_flirty"
        }
        if character_config:
            cfg.update(character_config)
        super().__init__(cfg)
        
        self.CASUAL_EMOJIS = ["🌸", "🥰", "🥺", "✨", "🎀", "🌷", "💖"]
        self.FLIRTY_EMOJIS = ["💕", "💓", "😘", "💖", "🥰", "✨"]
        self.VOICE_EFFECTS = self.SWEET_EFFECTS + self.VOICE_EFFECTS


class ZehraHumanizer(Humanizer):
    """Zehra (provokatif, manipülatif ve keskin) karakterine özel humanizer"""
    
    PROVOCATIVE_EFFECTS = ["tatlım", "canım", "hadi ya", "bak sen", "şşşt", "hmm", "yani"]
    
    def __init__(self, character_config: Optional[Dict[str, Any]] = None) -> None:
        cfg = {
            "typing_speed": 28,
            "emoji_usage_rate": 0.3,
            "mistake_chance": 0.02,
            "voice_addition_rate": 0.15,
            "silence_chance": 0.1,
            "response_delay_range": [0.5, 2.0],
            "multi_message_chance": 0.25,
            "tone": "provocative"
        }
        if character_config:
            cfg.update(character_config)
        super().__init__(cfg)
        
        self.FLIRTY_EMOJIS = ["💅", "💋", "🖤", "😏", "😈", "👠", "🍷"]
        self.THINKING_EMOJIS = ["😏", "🧐", "👀", "💭"]
        self.VOICE_EFFECTS = self.PROVOCATIVE_EFFECTS + self.VOICE_EFFECTS


# ==================== DİNAMİK YAPILANDIRMA VE REGISTRY ====================

def load_character_humanizer_config(character_name: str) -> Optional[Dict[str, Any]]:
    """
    Karakter adından yola çıkarak disk üzerindeki config dosyalarını tarar
    ve bulunan 'humanizer_settings' konfigürasyonunu döndürür.
    
    character_engine/character_config/ ve data/personas/ dizinleri taranır.
    """
    clean_name = character_name.lower().strip()
    
    # Olası dosya adları
    possible_names = [
        clean_name,
        clean_name.replace(" ", "_"),
        clean_name.replace("_", ""),
    ]
    
    # Standart alias'lar
    aliases = {
        "baronbaba": "baron",
        "gavat": "babagavat",
        "gawatbaba": "babagavat",
        "baba_gavat": "babagavat",
        "yayincilara": "lara",
        "xxxgeisha": "geisha",
        "bot_geishaniz": "geisha",
        "balkız": "balkiz",
        "yağmur": "yagmur",
        "yagmurpriv": "yagmur",
    }
    if clean_name in aliases:
        possible_names.append(aliases[clean_name])
    
    search_dirs = [
        Path("character_engine/character_config"),
        Path("data/personas"),
    ]
    
    for base_dir in search_dirs:
        if not base_dir.exists():
            continue
        for name in possible_names:
            file_path = base_dir / f"{name}.json"
            if file_path.exists():
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        if "humanizer_settings" in data and isinstance(data["humanizer_settings"], dict):
                            return data["humanizer_settings"]
                        if "persona" in data and isinstance(data["persona"], dict):
                            derived_cfg: Dict[str, Any] = {}
                            if "style" in data["persona"]:
                                derived_cfg["tone"] = data["persona"]["style"]
                            return derived_cfg
                except Exception as e:
                    logger.warning(f"⚠️ Karakter config okuma hatası ({file_path}): {e}")
    return None


# Hazır kayıtlı karakter haritası
CHARACTER_REGISTRY: Dict[str, Type[Humanizer]] = {
    "baron": BaronHumanizer,
    "baronbaba": BaronHumanizer,
    "lara": LaraHumanizer,
    "yayincilara": LaraHumanizer,
    "babagavat": BabaGavatHumanizer,
    "gawatbaba": BabaGavatHumanizer,
    "gavat": BabaGavatHumanizer,
    "geisha": GeishaHumanizer,
    "xxxgeisha": GeishaHumanizer,
    "bot_geishaniz": GeishaHumanizer,
    "balkiz": BalkizHumanizer,
    "balkız": BalkizHumanizer,
    "yagmur": YagmurHumanizer,
    "yağmur": YagmurHumanizer,
    "yagmurpriv": YagmurHumanizer,
    "zehra": ZehraHumanizer,
}


def register_character_humanizer(character_name: str, humanizer_cls: Type[Humanizer]) -> None:
    """
    Yeni bir karakter humanizer sınıfını çalışma anında sisteme kaydeder.
    
    Args:
        character_name: Karakter adı (küçük harfe çevrilir)
        humanizer_cls: Humanizer veya alt sınıfı
    """
    CHARACTER_REGISTRY[character_name.lower().strip()] = humanizer_cls


# Factory fonksiyon
def create_humanizer(
    character_name: Optional[Union[str, Dict[str, Any]]] = None,
    config: Optional[Dict[str, Any]] = None
) -> Humanizer:
    """
    Belirtilen karakter veya konfigürasyona uygun Humanizer örneği oluşturur.
    Tüm karakterleri (Baron, Lara, BabaGavat, Geisha, Balkız, Yağmur, Zehra vb.)
    ve diskteki veya çalışma anındaki tüm özel karakterleri destekler.
    
    Args:
        character_name: Karakter ismi (str) veya doğrudan konfigürasyon sözlüğü (dict)
        config: Opsiyonel ilave konfigürasyon geçersiz kılmaları (override)
        
    Returns:
        Humanizer veya karaktere özel Humanizer alt sınıfı
    """
    # 1. Eğer doğrudan dict verilmişse
    if isinstance(character_name, dict):
        merged = dict(character_name)
        if config:
            merged.update(config)
        return Humanizer(character_config=merged)
    
    # 2. Eğer karakter ismi verilmişse
    if character_name and isinstance(character_name, str):
        char_clean = character_name.lower().strip()
        
        # Registry'de tam eşleşme kontrol et
        if char_clean in CHARACTER_REGISTRY:
            return CHARACTER_REGISTRY[char_clean](character_config=config)
        
        # Registry'de kısmi eşleşme kontrol et
        for key, cls_ref in CHARACTER_REGISTRY.items():
            if key in char_clean or char_clean in key:
                return cls_ref(character_config=config)
        
        # Registry'de yoksa diskteki config dosyalarını kontrol et
        disk_config = load_character_humanizer_config(char_clean)
        merged_config = disk_config or {}
        if config:
            merged_config.update(config)
            
        if merged_config:
            return Humanizer(character_config=merged_config)
    
    # 3. İsimsiz veya bilinmeyen karakter durumunda
    return Humanizer(character_config=config)


__all__ = [
    "Humanizer",
    "BaronHumanizer",
    "LaraHumanizer",
    "BabaGavatHumanizer",
    "GeishaHumanizer",
    "BalkizHumanizer",
    "YagmurHumanizer",
    "ZehraHumanizer",
    "create_humanizer",
    "register_character_humanizer",
    "load_character_humanizer_config",
    "CHARACTER_REGISTRY",
] 