#!/usr/bin/env python3
# gpt/gpt_call.py - GPT API bağlantısı ve fallback sistemi

import asyncio
import random
import json
import os
import sys
from typing import Optional, Dict, Any, List
from pathlib import Path

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    from utilities.log_utils import log_event
except (ImportError, ModuleNotFoundError):
    try:
        from infrastructure.config.logger import get_logger
        _logger = get_logger("gpt_client")
        def log_event(user_id_or_username: str, text: str, level: str = "INFO") -> None:
            lvl = level.upper()
            msg = f"[{user_id_or_username}] {text}"
            if lvl == "ERROR":
                _logger.error(msg)
            elif lvl in ("WARN", "WARNING"):
                _logger.warning(msg)
            else:
                _logger.info(msg)
    except Exception:
        def log_event(user_id_or_username: str, text: str, level: str = "INFO") -> None:
            print(f"[{level.upper()}] [{user_id_or_username}] {text}")

from config import OPENAI_API_KEY
from services.ai.grok_client import GrokClient

try:
    from openai import AsyncOpenAI
    OPENAI_AVAILABLE = True
except ImportError:
    AsyncOpenAI = None  # type: ignore
    OPENAI_AVAILABLE = False

class GPTClient:
    def __init__(self) -> None:
        self.config: Dict[str, Any] = self._load_config()
        self.fallback_templates: Dict[str, List[str]] = self._load_fallback_templates()
        self.grok = GrokClient()
        self.client: Optional[AsyncOpenAI] = None
        self.openai_enabled = False
        if self.grok.is_configured:
            log_event("gpt_client", "✅ Grok API aktif (xAI)")

        # Grok bağımsız istemciyle birincil; OpenAI ayrı fallback istemcisidir.
        openai_key = os.getenv("OPENAI_API_KEY", OPENAI_API_KEY or "").strip()
        if OPENAI_AVAILABLE and openai_key and AsyncOpenAI is not None:
            self.client = AsyncOpenAI(api_key=openai_key)
            self.openai_enabled = True
            log_event("gpt_client", "✅ OpenAI fallback API key yüklendi")
        else:
            log_event("gpt_client", "⚠️ OpenAI fallback API key bulunamadı")
    
    def _load_config(self) -> Dict[str, Any]:
        """GPT konfigürasyonunu yükler"""
        try:
            config_path = Path("data/gpt_config.json")
            if config_path.exists():
                with open(config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
        except Exception as e:
            log_event("gpt_client", f"❌ Config yükleme hatası: {e}")
        
        # Default config
        return {
            "model": "gpt-3.5-turbo",
            "temperature": 0.8,
            "max_tokens": 150,
            "top_p": 0.9,
            "frequency_penalty": 0.5,
            "presence_penalty": 0.3,
            "timeout": 10
        }
    
    def _load_fallback_templates(self) -> Dict[str, List[str]]:
        """Fallback şablonlarını yükler"""
        try:
            templates_path = Path("data/gpt_fallback_templates.json")
            if templates_path.exists():
                with open(templates_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
        except Exception as e:
            log_event("gpt_client", f"❌ Fallback templates yükleme hatası: {e}")
        
        # Default fallback templates
        return {
            "flirty": [
                "Selam canım! Nasılsın? 😘",
                "Bugün çok güzelsin! 💕",
                "Sohbet etmek ister misin? 😊",
                "Keyifler nasıl? 🌸",
                "Merhaba tatlım! 💋"
            ],
            "mention_reply": [
                "Evet canım, buradayım! 😊",
                "Beni çağırdın mı? 💕",
                "Söyle bakalım! 😘",
                "Dinliyorum seni! 🎧",
                "Ne var ne yok? 😉"
            ],
            "group_context": [
                "Harika sohbet! 🎉",
                "Çok eğlenceli! 😄",
                "Devam edelim! 💪",
                "Süper! 🌟",
                "Mükemmel! ✨"
            ]
        }
    
    async def gpt_call(self, prompt: str, message_type: str = "general") -> str:
        """
        GPT API çağrısı yapar, başarısız olursa fallback kullanır
        
        Args:
            prompt: GPT'ye gönderilecek prompt
            message_type: Mesaj tipi (flirty, mention_reply, group_context)
        
        Returns:
            Üretilen mesaj
        """
        
        # 1. Grok API dene (eğer ayarlıysa)
        if self.grok.is_configured:
            try:
                grok_reply = await self.grok.generate_chat_reply(
                    messages=[
                        {
                            "role": "system",
                            "content": "You are a flirty, playful Turkish woman chatting on Telegram. Keep responses short, natural and engaging. Use Turkish language and appropriate emojis.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    max_tokens=self.config.get("max_tokens", 150),
                    temperature=self.config.get("temperature", 0.8),
                )
                if grok_reply and len(grok_reply) > 5:
                    log_event("gpt_client", f"✅ Grok API başarılı: {len(grok_reply)} karakter")
                    return grok_reply
            except Exception as e:
                log_event("gpt_client", f"⚠️ Grok API hatası: {e}")

        # 2. OpenAI API'yi dene
        if self.openai_enabled:
            try:
                response = await self._call_openai_api(prompt)
                if response:
                    log_event("gpt_client", f"✅ GPT API başarılı: {len(response)} karakter")
                    return response
            except Exception as e:
                log_event("gpt_client", f"⚠️ GPT API hatası: {e}, fallback kullanılıyor")
        
        # Fallback: şablonlardan rastgele seç
        return self._get_fallback_message(message_type)
    
    async def _call_openai_api(self, prompt: str) -> Optional[str]:
        """OpenAI API çağrısı"""
        try:
            # Async timeout ile API çağrısı
            response = await asyncio.wait_for(
                self._make_openai_request(prompt),
                timeout=self.config.get("timeout", 10)
            )
            
            if response and response.choices:
                raw_content = response.choices[0].message.content
                content = raw_content.strip() if raw_content else ""

                # İçerik kontrolü
                if 10 < len(content) < 500:
                    return str(content)
                else:
                    log_event("gpt_client", f"⚠️ GPT yanıtı uygun değil: {len(content)} karakter")
                    return None
            
        except asyncio.TimeoutError:
            log_event("gpt_client", "⏰ GPT API timeout")
        except Exception as e:
            log_event("gpt_client", f"❌ OpenAI API hatası: {e}")
        
        return None
    
    async def _make_openai_request(self, prompt: str) -> Any:
        """Gerçek OpenAI API isteği"""
        if not self.client:
            return None
        return await self.client.chat.completions.create(
            model=str(self.config.get("model", "gpt-3.5-turbo")),
            messages=[
                {
                    "role": "system", 
                    "content": "You are a flirty, playful Turkish woman chatting on Telegram. Keep responses short, natural and engaging. Use Turkish language and appropriate emojis."
                },
                {"role": "user", "content": prompt}
            ],
            temperature=float(self.config.get("temperature", 0.8)),
            max_tokens=int(self.config.get("max_tokens", 150)),
            top_p=float(self.config.get("top_p", 0.9)),
            frequency_penalty=float(self.config.get("frequency_penalty", 0.5)),
            presence_penalty=float(self.config.get("presence_penalty", 0.3))
        )
    
    def _get_fallback_message(self, message_type: str) -> str:
        """Fallback şablonlarından rastgele mesaj seçer"""
        templates = self.fallback_templates.get(message_type, self.fallback_templates.get("flirty", []))
        
        if not templates:
            # Son çare default mesajlar
            default_messages = [
                "Merhaba! 😊",
                "Nasılsın? 💕",
                "Selam canım! 😘",
                "Keyifler nasıl? 🌸"
            ]
            return random.choice(default_messages)
        
        selected = random.choice(templates)
        log_event("gpt_client", f"🔄 Fallback mesaj kullanıldı: {message_type}")
        return str(selected)
    
    def update_config(self, new_config: Dict[str, Any]) -> bool:
        """GPT konfigürasyonunu günceller"""
        try:
            self.config.update(new_config)
            
            # Config dosyasına kaydet
            config_path = Path("data/gpt_config.json")
            config_path.parent.mkdir(exist_ok=True)
            
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
            
            log_event("gpt_client", "✅ GPT config güncellendi")
            return True
            
        except Exception as e:
            log_event("gpt_client", f"❌ Config güncelleme hatası: {e}")
            return False

# Global GPT client instance
gpt_client = GPTClient()

async def gpt_call(prompt: str, message_type: str = "general") -> str:
    """
    Global GPT çağrısı fonksiyonu
    
    Args:
        prompt: GPT'ye gönderilecek prompt
        message_type: Mesaj tipi (flirty, mention_reply, group_context)
    
    Returns:
        Üretilen mesaj
    """
    return await gpt_client.gpt_call(prompt, message_type)
