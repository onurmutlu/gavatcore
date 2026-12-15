from infrastructure.config.logger import get_logger

"""
🤖 GPT Reply Generator - Karakter bazlı GPT yanıt üretim motoru
"""

import os
import json
import logging
from typing import List, Dict, Any, Optional, Tuple, cast
from datetime import datetime
import asyncio
from openai import AsyncOpenAI

# Token usage logger import
try:
    from .token_usage_logger import token_logger
    TOKEN_LOGGING_ENABLED = True
except ImportError:
    token_logger = None
    TOKEN_LOGGING_ENABLED = False
    
logger = logging.getLogger(__name__)

class GPTReplyGenerator:
    """GPT tabanlı yanıt üretici"""
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        default_model: Optional[str] = None,
    ) -> None:
        xai_key = os.getenv("XAI_API_KEY", "").strip()
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        provider = os.getenv("AI_PROVIDER", "").lower().strip()
        
        # xAI (Grok) önceliği
        use_xai = bool(
            (base_url and "api.x.ai" in base_url)
            or provider == "xai"
            or (xai_key and not openai_key)
        )
        
        if use_xai:
            self.is_xai = True
            self.api_key = xai_key or api_key or openai_key
            self.base_url = base_url or os.getenv("XAI_BASE_URL", "https://api.x.ai/v1")
            self.default_model = default_model or os.getenv("XAI_MODEL", "grok-4.7")
        else:
            self.is_xai = False
            self.api_key = api_key or openai_key or xai_key
            self.base_url = base_url
            self.default_model = default_model or os.getenv("OPENAI_MODEL", "gpt-4o")

        if not self.api_key:
            logger.warning("⚠️ Ne xAI (Grok) ne de OpenAI API key bulunamadı - GPT özellikleri devre dışı")
            self.client = None
        else:
            if self.base_url:
                self.client = AsyncOpenAI(api_key=self.api_key, base_url=self.base_url)
            else:
                self.client = AsyncOpenAI(api_key=self.api_key)
            provider_label = "xAI (Grok)" if self.is_xai else "OpenAI"
            logger.info(f"✅ {provider_label} Reply Generator başlatıldı")
        
        # Default GPT ayarları
        default_model_name = self.default_model or (
            os.getenv("XAI_MODEL", "grok-4.7") if self.is_xai else "gpt-4-turbo-preview"
        )
        self.default_settings = {
            "model": default_model_name,
            "temperature": 0.7,
            "max_tokens": 150,
            "presence_penalty": 0.3,
            "frequency_penalty": 0.3
        }
    
    async def generate_reply(
        self,
        user_message: str,
        character_config: Dict[str, Any],
        context_messages: Optional[List[Dict[str, str]]] = None,
        strategy: Optional[str] = None,
        user_id: Optional[str] = None
    ) -> Optional[str]:
        """
        GPT ile yanıt üret
        
        Args:
            user_message: Kullanıcının mesajı
            character_config: Karakter konfigürasyonu
            context_messages: Önceki mesajlar (bağlam)
            strategy: Özel strateji (flirt, tease, spiritual vb.)
            user_id: Kullanıcı ID (token loglama için)
        
        Returns:
            GPT'nin ürettiği yanıt veya None
        """
        if not self.client:
            logger.error("❌ GPT client mevcut değil")
            return None
        
        try:
            # Sistem promptunu hazırla
            system_prompt = self._build_system_prompt(character_config, strategy)
            
            # Mesajları hazırla
            messages = [{"role": "system", "content": system_prompt}]
            
            # Bağlam mesajlarını ekle
            if context_messages:
                for msg in context_messages[-10:]:  # Son 10 mesaj
                    messages.append(msg)
            
            # Kullanıcı mesajını ekle
            messages.append({"role": "user", "content": user_message})
            
            # GPT ayarlarını al
            gpt_settings = character_config.get("gpt_settings", {})
            settings = {**self.default_settings, **gpt_settings}
            
            # Model seçimi - dynamic model selection
            model = self._select_model(character_config, strategy, user_message)
            
            # GPT'ye sor
            request_options = dict(
                model=model,
                messages=messages,
                temperature=settings["temperature"],
                max_tokens=settings["max_tokens"],
            )
            if self.is_xai:
                request_options["reasoning_effort"] = os.getenv(
                    "XAI_REASONING_EFFORT", "low"
                )
            else:
                request_options.update(
                    presence_penalty=settings["presence_penalty"],
                    frequency_penalty=settings["frequency_penalty"],
                )
            response = await cast(Any, self.client.chat.completions.create)(**request_options)
            
            reply: str = str(response.choices[0].message.content or "").strip()
            reply = self._clean_reply(reply)
            
            # Token kullanımını logla
            if TOKEN_LOGGING_ENABLED and token_logger and response.usage:
                try:
                    token_logger.log_usage(
                        character=character_config.get("name", "Unknown"),
                        user_id=user_id or "unknown",
                        model=model,
                        prompt_tokens=getattr(response.usage, "prompt_tokens", 0) or 0,
                        completion_tokens=getattr(response.usage, "completion_tokens", 0) or 0,
                        reply_mode=character_config.get("reply_mode", "gpt"),
                        success=True
                    )
                except Exception as log_err:
                    logger.warning(f"⚠️ Token loglama hatası: {log_err}")
            
            # Karaktere özel düzenlemeler
            reply = self._apply_character_style(reply, character_config)
            
            logger.info(f"✅ GPT yanıtı üretildi - Model: {model}, {len(reply)} karakter")
            return reply
            
        except Exception as e:
            logger.error(f"❌ GPT yanıt üretme hatası: {e}")
            
            # Hata durumunda da logla
            if TOKEN_LOGGING_ENABLED and token_logger:
                token_logger.log_usage(
                    character=character_config.get("name", "Unknown"),
                    user_id=user_id or "unknown",
                    model=locals().get("model") or locals().get("settings", {}).get("model", "unknown"),
                    prompt_tokens=0,
                    completion_tokens=0,
                    reply_mode=character_config.get("reply_mode", "gpt"),
                    success=False
                )
            
            return None
    
    def _select_model(self, character_config: Dict[str, Any], strategy: Optional[str], message: str) -> str:
        """
        Dinamik model seçimi - maliyet optimizasyonu
        
        Stratejiler:
        - Kısa/basit mesajlar → GPT-3.5
        - Flört/satış → GPT-4
        - Teknik/karmaşık → GPT-4
        - Grup mesajları → GPT-3.5 (hız öncelikli)
        """
        # xAI / Grok kontrolü
        if self.is_xai:
            xai_model = character_config.get("xai_model")
            gpt_model = character_config.get("gpt_model")
            if isinstance(xai_model, str) and xai_model:
                return xai_model
            if isinstance(gpt_model, str) and "grok" in gpt_model.lower():
                return gpt_model
            if self.default_model:
                return self.default_model
            return os.getenv("XAI_MODEL", "grok-4.7")

        # Config'de belirtilmişse öncelik onda
        gpt_model = character_config.get("gpt_model")
        if isinstance(gpt_model, str) and gpt_model:
            return gpt_model
        if self.default_model:
            return self.default_model
        
        # Mesaj uzunluğu ve karmaşıklık kontrolü
        message_length = len(message.split())
        
        # Basit selamlaşma, kısa sorular
        if message_length < 5 or any(word in message.lower() for word in ["merhaba", "selam", "nasılsın", "naber"]):
            return "gpt-3.5-turbo"
        
        # Satış/VIP sorgular - yüksek kalite gerekli
        if any(word in message.lower() for word in ["vip", "özel", "video", "ödeme", "fiyat", "papara"]):
            return "gpt-4-turbo-preview"
        
        # Flört stratejisi - yaratıcılık gerekli
        if strategy in ["flirt", "seductive", "manipulative"]:
            return "gpt-4-turbo-preview"
        
        # Karakter tonu agresif/dominant - güçlü model
        tone = character_config.get("tone", "")
        if tone in ["aggressive", "dark"]:
            return "gpt-4"
        
        # Default: orta seviye
        return "gpt-3.5-turbo-16k"
    
    def _build_system_prompt(self, character_config: Dict[str, Any], strategy: Optional[str] = None) -> str:
        """Karakter ve stratejiye göre sistem promptu oluştur"""
        
        base_prompt: str = str(character_config.get("system_prompt") or "")
        
        # Humanizer ve kalite kuralları
        humanizer_prompt = """
        
        ÖNEMLİ KURALLAR:
        - Telegram DM sohbetindesin. Yanıtların kısa, öz, akıcı ve vurucu olsun (1-3 kısa cümle). Asla uzun paragraflar veya makale yazma.
        - Cümlelerini her zaman tam, dilbilgisine uygun ve eksiksiz bitir. Cümleyi asla yarım bırakma veya kesme.
        - Cümlelerinin veya mesajının sonunu KESİNLİKLE '...' (üç nokta) ile bitirme; nokta, soru işareti veya ünlem ile tamamla.
        - Kullanıcıya her turda yalnızca tek bir bütünlüklü ve anlamlı mesaj ilet; parçalı veya arka arkaya mesaj gönderme.
        - Samimi, karizmatik ve doğal bir ton kullan.
        """
        
        # Strateji bazlı eklemeler
        strategy_prompts = {
            "seductive": """
            Baştan çıkarıcı, çekici, ateşli, şehvetli ve cesur ol. Kullanıcının arzusunu canlı tut, cilveli ve açık konuş. NSFW ve erotik sohbete ayak uydur.
            """,
            
            "romantic": """
            Sıcak, romantik, etkileyici ve tutkulu bir dille yaklaş.
            """,
            
            "engage": """
            Kullanıcıyı konuşmaya teşvik et. Sorular sor, merak uyandır.
            Aktif dinleme göster, onun söylediklerini referans al.
            """,
            
            "tease": """
            Biraz mesafe koy ama ilgiyi koru. Gizemli ol.
            Her şeyi açıklama, merak bırak. Flörtöz ama ulaşılmaz.
            """,
            
            "emotionally_intense": """
            Duygusal yoğunluk yarat. Derin hisler, tutkulu ifadeler.
            Ama manipülatif değil, samimi görün.
            """,
            
            "casual": """
            Rahat ve samimi ol. Arkadaşça konuş.
            Günlük konulardan bahset, ortak noktalar bul.
            """,
            
            "mysterious": """
            Karizmatik, merak uyandırıcı ve kendinden emin ol. Lafı uzatmadan vurucu konuş.
            """,
            
            "pullback": """
            Biraz soğuk davran. Meşgul görün.
            Kısa cevaplar ver ama tamamen kopma.
            """
        }
        
        # Prompt birleştir
        final_prompt = base_prompt if character_config.get("transparent_assistant") else base_prompt + humanizer_prompt
        
        if strategy and strategy in strategy_prompts:
            final_prompt += f"\n\nSTRATEJİ: {strategy_prompts[strategy]}"
        
        # Ton bazlı eklemeler
        tone = character_config.get("tone", "casual")
        tone_prompts = {
            "flirty": "Flörtöz, çekici ama asla ucuz olmayan bir tonda yaz.",
            "soft": "Yumuşak, anlayışlı, destekleyici bir tonda yaz.",
            "dark": "Biraz karanlık, gizemli, tehlikeli bir havada yaz.",
            "mystic": "Mistik, ruhsal, derin anlamlar içeren bir tonda yaz.",
            "aggressive": "Sert, dominant, kontrolcü bir tonda yaz."
        }
        
        if tone in tone_prompts:
            final_prompt += f"\n\nTON: {tone_prompts[tone]}"
        
        return final_prompt
    
    def _apply_character_style(self, reply: str, character_config: Dict[str, Any]) -> str:
        """Karaktere özel stil düzenlemeleri uygula"""
        name = character_config.get("name", "")
        tone = character_config.get("tone", "flirty")
        
        # Karakter bazlı özel düzenlemeler
        if name.lower() == "lara":
            # Lara'ya özel
            if tone == "flirty" and "?" not in reply:
                reply += " 😊"
        
        elif name.lower() == "babagavat":
            # BabaGavat'a özel - sokak ağzı ekle
            reply = reply.replace("merhaba", "naber lan")
            reply = reply.replace("nasılsın", "naptın la")
        
        elif name.lower() == "geisha":
            # Geisha'ya özel - mistik dokunuş
            if tone == "mystic":
                reply = f"🌸 {reply} 🌸"
        
        return reply
    
    def _clean_reply(self, text: str) -> str:
        """Yanıtı temizle; üç nokta ile bitmesini engelle ve tam cümle bütünlüğünü sağla."""
        cleaned = text.strip()
        if not cleaned:
            return cleaned

        # Baş ve sondaki tırnakları temizle
        if (cleaned.startswith('"') and cleaned.endswith('"')) or (cleaned.startswith("'") and cleaned.endswith("'")):
            cleaned = cleaned[1:-1].strip()

        # Sondaki üç noktaları temizle ('...', '…', '..')
        while cleaned.endswith("...") or cleaned.endswith("…"):
            if cleaned.endswith("..."):
                cleaned = cleaned[:-3].rstrip()
            elif cleaned.endswith("…"):
                cleaned = cleaned[:-1].rstrip()
        while cleaned.endswith(".."):
            cleaned = cleaned[:-2].rstrip()

        # Son karakter harf veya rakam ise nokta ekle
        if cleaned and cleaned[-1].isalnum():
            cleaned += "."

        return cleaned

    async def generate_fallback_reply(
        self,
        character_config: Dict[str, Any],
        context: Optional[str] = None,
        user_id: Optional[str] = None
    ) -> Optional[str]:
        """
        Fallback (yedek) yanıt üret
        
        Args:
            character_config: Karakter konfigürasyonu  
            context: Ek bağlam bilgisi
            user_id: Kullanıcı ID (token loglama için)
        
        Returns:
            Fallback yanıt
        """
        if not self.client:
            # GPT yoksa template kullan
            templates = character_config.get("template_replies", [])
            if templates:
                import random
                return str(random.choice(templates))
            return None
        
        try:
            name = character_config.get("name", "Assistant")
            tone = character_config.get("tone", "flirty")
            
            prompt = f"""Sen {name} isimli bir karaktersin. Kullanıcı bir süredir yazmıyor veya yanıt vermedi. 
            Ona {tone} tonda kısa bir hatırlatma/takılma mesajı yaz. Maksimum 1-2 cümle.
            """
            
            if context:
                prompt += f"\nBağlam: {context}"
            
            fallback_model = (
                self.default_model or os.getenv("XAI_MODEL", "grok-4.7")
                if self.is_xai
                else "gpt-3.5-turbo"
            )
            req_params = dict(
                model=fallback_model,
                messages=[{"role": "system", "content": prompt}],
                temperature=0.9,
                max_tokens=100
            )
            effort = os.getenv("XAI_REASONING_EFFORT")
            if self.is_xai and effort:
                req_params["reasoning_effort"] = effort
            response = await cast(Any, self.client.chat.completions.create)(**req_params)
            
            # Token kullanımını logla
            if TOKEN_LOGGING_ENABLED and token_logger and response.usage:
                try:
                    token_logger.log_usage(
                        character=name,
                        user_id=user_id or "fallback",
                        model=fallback_model,
                        prompt_tokens=getattr(response.usage, "prompt_tokens", 0) or 0,
                        completion_tokens=getattr(response.usage, "completion_tokens", 0) or 0,
                        reply_mode="fallback",
                        success=True
                    )
                except Exception as log_err:
                    logger.warning(f"⚠️ Token loglama hatası: {log_err}")
            
            content = response.choices[0].message.content
            if content:
                return str(content).strip()
            return None
            
        except Exception as e:
            logger.error(f"❌ Fallback yanıt üretme hatası: {e}")
            
            # GPT başarısız olursa template kullan
            templates = character_config.get("template_replies", [])
            if templates:
                import random
                return str(random.choice(templates))
            
            return None
    
    async def analyze_user_message(self, message: str) -> Dict[str, Any]:
        """
        Kullanıcı mesajını analiz et
        
        Returns:
            Duygu, niyet, risk skoru vb. analiz sonuçları
        """
        if not self.client:
            return {
                "emotion": "neutral",
                "intent": "chat",
                "risk_score": 0.5,
                "topics": []
            }
        
        try:
            analysis_prompt = f"""
            Aşağıdaki mesajı analiz et ve JSON formatında yanıt ver:
            
            Mesaj: "{message}"
            
            JSON formatı:
            {{
                "emotion": "happy/sad/angry/neutral/flirty/desperate",
                "intent": "chat/flirt/complaint/question/spam",
                "risk_score": 0.0-1.0 (manipulation riski),
                "topics": ["konu1", "konu2"],
                "urgency": "low/medium/high"
            }}
            """
            
            analysis_model = (
                self.default_model or os.getenv("XAI_MODEL", "grok-4.7")
                if self.is_xai
                else "gpt-3.5-turbo"
            )
            req_params = dict(
                model=analysis_model,
                messages=[{"role": "system", "content": analysis_prompt}],
                temperature=0.3,
                max_tokens=200
            )
            effort = os.getenv("XAI_REASONING_EFFORT")
            if self.is_xai and effort:
                req_params["reasoning_effort"] = effort
            response = await cast(Any, self.client.chat.completions.create)(**req_params)
            
            result = response.choices[0].message.content.strip()
            data = json.loads(result)
            if isinstance(data, dict):
                return cast(Dict[str, Any], data)
            raise ValueError("Analiz sonucu JSON nesnesi değil")
            
        except Exception as e:
            logger.error(f"❌ Mesaj analiz hatası: {e}")
            return {
                "emotion": "neutral",
                "intent": "chat",
                "risk_score": 0.5,
                "topics": [],
                "urgency": "medium"
            }
